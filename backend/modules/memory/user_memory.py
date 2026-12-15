"""
NOVA Smart Memory System v2.0 — Fully Autonomous, Self-Correcting
═══════════════════════════════════════════════════════════════════
A single-source-of-truth memory engine with:
  • SQLite primary store (no external dependencies)
  • JSON fallback / export
  • Automatic deduplication — one key = one value, always
  • Key normalization & alias resolution
  • Audit log for every SAVE / UPDATE / DELETE
  • Multilingual trigger detection (EN, HI, Hinglish, GU)
  • Auto-cleanup on every read cycle
  • Smart context block builder for AI prompt injection

Architecture:
  SQLite DB  →  nova_memory.db  (table: user_facts, table: memory_log)
  JSON sync  →  nova_user_memory.json  (auto-exported after every write)

Usage:
  mem = get_user_memory()
  mem.save("birth_date", "5 May 2002")        # insert or overwrite
  mem.get("birth_date")                        # → "5 May 2002"
  mem.delete("birth_date")                     # remove completely
  mem.get_all()                                # list all facts
  mem.build_context_block()                    # for system prompt
  mem.get_audit_log(limit=50)                  # debugging trail
  mem.extract_memory_intent("my name is Raj")  # → ("name", "Raj")
"""

import os
import re
import json
import sqlite3
import logging
import threading
from datetime import datetime, timezone
from typing import Optional, List, Dict, Tuple
from pathlib import Path

logger = logging.getLogger("nova.smart_memory")

import os
_BACKEND_DIR   = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
_DB_PATH       = _BACKEND_DIR / "nova_memory.db"
_JSON_PATH     = _BACKEND_DIR / "nova_user_memory.json"
_LEGACY_PATH   = _BACKEND_DIR / "user_memory.json"


def get_user_data_dir() -> Path:
    return Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))

# ── Key Aliases — maps variations → canonical key ─────────────────
_KEY_ALIASES: Dict[str, str] = {
    # Name
    "naam": "name", "my_name": "name", "user_name": "name",
    "username": "name", "full_name": "name", "mera_naam": "name",
    "maru_naam": "name",
    # Birth date
    "birthday": "birth_date", "dob": "birth_date", "date_of_birth": "birth_date",
    "janam_din": "birth_date", "janm_din": "birth_date",
    "janam_tarikh": "birth_date", "birth_day": "birth_date",
    "janma_divas": "birth_date",
    # City
    "location": "city", "sheher": "city", "shaher": "city",
    "gaav": "city", "village": "city", "hometown": "city",
    "nagar": "city",
    # Age
    "umar": "age", "umra": "age", "my_age": "age",
    # Email
    "mail": "email", "email_id": "email", "email_address": "email",
    # Phone
    "phone_number": "phone", "mobile": "phone", "contact": "phone",
    "number": "phone",
    # Language
    "bhasha": "language", "user_language": "language",
    # Nickname
    "nick": "nickname", "pet_name": "nickname", "urf": "nickname",
    # Favorite food
    "fav_food": "favorite_food", "favorite_dish": "favorite_food",
    "pasandida_khana": "favorite_food",
    # Favorite color
    "fav_color": "favorite_color", "pasandida_rang": "favorite_color",
    # OS
    "user_os": "os", "operating_system": "os",
}

# Fresh installations start without an assumed identity or history.
_BASE_PROFILE = {
    "language": ("Hinglish, English", "preference"),
    "os": ("Windows PC", "system"),
    "nova_personality": ("Warm, intelligent, multilingual AI assistant", "system"),
}

# ── Multilingual trigger patterns ─────────────────────────────────
# Each tuple: (compiled regex, key_extractor_group, value_extractor_group)
# OR a callable that returns (key, value) or None
_TRIGGER_PATTERNS = [
    # English
    (re.compile(r"my\s+name\s+is\s+(.+)", re.I), "name"),
    (re.compile(r"my\s+birth\s*(?:day|date)\s+is\s+(.+)", re.I), "birth_date"),
    (re.compile(r"my\s+(?:date\s+of\s+birth|dob)\s+is\s+(.+)", re.I), "birth_date"),
    (re.compile(r"i\s+(?:live|stay)\s+in\s+(.+)", re.I), "city"),
    (re.compile(r"my\s+city\s+is\s+(.+)", re.I), "city"),
    (re.compile(r"my\s+age\s+is\s+(.+)", re.I), "age"),
    (re.compile(r"i\s+am\s+(\d+)\s+years?\s+old", re.I), "age"),
    (re.compile(r"my\s+email\s+is\s+(.+)", re.I), "email"),
    (re.compile(r"my\s+phone\s+(?:number\s+)?is\s+(.+)", re.I), "phone"),
    (re.compile(r"my\s+nickname\s+is\s+(.+)", re.I), "nickname"),
    (re.compile(r"(?:call\s+me|you\s+can\s+call\s+me)\s+(.+)", re.I), "nickname"),
    (re.compile(r"my\s+fav(?:ou?rite)?\s+(?:food|dish)\s+is\s+(.+)", re.I), "favorite_food"),
    (re.compile(r"my\s+fav(?:ou?rite)?\s+color\s+is\s+(.+)", re.I), "favorite_color"),
    # Hindi / Hinglish
    (re.compile(r"mer[ai]\s+naam\s+(.+?)(?:\s+hai|\s*$)", re.I), "name"),
    (re.compile(r"mer[ai]\s+birth\s*(?:day|date)\s+(.+?)(?:\s+hai|\s*$)", re.I), "birth_date"),
    (re.compile(r"mer[ai]\s+(?:janam\s*din|janm\s*din)\s+(.+?)(?:\s+hai|\s*$)", re.I), "birth_date"),
    (re.compile(r"(?:main|me|mai)\s+(.+?)\s+(?:mein|me|mai)\s+(?:rehta|rehti|rahta|rahti)", re.I), "city"),
    (re.compile(r"mer[ai]\s+(?:city|sheher|shaher)\s+(.+?)(?:\s+hai|\s*$)", re.I), "city"),
    (re.compile(r"mer[ai]\s+(?:umar|umra|age)\s+(.+?)(?:\s+hai|\s*$)", re.I), "age"),
    (re.compile(r"muje\s+(.+?)\s+(?:bulo|bulao|bula)", re.I), "nickname"),
    # Gujarati
    (re.compile(r"maru\s+naam\s+(.+?)(?:\s+che|\s*$)", re.I), "name"),
    (re.compile(r"maro\s+(?:janam\s*divas|birthday)\s+(.+?)(?:\s+che|\s*$)", re.I), "birth_date"),
    (re.compile(r"hu[n]?\s+(.+?)\s+ma[n]?\s+(?:rahu|rahuchu)", re.I), "city"),
    (re.compile(r"mar[ou]\s+(?:umar|age)\s+(.+?)(?:\s+che|\s*$)", re.I), "age"),
]

# ── Delete trigger patterns ───────────────────────────────────────
_DELETE_PATTERNS = [
    re.compile(r"(?:forget|delete|remove|erase|hatao|bhul\s*ja|mita\s*do|nikaal|kaadh)\s+(?:my\s+|mera\s+|meri\s+|maru\s+|maro\s+)?(.+)", re.I),
]

# ── Correction trigger patterns ───────────────────────────────────
_CORRECTION_PATTERNS = [
    re.compile(r"(?:update|change|correct|fix|badal|sudhar)\s+(?:my\s+|mera\s+|meri\s+|maru\s+)?(.+?)\s+(?:to|se|ko|ma)\s+(.+)", re.I),
]


# ═══════════════════════════════════════════════════════════════════
# SQLite Smart Memory Store
# ═══════════════════════════════════════════════════════════════════

class SmartMemoryStore:
    """
    SQLite-backed memory with strict single-source-of-truth enforcement.
    Thread-safe via a reentrant lock.
    """

    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            user_dir = get_user_data_dir()
            user_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = user_dir / "nova_memory.db"
            self._json_path = user_dir / "nova_user_memory.json"
            self._legacy_path = user_dir / "user_memory.json"
        else:
            self._db_path = Path(db_path)
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._json_path = self._db_path.parent / "nova_user_memory.json"
            self._legacy_path = self._db_path.parent / "user_memory.json"
        self._lock = threading.RLock()
        self._init_db()
        logger.info(f"SmartMemoryStore initialized: {self._db_path}")

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS user_facts (
                        key        TEXT PRIMARY KEY,
                        value      TEXT NOT NULL,
                        data_type  TEXT DEFAULT 'general',
                        source     TEXT DEFAULT 'auto',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS memory_log (
                        id         INTEGER PRIMARY KEY AUTOINCREMENT,
                        action     TEXT NOT NULL,
                        key        TEXT NOT NULL,
                        old_value  TEXT,
                        new_value  TEXT,
                        source     TEXT DEFAULT 'auto',
                        timestamp  TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_log_key ON memory_log(key);
                    CREATE INDEX IF NOT EXISTS idx_log_time ON memory_log(timestamp);
                """)
                conn.commit()
            finally:
                conn.close()

    # ── Core CRUD ─────────────────────────────────────────────────

    def save(self, key: str, value: str, data_type: str = "general",
             source: str = "auto") -> Dict:
        """
        Insert or overwrite. Returns action metadata.
        Enforces single-source-of-truth: one key = one value.
        """
        key = self._normalize_key(key)
        value = value.strip()
        now = datetime.now(timezone.utc).isoformat()

        with self._lock:
            conn = self._get_conn()
            try:
                # Check if key exists
                row = conn.execute(
                    "SELECT value FROM user_facts WHERE key = ?", (key,)
                ).fetchone()

                old_value = row["value"] if row else None
                action = "UPDATE" if row else "SAVE"

                conn.execute("""
                    INSERT INTO user_facts (key, value, data_type, source, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        data_type = excluded.data_type,
                        source = excluded.source,
                        updated_at = excluded.updated_at
                """, (key, value, data_type, source, now, now))

                # Audit log
                conn.execute("""
                    INSERT INTO memory_log (action, key, old_value, new_value, source, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (action, key, old_value, value, source, now))

                conn.commit()
                logger.info(f"Memory {action}: {key} = {value[:60]} (was: {old_value})")

                # Sync to JSON
                self._sync_json(conn)

                return {
                    "success": True, "action": action, "key": key,
                    "value": value, "old_value": old_value
                }
            finally:
                conn.close()

    def get(self, key: str) -> Optional[str]:
        """Get latest value for a key. Resolves aliases."""
        key = self._normalize_key(key)
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT value FROM user_facts WHERE key = ?", (key,)
                ).fetchone()
                return row["value"] if row else None
            finally:
                conn.close()

    def get_entry(self, key: str) -> Optional[Dict]:
        """Get full entry dict for a key."""
        key = self._normalize_key(key)
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM user_facts WHERE key = ?", (key,)
                ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def delete(self, key: str, source: str = "auto") -> Dict:
        """Delete a key completely. Returns action metadata."""
        key = self._normalize_key(key)
        now = datetime.now(timezone.utc).isoformat()

        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT value FROM user_facts WHERE key = ?", (key,)
                ).fetchone()

                if not row:
                    return {"success": False, "action": "DELETE", "key": key,
                            "message": f"Key '{key}' not found"}

                old_value = row["value"]
                conn.execute("DELETE FROM user_facts WHERE key = ?", (key,))

                conn.execute("""
                    INSERT INTO memory_log (action, key, old_value, new_value, source, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, ("DELETE", key, old_value, None, source, now))

                conn.commit()
                logger.info(f"Memory DELETE: {key} (was: {old_value})")

                self._sync_json(conn)

                return {"success": True, "action": "DELETE", "key": key,
                        "old_value": old_value}
            finally:
                conn.close()

    def get_all(self) -> List[Dict]:
        """Get all facts sorted by key."""
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM user_facts ORDER BY key"
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def search(self, query: str) -> List[Dict]:
        """Search facts by key or value substring."""
        q = f"%{query.lower()}%"
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute("""
                    SELECT * FROM user_facts
                    WHERE LOWER(key) LIKE ? OR LOWER(value) LIKE ?
                    ORDER BY key
                """, (q, q)).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def count(self) -> int:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute("SELECT COUNT(*) as c FROM user_facts").fetchone()
                return row["c"]
            finally:
                conn.close()

    # ── Audit Log ─────────────────────────────────────────────────

    def get_audit_log(self, limit: int = 50, key_filter: str = None) -> List[Dict]:
        """Get recent memory audit log entries."""
        with self._lock:
            conn = self._get_conn()
            try:
                if key_filter:
                    rows = conn.execute("""
                        SELECT * FROM memory_log WHERE key = ?
                        ORDER BY timestamp DESC LIMIT ?
                    """, (self._normalize_key(key_filter), limit)).fetchall()
                else:
                    rows = conn.execute("""
                        SELECT * FROM memory_log
                        ORDER BY timestamp DESC LIMIT ?
                    """, (limit,)).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    # ── Deduplication & Cleanup ───────────────────────────────────

    def run_cleanup(self) -> Dict:
        """
        Auto-cleanup: remove any duplicate-like keys, normalize aliases.
        Returns summary of actions taken.
        """
        actions = []
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute("SELECT * FROM user_facts ORDER BY updated_at DESC").fetchall()
                seen_canonical: Dict[str, Dict] = {}

                for row in rows:
                    row_dict = dict(row)
                    canonical = self._normalize_key(row_dict["key"])

                    if canonical != row_dict["key"]:
                        # Key is an alias — merge into canonical
                        if canonical in seen_canonical:
                            # Canonical already exists, delete alias
                            conn.execute("DELETE FROM user_facts WHERE key = ?",
                                         (row_dict["key"],))
                            actions.append(f"DELETED alias '{row_dict['key']}' (canonical: {canonical})")
                        else:
                            # Rename alias to canonical
                            conn.execute("DELETE FROM user_facts WHERE key = ?",
                                         (row_dict["key"],))
                            conn.execute("""
                                INSERT OR REPLACE INTO user_facts
                                (key, value, data_type, source, created_at, updated_at)
                                VALUES (?, ?, ?, ?, ?, ?)
                            """, (canonical, row_dict["value"], row_dict["data_type"],
                                  row_dict["source"], row_dict["created_at"],
                                  row_dict["updated_at"]))
                            seen_canonical[canonical] = row_dict
                            actions.append(f"RENAMED '{row_dict['key']}' → '{canonical}'")
                    else:
                        if canonical in seen_canonical:
                            # Duplicate — keep newer (already in seen), delete older
                            conn.execute("DELETE FROM user_facts WHERE key = ? AND updated_at < ?",
                                         (canonical, seen_canonical[canonical]["updated_at"]))
                            actions.append(f"DEDUPED '{canonical}' (kept latest)")
                        else:
                            seen_canonical[canonical] = row_dict

                conn.commit()
                if actions:
                    self._sync_json(conn)
                    logger.info(f"Cleanup: {len(actions)} actions — {actions}")
            finally:
                conn.close()

        return {"actions_taken": len(actions), "details": actions}

    # ── Key Normalization ─────────────────────────────────────────

    @staticmethod
    def _normalize_key(key: str) -> str:
        """Normalize a key: lowercase, strip, resolve aliases."""
        k = key.strip().lower().replace(" ", "_").replace("-", "_")
        # Remove leading 'my_' or 'user_' prefixes for cleaner keys
        # But keep 'user_goals', 'user_projects' etc. as-is
        if k.startswith("my_"):
            k = k[3:]
        # Resolve alias
        return _KEY_ALIASES.get(k, k)

    # ── JSON Sync ─────────────────────────────────────────────────

    def _sync_json(self, conn: sqlite3.Connection):
        """Export current state to JSON file for compatibility."""
        try:
            rows = conn.execute("SELECT * FROM user_facts ORDER BY key").fetchall()
            data = {}
            for r in rows:
                d = dict(r)
                data[d["key"]] = {
                    "key": d["key"], "value": d["value"],
                    "data_type": d["data_type"], "source": d["source"],
                    "updated_at": d["updated_at"],
                }
            with open(self._json_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"JSON sync error: {e}")

    # ── Migration from old JSON ───────────────────────────────────

    def migrate_from_json(self):
        """Import data from existing JSON file into SQLite."""
        imported = 0
        for path in [self._json_path, self._legacy_path]:
            if not path.exists():
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)

                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(v, dict):
                            self.save(
                                v.get("key", k),
                                v.get("value", str(v)),
                                data_type=v.get("data_type", "general"),
                                source="migrated"
                            )
                            imported += 1
                        elif isinstance(v, list):
                            for i, item in enumerate(v):
                                self.save(f"{k}_{i}", str(item),
                                          data_type=k, source="migrated")
                                imported += 1
                        elif isinstance(v, str):
                            self.save(k, v, source="migrated")
                            imported += 1
                logger.info(f"Migrated {imported} entries from {path.name}")
            except Exception as e:
                logger.warning(f"Migration error from {path}: {e}")
        return imported


# ═══════════════════════════════════════════════════════════════════
# Smart Memory Facade (UserMemory replacement)
# ═══════════════════════════════════════════════════════════════════

class UserMemory:
    """
    Unified smart memory interface with autonomous decision-making.
    Drop-in replacement for the old UserMemory class.
    """

    def __init__(self):
        self._store = SmartMemoryStore()
        self._provider = "sqlite"

        # Migrate existing data on first run
        if self._store.count() == 0:
            self._store.migrate_from_json()

        # Seed base profile
        self._seed_profile()

        # Run initial cleanup
        self._store.run_cleanup()

        logger.info(f"UserMemory ready ({self._provider}, {self.count()} entries)")

    def _seed_profile(self):
        """Ensure base profile entries exist (won't overwrite user changes)."""
        for key, (value, dtype) in _BASE_PROFILE.items():
            if not self._store.get(key):
                self._store.save(key, value, data_type=dtype, source="seed")

    # ── Public API (matches old interface) ────────────────────────

    def save(self, key: str, value: str, data_type: str = "general",
             source: str = "ai") -> bool:
        """Save/update a memory fact. Returns True on success."""
        result = self._store.save(key, value, data_type, source)
        return result.get("success", False)

    def get(self, key: str) -> Optional[str]:
        """Get value by key (resolves aliases)."""
        return self._store.get(key)

    def get_all(self) -> List[Dict]:
        """Get all memory facts."""
        return self._store.get_all()

    def search(self, query: str) -> List[Dict]:
        """Search memory by key or value."""
        return self._store.search(query)

    def delete(self, key: str, source: str = "ai") -> bool:
        """Delete a fact by key."""
        result = self._store.delete(key, source)
        return result.get("success", False)

    def count(self) -> int:
        return self._store.count()

    @property
    def provider(self) -> str:
        return self._provider

    # ── Audit & Debugging ─────────────────────────────────────────

    def get_audit_log(self, limit: int = 50, key_filter: str = None) -> List[Dict]:
        """Get memory audit trail for debugging."""
        return self._store.get_audit_log(limit, key_filter)

    def run_cleanup(self) -> Dict:
        """Manual trigger for deduplication cleanup."""
        return self._store.run_cleanup()

    # ── Intelligent Extraction ────────────────────────────────────

    @staticmethod
    def extract_memory_intent(text: str) -> Optional[Tuple[str, str]]:
        """
        Detect if user text contains a memory-save trigger.
        Returns (key, value) if detected, else None.

        Supports: English, Hindi, Hinglish, Gujarati
        """
        text = text.strip()
        if not text:
            return None

        for pattern, key in _TRIGGER_PATTERNS:
            m = pattern.search(text)
            if m:
                value = m.group(1).strip().rstrip(".")
                if value and len(value) > 1:
                    return (key, value)

        return None

    @staticmethod
    def extract_delete_intent(text: str) -> Optional[str]:
        """
        Detect if user wants to delete/forget a memory key.
        Returns the key to delete, or None.
        """
        text = text.strip()
        for pattern in _DELETE_PATTERNS:
            m = pattern.search(text)
            if m:
                raw_key = m.group(1).strip().rstrip(".")
                return SmartMemoryStore._normalize_key(raw_key)
        return None

    @staticmethod
    def extract_correction_intent(text: str) -> Optional[Tuple[str, str]]:
        """
        Detect if user wants to correct/update a specific field.
        Returns (key, new_value) or None.
        """
        text = text.strip()
        for pattern in _CORRECTION_PATTERNS:
            m = pattern.search(text)
            if m:
                raw_key = m.group(1).strip()
                new_value = m.group(2).strip().rstrip(".")
                key = SmartMemoryStore._normalize_key(raw_key)
                if new_value and len(new_value) > 1:
                    return (key, new_value)
        return None

    # ── Context Block for AI Prompt ───────────────────────────────

    def build_context_block(self) -> str:
        """
        Build a compact memory context string for injection into
        the AI system prompt. Runs auto-cleanup before building.
        """
        # Auto-cleanup before every context build
        self._store.run_cleanup()

        entries = self._store.get_all()
        if not entries:
            return ""

        lines = ["[USER MEMORY — Personal Data (Single Source of Truth)]"]
        lines.append("IMPORTANT: Each key below has exactly ONE correct value. Use ONLY these values when asked.")
        for entry in entries:
            key   = entry.get("key", "")
            value = entry.get("value", "")
            dtype = entry.get("data_type", "general")
            if key and value:
                lines.append(f"  • {key} ({dtype}): {value}")
        lines.append(f"[END MEMORY — {len(entries)} facts stored]")
        return "\n".join(lines)


# ── Singleton ──────────────────────────────────────────────────────

_user_memory_instance: Optional[UserMemory] = None
_user_memory_dir: Optional[str] = None

def get_user_memory() -> UserMemory:
    """Get the UserMemory singleton (re-bound cleanly if NOVA_USER_DATA changes)."""
    global _user_memory_instance, _user_memory_dir
    current_dir = str(get_user_data_dir())
    if _user_memory_instance is None or _user_memory_dir != current_dir:
        _user_memory_instance = UserMemory()
        _user_memory_dir = current_dir
    return _user_memory_instance
