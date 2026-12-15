"""
Backwards-compatibility shim for modules.system.nova_target_resolver.
Canonical location: backend/modules/system/nova_target_resolver.py
"""
import sys
from modules.system.nova_target_resolver import *  # noqa: F401, F403
import modules.system.nova_target_resolver as _canonical
sys.modules[__name__] = _canonical
