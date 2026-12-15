"""
Backwards-compatibility shim for modules.security.secure_vault.
Canonical location: backend/modules/security/secure_vault.py
"""
import sys
from modules.security.secure_vault import *  # noqa: F401, F403
import modules.security.secure_vault as _canonical
sys.modules[__name__] = _canonical
