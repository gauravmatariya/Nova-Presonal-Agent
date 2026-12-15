"""
Backwards-compatibility shim for modules.planning.task_planner.
Canonical location: backend/modules/planning/task_planner.py
"""
import sys
from modules.planning.task_planner import *  # noqa: F401, F403
import modules.planning.task_planner as _canonical
sys.modules[__name__] = _canonical
