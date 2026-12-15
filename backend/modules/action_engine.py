"""
Backwards-compatibility shim for modules.core.action_engine.
Canonical location: backend/modules/core/action_engine.py
"""
import sys
from modules.core.action_engine import *  # noqa: F401, F403
import modules.core.action_engine as _canonical
sys.modules[__name__] = _canonical
