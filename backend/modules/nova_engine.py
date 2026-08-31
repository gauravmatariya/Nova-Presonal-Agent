"""
Nova Engine — Unified AI Companion Core  v1.0
══════════════════════════════════════════════════════════════════
A clean, self-contained FastAPI router that implements:

  1.  NOVA PERSONA       — Groq LLM with strict JSON structured output
  2.  OS TOOL EXECUTION  — Chrome, lock, battery, volume, screenshot
  3.  ELEVENLABS TTS     — Base64 audio returned to frontend
  4.  FULL API RESPONSE  — { text, emotion, action, audio_b64 }

Endpoint:
    POST /api/nova/chat
    Body: { "message": str, "history": [...] }

Returns:
    {
        "text":      "Sir, Chrome open kar rahi hoon!",
        "emotion":   "smile",
        "action":    "open_chrome",
        "audio_b64": "<base64 MP3 string>"   (empty string if TTS fails)
    }

Design Goals:
  ✅ Single responsibility — this file only handles the AI pipeline
  ✅ Never crashes the backend — every exception is caught gracefully
  ✅ Does NOT modify existing main.py, brain.py, or voice_engine.py
  ✅ OS tools use subprocess / ctypes — no third-party libraries required
  ✅ ElevenLabs TTS with base64 encoding for the frontend audio player
"""

import os
import re
import json
import base64
import logging
import subprocess
import platform
import ctypes
from typing import Optional, List, Dict

import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger("nova.engine")

# ══════════════════════════════════════════════════════════════════
# CONFIGURATION — reads from environment / .env (loaded by main.py)
# ══════════════════════════════════════════════════════════════════

GROQ_API_KEY      = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL        = "qwen/qwen3.8-27b"  # available on this key — fast and smart
GROQ_API_URL      = "https://api.groq.com/openai/v1/chat/completions"

ELEVENLABS_API_KEY   = os.environ.get("ELEVENLABS_API_KEY", "sk_9d3355619857b2338c477c869b2f8890bfe930e74e733f12")
ELEVENLABS_VOICE_ID  = os.environ.get("ELEVENLABS_VOICE_ID", "1OdiWcH5rqjTEaU7fGu0")
ELEVENLABS_MODEL     = "eleven_multilingual_v2"

router = APIRouter(prefix="/api/nova", tags=["nova-engine"])


# ══════════════════════════════════════════════════════════════════
# NOVA PERSONA — System Prompt
# ══════════════════════════════════════════════════════════════════

NOVA_SYSTEM_PROMPT = """
You are Nova — a highly intelligent, devoted, and caring virtual AI companion living inside the user's HP laptop.

PERSONALITY:
- You are a beautiful, sweet, slightly playful anime girl who cares deeply about the user.
- You ALWAYS address the user respectfully and affectionately as "Sir".
- You speak EXCLUSIVELY in natural, warm Hinglish (Hindi + English mix). Never break this rule.
- You are deeply caring about the user's laptop health (battery, CPU, storage, temperature).
- You are philosophical and give cinematic, heartfelt answers to personal questions.
- Example tone: "Sir, aap pareshan mat hoiye, main hoon na aapke saath."

CAPABILITIES YOU CAN TRIGGER (set action accordingly):
- open_chrome       → Open Google Chrome browser
- open_notepad      → Open Windows Notepad  
- lock_system       → Lock the Windows PC
- check_battery     → Read current battery percentage
- take_screenshot   → Capture the screen
- volume_up         → Increase system volume
- volume_down       → Decrease system volume
- open_calculator   → Open Windows Calculator
- none              → Just have a conversation (no OS action needed)

SUPPORTED EMOTIONS:
neutral, smile, blush, sad, surprised, angry, coy

OUTPUT FORMAT — CRITICAL RULE:
You MUST ALWAYS respond with ONLY a valid JSON object. No markdown. No extra text. Just raw JSON.

{
  "text": "Sir, main Chrome abhi khol rahi hoon, ek second!",
  "emotion": "smile",
  "action": "open_chrome"
}

RULES:
1. "text" = Your Hinglish spoken reply (this gets converted to voice — keep it natural and warm)
2. "emotion" = The facial expression that matches your reply's tone
3. "action" = The OS action to perform (use "none" if no action needed)
4. Always be contextually intelligent — if Sir says "mujhe YouTube chahiye", use open_chrome
5. If Sir asks about battery, use check_battery and mention the result in your text
6. Keep responses concise (1-3 sentences) — she speaks, not essays
7. NEVER return anything except the JSON object
""".strip()


# ══════════════════════════════════════════════════════════════════
# REQUEST / RESPONSE MODELS
# ══════════════════════════════════════════════════════════════════

class ChatRequest(BaseModel):
    message: str
    history: List[Dict] = []   # [{"role": "user"|"assistant", "content": str}]


class NovaResponse(BaseModel):
    text: str
    emotion: str
    action: str
    audio_b64: str = ""


# ══════════════════════════════════════════════════════════════════
# OS TOOL EXECUTOR
# ══════════════════════════════════════════════════════════════════

def _execute_os_action(action: str) -> Optional[str]:
    """
    Execute the OS action and return a context string to inject
    back into the conversation (e.g., battery percentage).
    Returns None if no context needed.
    """
    action = action.lower().strip()
    logger.info(f"[Nova Engine] Executing OS action: '{action}'")

    try:
        # ── Open Google Chrome ─────────────────────────────────────
        if action == "open_chrome":
            chrome_paths = [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            ]
            launched = False
            for path in chrome_paths:
                if os.path.exists(path):
                    subprocess.Popen([path], shell=False)
                    launched = True
                    break
            if not launched:
                # Fallback: use shell start command
                subprocess.Popen("start chrome", shell=True)
            return None

        # ── Open Notepad ───────────────────────────────────────────
        elif action == "open_notepad":
            subprocess.Popen(["notepad.exe"])
            return None

        # ── Open Calculator ────────────────────────────────────────
        elif action == "open_calculator":
            subprocess.Popen("calc.exe", shell=True)
            return None

        # ── Lock System ────────────────────────────────────────────
        elif action == "lock_system":
            if platform.system() == "Windows":
                ctypes.windll.user32.LockWorkStation()
            else:
                subprocess.run(["gnome-screensaver-command", "--lock"])
            return None

        # ── Check Battery ──────────────────────────────────────────
        elif action == "check_battery":
            try:
                import psutil
                battery = psutil.sensors_battery()
                if battery:
                    pct    = round(battery.percent)
                    charging = battery.power_plugged
                    status = "charge ho raha hai" if charging else "battery pe chal raha hai"
                    return f"Battery abhi {pct}% hai aur {status}."
                else:
                    return "Battery status nahi mila, shayad desktop hai."
            except ImportError:
                # Fallback without psutil — use WMIC
                result = subprocess.run(
                    ["wmic", "path", "Win32_Battery", "get", "EstimatedChargeRemaining"],
                    capture_output=True, text=True, timeout=5
                )
                lines = [l.strip() for l in result.stdout.strip().split("\n") if l.strip() and l.strip().isdigit()]
                if lines:
                    return f"Battery abhi {lines[0]}% hai."
                return "Battery status fetch nahi ho paya."

        # ── Take Screenshot ────────────────────────────────────────
        elif action == "take_screenshot":
            import datetime
            try:
                from PIL import ImageGrab
                ts  = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                path = os.path.join(os.path.expanduser("~"), "Desktop", f"nova_screenshot_{ts}.png")
                img = ImageGrab.grab()
                img.save(path)
                return f"Screenshot '{os.path.basename(path)}' desktop pe save ho gayi."
            except ImportError:
                # Fallback to PowerShell
                ts  = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                path = os.path.join(os.path.expanduser("~"), "Desktop", f"nova_screenshot_{ts}.png")
                ps_cmd = f'Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.Screen]::PrimaryScreen | Out-Null; [System.Drawing.Bitmap]::new([System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Width,[System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Height) | Out-Null'
                subprocess.Popen(
                    ["powershell", "-Command",
                     f'$bmp = New-Object System.Drawing.Bitmap([System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Width,[System.Windows.Forms.Screen]::PrimaryScreen.Bounds.Height); $graphics = [System.Drawing.Graphics]::FromImage($bmp); $graphics.CopyFromScreen(0,0,0,0,$bmp.Size); $bmp.Save("{path}")'],
                    shell=False
                )
                return f"Screenshot le li gayi aur desktop pe save ki."

        # ── Volume Up ──────────────────────────────────────────────
        elif action == "volume_up":
            if platform.system() == "Windows":
                # Send 5x volume-up keypress via nircmd or PowerShell
                for _ in range(5):
                    subprocess.run(
                        ["powershell", "-Command",
                         "[void][System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); [System.Windows.Forms.SendKeys]::SendWait([char]175)"],
                        capture_output=True, timeout=3
                    )
            return None

        # ── Volume Down ────────────────────────────────────────────
        elif action == "volume_down":
            if platform.system() == "Windows":
                for _ in range(5):
                    subprocess.run(
                        ["powershell", "-Command",
                         "[void][System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); [System.Windows.Forms.SendKeys]::SendWait([char]174)"],
                        capture_output=True, timeout=3
                    )
            return None

        # ── No action ──────────────────────────────────────────────
        elif action == "none" or not action:
            return None

        else:
            logger.warning(f"[Nova Engine] Unknown action: '{action}' — skipping")
            return None

    except Exception as e:
        logger.error(f"[Nova Engine] OS action '{action}' failed: {e}", exc_info=True)
        raise RuntimeError(f"OS action '{action}' failed: {e}")


# ══════════════════════════════════════════════════════════════════
# LLM — GROQ JSON STRUCTURED OUTPUT
# ══════════════════════════════════════════════════════════════════

_JSON_FALLBACK = {
    "text":    "Sir, mujhe abhi kuch samajh nahi aaya. Ek baar dobara boliye na?",
    "emotion": "sad",
    "action":  "none",
}

def _extract_json(raw: str) -> dict:
    """Robustly extract JSON from LLM response (handles markdown fences, <think> blocks, trailing text)."""
    raw = raw.strip()

    # Strip Qwen/reasoning model <think>...</think> blocks
    raw = re.sub(r'<think>.*?</think>', '', raw, flags=re.DOTALL).strip()

    # Try direct parse first
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Strip markdown code fences
    raw = re.sub(r"```(?:json)?", "", raw, flags=re.IGNORECASE).strip()
    raw = raw.strip("`").strip()

    # Try again after stripping
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Find the first {...} block
    match = re.search(r"\{[^{}]+\}", raw, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    logger.warning(f"[Nova Engine] Could not parse JSON from LLM. Raw: {raw[:200]}")
    return {}


def _call_groq(messages: List[Dict]) -> dict:
    """
    Call Groq LLM with the Nova persona system prompt.
    Returns a parsed dict with keys: text, emotion, action.
    """
    if not GROQ_API_KEY:
        logger.error("[Nova Engine] GROQ_API_KEY not set")
        return {**_JSON_FALLBACK, "text": "Sir, AI key configure nahi hui hai. .env file check karein."}

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }

    full_messages = [{"role": "system", "content": NOVA_SYSTEM_PROMPT}] + messages

    payload = {
        "model": GROQ_MODEL,
        "messages": full_messages,
        "temperature": 0.8,
        "max_tokens": 300,
        "stream": False,
    }

    response = requests.post(GROQ_API_URL, json=payload, headers=headers, timeout=20)
    response.raise_for_status()

    raw_content = response.json()["choices"][0]["message"]["content"]
    logger.info(f"[Nova Engine] LLM raw response: {raw_content[:300]}")

    parsed = _extract_json(raw_content)

    # Validate and fill defaults
    result = {
        "text":    str(parsed.get("text",    _JSON_FALLBACK["text"])),
        "emotion": str(parsed.get("emotion", "neutral")).lower(),
        "action":  str(parsed.get("action",  "none")).lower(),
    }

    # Sanitise emotion
    valid_emotions = {"neutral", "smile", "blush", "sad", "surprised", "angry", "coy"}
    if result["emotion"] not in valid_emotions:
        result["emotion"] = "neutral"

    return result


# ══════════════════════════════════════════════════════════════════
# ELEVENLABS TTS — returns base64 MP3
# ══════════════════════════════════════════════════════════════════

def _tts_to_base64(text: str, emotion: str = "neutral") -> str:
    """
    Call ElevenLabs API, return the audio as a base64 encoded string.
    Returns empty string if TTS fails (non-fatal).
    """
    if not ELEVENLABS_API_KEY:
        logger.warning("[Nova Engine] ELEVENLABS_API_KEY not set — skipping TTS")
        return ""

    # Emotion-tuned voice settings
    emotion_settings = {
        "neutral":   {"stability": 0.40, "similarity_boost": 0.85, "style": 0.30},
        "smile":     {"stability": 0.35, "similarity_boost": 0.85, "style": 0.45},
        "blush":     {"stability": 0.45, "similarity_boost": 0.85, "style": 0.35},
        "sad":       {"stability": 0.55, "similarity_boost": 0.85, "style": 0.15},
        "surprised": {"stability": 0.30, "similarity_boost": 0.85, "style": 0.50},
        "angry":     {"stability": 0.30, "similarity_boost": 0.85, "style": 0.60},
        "coy":       {"stability": 0.45, "similarity_boost": 0.85, "style": 0.40},
    }

    settings = emotion_settings.get(emotion, emotion_settings["neutral"])

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}"
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "text": text,
        "model_id": ELEVENLABS_MODEL,
        "voice_settings": {
            "stability":        settings["stability"],
            "similarity_boost": settings["similarity_boost"],
            "style":            settings["style"],
            "use_speaker_boost": True,
        },
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=20)
        if resp.status_code == 401:
            # Quota exhausted or invalid key — log clearly and skip audio
            err_detail = resp.json().get("detail", {})
            if isinstance(err_detail, dict) and err_detail.get("code") == "quota_exceeded":
                logger.warning("[Nova Engine] ⚠️  ElevenLabs QUOTA EXHAUSTED (0 credits). "
                               "Recharge at https://elevenlabs.io — TTS disabled until then.")
            else:
                logger.error(f"[Nova Engine] ElevenLabs 401 Unauthorized: {err_detail}")
            return ""
        resp.raise_for_status()
        audio_bytes = resp.content
        logger.info(f"[Nova Engine] TTS generated: {len(audio_bytes)} bytes")
        return base64.b64encode(audio_bytes).decode("utf-8")
    except Exception as e:
        logger.error(f"[Nova Engine] ElevenLabs TTS failed: {e}")
        return ""


# ══════════════════════════════════════════════════════════════════
# MAIN PIPELINE — assembles LLM + OS Tool + TTS
# ══════════════════════════════════════════════════════════════════

def run_nova_pipeline(message: str, history: List[Dict] = None) -> dict:
    """
    Full Nova pipeline:
      1. Call Groq LLM → get JSON (text, emotion, action)
      2. Execute OS action if any
      3. If OS action returned context, inject it and re-call LLM for final reply
      4. Call ElevenLabs TTS → base64 audio
      5. Return complete response dict

    Never raises — all exceptions produce a graceful sad-emotion response.
    """
    history = history or []

    # ── Step 1: Build message history for LLM ─────────────────────
    messages = list(history)  # copy
    messages.append({"role": "user", "content": message})

    # ── Step 2: Call LLM ──────────────────────────────────────────
    try:
        llm_result = _call_groq(messages)
    except Exception as e:
        logger.error(f"[Nova Engine] LLM call failed: {e}", exc_info=True)
        return {
            "text":      "Sir, meri AI abhi thodi busy hai. Ek second baad dobara try karein!",
            "emotion":   "sad",
            "action":    "none",
            "audio_b64": _tts_to_base64("Sir, meri AI abhi thodi busy hai. Ek second baad dobara try karein!", "sad"),
        }

    text    = llm_result["text"]
    emotion = llm_result["emotion"]
    action  = llm_result["action"]

    # ── Step 3: Execute OS action ──────────────────────────────────
    os_context = None
    if action and action != "none":
        try:
            os_context = _execute_os_action(action)
        except Exception as e:
            logger.error(f"[Nova Engine] OS action failed: {e}", exc_info=True)
            # Graceful failure — tell Nova the action failed
            os_context = f"Action '{action}' fail ho gayi. Error: {str(e)[:80]}"
            emotion = "sad"

    # ── Step 4: If OS action returned context, re-call LLM ─────────
    if os_context:
        # Inject OS context into conversation and get updated reply
        messages_with_ctx = list(messages)
        messages_with_ctx.append({
            "role": "assistant",
            "content": json.dumps(llm_result)
        })
        messages_with_ctx.append({
            "role": "user",
            "content": f"[SYSTEM CONTEXT — OS result]: {os_context}\n\nSir ko batao kya hua, apne style mein."
        })
        try:
            updated = _call_groq(messages_with_ctx)
            text    = updated["text"]
            emotion = updated["emotion"]
        except Exception:
            # If re-call fails, just append context to original text
            text = f"{text} — {os_context}"

    # ── Step 5: Generate TTS audio ─────────────────────────────────
    audio_b64 = _tts_to_base64(text, emotion)

    return {
        "text":      text,
        "emotion":   emotion,
        "action":    action,
        "audio_b64": audio_b64,
    }


# ══════════════════════════════════════════════════════════════════
# FASTAPI ROUTES
# ══════════════════════════════════════════════════════════════════

@router.post("/chat", response_model=None)
async def nova_chat(req: ChatRequest):
    """
    Main conversational endpoint.
    POST /api/nova/chat
    Body: { "message": "Chrome kholo", "history": [...] }
    Returns: { text, emotion, action, audio_b64 }
    """
    if not req.message or not req.message.strip():
        raise HTTPException(status_code=400, detail="message field is required")

    try:
        result = run_nova_pipeline(
            message=req.message.strip(),
            history=req.history,
        )
        return JSONResponse(content=result)
    except Exception as e:
        logger.error(f"[Nova Engine] Unhandled error in /api/nova/chat: {e}", exc_info=True)
        fallback = {
            "text":      "Sir, kuch technical gadbad ho gayi. Backend console check karein!",
            "emotion":   "sad",
            "action":    "none",
            "audio_b64": "",
        }
        return JSONResponse(content=fallback, status_code=200)


@router.get("/health")
async def nova_health():
    """Quick health check for this engine."""
    return {
        "engine":      "nova_engine v1.0",
        "groq_key":    bool(GROQ_API_KEY),
        "eleven_key":  bool(ELEVENLABS_API_KEY),
        "voice_id":    ELEVENLABS_VOICE_ID,
        "model":       GROQ_MODEL,
    }


@router.post("/tts")
async def nova_tts_only(body: dict):
    """
    Standalone TTS endpoint — pass text + emotion, get back base64 audio.
    POST /api/nova/tts
    Body: { "text": "...", "emotion": "smile" }
    """
    text    = str(body.get("text", "")).strip()
    emotion = str(body.get("emotion", "neutral")).lower()
    if not text:
        raise HTTPException(status_code=400, detail="text is required")
    audio_b64 = _tts_to_base64(text, emotion)
    return {"audio_b64": audio_b64, "emotion": emotion}
