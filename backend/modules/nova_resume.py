"""
Backwards-compatibility shim for modules.execution.nova_resume.
Canonical location: backend/modules/execution/nova_resume.py
"""
import sys
from modules.execution.nova_resume import *  # noqa: F401, F403
import modules.execution.nova_resume as _canonical
sys.modules[__name__] = _canonical
