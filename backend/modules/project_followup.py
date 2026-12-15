"""
Backwards-compatibility shim for modules.services.project_followup.
Canonical location: backend/modules/services/project_followup.py
"""
import sys
from modules.services.project_followup import *  # noqa: F401, F403
import modules.services.project_followup as _canonical
sys.modules[__name__] = _canonical
