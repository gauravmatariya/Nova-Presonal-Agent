"""
Backwards-compatibility shim for modules.core.nova_intent_simulator.
Canonical location: backend/modules/core/nova_intent_simulator.py
"""
import sys
from modules.core.nova_intent_simulator import *  # noqa: F401, F403
import modules.core.nova_intent_simulator as _canonical
sys.modules[__name__] = _canonical
