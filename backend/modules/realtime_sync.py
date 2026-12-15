"""
Backwards-compatibility shim for modules.services.realtime_sync.
Canonical location: backend/modules/services/realtime_sync.py
"""
import sys
from modules.services.realtime_sync import *  # noqa: F401, F403
import modules.services.realtime_sync as _canonical
sys.modules[__name__] = _canonical
