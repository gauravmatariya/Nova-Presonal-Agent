"""
NOVA WEB & BROWSING AGENT — PERSISTENCE & TELEMETRY ENGINE
══════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_web_agent.db) with WAL mode.
Manages:
  • browser_sessions: Browser process, status, window, active tab, lifecycle timestamps.
  • browser_tasks: Assignment packets, objective, target URL/element, status, duration, errors.
  • tabs: Tracked tabs per session, URLs, titles, active state, page states.
  • actions_audit: Detailed audit log of clicks, typing, navigation, scrolling, media control.
  • browser_locks: Resource locks (tab_id, window_id, domain) preventing conflicting concurrent writes.
  • browser_memory: Learned selectors, site patterns, interaction behaviors.
"""

import os
import time
import sqlite3
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple

logger = logging.getLogger("nova.web_browsing_db")

DB_FILE_NAME = "nova_web_agent.db"


def _get_default_db_path() -> str:
    """Returns absolute path to nova_web_agent.db in backend root."""
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class WebBrowsingDB:
    """Thread-safe SQLite manager for Web & Browsing Agent."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._mem_conn: Optional[sqlite3.Connection] = None
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            if self._mem_conn is None:
                self._mem_conn = sqlite3.connect(":memory:", timeout=10.0, check_same_thread=False)
                self._mem_conn.row_factory = sqlite3.Row
            return self._mem_conn

        if self.db_path != ":memory:":
            dir_path = os.path.dirname(os.path.abspath(self.db_path))
            if dir_path:
                os.makedirs(dir_path, exist_ok=True)

        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
        except Exception:
            pass
        return conn

    def _init_db(self) -> None:
        """Initializes database schema with proper indexes."""
        with self._get_connection() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS browser_sessions (
                    session_id TEXT PRIMARY KEY,
                    browser_type TEXT,
                    process_id INTEGER,
                    status TEXT,
                    window_id TEXT,
                    active_tab_id TEXT,
                    target_domain TEXT,
                    created_at REAL,
                    updated_at REAL,
                    closed_at REAL
                );

                CREATE TABLE IF NOT EXISTS browser_tasks (
                    task_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    goal_id TEXT,
                    objective TEXT,
                    action_type TEXT,
                    target_url TEXT,
                    target_element TEXT,
                    status TEXT,
                    duration_ms REAL DEFAULT 0,
                    confidence REAL DEFAULT 1.0,
                    error TEXT,
                    created_at REAL,
                    completed_at REAL
                );

                CREATE TABLE IF NOT EXISTS tabs (
                    tab_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    window_id TEXT,
                    url TEXT,
                    title TEXT,
                    is_active INTEGER DEFAULT 0,
                    target_domain TEXT,
                    page_state TEXT DEFAULT 'LOADED',
                    created_at REAL,
                    updated_at REAL
                );

                CREATE TABLE IF NOT EXISTS actions_audit (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT,
                    session_id TEXT,
                    tab_id TEXT,
                    action_type TEXT,
                    target_element TEXT,
                    input_data TEXT,
                    observation TEXT,
                    verification_status TEXT,
                    duration_ms REAL DEFAULT 0,
                    error TEXT,
                    timestamp REAL
                );

                CREATE TABLE IF NOT EXISTS browser_locks (
                    lock_id TEXT PRIMARY KEY,
                    resource_type TEXT,
                    resource_id TEXT UNIQUE,
                    owner_task_id TEXT,
                    acquired_at REAL,
                    expires_at REAL
                );

                CREATE TABLE IF NOT EXISTS browser_memory (
                    pattern_id TEXT PRIMARY KEY,
                    domain TEXT,
                    pattern_type TEXT,
                    selector TEXT,
                    verified_success_count INTEGER DEFAULT 1,
                    last_verified REAL
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_status ON browser_sessions(status);
                CREATE INDEX IF NOT EXISTS idx_tasks_session ON browser_tasks(session_id);
                CREATE INDEX IF NOT EXISTS idx_tabs_session ON tabs(session_id);
                CREATE INDEX IF NOT EXISTS idx_actions_task ON actions_audit(task_id);
                CREATE INDEX IF NOT EXISTS idx_locks_resource ON browser_locks(resource_id);
                CREATE INDEX IF NOT EXISTS idx_memory_domain ON browser_memory(domain);
            """)

    # ─────────────────────────────────────────────────────────────────
    # 1. Sessions Management
    # ─────────────────────────────────────────────────────────────────

    def create_session(
        self,
        session_id: str,
        browser_type: str = "chrome",
        process_id: Optional[int] = None,
        status: str = "STARTING",
        window_id: Optional[str] = None,
        active_tab_id: Optional[str] = None,
        target_domain: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO browser_sessions
                (session_id, browser_type, process_id, status, window_id, active_tab_id, target_domain, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, browser_type, process_id, status, window_id, active_tab_id, target_domain, now, now)
            )

    def update_session(
        self,
        session_id: str,
        status: Optional[str] = None,
        window_id: Optional[str] = None,
        active_tab_id: Optional[str] = None,
        target_domain: Optional[str] = None,
        closed: bool = False,
    ) -> None:
        now = time.time()
        with self._get_connection() as conn:
            updates = ["updated_at = ?"]
            params: List[Any] = [now]
            if status is not None:
                updates.append("status = ?")
                params.append(status)
            if window_id is not None:
                updates.append("window_id = ?")
                params.append(window_id)
            if active_tab_id is not None:
                updates.append("active_tab_id = ?")
                params.append(active_tab_id)
            if target_domain is not None:
                updates.append("target_domain = ?")
                params.append(target_domain)
            if closed:
                updates.append("closed_at = ?")
                params.append(now)
            params.append(session_id)
            sql = f"UPDATE browser_sessions SET {', '.join(updates)} WHERE session_id = ?"
            conn.execute(sql, params)

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM browser_sessions WHERE session_id = ?", (session_id,)).fetchone()
            return dict(row) if row else None

    def get_active_sessions(self) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM browser_sessions WHERE status NOT IN ('CLOSED', 'FAILED', 'CANCELLED')"
            ).fetchall()
            return [dict(r) for r in rows]

    # ─────────────────────────────────────────────────────────────────
    # 2. Task Tracking
    # ─────────────────────────────────────────────────────────────────

    def record_task_start(
        self,
        task_id: str,
        session_id: str,
        goal_id: Optional[str],
        objective: str,
        action_type: str,
        target_url: Optional[str] = None,
        target_element: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO browser_tasks
                (task_id, session_id, goal_id, objective, action_type, target_url, target_element, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?)
                """,
                (task_id, session_id, goal_id, objective, action_type, target_url, target_element, now)
            )

    def record_task_complete(
        self,
        task_id: str,
        status: str,
        confidence: float = 1.0,
        error: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._get_connection() as conn:
            row = conn.execute("SELECT created_at FROM browser_tasks WHERE task_id = ?", (task_id,)).fetchone()
            duration_ms = (now - row["created_at"]) * 1000.0 if row and row["created_at"] else 0.0
            conn.execute(
                """
                UPDATE browser_tasks
                SET status = ?, duration_ms = ?, confidence = ?, error = ?, completed_at = ?
                WHERE task_id = ?
                """,
                (status, duration_ms, confidence, error, now, task_id)
            )

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM browser_tasks WHERE task_id = ?", (task_id,)).fetchone()
            return dict(row) if row else None

    # ─────────────────────────────────────────────────────────────────
    # 3. Tabs Tracking
    # ─────────────────────────────────────────────────────────────────

    def upsert_tab(
        self,
        tab_id: str,
        session_id: str,
        url: str,
        title: str,
        is_active: bool = False,
        window_id: Optional[str] = None,
        target_domain: Optional[str] = None,
        page_state: str = "LOADED",
    ) -> None:
        now = time.time()
        with self._get_connection() as conn:
            if is_active:
                # Deactivate other tabs in same session
                conn.execute(
                    "UPDATE tabs SET is_active = 0, updated_at = ? WHERE session_id = ?",
                    (now, session_id)
                )
            conn.execute(
                """
                INSERT INTO tabs (tab_id, session_id, window_id, url, title, is_active, target_domain, page_state, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tab_id) DO UPDATE SET
                    url = excluded.url,
                    title = excluded.title,
                    is_active = excluded.is_active,
                    target_domain = excluded.target_domain,
                    page_state = excluded.page_state,
                    updated_at = excluded.updated_at
                """,
                (tab_id, session_id, window_id, url, title, 1 if is_active else 0, target_domain, page_state, now, now)
            )

    def remove_tab(self, tab_id: str) -> None:
        with self._get_connection() as conn:
            conn.execute("DELETE FROM tabs WHERE tab_id = ?", (tab_id,))

    def get_tabs(self, session_id: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM tabs WHERE session_id = ? ORDER BY is_active DESC, updated_at DESC",
                (session_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_active_tab(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM tabs WHERE session_id = ? AND is_active = 1",
                (session_id,)
            ).fetchone()
            return dict(row) if row else None

    # ─────────────────────────────────────────────────────────────────
    # 4. Actions Audit Log
    # ─────────────────────────────────────────────────────────────────

    def log_action(
        self,
        task_id: str,
        session_id: str,
        action_type: str,
        tab_id: Optional[str] = None,
        target_element: Optional[str] = None,
        input_data: Optional[str] = None,
        observation: Optional[str] = None,
        verification_status: str = "VERIFIED",
        duration_ms: float = 0.0,
        error: Optional[str] = None,
    ) -> int:
        now = time.time()
        with self._get_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO actions_audit
                (task_id, session_id, tab_id, action_type, target_element, input_data, observation, verification_status, duration_ms, error, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, session_id, tab_id, action_type, target_element, input_data, observation, verification_status, duration_ms, error, now)
            )
            return cur.lastrowid or 0

    def get_actions_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM actions_audit WHERE task_id = ? ORDER BY timestamp ASC",
                (task_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ─────────────────────────────────────────────────────────────────
    # 5. Resource Locking (Part 25)
    # ─────────────────────────────────────────────────────────────────

    def acquire_lock(
        self,
        resource_type: str,
        resource_id: str,
        owner_task_id: str,
        ttl_seconds: float = 60.0,
    ) -> bool:
        """
        Attempts to acquire a resource lock (tab, window, or domain).
        Returns True if acquired or already owned by owner_task_id.
        """
        now = time.time()
        expires = now + ttl_seconds
        lock_key = f"{resource_type}:{resource_id}"
        with self._get_connection() as conn:
            # Clean expired locks
            conn.execute("DELETE FROM browser_locks WHERE expires_at < ?", (now,))
            # Check existing lock
            row = conn.execute("SELECT * FROM browser_locks WHERE resource_id = ?", (lock_key,)).fetchone()
            if row:
                if row["owner_task_id"] == owner_task_id:
                    conn.execute(
                        "UPDATE browser_locks SET expires_at = ? WHERE resource_id = ?",
                        (expires, lock_key)
                    )
                    return True
                return False  # Held by another task

            try:
                import uuid
                lock_id = f"lock_{uuid.uuid4().hex[:16]}"
                conn.execute(
                    """
                    INSERT INTO browser_locks (lock_id, resource_type, resource_id, owner_task_id, acquired_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (lock_id, resource_type, lock_key, owner_task_id, now, expires)
                )
                return True
            except sqlite3.IntegrityError:
                return False

    def release_lock(self, resource_type: str, resource_id: str, owner_task_id: str) -> bool:
        lock_key = f"{resource_type}:{resource_id}"
        with self._get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM browser_locks WHERE resource_id = ? AND owner_task_id = ?",
                (lock_key, owner_task_id)
            )
            return cur.rowcount > 0

    def release_all_locks_for_task(self, owner_task_id: str) -> int:
        with self._get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM browser_locks WHERE owner_task_id = ?",
                (owner_task_id,)
            )
            return cur.rowcount

    # ─────────────────────────────────────────────────────────────────
    # 6. Site Memory & Learned Patterns (Part 55 & 56)
    # ─────────────────────────────────────────────────────────────────

    def remember_pattern(self, domain: str, pattern_type: str, selector: str) -> None:
        now = time.time()
        pattern_id = f"{domain}:{pattern_type}"
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO browser_memory (pattern_id, domain, pattern_type, selector, verified_success_count, last_verified)
                VALUES (?, ?, ?, ?, 1, ?)
                ON CONFLICT(pattern_id) DO UPDATE SET
                    selector = excluded.selector,
                    verified_success_count = verified_success_count + 1,
                    last_verified = excluded.last_verified
                """,
                (pattern_id, domain, pattern_type, selector, now)
            )

    def get_remembered_pattern(self, domain: str, pattern_type: str) -> Optional[str]:
        pattern_id = f"{domain}:{pattern_type}"
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT selector FROM browser_memory WHERE pattern_id = ?",
                (pattern_id,)
            ).fetchone()
            return row["selector"] if row else None


# Singleton instance
_db_instance: Optional[WebBrowsingDB] = None


def get_web_browsing_db(db_path: Optional[str] = None) -> WebBrowsingDB:
    global _db_instance
    if _db_instance is None or (db_path and _db_instance.db_path != db_path):
        _db_instance = WebBrowsingDB(db_path)
    return _db_instance
