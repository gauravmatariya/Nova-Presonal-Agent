"""
Backwards-compatibility shim for modules.planning.nova_master_planner.
Canonical location: backend/modules/planning/nova_master_planner.py
"""
import sys
from modules.planning.nova_master_planner import *  # noqa: F401, F403
import modules.planning.nova_master_planner as _canonical
sys.modules[__name__] = _canonical
