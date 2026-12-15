"""
Backwards-compatibility shim for modules.system.os_tool_registry.
Canonical location: backend/modules/system/os_tool_registry.py
"""
import sys
from modules.system.os_tool_registry import *  # noqa: F401, F403
import modules.system.os_tool_registry as _canonical
sys.modules[__name__] = _canonical
