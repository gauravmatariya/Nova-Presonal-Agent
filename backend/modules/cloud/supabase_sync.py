"""Offline-first Supabase REST adapter, owner RBAC, opt-in encrypted sync, and analytics bridge."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

logger = logging.getLogger("nova.cloud.supabase_sync")

_SENSITIVE_FIELDS = frozenset({
    "password", "passwd", "pwd", "pin", "otp", "secret", "token",
    "api_key", "apikey", "private_key", "credential", "message",
    "content", "memory", "plaintext", "email", "phone",
})


class OwnerAccessDenied(PermissionError):
    """Raised when server-side verification rejects non-owner access (HTTP 403)."""

    status_code = 403

    def __init__(self, detail: str = "Forbidden: verified owner access required"):
        super().__init__(detail)
        self.detail = detail


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_user_data_dir(user_data_dir: Optional[Path] = None) -> Path:
    if user_data_dir is not None:
        return Path(user_data_dir)
    env_dir = os.environ.get("NOVA_USER_DATA", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path(__file__).resolve().parents[2]


def _derive_sync_key(key_material: str, salt: bytes) -> bytes:
    if not key_material:
        raise ValueError("Encryption key material is required for cloud sync")
    return hashlib.pbkdf2_hmac("sha256", key_material.encode("utf-8"), salt, 100_000, dklen=32)


def encrypt_sync_payload(
    payload: Any,
    key_material: str,
    salt: Optional[bytes] = None,
) -> Dict[str, str]:
    """Encrypts a JSON-serializable payload client-side using AES-256-GCM."""
    from Crypto.Cipher import AES
    from Crypto.Random import get_random_bytes

    salt_bytes = salt if salt is not None else get_random_bytes(16)
    key = _derive_sync_key(key_material, salt_bytes)
    nonce = get_random_bytes(12)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    ciphertext, tag = cipher.encrypt_and_digest(raw)
    return {
        "encrypted_payload": base64.b64encode(ciphertext).decode("ascii"),
        "encryption_iv": base64.b64encode(nonce).decode("ascii"),
        "encryption_tag": base64.b64encode(tag).decode("ascii"),
        "encryption_salt": base64.b64encode(salt_bytes).decode("ascii"),
        "encryption_algo": "AES-256-GCM",
    }


def decrypt_sync_payload(
    envelope: Dict[str, str],
    key_material: str,
    salt: Optional[bytes] = None,
) -> Any:
    """Decrypts an AES-256-GCM sync envelope produced by encrypt_sync_payload."""
    from Crypto.Cipher import AES

    salt_bytes = salt if salt is not None else base64.b64decode(envelope["encryption_salt"])
    key = _derive_sync_key(key_material, salt_bytes)
    ciphertext = base64.b64decode(envelope["encrypted_payload"])
    nonce = base64.b64decode(envelope["encryption_iv"])
    tag = base64.b64decode(envelope["encryption_tag"])
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    plaintext = cipher.decrypt_and_verify(ciphertext, tag)
    return json.loads(plaintext.decode("utf-8"))


def _load_or_create_sync_salt(user_dir: Path) -> bytes:
    user_dir.mkdir(parents=True, exist_ok=True)
    salt_path = user_dir / ".cloud_sync_salt"
    if salt_path.is_file():
        raw = salt_path.read_bytes()
        if len(raw) >= 16:
            return raw
    salt = secrets.token_bytes(16)
    salt_path.write_bytes(salt)
    try:
        os.chmod(salt_path, 0o600)
    except OSError:
        pass
    return salt


def _read_memory_preferences(user_dir: Path) -> Dict[str, bool]:
    defaults = {"memory_enabled": True, "temporary_mode": False}
    for fname in ("memory_settings.json", "nova_settings.json"):
        cfg_path = user_dir / fname
        if cfg_path.is_file():
            try:
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return {
                        "memory_enabled": bool(raw.get("memory_enabled", True)),
                        "temporary_mode": bool(raw.get("temporary_mode", False)),
                    }
            except Exception:
                continue
    return defaults


def _is_secret_fact(key: str, value: str) -> bool:
    val_u = str(value or "").strip().upper()
    if val_u in ("[ENCRYPTED]", "[REDACTED]") or val_u.startswith("[ENCRYPTED"):
        return True
    combined = f"{key} {value}".lower()
    return any(tok in combined for tok in (
        "password", "passwd", "pwd", "pin", "otp", "secret", "token",
        "api_key", "apikey", "private_key", "cvv", "cvc", "mpin", "ssn", "aadhaar",
    ))


def _sanitize_analytics_metadata(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(metadata, dict):
        return {}
    clean: Dict[str, Any] = {}
    for k, v in metadata.items():
        kl = str(k).lower()
        if any(s in kl for s in _SENSITIVE_FIELDS):
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            clean[str(k)] = v
        elif isinstance(v, dict):
            clean[str(k)] = _sanitize_analytics_metadata(v)
    return clean


class _OfflineCloudState:
    """Thread-safe profile-local offline fallback store for sync/device/RBAC state."""

    def __init__(self, state_path: Path):
        self._path = state_path
        self._lock = threading.RLock()

    def load(self) -> Dict[str, Any]:
        with self._lock:
            if self._path.is_file():
                try:
                    data = json.loads(self._path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        return data
                except Exception:
                    pass
            return {
                "profiles": {},
                "tokens": {},
                "devices": {},
                "conversations": {},
                "messages": [],
                "memories": {},
                "releases": [],
                "telemetry": [],
                "feedback": [],
            }

    def save(self, data: Dict[str, Any]) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)


class MongoAnalyticsBridge:
    """Optional MongoDB global analytics bridge using MONGODB_URI when available."""

    def __init__(self, uri: Optional[str] = None, db_name: str = "nova_analytics"):
        self._uri = (uri if uri is not None else os.environ.get("MONGODB_URI", "")).strip()
        self._db_name = db_name
        self._client = None
        self._last_error: Optional[str] = None

    @property
    def enabled(self) -> bool:
        return bool(self._uri)

    def _get_collection(self, collection_name: str):
        if not self._uri:
            return None
        try:
            import pymongo
            if self._client is None:
                self._client = pymongo.MongoClient(
                    self._uri,
                    serverSelectionTimeoutMS=2000,
                    connectTimeoutMS=2000,
                )
            return self._client[self._db_name][collection_name]
        except Exception as exc:
            self._last_error = str(exc)
            logger.debug("[CLOUD_MONGO] Unavailable (%s): %s", type(exc).__name__, exc)
            return None

    def record_event(
        self,
        event_type: str,
        *,
        platform: str = "windows",
        app_version: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not self.enabled:
            return {"recorded": False, "mode": "disabled", "reason": "MONGODB_URI not configured"}
        doc = {
            "event_type": str(event_type),
            "platform": str(platform),
            "app_version": str(app_version),
            "metadata": _sanitize_analytics_metadata(metadata),
            "created_at": _utc_now_iso(),
        }
        col = self._get_collection("telemetry_events")
        if col is None:
            return {"recorded": False, "mode": "degraded", "reason": self._last_error or "pymongo unavailable"}
        try:
            res = col.insert_one(doc)
            return {"recorded": True, "mode": "mongodb", "inserted_id": str(res.inserted_id)}
        except Exception as exc:
            self._last_error = str(exc)
            logger.warning("[CLOUD_MONGO] Event write degraded: %s", type(exc).__name__)
            return {"recorded": False, "mode": "degraded", "reason": str(exc)}

    def get_summary(self) -> Dict[str, Any]:
        if not self.enabled:
            return {"enabled": False, "connected": False, "total_events": 0}
        col = self._get_collection("telemetry_events")
        if col is None:
            return {
                "enabled": True,
                "connected": False,
                "total_events": 0,
                "reason": self._last_error or "pymongo unavailable",
            }
        try:
            total = int(col.count_documents({}))
            return {"enabled": True, "connected": True, "total_events": total}
        except Exception as exc:
            self._last_error = str(exc)
            return {"enabled": True, "connected": False, "total_events": 0, "reason": str(exc)}


class SupabaseSyncClient:
    """
    Safe offline-first Supabase REST/Auth adapter and opt-in encrypted sync engine.

    Uses env vars SUPABASE_URL, SUPABASE_ANON_KEY, and server-side
    SUPABASE_SERVICE_ROLE_KEY when configured. Never hardcodes credentials.
    """

    def __init__(
        self,
        *,
        user_data_dir: Optional[Path] = None,
        supabase_url: Optional[str] = None,
        anon_key: Optional[str] = None,
        service_role_key: Optional[str] = None,
        http_handler: Optional[Callable[..., Tuple[int, Any]]] = None,
        timeout: float = 10.0,
    ):
        self._explicit_user_dir = Path(user_data_dir) if user_data_dir is not None else None
        self._explicit_url = supabase_url
        self._explicit_anon_key = anon_key
        self._explicit_service_key = service_role_key
        self._http_handler = http_handler
        self._timeout = timeout
        self._lock = threading.RLock()

    @property
    def user_data_dir(self) -> Path:
        return _resolve_user_data_dir(self._explicit_user_dir)

    @property
    def supabase_url(self) -> str:
        raw = self._explicit_url if self._explicit_url is not None else os.environ.get("SUPABASE_URL", "")
        return str(raw or "").strip().rstrip("/")

    @property
    def anon_key(self) -> str:
        raw = self._explicit_anon_key if self._explicit_anon_key is not None else os.environ.get("SUPABASE_ANON_KEY", "")
        return str(raw or "").strip()

    @property
    def service_role_key(self) -> str:
        raw = (
            self._explicit_service_key
            if self._explicit_service_key is not None
            else os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
        )
        return str(raw or "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.supabase_url and (self.anon_key or self.service_role_key))

    @property
    def mode(self) -> str:
        return "online_supabase" if self.is_configured else "offline_local"

    def _offline_store(self) -> _OfflineCloudState:
        return _OfflineCloudState(self.user_data_dir / ".cloud_sync_state.json")

    def _headers(self, *, access_token: Optional[str] = None, use_service_role: bool = False) -> Dict[str, str]:
        if use_service_role:
            if not self.service_role_key:
                raise OwnerAccessDenied("Server service role key is not configured")
            api_key = self.service_role_key
            bearer = self.service_role_key
        else:
            api_key = self.anon_key or self.service_role_key
            bearer = access_token or api_key
        return {
            "apikey": api_key,
            "Authorization": f"Bearer {bearer}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        access_token: Optional[str] = None,
        use_service_role: bool = False,
        json_body: Any = None,
        params: Optional[Dict[str, str]] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, Any]:
        if not self.is_configured:
            raise RuntimeError("Supabase is not configured")
        url = f"{self.supabase_url}/{path.lstrip('/')}"
        headers = self._headers(access_token=access_token, use_service_role=use_service_role)
        if extra_headers:
            headers.update(extra_headers)

        if self._http_handler is not None:
            return self._http_handler(
                method=method.upper(),
                url=url,
                headers=headers,
                json_body=json_body,
                params=params,
                timeout=self._timeout,
            )

        import requests
        resp = requests.request(
            method=method.upper(),
            url=url,
            headers=headers,
            json=json_body,
            params=params,
            timeout=self._timeout,
        )
        try:
            payload = resp.json() if resp.content else None
        except Exception:
            payload = resp.text
        return resp.status_code, payload

    # ── Server-Side Authentication & Owner RBAC ───────────────────────

    def register_offline_user(
        self,
        *,
        user_id: str,
        access_token: str,
        role: str = "user",
        display_name: str = "",
        deleted_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Registers an authenticated profile in offline fallback state for local/test execution."""
        if role not in ("user", "owner"):
            raise ValueError(f"Unsupported role: {role}")
        store = self._offline_store()
        with self._lock:
            state = store.load()
            profile = {
                "id": user_id,
                "display_name": display_name,
                "role": role,
                "created_at": _utc_now_iso(),
                "deleted_at": deleted_at,
            }
            state["profiles"][user_id] = profile
            state["tokens"][access_token] = user_id
            store.save(state)
            return dict(profile)

    def _resolve_authenticated_profile(self, access_token: Optional[str]) -> Dict[str, Any]:
        token = str(access_token or "").strip()
        if not token:
            raise OwnerAccessDenied("Authentication token is required")

        if not self.is_configured:
            state = self._offline_store().load()
            user_id = state.get("tokens", {}).get(token)
            if not user_id:
                raise OwnerAccessDenied("Invalid or unknown session token")
            profile = state.get("profiles", {}).get(user_id)
            if not isinstance(profile, dict):
                raise OwnerAccessDenied("Authenticated profile not found")
            if profile.get("deleted_at") is not None:
                raise OwnerAccessDenied("Profile has been deleted")
            return dict(profile)

        status, auth_user = self._request("GET", "/auth/v1/user", access_token=token)
        if status != 200 or not isinstance(auth_user, dict) or not auth_user.get("id"):
            raise OwnerAccessDenied("Invalid or expired authentication token")
        user_id = str(auth_user["id"])

        use_sr = bool(self.service_role_key)
        p_status, rows = self._request(
            "GET",
            "/rest/v1/nova_profiles",
            access_token=token if not use_sr else None,
            use_service_role=use_sr,
            params={"id": f"eq.{user_id}", "select": "id,role,display_name,deleted_at"},
        )
        if p_status != 200 or not isinstance(rows, list) or not rows:
            raise OwnerAccessDenied("User profile not found")
        profile = rows[0]
        if profile.get("deleted_at") is not None:
            raise OwnerAccessDenied("Profile has been deleted")
        return dict(profile)

    def verify_owner_access(
        self,
        access_token: Optional[str] = None,
        **_ignored_client_claims: Any,
    ) -> Dict[str, Any]:
        """
        Verifies caller has server-side role='owner' in nova_profiles.

        Explicitly ignores any frontend-supplied role, email, or phone claims.
        Raises OwnerAccessDenied (PermissionError, status_code=403) on denial.
        """
        profile = self._resolve_authenticated_profile(access_token)
        if profile.get("role") != "owner":
            raise OwnerAccessDenied("Forbidden: verified owner role required")
        return {
            "authorized": True,
            "user_id": profile["id"],
            "role": "owner",
        }

    def get_owner_stats(self, access_token: Optional[str] = None, **client_claims: Any) -> Dict[str, Any]:
        """Returns aggregate-only stats for verified owners (never messages/memories/secrets)."""
        self.verify_owner_access(access_token=access_token, **client_claims)

        if self.is_configured:
            use_sr = bool(self.service_role_key)
            status, payload = self._request(
                "POST",
                "/rest/v1/rpc/get_nova_owner_stats",
                access_token=access_token if not use_sr else None,
                use_service_role=use_sr,
                json_body={},
            )
            if status == 200 and payload:
                row = payload[0] if isinstance(payload, list) else payload
                return {"mode": self.mode, "stats": row}
            raise RuntimeError(f"Failed to fetch owner stats (status={status})")

        state = self._offline_store().load()
        profiles = [p for p in state.get("profiles", {}).values() if p.get("deleted_at") is None]
        devices = [d for d in state.get("devices", {}).values() if d.get("revoked_at") is None]
        now_ts = time.time()

        def _active_since(seconds: int) -> int:
            users = set()
            for dev in devices:
                seen = dev.get("last_seen_ts", 0.0)
                if seen >= now_ts - seconds:
                    users.add(dev.get("user_id"))
            return len(users)

        downloads = sum(int(r.get("download_count", 0)) for r in state.get("releases", []))
        downloads += sum(1 for ev in state.get("telemetry", []) if ev.get("event_type") == "app_download")

        return {
            "mode": self.mode,
            "stats": {
                "total_users": len(profiles),
                "online_users": _active_since(300),
                "dau": _active_since(86400),
                "wau": _active_since(7 * 86400),
                "mau": _active_since(30 * 86400),
                "active_installations": len(devices),
                "total_downloads": downloads,
                "generated_at": _utc_now_iso(),
            },
        }

    # ── Device Tracking & Session Revocation ──────────────────────────

    def register_or_heartbeat_device(
        self,
        *,
        user_id: str,
        device_id: str,
        platform_name: str = "windows",
        app_version: str = "",
        access_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not user_id or not device_id:
            raise ValueError("user_id and device_id are required")

        now_iso = _utc_now_iso()
        if self.is_configured:
            status, existing = self._request(
                "GET",
                "/rest/v1/nova_devices",
                access_token=access_token,
                use_service_role=not access_token and bool(self.service_role_key),
                params={
                    "user_id": f"eq.{user_id}",
                    "device_id": f"eq.{device_id}",
                    "select": "device_id,revoked_at,last_seen_at",
                },
            )
            if status == 200 and isinstance(existing, list) and existing and existing[0].get("revoked_at"):
                return {"allowed": False, "revoked": True, "device_id": device_id, "mode": self.mode}

            up_status, rows = self._request(
                "POST",
                "/rest/v1/nova_devices",
                access_token=access_token,
                use_service_role=not access_token and bool(self.service_role_key),
                params={"on_conflict": "user_id,device_id"},
                extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
                json_body={
                    "user_id": user_id,
                    "device_id": device_id,
                    "platform": platform_name,
                    "app_version": app_version,
                    "last_seen_at": now_iso,
                },
            )
            if up_status not in (200, 201):
                raise RuntimeError(f"Failed to register device (status={up_status})")
            row = rows[0] if isinstance(rows, list) and rows else {"device_id": device_id}
            return {"allowed": True, "revoked": False, "device": row, "mode": self.mode}

        store = self._offline_store()
        key = f"{user_id}:{device_id}"
        with self._lock:
            state = store.load()
            cur = state["devices"].get(key)
            if cur and cur.get("revoked_at") is not None:
                return {"allowed": False, "revoked": True, "device_id": device_id, "mode": self.mode}
            record = {
                "user_id": user_id,
                "device_id": device_id,
                "platform": platform_name,
                "app_version": app_version,
                "last_seen_at": now_iso,
                "last_seen_ts": time.time(),
                "revoked_at": None,
                "created_at": cur.get("created_at", now_iso) if cur else now_iso,
            }
            state["devices"][key] = record
            store.save(state)
            return {"allowed": True, "revoked": False, "device": record, "mode": self.mode}

    def is_device_active(
        self,
        *,
        user_id: str,
        device_id: str,
        access_token: Optional[str] = None,
    ) -> bool:
        if self.is_configured:
            status, rows = self._request(
                "GET",
                "/rest/v1/nova_devices",
                access_token=access_token,
                use_service_role=not access_token and bool(self.service_role_key),
                params={"user_id": f"eq.{user_id}", "device_id": f"eq.{device_id}", "select": "revoked_at"},
            )
            return status == 200 and isinstance(rows, list) and bool(rows) and rows[0].get("revoked_at") is None

        state = self._offline_store().load()
        rec = state.get("devices", {}).get(f"{user_id}:{device_id}")
        return bool(rec and rec.get("revoked_at") is None)

    def revoke_device(
        self,
        *,
        user_id: str,
        device_id: str,
        access_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        now_iso = _utc_now_iso()
        if self.is_configured:
            status, rows = self._request(
                "PATCH",
                "/rest/v1/nova_devices",
                access_token=access_token,
                use_service_role=not access_token and bool(self.service_role_key),
                params={"user_id": f"eq.{user_id}", "device_id": f"eq.{device_id}"},
                json_body={"revoked_at": now_iso},
            )
            if status not in (200, 204):
                raise RuntimeError(f"Failed to revoke device (status={status})")
            return {"revoked": bool(rows) if isinstance(rows, list) else True, "device_id": device_id, "revoked_at": now_iso}

        store = self._offline_store()
        key = f"{user_id}:{device_id}"
        with self._lock:
            state = store.load()
            rec = state.get("devices", {}).get(key)
            if not rec:
                return {"revoked": False, "device_id": device_id}
            rec["revoked_at"] = now_iso
            store.save(state)
            return {"revoked": True, "device_id": device_id, "revoked_at": now_iso}

    def revoke_all_other_devices(
        self,
        *,
        user_id: str,
        current_device_id: str,
        access_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        now_iso = _utc_now_iso()
        if self.is_configured:
            status, rows = self._request(
                "PATCH",
                "/rest/v1/nova_devices",
                access_token=access_token,
                use_service_role=not access_token and bool(self.service_role_key),
                params={
                    "user_id": f"eq.{user_id}",
                    "device_id": f"neq.{quote(current_device_id, safe='')}",
                    "revoked_at": "is.null",
                },
                json_body={"revoked_at": now_iso},
            )
            if status not in (200, 204):
                raise RuntimeError(f"Failed to revoke other devices (status={status})")
            if access_token:
                try:
                    self._request("POST", "/auth/v1/logout?scope=others", access_token=access_token)
                except Exception:
                    pass
            count = len(rows) if isinstance(rows, list) else 0
            return {"revoked_count": count, "kept_device_id": current_device_id}

        store = self._offline_store()
        with self._lock:
            state = store.load()
            count = 0
            for rec in state.get("devices", {}).values():
                if rec.get("user_id") == user_id and rec.get("device_id") != current_device_id and rec.get("revoked_at") is None:
                    rec["revoked_at"] = now_iso
                    count += 1
            store.save(state)
            return {"revoked_count": count, "kept_device_id": current_device_id}

    def list_devices(self, *, user_id: str, access_token: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.is_configured:
            status, rows = self._request(
                "GET",
                "/rest/v1/nova_devices",
                access_token=access_token,
                use_service_role=not access_token and bool(self.service_role_key),
                params={"user_id": f"eq.{user_id}", "order": "last_seen_at.desc"},
            )
            return list(rows) if status == 200 and isinstance(rows, list) else []

        state = self._offline_store().load()
        return [
            dict(rec)
            for rec in state.get("devices", {}).values()
            if rec.get("user_id") == user_id
        ]

    # ── Local-to-Cloud Migration Preview & Opt-In Encrypted Sync ──────

    def _collect_local_non_secret_data(self) -> Dict[str, Any]:
        user_dir = self.user_data_dir
        facts: List[Dict[str, str]] = []
        conversations: Dict[str, List[Dict[str, Any]]] = {}
        projects: List[Dict[str, Any]] = []
        excluded_secrets = 0

        db_path = user_dir / "nova_memory.db"
        if db_path.is_file():
            conn = sqlite3.connect(str(db_path), timeout=5)
            conn.row_factory = sqlite3.Row
            try:
                tables = {
                    row["name"]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                if "user_facts" in tables:
                    for row in conn.execute("SELECT key, value, data_type FROM user_facts").fetchall():
                        if _is_secret_fact(row["key"], row["value"]):
                            excluded_secrets += 1
                            continue
                        facts.append({
                            "key": row["key"],
                            "value": row["value"],
                            "data_type": row["data_type"] or "general",
                        })
                if "messages" in tables:
                    for row in conn.execute("SELECT id, session, role, content, timestamp FROM messages ORDER BY id ASC").fetchall():
                        conversations.setdefault(row["session"], []).append({
                            "client_message_id": str(row["id"]),
                            "role": row["role"] if row["role"] in ("user", "assistant", "system") else "user",
                            "content": row["content"],
                            "timestamp": row["timestamp"],
                        })
                if "nova_projects" in tables:
                    for row in conn.execute("SELECT project_id, name, current_state FROM nova_projects").fetchall():
                        projects.append(dict(row))
            finally:
                conn.close()

        json_mem = user_dir / "nova_user_memory.json"
        if not facts and json_mem.is_file():
            try:
                raw = json.loads(json_mem.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        val = v.get("value", "") if isinstance(v, dict) else str(v)
                        dtype = v.get("data_type", "general") if isinstance(v, dict) else "general"
                        if _is_secret_fact(k, val):
                            excluded_secrets += 1
                            continue
                        facts.append({"key": k, "value": val, "data_type": dtype})
            except Exception:
                pass

        return {
            "facts": facts,
            "conversations": conversations,
            "projects": projects,
            "excluded_secrets": excluded_secrets,
            "preferences": _read_memory_preferences(user_dir),
        }

    def preview_local_to_cloud_migration(self) -> Dict[str, Any]:
        """Returns a safe preview of local profile items eligible for opt-in encrypted sync."""
        data = self._collect_local_non_secret_data()
        total_messages = sum(len(msgs) for msgs in data["conversations"].values())
        return {
            "profile_dir": str(self.user_data_dir),
            "mode": self.mode,
            "opt_in_required": True,
            "encrypted_sync_required": True,
            "encryption_algo": "AES-256-GCM",
            "facts_count": len(data["facts"]),
            "fact_keys": [f["key"] for f in data["facts"]],
            "conversations_count": len(data["conversations"]),
            "messages_count": total_messages,
            "projects_count": len(data["projects"]),
            "excluded_secrets_count": data["excluded_secrets"],
            "memory_preferences": data["preferences"],
        }

    def sync_local_to_cloud(
        self,
        *,
        user_id: str,
        opt_in: bool = False,
        encryption_key: Optional[str] = None,
        access_token: Optional[str] = None,
        sync_conversations: bool = True,
        sync_memories: bool = True,
    ) -> Dict[str, Any]:
        """
        Encrypts and syncs eligible non-secret memories and conversations to Supabase (or local offline queue).

        Strictly requires explicit opt_in=True and respects memory_enabled / temporary_mode.
        """
        if not opt_in:
            return {"synced": False, "reason": "opt_in_required", "mode": self.mode}
        if not user_id:
            raise ValueError("user_id is required")

        data = self._collect_local_non_secret_data()
        prefs = data["preferences"]
        if prefs.get("temporary_mode"):
            return {"synced": False, "reason": "temporary_mode_active", "mode": self.mode}

        key_material = (encryption_key or os.environ.get("MEMORY_ENCRYPTION_KEY", "")).strip()
        if not key_material:
            raise ValueError("Encryption key (encryption_key or MEMORY_ENCRYPTION_KEY) is required for opt-in sync")

        salt = _load_or_create_sync_salt(self.user_data_dir)
        synced_memories = 0
        synced_conversations = 0
        synced_messages = 0

        memory_rows: List[Dict[str, Any]] = []
        if sync_memories and prefs.get("memory_enabled", True):
            for fact in data["facts"]:
                env = encrypt_sync_payload({"value": fact["value"]}, key_material, salt=salt)
                memory_rows.append({
                    "user_id": user_id,
                    "memory_key": fact["key"],
                    "encrypted_value": env["encrypted_payload"],
                    "encryption_iv": env["encryption_iv"],
                    "encryption_tag": env["encryption_tag"],
                    "encryption_algo": env["encryption_algo"],
                    "data_type": fact["data_type"],
                    "memory_enabled": prefs.get("memory_enabled", True),
                    "temporary_mode": False,
                })

        conv_payloads: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
        if sync_conversations:
            for session_id, msgs in data["conversations"].items():
                summary_env = encrypt_sync_payload(
                    {"session_id": session_id, "message_count": len(msgs)},
                    key_material,
                    salt=salt,
                )
                conv_row = {
                    "user_id": user_id,
                    "session_id": session_id,
                    "title": f"Session {session_id}",
                    "sync_enabled": True,
                    "encrypted_summary": summary_env["encrypted_payload"],
                    "encryption_iv": summary_env["encryption_iv"],
                    "encryption_tag": summary_env["encryption_tag"],
                    "encryption_algo": summary_env["encryption_algo"],
                }
                msg_rows = []
                for msg in msgs:
                    m_env = encrypt_sync_payload(
                        {"content": msg["content"], "timestamp": msg.get("timestamp")},
                        key_material,
                        salt=salt,
                    )
                    msg_rows.append({
                        "user_id": user_id,
                        "role": msg["role"],
                        "encrypted_payload": m_env["encrypted_payload"],
                        "encryption_iv": m_env["encryption_iv"],
                        "encryption_tag": m_env["encryption_tag"],
                        "encryption_algo": m_env["encryption_algo"],
                        "client_message_id": msg.get("client_message_id"),
                    })
                conv_payloads.append((conv_row, msg_rows))

        if self.is_configured:
            use_sr = not access_token and bool(self.service_role_key)
            if memory_rows:
                st, _ = self._request(
                    "POST",
                    "/rest/v1/nova_user_memories",
                    access_token=access_token,
                    use_service_role=use_sr,
                    params={"on_conflict": "user_id,memory_key"},
                    extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
                    json_body=memory_rows,
                )
                if st not in (200, 201):
                    raise RuntimeError(f"Failed to sync memories (status={st})")
                synced_memories = len(memory_rows)

            for conv_row, msg_rows in conv_payloads:
                c_st, c_res = self._request(
                    "POST",
                    "/rest/v1/nova_conversations",
                    access_token=access_token,
                    use_service_role=use_sr,
                    params={"on_conflict": "user_id,session_id"},
                    extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
                    json_body=conv_row,
                )
                if c_st not in (200, 201) or not isinstance(c_res, list) or not c_res:
                    raise RuntimeError(f"Failed to sync conversation (status={c_st})")
                conv_id = c_res[0]["id"]
                synced_conversations += 1
                if msg_rows:
                    enriched = [{**m, "conversation_id": conv_id} for m in msg_rows]
                    m_st, _ = self._request(
                        "POST",
                        "/rest/v1/nova_messages",
                        access_token=access_token,
                        use_service_role=use_sr,
                        json_body=enriched,
                    )
                    if m_st not in (200, 201):
                        raise RuntimeError(f"Failed to sync messages (status={m_st})")
                    synced_messages += len(enriched)
        else:
            store = self._offline_store()
            with self._lock:
                state = store.load()
                for row in memory_rows:
                    state["memories"][f"{user_id}:{row['memory_key']}"] = row
                synced_memories = len(memory_rows)
                for conv_row, msg_rows in conv_payloads:
                    ckey = f"{user_id}:{conv_row['session_id']}"
                    state["conversations"][ckey] = conv_row
                    synced_conversations += 1
                    for m in msg_rows:
                        state["messages"].append({**m, "session_id": conv_row["session_id"]})
                        synced_messages += 1
                store.save(state)

        return {
            "synced": True,
            "mode": self.mode,
            "encryption_algo": "AES-256-GCM",
            "synced_memories": synced_memories,
            "synced_conversations": synced_conversations,
            "synced_messages": synced_messages,
            "memories_skipped_disabled": not prefs.get("memory_enabled", True),
        }

    # ── Safe Account Deletion ─────────────────────────────────────────

    def delete_account(
        self,
        *,
        user_id: str,
        confirm: bool = False,
        access_token: Optional[str] = None,
        delete_local: bool = True,
    ) -> Dict[str, Any]:
        """
        Safely deletes cloud-synced records, soft-deletes profile, and optionally clears
        profile-local files inside NOVA_USER_DATA. Requires confirm=True.
        """
        if not confirm:
            return {"deleted": False, "reason": "confirmation_required"}
        if not user_id:
            raise ValueError("user_id is required")

        now_iso = _utc_now_iso()
        if self.is_configured:
            use_sr = bool(self.service_role_key)
            for table in ("nova_messages", "nova_conversations", "nova_user_memories", "nova_devices"):
                self._request(
                    "DELETE",
                    f"/rest/v1/{table}",
                    access_token=access_token if not use_sr else None,
                    use_service_role=use_sr,
                    params={"user_id": f"eq.{user_id}"},
                )
            self._request(
                "PATCH",
                "/rest/v1/nova_profiles",
                access_token=access_token if not use_sr else None,
                use_service_role=use_sr,
                params={"id": f"eq.{user_id}"},
                json_body={"deleted_at": now_iso, "display_name": "", "email": None, "phone": None},
            )
            if use_sr:
                try:
                    self._request(
                        "DELETE",
                        f"/auth/v1/admin/users/{quote(user_id, safe='')}",
                        use_service_role=True,
                    )
                except Exception as exc:
                    logger.warning("[CLOUD_SYNC] Auth admin user deletion note: %s", exc)
        else:
            store = self._offline_store()
            with self._lock:
                state = store.load()
                state["messages"] = [m for m in state.get("messages", []) if m.get("user_id") != user_id]
                state["conversations"] = {
                    k: v for k, v in state.get("conversations", {}).items() if v.get("user_id") != user_id
                }
                state["memories"] = {
                    k: v for k, v in state.get("memories", {}).items() if v.get("user_id") != user_id
                }
                state["devices"] = {
                    k: v for k, v in state.get("devices", {}).items() if v.get("user_id") != user_id
                }
                if user_id in state.get("profiles", {}):
                    state["profiles"][user_id]["deleted_at"] = now_iso
                state["tokens"] = {
                    t: uid for t, uid in state.get("tokens", {}).items() if uid != user_id
                }
                store.save(state)

        local_cleared = False
        if delete_local and os.environ.get("NOVA_USER_DATA", "").strip():
            # Only wipe local artifacts when explicitly scoped to an isolated NOVA_USER_DATA folder.
            user_dir = self.user_data_dir
            for fname in (
                "nova_memory.db", "nova_user_memory.json", "nova_vault.db",
                ".vault_salt", ".cloud_sync_salt", "memory_settings.json",
                "resource_mode.json", "search-folders.txt",
            ):
                p = user_dir / fname
                if p.is_file():
                    p.unlink(missing_ok=True)
                    local_cleared = True
            chroma = user_dir / "nova_chroma"
            if chroma.is_dir():
                shutil.rmtree(chroma, ignore_errors=True)
                local_cleared = True

        return {
            "deleted": True,
            "user_id": user_id,
            "mode": self.mode,
            "deleted_at": now_iso,
            "local_cleared": local_cleared,
        }


def get_supabase_sync(**kwargs: Any) -> SupabaseSyncClient:
    """Factory returning a fresh SupabaseSyncClient reading current env/NOVA_USER_DATA."""
    return SupabaseSyncClient(**kwargs)
