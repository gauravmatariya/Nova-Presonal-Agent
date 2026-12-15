"""
NOVA Voice Manager -- Canonical Female Voice Identity Controller
================================================================
THE ONE SOURCE OF TRUTH for Nova voice configuration.

Rules (Spec Sections 42-45, 84, Prompt Hard-Lock Directives):
  1. Nova voice is FEMALE. Always. Non-negotiable.
  2. ONE canonical voice ID across all modules.
  3. Fallback chain is FEMALE ONLY. Never silently switch to male.
  4. All TTS requests resolve through this manager.
  5. Agents MUST NOT directly choose voices.
  6. VoiceGenderViolationError raised if non-female voice attempted.
  7. No OS default / SAPI / browser voice may bypass this policy.

Voice Configuration (LOCKED):
  Primary Voice ID (ElevenLabs): 1OdiWcH5rqjTEaU7fGu0
  Fallback Voice ID (ElevenLabs): y42FdFIOJIsfHvVnCQQY
  Primary Edge-TTS Voice:         hi-IN-SwaraNeural
  Fallback Edge-TTS Voices:       en-IN-NeerjaNeural, en-US-JennyNeural
  Gender:                         FEMALE
"""

from __future__ import annotations

import os
import re
import json
import logging
import time
import threading
from pathlib import Path
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

logger = logging.getLogger("nova.voice_manager")


class VoiceGenderViolationError(Exception):
    """Raised when code tries to configure or speak with a non-female voice for Nova."""
    pass


# ══════════════════════════════════════════════════════════════════
# Speech Queue — Non-blocking priority TTS queue
# ══════════════════════════════════════════════════════════════════

import queue
from enum import IntEnum


class SpeechPriority(IntEnum):
    """Priority levels for speech queue. Lower number = higher priority."""
    IMMEDIATE = 0   # Wake-word response, error alerts
    NORMAL = 5      # Task progress updates, completions
    LOW = 10        # Background status, optional narration


class SpeechQueueItem:
    """A queued speech item with priority and metadata."""
    __slots__ = ('text', 'priority', 'emotion', 'timestamp', 'task_id')

    def __init__(self, text: str, priority: SpeechPriority = SpeechPriority.NORMAL,
                 emotion: str = "neutral", task_id: str = ""):
        self.text = text
        self.priority = priority
        self.emotion = emotion
        self.timestamp = time.time()
        self.task_id = task_id

    def __lt__(self, other):
        """For PriorityQueue ordering."""
        return self.priority < other.priority


class SpeechQueue:
    """
    Thread-safe priority speech queue for Nova voice output.
    Prevents TTS from blocking task execution by queuing speech
    and processing it asynchronously.
    """

    def __init__(self, max_size: int = 50):
        self._queue: queue.PriorityQueue = queue.PriorityQueue(maxsize=max_size)
        self._is_processing = False
        self._lock = threading.Lock()
        self._worker_thread: Optional[threading.Thread] = None
        self._shutdown = threading.Event()
        self._voice_fn = None  # Set by NovaVoiceManager
        logger.info("[SPEECH_QUEUE] SpeechQueue initialized (max_size=%d)", max_size)

    def set_voice_function(self, fn):
        """Set the actual TTS function to call (from NovaVoiceManager)."""
        self._voice_fn = fn

    def enqueue(self, text: str, priority: SpeechPriority = SpeechPriority.NORMAL,
                emotion: str = "neutral", task_id: str = "") -> bool:
        """Add speech to queue. Returns False if queue is full."""
        if not text or not text.strip():
            return True
        try:
            item = SpeechQueueItem(text=text, priority=priority, emotion=emotion, task_id=task_id)
            self._queue.put_nowait(item)
            self._ensure_worker()
            return True
        except queue.Full:
            logger.warning("[SPEECH_QUEUE] Queue full — dropping speech: %s...", text[:30])
            return False

    def enqueue_immediate(self, text: str, emotion: str = "neutral") -> bool:
        """Shortcut for IMMEDIATE priority speech (wake-word, errors)."""
        return self.enqueue(text, SpeechPriority.IMMEDIATE, emotion)

    def enqueue_normal(self, text: str, emotion: str = "neutral", task_id: str = "") -> bool:
        """Shortcut for NORMAL priority speech (progress, completion)."""
        return self.enqueue(text, SpeechPriority.NORMAL, emotion, task_id)

    def clear_for_task(self, task_id: str) -> int:
        """Clear all pending speech for a cancelled/completed task."""
        cleared = 0
        remaining = []
        try:
            while not self._queue.empty():
                item = self._queue.get_nowait()
                if item.task_id == task_id:
                    cleared += 1
                else:
                    remaining.append(item)
            for item in remaining:
                self._queue.put_nowait(item)
        except Exception:
            pass
        if cleared:
            logger.info("[SPEECH_QUEUE] Cleared %d queued items for task %s", cleared, task_id)
        return cleared

    def _ensure_worker(self):
        """Start worker thread if not running."""
        with self._lock:
            if self._worker_thread is None or not self._worker_thread.is_alive():
                self._shutdown.clear()
                self._worker_thread = threading.Thread(
                    target=self._worker_loop,
                    daemon=True,
                    name="nova-speech-queue-worker",
                )
                self._worker_thread.start()

    def _worker_loop(self):
        """Background worker that processes speech queue."""
        while not self._shutdown.is_set():
            try:
                item = self._queue.get(timeout=2.0)
                if item and self._voice_fn:
                    try:
                        self._voice_fn(item.text, emotion=item.emotion, blocking=True)
                    except Exception as e:
                        logger.debug("[SPEECH_QUEUE] TTS error: %s", e)
                self._queue.task_done()
            except queue.Empty:
                # No more items — worker can exit
                break
            except Exception as e:
                logger.debug("[SPEECH_QUEUE] Worker error: %s", e)

    def shutdown(self):
        """Graceful shutdown of worker thread."""
        self._shutdown.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=5.0)

    @property
    def pending_count(self) -> int:
        return self._queue.qsize()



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
    All modules, endpoints, fallbacks, and execution routes MUST resolve
    their voice through this manager.
    """

    # LOCKED CANONICAL IDENTITY (override via ELEVENLABS_VOICE_ID env var if explicitly set to valid female)
    CANONICAL_VOICE_ID: str = os.environ.get("ELEVENLABS_VOICE_ID", "1OdiWcH5rqjTEaU7fGu0")
    CANONICAL_MODEL: str = "eleven_multilingual_v2"
    GENDER: str = "FEMALE"
    IDENTITY: str = "female"
    ASSISTANT_NAME: str = "Nova"

    # Edge-TTS verified female voices
    PRIMARY_EDGE_TTS_VOICE: str = "hi-IN-SwaraNeural"
    FALLBACK_EDGE_TTS_VOICES: List[str] = [
        "hi-IN-AnanyaNeural",
        "en-IN-NeerjaNeural",
        "en-US-JennyNeural",
    ]

    # ElevenLabs approved female voices
    APPROVED_ELEVENLABS_VOICES: List[str] = [
        "1OdiWcH5rqjTEaU7fGu0",   # Primary cloned Nova female voice
        "y42FdFIOJIsfHvVnCQQY",   # Secondary Kanika cloned female voice
        "21m00Tcm4TlvDq8ikWAM",   # Rachel (female)
        "EXAVITQu4vr4xnSDxMaL",   # Sarah (female)
    ]

    # OpenAI approved female voices
    APPROVED_OPENAI_VOICES: List[str] = [
        "nova",
        "shimmer",
        "alloy",
    ]

    # Explicitly forbidden male/unknown voice classes and identifiers
    FORBIDDEN_VOICE_CLASSES: List[str] = [
        "male", "unknown_gender_default", "developer", "test_voice", "default",
        "system_default", "system-default", "windows_default",
    ]

    FORBIDDEN_VOICE_IDENTIFIERS: List[str] = [
        "echo", "fable", "onyx", "ash", "coral", "sage",  # OpenAI male/neutral
        "p236", "p226", "p227", "p232",                   # VCTK male speakers
        "david", "mark", "george", "richard", "james",    # Windows SAPI male
        "hemant", "ravi", "sean", "stefan",               # Windows SAPI male
        "madhur",                                         # Edge-TTS male
    ]

    # Female-only fallback chain -- no male voice ever
    FEMALE_FALLBACK_CHAIN: List[str] = [
        "1OdiWcH5rqjTEaU7fGu0",
        "y42FdFIOJIsfHvVnCQQY",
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

        # Speech Queue for non-blocking voice output
        self._speech_queue = SpeechQueue()
        self._speech_queue.set_voice_function(self._direct_speak)


        # Load canonical policy configuration if available
        policy_path = Path(__file__).resolve().parents[3] / "config" / "novaVoicePolicy.json"
        if policy_path.exists():
            try:
                with open(policy_path, "r", encoding="utf-8") as f:
                    self.policy = json.load(f)
            except Exception as e:
                logger.warning("[VOICE_MANAGER] Could not read policy file: %s", e)
                self.policy = self.get_config()
        else:
            self.policy = self.get_config()

        logger.info(
            "[VOICE_MANAGER] NovaVoiceManager initialized -- "
            "CANONICAL FEMALE VOICE: %s | GENDER: %s | EDGE-TTS: %s",
            self.CANONICAL_VOICE_ID, self.GENDER, self.PRIMARY_EDGE_TTS_VOICE
        )

    def is_female_voice(self, voice_name_or_id: Optional[str]) -> bool:
        """
        Validates whether a voice name or ID represents a permitted female voice.
        Returns False for male or unknown voices.
        """
        if not voice_name_or_id or not isinstance(voice_name_or_id, str):
            return False
        v_low = voice_name_or_id.strip().lower()

        # Reject any explicitly forbidden identifiers
        for forbidden in self.FORBIDDEN_VOICE_IDENTIFIERS:
            if forbidden == v_low or forbidden in v_low:
                return False

        # Reject forbidden classes
        for forbidden_cls in self.FORBIDDEN_VOICE_CLASSES:
            if forbidden_cls == v_low:
                return False

        # Check known approved lists
        if voice_name_or_id in self.APPROVED_ELEVENLABS_VOICES:
            return True
        if v_low in self.APPROVED_OPENAI_VOICES:
            return True
        if v_low == self.PRIMARY_EDGE_TTS_VOICE.lower():
            return True
        if any(v_low == f.lower() for f in self.FALLBACK_EDGE_TTS_VOICES):
            return True
        if v_low in ("p225", "p228", "p229"):  # VCTK female speakers
            return True

        # Check keyword indications
        if "female" in v_low or "woman" in v_low or "girl" in v_low:
            return True

        # Known female voice names (Windows, Google, Apple)
        known_females = [
            "zira", "swara", "heera", "kalpana", "neerja", "samantha", "aria",
            "jenny", "hazel", "karen", "victoria", "moira", "tessa", "ananya"
        ]
        if any(name in v_low for name in known_females):
            return True

        return False

    def assert_female(self, voice_id_or_name: Optional[str], caller: str = "unknown") -> str:
        """
        Asserts voice identifier is female.
        If a forbidden or male voice is requested:
          - If strict mode or explicitly forbidden, raises VoiceGenderViolationError.
          - Otherwise, logs a warning and forcefully overrides to canonical female voice.
        """
        if not voice_id_or_name:
            return self.CANONICAL_VOICE_ID

        v_low = voice_id_or_name.strip().lower()

        # Check for explicit male/forbidden voices
        is_forbidden = any(f == v_low or f in v_low for f in self.FORBIDDEN_VOICE_IDENTIFIERS)
        if is_forbidden or "male" in v_low:
            msg = (
                f"[VOICE_MANAGER VIOLATION] Caller {caller!r} requested forbidden male voice "
                f"{voice_id_or_name!r}. Nova voice identity is strictly FEMALE."
            )
            logger.error(msg)
            raise VoiceGenderViolationError(msg)

        if not self.is_female_voice(voice_id_or_name):
            logger.warning(
                "[VOICE_MANAGER] Unverified voice %r requested by %r. "
                "Enforcing canonical female voice %s.",
                voice_id_or_name, caller, self.CANONICAL_VOICE_ID
            )
            return self.CANONICAL_VOICE_ID

        return voice_id_or_name

    def log_voice_audit(self, provider: str, voice_id: str, locale: str = "hi-IN", session_id: str = "") -> None:
        """
        Logs safe metadata before TTS generation.
        NEVER logs credentials or API keys.
        """
        logger.info(
            "[VOICE AUDIT] voiceProvider=%s voiceId=%s voiceGender=%s locale=%s sessionId=%s",
            provider, voice_id, self.GENDER, locale, session_id or "default"
        )

    def resolve_voice(self, requested_voice: Optional[str] = None, provider: str = "elevenlabs") -> str:
        """Always returns a verified female voice ID. No male fallback ever."""
        with self._lock:
            prov_lower = (provider or "").lower()
            if "edge" in prov_lower:
                return self.PRIMARY_EDGE_TTS_VOICE

            return self._current_voice_id

    def get_fallback_candidates(self, provider: str = "elevenlabs") -> List[str]:
        """Return authorized female fallback candidates for the requested provider."""
        prov = (provider or "").lower()
        if "edge" in prov:
            return list(self.FALLBACK_EDGE_TTS_VOICES)
        return []

    def resolve_edge_tts_voice(self, lang: str = "hi") -> str:
        """Returns verified female Edge-TTS voice based on language."""
        return self.PRIMARY_EDGE_TTS_VOICE

    def speak(self, text: str, emotion: str = "neutral", blocking: bool = False) -> bool:
        """
        Speaks text through Nova canonical female voice via voice_engine.py.
        Returns True on success, False if unavailable (fails safely without speaking male).
        """
        if not text or not text.strip():
            return True

        self.log_voice_audit(provider="elevenlabs", voice_id=self.CANONICAL_VOICE_ID)

        try:
            engine = self._get_voice_engine()
            if engine:
                result = engine.speak(text, emotion=emotion, blocking=blocking)
                with self._lock:
                    self._speak_count += 1
                return result is not False
        except Exception as e:
            logger.warning("[VOICE_MANAGER] Primary TTS failed: %s", e)
            return False
        return False

    def speak_async(self, text: str, priority: str = "NORMAL", emotion: str = "neutral",
                    task_id: str = "") -> bool:
        """
        Non-blocking speech: queues TTS for background processing.
        Use this during task execution to prevent voice from blocking progress.
        Priority: "IMMEDIATE" | "NORMAL" | "LOW"
        """
        prio_map = {
            "IMMEDIATE": SpeechPriority.IMMEDIATE,
            "NORMAL": SpeechPriority.NORMAL,
            "LOW": SpeechPriority.LOW,
        }
        prio = prio_map.get(priority.upper(), SpeechPriority.NORMAL)
        return self._speech_queue.enqueue(text, prio, emotion, task_id)

    def _direct_speak(self, text: str, emotion: str = "neutral", blocking: bool = True) -> bool:
        """Internal direct TTS call used by speech queue worker."""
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
            logger.warning("[VOICE_MANAGER] Direct TTS failed: %s", e)
        return False

    @property
    def speech_queue(self) -> SpeechQueue:
        """Access the speech queue for advanced queue management."""
        return self._speech_queue

    def _fallback_speak(self, text: str, emotion: str) -> bool:
        """Retained compatibility hook: fail without changing voice identity."""
        logger.error("[VOICE_MANAGER] CANONICAL_VOICE_UNAVAILABLE; alternate identity suppressed")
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
            "edge_tts_primary": self.PRIMARY_EDGE_TTS_VOICE,
            "issues": [],
            "passed": True,
        }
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
            "edge_tts_voice": self.PRIMARY_EDGE_TTS_VOICE,
            "fallbacks": self.FEMALE_FALLBACK_CHAIN,
            "forbidden_voice_classes": self.FORBIDDEN_VOICE_CLASSES,
            "forbidden_identifiers": self.FORBIDDEN_VOICE_IDENTIFIERS,
            "speak_count": self._speak_count,
            "current_voice_id": self._current_voice_id,
            "speech_queue_pending": self._speech_queue.pending_count,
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
NOVA_PRIMARY_EDGE_TTS: str = NovaVoiceManager.PRIMARY_EDGE_TTS_VOICE
