"""Per-profile proof of possession for managed requests. No workstation identifiers."""
import base64
import hashlib
import logging
import os
import secrets
import threading
import time
from functools import lru_cache
from pathlib import Path

_lock = threading.Lock()
_logger = logging.getLogger("nova.device_identity")


@lru_cache(maxsize=4)
def _key(profile, mtime_ns, size):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    import win32crypt
    file = Path(profile) / "gateway-identity.dpapi"
    raw = win32crypt.CryptUnprotectData(file.read_bytes(), None, None, None, 1)[1]
    return Ed25519PrivateKey.from_private_bytes(raw)


def clear_cache():
    with _lock:
        _key.cache_clear()


def _identity():
    if os.getenv("NOVA_MANAGED_AI") != "1" or not os.getenv("NOVA_USER_DATA"):
        return None
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    import win32crypt
    profile = os.path.normcase(os.path.abspath(os.environ["NOVA_USER_DATA"]))
    file = Path(profile) / "gateway-identity.dpapi"
    with _lock:
        if not file.exists():
            seed = Ed25519PrivateKey.generate().private_bytes_raw()
            blob = win32crypt.CryptProtectData(seed, "Nova device", None, None, None, 1)
            # An existing profile key must never be silently rotated.
            try:
                with file.open("xb") as f:
                    f.write(blob)
            except FileExistsError:
                pass
        st = file.stat()
        return _key(profile, st.st_mtime_ns, st.st_size)


def _b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def device_id():
    try:
        key = _identity()
        return hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:32] if key else None
    except Exception:
        return None


def signed_headers(body):
    try:
        key = _identity()
    except Exception as exc:
        _logger.warning("Gateway device identity unavailable: %s", type(exc).__name__)
        return {}
    if not key:
        return {}
    ts, nonce = str(int(time.time())), secrets.token_hex(16)
    data = f"nova-ai-v1\n{ts}\n{nonce}\n{hashlib.sha256(body).hexdigest()}"
    return {"X-Nova-Device": _b64(key.public_key().public_bytes_raw()),
            "X-Nova-Time": ts, "X-Nova-Nonce": nonce,
            "X-Nova-Proof": _b64(key.sign(data.encode("ascii")))}
