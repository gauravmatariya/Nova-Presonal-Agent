"""
NOVA Sweet Voice Engine — Module 5
══════════════════════════════════════════════════════════════════
Optimized ElevenLabs implementation for the most human-like,
warm, and empathetic "best friend" voice experience.

Voice Parameter Science:
  stability=0.38      — Lower stability = more expressive emotional variation.
                        Too high sounds robotic. 0.38 gives natural warmth.
  similarity_boost=0.90 — High similarity locks Nova's character voice.
                        Makes her consistent and recognizable.
  style=0.52          — Controls speaking energy/style. 0.52 = warm,
                        conversational, not too flat or too dramatic.
  use_speaker_boost=True — ElevenLabs clarity enhancement. Always on.

The sweet spot above was tuned for Hindi/Hinglish + English emotional speech.

Usage:
    engine = get_voice_engine()
    audio_bytes = engine.speak("Haan yaar, ab main kar rahi hoon!")
    # Returns bytes → stream to frontend or play locally
"""

import os
import io
import re
import time
import logging
import threading
from typing import Optional, Generator, AsyncGenerator
from pathlib import Path

from modules.realtime_sync import nova_broadcast

logger = logging.getLogger("nova.voice_engine")

# ── Config from nova.config.json ──────────────────────────────────
import json
_CONFIG_PATH = Path(__file__).parent.parent.parent / "nova.config.json"

def _load_voice_config() -> dict:
    try:
        with open(_CONFIG_PATH, encoding="utf-8-sig") as f:
            return json.load(f).get("voice", {}).get("tts", {})
    except Exception:
        return {}

_VOICE_CFG = _load_voice_config()

# ── ElevenLabs Voice Settings ─────────────────────────────────────
# These are the carefully tuned parameters for Nova's best-friend personality
ELEVENLABS_VOICE_ID = os.environ.get(
    "ELEVENLABS_VOICE_ID",
    _VOICE_CFG.get("voice_id", "1OdiWcH5rqjTEaU7fGu0")  # Nova's sweet custom voice
)
ELEVENLABS_MODEL_ID = _VOICE_CFG.get("model_id", "eleven_multilingual_v2")

# ── EXACT user-specified parameters ──────────────────────────────
# These are tuned for Nova's warm, empathetic best-friend personality
VOICE_STABILITY      = float(_VOICE_CFG.get("stability",        0.35))  # 0.35 = expressive & human
VOICE_SIMILARITY     = float(_VOICE_CFG.get("similarity_boost", 0.80))  # 0.80 = consistent character
VOICE_STYLE          = float(_VOICE_CFG.get("style",            0.50))  # 0.50 = natural conversational
VOICE_SPEAKER_BOOST  = True                                              # Always on for clarity

# ── Available Nova Voice Options ──────────────────────────────────
VOICE_CATALOG = {
    "nova": {
        "id": "1OdiWcH5rqjTEaU7fGu0",
        "description": "Nova's own sweet voice — warm, empathetic best-friend",
        "stability": 0.35,
        "similarity_boost": 0.80,
        "style": 0.50,
    },
    "sarah": {
        "id": "EXAVITQu4vr4xnSDxMaL",
        "description": "Warm, clear, friendly — backup voice",
        "stability": 0.35,
        "similarity_boost": 0.80,
        "style": 0.50,
    },
    "aria": {
        "id": "9BWtsMINqrJLrRacOk9x",
        "description": "Expressive, energetic, youthful",
        "stability": 0.32,
        "similarity_boost": 0.80,
        "style": 0.58,
    },
    "jessica": {
        "id": "cgSgspJ2msm6clMCkdW9",
        "description": "Expressive, American, warm",
        "stability": 0.38,
        "similarity_boost": 0.80,
        "style": 0.52,
    },
}


# ══════════════════════════════════════════════════════════════════
# TEXT PREPROCESSOR — Makes text more natural for TTS
# ══════════════════════════════════════════════════════════════════

class TTSTextProcessor:
    """Cleans and enhances text for more natural TTS output."""

    # Symbols that break TTS rhythm — replace with natural pauses/words
    _REPLACEMENTS = [
        (r'\[ACTION:[^\]]+\]', ''),          # Remove action tags
        (r'\*\*(.+?)\*\*', r'\1'),           # Remove bold markdown
        (r'\*(.+?)\*', r'\1'),               # Remove italic markdown
        (r'`(.+?)`', r'\1'),                 # Remove code backticks
        (r'#+\s+', ''),                      # Remove markdown headers
        (r'https?://\S+', 'this link'),      # Shorten URLs
        (r'www\.\S+', 'this website'),       # Shorten www URLs
        (r'\.{3,}', '... '),                 # Normalize ellipsis
        (r'\n{2,}', '. '),                   # Multiple newlines → pause
        (r'\n', ' '),                         # Single newline → space
        (r'  +', ' '),                        # Multiple spaces → single
    ]

    # Emotion tags to silence pause insertions
    _EMOJI_MAP = {
        '😊': '',  '😄': '',  '🥺': '',  '😢': '',
        '❤️': '',  '💙': '',  '✨': '',  '🌟': '',
        '🎉': '',  '👋': '',  '💪': '',  '🔥': '',
    }

    def process(self, text: str, max_chars: int = 5000) -> str:
        """Clean text for ElevenLabs TTS."""
        if not text:
            return ""

        # Remove emojis (ElevenLabs handles some but not all)
        for emoji, replacement in self._EMOJI_MAP.items():
            text = text.replace(emoji, replacement)

        # Remove other emojis via unicode ranges
        text = re.sub(
            r'[\U00010000-\U0010ffff]|[\u2600-\u26FF]|[\u2700-\u27BF]',
            '', text
        )

        # Apply replacements
        for pattern, replacement in self._REPLACEMENTS:
            text = re.sub(pattern, replacement, text)

        # Clean up spacing
        text = text.strip()
        text = re.sub(r'  +', ' ', text)

        # Truncate to ElevenLabs limit
        if len(text) > max_chars:
            # Cut at last sentence boundary before limit
            cutoff = text[:max_chars].rfind('.')
            text = text[:cutoff + 1] if cutoff > max_chars * 0.7 else text[:max_chars]

        return text

    def split_for_streaming(self, text: str, chunk_size: int = 200) -> list:
        """
        Split text into natural speaking chunks for streaming TTS.
        Splits on sentence boundaries for smooth playback.
        """
        if not text:
            return []

        # Split on sentence-ending punctuation
        sentences = re.split(r'(?<=[.!?।…])\s+', text)
        chunks = []
        current = ""

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(current) + len(sentence) <= chunk_size:
                current += (" " if current else "") + sentence
            else:
                if current:
                    chunks.append(current.strip())
                current = sentence

        if current:
            chunks.append(current.strip())

        return [c for c in chunks if c]


# ══════════════════════════════════════════════════════════════════
# ELEVENLABS VOICE ENGINE
# ══════════════════════════════════════════════════════════════════

class ElevenLabsVoiceEngine:
    """
    Production-ready ElevenLabs TTS with best-friend voice parameters.

    Features:
    • Streaming audio generation (low latency)
    • Automatic retry with exponential backoff
    • Graceful fallback to edge-tts if quota exceeded
    • Text preprocessing for natural sound
    • Thread-safe playback queue
    """

    def __init__(self):
        self._api_key = os.environ.get("ELEVENLABS_API_KEY", "")
        self._client = None
        self._processor = TTSTextProcessor()
        self._ready = False
        self._fallback_mode = False
        self._init()

    def _init(self):
        """Initialize ElevenLabs client."""
        if not self._api_key:
            logger.warning("[VOICE] ELEVENLABS_API_KEY not set — voice disabled")
            return

        try:
            from elevenlabs import ElevenLabs
            self._client = ElevenLabs(api_key=self._api_key)
            self._ready = True
            logger.info(f"[VOICE] ElevenLabs initialized ✓ (voice: {ELEVENLABS_VOICE_ID})")
        except ImportError:
            logger.warning("[VOICE] elevenlabs package not installed. Run: pip install elevenlabs")
        except Exception as e:
            logger.error(f"[VOICE] ElevenLabs init failed: {e}")

    def _get_voice_settings(self, emotion: str = "neutral"):
        """
        Get voice settings tuned for the given emotional context.
        Nova automatically adjusts based on what she's saying.
        """
        try:
            from elevenlabs import VoiceSettings
        except ImportError:
            return None

        # ── All presets are calibrated around base: stability=0.35, similarity=0.80 ──
        presets = {
            "neutral": VoiceSettings(
                stability=VOICE_STABILITY,        # 0.35
                similarity_boost=VOICE_SIMILARITY, # 0.80
                style=VOICE_STYLE,                 # 0.50
                use_speaker_boost=VOICE_SPEAKER_BOOST,
            ),
            "excited": VoiceSettings(  # "Yaar! Mil gaya!" moments
                stability=0.25,
                similarity_boost=0.80,
                style=0.70,
                use_speaker_boost=True,
            ),
            "caring": VoiceSettings(   # Emotional support moments
                stability=0.40,
                similarity_boost=0.82,
                style=0.35,
                use_speaker_boost=True,
            ),
            "focused": VoiceSettings(  # "Okay, main yeh kar rahi hoon" moments
                stability=0.42,
                similarity_boost=0.80,
                style=0.38,
                use_speaker_boost=True,
            ),
            "playful": VoiceSettings(  # Teasing/joking moments
                stability=0.28,
                similarity_boost=0.80,
                style=0.65,
                use_speaker_boost=True,
            ),
        }
        return presets.get(emotion, presets["neutral"])

    def _detect_emotion(self, text: str) -> str:
        """Detect the emotional tone of the text to apply matching voice settings."""
        text_lower = text.lower()

        excited_markers = ["!", "yaar", "yaar!", "wah", "amazing", "awesome",
                           "kya baat", "mil gaya", "ho gaya", "done", "haan haan",
                           "great", "wonderful", "sach mein", "🎉", "✨"]
        caring_markers = ["sorry", "samajhti hoon", "i understand", "its okay",
                          "괜찮아", "don't worry", "hug", "feel better", "sad",
                          "miss you", "love you", "❤️", "🥺"]
        playful_markers = ["haha", "lol", "pagal", "bakwaas", "seriously",
                           "kidding", "masti", "chal hat", "😂", "😜"]

        if any(m in text_lower for m in caring_markers):
            return "caring"
        if any(m in text_lower for m in excited_markers) and "!" in text:
            return "excited"
        if any(m in text_lower for m in playful_markers):
            return "playful"
        if any(w in text_lower for w in ["okay", "alright", "done", "kar rahi", "ho gaya"]):
            return "focused"
        return "neutral"

    def speak(self, text: str, emotion: str = None) -> Optional[bytes]:
        """
        Convert text to speech. Returns audio bytes (MP3).
        
        Args:
            text: Text to speak (Hindi/Hinglish/English all work)
            emotion: Override emotion preset (neutral/excited/caring/focused/playful)
        
        Returns:
            MP3 audio bytes, or None if TTS failed
        """
        if not text or not text.strip():
            return None

        # Preprocess text
        clean_text = self._processor.process(text)
        if not clean_text:
            return None

        nova_broadcast("VOICE_SPEAK", {"message": f"🎤 Speaking: {clean_text[:60]}..."})

        # Auto-detect emotion if not specified
        detected_emotion = emotion or self._detect_emotion(clean_text)

        # Try ElevenLabs first
        if self._ready and not self._fallback_mode:
            audio = self._speak_elevenlabs(clean_text, detected_emotion)
            if audio:
                return audio

        # Fallback to edge-tts
        return self._speak_edge_tts(clean_text)

    def _speak_elevenlabs(self, text: str, emotion: str = "neutral") -> Optional[bytes]:
        """Internal ElevenLabs API call with retry logic."""
        voice_settings = self._get_voice_settings(emotion)
        max_retries = 2

        for attempt in range(max_retries):
            try:
                from elevenlabs import VoiceSettings

                # Use generate() for full audio (not streaming) — more reliable
                audio_gen = self._client.text_to_speech.convert(
                    text=text,
                    voice_id=ELEVENLABS_VOICE_ID,
                    model_id=ELEVENLABS_MODEL_ID,
                    voice_settings=voice_settings,
                    output_format="mp3_44100_128",  # High quality
                )

                # Collect all chunks into bytes
                audio_bytes = io.BytesIO()
                for chunk in audio_gen:
                    if chunk:
                        audio_bytes.write(chunk)

                result = audio_bytes.getvalue()
                if result:
                    logger.info(f"[VOICE] ElevenLabs ✓ {len(result)} bytes, emotion={emotion}")
                    return result

            except Exception as e:
                error_str = str(e).lower()
                if "quota" in error_str or "rate" in error_str or "429" in error_str:
                    logger.warning(f"[VOICE] ElevenLabs rate limit — switching to edge-tts")
                    self._fallback_mode = True
                    # Reset fallback after 1 minute
                    threading.Timer(60, lambda: setattr(self, '_fallback_mode', False)).start()
                    break
                elif "401" in error_str or "invalid" in error_str:
                    logger.error(f"[VOICE] ElevenLabs API key invalid")
                    break
                else:
                    logger.warning(f"[VOICE] ElevenLabs attempt {attempt+1} failed: {e}")
                    if attempt < max_retries - 1:
                        time.sleep(1.5 ** attempt)

        return None

    def speak_stream(self, text: str, emotion: str = None) -> Generator[bytes, None, None]:
        """
        Streaming TTS — yields audio chunks as they're generated.
        Use for long responses to start playback immediately.
        """
        if not text or not self._ready:
            return

        clean_text = self._processor.process(text)
        detected_emotion = emotion or self._detect_emotion(clean_text)
        voice_settings = self._get_voice_settings(detected_emotion)

        try:
            # Stream directly from ElevenLabs
            audio_stream = self._client.text_to_speech.convert(
                text=clean_text,
                voice_id=ELEVENLABS_VOICE_ID,
                model_id=ELEVENLABS_MODEL_ID,
                voice_settings=voice_settings,
                output_format="mp3_44100_128",
            )
            for chunk in audio_stream:
                if chunk:
                    yield chunk
        except Exception as e:
            logger.warning(f"[VOICE] Stream failed: {e}")
            # Fallback to non-streaming
            audio = self._speak_edge_tts(clean_text)
            if audio:
                yield audio

    def _speak_edge_tts(self, text: str) -> Optional[bytes]:
        """Fallback TTS using edge-tts (Microsoft's free TTS)."""
        try:
            import subprocess
            import tempfile

            # Use edge-tts CLI
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                tmp_path = tmp.name

            result = subprocess.run(
                [
                    "edge-tts",
                    "--voice", "en-IN-NeerjaNeural",  # Indian English female — warm
                    "--rate", "+5%",
                    "--pitch", "+5Hz",
                    "--text", text,
                    "--write-media", tmp_path,
                ],
                capture_output=True, timeout=15
            )

            if result.returncode == 0:
                with open(tmp_path, "rb") as f:
                    audio = f.read()
                os.unlink(tmp_path)
                logger.info(f"[VOICE] edge-tts fallback ✓ {len(audio)} bytes")
                return audio
        except Exception as e:
            logger.warning(f"[VOICE] edge-tts fallback failed: {e}")
        return None

    def get_available_voices(self) -> list:
        """Get list of available ElevenLabs voices."""
        if not self._ready:
            return list(VOICE_CATALOG.values())
        try:
            voices = self._client.voices.get_all()
            return [{"id": v.voice_id, "name": v.name, "category": v.category}
                    for v in voices.voices[:20]]
        except Exception:
            return list(VOICE_CATALOG.values())

    def set_voice(self, voice_name_or_id: str) -> bool:
        """Switch Nova's voice. Accepts catalog name or ElevenLabs voice ID."""
        global ELEVENLABS_VOICE_ID
        if voice_name_or_id.lower() in VOICE_CATALOG:
            ELEVENLABS_VOICE_ID = VOICE_CATALOG[voice_name_or_id.lower()]["id"]
            logger.info(f"[VOICE] Switched to: {voice_name_or_id}")
            return True
        # Treat as raw voice ID
        ELEVENLABS_VOICE_ID = voice_name_or_id
        return True

    @property
    def is_ready(self) -> bool:
        return self._ready

    def get_status(self) -> dict:
        return {
            "ready": self._ready,
            "provider": "elevenlabs" if (self._ready and not self._fallback_mode) else "edge-tts",
            "fallback_mode": self._fallback_mode,
            "voice_id": ELEVENLABS_VOICE_ID,
            "model": ELEVENLABS_MODEL_ID,
            "parameters": {
                "stability": VOICE_STABILITY,
                "similarity_boost": VOICE_SIMILARITY,
                "style": VOICE_STYLE,
                "speaker_boost": VOICE_SPEAKER_BOOST,
            }
        }


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_voice_engine: Optional[ElevenLabsVoiceEngine] = None


def get_voice_engine() -> ElevenLabsVoiceEngine:
    """Get singleton VoiceEngine instance."""
    global _voice_engine
    if _voice_engine is None:
        _voice_engine = ElevenLabsVoiceEngine()
    return _voice_engine
