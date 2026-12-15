"""
Backwards-compatibility shim for modules.execution.nova_orchestrator.
Canonical location: backend/modules/execution/nova_orchestrator.py
"""
import sys
from modules.execution.nova_orchestrator import *  # noqa: F401, F403
import modules.execution.nova_orchestrator as _canonical
sys.modules[__name__] = _canonical
