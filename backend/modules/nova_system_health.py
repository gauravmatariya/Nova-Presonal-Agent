"""
Backwards-compatibility shim for modules.system.nova_system_health.
Canonical location: backend/modules/system/nova_system_health.py
"""
import sys
from modules.system.nova_system_health import *  # noqa: F401, F403
import modules.system.nova_system_health as _canonical
sys.modules[__name__] = _canonical
