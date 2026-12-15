"""
Backwards-compatibility shim for modules.integrations.whatsapp_agent.
Canonical location: backend/modules/integrations/whatsapp_agent.py
"""
import sys
from modules.integrations.whatsapp_agent import *  # noqa: F401, F403
import modules.integrations.whatsapp_agent as _canonical
sys.modules[__name__] = _canonical
