"""
Backwards-compatibility shim for modules.browser.nova_web_agent.
Canonical location: backend/modules/browser/nova_web_agent.py
"""
import sys
from modules.browser.nova_web_agent import *  # noqa: F401, F403
import modules.browser.nova_web_agent as _canonical
sys.modules[__name__] = _canonical
