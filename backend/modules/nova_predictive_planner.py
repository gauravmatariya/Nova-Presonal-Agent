"""
Backwards-compatibility shim for modules.planning.nova_predictive_planner.
Canonical location: backend/modules/planning/nova_predictive_planner.py
"""
import sys
from modules.planning.nova_predictive_planner import *  # noqa: F401, F403
import modules.planning.nova_predictive_planner as _canonical
sys.modules[__name__] = _canonical
