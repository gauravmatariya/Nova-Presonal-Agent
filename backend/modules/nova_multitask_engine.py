"""
Backwards-compatibility shim for modules.execution.nova_multitask_engine.
Canonical location: backend/modules/execution/nova_multitask_engine.py
"""
import sys
from modules.execution.nova_multitask_engine import *  # noqa: F401, F403
import modules.execution.nova_multitask_engine as _canonical
sys.modules[__name__] = _canonical
