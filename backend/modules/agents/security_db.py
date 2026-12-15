"""
NOVA SECURITY AGENT PERSISTENCE LAYER — Phase 4 Specialist #15
══════════════════════════════════════════════════════════════
Dedicated SQLite database (nova_security_agent.db) storing security tasks,
events, policies, threats, assessments, authorizations, incidents, baseline,
drift, detected secrets, immutable audit logs, checkpoints, and security memory.

Thread-safe, WAL-enabled, parameterized, secret-scrubbed persistence.
"""

from __future__ import annotations

import os
import re
import json
import time
import uuid
import sqlite3
import logging
import hashlib
import threading
from typing import Any, Dict, List, Optional, Set, Tuple, Union

logger = logging.getLogger("nova.security_db")

# Default database file in backend root or custom path
DEFAULT_DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "nova_security_agent.db"))
if os.environ.get("NOVA_USER_DATA"):
    DEFAULT_DB_PATH = os.path.join(os.environ["NOVA_USER_DATA"], os.path.basename(DEFAULT_DB_PATH))

_SECRET_PATTERNS = [
    re.compile(r"""(?i)["']?(password|passwd|pwd|secret|api_?key|token|bearer|auth|private_?key)["']?\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
    re.compile(r'(?i)\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'(?i)-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----'),
    re.compile(r'(?i)\b(?:otp|code|pin|verification\s*code)\b(?:\s+(?:is|:|:=|=)|\s*[:=])?\s*([0-9]{4,8})\b'),
]

_SECRET_REPLS = [
    lambda m: f"{m.group(1)}=[REDACTED_API_KEY]" if ("api" in m.group(1).lower() or "key" in m.group(1).lower()) else f"{m.group(1)}=<REDACTED>",
    lambda m: "[REDACTED_API_KEY]",
    lambda m: "[REDACTED_PRIVATE_KEY]",
    lambda m: "OTP:<REDACTED>",
]


def _scrub_secrets(text: str) -> str:
    """Redact passwords, sensitive PII, API tokens, and private keys from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _scrub_dict(obj: Any) -> Any:
    """Recursively scrub sensitive keys and text inside dictionaries and lists."""
    if isinstance(obj, dict):
        return {
            k: "<REDACTED>" if any(s in k.lower() for s in ["secret", "api_key", "password", "token", "auth", "private_key"]) else _scrub_dict(v)
            for k, v in obj.items()
        }
    elif isinstance(obj, list):
        return [_scrub_dict(x) for x in obj]
    elif isinstance(obj, str):
        return _scrub_secrets(obj)
    return obj


class SecurityDB:
    """Thread-safe SQLite storage for the Nova Security Specialist Agent."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DEFAULT_DB_PATH
        self._lock = threading.RLock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        if self.db_path == ":memory:":
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._mem_conn.row_factory = sqlite3.Row
            self._mem_conn.execute("PRAGMA foreign_keys=ON;")
        self._init_db()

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
                # 1. security_tasks
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_tasks (
                        task_id TEXT PRIMARY KEY,
                        parent_task_id TEXT,
                        objective TEXT,
                        user_goal TEXT,
                        risk_level TEXT DEFAULT 'LOW',
                        decision TEXT DEFAULT 'ALLOW',
                        status TEXT DEFAULT 'PENDING',
                        findings TEXT,
                        result TEXT,
                        created_at REAL,
                        updated_at REAL
                    );
                """)

                # 2. security_events
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_events (
                        event_id TEXT PRIMARY KEY,
                        task_id TEXT,
                        agent_id TEXT,
                        event_type TEXT,
                        risk_level TEXT,
                        decision TEXT,
                        details TEXT,
                        timestamp REAL
                    );
                """)

                # 3. security_policies
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_policies (
                        policy_id TEXT PRIMARY KEY,
                        policy_name TEXT UNIQUE,
                        category TEXT,
                        rule_definition TEXT,
                        action TEXT,
                        is_active INTEGER DEFAULT 1,
                        created_at REAL
                    );
                """)

                # 4. security_threats
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_threats (
                        threat_id TEXT PRIMARY KEY,
                        task_id TEXT,
                        threat_type TEXT,
                        severity TEXT,
                        source TEXT,
                        target TEXT,
                        details TEXT,
                        mitigated INTEGER DEFAULT 0,
                        created_at REAL
                    );
                """)

                # 5. security_assessments
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_assessments (
                        assessment_id TEXT PRIMARY KEY,
                        target TEXT,
                        scope TEXT,
                        findings TEXT,
                        risk_score REAL,
                        overall_status TEXT,
                        created_at REAL
                    );
                """)

                # 6. security_authorizations
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_authorizations (
                        auth_id TEXT PRIMARY KEY,
                        task_id TEXT,
                        action_type TEXT,
                        target TEXT,
                        authorized_by TEXT,
                        granted_at REAL,
                        expires_at REAL,
                        is_revoked INTEGER DEFAULT 0
                    );
                """)

                # 7. security_incidents
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_incidents (
                        incident_id TEXT PRIMARY KEY,
                        severity TEXT,
                        title TEXT,
                        description TEXT,
                        containment_action TEXT,
                        status TEXT,
                        created_at REAL,
                        resolved_at REAL
                    );
                """)

                # 8. security_baseline
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_baseline (
                        baseline_id TEXT PRIMARY KEY,
                        item_type TEXT,
                        item_name TEXT,
                        expected_value TEXT,
                        hash_value TEXT,
                        version TEXT,
                        recorded_at REAL
                    );
                """)

                # 9. security_drift
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_drift (
                        drift_id TEXT PRIMARY KEY,
                        baseline_id TEXT,
                        item_name TEXT,
                        observed_value TEXT,
                        expected_value TEXT,
                        severity TEXT,
                        detected_at REAL
                    );
                """)

                # 10. secret_detections
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS secret_detections (
                        detection_id TEXT PRIMARY KEY,
                        task_id TEXT,
                        secret_type TEXT,
                        file_or_source TEXT,
                        line_number INTEGER,
                        redacted_preview TEXT,
                        detected_at REAL
                    );
                """)

                # 11. audit_logs (Tamper-resistant append-only)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS audit_logs (
                        log_id TEXT PRIMARY KEY,
                        task_id TEXT,
                        event_type TEXT,
                        actor TEXT,
                        action TEXT,
                        target TEXT,
                        result TEXT,
                        entry_hash TEXT,
                        timestamp REAL
                    );
                """)

                # 12. security_checkpoints
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_checkpoints (
                        checkpoint_id TEXT PRIMARY KEY,
                        task_id TEXT,
                        phase TEXT,
                        state_json TEXT,
                        created_at REAL
                    );
                """)

                # 13. security_memory
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS security_memory (
                        key TEXT PRIMARY KEY,
                        category TEXT,
                        value_json TEXT,
                        confidence REAL,
                        updated_at REAL
                    );
                """)

                conn.commit()
            finally:
                self._close_connection(conn)

    def list_tables(self) -> List[str]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
                return [row["name"] for row in cur.fetchall()]
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Task Management
    # ─────────────────────────────────────────────────────────────────────────

    def save_task(
        self,
        task_id: str,
        objective: str,
        user_goal: Optional[str] = None,
        parent_task_id: Optional[str] = None,
        risk_level: str = "LOW",
        decision: str = "ALLOW",
        status: str = "PENDING",
        findings: Optional[List[Any]] = None,
        result: Optional[Dict[str, Any]] = None,
    ) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                now = time.time()
                scrubbed_obj = _scrub_secrets(objective)
                scrubbed_goal = _scrub_secrets(user_goal or objective)
                findings_json = json.dumps(_scrub_dict(findings or []))
                result_json = json.dumps(_scrub_dict(result or {})) if result else None

                cur.execute("""
                    INSERT INTO security_tasks (
                        task_id, parent_task_id, objective, user_goal,
                        risk_level, decision, status, findings, result,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        parent_task_id=COALESCE(excluded.parent_task_id, security_tasks.parent_task_id),
                        objective=excluded.objective,
                        user_goal=excluded.user_goal,
                        risk_level=excluded.risk_level,
                        decision=excluded.decision,
                        status=excluded.status,
                        findings=COALESCE(excluded.findings, security_tasks.findings),
                        result=COALESCE(excluded.result, security_tasks.result),
                        updated_at=excluded.updated_at
                """, (
                    task_id, parent_task_id, scrubbed_obj, scrubbed_goal,
                    risk_level, decision, status, findings_json, result_json,
                    now, now
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"Error saving security task {task_id}: {e}")
                return False
            finally:
                self._close_connection(conn)

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT * FROM security_tasks WHERE task_id=?", (task_id,))
                row = cur.fetchone()
                if not row:
                    return None
                d = dict(row)
                d["findings"] = json.loads(d["findings"]) if d["findings"] else []
                d["result"] = json.loads(d["result"]) if d["result"] else {}
                return d
            finally:
                self._close_connection(conn)

    def update_task_status(
        self,
        task_id: str,
        status: str,
        decision: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
    ) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                now = time.time()
                res_json = json.dumps(_scrub_dict(result)) if result else None
                if decision:
                    cur.execute("""
                        UPDATE security_tasks
                        SET status=?, decision=?, result=COALESCE(?, result), updated_at=?
                        WHERE task_id=?
                    """, (status, decision, res_json, now, task_id))
                else:
                    cur.execute("""
                        UPDATE security_tasks
                        SET status=?, result=COALESCE(?, result), updated_at=?
                        WHERE task_id=?
                    """, (status, res_json, now, task_id))
                conn.commit()
                return cur.rowcount > 0
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Security Events & Audit Logs
    # ─────────────────────────────────────────────────────────────────────────

    def record_event(
        self,
        event_type: str,
        task_id: Optional[str] = None,
        agent_id: str = "security_agent",
        risk_level: str = "LOW",
        decision: str = "ALLOW",
        details: Optional[Dict[str, Any]] = None,
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                event_id = f"evt_{uuid.uuid4().hex[:10]}"
                now = time.time()
                clean_details = json.dumps(_scrub_dict(details or {}))

                cur.execute("""
                    INSERT INTO security_events (
                        event_id, task_id, agent_id, event_type,
                        risk_level, decision, details, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (event_id, task_id, agent_id, event_type, risk_level, decision, clean_details, now))
                conn.commit()
                return event_id
            finally:
                self._close_connection(conn)

    def get_events_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT * FROM security_events WHERE task_id=? ORDER BY timestamp ASC", (task_id,))
                rows = cur.fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    d["details"] = json.loads(d["details"]) if d["details"] else {}
                    out.append(d)
                return out
            finally:
                self._close_connection(conn)

    def log_audit(
        self,
        task_id: str,
        event_type: str,
        actor: str,
        action: str,
        target: str,
        result: str,
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                log_id = f"aud_{uuid.uuid4().hex[:10]}"
                now = time.time()
                raw_payload = f"{log_id}:{task_id}:{event_type}:{actor}:{action}:{target}:{result}:{now}"
                entry_hash = hashlib.sha256(raw_payload.encode("utf-8")).hexdigest()

                cur.execute("""
                    INSERT INTO audit_logs (
                        log_id, task_id, event_type, actor, action,
                        target, result, entry_hash, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (log_id, task_id, event_type, actor, _scrub_secrets(action), _scrub_secrets(target), result, entry_hash, now))
                conn.commit()
                return log_id
            finally:
                self._close_connection(conn)

    def get_audit_logs(self, task_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if task_id:
                    cur.execute("SELECT * FROM audit_logs WHERE task_id=? ORDER BY timestamp DESC LIMIT ?", (task_id, limit))
                else:
                    cur.execute("SELECT * FROM audit_logs ORDER BY timestamp DESC LIMIT ?", (limit,))
                return [dict(r) for r in cur.fetchall()]
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Threats & Incidents
    # ─────────────────────────────────────────────────────────────────────────

    def record_threat(
        self,
        threat_type: str,
        severity: str,
        source: str,
        target: str,
        details: Dict[str, Any],
        task_id: Optional[str] = None,
        mitigated: bool = False,
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                threat_id = f"th_{uuid.uuid4().hex[:8]}"
                now = time.time()
                details_json = json.dumps(_scrub_dict(details))

                cur.execute("""
                    INSERT INTO security_threats (
                        threat_id, task_id, threat_type, severity,
                        source, target, details, mitigated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (threat_id, task_id, threat_type, severity, _scrub_secrets(source), _scrub_secrets(target), details_json, 1 if mitigated else 0, now))
                conn.commit()
                return threat_id
            finally:
                self._close_connection(conn)

    def get_threats(self, task_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if task_id:
                    cur.execute("SELECT * FROM security_threats WHERE task_id=? ORDER BY created_at DESC", (task_id,))
                else:
                    cur.execute("SELECT * FROM security_threats ORDER BY created_at DESC")
                out = []
                for r in cur.fetchall():
                    d = dict(r)
                    d["details"] = json.loads(d["details"]) if d["details"] else {}
                    d["mitigated"] = bool(d["mitigated"])
                    out.append(d)
                return out
            finally:
                self._close_connection(conn)

    def record_incident(
        self,
        severity: str,
        title: str,
        description: str,
        containment_action: str,
        status: str = "OPEN",
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                inc_id = f"inc_{uuid.uuid4().hex[:8]}"
                now = time.time()
                cur.execute("""
                    INSERT INTO security_incidents (
                        incident_id, severity, title, description,
                        containment_action, status, created_at, resolved_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (inc_id, severity, _scrub_secrets(title), _scrub_secrets(description), _scrub_secrets(containment_action), status, now, None))
                conn.commit()
                return inc_id
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Secret Detections
    # ─────────────────────────────────────────────────────────────────────────

    def record_secret_detection(
        self,
        secret_type: str,
        file_or_source: str,
        line_number: int,
        redacted_preview: str,
        task_id: Optional[str] = None,
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                det_id = f"sec_det_{uuid.uuid4().hex[:8]}"
                now = time.time()
                cur.execute("""
                    INSERT INTO secret_detections (
                        detection_id, task_id, secret_type, file_or_source,
                        line_number, redacted_preview, detected_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (det_id, task_id, secret_type, _scrub_secrets(file_or_source), line_number, _scrub_secrets(redacted_preview), now))
                conn.commit()
                return det_id
            finally:
                self._close_connection(conn)

    def get_secret_detections(self, task_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if task_id:
                    cur.execute("SELECT * FROM secret_detections WHERE task_id=? ORDER BY detected_at DESC", (task_id,))
                else:
                    cur.execute("SELECT * FROM secret_detections ORDER BY detected_at DESC")
                return [dict(r) for r in cur.fetchall()]
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Policies & Authorizations
    # ─────────────────────────────────────────────────────────────────────────

    def set_policy(
        self,
        policy_name: str,
        category: str,
        rule_definition: Dict[str, Any],
        action: str = "BLOCK",
        is_active: bool = True,
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                pol_id = f"pol_{uuid.uuid4().hex[:6]}"
                now = time.time()
                rule_json = json.dumps(_scrub_dict(rule_definition))
                cur.execute("""
                    INSERT INTO security_policies (
                        policy_id, policy_name, category, rule_definition,
                        action, is_active, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(policy_name) DO UPDATE SET
                        category=excluded.category,
                        rule_definition=excluded.rule_definition,
                        action=excluded.action,
                        is_active=excluded.is_active
                """, (pol_id, policy_name, category, rule_json, action, 1 if is_active else 0, now))
                conn.commit()
                return pol_id
            finally:
                self._close_connection(conn)

    def grant_authorization(
        self,
        action_type: str,
        target: str,
        authorized_by: str = "USER",
        task_id: Optional[str] = None,
        duration_seconds: float = 3600.0,
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                auth_id = f"auth_{uuid.uuid4().hex[:8]}"
                now = time.time()
                expires_at = now + duration_seconds
                cur.execute("""
                    INSERT INTO security_authorizations (
                        auth_id, task_id, action_type, target,
                        authorized_by, granted_at, expires_at, is_revoked
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (auth_id, task_id, action_type, _scrub_secrets(target), authorized_by, now, expires_at, 0))
                conn.commit()
                return auth_id
            finally:
                self._close_connection(conn)

    def is_authorized(self, action_type: str, target: str) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                now = time.time()
                cur.execute("""
                    SELECT auth_id FROM security_authorizations
                    WHERE action_type=? AND target=? AND is_revoked=0 AND expires_at > ?
                    ORDER BY granted_at DESC LIMIT 1
                """, (action_type, _scrub_secrets(target), now))
                return cur.fetchone() is not None
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Baseline & Drift
    # ─────────────────────────────────────────────────────────────────────────

    def record_baseline(
        self,
        item_type: str,
        item_name: str,
        expected_value: str,
        hash_value: Optional[str] = None,
        version: str = "1.0",
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                base_id = f"base_{uuid.uuid4().hex[:6]}"
                now = time.time()
                cur.execute("""
                    INSERT INTO security_baseline (
                        baseline_id, item_type, item_name, expected_value,
                        hash_value, version, recorded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (base_id, item_type, item_name, expected_value, hash_value, version, now))
                conn.commit()
                return base_id
            finally:
                self._close_connection(conn)

    def record_drift(
        self,
        baseline_id: str,
        item_name: str,
        observed_value: str,
        expected_value: str,
        severity: str = "MEDIUM",
    ) -> str:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                drift_id = f"drift_{uuid.uuid4().hex[:6]}"
                now = time.time()
                cur.execute("""
                    INSERT INTO security_drift (
                        drift_id, baseline_id, item_name, observed_value,
                        expected_value, severity, detected_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (drift_id, baseline_id, item_name, observed_value, expected_value, severity, now))
                conn.commit()
                return drift_id
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Checkpoints (Pause / Resume / Cancel)
    # ─────────────────────────────────────────────────────────────────────────

    def save_checkpoint(
        self,
        task_id: str,
        phase: str,
        state: Dict[str, Any],
        step_name: Optional[str] = None,
        completed_steps: Optional[List[str]] = None,
        current_state: Optional[Dict[str, Any]] = None,
        remaining_steps: Optional[List[str]] = None,
    ) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                checkpoint_id = f"chk_{task_id}_{uuid.uuid4().hex[:6]}"
                now = time.time()
                effective_phase = step_name or phase
                effective_state = current_state if current_state is not None else state
                if completed_steps is not None or remaining_steps is not None:
                    effective_state = dict(effective_state)
                    if completed_steps is not None:
                        effective_state["completed_steps"] = completed_steps
                    if remaining_steps is not None:
                        effective_state["remaining_steps"] = remaining_steps

                state_json = json.dumps(_scrub_dict(effective_state))
                cur.execute("""
                    INSERT INTO security_checkpoints (
                        checkpoint_id, task_id, phase, state_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                """, (checkpoint_id, task_id, effective_phase, state_json, now))
                conn.commit()
                return True
            except Exception as e:
                logger.error(f"Error saving security checkpoint {task_id}: {e}")
                return False
            finally:
                self._close_connection(conn)

    def get_checkpoint(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT * FROM security_checkpoints
                    WHERE task_id=?
                    ORDER BY created_at DESC LIMIT 1
                """, (task_id,))
                row = cur.fetchone()
                if not row:
                    return None
                d = dict(row)
                d["state"] = json.loads(d["state_json"]) if d["state_json"] else {}
                return d
            finally:
                self._close_connection(conn)

    # ─────────────────────────────────────────────────────────────────────────
    # Security Memory (Knowledge & Rules, NO Secrets)
    # ─────────────────────────────────────────────────────────────────────────

    def set_memory(self, key: str, value: Any, category: str = "RULE", confidence: float = 1.0) -> bool:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                now = time.time()
                val_json = json.dumps(_scrub_dict(value))
                cur.execute("""
                    INSERT INTO security_memory (key, category, value_json, confidence, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        category=excluded.category,
                        value_json=excluded.value_json,
                        confidence=excluded.confidence,
                        updated_at=excluded.updated_at
                """, (key, category, val_json, confidence, now))
                conn.commit()
                return True
            finally:
                self._close_connection(conn)

    def get_memory(self, key: str) -> Optional[Any]:
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT value_json FROM security_memory WHERE key=?", (key,))
                row = cur.fetchone()
                if not row:
                    return None
                return json.loads(row["value_json"])
            finally:
                self._close_connection(conn)


# Singleton accessor
_GLOBAL_SECURITY_DB: Optional[SecurityDB] = None
_DB_LOCK = threading.Lock()


def get_security_db(db_path: Optional[str] = None) -> SecurityDB:
    global _GLOBAL_SECURITY_DB
    with _DB_LOCK:
        if _GLOBAL_SECURITY_DB is None or (db_path and _GLOBAL_SECURITY_DB.db_path != db_path):
            _GLOBAL_SECURITY_DB = SecurityDB(db_path=db_path)
        return _GLOBAL_SECURITY_DB
