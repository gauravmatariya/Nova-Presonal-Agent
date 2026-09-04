"""
NOVA Memory Module — Pluggable Conversation Memory
═══════════════════════════════════════════════════════

Stores conversation history per session so NOVA has context.
Providers: in_memory | sqlite | redis

To switch: change "memory.provider" in nova.config.json.
"""

import os
import json
import time
import logging
from abc import ABC, abstractmethod
from typing import List, Dict, Optional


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


# ── Base Interface ────────────────────────────────────────────────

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
        """Returns messages in the format expected by LLM APIs."""
        msgs = self.get(session_id, limit=max_history)
        return [{"role": m["role"], "content": m["content"]} for m in msgs]


# ── Provider: In-Memory (default, resets on restart) ─────────────

class InMemoryStore(MemoryProvider):
    """Simple dict-based memory. Fast, no dependencies, resets on restart."""

    def __init__(self):
        self._store: Dict[str, List[Dict]] = {}

    def add(self, session_id: str, role: str, content: str) -> None:
        if session_id not in self._store:
            self._store[session_id] = []
        self._store[session_id].append({
            "role": role, "content": content, "timestamp": time.time()
        })
        # Trim to max
        if len(self._store[session_id]) > MAX_MESSAGES:
            self._store[session_id] = self._store[session_id][-MAX_MESSAGES:]

    def get(self, session_id: str, limit: int = 10) -> List[Dict]:
        msgs = self._store.get(session_id, [])
        return msgs[-limit:] if limit else msgs

    def clear(self, session_id: str) -> None:
        self._store.pop(session_id, None)


# ── Provider: SQLite (persistent across restarts) ─────────────────

class SQLiteStore(MemoryProvider):
    """
    Persistent conversation memory using SQLite.
    Stored at the path configured in nova.config.json → memory.db_path.
    """

    def __init__(self):
        import sqlite3
        db_path = MEMORY_CONFIG.get("db_path", "nova_memory.db")
        # Resolve relative to backend dir or NOVA_USER_DATA
        backend_dir = os.environ.get("NOVA_USER_DATA", os.path.dirname(os.path.dirname(__file__)))
        self.db_path = os.path.join(backend_dir, db_path)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._init_db()

    def _init_db(self):
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                session   TEXT    NOT NULL,
                role      TEXT    NOT NULL,
                content   TEXT    NOT NULL,
                timestamp REAL    NOT NULL
            )
        """)
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_session ON messages(session)")
        self._conn.commit()

    def add(self, session_id: str, role: str, content: str) -> None:
        self._conn.execute(
            "INSERT INTO messages (session, role, content, timestamp) VALUES (?, ?, ?, ?)",
            (session_id, role, content, time.time())
        )
        self._conn.commit()
        # Trim old messages
        self._conn.execute("""
            DELETE FROM messages WHERE session = ? AND id NOT IN (
                SELECT id FROM messages WHERE session = ? ORDER BY id DESC LIMIT ?
            )
        """, (session_id, session_id, MAX_MESSAGES))
        self._conn.commit()

    def get(self, session_id: str, limit: int = 10) -> List[Dict]:
        cur = self._conn.execute(
            "SELECT role, content, timestamp FROM messages WHERE session = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit)
        )
        rows = cur.fetchall()
        # Return in chronological order
        return [{"role": r[0], "content": r[1], "timestamp": r[2]} for r in reversed(rows)]

    def clear(self, session_id: str) -> None:
        self._conn.execute("DELETE FROM messages WHERE session = ?", (session_id,))
        self._conn.commit()


# ── Provider: Redis (high-performance, distributed) ───────────────

class RedisStore(MemoryProvider):
    """
    Redis-backed memory. High performance, supports multiple sessions/users.
    Requires: pip install redis && redis-server running.
    Set REDIS_URL env var (default: redis://localhost:6379).
    """

    def __init__(self):
        import redis
        url = os.environ.get("REDIS_URL", "redis://localhost:6379")
        self._r = redis.from_url(url)
        self._ttl = 60 * 60 * 24  # 24h TTL per session

    def _key(self, session_id: str) -> str:
        return f"nova:memory:{session_id}"

    def add(self, session_id: str, role: str, content: str) -> None:
        key = self._key(session_id)
        entry = json.dumps({"role": role, "content": content, "timestamp": time.time()})
        self._r.rpush(key, entry)
        self._r.ltrim(key, -MAX_MESSAGES, -1)
        self._r.expire(key, self._ttl)

    def get(self, session_id: str, limit: int = 10) -> List[Dict]:
        key = self._key(session_id)
        raw = self._r.lrange(key, -limit, -1)
        return [json.loads(m) for m in raw]

    def clear(self, session_id: str) -> None:
        self._r.delete(self._key(session_id))


# ── Provider Registry ─────────────────────────────────────────────

PROVIDERS = {
    "in_memory": InMemoryStore,
    "sqlite":    SQLiteStore,
    "redis":     RedisStore,
}

# ── Singleton ──────────────────────────────────────────────────────

_memory_instance: Optional[MemoryProvider] = None

def get_memory() -> MemoryProvider:
    """Get the configured memory instance (singleton)."""
    global _memory_instance
    if _memory_instance is None:
        provider_name = MEMORY_CONFIG.get("provider", "sqlite")
        provider_class = PROVIDERS.get(provider_name, SQLiteStore)
        try:
            _memory_instance = provider_class()
            logger.info(f"Memory initialized: {provider_name}")
        except Exception as e:
            logger.warning(f"Memory provider '{provider_name}' failed ({e}), falling back to in_memory")
            _memory_instance = InMemoryStore()
    return _memory_instance
