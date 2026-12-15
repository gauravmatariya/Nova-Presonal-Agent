"""
Backwards-compatibility shim for modules.perception.camera_agent.
Canonical location: backend/modules/perception/camera_agent.py
"""
import sys
from modules.perception.camera_agent import *  # noqa: F401, F403
import modules.perception.camera_agent as _canonical
sys.modules[__name__] = _canonical
