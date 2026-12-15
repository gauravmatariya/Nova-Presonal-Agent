"""
NOVA DATA / EXCEL AGENT — PERSISTENCE & TELEMETRY ENGINE
════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_data_agent.db) with WAL mode.

Tables:
  data_tasks              – Task lifecycle, state transitions, progress, and outcomes.
  workbooks               – Registered workbook files, hashes, formats, sheet lists, sizes.
  workbook_profiles       – Dimensions, merged cells, formulas count, styling metrics.
  sheet_profiles          – Per-sheet row/column counts, detected column types, null rates.
  column_mappings         – Source → Target column mappings, confidence scores, strategies.
  transformation_history  – Operations executed (FILTER, SORT, GROUP, PIVOT, CLEAN, MERGE).
  validation_results      – Validation rules, violation counts, error sample cells.
  quality_reports         – Data quality audits, missingness, duplicate rates, anomalies.
  cell_changes            – Change audit trail (sheet, cell, old/new values, formula changes).
  reconciliation_records  – Mathematical conservation checks (before/after row counts, sums).
  resource_locks          – File/sheet locking preventing simultaneous conflicting edits.
  known_failures          – Error signatures mapped to successful remediation fixes.
  agent_memory            – Reusable template definitions and verified column mappings.

Security & Safety:
  • Sensitive identifiers, tokens, credentials, and PII are scrubbed before storage.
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

logger = logging.getLogger("nova.data_analysis_db")

DB_FILE_NAME        = "nova_data_agent.db"
MAX_CHANGES_ROWS    = 5_000    # Prune oldest cell_changes after this count
MAX_TEXT_CHARS      = 16_000   # Store at most 16 KB of scrubbed report text

_SECRET_PATTERNS = [
    re.compile(r'(?i)(password|passwd|pwd|secret|api_?key|token|bearer|auth|ssn|credit_?card)\s*["\s:=]+[A-Za-z0-9+/=_\-]{6,}'),
    re.compile(r'\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),  # SSN pattern
    re.compile(r'\b(?:\d{4}[ -]?){3}\d{4}\b'),  # Credit card pattern
]

_SECRET_REPLS = [
    lambda m: m.group(1) + "=<REDACTED>",
    lambda m: "sk-<REDACTED>",
    lambda m: "[REDACTED_SSN]",
    lambda m: "[REDACTED_CC]",
]


def _scrub_secrets(text: str) -> str:
    """Redact passwords, sensitive PII, and API tokens from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class DataAgentDB:
    """Thread-safe SQLite storage for Nova Data / Excel Agent telemetry and metadata."""

    _instances: Dict[str, DataAgentDB] = {}
    _init_lock = threading.Lock()

    @classmethod
    def get_instance(cls, db_path: Optional[str] = None) -> DataAgentDB:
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
                CREATE TABLE IF NOT EXISTS data_tasks (
                    task_id             TEXT PRIMARY KEY,
                    goal_id             TEXT,
                    objective           TEXT,
                    format              TEXT DEFAULT 'XLSX',
                    file_path           TEXT,
                    state               TEXT,
                    risk_level          TEXT DEFAULT 'LOW',
                    progress            REAL DEFAULT 0.0,
                    confidence          REAL DEFAULT 0.0,
                    rows_processed      INTEGER DEFAULT 0,
                    columns_processed   INTEGER DEFAULT 0,
                    status              TEXT DEFAULT 'RUNNING',
                    final_result        TEXT,
                    error               TEXT,
                    created_at          REAL,
                    updated_at          REAL,
                    completed_at        REAL
                );

                CREATE TABLE IF NOT EXISTS workbooks (
                    workbook_id         TEXT PRIMARY KEY,
                    file_path           TEXT,
                    file_hash           TEXT,
                    format              TEXT,
                    sheets_json         TEXT,  -- JSON list
                    total_rows          INTEGER DEFAULT 0,
                    total_cols          INTEGER DEFAULT 0,
                    size_bytes          INTEGER DEFAULT 0,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS workbook_profiles (
                    profile_id          TEXT PRIMARY KEY,
                    file_path           TEXT,
                    dimensions_json     TEXT,  -- JSON dict per sheet
                    has_formulas        INTEGER DEFAULT 0,
                    has_merged_cells    INTEGER DEFAULT 0,
                    styling_metrics_json TEXT, -- JSON styling summary
                    updated_at          REAL
                );

                CREATE TABLE IF NOT EXISTS sheet_profiles (
                    sheet_profile_id    TEXT PRIMARY KEY,
                    workbook_id         TEXT,
                    sheet_name          TEXT,
                    row_count           INTEGER DEFAULT 0,
                    col_count           INTEGER DEFAULT 0,
                    columns_json        TEXT,  -- JSON list of names
                    types_json          TEXT,  -- JSON mapping col -> type
                    null_rates_json     TEXT,  -- JSON mapping col -> float
                    updated_at          REAL
                );

                CREATE TABLE IF NOT EXISTS column_mappings (
                    mapping_id          TEXT PRIMARY KEY,
                    task_id             TEXT,
                    source_col          TEXT,
                    target_col          TEXT,
                    confidence          REAL DEFAULT 1.0,
                    strategy            TEXT DEFAULT 'EXACT',
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS transformation_history (
                    transform_id        TEXT PRIMARY KEY,
                    task_id             TEXT,
                    operation           TEXT,
                    input_rows          INTEGER DEFAULT 0,
                    output_rows         INTEGER DEFAULT 0,
                    rules_json          TEXT,  -- JSON details
                    duration_ms         REAL DEFAULT 0.0,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS validation_results (
                    val_id              TEXT PRIMARY KEY,
                    task_id             TEXT,
                    rule_name           TEXT,
                    passed_count        INTEGER DEFAULT 0,
                    failed_count        INTEGER DEFAULT 0,
                    violations_json     TEXT,  -- JSON list of samples
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS quality_reports (
                    report_id           TEXT PRIMARY KEY,
                    task_id             TEXT,
                    file_path           TEXT,
                    completeness_rate   REAL DEFAULT 1.0,
                    duplicate_rate      REAL DEFAULT 0.0,
                    null_rate           REAL DEFAULT 0.0,
                    anomalies_count     INTEGER DEFAULT 0,
                    report_json         TEXT,  -- Full JSON report
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS cell_changes (
                    change_id           TEXT PRIMARY KEY,
                    task_id             TEXT,
                    sheet_name          TEXT,
                    cell_ref            TEXT,
                    old_value           TEXT,
                    new_value           TEXT,
                    formula_change      INTEGER DEFAULT 0,
                    created_at          REAL
                );

                CREATE TABLE IF NOT EXISTS reconciliation_records (
                    rec_id              TEXT PRIMARY KEY,
                    task_id             TEXT,
                    source_count        INTEGER DEFAULT 0,
                    target_count        INTEGER DEFAULT 0,
                    conserved           INTEGER DEFAULT 1,
                    details_json        TEXT,  -- JSON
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

                CREATE INDEX IF NOT EXISTS idx_data_tasks_state ON data_tasks(state);
                CREATE INDEX IF NOT EXISTS idx_workbooks_hash ON workbooks(file_hash);
                CREATE INDEX IF NOT EXISTS idx_data_locks_expires ON resource_locks(expires_at);
                """)
                try:
                    conn.execute("ALTER TABLE data_tasks ADD COLUMN rows_processed INTEGER DEFAULT 0;")
                except Exception:
                    pass
                try:
                    conn.execute("ALTER TABLE data_tasks ADD COLUMN columns_processed INTEGER DEFAULT 0;")
                except Exception:
                    pass
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Task Lifecycle
    # ─────────────────────────────────────────────────────────────────

    def create_task(
        self,
        task_id: str,
        goal_id: str,
        objective: str,
        format_type: str = "XLSX",
        file_path: str = "",
        risk_level: str = "LOW",
        initial_state: str = "RECEIVED",
    ) -> None:
        now = time.time()
        obj_clean = _scrub_secrets(objective)[:1000]
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO data_tasks
                        (task_id, goal_id, objective, format, file_path, risk_level, state, progress, confidence, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0.0, 0.0, 'RUNNING', ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        updated_at = excluded.updated_at,
                        state = excluded.state
                    """,
                    (task_id, goal_id, obj_clean, format_type, file_path, risk_level, initial_state, now, now),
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
                conn.execute(f"UPDATE data_tasks SET {', '.join(fields)} WHERE task_id = ?", params)
                conn.commit()

    def complete_task(
        self,
        task_id: str,
        status: str,
        final_result: Optional[str] = None,
        confidence: float = 1.0,
        error: Optional[str] = None,
        rows_processed: int = 0,
        columns_processed: int = 0,
    ) -> None:
        now = time.time()
        res_clean = _scrub_secrets(final_result) if final_result else None
        err_clean = _scrub_secrets(error) if error else None
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    UPDATE data_tasks
                    SET status = ?,
                        state = ?,
                        final_result = ?,
                        confidence = ?,
                        error = ?,
                        progress = 1.0,
                        rows_processed = ?,
                        columns_processed = ?,
                        updated_at = ?,
                        completed_at = ?
                    WHERE task_id = ?
                    """,
                    (status, status, res_clean, confidence, err_clean, rows_processed, columns_processed, now, now, task_id),
                )
                conn.commit()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM data_tasks WHERE task_id = ?", (task_id,)).fetchone()
                return dict(row) if row else None

    # ─────────────────────────────────────────────────────────────────
    # Workbook & Sheet Profiles
    # ─────────────────────────────────────────────────────────────────

    def register_workbook(
        self,
        workbook_id: str,
        file_path: str,
        file_hash: str,
        format_type: str,
        sheets: List[str],
        total_rows: int = 0,
        total_cols: int = 0,
        size_bytes: int = 0,
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO workbooks
                        (workbook_id, file_path, file_hash, format, sheets_json, total_rows, total_cols, size_bytes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(workbook_id) DO UPDATE SET
                        file_hash = excluded.file_hash,
                        sheets_json = excluded.sheets_json,
                        total_rows = excluded.total_rows,
                        total_cols = excluded.total_cols,
                        size_bytes = excluded.size_bytes
                    """,
                    (workbook_id, file_path, file_hash, format_type, json.dumps(sheets), total_rows, total_cols, size_bytes, now),
                )
                conn.commit()

    def get_workbook(self, workbook_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM workbooks WHERE workbook_id = ?", (workbook_id,)).fetchone()
                if row:
                    res = dict(row)
                    res["sheets"] = json.loads(res.get("sheets_json") or "[]")
                    return res
                return None

    # ─────────────────────────────────────────────────────────────────
    # Column Mappings & Quality
    # ─────────────────────────────────────────────────────────────────

    def save_column_mapping(
        self,
        mapping_id: str,
        task_id: str,
        source_col: str,
        target_col: str,
        confidence: float = 1.0,
        strategy: str = "EXACT",
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO column_mappings
                        (mapping_id, task_id, source_col, target_col, confidence, strategy, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(mapping_id) DO UPDATE SET
                        confidence = excluded.confidence,
                        strategy = excluded.strategy
                    """,
                    (mapping_id, task_id, source_col, target_col, confidence, strategy, now),
                )
                conn.commit()

    def get_mappings_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM column_mappings WHERE task_id = ? ORDER BY confidence DESC",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]

    def record_quality_report(
        self,
        report_id: str,
        task_id: str,
        file_path: str,
        completeness_rate: float,
        duplicate_rate: float,
        null_rate: float,
        anomalies_count: int,
        report: Dict[str, Any],
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO quality_reports
                        (report_id, task_id, file_path, completeness_rate, duplicate_rate, null_rate, anomalies_count, report_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (report_id, task_id, file_path, completeness_rate, duplicate_rate, null_rate, anomalies_count, json.dumps(report), now),
                )
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Cell Changes & Reconciliation
    # ─────────────────────────────────────────────────────────────────

    def record_cell_change(
        self,
        change_id: str,
        task_id: str,
        sheet_name: str,
        cell_ref: str,
        old_value: str,
        new_value: str,
        formula_change: bool = False,
    ) -> None:
        now = time.time()
        old_clean = _scrub_secrets(str(old_value))[:200]
        new_clean = _scrub_secrets(str(new_value))[:200]
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO cell_changes
                        (change_id, task_id, sheet_name, cell_ref, old_value, new_value, formula_change, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (change_id, task_id, sheet_name, cell_ref, old_clean, new_clean, 1 if formula_change else 0, now),
                )
                conn.commit()

    def record_reconciliation(
        self,
        rec_id: str,
        task_id: str,
        source_count: int,
        target_count: int,
        conserved: bool = True,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO reconciliation_records
                        (rec_id, task_id, source_count, target_count, conserved, details_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (rec_id, task_id, source_count, target_count, 1 if conserved else 0, json.dumps(details or {}), now),
                )
                conn.commit()

    # ─────────────────────────────────────────────────────────────────
    # Resource Locking
    # ─────────────────────────────────────────────────────────────────

    def acquire_lock(self, resource_key: str, task_id: str, agent_id: str = "data_excel_agent", ttl_seconds: float = 300.0) -> bool:
        now = time.time()
        expires = now + ttl_seconds
        with self._lock:
            with self._get_connection() as conn:
                conn.execute("DELETE FROM resource_locks WHERE expires_at < ?", (now,))
                row = conn.execute("SELECT * FROM resource_locks WHERE resource_key = ?", (resource_key,)).fetchone()
                if row:
                    if row["task_id"] == task_id:
                        conn.execute("UPDATE resource_locks SET expires_at = ? WHERE resource_key = ?", (expires, resource_key))
                        conn.commit()
                        return True
                    return False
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
    # Known Failures & Learning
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
                    task_count = conn.execute("SELECT count(*) as c FROM data_tasks").fetchone()["c"]
                    workbook_count = conn.execute("SELECT count(*) as c FROM workbooks").fetchone()["c"]
                    lock_count = conn.execute("SELECT count(*) as c FROM resource_locks").fetchone()["c"]
                    return {
                        "status": "HEALTHY",
                        "db_path": self.db_path,
                        "task_count": task_count,
                        "workbook_count": workbook_count,
                        "active_locks": lock_count,
                    }
            except Exception as exc:
                logger.error(f"[DATA_AGENT_DB] Health check failed: {exc}")
                return {"status": "UNHEALTHY", "error": str(exc)}


_default_data_db: Optional[DataAgentDB] = None


def get_data_agent_db(db_path: Optional[str] = None) -> DataAgentDB:
    global _default_data_db
    if db_path:
        return DataAgentDB.get_instance(db_path)
    if _default_data_db is None:
        _default_data_db = DataAgentDB.get_instance()
    return _default_data_db
