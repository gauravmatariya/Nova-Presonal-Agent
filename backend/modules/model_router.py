"""
Backwards-compatibility shim for modules.intelligence.model_router.
Canonical location: backend/modules/intelligence/model_router.py
"""
import sys
from modules.intelligence.model_router import *  # noqa: F401, F403
import modules.intelligence.model_router as _canonical
sys.modules[__name__] = _canonical
