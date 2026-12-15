"""
Backwards-compatibility shim for modules.system.os_command_engine.
Canonical location: backend/modules/system/os_command_engine.py
"""
import sys
from modules.system.os_command_engine import *  # noqa: F401, F403
import modules.system.os_command_engine as _canonical
sys.modules[__name__] = _canonical
