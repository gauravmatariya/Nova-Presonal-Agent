"""
Backwards-compatibility shim for modules.core.nova_router.
Canonical location: backend/modules/core/nova_router.py
"""
import sys
from modules.core.nova_router import *  # noqa: F401, F403
import modules.core.nova_router as _canonical
sys.modules[__name__] = _canonical
