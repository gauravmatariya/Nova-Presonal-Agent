"""
Backwards-compatibility shim for modules.perception.screen_awareness.
Canonical location: backend/modules/perception/screen_awareness.py
"""
import sys
from modules.perception.screen_awareness import *  # noqa: F401, F403
import modules.perception.screen_awareness as _canonical
sys.modules[__name__] = _canonical
