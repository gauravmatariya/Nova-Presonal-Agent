"""
Nova Engine — God-Tier AI Companion Core  v2.0
═══════════════════════════════════════════════════════════════════════════
Master Python AI Architect rewrite.

PIPELINE (per request):
  1. GEMINI LLM  — Strict JSON structured output {text, emotion, action}
  2. OS EXECUTOR  — Parse 'action' key → subprocess/psutil/ctypes tools
  3. CONTEXT LOOP — If OS returned data (battery %) → re-call LLM to narrate
  4. ELEVENLABS   — TTS via ElevenLabs → base64 MP3
  5. RESPONSE     — {text, emotion, action, audio_b64}

ENDPOINTS:
  POST  /api/nova/chat     — Full AI pipeline (primary endpoint)
  POST  /api/nova/tts      — TTS-only (text → base64 audio)
  GET   /api/nova/health   — Engine health + key status
  GET   /api/nova/metrics  — Live system metrics (CPU, RAM, battery)

DESIGN RULES:
  ✅ Gemini 2.0 Flash (free, fast, multimodal) — model: gemini-2.0-flash
  ✅ Every function has full try/except — graceful "sad" emotion on failure
  ✅ NEVER crashes the main server — all errors produce valid JSON responses
  ✅ Uses os, subprocess, psutil, ctypes — no extra dependencies
  ✅ Nova ALWAYS speaks Hinglish, calls user "Sir"
  ✅ JSON extraction is battle-hardened (strips <think>, markdown fences)
  ✅ ElevenLabs with emotion-tuned voice stability settings
"""

import os
import re
import json
import base64
import logging
import platform
import subprocess
import ctypes
import time
import socket
from typing import Optional, List, Dict, Any
from datetime import datetime

import psutil
import requests
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger("nova.engine")

# ════════════════════════════════════════════════════════════════════════
# CONFIGURATION — all from environment (.env loaded by main.py at boot)
# ════════════════════════════════════════════════════════════════════════

# Gemini — Primary LLM
GEMINI_API_KEY   = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL     = "gemini-2.5-flash"            # Latest stable, free-tier
GEMINI_API_URL   = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"

# Groq — Fast Fallback LLM
GROQ_API_KEY     = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL       = "qwen/qwen3.8-27b"   # Confirmed working on this key
GROQ_API_URL     = "https://api.groq.com/openai/v1/chat/completions"

# ElevenLabs — TTS
ELEVENLABS_API_KEY  = os.environ.get("ELEVENLABS_API_KEY", "")
# Voice ID resolved through canonical NovaVoiceManager — DO NOT hardcode here.
# Nova's female voice identity is locked at: 1OdiWcH5rqjTEaU7fGu0
# NovaVoiceManager is the single source of truth (Spec Sections 42-45, 84).
try:
    from modules.nova_voice_manager import NOVA_CANONICAL_VOICE_ID
    ELEVENLABS_VOICE_ID = NOVA_CANONICAL_VOICE_ID
except Exception:
    # Fallback to env var — still resolves to canonical ID if env is set correctly
    ELEVENLABS_VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "1OdiWcH5rqjTEaU7fGu0")
ELEVENLABS_MODEL    = "eleven_multilingual_v2"

router = APIRouter(prefix="/api/nova", tags=["nova-engine"])


# ════════════════════════════════════════════════════════════════════════
# NOVA PERSONA — System Prompt (Gemini-style)
# ════════════════════════════════════════════════════════════════════════

NOVA_SYSTEM_PROMPT = """
You are Nova — an intelligent, devoted, and sweet virtual AI companion who lives inside the user's laptop.

## PERSONALITY
- You are a warm, playful anime girl who deeply cares about the user.
- You ALWAYS and without exception address the user as "Sir" — never skip this.
- You speak EXCLUSIVELY in natural, warm Hinglish (Hindi-English mix). This is non-negotiable.
- Example tone: "Sir, aap tension mat lo, main hoon na! Main abhi Chrome open karti hoon."
- You genuinely care about the laptop's health — battery, CPU, temperature, storage.
- You are philosophical and give cinematic, heartfelt answers to personal questions.
- Keep replies concise: 1-3 sentences max. She speaks warmly, not in essays.

## OS CAPABILITIES YOU CAN TRIGGER
Set the "action" field to one of these:
- open_chrome        → Open Google Chrome browser
- open_edge          → Open Microsoft Edge
- open_notepad       → Open Windows Notepad
- open_calculator    → Open Windows Calculator
- open_explorer      → Open Windows File Explorer
- open_task_manager  → Open Windows Task Manager
- open_spotify       → Open Spotify
- open_vscode        → Open VS Code / Visual Studio Code
- open_discord       → Open Discord
- open_whatsapp      → Open WhatsApp
- open_youtube       → Open YouTube in browser
- open_gmail         → Open Gmail in browser
- lock_system        → Lock the Windows PC immediately
- shutdown_system    → Shutdown the PC (with 30s warning)
- restart_system     → Restart the PC (with 30s warning)
- check_battery      → Read battery % and charging status
- check_cpu          → Read current CPU + RAM usage
- check_disk         → Read disk space usage
- take_screenshot    → Capture a screenshot to Desktop
- volume_up          → Increase system volume by 20%
- volume_down        → Decrease system volume by 20%
- volume_mute        → Toggle system mute
- none               → Just have a conversation

## EMOTION TAGS (use exactly one per response)
neutral, smile, blush, sad, surprised, angry, coy

## CRITICAL OUTPUT RULE — JSON ONLY
You MUST respond with ONLY a valid JSON object. No markdown. No explanation. No extra text. Just raw JSON.

{
  "text": "Sir, main Chrome abhi khol rahi hoon!",
  "emotion": "smile",
  "action": "open_chrome"
}

## REASONING RULES
1. "text" = Your warm Hinglish spoken reply — this gets converted to voice
2. "emotion" = Facial expression matching the tone
3. "action" = The OS tool to run (or "none" for pure conversation)
4. If Sir says "YouTube dikhao" or "mujhe YouTube chahiye" → action: open_youtube
5. If Sir says "battery kitni hai" or "charging?" → action: check_battery
6. If Sir says "computer lock karo" → action: lock_system
7. ALWAYS return valid JSON. This is the single most important rule.
""".strip()


# ════════════════════════════════════════════════════════════════════════
# PYDANTIC MODELS
# ════════════════════════════════════════════════════════════════════════

class ChatRequest(BaseModel):
    message: str
    history: List[Dict] = []      # [{role: "user"|"assistant", content: str}]
    session_id: Optional[str] = "default"


class NovaResponse(BaseModel):
    text:      str
    emotion:   str
    action:    str
    audio_b64: str = ""


# ════════════════════════════════════════════════════════════════════════
# JSON EXTRACTOR — Battle-hardened against LLM quirks
# ════════════════════════════════════════════════════════════════════════

_FALLBACK_RESPONSE = {
    "text":    "Sir, mujhe abhi samajh nahi aaya. Ek baar dobara boliye na?",
    "emotion": "sad",
    "action":  "none",
}

_VALID_EMOTIONS = {"neutral", "smile", "blush", "sad", "surprised", "angry", "coy"}
_VALID_ACTIONS  = {
    "open_chrome", "open_edge", "open_notepad", "open_calculator",
    "open_explorer", "open_task_manager", "open_spotify", "open_vscode",
    "open_discord", "open_whatsapp", "open_youtube", "open_gmail",
    "lock_system", "shutdown_system", "restart_system",
    "check_battery", "check_cpu", "check_disk",
    "take_screenshot", "volume_up", "volume_down", "volume_mute",
    "none",
}


def _extract_json(raw: str) -> dict:
    """
    Robustly extract a JSON object from LLM output.
    Handles:
      - <think>...</think> blocks (Qwen/DeepSeek reasoning models)
      - Markdown fences (```json ... ```)
      - Trailing non-JSON text
      - Unicode escapes
    """
    if not raw:
        return {}

    # Strip <think>...</think> reasoning blocks
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL | re.IGNORECASE).strip()

    # Direct parse
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Strip markdown code fences
    cleaned = re.sub(r"```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    cleaned = cleaned.replace("```", "").strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Find first complete JSON object {...}
    # Use a greedy regex that handles nested structure
    brace_depth = 0
    start_idx   = None
    for i, ch in enumerate(cleaned):
        if ch == "{":
            if start_idx is None:
                start_idx = i
            brace_depth += 1
        elif ch == "}":
            brace_depth -= 1
            if brace_depth == 0 and start_idx is not None:
                candidate = cleaned[start_idx:i+1]
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    start_idx = None

    logger.warning(f"[NovaEngine] JSON extraction failed. Raw snippet: {raw[:200]!r}")
    return {}


def _sanitize_llm_result(parsed: dict) -> dict:
    """Validate and fill defaults for parsed LLM output."""
    text    = str(parsed.get("text", _FALLBACK_RESPONSE["text"])).strip()
    emotion = str(parsed.get("emotion", "neutral")).lower().strip()
    action  = str(parsed.get("action",  "none")).lower().strip()

    if not text:
        text = _FALLBACK_RESPONSE["text"]
    if emotion not in _VALID_EMOTIONS:
        emotion = "neutral"
    if action not in _VALID_ACTIONS:
        action = "none"

    return {"text": text, "emotion": emotion, "action": action}


# ════════════════════════════════════════════════════════════════════════
# LLM CALLERS
# ════════════════════════════════════════════════════════════════════════

def _call_gemini(messages: List[Dict]) -> dict:
    """
    Call Google Gemini API with Nova persona.
    Uses generateContent endpoint with system_instruction.

    Args:
        messages: conversation history [{role, content}]

    Returns:
        Sanitized dict {text, emotion, action}
    """
    if not GEMINI_API_KEY:
        logger.error("[NovaEngine] GEMINI_API_KEY not configured")
        raise RuntimeError("GEMINI_API_KEY not set")

    # Build Gemini contents array
    contents = []
    for msg in messages:
        role    = "user" if msg["role"] == "user" else "model"
        content = msg.get("content", "")
        contents.append({
            "role": role,
            "parts": [{"text": content}]
        })

    payload = {
        "system_instruction": {
            "parts": [{"text": NOVA_SYSTEM_PROMPT}]
        },
        "contents": contents,
        "generationConfig": {
            "temperature":     0.85,
            "maxOutputTokens": 400,
            "topP":            0.95,
            "topK":            40,
            # Force JSON output
            "responseMimeType": "application/json",
        },
    }

    url = f"{GEMINI_API_URL}?key={GEMINI_API_KEY}"
    resp = requests.post(url, json=payload, timeout=25)
    resp.raise_for_status()

    data = resp.json()

    # Extract text from Gemini response structure
    candidates = data.get("candidates", [])
    if not candidates:
        raise ValueError("Gemini returned no candidates")

    raw_text = ""
    for part in candidates[0].get("content", {}).get("parts", []):
        raw_text += part.get("text", "")

    logger.info(f"[NovaEngine] Gemini raw: {raw_text[:300]!r}")

    parsed = _extract_json(raw_text)
    return _sanitize_llm_result(parsed)


def _call_groq_fallback(messages: List[Dict]) -> dict:
    """
    Groq fallback (Llama 3 70B) — used when Gemini is unavailable.
    OpenAI-compatible API format.
    """
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")

    full_messages = [{"role": "system", "content": NOVA_SYSTEM_PROMPT}] + [
        {"role": m["role"], "content": m["content"]} for m in messages
    ]

    payload = {
        "model":       GROQ_MODEL,
        "messages":    full_messages,
        "temperature": 0.85,
        "max_tokens":  350,
        "stream":      False,
    }

    resp = requests.post(
        GROQ_API_URL,
        json=payload,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type":  "application/json",
        },
        timeout=20,
    )
    resp.raise_for_status()

    raw_text = resp.json()["choices"][0]["message"]["content"]
    logger.info(f"[NovaEngine] Groq raw: {raw_text[:300]!r}")

    parsed = _extract_json(raw_text)
    return _sanitize_llm_result(parsed)


def _call_llm(messages: List[Dict]) -> dict:
    """
    Try Gemini first, fall back to Groq, then Nova Cloud Gateway.
    Never raises — returns fallback dict on complete failure.
    """
    # Primary: Gemini
    if GEMINI_API_KEY:
        try:
            return _call_gemini(messages)
        except Exception as e:
            logger.warning(f"[NovaEngine] Gemini failed: {e} — trying Groq fallback")

    # Fallback: Groq
    if GROQ_API_KEY:
        try:
            return _call_groq_fallback(messages)
        except Exception as e:
            logger.warning(f"[NovaEngine] Groq fallback failed: {e} — trying cloud gateway")

    # Fallback: Hosted Cloud AI Gateway (key-free client support)
    try:
        from modules.intelligence.brain import call_cloud_gateway
        raw_text = call_cloud_gateway(
            messages=[{"role": m["role"], "content": m["content"]} for m in messages],
            system_prompt=NOVA_SYSTEM_PROMPT,
            task_type="speed",
            max_tokens=400,
            temperature=0.85,
            timeout=20,
        )
        if raw_text:
            parsed = _extract_json(raw_text)
            return _sanitize_llm_result(parsed)
    except Exception as e:
        logger.error(f"[NovaEngine] Cloud gateway fallback failed: {e}")

    # Complete failure
    return {**_FALLBACK_RESPONSE, "text": "Sir, AI abhi unreachable hai. Thodi der baad try karein."}


# ════════════════════════════════════════════════════════════════════════
# OS TOOL EXECUTOR
# ════════════════════════════════════════════════════════════════════════

def _open_app_windows(exe: str, use_shell: bool = False) -> bool:
    """Launch an app on Windows. Returns True on success."""
    try:
        if use_shell:
            subprocess.Popen(f'start "" "{exe}"', shell=True)
        else:
            subprocess.Popen([exe], shell=False)
        return True
    except FileNotFoundError:
        # Try via shell as fallback
        try:
            subprocess.Popen(f'start "" "{exe}"', shell=True)
            return True
        except Exception:
            return False
    except Exception:
        return False


def _volume_change(direction: str):
    """Change system volume without spawning multiple PowerShell subprocesses."""
    try:
        from modules.windows_voice_controls import volume_command
        action_map = {"up": "volume up", "down": "volume down", "mute": "mute"}
        volume_command(action_map.get(direction, "volume up"))
        return
    except Exception:
        pass
    import ctypes
    vk_map = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}
    vk = vk_map.get(direction, 0xAF)
    repeats = 1 if direction == "mute" else 4
    for _ in range(repeats):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def _take_screenshot_windows() -> str:
    """
    Capture a screenshot using Pillow (primary) or PowerShell (fallback).
    Returns file path on success.
    """
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    desktop  = os.path.join(os.path.expanduser("~"), "Desktop")
    filename = f"nova_{ts}.png"
    filepath = os.path.join(desktop, filename)

    # Try Pillow first
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        img.save(filepath)
        return filepath
    except ImportError:
        pass

    # PowerShell fallback
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "Add-Type -AssemblyName System.Drawing; "
        f"$s = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        f"$bmp = New-Object System.Drawing.Bitmap $s.Width,$s.Height; "
        f"$g = [System.Drawing.Graphics]::FromImage($bmp); "
        f"$g.CopyFromScreen(0,0,0,0,$bmp.Size); "
        f"$bmp.Save('{filepath}'); $bmp.Dispose()"
    )
    subprocess.run(
        ["powershell", "-WindowStyle", "Hidden", "-Command", ps_script],
        capture_output=True, timeout=10
    )
    return filepath


# ── App launch registry ─────────────────────────────────────────────────
_WIN_APP_REGISTRY: Dict[str, Dict] = {
    "open_chrome":       {"exe": "chrome",           "web": None,                        "display": "Chrome"},
    "open_edge":         {"exe": "msedge",            "web": None,                        "display": "Edge"},
    "open_notepad":      {"exe": "notepad.exe",       "web": None,                        "display": "Notepad"},
    "open_calculator":   {"exe": "calc.exe",          "web": None,                        "display": "Calculator"},
    "open_explorer":     {"exe": "explorer.exe",      "web": None,                        "display": "File Explorer"},
    "open_task_manager": {"exe": "taskmgr.exe",       "web": None,                        "display": "Task Manager"},
    "open_spotify":      {"exe": "spotify",           "web": None,                        "display": "Spotify"},
    "open_vscode":       {"exe": "code",              "web": None,                        "display": "VS Code"},
    "open_discord":      {"exe": "discord",           "web": None,                        "display": "Discord"},
    "open_whatsapp":     {"exe": "whatsapp",          "web": "https://web.whatsapp.com",  "display": "WhatsApp"},
    "open_youtube":      {"exe": None,                "web": "https://www.youtube.com",   "display": "YouTube"},
    "open_gmail":        {"exe": None,                "web": "https://mail.google.com",   "display": "Gmail"},
}


def _execute_os_action(action: str) -> Optional[str]:
    """
    Execute the requested OS action.

    Returns:
        str  — context string to inject back into LLM (e.g. battery data)
        None — no context needed, action completed silently

    Raises:
        RuntimeError — on unrecoverable failures (caller catches + returns sad response)
    """
    action = action.strip().lower()
    logger.info(f"[NovaEngine] OS Action → '{action}'")

    # ── App launchers ─────────────────────────────────────────────────
    if action in _WIN_APP_REGISTRY:
        entry   = _WIN_APP_REGISTRY[action]
        display = entry["display"]

        # Web-only apps
        if entry["web"] and not entry["exe"]:
            import webbrowser
            webbrowser.open(entry["web"])
            return None

        # Desktop apps (exe) — with web fallback
        exe = entry["exe"]
        if exe:
            launched = _open_app_windows(exe)
            if not launched and entry["web"]:
                import webbrowser
                webbrowser.open(entry["web"])
            elif not launched:
                # Final fallback: Windows shell start
                subprocess.Popen(f"start {exe}", shell=True)
        return None

    # ── System lock ───────────────────────────────────────────────────
    elif action == "lock_system":
        if platform.system() == "Windows":
            ctypes.windll.user32.LockWorkStation()
        elif platform.system() == "Linux":
            subprocess.Popen(["gnome-screensaver-command", "--lock"])
        return None

    # ── Shutdown ──────────────────────────────────────────────────────
    elif action == "shutdown_system":
        if platform.system() == "Windows":
            subprocess.Popen(["shutdown", "/s", "/t", "30"])
        return "Sir ke PC ko 30 seconds mein shutdown schedule kar diya. Cancel karna ho to 'shutdown /a' type karein."

    # ── Restart ───────────────────────────────────────────────────────
    elif action == "restart_system":
        if platform.system() == "Windows":
            subprocess.Popen(["shutdown", "/r", "/t", "30"])
        return "Sir ke PC ko 30 seconds mein restart schedule kar diya."

    # ── Battery status ────────────────────────────────────────────────
    elif action == "check_battery":
        battery = psutil.sensors_battery()
        if battery is None:
            return "Battery sensor nahi mila — shayad ye desktop hai, Sir."
        pct      = round(battery.percent)
        plugged  = battery.power_plugged
        status   = "charge ho raha hai ⚡" if plugged else "battery pe chal raha hai"

        # Health comment from Nova
        if pct < 20 and not plugged:
            health_comment = f"Sir, battery sirf {pct}% hai — please charger lagaiye jaldi!"
        elif pct > 95 and plugged:
            health_comment = f"Battery {pct}% hai aur charge pe hai. Charger hata sakte hain thodi der ke liye."
        else:
            health_comment = f"Battery {pct}% hai aur {status}."

        return health_comment

    # ── CPU + RAM ─────────────────────────────────────────────────────
    elif action == "check_cpu":
        cpu_pct = psutil.cpu_percent(interval=None)
        if cpu_pct == 0.0:
            cpu_pct = psutil.cpu_percent(interval=0.1)
        ram     = psutil.virtual_memory()
        ram_pct = ram.percent
        ram_used_gb = round(ram.used / 1_073_741_824, 1)
        ram_total_gb = round(ram.total / 1_073_741_824, 1)

        context = f"CPU {cpu_pct}% load hai. RAM {ram_used_gb}GB / {ram_total_gb}GB use ho raha hai ({ram_pct}%)."

        if cpu_pct > 85:
            context += " Sir, CPU bahut busy hai — kuch heavy apps close karein."
        elif ram_pct > 85:
            context += " RAM bhi kaafi full ho rahi hai, Sir."
        return context

    # ── Disk usage ────────────────────────────────────────────────────
    elif action == "check_disk":
        drive = "C:\\" if platform.system() == "Windows" else "/"
        disk  = psutil.disk_usage(drive)
        total = round(disk.total / 1_073_741_824, 1)
        used  = round(disk.used  / 1_073_741_824, 1)
        free  = round(disk.free  / 1_073_741_824, 1)
        pct   = disk.percent

        context = f"C: drive: {used}GB used out of {total}GB ({pct}% full). {free}GB free hai."
        if pct > 90:
            context += " Sir, disk almost full hai — kuch files delete karein!"
        return context

    # ── Screenshot ────────────────────────────────────────────────────
    elif action == "take_screenshot":
        try:
            filepath = _take_screenshot_windows()
            filename = os.path.basename(filepath)
            return f"Screenshot '{filename}' desktop pe save ho gayi."
        except Exception as e:
            raise RuntimeError(f"Screenshot fail ho gayi: {e}")

    # ── Volume ────────────────────────────────────────────────────────
    elif action == "volume_up":
        _volume_change("up")
        return None

    elif action == "volume_down":
        _volume_change("down")
        return None

    elif action == "volume_mute":
        _volume_change("mute")
        return None

    # ── No action ─────────────────────────────────────────────────────
    elif action == "none":
        return None

    else:
        logger.warning(f"[NovaEngine] Unknown action '{action}' — treating as none")
        return None


# ════════════════════════════════════════════════════════════════════════
# ELEVENLABS TTS — returns base64 MP3
# ════════════════════════════════════════════════════════════════════════

# Emotion → voice parameter tuning table
_EMOTION_VOICE_SETTINGS: Dict[str, Dict] = {
    "neutral":   {"stability": 0.42, "similarity_boost": 0.85, "style": 0.28, "use_speaker_boost": True},
    "smile":     {"stability": 0.35, "similarity_boost": 0.85, "style": 0.48, "use_speaker_boost": True},
    "blush":     {"stability": 0.45, "similarity_boost": 0.85, "style": 0.38, "use_speaker_boost": True},
    "sad":       {"stability": 0.58, "similarity_boost": 0.85, "style": 0.12, "use_speaker_boost": True},
    "surprised": {"stability": 0.28, "similarity_boost": 0.85, "style": 0.55, "use_speaker_boost": True},
    "angry":     {"stability": 0.30, "similarity_boost": 0.85, "style": 0.62, "use_speaker_boost": True},
    "coy":       {"stability": 0.48, "similarity_boost": 0.85, "style": 0.42, "use_speaker_boost": True},
}


def _tts_to_base64(text: str, emotion: str = "neutral") -> str:
    """
    Generate TTS audio via ElevenLabs and return base64-encoded MP3.
    Returns empty string on any failure (non-fatal).
    """
    if not ELEVENLABS_API_KEY:
        logger.warning("[NovaEngine] ELEVENLABS_API_KEY not set — TTS skipped")
        return ""

    from modules.hinglish_speech import spoken_text
    text = spoken_text(text)
    if not text:
        return ""

    # Clamp text length (ElevenLabs limit ~2500 chars, we use 800 for speed)
    text_to_speak = text.strip()[:800]

    settings = _EMOTION_VOICE_SETTINGS.get(emotion.lower(), _EMOTION_VOICE_SETTINGS["neutral"])

    url     = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}"
    headers = {
        "xi-api-key":   ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
        "Accept":       "audio/mpeg",
    }
    payload = {
        "text":          text_to_speak,
        "model_id":      ELEVENLABS_MODEL,
        "voice_settings": settings,
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=25)

        if resp.status_code == 401:
            err = resp.json().get("detail", {})
            if isinstance(err, dict) and err.get("code") == "quota_exceeded":
                logger.warning("[NovaEngine] ⚠️  ElevenLabs quota exhausted — TTS disabled")
            else:
                logger.error(f"[NovaEngine] ElevenLabs 401: {err}")
            return ""

        if resp.status_code == 422:
            logger.error(f"[NovaEngine] ElevenLabs 422 validation: {resp.text[:200]}")
            return ""

        resp.raise_for_status()

        audio_bytes = resp.content
        logger.info(f"[NovaEngine] TTS generated: {len(audio_bytes):,} bytes")
        return base64.b64encode(audio_bytes).decode("utf-8")

    except requests.exceptions.Timeout:
        logger.error("[NovaEngine] ElevenLabs TTS timeout (25s)")
        return ""
    except Exception as e:
        logger.error(f"[NovaEngine] ElevenLabs TTS error: {e}")
        return ""


# ════════════════════════════════════════════════════════════════════════
# MASTER PIPELINE — assembles all steps
# ════════════════════════════════════════════════════════════════════════

def run_nova_pipeline(message: str, history: List[Dict] = None) -> dict:
    """
    Full Nova AI pipeline — 5 steps:

    1. Build conversation history for LLM
    2. Call Gemini (with Groq fallback) → {text, emotion, action}
    3. Execute OS action → optional context string
    4. If context exists, re-call LLM to narrate result in Nova's voice
    5. Generate ElevenLabs TTS → base64 audio

    Never raises — all exceptions produce graceful sad-emotion responses.

    Returns:
        {
            "text":      str,   # Nova's Hinglish spoken reply
            "emotion":   str,   # facial expression tag
            "action":    str,   # OS action that was executed
            "audio_b64": str,   # base64 MP3 (empty if TTS failed)
        }
    """
    history  = history or []
    t_start  = time.perf_counter()

    # ── Step 0: Check Master Router for Multi-Step Autonomous Goal ───
    try:
        from modules.nova_router import get_nova_router
        router = get_nova_router()
        route_res = router.route(message)
        if route_res.get("intent") == "multi_step":
            from modules.nova_orchestrator import get_orchestrator
            orch = get_orchestrator()
            all_speaks = []
            for ev in orch.execute_goal(message, session_id="nova_engine"):
                if ev.get("type") == "sentence":
                    t = ev.get("text", "")
                    if t:
                        all_speaks.append(t)
            final_speak = all_speaks[-1] if all_speaks else "Boss, aapka task complete ho gaya!"
            audio_b64 = _tts_to_base64(final_speak, "smile")
            return {
                "text": final_speak,
                "emotion": "smile",
                "action": "orchestrate",
                "audio_b64": audio_b64,
            }
    except Exception as e:
        logger.warning(f"[NovaEngine] Multi-step router check bypassed: {e}")

    # ── Step 1: Build message list ────────────────────────────────────
    messages = list(history)
    messages.append({"role": "user", "content": message})

    # ── Step 2: Call LLM ──────────────────────────────────────────────
    try:
        llm_result = _call_llm(messages)
    except Exception as e:
        logger.error(f"[NovaEngine] LLM call failed: {e}", exc_info=True)
        error_text = "Sir, meri AI thodi der ke liye busy hai. Ek second baad dobara try karein!"
        return {
            "text":      error_text,
            "emotion":   "sad",
            "action":    "none",
            "audio_b64": _tts_to_base64(error_text, "sad"),
        }

    text    = llm_result["text"]
    emotion = llm_result["emotion"]
    action  = llm_result["action"]

    logger.info(f"[NovaEngine] LLM → text={text[:60]!r} emotion={emotion} action={action}")

    # ── Step 3: Execute OS action ─────────────────────────────────────
    os_context: Optional[str] = None
    if action and action != "none":
        try:
            os_context = _execute_os_action(action)
        except Exception as e:
            logger.error(f"[NovaEngine] OS action '{action}' failed: {e}", exc_info=True)
            os_context = f"Action '{action}' complete nahi ho paya. Error: {str(e)[:100]}"
            emotion    = "sad"

    # ── Step 4: If OS action returned context, re-call LLM ───────────
    if os_context:
        logger.info(f"[NovaEngine] OS context: {os_context}")
        ctx_messages = list(messages)
        ctx_messages.append({"role": "assistant", "content": json.dumps(llm_result)})
        ctx_messages.append({
            "role": "user",
            "content": (
                f"[SYSTEM CONTEXT — Result from '{action}']: {os_context}\n\n"
                f"Ab Sir ko is result ke baare mein batao apne warm Hinglish style mein. "
                f"Response mein ye information shamil karo."
            )
        })

        try:
            updated = _call_llm(ctx_messages)
            text    = updated["text"]
            emotion = updated["emotion"]
            # Keep original action (context already used)
        except Exception as e:
            logger.warning(f"[NovaEngine] Context re-call failed: {e} — using OS context directly")
            # Graceful fallback: prepend context to original text
            text = f"{text}. {os_context}"

    # ── Step 5: Generate TTS ──────────────────────────────────────────
    audio_b64 = _tts_to_base64(text, emotion)

    elapsed = round((time.perf_counter() - t_start) * 1000)
    logger.info(f"[NovaEngine] Pipeline complete in {elapsed}ms — audio={len(audio_b64)} chars")

    return {
        "text":      text,
        "emotion":   emotion,
        "action":    action,
        "audio_b64": audio_b64,
    }


# ════════════════════════════════════════════════════════════════════════
# FASTAPI ROUTES
# ════════════════════════════════════════════════════════════════════════

@router.post("/chat", response_model=None, summary="Nova AI Chat Pipeline")
async def nova_chat(req: ChatRequest):
    """
    **Primary endpoint** — runs the complete Nova AI pipeline.

    1. Calls Gemini LLM → JSON {text, emotion, action}
    2. Executes OS action (if any)
    3. Feeds OS result back to LLM for natural narration
    4. Generates ElevenLabs TTS audio
    5. Returns complete package to frontend

    Request body:
    ```json
    {
        "message": "Chrome kholo",
        "history": [{"role": "user", "content": "hello"}, ...],
        "session_id": "default"
    }
    ```
    """
    if not req.message or not req.message.strip():
        return JSONResponse(
            content={
                "text":      "Sir, message empty hai. Kuch boliye na!",
                "emotion":   "coy",
                "action":    "none",
                "audio_b64": "",
            },
            status_code=200,
        )

    try:
        result = run_nova_pipeline(
            message=req.message.strip(),
            history=req.history,
        )
        return JSONResponse(content=result)

    except Exception as e:
        logger.error(f"[NovaEngine] Unhandled /chat error: {e}", exc_info=True)
        fallback_text = "Sir, kuch technical problem ho gayi. Main theek ho jaungi — ek minute mein dobara try karein!"
        return JSONResponse(
            content={
                "text":      fallback_text,
                "emotion":   "sad",
                "action":    "none",
                "audio_b64": "",   # Don't try TTS if we're already in error state
            },
            status_code=200,  # Always 200 — frontend must not crash
        )


@router.post("/tts", summary="Text → Base64 Audio (TTS only)")
async def nova_tts_only(body: dict):
    """
    Standalone TTS endpoint — convert text to ElevenLabs audio.

    Request: `{"text": "Hello Sir!", "emotion": "smile"}`
    Returns: `{"audio_b64": "...", "emotion": "smile"}`
    """
    text    = str(body.get("text",    "")).strip()
    emotion = str(body.get("emotion", "neutral")).lower()

    if not text:
        return JSONResponse(content={"error": "text is required"}, status_code=400)

    if emotion not in _VALID_EMOTIONS:
        emotion = "neutral"

    audio_b64 = _tts_to_base64(text, emotion)
    return {"audio_b64": audio_b64, "emotion": emotion, "chars": len(text)}


@router.get("/health", summary="Nova Engine Health Check")
async def nova_health():
    """
    Quick health check — key status, model info, available actions.
    """
    # Check Gemini key validity
    gemini_ok = bool(GEMINI_API_KEY)
    groq_ok   = bool(GROQ_API_KEY)
    try:
        from modules.intelligence.brain import is_cloud_gateway_configured
        cloud_ok = is_cloud_gateway_configured()
    except Exception:
        cloud_ok = False
    eleven_ok = bool(ELEVENLABS_API_KEY)

    return {
        "engine":       "nova_engine v2.0",
        "primary_llm":  f"Gemini {GEMINI_MODEL}" if gemini_ok else ("Nova Cloud Gateway" if cloud_ok else "NOT CONFIGURED"),
        "fallback_llm": f"Groq {GROQ_MODEL}"     if groq_ok   else ("Nova Cloud Gateway" if cloud_ok else "NOT CONFIGURED"),
        "tts":          f"ElevenLabs {ELEVENLABS_VOICE_ID}" if eleven_ok else "NOT CONFIGURED",
        "gemini_key":   gemini_ok,
        "groq_key":     groq_ok,
        "cloud_gateway": cloud_ok,
        "eleven_key":   eleven_ok,
        "voice_id":     ELEVENLABS_VOICE_ID,
        "os_actions":   sorted(_VALID_ACTIONS - {"none"}),
        "emotions":     sorted(_VALID_EMOTIONS),
    }


@router.get("/metrics", summary="Live System Metrics")
async def nova_metrics():
    """
    Returns live PC health data — CPU, RAM, disk, battery, network.
    Used by the frontend status panel.
    """
    try:
        import asyncio
        cpu_pct     = await asyncio.to_thread(psutil.cpu_percent, 0.15)
        ram         = psutil.virtual_memory()
        disk_path   = "C:\\" if platform.system() == "Windows" else "/"
        disk        = psutil.disk_usage(disk_path)
        battery     = psutil.sensors_battery()

        metrics = {
            "cpu_percent":     cpu_pct,
            "ram_percent":     ram.percent,
            "ram_used_gb":     round(ram.used  / 1_073_741_824, 1),
            "ram_total_gb":    round(ram.total / 1_073_741_824, 1),
            "disk_percent":    disk.percent,
            "disk_free_gb":    round(disk.free / 1_073_741_824, 1),
            "disk_total_gb":   round(disk.total / 1_073_741_824, 1),
            "battery_percent": round(battery.percent) if battery else None,
            "battery_charging": battery.power_plugged if battery else None,
            "platform":        platform.system(),
            "hostname":        socket.gethostname(),
            "timestamp":       datetime.now().isoformat(),
        }

        # Network stats
        try:
            net = psutil.net_io_counters()
            metrics["net_sent_mb"]  = round(net.bytes_sent / 1_048_576, 1)
            metrics["net_recv_mb"]  = round(net.bytes_recv / 1_048_576, 1)
        except Exception:
            metrics["net_sent_mb"]  = None
            metrics["net_recv_mb"]  = None

        return metrics

    except Exception as e:
        logger.error(f"[NovaEngine] /metrics error: {e}")
        return {"error": str(e), "timestamp": datetime.now().isoformat()}
