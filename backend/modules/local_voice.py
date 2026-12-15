"""
Backwards-compatibility shim for modules.voice.local_voice.
Canonical location: backend/modules/voice/local_voice.py
"""
import sys
from modules.voice.local_voice import *  # noqa: F401, F403
import modules.voice.local_voice as _canonical
sys.modules[__name__] = _canonical
