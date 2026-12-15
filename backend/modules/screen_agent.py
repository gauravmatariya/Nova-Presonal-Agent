"""
Backwards-compatibility shim for modules.perception.screen_agent.
Canonical location: backend/modules/perception/screen_agent.py
"""
import sys
from modules.perception.screen_agent import *  # noqa: F401, F403
import modules.perception.screen_agent as _canonical
sys.modules[__name__] = _canonical
