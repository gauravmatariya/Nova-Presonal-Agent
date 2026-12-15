"""
Backwards-compatibility shim for modules.integrations.agentsource_adapter.
Canonical location: backend/modules/integrations/agentsource_adapter.py
"""
import sys
from modules.integrations.agentsource_adapter import *  # noqa: F401, F403
import modules.integrations.agentsource_adapter as _canonical
sys.modules[__name__] = _canonical
