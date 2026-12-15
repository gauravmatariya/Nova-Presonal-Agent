"""
NOVA TASK VERIFICATION AGENT — PERSISTENCE & EVIDENCE REPOSITORY
═══════════════════════════════════════════════════════════════
Authoritative independent SQLite database (nova_task_verification.db)
providing structured evidence storage, verification history, proof objects,
acceptance criteria tracking, baselines, and verification memory.

Thread-safe, WAL-enabled, parameterized, and secret-scrubbed.
"""

from __future__ import annotations

import os
import re
import time
import json
import uuid
import sqlite3
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

logger = logging.getLogger("nova.task_verification_db")

DB_FILE_NAME = "nova_task_verification.db"
MAX_TEXT_CHARS = 32_000

_SECRET_PATTERNS = [
    re.compile(r"""(?i)["']?(password|passwd|pwd|secret|api_?key|token|bearer|auth|private_?key)["']?\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
    re.compile(r'(?i)\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'(?i)-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----'),
    re.compile(r'(?i)\b(?:otp|code|pin|verification\s*code)\b(?:\s+(?:is|:|:=|=)|\s*[:=])?\s*([0-9]{4,8})\b'),
    re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),
    re.compile(r'\b(?:\d{4}[ -]?){3}\d{4}\b'),
]

_SECRET_REPLS = [
    lambda m: f"{m.group(1)}=[REDACTED_SECRET]",
    lambda m: "[REDACTED_API_KEY]",
    lambda m: "[REDACTED_PRIVATE_KEY]",
    lambda m: "OTP:<REDACTED>",
    lambda m: "[REDACTED_SSN]",
    lambda m: "[REDACTED_CC]",
]


def _scrub_secrets(text: str) -> str:
    """Redacts passwords, sensitive PII, API tokens, and credentials from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _scrub_dict(obj: Any) -> Any:
    """Recursively scrubs sensitive keys and values inside dictionaries and lists."""
    if isinstance(obj, dict):
        return {
            k: "<REDACTED>" if any(s in str(k).lower() for s in ["secret", "api_key", "password", "token", "auth", "private_key", "credential"])
            else _scrub_dict(v)
            for k, v in obj.items()
        }
    elif isinstance(obj, list):
        return [_scrub_dict(x) for x in obj]
    elif isinstance(obj, str):
        return _scrub_secrets(obj)
    return obj


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class TaskVerificationDB:
    """
    Thread-safe SQLite storage for Nova Task Verification Agent.
    Implements evidence repository, proof object store, and verification memory.
    """

    _instance: Optional["TaskVerificationDB"] = None
    _init_lock = threading.Lock()

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._lock = threading.RLock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        if self.db_path == ":memory:":
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._mem_conn.row_factory = sqlite3.Row
            self._mem_conn.execute("PRAGMA foreign_keys=ON;")
        else:
            self._ensure_dir()
        self._init_db()

    def _ensure_dir(self) -> None:
        if self.db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _close_connection(self, conn: sqlite3.Connection) -> None:
        if self._mem_conn is None:
            conn.close()

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()

                # 1. verifications (proof objects)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS verifications (
                        verification_id     TEXT PRIMARY KEY,
                        task_id             TEXT NOT NULL,
                        parent_task_id      TEXT,
                        goal_id             TEXT,
                        domain              TEXT NOT NULL,
                        status              TEXT NOT NULL,
                        confidence          TEXT NOT NULL,
                        expected_state_json TEXT,
                        actual_state_json   TEXT,
                        checks_json         TEXT,
                        evidence_refs_json  TEXT,
                        conflicts_json      TEXT,
                        failures_json       TEXT,
                        recommended_action  TEXT,
                        duration_ms         REAL DEFAULT 0.0,
                        verified_at         TEXT NOT NULL,
                        created_at          REAL NOT NULL
                    );
                """)
                cur.execute("CREATE INDEX IF NOT EXISTS idx_verif_task ON verifications(task_id);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_verif_status ON verifications(status);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_verif_domain ON verifications(domain);")

                # 2. evidence_records (tangible system facts)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS evidence_records (
                        evidence_id         TEXT PRIMARY KEY,
                        verification_id     TEXT NOT NULL,
                        task_id             TEXT NOT NULL,
                        evidence_type       TEXT NOT NULL,
                        source              TEXT NOT NULL,
                        raw_reference       TEXT,
                        content_digest      TEXT,
                        scrubbed_summary    TEXT,
                        captured_at         REAL NOT NULL,
                        ttl_seconds         REAL DEFAULT 300.0,
                        is_stale            INTEGER DEFAULT 0,
                        metadata_json       TEXT,
                        FOREIGN KEY (verification_id) REFERENCES verifications(verification_id) ON DELETE CASCADE
                    );
                """)
                cur.execute("CREATE INDEX IF NOT EXISTS idx_evid_verif ON evidence_records(verification_id);")
                cur.execute("CREATE INDEX IF NOT EXISTS idx_evid_task ON evidence_records(task_id);")

                # 3. acceptance_criteria
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS acceptance_criteria (
                        criterion_id        TEXT PRIMARY KEY,
                        task_id             TEXT NOT NULL,
                        domain              TEXT NOT NULL,
                        name                TEXT NOT NULL,
                        expression          TEXT NOT NULL,
                        is_mandatory        INTEGER DEFAULT 1,
                        status              TEXT DEFAULT 'PENDING',
                        weight              REAL DEFAULT 1.0,
                        details             TEXT,
                        evaluated_at        REAL
                    );
                """)
                cur.execute("CREATE INDEX IF NOT EXISTS idx_ac_task ON acceptance_criteria(task_id);")

                # 4. baselines (known-good benchmarks for regression detection)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS baselines (
                        baseline_id         TEXT PRIMARY KEY,
                        scope               TEXT NOT NULL,
                        baseline_key        TEXT NOT NULL,
                        baseline_value_json TEXT NOT NULL,
                        created_at          REAL NOT NULL,
                        updated_at          REAL NOT NULL,
                        UNIQUE(scope, baseline_key)
                    );
                """)

                # 5. verification_memory (reusable knowledge, failure patterns)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS verification_memory (
                        pattern_id          TEXT PRIMARY KEY,
                        domain              TEXT NOT NULL,
                        pattern_type        TEXT NOT NULL,
                        signature           TEXT NOT NULL,
                        template_json       TEXT NOT NULL,
                        success_rate        REAL DEFAULT 1.0,
                        usage_count         INTEGER DEFAULT 1,
                        updated_at          REAL NOT NULL,
                        UNIQUE(domain, signature)
                    );
                """)

                # 6. audit_log (immutable truth log)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS audit_log (
                        log_id              TEXT PRIMARY KEY,
                        verification_id     TEXT,
                        task_id             TEXT,
                        action              TEXT NOT NULL,
                        details_json        TEXT,
                        timestamp           REAL NOT NULL
                    );
                """)
                cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_verif ON audit_log(verification_id);")

                conn.commit()
            finally:
                self._close_connection(conn)

    # ── CRUD Operations ──────────────────────────────────────────

    def save_verification(self, data: Dict[str, Any]) -> str:
        """Saves or updates a structured proof object."""
        with self._lock:
            conn = self._get_connection()
            try:
                verif_id = data.get("verification_id") or f"verif_{uuid.uuid4().hex[:10]}"
                task_id = data.get("task_id", "")
                parent_id = data.get("parent_task_id")
                goal_id = data.get("goal_id")
                domain = data.get("domain", "SYSTEM")
                status = data.get("status", "UNKNOWN")
                confidence = data.get("confidence", "LOW")
                
                exp_json = json.dumps(_scrub_dict(data.get("expected", data.get("expected_state", {}))))
                act_json = json.dumps(_scrub_dict(data.get("actual", data.get("actual_state", {}))))
                checks_json = json.dumps(_scrub_dict(data.get("checks", [])))
                ev_json = json.dumps(_scrub_dict(data.get("evidence", [])))
                conflicts_json = json.dumps(_scrub_dict(data.get("conflicts", [])))
                failures_json = json.dumps(_scrub_dict(data.get("failures", [])))
                rec_action = _scrub_secrets(str(data.get("recommended_action") or ""))
                duration_ms = float(data.get("duration_ms", 0.0))
                verified_at = data.get("verified_at") or data.get("timestamp") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                now = time.time()

                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO verifications (
                        verification_id, task_id, parent_task_id, goal_id, domain,
                        status, confidence, expected_state_json, actual_state_json,
                        checks_json, evidence_refs_json, conflicts_json, failures_json,
                        recommended_action, duration_ms, verified_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(verification_id) DO UPDATE SET
                        status = excluded.status,
                        confidence = excluded.confidence,
                        expected_state_json = excluded.expected_state_json,
                        actual_state_json = excluded.actual_state_json,
                        checks_json = excluded.checks_json,
                        evidence_refs_json = excluded.evidence_refs_json,
                        conflicts_json = excluded.conflicts_json,
                        failures_json = excluded.failures_json,
                        recommended_action = excluded.recommended_action,
                        duration_ms = excluded.duration_ms,
                        verified_at = excluded.verified_at;
                """, (
                    verif_id, task_id, parent_id, goal_id, domain,
                    status, confidence, exp_json, act_json,
                    checks_json, ev_json, conflicts_json, failures_json,
                    rec_action, duration_ms, verified_at, now
                ))
                conn.commit()
                return verif_id
            finally:
                self._close_connection(conn)

    def get_verification(self, verification_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a full proof object by verification ID."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT * FROM verifications WHERE verification_id = ?", (verification_id,))
                row = cur.fetchone()
                if not row:
                    return None
                return self._row_to_verification_dict(row)
            finally:
                self._close_connection(conn)

    def get_latest_verification_for_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves the most recent verification proof for a given task ID."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT * FROM verifications
                    WHERE task_id = ?
                    ORDER BY created_at DESC LIMIT 1
                """, (task_id,))
                row = cur.fetchone()
                if not row:
                    return None
                return self._row_to_verification_dict(row)
            finally:
                self._close_connection(conn)

    def list_verifications(self, limit: int = 50, domain: Optional[str] = None, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Queries verification records with optional filters."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                query = "SELECT * FROM verifications WHERE 1=1"
                params: List[Any] = []
                if domain:
                    query += " AND domain = ?"
                    params.append(domain)
                if status:
                    query += " AND status = ?"
                    params.append(status)
                query += " ORDER BY created_at DESC LIMIT ?"
                params.append(limit)

                cur.execute(query, params)
                return [self._row_to_verification_dict(r) for r in cur.fetchall()]
            finally:
                self._close_connection(conn)

    def _row_to_verification_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "verification_id": row["verification_id"],
            "task_id": row["task_id"],
            "parent_task_id": row["parent_task_id"],
            "goal_id": row["goal_id"],
            "domain": row["domain"],
            "status": row["status"],
            "confidence": row["confidence"],
            "expected": json.loads(row["expected_state_json"] or "{}"),
            "actual": json.loads(row["actual_state_json"] or "{}"),
            "checks": json.loads(row["checks_json"] or "[]"),
            "evidence": json.loads(row["evidence_refs_json"] or "[]"),
            "conflicts": json.loads(row["conflicts_json"] or "[]"),
            "failures": json.loads(row["failures_json"] or "[]"),
            "recommended_action": row["recommended_action"],
            "duration_ms": row["duration_ms"],
            "verified_at": row["verified_at"],
            "timestamp": row["verified_at"],
            "created_at": row["created_at"],
        }

    # ── Evidence Storage ──────────────────────────────────────────

    def save_evidence(self, data: Dict[str, Any]) -> str:
        """Stores a concrete piece of evidence with cryptographic content digest and TTL."""
        with self._lock:
            conn = self._get_connection()
            try:
                ev_id = data.get("evidence_id") or f"ev_{uuid.uuid4().hex[:10]}"
                verif_id = data.get("verification_id", "")
                task_id = data.get("task_id", "")
                ev_type = data.get("evidence_type", "DIRECT_SYSTEM")
                source = _scrub_secrets(str(data.get("source", "")))
                raw_ref = _scrub_secrets(str(data.get("raw_reference", "")))
                digest = data.get("content_digest", "")
                summary = _scrub_secrets(str(data.get("scrubbed_summary", data.get("details", ""))))[:MAX_TEXT_CHARS]
                captured_at = float(data.get("captured_at", time.time()))
                ttl = float(data.get("ttl_seconds", 300.0))
                is_stale = 1 if (time.time() - captured_at) > ttl else 0
                meta_json = json.dumps(_scrub_dict(data.get("metadata", {})))

                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO evidence_records (
                        evidence_id, verification_id, task_id, evidence_type,
                        source, raw_reference, content_digest, scrubbed_summary,
                        captured_at, ttl_seconds, is_stale, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(evidence_id) DO UPDATE SET
                        scrubbed_summary = excluded.scrubbed_summary,
                        is_stale = excluded.is_stale;
                """, (
                    ev_id, verif_id, task_id, ev_type,
                    source, raw_ref, digest, summary,
                    captured_at, ttl, is_stale, meta_json
                ))
                conn.commit()
                return ev_id
            finally:
                self._close_connection(conn)

    def get_evidence_for_verification(self, verification_id: str) -> List[Dict[str, Any]]:
        """Fetches all evidence items associated with a verification."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT * FROM evidence_records WHERE verification_id = ? ORDER BY captured_at ASC", (verification_id,))
                results = []
                now = time.time()
                for r in cur.fetchall():
                    captured = r["captured_at"]
                    ttl = r["ttl_seconds"]
                    is_stale = 1 if (now - captured) > ttl else r["is_stale"]
                    results.append({
                        "evidence_id": r["evidence_id"],
                        "verification_id": r["verification_id"],
                        "task_id": r["task_id"],
                        "evidence_type": r["evidence_type"],
                        "source": r["source"],
                        "raw_reference": r["raw_reference"],
                        "content_digest": r["content_digest"],
                        "summary": r["scrubbed_summary"],
                        "captured_at": captured,
                        "ttl_seconds": ttl,
                        "is_stale": bool(is_stale),
                        "metadata": json.loads(r["metadata_json"] or "{}"),
                    })
                return results
            finally:
                self._close_connection(conn)

    # ── Acceptance Criteria ───────────────────────────────────────

    def save_acceptance_criteria(self, task_id: str, domain: str, criteria: List[Dict[str, Any]]) -> None:
        """Stores defined acceptance criteria for a task."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                for c in criteria:
                    cid = c.get("criterion_id") or f"crit_{uuid.uuid4().hex[:8]}"
                    cur.execute("""
                        INSERT INTO acceptance_criteria (
                            criterion_id, task_id, domain, name, expression,
                            is_mandatory, status, weight, details, evaluated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(criterion_id) DO UPDATE SET
                            status = excluded.status,
                            details = excluded.details,
                            evaluated_at = excluded.evaluated_at;
                    """, (
                        cid, task_id, domain, c.get("name", "criterion"),
                        c.get("expression", ""), 1 if c.get("is_mandatory", True) else 0,
                        c.get("status", "PENDING"), float(c.get("weight", 1.0)),
                        _scrub_secrets(str(c.get("details", ""))), c.get("evaluated_at")
                    ))
                conn.commit()
            finally:
                self._close_connection(conn)

    def get_acceptance_criteria(self, task_id: str) -> List[Dict[str, Any]]:
        """Retrieves all acceptance criteria for a given task ID."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT * FROM acceptance_criteria WHERE task_id = ?", (task_id,))
                return [
                    {
                        "criterion_id": r["criterion_id"],
                        "task_id": r["task_id"],
                        "domain": r["domain"],
                        "name": r["name"],
                        "expression": r["expression"],
                        "is_mandatory": bool(r["is_mandatory"]),
                        "status": r["status"],
                        "weight": r["weight"],
                        "details": r["details"],
                        "evaluated_at": r["evaluated_at"],
                    }
                    for r in cur.fetchall()
                ]
            finally:
                self._close_connection(conn)

    # ── Baselines & Regression ────────────────────────────────────

    def save_baseline(self, scope: str, baseline_key: str, value: Any) -> None:
        """Stores a known-good baseline snapshot (file hash, port list, latency, etc.)."""
        with self._lock:
            conn = self._get_connection()
            try:
                now = time.time()
                val_json = json.dumps(_scrub_dict(value))
                bid = f"base_{uuid.uuid4().hex[:8]}"
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO baselines (baseline_id, scope, baseline_key, baseline_value_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(scope, baseline_key) DO UPDATE SET
                        baseline_value_json = excluded.baseline_value_json,
                        updated_at = excluded.updated_at;
                """, (bid, scope, baseline_key, val_json, now, now))
                conn.commit()
            finally:
                self._close_connection(conn)

    def get_baseline(self, scope: str, baseline_key: str) -> Optional[Any]:
        """Retrieves a baseline value by scope and key."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT baseline_value_json FROM baselines WHERE scope = ? AND baseline_key = ?", (scope, baseline_key))
                row = cur.fetchone()
                if row and row["baseline_value_json"]:
                    return json.loads(row["baseline_value_json"])
                return None
            finally:
                self._close_connection(conn)

    # ── Verification Memory ───────────────────────────────────────

    def record_verification_memory(self, domain: str, pattern_type: str, signature: str, template: Dict[str, Any], success: bool = True) -> None:
        """Persists reusable verification patterns and adapts success rate."""
        with self._lock:
            conn = self._get_connection()
            try:
                now = time.time()
                cur = conn.cursor()
                cur.execute("SELECT pattern_id, success_rate, usage_count FROM verification_memory WHERE domain = ? AND signature = ?", (domain, signature))
                row = cur.fetchone()
                if row:
                    pid = row["pattern_id"]
                    cnt = row["usage_count"] + 1
                    old_rate = row["success_rate"]
                    new_rate = ((old_rate * (cnt - 1)) + (1.0 if success else 0.0)) / cnt
                    cur.execute("""
                        UPDATE verification_memory
                        SET success_rate = ?, usage_count = ?, updated_at = ?, template_json = ?
                        WHERE pattern_id = ?
                    """, (new_rate, cnt, now, json.dumps(_scrub_dict(template)), pid))
                else:
                    pid = f"pat_{uuid.uuid4().hex[:8]}"
                    cur.execute("""
                        INSERT INTO verification_memory (pattern_id, domain, pattern_type, signature, template_json, success_rate, usage_count, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                    """, (pid, domain, pattern_type, signature, json.dumps(_scrub_dict(template)), 1.0 if success else 0.0, now))
                conn.commit()
            finally:
                self._close_connection(conn)

    def query_verification_memory(self, domain: str, signature: Optional[str] = None) -> List[Dict[str, Any]]:
        """Queries reusable verification memory patterns."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if signature:
                    cur.execute("SELECT * FROM verification_memory WHERE domain = ? AND signature = ?", (domain, signature))
                else:
                    cur.execute("SELECT * FROM verification_memory WHERE domain = ? ORDER BY usage_count DESC LIMIT 20", (domain,))
                return [
                    {
                        "pattern_id": r["pattern_id"],
                        "domain": r["domain"],
                        "pattern_type": r["pattern_type"],
                        "signature": r["signature"],
                        "template": json.loads(r["template_json"] or "{}"),
                        "success_rate": r["success_rate"],
                        "usage_count": r["usage_count"],
                        "updated_at": r["updated_at"],
                    }
                    for r in cur.fetchall()
                ]
            finally:
                self._close_connection(conn)

    # ── Audit Log ─────────────────────────────────────────────────

    def log_audit(self, action: str, verification_id: Optional[str] = None, task_id: Optional[str] = None, details: Optional[Dict[str, Any]] = None) -> None:
        """Appends an immutable audit log entry."""
        with self._lock:
            conn = self._get_connection()
            try:
                lid = f"log_{uuid.uuid4().hex[:10]}"
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO audit_log (log_id, verification_id, task_id, action, details_json, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (lid, verification_id, task_id, action, json.dumps(_scrub_dict(details or {})), time.time()))
                conn.commit()
            finally:
                self._close_connection(conn)

    def clean_stale_evidence(self, max_age_seconds: float = 86400.0) -> int:
        """Removes expired evidence records older than max_age_seconds."""
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cutoff = time.time() - max_age_seconds
                cur.execute("DELETE FROM evidence_records WHERE captured_at < ?", (cutoff,))
                deleted = cur.rowcount
                conn.commit()
                return deleted
            finally:
                self._close_connection(conn)


_global_verification_db: Optional[TaskVerificationDB] = None
_global_db_lock = threading.Lock()


def get_task_verification_db(db_path: Optional[str] = None) -> TaskVerificationDB:
    """Returns the singleton or custom TaskVerificationDB instance."""
    global _global_verification_db
    with _global_db_lock:
        if db_path is not None and db_path != ":memory:":
            return TaskVerificationDB(db_path=db_path)
        if _global_verification_db is None or db_path == ":memory:":
            instance = TaskVerificationDB(db_path=db_path)
            if db_path != ":memory:":
                _global_verification_db = instance
            return instance
        return _global_verification_db
