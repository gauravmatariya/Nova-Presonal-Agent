"""
Backwards-compatibility shim for modules.system.os_agent.
Canonical location: backend/modules/system/os_agent.py
"""
import sys
from modules.system.os_agent import *  # noqa: F401, F403
import modules.system.os_agent as _canonical
sys.modules[__name__] = _canonical
