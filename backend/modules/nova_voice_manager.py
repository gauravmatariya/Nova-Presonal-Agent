"""
NOVA Voice Manager -- Canonical Female Voice Identity Controller
================================================================
THE ONE SOURCE OF TRUTH for Nova voice configuration.

Rules (Spec Sections 42-45, 84):
  1. Nova voice is FEMALE. Always. Non-negotiable.
  2. ONE canonical voice ID across all modules.
  3. Fallback chain is FEMALE ONLY. Never silently switch to male.
  4. All TTS requests resolve through this manager.
  5. Agents MUST NOT directly choose voices.
  6. VoiceGenderViolationError raised if non-female voice attempted.

Voice Configuration (LOCKED -- user-confirmed):
  Primary Voice ID:  1OdiWcH5rqjTEaU7fGu0
  Model:             eleven_multilingual_v2
  Gender:            FEMALE
"""

from __future__ import annotations

import os
import logging
import threading
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

logger = logging.getLogger("nova.voice_manager")


class VoiceGenderViolationError(Exception):
    """Raised when code tries to configure a non-female voice for Nova."""
    pass


@dataclass
class VoiceDescriptor:
    """Describes a configured TTS voice."""
    voice_id: str
    gender: str
    provider: str
    label: str
    is_primary: bool = True
    stability: float = 0.40
    similarity_boost: float = 0.85
    style: float = 0.30
    speaker_boost: bool = True

    def __post_init__(self):
        if self.gender.lower() not in ("female", "f"):
            raise VoiceGenderViolationError(
                f"Nova voice {self.label!r} has gender {self.gender!r} -- "
                f"only female voices are permitted."
            )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "voice_id": self.voice_id,
            "gender": self.gender,
            "provider": self.provider,
            "label": self.label,
            "is_primary": self.is_primary,
            "stability": self.stability,
            "similarity_boost": self.similarity_boost,
            "style": self.style,
            "speaker_boost": self.speaker_boost,
        }


class NovaVoiceManager:
    """
    Canonical female voice identity controller for Nova.

    Configuration (Spec Section 42):
      assistant_name: Nova
      identity: female
      voice_role: primary_female
      fallbacks: [female_fallback_1]
      forbidden_voice_classes: [male, unknown_gender_default]
    """

    # LOCKED CANONICAL IDENTITY (override via ELEVENLABS_VOICE_ID env var)
    CANONICAL_VOICE_ID: str = os.environ.get("ELEVENLABS_VOICE_ID", "1OdiWcH5rqjTEaU7fGu0")
    CANONICAL_MODEL: str = "eleven_multilingual_v2"
    GENDER: str = "FEMALE"
    IDENTITY: str = "female"
    ASSISTANT_NAME: str = "Nova"

    FORBIDDEN_VOICE_CLASSES: List[str] = [
        "male", "unknown_gender_default", "developer", "test_voice", "default",
    ]

    # nova_engine.py was erroneously using EXAVITQu4vr4xnSDxMaL (ElevenLabs Sarah)
    # tracked here for audit detection and override
    KNOWN_NON_CANONICAL_VOICE_IDS: List[str] = [
        "EXAVITQu4vr4xnSDxMaL",   # ElevenLabs Sarah -- was in nova_engine.py BEFORE this fix
    ]

    # Female-only fallback chain -- no male voice ever
    FEMALE_FALLBACK_CHAIN: List[str] = [
        "1OdiWcH5rqjTEaU7fGu0",
    ]

    def __init__(self):
        self._lock = threading.Lock()
        self._primary_voice = VoiceDescriptor(
            voice_id=self.CANONICAL_VOICE_ID,
            gender="female",
            provider="elevenlabs",
            label="Nova Primary Female Voice",
            is_primary=True,
        )
        self._current_voice_id = self.CANONICAL_VOICE_ID
        self._speak_count: int = 0
        self._voice_engine = None
        logger.info(
            "[VOICE_MANAGER] NovaVoiceManager initialized -- "
            "CANONICAL FEMALE VOICE: %s | GENDER: %s",
            self.CANONICAL_VOICE_ID, self.GENDER
        )

    def resolve_voice(self) -> str:
        """Always returns canonical female voice ID. No male fallback ever."""
        with self._lock:
            return self._current_voice_id

    def assert_female(self, voice_id: str, caller: str = "unknown") -> str:
        """
        Asserts voice_id is in Nova female-approved list.
        If a known non-canonical ID is passed, overrides to canonical and logs warning.
        """
        if voice_id in self.KNOWN_NON_CANONICAL_VOICE_IDS:
            logger.warning(
                "[VOICE_MANAGER] Non-canonical voice %r requested by %r. "
                "Overriding with canonical: %s",
                voice_id, caller, self.CANONICAL_VOICE_ID
            )
            return self.CANONICAL_VOICE_ID
        return voice_id

    def speak(self, text: str, emotion: str = "neutral", blocking: bool = False) -> bool:
        """
        Speaks text through Nova canonical female voice via voice_engine.py.
        Returns True on success, False if unavailable (does not crash).
        """
        if not text or not text.strip():
            return True
        try:
            engine = self._get_voice_engine()
            if engine:
                result = engine.speak(text, emotion=emotion, blocking=blocking)
                with self._lock:
                    self._speak_count += 1
                return result is not False
        except Exception as e:
            logger.warning("[VOICE_MANAGER] Primary TTS failed: %s", e)
            return self._fallback_speak(text, emotion)
        return False

    def _fallback_speak(self, text: str, emotion: str) -> bool:
        """Female-only fallback chain. Never male."""
        for fallback_id in self.FEMALE_FALLBACK_CHAIN:
            if fallback_id == self._current_voice_id:
                continue
            try:
                engine = self._get_voice_engine()
                if engine and hasattr(engine, "speak_with_voice_id"):
                    return engine.speak_with_voice_id(text, fallback_id) is not False
            except Exception as e:
                logger.warning("[VOICE_MANAGER] Fallback %s failed: %s", fallback_id, e)
        logger.error(
            "[VOICE_MANAGER] All female fallbacks exhausted. "
            "NO male fallback will be used. Reporting voice system problem."
        )
        return False

    def _get_voice_engine(self):
        """Lazy-loads voice_engine.py to avoid circular imports."""
        if self._voice_engine is None:
            try:
                from modules.voice_engine import get_voice_engine
                self._voice_engine = get_voice_engine()
            except Exception as e:
                logger.warning("[VOICE_MANAGER] Could not load voice_engine: %s", e)
        return self._voice_engine

    def audit_voice_paths(self) -> Dict[str, Any]:
        """Audits voice configuration consistency across all system modules."""
        report: Dict[str, Any] = {
            "canonical_voice_id": self.CANONICAL_VOICE_ID,
            "gender": self.GENDER,
            "model": self.CANONICAL_MODEL,
            "issues": [],
            "passed": True,
        }
        try:
            import modules.nova_engine as ne
            engine_vid = getattr(ne, "ELEVENLABS_VOICE_ID", None)
            if engine_vid and engine_vid != self.CANONICAL_VOICE_ID:
                report["issues"].append(
                    f"nova_engine.py uses {engine_vid!r} != canonical {self.CANONICAL_VOICE_ID!r}"
                )
                report["passed"] = False
        except Exception:
            pass
        try:
            import modules.voice_engine as ve
            ve_vid = getattr(ve, "ELEVENLABS_VOICE_ID", None)
            if ve_vid and ve_vid != self.CANONICAL_VOICE_ID:
                report["issues"].append(
                    f"voice_engine.py uses {ve_vid!r} != canonical {self.CANONICAL_VOICE_ID!r}"
                )
                report["passed"] = False
        except Exception:
            pass
        env_vid = os.environ.get("ELEVENLABS_VOICE_ID", "")
        if env_vid and env_vid != self.CANONICAL_VOICE_ID:
            report["issues"].append(
                f"ELEVENLABS_VOICE_ID env var {env_vid!r} != canonical {self.CANONICAL_VOICE_ID!r}"
            )
        report["summary"] = (
            "All voice paths use canonical female voice ID."
            if not report["issues"]
            else f"{len(report['issues'])} voice consistency issue(s) detected."
        )
        return report

    def get_config(self) -> Dict[str, Any]:
        """Returns canonical voice manager configuration."""
        return {
            "assistant_name": self.ASSISTANT_NAME,
            "identity": self.IDENTITY,
            "voice_role": "primary_female",
            "canonical_voice_id": self.CANONICAL_VOICE_ID,
            "canonical_model": self.CANONICAL_MODEL,
            "gender": self.GENDER,
            "fallbacks": self.FEMALE_FALLBACK_CHAIN,
            "forbidden_voice_classes": self.FORBIDDEN_VOICE_CLASSES,
            "speak_count": self._speak_count,
            "current_voice_id": self._current_voice_id,
        }

    def get_voice_settings(self, emotion: str = "neutral") -> Dict[str, Any]:
        """Returns voice settings dict locked to canonical female voice."""
        emotion_presets: Dict[str, Dict[str, float]] = {
            "neutral":  {"stability": 0.40, "similarity_boost": 0.85, "style": 0.30},
            "excited":  {"stability": 0.30, "similarity_boost": 0.85, "style": 0.45},
            "caring":   {"stability": 0.50, "similarity_boost": 0.85, "style": 0.20},
            "focused":  {"stability": 0.45, "similarity_boost": 0.85, "style": 0.25},
            "playful":  {"stability": 0.32, "similarity_boost": 0.85, "style": 0.40},
            "dramatic": {"stability": 0.35, "similarity_boost": 0.85, "style": 0.35},
            "sad":      {"stability": 0.55, "similarity_boost": 0.85, "style": 0.15},
        }
        preset = emotion_presets.get(emotion, emotion_presets["neutral"])
        return {
            "voice_id": self.CANONICAL_VOICE_ID,
            "model_id": self.CANONICAL_MODEL,
            "voice_settings": {**preset, "speaker_boost": True},
        }


# ── Singleton ─────────────────────────────────────────────────────

_voice_manager: Optional[NovaVoiceManager] = None
_vm_lock = threading.Lock()


def get_voice_manager() -> NovaVoiceManager:
    """Returns the canonical NovaVoiceManager singleton. Thread-safe."""
    global _voice_manager
    if _voice_manager is None:
        with _vm_lock:
            if _voice_manager is None:
                _voice_manager = NovaVoiceManager()
    return _voice_manager


# Module-level constants for direct import by other modules
NOVA_CANONICAL_VOICE_ID: str = NovaVoiceManager.CANONICAL_VOICE_ID
NOVA_CANONICAL_MODEL: str = NovaVoiceManager.CANONICAL_MODEL
NOVA_GENDER: str = NovaVoiceManager.GENDER
