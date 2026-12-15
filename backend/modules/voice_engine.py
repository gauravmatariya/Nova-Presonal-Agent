"""
Backwards-compatibility shim for modules.voice.voice_engine.
Canonical location: backend/modules/voice/voice_engine.py
"""
import sys
from modules.voice.voice_engine import *  # noqa: F401, F403
import modules.voice.voice_engine as _canonical
sys.modules[__name__] = _canonical
