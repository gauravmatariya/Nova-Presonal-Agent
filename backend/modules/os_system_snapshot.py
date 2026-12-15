"""
Backwards-compatibility shim for modules.system.os_system_snapshot.
Canonical location: backend/modules/system/os_system_snapshot.py
"""
import sys
from modules.system.os_system_snapshot import *  # noqa: F401, F403
import modules.system.os_system_snapshot as _canonical
sys.modules[__name__] = _canonical
