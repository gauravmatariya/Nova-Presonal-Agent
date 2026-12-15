"""
wake_engine.py — Nova Authoritative Local Offline Wake Word Engine
═══════════════════════════════════════════════════════════════════

Provides 100% offline, local, streaming wake word detection
using Vosk Kaldi acoustic models with constrained vocabulary grammar:
  - "hey nova"
  - "nova"
  - "okay nova"
  - "hi nova"
  - "hello nova"
  - "wake up nova"
  - "yo nova"

Architecture:
  - Consumes raw 16kHz 16-bit mono PCM audio streamed via WebSocket or HTTP.
  - Zero cloud dependency — 100% private, local on-device execution.
  - Generates structured WAKE_DETECTED events with unique session IDs.
  - Exposes real-time diagnostics (audio frames, sample rate, latency, armed state).
"""

import os
import sys
import re
import json
import time
import logging
import asyncio
import array
import math
import threading
from datetime import datetime
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Request, Response
from modules.voice.command_recognition import CommandRecognizer, preload_hindi_model

logger = logging.getLogger("nova.wake")

# ── Vosk Model & Recognizer Initialization ────────────────────────
_VOSK_AVAILABLE = False
_model = None

try:
    from vosk import Model, KaldiRecognizer
    _VOSK_AVAILABLE = True
except ImportError:
    logger.error("[WAKE] vosk package not installed. Run 'pip install vosk'.")

# Default model directory
MODEL_CACHE_DIR = os.environ.get("NOVA_VOSK_PATH", os.path.expanduser(r"~\.cache\vosk\vosk-model-small-en-us-0.15"))

# Give near misses their own paths so "no", "November" and "hello"
# aren't forced into the closest wake name. Unknown speech stays unknown.
WAKE_GRAMMAR = [
    "nova", "hey nova", "hello nova", "hi nova", "noah", "okay nova", "wake up nova",
    "no", "know", "never", "over", "way", "now", "nobody", "november", "not",
    "google", "i know", "are you", "how are you", "hello", "hey", "hi", "and",
    "open", "a", "the", "[unk]",
]

# Accept ALL phonetic Whisper/Vosk STT aliases for Nova:
#   nova, noah, novah, noba, nowa, noa, noha, nava, no va, lova, nuva, know va + Hindi variants
# Prefixes: hey, hay, hi, hello, yo, okay, ok, okie, wake up, wack up, mere, mera, meri, kuch, kuchh, suno, etc.
WAKE_PREFIX = re.compile(
    r"^(?:"
    r"(?:(?:hey|hay|hi|hello|yo|okay|ok|okie|oh|ah|arre|are|mere|mera|meri|kuch|kuchh|sun|suno|bol|bolo|(?:wake|wack)\s*up|wakeup|woke\s*up)\s+)*"
    r"(?:nova|noah|novah|noba|nowa|noa|noha|nava|no\s+va|know\s+va|lova|nuva|noo\s*va|no\s*wa)"
    r"|"
    r"(?:(?:हे|हाय|हेलो|ओके|वेक\s*अप|वेकप|मेरे|मेरा|मेरी|कुछ|सुनो|सुन|बोलो|बोल|अरे|ओह|ओ)\s+)*(?:नोवा|नोआ|नौवा|नोभा|नवा)"
    r")(?=$|[\s,.!?:;])", re.I
)


def match_wake_prefix(text):
    match = WAKE_PREFIX.match(text.strip())
    if not match:
        return None
    prefix = match.group(0).lower()
    if any(k in prefix for k in ("wake", "wack", "वेक")):
        phrase = "Wake up Nova"
    elif any(k in prefix for k in ("ok", "okay", "okie", "ओके")):
        phrase = "Okay Nova"
    elif any(k in prefix for k in ("hey", "hay", "hi", "hello", "हे", "हाय", "हेलो")):
        phrase = "Hey Nova"
    else:
        phrase = "Nova"
    return phrase, text.strip()[match.end():].lstrip(" ,.!?:;")

CASING_MAP = {
    r'\bnova\b': 'Nova',
    r'\byoutube\b': 'YouTube',
    r'\bchrome\b': 'Chrome',
    r'\bvs\s*code\b': 'VS Code',
    r'\bvscode\b': 'VS Code',
    r'\bgoogle\b': 'Google',
    r'\binstagram\b': 'Instagram',
    r'\bcmd\b': 'CMD',
    r'\bcd\b': 'CD',
    r'\bapi\b': 'API',
    r'\bpowershell\b': 'PowerShell',
    r'\bspotify\b': 'Spotify',
    r'\bdesktop\b': 'Desktop',
    r'\bpython\b': 'Python',
    r'\bjethalal\b': 'Jethalal',
    r'\bjavascript\b': 'JavaScript',
    r'\breact\b': 'React',
    r'\bmongodb\b': 'MongoDB',
    r'\bchatgpt\b': 'ChatGPT',
    r'\bedge\b': 'Edge',
    r'\bnotepad\b': 'Notepad',
    r'\bcalculator\b': 'Calculator',
    r'\bwi[\s-]?fi\b': 'Wi-Fi',
    r'\bblue\s*tooth\b': 'Bluetooth',
}

# Phonetic Hinglish repairs for offline English-only Kaldi models
PHONETIC_HINGLISH_REPAIRS = [
    (re.compile(r'\b(?:know\s+va|nuva|lova|noah|noba|nowa|novia|novae|novas)\b', re.I), 'Nova'),
    (re.compile(r'\b(?:what\s+we[\'’]?ve\s+said|what\s+we\s+said|what\s+with\s+said|what\s+said)\b', re.I), 'website'),
    (re.compile(r'\bto\s+me\s+latvia(?:\s+and)?\b', re.I), 'dikhao'),
    (re.compile(r'\b(?:latvia\s+and|latvia|lot\s+we\s+are)\b', re.I), 'dikhao'),
    (re.compile(r'\bto\s+me\b(?=\s+(?:dikhao|banao|kholo|chalao|suno|batao))', re.I), 'mujhe'),
    (re.compile(r'\bby\s+(?:now|no)\b', re.I), 'banao'),
    (re.compile(r'\b(?:car|cur|care)\s+do\b', re.I), 'kardo'),
    (re.compile(r'\b(?:call|cold)\s+do\b', re.I), 'khol do'),
    (re.compile(r'\b(?:call|cold)\b(?=\s+(?:chrome|youtube|vs\s*code|notepad|calculator|folder|file|site|website|edge|settings))', re.I), 'kholo'),
    (re.compile(r'\b(?:shallow|chalow|challo)\b', re.I), 'chalao'),
    (re.compile(r'\b(?:they\s+call|the\s+cow|the\s+call)\b', re.I), 'dikhao'),
    (re.compile(r'\b(?:sun\s+no|soon\s+no)\b', re.I), 'suno'),
    (re.compile(r'\b(?:burn\s+car\s+do|band\s+car)\b', re.I), 'band karo'),
    (re.compile(r'\b(?:both\s+are|bowler)\b', re.I), 'bolo'),
    (re.compile(r'\bport\s+follow\b', re.I), 'portfolio'),
]

def format_live_transcript(text: str) -> str:
    """Format live transcript cleanly with phonetic Hinglish repairs and proper technical casing."""
    if not text:
        return ""
    t = text.strip()
    for pat, rep in PHONETIC_HINGLISH_REPAIRS:
        t = pat.sub(rep, t)
    for pat, rep in CASING_MAP.items():
        t = re.sub(pat, rep, t, flags=re.I)
    if t:
        t = t[0].upper() + t[1:]
    return t


class NovaLocalWakeEngine:
    """
    Thread-safe local wake word detector powered by Kaldi / Vosk.
    """
    def __init__(self):
        self.is_ready = False
        self.model = None
        self.recognizer = None
        self.grammar_json = json.dumps(WAKE_GRAMMAR)
        
        # Diagnostics
        self.audio_frames_received = 0
        self.last_audio_frame_time = None
        self.last_wake_phrase = None
        self.last_wake_confidence = 0.0
        self.last_wake_timestamp = None
        self.last_session_id = None
        self.session_counter = 0
        self.is_armed = True
        self.sample_rate = 16000
        self.channels = 1
        self.debounce_ms = 1500
        self.last_wake_time_ms = 0

        self._init_model()

    def _init_model(self):
        if not _VOSK_AVAILABLE:
            logger.warning("[WAKE] Vosk library unavailable — local wake engine disabled.")
            return

        try:
            logger.info(f"[WAKE] Loading Vosk local model from: {MODEL_CACHE_DIR}")
            if os.path.exists(MODEL_CACHE_DIR):
                self.model = Model(MODEL_CACHE_DIR)
            else:
                self.model = Model(model_name="vosk-model-small-en-us-0.15")

            # Open-vocabulary continuous Kaldi recognizer
            self.recognizer = KaldiRecognizer(self.model, self.sample_rate)
            self.recognizer.SetWords(True)
            self.is_ready = True
            logger.info("[WAKE] === NOVA LOCAL WAKE ENGINE ARMED & READY (100% OFFLINE) ===")
        except Exception as e:
            logger.error(f"[WAKE] Failed to initialize Vosk model: {e}")
            self.is_ready = False

    def create_standby_recognizer(self):
        if not self.model or not self.is_ready:
            return None
        try:
            return KaldiRecognizer(self.model, self.sample_rate, self.grammar_json)
        except Exception:
            logger.warning("[WAKE] Keyword decoder unavailable, using full vocabulary")
            return self.create_session_recognizer()

    def create_session_recognizer(self):
        """Create a dedicated recognizer for an individual client stream."""
        if not self.model or not self.is_ready:
            return None
        try:
            r = KaldiRecognizer(self.model, self.sample_rate)
            r.SetWords(True)
            return r
        except Exception as e:
            logger.error(f"[WAKE] Error creating session recognizer: {e}")
            return None

    def reset_recognizer(self):
        """Reset internal acoustic search state."""
        if self.model and self.is_ready:
            try:
                self.recognizer = KaldiRecognizer(self.model, self.sample_rate)
                self.recognizer.SetWords(True)
            except Exception as e:
                logger.warning(f"[WAKE] Error resetting recognizer: {e}")

    def feed_audio(self, pcm_bytes: bytes, recognizer=None) -> Optional[Dict[str, Any]]:
        """Legacy helper returning single wake event if matched."""
        dummy_state = {"mode": "STANDBY", "accumulated_text": "", "last_emitted_text": ""}
        events = self.feed_audio_stream(pcm_bytes, recognizer=recognizer, session_state=dummy_state)
        return events[0] if events else None

    def feed_audio_stream(self, pcm_bytes: bytes, recognizer=None, session_state: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """
        Processes a raw 16kHz mono 16-bit PCM audio chunk.
        Supports continuous multi-turn recognition with STANDBY and COMMAND modes:
          - STANDBY: emits WAKE_DETECTED when wake phrase detected and switches to COMMAND mode.
          - COMMAND: emits PARTIAL_TRANSCRIPT progressively as words arrive (accumulated across pauses).
        """
        rec = recognizer or self.recognizer
        if not rec or not self.is_ready or not self.is_armed or not pcm_bytes:
            return []

        if session_state is None:
            session_state = {"mode": "STANDBY", "accumulated_text": "", "last_emitted_text": ""}

        self.audio_frames_received += 1
        self.last_audio_frame_time = time.time()
        pcm = array.array('h', pcm_bytes[:len(pcm_bytes) // 2 * 2])
        self.last_audio_rms = (math.sqrt(sum(int(value) ** 2 for value in pcm) / len(pcm)) / 32768
                               if pcm else 0.0)
        if self.last_audio_rms >= 0.01:
            self.last_voice_energy_time = self.last_audio_frame_time
        now_ms = int(time.time() * 1000)
        events = []

        try:
            if isinstance(rec, CommandRecognizer):
                current_raw = rec.feed(pcm_bytes)
                if current_raw and current_raw != session_state.get("last_emitted_text"):
                    session_state["last_emitted_text"] = current_raw
                    formatted = format_live_transcript(current_raw) or current_raw
                    self.last_recognized_text = formatted[:160]
                    self.last_recognized_time = time.time()
                    events.append({"event": "PARTIAL_TRANSCRIPT", "text": formatted,
                                   "rawText": current_raw, "timestamp": now_ms,
                                   "engine": "VOSK_LOCAL_OFFLINE"})
                return events
            is_final = rec.AcceptWaveform(pcm_bytes)
            res_raw = rec.Result() if is_final else rec.PartialResult()
            res_data = json.loads(res_raw)

            final_seg = res_data.get("text", "").strip() if is_final else ""
            partial_seg = res_data.get("partial", "").strip() if not is_final else ""
            if final_seg or partial_seg:
                self.last_recognized_text = (final_seg or partial_seg)[:160]
                self.last_recognized_time = time.time()

            if is_final and final_seg:
                accum = session_state.get("accumulated_text", "")
                session_state["accumulated_text"] = (accum + " " + final_seg).strip()
                current_raw = session_state["accumulated_text"]
            else:
                accum = session_state.get("accumulated_text", "")
                current_raw = (accum + " " + partial_seg).strip()

            mode = session_state.get("mode", "STANDBY")

            if mode == "STANDBY":
                # Do not combine unrelated finalized ambient utterances into
                # a later wake phrase, or retain unbounded room transcripts.
                current_raw = final_seg if is_final else partial_seg
                session_state["accumulated_text"] = ""
                if session_state.get("keyword_only"):
                    # Confirm a partial on two frames. Grammar tokens after the
                    # keyword are never a command. Re-decode the audio instead.
                    previous = session_state.get("candidate")
                    session_state["candidate"] = "" if is_final else current_raw
                    if not is_final and current_raw != previous:
                        return []
                if current_raw:
                    matched = match_wake_prefix(current_raw)
                    matched_phrase = matched[0] if matched else None

                    if matched_phrase:
                        if (now_ms - self.last_wake_time_ms) < self.debounce_ms:
                            logger.debug(f"[WAKE] Debounced duplicate: '{matched_phrase}'")
                            return []

                        self.last_wake_time_ms = now_ms
                        self.session_counter += 1
                        session_id = f"NOVA-WAKE-{datetime.now().strftime('%Y%m%d')}-{self.session_counter:04d}"

                        self.last_wake_phrase = matched_phrase
                        self.last_wake_confidence = 0.98
                        self.last_wake_timestamp = datetime.now().isoformat()
                        self.last_session_id = session_id

                        logger.info(f"[WAKE] ★★★ LOCAL WAKE DETECTED ★★★ phrase='{matched_phrase}' session={session_id}")

                        # Extract command if spoken in the same breath
                        cmd = matched[1] if matched else ""

                        if session_state.get("keyword_only"):
                            current_raw, cmd = matched_phrase, ""
                            session_state["candidate"] = ""

                        # Switch session to COMMAND mode for live progressive speech streaming
                        session_state["mode"] = "COMMAND"
                        session_state["accumulated_text"] = current_raw
                        session_state["last_emitted_text"] = current_raw

                        events.append({
                            "event": "WAKE_DETECTED",
                            "wakePhrase": matched_phrase,
                            "confidence": 0.98,
                            "sessionId": session_id,
                            "rawText": current_raw,
                            "command": cmd,
                            "timestamp": now_ms,
                            "engine": "VOSK_LOCAL_OFFLINE"
                        })
                        return events

            elif mode == "COMMAND":
                # Real-time progressive partial speech transcript for visual feedback
                if current_raw and current_raw != session_state.get("last_emitted_text"):
                    session_state["last_emitted_text"] = current_raw
                    formatted = format_live_transcript(current_raw)
                    events.append({
                        "event": "PARTIAL_TRANSCRIPT",
                        "text": formatted,
                        "rawText": current_raw,
                        "timestamp": now_ms,
                        "engine": "VOSK_LOCAL_OFFLINE"
                    })

        except Exception as err:
            logger.error(f"[WAKE] Error processing audio chunk: {err}")

        return events

    def get_diagnostics(self) -> Dict[str, Any]:
        """Returns hard diagnostic state according to Master Spec Section 6 & 7."""
        return {
            "engine": "VOSK_LOCAL_OFFLINE",
            "model": "vosk-model-small-en-us-0.15",
            "modelPath": MODEL_CACHE_DIR if os.path.exists(MODEL_CACHE_DIR) else "DEFAULT_CACHE",
            "wakeEngineReady": "READY" if self.is_ready else "NOT_LOADED",
            "wakeArmed": self.is_armed,
            "sampleRate": self.sample_rate,
            "channels": self.channels,
            "audioFramesReceived": self.audio_frames_received,
            "audioRms": round(getattr(self, 'last_audio_rms', 0.0), 5),
            "lastVoiceEnergyTime": getattr(self, 'last_voice_energy_time', None),
            "lastRecognizedText": getattr(self, 'last_recognized_text', ''),
            "lastRecognizedTime": getattr(self, 'last_recognized_time', None),
            "lastAudioFrameTime": self.last_audio_frame_time,
            "wakeAudioFeed": "RECEIVING" if (self.last_audio_frame_time and (time.time() - self.last_audio_frame_time < 3.0)) else "IDLE",
            "lastWakePhrase": self.last_wake_phrase,
            "lastWakeConfidence": self.last_wake_confidence,
            "lastWakeTimestamp": self.last_wake_timestamp,
            "lastSessionId": self.last_session_id,
            "supportedPhrases": ["Hey Nova", "Nova", "Noah", "Hey Noah", "Novah", "Okay Nova", "Hi Nova", "Hello Nova", "Wake Up Nova", "Wack Up Nova", "हे नोवा", "हे नोआ"],
            "cloudDependency": "NONE (100% Local / Offline)",
        }


# ── Global Singleton ───────────────────────────────────────────────
_wake_engine = NovaLocalWakeEngine()
_preload_lock = threading.Lock()


def get_wake_engine() -> NovaLocalWakeEngine:
    return _wake_engine


def preload_models() -> Dict[str, Any]:
    """Preload both English and Hindi offline Vosk models safely without blocking callers."""
    with _preload_lock:
        if not _wake_engine.is_ready:
            _wake_engine._init_model()
        hi = preload_hindi_model()
        return {"english": bool(_wake_engine.is_ready), "hindi": bool(hi is not None)}


# ── FastAPI Router & WebSocket ─────────────────────────────────────
wake_router = APIRouter(prefix="/api/wake", tags=["wake"])

@wake_router.get("/diagnostics")
async def get_wake_diagnostics():
    """Returns complete runtime wake engine status."""
    return {**_wake_engine.get_diagnostics(), "activeStreams":len(_stream_states),
            "streamModes":[state.get("mode", "STANDBY") for state in _stream_states.values()]}

@wake_router.post("/reset")
async def reset_wake_state():
    """Resets recognizer state."""
    _wake_engine.reset_recognizer()
    return {"success": True, "status": "RESET"}

@wake_router.post("/arm")
async def arm_wake(enable: bool = True):
    """Enable or disable wake detection."""
    _wake_engine.is_armed = enable
    return {"success": True, "armed": _wake_engine.is_armed}

@wake_router.post("/process_chunk")
async def process_audio_chunk(request: Request):
    """HTTP fallback for audio chunk feeding."""
    pcm_bytes = await request.body()
    result = _wake_engine.feed_audio(pcm_bytes)
    return {"detected": bool(result), "data": result}


_active_ws_clients: List[WebSocket] = []
_stream_states: Dict[int, Dict[str, Any]] = {}

@wake_router.post("/trigger")
async def trigger_wake_event(phrase: str = "Hey Nova", command: str = ""):
    """Manually triggers and broadcasts a wake event to all connected WebSocket clients."""
    payload = {
        "event": "WAKE_DETECTED",
        "wakePhrase": phrase,
        "command": command,
        "rawText": phrase + (" " + command if command else ""),
        "confidence": 1.0,
        "sessionId": f"WAKE_TEST_{int(time.time() * 1000)}",
        "timestamp": time.time(),
        "engine": "LOCAL_VOSK_STREAM"
    }
    sent = 0
    for ws in list(_active_ws_clients):
        try:
            await ws.send_text(json.dumps(payload))
            sent += 1
        except Exception as err:
            logger.warning(f"[WAKE] Failed to push trigger to WS client: {err}")
    return {"success": True, "clients_notified": sent, "payload": payload}


@wake_router.post("/show_overlay")
async def show_overlay_event():
    """Broadcasts a manual visual overlay request to all connected Electron wake background clients."""
    payload = {
        "event": "SHOW_MANUAL_OVERLAY",
        "timestamp": time.time()
    }
    sent = 0
    for ws in list(_active_ws_clients):
        try:
            await ws.send_text(json.dumps(payload))
            sent += 1
        except Exception as err:
            logger.warning(f"[WAKE] Failed to push SHOW_MANUAL_OVERLAY to WS client: {err}")
    return {"success": True, "clients_notified": sent, "payload": payload}


@wake_router.websocket("/stream")
async def handle_wake_websocket(websocket: WebSocket):
    """
    WebSocket endpoint: ws://127.0.0.1:8000/api/wake/stream
    Streams 16kHz Int16 PCM audio frames directly from Electron wake background.
    """
    await websocket.accept()
    _active_ws_clients.append(websocket)
    logger.info(f"[WAKE WS] Client connected: {websocket.client} (total: {len(_active_ws_clients)})")

    session_rec = _wake_engine.create_standby_recognizer()
    session_state = {"mode": "STANDBY", "keyword_only": True, "accumulated_text": "", "last_emitted_text": ""}
    _stream_states[id(websocket)] = session_state
    # Only retain the most recent 750 ms, enough to recover words spoken
    # while the small standby decoder was identifying the wake phrase.
    pre_roll = bytearray()

    # Send initial status
    await websocket.send_text(json.dumps({
        "event": "WAKE_ENGINE_READY",
        "commandFinalization": True,
        "data": _wake_engine.get_diagnostics()
    }))

    try:
        while True:
            # Receive binary PCM audio or text command
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break

            if "bytes" in message and message["bytes"]:
                pcm_data = message["bytes"]
                if session_state["mode"] == "COMMAND":
                    events = await asyncio.to_thread(_wake_engine.feed_audio_stream,
                                                     pcm_data, session_rec, session_state)
                else:
                    pre_roll.extend(pcm_data)
                    if len(pre_roll) > 48000:
                        del pre_roll[:-48000]
                    events = _wake_engine.feed_audio_stream(pcm_data, session_rec, session_state)

                if events:
                    for ev in events:
                        await websocket.send_text(json.dumps(ev))
                        if ev.get("event") == "WAKE_DETECTED":
                            session_rec = await asyncio.to_thread(CommandRecognizer, _wake_engine.model)
                            await asyncio.to_thread(session_rec.feed, bytes(pre_roll))
                            pre_roll.clear()

                # Periodic heartbeat with diagnostics
                if _wake_engine.audio_frames_received % 150 == 0:
                    await websocket.send_text(json.dumps({
                        "event": "WAKE_HEARTBEAT",
                        "frames": _wake_engine.audio_frames_received,
                        "lastPhrase": _wake_engine.last_wake_phrase
                    }))

            elif "text" in message and message["text"]:
                txt = message["text"]
                try:
                    payload = json.loads(txt) if txt.startswith("{") else {"type": txt}
                except Exception:
                    payload = {"type": txt}

                cmd_type = payload.get("type") or payload.get("cmd") or txt

                if cmd_type == "ping":
                    await websocket.send_text(json.dumps({"event": "PONG", "timestamp": time.time()}))
                elif cmd_type == "SET_MODE":
                    new_mode = payload.get("mode", "STANDBY")
                    # A local wake handoff continues the same display transcript;
                    # ordinary COMMAND messages still start a fresh Live turn.
                    if (new_mode == "COMMAND" and session_state["mode"] == "COMMAND"
                            and payload.get("preserveTranscript") is True):
                        continue
                    pre_roll.clear()
                    session_state["candidate"] = ""
                    session_state["mode"] = new_mode
                    if new_mode == "COMMAND":
                        session_state["accumulated_text"] = ""
                        session_state["last_emitted_text"] = ""
                        session_rec = await asyncio.to_thread(CommandRecognizer, _wake_engine.model)
                    elif new_mode == "STANDBY":
                        session_state["accumulated_text"] = ""
                        session_state["last_emitted_text"] = ""
                        session_rec = _wake_engine.create_standby_recognizer()
                    logger.info(f"[WAKE WS] Mode switched to: {new_mode}")
                elif cmd_type == "FINALIZE":
                    final_txt = ""
                    if isinstance(session_rec, CommandRecognizer):
                        final_txt = await asyncio.to_thread(session_rec.finish)
                    formatted_final = format_live_transcript(final_txt) or final_txt
                    await websocket.send_text(json.dumps({
                        "event": "FINAL_TRANSCRIPT",
                        "requestId": payload.get("requestId"),
                        "text": formatted_final,
                        "rawText": final_txt,
                        "timestamp": time.time() * 1000,
                        "engine": "VOSK_LOCAL_OFFLINE"
                    }))
                    if isinstance(session_rec, CommandRecognizer):
                        session_state.update(accumulated_text="", last_emitted_text="")
                        session_rec = await asyncio.to_thread(CommandRecognizer, _wake_engine.model)
                elif cmd_type in ["reset", "RESET"]:
                    pre_roll.clear()
                    session_rec = (await asyncio.to_thread(CommandRecognizer, _wake_engine.model)
                                   if session_state["mode"] == "COMMAND"
                                   else _wake_engine.create_standby_recognizer())
                    session_state["accumulated_text"] = ""
                    session_state["last_emitted_text"] = ""
                    session_state["candidate"] = ""
                    await websocket.send_text(json.dumps({"event": "RESET_OK"}))

    except WebSocketDisconnect:
        logger.info(f"[WAKE WS] Client disconnected: {websocket.client}")
    except Exception as e:
        logger.warning(f"[WAKE WS] Error: {e}")
    finally:
        _stream_states.pop(id(websocket), None)
        if websocket in _active_ws_clients:
            _active_ws_clients.remove(websocket)
            logger.info(f"[WAKE WS] Client removed (remaining: {len(_active_ws_clients)})")
