"""
Backwards-compatibility shim for modules.voice.windows_voice_controls.
Canonical location: backend/modules/voice/windows_voice_controls.py
"""
import sys
from modules.voice.windows_voice_controls import *  # noqa: F401, F403
import modules.voice.windows_voice_controls as _canonical
sys.modules[__name__] = _canonical
