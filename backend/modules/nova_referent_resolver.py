"""
Backwards-compatibility shim for modules.memory.nova_referent_resolver.
Canonical location: backend/modules/memory/nova_referent_resolver.py
"""
import sys
from modules.memory.nova_referent_resolver import *  # noqa: F401, F403
import modules.memory.nova_referent_resolver as _canonical
sys.modules[__name__] = _canonical
