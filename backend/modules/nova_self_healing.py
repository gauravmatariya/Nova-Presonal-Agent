"""
Backwards-compatibility shim for modules.execution.nova_self_healing.
Canonical location: backend/modules/execution/nova_self_healing.py
"""
import sys
from modules.execution.nova_self_healing import *  # noqa: F401, F403
import modules.execution.nova_self_healing as _canonical
sys.modules[__name__] = _canonical
