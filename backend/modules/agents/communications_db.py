"""
NOVA COMMUNICATIONS AGENT — PERSISTENCE & TELEMETRY ENGINE
═════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_communications_agent.db) with WAL mode.

Tables:
  communication_tasks       – Task lifecycle, objective, channel, recipient, status, risk, timestamps.
  accounts_metadata         – Connected account metadata (WhatsApp, Email account handles/status).
  contacts_metadata         – Known contacts directory (name, channel, phone, email, notes).
  threads_metadata          – Thread context tracking (channel, account_id, recipient, subject, last_message_id).
  message_records           – Outgoing/incoming messages (scrubbed text, intent, direction, channel, recipient, status).
  attachment_records        – Files attached (filename, file_path, size_bytes, mime_type, sha256_hash, verified).
  delivery_status_records   – Delivery state transitions (QUEUED, SENT, DELIVERED, READ, FAILED, UNKNOWN).
  inbox_monitor_records     – Monitored search criteria (sender, keywords, time window, matches found).
  outbox_queue              – Outbox queue with content fingerprinting to prevent duplicate sends.
  rate_limit_records        – Sliding window rate-limiting metrics per channel/account.
  communication_locks       – Fine-grained resource locks with TTL on active threads/accounts.
  incident_records          – Communications error classification and recovery records.
  comm_memory               – Safe key-value memory for contact preferences and templates (strictly no secrets/OTPs).

Security & Safety:
  • Sensitive tokens, credentials, passwords, session cookies, and private keys are scrubbed.
  • OTP / verification codes are NEVER stored in persistent storage or logs.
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

logger = logging.getLogger("nova.communications_db")

DB_FILE_NAME        = "nova_communications_agent.db"
MAX_TEXT_CHARS      = 16_000   # Store at most 16 KB of scrubbed report/log text

_SECRET_PATTERNS = [
    re.compile(r"""(?i)(password|passwd|pwd|secret|api_?key|token|bearer|auth|private_?key)\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
    re.compile(r'(?i)\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'(?i)-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----'),
    re.compile(r'(?i)\b(?:otp|code|pin|verification\s*code)\b(?:\s+(?:is|:|:=|=)|\s*[:=])?\s*([0-9]{4,8})\b'),
    re.compile(r'(?i)\b\d{3}-\d{2}-\d{4}\b'),
    re.compile(r'(?i)\b(?:\d{4}[ -]?){3}\d{4}\b'),
]

_SECRET_REPLS = [
    lambda m: f"{m.group(1)}=<REDACTED>",
    lambda m: "sk-<REDACTED>",
    lambda m: "[REDACTED_PRIVATE_KEY]",
    lambda m: "OTP:<REDACTED>",
    lambda m: "[REDACTED_SSN]",
    lambda m: "[REDACTED_CC]",
]


def _scrub_secrets_and_otp(text: str) -> str:
    """Redact passwords, sensitive PII, API tokens, private keys, and OTPs from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class CommunicationsDB:
    """Thread-safe SQLite storage for Nova Communications Agent telemetry, contacts, and delivery states."""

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

                # 1. Communication Tasks
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS communication_tasks (
                    task_id             TEXT PRIMARY KEY,
                    goal_id             TEXT,
                    objective           TEXT NOT NULL,
                    channel             TEXT NOT NULL,
                    recipient           TEXT NOT NULL,
                    status              TEXT NOT NULL,
                    risk_level          TEXT DEFAULT 'NORMAL',
                    priority            TEXT DEFAULT 'P1',
                    created_at          REAL NOT NULL,
                    updated_at          REAL NOT NULL,
                    completed_at        REAL,
                    final_verdict       TEXT,
                    summary_json        TEXT
                );
                """)

                # 2. Accounts Metadata
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS accounts_metadata (
                    account_id          TEXT PRIMARY KEY,
                    channel             TEXT NOT NULL,
                    display_name        TEXT NOT NULL,
                    address_or_number   TEXT NOT NULL,
                    is_active           INTEGER DEFAULT 1,
                    status              TEXT DEFAULT 'CONNECTED',
                    updated_at          REAL NOT NULL,
                    metadata_json       TEXT
                );
                """)

                # 3. Contacts Metadata
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS contacts_metadata (
                    contact_id          TEXT PRIMARY KEY,
                    name                TEXT NOT NULL,
                    channel             TEXT NOT NULL,
                    phone_number        TEXT,
                    email_address       TEXT,
                    notes               TEXT,
                    updated_at          REAL NOT NULL
                );
                """)

                # 4. Threads Metadata
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS threads_metadata (
                    thread_id           TEXT PRIMARY KEY,
                    channel             TEXT NOT NULL,
                    account_id          TEXT,
                    recipient           TEXT NOT NULL,
                    subject             TEXT,
                    last_message_id     TEXT,
                    message_count       INTEGER DEFAULT 0,
                    updated_at          REAL NOT NULL,
                    context_json        TEXT
                );
                """)

                # 5. Message Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS message_records (
                    message_id          TEXT PRIMARY KEY,
                    thread_id           TEXT NOT NULL,
                    task_id             TEXT,
                    channel             TEXT NOT NULL,
                    sender              TEXT NOT NULL,
                    recipient           TEXT NOT NULL,
                    direction           TEXT NOT NULL,
                    content_scrubbed    TEXT NOT NULL,
                    intent              TEXT,
                    status              TEXT NOT NULL,
                    timestamp           REAL NOT NULL,
                    metadata_json       TEXT
                );
                """)

                # 6. Attachment Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS attachment_records (
                    attachment_id       TEXT PRIMARY KEY,
                    message_id          TEXT NOT NULL,
                    filename            TEXT NOT NULL,
                    file_path           TEXT NOT NULL,
                    size_bytes          INTEGER NOT NULL,
                    mime_type           TEXT NOT NULL,
                    sha256_hash         TEXT NOT NULL,
                    verified            INTEGER DEFAULT 0,
                    created_at          REAL NOT NULL,
                    FOREIGN KEY(message_id) REFERENCES message_records(message_id) ON DELETE CASCADE
                );
                """)

                # 7. Delivery Status Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS delivery_status_records (
                    status_id           TEXT PRIMARY KEY,
                    message_id          TEXT NOT NULL,
                    delivery_state      TEXT NOT NULL,
                    timestamp           REAL NOT NULL,
                    provider_evidence   TEXT,
                    FOREIGN KEY(message_id) REFERENCES message_records(message_id) ON DELETE CASCADE
                );
                """)

                # 8. Inbox Monitor Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS inbox_monitor_records (
                    monitor_id          TEXT PRIMARY KEY,
                    channel             TEXT NOT NULL,
                    criteria_json       TEXT NOT NULL,
                    last_checked        REAL NOT NULL,
                    status              TEXT NOT NULL,
                    matches_count       INTEGER DEFAULT 0
                );
                """)

                # 9. Outbox Queue
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS outbox_queue (
                    queue_id            TEXT PRIMARY KEY,
                    task_id             TEXT NOT NULL,
                    channel             TEXT NOT NULL,
                    recipient           TEXT NOT NULL,
                    content_fingerprint TEXT NOT NULL,
                    scheduled_at        REAL NOT NULL,
                    status              TEXT NOT NULL,
                    created_at          REAL NOT NULL
                );
                """)

                # 10. Rate Limit Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS rate_limit_records (
                    rate_id             TEXT PRIMARY KEY,
                    channel             TEXT NOT NULL,
                    account_id          TEXT NOT NULL,
                    window_start        REAL NOT NULL,
                    send_count          INTEGER DEFAULT 0,
                    max_allowed         INTEGER NOT NULL
                );
                """)

                # 11. Communication Locks
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS communication_locks (
                    lock_key            TEXT PRIMARY KEY,
                    owner_id            TEXT NOT NULL,
                    acquired_at         REAL NOT NULL,
                    expires_at          REAL NOT NULL
                );
                """)

                # 12. Incident Records
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS incident_records (
                    incident_id         TEXT PRIMARY KEY,
                    task_id             TEXT NOT NULL,
                    failure_type        TEXT NOT NULL,
                    error_message       TEXT NOT NULL,
                    recovery_attempted  INTEGER DEFAULT 0,
                    resolved            INTEGER DEFAULT 0,
                    timestamp           REAL NOT NULL
                );
                """)

                # 13. Communications Memory
                cursor.execute("""
                CREATE TABLE IF NOT EXISTS comm_memory (
                    key                 TEXT PRIMARY KEY,
                    value_json          TEXT NOT NULL,
                    category            TEXT NOT NULL,
                    updated_at          REAL NOT NULL
                );
                """)

                # Indices for fast queries
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_comm_tasks_channel ON communication_tasks(channel);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_thread ON message_records(thread_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_task ON message_records(task_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_delivery_msg ON delivery_status_records(message_id);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_outbox_fingerprint ON outbox_queue(content_fingerprint);")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_comm_locks_expires ON communication_locks(expires_at);")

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
        channel: str,
        recipient: str,
        status: str,
        risk_level: str = "NORMAL",
        priority: str = "P1",
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO communication_tasks (
                    task_id, goal_id, objective, channel, recipient,
                    status, risk_level, priority, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    status=excluded.status,
                    updated_at=excluded.updated_at
                """, (
                    task_id, goal_id, _scrub_secrets_and_otp(objective)[:MAX_TEXT_CHARS],
                    channel, _scrub_secrets_and_otp(recipient),
                    status, risk_level, priority, now, now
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
                completed_at = now if status in ("SUCCEEDED", "FAILED", "BLOCKED", "CANCELLED", "TIMED_OUT") else None
                conn.execute("""
                UPDATE communication_tasks
                SET status=?, final_verdict=COALESCE(?, final_verdict),
                    summary_json=COALESCE(?, summary_json),
                    completed_at=COALESCE(?, completed_at),
                    updated_at=?
                WHERE task_id=?
                """, (
                    status, final_verdict,
                    _scrub_secrets_and_otp(json.dumps(summary)) if summary else None,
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
                cur = conn.execute("SELECT * FROM communication_tasks WHERE task_id=?", (task_id,))
                row = cur.fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    def add_or_update_contact(
        self,
        contact_id: str,
        name: str,
        channel: str,
        phone_number: Optional[str] = None,
        email_address: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO contacts_metadata (
                    contact_id, name, channel, phone_number, email_address, notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(contact_id) DO UPDATE SET
                    name=excluded.name,
                    channel=excluded.channel,
                    phone_number=excluded.phone_number,
                    email_address=excluded.email_address,
                    notes=excluded.notes,
                    updated_at=excluded.updated_at
                """, (
                    contact_id, name.strip(), channel.upper(),
                    phone_number, email_address,
                    _scrub_secrets_and_otp(notes or ""), now
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def find_contacts(self, query: str, channel: Optional[str] = None) -> List[Dict[str, Any]]:
        """Finds contacts by exact or substring name/address search."""
        q = f"%{query.strip()}%"
        with self._lock:
            conn = self._get_conn()
            try:
                if channel:
                    cur = conn.execute("""
                    SELECT * FROM contacts_metadata
                    WHERE (name LIKE ? OR phone_number LIKE ? OR email_address LIKE ?)
                      AND channel = ?
                    """, (q, q, q, channel.upper()))
                else:
                    cur = conn.execute("""
                    SELECT * FROM contacts_metadata
                    WHERE name LIKE ? OR phone_number LIKE ? OR email_address LIKE ?
                    """, (q, q, q))
                return [dict(r) for r in cur.fetchall()]
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_thread(
        self,
        thread_id: str,
        channel: str,
        recipient: str,
        subject: Optional[str] = None,
        account_id: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO threads_metadata (
                    thread_id, channel, account_id, recipient, subject,
                    updated_at, context_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(thread_id) DO UPDATE SET
                    updated_at=excluded.updated_at,
                    context_json=excluded.context_json
                """, (
                    thread_id, channel.upper(), account_id,
                    recipient, _scrub_secrets_and_otp(subject or ""),
                    now, _scrub_secrets_and_otp(json.dumps(context or {}))
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_thread(self, thread_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("SELECT * FROM threads_metadata WHERE thread_id=?", (thread_id,))
                row = cur.fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_message(
        self,
        message_id: str,
        thread_id: str,
        channel: str,
        sender: str,
        recipient: str,
        direction: str,
        content: str,
        status: str,
        task_id: Optional[str] = None,
        intent: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        scrubbed = _scrub_secrets_and_otp(content)[:MAX_TEXT_CHARS]
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO message_records (
                    message_id, thread_id, task_id, channel, sender,
                    recipient, direction, content_scrubbed, intent,
                    status, timestamp, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    message_id, thread_id, task_id, channel.upper(),
                    sender, recipient, direction.upper(), scrubbed,
                    intent, status, now, _scrub_secrets_and_otp(json.dumps(metadata or {}))
                ))
                # update thread count and last_message_id
                conn.execute("""
                UPDATE threads_metadata
                SET message_count = message_count + 1,
                    last_message_id = ?,
                    updated_at = ?
                WHERE thread_id = ?
                """, (message_id, now, thread_id))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_messages_for_thread(self, thread_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("""
                SELECT * FROM message_records
                WHERE thread_id = ?
                ORDER BY timestamp ASC LIMIT ?
                """, (thread_id, limit))
                return [dict(r) for r in cur.fetchall()]
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_delivery_status(
        self,
        status_id: str,
        message_id: str,
        delivery_state: str,
        provider_evidence: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO delivery_status_records (
                    status_id, message_id, delivery_state, timestamp, provider_evidence
                ) VALUES (?, ?, ?, ?, ?)
                """, (
                    status_id, message_id, delivery_state.upper(), now,
                    _scrub_secrets_and_otp(json.dumps(provider_evidence or {}))
                ))
                # update message status
                conn.execute("""
                UPDATE message_records SET status = ? WHERE message_id = ?
                """, (delivery_state.upper(), message_id))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_attachment(
        self,
        attachment_id: str,
        message_id: str,
        filename: str,
        file_path: str,
        size_bytes: int,
        mime_type: str,
        sha256_hash: str,
        verified: bool = False,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO attachment_records (
                    attachment_id, message_id, filename, file_path,
                    size_bytes, mime_type, sha256_hash, verified, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    attachment_id, message_id, filename, file_path,
                    size_bytes, mime_type, sha256_hash, 1 if verified else 0, now
                ))
                conn.commit()
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────────
    # Duplicate Send Prevention (Fingerprinting)
    # ─────────────────────────────────────────────────────────────────

    def check_and_enqueue_outbox(
        self,
        queue_id: str,
        task_id: str,
        channel: str,
        recipient: str,
        content_fingerprint: str,
        cooldown_seconds: float = 30.0,
    ) -> Tuple[bool, Optional[str]]:
        """
        Checks if an identical message to the same recipient was queued or sent recently.
        Returns (can_send, reason).
        """
        now = time.time()
        threshold = now - cooldown_seconds
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("""
                SELECT * FROM outbox_queue
                WHERE recipient = ? AND content_fingerprint = ? AND created_at > ?
                """, (recipient, content_fingerprint, threshold))
                existing = cur.fetchone()
                if existing:
                    return False, f"Duplicate message detected to {recipient} within {cooldown_seconds}s window"

                conn.execute("""
                INSERT INTO outbox_queue (
                    queue_id, task_id, channel, recipient, content_fingerprint,
                    scheduled_at, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'QUEUED', ?)
                """, (queue_id, task_id, channel.upper(), recipient, content_fingerprint, now, now))
                conn.commit()
                return True, None
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────────
    # Rate Limiting Engine
    # ─────────────────────────────────────────────────────────────────

    def check_rate_limit(
        self,
        channel: str,
        account_id: str,
        max_allowed: int = 30,
        window_seconds: float = 60.0,
    ) -> bool:
        """Sliding window rate limit check."""
        now = time.time()
        window_start = now - window_seconds
        with self._lock:
            conn = self._get_conn()
            try:
                # Count recent messages sent
                cur = conn.execute("""
                SELECT COUNT(*) as cnt FROM message_records
                WHERE channel = ? AND sender = ? AND timestamp > ? AND direction = 'OUTBOUND'
                """, (channel.upper(), account_id, window_start))
                row = cur.fetchone()
                count = row["cnt"] if row else 0
                return count < max_allowed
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
                conn.execute("DELETE FROM communication_locks WHERE expires_at < ?", (now,))
                cur = conn.execute("SELECT owner_id, expires_at FROM communication_locks WHERE lock_key=?", (lock_key,))
                row = cur.fetchone()
                if row:
                    if row["owner_id"] == owner_id:
                        conn.execute("UPDATE communication_locks SET expires_at=? WHERE lock_key=?", (expires_at, lock_key))
                        conn.commit()
                        return True
                    return False

                conn.execute("""
                INSERT INTO communication_locks (lock_key, owner_id, acquired_at, expires_at)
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
                cur = conn.execute("DELETE FROM communication_locks WHERE lock_key=? AND owner_id=?", (lock_key, owner_id))
                conn.commit()
                return cur.rowcount > 0
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────────
    # Safe Communications Memory Store (Strictly no secrets/OTPs)
    # ─────────────────────────────────────────────────────────────────

    def store_memory(self, key: str, value: Any, category: str = "general") -> None:
        now = time.time()
        val_str = _scrub_secrets_and_otp(json.dumps(value))
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                INSERT INTO comm_memory (key, value_json, category, updated_at)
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
                cur = conn.execute("SELECT value_json FROM comm_memory WHERE key=?", (key,))
                row = cur.fetchone()
                if row:
                    return json.loads(row["value_json"])
                return None
            finally:
                if self._mem_conn is None:
                    conn.close()


_COMM_DB_SINGLETON: Optional[CommunicationsDB] = None
_COMM_DB_LOCK = threading.Lock()


def get_communications_db(db_path: Optional[str] = None) -> CommunicationsDB:
    global _COMM_DB_SINGLETON
    with _COMM_DB_LOCK:
        if _COMM_DB_SINGLETON is None or db_path is not None:
            db = CommunicationsDB(db_path)
            if db_path is None:
                _COMM_DB_SINGLETON = db
            return db
        return _COMM_DB_SINGLETON
