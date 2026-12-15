"""
Backwards-compatibility shim for modules.workspace.file_sync_manager.
Canonical location: backend/modules/workspace/file_sync_manager.py
"""
import sys
from modules.workspace.file_sync_manager import *  # noqa: F401, F403
import modules.workspace.file_sync_manager as _canonical
sys.modules[__name__] = _canonical
