"""
NOVA Voice Engine — Module 5 (Pygame Edition)
══════════════════════════════════════════════════════════════════
Zero-latency ElevenLabs voice engine using client.generate() +
pygame for direct in-memory MP3 playback. No mpv, no ffmpeg,
no external players needed.

Voice Configuration (LOCKED — user-specified):
  API Key: supplied by the current user at runtime
  Voice ID:         1OdiWcH5rqjTEaU7fGu0
  Model:            eleven_multilingual_v2
  Stability:        0.40  — soft, soothing, slightly expressive
  Similarity Boost: 0.85  — locks exact voice DNA / texture
  Style:            0.30  — warm, conversational pacing
  Speaker Boost:    True  — ElevenLabs clarity enhancement

Playback Architecture:
  client.generate() → bytes in memory → pygame.mixer.music → speaker
  No temp files. No subprocess. No external players.

Usage:
    engine = get_voice_engine()
    engine.speak("Haan yaar, ab main kar rahi hoon!")

    # Or call standalone test:
    python voice_engine.py
"""

import os
import io
import re
import time
import logging
import threading
import tempfile
import subprocess
from typing import Optional, Iterator, List, Dict, Any
from pathlib import Path

from modules.contracts import VoiceSessionState, AudioSegmentTag

logger = logging.getLogger("nova.voice_engine")

# ══════════════════════════════════════════════════════════════════
# Credentials belong to the current user only.
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
ELEVENLABS_VOICE_ID  = os.environ.get(
    "ELEVENLABS_VOICE_ID",
    "1OdiWcH5rqjTEaU7fGu0"
)
ELEVENLABS_MODEL_ID  = "eleven_multilingual_v2"

# ── LOCKED VOICE SETTINGS — user-specified exact preview match ───
VOICE_STABILITY      = 0.40   # Soft, soothing, slightly expressive
VOICE_SIMILARITY     = 0.85   # Locks exact voice DNA / texture
VOICE_STYLE          = 0.30   # Warm, conversational pacing
VOICE_SPEAKER_BOOST  = True   # ElevenLabs clarity enhancement — always on

# ── Emotion Presets (all anchored around the locked base) ─────────
EMOTION_PRESETS = {
    "neutral": {
        "stability": VOICE_STABILITY,         # 0.40
        "similarity_boost": VOICE_SIMILARITY,  # 0.85
        "style": VOICE_STYLE,                  # 0.30
    },
    "excited": {        # "Yaar! Mil gaya!" energy
        "stability": 0.30,
        "similarity_boost": 0.85,
        "style": 0.45,
    },
    "caring": {         # Emotional support, soft moments
        "stability": 0.50,
        "similarity_boost": 0.85,
        "style": 0.20,
    },
    "focused": {        # Task narration — "Main yeh kar rahi hoon"
        "stability": 0.45,
        "similarity_boost": 0.85,
        "style": 0.25,
    },
    "playful": {        # Teasing, jokes, light banter
        "stability": 0.32,
        "similarity_boost": 0.85,
        "style": 0.40,
    },
    "dramatic": {       # Reel narration, storytelling
        "stability": 0.35,
        "similarity_boost": 0.85,
        "style": 0.35,
    },
}


# ══════════════════════════════════════════════════════════════════
# TEXT PREPROCESSOR — cleans text before TTS
# ══════════════════════════════════════════════════════════════════

class TextPreprocessor:
    """Cleans text for natural ElevenLabs speech."""

    # Emoji → short spoken label
    EMOJI_MAP = {
        "😊": " ", "😂": " ", "❤️": " ", "🔥": " ",
        "✅": " ", "⚡": " ", "🚀": " ", "🎉": " ",
        "😢": " ", "💡": " ", "🤔": " ", "👍": " ",
    }
    # Abbreviations → spoken form
    ABBREV_MAP = {
        r"\bVS Code\b": "Visual Studio Code",
        r"\bAPI\b": "A P I",
        r"\bURL\b": "U R L",
        r"\bDB\b": "database",
        r"\bOk\b": "Okay",
        r"\bOK\b": "Okay",
    }

    def process(self, text: str) -> str:
        if not text:
            return ""

        # Replace emojis
        for emoji, label in self.EMOJI_MAP.items():
            text = text.replace(emoji, label)

        # Remove remaining emojis
        text = re.sub(r'[^\x00-\x7F\u0900-\u097F\u0020-\uFFEF]+', ' ', text)

        # Replace abbreviations
        for pattern, replacement in self.ABBREV_MAP.items():
            text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)

        # Remove markdown
        text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
        text = re.sub(r'\*(.*?)\*', r'\1', text)
        text = re.sub(r'`(.*?)`', r'\1', text)
        text = re.sub(r'#+\s', '', text)
        text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)

        # Collapse whitespace
        text = re.sub(r'\s+', ' ', text).strip()

        # Limit length (ElevenLabs max ~5000 chars per request)
        if len(text) > 4500:
            text = text[:4500] + "..."

        return text


# ══════════════════════════════════════════════════════════════════
# PYGAME INIT — single global mixer initialisation
# ══════════════════════════════════════════════════════════════════

_pygame_ready = False

def _ensure_pygame() -> bool:
    """Initialize pygame.mixer once. Returns True on success."""
    global _pygame_ready
    if _pygame_ready:
        return True
    try:
        import pygame
        pygame.mixer.pre_init(frequency=44100, size=-16, channels=2, buffer=512)
        pygame.mixer.init()
        _pygame_ready = True
        logger.info("[VOICE] pygame.mixer initialized ✅")
        return True
    except Exception as e:
        logger.warning(f"[VOICE] pygame.mixer init failed: {e}")
        return False


# ══════════════════════════════════════════════════════════════════
# AUDIO PLAYER — plays bytes without blocking UI
# ══════════════════════════════════════════════════════════════════

class AudioPlayer:
    """
    Plays audio bytes non-blocking via pygame.mixer.
    Primary: pygame (in-memory BytesIO, no temp files)
    Fallback: pyaudio → ffplay → temp file via PowerShell
    """

    @staticmethod
    def play_bytes_nonblocking(audio_bytes: bytes) -> None:
        """Play audio bytes in a background thread."""
        thread = threading.Thread(
            target=AudioPlayer._play_bytes,
            args=(audio_bytes,),
            daemon=True,
            name="nova_audio_playback"
        )
        thread.start()

    @staticmethod
    def _play_bytes(audio_bytes: bytes) -> None:
        """Internal: play MP3 bytes via pygame (primary) with fallbacks."""
        # ── Strategy 1: pygame — in-memory BytesIO, no temp files ──
        if _ensure_pygame():
            try:
                import pygame
                buf = io.BytesIO(audio_bytes)
                pygame.mixer.music.stop()
                pygame.mixer.music.load(buf)
                pygame.mixer.music.play()
                # Wait for playback to finish (non-blocking thread, so blocking here is fine)
                clock = pygame.time.Clock()
                while pygame.mixer.music.get_busy():
                    clock.tick(10)
                logger.debug("[VOICE] pygame playback complete")
                return
            except Exception as e:
                logger.warning(f"[VOICE] pygame playback failed: {e}")

        # ── Strategy 2: pyaudio + pydub ────────────────────────────
        try:
            import pyaudio
            from pydub import AudioSegment
            seg = AudioSegment.from_mp3(io.BytesIO(audio_bytes))
            pa = pyaudio.PyAudio()
            stream = pa.open(
                format=pa.get_format_from_width(seg.sample_width),
                channels=seg.channels,
                rate=seg.frame_rate,
                output=True
            )
            stream.write(seg.raw_data)
            stream.stop_stream()
            stream.close()
            pa.terminate()
            logger.debug("[VOICE] pyaudio playback complete")
            return
        except Exception:
            pass

        # ── Strategy 3: ffplay (if ffmpeg installed) ───────────────
        try:
            proc = subprocess.Popen(
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-i", "pipe:0"],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            proc.communicate(input=audio_bytes, timeout=60)
            return
        except Exception:
            pass

        logger.error("[VOICE] All playback strategies failed — no audio output")


# ══════════════════════════════════════════════════════════════════
# TRANSCRIPT NORMALIZER & HALLUCINATION SCRUBBER (Phase 2 Step 7)
# ══════════════════════════════════════════════════════════════════

class TranscriptNormalizer:
    """
    Authoritative Transcript Normalizer & Hallucination Scrubber (Phase 2 Step 7).
    Guarantees strict parity between frontend and backend Whisper STT normalization.
    """
    HALLUCINATIONS = {
        "thank you", "thank you.", "thank you very much", "thank you so much",
        "you", "subtitles by", "subtitles by the amara.org community", "bye",
        "watching", "[blank_audio]", "blank_audio", "silence", "inaudible",
        "hindi and english conversational commands", "nova personal ai assistant",
        "yes", "yes.", "yeah", "yeah.", "ok", "ok.", "okay", "okay.",
        "[music]", "music", "(music)", "[applause]", "applause", "[laughter]",
        "whispering"
    }

    ACOUSTIC_CORRECTIONS = [
        (re.compile(r'\b(one|on|open)\s+(youtuber|youtube)\b', re.I), 'open YouTube'),
        (re.compile(r'\b(one|on)\s+(chrome|google|vs\s*code|visual\s*studio\s*code|powershell|cmd|calculator|folder)\b', re.I), r'open \2'),
        (re.compile(r'\b(youtuber|you\s*tube|u\s*tube)\b', re.I), 'YouTube'),
        (re.compile(r'\b(visual\s*studio\s*code|versus\s*code|v\s*s\s*code)\b', re.I), 'VS Code'),
        (re.compile(r'\b(no\s+va|nauva|नोवा|नौवा)\b', re.I), 'Nova'),
        (re.compile(r'\b(node\s*js|nodejs)\b', re.I), 'Node.js'),
        (re.compile(r'\b(git\s*hub|github)\b', re.I), 'GitHub'),
        (re.compile(r'\b(power\s*shell|powershell)\b', re.I), 'PowerShell'),
        (re.compile(r'\b(open\s*ai|openai)\b', re.I), 'OpenAI'),
        (re.compile(r'\b(calcy|calculater)\b', re.I), 'calculator'),
        (re.compile(r'\b(google|goggle|googal)\b', re.I), 'Google'),
    ]

    SPOKEN_FILENAMES = [
        (re.compile(r'\bagent\s*(dot|\.)\s*p\s*y\b', re.I), 'agent.py'),
        (re.compile(r'\bagent\s*(dot|\.)\s*py\b', re.I), 'agent.py'),
        (re.compile(r'\bagent\s+py\b', re.I), 'agent.py'),
        (re.compile(r'\bpackage\s*(dot|\.)\s*j\s*s\s*o\s*n\b', re.I), 'package.json'),
        (re.compile(r'\bpackage\s*(dot|\.)\s*json\b', re.I), 'package.json'),
        (re.compile(r'\bpackage\s+json\b', re.I), 'package.json'),
        (re.compile(r'\bserver\s*(dot|\.)\s*j\s*s\b', re.I), 'server.js'),
        (re.compile(r'\bserver\s*(dot|\.)\s*js\b', re.I), 'server.js'),
        (re.compile(r'\bserver\s+js\b', re.I), 'server.js'),
        (re.compile(r'\bmain\s*(dot|\.)\s*py\b', re.I), 'main.py'),
        (re.compile(r'\btest\s*(dot|\.)\s*py\b', re.I), 'test.py'),
    ]

    TECHNICAL_KEYWORDS = [
        (re.compile(r'\bvs\s*code\b', re.I), 'VS Code'),
        (re.compile(r'\bjavascript\b', re.I), 'JavaScript'),
        (re.compile(r'\btypescript\b', re.I), 'TypeScript'),
        (re.compile(r'\bpython\b', re.I), 'Python'),
        (re.compile(r'\breact\b', re.I), 'React'),
        (re.compile(r'\bmongodb\b', re.I), 'MongoDB'),
        (re.compile(r'\bcmd\b', re.I), 'CMD'),
        (re.compile(r'\bnpm\b', re.I), 'npm'),
        (re.compile(r'\bchrome\b', re.I), 'Chrome'),
        (re.compile(r'\bapi\b', re.I), 'API'),
        (re.compile(r'\blocalhost\b', re.I), 'localhost'),
        (re.compile(r'\bdesktop\b', re.I), 'Desktop'),
    ]

    DEVANAGARI_ACTIONS = [
        (re.compile(r'खोलो'), 'kholo'),
        (re.compile(r'बनाओ'), 'banao'),
        (re.compile(r'चलाओ'), 'chalao'),
        (re.compile(r'करो'), 'karo'),
        (re.compile(r'समझाओ'), 'samjhao'),
        (re.compile(r'लिखो'), 'likho'),
        (re.compile(r'सेव'), 'save'),
        (re.compile(r'यू\s*ट्यूब'), 'YouTube'),
        (re.compile(r'गूगल'), 'Google'),
        (re.compile(r'कालकुलेटर|कैलकुलेटर'), 'calculator'),
        (re.compile(r'डेस्कटॉप'), 'Desktop'),
        (re.compile(r'फोल्डर'), 'folder'),
        (re.compile(r'प्रोजेक्ट'), 'project'),
        (re.compile(r'मल्टिप्लाइ'), 'multiply'),
        (re.compile(r'कोड'), 'code'),
        (re.compile(r'और'), 'aur'),
        (re.compile(r'मेरा'), 'mera'),
        (re.compile(r'मुझे'), 'mujhe'),
        (re.compile(r'अब'), 'ab'),
        (re.compile(r'इसको'), 'isko'),
        (re.compile(r'पर'), 'par'),
        (re.compile(r'एक'), 'ek'),
        (re.compile(r'रन'), 'run'),
        (re.compile(r'फाइल'), 'file'),
    ]

    @classmethod
    def scrub_hallucinations(cls, raw: str) -> Optional[str]:
        if not raw:
            return None
        text = raw.strip()
        clean = text.strip(" .\t\r\n,;:!?")
        clean_lower = clean.lower().rstrip(".!? ")
        if not clean or len(clean) < 2 or clean_lower in cls.HALLUCINATIONS:
            return None
        return clean

    @classmethod
    def normalize(cls, raw: str) -> str:
        clean = cls.scrub_hallucinations(raw)
        if not clean:
            return ""

        text = clean
        # Strip wake-word prefix (aligned with wake_engine.py phonetic aliases)
        wake_regex = re.compile(
            r'^(?:(?:hey|hay|hi|hello|yo|okay|ok|okie|oh|arre|are|(?:wake|wack)\s*up|wakeup|woke\s*up|'
            r'हे|हाय|हेलो|ओके|वेक\s*अप|वेकप|अरे|ओह)\s+)*'
            r'(?:nova|noah|novah|noba|nowa|noa|noha|nava|no\s+va|know\s+va|lova|nuva|noo\s*va|no\s*wa|नोवा|नौवा|नोआ|नोभा|नवा)'
            r'(?=$|[\s,.!?:;])[,.\s]*',
            re.I,
        )
        match = wake_regex.match(text)
        if match:
            stripped = text[match.end():].lstrip(" .,;:!?-_'\"")
            if len(stripped) >= 2:
                text = stripped
            else:
                return "Hey Nova"

        # Acoustic entity corrections
        for pat, rep in cls.ACOUSTIC_CORRECTIONS:
            text = pat.sub(rep, text)

        # Spoken filename patterns
        for pat, rep in cls.SPOKEN_FILENAMES:
            text = pat.sub(rep, text)

        # Technical keywords
        for pat, rep in cls.TECHNICAL_KEYWORDS:
            text = pat.sub(rep, text)

        # Devanagari actions
        for pat, rep in cls.DEVANAGARI_ACTIONS:
            text = pat.sub(rep, text)

        # Collapse whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        return text


# ══════════════════════════════════════════════════════════════════
# AUTHORITATIVE VOICE SESSION & ECHO BARRIER (Phase 2 Step 7)
# ══════════════════════════════════════════════════════════════════

class VoiceSession:
    """
    Authoritative single voice session.
    Tracks session lifecycle, segment tagging, and output history for echo suppression.
    """
    def __init__(self, session_id: str):
        self.session_id: str = session_id
        self.state: VoiceSessionState = VoiceSessionState.IDLE
        self.segment_counter: int = 0
        self.current_segment_id: Optional[str] = None
        self.created_at: float = time.time()
        self.updated_at: float = time.time()
        self.tts_active: bool = False
        self.output_rms: float = 0.0
        self.recent_nova_utterances: List[str] = []
        self._lock = threading.Lock()

    def transition(self, new_state: VoiceSessionState) -> VoiceSessionState:
        with self._lock:
            old = self.state
            self.state = new_state
            self.updated_at = time.time()
            if new_state == VoiceSessionState.SPEAKING:
                self.tts_active = True
            elif new_state in (VoiceSessionState.LISTENING, VoiceSessionState.AUDIO_SETTLING, VoiceSessionState.IDLE):
                self.tts_active = False
            logger.info(f"[VOICE_SESSION] {self.session_id}: {old.value} -> {new_state.value}")
            return self.state

    def start_utterance(self) -> str:
        with self._lock:
            self.segment_counter += 1
            self.current_segment_id = f"{self.session_id}_seg_{self.segment_counter}"
            return self.current_segment_id

    def register_nova_utterance(self, text: str) -> None:
        if not text:
            return
        cleaned = re.sub(r'[^a-zA-Z0-9\s]', ' ', text.lower())
        cleaned = re.sub(r'\s+', ' ', cleaned).strip()
        if len(cleaned) > 2:
            with self._lock:
                self.recent_nova_utterances.insert(0, cleaned)
                if len(self.recent_nova_utterances) > 6:
                    self.recent_nova_utterances.pop()

    def is_self_echo(self, candidate_text: str) -> bool:
        if not candidate_text:
            return False
        cand_norm = re.sub(r'[^a-zA-Z0-9\s]', ' ', candidate_text.lower())
        cand_norm = re.sub(r'\s+', ' ', cand_norm).strip()
        if len(cand_norm) < 3:
            return False

        cand_words = [w for w in cand_norm.split() if len(w) > 2]
        if not cand_words:
            return False

        with self._lock:
            recents = list(self.recent_nova_utterances)

        for recent in recents:
            # Substring match
            if recent in cand_norm or cand_norm in recent:
                return True
            # Word overlap match (>= 60%)
            recent_words = set(recent.split())
            matches = sum(1 for w in cand_words if w in recent_words)
            ratio = matches / len(cand_words)
            if len(cand_words) >= 2 and ratio >= 0.60:
                return True
        return False


class VoiceSessionManager:
    """
    Authoritative single-session manager for Nova voice engine.
    Ensures zero duplicate sessions, clean session invalidation, and echo barriers.
    """
    def __init__(self):
        self._active_session: Optional[VoiceSession] = None
        self._session_counter: int = 0
        self._lock = threading.Lock()

    def create_session(self) -> VoiceSession:
        with self._lock:
            if self._active_session and self._active_session.state != VoiceSessionState.IDLE:
                self._active_session.transition(VoiceSessionState.STOPPING)
                self._active_session.transition(VoiceSessionState.IDLE)
            self._session_counter += 1
            session_id = f"VOICE_SESSION_{self._session_counter:03d}"
            self._active_session = VoiceSession(session_id)
            self._active_session.transition(VoiceSessionState.INITIALIZING)
            return self._active_session

    def get_active_session(self) -> Optional[VoiceSession]:
        with self._lock:
            return self._active_session

    def close_active_session(self) -> None:
        with self._lock:
            if self._active_session:
                self._active_session.transition(VoiceSessionState.STOPPING)
                self._active_session.transition(VoiceSessionState.IDLE)
                self._active_session = None

    def notify_speaking_start(self) -> None:
        with self._lock:
            if self._active_session:
                self._active_session.transition(VoiceSessionState.SPEAKING)

    def notify_speaking_done(self) -> None:
        with self._lock:
            if self._active_session:
                self._active_session.transition(VoiceSessionState.AUDIO_SETTLING)
                self._active_session.transition(VoiceSessionState.LISTENING)

    def barge_in(self) -> None:
        with self._lock:
            if self._active_session:
                self._active_session.transition(VoiceSessionState.INTERRUPTED)
                self._active_session.transition(VoiceSessionState.RECORDING)


# ══════════════════════════════════════════════════════════════════
# NOVA VOICE ENGINE — Main Class
# ══════════════════════════════════════════════════════════════════

class NovaVoiceEngine:
    """
    Zero-latency streaming voice engine for Nova.

    Uses ElevenLabs text_to_speech.stream() to begin playing audio
    within ~400ms — no waiting for full generation.
    """

    def __init__(self):
        self._client = None
        self._ready = False
        self._fallback_mode = False
        self._processor = TextPreprocessor()
        self._player = AudioPlayer()
        self._normalizer = TranscriptNormalizer()
        self.session_manager = VoiceSessionManager()
        self._lock = threading.Lock()
        self._init_client()

    def _init_client(self) -> None:
        """Initialize ElevenLabs client with locked credentials."""
        try:
            from elevenlabs.client import ElevenLabs
            self._client = ElevenLabs(api_key=ELEVENLABS_API_KEY)
            self._ready = True
            logger.info(
                f"[VOICE] ElevenLabs ready | "
                f"Voice: {ELEVENLABS_VOICE_ID} | "
                f"Model: {ELEVENLABS_MODEL_ID} | "
                f"Stability: {VOICE_STABILITY} | "
                f"Similarity: {VOICE_SIMILARITY}"
            )
        except ImportError:
            logger.warning("[VOICE] elevenlabs not installed — falling back to edge-tts")
            self._ready = False
        except Exception as e:
            logger.error(f"[VOICE] ElevenLabs init failed: {e}")
            self._ready = False

    # ── Emotion Detection ──────────────────────────────────────────

    def _detect_emotion(self, text: str) -> str:
        """Auto-detect emotional tone from text content."""
        text_lower = text.lower()

        # Excitement / energy
        if any(w in text_lower for w in [
            "yaar", "bhai", "wow", "amazing", "done", "haan", "yes!", "finally",
            "mil gaya", "kar liya", "perfect", "great", "awesome", "wohoo"
        ]):
            return "excited"

        # Dramatic / storytelling / reel narration
        if any(w in text_lower for w in [
            "behind the scenes", "reel", "shot", "clip", "duniya", "waqt",
            "lagni chahiye", "final", "try", "light", "camera"
        ]):
            return "dramatic"

        # Caring / emotional support
        if any(w in text_lower for w in [
            "feel", "sad", "miss", "sorry", "understand", "samajh", "rona",
            "worried", "tension", "okay", "괜찮아", "theek ho"
        ]):
            return "caring"

        # Focused / task narration
        if any(w in text_lower for w in [
            "main kar rahi", "creating", "opening", "downloading", "running",
            "installing", "working", "searching", "writing", "analyzing"
        ]):
            return "focused"

        # Playful / teasing
        if any(w in text_lower for w in [
            "haha", "lol", "😂", "joke", "kidding", "bas kar", "pagal",
            "kyun", "acha", "sach mein", "seriously"
        ]):
            return "playful"

        return "neutral"

    # ── Core Streaming Speak ───────────────────────────────────────

    def speak(self, text: str, emotion: str = None,
              blocking: bool = False) -> Optional[bytes]:
        """
        Stream-speak text via ElevenLabs.

        Args:
            text:     Text to speak (Hinglish/English supported)
            emotion:  Force emotion preset (auto-detect if None)
            blocking: If True, wait for playback to finish

        Returns:
            Audio bytes if elevenlabs available, None on fallback
        """
        if not text or not text.strip():
            return None

        # Preprocess text
        clean_text = self._processor.process(text)
        if not clean_text:
            return None

        # Broadcast to Antigravity UI
        try:
            from modules.realtime_sync import nova_broadcast
            nova_broadcast("VOICE_SPEAK", {
                "message": f"🎤 Speaking: {clean_text[:70]}...",
                "emotion": emotion or "auto",
            })
        except Exception:
            pass

        # Auto-detect emotion
        detected_emotion = emotion or self._detect_emotion(clean_text)

        if self._ready and not self._fallback_mode:
            with self._lock:
                result = self._stream_elevenlabs(clean_text, detected_emotion,
                                                  blocking=blocking)
            if result is not None:
                return result

        # Fallback: Edge-TTS (online natural female) → Coqui TTS (offline female p225)
        edge_result = self._speak_edge_tts(clean_text)
        if edge_result is not None:
            return edge_result

        return self._speak_coqui(clean_text)

    # ── Fallback Tier 2: Edge-TTS (online Microsoft Natural Female TTS) ──

    def _speak_edge_tts(self, text: str) -> Optional[bytes]:
        """
        Online fallback using Microsoft Edge TTS.
        Natural Indian Hindi/Hinglish — strictly female (hi-IN-SwaraNeural).
        """
        try:
            import edge_tts
            import asyncio

            # FEMALE VOICE HARD ASSERTION
            voice = "hi-IN-SwaraNeural"

            async def _generate():
                communicate = edge_tts.Communicate(
                    text,
                    voice=voice,
                    rate="+5%",
                    pitch="+0Hz",
                )
                chunks = []
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        chunks.append(chunk["data"])
                return b"".join(chunks)

            audio = asyncio.run(_generate())
            if audio:
                AudioPlayer.play_bytes_nonblocking(audio)
                logger.info(f"[VOICE AUDIT] edge-tts female fallback used ({len(audio)} bytes, voice={voice})")
                return audio

        except ImportError:
            logger.warning("[VOICE] edge-tts not installed.")
        except Exception as e:
            logger.error(f"[VOICE] edge-tts failed: {e}")

        return None

    # ── Fallback Tier 3: Coqui TTS (fully offline, verified FEMALE speaker) ───

    def _speak_coqui(self, text: str) -> Optional[bytes]:
        """
        Offline fallback using Coqui TTS.
        Strictly enforces FEMALE speaker p225 (rejects male p236).
        """
        try:
            from TTS.api import TTS as CoquiTTS
            import wave

            tts = CoquiTTS(model_name="tts_models/en/vctk/vits", progress_bar=False)
            out_path = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[3])) / "voice" / "_nova_tmp.wav"
            out_path.parent.mkdir(exist_ok=True)

            # VCTK corpus speaker p225 is verified FEMALE (p236 was male and is forbidden)
            tts.tts_to_file(
                text=text,
                speaker="p225",
                file_path=str(out_path)
            )

            audio_bytes = out_path.read_bytes()
            AudioPlayer.play_bytes_nonblocking(audio_bytes)
            logger.info(f"[VOICE AUDIT] Coqui TTS female fallback used ({len(audio_bytes)} bytes, speaker=p225)")
            return audio_bytes

        except ImportError:
            logger.warning("[VOICE] Coqui TTS not installed")
        except Exception as e:
            logger.error(f"[VOICE] Coqui TTS failed: {e}")

        logger.error("[VOICE] All female fallbacks exhausted. Refusing to produce male speech.")
        return None

    def _stream_elevenlabs(self, text: str, emotion: str = "neutral",
                            blocking: bool = False) -> Optional[bytes]:
        """
        Core generate method using ElevenLabs client.generate().
        Generates full audio in memory and plays via pygame — zero external deps.
        """
        try:
            from elevenlabs import Voice, VoiceSettings

            # Get preset for detected emotion
            preset = EMOTION_PRESETS.get(emotion, EMOTION_PRESETS["neutral"])

            logger.info(
                f"[VOICE] Generating | emotion={emotion} | "
                f"stability={preset['stability']} | "
                f"similarity={preset['similarity_boost']} | "
                f"style={preset['style']} | "
                f"len={len(text)}"
            )

            # ── EXACT USER-SPECIFIED VOICE CALL — DO NOT CHANGE ──────
            audio_gen = self._client.generate(
                text=text,
                voice=Voice(
                    voice_id=ELEVENLABS_VOICE_ID,
                    settings=VoiceSettings(
                        stability=preset["stability"],
                        similarity_boost=preset["similarity_boost"],
                        style=preset["style"],
                        use_speaker_boost=VOICE_SPEAKER_BOOST,
                    )
                ),
                model=ELEVENLABS_MODEL_ID,
            )
            # Collect all chunks into memory
            audio_bytes = b"".join(
                chunk for chunk in audio_gen if chunk
            )
            # ─────────────────────────────────────────────────────────

            if not audio_bytes:
                logger.warning("[VOICE] ElevenLabs returned empty audio")
                return None

            logger.info(f"[VOICE] Generated {len(audio_bytes)//1024}KB audio")

            if blocking:
                # Play synchronously in this thread
                AudioPlayer._play_bytes(audio_bytes)
            else:
                # Play in background — UI is never blocked
                thread = threading.Thread(
                    target=AudioPlayer._play_bytes,
                    args=(audio_bytes,),
                    daemon=True,
                    name="nova_audio_playback"
                )
                thread.start()

            return audio_bytes

        except Exception as e:
            logger.error(f"[VOICE] ElevenLabs generate failed: {e}")
            self._fallback_mode = True  # Switch to edge-tts for this session
            return None

    # ── Async Generate (for FastAPI endpoints) ────────────────────

    async def speak_async(self, text: str, emotion: str = None):
        """
        Async version for FastAPI streaming endpoints.
        Generates full audio via client.generate() in a thread executor
        and yields the bytes. Use with StreamingResponse.
        """
        if not self._ready:
            return

        clean_text = self._processor.process(text)
        if not clean_text:
            return

        detected_emotion = emotion or self._detect_emotion(clean_text)
        preset = EMOTION_PRESETS.get(detected_emotion, EMOTION_PRESETS["neutral"])

        try:
            from elevenlabs import Voice, VoiceSettings
            import asyncio

            # Run blocking generate in thread executor to avoid blocking event loop
            loop = asyncio.get_event_loop()

            def _generate():
                # ── EXACT USER-SPECIFIED VOICE CALL — DO NOT CHANGE ──
                gen = self._client.generate(
                    text=clean_text,
                    voice=Voice(
                        voice_id=ELEVENLABS_VOICE_ID,
                        settings=VoiceSettings(
                            stability=preset["stability"],
                            similarity_boost=preset["similarity_boost"],
                            style=preset["style"],
                            use_speaker_boost=VOICE_SPEAKER_BOOST,
                        )
                    ),
                    model=ELEVENLABS_MODEL_ID,
                )
                return b"".join(chunk for chunk in gen if chunk)

            audio_bytes = await loop.run_in_executor(None, _generate)
            if audio_bytes:
                yield audio_bytes

        except Exception as e:
            logger.error(f"[VOICE] Async generate failed: {e}")


    def _speak_coqui(self, text: str) -> Optional[bytes]:
        """
        Offline fallback using Coqui TTS — the same model already used
        in h:\\Nova Presonal Agent\\voice\\voice_test.py.
        No internet needed. Generates WAV, plays it, returns bytes.
        """
        try:
            from TTS.api import TTS as CoquiTTS
            import wave

            tts = CoquiTTS(model_name="tts_models/en/vctk/vits", progress_bar=False)
            out_path = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[3])) / "voice" / "_nova_tmp.wav"
            out_path.parent.mkdir(exist_ok=True)

            tts.tts_to_file(
                text=text,
                speaker="p225",          # Verified FEMALE speaker (VCTK p225)
                file_path=str(out_path)
            )

            audio_bytes = out_path.read_bytes()
            AudioPlayer.play_bytes_nonblocking(audio_bytes)
            logger.info(f"[VOICE] Coqui TTS fallback used ({len(audio_bytes)} bytes)")
            return audio_bytes

        except ImportError:
            logger.warning("[VOICE] Coqui TTS not installed — trying edge-tts")
        except Exception as e:
            logger.error(f"[VOICE] Coqui TTS failed: {e}")

        return self._speak_edge_tts(text)

    # ── Fallback Tier 3: Edge-TTS (online Microsoft TTS) ──────────

    def _speak_edge_tts(self, text: str) -> Optional[bytes]:
        """
        Online fallback using Microsoft Edge TTS.
        Activates when both ElevenLabs and Coqui TTS are unavailable.
        Hindi/Hinglish-capable — uses Swara Neural voice.
        """
        try:
            import edge_tts
            import asyncio

            async def _generate():
                communicate = edge_tts.Communicate(
                    text,
                    voice="hi-IN-SwaraNeural",
                    rate="+8%",
                    pitch="+2Hz",
                )
                chunks = []
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        chunks.append(chunk["data"])
                return b"".join(chunks)

            audio = asyncio.run(_generate())
            if audio:
                AudioPlayer.play_bytes_nonblocking(audio)
                logger.info(f"[VOICE] edge-tts fallback used ({len(audio)} bytes)")
                return audio

        except ImportError:
            logger.warning("[VOICE] edge-tts not installed.")
        except Exception as e:
            logger.error(f"[VOICE] edge-tts failed: {e}")

        return None

    # ── Status / Diagnostics ───────────────────────────────────────

    def get_status(self) -> dict:
        sess = self.session_manager.get_active_session()
        return {
            "ready": self._ready,
            "fallback_mode": self._fallback_mode,
            "voice_id": ELEVENLABS_VOICE_ID,
            "model": ELEVENLABS_MODEL_ID,
            "stability": VOICE_STABILITY,
            "similarity_boost": VOICE_SIMILARITY,
            "style": VOICE_STYLE,
            "speaker_boost": VOICE_SPEAKER_BOOST,
            "streaming": True,
            "barge_in_supported": True,
            "voice_session_id": sess.session_id if sess else None,
            "voice_session_state": sess.state.value if sess else VoiceSessionState.IDLE.value,
            "tts_active": sess.tts_active if sess else False,
        }

    def get_voices(self) -> list:
        """List available ElevenLabs voices."""
        if not self._ready:
            return []
        try:
            voices = self._client.voices.get_all()
            return [
                {"id": v.voice_id, "name": v.name, "category": v.category}
                for v in (voices.voices if hasattr(voices, 'voices') else voices)
            ]
        except Exception as e:
            logger.error(f"[VOICE] get_voices failed: {e}")
            return []

    def get_available_voices(self) -> list:
        """Alias for get_voices."""
        return self.get_voices()

    # ── Phase 2 Step 7 Session & Echo Barrier API ──────────────────

    def create_session(self) -> VoiceSession:
        return self.session_manager.create_session()

    def get_active_session(self) -> Optional[VoiceSession]:
        return self.session_manager.get_active_session()

    def normalize_transcript(self, text: str) -> str:
        return self._normalizer.normalize(text)

    def scrub_hallucinations(self, text: str) -> Optional[str]:
        return self._normalizer.scrub_hallucinations(text)

    def register_nova_utterance(self, text: str) -> None:
        sess = self.session_manager.get_active_session()
        if sess:
            sess.register_nova_utterance(text)

    def is_self_echo(self, text: str) -> bool:
        sess = self.session_manager.get_active_session()
        if sess:
            return sess.is_self_echo(text)
        return False

    def notify_speaking_start(self) -> None:
        self.session_manager.notify_speaking_start()

    def notify_speaking_done(self) -> None:
        self.session_manager.notify_speaking_done()

    def barge_in(self) -> None:
        try:
            import pygame
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
        except Exception:
            pass
        self.session_manager.barge_in()


# ══════════════════════════════════════════════════════════════════
# SINGLETON ACCESSOR
# ══════════════════════════════════════════════════════════════════

_voice_engine: Optional[NovaVoiceEngine] = None


def get_voice_engine() -> NovaVoiceEngine:
    """Get the singleton NovaVoiceEngine instance."""
    global _voice_engine
    if _voice_engine is None:
        _voice_engine = NovaVoiceEngine()
    return _voice_engine


# ══════════════════════════════════════════════════════════════════
# STANDALONE TEST — run: python voice_engine.py
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys

    # Enable logging for test run
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    print("\n" + "═" * 60)
    print("  NOVA Voice Engine — Zero-Latency Streaming Test")
    print("═" * 60)
    print(f"  Voice ID  : {ELEVENLABS_VOICE_ID}")
    print(f"  Model     : {ELEVENLABS_MODEL_ID}")
    print(f"  Stability : {VOICE_STABILITY}")
    print(f"  Similarity: {VOICE_SIMILARITY}")
    print(f"  Style     : {VOICE_STYLE}")
    print("═" * 60 + "\n")

    engine = get_voice_engine()

    print(f"  Status: {'✅ ElevenLabs Connected' if engine._ready else '⚠️  Fallback Mode'}\n")

    # ── Test Script (user-specified Reel narration) ────────────────
    TEST_SCRIPT = (
        "Ye behind the scenes koi nahi dekhta, "
        "phone gira, clip miss hui, "
        "shot ke waqt light hi chali gayi. "
        "Par final reel aise lagni chahiye "
        "ki jaise sab first try mein hua ho."
    )

    print(f"  🎬 Test Script (Reel narration — dramatic emotion):\n")
    print(f"  \"{TEST_SCRIPT}\"\n")
    print("  ⏳ Streaming audio... (first chunk in ~400ms)\n")

    t0 = time.time()

    # Force blocking=True so we wait and can measure time
    audio = engine.speak(TEST_SCRIPT, emotion="dramatic", blocking=True)

    elapsed = time.time() - t0
    print(f"\n  ✅ Done! ({elapsed:.2f}s total)")

    if audio:
        print(f"  📦 Audio size: {len(audio):,} bytes")
    else:
        print("  ⚠️  No audio returned — check API key or install elevenlabs")

    print("\n" + "═" * 60)
    print("  Additional test voices:")
    print("  Press 1 → Excited  | 2 → Caring  | 3 → Playful  | q → Quit")
    print("═" * 60)

    EXTRA_TESTS = {
        "1": ("excited",  "Yaar! Sab ho gaya! Main ne kar liya! Finally!"),
        "2": ("caring",   "Hey, kya hua? Tu theek hai na? Main hoon yahan tere liye."),
        "3": ("playful",  "Seriously? Tu abhi bhi soya hua hai? Uth ja bhai, duniya dekh!"),
    }

    while True:
        try:
            choice = input("\n  Your choice: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            break

        if choice == "q":
            break
        elif choice in EXTRA_TESTS:
            emotion, text = EXTRA_TESTS[choice]
            print(f"\n  🎤 [{emotion.upper()}] — Streaming...\n  \"{text}\"\n")
            engine.speak(text, emotion=emotion, blocking=True)
            print("  ✅ Done!")
        else:
            print("  Invalid choice. Press 1, 2, 3 or q.")

    print("\n  Nova Voice Engine test complete. 🎙️\n")
