"""
Backwards-compatibility shim for modules.services.experience_engine.
Canonical location: backend/modules/services/experience_engine.py
"""
import sys
from modules.services.experience_engine import *  # noqa: F401, F403
import modules.services.experience_engine as _canonical
sys.modules[__name__] = _canonical
