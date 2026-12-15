"""
Backwards-compatibility shim for modules.memory.nova_context_assembler.
Canonical location: backend/modules/memory/nova_context_assembler.py
"""
import sys
from modules.memory.nova_context_assembler import *  # noqa: F401, F403
import modules.memory.nova_context_assembler as _canonical
sys.modules[__name__] = _canonical
