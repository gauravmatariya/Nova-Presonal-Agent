"""
Backwards-compatibility shim for modules.system.os_db.
Canonical location: backend/modules/system/os_db.py
"""
import sys
from modules.system.os_db import *  # noqa: F401, F403
import modules.system.os_db as _canonical
sys.modules[__name__] = _canonical
