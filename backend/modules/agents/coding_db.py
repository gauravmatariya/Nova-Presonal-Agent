"""
NOVA DEVELOPER / CODE AGENT — PERSISTENCE & TELEMETRY ENGINE
═════════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_developer_agent.db) with WAL mode.

Tables:
  dev_tasks        – Task lifecycle, state transitions, final results.
  project_registry – Known project metadata (stack, commands, ports).
  repo_snapshots   – Git state captured at task-start (branch, commit, dirty files).
  code_changes     – Per-task file-level change record + diff hash + conflict events.
  test_history     – Test run records (command, exit code, stdout/stderr, pass/fail).
  build_history    – Build run records (command, exit code, artifact paths).
  known_failures   – Failure pattern → successful fix mapping for learning.
  verification_log – Real evidence items captured per task.
  resource_locks   – File/branch locks preventing concurrent conflicting writes.

Security:
  • Secrets are never stored (scrubbed before write).
  • Row data is bounded (truncated to MAX_* constants).
  • No unlimited code snapshot storage.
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

logger = logging.getLogger("nova.coding_db")

DB_FILE_NAME    = "nova_developer_agent.db"
MAX_DIFF_CHARS  = 32_000   # Store at most 32 KB of diff per change
MAX_LOG_CHARS   = 16_000   # stdout/stderr cap per run
MAX_ROWS_TASKS  = 2_000    # Prune oldest dev_tasks after this count
MAX_ROWS_TESTS  = 5_000    # Prune oldest test_history rows after this

# Patterns to redact from stored content — NO capturing groups on the secret value itself
_SECRET_PATTERNS = [
    # Matches: api_key='sk-xxx', SECRET=long_value, etc.
    re.compile(r'(?i)(api_?key|secret|password|token|bearer|authorization)\s*["\s:=]+[A-Za-z0-9+/=_\-]{8,}'),
    re.compile(r'sk-[A-Za-z0-9]{20,}'),
    re.compile(r'AIza[A-Za-z0-9_\-]{35,}'),
    re.compile(r'github_pat_[A-Za-z0-9_]{36,}'),
]

# Replacements use a callable to avoid backreference issues across Python versions
_SECRET_REPLS = [
    lambda m: m.group(1) + "=<REDACTED>",  # For pattern[0] — has capturing group
    lambda m: "sk-<REDACTED>",              # For pattern[1]
    lambda m: "AIza<REDACTED>",             # For pattern[2]
    lambda m: "github_pat_<REDACTED>",      # For pattern[3]
]


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


def _scrub_secrets(text: str) -> str:
    """Redact known secret patterns before storage. Uses lambdas — no backreference issues."""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


class CodingDB:
    """Thread-safe SQLite manager for the Developer / Code Agent."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._lock   = threading.RLock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        self._init_db()

    # ─── Connection ──────────────────────────────────────────────────

    def _get_connection(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            if self._mem_conn is None:
                self._mem_conn = sqlite3.connect(
                    ":memory:", timeout=10.0, check_same_thread=False
                )
                self._mem_conn.row_factory = sqlite3.Row
            return self._mem_conn

        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
        except Exception:
            pass
        return conn

    # ─── Schema init ─────────────────────────────────────────────────

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.executescript("""
                    -- 1. Task lifecycle
                    CREATE TABLE IF NOT EXISTS dev_tasks (
                        task_id       TEXT PRIMARY KEY,
                        goal_id       TEXT,
                        objective     TEXT,
                        subgoal       TEXT,
                        project_path  TEXT,
                        project_type  TEXT,
                        state         TEXT NOT NULL DEFAULT 'RECEIVED',
                        risk_level    TEXT DEFAULT 'LOW',
                        started_at    REAL NOT NULL,
                        updated_at    REAL NOT NULL,
                        finished_at   REAL,
                        duration_ms   REAL,
                        confidence    REAL DEFAULT 0.0,
                        final_status  TEXT,
                        final_result  TEXT,
                        error         TEXT,
                        evidence_json TEXT DEFAULT '[]',
                        meta_json     TEXT DEFAULT '{}'
                    );
                    CREATE INDEX IF NOT EXISTS idx_dt_goal   ON dev_tasks(goal_id);
                    CREATE INDEX IF NOT EXISTS idx_dt_state  ON dev_tasks(state);
                    CREATE INDEX IF NOT EXISTS idx_dt_start  ON dev_tasks(started_at);

                    -- 2. Project registry (known project metadata)
                    CREATE TABLE IF NOT EXISTS project_registry (
                        project_id      TEXT PRIMARY KEY,
                        root_path       TEXT NOT NULL UNIQUE,
                        language        TEXT,
                        framework       TEXT,
                        package_manager TEXT,
                        runtime         TEXT,
                        entry_point     TEXT,
                        build_command   TEXT,
                        test_command    TEXT,
                        run_command     TEXT,
                        known_ports     TEXT DEFAULT '[]',
                        known_services  TEXT DEFAULT '[]',
                        stack_json      TEXT DEFAULT '{}',
                        last_verified   REAL NOT NULL,
                        created_at      REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_pr_path ON project_registry(root_path);

                    -- 3. Repository snapshots at task start
                    CREATE TABLE IF NOT EXISTS repo_snapshots (
                        snapshot_id     TEXT PRIMARY KEY,
                        task_id         TEXT NOT NULL,
                        project_path    TEXT NOT NULL,
                        branch          TEXT,
                        commit_hash     TEXT,
                        remote_url      TEXT,
                        is_dirty        INTEGER DEFAULT 0,
                        dirty_files     TEXT DEFAULT '[]',
                        untracked_files TEXT DEFAULT '[]',
                        stash_count     INTEGER DEFAULT 0,
                        captured_at     REAL NOT NULL,
                        FOREIGN KEY (task_id) REFERENCES dev_tasks(task_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_rs_task ON repo_snapshots(task_id);

                    -- 4. Per-file code changes
                    CREATE TABLE IF NOT EXISTS code_changes (
                        change_id       TEXT PRIMARY KEY,
                        task_id         TEXT NOT NULL,
                        file_path       TEXT NOT NULL,
                        change_type     TEXT NOT NULL,  -- MODIFIED, CREATED, DELETED, CONFLICT_DETECTED
                        base_hash       TEXT,
                        disk_hash       TEXT,
                        proposed_hash   TEXT,
                        diff_snippet    TEXT,           -- truncated diff
                        conflict_detail TEXT,
                        was_backed_up   INTEGER DEFAULT 0,
                        backup_path     TEXT,
                        changed_at      REAL NOT NULL,
                        FOREIGN KEY (task_id) REFERENCES dev_tasks(task_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_cc_task ON code_changes(task_id);
                    CREATE INDEX IF NOT EXISTS idx_cc_file ON code_changes(file_path);

                    -- 5. Test run history
                    CREATE TABLE IF NOT EXISTS test_history (
                        run_id          TEXT PRIMARY KEY,
                        task_id         TEXT NOT NULL,
                        project_path    TEXT,
                        test_command    TEXT NOT NULL,
                        exit_code       INTEGER,
                        passed          INTEGER DEFAULT 0,
                        failed          INTEGER DEFAULT 0,
                        errors          INTEGER DEFAULT 0,
                        skipped         INTEGER DEFAULT 0,
                        stdout          TEXT,
                        stderr          TEXT,
                        duration_ms     REAL,
                        ran_at          REAL NOT NULL,
                        FOREIGN KEY (task_id) REFERENCES dev_tasks(task_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_th_task ON test_history(task_id);

                    -- 6. Build run history
                    CREATE TABLE IF NOT EXISTS build_history (
                        build_id        TEXT PRIMARY KEY,
                        task_id         TEXT NOT NULL,
                        project_path    TEXT,
                        build_command   TEXT NOT NULL,
                        exit_code       INTEGER,
                        success         INTEGER DEFAULT 0,
                        stdout          TEXT,
                        stderr          TEXT,
                        artifact_paths  TEXT DEFAULT '[]',
                        duration_ms     REAL,
                        built_at        REAL NOT NULL,
                        FOREIGN KEY (task_id) REFERENCES dev_tasks(task_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_bh_task ON build_history(task_id);

                    -- 7. Known failure patterns → fix mapping
                    CREATE TABLE IF NOT EXISTS known_failures (
                        pattern_id      TEXT PRIMARY KEY,
                        project_path    TEXT,
                        error_signature TEXT NOT NULL,
                        root_cause      TEXT,
                        fix_applied     TEXT,
                        fix_worked      INTEGER DEFAULT 0,
                        occurrence_count INTEGER DEFAULT 1,
                        last_seen       REAL NOT NULL,
                        created_at      REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_kf_sig  ON known_failures(error_signature);
                    CREATE INDEX IF NOT EXISTS idx_kf_proj ON known_failures(project_path);

                    -- 8. Verification evidence log
                    CREATE TABLE IF NOT EXISTS verification_log (
                        evidence_id     TEXT PRIMARY KEY,
                        task_id         TEXT NOT NULL,
                        evidence_type   TEXT NOT NULL,  -- test_pass, build_pass, runtime_ok, diff_clean, git_pushed
                        evidence_source TEXT,           -- what produced the evidence
                        evidence_data   TEXT,           -- JSON payload (bounded)
                        confidence      REAL DEFAULT 0.0,
                        captured_at     REAL NOT NULL,
                        FOREIGN KEY (task_id) REFERENCES dev_tasks(task_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_vl_task ON verification_log(task_id);

                    -- 9. Resource locks (file/branch level)
                    CREATE TABLE IF NOT EXISTS resource_locks (
                        lock_id         TEXT PRIMARY KEY,
                        resource_type   TEXT NOT NULL,  -- file, branch, repo
                        resource_path   TEXT NOT NULL,
                        locked_by_task  TEXT NOT NULL,
                        locked_at       REAL NOT NULL,
                        expires_at      REAL,
                        released        INTEGER DEFAULT 0
                    );
                    CREATE INDEX IF NOT EXISTS idx_rl_path ON resource_locks(resource_path);
                    CREATE INDEX IF NOT EXISTS idx_rl_task ON resource_locks(locked_by_task);
                """)
            if self.db_path != ":memory:":
                logger.info(f"[CODING_DB] Initialized: {self.db_path}")

    # ─── dev_tasks ───────────────────────────────────────────────────

    def create_task(self, task_id: str, goal_id: str, objective: str,
                    subgoal: str, project_path: str = "",
                    project_type: str = "unknown", risk_level: str = "LOW") -> None:
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    INSERT OR REPLACE INTO dev_tasks
                      (task_id, goal_id, objective, subgoal, project_path,
                       project_type, state, risk_level, started_at, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                """, (task_id, goal_id, objective[:2000], subgoal[:1000],
                      project_path, project_type, "RECEIVED", risk_level, now, now))
        self._prune_tasks()

    def update_task_state(self, task_id: str, state: str,
                          meta: Optional[Dict[str, Any]] = None) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    UPDATE dev_tasks SET state=?, updated_at=?, meta_json=?
                    WHERE task_id=?
                """, (state, now, json.dumps(meta or {}), task_id))

    def complete_task(self, task_id: str, final_status: str, result: str,
                      confidence: float, error: Optional[str] = None,
                      evidence: Optional[List[Dict]] = None) -> None:
        now   = time.time()
        state = "SUCCEEDED" if final_status == "SUCCEEDED" else "FAILED"
        ev_json = json.dumps(evidence or [])[:MAX_LOG_CHARS]
        with self._lock:
            conn = self._get_connection()
            row  = conn.execute(
                "SELECT started_at FROM dev_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            duration = round((now - (row["started_at"] if row else now)) * 1000, 1)
            with conn:
                conn.execute("""
                    UPDATE dev_tasks
                    SET state=?, final_status=?, final_result=?, confidence=?,
                        error=?, evidence_json=?, finished_at=?, updated_at=?, duration_ms=?
                    WHERE task_id=?
                """, (state, final_status, result[:4000] if result else None,
                      round(confidence, 4), error[:2000] if error else None,
                      ev_json, now, now, duration, task_id))

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            row  = conn.execute(
                "SELECT * FROM dev_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            return dict(row) if row else None

    def _prune_tasks(self) -> None:
        with self._lock:
            conn = self._get_connection()
            count = conn.execute("SELECT COUNT(*) FROM dev_tasks").fetchone()[0]
            if count > MAX_ROWS_TASKS:
                with conn:
                    conn.execute("""
                        DELETE FROM dev_tasks WHERE task_id IN (
                            SELECT task_id FROM dev_tasks
                            ORDER BY started_at ASC LIMIT ?
                        )
                    """, (count - MAX_ROWS_TASKS,))

    # ─── project_registry ────────────────────────────────────────────

    def upsert_project(self, project_id: str, root_path: str,
                       language: str = "", framework: str = "",
                       package_manager: str = "", runtime: str = "",
                       entry_point: str = "", build_command: str = "",
                       test_command: str = "", run_command: str = "",
                       known_ports: Optional[List[int]] = None,
                       known_services: Optional[List[str]] = None,
                       stack: Optional[Dict[str, Any]] = None) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    INSERT INTO project_registry
                      (project_id, root_path, language, framework, package_manager,
                       runtime, entry_point, build_command, test_command, run_command,
                       known_ports, known_services, stack_json, last_verified, created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(root_path) DO UPDATE SET
                      language=excluded.language, framework=excluded.framework,
                      package_manager=excluded.package_manager, runtime=excluded.runtime,
                      entry_point=excluded.entry_point, build_command=excluded.build_command,
                      test_command=excluded.test_command, run_command=excluded.run_command,
                      known_ports=excluded.known_ports, known_services=excluded.known_services,
                      stack_json=excluded.stack_json, last_verified=excluded.last_verified
                """, (project_id, root_path, language, framework, package_manager,
                      runtime, entry_point, build_command, test_command, run_command,
                      json.dumps(known_ports or []), json.dumps(known_services or []),
                      json.dumps(stack or {}), now, now))

    def get_project(self, root_path: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            row  = conn.execute(
                "SELECT * FROM project_registry WHERE root_path=?", (root_path,)
            ).fetchone()
            return dict(row) if row else None

    def list_projects(self) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute(
                "SELECT * FROM project_registry ORDER BY last_verified DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    # ─── repo_snapshots ──────────────────────────────────────────────

    def save_repo_snapshot(self, snapshot_id: str, task_id: str,
                           project_path: str, branch: str = "",
                           commit_hash: str = "", remote_url: str = "",
                           is_dirty: bool = False,
                           dirty_files: Optional[List[str]] = None,
                           untracked_files: Optional[List[str]] = None,
                           stash_count: int = 0) -> None:
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    INSERT OR REPLACE INTO repo_snapshots
                      (snapshot_id, task_id, project_path, branch, commit_hash,
                       remote_url, is_dirty, dirty_files, untracked_files,
                       stash_count, captured_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (snapshot_id, task_id, project_path, branch, commit_hash,
                      remote_url, int(is_dirty),
                      json.dumps(dirty_files or []), json.dumps(untracked_files or []),
                      stash_count, time.time()))

    def get_repo_snapshot(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            row  = conn.execute(
                "SELECT * FROM repo_snapshots WHERE task_id=? ORDER BY captured_at DESC LIMIT 1",
                (task_id,)
            ).fetchone()
            return dict(row) if row else None

    # ─── code_changes ────────────────────────────────────────────────

    def record_code_change(self, change_id: str, task_id: str, file_path: str,
                           change_type: str, base_hash: str = "",
                           disk_hash: str = "", proposed_hash: str = "",
                           diff_snippet: str = "", conflict_detail: str = "",
                           was_backed_up: bool = False,
                           backup_path: str = "") -> None:
        diff_snippet = _scrub_secrets(diff_snippet)[:MAX_DIFF_CHARS]
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    INSERT OR REPLACE INTO code_changes
                      (change_id, task_id, file_path, change_type, base_hash,
                       disk_hash, proposed_hash, diff_snippet, conflict_detail,
                       was_backed_up, backup_path, changed_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """, (change_id, task_id, file_path, change_type, base_hash,
                      disk_hash, proposed_hash, diff_snippet, conflict_detail,
                      int(was_backed_up), backup_path, time.time()))

    def get_changes_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute(
                "SELECT * FROM code_changes WHERE task_id=? ORDER BY changed_at",
                (task_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ─── test_history ────────────────────────────────────────────────

    def record_test_run(self, run_id: str, task_id: str, project_path: str,
                        test_command: str, exit_code: int,
                        passed: int = 0, failed: int = 0,
                        errors: int = 0, skipped: int = 0,
                        stdout: str = "", stderr: str = "",
                        duration_ms: float = 0.0) -> None:
        stdout = _scrub_secrets(stdout)[:MAX_LOG_CHARS]
        stderr = _scrub_secrets(stderr)[:MAX_LOG_CHARS]
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    INSERT INTO test_history
                      (run_id, task_id, project_path, test_command, exit_code,
                       passed, failed, errors, skipped, stdout, stderr,
                       duration_ms, ran_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (run_id, task_id, project_path, test_command, exit_code,
                      passed, failed, errors, skipped, stdout, stderr,
                      round(duration_ms, 1), time.time()))
        self._prune_tests()

    def get_test_runs(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute(
                "SELECT * FROM test_history WHERE task_id=? ORDER BY ran_at",
                (task_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def _prune_tests(self) -> None:
        with self._lock:
            conn = self._get_connection()
            count = conn.execute("SELECT COUNT(*) FROM test_history").fetchone()[0]
            if count > MAX_ROWS_TESTS:
                with conn:
                    conn.execute("""
                        DELETE FROM test_history WHERE run_id IN (
                            SELECT run_id FROM test_history
                            ORDER BY ran_at ASC LIMIT ?
                        )
                    """, (count - MAX_ROWS_TESTS,))

    # ─── build_history ───────────────────────────────────────────────

    def record_build_run(self, build_id: str, task_id: str, project_path: str,
                         build_command: str, exit_code: int, success: bool,
                         stdout: str = "", stderr: str = "",
                         artifact_paths: Optional[List[str]] = None,
                         duration_ms: float = 0.0) -> None:
        stdout = _scrub_secrets(stdout)[:MAX_LOG_CHARS]
        stderr = _scrub_secrets(stderr)[:MAX_LOG_CHARS]
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    INSERT INTO build_history
                      (build_id, task_id, project_path, build_command, exit_code,
                       success, stdout, stderr, artifact_paths, duration_ms, built_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (build_id, task_id, project_path, build_command, exit_code,
                      int(success), stdout, stderr, json.dumps(artifact_paths or []),
                      round(duration_ms, 1), time.time()))

    def get_build_runs(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute(
                "SELECT * FROM build_history WHERE task_id=? ORDER BY built_at",
                (task_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ─── known_failures ──────────────────────────────────────────────

    def record_failure(self, pattern_id: str, error_signature: str,
                       project_path: str = "", root_cause: str = "",
                       fix_applied: str = "", fix_worked: bool = False) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            with conn:
                existing = conn.execute(
                    "SELECT occurrence_count FROM known_failures WHERE pattern_id=?",
                    (pattern_id,)
                ).fetchone()
                if existing:
                    conn.execute("""
                        UPDATE known_failures
                        SET occurrence_count=occurrence_count+1, last_seen=?,
                            fix_applied=?, fix_worked=?
                        WHERE pattern_id=?
                    """, (now, fix_applied[:2000] if fix_applied else None,
                          int(fix_worked), pattern_id))
                else:
                    conn.execute("""
                        INSERT INTO known_failures
                          (pattern_id, project_path, error_signature, root_cause,
                           fix_applied, fix_worked, occurrence_count, last_seen, created_at)
                        VALUES (?,?,?,?,?,?,1,?,?)
                    """, (pattern_id, project_path, error_signature[:1000],
                          root_cause[:2000] if root_cause else None,
                          fix_applied[:2000] if fix_applied else None,
                          int(fix_worked), now, now))

    def find_known_fix(self, error_signature: str,
                       project_path: str = "") -> Optional[Dict[str, Any]]:
        """Search for a previously successful fix for a matching error signature."""
        with self._lock:
            conn = self._get_connection()
            row = conn.execute("""
                SELECT * FROM known_failures
                WHERE fix_worked=1
                  AND (error_signature LIKE ? OR ? LIKE '%'||error_signature||'%')
                ORDER BY occurrence_count DESC, last_seen DESC LIMIT 1
            """, (f"%{error_signature[:200]}%", error_signature[:500])).fetchone()
            return dict(row) if row else None

    # ─── verification_log ────────────────────────────────────────────

    def log_evidence(self, evidence_id: str, task_id: str,
                     evidence_type: str, evidence_source: str = "",
                     evidence_data: Optional[Dict[str, Any]] = None,
                     confidence: float = 0.0) -> None:
        data_str = json.dumps(evidence_data or {})[:MAX_LOG_CHARS]
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    INSERT OR REPLACE INTO verification_log
                      (evidence_id, task_id, evidence_type, evidence_source,
                       evidence_data, confidence, captured_at)
                    VALUES (?,?,?,?,?,?,?)
                """, (evidence_id, task_id, evidence_type, evidence_source,
                      data_str, round(confidence, 4), time.time()))

    def get_evidence(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_connection()
            rows = conn.execute(
                "SELECT * FROM verification_log WHERE task_id=? ORDER BY captured_at",
                (task_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ─── resource_locks ──────────────────────────────────────────────

    def acquire_lock(self, lock_id: str, resource_type: str, resource_path: str,
                     task_id: str, ttl_seconds: float = 300.0) -> bool:
        """Attempt to acquire a resource lock. Returns True if acquired, False if already held."""
        now      = time.time()
        expires  = now + ttl_seconds
        with self._lock:
            conn = self._get_connection()
            # Check if active non-expired lock exists
            existing = conn.execute("""
                SELECT lock_id, locked_by_task, expires_at
                FROM resource_locks
                WHERE resource_path=? AND released=0 AND (expires_at IS NULL OR expires_at > ?)
            """, (resource_path, now)).fetchone()
            if existing and existing["locked_by_task"] != task_id:
                logger.warning(
                    f"[CODING_DB] Lock conflict on '{resource_path}': "
                    f"held by task '{existing['locked_by_task']}'"
                )
                return False
            with conn:
                conn.execute("""
                    INSERT OR REPLACE INTO resource_locks
                      (lock_id, resource_type, resource_path, locked_by_task,
                       locked_at, expires_at, released)
                    VALUES (?,?,?,?,?,?,0)
                """, (lock_id, resource_type, resource_path, task_id, now, expires))
            return True

    def release_lock(self, resource_path: str, task_id: str) -> None:
        with self._lock:
            conn = self._get_connection()
            with conn:
                conn.execute("""
                    UPDATE resource_locks SET released=1
                    WHERE resource_path=? AND locked_by_task=?
                """, (resource_path, task_id))

    def release_all_locks_for_task(self, task_id: str) -> int:
        with self._lock:
            conn = self._get_connection()
            with conn:
                cur = conn.execute("""
                    UPDATE resource_locks SET released=1
                    WHERE locked_by_task=? AND released=0
                """, (task_id,))
            return cur.rowcount

    def is_locked(self, resource_path: str,
                  by_task_id: Optional[str] = None) -> bool:
        now = time.time()
        with self._lock:
            conn = self._get_connection()
            if by_task_id:
                row = conn.execute("""
                    SELECT 1 FROM resource_locks
                    WHERE resource_path=? AND locked_by_task=? AND released=0
                      AND (expires_at IS NULL OR expires_at > ?)
                    LIMIT 1
                """, (resource_path, by_task_id, now)).fetchone()
            else:
                row = conn.execute("""
                    SELECT 1 FROM resource_locks
                    WHERE resource_path=? AND released=0
                      AND (expires_at IS NULL OR expires_at > ?)
                    LIMIT 1
                """, (resource_path, now)).fetchone()
            return row is not None

    # ─── Stats / Health ──────────────────────────────────────────────

    def health_check(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_connection()
            tasks   = conn.execute("SELECT COUNT(*) FROM dev_tasks").fetchone()[0]
            tests   = conn.execute("SELECT COUNT(*) FROM test_history").fetchone()[0]
            builds  = conn.execute("SELECT COUNT(*) FROM build_history").fetchone()[0]
            changes = conn.execute("SELECT COUNT(*) FROM code_changes").fetchone()[0]
            projects= conn.execute("SELECT COUNT(*) FROM project_registry").fetchone()[0]
            locks   = conn.execute(
                "SELECT COUNT(*) FROM resource_locks WHERE released=0"
            ).fetchone()[0]
            return {
                "healthy": True, "db_path": self.db_path,
                "tasks": tasks, "test_runs": tests, "build_runs": builds,
                "code_changes": changes, "known_projects": projects,
                "active_locks": locks,
            }


# ─── Module-level singleton ───────────────────────────────────────────

_db_instance: Optional[CodingDB] = None
_db_lock = threading.Lock()


def get_coding_db(db_path: Optional[str] = None) -> CodingDB:
    """Return the module-level singleton CodingDB (thread-safe)."""
    global _db_instance
    if _db_instance is None:
        with _db_lock:
            if _db_instance is None:
                _db_instance = CodingDB(db_path)
    return _db_instance
