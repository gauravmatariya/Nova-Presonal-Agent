"""
NOVA DATABASE AGENT — PERSISTENCE & TELEMETRY ENGINE
════════════════════════════════════════════════════
Thread-safe SQLite database (nova_database_agent.db) with WAL mode.

Tables:
  db_tasks                – Task lifecycle, state transitions, progress, and outcomes.
  connections_metadata    – Database connections, environments, capabilities (credentials scrubbed).
  database_profiles       – Discovered database engines, versions, schemas, and metrics.
  schema_snapshots        – Structured schema models, tables, columns, indexes, constraints.
  query_history_metadata  – Query execution audit trail (hashes, duration, rows affected, scrubbed text).
  migration_history       – Migrations, steps, precheck results, backup IDs, status, rollback.
  backup_records          – Backup artifacts, format, file path, size bytes, verification.
  restore_records         – Restore audit trail, source backup ID, target database, verification.
  index_records           – Indexes discovered/created, tables/collections, columns, uniqueness.
  performance_records     – Baseline vs post-optimization timings, EXPLAIN plans, bottlenecks.
  integrity_records       – Data integrity findings, orphan records, null anomalies.
  schema_drift_records    – Differences between expected and actual schemas.
  resource_locks          – Database/table/migration resource locking with TTL.
  known_failures          – Error patterns and successful remediation mappings.
  agent_memory            – Operational knowledge and profiles (no raw secrets).

Security:
  • Raw credentials, passwords, auth tokens, certificates are scrubbed before storage.
  • Result sizes and text lengths are bounded to prevent memory bloating.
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

logger = logging.getLogger("nova.database_db")

DB_FILE_NAME        = "nova_database_agent.db"
MAX_QUERY_CHARS     = 16_000   # Store at most 16 KB of scrubbed query text
MAX_PLAN_CHARS      = 32_000   # Store at most 32 KB of explain plan text
MAX_ROWS_TASKS      = 2_000    # Prune oldest db_tasks after this count
MAX_ROWS_QUERIES    = 5_000    # Prune oldest query_history rows after this

# Regex patterns to scrub sensitive data from queries and logs
_SECRET_PATTERNS = [
    re.compile(r'(?i)(password|passwd|pwd|secret|api_?key|token|bearer|auth|access_key)\s*["\s:=]+[A-Za-z0-9+/=_\-]{6,}'),
    re.compile(r'sk-[A-Za-z0-9]{20,}'),
    re.compile(r'AIza[A-Za-z0-9_\-]{35,}'),
    re.compile(r'mongodb(?:\+srv)?:\/\/[^:]+:[^@]+@'),  # Mongo URI credentials
    re.compile(r'postgres(?:ql)?:\/\/[^:]+:[^@]+@'),    # Postgres URI credentials
    re.compile(r'mysql:\/\/[^:]+:[^@]+@'),              # MySQL URI credentials
]

_SECRET_REPLS = [
    lambda m: m.group(1) + "=<REDACTED>",
    lambda m: "sk-<REDACTED>",
    lambda m: "AIza<REDACTED>",
    lambda m: "mongodb://<USER>:<REDACTED>@",
    lambda m: "postgres://<USER>:<REDACTED>@",
    lambda m: "mysql://<USER>:<REDACTED>@",
]


def _scrub_secrets(text: str) -> str:
    """Redact passwords, connection secrets, and API tokens from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class DatabaseAgentDB:
    """Thread-safe SQLite storage for Nova Database Agent telemetry and metadata."""

    _instances: Dict[str, DatabaseAgentDB] = {}
    _init_lock = threading.Lock()

    @classmethod
    def get_instance(cls, db_path: Optional[str] = None) -> DatabaseAgentDB:
        path = db_path or _get_default_db_path()
        with cls._init_lock:
            if path not in cls._instances:
                cls._instances[path] = cls(path)
            return cls._instances[path]

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._lock = threading.RLock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            if self._mem_conn is None:
                self._mem_conn = sqlite3.connect(
                    ":memory:", timeout=30.0, check_same_thread=False
                )
                self._mem_conn.row_factory = sqlite3.Row
            return self._mem_conn

        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
        except Exception:
            pass
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_connection()
            with conn:
                cursor = conn.cursor()
                cursor.executescript("""
                CREATE TABLE IF NOT EXISTS db_tasks (
                    task_id             TEXT PRIMARY KEY,
                    goal_id             TEXT,
                    objective           TEXT,
                    database_type       TEXT,
                    database_name       TEXT,
                    environment         TEXT DEFAULT 'LOCAL',
                    state               TEXT,
                    risk_level          TEXT DEFAULT 'LOW',
                    progress            REAL DEFAULT 0.0,
                    confidence          REAL DEFAULT 0.0,
                    status              TEXT DEFAULT 'RUNNING',
                    final_result        TEXT,
                    error               TEXT,
                    created_at          REAL,
                    updated_at          REAL,
                    completed_at        REAL
                );

                CREATE TABLE IF NOT EXISTS connections_metadata (
                    connection_id       TEXT PRIMARY KEY,
                    database_type       TEXT,
                    environment         TEXT DEFAULT 'LOCAL',
                    database_name       TEXT,
                    host                TEXT,
                    port                INTEGER,
                    status              TEXT DEFAULT 'ACTIVE',
                    capabilities        TEXT,  -- JSON list
                    options_json        TEXT,  -- JSON scrubbed
                    created_at          REAL,
                    last_verified       REAL
                );

                CREATE TABLE IF NOT EXISTS database_profiles (
                    profile_id          TEXT PRIMARY KEY,
                    connection_id       TEXT,
                    database_name       TEXT,
                    engine              TEXT,
                    version             TEXT,
                    schemas_json        TEXT,  -- JSON list
                    objects_json        TEXT,  -- JSON list of tables/collections
                    size_bytes          INTEGER DEFAULT 0,
                    updated_at          REAL
                );

                CREATE TABLE IF NOT EXISTS schema_snapshots (
                    snapshot_id         TEXT PRIMARY KEY,
                    task_id             TEXT,
                    database_name       TEXT,
                    schema_model        TEXT,  -- JSON structured model
                    tables_count        INTEGER DEFAULT 0,
                    views_count         INTEGER DEFAULT 0,
                    indexes_count       INTEGER DEFAULT 0,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS query_history_metadata (
                    query_id            TEXT PRIMARY KEY,
                    task_id             TEXT,
                    database_name       TEXT,
                    query_type          TEXT,
                    query_hash          TEXT,
                    query_text_scrubbed TEXT,
                    duration_ms         REAL DEFAULT 0.0,
                    rows_affected       INTEGER DEFAULT 0,
                    risk_level          TEXT DEFAULT 'READ_ONLY',
                    status              TEXT DEFAULT 'SUCCESS',
                    error               TEXT,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS migration_history (
                    migration_id        TEXT PRIMARY KEY,
                    task_id             TEXT,
                    database_name       TEXT,
                    version_from        TEXT,
                    version_to          TEXT,
                    state               TEXT,
                    backup_id           TEXT,
                    precheck_passed     INTEGER DEFAULT 0,
                    verified            INTEGER DEFAULT 0,
                    rollback_available  INTEGER DEFAULT 0,
                    error               TEXT,
                    created_at          REAL,
                    completed_at        REAL
                );

                CREATE TABLE IF NOT EXISTS backup_records (
                    backup_id           TEXT PRIMARY KEY,
                    task_id             TEXT,
                    database_name       TEXT,
                    format              TEXT,
                    file_path           TEXT,
                    size_bytes          INTEGER DEFAULT 0,
                    verification_status TEXT DEFAULT 'PENDING',
                    checksum            TEXT,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS restore_records (
                    restore_id          TEXT PRIMARY KEY,
                    task_id             TEXT,
                    backup_id           TEXT,
                    target_database     TEXT,
                    status              TEXT DEFAULT 'SUCCESS',
                    verified            INTEGER DEFAULT 0,
                    error               TEXT,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS index_records (
                    index_id            TEXT PRIMARY KEY,
                    database_name       TEXT,
                    table_or_collection TEXT,
                    index_name          TEXT,
                    columns_json        TEXT,  -- JSON list
                    unique_flag         INTEGER DEFAULT 0,
                    status              TEXT DEFAULT 'ACTIVE',
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS performance_records (
                    perf_id             TEXT PRIMARY KEY,
                    task_id             TEXT,
                    query_hash          TEXT,
                    baseline_ms         REAL DEFAULT 0.0,
                    optimized_ms        REAL DEFAULT 0.0,
                    improvement_pct     REAL DEFAULT 0.0,
                    explain_plan        TEXT,
                    bottleneck          TEXT,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS integrity_records (
                    check_id            TEXT PRIMARY KEY,
                    task_id             TEXT,
                    database_name       TEXT,
                    check_type          TEXT,
                    table_or_collection TEXT,
                    findings_json       TEXT,  -- JSON details
                    passed              INTEGER DEFAULT 1,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS schema_drift_records (
                    drift_id            TEXT PRIMARY KEY,
                    task_id             TEXT,
                    database_name       TEXT,
                    expected_hash       TEXT,
                    actual_hash         TEXT,
                    differences_json    TEXT,  -- JSON
                    drift_detected      INTEGER DEFAULT 0,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS resource_locks (
                    resource_key        TEXT PRIMARY KEY,
                    task_id             TEXT,
                    agent_id            TEXT,
                    acquired_at         REAL,
                    expires_at          REAL
                );

                CREATE TABLE IF NOT EXISTS known_failures (
                    pattern_id          TEXT PRIMARY KEY,
                    error_class         TEXT,
                    error_signature     TEXT,
                    suggested_fix       TEXT,
                    fix_count           INTEGER DEFAULT 1,
                    success_rate        REAL DEFAULT 1.0,
                    last_updated        REAL
                );

                CREATE TABLE IF NOT EXISTS agent_memory (
                    key                 TEXT PRIMARY KEY,
                    value_json          TEXT,
                    category            TEXT DEFAULT 'general',
                    updated_at          REAL
                );

                CREATE INDEX IF NOT EXISTS idx_tasks_state ON db_tasks(state);
                CREATE INDEX IF NOT EXISTS idx_queries_hash ON query_history_metadata(query_hash);
                CREATE INDEX IF NOT EXISTS idx_backups_db ON backup_records(database_name);
                CREATE INDEX IF NOT EXISTS idx_locks_expires ON resource_locks(expires_at);
                """)
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Task Lifecycle Management
    # ─────────────────────────────────────────────────────────────────

    def create_task(
        self,
        task_id: str,
        goal_id: str,
        objective: str,
        database_type: str = "sqlite",
        database_name: str = "",
        environment: str = "LOCAL",
        risk_level: str = "LOW",
        initial_state: str = "RECEIVED",
    ) -> None:
        now = time.time()
        obj_clean = _scrub_secrets(objective)[:1000]
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO db_tasks
                        (task_id, goal_id, objective, database_type, database_name, environment, risk_level, state, progress, confidence, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0.0, 0.0, 'RUNNING', ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        updated_at = excluded.updated_at,
                        state = excluded.state
                    """,
                    (task_id, goal_id, obj_clean, database_type, database_name, environment, risk_level, initial_state, now, now),
                )
                conn.commit()

    def update_task_state(
        self,
        task_id: str,
        state: str,
        progress: Optional[float] = None,
        confidence: Optional[float] = None,
        error: Optional[str] = None,
    ) -> None:
        now = time.time()
        err_clean = _scrub_secrets(error) if error else None
        with self._lock:
            with self._get_connection() as conn:
                fields = ["state = ?", "updated_at = ?"]
                params: List[Any] = [state, now]
                if progress is not None:
                    fields.append("progress = ?")
                    params.append(max(0.0, min(1.0, float(progress))))
                if confidence is not None:
                    fields.append("confidence = ?")
                    params.append(max(0.0, min(1.0, float(confidence))))
                if err_clean is not None:
                    fields.append("error = ?")
                    params.append(err_clean)
                params.append(task_id)
                conn.execute(f"UPDATE db_tasks SET {', '.join(fields)} WHERE task_id = ?", params)
                conn.commit()

    def complete_task(
        self,
        task_id: str,
        status: str,
        final_result: Optional[str] = None,
        confidence: float = 1.0,
        error: Optional[str] = None,
    ) -> None:
        now = time.time()
        res_clean = _scrub_secrets(final_result) if final_result else None
        err_clean = _scrub_secrets(error) if error else None
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    UPDATE db_tasks
                    SET status = ?,
                        final_result = ?,
                        confidence = ?,
                        error = ?,
                        progress = 1.0,
                        updated_at = ?,
                        completed_at = ?
                    WHERE task_id = ?
                    """,
                    (status, res_clean, confidence, err_clean, now, now, task_id),
                )
                conn.commit()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM db_tasks WHERE task_id = ?", (task_id,)).fetchone()
                return dict(row) if row else None

    # ─────────────────────────────────────────────────────────────────
    # Connection Metadata & Profiles
    # ─────────────────────────────────────────────────────────────────

    def upsert_connection(
        self,
        connection_id: str,
        database_type: str,
        environment: str = "LOCAL",
        database_name: str = "",
        host: str = "localhost",
        port: int = 0,
        status: str = "ACTIVE",
        capabilities: Optional[List[str]] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        caps_json = json.dumps(capabilities or [])
        clean_opts = {}
        if options:
            for k, v in options.items():
                if any(secret_kw in k.lower() for secret_kw in ("password", "passwd", "secret", "token", "key")):
                    clean_opts[k] = "<REDACTED>"
                else:
                    clean_opts[k] = _scrub_secrets(str(v)) if isinstance(v, str) else v
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO connections_metadata
                        (connection_id, database_type, environment, database_name, host, port, status, capabilities, options_json, created_at, last_verified)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(connection_id) DO UPDATE SET
                        status = excluded.status,
                        last_verified = excluded.last_verified,
                        capabilities = excluded.capabilities,
                        options_json = excluded.options_json
                    """,
                    (connection_id, database_type, environment, database_name, host, port, status, caps_json, json.dumps(clean_opts), now, now),
                )
                conn.commit()

    def upsert_profile(
        self,
        profile_id: str,
        connection_id: str,
        database_name: str,
        engine: str,
        version: str,
        schemas: List[str],
        objects: List[str],
        size_bytes: int = 0,
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO database_profiles
                        (profile_id, connection_id, database_name, engine, version, schemas_json, objects_json, size_bytes, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(profile_id) DO UPDATE SET
                        version = excluded.version,
                        schemas_json = excluded.schemas_json,
                        objects_json = excluded.objects_json,
                        size_bytes = excluded.size_bytes,
                        updated_at = excluded.updated_at
                    """,
                    (profile_id, connection_id, database_name, engine, version, json.dumps(schemas), json.dumps(objects), size_bytes, now),
                )
                conn.commit()

    def get_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM database_profiles WHERE profile_id = ?", (profile_id,)).fetchone()
                if row:
                    res = dict(row)
                    res["schemas"] = json.loads(res.get("schemas_json") or "[]")
                    res["objects"] = json.loads(res.get("objects_json") or "[]")
                    return res
                return None

    # ─────────────────────────────────────────────────────────────────
    # Schema Snapshots
    # ─────────────────────────────────────────────────────────────────

    def save_schema_snapshot(
        self,
        snapshot_id: str,
        task_id: str,
        database_name: str,
        schema_model: Dict[str, Any],
        tables_count: int = 0,
        views_count: int = 0,
        indexes_count: int = 0,
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO schema_snapshots
                        (snapshot_id, task_id, database_name, schema_model, tables_count, views_count, indexes_count, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(snapshot_id) DO UPDATE SET
                        schema_model = excluded.schema_model,
                        tables_count = excluded.tables_count,
                        views_count = excluded.views_count,
                        indexes_count = excluded.indexes_count
                    """,
                    (snapshot_id, task_id, database_name, json.dumps(schema_model), tables_count, views_count, indexes_count, now),
                )
                conn.commit()

    def get_latest_schema_snapshot(self, database_name: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute(
                    "SELECT * FROM schema_snapshots WHERE database_name = ? ORDER BY created_at DESC LIMIT 1",
                    (database_name,),
                ).fetchone()
                if row:
                    res = dict(row)
                    res["schema_model"] = json.loads(res.get("schema_model") or "{}")
                    return res
                return None

    # ─────────────────────────────────────────────────────────────────
    # Query Telemetry & Audit Trail
    # ─────────────────────────────────────────────────────────────────

    def record_query(
        self,
        query_id: str,
        task_id: str,
        database_name: str,
        query_type: str,
        query_hash: str,
        query_text: str,
        duration_ms: float = 0.0,
        rows_affected: int = 0,
        risk_level: str = "READ_ONLY",
        status: str = "SUCCESS",
        error: Optional[str] = None,
    ) -> None:
        now = time.time()
        clean_text = _scrub_secrets(query_text)[:MAX_QUERY_CHARS]
        clean_error = _scrub_secrets(error) if error else None
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO query_history_metadata
                        (query_id, task_id, database_name, query_type, query_hash, query_text_scrubbed, duration_ms, rows_affected, risk_level, status, error, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (query_id, task_id, database_name, query_type, query_hash, clean_text, duration_ms, rows_affected, risk_level, status, clean_error, now),
                )
                conn.commit()

    def get_query_history(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM query_history_metadata WHERE task_id = ? ORDER BY created_at ASC",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]

    # ─────────────────────────────────────────────────────────────────
    # Migration Tracking
    # ─────────────────────────────────────────────────────────────────

    def record_migration(
        self,
        migration_id: str,
        task_id: str,
        database_name: str,
        version_from: str,
        version_to: str,
        state: str,
        backup_id: Optional[str] = None,
        precheck_passed: bool = False,
        verified: bool = False,
        rollback_available: bool = False,
        error: Optional[str] = None,
    ) -> None:
        now = time.time()
        clean_error = _scrub_secrets(error) if error else None
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO migration_history
                        (migration_id, task_id, database_name, version_from, version_to, state, backup_id, precheck_passed, verified, rollback_available, error, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(migration_id) DO UPDATE SET
                        state = excluded.state,
                        backup_id = excluded.backup_id,
                        precheck_passed = excluded.precheck_passed,
                        verified = excluded.verified,
                        rollback_available = excluded.rollback_available,
                        error = excluded.error
                    """,
                    (migration_id, task_id, database_name, version_from, version_to, state, backup_id, 1 if precheck_passed else 0, 1 if verified else 0, 1 if rollback_available else 0, clean_error, now),
                )
                conn.commit()

    def complete_migration(
        self,
        migration_id: str,
        state: str,
        verified: bool = True,
        error: Optional[str] = None,
    ) -> None:
        now = time.time()
        clean_error = _scrub_secrets(error) if error else None
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    UPDATE migration_history
                    SET state = ?, verified = ?, error = ?, completed_at = ?
                    WHERE migration_id = ?
                    """,
                    (state, 1 if verified else 0, clean_error, now, migration_id),
                )
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Backup & Restore Records
    # ─────────────────────────────────────────────────────────────────

    def record_backup(
        self,
        backup_id: str,
        task_id: str,
        database_name: str,
        format_type: str,
        file_path: str,
        size_bytes: int,
        verification_status: str = "VERIFIED",
        checksum: str = "",
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO backup_records
                        (backup_id, task_id, database_name, format, file_path, size_bytes, verification_status, checksum, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(backup_id) DO UPDATE SET
                        size_bytes = excluded.size_bytes,
                        verification_status = excluded.verification_status,
                        checksum = excluded.checksum
                    """,
                    (backup_id, task_id, database_name, format_type, file_path, size_bytes, verification_status, checksum, now),
                )
                conn.commit()

    def get_backup(self, backup_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM backup_records WHERE backup_id = ?", (backup_id,)).fetchone()
                return dict(row) if row else None

    def list_backups_for_db(self, database_name: str, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM backup_records WHERE database_name = ? ORDER BY created_at DESC LIMIT ?",
                    (database_name, limit),
                ).fetchall()
                return [dict(r) for r in rows]

    def record_restore(
        self,
        restore_id: str,
        task_id: str,
        backup_id: str,
        target_database: str,
        status: str = "SUCCESS",
        verified: bool = True,
        error: Optional[str] = None,
    ) -> None:
        now = time.time()
        clean_error = _scrub_secrets(error) if error else None
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO restore_records
                        (restore_id, task_id, backup_id, target_database, status, verified, error, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (restore_id, task_id, backup_id, target_database, status, 1 if verified else 0, clean_error, now),
                )
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Index Management & Performance
    # ─────────────────────────────────────────────────────────────────

    def record_index(
        self,
        index_id: str,
        database_name: str,
        table_or_collection: str,
        index_name: str,
        columns: List[str],
        unique_flag: bool = False,
        status: str = "ACTIVE",
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO index_records
                        (index_id, database_name, table_or_collection, index_name, columns_json, unique_flag, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(index_id) DO UPDATE SET
                        columns_json = excluded.columns_json,
                        unique_flag = excluded.unique_flag,
                        status = excluded.status
                    """,
                    (index_id, database_name, table_or_collection, index_name, json.dumps(columns), 1 if unique_flag else 0, status, now),
                )
                conn.commit()

    def record_performance_metric(
        self,
        perf_id: str,
        task_id: str,
        query_hash: str,
        baseline_ms: float,
        optimized_ms: float,
        explain_plan: str = "",
        bottleneck: str = "",
    ) -> None:
        now = time.time()
        imp_pct = ((baseline_ms - optimized_ms) / baseline_ms * 100.0) if baseline_ms > 0 else 0.0
        clean_plan = _scrub_secrets(explain_plan)[:MAX_PLAN_CHARS]
        clean_neck = _scrub_secrets(bottleneck)[:500]
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO performance_records
                        (perf_id, task_id, query_hash, baseline_ms, optimized_ms, improvement_pct, explain_plan, bottleneck, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (perf_id, task_id, query_hash, baseline_ms, optimized_ms, round(imp_pct, 2), clean_plan, clean_neck, now),
                )
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Data Integrity & Schema Drift
    # ─────────────────────────────────────────────────────────────────

    def record_integrity_check(
        self,
        check_id: str,
        task_id: str,
        database_name: str,
        check_type: str,
        table_or_collection: str,
        findings: Dict[str, Any],
        passed: bool = True,
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO integrity_records
                        (check_id, task_id, database_name, check_type, table_or_collection, findings_json, passed, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (check_id, task_id, database_name, check_type, table_or_collection, json.dumps(findings), 1 if passed else 0, now),
                )
                conn.commit()

    def record_schema_drift(
        self,
        drift_id: str,
        task_id: str,
        database_name: str,
        expected_hash: str,
        actual_hash: str,
        differences: Dict[str, Any],
        drift_detected: bool = False,
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO schema_drift_records
                        (drift_id, task_id, database_name, expected_hash, actual_hash, differences_json, drift_detected, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (drift_id, task_id, database_name, expected_hash, actual_hash, json.dumps(differences), 1 if drift_detected else 0, now),
                )
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Resource Locking & Concurrency
    # ─────────────────────────────────────────────────────────────────

    def acquire_lock(self, resource_key: str, task_id: str, agent_id: str = "database_agent", ttl_seconds: float = 300.0) -> bool:
        now = time.time()
        expires = now + ttl_seconds
        with self._lock:
            with self._get_connection() as conn:
                # Clear expired locks first
                conn.execute("DELETE FROM resource_locks WHERE expires_at < ?", (now,))
                # Check current lock
                row = conn.execute("SELECT * FROM resource_locks WHERE resource_key = ?", (resource_key,)).fetchone()
                if row:
                    if row["task_id"] == task_id:
                        # Re-acquire / extend TTL
                        conn.execute("UPDATE resource_locks SET expires_at = ? WHERE resource_key = ?", (expires, resource_key))
                        conn.commit()
                        return True
                    return False  # Locked by someone else
                conn.execute(
                    "INSERT INTO resource_locks (resource_key, task_id, agent_id, acquired_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                    (resource_key, task_id, agent_id, now, expires),
                )
                conn.commit()
                return True

    def release_lock(self, resource_key: str, task_id: str) -> bool:
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    "DELETE FROM resource_locks WHERE resource_key = ? AND task_id = ?",
                    (resource_key, task_id),
                )
                conn.commit()
                return cursor.rowcount > 0

    def release_all_locks_for_task(self, task_id: str) -> int:
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute("DELETE FROM resource_locks WHERE task_id = ?", (task_id,))
                conn.commit()
                return cursor.rowcount

    # ─────────────────────────────────────────────────────────────────
    # Knowledge & Learning: Known Failure Patterns
    # ─────────────────────────────────────────────────────────────────

    def record_failure_fix(
        self,
        pattern_id: str,
        error_class: str,
        error_signature: str,
        suggested_fix: str,
        success: bool = True,
    ) -> None:
        now = time.time()
        sig_clean = _scrub_secrets(error_signature)[:500]
        fix_clean = _scrub_secrets(suggested_fix)[:1000]
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM known_failures WHERE pattern_id = ?", (pattern_id,)).fetchone()
                if row:
                    count = row["fix_count"] + 1
                    old_rate = row["success_rate"]
                    new_rate = ((old_rate * row["fix_count"]) + (1.0 if success else 0.0)) / count
                    conn.execute(
                        """
                        UPDATE known_failures
                        SET fix_count = ?, success_rate = ?, suggested_fix = ?, last_updated = ?
                        WHERE pattern_id = ?
                        """,
                        (count, round(new_rate, 3), fix_clean, now, pattern_id),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO known_failures
                            (pattern_id, error_class, error_signature, suggested_fix, fix_count, success_rate, last_updated)
                        VALUES (?, ?, ?, ?, 1, ?, ?)
                        """,
                        (pattern_id, error_class, sig_clean, fix_clean, 1.0 if success else 0.0, now),
                    )
                conn.commit()

    def find_fix_for_error(self, error_signature: str) -> Optional[Dict[str, Any]]:
        sig_clean = _scrub_secrets(error_signature)[:100]
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM known_failures
                    WHERE error_signature LIKE ? OR ? LIKE '%' || error_signature || '%'
                    ORDER BY success_rate DESC, fix_count DESC LIMIT 1
                    """,
                    (f"%{sig_clean}%", sig_clean),
                ).fetchone()
                return dict(row) if row else None

    # ─────────────────────────────────────────────────────────────────
    # Health Check
    # ─────────────────────────────────────────────────────────────────

    def health_check(self) -> Dict[str, Any]:
        with self._lock:
            try:
                with self._get_connection() as conn:
                    task_count = conn.execute("SELECT count(*) as c FROM db_tasks").fetchone()["c"]
                    query_count = conn.execute("SELECT count(*) as c FROM query_history_metadata").fetchone()["c"]
                    backup_count = conn.execute("SELECT count(*) as c FROM backup_records").fetchone()["c"]
                    lock_count = conn.execute("SELECT count(*) as c FROM resource_locks").fetchone()["c"]
                    return {
                        "status": "HEALTHY",
                        "db_path": self.db_path,
                        "task_count": task_count,
                        "query_count": query_count,
                        "backup_count": backup_count,
                        "active_locks": lock_count,
                    }
            except Exception as exc:
                logger.error(f"[DATABASE_DB] Health check failed: {exc}")
                return {"status": "UNHEALTHY", "error": str(exc)}


_default_db: Optional[DatabaseAgentDB] = None


def get_database_db(db_path: Optional[str] = None) -> DatabaseAgentDB:
    global _default_db
    if db_path:
        return DatabaseAgentDB.get_instance(db_path)
    if _default_db is None:
        _default_db = DatabaseAgentDB.get_instance()
    return _default_db
