"""
Backwards-compatibility shim for modules.services.proactive_monitor.
Canonical location: backend/modules/services/proactive_monitor.py
"""
import sys
from modules.services.proactive_monitor import *  # noqa: F401, F403
import modules.services.proactive_monitor as _canonical
sys.modules[__name__] = _canonical
