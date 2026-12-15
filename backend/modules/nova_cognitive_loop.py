"""
Backwards-compatibility shim for modules.planning.nova_cognitive_loop.
Canonical location: backend/modules/planning/nova_cognitive_loop.py
"""
import sys
from modules.planning.nova_cognitive_loop import *  # noqa: F401, F403
import modules.planning.nova_cognitive_loop as _canonical
sys.modules[__name__] = _canonical
