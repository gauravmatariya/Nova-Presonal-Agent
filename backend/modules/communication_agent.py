"""
Backwards-compatibility shim for modules.integrations.communication_agent.
Canonical location: backend/modules/integrations/communication_agent.py
"""
import sys
from modules.integrations.communication_agent import *  # noqa: F401, F403
import modules.integrations.communication_agent as _canonical
sys.modules[__name__] = _canonical
