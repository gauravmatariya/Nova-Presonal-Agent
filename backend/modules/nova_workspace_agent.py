"""
Backwards-compatibility shim for modules.workspace.nova_workspace_agent.
Canonical location: backend/modules/workspace/nova_workspace_agent.py
"""
import sys
from modules.workspace.nova_workspace_agent import *  # noqa: F401, F403
import modules.workspace.nova_workspace_agent as _canonical
sys.modules[__name__] = _canonical
