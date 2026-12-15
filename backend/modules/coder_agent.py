"""
Backwards-compatibility shim for modules.agents.coder_agent.
Canonical location: backend/modules/agents/coder_agent.py
"""
import sys
from modules.agents.coder_agent import *  # noqa: F401, F403
import modules.agents.coder_agent as _canonical
sys.modules[__name__] = _canonical
