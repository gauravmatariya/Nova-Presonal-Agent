"""
Backwards-compatibility shim for modules.planning.nova_goal_arbitrator.
Canonical location: backend/modules/planning/nova_goal_arbitrator.py
"""
import sys
from modules.planning.nova_goal_arbitrator import *  # noqa: F401, F403
import modules.planning.nova_goal_arbitrator as _canonical
sys.modules[__name__] = _canonical
