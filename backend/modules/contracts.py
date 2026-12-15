"""
Backwards-compatibility shim for modules.core.contracts.
Canonical location: backend/modules/core/contracts.py
"""
import sys
from modules.core.contracts import *  # noqa: F401, F403
import modules.core.contracts as _canonical
sys.modules[__name__] = _canonical
