"""
Backwards-compatibility shim for modules.browser.browser_agent.
Canonical location: backend/modules/browser/browser_agent.py
"""
import sys
from modules.browser.browser_agent import *  # noqa: F401, F403
import modules.browser.browser_agent as _canonical
sys.modules[__name__] = _canonical
