"""
Backwards-compatibility shim for modules.voice.hinglish_speech.
Canonical location: backend/modules/voice/hinglish_speech.py
"""
import sys
from modules.voice.hinglish_speech import *  # noqa: F401, F403
import modules.voice.hinglish_speech as _canonical
sys.modules[__name__] = _canonical
