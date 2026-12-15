"""
NOVA Secure Memory Vault — Module 4
══════════════════════════════════════════════════════════════════
A two-tier memory system:

Tier 1 — ChromaDB Vector Store (Semantic RAG):
  • Stores all facts, preferences, notes as embeddings
  • Retrieves by meaning, not just keywords
  • "What's my college name?" → finds "I study at MIT" even if worded differently
  • Uses sentence-transformers for local embeddings (no API needed)

Tier 2 — AES-256-GCM Encrypted SQLite (Secure Vault):
  • Stores passwords, PINs, tokens with military-grade encryption
  • "My Netflix password is xyz123" → stored encrypted, unreadable even if DB stolen
  • Decrypts only in-memory when Nova needs to retrieve it

Auto-detection: Nova automatically knows if something is sensitive
  (password, pin, otp, secret, token, key) and routes it to encrypted tier.

Usage:
    vault = get_secure_vault()
    vault.remember("my wifi password is XYZ123")
    vault.remember("my favorite color is dark blue")
    vault.recall("what is my wifi password")   # → "XYZ123"
    vault.build_context_for_query("what is my name")  # → inject into LLM prompt
"""

import os
import re
import json
import time
import sqlite3
import logging
import hashlib
import base64
import threading
from datetime import datetime
from typing import Optional, List, Dict, Tuple, Any
from pathlib import Path

from modules.realtime_sync import nova_broadcast

logger = logging.getLogger("nova.secure_vault")

_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
_VAULT_DB_PATH = _BACKEND_DIR / "nova_vault.db"
_CHROMA_DIR = _BACKEND_DIR / "nova_chroma"


def get_user_data_dir() -> Path:
    return Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))


def get_vault_db_path() -> Path:
    return get_user_data_dir() / "nova_vault.db"


def get_chroma_dir() -> Path:
    return get_user_data_dir() / "nova_chroma"

# ── Sensitive keyword detector ─────────────────────────────────────
SENSITIVE_KEYWORDS = {
    "password", "passwd", "pwd", "pass", "pin", "otp",
    "secret", "token", "api_key", "apikey", "api key",
    "private key", "private_key", "credential", "login",
    "username", "user name", "account", "card number",
    "cvv", "cvc", "expiry", "bank", "ifsc", "upi", "mpin",
    "ssn", "aadhar", "aadhaar", "pan number", "passcode",
}


def _is_sensitive(key: str, value: str = "") -> bool:
    """Detect if a key-value pair should be stored encrypted."""
    combined = (key + " " + value).lower()
    return any(kw in combined for kw in SENSITIVE_KEYWORDS)


# ══════════════════════════════════════════════════════════════════
# AES-256-GCM ENCRYPTION ENGINE
# ══════════════════════════════════════════════════════════════════

class AES256Vault:
    """
    AES-256-GCM encryption for sensitive data storage.
    Uses pycryptodome for true AES-256 (not just Fernet/AES-128).
    Key is derived from MEMORY_ENCRYPTION_KEY env var using PBKDF2.
    """

    def __init__(self, db_path: Optional[Path] = None):
        self._db_path = Path(db_path) if db_path is not None else get_vault_db_path()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._key = self._derive_key()
        self._conn = None
        self._lock = threading.Lock()
        self._init_db()

    def _load_or_create_salt(self) -> bytes:
        """Use a per-profile random salt for new vaults while keeping legacy vaults readable."""
        salt_path = self._db_path.parent / ".vault_salt"
        if salt_path.is_file():
            data = salt_path.read_bytes()
            if len(data) >= 16:
                return data
        # Preserve legacy vault decryption if an existing DB already stores rows without .vault_salt.
        if self._db_path.is_file() and self._db_path.stat().st_size > 0:
            try:
                conn = sqlite3.connect(str(self._db_path), timeout=5)
                row = conn.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='encrypted_vault'"
                ).fetchone()
                has_rows = False
                if row and row[0]:
                    cnt = conn.execute("SELECT COUNT(*) FROM encrypted_vault").fetchone()
                    has_rows = bool(cnt and cnt[0] > 0)
                conn.close()
                if has_rows:
                    return b"nova_vault_salt_v1"
            except Exception:
                pass
        import secrets
        salt = secrets.token_bytes(16)
        salt_path.write_bytes(salt)
        try:
            os.chmod(salt_path, 0o600)
        except Exception:
            pass
        return salt

    def _derive_key(self) -> bytes:
        """Derive 256-bit key from MEMORY_ENCRYPTION_KEY env var."""
        raw_key = os.environ.get("MEMORY_ENCRYPTION_KEY", "")
        if not raw_key:
            # Generate and persist into active profile or warn
            import secrets
            raw_key = secrets.token_hex(32)
            logger.warning(
                "[VAULT] MEMORY_ENCRYPTION_KEY not set! Using temporary session key."
            )

        salt = self._load_or_create_salt()
        key = hashlib.pbkdf2_hmac("sha256", raw_key.encode(), salt, 100_000, dklen=32)
        return key

    def _init_db(self):
        """Create encrypted vault table."""
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS encrypted_vault (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                key_hash  TEXT    NOT NULL UNIQUE,
                key_label TEXT    NOT NULL,
                ciphertext TEXT   NOT NULL,
                nonce     TEXT    NOT NULL,
                tag       TEXT    NOT NULL,
                created_at REAL   NOT NULL,
                updated_at REAL   NOT NULL
            )
        """)
        conn.commit()
        self._conn = conn
        logger.info(f"[VAULT] AES-256 vault initialized: {self._db_path}")

    def _encrypt(self, plaintext: str) -> Tuple[str, str, str]:
        """Encrypt with AES-256-GCM. Returns (ciphertext_b64, nonce_b64, tag_b64)."""
        from Crypto.Cipher import AES
        from Crypto.Random import get_random_bytes
        nonce = get_random_bytes(12)
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce)
        ciphertext, tag = cipher.encrypt_and_digest(plaintext.encode("utf-8"))
        return (
            base64.b64encode(ciphertext).decode(),
            base64.b64encode(nonce).decode(),
            base64.b64encode(tag).decode(),
        )

    def _decrypt(self, ciphertext_b64: str, nonce_b64: str, tag_b64: str) -> str:
        """Decrypt AES-256-GCM ciphertext. Returns plaintext or raises."""
        from Crypto.Cipher import AES
        ciphertext = base64.b64decode(ciphertext_b64)
        nonce = base64.b64decode(nonce_b64)
        tag = base64.b64decode(tag_b64)
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce)
        plaintext = cipher.decrypt_and_verify(ciphertext, tag)
        return plaintext.decode("utf-8")

    def store(self, label: str, value: str) -> bool:
        """Store a sensitive value encrypted by its label."""
        key_hash = hashlib.sha256(label.lower().encode()).hexdigest()
        try:
            ct, nonce, tag = self._encrypt(value)
            now = time.time()
            with self._lock:
                self._conn.execute("""
                    INSERT INTO encrypted_vault
                        (key_hash, key_label, ciphertext, nonce, tag, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(key_hash) DO UPDATE SET
                        ciphertext = excluded.ciphertext,
                        nonce = excluded.nonce,
                        tag = excluded.tag,
                        updated_at = excluded.updated_at
                """, (key_hash, label, ct, nonce, tag, now, now))
                self._conn.commit()
            logger.info(f"[VAULT] AES-256 encrypted: '{label}'")
            return True
        except Exception as e:
            logger.error(f"[VAULT] Encrypt failed for '{label}': {e}")
            return False

    def retrieve(self, label: str) -> Optional[str]:
        """Retrieve and decrypt a value by label."""
        key_hash = hashlib.sha256(label.lower().encode()).hexdigest()
        with self._lock:
            cur = self._conn.execute(
                "SELECT ciphertext, nonce, tag FROM encrypted_vault WHERE key_hash = ?",
                (key_hash,)
            )
            row = cur.fetchone()
        if not row:
            return None
        try:
            return self._decrypt(row[0], row[1], row[2])
        except Exception as e:
            logger.error(f"[VAULT] Decrypt failed for '{label}': {e}")
            return None

    def list_labels(self) -> List[str]:
        """List all stored secret labels (not values)."""
        with self._lock:
            cur = self._conn.execute("SELECT key_label FROM encrypted_vault ORDER BY updated_at DESC")
            return [row[0] for row in cur.fetchall()]

    def delete(self, label: str) -> bool:
        key_hash = hashlib.sha256(label.lower().encode()).hexdigest()
        with self._lock:
            self._conn.execute(
                "DELETE FROM encrypted_vault WHERE key_hash = ?", (key_hash,)
            )
            self._conn.commit()
        return True

    def search(self, query: str) -> Optional[Tuple[str, str]]:
        """Search for secrets whose label contains query words."""
        query_lower = query.lower()
        with self._lock:
            cur = self._conn.execute(
                "SELECT key_label, ciphertext, nonce, tag FROM encrypted_vault"
            )
            rows = cur.fetchall()

        for label, ct, nonce, tag in rows:
            if any(word in label.lower() for word in query_lower.split()):
                try:
                    value = self._decrypt(ct, nonce, tag)
                    return (label, value)
                except Exception:
                    pass
        return None


# ══════════════════════════════════════════════════════════════════
# CHROMADB SEMANTIC VECTOR STORE
# ══════════════════════════════════════════════════════════════════

class SemanticMemoryStore:
    """
    ChromaDB-backed semantic memory for facts and preferences.
    Retrieves by meaning — "my fav color" finds "favorite colour is navy blue".
    """

    def __init__(self):
        self._client = None
        self._collection = None
        self._embedder = None
        self._ready = False
        self._init()

    def _init(self):
        try:
            import chromadb
            from chromadb.config import Settings

            chroma_dir = get_chroma_dir()
            chroma_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(
                path=str(chroma_dir),
                settings=Settings(anonymized_telemetry=False)
            )
            self._collection = self._client.get_or_create_collection(
                name="nova_memories",
                metadata={"hnsw:space": "cosine"}
            )
            self._ready = True
            logger.info(f"[VAULT] ChromaDB initialized: {chroma_dir}")
        except ImportError:
            logger.warning("[VAULT] chromadb not installed — semantic search disabled")
        except Exception as e:
            logger.warning(f"[VAULT] ChromaDB init failed: {e}")

    def _get_embedding(self, text: str) -> List[float]:
        """Get local sentence embedding without network calls or synthetic MD5 hashes."""
        try:
            from modules.intelligence.local_text_encoder import embed_text
            vec = embed_text(text)
            return [float(x) for x in vec.tolist()]
        except Exception as e:
            logger.debug(f"[VAULT] Bundled CLIP text encoder unavailable: {e}")
        try:
            if self._embedder is None:
                from sentence_transformers import SentenceTransformer
                self._embedder = SentenceTransformer("all-MiniLM-L6-v2", local_files_only=True)
            embedding = self._embedder.encode(text, convert_to_numpy=True)
            return embedding.tolist()
        except Exception as e:
            raise RuntimeError(f"Local semantic embedding model unavailable: {e}") from e

    def store(self, key: str, value: str, metadata: dict = None) -> bool:
        """Store a fact with its semantic embedding."""
        if not self._ready:
            return False
        try:
            doc_id = hashlib.sha256(key.lower().encode()).hexdigest()[:16]
            document = f"{key}: {value}"
            embedding = self._get_embedding(document)
            meta = {
                "key": key,
                "value": value,
                "timestamp": time.time(),
                "type": "fact",
            }
            if metadata:
                meta.update(metadata)

            self._collection.upsert(
                ids=[doc_id],
                embeddings=[embedding],
                documents=[document],
                metadatas=[meta],
            )
            logger.info(f"[VAULT] Semantic stored: '{key}' = '{value[:50]}'")
            return True
        except Exception as e:
            logger.error(f"[VAULT] Semantic store failed: {e}")
            return False

    def query(self, query_text: str, top_k: int = 5) -> List[Dict]:
        """Find the most semantically relevant memories for a query."""
        if not self._ready:
            return []
        try:
            embedding = self._get_embedding(query_text)
            results = self._collection.query(
                query_embeddings=[embedding],
                n_results=min(top_k, self._collection.count() or 1),
            )
            items = []
            for i, doc_id in enumerate(results["ids"][0]):
                meta = results["metadatas"][0][i]
                distance = results["distances"][0][i]
                items.append({
                    "key": meta.get("key", ""),
                    "value": meta.get("value", ""),
                    "document": results["documents"][0][i],
                    "relevance": round(1 - distance, 3),
                })
            return sorted(items, key=lambda x: x["relevance"], reverse=True)
        except Exception as e:
            logger.warning(f"[VAULT] Semantic query failed: {e}")
            return []

    def get_all(self) -> List[Dict]:
        """Retrieve all stored facts."""
        if not self._ready:
            return []
        try:
            results = self._collection.get()
            items = []
            for i, doc_id in enumerate(results["ids"]):
                meta = results["metadatas"][i]
                items.append({
                    "key": meta.get("key", ""),
                    "value": meta.get("value", ""),
                    "timestamp": meta.get("timestamp", 0),
                })
            return sorted(items, key=lambda x: x["timestamp"], reverse=True)
        except Exception:
            return []

    def delete(self, key: str) -> bool:
        if not self._ready:
            return False
        try:
            doc_id = hashlib.sha256(key.lower().encode()).hexdigest()[:16]
            self._collection.delete(ids=[doc_id])
            return True
        except Exception:
            return False

    @property
    def count(self) -> int:
        if not self._ready:
            return 0
        try:
            return self._collection.count()
        except Exception:
            return 0


# ══════════════════════════════════════════════════════════════════
# NATURAL LANGUAGE PARSER — Extract intent from sentences
# ══════════════════════════════════════════════════════════════════

# Patterns for "remember X is Y" style sentences
_REMEMBER_PATTERNS = [
    # "my wifi password is abc123"
    r"my\s+(.+?)\s+(?:is|are|was|=)\s+(.+)",
    # "remember that my name is gaurav"
    r"remember\s+(?:that\s+)?(?:my\s+)?(.+?)\s+(?:is|are|=)\s+(.+)",
    # "save my email as me@gmail.com"
    r"save\s+(?:my\s+)?(.+?)\s+(?:as|=|to)\s+(.+)",
    # "store password xyz for netflix"
    r"store\s+(?:my\s+)?(.+?)\s+(?:is|as|for|=)\s+(.+)",
    # "nova remember: netflix=abc123"
    r"(?:nova\s+)?(?:remember|note|save|keep)\s*[:\-]?\s*(.+?)\s*[=:]\s*(.+)",
    # Hinglish: "mera naam gaurav hai"
    r"mera\s+(.+?)\s+(?:hai|he|hain)\s+(.+)",
    r"meri\s+(.+?)\s+(?:hai|he|hain)\s+(.+)",
]

_RECALL_PATTERNS = [
    r"what(?:'s| is)(?: my)?\s+(.+?)(?:\s*\?)?$",
    r"(?:tell me|show me)(?: my)?\s+(.+?)(?:\s*\?)?$",
    r"(?:what was|remind me of)(?: my)?\s+(.+?)(?:\s*\?)?$",
    r"mera\s+(.+?)\s+(?:kya|bata|btao)(?:\s*\?)?",
    r"(?:kya hai|kya tha)(?: mera)?\s+(.+?)(?:\s*\?)?",
]


def parse_remember_intent(text: str) -> Optional[Tuple[str, str]]:
    """Extract (key, value) from natural language. Returns None if not a remember command."""
    text = text.strip().rstrip(".")
    for pattern in _REMEMBER_PATTERNS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            key = m.group(1).strip().lower()
            value = m.group(2).strip()
            # Clean up common fillers
            value = re.sub(r"^(?:is|are|was|=|:)\s*", "", value)
            if key and value and len(key) < 100 and len(value) < 500:
                return (key, value)
    return None


def parse_recall_intent(text: str) -> Optional[str]:
    """Extract query key from natural language. Returns None if not a recall question."""
    text = text.strip()
    for pattern in _RECALL_PATTERNS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return None


# ══════════════════════════════════════════════════════════════════
# SECURE VAULT — Main interface combining both tiers
# ══════════════════════════════════════════════════════════════════

class SecureVault:
    """
    Nova's two-tier secure memory system.
    Automatically routes sensitive data to AES-256, everything else to ChromaDB.
    """

    def __init__(self):
        self._aes = AES256Vault()
        self._semantic = SemanticMemoryStore()

    def remember(self, text: str) -> Dict[str, Any]:
        """
        Process a natural language memory command.
        Auto-detects if sensitive and routes accordingly.

        Examples:
            vault.remember("my wifi password is XYZ123")
            vault.remember("my favorite movie is Interstellar")
            vault.remember("bhai ka naam Rahul hai")
        """
        parsed = parse_remember_intent(text)
        if not parsed:
            # Try to store the raw text as a note
            key = f"note_{int(time.time())}"
            value = text
        else:
            key, value = parsed

        sensitive = _is_sensitive(key, value)

        nova_broadcast("VAULT_ACCESS", {
            "message": f"💾 Remembering: {key} {'🔒' if sensitive else '📝'}",
        })

        if sensitive:
            success = self._aes.store(key, value)
            # Also store non-sensitive hint in ChromaDB so semantic search finds it
            self._semantic.store(
                key,
                f"[ENCRYPTED — stored securely]",
                {"type": "secret", "sensitive": True}
            )
            return {
                "stored": success,
                "key": key,
                "sensitive": True,
                "message": f"✓ '{key}' saved securely with AES-256 encryption 🔒",
            }
        else:
            success = self._semantic.store(key, value)
            return {
                "stored": success,
                "key": key,
                "value": value,
                "sensitive": False,
                "message": f"✓ Remembered: {key} = {value} 📝",
            }

    def recall(self, query: str) -> Dict[str, Any]:
        """
        Retrieve a specific value by natural language query.

        Examples:
            vault.recall("what is my wifi password")
            vault.recall("what's my netflix password")
            vault.recall("tell me my favorite color")
        """
        nova_broadcast("VAULT_ACCESS", {"message": f"🔍 Searching memory: {query}"})

        # 1. Try encrypted vault first (for password-like queries)
        if _is_sensitive(query):
            secret = self._aes.search(query)
            if secret:
                label, value = secret
                return {
                    "found": True,
                    "key": label,
                    "value": value,
                    "sensitive": True,
                    "source": "aes_vault",
                }

        # 2. Semantic search in ChromaDB
        results = self._semantic.query(query, top_k=3)
        if results and results[0]["relevance"] > 0.5:
            best = results[0]
            # If it's marked as sensitive, retrieve from AES vault
            if best.get("value") == "[ENCRYPTED — stored securely]":
                secret = self._aes.retrieve(best["key"]) or self._aes.search(best["key"])
                if secret:
                    value = secret[1] if isinstance(secret, tuple) else secret
                    return {
                        "found": True,
                        "key": best["key"],
                        "value": value,
                        "sensitive": True,
                        "source": "aes_via_semantic",
                        "relevance": best["relevance"],
                    }

            return {
                "found": True,
                "key": best["key"],
                "value": best["value"],
                "sensitive": False,
                "source": "semantic",
                "relevance": best["relevance"],
            }

        # 3. Also check existing user_memory (integration with existing system)
        try:
            from modules.user_memory import get_user_memory
            mem = get_user_memory()
            parsed_key = parse_recall_intent(query)
            if parsed_key:
                val = mem.get(parsed_key)
                if val:
                    return {"found": True, "key": parsed_key, "value": val, "source": "user_memory"}
        except Exception:
            pass

        return {"found": False, "query": query, "message": "Memory not found"}

    def save(self, key: str, value: str, sensitive: bool = None) -> Dict[str, Any]:
        """
        Direct save by key. sensitive=None means auto-detect.
        """
        if sensitive is None:
            sensitive = _is_sensitive(key, value)

        nova_broadcast("VAULT_ACCESS", {
            "message": f"💾 Saving: {key} {'🔒' if sensitive else '📝'}",
        })

        if sensitive:
            self._aes.store(key, value)
            self._semantic.store(key, "[ENCRYPTED — stored securely]", {"sensitive": True})
        else:
            self._semantic.store(key, value)

        # Also save to existing user_memory for backwards compatibility
        try:
            from modules.user_memory import get_user_memory
            get_user_memory().save(key, value if not sensitive else "[ENCRYPTED]", source="vault")
        except Exception:
            pass

        return {"stored": True, "key": key, "sensitive": sensitive}

    def build_context_for_query(self, query: str, top_k: int = 5) -> str:
        """
        Build a context block to inject into LLM prompts.
        Called by brain.py before every AI response.

        Returns a string like:
            [Nova Memory]
            user's name: Gaurav
            favorite color: dark blue
            college: MIT
        """
        results = self._semantic.query(query, top_k=top_k)
        if not results:
            return ""

        # Filter by relevance threshold
        relevant = [r for r in results if r["relevance"] > 0.35]
        if not relevant:
            return ""

        nova_broadcast("VAULT_ACCESS", {
            "message": f"🧠 Loaded {len(relevant)} memories for context",
        })

        lines = ["[Nova Memory — Retrieved for this query]"]
        for item in relevant:
            val = item["value"]
            if val == "[ENCRYPTED — stored securely]":
                val = "***stored securely***"
            lines.append(f"  {item['key']}: {val}")

        return "\n".join(lines)

    def list_all(self) -> Dict[str, Any]:
        """List all stored memories (values masked for sensitive ones)."""
        facts = self._semantic.get_all()
        secrets = [{"key": label, "value": "🔒 [ENCRYPTED]"}
                   for label in self._aes.list_labels()]

        # Filter out secrets that appear in facts too
        secret_keys = {s["key"] for s in secrets}
        plain_facts = [f for f in facts if f["key"] not in secret_keys
                       and f.get("value") != "[ENCRYPTED — stored securely]"]

        return {
            "facts": plain_facts,
            "secrets": secrets,
            "total_facts": len(plain_facts),
            "total_secrets": len(secrets),
            "chroma_ready": self._semantic._ready,
        }

    def forget(self, key: str) -> Dict[str, Any]:
        """Delete a memory (both tiers)."""
        aes_deleted = self._aes.delete(key)
        sem_deleted = self._semantic.delete(key)
        return {"deleted": aes_deleted or sem_deleted, "key": key}

    def process_chat_message(self, message: str) -> Optional[str]:
        """
        Intercept chat messages to detect and handle memory commands.
        Returns a response string if this was a memory command, else None.

        Call this in main.py before sending to LLM.
        """
        # Check for remember intent
        parsed = parse_remember_intent(message)
        if parsed:
            result = self.remember(message)
            return result.get("message", "Got it! I'll remember that.")

        # Check for recall intent
        recall_key = parse_recall_intent(message)
        if recall_key and any(w in message.lower() for w in ["what", "tell", "remind", "bata", "kya"]):
            result = self.recall(message)
            if result["found"]:
                val = result["value"]
                key = result["key"]
                if result.get("sensitive"):
                    return f"Your {key} is: `{val}` 🔒 (kept secure)"
                return f"Your {key} is: {val} 😊"
            return None  # Let LLM handle if not found

        return None  # Not a memory command — let LLM handle


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_vault_instance: Optional[SecureVault] = None


def get_secure_vault() -> SecureVault:
    """Get singleton SecureVault instance."""
    global _vault_instance
    if _vault_instance is None:
        _vault_instance = SecureVault()
    return _vault_instance
