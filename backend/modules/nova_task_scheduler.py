"""
Backwards-compatibility shim for modules.execution.nova_task_scheduler.
Canonical location: backend/modules/execution/nova_task_scheduler.py
"""
import sys
from modules.execution.nova_task_scheduler import *  # noqa: F401, F403
import modules.execution.nova_task_scheduler as _canonical
sys.modules[__name__] = _canonical
