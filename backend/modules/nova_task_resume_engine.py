"""
Backwards-compatibility shim for modules.execution.nova_task_resume_engine.
Canonical location: backend/modules/execution/nova_task_resume_engine.py
"""
import sys
from modules.execution.nova_task_resume_engine import *  # noqa: F401, F403
import modules.execution.nova_task_resume_engine as _canonical
sys.modules[__name__] = _canonical
