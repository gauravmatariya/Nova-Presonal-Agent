"""
Backwards-compatibility shim for modules.services.automation.
Canonical location: backend/modules/services/automation.py
"""
import sys
from modules.services.automation import *  # noqa: F401, F403
import modules.services.automation as _canonical
sys.modules[__name__] = _canonical
