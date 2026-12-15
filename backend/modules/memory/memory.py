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
_CONFIG_PATH = os.environ.get("NOVA_CONFIG_PATH", os.path.join(os.path.dirname(__file__), "../../../nova.config.json"))

def _load_config() -> dict:
    try:
        with open(_CONFIG_PATH, encoding='utf-8-sig') as f:
            return json.load(f)
    except Exception:
        return {}

CONFIG = _load_config()
MEMORY_CONFIG = CONFIG.get("memory", {})
MAX_MESSAGES = MEMORY_CONFIG.get("max_messages", 100)


def migrate_memory_table(destination, legacy, table):
    """Import a legacy project/history table once without replacing current records."""
    if table not in {"nova_projects", "nova_task_episodes"}:
        raise ValueError("Unsupported memory table")
    if os.environ.get("NOVA_USER_DATA"):
        return  # Never import a shared installation into an authenticated profile.
    source = Path(legacy).resolve()
    if not source.is_file() or source == Path(destination).resolve():
        return
    from contextlib import closing
    with closing(sqlite3.connect(Path(destination).resolve().as_uri(), uri=True, timeout=10)) as conn:
        conn.execute("ATTACH DATABASE ? AS legacy", (source.as_uri() + "?mode=ro",))
        if not conn.execute("SELECT 1 FROM legacy.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return
        with conn:
            conn.execute("CREATE TABLE IF NOT EXISTS memory_migrations (source TEXT, table_name TEXT, PRIMARY KEY(source, table_name))")
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM memory_migrations WHERE source=? AND table_name=?", (str(source), table)).fetchone():
                return
            columns = [row[1] for row in conn.execute(f'PRAGMA main.table_info("{table}")')]
            old_columns = {row[1] for row in conn.execute(f'PRAGMA legacy.table_info("{table}")')}
            shared = ','.join('"' + col.replace('"', '""') + '"' for col in columns if col in old_columns)
            conn.execute(f'INSERT OR IGNORE INTO main."{table}" ({shared}) SELECT {shared} FROM legacy."{table}"')
            conn.execute("INSERT INTO memory_migrations VALUES (?,?)", (str(source), table))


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
    WORKING           = "WORKING"
    CONVERSATION      = "CONVERSATION"
    SESSION           = "SESSION"
    GOAL              = "GOAL"
    TASK              = "TASK"
    PROJECT           = "PROJECT"
    EPISODIC          = "EPISODIC"
    SEMANTIC          = "SEMANTIC"
    ENTITY            = "ENTITY"
    PREFERENCE        = "PREFERENCE"
    FAILURE           = "FAILURE"
    DECISION          = "DECISION"
    CORRECTION        = "CORRECTION"
    AGENT_PERFORMANCE = "AGENT_PERFORMANCE"
    WORLD_STATE       = "WORLD_STATE"
    PROCEDURAL        = "PROCEDURAL"
    LONG_TERM         = "LONG_TERM"
    SYSTEM            = "SYSTEM"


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
    workspace: str = ""
    tags: List[str] = field(default_factory=list)
    sensitivity: str = "internal"  # "public", "internal", "sensitive"

    @property
    def structuredData(self) -> Dict[str, Any]:
        return self.structured_data

    @structuredData.setter
    def structuredData(self, val: Dict[str, Any]):
        self.structured_data = val

    @property
    def lastAccessed(self) -> float:
        return self.last_accessed

    @lastAccessed.setter
    def lastAccessed(self, val: float):
        self.last_accessed = val

    @property
    def expiresAt(self) -> Optional[float]:
        return self.expires_at

    @expiresAt.setter
    def expiresAt(self, val: Optional[float]):
        self.expires_at = val

    @property
    def taskId(self) -> Optional[str]:
        return self.task_id

    @taskId.setter
    def taskId(self, val: Optional[str]):
        self.task_id = val

    @property
    def applicationId(self) -> Optional[str]:
        return self.application_id

    @applicationId.setter
    def applicationId(self, val: Optional[str]):
        self.application_id = val

    def is_expired(self, current_time: Optional[float] = None) -> bool:
        if self.expires_at is None:
            return False
        now = current_time if current_time is not None else time.time()
        return now > self.expires_at

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["structuredData"] = self.structured_data
        d["lastAccessed"] = self.last_accessed
        d["expiresAt"] = self.expires_at
        d["taskId"] = self.task_id
        d["applicationId"] = self.application_id
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MemoryEntry":
        clean = dict(data)
        if "structuredData" in clean and "structured_data" not in clean:
            clean["structured_data"] = clean["structuredData"]
        if "lastAccessed" in clean and "last_accessed" not in clean:
            clean["last_accessed"] = clean["lastAccessed"]
        if "expiresAt" in clean and "expires_at" not in clean:
            clean["expires_at"] = clean["expiresAt"]
        if "taskId" in clean and "task_id" not in clean:
            clean["task_id"] = clean["taskId"]
        if "applicationId" in clean and "application_id" not in clean:
            clean["application_id"] = clean["applicationId"]
        return cls(**{k: v for k, v in clean.items() if k in cls.__dataclass_fields__})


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
            backend_dir = os.environ.get("NOVA_USER_DATA", os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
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
                conn.execute("""CREATE TABLE IF NOT EXISTS message_vectors (
                    message_id INTEGER PRIMARY KEY, model TEXT NOT NULL, vector BLOB NOT NULL)""")
                conn.execute("""CREATE TRIGGER IF NOT EXISTS clear_message_vector AFTER DELETE ON messages
                    BEGIN DELETE FROM message_vectors WHERE message_id=OLD.id; END""")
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

_KEY_MAP = {
    "current_goal":        "currentGoal",
    "current_intent":      "currentIntent",
    "current_task_id":     "currentTaskId",
    "current_task":        "currentTask",
    "current_application": "currentApplication",
    "current_process":     "currentProcess",
    "current_window":      "currentWindow",
    "current_browser":     "currentBrowser",
    "current_url":         "currentURL",
    "current_workspace":   "currentWorkspace",
    "current_folder":      "currentFolder",
    "current_file":        "currentFile",
    "last_action":         "lastAction",
    "last_result":         "lastResult",
    "last_verification":   "lastVerification",
    "active_recovery":     "activeRecovery",
    "checkpoint_id":       "checkpointId",
    "active_checkpoint":   "activeCheckpoint",
}

_REV_KEY_MAP = {v: k for k, v in _KEY_MAP.items()}
_REV_KEY_MAP["checkpointId"] = "checkpoint_id"
_REV_KEY_MAP["activeCheckpoint"] = "checkpoint_id"
_REV_KEY_MAP["currentURL"] = "current_url"


class WorkingMemory:
    """
    Fast, thread-safe in-memory runtime context object for the active Windows environment.
    Maintains foreground context, per-task isolated states, and reference resolution.
    Supports both snake_case and camelCase keys transparently.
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
        self._sync_dual_keys(self._global_state)
        # Task-scoped isolated states for concurrent & background tasks
        self._task_states: Dict[str, Dict[str, Any]] = {}

    def _sync_dual_keys(self, target: Dict[str, Any]):
        """Populates both camelCase and snake_case equivalents in the dict."""
        for sk, ck in _KEY_MAP.items():
            if sk in target and ck not in target:
                target[ck] = target[sk]
            elif ck in target and sk not in target:
                target[sk] = target[ck]

    def update(self, updates: Dict[str, Any], task_id: Optional[str] = None):
        """Updates working context, propagating both to task scope and active foreground."""
        with self._lock:
            clean_updates = {}
            for k, v in updates.items():
                val = redact_sensitive_data(v) if isinstance(v, str) else v
                clean_updates[k] = val
                # Sync dual key
                if k in _KEY_MAP:
                    clean_updates[_KEY_MAP[k]] = val
                elif k in _REV_KEY_MAP:
                    clean_updates[_REV_KEY_MAP[k]] = val

            self._global_state.update(clean_updates)
            self._global_state["last_updated"] = time.time()

            if task_id:
                if task_id not in self._task_states:
                    self._task_states[task_id] = dict(self._global_state)
                self._task_states[task_id].update(clean_updates)
                self._task_states[task_id]["last_updated"] = time.time()

    def get(self, key: str, task_id: Optional[str] = None, default: Any = None) -> Any:
        with self._lock:
            store = self._task_states[task_id] if (task_id and task_id in self._task_states) else self._global_state
            if key in store:
                return store[key]
            # Check mapped key
            alt_key = _KEY_MAP.get(key) or _REV_KEY_MAP.get(key)
            if alt_key and alt_key in store:
                return store[alt_key]
            return default

    def snapshot(self, task_id: Optional[str] = None) -> Dict[str, Any]:
        """Returns a snapshot copy of current context."""
        with self._lock:
            if task_id and task_id in self._task_states:
                return dict(self._task_states[task_id])
            return dict(self._global_state)

    def set_task_context(self, task_id: str, context: Dict[str, Any]):
        with self._lock:
            cl = dict(context)
            self._sync_dual_keys(cl)
            self._task_states[task_id] = cl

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
            self._sync_dual_keys(self._global_state)
            self._task_states.clear()

    def resolve_reference_detailed(self, reference: str, task_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Resolves natural references with ambiguity detection and confidence score.
        Returns:
            {
                "resolved": str,
                "target_type": str,
                "ambiguous": bool,
                "candidates": List[str],
                "confidence": float
            }
        """
        if not reference or not isinstance(reference, str):
            return {"resolved": reference, "target_type": "unknown", "ambiguous": False, "candidates": [], "confidence": 0.0}

        ref = reference.strip().lower()
        ctx = self.snapshot(task_id)

        # Possessive pronouns: "iski", "uski", "iska", "uska" → active project/workspace
        if ref in ("iski", "uski", "iska", "uska", "iski file", "uski file",
                   "current project", "active project", "this project wala",
                   "ye project", "ye wala project", "same wala"):
            # Resolve to active project from context or persistent store
            target = ctx.get("current_project") or ctx.get("current_folder") or ctx.get("current_workspace") or ""
            target_type = "project"
            # Try persistent project memory if in-memory context is empty
            if not target:
                try:
                    from modules.nova_project_memory import get_project_memory_store
                    pm = get_project_memory_store()
                    recent = pm.get_recent(limit=1)
                    if recent:
                        target = recent[0].workspace_path or recent[0].name
                        target_type = "project"
                except Exception:
                    pass
            candidates = [c for c in [ctx.get("current_project"), ctx.get("current_folder"), ctx.get("current_workspace")] if c]
            return {
                "resolved": target or reference,
                "target_type": target_type,
                "ambiguous": False,
                "candidates": candidates,
                "confidence": 0.95 if target else 0.2
            }

        # Folder / Workspace pronouns
        if ref in ("same folder", "that folder", "this folder", "there", "wahi folder", "usme", "isme", "previous project", "same project", "the project", "that project"):
            target = ctx.get("current_folder") or ctx.get("current_workspace") or ""
            candidates = [c for c in [ctx.get("current_folder"), ctx.get("current_workspace")] if c]
            return {
                "resolved": target or reference,
                "target_type": "folder",
                "ambiguous": False,
                "candidates": candidates,
                "confidence": 0.95 if target else 0.2
            }

        # Browser pronouns
        if ref in ("the browser", "that browser", "browser"):
            target = ctx.get("current_browser") or "chrome"
            return {
                "resolved": target,
                "target_type": "browser",
                "ambiguous": False,
                "candidates": [target],
                "confidence": 0.95
            }

        # Window pronouns
        if ref in ("that window", "the window", "this window", "woh window"):
            target = ctx.get("current_window") or ""
            return {
                "resolved": target or reference,
                "target_type": "window",
                "ambiguous": False,
                "candidates": [target] if target else [],
                "confidence": 0.9 if target else 0.2
            }

        # Action / Repeat pronouns
        if ref in ("continue", "do it again", "repeat it", "phir se", "phir se karo", "repeat", "wahi karo"):
            target = ctx.get("last_action") or ""
            return {
                "resolved": target or reference,
                "target_type": "action",
                "ambiguous": False,
                "candidates": [target] if target else [],
                "confidence": 0.9 if target else 0.2
            }

        # Result pronouns
        if ref in ("the result", "that result", "result", "the output", "output"):
            target = ctx.get("last_result") or ""
            res_str = json.dumps(target) if isinstance(target, dict) else str(target)
            return {
                "resolved": res_str or reference,
                "target_type": "result",
                "ambiguous": False,
                "candidates": [res_str] if res_str else [],
                "confidence": 0.9 if target else 0.2
            }

        # App pronouns
        if ref in ("that app", "the app", "the application", "that program", "us app", "woh app"):
            target = ctx.get("current_application") or ""
            return {
                "resolved": target or reference,
                "target_type": "application",
                "ambiguous": False,
                "candidates": [target] if target else [],
                "confidence": 0.95 if target else 0.2
            }

        # File pronouns (explicit)
        if ref in ("this file", "that file", "the file", "the file i was working on", "ye file", "woh file", "same file", "us file"):
            target = ctx.get("current_file") or ""
            return {
                "resolved": target or reference,
                "target_type": "file",
                "ambiguous": False,
                "candidates": [target] if target else [],
                "confidence": 0.95 if target else 0.2
            }

        # Generic pronouns ("it", "that", "this", "the previous one", "usko", "isko")
        if ref in ("it", "that", "this", "the previous one", "usko", "isko"):
            active_file = ctx.get("current_file", "")
            active_app = ctx.get("current_application", "")
            candidates = [c for c in [active_file, active_app] if c]

            if active_file:
                return {
                    "resolved": active_file,
                    "target_type": "file",
                    "ambiguous": False,
                    "candidates": candidates,
                    "confidence": 0.9
                }
            elif active_app:
                return {
                    "resolved": active_app,
                    "target_type": "application",
                    "ambiguous": False,
                    "candidates": candidates,
                    "confidence": 0.9
                }
            else:
                return {
                    "resolved": reference,
                    "target_type": "unknown",
                    "ambiguous": True,
                    "candidates": [],
                    "confidence": 0.1
                }

        return {
            "resolved": reference,
            "target_type": "unknown",
            "ambiguous": False,
            "candidates": [],
            "confidence": 0.5
        }

    def resolve_reference(self, reference: str, task_id: Optional[str] = None) -> str:
        """
        Resolves natural language references and pronouns ("it", "that", "this file", "same folder")
        against the active working context.
        """
        detailed = self.resolve_reference_detailed(reference, task_id)
        return detailed["resolved"]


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
# 5b. AGENT STRATEGY & FAILURE LEARNING MEMORY (Spec Section 21-22)
# ═══════════════════════════════════════════════════════════════════

class AgentStrategyMemoryStore:
    """
    Tracks agent execution strategy performance and known-good methods.
    Allows specialist agents to prefer verified successful strategies (e.g. AppX vs Win32,
    DOM query vs Accessibility tree) without model fine-tuning.
    """
    def __init__(self, db_path: str):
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
                    CREATE TABLE IF NOT EXISTS agent_strategies (
                        agent_id      TEXT NOT NULL,
                        domain        TEXT NOT NULL,
                        tool          TEXT NOT NULL,
                        strategy      TEXT NOT NULL,
                        success_count INTEGER DEFAULT 0,
                        failure_count INTEGER DEFAULT 0,
                        last_error    TEXT,
                        last_used     REAL NOT NULL,
                        PRIMARY KEY (agent_id, domain, tool, strategy)
                    )
                """)
                conn.commit()
            finally:
                conn.close()

    def record_outcome(
        self,
        agent_id: str,
        domain: str,
        tool: str,
        strategy: str,
        success: bool,
        error: str = "",
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                if success:
                    conn.execute("""
                        INSERT INTO agent_strategies (agent_id, domain, tool, strategy, success_count, failure_count, last_error, last_used)
                        VALUES (?, ?, ?, ?, 1, 0, '', ?)
                        ON CONFLICT(agent_id, domain, tool, strategy) DO UPDATE SET
                            success_count = success_count + 1,
                            last_used = ?
                    """, (agent_id, domain, tool, strategy, now, now))
                else:
                    err_clean = redact_sensitive_data(error[:200])
                    conn.execute("""
                        INSERT INTO agent_strategies (agent_id, domain, tool, strategy, success_count, failure_count, last_error, last_used)
                        VALUES (?, ?, ?, ?, 0, 1, ?, ?)
                        ON CONFLICT(agent_id, domain, tool, strategy) DO UPDATE SET
                            failure_count = failure_count + 1,
                            last_error = ?,
                            last_used = ?
                    """, (agent_id, domain, tool, strategy, err_clean, now, err_clean, now))
                conn.commit()
            finally:
                conn.close()

    def get_preferred_strategy(self, agent_id: str, domain: str, tool: str) -> Optional[str]:
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("""
                    SELECT strategy, (success_count - failure_count) as net_score
                    FROM agent_strategies
                    WHERE agent_id = ? AND domain = ? AND tool = ?
                    ORDER BY net_score DESC, last_used DESC
                    LIMIT 1
                """, (agent_id, domain, tool))
                row = cur.fetchone()
                if row and row["net_score"] >= 0:
                    return row["strategy"]
                return None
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

    def __init__(self, db_path: Optional[str] = None, task_store: Optional[Any] = None):
        backend_dir = os.environ.get("NOVA_USER_DATA", os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
        db_name = MEMORY_CONFIG.get("db_path", "nova_memory.db")
        self.db_path = db_path or os.path.join(backend_dir, db_name)

        self.working_memory = WorkingMemory()
        self.conversation_store: MemoryProvider = SQLiteStore(self.db_path)
        self.episodic_store = EpisodicMemoryStore(self.db_path)
        self.strategy_store = AgentStrategyMemoryStore(self.db_path)
        self._local_preferences: Dict[str, str] = {}

        from modules.nova_resume import TaskStore
        self.task_store = task_store or TaskStore(db_path=Path(self.db_path))

        self._lock = threading.RLock()
        logger.info(f"[MEMORY] MemoryManager initialized at {self.db_path}")

    # ── Canonical Conceptual API Methods ──────────────────────────

    def add(self, item_or_type: Any = None, **kwargs) -> Any:
        """
        Polymorphic memory addition: accepts a MemoryEntry instance, conversation message,
        episodic event, or long-term preference.
        """
        if isinstance(item_or_type, MemoryEntry):
            if item_or_type.type == MemoryType.CONVERSATION:
                self.conversation_store.add(kwargs.get("session_id", "default"), item_or_type.source or "user", item_or_type.content)
                return item_or_type.id
            elif item_or_type.type == MemoryType.EPISODIC:
                return self.record_episodic_event(
                    event_type=item_or_type.tags[0] if item_or_type.tags else "general",
                    summary=item_or_type.content,
                    details=item_or_type.structured_data,
                    task_id=item_or_type.task_id,
                    app_id=item_or_type.application_id,
                    importance=item_or_type.importance,
                    ttl_seconds=(item_or_type.expires_at - time.time()) if item_or_type.expires_at else None
                )
            elif item_or_type.type == MemoryType.LONG_TERM:
                self.save_preference(item_or_type.content, json.dumps(item_or_type.structured_data) if item_or_type.structured_data else item_or_type.content)
                return item_or_type.id
            elif item_or_type.type == MemoryType.WORKING:
                self.update_working_context(item_or_type.structured_data, task_id=item_or_type.task_id)
                return item_or_type.id
            return item_or_type.id

        # Parameter-based dispatch
        mtype = kwargs.get("type", item_or_type)
        if mtype == MemoryType.CONVERSATION or ("role" in kwargs and "content" in kwargs):
            self.conversation_store.add(kwargs.get("session_id", "default"), kwargs.get("role", "user"), kwargs.get("content", ""))
            return kwargs.get("content", "")
        elif mtype == MemoryType.EPISODIC or "event_type" in kwargs:
            return self.record_episodic_event(
                event_type=kwargs.get("event_type", "event"),
                summary=kwargs.get("summary", ""),
                details=kwargs.get("details"),
                task_id=kwargs.get("task_id"),
                tool=kwargs.get("tool"),
                app_id=kwargs.get("app_id"),
                success=kwargs.get("success", True),
                importance=kwargs.get("importance", MemoryImportance.NORMAL),
                ttl_seconds=kwargs.get("ttl_seconds")
            )
        elif mtype == MemoryType.LONG_TERM or ("key" in kwargs and "value" in kwargs):
            self.save_preference(kwargs["key"], kwargs["value"], source=kwargs.get("source", "user"))
            return kwargs.get("key")
        elif mtype == MemoryType.WORKING or "updates" in kwargs:
            self.update_working_context(kwargs.get("updates", {}), task_id=kwargs.get("task_id"))
            return "working_context_updated"

        return None

    def retrieve(self, key_or_id: str, task_id: Optional[str] = None, session_id: Optional[str] = None, **kwargs) -> Any:
        """
        Retrieves context or entries by key, task_id, or preference key.
        """
        # 1. Check working memory
        val = self.working_memory.get(key_or_id, task_id=task_id)
        if val is not None and val != "":
            return val

        # 2. Check preferences
        pref = self.get_preference(key_or_id)
        if pref is not None:
            return pref

        # 3. Check episodic events
        events = self.episodic_store.get_recent_events(limit=20)
        for ev in events:
            if ev.get("event_id") == key_or_id:
                return ev

        # 4. Check conversation
        if session_id:
            return self.get_recent_conversation(session_id, limit=kwargs.get("limit", 10))

        return None

    def update(self, key_or_id: str, updates: Any, task_id: Optional[str] = None, **kwargs) -> bool:
        """Updates working context, preferences, or tasks."""
        if isinstance(updates, dict):
            self.update_working_context(updates, task_id=task_id)
            return True
        elif isinstance(updates, str):
            return self.save_preference(key_or_id, updates)
        return False

    def delete(self, key_or_id: str, task_id: Optional[str] = None, session_id: Optional[str] = None, **kwargs) -> bool:
        """Deletes task context, conversation session, or user preference."""
        if kwargs.get("type") == "session" or key_or_id.startswith("session_") or session_id:
            self.conversation_store.clear(session_id or key_or_id)
            return True
        if kwargs.get("type") == "task" or key_or_id.startswith("task_") or task_id:
            self.working_memory.remove_task(task_id or key_or_id)
            return True
        try:
            from modules.user_memory import get_user_memory
            get_user_memory().delete(key_or_id)
            return True
        except Exception:
            pass
        return False

    def search(self, query: str, task_id: Optional[str] = None, app_id: Optional[str] = None, max_results: int = 5, **kwargs) -> List[Dict[str, Any]]:
        """Semantic and keyword search across memories."""
        return self.get_relevant_memories(query, task_id=task_id, app_id=app_id, max_results=max_results)

    def rank(self, candidates: List[Dict[str, Any]], query: str = "", task_id: Optional[str] = None, app_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Ranks candidate memories by task relevance, app relevance, recency, importance, and query matching.
        """
        q_words = [w.lower() for w in query.split() if len(w) > 2] if query else []
        for c in candidates:
            score = c.get("score", 0.0)
            if task_id and c.get("task_id") == task_id:
                score += 0.8
            if app_id and (c.get("app_id") == app_id or c.get("applicationId") == app_id):
                score += 0.6
            if q_words:
                text = str(c.get("summary", "") or c.get("content", "") or c.get("value", "")).lower()
                matches = sum(1 for w in q_words if w in text)
                score += 0.3 * matches
            importance = c.get("importance", MemoryImportance.NORMAL)
            confidence = c.get("confidence", 0.8)
            c["_rank_score"] = score * 0.5 + (importance / 5.0) * 0.3 + (confidence * 0.2)

        candidates.sort(key=lambda x: x.get("_rank_score", 0.0), reverse=True)
        return candidates

    def record_agent_strategy(self, agent_id: str, domain: str, tool: str, strategy: str, success: bool, error: str = "") -> None:
        """Records agent strategy success or failure for operational learning."""
        self.strategy_store.record_outcome(agent_id, domain, tool, strategy, success, error)

    def get_preferred_agent_strategy(self, agent_id: str, domain: str, tool: str) -> Optional[str]:
        """Retrieves known-good strategy for given agent, domain, and tool."""
        return self.strategy_store.get_preferred_strategy(agent_id, domain, tool)

    def resolve_memory_conflict(self, candidates: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Arbitrates conflicting memories based on Spec Section 17 hierarchy:
          1. Current verified world state (1.0)
          2. Latest explicit user correction (0.9)
          3. Latest verified task result (0.8)
          4. Recent conversation (0.7)
          5. Older semantic memory (0.5)
          6. Weak inference (0.3)
        """
        if not candidates:
            return None

        priority_order = {
            "world_state": 1.0,
            "user_correction": 0.9,
            "correction": 0.9,
            "verified_result": 0.8,
            "verified": 0.8,
            "conversation": 0.7,
            "recent_turn": 0.7,
            "semantic": 0.5,
            "preference": 0.5,
            "inference": 0.3,
        }

        def score_candidate(cand: Dict[str, Any]) -> float:
            source = str(cand.get("source", "inference")).lower()
            base = priority_order.get(source, 0.3)
            ts = cand.get("timestamp", 0)
            if ts and (time.time() - ts) < 3600:
                base += 0.05
            return base

        sorted_cands = sorted(candidates, key=score_candidate, reverse=True)
        return sorted_cands[0]

    def summarize(self, task_id: Optional[str] = None, session_id: Optional[str] = None) -> str:
        """
        Produces a compact, human-readable summary of a task or conversation.
        For a task:
          GOAL: ...
          COMPLETED: ...
          CURRENT: ...
          FAILED: ...
          RECOVERED: ...
          NEXT: ...
        """
        if task_id:
            try:
                task_data = self.task_store.get_task(task_id)
                if task_data:
                    goal = task_data.get("goal", "Unknown goal")
                    graph = task_data.get("graph", {})
                    nodes = graph.get("nodes", {})
                    order = graph.get("order", list(nodes.keys()))

                    completed = []
                    failed = []
                    current = None
                    next_node = None

                    for nid in order:
                        n = nodes.get(nid, {})
                        st = n.get("status")
                        desc = n.get("description", nid)
                        if st in ("SUCCESS", "COMPLETED"):
                            completed.append(desc)
                        elif st in ("RUNNING", "ACTIVE"):
                            current = desc
                        elif st in ("FAILED", "ERROR"):
                            failed.append(desc)
                        elif st in ("PENDING", "READY", "WAITING") and not next_node:
                            next_node = desc

                    rec_events = self.episodic_store.get_recent_events(limit=5)
                    recoveries = [e["summary"] for e in rec_events if e.get("event_type") == "recovery_attempted"]

                    lines = [
                        f"GOAL: {goal}",
                        f"COMPLETED: {', '.join(completed) if completed else 'None'}",
                        f"CURRENT: {current or 'None'}",
                    ]
                    if failed:
                        lines.append(f"FAILED: {', '.join(failed)}")
                    if recoveries:
                        lines.append(f"RECOVERED: {recoveries[-1]}")
                    if next_node:
                        lines.append(f"NEXT: {next_node}")
                    return "\n".join(lines)
            except Exception as e:
                logger.warning(f"[MEMORY] Task summarization fallback: {e}")

            w = self.get_working_context(task_id)
            return (
                f"GOAL: {w.get('current_goal') or 'Active Task'}\n"
                f"CURRENT: {w.get('current_task') or 'Execution'}\n"
                f"APP: {w.get('current_application') or 'None'}"
            )

        if session_id:
            recent = self.get_recent_conversation(session_id, limit=6, max_tokens=300)
            if not recent:
                return "CONVERSATION SUMMARY: No active conversation."
            return "CONVERSATION SUMMARY:\n" + "\n".join([f"  {m['role'].upper()}: {m['content']}" for m in recent])

        return "SUMMARY: No task_id or session_id provided."

    def compact(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Compacts conversation memory and prunes expired episodic items."""
        decayed = self.episodic_store.decay_expired()
        res = {"decayed_episodic_events": decayed}
        if session_id:
            res["session_id"] = session_id
            res["remaining_messages"] = len(self.conversation_store.get(session_id, limit=MAX_MESSAGES))
        return res

    def persist(self) -> bool:
        """
        Forces synchronization and persistence across all persistent memory stores.
        Guarantees safety: never crashes Nova on persistence failures; logs MEMORY_PERSISTENCE_ERROR.
        """
        success = True
        with self._lock:
            try:
                if isinstance(self.conversation_store, SQLiteStore):
                    conn = self.conversation_store._get_conn()
                    try:
                        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                    finally:
                        conn.close()
            except Exception as e:
                logger.error(f"[MEMORY_PERSISTENCE_ERROR] Conversation store sync failed: {e}")
                success = False

            try:
                conn = self.episodic_store._get_conn()
                try:
                    conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                finally:
                    conn.close()
            except Exception as e:
                logger.error(f"[MEMORY_PERSISTENCE_ERROR] Episodic store sync failed: {e}")
                success = False

            try:
                conn = self.task_store._get_conn()
                try:
                    conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                    self.task_store._sync_to_json(conn)
                finally:
                    conn.close()
            except Exception as e:
                logger.error(f"[MEMORY_PERSISTENCE_ERROR] Task store sync failed: {e}")
                success = False

        return success

    def restore(self, task_id: Optional[str] = None) -> Dict[str, Any]:
        """Restores working context from the latest valid checkpoint of the task."""
        if task_id:
            try:
                latest_cp = self.task_store.get_latest_checkpoint(task_id)
                if latest_cp:
                    ctx = latest_cp.get("snapshot", {}).get("context", {})
                    if ctx:
                        self.update_working_context(ctx, task_id=task_id)
                        return ctx
            except Exception as e:
                logger.warning(f"[MEMORY] Context restore failed: {e}")
        return self.get_working_context(task_id)

    def expire(self) -> int:
        """Decays expired episodic events and returns count."""
        return self.episodic_store.decay_expired()

    def deduplicate(self, event_type: str, summary: str, tool: Optional[str] = None, app_id: Optional[str] = None) -> bool:
        """
        Checks if an event is a duplicate within the recent deduplication window.
        Returns True if duplicate (should be skipped), False if novel.
        """
        summary_clean = redact_sensitive_data(summary)
        content_hash = hashlib.sha256(f"{event_type}:{tool}:{app_id}:{summary_clean}".encode("utf-8")).hexdigest()
        now = time.time()
        with self.episodic_store._lock:
            last_time = self.episodic_store._recent_hashes.get(content_hash, 0.0)
            return (now - last_time < 5.0)

    # ── Context Accessors & Dual-Case Aliases ─────────────────────

    def get_working_context(self, task_id: Optional[str] = None) -> Dict[str, Any]:
        return self.working_memory.snapshot(task_id)

    getWorkingContext = get_working_context

    def update_working_context(self, updates: Dict[str, Any], task_id: Optional[str] = None):
        self.working_memory.update(updates, task_id)

    def resolve_reference(self, reference: str, task_id: Optional[str] = None) -> str:
        return self.working_memory.resolve_reference(reference, task_id)

    def resolve_reference_detailed(self, reference: str, task_id: Optional[str] = None) -> Dict[str, Any]:
        return self.working_memory.resolve_reference_detailed(reference, task_id)

    def get_task_context(self, task_id: str) -> Dict[str, Any]:
        """Returns unified task-scoped context including working memory and checkpoints."""
        w_ctx = self.working_memory.snapshot(task_id)
        result = {
            "task_id": task_id,
            "working_context": w_ctx,
            "current_application": w_ctx.get("current_application", ""),
            "current_window": w_ctx.get("current_window", ""),
            "current_file": w_ctx.get("current_file", ""),
            "current_folder": w_ctx.get("current_folder", ""),
            "current_workspace": w_ctx.get("current_workspace", ""),
            "checkpoint_id": w_ctx.get("checkpoint_id", ""),
            "last_action": w_ctx.get("last_action", ""),
            "last_result": w_ctx.get("last_result", {}),
        }
        try:
            task_info = self.task_store.get_task(task_id)
            if task_info:
                result["goal"] = task_info.get("goal")
                result["status"] = task_info.get("status")
            latest_cp = self.task_store.get_latest_checkpoint(task_id)
            if latest_cp:
                result["latest_checkpoint"] = latest_cp
        except Exception:
            pass
        return result

    getTaskContext = get_task_context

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

    get_conversation_context = get_recent_conversation
    getConversationContext = get_recent_conversation

    # ── Long-Term Memory Access ───────────────────────────────────
    def get_preference(self, key: str) -> Optional[str]:
        if hasattr(self, "_local_preferences") and key in self._local_preferences:
            return self._local_preferences[key]
        try:
            from modules.user_memory import get_user_memory
            return get_user_memory().get(key)
        except Exception:
            return None

    def save_preference(self, key: str, value: str, source: str = "user") -> bool:
        if not hasattr(self, "_local_preferences"):
            self._local_preferences = {}
        self._local_preferences[key] = value
        try:
            from modules.user_memory import get_user_memory
            get_user_memory().save(key, value, source=source)
        except Exception:
            pass
        return True

    def get_all_preferences(self) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        seen = set()
        if hasattr(self, "_local_preferences"):
            for k, v in self._local_preferences.items():
                results.append({"key": k, "value": v, "source": "local"})
                seen.add(k)
        try:
            from modules.user_memory import get_user_memory
            for entry in get_user_memory().get_all():
                if entry.get("key") not in seen:
                    results.append(entry)
                    seen.add(entry.get("key"))
        except Exception:
            pass
        return results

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
            facts = self.get_all_preferences()
            for f in facts:
                k, v = str(f.get("key", "")).lower(), str(f.get("value", "")).lower()
                score = 0.0
                if k in q_lower or any(word in k for word in q_lower.split() if len(word) > 2):
                    score += 0.7
                if v in q_lower or any(word in v for word in q_lower.split() if len(word) > 2):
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

    getRelevantMemory = get_relevant_memories
    get_relevant_memory = get_relevant_memories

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
        try:
            from .conversation_vectors import recall
            past = recall(self.conversation_store, user_message, session_id, max_char_budget - chars_used - 4)
            if past:
                lines.append(past)
        except (sqlite3.Error, ImportError) as exc:
            logger.warning("Conversation retrieval unavailable: %s", type(exc).__name__)
        final_block = "\n\n".join(lines)
        return redact_sensitive_data(final_block)[:max(0, max_char_budget)]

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
