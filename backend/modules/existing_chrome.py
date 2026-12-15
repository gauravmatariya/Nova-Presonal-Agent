"""
Backwards-compatibility shim for modules.browser.existing_chrome.
Canonical location: backend/modules/browser/existing_chrome.py
"""
import sys
from modules.browser.existing_chrome import *  # noqa: F401, F403
import modules.browser.existing_chrome as _canonical
sys.modules[__name__] = _canonical
