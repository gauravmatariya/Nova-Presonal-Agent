"""
Backwards-compatibility shim for modules.planning.nova_planner.
Canonical location: backend/modules/planning/nova_planner.py
"""
import sys
from modules.planning.nova_planner import *  # noqa: F401, F403
import modules.planning.nova_planner as _canonical
sys.modules[__name__] = _canonical
