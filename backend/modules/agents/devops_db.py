"""
NOVA DEVOPS / DEPLOYMENT AGENT — PERSISTENCE & TELEMETRY ENGINE
══════════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_devops_agent.db) with WAL mode.

Tables:
  devops_tasks          – Task lifecycle, objective, environment, target, provider, status, timestamps.
  deployments           – Deployment execution records, strategy, current step, start/end timestamps.
  releases              – Release tracking with semantic version, git commit, branch, build ID, is_current, is_known_good.
  builds                – Build operations, source commit, build type, exit code, duration, artifact ID, status.
  artifacts             – Provenance, artifact type, path/ref, SHA256 checksum, file size, physical verification.
  environments          – Environment profiles (LOCAL, DEV, TEST, STAGING, PRODUCTION), base URL, active release ID, lock status.
  services              – Service catalog (backend, frontend, worker, migration), ports, desired vs current version, health endpoints.
  health_checks         – Check logs (HTTP, TCP, process, container), status code, latency, health verdict.
  smoke_tests           – Minimum behavior test runs, expected vs actual values, evidence data, pass/fail status.
  rollback_records      – Rollback audit trail, target known-good release, reason, execution logs, verification status.
  config_drift_records  – Discrepancies between expected and actual config (missing keys, port mismatches, runtime drift).
  deployment_locks      – Fine-grained resource locks with TTL to prevent concurrent conflicting deployments.
  devops_memory         – Key-value memory for known-good releases, environment profiles, and recovery patterns.

Security & Safety:
  • Sensitive tokens, credentials, passwords, and private keys are scrubbed before storage.
  • Output strings are bounded to prevent memory bloating.
  • Thread-safe operations via dedicated lock and WAL mode.
"""

from __future__ import annotations

import os
import re
import time
import json
import sqlite3
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.devops_db")

DB_FILE_NAME        = "nova_devops_agent.db"
MAX_TEXT_CHARS      = 16_000   # Store at most 16 KB of scrubbed report/log text

_SECRET_PATTERNS = [
    re.compile(r"""(?i)(password|passwd|pwd|secret|api_?key|token|bearer|auth|private_?key)\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
    re.compile(r'\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----'),
    re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),
    re.compile(r'\b(?:\d{4}[ -]?){3}\d{4}\b'),
]

_SECRET_REPLS = [
    lambda m: f"{m.group(1)}=<REDACTED>",
    lambda m: "sk-<REDACTED>",
    lambda m: "[REDACTED_PRIVATE_KEY]",
    lambda m: "[REDACTED_SSN]",
    lambda m: "[REDACTED_CC]",
]


def _scrub_secrets(text: str) -> str:
    """Redact passwords, sensitive PII, API tokens, and private keys from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class DevOpsDB:
    """Thread-safe SQLite storage for Nova DevOps / Deployment Agent telemetry, releases, and deployments."""

    __test__ = False  # Avoid Pytest collecting this class as a test case

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._lock = threading.RLock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        if self.db_path == ":memory:":
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._mem_conn.row_factory = sqlite3.Row
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_conn()
            try:
                cursor = conn.cursor()

                # 1. DevOps Tasks
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS devops_tasks (
                    task_id             TEXT PRIMARY KEY,
                    goal_id             TEXT,
                    objective           TEXT NOT NULL,
                    environment         TEXT NOT NULL,
                    target              TEXT NOT NULL,
                    deployment_provider TEXT NOT NULL,
                    status              TEXT NOT NULL,
                    risk_level          TEXT DEFAULT 'MEDIUM',
                    priority            TEXT DEFAULT 'P1',
                    created_at          REAL NOT NULL,
                    updated_at          REAL NOT NULL,
                    completed_at        REAL,
                    final_verdict       TEXT,
                    summary_json        TEXT
                );
                """)

                # 2. Deployments
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS deployments (
                    deployment_id       TEXT PRIMARY KEY,
                    task_id             TEXT NOT NULL,
                    release_id          TEXT NOT NULL,
                    environment         TEXT NOT NULL,
                    target              TEXT NOT NULL,
                    strategy            TEXT NOT NULL,
                    status              TEXT NOT NULL,
                    current_step        TEXT,
                    started_at          REAL NOT NULL,
                    completed_at        REAL,
                    duration_ms         REAL,
                    is_verified         INTEGER DEFAULT 0,
                    error_message       TEXT,
                    metadata_json       TEXT,
                    FOREIGN KEY(task_id) REFERENCES devops_tasks(task_id) ON DELETE CASCADE
                );
                """)

                # 3. Releases
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS releases (
                    release_id          TEXT PRIMARY KEY,
                    version             TEXT NOT NULL,
                    commit_hash         TEXT NOT NULL,
                    branch              TEXT NOT NULL,
                    build_id            TEXT,
                    environment         TEXT NOT NULL,
                    created_at          REAL NOT NULL,
                    status              TEXT NOT NULL,
                    is_current          INTEGER DEFAULT 0,
                    is_known_good       INTEGER DEFAULT 0,
                    changelog           TEXT,
                    provenance_json     TEXT
                );
                """)

                # 4. Builds
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS builds (
                    build_id            TEXT PRIMARY KEY,
                    release_id          TEXT,
                    source_commit       TEXT NOT NULL,
                    build_type          TEXT NOT NULL,
                    exit_code           INTEGER,
                    duration_ms         REAL,
                    artifact_id         TEXT,
                    status              TEXT NOT NULL,
                    stdout_scrubbed     TEXT,
                    stderr_scrubbed     TEXT,
                    created_at          REAL NOT NULL
                );
                """)

                # 5. Artifacts
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id         TEXT PRIMARY KEY,
                    build_id            TEXT,
                    name                TEXT NOT NULL,
                    artifact_type       TEXT NOT NULL,
                    path_or_ref         TEXT NOT NULL,
                    sha256_hash         TEXT NOT NULL,
                    size_bytes          INTEGER NOT NULL,
                    verified            INTEGER DEFAULT 0,
                    created_at          REAL NOT NULL,
                    metadata_json       TEXT
                );
                """)

                # 6. Environments
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS environments (
                    env_id              TEXT PRIMARY KEY,
                    name                TEXT NOT NULL,
                    env_type            TEXT NOT NULL,
                    provider            TEXT NOT NULL,
                    region              TEXT DEFAULT 'local',
                    base_url            TEXT,
                    active_release_id   TEXT,
                    is_locked           INTEGER DEFAULT 0,
                    locked_by           TEXT,
                    updated_at          REAL NOT NULL,
                    config_json         TEXT
                );
                """)

                # 7. Services
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS services (
                    service_id          TEXT PRIMARY KEY,
                    env_id              TEXT NOT NULL,
                    name                TEXT NOT NULL,
                    service_type        TEXT NOT NULL,
                    current_version     TEXT,
                    desired_version     TEXT,
                    port                INTEGER,
                    status              TEXT NOT NULL,
                    health_endpoint     TEXT,
                    updated_at          REAL NOT NULL,
                    metadata_json       TEXT
                );
                """)

                # 8. Health Checks
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS health_checks (
                    check_id            TEXT PRIMARY KEY,
                    deployment_id       TEXT NOT NULL,
                    service_id          TEXT NOT NULL,
                    check_type          TEXT NOT NULL,
                    target              TEXT NOT NULL,
                    status_code         INTEGER,
                    is_healthy          INTEGER NOT NULL,
                    latency_ms          REAL,
                    checked_at          REAL NOT NULL,
                    details_json        TEXT,
                    FOREIGN KEY(deployment_id) REFERENCES deployments(deployment_id) ON DELETE CASCADE
                );
                """)

                # 9. Smoke Tests
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS smoke_tests (
                    test_id             TEXT PRIMARY KEY,
                    deployment_id       TEXT NOT NULL,
                    service_id          TEXT,
                    test_name           TEXT NOT NULL,
                    expected            TEXT,
                    actual              TEXT,
                    passed              INTEGER NOT NULL,
                    duration_ms         REAL,
                    evidence_json       TEXT,
                    executed_at         REAL NOT NULL,
                    FOREIGN KEY(deployment_id) REFERENCES deployments(deployment_id) ON DELETE CASCADE
                );
                """)

                # 10. Rollback Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS rollback_records (
                    rollback_id         TEXT PRIMARY KEY,
                    deployment_id       TEXT NOT NULL,
                    from_release_id     TEXT NOT NULL,
                    to_release_id       TEXT NOT NULL,
                    reason              TEXT NOT NULL,
                    executed_at         REAL NOT NULL,
                    verified            INTEGER DEFAULT 0,
                    status              TEXT NOT NULL,
                    logs_json           TEXT
                );
                """)

                # 11. Config Drift Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS config_drift_records (
                    drift_id            TEXT PRIMARY KEY,
                    env_id              TEXT NOT NULL,
                    key_name            TEXT NOT NULL,
                    expected_value      TEXT,
                    actual_value        TEXT,
                    severity            TEXT NOT NULL,
                    detected_at         REAL NOT NULL,
                    resolved            INTEGER DEFAULT 0
                );
                """)

                # 12. Deployment Locks
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS deployment_locks (
                    lock_key            TEXT PRIMARY KEY,
                    owner_id            TEXT NOT NULL,
                    acquired_at         REAL NOT NULL,
                    expires_at          REAL NOT NULL
                );
                """)

                # 13. DevOps Memory
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS devops_memory (
                    key                 TEXT PRIMARY KEY,
                    value_json          TEXT NOT NULL,
                    category            TEXT NOT NULL,
                    updated_at          REAL NOT NULL
                );
                """)

                # Indices for fast queries
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_deployments_task ON deployments(task_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_deployments_release ON deployments(release_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_releases_env ON releases(environment);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_artifacts_build ON artifacts(build_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_health_deployment ON health_checks(deployment_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_smoke_deployment ON smoke_tests(deployment_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_locks_expires ON deployment_locks(expires_at);")

                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────────
    # CRUD Methods
    # ─────────────────────────────────────────────────────────────────

    def record_task(
        self,
        task_id: str,
        goal_id: str,
        objective: str,
        environment: str,
        target: str,
        deployment_provider: str,
        status: str,
        risk_level: str = "MEDIUM",
        priority: str = "P1",
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO devops_tasks (
                    task_id, goal_id, objective, environment, target,
                    deployment_provider, status, risk_level, priority,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    status=excluded.status,
                    updated_at=excluded.updated_at
                """, (
                    task_id, goal_id, _scrub_secrets(objective)[:MAX_TEXT_CHARS],
                    environment, target, deployment_provider, status, risk_level, priority,
                    now, now
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def update_task_status(
        self,
        task_id: str,
        status: str,
        final_verdict: Optional[str] = None,
        summary: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                completed_at = now if status in ("SUCCEEDED", "FAILED", "ROLLED_BACK", "CANCELLED", "TIMED_OUT") else None
                conn.execute("""
                UPDATE devops_tasks
                SET status=?, final_verdict=COALESCE(?, final_verdict),
                    summary_json=COALESCE(?, summary_json),
                    completed_at=COALESCE(?, completed_at),
                    updated_at=?
                WHERE task_id=?
                """, (
                    status, final_verdict,
                    _scrub_secrets(json.dumps(summary)) if summary else None,
                    completed_at, now, task_id
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("SELECT * FROM devops_tasks WHERE task_id=?", (task_id,))
                row = cur.fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_deployment(
        self,
        deployment_id: str,
        task_id: str,
        release_id: str,
        environment: str,
        target: str,
        strategy: str,
        status: str,
        current_step: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO deployments (
                    deployment_id, task_id, release_id, environment, target,
                    strategy, status, current_step, started_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(deployment_id) DO UPDATE SET
                    status=excluded.status,
                    current_step=excluded.current_step,
                    metadata_json=excluded.metadata_json
                """, (
                    deployment_id, task_id, release_id, environment, target,
                    strategy, status, current_step, now,
                    _scrub_secrets(json.dumps(metadata or {}))
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def update_deployment(
        self,
        deployment_id: str,
        status: str,
        current_step: Optional[str] = None,
        is_verified: bool = False,
        error_message: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("SELECT started_at FROM deployments WHERE deployment_id=?", (deployment_id,))
                row = cur.fetchone()
                duration_ms = (now - row["started_at"]) * 1000 if row and row["started_at"] else None
                conn.execute("""
                UPDATE deployments
                SET status=?, current_step=COALESCE(?, current_step),
                    is_verified=?, error_message=?,
                    completed_at=?, duration_ms=?
                WHERE deployment_id=?
                """, (
                    status, current_step, 1 if is_verified else 0,
                    _scrub_secrets(error_message or "") if error_message else None,
                    now, duration_ms, deployment_id
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_deployment(self, deployment_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("SELECT * FROM deployments WHERE deployment_id=?", (deployment_id,))
                row = cur.fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_release(
        self,
        release_id: str,
        version: str,
        commit_hash: str,
        branch: str,
        environment: str,
        build_id: Optional[str] = None,
        status: str = "PREPARED",
        is_current: bool = False,
        is_known_good: bool = False,
        changelog: Optional[str] = None,
        provenance: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                if is_current:
                    # unset other current releases for this environment
                    conn.execute("UPDATE releases SET is_current=0 WHERE environment=?", (environment,))

                conn.execute("""
                INSERT INTO releases (
                    release_id, version, commit_hash, branch, build_id,
                    environment, created_at, status, is_current, is_known_good,
                    changelog, provenance_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(release_id) DO UPDATE SET
                    status=excluded.status,
                    is_current=excluded.is_current,
                    is_known_good=excluded.is_known_good
                """, (
                    release_id, version, commit_hash, branch, build_id,
                    environment, now, status, 1 if is_current else 0, 1 if is_known_good else 0,
                    _scrub_secrets(changelog or "")[:MAX_TEXT_CHARS],
                    _scrub_secrets(json.dumps(provenance or {}))
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def mark_release_known_good(self, release_id: str, is_known_good: bool = True) -> None:
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("UPDATE releases SET is_known_good=? WHERE release_id=?", (1 if is_known_good else 0, release_id))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_latest_known_good_release(self, environment: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("""
                SELECT * FROM releases
                WHERE environment=? AND is_known_good=1
                ORDER BY created_at DESC LIMIT 1
                """, (environment,))
                row = cur.fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_build(
        self,
        build_id: str,
        source_commit: str,
        build_type: str,
        exit_code: int,
        duration_ms: float,
        status: str,
        release_id: Optional[str] = None,
        artifact_id: Optional[str] = None,
        stdout: Optional[str] = None,
        stderr: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO builds (
                    build_id, release_id, source_commit, build_type,
                    exit_code, duration_ms, artifact_id, status,
                    stdout_scrubbed, stderr_scrubbed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(build_id) DO UPDATE SET
                    exit_code=excluded.exit_code,
                    duration_ms=excluded.duration_ms,
                    artifact_id=excluded.artifact_id,
                    status=excluded.status
                """, (
                    build_id, release_id, source_commit, build_type,
                    exit_code, duration_ms, artifact_id, status,
                    _scrub_secrets(stdout or "")[:MAX_TEXT_CHARS],
                    _scrub_secrets(stderr or "")[:MAX_TEXT_CHARS],
                    now
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_artifact(
        self,
        artifact_id: str,
        name: str,
        artifact_type: str,
        path_or_ref: str,
        sha256_hash: str,
        size_bytes: int,
        build_id: Optional[str] = None,
        verified: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO artifacts (
                    artifact_id, build_id, name, artifact_type,
                    path_or_ref, sha256_hash, size_bytes, verified,
                    created_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id) DO UPDATE SET
                    verified=excluded.verified,
                    sha256_hash=excluded.sha256_hash,
                    size_bytes=excluded.size_bytes
                """, (
                    artifact_id, build_id, name, artifact_type,
                    path_or_ref, sha256_hash, size_bytes, 1 if verified else 0,
                    now, _scrub_secrets(json.dumps(metadata or {}))
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_artifact(self, artifact_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))
                row = cur.fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_health_check(
        self,
        check_id: str,
        deployment_id: str,
        service_id: str,
        check_type: str,
        target: str,
        is_healthy: bool,
        status_code: Optional[int] = None,
        latency_ms: Optional[float] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO health_checks (
                    check_id, deployment_id, service_id, check_type,
                    target, status_code, is_healthy, latency_ms,
                    checked_at, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    check_id, deployment_id, service_id, check_type,
                    target, status_code, 1 if is_healthy else 0, latency_ms,
                    now, _scrub_secrets(json.dumps(details or {}))
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_smoke_test(
        self,
        test_id: str,
        deployment_id: str,
        test_name: str,
        passed: bool,
        service_id: Optional[str] = None,
        expected: Optional[str] = None,
        actual: Optional[str] = None,
        duration_ms: Optional[float] = None,
        evidence: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO smoke_tests (
                    test_id, deployment_id, service_id, test_name,
                    expected, actual, passed, duration_ms, evidence_json, executed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    test_id, deployment_id, service_id, test_name,
                    _scrub_secrets(expected or "")[:MAX_TEXT_CHARS],
                    _scrub_secrets(actual or "")[:MAX_TEXT_CHARS],
                    1 if passed else 0, duration_ms,
                    _scrub_secrets(json.dumps(evidence or {})), now
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_rollback(
        self,
        rollback_id: str,
        deployment_id: str,
        from_release_id: str,
        to_release_id: str,
        reason: str,
        verified: bool = False,
        status: str = "EXECUTED",
        logs: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO rollback_records (
                    rollback_id, deployment_id, from_release_id, to_release_id,
                    reason, executed_at, verified, status, logs_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    rollback_id, deployment_id, from_release_id, to_release_id,
                    _scrub_secrets(reason)[:MAX_TEXT_CHARS], now, 1 if verified else 0,
                    status, _scrub_secrets(json.dumps(logs or {}))
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_config_drift(
        self,
        drift_id: str,
        env_id: str,
        key_name: str,
        expected_value: Optional[str],
        actual_value: Optional[str],
        severity: str = "HIGH",
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO config_drift_records (
                    drift_id, env_id, key_name, expected_value, actual_value,
                    severity, detected_at, resolved
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """, (
                    drift_id, env_id, key_name,
                    _scrub_secrets(expected_value or "")[:MAX_TEXT_CHARS],
                    _scrub_secrets(actual_value or "")[:MAX_TEXT_CHARS],
                    severity, now
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────────
    # Resource Locks with TTL
    # ─────────────────────────────────────────────────────────────────

    def acquire_lock(self, lock_key: str, owner_id: str, ttl_seconds: float = 60.0) -> bool:
        now = time.time()
        expires_at = now + ttl_seconds
        with self._lock:
            conn = self._get_conn()
            try:
                # Clean up expired locks first
                conn.execute("DELETE FROM deployment_locks WHERE expires_at < ?", (now,))
                # Check if currently held
                cur = conn.execute("SELECT owner_id, expires_at FROM deployment_locks WHERE lock_key=?", (lock_key,))
                row = cur.fetchone()
                if row:
                    if row["owner_id"] == owner_id:
                        # renew lock
                        conn.execute("UPDATE deployment_locks SET expires_at=? WHERE lock_key=?", (expires_at, lock_key))
                        conn.commit()
                        return True
                    return False  # Held by someone else

                conn.execute("""
                INSERT INTO deployment_locks (lock_key, owner_id, acquired_at, expires_at)
                VALUES (?, ?, ?, ?)
                """, (lock_key, owner_id, now, expires_at))
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False
            finally:
                if self._mem_conn is None:
                    conn.close()

    def release_lock(self, lock_key: str, owner_id: str) -> bool:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("DELETE FROM deployment_locks WHERE lock_key=? AND owner_id=?", (lock_key, owner_id))
                conn.commit()
                return cur.rowcount > 0
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────────
    # DevOps Memory Store
    # ─────────────────────────────────────────────────────────────────

    def store_memory(self, key: str, value: Any, category: str = "general") -> None:
        now = time.time()
        val_str = _scrub_secrets(json.dumps(value))
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO devops_memory (key, value_json, category, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json=excluded.value_json,
                    category=excluded.category,
                    updated_at=excluded.updated_at
                """, (key, val_str, category, now))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_memory(self, key: str) -> Optional[Any]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("SELECT value_json FROM devops_memory WHERE key=?", (key,))
                row = cur.fetchone()
                if row:
                    return json.loads(row["value_json"])
                return None
            finally:
                if self._mem_conn is None:
                    conn.close()


_DEV_OPS_DB_SINGLETON: Optional[DevOpsDB] = None
_DEV_OPS_DB_LOCK = threading.Lock()


def get_devops_db(db_path: Optional[str] = None) -> DevOpsDB:
    global _DEV_OPS_DB_SINGLETON
    with _DEV_OPS_DB_LOCK:
        if _DEV_OPS_DB_SINGLETON is None or db_path is not None:
            db = DevOpsDB(db_path)
            if db_path is None:
                _DEV_OPS_DB_SINGLETON = db
            return db
        return _DEV_OPS_DB_SINGLETON
