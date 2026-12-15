"""
Backwards-compatibility shim for modules.perception.vision_agent.
Canonical location: backend/modules/perception/vision_agent.py
"""
import sys
from modules.perception.vision_agent import *  # noqa: F401, F403
import modules.perception.vision_agent as _canonical
sys.modules[__name__] = _canonical
