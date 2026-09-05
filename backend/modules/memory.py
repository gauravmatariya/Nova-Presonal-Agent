"""
NOVA Unified Memory Module — Pluggable Conversation Memory & Cognitive Layer
═══════════════════════════════════════════════════════════════════════════════

Step 6 Advanced Memory Architecture for Nova Desktop Software:
  1. WORKING MEMORY     — Fast, thread-safe live runtime context (app, window, file, URL, etc.)
  2. CONVERSATION MEMORY — Sliding-window dialogue with token budgeting & sanitization
  3. TASK MEMORY        — Task-scoped context, DAG state, and checkpoint snapshots
  4. EPISODIC MEMORY    — Operational history, tool outcomes, and recovery analytics
  5. LONG-TERM MEMORY   — User preferences & verified facts (delegated to SmartMemoryStore)
  6. SYSTEM MEMORY      — Environment, hardware, and application registries

Providers: in_memory | sqlite | redis
"""

import os
import re
import json
import time
import uuid
import hashlib
import sqlite3
import logging
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Any, Optional, Tuple, Set
from pathlib import Path


logger = logging.getLogger("nova.memory")

# ── Load config ───────────────────────────────────────────────────
_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../../nova.config.json")

def _load_config() -> dict:
    try:
        with open(_CONFIG_PATH, encoding='utf-8-sig') as f:
            return json.load(f)
    except Exception:
        return {}

CONFIG = _load_config()
MEMORY_CONFIG = CONFIG.get("memory", {})
MAX_MESSAGES = MEMORY_CONFIG.get("max_messages", 100)


# ═══════════════════════════════════════════════════════════════════
# 1. SECURITY & REDACTION
# ═══════════════════════════════════════════════════════════════════

# Patterns for credentials, bearer tokens, passwords, and sensitive API keys
_REDACTION_PATTERNS = [
    # OpenAI API Keys
    (re.compile(r"sk-[a-zA-Z0-9_\-]{20,}", re.IGNORECASE), "[REDACTED_API_KEY]"),
    # Google API Keys
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}", re.IGNORECASE), "[REDACTED_GOOGLE_KEY]"),
    # Anthropic API Keys
    (re.compile(r"sk-ant-[a-zA-Z0-9_\-]+", re.IGNORECASE), "[REDACTED_ANTHROPIC_KEY]"),
    # Bearer Tokens
    (re.compile(r"Bearer\s+[a-zA-Z0-9_\-\.]{15,}", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    # Passwords in query strings or JSON
    (re.compile(r"(\"?(?:password|passwd|secret|api_key|token)\"?\s*[:=]\s*\"?)([^\"\s,}{]+)(\"?)", re.IGNORECASE), r"\1[REDACTED]\3"),
    # Private Key headers
    (re.compile(r"-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]+?-----END [A-Z ]+ PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
]

def redact_sensitive_data(text: str) -> str:
    """Sanitizes sensitive values from memory, logs, and prompt injections."""
    if not text or not isinstance(text, str):
        return text
    sanitized = text
    for pattern, replacement in _REDACTION_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


# ═══════════════════════════════════════════════════════════════════
# 2. MEMORY CLASSIFICATIONS & ENTRY MODEL
# ═══════════════════════════════════════════════════════════════════

class MemoryType:
    WORKING      = "WORKING"
    CONVERSATION = "CONVERSATION"
    TASK         = "TASK"
    EPISODIC     = "EPISODIC"
    LONG_TERM    = "LONG_TERM"
    SYSTEM       = "SYSTEM"


class MemoryImportance:
    CRITICAL  = 5
    HIGH      = 4
    NORMAL    = 3
    LOW       = 2
    TEMPORARY = 1


class MemoryConfidence:
    VERIFIED  = 1.0
    HIGH      = 0.85
    MEDIUM    = 0.65
    LOW       = 0.4
    CANDIDATE = 0.2


@dataclass
class MemoryEntry:
    id: str = field(default_factory=lambda: f"mem_{uuid.uuid4().hex[:12]}")
    type: str = MemoryType.WORKING
    content: str = ""
    structured_data: Dict[str, Any] = field(default_factory=dict)
    source: str = "system"
    importance: int = MemoryImportance.NORMAL
    confidence: float = MemoryConfidence.HIGH
    timestamp: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    expires_at: Optional[float] = None
    task_id: Optional[str] = None
    application_id: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    sensitivity: str = "internal"  # "public", "internal", "sensitive"

    def is_expired(self, current_time: Optional[float] = None) -> bool:
        if self.expires_at is None:
            return False
        now = current_time if current_time is not None else time.time()
        return now > self.expires_at

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MemoryEntry":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


# ═══════════════════════════════════════════════════════════════════
# 3. BASE INTERFACE & CONVERSATION PROVIDERS (PRESERVED & UPGRADED)
# ═══════════════════════════════════════════════════════════════════

class MemoryProvider(ABC):
    """All memory providers implement this interface."""

    @abstractmethod
    def add(self, session_id: str, role: str, content: str) -> None:
        """Store a message in memory."""
        ...

    @abstractmethod
    def get(self, session_id: str, limit: int = 10) -> List[Dict]:
        """Retrieve the last N messages for a session."""
        ...

    @abstractmethod
    def clear(self, session_id: str) -> None:
        """Clear all messages for a session."""
        ...

    def get_context_messages(self, session_id: str, max_history: int = 10) -> List[Dict]:
        """Returns messages in the format expected by LLM APIs with redaction."""
        msgs = self.get(session_id, limit=max_history)
        return [{"role": m["role"], "content": redact_sensitive_data(m["content"])} for m in msgs]


class InMemoryStore(MemoryProvider):
    """Simple dict-based memory. Fast, no dependencies, resets on restart."""

    def __init__(self):
        self._store: Dict[str, List[Dict]] = {}
        self._lock = threading.RLock()

    def add(self, session_id: str, role: str, content: str) -> None:
        clean_content = redact_sensitive_data(content)
        with self._lock:
            if session_id not in self._store:
                self._store[session_id] = []
            self._store[session_id].append({
                "role": role, "content": clean_content, "timestamp": time.time()
            })
            if len(self._store[session_id]) > MAX_MESSAGES:
                self._store[session_id] = self._store[session_id][-MAX_MESSAGES:]

    def get(self, session_id: str, limit: int = 10) -> List[Dict]:
        with self._lock:
            msgs = self._store.get(session_id, [])
            return msgs[-limit:] if limit else msgs

    def clear(self, session_id: str) -> None:
        with self._lock:
            self._store.pop(session_id, None)


class SQLiteStore(MemoryProvider):
    """
    Persistent conversation memory using SQLite.
    Stored at the path configured in nova.config.json → memory.db_path.
    """

    def __init__(self, db_path: Optional[str] = None):
        if not db_path:
            db_name = MEMORY_CONFIG.get("db_path", "nova_memory.db")
            backend_dir = os.environ.get("NOVA_USER_DATA", os.path.dirname(os.path.dirname(__file__)))
            self.db_path = os.path.join(backend_dir, db_name)
        else:
            self.db_path = db_path

        self._lock = threading.RLock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS messages (
                        id        INTEGER PRIMARY KEY AUTOINCREMENT,
                        session   TEXT    NOT NULL,
                        role      TEXT    NOT NULL,
                        content   TEXT    NOT NULL,
                        timestamp REAL    NOT NULL
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_session ON messages(session)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_msg_time ON messages(timestamp)")
                conn.commit()
            finally:
                conn.close()

    def add(self, session_id: str, role: str, content: str) -> None:
        clean_content = redact_sensitive_data(content)
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    "INSERT INTO messages (session, role, content, timestamp) VALUES (?, ?, ?, ?)",
                    (session_id, role, clean_content, time.time())
                )
                conn.commit()
                # Trim old messages
                conn.execute("""
                    DELETE FROM messages WHERE session = ? AND id NOT IN (
                        SELECT id FROM messages WHERE session = ? ORDER BY id DESC LIMIT ?
                    )
                """, (session_id, session_id, MAX_MESSAGES))
                conn.commit()
            finally:
                conn.close()

    def get(self, session_id: str, limit: int = 10) -> List[Dict]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute(
                    "SELECT role, content, timestamp FROM messages WHERE session = ? ORDER BY id DESC LIMIT ?",
                    (session_id, limit)
                )
                rows = cur.fetchall()
                return [{"role": r["role"], "content": r["content"], "timestamp": r["timestamp"]} for r in reversed(rows)]
            finally:
                conn.close()

    def clear(self, session_id: str) -> None:
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("DELETE FROM messages WHERE session = ?", (session_id,))
                conn.commit()
            finally:
                conn.close()


class RedisStore(MemoryProvider):
    """
    Redis-backed memory. High performance, supports multiple sessions/users.
    """

    def __init__(self):
        import redis
        url = os.environ.get("REDIS_URL", "redis://localhost:6379")
        self._r = redis.from_url(url)
        self._ttl = 60 * 60 * 24  # 24h TTL per session

    def _key(self, session_id: str) -> str:
        return f"nova:memory:{session_id}"

    def add(self, session_id: str, role: str, content: str) -> None:
        clean_content = redact_sensitive_data(content)
        key = self._key(session_id)
        entry = json.dumps({"role": role, "content": clean_content, "timestamp": time.time()})
        self._r.rpush(key, entry)
        self._r.ltrim(key, -MAX_MESSAGES, -1)
        self._r.expire(key, self._ttl)

    def get(self, session_id: str, limit: int = 10) -> List[Dict]:
        key = self._key(session_id)
        raw = self._r.lrange(key, -limit, -1)
        return [json.loads(m) for m in raw]

    def clear(self, session_id: str) -> None:
        self._r.delete(self._key(session_id))


PROVIDERS = {
    "in_memory": InMemoryStore,
    "sqlite":    SQLiteStore,
    "redis":     RedisStore,
}


# ═══════════════════════════════════════════════════════════════════
# 4. WORKING MEMORY (LIVE RUNTIME CONTEXT & RESOLUTION)
# ═══════════════════════════════════════════════════════════════════

class WorkingMemory:
    """
    Fast, thread-safe in-memory runtime context object for the active Windows environment.
    Maintains foreground context, per-task isolated states, and reference resolution.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._global_state: Dict[str, Any] = {
            "current_goal":        "",
            "current_intent":      "",
            "current_task_id":     "",
            "current_task":        "",
            "current_application": "",
            "current_process":     "",
            "current_window":      "",
            "current_browser":     "chrome",
            "current_url":         "",
            "current_workspace":   str(Path.home() / "Desktop"),
            "current_folder":      "",
            "current_file":        "",
            "last_saved_file":     "",
            "last_known_disk_hash": "",
            "file_conflict_state": "SYNCED",
            "last_action":         "",
            "last_result":         {},
            "last_verification":   {},
            "active_recovery":     "",
            "checkpoint_id":       "",
            "last_updated":        time.time(),
        }
        # Task-scoped isolated states for concurrent & background tasks
        self._task_states: Dict[str, Dict[str, Any]] = {}

    def update(self, updates: Dict[str, Any], task_id: Optional[str] = None):
        """Updates working context, propagating both to task scope and active foreground."""
        with self._lock:
            clean_updates = {}
            for k, v in updates.items():
                if isinstance(v, str):
                    clean_updates[k] = redact_sensitive_data(v)
                else:
                    clean_updates[k] = v

            self._global_state.update(clean_updates)
            self._global_state["last_updated"] = time.time()

            if task_id:
                if task_id not in self._task_states:
                    self._task_states[task_id] = dict(self._global_state)
                self._task_states[task_id].update(clean_updates)
                self._task_states[task_id]["last_updated"] = time.time()

    def get(self, key: str, task_id: Optional[str] = None, default: Any = None) -> Any:
        with self._lock:
            if task_id and task_id in self._task_states and key in self._task_states[task_id]:
                return self._task_states[task_id].get(key, default)
            return self._global_state.get(key, default)

    def snapshot(self, task_id: Optional[str] = None) -> Dict[str, Any]:
        """Returns a snapshot copy of current context."""
        with self._lock:
            if task_id and task_id in self._task_states:
                return dict(self._task_states[task_id])
            return dict(self._global_state)

    def set_task_context(self, task_id: str, context: Dict[str, Any]):
        with self._lock:
            self._task_states[task_id] = dict(context)

    def remove_task(self, task_id: str):
        with self._lock:
            self._task_states.pop(task_id, None)

    def clear(self):
        with self._lock:
            self._global_state = {
                "current_goal":        "",
                "current_intent":      "",
                "current_task_id":     "",
                "current_task":        "",
                "current_application": "",
                "current_process":     "",
                "current_window":      "",
                "current_browser":     "chrome",
                "current_url":         "",
                "current_workspace":   str(Path.home() / "Desktop"),
                "current_folder":      "",
                "current_file":        "",
                "last_saved_file":     "",
                "last_known_disk_hash": "",
                "file_conflict_state": "SYNCED",
                "last_action":         "",
                "last_result":         {},
                "last_verification":   {},
                "active_recovery":     "",
                "checkpoint_id":       "",
                "last_updated":        time.time(),
            }
            self._task_states.clear()

    def resolve_reference(self, reference: str, task_id: Optional[str] = None) -> str:
        """
        Resolves natural language references and pronouns ("it", "that", "this file", "same folder")
        against the active working context.
        """
        if not reference or not isinstance(reference, str):
            return reference
        ref = reference.strip().lower()
        ctx = self.snapshot(task_id)

        # Folder / Workspace pronouns
        if ref in ("same folder", "that folder", "this folder", "there", "wahi folder", "usme", "isme", "previous project"):
            return ctx.get("current_folder") or ctx.get("current_workspace") or reference

        # File pronouns
        if ref in ("it", "that", "this file", "that file", "the file", "the file i was working on", "ye file", "woh file", "same file", "us file"):
            return ctx.get("current_file") or ctx.get("current_application") or reference

        # Application pronouns
        if ref in ("that app", "the app", "the application", "that program", "us app", "woh app"):
            return ctx.get("current_application") or reference

        # Browser pronouns
        if ref in ("the browser", "that browser", "browser"):
            return ctx.get("current_browser") or "chrome"

        return reference


# ═══════════════════════════════════════════════════════════════════
# 5. EPISODIC MEMORY STORE (PAST EVENTS, FAILURES & RECOVERIES)
# ═══════════════════════════════════════════════════════════════════

class EpisodicMemoryStore:
    """
    SQLite-backed episodic memory for recording operational history:
    task outcomes, tool failures, recovery attempts, and application crashes.
    """

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._lock = threading.RLock()
        self._recent_hashes: Dict[str, float] = {}  # For deduplication
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS episodic_events (
                        id          INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id    TEXT UNIQUE,
                        event_type  TEXT NOT NULL,
                        task_id     TEXT,
                        tool        TEXT,
                        app_id      TEXT,
                        summary     TEXT NOT NULL,
                        details     TEXT,
                        success     INTEGER NOT NULL,
                        importance  INTEGER DEFAULT 3,
                        timestamp   REAL NOT NULL,
                        expires_at  REAL
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_type ON episodic_events(event_type)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_tool ON episodic_events(tool)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_app ON episodic_events(app_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_time ON episodic_events(timestamp)")
                conn.commit()
            finally:
                conn.close()

    def record_event(
        self,
        event_type: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
        tool: Optional[str] = None,
        app_id: Optional[str] = None,
        success: bool = True,
        importance: int = MemoryImportance.NORMAL,
        ttl_seconds: Optional[float] = None
    ) -> Optional[str]:
        """
        Records an episodic event with deduplication.
        If an identical event occurred within the last 5 seconds, it is deduplicated.
        """
        summary_clean = redact_sensitive_data(summary)
        details_json = redact_sensitive_data(json.dumps(details or {}))
        now = time.time()

        # Deduplication check
        content_hash = hashlib.sha256(f"{event_type}:{tool}:{app_id}:{summary_clean}".encode("utf-8")).hexdigest()
        with self._lock:
            last_time = self._recent_hashes.get(content_hash, 0.0)
            if now - last_time < 5.0:
                # Deduplicated
                return None
            self._recent_hashes[content_hash] = now
            if len(self._recent_hashes) > 1000:
                self._recent_hashes = {k: v for k, v in self._recent_hashes.items() if now - v < 60.0}

        event_id = f"ep_{uuid.uuid4().hex[:12]}"
        expires_at = (now + ttl_seconds) if ttl_seconds else None

        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                    INSERT INTO episodic_events (
                        event_id, event_type, task_id, tool, app_id, summary,
                        details, success, importance, timestamp, expires_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    event_id, event_type, task_id, tool, app_id, summary_clean,
                    details_json, 1 if success else 0, importance, now, expires_at
                ))
                conn.commit()
                return event_id
            finally:
                conn.close()

    def get_recent_events(
        self,
        limit: int = 10,
        event_type: Optional[str] = None,
        tool: Optional[str] = None,
        app_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                query = "SELECT * FROM episodic_events WHERE 1=1"
                params: List[Any] = []
                if event_type:
                    query += " AND event_type = ?"
                    params.append(event_type)
                if tool:
                    query += " AND tool = ?"
                    params.append(tool)
                if app_id:
                    query += " AND app_id = ?"
                    params.append(app_id)
                query += " ORDER BY timestamp DESC LIMIT ?"
                params.append(limit)

                cur = conn.execute(query, params)
                rows = cur.fetchall()
                results = []
                for r in rows:
                    results.append({
                        "event_id":   r["event_id"],
                        "event_type": r["event_type"],
                        "task_id":    r["task_id"],
                        "tool":       r["tool"],
                        "app_id":     r["app_id"],
                        "summary":    r["summary"],
                        "details":    json.loads(r["details"]) if r["details"] else {},
                        "success":    bool(r["success"]),
                        "importance": r["importance"],
                        "timestamp":  r["timestamp"],
                    })
                return results
            finally:
                conn.close()

    def decay_expired(self) -> int:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("DELETE FROM episodic_events WHERE expires_at IS NOT NULL AND expires_at < ?", (now,))
                deleted = cur.rowcount
                conn.commit()
                return deleted
            finally:
                conn.close()


# ═══════════════════════════════════════════════════════════════════
# 6. UNIFIED MEMORY MANAGER (SINGLETON COORDINATOR)
# ═══════════════════════════════════════════════════════════════════

class MemoryManager:
    """
    Authoritative cognitive memory coordinator for Nova Desktop Software.
    Unifies WorkingMemory, ConversationMemory, TaskMemory, EpisodicMemory, and LongTermMemory.
    Provides relevance-based ranking, context budgeting, deduplication, and sanitization.
    """

    def __init__(self, db_path: Optional[str] = None):
        backend_dir = os.environ.get("NOVA_USER_DATA", os.path.dirname(os.path.dirname(__file__)))
        db_name = MEMORY_CONFIG.get("db_path", "nova_memory.db")
        self.db_path = db_path or os.path.join(backend_dir, db_name)

        self.working_memory = WorkingMemory()
        self.conversation_store: MemoryProvider = SQLiteStore(self.db_path)
        self.episodic_store = EpisodicMemoryStore(self.db_path)

        self._lock = threading.RLock()
        logger.info(f"[MEMORY] MemoryManager initialized at {self.db_path}")

    # ── Working Memory Access ─────────────────────────────────────
    def get_working_context(self, task_id: Optional[str] = None) -> Dict[str, Any]:
        return self.working_memory.snapshot(task_id)

    def update_working_context(self, updates: Dict[str, Any], task_id: Optional[str] = None):
        self.working_memory.update(updates, task_id)

    def resolve_reference(self, reference: str, task_id: Optional[str] = None) -> str:
        return self.working_memory.resolve_reference(reference, task_id)

    # ── Conversation Memory Access ────────────────────────────────
    def add_conversation_message(self, session_id: str, role: str, content: str):
        self.conversation_store.add(session_id, role, content)

    def get_recent_conversation(self, session_id: str, limit: int = 10, max_tokens: int = 800) -> List[Dict[str, str]]:
        """
        Retrieves recent conversation messages constrained within a token budget.
        Approximates tokens as len(content) // 4.
        """
        raw_msgs = self.conversation_store.get(session_id, limit=limit)
        budget = max_tokens
        selected = []
        for msg in reversed(raw_msgs):
            cost = max(1, len(msg["content"]) // 4)
            if budget - cost < 0 and selected:
                break
            budget -= cost
            selected.append({"role": msg["role"], "content": msg["content"]})
        return list(reversed(selected))

    # ── Long-Term Memory Access ───────────────────────────────────
    def get_preference(self, key: str) -> Optional[str]:
        try:
            from modules.user_memory import get_user_memory
            return get_user_memory().get(key)
        except Exception:
            return None

    def save_preference(self, key: str, value: str, source: str = "user") -> bool:
        try:
            from modules.user_memory import get_user_memory
            return get_user_memory().save(key, value, source=source)
        except Exception:
            return False

    def get_all_preferences(self) -> List[Dict[str, Any]]:
        try:
            from modules.user_memory import get_user_memory
            return get_user_memory().get_all()
        except Exception:
            return []

    # ── Episodic Memory Access ────────────────────────────────────
    def record_episodic_event(
        self,
        event_type: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
        tool: Optional[str] = None,
        app_id: Optional[str] = None,
        success: bool = True,
        importance: int = MemoryImportance.NORMAL,
        ttl_seconds: Optional[float] = None
    ) -> Optional[str]:
        return self.episodic_store.record_event(
            event_type=event_type,
            summary=summary,
            details=details,
            task_id=task_id,
            tool=tool,
            app_id=app_id,
            success=success,
            importance=importance,
            ttl_seconds=ttl_seconds
        )

    def get_recent_episodic_events(self, limit: int = 5, tool: Optional[str] = None, app_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.episodic_store.get_recent_events(limit=limit, tool=tool, app_id=app_id)

    # ── Relevance-Based Retrieval & Ranking ───────────────────────
    def get_relevant_memories(
        self,
        query: str,
        task_id: Optional[str] = None,
        app_id: Optional[str] = None,
        max_results: int = 5
    ) -> List[Dict[str, Any]]:
        """
        Ranks and retrieves memories based on relevance:
        current task > active application > semantic query match > recency > importance.
        """
        candidates: List[Dict[str, Any]] = []
        q_lower = query.lower() if query else ""

        # 1. Check long-term user facts
        try:
            from modules.user_memory import get_user_memory
            um = get_user_memory()
            facts = um.get_all()
            for f in facts:
                k, v = f.get("key", "").lower(), f.get("value", "").lower()
                score = 0.0
                if k in q_lower or any(word in k for word in q_lower.split()):
                    score += 0.7
                if v in q_lower or any(word in v for word in q_lower.split() if len(word) > 3):
                    score += 0.5
                if score > 0:
                    candidates.append({
                        "type": MemoryType.LONG_TERM,
                        "key": f.get("key"),
                        "value": f.get("value"),
                        "score": score,
                        "importance": MemoryImportance.HIGH
                    })
        except Exception:
            pass

        # 2. Check recent episodic events
        events = self.episodic_store.get_recent_events(limit=15, app_id=app_id)
        for ev in events:
            score = 0.0
            if task_id and ev.get("task_id") == task_id:
                score += 0.8
            if app_id and ev.get("app_id") == app_id:
                score += 0.6
            sum_lower = ev.get("summary", "").lower()
            if q_lower and any(w in sum_lower for w in q_lower.split() if len(w) > 3):
                score += 0.4
            if score > 0:
                candidates.append({
                    "type": MemoryType.EPISODIC,
                    "event_type": ev.get("event_type"),
                    "summary": ev.get("summary"),
                    "success": ev.get("success"),
                    "score": score,
                    "importance": ev.get("importance", MemoryImportance.NORMAL)
                })

        # Rank by composite score (score * 0.7 + importance * 0.3)
        candidates.sort(key=lambda x: (x.get("score", 0.0) * 0.7 + (x.get("importance", 3) / 5.0) * 0.3), reverse=True)
        return candidates[:max_results]

    # ── Context Budget & LLM Context Construction ─────────────────
    def build_llm_context(
        self,
        user_message: str,
        session_id: str = "default",
        task_id: Optional[str] = None,
        max_char_budget: int = 2500
    ) -> str:
        """
        Builds a compact, budgeted context block for LLM prompt injection:
        1. Working memory state (app, window, folder, file)
        2. Relevant preferences & facts
        3. Relevant episodic history (past failures/recoveries)
        Protects token window and redacts sensitive data.
        """
        lines = []
        chars_used = 0

        # Section 1: Working Environment State
        w_ctx = self.get_working_context(task_id)
        w_lines = ["[RUNTIME WORKING CONTEXT]"]
        if w_ctx.get("current_application"):
            w_lines.append(f"  • Active App: {w_ctx['current_application']}")
        if w_ctx.get("current_window"):
            w_lines.append(f"  • Active Window: {w_ctx['current_window']}")
        if w_ctx.get("current_folder"):
            w_lines.append(f"  • Active Folder: {w_ctx['current_folder']}")
        if w_ctx.get("current_file"):
            w_lines.append(f"  • Active File: {w_ctx['current_file']}")
        if w_ctx.get("current_browser"):
            w_lines.append(f"  • Browser: {w_ctx['current_browser']} ({w_ctx.get('current_url', '')})")

        w_str = "\n".join(w_lines)
        if len(w_lines) > 1:
            lines.append(w_str)
            chars_used += len(w_str)

        # Section 2: Relevant Memories
        active_app = w_ctx.get("current_application")
        rel = self.get_relevant_memories(user_message, task_id=task_id, app_id=active_app, max_results=4)
        if rel:
            m_lines = ["[RELEVANT MEMORY]"]
            for m in rel:
                if m.get("type") == MemoryType.LONG_TERM:
                    m_lines.append(f"  • Preference: {m.get('key')} = {m.get('value')}")
                elif m.get("type") == MemoryType.EPISODIC:
                    status = "OK" if m.get("success") else "FAILED"
                    m_lines.append(f"  • Past Event ({status}): {m.get('summary')}")
            m_str = "\n".join(m_lines)
            if chars_used + len(m_str) < max_char_budget:
                lines.append(m_str)
                chars_used += len(m_str)

        # Sanitize and return
        final_block = "\n\n".join(lines)
        return redact_sensitive_data(final_block)

    # ── Maintenance & Compaction ──────────────────────────────────
    def cleanup(self) -> Dict[str, int]:
        """Runs periodic cleanup: decays expired episodic memories and trims logs."""
        decayed = self.episodic_store.decay_expired()
        return {"decayed_episodic_events": decayed}


# ── Global Singleton Access ────────────────────────────────────────

_memory_provider_instance: Optional[MemoryProvider] = None
_memory_manager_instance: Optional[MemoryManager] = None

def get_memory() -> MemoryProvider:
    """Get the configured MemoryProvider instance (backward compatible)."""
    global _memory_provider_instance
    if _memory_provider_instance is None:
        provider_name = MEMORY_CONFIG.get("provider", "sqlite")
        provider_class = PROVIDERS.get(provider_name, SQLiteStore)
        try:
            _memory_provider_instance = provider_class()
            logger.info(f"MemoryProvider initialized: {provider_name}")
        except Exception as e:
            logger.warning(f"Memory provider '{provider_name}' failed ({e}), falling back to in_memory")
            _memory_provider_instance = InMemoryStore()
    return _memory_provider_instance


def get_memory_manager() -> MemoryManager:
    """Get the authoritative MemoryManager singleton."""
    global _memory_manager_instance
    if _memory_manager_instance is None:
        _memory_manager_instance = MemoryManager()
    return _memory_manager_instance
