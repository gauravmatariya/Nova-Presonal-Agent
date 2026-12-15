"""
Backwards-compatibility shim for modules.core.nova_conversation_engine.
Canonical location: backend/modules/core/nova_conversation_engine.py
"""
import sys
from modules.core.nova_conversation_engine import *  # noqa: F401, F403
import modules.core.nova_conversation_engine as _canonical
sys.modules[__name__] = _canonical
