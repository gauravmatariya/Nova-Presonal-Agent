"""
Backwards-compatibility shim for modules.system.os_agent_v2.
Canonical location: backend/modules/system/os_agent_v2.py
"""
import sys
from modules.system.os_agent_v2 import *  # noqa: F401, F403
import modules.system.os_agent_v2 as _canonical
sys.modules[__name__] = _canonical
