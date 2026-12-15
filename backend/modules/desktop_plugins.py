"""
Backwards-compatibility shim for modules.integrations.desktop_plugins.
Canonical location: backend/modules/integrations/desktop_plugins.py
"""
import sys
from modules.integrations.desktop_plugins import *  # noqa: F401, F403
import modules.integrations.desktop_plugins as _canonical
sys.modules[__name__] = _canonical
