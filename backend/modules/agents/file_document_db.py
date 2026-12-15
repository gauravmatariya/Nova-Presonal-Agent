"""
NOVA FILE & DOCUMENT AGENT — PERSISTENCE & TELEMETRY ENGINE
════════════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_file_document.db) with WAL mode.
Manages:
  • file_tasks: Assignment packets, lifecycle state, duration, success/failure.
  • document_metadata: Format, MIME, size, SHA-256 hash, page count, word count, timestamps.
  • artifacts: Generated documents, source task, path, verification status.
  • file_operations_audit: Detailed audit log of every read/write/copy/move/delete/archive action.
  • file_backups: Pre-modification backup paths, timestamps, task ID, and retention cleanup.
  • file_conflicts: 3-way conflict detection logs and resolution decisions.
  • file_locks: Path-based locks to prevent concurrent modifications of the same resource.
"""

import os
import time
import sqlite3
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple

logger = logging.getLogger("nova.file_document_db")

DB_FILE_NAME = "nova_file_document.db"


def _get_default_db_path() -> str:
    """Returns absolute path to nova_file_document.db in backend root."""
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class FileDocumentDB:
    """Thread-safe SQLite manager for File & Document Agent."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        """Initializes database schema with proper indexes."""
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        with self._get_connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS file_tasks (
                    task_id TEXT PRIMARY KEY,
                    goal_id TEXT,
                    objective TEXT,
                    target_paths TEXT,
                    operation_type TEXT,
                    status TEXT,
                    files_read_count INTEGER DEFAULT 0,
                    files_modified_count INTEGER DEFAULT 0,
                    files_created_count INTEGER DEFAULT 0,
                    files_deleted_count INTEGER DEFAULT 0,
                    duration_ms REAL DEFAULT 0,
                    confidence REAL DEFAULT 1.0,
                    error TEXT,
                    created_at REAL,
                    completed_at REAL
                );

                CREATE TABLE IF NOT EXISTS document_metadata (
                    path TEXT PRIMARY KEY,
                    format TEXT,
                    mime_type TEXT,
                    size_bytes INTEGER,
                    sha256_hash TEXT,
                    page_count INTEGER,
                    word_count INTEGER,
                    last_modified REAL,
                    created_at REAL,
                    last_inspected_at REAL
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    task_id TEXT,
                    artifact_type TEXT,
                    path TEXT,
                    size_bytes INTEGER,
                    sha256_hash TEXT,
                    verification_status TEXT,
                    created_at REAL
                );

                CREATE TABLE IF NOT EXISTS file_operations_audit (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT,
                    operation TEXT,
                    source_path TEXT,
                    target_path TEXT,
                    status TEXT,
                    duration_ms REAL,
                    details TEXT,
                    created_at REAL
                );

                CREATE TABLE IF NOT EXISTS file_backups (
                    backup_id TEXT PRIMARY KEY,
                    task_id TEXT,
                    source_path TEXT,
                    backup_path TEXT,
                    sha256_hash TEXT,
                    reason TEXT,
                    created_at REAL,
                    expires_at REAL
                );

                CREATE TABLE IF NOT EXISTS file_conflicts (
                    conflict_id TEXT PRIMARY KEY,
                    task_id TEXT,
                    path TEXT,
                    base_hash TEXT,
                    current_disk_hash TEXT,
                    proposed_hash TEXT,
                    resolution_strategy TEXT,
                    resolved INTEGER DEFAULT 0,
                    created_at REAL
                );

                CREATE TABLE IF NOT EXISTS file_locks (
                    path TEXT PRIMARY KEY,
                    task_id TEXT,
                    agent_id TEXT,
                    lock_type TEXT,
                    acquired_at REAL,
                    expires_at REAL
                );

                CREATE INDEX IF NOT EXISTS idx_tasks_status ON file_tasks(status);
                CREATE INDEX IF NOT EXISTS idx_doc_format ON document_metadata(format);
                CREATE INDEX IF NOT EXISTS idx_audit_task ON file_operations_audit(task_id);
                CREATE INDEX IF NOT EXISTS idx_backups_task ON file_backups(task_id);
                CREATE INDEX IF NOT EXISTS idx_artifacts_task ON artifacts(task_id);
            """)

    # ── Task Tracking ──────────────────────────────────────────────────

    def record_task_start(self, task_id: str, goal_id: str, objective: str, target_paths: List[str], op_type: str) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO file_tasks (
                    task_id, goal_id, objective, target_paths, operation_type, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'IN_PROGRESS', ?)
                """,
                (task_id, goal_id, objective, ";".join(target_paths), op_type, time.time())
            )

    def record_task_complete(
        self,
        task_id: str,
        status: str,
        files_read: int = 0,
        files_mod: int = 0,
        files_created: int = 0,
        files_del: int = 0,
        duration_ms: float = 0.0,
        confidence: float = 1.0,
        error: Optional[str] = None,
    ) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                UPDATE file_tasks SET
                    status = ?,
                    files_read_count = ?,
                    files_modified_count = ?,
                    files_created_count = ?,
                    files_deleted_count = ?,
                    duration_ms = ?,
                    confidence = ?,
                    error = ?,
                    completed_at = ?
                WHERE task_id = ?
                """,
                (status, files_read, files_mod, files_created, files_del, duration_ms, confidence, error, time.time(), task_id)
            )

    # ── Document Metadata ──────────────────────────────────────────────

    def record_document_metadata(
        self,
        path: str,
        fmt: str,
        size_bytes: int,
        sha256_hash: str,
        page_count: Optional[int] = None,
        word_count: Optional[int] = None,
        last_modified: Optional[float] = None,
        mime_type: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO document_metadata (
                    path, format, mime_type, size_bytes, sha256_hash, page_count, word_count,
                    last_modified, created_at, last_inspected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    format = excluded.format,
                    mime_type = excluded.mime_type,
                    size_bytes = excluded.size_bytes,
                    sha256_hash = excluded.sha256_hash,
                    page_count = excluded.page_count,
                    word_count = excluded.word_count,
                    last_modified = excluded.last_modified,
                    last_inspected_at = excluded.last_inspected_at
                """,
                (path, fmt, mime_type or "", size_bytes, sha256_hash, page_count, word_count, last_modified or now, now, now)
            )

    def get_document_metadata(self, path: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM document_metadata WHERE path = ?", (path,)).fetchone()
            return dict(row) if row else None

    # ── Artifact Management ────────────────────────────────────────────

    def record_artifact(
        self,
        artifact_id: str,
        task_id: str,
        artifact_type: str,
        path: str,
        size_bytes: int,
        sha256_hash: str,
        verification_status: str = "VERIFIED",
    ) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO artifacts (
                    artifact_id, task_id, artifact_type, path, size_bytes, sha256_hash, verification_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (artifact_id, task_id, artifact_type, path, size_bytes, sha256_hash, verification_status, time.time())
            )

    def get_artifacts(self, task_id: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute("SELECT * FROM artifacts WHERE task_id = ?", (task_id,)).fetchall()
            return [dict(r) for r in rows]

    # ── Audit Trail ────────────────────────────────────────────────────

    def log_operation_audit(
        self,
        task_id: str,
        operation: str,
        source_path: str,
        target_path: str = "",
        status: str = "SUCCESS",
        duration_ms: float = 0.0,
        details: str = "",
    ) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO file_operations_audit (
                    task_id, operation, source_path, target_path, status, duration_ms, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, operation, source_path, target_path, status, duration_ms, details, time.time())
            )

    def get_audit_trail(self, task_id: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM file_operations_audit WHERE task_id = ? ORDER BY created_at ASC", (task_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Backups ────────────────────────────────────────────────────────

    def record_backup(
        self,
        backup_id: str,
        task_id: str,
        source_path: str,
        backup_path: str,
        sha256_hash: str,
        reason: str,
        retention_days: int = 7,
    ) -> None:
        now = time.time()
        expires = now + (retention_days * 86400)
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO file_backups (
                    backup_id, task_id, source_path, backup_path, sha256_hash, reason, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (backup_id, task_id, source_path, backup_path, sha256_hash, reason, now, expires)
            )

    def get_backups_for_source(self, source_path: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM file_backups WHERE source_path = ? ORDER BY created_at DESC", (source_path,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Conflict Tracking ──────────────────────────────────────────────

    def record_conflict(
        self,
        conflict_id: str,
        task_id: str,
        path: str,
        base_hash: str,
        current_disk_hash: str,
        proposed_hash: str,
        strategy: str,
        resolved: bool = False,
    ) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO file_conflicts (
                    conflict_id, task_id, path, base_hash, current_disk_hash, proposed_hash,
                    resolution_strategy, resolved, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (conflict_id, task_id, path, base_hash, current_disk_hash, proposed_hash, strategy, 1 if resolved else 0, time.time())
            )

    # ── Resource Locking ───────────────────────────────────────────────

    def acquire_lock(self, path: str, task_id: str, agent_id: str = "file_document_agent", timeout_seconds: float = 60.0) -> bool:
        now = time.time()
        norm_path = os.path.normpath(os.path.abspath(path))
        with self._get_connection() as conn:
            # Clean expired locks
            conn.execute("DELETE FROM file_locks WHERE expires_at < ?", (now,))
            # Check existing active lock
            row = conn.execute("SELECT * FROM file_locks WHERE path = ?", (norm_path,)).fetchone()
            if row:
                if row["task_id"] == task_id:
                    # Re-entrant lock for same task
                    conn.execute("UPDATE file_locks SET expires_at = ? WHERE path = ?", (now + timeout_seconds, norm_path))
                    return True
                return False

            conn.execute(
                """
                INSERT INTO file_locks (path, task_id, agent_id, lock_type, acquired_at, expires_at)
                VALUES (?, ?, ?, 'EXCLUSIVE', ?, ?)
                """,
                (norm_path, task_id, agent_id, now, now + timeout_seconds)
            )
            return True

    def release_lock(self, path: str, task_id: str) -> bool:
        norm_path = os.path.normpath(os.path.abspath(path))
        with self._get_connection() as conn:
            cur = conn.execute("DELETE FROM file_locks WHERE path = ? AND task_id = ?", (norm_path, task_id))
            return cur.rowcount > 0

    def release_all_task_locks(self, task_id: str) -> int:
        with self._get_connection() as conn:
            cur = conn.execute("DELETE FROM file_locks WHERE task_id = ?", (task_id,))
            return cur.rowcount

    # ── Telemetry & Metrics ────────────────────────────────────────────

    def get_metrics_summary(self) -> Dict[str, Any]:
        with self._get_connection() as conn:
            total_tasks = conn.execute("SELECT count(*) as c FROM file_tasks").fetchone()["c"]
            successful_tasks = conn.execute("SELECT count(*) as c FROM file_tasks WHERE status = 'COMPLETED'").fetchone()["c"]
            total_artifacts = conn.execute("SELECT count(*) as c FROM artifacts").fetchone()["c"]
            total_backups = conn.execute("SELECT count(*) as c FROM file_backups").fetchone()["c"]
            total_conflicts = conn.execute("SELECT count(*) as c FROM file_conflicts").fetchone()["c"]
            active_locks = conn.execute("SELECT count(*) as c FROM file_locks WHERE expires_at > ?", (time.time(),)).fetchone()["c"]
            return {
                "total_tasks": total_tasks,
                "successful_tasks": successful_tasks,
                "total_artifacts": total_artifacts,
                "total_backups": total_backups,
                "total_conflicts": total_conflicts,
                "active_locks": active_locks,
            }


# Singleton accessor
_file_doc_db: Optional[FileDocumentDB] = None


def get_file_document_db(db_path: Optional[str] = None) -> FileDocumentDB:
    global _file_doc_db
    if _file_doc_db is None or (db_path and _file_doc_db.db_path != db_path):
        _file_doc_db = FileDocumentDB(db_path)
    return _file_doc_db
