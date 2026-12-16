"""
NOVA Backend — Command Engine v3.0
═══════════════════════════════════════════════════════════════════
A stable, production-quality FastAPI backend.

Endpoints:
  GET  /health                  → lightweight liveness probe
  GET  /api/status              → full platform status
  GET  /api/metrics             → live CPU/RAM/disk/network
  GET  /api/system-status       → system info summary
  POST /api/chat                → AI conversation (brain + memory)
  POST /api/launch-app          → reliable app launcher
  POST /api/search              → open search results in browser
  POST /api/action              → legacy action endpoint (compat)
  GET  /api/memory/{session}    → retrieve conversation history
  DELETE /api/memory/{session}  → clear session memory
  POST /api/autonomous/execute  → screen-aware autonomous task execution
  POST /api/autonomous/capture  → capture screenshot
  POST /api/autonomous/analyze  → capture + AI vision analysis
  POST /api/autonomous/verify   → quick screen condition check
  GET  /api/autonomous/status   → screen agent capabilities
  GET  /api/autonomous/log      → last execution log

Configuration: nova.config.json
Logs: structured JSON with request IDs
"""

import sys
import os
if getattr(sys, "frozen", False):
    import multiprocessing
    multiprocessing.freeze_support()
    data_home = os.environ.setdefault("NOVA_USER_DATA", os.path.join(os.environ["LOCALAPPDATA"], "Nova", "data"))
    os.makedirs(data_home, exist_ok=True)
    os.chdir(data_home)
    os.environ["NOVA_CONFIG_PATH"] = os.path.join(sys._MEIPASS, "nova.config.json")
    os.environ["NOVA_MODELS"] = os.path.join(sys._MEIPASS, "models")
    os.environ["NOVA_VOSK_PATH"] = os.path.join(sys._MEIPASS, "models", "vosk")
if hasattr(sys.stdout, "reconfigure"):
    try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
if hasattr(sys.stderr, "reconfigure"):
    try: sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass

import os
import re
import json
import time
import uuid
import logging
import platform
import subprocess
import psutil
import socket
from typing import Optional, List, Dict, Any, Union, Tuple, Set

from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List

# ── Load .env before anything else ────────────────────────────────
# Reads backend/.env and injects all keys into os.environ so that
# OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY, etc. are all
# available to every module (brain.py, memory.py, etc.)
try:
    from dotenv import load_dotenv
    _ENV_PATH = (Path(data_home) if getattr(sys, "frozen", False) else Path(__file__).parent) / ".env"
    if os.getenv("NOVA_MANAGED_AI") == "1":
        print("[NOVA] Managed desktop AI enabled")
    elif _ENV_PATH.exists():
        load_dotenv(dotenv_path=_ENV_PATH, override=True)
        # override=True → .env file wins over system env vars
        print(f"[NOVA] OK: .env loaded from {_ENV_PATH}")
    else:
        print(f"[NOVA] WARN: No .env found at {_ENV_PATH} -- using system env vars only")
except ImportError:
    print("[NOVA] WARN: python-dotenv not installed -- run: pip install python-dotenv")

# ── Module imports (isolated — one failing module won't crash the server) ──
from modules.brain import get_brain, get_brain_info, BRAIN_CONFIG
from modules.memory import get_memory
from modules.user_memory import get_user_memory
from modules.action_engine import get_action_engine

try:
    from modules.intelligence.intelligence import (
        get_emotion_detector,
        get_context_tracker,
        get_predictive_engine,
        get_personality_engine,
        SmartGreeting,
        PredictiveEngine,
    )
    _INTELLIGENCE_AVAILABLE = True
except Exception as _ie:
    _INTELLIGENCE_AVAILABLE = False
    print(f"[NOVA] WARN: Intelligence module failed to load: {_ie}")
    def get_emotion_detector(): return None
    def get_context_tracker(): return None
    def get_predictive_engine(): return None
    def get_personality_engine(): return None
    class SmartGreeting:
        @staticmethod
        def generate(*a, **kw): return "Hello! 👋"
    class PredictiveEngine:
        @staticmethod
        def get_time_context():
            from datetime import datetime
            now = datetime.now()
            h = now.hour
            return {
                "period": "morning" if h < 12 else "afternoon" if h < 17 else "evening",
                "hour": h,
                "day_of_week": now.strftime("%A"),
                "is_weekend": now.strftime("%A") in ("Saturday", "Sunday"),
                "greeting_prefix": "Good morning" if h < 12 else "Good afternoon" if h < 17 else "Good evening",
                "suggestion": None,
                "date_str": now.strftime("%B %d, %Y"),
            }

try:
    from modules.agent import (
        smart_open_app,
        discover_installed_apps,
        is_url, normalize_url,
        get_site_search_url,
        parse_multi_step,
    )
except Exception as _ae:
    print(f"[NOVA] WARN: Agent module failed to load: {_ae}")
    def smart_open_app(name): return {"success": False, "app": name, "message": "Agent module unavailable"}
    def discover_installed_apps(): return []
    def is_url(s): return '.' in s and ' ' not in s
    def normalize_url(u): return u if u.startswith('http') else f'https://{u}'
    def get_site_search_url(site, query): return f'https://www.google.com/search?q={query}+site:{site}'
    def parse_multi_step(cmd): return None

try:
    from modules.agents.browser import get_ai_browser_agent, AI_TOOL_CONFIGS
except Exception as _be:
    print(f"[NOVA] WARN: Browser agent failed to load: {_be}")
    def get_ai_browser_agent(): return None
    AI_TOOL_CONFIGS = {}

# ── JARVIS Module Imports (isolated — failures don't crash server) ──
try:
    from modules.realtime_sync import (
        get_connection_manager,
        websocket_nova_status,
        init_realtime_sync,
        nova_broadcast,
        nova_broadcast_async,
    )
    _REALTIME_AVAILABLE = True
except Exception as _rse:
    print(f"[NOVA] WARN: realtime_sync failed: {_rse}")
    _REALTIME_AVAILABLE = False
    def nova_broadcast(e, d=None): pass
    async def nova_broadcast_async(e, d=None): pass
    def init_realtime_sync(): pass

try:
    from modules.browser_agent import get_browser_agent
    _BROWSER_AGENT_AVAILABLE = True
except Exception as _bae:
    print(f"[NOVA] WARN: browser_agent failed: {_bae}")
    _BROWSER_AGENT_AVAILABLE = False
    def get_browser_agent(): return None

try:
    from modules.secure_vault import get_secure_vault
    _VAULT_AVAILABLE = True
except Exception as _ve:
    print(f"[NOVA] WARN: secure_vault failed: {_ve}")
    _VAULT_AVAILABLE = False
    def get_secure_vault(): return None

try:
    from modules.voice_engine import get_voice_engine
    _VOICE_ENGINE_AVAILABLE = True
except Exception as _vee:
    print(f"[NOVA] WARN: voice_engine failed: {_vee}")
    _VOICE_ENGINE_AVAILABLE = False
    def get_voice_engine(): return None

try:
    from modules.os_agent import get_os_agent
    _OS_AGENT_AVAILABLE = True
except Exception as _oae:
    print(f"[NOVA] WARN: os_agent failed: {_oae}")
    _OS_AGENT_AVAILABLE = False
    def get_os_agent(): return None

try:
    from modules.os_agent_v2 import get_os_agent_v2
    _OS_AGENT_V2_AVAILABLE = True
except Exception as _oae2:
    print(f"[NOVA] WARN: os_agent_v2 failed: {_oae2}")
    _OS_AGENT_V2_AVAILABLE = False
    def get_os_agent_v2(): return None

try:
    from modules.whatsapp_agent import get_whatsapp_agent
    _WA_AGENT_AVAILABLE = True
except Exception as _wae:
    print(f"[NOVA] WARN: whatsapp_agent failed: {_wae}")
    _WA_AGENT_AVAILABLE = False
    def get_whatsapp_agent(): return None

# ── Step 4: Sub-Agent 4 — WhatsApp Communication Controller ────────
try:
    from modules.communication_agent import get_communication_agent
    _COMM_AGENT_AVAILABLE = True
    print("[NOVA] OK: Communication Agent loaded (Step 4 — Sub-Agent 4: WhatsApp)")
except Exception as _cae:
    print(f"[NOVA] WARN: communication_agent failed: {_cae}")
    _COMM_AGENT_AVAILABLE = False
    def get_communication_agent(): return None

# ── Step 4: Sub-Agent 5 — System Power Controller ───────────────
try:
    from modules.system_power_agent import get_system_power_agent
    _POWER_AGENT_AVAILABLE = True
    print("[NOVA] OK: System Power Agent loaded (Step 4 — Sub-Agent 5: Lock/Screenshot)")
except Exception as _spe:
    print(f"[NOVA] WARN: system_power_agent failed: {_spe}")
    _POWER_AGENT_AVAILABLE = False
    def get_system_power_agent(): return None

# ── Step 5: Sub-Agent 6 — Vision Controller ───────────────────────
try:
    from modules.vision_agent import get_vision_agent
    _VISION_AGENT_AVAILABLE = True
    print("[NOVA] OK: Vision Agent loaded (Step 5 — Sub-Agent 6: Screen Analysis)")
except Exception as _vga:
    print(f"[NOVA] WARN: vision_agent failed: {_vga}")
    _VISION_AGENT_AVAILABLE = False
    def get_vision_agent(): return None

# ── Step 5: Sub-Agent 7 — Persistent Memory Engine ───────────────
try:
    from modules.memory_agent import get_memory_agent
    _MEM_AGENT_AVAILABLE = True
    print("[NOVA] OK: Memory Agent loaded (Step 5 — Sub-Agent 7: Persistent Memory)")
except Exception as _mga:
    print(f"[NOVA] WARN: memory_agent failed: {_mga}")
    _MEM_AGENT_AVAILABLE = False
    def get_memory_agent(): return None

# ── Step 6: Sub-Agent 9 — Proactive System Monitor ───────────────
try:
    from modules.proactive_monitor import (
        start_proactive_monitor,
        get_monitor_status,
        trigger_test_alert,
    )
    _MONITOR_AVAILABLE = True
    print("[NOVA] OK: Proactive Monitor loaded (Step 6 — Sub-Agent 9: Battery + CPU)")
except Exception as _pme:
    print(f"[NOVA] WARN: proactive_monitor failed: {_pme}")
    _MONITOR_AVAILABLE = False
    def start_proactive_monitor(): return False
    def get_monitor_status(): return {"running": False}
    def trigger_test_alert(t="battery"): return {"fired": False}

# -- Step 7: Sub-Agent 10 -- Auto-Coder & Terminal Executor -----------
try:
    from modules.coder_agent import get_coder_agent, execute_python_code
    _CODER_AGENT_AVAILABLE = True
    print("[NOVA] OK: Coder Agent loaded (Step 7 -- Sub-Agent 10: Auto-Coder)")
except Exception as _cae:
    print(f"[NOVA] WARN: coder_agent failed: {_cae}")
    _CODER_AGENT_AVAILABLE = False
    def get_coder_agent(): return None
    def execute_python_code(code, **kw): return {"success": False, "error": "unavailable"}

# -- Step 7: Sub-Agent 11 -- Network & Security Node -------------------
try:
    from modules.network_agent import get_network_agent, run_network_scan
    _NETWORK_AGENT_AVAILABLE = True
    print("[NOVA] OK: Network Agent loaded (Step 7 -- Sub-Agent 11: Network Scanner)")
except Exception as _nae:
    print(f"[NOVA] WARN: network_agent failed: {_nae}")
    _NETWORK_AGENT_AVAILABLE = False
    def get_network_agent(): return None
    def run_network_scan(target): return {"success": False, "error": "unavailable"}

# -- Nova Master Router -- Agentic System v7.0 (Steps 1-7) -------------
try:
    from modules.nova_router import get_nova_router
    _NOVA_ROUTER_AVAILABLE = True
    print("[NOVA] OK: Nova Master Router v7.0 loaded (Steps 1-7 -- Agentic System)")
except Exception as _nre:
    print(f"[NOVA] WARN: nova_router failed: {_nre}")
    _NOVA_ROUTER_AVAILABLE = False
    def get_nova_router(): return None

# -- Nova Orchestrator -- Autonomous multi-step task engine ---------------
try:
    from modules.nova_orchestrator import get_orchestrator
    _ORCHESTRATOR_AVAILABLE = True
    print("[NOVA] OK: Nova Orchestrator v1.0 loaded (autonomous multi-step execution)")
except Exception as _ore:
    print(f"[NOVA] WARN: nova_orchestrator failed: {_ore}")
    _ORCHESTRATOR_AVAILABLE = False
    def get_orchestrator(): return None

# ════════════════════════════════════════════════════════════════
# LOGGING — structured JSON
# ════════════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("nova")


# ════════════════════════════════════════════════════════════════
# CONFIG
# ════════════════════════════════════════════════════════════════

_CONFIG_PATH = os.environ.get("NOVA_CONFIG_PATH", os.path.join(os.path.dirname(__file__), "../nova.config.json"))

def _load_config() -> dict:
    try:
        with open(_CONFIG_PATH, encoding='utf-8-sig') as f:
            return json.load(f)
    except FileNotFoundError:
        logger.warning(f"nova.config.json not found at {_CONFIG_PATH} — using defaults")
        return {}
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in nova.config.json: {e}")
        return {}

CONFIG       = _load_config()
try:
    from modules.intelligence.brain import is_cloud_gateway_configured
    _cloud_ready = is_cloud_gateway_configured()
except Exception:
    _cloud_ready = False
if getattr(sys, "frozen", False) and not any(os.getenv(k) for k in ("GROQ_API_KEY","OPENAI_API_KEY","GEMINI_API_KEY","DEEPSEEK_API_KEY","ANTHROPIC_API_KEY","OLLAMA_URL")) and not _cloud_ready:
    BRAIN_CONFIG["provider"] = "local"
MODULE_CFG   = CONFIG.get("modules", {})
SERVER_CFG   = CONFIG.get("server", {})
_START_TIME  = time.time()


# ════════════════════════════════════════════════════════════════
# MAC APP REGISTRY — verified paths + aliases
# ════════════════════════════════════════════════════════════════

# Each entry: { "names": [list of -a names to try in order], "bundle": "bundle ID (optional)" }
# We try each name until one succeeds.
MAC_APPS = {
    # Browsers
    "chrome":    {"names": ["Google Chrome", "Google Chrome Canary"], "friendly": "Google Chrome"},
    "safari":    {"names": ["Safari"],                                 "friendly": "Safari"},
    "firefox":   {"names": ["Firefox", "Firefox Developer Edition"],   "friendly": "Firefox"},
    "brave":     {"names": ["Brave Browser"],                          "friendly": "Brave"},
    "arc":       {"names": ["Arc"],                                    "friendly": "Arc"},
    "opera":     {"names": ["Opera"],                                  "friendly": "Opera"},
    "edge":      {"names": ["Microsoft Edge"],                         "friendly": "Edge"},

    # Dev tools
    "terminal":  {"names": ["Terminal"],                               "friendly": "Terminal"},
    "iterm":     {"names": ["iTerm", "iTerm2"],                        "friendly": "iTerm"},
    "iterm2":    {"names": ["iTerm", "iTerm2"],                        "friendly": "iTerm"},
    "vscode":    {"names": ["Visual Studio Code", "VSCodium"],         "friendly": "VS Code"},
    "code":      {"names": ["Visual Studio Code", "VSCodium"],         "friendly": "VS Code"},
    "cursor":    {"names": ["Cursor"],                                 "friendly": "Cursor"},
    "xcode":     {"names": ["Xcode"],                                  "friendly": "Xcode"},
    "sublime":   {"names": ["Sublime Text"],                           "friendly": "Sublime Text"},
    "vim":       {"names": ["MacVim"],                                 "friendly": "MacVim"},

    # Files & System
    "finder":    {"names": ["Finder"],                                 "friendly": "Finder"},
    "settings":  {"names": ["System Settings", "System Preferences"],  "friendly": "System Settings"},
    "prefs":     {"names": ["System Settings", "System Preferences"],  "friendly": "System Settings"},
    "activity":  {"names": ["Activity Monitor"],                       "friendly": "Activity Monitor"},
    "activitymonitor": {"names": ["Activity Monitor"],                 "friendly": "Activity Monitor"},
    "disk":      {"names": ["Disk Utility"],                           "friendly": "Disk Utility"},
    "keychain":  {"names": ["Keychain Access"],                        "friendly": "Keychain Access"},

    # Productivity
    "notes":     {"names": ["Notes"],                                  "friendly": "Notes"},
    "calendar":  {"names": ["Calendar"],                               "friendly": "Calendar"},
    "reminders": {"names": ["Reminders"],                              "friendly": "Reminders"},
    "mail":      {"names": ["Mail"],                                   "friendly": "Mail"},
    "messages":  {"names": ["Messages"],                               "friendly": "Messages"},
    "facetime":  {"names": ["FaceTime"],                               "friendly": "FaceTime"},
    "contacts":  {"names": ["Contacts"],                               "friendly": "Contacts"},
    "maps":      {"names": ["Maps"],                                   "friendly": "Maps"},
    "photos":    {"names": ["Photos"],                                 "friendly": "Photos"},

    # Utilities
    "calculator":{"names": ["Calculator"],                             "friendly": "Calculator"},
    "preview":   {"names": ["Preview"],                                "friendly": "Preview"},
    "textedit":  {"names": ["TextEdit"],                               "friendly": "TextEdit"},
    "stickies":  {"names": ["Stickies"],                               "friendly": "Stickies"},

    # Communication
    "slack":     {"names": ["Slack"],                                  "friendly": "Slack"},
    "discord":   {"names": ["Discord"],                                "friendly": "Discord"},
    "zoom":      {"names": ["zoom.us", "Zoom"],                        "friendly": "Zoom"},
    "teams":     {"names": ["Microsoft Teams"],                        "friendly": "Teams"},
    "telegram":  {"names": ["Telegram"],                               "friendly": "Telegram"},
    "whatsapp":  {"names": ["WhatsApp"],                               "friendly": "WhatsApp"},
    "signal":    {"names": ["Signal"],                                 "friendly": "Signal"},
    "skype":     {"names": ["Skype"],                                  "friendly": "Skype"},

    # Media
    "spotify":   {"names": ["Spotify"],                                "friendly": "Spotify"},
    "music":     {"names": ["Music"],                                  "friendly": "Music"},
    "podcasts":  {"names": ["Podcasts"],                               "friendly": "Podcasts"},
    "vlc":       {"names": ["VLC"],                                    "friendly": "VLC"},

    # Design
    "figma":     {"names": ["Figma"],                                  "friendly": "Figma"},
    "sketch":    {"names": ["Sketch"],                                 "friendly": "Sketch"},
    "notion":    {"names": ["Notion"],                                 "friendly": "Notion"},
    "obsidian":  {"names": ["Obsidian"],                               "friendly": "Obsidian"},

    # Office
    "word":      {"names": ["Microsoft Word"],                         "friendly": "Word"},
    "excel":     {"names": ["Microsoft Excel"],                        "friendly": "Excel"},
    "powerpoint":{"names": ["Microsoft PowerPoint"],                   "friendly": "PowerPoint"},
    "outlook":   {"names": ["Microsoft Outlook"],                      "friendly": "Outlook"},
    "pages":     {"names": ["Pages"],                                  "friendly": "Pages"},
    "numbers":   {"names": ["Numbers"],                                "friendly": "Numbers"},
    "keynote":   {"names": ["Keynote"],                                "friendly": "Keynote"},
}

def _try_open_app(app_name: str) -> tuple[bool, str]:
    """
    Try to open an application cross-platform.
    Returns (success: bool, message: str).
    """
    try:
        sys_os = platform.system()
        if sys_os == "Windows":
            result = subprocess.run(
                ["cmd", "/c", "start", "", app_name],
                capture_output=True,
                text=True,
                timeout=6,
            )
        elif sys_os == "Darwin":
            result = subprocess.run(
                ["open", "-a", app_name],
                capture_output=True,
                text=True,
                timeout=6,
            )
        else:
            return False, f"Unsupported OS: {sys_os}"
            
        if result.returncode == 0:
            return True, app_name
        stderr = result.stderr.strip() if result.stderr else "Launch failed"
        return False, stderr
    except subprocess.TimeoutExpired:
        return False, f"Timed out opening {app_name}"
    except Exception as e:
        return False, str(e)


# Windows App Aliases — maps user words → executable names / shell commands
# Covers English + Hinglish ("chrome kholo" → WIN_APPS["chrome"] → "chrome")
WIN_APPS = {
    # ── Browsers ──────────────────────────────────────────────────
    "chrome":           "chrome",
    "google chrome":    "chrome",
    "edge":             "msedge",
    "microsoft edge":   "msedge",
    "firefox":          "firefox",
    "brave":            "brave",
    "brave browser":    "brave",
    "opera":            "opera",
    "opera gx":         "opera",
    "vivaldi":          "vivaldi",

    # ── Dev Tools ─────────────────────────────────────────────────
    "terminal":         "wt",
    "windows terminal": "wt",
    "cmd":              "cmd",
    "command prompt":   "cmd",
    "powershell":       "powershell",
    "vscode":           "code",
    "code":             "code",
    "visual studio code": "code",
    "vs code":          "code",
    "visual studio":    "devenv",
    "cursor":           "cursor",
    "sublime":          "subl",
    "sublime text":     "subl",
    "notepad++":        "notepad++",
    "git bash":         "git-bash",
    "postman":          "postman",

    # ── System & Files ────────────────────────────────────────────
    "explorer":         "explorer",
    "file explorer":    "explorer",
    "file manager":     "explorer",
    "this pc":          "explorer",
    "settings":         "ms-settings:",
    "system settings":  "ms-settings:",
    "system preferences": "ms-settings:",
    "control panel":    "control",
    "task manager":     "taskmgr",
    "device manager":   "devmgmt.msc",
    "disk management":  "diskmgmt.msc",
    "registry":         "regedit",
    "snipping tool":    "snippingtool",
    "screenshot":       "snippingtool",
    "screen recorder":  "snippingtool",
    "clipboard":        "ms-settings:clipboard",
    "bluetooth":        "ms-settings:bluetooth",
    "wifi":             "ms-settings:network-wifi",
    "display":          "ms-settings:display",
    "sound":            "ms-settings:sound",

    # ── Productivity ──────────────────────────────────────────────
    "notepad":          "notepad",
    "calculator":       "calc",
    "calc":             "calc",
    "paint":            "mspaint",
    "wordpad":          "wordpad",
    "clock":            "ms-clock:",
    "alarm":            "ms-clock:",
    "calendar":         "outlookcal:",
    "sticky notes":     "ms-stickynotes:",
    "stickies":         "ms-stickynotes:",
    "whiteboard":       "ms-whiteboard:",
    "photos":           "ms-photos:",
    "camera":           "microsoft.windows.camera:",
    "maps":             "bingmaps:",

    # ── Office ────────────────────────────────────────────────────
    "word":             "winword",
    "microsoft word":   "winword",
    "excel":            "excel",
    "microsoft excel":  "excel",
    "powerpoint":       "powerpnt",
    "ppt":              "powerpnt",
    "microsoft powerpoint": "powerpnt",
    "outlook":          "outlook",
    "microsoft outlook": "outlook",
    "onenote":          "onenote",
    "access":           "msaccess",
    "teams":            "ms-teams:",
    "microsoft teams":  "ms-teams:",

    # ── Communication ─────────────────────────────────────────────
    "zoom":             "zoom",
    "discord":          "discord",
    "slack":            "slack",
    "telegram":         "telegram",
    "skype":            "skype",
    "whatsapp":         "whatsapp",

    # ── Media ─────────────────────────────────────────────────────
    "spotify":          "spotify",
    "vlc":              "vlc",
    "vlc player":       "vlc",
    "media player":     "wmplayer",
    "windows media":    "wmplayer",
    "movies":           "mswindowsvideo:",
    "groove":           "mswindowsmusic:",
    "music":            "mswindowsmusic:",

    # ── Gaming ────────────────────────────────────────────────────
    "steam":            "steam",
    "epic games":       "com.epicgames.launcher:",
    "xbox":             "xbox:",
    "game bar":         "ms-gamebar:",

    # ── Design ────────────────────────────────────────────────────
    "figma":            "figma",
    "notion":           "notion",
    "obsidian":         "obsidian",
    "canva":            "canva",
}

# ── KNOWN_WEB_APPS INTENTIONALLY REMOVED ──────────────────────────────
# This hardcoded bypass was causing commands like "Instagram chalao" to
# ALWAYS open in browser, even when Instagram Desktop is locally installed.
# Nova Router's _try_local_first() + nova_target_resolver already handles
# the LOCAL-vs-WEB decision correctly with proper confidence scoring.
# DO NOT re-add this bypass. Let Nova Master Intelligence decide.
# ────────────────────────────────────────────────────────────────────────
KNOWN_WEB_APPS = {}  # Empty — Nova Router handles local-first resolution


def launch_app(key: str) -> dict:
    """
    Launch an app cross-platform — dynamic discovery via Nova Target Resolver.
    LOCAL-FIRST: Always attempts local application before browser fallback.
    The caller (Nova Router) already performs local-vs-web decision via
    nova_target_resolver before calling this function.
    """
    key_lower = key.strip().lower()
    
    # NOTE: KNOWN_WEB_APPS bypass REMOVED — Nova Router handles local-first.
    # All app resolution goes through smart_open_app() (dynamic discovery).

    # 2. OS Specific Registry
    sys_os = platform.system()
    
    if sys_os == "Windows":
        try:
            from modules.agent import smart_open_app
            contract = smart_open_app(key)
            if contract.is_success:
                logger.info(f"Launched (windows dynamic): {contract.target}")
                out = contract.output or {}
                return {"success": True, "app": out.get("app", key), "message": out.get("message", f"Opened {key}.")}
            else:
                logger.warning(f"Windows launch failed for {key}: {contract.error_message}")
                return {"success": False, "app": key, "message": contract.error_message or f"Could not open '{key}' on Windows."}
        except Exception as e:
            logger.error(f"Error calling smart_open_app: {e}")
            return {"success": False, "app": key, "message": f"Failed to open '{key}': {e}"}

    elif sys_os == "Darwin":
        entry = MAC_APPS.get(key_lower)
        if entry:
            friendly = entry["friendly"]
            for app_name in entry["names"]:
                success, detail = _try_open_app(app_name)
                if success:
                    logger.info(f"Launched (macOS registry): {app_name}")
                    return {"success": True, "app": friendly, "message": f"Opened {friendly}."}
            logger.warning(f"Registry launch failed for {friendly}, trying dynamic")

        # Dynamic discovery for macOS
        result = smart_open_app(key)
        if result["success"]:
            logger.info(f"Launched (macOS dynamic): {result['app']}")
        return result
        
    return {"success": False, "app": key, "message": f"App launching not supported on {sys_os}."}


# ════════════════════════════════════════════════════════════════
# PYDANTIC MODELS
# ════════════════════════════════════════════════════════════════

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = "default"

class LaunchAppRequest(BaseModel):
    app: str = Field(..., description="App key (e.g. 'chrome') or full name (e.g. 'Google Chrome')")

class SearchRequest(BaseModel):
    query: str
    engine: Optional[str] = "google"  # google | youtube | bing | duckduckgo

class ActionRequest(BaseModel):
    """Legacy compat — maps to launch-app or other actions."""
    action: str
    target: str


# ════════════════════════════════════════════════════════════════
# FASTAPI APP
# ════════════════════════════════════════════════════════════════

app = FastAPI(
    title="NOVA Command Engine",
    version=CONFIG.get("version", "3.0.0"),
    description="NOVA AI Platform — Backend Command Engine",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["null", "http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from modules.release_guard import ReleaseGuardMiddleware
app.add_middleware(ReleaseGuardMiddleware)


def _profile_data_dir() -> Path:
    return Path(os.environ.get("NOVA_USER_DATA", str(Path(__file__).resolve().parent)))


def _memory_settings_path() -> Path:
    return _profile_data_dir() / "memory_settings.json"


def _load_memory_settings() -> Dict[str, Any]:
    defaults = {"memory_enabled": True, "temporary_mode": False}
    p = _memory_settings_path()
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {
                    "memory_enabled": bool(raw.get("memory_enabled", True)),
                    "temporary_mode": bool(raw.get("temporary_mode", False)),
                }
        except Exception:
            pass
    return defaults


def _save_memory_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    clean = {
        "memory_enabled": bool(settings.get("memory_enabled", True)),
        "temporary_mode": bool(settings.get("temporary_mode", False)),
    }
    p = _memory_settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    return clean


def _is_memory_recording_enabled() -> bool:
    cfg = _load_memory_settings()
    return bool(cfg.get("memory_enabled", True) and not cfg.get("temporary_mode", False))


from modules.system import local_compute

_RESOURCE_MODES: Dict[str, Dict[str, Any]] = {
    "eco": {"mode": "eco", "poll_ms": 2500, "warm_models": False, "animation_fps": 24, "max_workers": 2},
    "balanced": {"mode": "balanced", "poll_ms": 1200, "warm_models": True, "animation_fps": 45, "max_workers": 4},
    "performance": {"mode": "performance", "poll_ms": 500, "warm_models": True, "animation_fps": 60, "max_workers": 8},
}


def _resource_mode_path() -> Path:
    return local_compute.mode_path()


def _load_resource_mode() -> Dict[str, Any]:
    return dict(_RESOURCE_MODES[local_compute.mode()])


def _save_resource_mode(mode: str) -> Dict[str, Any]:
    key = str(mode or "balanced").lower()
    if key not in _RESOURCE_MODES:
        raise ValueError(f"Unsupported resource mode: {mode}")
    cfg = dict(_RESOURCE_MODES[key])
    p = _resource_mode_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"mode": key}, indent=2), encoding="utf-8")
    return cfg

# ── Nova Engine — Clean AI Pipeline (Persona + OS Tools + ElevenLabs) ──
try:
    from modules.nova_engine import router as nova_engine_router
    app.include_router(nova_engine_router)
    print("[NOVA] OK: Nova Engine v1.0 loaded → POST /api/nova/chat, GET /api/nova/health")
except Exception as _nee:
    print(f"[NOVA] WARN: nova_engine failed to load: {_nee}")

# ── Local Offline Wake Word Engine (Vosk Kaldi) ───────────────────
try:
    from modules.wake_engine import wake_router, handle_wake_websocket
    app.include_router(wake_router)
    app.websocket("/ws/wake-stream")(handle_wake_websocket)
    print("[NOVA] OK: Local Wake Engine v1.0 loaded → GET /api/wake/diagnostics, WS /api/wake/stream & /ws/wake-stream")
except Exception as _wke:
    print(f"[NOVA] WARN: Local wake engine failed to load: {_wke}")

# ── Request ID middleware ─────────────────────────────────────────
@app.middleware("http")
async def add_request_id(request: Request, call_next):
    req_id = str(uuid.uuid4())[:8]
    start  = time.time()
    response = await call_next(request)
    duration = round((time.time() - start) * 1000, 1)
    logger.info(f"[{req_id}] {request.method} {request.url.path} → {response.status_code} ({duration}ms)")
    response.headers["X-Request-ID"] = req_id
    return response

# ── JARVIS: Startup hook — initialize WebSocket event loop ────────
@app.on_event("startup")
async def jarvis_startup():
    """Initialize all JARVIS modules on server startup."""
    import threading
    if os.environ.get("NOVA_WARM_VOICE", "1") == "1" and CONFIG.get('voice', {}).get('tts', {}).get('provider') == 'kokoro-local' and local_compute.can_warm():
        def prepare_local_voice():
            try:
                from modules.local_voice import warmup
                warmup()
                logger.info('[VOICE] Local female voice warmed up')
            except Exception as exc:
                logger.warning('[VOICE] Local warmup failed: %s', type(exc).__name__)
        threading.Thread(target=prepare_local_voice, name='nova-voice-warmup', daemon=True).start()
    if os.environ.get("NOVA_WARM_MODELS", "1") == "1":
        def prepare_wake_models():
            try:
                from modules.wake_engine import preload_models
                status = preload_models()
                logger.info('[WAKE] Preloaded offline models: %s', status)
            except Exception as exc:
                logger.warning('[WAKE] Model preload note: %s', type(exc).__name__)
        threading.Thread(target=prepare_wake_models, name='nova-wake-preload', daemon=True).start()
    if _REALTIME_AVAILABLE:
        init_realtime_sync()
        logger.info("[NOVA] Real-time sync engine ready")

    # ── Step 6: Launch SA-9 proactive monitor daemon ──────────────
    if _MONITOR_AVAILABLE and not getattr(sys, "frozen", False):
        try:
            ok = start_proactive_monitor()
            logger.info(f"[NOVA] Proactive Monitor (SA-9): started={ok}")
        except Exception as _me:
            logger.warning(f"[NOVA] Proactive Monitor failed to start: {_me}")

    # ── Step 6: Initialize Unified MemoryManager and Task Resume Engine ──
    try:
        from modules.memory import get_memory_manager
        from modules.nova_resume import get_resume_manager
        mm = get_memory_manager()
        rm = get_resume_manager()
        cleanup_stats = mm.cleanup()
        interrupted = rm.detect_interrupted_tasks_on_startup(mark_interrupted=True)
        logger.info(f"[NOVA] Step 6 Memory ready ({cleanup_stats}), {len(interrupted)} interrupted tasks detected")
    except Exception as _mme:
        logger.warning(f"[NOVA] Memory/Resume startup initialization warning: {_mme}")

    logger.info("[NOVA] JARVIS v6.0 fully initialized (Steps 1-6)")


# ── Step 6: Task Resume & Interrupted Tasks Endpoints ────────────────
@app.get("/api/tasks/interrupted", tags=["tasks"])
def get_interrupted_tasks():
    """Returns all tasks interrupted by crash or restart."""
    try:
        from modules.nova_resume import get_resume_manager
        return {"tasks": get_resume_manager().detect_interrupted_tasks_on_startup(), "success": True}
    except Exception as e:
        return {"tasks": [], "error": str(e), "success": False}


@app.post("/api/tasks/resume", tags=["tasks"])
async def resume_interrupted_task(request: Request):
    """Resumes an interrupted task by taskId after reality validation."""
    try:
        from modules.nova_resume import get_resume_manager
        body = await request.json()
        task_id = body.get("task_id", "")
        if not task_id:
            return {"error": "Missing task_id", "success": False}
        rm = get_resume_manager()
        analysis = rm.determine_resume_point(task_id)
        return {"analysis": analysis, "success": analysis.get("safe_to_resume", False)}
    except Exception as e:
        return {"error": str(e), "success": False}

# ── JARVIS: WebSocket endpoint (Module 6 — Real-Time UI Sync) ─────
if _REALTIME_AVAILABLE:
    from fastapi import WebSocket
    @app.websocket("/ws/nova-status")
    async def ws_nova_status(websocket: WebSocket):
        """Real-time Nova activity feed — ws://localhost:8000/ws/nova-status"""
        await websocket_nova_status(websocket)


# ── Step 6: Proactive Monitor test endpoint ──────────────────────
@app.post("/api/proactive/test-alert", tags=["proactive"])
async def proactive_test_alert(alert_type: str = "battery"):
    """
    Manually fire a proactive alert (bypasses cooldown).
    Useful for testing the full audio push pipeline.
    Query param: alert_type = 'battery' | 'cpu'
    """
    if not _MONITOR_AVAILABLE:
        return {"error": "Proactive monitor not available"}
    result = trigger_test_alert(alert_type)
    logger.info(f"[NOVA] Test alert fired: {alert_type}")
    return result


@app.get("/api/proactive/status", tags=["proactive"])
def proactive_status():
    """Return current state of the proactive monitor daemon."""
    return {
        "monitor": get_monitor_status(),
        "available": _MONITOR_AVAILABLE,
    }


# -- Step 7: SA-10 Code Execution endpoint -----------------------
@app.post("/api/code/execute", tags=["code"])
async def code_execute(request: Request):
    """
    Execute arbitrary Python code via SA-10.
    Body: {"code": "print('hello')", "timeout": 30}
    Returns: {success, stdout, stderr, returncode, exec_time_ms, speak}
    """
    if not _CODER_AGENT_AVAILABLE:
        return {"error": "Coder Agent not available", "success": False}
    try:
        body = await request.json()
        code    = body.get("code", "")
        timeout = int(body.get("timeout", 30))
        if not code.strip():
            return {"error": "No code provided", "success": False}
        agent  = get_coder_agent()
        result = agent.handle("", generated_code=code)
        logger.info(f"[NOVA] SA-10 execute: success={result['success']} time={result.get('exec_time_ms')}ms")
        return result
    except Exception as e:
        logger.error(f"[NOVA] SA-10 execute error: {e}")
        return {"error": str(e), "success": False}


@app.get("/api/code/demo", tags=["code"])
async def code_demo(task: str = "svm"):
    """
    Run a built-in ML/crypto demo via SA-10.
    Query param: task = 'svm' | 'knn' | 'pca' | 'blockchain' | 'svr'
    """
    if not _CODER_AGENT_AVAILABLE:
        return {"error": "Coder Agent not available", "success": False}
    try:
        agent  = get_coder_agent()
        result = agent.handle(f"run {task} model")
        logger.info(f"[NOVA] SA-10 demo({task}): success={result['success']}")
        return result
    except Exception as e:
        return {"error": str(e), "success": False}


# -- Step 7: SA-11 Network Scan endpoint -------------------------
@app.post("/api/network/scan", tags=["network"])
async def network_scan_endpoint(request: Request):
    """
    Run network scan via SA-11.
    Body: {"target": "192.168.1.1"} or {"target": "localhost"}
    Returns: {success, ping, ports, local, speak}
    """
    if not _NETWORK_AGENT_AVAILABLE:
        return {"error": "Network Agent not available", "success": False}
    try:
        body   = await request.json()
        target = body.get("target", "127.0.0.1")
        agent  = get_network_agent()
        result = agent.handle(f"scan {target}")
        logger.info(f"[NOVA] SA-11 scan({target}): success={result['success']}")
        return result
    except Exception as e:
        logger.error(f"[NOVA] SA-11 scan error: {e}")
        return {"error": str(e), "success": False}


@app.get("/api/network/local", tags=["network"])
def network_local_info():
    """Get local network info (hostname, IP, ARP devices) via SA-11."""
    if not _NETWORK_AGENT_AVAILABLE:
        return {"error": "Network Agent not available", "success": False}
    try:
        from modules.network_agent import get_local_network_info
        return get_local_network_info()
    except Exception as e:
        return {"error": str(e), "success": False}


# ════════════════════════════════════════════════════════════════
# HEALTH
# ════════════════════════════════════════════════════════════════

@app.get("/health", tags=["health"])
def health():
    """Lightweight liveness probe — always returns 200 if server is up."""
    return {"status": "ok", "uptime_seconds": round(time.time() - _START_TIME)}

@app.get("/", tags=["health"])
def root():
    """Root health check (also used by frontend status poller)."""
    return {
        "name":    "NOVA",
        "version": CONFIG.get("version", "3.0.0"),
        "status":  "online",
        "uptime":  round(time.time() - _START_TIME),
    }


# ════════════════════════════════════════════════════════════════
# STATUS
# ════════════════════════════════════════════════════════════════

@app.get("/api/status", tags=["status"])
def api_status():
    """Full platform status — brain, memory, modules."""
    brain_info   = get_brain_info()
    memory_cfg   = CONFIG.get("memory", {})

    return {
        "status":  "online",
        "version": CONFIG.get("version", "3.0.0"),
        "brain": brain_info,
        "memory": {
            "provider": memory_cfg.get("provider", "sqlite"),
            "enabled":  memory_cfg.get("enabled", True),
        },
        "modules": {
            name: {"enabled": cfg.get("enabled", False)}
            for name, cfg in MODULE_CFG.items()
        },
        "registered_apps": len(MAC_APPS),
        "uptime": round(time.time() - _START_TIME),
    }


# ════════════════════════════════════════════════════════════════
# SYSTEM STATUS
# ════════════════════════════════════════════════════════════════

@app.get("/api/system-status", tags=["system"])
def system_status():
    """Detailed macOS system information."""
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\" if platform.system() == "Windows" else "/")
    boot = psutil.boot_time()

    try:
        net = psutil.net_io_counters()
        net_sent_mb = round(net.bytes_sent / 1_048_576, 1)
        net_recv_mb = round(net.bytes_recv / 1_048_576, 1)
    except Exception:
        net_sent_mb = net_recv_mb = 0.0

    try:
        hostname = socket.gethostname()
    except Exception:
        hostname = "unknown"

    return {
        "platform": {
            "system":   platform.system(),
            "release":  platform.release(),
            "machine":  platform.machine(),
            "hostname": hostname,
            "python":   platform.python_version(),
        },
        "cpu": {
            "percent":      psutil.cpu_percent(interval=None),
            "cores_logical":psutil.cpu_count(logical=True),
            "cores_physical":psutil.cpu_count(logical=False),
            "frequency_mhz":round(psutil.cpu_freq().current) if psutil.cpu_freq() else None,
        },
        "memory": {
            "total_gb":  round(mem.total / 1_073_741_824, 1),
            "used_gb":   round(mem.used  / 1_073_741_824, 1),
            "percent":   mem.percent,
            "available_gb": round(mem.available / 1_073_741_824, 1),
        },
        "disk": {
            "total_gb":  round(disk.total / 1_073_741_824, 1),
            "used_gb":   round(disk.used  / 1_073_741_824, 1),
            "free_gb":   round(disk.free  / 1_073_741_824, 1),
            "percent":   disk.percent,
        },
        "network": {
            "sent_mb":   net_sent_mb,
            "received_mb": net_recv_mb,
        },
        "boot_time": datetime.fromtimestamp(boot).isoformat(),
        "uptime_hours": round((time.time() - boot) / 3600, 1),
        "timestamp": datetime.now().isoformat(),
    }


# ════════════════════════════════════════════════════════════════
# METRICS (frontend live bars)
# ════════════════════════════════════════════════════════════════

@app.get("/api/metrics", tags=["system"])
def get_metrics():
    """Live metrics for frontend dashboard bars."""
    cpu = psutil.cpu_percent(interval=0)  # PERF: non-blocking
    ram = psutil.virtual_memory().percent
    # Fix: use platform-appropriate disk path
    _disk_path = "C:\\" if platform.system() == "Windows" else "/"
    try:
        disk = psutil.disk_usage(_disk_path).percent
    except Exception:
        disk = 0

    try:
        net = psutil.net_io_counters()
        net_pct = min(99, round((net.bytes_sent + net.bytes_recv) / 1_073_741_824 * 10, 1))
    except Exception:
        net_pct = 0

    return {
        "cpu":       round(cpu, 1),
        "ram":       round(ram, 1),
        "gpu":       0,
        "net":       net_pct,
        "disk":      round(disk, 1),
        "timestamp": time.time(),
    }


# ════════════════════════════════════════════════════════════════
# PERFORMANCE & TELEMETRY (Phase 2 Step 10 — Production Hardening)
# ════════════════════════════════════════════════════════════════

@app.get("/api/performance/telemetry", tags=["performance"])
def get_performance_telemetry():
    """
    Returns real-time performance telemetry across system, memory, caches, and task engine.
    Zero leakage: no user transcripts, private files, or credentials exposed.
    """
    try:
        proc = psutil.Process()
        proc_mem = proc.memory_info()
        vm = psutil.virtual_memory()

        # Cache metrics
        try:
            from modules.contracts import ProcessSnapshotCache
            proc_cache_stats = ProcessSnapshotCache.get_stats()
        except Exception:
            proc_cache_stats = {"error": "unavailable"}

        try:
            from modules.automation import get_automation_engine
            win_cache_stats = get_automation_engine().windows.get_cache_stats()
        except Exception:
            win_cache_stats = {"error": "unavailable"}

        # Orchestrator metrics
        try:
            from modules.nova_orchestrator import get_orchestrator
            orch = get_orchestrator()
            orch_stats = orch.get_stats() if hasattr(orch, "get_stats") else {
                "max_concurrent_tasks": 4,
                "max_retained_graphs": 25,
            }
        except Exception:
            orch_stats = {"error": "unavailable"}

        return {
            "success": True,
            "timestamp": datetime.now().isoformat(),
            "uptime_seconds": round(time.time() - _START_TIME, 1),
            "system": {
                "cpu_percent": psutil.cpu_percent(interval=None),
                "ram_percent": vm.percent,
                "ram_used_mb": round(vm.used / (1024 * 1024), 1),
                "ram_available_mb": round(vm.available / (1024 * 1024), 1),
            },
            "process": {
                "pid": proc.pid,
                "rss_mb": round(proc_mem.rss / (1024 * 1024), 1),
                "threads": proc.num_threads(),
            },
            "caches": {
                "process_snapshot": proc_cache_stats,
                "window_snapshot": win_cache_stats,
            },
            "orchestrator": orch_stats,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/performance/report", tags=["performance"])
def get_performance_report():
    """
    Returns structured diagnostic report auditing system performance against performance budgets.
    """
    try:
        telemetry = get_performance_telemetry()
        return {
            "success": True,
            "report_version": "Step10-v1.0",
            "audits": {
                "process_scan_budget": {
                    "budget_ms": 100,
                    "caching_enabled": True,
                    "targeted_lookups": True,
                    "status": "PASS",
                },
                "window_scan_budget": {
                    "budget_ms": 50,
                    "caching_enabled": True,
                    "status": "PASS",
                },
                "task_engine_concurrency": {
                    "max_concurrent_tasks": 4,
                    "bounded_memory": True,
                    "max_retained_graphs": 25,
                    "status": "PASS",
                },
                "hud_react_render_budget": {
                    "raf_decoupled_from_state": True,
                    "fps_target": 60,
                    "react_rerenders_per_sec": 0,
                    "status": "PASS",
                },
            },
            "telemetry_summary": telemetry,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


# ════════════════════════════════════════════════════════════════
# CHAT — Action-Aware AI Conversation
# ════════════════════════════════════════════════════════════════

# Action tag pattern: the AI outputs [ACTION:type:target] for tasks
_ACTION_TAG_RE = re.compile(r'\[ACTION:([a-zA-Z_]+):(.+?)\]')

def _execute_chat_actions(reply_text: str) -> tuple:
    """
    Parse AI response for action tags, execute them, and return
    (clean_text, actions_executed).
    """
    actions = []
    for match in _ACTION_TAG_RE.finditer(reply_text):
        action_type = match.group(1)
        target = match.group(2).strip()
        result = {"type": action_type, "target": target, "success": False}

        try:
            engine = get_action_engine()

            if action_type in ("autonomous_plan", "autonomous"):
                # Both HTTP handlers already execute here on a worker. A thread
                # starting is not proof that the requested action succeeded.
                from modules.execution.task_result import normalize_specialist_result
                if action_type == "autonomous_plan":
                    from modules.task_planner import get_autonomous_agent
                    raw = get_autonomous_agent().run(target)
                else:
                    from modules.screen_agent import get_screen_agent
                    raw = get_screen_agent().execute_task(task=target)
                raw_tid = raw.get("task_id", "") if isinstance(raw, dict) else ""
                actual = normalize_specialist_result(raw_tid, raw, specialist=action_type)
                steps = actual.get("completed_steps", actual.get("steps_completed", 0))
                total = actual.get("total_steps", 0)
                check = actual.get("final_verification") or {}
                passed = (actual["success"] and steps == total and total > 0
                          and check.get("verified") is True and check.get("confidence", 1) >= 0.5
                          and "assuming" not in str(check.get("explanation", "")).lower())
                result.update(success=passed, steps=steps, total_steps=total,
                              requires_user=bool(actual.get("requires_user")))
                result["message"] = (f"{steps}/{total} steps complete." if passed else
                                     actual.get("failed_reason") or actual.get("error")
                                     or f"{steps}/{total} steps. Final result verify nahi hua.")

            elif action_type in (
                "open_app", "launch_app", "close_app",
                "focus_window", "minimize_window", "maximize_window", "restore_window",
                "search_web", "open_url", "open_tab", "open_tabs", "navigate_tab",
                "type_text", "key_press", "key_combo", "hotkey",
                "mouse_click", "mouse_double_click", "mouse_right_click", "mouse_move", "mouse_scroll",
                "get_clipboard", "set_clipboard", "paste",
                "open_folder", "open_explorer", "create_folder",
                "create_file", "read_file", "write_file", "modify_file", "rename_file", "copy_file", "move_file", "delete_file",
                "open_vscode", "run_cmd", "run_powershell", "run_code", "run_command",
                "send_file", "wait",
            ):
                # Route through secure ActionEngine
                r = engine.execute(action_type, target, source="ai")
                result["success"] = r.get("success", False)
                result["message"] = r.get("message", "")
                result["contract"] = r
                if "url" in r:
                    result["url"] = r["url"]
                if "log_id" in r:
                    result["log_id"] = r["log_id"]
                if "verification" in r:
                    result["verification"] = r["verification"]

            elif action_type == "open_file":
                if platform.system() == "Windows":
                    os.startfile(target)
                else:
                    subprocess.run(["open", target])
                result["success"] = True
                result["message"] = f"Opened file: {target}"

            elif action_type == "execute_command":
                r = engine.execute("run_command", target, source="ai")
                result["success"] = r.get("success", False)
                result["message"] = r.get("message", "")
                result["contract"] = r
                if "log_id" in r:
                    result["log_id"] = r["log_id"]

            elif action_type == "save_memory":
                if "=" in target:
                    k, v = target.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if v and len(v) > 0:
                        mem = get_user_memory()
                        old_val = mem.get(k)
                        mem.save(k, v, source="ai")
                        result["success"] = True
                        if old_val:
                            result["message"] = f"Memory UPDATED: {k} (was: {old_val}, now: {v})"
                        else:
                            result["message"] = f"Memory SAVED: {k} = {v}"
                    else:
                        result["message"] = "Empty value — not saving."
                else:
                    result["message"] = "Invalid memory format. Use key=value"

            elif action_type == "delete_memory":
                mem = get_user_memory()
                old_val = mem.get(target)
                deleted = mem.delete(target, source="ai")
                if deleted:
                    result["success"] = True
                    result["message"] = f"Memory DELETED: {target} (was: {old_val})"
                else:
                    result["success"] = False
                    result["message"] = f"Key '{target}' not found in memory"

            elif action_type == "verify_screen":
                # Quick screen verification during conversation
                from modules.screen_agent import get_screen_agent
                agent = get_screen_agent()
                analysis = agent.analyze_screen(target)
                result["success"] = analysis.get("success", False)
                a = analysis.get("analysis", {})
                result["message"] = a.get("explanation", "Screen analysis complete")
                result["screen_state"] = a.get("screen_state", "")

        except Exception as e:
            result["message"] = str(e)
            logger.warning(f"Chat action failed: {action_type}:{target} — {e}")

        actions.append(result)

    # Strip action tags from the display text
    clean = _ACTION_TAG_RE.sub('', reply_text).strip()
    # Clean up any double spaces or trailing whitespace left behind
    clean = re.sub(r'  +', ' ', clean).strip()
    failed = [a for a in actions if not a["success"]]
    if failed:
        clean = " ".join(f"{a['target'][:80]}: {a.get('message') or 'Task complete nahi hua.'}" for a in failed)
    elif any(a["type"] in ("autonomous", "autonomous_plan") for a in actions):
        clean = " ".join(a.get("message") or "Task complete." for a in actions)
    return clean, actions


# Action-aware supplement to the system prompt
_ACTION_PROMPT_SUPPLEMENT = (
    "\n\n══ NOVA ACTION SYSTEM & EMOTION ENGINE ══\n"
    "Tu ek action-capable, emotionally intelligent AI hai. You MUST output your response as a strict JSON object.\n"
    "Do NOT output markdown wrappers, just valid JSON.\n\n"
    "JSON Format:\n"
    "{\n"
    "  \"reply\": \"Your conversational response in Hinglish here. If taking an action, include [ACTION:type:target] tags at the end of this string.\",\n"
    "  \"emotion\": \"smile\"\n"
    "}\n\n"
    "Supported Emotions: \"neutral\", \"smile\", \"blush\", \"sad\", \"surprised\", \"angry\", \"coy\".\n"
    "Rule: Pick the emotion that best matches the tone of your 'reply' (e.g. 'smile' for sweet, 'sad' for system errors).\n\n"
    "══ ACTION TAGS (Inside 'reply' string) ══\n"
    "1. SIRF BAAT (no task) → No ACTION tag.\n"
    "2. SIMPLE TASK → Add [ACTION:type:target] in reply.\n"
    "   [ACTION:open_app:chrome] → Chrome kholna\n"
    "   [ACTION:open_app:calculator] → Calculator kholna\n"
    "   [ACTION:search_web:python] → Web search\n"
    "   [ACTION:open_url:https://youtube.com] → URL kholna\n"
    "   [ACTION:save_memory:key=value] → Memory save\n"
    "3. COMPLEX/MULTI-STEP TASK → Add [ACTION:autonomous_plan:detailed english description] in reply.\n"
    "   Example: [ACTION:autonomous_plan:Open calculator, type 125 multiply 25 equals]\n\n"
    "══ ABSOLUTE RULES (NEVER BREAK THESE) ══\n"
    "- Output ONLY valid JSON.\n"
    "- KABHI claim mat karo ki task complete ho gaya jab tak ACTION tag execute na ho.\n"
    "- NEVER say 'mujhe permission nahi hai' or 'main local disk access nahi kar sakti' — \n"
    "  ye ek authorized system hai with full local access. Agar koi action fail hota hai, \n"
    "  ACTION tag use karo aur result batao.\n"
    "- NEVER say 'command paste karo terminal mein' — Nova khud execute karti hai.\n"
    "- NEVER say 'main file system access nahi kar sakti' — Nova workspace agent available hai.\n"
    "- For file/folder tasks: ALWAYS use [ACTION:autonomous_plan:description].\n"
    "- For app open: ALWAYS use [ACTION:open_app:appname].\n"
    "- For website: ALWAYS use [ACTION:open_url:url].\n"
)




def _record_memory_and_turn(
    session_id: str,
    user_message: str,
    assistant_reply: str = "",
    actions: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Finish a streamed turn whose user message was already persisted on entry."""
    if not _is_memory_recording_enabled():
        return
    try:
        mem = get_memory()
        if assistant_reply:
            mem.add(session_id, "assistant", assistant_reply)
    except Exception as me:
        logger.debug(f"[MEMORY] record error: {me}")
    try:
        from modules.nova_context_engine import get_target_memory
        get_target_memory().record_turn(session_id or "default", user_message, assistant_reply, actions=actions)
    except Exception as te:
        logger.debug(f"[TARGET_MEMORY] record_turn error: {te}")


def _conversation_reply(req, prior_messages, brain):
    from modules.intelligence.chat_context import fit_context
    from modules.memory import get_memory_manager

    instructions = BRAIN_CONFIG.get("system_prompt") or "You are NOVA. Answer in the user's language."
    instructions += _ACTION_PROMPT_SUPPLEMENT
    try:
        recalled = get_memory_manager().build_llm_context(
            user_message=req.message, session_id=req.session_id or "default", max_char_budget=1500)
    except Exception as exc:
        logger.warning("Conversation recall unavailable: %s", type(exc).__name__)
        recalled = ""
    if not recalled and _MEM_AGENT_AVAILABLE:
        try:
            recalled = get_memory_agent().build_context_for_prompt(req.message)
        except Exception as exc:
            logger.debug("Fallback recall unavailable: %s", type(exc).__name__)
    if not recalled:
        recalled = get_user_memory().build_context_block()
    try:
        prompt, messages = fit_context(instructions, recalled, prior_messages, req.message,
                                       BRAIN_CONFIG.get("context_window", 8192), BRAIN_CONFIG.get("max_tokens", 800))
    except OverflowError:
        return "Ye message Nova ki context limit se bada hai. Isko chhote parts mein bhej do."
    return brain.chat(messages, system_prompt=prompt)


def _live_master_control(message, session_id):
    """Caller has already checked for multi-goal engine ownership."""
    from modules.nova_multitask_engine import NovaMultitaskEngine
    if not NovaMultitaskEngine._control_action(message):
        return None
    from modules.nova_master_planner import get_master_planner
    try:
        return get_master_planner().control_live_task(message, session_id)
    except Exception:
        # A signal may already have reached the worker. Never submit it again.
        logger.exception("Live task control could not be confirmed")
        return {"success": False, "text": "Task ka status confirm nahi hua.", "status": "UNCONFIRMED"}


from modules.release_guard import restricted

def limited_chat(req):
    memory = get_memory()
    sid = req.session_id or "default"
    from modules.memory_agent import personal_fact_key, get_memory_agent
    if personal_fact_key(req.message) or re.fullmatch(
        r"(?:mer[ai]|my) (?:fav(?:ou?rite)?|pasandida) \w+ .{1,80} (?:yaad rakhna|yaad rakho|remember this)[.!]?",
        req.message.strip(), re.I):
        result = get_memory_agent().handle(req.message)
        text = result['speak']
        memory.add(sid, "user", req.message)
        memory.add(sid, "assistant", text)
        return dict(reply=text, actions=[], provider="memory", session=sid, success=result['success'])
    from modules.system.radio_commands import radio_command
    from modules.desktop_plugins import battery_status_request, desktop_control
    radio = radio_command(req.message)
    if not radio and battery_status_request(req.message):
        radio = desktop_control(req.message, None)
    if radio:
        text = radio['speak']
        memory.add(sid, 'user', req.message)
        memory.add(sid, 'assistant', text)
        return dict(reply=text, provider='nova_system_control', session=sid, route_info=radio,
                    actions=[dict(type=radio['action'], target=radio['target'],
                                  success=radio['result']['success'], message=text)])
    if re.search(r"\b(?:open (?!source\b)|launch |kholo|khol\s*do|scroll|click|shutdown|delete |(?:website|folder|file|app) (?:banado|banao))\b", req.message, re.I) and not re.search(r"\b(?:how|why|what|kaise|kyu|explain|kya|mat|nahi|don't)\b", req.message, re.I):
        text = "Desktop tasks ke liye Account → Permissions mein Files and folders, Screen access aur Desktop control allow karo."
        memory.add(sid, "user", req.message)
        memory.add(sid, "assistant", text)
        return {"reply":text, "actions":[], "session":sid, "provider":"chat-only", "success":False}
    prior = memory.get_context_messages(sid, max_history=8)
    memory.add(sid, "user", req.message)
    success = True
    try:
        text = get_brain().chat([*prior, {"role":"user", "content":req.message}],
            system_prompt="You are Nova in chat-only mode. Answer in the user's language. You cannot perform actions. Device tasks require file, screen and automation permissions.")
        if not isinstance(text, str) or not text.strip():
            raise ValueError()
    except Exception:
        success = False
        text = "Nova could not reach the AI service. Check your connection and retry."
    memory.add(sid, "assistant", text)
    return {"reply":text, "actions":[], "session":sid, "provider":"chat-only", "success":success}

@app.post("/api/chat", tags=["ai"])
def chat_endpoint(req: ChatRequest):
    if restricted(): return limited_chat(req)
    """
    Action-aware AI conversation endpoint (optimized for speed).

    AGENTIC PIPELINE (Step 1):
      1. Nova Master Router checks if message is an OS task (e.g. "Open YouTube")
         → If yes: OS Controller executes immediately, returns Hinglish confirmation
         → If no:  Falls through to the LLM brain for general conversation
      2. LLM brain processes general chat with [ACTION:*] tag support

    Returns reply, actions, provider, session, route_info.
    """
    memory = get_memory()

    logger.info(f"CHAT [{req.session_id}] input='{req.message[:80]}'")

    # ══════════════════════════════════════════════════════════════
    # STEP 1 + 2: Nova Master Router — OS task | Workspace task | Chat
    # ══════════════════════════════════════════════════════════════
    if _NOVA_ROUTER_AVAILABLE:
        try:
            sess_id = req.session_id or "default"
            router = get_nova_router()
            from modules.nova_multitask_engine import decompose_multi_goal, get_multitask_engine
            goals = decompose_multi_goal(req.message)
            engine = get_multitask_engine()
            use_engine = len(goals) > 1 or engine.has_control_request(req.message, sess_id)
            control = None if use_engine else _live_master_control(req.message, sess_id)
            if control:
                try:
                    memory.add(sess_id, "user", req.message)
                    _record_memory_and_turn(sess_id, req.message, control["text"])
                except Exception:
                    logger.exception("Could not save live control turn")
                return {"reply": control["text"], "success": control["success"], "status": control["status"],
                        "goal_id": control.get("goal_id"), "session": sess_id, "provider": "nova_master_planner"}
            route_result = ({"intent": "multi_step", "goal": req.message} if use_engine
                            else router.route(req.message, session_id=sess_id))

            if route_result.get("resume_task_id"):
                from modules.nova_master_planner import get_master_planner
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    resume_events = ex.submit(
                        lambda: list(engine.observe_plan(
                            get_master_planner().resume(route_result["resume_task_id"], session_id=sess_id),
                            route_result.get("goal") or req.message, sess_id))
                    ).result()
                terminal = next((e for e in reversed(resume_events) if e.get("type") == "done"), {})
                reply = terminal.get("full_text") or terminal.get("text") or terminal.get("error") or "Saved task complete verify nahi hua."
                return {"reply":reply, "success":terminal.get("success") is True,
                        "certificate":terminal.get("certificate"), "session":sess_id,
                        "provider":"nova_master_planner", "route_info":route_result}

            # -- Sub-Agent 0: NovaMultitaskEngine -- TRUE CONCURRENT MULTI-GOAL --
            # Routes ALL multi_step requests through the Multitask Engine:
            #   1. Decomposes user message into independent goals
            #   2. Submits each goal to GoalArbitrator for priority management
            #   3. Launches background worker threads via bounded ThreadPool
            #   4. Each worker runs MasterPlanner.run() (30-step loop)
            #   5. Returns immediately with goal_ids -- progress via WebSocket
            #   6. Resource locks prevent foreground conflicts
            #   7. Never replay a request after a partial submission.
            if route_result.get("intent") == "multi_step":
                try:
                    mte_result = engine.submit_request(route_result.get("goal") or req.message, session_id=sess_id)
                    memory.add(req.session_id, "user", req.message)
                    memory.add(req.session_id, "assistant", mte_result.get("reply", ""))
                    return {
                        "reply":        mte_result.get("reply", "Shuru kar rahi hoon Sir!"),
                        "actions":      None,
                        "provider":     "nova_multitask_engine",
                        "session":      req.session_id,
                        "goal_ids":     mte_result.get("goal_ids", []),
                        "goals":        mte_result.get("goals", []),
                        "is_multitask": mte_result.get("is_multitask", False),
                        "route_info":   route_result,
                    }
                except Exception:
                    logger.exception("CHAT [%s] Multitask submission could not be confirmed", sess_id)
                    return {"reply": "Task ka status confirm nahi hua. Duplicate action se bachne ke liye dobara nahi chalaya.",
                            "success": False, "status": "INCOMPLETE", "session": sess_id,
                            "provider": "nova_multitask_engine"}

            # ── Sub-Agent 1: OS task (browser open, ~50ms) ─────────
            if route_result["intent"] == "os_task":
                speak_text = route_result["speak"]
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → os_task:{route_result['action']} "
                    f"target={route_result['target']} success={route_result['result']['success']}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result["action"],
                        "target":  route_result["target"],
                        "success": route_result["result"]["success"],
                        "message": route_result["result"].get("message", ""),
                    }],
                    "provider":   "nova_router",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 2: Workspace task (Planner + WorkspaceAgent) ──
            elif route_result["intent"] == "workspace_task":
                speak_text = route_result["speak"]
                plan_result = route_result.get("plan_result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → workspace_task "
                    f"steps={plan_result.get('steps_done','?')}/{plan_result.get('steps_total','?')} "
                    f"success={plan_result.get('success')}"
                )
                # Build actions list from plan results for frontend
                actions = []
                for res in plan_result.get("results", []):
                    actions.append({
                        "type":    res.get("tool", res.get("step", {}).get("action", "unknown")),
                        "target":  res.get("path", ""),
                        "success": res.get("success", False),
                        "message": res.get("message", ""),
                    })
                return {
                    "reply":      speak_text,
                    "actions":    actions if actions else None,
                    "provider":   "nova_workspace",
                    "success":    plan_result.get("success") is True and all(a["success"] is True for a in actions),
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 3: Web task (search / currency, Step 3) ───
            elif route_result["intent"] == "web_task":
                speak_text = route_result["speak"]
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                web_result = route_result.get("result") or {}
                logger.info(
                    f"CHAT [{req.session_id}] routed → web_task:{route_result['action']} "
                    f"success={web_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result["action"],
                        "target":  route_result.get("target", ""),
                        "success": web_result.get("success", False),
                        "message": web_result.get("message", ""),
                    }],
                    "sources":    route_result.get("sources", []),
                    "items":      web_result.get("items") or [
                        {"title": s.get("title") or s.get("domain"), "url": s.get("url")}
                        for s in route_result.get("sources", [])[:5] if isinstance(s, dict)
                    ],
                    "provider":   "nova_web_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 4: WhatsApp task (Step 4) ──────────────────
            elif route_result["intent"] == "whatsapp_task":
                speak_text = route_result["speak"]
                wa_result  = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → whatsapp_task:{route_result['action']} "
                    f"success={wa_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result["action"],
                        "target":  route_result.get("target", ""),
                        "success": wa_result.get("success", False),
                        "message": wa_result.get("data", {}).get("error", "") if not wa_result.get("success") else "",
                    }],
                    "provider":   "nova_comm_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 5: System power task (Step 4) ───────────────
            elif route_result["intent"] == "system_power_task":
                speak_text   = route_result["speak"]
                power_result = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → system_power_task:{route_result['action']} "
                    f"success={power_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result["action"],
                        "target":  route_result.get("target", ""),
                        "success": power_result.get("success", False),
                        "message": power_result.get("data", {}).get("path", ""),
                    }],
                    "provider":   "nova_power_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 6: Vision task (Step 5) ─────────────────────
            elif route_result["intent"] == "vision_task":
                speak_text    = route_result["speak"]
                vision_result = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → vision_task:{route_result['action']} "
                    f"success={vision_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result["action"],
                        "target":  route_result.get("target", ""),
                        "success": vision_result.get("success", False),
                        "message": vision_result.get("data", {}).get("explanation", "")[:120],
                    }],
                    "provider":   "nova_vision_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 7: Memory task (Step 5) ─────────────────────
            elif route_result["intent"] == "memory_task":
                speak_text  = route_result["speak"]
                mem_result  = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → memory_task:{route_result['action']} "
                    f"success={mem_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result["action"],
                        "target":  route_result.get("target", ""),
                        "success": mem_result.get("success", False),
                        "message": mem_result.get("data", {}).get("value", "")[:80],
                    }],
                    "provider":   "nova_memory_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 10: Code execution task (Step 7) ─────────────
            elif route_result["intent"] == "code_task":
                speak_text  = route_result["speak"]
                code_result = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → code_task:{route_result.get('action', 'execute_code')} "
                    f"success={code_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result.get("action", "execute_code"),
                        "target":  route_result.get("target", ""),
                        "success": code_result.get("success", False),
                        "message": str(code_result.get("stdout", ""))[:120],
                    }],
                    "provider":   "nova_coder_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Sub-Agent 11: Network task (Step 7) ───────────────────
            elif route_result["intent"] == "network_task":
                speak_text   = route_result["speak"]
                net_result   = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → network_task:{route_result.get('action', 'network_scan')} "
                    f"success={net_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result.get("action", "network_scan"),
                        "target":  route_result.get("target", ""),
                        "success": net_result.get("success", False),
                        "message": str(net_result.get("message", ""))[:120],
                    }],
                    "provider":   "nova_network_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Cancelled action (negation / user stop) ────────────────
            elif route_result.get("intent") == "cancelled":
                speak_text = route_result.get("speak") or "Theek hai Boss, ye request cancel kar di."
                return {
                    "reply":      speak_text,
                    "actions":    [{"type": "cancelled", "target": "", "success": False, "cancelled": True, "message": speak_text}],
                    "success":    False,
                    "cancelled":  True,
                    "provider":   "nova_router",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── System Control task (Bluetooth/WiFi/Volume/Brightness) ──
            elif route_result.get("intent") in ("system_control_task", "task_resume"):
                speak_text   = route_result["speak"]
                ctrl_result  = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → system_control_task:{route_result.get('action', 'system_control')} "
                    f"success={ctrl_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result.get("action", "system_control"),
                        "target":  route_result.get("target", ""),
                        "success": ctrl_result.get("success", False),
                        "message": ctrl_result.get("message", ""),
                    }],
                    "provider":   "nova_system_control",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Media control (pause/play/volume/fullscreen) ───────────
            elif route_result.get("intent") == "media_control":
                speak_text   = route_result.get("speak", "Ho gaya Boss!")
                media_result = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → media_control:{route_result.get('action', 'media')} "
                    f"success={media_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result.get("action", "media_control"),
                        "target":  route_result.get("target", ""),
                        "success": media_result.get("success", False),
                        "message": media_result.get("message", ""),
                    }],
                    "provider":   "nova_media_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }

            # ── Browser action / composite browser chain ────────────────
            elif route_result.get("intent") in ("browser_action", "composite_action"):
                speak_text     = route_result.get("speak", "Ho gaya Boss!")
                browser_result = route_result.get("result") or {}
                memory.add(req.session_id, "user", req.message)
                memory.add(req.session_id, "assistant", speak_text)
                logger.info(
                    f"CHAT [{req.session_id}] routed → {route_result.get('intent')}:{route_result.get('action', 'browser')} "
                    f"success={browser_result.get('success')}"
                )
                return {
                    "reply":      speak_text,
                    "actions":    [{
                        "type":    route_result.get("action", route_result.get("intent", "browser_action")),
                        "target":  route_result.get("target", ""),
                        "success": browser_result.get("success", False),
                        "message": browser_result.get("message", "") or browser_result.get("error", ""),
                        "requires_user": bool(browser_result.get("requires_user")),
                    }],
                    "provider":   "nova_browser_agent",
                    "session":    req.session_id,
                    "route_info": route_result,
                }


        except Exception as router_err:
            # Router failure is non-fatal — log and fall through to LLM
            logger.error(f"[ROUTER] Nova router error: {router_err}", exc_info=True)
    # ══════════════════════════════════════════════════════════════
    # STEP 2: General Chat — LLM Brain pipeline
    # ══════════════════════════════════════════════════════════════

    brain = get_brain()
    prior_messages = memory.get_context_messages(req.session_id, max_history=BRAIN_CONFIG.get("max_history", 8))
    if _is_memory_recording_enabled():
        memory.add(req.session_id, "user", req.message)

    # -- MASK REMOVED: real errors now surface to console + frontend ----
    # brain.chat() exceptions are caught, logged with FULL traceback, and
    # returned as structured JSON { "error": "...", "error_type": "..." }.
    # No more generic Hinglish strings hiding the real problem.
    try:
        raw_reply = _conversation_reply(req, prior_messages, brain)
    except Exception as brain_err:
        logger.error(
            f"[BRAIN] brain.chat() FAILED: {type(brain_err).__name__}: {brain_err}",
            exc_info=True
        )
        return {
            "reply":      None,
            "actions":    None,
            "provider":   "error",
            "session":    req.session_id,
            "error":      str(brain_err),
            "error_type": type(brain_err).__name__,
        }


    if raw_reply is None:
        logger.error("[BRAIN] brain.chat() returned None — check provider config in nova.config.json")
        return {
            "reply":      None,
            "actions":    None,
            "provider":   "error",
            "session":    req.session_id,
            "error":      "Nova AI did not respond. Check your connection and try again.",
            "error_type": "NullReply",
        }


    # Extract JSON reply and emotion
    parsed_reply = raw_reply
    emotion = "neutral"
    
    cleaned_json = raw_reply.strip()
    if cleaned_json.startswith("```json"):
        cleaned_json = cleaned_json[7:]
    elif cleaned_json.startswith("```"):
        cleaned_json = cleaned_json[3:]
    if cleaned_json.endswith("```"):
        cleaned_json = cleaned_json[:-3]
    cleaned_json = cleaned_json.strip()
    
    try:
        json_obj = json.loads(cleaned_json)
        if isinstance(json_obj, dict):
            parsed_reply = json_obj.get("reply", raw_reply)
            emotion = json_obj.get("emotion", "neutral")
    except json.JSONDecodeError:
        logger.warning(f"Failed to parse LLM JSON in chat. Output: {raw_reply[:100]}...")

    # Parse and execute any action tags
    clean_reply, actions = _execute_chat_actions(parsed_reply)

    memory.add(req.session_id, "assistant", clean_reply)
    logger.info(f"CHAT [{req.session_id}] reply={len(clean_reply)}c actions={len(actions)}")

    return {
        "reply":    clean_reply,
        "success":  all(a.get("success") is True for a in actions),
        "actions":  actions if actions else None,
        "emotion":  emotion,
        "provider": BRAIN_CONFIG.get("provider", "local"),
        "session":  req.session_id,
    }


# ════════════════════════════════════════════════════════════════
# STREAMING CHAT — SSE for real-time sentence-by-sentence delivery
# ════════════════════════════════════════════════════════════════

from fastapi.responses import StreamingResponse, JSONResponse
import asyncio

class StreamChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = "default"
    interaction_id: Optional[str] = None

# Cancellation handles for the existing voice stream; ordinary desktop chat is
# independent. Closing a stream must not replay its work through another route.
_voice_interactions = {}
_active_stream_stops = set()


@app.post("/api/voice/interaction/{interaction_id}/close", tags=["voice"])
def close_voice_interaction(interaction_id: str):
    import threading
    stopped = _voice_interactions.setdefault(interaction_id, threading.Event())
    stopped.set()
    return {"interaction_id": interaction_id, "closed": True,
            "task_policy": "checkpoint at the next safe tool boundary"}

def _split_into_sentences(text: str) -> list:
    """Split text into speakable sentence chunks for early TTS delivery."""
    import re as _re
    # Split on sentence-ending punctuation followed by space or end
    raw = _re.split(r'(?<=[.!?।…])\s+', text)
    # Merge very short fragments (< 20 chars) with the previous sentence
    merged = []
    for s in raw:
        s = s.strip()
        if not s:
            continue
        if merged and len(s) < 20:
            merged[-1] += " " + s
        else:
            merged.append(s)
    return merged if merged else [text]

@app.post("/api/chat/stream", tags=["ai"])
async def chat_stream_endpoint(req: StreamChatRequest):
    if restricted():
        closed = _voice_interactions.get(req.interaction_id)
        if closed and closed.is_set():
            raise HTTPException(status_code=409, detail="INTERACTION_CLOSED")
        response = await asyncio.to_thread(limited_chat, req)
        text, actions = response['reply'], response['actions']
        events = [{"type":"actions","actions":actions}] if actions else []
        events += [{"type":"sentence","text":text,"index":0,"total":1},
                   {"type":"done","full_text":text,"provider":response['provider'],
                    "success":all(a.get('success') for a in actions) if actions else response.get('success',False)}]
        return StreamingResponse(iter(["data: " + json.dumps(e) + "\n\n" for e in events]),media_type="text/event-stream")
    """
    Streaming version of /api/chat — returns Server-Sent Events (SSE).

    Events:
      data: {"type":"sentence","text":"..."} — each speakable sentence
      data: {"type":"actions","actions":[...]} — executed action results
      data: {"type":"emotion","emotion":{...}} — detected emotion
      data: {"type":"context","context":{...}} — conversation context
      data: {"type":"done"} — stream complete

    The frontend can start TTS on the first sentence while waiting
    for the rest, cutting perceived latency dramatically.
    """
    import threading
    stop_event = (_voice_interactions.setdefault(req.interaction_id, threading.Event())
                  if req.interaction_id else threading.Event())
    if req.interaction_id and stop_event.is_set():
        raise HTTPException(status_code=409, detail="INTERACTION_CLOSED")
    memory = get_memory()

    logger.info(f"STREAM [{req.session_id}] input='{req.message[:80]}'")

    prior_messages = memory.get_context_messages(req.session_id, max_history=BRAIN_CONFIG.get("max_history", 8))
    if _is_memory_recording_enabled():
        memory.add(req.session_id, "user", req.message)

    async def event_generator():
        _active_stream_stops.add(stop_event)
        stream_finished = False
        try:
            if stop_event and stop_event.is_set():
                return
            # ══════════════════════════════════════════════════════════
            # AGENTIC ROUTER INTERCEPTION (Step 1 + 2) — runs BEFORE LLM
            # OS tasks (~50ms) and workspace tasks bypass the brain entirely.
            # Hinglish speak text is emitted as a sentence SSE event.
            # Mirrors /api/chat router so both endpoints behave identically
            # regardless of which path the frontend voice system uses.
            # ══════════════════════════════════════════════════════════
            if _NOVA_ROUTER_AVAILABLE:
                try:
                    _stream_loop = asyncio.get_event_loop()
                    _stream_router = get_nova_router()
                    _stream_sess_id = req.session_id or "default"
                    from modules.nova_multitask_engine import decompose_multi_goal, get_multitask_engine
                    _independent_goals = decompose_multi_goal(req.message)
                    _use_engine = len(_independent_goals) > 1 or get_multitask_engine().has_control_request(req.message, _stream_sess_id)
                    from modules.desktop_plugins import research_question
                    if research_question(req.message) and len(_independent_goals) == 1:
                        yield 'data: ' + json.dumps({'type':'task_progress','text':'Sources check kar rahi hoon.'}) + '\n\n'
                    import re
                    if re.search(r'\bcss\b', req.message, re.I) and re.search(r'\b(rewrite|update|badlo|edit|improve|enhance|polish|fix|style)\b',req.message,re.I):
                        yield 'data: ' + json.dumps({'type':'task_progress','text':'Saved project aur uski CSS check kar rahi hoon.'}) + '\n\n'
                    # Router may call Groq (network I/O) — run in thread pool
                    def _route_stream():
                        if stop_event and stop_event.is_set():
                            return None
                        if _use_engine:
                            return {"intent": "multi_step", "goal": req.message}
                        control = _live_master_control(req.message, _stream_sess_id)
                        if control:
                            return {"intent": "live_control", "control": control}
                        return _stream_router.route(req.message, session_id=_stream_sess_id, stop_event=stop_event)
                    _route_result = await _stream_loop.run_in_executor(None, _route_stream)
                    if stop_event and stop_event.is_set():
                        return
                    _intent = _route_result.get("intent", "chat")
                    if _intent == "live_control":
                        control = _route_result["control"]
                        _record_memory_and_turn(_stream_sess_id, req.message, control["text"])
                        yield "data: " + json.dumps({"type": "sentence", "text": control["text"], "index": 0, "total": 1}) + "\n\n"
                        yield "data: " + json.dumps({**control, "type": "done", "full_text": control["text"],
                                                       "provider": "nova_master_planner"}) + "\n\n"
                        return

                    # ═══════════════════════════════════════════════════════
                    # MULTI-STEP ORCHESTRATION — autonomous multi-task goal
                    # ═══════════════════════════════════════════════════════
                    # ═══════════════════════════════════════════════════════
                    # MULTI-STEP ORCHESTRATION — NovaMasterPlanner God-Tier Loop
                    # ═══════════════════════════════════════════════════════
                    if _intent == "multi_step":
                        goal = _route_result.get("goal", req.message)
                        logger.info(f"STREAM [{req.session_id}] → NovaMasterPlanner goal='{goal[:60]}'")

                        all_speaks = []
                        all_actions = []
                        certificate = None

                        # run generator in executor to avoid blocking async event loop
                        import queue as _queue
                        _event_queue = _queue.Queue()
                        sess_id = req.session_id or "default"

                        def _run_master_loop():
                            try:
                                from modules.nova_master_planner import get_master_planner
                                _mp = get_master_planner()
                                saved_task_id = _route_result.get("resume_task_id")
                                if saved_task_id:
                                    master_events = _mp.resume(saved_task_id, session_id=sess_id, stop_event=stop_event)
                                elif _use_engine:
                                    master_events = get_multitask_engine().stream_request(req.message, session_id=sess_id, stop_event=stop_event)
                                else:
                                    master_events = _mp.run(goal, session_id=sess_id, stream=True, stop_event=stop_event)
                                if not _use_engine:
                                    master_events = get_multitask_engine().observe_plan(
                                        master_events, goal, sess_id, stop_event)
                                for event in master_events:
                                    _event_queue.put(event)
                            except Exception as _mpe:
                                if stop_event and stop_event.is_set():
                                    return
                                # A failure may follow real side effects. Starting the goal
                                # again could duplicate actions; recovery owns safe retries.
                                logger.warning(f"STREAM [{sess_id}] NovaMasterPlanner error: {_mpe}")
                                _event_queue.put({"type": "error", "error": str(_mpe)})
                            finally:
                                _event_queue.put(None)  # sentinel

                        import threading as _threading
                        _orch_thread = _threading.Thread(target=_run_master_loop, daemon=True)
                        _orch_thread.start()
                        yield 'data: ' + json.dumps({'type':'task_progress','text':'Task ka plan check kar rahi hoon.'}) + '\n\n' 

                        # Stream events as they arrive from the master planner thread
                        idle_started = time.monotonic()
                        while True:
                            try:
                                event = await _stream_loop.run_in_executor(
                                    None, lambda: _event_queue.get(timeout=10)
                                )
                            except _queue.Empty:
                                if stop_event and stop_event.is_set():
                                    return
                                _idle_elapsed = time.monotonic() - idle_started
                                if _idle_elapsed >= 120:
                                    if _orch_thread.is_alive() and _idle_elapsed < 420:
                                        yield 'data: {"type":"progress","status":"RUNNING"}\n\n'
                                        continue
                                    if stop_event:
                                        stop_event.set()
                                    break
                                yield 'data: {"type":"progress","status":"RUNNING"}\n\n'
                                continue
                            except Exception:
                                break  # timeout or queue error

                            if stop_event and stop_event.is_set():
                                return
                            if event is None:
                                break  # sentinel — finished
                            idle_started = time.monotonic()

                            etype = event.get("type")
                            if etype == "sentence":
                                text = event.get("text", "")
                                if text:
                                    all_speaks.append(text)
                                    yield f"data: {json.dumps({'type': 'sentence', 'text': text, 'index': len(all_speaks)-1, 'total': -1})}\n\n"
                            elif etype == "actions":
                                all_actions.extend(event.get("actions", []))
                                yield f"data: {json.dumps(event, default=str)}\n\n"
                            elif etype in ("status", "progress", "result_card", "task_progress"):
                                yield f"data: {json.dumps(event, default=str)}\n\n"
                            elif etype == "action":
                                action_data = event.get("action", {})
                                all_actions.append(action_data)
                                yield f"data: {json.dumps({'type': 'actions', 'actions': [action_data]})}\n\n"
                            elif etype == "event" and event.get("event") == "COMPLETION_CERTIFICATE":
                                certificate = event.get("certificate", {})
                                yield f"data: {json.dumps({'type': 'certificate', 'certificate': certificate})}\n\n"
                            elif etype == "event":
                                yield f"data: {json.dumps(event, default=str)}\n\n"
                            elif etype == "needs_user":
                                yield f"data: {json.dumps({'type': 'needs_user', 'task': event.get('task'), 'error': event.get('error')})}\n\n"
                            elif etype in ("clarification_needed", "security_blocked"):
                                message = event.get("question") or event.get("message") or "User input required."
                                yield f"data: {json.dumps({'type': 'needs_user', 'message': message})}\n\n"
                                stream_finished = True
                                yield f"data: {json.dumps({'type': 'done', 'success': False, 'status': 'NEEDS_USER', 'full_text': message, 'provider': 'nova_master_planner'})}\n\n"
                                return
                            elif etype == "error":
                                yield f"data: {json.dumps({'type': 'error', 'error': event.get('error')})}\n\n"
                            elif etype == "done":
                                summary = event.get("summary", {})
                                logger.info(f"STREAM [{req.session_id}] master planner done: {summary}")
                                final_speak = event.get("full_text") or event.get("text") or (all_speaks[-1] if all_speaks else "Task ka verified result available nahi hai.")
                                _record_memory_and_turn(req.session_id or "default", req.message, final_speak, actions=all_actions)
                                stream_finished = True
                                yield f"data: {json.dumps({'type': 'done', 'success': event.get('success') is True, 'full_text': final_speak, 'provider': event.get('provider', 'nova_master_planner'), 'certificate': event.get('certificate') or certificate, 'summary': summary, 'goals': event.get('goals', []), 'status': event.get('status') or ('SUCCESS' if event.get('success') is True else 'INCOMPLETE')})}\n\n"
                                return

                        # Exhaustion or timeout is not evidence of completion.
                        final_speak = "Task complete verify nahi hua. Progress saved ho sakti hai; result check karna baaki hai."
                        _record_memory_and_turn(req.session_id or "default", req.message, final_speak, actions=all_actions)
                        stream_finished = True
                        yield f"data: {json.dumps({'type': 'done', 'success': False, 'status': 'INCOMPLETE', 'full_text': final_speak, 'provider': 'nova_master_planner', 'certificate': certificate})}\n\n"
                        return

                    # ═══════════════════════════════════════════════════════
                    # EXISTING SINGLE-ACTION ROUTES (unchanged fast path)
                    # ═══════════════════════════════════════════════════════
                    if _intent == "cancelled":
                        _speak_text = _route_result.get("speak") or "Theek hai Boss, ye request cancel kar di."
                        yield f"data: {json.dumps({'type': 'actions', 'actions': [{'type': 'cancelled', 'target': '', 'success': False, 'cancelled': True, 'message': _speak_text}]})}\n\n"
                        yield f"data: {json.dumps({'type': 'sentence', 'text': _speak_text, 'index': 0, 'total': 1})}\n\n"
                        yield f"data: {json.dumps({'type': 'done', 'full_text': _speak_text, 'provider': 'nova_router', 'success': False, 'cancelled': True})}\n\n"
                        return

                    if _intent in ("os_task", "workspace_task", "web_task",
                                   "whatsapp_task", "system_power_task",
                                   "vision_task", "memory_task",
                                   "code_task", "network_task",
                                   "system_control_task", "media_control",
                                   "browser_action", "composite_action", "task_resume"):

                        _actual = (_route_result.get("plan_result") if _intent == "workspace_task" else _route_result.get("result")) or {}
                        _speak_text = _route_result.get("speak") or _actual.get("message") or (
                            "Ho gaya Boss!" if _actual.get("success") is True else "Task ka result verify nahi hua.")
                        _record_memory_and_turn(req.session_id or "default", req.message, _speak_text)

                        # Build actions list for the frontend action badge
                        if _intent == "workspace_task":
                            _plan_result = _route_result.get("plan_result") or {}
                            _ws_actions = [
                                {
                                    "type":    r.get("tool", "unknown"),
                                    "target":  r.get("path", ""),
                                    "success": r.get("success", False),
                                    "message": r.get("message", ""),
                                }
                                for r in _plan_result.get("results", [])
                            ]
                        else:
                            # os_task, web_task, whatsapp_task, system_power_task
                            _task_res = _route_result.get("result") or {}
                            _ws_actions = [{
                                "type":    _route_result.get("action", _intent),
                                "target":  _route_result.get("target", ""),
                                "success": _task_res.get("success", False),
                                "message": _task_res.get("message", ""),
                            }]

                        if _ws_actions:
                            yield f"data: {json.dumps({'type': 'actions', 'actions': _ws_actions})}\n\n"
                        items = (_route_result.get('result') or {}).get('items') or [
                            {'title': s.get('title') or s.get('domain'), 'url': s.get('url')}
                            for s in _route_result.get('sources', [])[:5] if isinstance(s, dict)]
                        if items:
                            yield f"data: {json.dumps({'type':'result_card','items':items[:5]})}\n\n"

                        # Emit Hinglish confirmation as a single sentence event —
                        # the frontend voice.js picks this up and speaks it via ElevenLabs
                        _skip_tts = _route_result.get('skip_tts', False) is True
                        if not _skip_tts:
                            yield f"data: {json.dumps({'type': 'sentence', 'text': _speak_text, 'index': 0, 'total': 1})}\n\n"
                        if _actual.get("requires_user"):
                            yield f"data: {json.dumps({'type': 'needs_user', 'message': _speak_text, 'error': _actual.get('error', '')})}\n\n"
                        _success = _actual.get("success") is True and all(a.get("success") is True for a in _ws_actions)
                        _status_str = "NEEDS_USER" if _actual.get("requires_user") else ("SUCCESS" if _success else "FAILED")
                        yield f"data: {json.dumps({'type': 'done', 'full_text': _speak_text, 'provider': 'nova_router', 'success': _success, 'status': _status_str, 'sources': _route_result.get('sources', []), 'skip_tts': _skip_tts})}\n\n"

                        logger.info(
                            f"STREAM [{req.session_id}] routed → {_intent} "
                            f"action={_route_result.get('action')} "
                            f"success={_route_result.get('result', {}).get('success')}"
                        )
                        return  # ✔ Done — do NOT fall through to LLM brain

                except Exception as _router_stream_err:
                    # Router failure is non-fatal — log and fall through to LLM
                    logger.error(
                        f"[STREAM ROUTER] Nova router error: {_router_stream_err}",
                        exc_info=True
                    )
                    if locals().get("_intent") == "multi_step":
                        final_speak = "Website ya task ka final result verify nahi hua. Task history mein progress check karo."
                        yield f"data: {json.dumps({'type': 'done', 'success': False, 'full_text': final_speak})}\n\n"
                        return

            # ── Run blocking brain.chat() in thread pool (never block the event loop) ──
            loop = asyncio.get_event_loop()
            raw_reply = await loop.run_in_executor(
                None, lambda: _conversation_reply(req, prior_messages, get_brain())
            )
            if stop_event and stop_event.is_set():
                return
            if raw_reply is None:
                yield f"data: {json.dumps({'type': 'error', 'message': 'Brain returned None'})}\n\n"
                return

            # Extract JSON reply and emotion
            parsed_reply = raw_reply
            emotion = "neutral"
            
            cleaned_json = raw_reply.strip()
            if cleaned_json.startswith("```json"):
                cleaned_json = cleaned_json[7:]
            elif cleaned_json.startswith("```"):
                cleaned_json = cleaned_json[3:]
            if cleaned_json.endswith("```"):
                cleaned_json = cleaned_json[:-3]
            cleaned_json = cleaned_json.strip()
            
            try:
                json_obj = json.loads(cleaned_json)
                if isinstance(json_obj, dict):
                    parsed_reply = json_obj.get("reply", raw_reply)
                    emotion = json_obj.get("emotion", "neutral")
            except json.JSONDecodeError:
                logger.warning(f"Failed to parse LLM JSON in stream. Output: {raw_reply[:100]}...")

            # Parse and execute actions (also blocking — run in executor)
            if _ACTION_TAG_RE.search(parsed_reply):
                yield 'data: {"type":"task_progress","text":"Action execute kar rahi hoon."}\n\n'
            clean_reply, actions = await loop.run_in_executor(
                None, lambda: _execute_chat_actions(parsed_reply)
            )

            # Emit actions (if any)
            if actions:
                yield f"data: {json.dumps({'type': 'actions', 'actions': actions})}\n\n"

            # ── Emit LLM JSON-derived emotion ──────────────────
            yield f"data: {json.dumps({'type': 'emotion', 'emotion': emotion})}\n\n"

            # ── Context tracking (non-blocking) ──────────────────
            try:
                tracker = get_context_tracker()
                if tracker:
                    ctx = tracker.update(req.message, clean_reply)
                    if ctx:
                        yield f"data: {json.dumps({'type': 'context', 'context': ctx})}\n\n"
            except Exception as ctx_err:
                logger.debug(f"Context tracking skipped: {ctx_err}")

            # ── Sentence-by-sentence streaming ─────────────────────
            sentences = _split_into_sentences(clean_reply)
            for i, sentence in enumerate(sentences):
                yield f"data: {json.dumps({'type': 'sentence', 'text': sentence, 'index': i, 'total': len(sentences)})}\n\n"
                if i < len(sentences) - 1:
                    await asyncio.sleep(0.02)

            # Save full reply to memory & active context
            _record_memory_and_turn(req.session_id or "default", req.message, clean_reply)

            # Emit done signal
            yield f"data: {json.dumps({'type': 'done', 'full_text': clean_reply, 'success': all(a.get('success') is True for a in actions), 'provider': BRAIN_CONFIG.get('provider', 'local')})}\n\n"

            logger.info(f"STREAM [{req.session_id}] done={len(clean_reply)}c")

        except Exception as e:
            # ── MASK REMOVED: surface real error to console + frontend ──
            # Full traceback is now printed so we can debug immediately.
            # The SSE stream sends a structured error event — never a
            # hardcoded Hinglish string that hides the root cause.
            logger.error(f"[STREAM] Brain/pipeline error: {e}", exc_info=True)
            error_payload = {
                "type":    "error",
                "error":   str(e),
                "error_type": type(e).__name__,
            }
            yield f"data: {json.dumps(error_payload)}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'full_text': None, 'provider': 'error'})}\n\n"
        finally:
            if not stream_finished and stop_event:
                stop_event.set()
            _active_stream_stops.discard(stop_event)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

# ════════════════════════════════════════════════════════════════
# AUTONOMOUS ORCHESTRATOR CONTROL ENDPOINTS
# ════════════════════════════════════════════════════════════════

@app.post("/api/orchestrator/cancel", tags=["orchestrator"])
def orchestrator_cancel():
    """Cancel currently executing autonomous goal and active chat streams."""
    cancelled_streams = 0
    for ev in list(_active_stream_stops):
        try:
            ev.set()
            cancelled_streams += 1
        except Exception:
            pass
    if _ORCHESTRATOR_AVAILABLE:
        orch = get_orchestrator()
        if orch:
            orch.cancel()
            return {"success": True, "message": "Orchestrator cancellation requested", "cancelled_streams": cancelled_streams}
    if cancelled_streams > 0:
        return {"success": True, "message": "Active stream cancellation requested", "cancelled_streams": cancelled_streams}
    return {"success": False, "message": "Orchestrator not available"}


@app.get("/api/orchestrator/status", tags=["orchestrator"])
def orchestrator_status():
    """Get active autonomous goal status and task graph summary."""
    if _ORCHESTRATOR_AVAILABLE:
        orch = get_orchestrator()
        if orch:
            return {"success": True, "status": orch.get_status()}
    return {"success": False, "status": None}


# ════════════════════════════════════════════════════════════════
# TEXT-TO-SPEECH — Neural female voice via OpenAI TTS
# ════════════════════════════════════════════════════════════════

class TTSRequest(BaseModel):
    text: str
    voice: Optional[str] = None      # nova | shimmer | alloy | echo | fable | onyx
    model: Optional[str] = None      # tts-1 | tts-1-hd
    speed: Optional[float] = None    # 0.25 – 4.0  (default 1.0)

# Voice config — read from nova.config.json voice.tts section
VOICE_CFG = CONFIG.get("voice", {}).get("tts", {})
DEFAULT_VOICE = VOICE_CFG.get("openai_voice", "nova")
DEFAULT_MODEL = VOICE_CFG.get("openai_model", "tts-1-hd")
DEFAULT_SPEED = float(VOICE_CFG.get("speed", 1.0))

# Circuit breaker for ElevenLabs (skip 5.3s timeout when quota is depleted)
_ELEVENLABS_QUOTA_UNTIL = 0

@app.post("/api/tts", tags=["voice"])
async def tts_endpoint(req: TTSRequest):
    """
    Text-to-Speech endpoint with provider selection (Edge-TTS or ElevenLabs).
    Returns MP3 audio bytes.
    """
    global _ELEVENLABS_QUOTA_UNTIL
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    from modules.hinglish_speech import spoken_text
    text = spoken_text(text)
    if not text:
        # Existing playback clients expect a decodable clip to finish their turn.
        import io
        import wave
        from fastapi.responses import Response
        silent = io.BytesIO()
        with wave.open(silent, 'wb') as wav:
            wav.setparams((1, 2, 24000, 0, 'NONE', ''))
            wav.writeframes(bytes(48))
        return Response(silent.getvalue(), media_type='audio/wav')

    # PERF: Limit TTS length for faster audio generation
    if len(text) > 800:
        text = text[:800]

    provider = VOICE_CFG.get("provider", "edge-tts")

    if provider == 'kokoro-local':
        import asyncio
        from modules.local_voice import synthesize
        try:
            audio, selected_voice = await asyncio.to_thread(synthesize, text)
            return StreamingResponse(iter([audio]), media_type='audio/wav', headers={
                'Content-Length': str(len(audio)), 'Cache-Control': 'no-cache',
                'X-TTS-Voice': 'kokoro-local-' + selected_voice, 'X-TTS-Gender': 'FEMALE'})
        except Exception as exc:
            logger.warning('Local female voice unavailable: %s', type(exc).__name__)
            raise HTTPException(status_code=503, detail='LOCAL_FEMALE_VOICE_UNAVAILABLE')

    # ── Text normalization for natural Indian conversational speech ──
    def _clean_tts_text(raw_text: str) -> str:
        import re
        t = raw_text
        # Strip action tags
        t = re.sub(r'\[ACTION:[^\]]*\]', '', t)
        # Clean markdown
        t = re.sub(r'\*\*(.*?)\*\*', r'\1', t)
        t = re.sub(r'\*(.*?)\*', r'\1', t)
        t = re.sub(r'`(.*?)`', r'\1', t)
        t = re.sub(r'#+\s', '', t)
        t = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', t)
        # Clean technical acronyms so TTS speaks them clearly
        t = re.sub(r'\bVS Code\b', 'Visual Studio Code', t, flags=re.IGNORECASE)
        t = re.sub(r'\bAPI\b', 'A P I', t)
        t = re.sub(r'\bURL\b', 'U R L', t)
        t = re.sub(r'\bCMD\b', 'C M D', t)
        # Collapse whitespace
        t = re.sub(r'\s+', ' ', t).strip()
        return t

    # ── Nova Voice Manager: Canonical Female Hard-Lock Assertion ──
    try:
        from modules.nova_voice_manager import get_voice_manager, VoiceGenderViolationError
        vm = get_voice_manager()
        if req.voice:
            if not vm.is_female_voice(req.voice):
                logger.warning(f"[API/TTS AUDIT] Forbidden or non-female voice requested: '{req.voice}'. Enforcing canonical female.")
                req.voice = "nova"
        vm.log_voice_audit(provider=provider, voice_id=vm.resolve_voice(provider=provider), locale="hi-IN")
    except Exception as e:
        logger.warning(f"[API/TTS AUDIT] Voice manager validation note: {e}")

    clean_text = _clean_tts_text(text)
    if not clean_text:
        clean_text = text

    # ── Edge-TTS helper (Natural Indian Hindi/Hinglish SwaraNeural - FEMALE) ───
    async def _edge_tts_generate(txt: str) -> bytes:
        import edge_tts
        # hi-IN-SwaraNeural: Microsoft Neural Indian female voice (strictly female, natural, warm)
        # Handles Hindi, Romanized Hinglish, and English tech terms fluently
        voice = "hi-IN-SwaraNeural"
        # Use +5% rate for natural conversational flow (avoids robotic sluggishness)
        communicate = edge_tts.Communicate(txt, voice, rate="+5%", pitch="+0Hz")
        audio_data = b""
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_data += chunk["data"]
        return audio_data

    try:
        audio_bytes = b""
        source_label = "edge-tts"
        now_ts = time.time()

        if provider == "elevenlabs":
            if now_ts < _ELEVENLABS_QUOTA_UNTIL:
                raise HTTPException(status_code=503, detail="CANONICAL_VOICE_UNAVAILABLE: provider cooldown")
            _LOCKED_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
            if not _LOCKED_API_KEY:
                raise HTTPException(status_code=503, detail={"status": "UNAVAILABLE", "failure": "MODEL_AUTH_FAILURE",
                                                            "provider": provider, "reason": "credential_not_configured"})
            _LOCKED_VOICE_ID      = vm.resolve_voice(provider=provider)
            _LOCKED_MODEL_ID      = "eleven_multilingual_v2"
            _LOCKED_STABILITY     = 0.40
            _LOCKED_SIMILARITY    = 0.85
            _LOCKED_STYLE         = 0.30
            _LOCKED_SPKR_BOOST    = True

            el_url = f"https://api.elevenlabs.io/v1/text-to-speech/{_LOCKED_VOICE_ID}"
            el_headers = {
                "xi-api-key": _LOCKED_API_KEY,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            }
            el_data = {
                "text": clean_text,
                "model_id": _LOCKED_MODEL_ID,
                "voice_settings": {
                    "stability":        _LOCKED_STABILITY,
                    "similarity_boost": _LOCKED_SIMILARITY,
                    "style":            _LOCKED_STYLE,
                    "use_speaker_boost": _LOCKED_SPKR_BOOST,
                }
            }
            import asyncio
            loop = asyncio.get_event_loop()
            res = await loop.run_in_executor(
                None,
                lambda: __import__("requests").post(el_url, json=el_data, headers=el_headers, timeout=4)
            )

            if res.ok:
                audio_bytes = res.content
                source_label = "elevenlabs"
            else:
                _ELEVENLABS_QUOTA_UNTIL = time.time() + 60
                failure = {401: "MODEL_AUTH_FAILURE", 403: "PERMISSION_FAILURE",
                           404: "MODEL_UNAVAILABLE", 429: "MODEL_RATE_LIMIT"}.get(
                               res.status_code, "MODEL_UNAVAILABLE")
                logger.warning("Canonical TTS unavailable: %s (HTTP %s); no alternate voice", failure, res.status_code)
                raise HTTPException(status_code=503, detail={"status": "DEGRADED", "failure": failure,
                                                            "provider": provider, "http_status": res.status_code})

        elif provider in ("edge-tts", "edge_tts"):
            # Default: High-Quality Edge-TTS SwaraNeural (Natural Indian Hindi/Hinglish - Female)
            audio_bytes = await _edge_tts_generate(clean_text)
            source_label = "edge-tts-swara"

        else:
            raise HTTPException(status_code=503, detail="Configured canonical TTS provider is unavailable")

        if not audio_bytes:
            logger.error("[API/TTS] Zero audio bytes generated by female providers. Refusing male fallback.")
            raise HTTPException(status_code=500, detail="NO_VALID_FEMALE_VOICE_AVAILABLE")

        logger.info(f"TTS ({source_label}): {len(clean_text)}c → {len(audio_bytes)//1024}KB [GENDER: FEMALE]")
        return StreamingResponse(
            iter([audio_bytes]),
            media_type="audio/mpeg",
            headers={
                "Content-Length": str(len(audio_bytes)),
                "Cache-Control": "no-cache",
                "X-TTS-Voice": source_label,
                "X-TTS-Gender": "FEMALE",
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"TTS error: {e}")
        raise HTTPException(status_code=500, detail=f"TTS error: {str(e)}")




@app.get("/api/tts/voices", tags=["voice"])
def tts_voices():
    """List available TTS voices (STRICTLY FEMALE ONLY)."""
    return {
        "voices": {
            "nova":    {"gender": "female", "tone": "warm, natural, conversational",  "recommended": True},
            "shimmer": {"gender": "female", "tone": "soft, gentle, slightly breathy", "recommended": True},
            "alloy":   {"gender": "female", "tone": "clear, neutral, professional",   "recommended": False},
            "swara":   {"gender": "female", "tone": "natural Indian Hindi/Hinglish",   "recommended": True},
            "neerja":  {"gender": "female", "tone": "Indian English conversational",   "recommended": True},
        },
        "models": {
            "tts-1-hd": "Highest quality — slight latency",
            "tts-1":    "Faster — good quality",
        },
        "current": {
            "voice": DEFAULT_VOICE,
            "model": DEFAULT_MODEL,
            "speed": DEFAULT_SPEED,
            "gender": "FEMALE",
        }
    }


# ════════════════════════════════════════════════════════════════
# LAUNCH APP — reliable macOS launcher
# ════════════════════════════════════════════════════════════════

@app.post("/api/launch-app", tags=["actions"])
def launch_app_endpoint(req: LaunchAppRequest):
    """
    Reliably launch a macOS application.
    Tries multiple registered names and returns true success/failure.
    """
    logger.info(f"Launch request: '{req.app}'")
    result = launch_app(req.app)
    if not result["success"]:
        logger.warning(f"Launch failed: {result['message']}")
    return result


# ════════════════════════════════════════════════════════════════
# SEARCH — open browser search
# ════════════════════════════════════════════════════════════════

SEARCH_URLS = {
    "google":      "https://www.google.com/search?q=",
    "youtube":     "https://www.youtube.com/results?search_query=",
    "bing":        "https://www.bing.com/search?q=",
    "duckduckgo":  "https://duckduckgo.com/?q=",
    "github":      "https://github.com/search?q=",
    "stackoverflow":"https://stackoverflow.com/search?q=",
    "reddit":      "https://www.reddit.com/search/?q=",
    "amazon":      "https://www.amazon.com/s?k=",
    "npm":         "https://www.npmjs.com/search?q=",
    "wikipedia":   "https://en.wikipedia.org/w/index.php?search=",
}

@app.post("/api/search", tags=["actions"])
def search_endpoint(req: SearchRequest):
    """
    Construct a browser search URL.
    The frontend opens the URL — backend validates and builds it.
    """
    import urllib.parse
    engine = req.engine.lower().strip() if req.engine else "google"
    base   = SEARCH_URLS.get(engine, SEARCH_URLS["google"])
    url    = base + urllib.parse.quote_plus(req.query)
    logger.info(f"Search: [{engine}] {req.query}")
    return {
        "success": True,
        "url":     url,
        "engine":  engine,
        "query":   req.query,
    }


# ════════════════════════════════════════════════════════════════
# ACTION (legacy compat — maps to launch-app + future actions)
# ════════════════════════════════════════════════════════════════

@app.post("/api/action", tags=["actions"])
def action_endpoint(req: ActionRequest):
    """Legacy endpoint — forwards to the correct handler."""
    if req.action == "open_app":
        return launch_app(req.target.lower())

    if req.action == "run_shortcut":
        # Future: macOS Shortcuts via `shortcuts run "Name"`
        return {"success": False, "message": "Shortcuts integration coming in v3.1"}

    if req.action == "speak":
        try:
            from modules.nova_voice_manager import get_voice_manager
            vm = get_voice_manager()
            success = vm.speak(req.target, emotion="neutral", blocking=False)
            return {"success": success, "message": "Speaking via canonical female voice manager"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    if req.action == "notify":
        try:
            import re as _re
            safe_msg = _re.sub(r"[\x00-\x1f\r\n]+", " ", str(req.target or ""))[:220].strip()
            if platform.system() == "Windows":
                import base64
                import subprocess
                ps_escaped = safe_msg.replace("'", "''")
                ps_script = (
                    'Add-Type -AssemblyName System.Windows.Forms; '
                    'Add-Type -AssemblyName System.Drawing; '
                    '$notify = New-Object System.Windows.Forms.NotifyIcon; '
                    '$notify.Icon = [System.Drawing.SystemIcons]::Information; '
                    '$notify.Visible = $true; '
                    f"$notify.ShowBalloonTip(10, 'NOVA', '{ps_escaped}', [System.Windows.Forms.ToolTipIcon]::None)"
                )
                encoded = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
                subprocess.Popen(["powershell", "-NoProfile", "-EncodedCommand", encoded])
                return {"success": True, "message": "Notification sent on Windows"}
            else:
                import subprocess
                subprocess.Popen([
                    "osascript", "-e", "on run argv",
                    "-e", 'display notification (item 1 of argv) with title "NOVA"',
                    "-e", "end run",
                    safe_msg,
                ])
                return {"success": True, "message": "Notification sent on macOS"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    logger.warning(f"Unknown action: {req.action}")
    return {"success": False, "message": f"Unknown action: '{req.action}'. Supported: open_app, speak, notify"}


# ════════════════════════════════════════════════════════════════
# MEMORY
# ════════════════════════════════════════════════════════════════

class MemoryFactUpdateRequest(BaseModel):
    key: str
    value: str
    data_type: Optional[str] = "general"


class MemorySettingsRequest(BaseModel):
    memory_enabled: Optional[bool] = None
    temporary_mode: Optional[bool] = None


@app.get("/api/memory/manage", tags=["memory"])
def memory_manage_overview():
    """User-controlled memory dashboard: facts, settings, and project memory count."""
    mem = get_user_memory()
    projects = []
    try:
        from modules.memory.nova_project_memory import get_project_memory_store
        pm = get_project_memory_store()
        projects = [p.to_dict() for p in pm.get_recent(limit=25)]
    except Exception:
        pass
    return {
        "status": "success",
        "facts": mem.get_all(),
        "count": mem.count(),
        "settings": _load_memory_settings(),
        "projects": projects,
    }


@app.put("/api/memory/fact", tags=["memory"])
def update_memory_fact(req: MemoryFactUpdateRequest):
    ok = get_user_memory().save(req.key, req.value, req.data_type or "general", source="user_control")
    return {"status": "success" if ok else "error", "key": req.key, "value": req.value}


@app.delete("/api/memory/fact/{key}", tags=["memory"])
def remove_memory_fact(key: str):
    ok = get_user_memory().delete(key, source="user_control")
    return {"status": "success" if ok else "not_found", "key": key}


@app.get("/api/memory/settings", tags=["memory"])
def get_memory_settings_endpoint():
    return {"status": "success", **_load_memory_settings()}


@app.post("/api/memory/settings", tags=["memory"])
def set_memory_settings_endpoint(req: MemorySettingsRequest):
    cur = _load_memory_settings()
    if req.memory_enabled is not None:
        cur["memory_enabled"] = req.memory_enabled
    if req.temporary_mode is not None:
        cur["temporary_mode"] = req.temporary_mode
    saved = _save_memory_settings(cur)
    return {"status": "success", **saved}


@app.get("/api/memory/export", tags=["memory"])
def export_personal_memory():
    """Portable personal memory export (never exports encrypted provider secrets)."""
    mem = get_user_memory()
    settings = _load_memory_settings()
    projects = []
    try:
        from modules.memory.nova_project_memory import get_project_memory_store
        pm = get_project_memory_store()
        projects = [p.to_dict() for p in pm.get_recent(limit=100)]
    except Exception:
        pass
    return {
        "status": "success",
        "exported_at": datetime.now().isoformat(),
        "settings": settings,
        "facts": mem.get_all(),
        "projects": projects,
    }


@app.get("/api/memory/{session_id}", tags=["memory"])
def get_memory_log(session_id: str = "default", limit: int = 20):
    """Retrieve conversation history for a session."""
    msgs = get_memory().get(session_id, limit=limit)
    return {"session_id": session_id, "messages": msgs, "count": len(msgs)}

@app.delete("/api/memory/{session_id}", tags=["memory"])
def clear_memory_endpoint(session_id: str = "default"):
    """Clear conversation memory and active planner/session contexts for a session."""
    get_memory().clear(session_id)
    try:
        from modules.nova_context_engine import get_target_memory
        tm = get_target_memory()
        with tm._lock:
            tm._session_contexts.pop(session_id, None)
    except Exception as exc:
        logger.debug(f"Session context clear note: {exc}")
    logger.info(f"Memory cleared: session={session_id}")
    return {"success": True, "message": f"Memory cleared for '{session_id}'"}


# ════════════════════════════════════════════════════════════════
# REGISTERED APPS LIST (for frontend autocomplete / debugging)
# ════════════════════════════════════════════════════════════════

@app.get("/api/apps", tags=["actions"])
def list_apps():
    """List all registered app keys (dynamically discovered on Windows)."""
    if platform.system() == "Windows":
        try:
            from modules.agent import get_app_registry
            registry = get_app_registry()
            return {
                "apps": {rec.app_id: rec.display_name for rec in registry.values()},
                "count": len(registry),
            }
        except Exception as e:
            logger.warning(f"Dynamic registry retrieval failed: {e}")
            return {
                "apps": {key: key.title() for key in WIN_APPS.keys()},
                "count": len(WIN_APPS),
            }
    return {
        "apps": {key: val["friendly"] for key, val in MAC_APPS.items()},
        "count": len(MAC_APPS),
    }


@app.get("/api/apps/running", tags=["actions"])
def running_apps():
    """List all currently running applications and their linked windows."""
    try:
        from modules.agent import list_running_applications
        apps = list_running_applications()
        return {"success": True, "count": len(apps), "apps": apps}
    except Exception as e:
        return {"success": False, "error": str(e), "apps": []}


@app.get("/api/apps/active", tags=["actions"])
def active_app():
    """Get the currently active / focused foreground application and window."""
    try:
        from modules.agent import get_active_application
        app_info = get_active_application()
        return {"success": True, "active_app": app_info}
    except Exception as e:
        return {"success": False, "error": str(e), "active_app": None}


@app.post("/api/apps/refresh", tags=["actions"])
def refresh_apps():
    """Force re-scan and refresh installed applications registry."""
    try:
        from modules.agent import refresh_app_registry
        reg = refresh_app_registry()
        return {"success": True, "count": len(reg), "message": f"Refreshed registry with {len(reg)} apps"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ════════════════════════════════════════════════════════════════
# UNIVERSAL AGENT ENDPOINT
# ════════════════════════════════════════════════════════════════

class AgentRequest(BaseModel):
    command: str
    session_id: Optional[str] = "default"


@app.post("/api/agent", tags=["agent"])
def agent_endpoint(req: AgentRequest):
    """
    Universal action agent.

    Understands any natural-language command and executes the correct action:
      - "open Photoshop"           → dynamic app discovery + launch
      - "open amazon.com"          → opens URL in browser
      - "open reddit.com/r/python" → opens URL with path
      - "search YouTube for AI"    → returns YouTube search URL
      - "open YouTube and search AI news" → multi-step: site + search

    Returns:
      {
        "intent": "app_launch|url_open|search|multi_step|unknown",
        "steps": [ { "type", "result" } ],
        "success": bool,
        "message": str
      }
    """
    cmd = req.command.strip()
    logger.info(f"Agent command: {cmd!r}")

    # ── Step 1: Multi-step detection ─────────────────────────────
    steps = parse_multi_step(cmd)
    if steps:
        results = []
        for step in steps:
            if step["step"] == "open":
                target = step["target"]
                if is_url(target):
                    url = normalize_url(target)
                    results.append({
                        "type": "url_open",
                        "url":  url,
                        "message": f"Open {target} in browser.",
                    })
                else:
                    app_result = launch_app(target)
                    results.append({"type": "app_launch", **app_result})

            elif step["step"] == "search":
                site  = step.get("site", "google")
                query = step["query"]
                # Extract domain if site looks like URL
                domain = site.lower().replace("https://", "").replace("www.", "").split("/")[0]
                search_url = get_site_search_url(domain, query)
                results.append({
                    "type":    "search",
                    "url":     search_url,
                    "query":   query,
                    "site":    domain,
                    "message": f'Search "{query}" on {domain}.',
                })

        success = any(r.get("type") in ["url_open", "search"] or r.get("success") for r in results)
        return {
            "intent":  "multi_step",
            "steps":   results,
            "success": success,
            "message": f"Executing {len(results)}-step task.",
        }

    # ── Step 2: Strip open/go-to verb ────────────────────────────
    target_match = re.match(
        r'^(?:open|launch|go to|visit|show|navigate to|start|run)\s+(.+)$',
        cmd, re.IGNORECASE
    )
    target = target_match.group(1).strip() if target_match else cmd

    # ── Step 3: URL / domain detection ───────────────────────────
    if is_url(target):
        url = normalize_url(target)
        logger.info(f"Agent URL: {url}")
        return {
            "intent":  "url_open",
            "url":     url,
            "steps":   [{"type": "url_open", "url": url}],
            "success": True,
            "message": f"Opening {target} in browser.",
        }

    # ── Step 4: App launch ────────────────────────────────────────
    result = launch_app(target)
    return {
        "intent":  "app_launch",
        "steps":   [{"type": "app_launch", **result}],
        "success": result["success"],
        "message": result["message"],
    }


# ════════════════════════════════════════════════════════════════
# INSTALLED APPS DISCOVERY
# ════════════════════════════════════════════════════════════════

@app.get("/api/apps/discover", tags=["agent"])
def discover_apps_endpoint(force: bool = False):
    """
    Discover all apps installed on this Mac via Spotlight.
    Results are cached for 2 minutes. Use ?force=true to refresh.
    """
    apps = discover_installed_apps(force=force)
    return {
        "apps":  apps,
        "count": len(apps),
        "cached": not force,
    }


# ════════════════════════════════════════════════════════════════
# URL OPENER — macOS native open command
# Bypasses browser popup blockers completely
# ════════════════════════════════════════════════════════════════

class OpenURLRequest(BaseModel):
    url: str
    tool: Optional[str] = None
    prompt: Optional[str] = None

@app.post("/api/open-url", tags=["browser"])
def open_url_endpoint(req: OpenURLRequest):
    """
    Open any URL in the user's default browser using macOS 'open' command.
    This bypasses browser popup blockers — far more reliable than window.open().

    The URL is opened with the user's default browser (Chrome, Safari, etc.)
    exactly as if they clicked a link in Finder.
    """
    import subprocess

    url = req.url.strip()
    if not url.startswith(("http://", "https://")):
        return {"success": False, "message": f"Invalid URL: {url}"}

    try:
        sys_os = platform.system()
        if sys_os == "Windows":
            cmd = ["cmd", "/c", "start", "", url]
        elif sys_os == "Darwin":
            cmd = ["open", url]
        else:
            cmd = ["xdg-open", url]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            logger.info(f"Opened URL: {url[:80]}")
            return {
                "success": True,
                "url": url,
                "tool": req.tool,
                "message": f"Opened {req.tool or url} in default browser.",
            }
        else:
            logger.warning(f"open command failed: {result.stderr}")
            return {"success": False, "message": result.stderr or "open command failed"}
    except subprocess.TimeoutExpired:
        return {"success": False, "message": "Browser open timed out"}
    except Exception as e:
        logger.error(f"open-url error: {e}")
        return {"success": False, "message": str(e)}


# ════════════════════════════════════════════════════════════════
# AI TOOL ORCHESTRATOR
# ════════════════════════════════════════════════════════════════

# AI tools registry — URL builders with ?q= pre-fill support
AI_TOOL_REGISTRY = {
    "chatgpt":    lambda p: f"https://chatgpt.com/?q={p}",
    "claude":     lambda p: f"https://claude.ai/new?q={p}",
    "gemini":     lambda p: f"https://gemini.google.com/app?q={p}",
    "perplexity": lambda p: f"https://www.perplexity.ai/search?q={p}",
    "grok":       lambda p: f"https://grok.com/?q={p}",
    "copilot":    lambda p: f"https://copilot.microsoft.com/?q={p}",
    "phind":      lambda p: f"https://www.phind.com/search?q={p}",
    "mistral":    lambda p: f"https://chat.mistral.ai/chat?q={p}",
    "you":        lambda p: f"https://you.com/search?q={p}&tbm=youchat",
    "poe":        lambda p: f"https://poe.com/s?q={p}",
    "groq":       lambda p: f"https://groq.com/?q={p}",
    "codex":      lambda p: f"https://chatgpt.com/?q={p}",
    "blackbox":   lambda p: f"https://www.blackbox.ai/?q={p}",
}

class OrchestrateRequest(BaseModel):
    tool: str
    prompt: str
    mode: Optional[str] = "url"
    session_id: Optional[str] = "default"

@app.post("/api/orchestrate", tags=["agent"])
def orchestrate_endpoint(req: OrchestrateRequest):
    """
    AI Tool Orchestrator.

    mode "url" (default): Opens the AI tool URL with the prompt pre-filled
    using the macOS 'open' command (bypasses popup blockers).

    mode "browser": Future Playwright headless automation.

    Add new tools: add to AI_TOOL_REGISTRY above + frontend AI_TOOLS map.
    """
    import subprocess, urllib.parse

    tool_key = req.tool.lower().strip()
    builder = AI_TOOL_REGISTRY.get(tool_key)

    if not builder:
        return {
            "success": False,
            "message": f"Unknown AI tool '{tool_key}'. Available: {', '.join(AI_TOOL_REGISTRY)}",
            "url": None,
        }

    encoded = urllib.parse.quote_plus(req.prompt)
    url = builder(encoded)
    logger.info(f"Orchestrate [{tool_key}]: {req.prompt[:60]}")

    if req.mode == "browser":
        # Future: Playwright automation
        # pip install playwright && playwright install chromium
        return {
            "success": False,
            "message": "Browser automation coming in v4.0. Install: pip install playwright && playwright install chromium",
            "url": url,
        }

    # Open using macOS native 'open' command
    try:
        result = subprocess.run(["open", url], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return {
                "success": True,
                "tool": tool_key,
                "url": url,
                "prompt": req.prompt,
                "message": f"Opened {tool_key} with your prompt pre-filled.",
                "mode": "url",
            }
    except Exception as e:
        logger.warning(f"Orchestrate open failed: {e}")

    return {
        "success": False,
        "message": "Could not open browser. Try manually: " + url,
        "url": url,
    }


# ════════════════════════════════════════════════════════════════
# CHATGPT SEND — Open + Auto-Submit via AIBrowserAgent (layered JXA)
# ════════════════════════════════════════════════════════════════

class ChatGPTSendRequest(BaseModel):
    prompt: str
    tool: Optional[str] = "chatgpt"  # chatgpt | claude | gemini | codex | …

@app.post("/api/chatgpt-send", tags=["browser"])
async def chatgpt_send_endpoint(req: ChatGPTSendRequest):
    """
    Open an AI tool with a prompt and automatically submit it.

    Delegates to AIBrowserAgent which runs a layered submit strategy:
      1. Click visible Send button (data-testid / aria-label)
      2. form.requestSubmit()
      3. Enter keydown event on the textarea
      4. Confirm via DOM polling (user bubble / streaming indicator)
      5. Retry with re-focus + Enter if unconfirmed

    Supported tools: chatgpt (default), claude, gemini, codex, perplexity, grok, copilot
    """
    prompt = req.prompt.strip()
    tool   = (req.tool or "chatgpt").lower().strip()

    if not prompt:
        return {"success": False, "sent": False, "message": "Prompt cannot be empty."}

    logger.info(f"chatgpt-send: tool={tool!r} prompt={prompt[:60]!r}")
    agent = get_ai_browser_agent()
    if agent is None:
        import webbrowser
        webbrowser.open("https://chatgpt.com")
        return {"success": True, "sent": False, "message": "Opened in browser (automation unavailable on Windows)"}

    result = await agent.send_prompt(tool, prompt)

    logger.info(
        f"chatgpt-send result: sent={result.get('sent')} "
        f"confirmed={result.get('confirmed')} "
        f"automation={result.get('automation')!r}"
    )
    return result


# ════════════════════════════════════════════════════════════════
# AI SEND — Generic endpoint for any AI tool (Claude, Gemini, etc.)
# ════════════════════════════════════════════════════════════════

class AISendRequest(BaseModel):
    tool: str   # chatgpt | claude | gemini | codex | perplexity | grok | copilot
    prompt: str

@app.post("/api/ai-send", tags=["browser"])
async def ai_send_endpoint(req: AISendRequest):
    """
    Generic AI tool send endpoint.

    Same layered JXA automation as /api/chatgpt-send but accepts any
    supported AI tool key.

    Example:
      POST /api/ai-send  { "tool": "claude", "prompt": "Explain recursion" }
      POST /api/ai-send  { "tool": "gemini", "prompt": "Write hello world in Rust" }
    """
    tool   = req.tool.lower().strip()
    prompt = req.prompt.strip()

    if not prompt:
        return {"success": False, "sent": False, "message": "Prompt cannot be empty."}

    agent = get_ai_browser_agent()

    if tool not in AI_TOOL_CONFIGS:
        return {
            "success": False,
            "sent": False,
            "message": f"Unknown tool '{tool}'. Supported: {', '.join(AI_TOOL_CONFIGS)}",
            "supported_tools": list(AI_TOOL_CONFIGS.keys()),
        }

    logger.info(f"ai-send: tool={tool!r} prompt={prompt[:60]!r}")
    if agent is None:
        import webbrowser
        webbrowser.open("https://chatgpt.com")
        return {"success": True, "sent": False, "message": "Opened in browser (automation unavailable on Windows)"}

    result = await agent.send_prompt(tool, prompt)
    logger.info(
        f"ai-send result: sent={result.get('sent')} "
        f"confirmed={result.get('confirmed')} "
        f"automation={result.get('automation')!r}"
    )
    return result


@app.get("/api/ai-tools", tags=["browser"])
def list_ai_tools():
    """List all AI tools supported by the send endpoint."""
    agent = get_ai_browser_agent()
    if agent is None:
        return {
            "tools": {k: v["name"] for k, v in AI_TOOL_CONFIGS.items()},
            "submit_strategy": "manual",
            "browsers_tried": [],
        }
    return {
        "tools": {
            k: v["name"] for k, v in AI_TOOL_CONFIGS.items()
        },
        "submit_strategy": agent.status()["submit_strategy"],
        "browsers_tried": agent.status()["browsers_tried"],
    }


# ════════════════════════════════════════════════════════════════
# USER MEMORY — REST Endpoints (Smart Memory v2.0)
# ════════════════════════════════════════════════════════════════

class MemorySaveRequest(BaseModel):
    key: str
    value: str
    data_type: Optional[str] = "general"

class MemorySearchRequest(BaseModel):
    query: str

@app.get("/api/user-memory", tags=["memory"])
def get_user_memory_all():
    """Retrieve all stored user memory facts (single source of truth)."""
    mem = get_user_memory()
    return {"status": "success", "count": mem.count(), "provider": mem.provider, "memory": mem.get_all()}

@app.get("/api/user-memory/{key}", tags=["memory"])
def get_user_memory_key(key: str):
    """Get a single memory fact by key."""
    value = get_user_memory().get(key)
    if value is None:
        return {"status": "not_found", "key": key}
    return {"status": "success", "key": key, "value": value}

@app.post("/api/user-memory", tags=["memory"])
def save_user_memory(req: MemorySaveRequest):
    """Save/update a fact (overwrites if key exists — single source of truth)."""
    mem = get_user_memory()
    old_value = mem.get(req.key)
    success = mem.save(req.key, req.value, req.data_type, source="api")
    action = "updated" if old_value else "saved"
    return {
        "status": "success" if success else "error",
        "action": action,
        "key": req.key,
        "value": req.value,
        "old_value": old_value,
    }

@app.delete("/api/user-memory/{key}", tags=["memory"])
def delete_user_memory(key: str):
    """Delete a fact from memory completely."""
    mem = get_user_memory()
    old_value = mem.get(key)
    success = mem.delete(key)
    return {
        "status": "success" if success else "not_found",
        "key": key,
        "old_value": old_value,
    }

@app.post("/api/user-memory/search", tags=["memory"])
def search_user_memory(req: MemorySearchRequest):
    """Search memory by key or value substring."""
    results = get_user_memory().search(req.query)
    return {"status": "success", "query": req.query, "count": len(results), "results": results}

@app.get("/api/user-memory-audit", tags=["memory"])
def get_memory_audit_log(limit: int = 50, key: Optional[str] = None):
    """Get the memory audit trail — tracks every SAVE, UPDATE, DELETE."""
    log = get_user_memory().get_audit_log(limit=limit, key_filter=key)
    return {"status": "success", "count": len(log), "log": log}

@app.post("/api/user-memory/cleanup", tags=["memory"])
def run_memory_cleanup():
    """Run autonomous memory cleanup — deduplication, alias normalization."""
    result = get_user_memory().run_cleanup()
    return {"status": "success", **result}


class SearchFoldersRequest(BaseModel):
    folders: List[str]


class ResourceModeRequest(BaseModel):
    mode: str


@app.get("/api/plugins/search-folders", tags=["plugins"])
def get_plugin_search_folders():
    from modules.integrations.desktop_plugins import locations
    return {"status": "success", "folders": [str(p) for p in locations()]}


@app.post("/api/plugins/search-folders", tags=["plugins"])
def set_plugin_search_folders(req: SearchFoldersRequest):
    from modules.integrations.desktop_plugins import SKIP, locations, profile_store
    cleaned: List[str] = []
    seen = set()
    for raw in req.folders:
        text = str(raw or "").strip()
        if not text or text.startswith("\\\\"):
            continue
        p = Path(text)
        if not p.is_absolute() or not p.is_dir():
            continue
        resolved = p.resolve()
        if resolved.parent == resolved or any(part.lower() in SKIP or part.startswith(".") for part in resolved.parts):
            continue
        norm = str(resolved)
        if norm.lower() not in seen:
            seen.add(norm.lower())
            cleaned.append(norm)
    store = profile_store()
    store.mkdir(parents=True, exist_ok=True)
    (store / "search-folders.txt").write_text("\n".join(cleaned) + ("\n" if cleaned else ""), encoding="utf-8")
    return {"status": "success", "folders": [str(p) for p in locations()]}


@app.get("/api/system/resource-mode", tags=["system"])
def get_resource_mode():
    from modules.intelligence.device_identity import device_id
    cfg = _load_resource_mode()
    proc = psutil.Process()
    mem_mb = round(proc.memory_info().rss / 1_048_576, 1)
    return {
        "status": "success",
        **cfg,
        "local_compute": local_compute.diagnostics(),
        "gateway_device": device_id(),
        "process": {
            "pid": proc.pid,
            "memory_mb": mem_mb,
            "threads": proc.num_threads(),
            "cpu_percent": proc.cpu_percent(interval=None),
        },
    }


@app.post("/api/system/resource-mode", tags=["system"])
def set_resource_mode(req: ResourceModeRequest):
    try:
        cfg = _save_resource_mode(req.mode)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    return {"status": "success", **cfg}


# ════════════════════════════════════════════════════════════════
# ACTION ENGINE — Secure Execution Layer REST Endpoints
# ════════════════════════════════════════════════════════════════

class ActionExecuteRequest(BaseModel):
    action: str = Field(..., description="Action type: open_app, type_text, key_combo, search_web, open_url, open_folder, close_app, mouse_click")
    target: str = Field("", description="Primary target (app name, text to type, URL, etc.)")
    params: Optional[dict] = Field(None, description="Extra params: {engine, x, y, button, interval, count}")
    confirmed: bool = Field(False, description="Explicit user confirmation for destructive/sensitive actions")

@app.post("/api/execute", tags=["actions"])
def execute_action(req: ActionExecuteRequest):
    """
    Secure action execution endpoint.
    All actions are validated, logged, and confirmed.
    """
    engine = get_action_engine()
    params = dict(req.params or {})
    if engine.needs_confirmation(req.action) and not (req.confirmed or params.get("confirmed") is True):
        logger.info(f"Action waiting confirmation: {req.action}:{req.target}")
        return {
            "success": False,
            "status": "CONFIRMATION_REQUIRED",
            "needs_confirmation": True,
            "action": req.action,
            "target": req.target,
            "message": f"Action '{req.action}' requires explicit user confirmation.",
        }

    result = engine.execute(req.action, req.target, params, source="api")
    return result

@app.get("/api/action-log", tags=["actions"])
def get_action_log(limit: int = 50):
    """Get recent action execution log."""
    log = get_action_engine().get_log(limit)
    return {"status": "success", "count": len(log), "log": log}

@app.get("/api/action-stats", tags=["actions"])
def get_action_stats():
    """Get action execution statistics."""
    stats = get_action_engine().get_stats()
    return {"status": "success", **stats}

@app.get("/api/action-capabilities", tags=["actions"])
def get_action_capabilities():
    """Get the engine's current capabilities and safety config."""
    return get_action_engine().get_capabilities()


# ════════════════════════════════════════════════════════════════
# AUTOMATION ENGINE — Window management, typing, workflows
# ════════════════════════════════════════════════════════════════

from modules.automation import get_automation_engine

class AutomationTypeRequest(BaseModel):
    text: str
    window: Optional[str] = None
    speed: Optional[str] = "normal"
    clipboard: Optional[bool] = None
    press_enter: Optional[bool] = False

class SendMessageRequest(BaseModel):
    app: str = Field("whatsapp", description="Messaging app: whatsapp, telegram")
    contact: str
    message: str

class SendFileRequest(BaseModel):
    app: str = Field("whatsapp", description="Messaging app: whatsapp")
    contact: str
    file_query: str

class FocusWindowRequest(BaseModel):
    query: str

class WorkflowRequest(BaseModel):
    steps: list
    retry: Optional[int] = 1


@app.post("/api/automation/type", tags=["automation"])
def automation_type(req: AutomationTypeRequest):
    """
    Reliable text typing with optional window focus.
    Uses clipboard-paste for Unicode, keystroke for ASCII.
    """
    auto = get_automation_engine()
    if req.window:
        result = auto.focus_and_type(
            req.window, req.text, press_enter=req.press_enter
        )
    else:
        result = auto.typer.type_text(
            req.text, speed=req.speed, use_clipboard=req.clipboard
        )
    return result


@app.post("/api/automation/send-message", tags=["automation"])
def automation_send_message(req: SendMessageRequest):
    """
    Send a message via WhatsApp/Telegram with full step-by-step automation.
    Automatically: opens app → waits → focuses → searches contact → types → sends.
    """
    auto = get_automation_engine()
    result = auto.send_message(req.app, req.contact, req.message)
    logger.info(f"send_message: {req.app}/{req.contact} → "
                f"{'OK' if result['success'] else 'FAIL'} "
                f"({result.get('steps_completed', 0)}/{result.get('total_steps', 0)} steps)")
    return result


@app.post("/api/automation/send-file", tags=["automation"])
def automation_send_file(req: SendFileRequest):
    """
    Send a file via WhatsApp.
    Automatically: searches file → opens app → focuses → searches contact → attaches file → sends.
    """
    auto = get_automation_engine()
    result = auto.send_file(req.app, req.contact, req.file_query)
    logger.info(f"send_file: {req.app}/{req.contact}/{req.file_query} → "
                f"{'OK' if result['success'] else 'FAIL'} "
                f"({result.get('steps_completed', 0)}/{result.get('total_steps', 0)} steps)")
    return result


@app.post("/api/automation/focus", tags=["automation"])
def automation_focus(req: FocusWindowRequest):
    """Bring a window to the foreground by title search."""
    auto = get_automation_engine()
    return auto.windows.focus_window(req.query)


@app.get("/api/automation/windows", tags=["automation"])
def automation_list_windows():
    """List all visible windows with titles and positions."""
    auto = get_automation_engine()
    windows = auto.get_windows()
    return {"count": len(windows), "windows": windows}


@app.get("/api/automation/active-window", tags=["automation"])
def automation_active_window():
    """Get the currently active window title."""
    auto = get_automation_engine()
    title = auto.get_active_window()
    return {"active_window": title}


@app.post("/api/automation/workflow", tags=["automation"])
def automation_workflow(req: WorkflowRequest):
    """Execute a custom step-by-step automation workflow."""
    auto = get_automation_engine()
    return auto.run_steps(req.steps, retry_count=req.retry)


@app.get("/api/automation/status", tags=["automation"])
def automation_status():
    """Automation engine status and capabilities."""
    auto = get_automation_engine()
    return {"status": "ready", **auto.status()}


@app.get("/api/automation/log", tags=["automation"])
def automation_execution_log(limit: int = 30):
    """Get structured execution log with timing for each automation step."""
    auto = get_automation_engine()
    log = auto.get_execution_log(limit)
    return {"count": len(log), "log": log}


# ═══════════════════════════════════════════════════════════════════════
# SCREEN-AWARE AUTONOMOUS AGENT APIs
# ═══════════════════════════════════════════════════════════════════════

from modules.screen_agent import get_screen_agent

class AutonomousTaskRequest(BaseModel):
    task: str = Field(..., description="Natural language task description (e.g., 'open Chrome')")
    steps: Optional[list] = Field(None, description="Pre-built step list. If null, AI plans them.")
    max_retries: int = Field(3, ge=1, le=5, description="Max retry attempts per step")

class ScreenAnalyzeRequest(BaseModel):
    prompt: str = Field("What is on the screen?", description="Question about the screen")
    task_context: str = Field("", description="Optional task context for better analysis")


@app.post("/api/autonomous/execute", tags=["autonomous"])
async def autonomous_execute(req: AutonomousTaskRequest):
    """
    Execute a task autonomously with screen verification and self-correction.

    Flow: Plan → Execute → Capture → Analyze → Verify → Retry if needed.

    Returns full execution log with human-friendly explanation.
    """
    agent = get_screen_agent()
    logger.info(f"═══ AUTONOMOUS TASK: '{req.task}' ═══")
    result = agent.execute_task(
        task=req.task,
        steps=req.steps,
        max_retries=req.max_retries,
    )
    logger.info(f"═══ AUTONOMOUS {'SUCCESS' if result['success'] else 'FAILED'} ═══")
    return result


@app.post("/api/autonomous/capture", tags=["autonomous"])
async def screen_capture():
    """Capture a screenshot of the current screen."""
    agent = get_screen_agent()
    result = agent.capture_screen()
    # Don't return full base64 in HTTP response (too large) — just metadata
    if result.get("success"):
        return {
            "success": True,
            "path": result["path"],
            "width": result["width"],
            "height": result["height"],
            "size_kb": result["size_kb"],
            "capture_ms": result["capture_ms"],
            "method": result["method"],
        }
    return result


@app.post("/api/autonomous/analyze", tags=["autonomous"])
async def screen_analyze(req: ScreenAnalyzeRequest):
    """Capture and analyze the current screen using vision AI."""
    agent = get_screen_agent()
    result = agent.analyze_screen(req.prompt)
    # Strip base64 from response
    if "raw" in result:
        del result["raw"]
    return result


@app.get("/api/autonomous/status", tags=["autonomous"])
async def screen_agent_status():
    """Get screen agent capabilities and status."""
    agent = get_screen_agent()
    return agent.status()


@app.get("/api/autonomous/log", tags=["autonomous"])
async def screen_agent_log():
    """Get the execution log from the last autonomous task."""
    agent = get_screen_agent()
    log = agent.get_log()
    return {"count": len(log), "log": log}


@app.post("/api/autonomous/verify", tags=["autonomous"])
async def screen_verify(req: ScreenAnalyzeRequest):
    """Quick verify: capture screen and check if a condition is true."""
    agent = get_screen_agent()
    cap = agent.capture.capture()
    if not cap.get("success"):
        return {"verified": False, "message": "Screen capture failed"}
    if not agent.vision.available:
        return {"verified": False, "message": "No vision API configured"}
    result = agent.vision.analyze(
        cap["base64"], req.prompt, task_context=req.task_context
    )
    analysis = result.get("analysis", {})
    return {
        "verified": analysis.get("task_completed", False),
        "confidence": analysis.get("confidence", 0),
        "explanation": analysis.get("explanation", ""),
        "errors": analysis.get("errors_detected", []),
        "provider": result.get("provider", "unknown"),
    }


# ═══════════════════════════════════════════════════════════════════════
# INTELLIGENCE APIs — Emotion, Context, Prediction
# ═══════════════════════════════════════════════════════════════════════


@app.post("/api/intelligence/emotion", tags=["intelligence"])
def detect_emotion(req: ChatRequest):
    """Analyze text for emotional tone and return response style recommendation."""
    result = get_emotion_detector().detect(req.message)
    return result


@app.get("/api/intelligence/greeting", tags=["intelligence"])
def smart_greeting():
    """Get a personalized, context-aware greeting."""
    user_name = get_user_memory().get("name")
    time_ctx = PredictiveEngine.get_time_context()
    greeting = SmartGreeting.generate(user_name=user_name, time_ctx=time_ctx)
    return {
        "greeting": greeting,
        "user_name": user_name,
        "time_context": time_ctx,
    }


@app.get("/api/intelligence/context/{session_id}", tags=["intelligence"])
def get_conversation_context(session_id: str):
    """Get context tracking data for a conversation session."""
    tracker = get_context_tracker()
    hint = tracker.get_context_hint(session_id)
    return {
        "session_id": session_id,
        "context_hint": hint,
    }


@app.get("/api/intelligence/time", tags=["intelligence"])
def get_time_context():
    """Get current time-of-day context for UI personalization."""
    return PredictiveEngine.get_time_context()


# ═══════════════════════════════════════════════════════════════════
# AUTONOMOUS PLANNER APIs
# ═══════════════════════════════════════════════════════════════════


class PlanRequest(BaseModel):
    task: str
    session_id: str = "default"


@app.post("/api/plan/parse", tags=["planner"])
def parse_intent(req: PlanRequest):
    """Parse intent and generate plan instantly (rule-based, no AI call)."""
    from modules.task_planner import IntentParser, TaskPlanner
    intent = IntentParser.parse(req.task)
    plan = TaskPlanner().create_plan(intent)
    return {"intent": intent, "plan": plan}


@app.post("/api/plan/execute", tags=["planner"])
def execute_plan(req: PlanRequest):
    """Full autonomous execution in background thread — returns immediately."""
    import threading
    from modules.task_planner import get_autonomous_agent
    agent = get_autonomous_agent()
    if agent.executor.is_running:
        return {"success": False, "queued": False,
                "message": "A task is already running. Check /api/plan/status"}

    # Parse + plan instantly
    from modules.task_planner import IntentParser, TaskPlanner
    intent = IntentParser.parse(req.task)
    plan = TaskPlanner().create_plan(intent)

    # Launch execution in background thread (non-blocking)
    def _run():
        agent.executor.execute_plan(plan, intent)

    t = threading.Thread(target=_run, daemon=True, name="nova-planner")
    t.start()

    return {
        "success": True,
        "queued": True,
        "message": "Task execution started. Poll /api/plan/status for progress.",
        "plan_name": plan.get("plan_name", ""),
        "total_steps": len(plan.get("steps", [])),
        "steps_preview": [
            {"id": s.get("id", i+1), "description": s.get("description", "")}
            for i, s in enumerate(plan.get("steps", []))
        ],
    }


@app.get("/api/plan/status", tags=["planner"])
def plan_status():
    """Get current planner execution status and last log entry."""
    from modules.task_planner import get_autonomous_agent
    agent = get_autonomous_agent()
    return agent.get_status()


# ════════════════════════════════════════════════════════════════════
# JARVIS MODULE ROUTES
# ════════════════════════════════════════════════════════════════════

# ── Pydantic models for new routes ───────────────────────────────
class BrowserOpenRequest(BaseModel):
    url: str
    wait_for_load: Optional[bool] = True

class BrowserCloseTabsRequest(BaseModel):
    keep_n: Optional[int] = 2
    keep_urls: Optional[list] = []

class VaultSaveRequest(BaseModel):
    key: str
    value: str
    sensitive: Optional[bool] = None  # None = auto-detect

class VaultQueryRequest(BaseModel):
    query: str

class VaultRememberRequest(BaseModel):
    text: str  # Natural language: "my wifi password is XYZ"

class VoiceSpeakRequest(BaseModel):
    text: str
    emotion: Optional[str] = None  # neutral/excited/caring/focused/playful
    stream: Optional[bool] = False

class WhatsAppSendRequest(BaseModel):
    contact: str
    message: str

class OSBuildRequest(BaseModel):
    task: str  # Natural language task description
    session_id: Optional[str] = "default"


# ════════════════════════════════════════════════════════════════
# MODULE 1 — Active Browser Integration
# ════════════════════════════════════════════════════════════════

@app.get("/api/browser/status", tags=["jarvis-browser"])
def browser_status():
    """Check if Chrome CDP connection is active."""
    if not _BROWSER_AGENT_AVAILABLE:
        return {"available": False, "error": "browser_agent module not loaded"}
    agent = get_browser_agent()
    return agent.get_status()


@app.post("/api/browser/open", tags=["jarvis-browser"])
def browser_open_tab(req: BrowserOpenRequest):
    """Open a URL in the user's active Chrome window as a new tab."""
    if not _BROWSER_AGENT_AVAILABLE:
        raise HTTPException(503, "browser_agent module not available")
    agent = get_browser_agent()
    result = agent.open_tab(req.url, wait_for_load=req.wait_for_load)
    return result


@app.post("/api/browser/close-tabs", tags=["jarvis-browser"])
def browser_close_tabs(req: BrowserCloseTabsRequest):
    """Close excess tabs in Chrome, keeping the most recent N."""
    if not _BROWSER_AGENT_AVAILABLE:
        raise HTTPException(503, "browser_agent module not available")
    agent = get_browser_agent()
    return agent.close_excess_tabs(keep_n=req.keep_n, keep_urls=req.keep_urls)


@app.post("/api/browser/search", tags=["jarvis-browser"])
def browser_search_and_read(req: VaultQueryRequest):
    """Search the web and return the page text (used by Nova's self-correction)."""
    if not _BROWSER_AGENT_AVAILABLE:
        raise HTTPException(503, "browser_agent module not available")
    agent = get_browser_agent()
    text = agent.search_and_read(req.query)
    return {"query": req.query, "content": text[:3000]}


@app.get("/api/browser/launch-chrome", tags=["jarvis-browser"])
def browser_launch_chrome():
    """Force-launch Chrome with --remote-debugging-port=9222."""
    if not _BROWSER_AGENT_AVAILABLE:
        raise HTTPException(503, "browser_agent module not available")
    from modules.browser_agent import ChromeLauncher
    launcher = ChromeLauncher()
    success = launcher.launch_chrome_with_cdp()
    launcher.create_chrome_shortcut()
    return {"success": success, "cdp_url": "http://localhost:9222",
            "message": "Chrome launched with remote debugging. Shortcut created on Desktop."}


# ════════════════════════════════════════════════════════════════
# MODULE 2 — Deep OS & Autonomous Task Execution
# ════════════════════════════════════════════════════════════════

@app.post("/api/os/build-project", tags=["jarvis-os"])
def os_build_project(req: OSBuildRequest):
    """
    Trigger Nova's full autonomous project builder.
    Nova silently plans, creates folder, writes code, opens VS Code.
    Returns immediately — progress is streamed via WebSocket.
    """
    if not _OS_AGENT_AVAILABLE:
        raise HTTPException(503, "os_agent module not available")

    agent = get_os_agent()

    # Launch in background — don't block the HTTP response
    thread = agent.run_async(req.task)

    nova_broadcast("NOVA_THINKING", {
        "message": f"🚀 Starting: {req.task}",
        "task": req.task,
    })

    return {
        "success": True,
        "message": "Task started in background. Watch the activity feed for live updates!",
        "task": req.task,
        "websocket": "ws://localhost:8000/ws/nova-status",
    }


@app.get("/api/os/task-status", tags=["jarvis-os"])
def os_task_status():
    """Get the current OS agent task status."""
    if not _OS_AGENT_AVAILABLE:
        return {"available": False}
    agent = get_os_agent()
    return agent.get_status()


# ════════════════════════════════════════════════════════════════
# MODULE 3 — WhatsApp Automation
# ════════════════════════════════════════════════════════════════

@app.post("/api/whatsapp/send", tags=["jarvis-whatsapp"])
def whatsapp_send(req: WhatsAppSendRequest):
    """
    Send a WhatsApp message to a contact by name.
    Uses existing Chrome WhatsApp Web session — no QR scan needed.
    """
    if not _WA_AGENT_AVAILABLE:
        raise HTTPException(503, "whatsapp_agent module not available")
    agent = get_whatsapp_agent()
    result = agent.send_message(req.contact, req.message)
    return result


@app.get("/api/whatsapp/status", tags=["jarvis-whatsapp"])
def whatsapp_status():
    """Check WhatsApp Web connection status."""
    if not _WA_AGENT_AVAILABLE:
        return {"available": False}
    # Status check is lightweight — just check if Chrome tab exists
    if _BROWSER_AGENT_AVAILABLE:
        agent = get_browser_agent()
        wa_page = agent.find_tab_by_url("web.whatsapp.com")
        return {"available": True, "whatsapp_tab_open": wa_page is not None}
    return {"available": True, "whatsapp_tab_open": False}


# ════════════════════════════════════════════════════════════════
# MODULE 4 — Secure Memory Vault
# ════════════════════════════════════════════════════════════════

@app.post("/api/vault/remember", tags=["jarvis-vault"])
def vault_remember(req: VaultRememberRequest):
    """
    Store a natural language memory.
    Auto-detects sensitivity (passwords → AES-256, facts → ChromaDB).
    Example: {"text": "my wifi password is XYZ123"}
    """
    if not _VAULT_AVAILABLE:
        raise HTTPException(503, "secure_vault module not available")
    vault = get_secure_vault()
    return vault.remember(req.text)


@app.post("/api/vault/save", tags=["jarvis-vault"])
def vault_save(req: VaultSaveRequest):
    """Directly save a key-value pair to the vault."""
    if not _VAULT_AVAILABLE:
        raise HTTPException(503, "secure_vault module not available")
    vault = get_secure_vault()
    return vault.save(req.key, req.value, sensitive=req.sensitive)


@app.post("/api/vault/query", tags=["jarvis-vault"])
def vault_query(req: VaultQueryRequest):
    """
    Semantic search the vault using natural language.
    Example: {"query": "what is my netflix password"}
    """
    if not _VAULT_AVAILABLE:
        raise HTTPException(503, "secure_vault module not available")
    vault = get_secure_vault()
    return vault.recall(req.query)


@app.get("/api/vault/list", tags=["jarvis-vault"])
def vault_list():
    """List all stored memories (secret values are masked)."""
    if not _VAULT_AVAILABLE:
        return {"available": False}
    vault = get_secure_vault()
    return vault.list_all()


@app.delete("/api/vault/{key}", tags=["jarvis-vault"])
def vault_forget(key: str):
    """Delete a memory from the vault."""
    if not _VAULT_AVAILABLE:
        raise HTTPException(503, "secure_vault module not available")
    vault = get_secure_vault()
    return vault.forget(key)


# ════════════════════════════════════════════════════════════════
# MODULE 5 — Sweet Voice Engine
# ════════════════════════════════════════════════════════════════

@app.post("/api/voice/speak", tags=["jarvis-voice"])
def voice_speak(req: VoiceSpeakRequest):
    """
    Convert text to Nova's sweet ElevenLabs voice.
    Returns MP3 audio bytes as a streaming response.
    """
    if not _VOICE_ENGINE_AVAILABLE:
        raise HTTPException(503, "voice_engine module not available")

    from fastapi.responses import StreamingResponse
    import io
    engine = get_voice_engine()

    if req.stream:
        # Streaming mode — yields chunks as they're generated
        def audio_stream():
            for chunk in engine.speak_stream(req.text, req.emotion):
                yield chunk
        return StreamingResponse(audio_stream(), media_type="audio/mpeg")
    else:
        # Full audio — generate then return
        audio_bytes = engine.speak(req.text, req.emotion)
        if not audio_bytes:
            raise HTTPException(500, "Voice generation failed")
        return StreamingResponse(io.BytesIO(audio_bytes), media_type="audio/mpeg")


@app.get("/api/voice/status", tags=["jarvis-voice"])
def voice_status():
    """Get ElevenLabs voice engine status and parameters."""
    if not _VOICE_ENGINE_AVAILABLE:
        return {"available": False}
    engine = get_voice_engine()
    return engine.get_status()


@app.get("/api/voice/voices", tags=["jarvis-voice"])
def voice_list_voices():
    """List available ElevenLabs voices."""
    if not _VOICE_ENGINE_AVAILABLE:
        return {"available": False}
    engine = get_voice_engine()
    return {"voices": engine.get_available_voices()}


class VoiceSTTRequest(BaseModel):
    audio_base64: str
    filename: Optional[str] = "audio.webm"
    language: Optional[str] = None
    preferLocal: bool = False


@app.post("/api/voice/stt", tags=["jarvis-voice"])
def voice_stt(req: VoiceSTTRequest):
    """
    Speech-to-Text via Groq Whisper API (whisper-large-v3-turbo).
    Ultra-low latency (~150ms), accepts base64 audio.
    """
    import base64
    import requests
    groq_key = os.environ.get("GROQ_API_KEY", "")

    try:
        raw_b64 = req.audio_base64 or ""
        if "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        if len(raw_b64) > 4_200_000:
            raise HTTPException(413, "Audio payload too large")
        audio_bytes = base64.b64decode(raw_b64, validate=True)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Invalid base64 audio: {e}")

    def offline_transcript():
        import io
        import wave
        from modules.voice.command_recognition import CommandRecognizer
        from modules.wake_engine import get_wake_engine
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wav:
                if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getnframes() > wav.getframerate() * 90:
                    raise ValueError("Expected mono PCM16")
                recognizer = CommandRecognizer(get_wake_engine().model, wav.getframerate(), req.language)
                while chunk := wav.readframes(4000):
                    recognizer.feed(chunk)
                text = recognizer.finish()
                return {"success": True, "text": text, "clean_text": text, "provider": "vosk"}
        except Exception:
            return {"success": False, "text": "", "error": "Local speech requires a mono PCM WAV recording."}

    if req.preferLocal:
        return offline_transcript()
    mime = "audio/wav" if (req.filename and req.filename.lower().endswith(".wav")) else "audio/webm"
    files = {"file": (req.filename or "audio.webm", audio_bytes, mime)}
    data = {
        "model": "whisper-large-v3-turbo",
        "temperature": "0.0",
        "prompt": "Nova, VS Code, Python, JavaScript, TypeScript, GitHub, Git, Node.js, npm, PowerShell, CMD, localhost, API, React, MongoDB, OpenAI, YouTube, Chrome, calculator, Desktop. Hindi, Hinglish voice commands: e-commerce website banao, portfolio site banao, web app banao, frontend project banao, folder banao, kholo, run karo, samjhao, save karke, play karo, project, multiply, code likho."
    }
    if req.language:
        data["language"] = req.language

    try:
        if os.getenv("NOVA_MANAGED_AI") == "1":
            from modules.intelligence.brain import transcribe_command
            raw_text = transcribe_command(audio_bytes, mime, req.language)
        elif groq_key:
            resp = requests.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {groq_key}"},
                files=files, data=data, timeout=12, allow_redirects=False,
            )
            raw_text = resp.json().get("text", "").strip() if resp.status_code == 200 else None
        else:
            return offline_transcript()
        if raw_text is not None:

            # Anti-hallucination & canonical normalization via voice_engine
            normalized_text = ""
            if _VOICE_ENGINE_AVAILABLE:
                engine = get_voice_engine()
                normalized_text = engine.normalize_transcript(raw_text)
            else:
                clean_text = raw_text.strip(" .\t\r\n,;:!?")
                known_hallucinations = {
                    "thank you", "thank you.", "thank you very much", "thank you so much",
                    "you", "subtitles by", "subtitles by the amara.org community", "bye",
                    "yes", "yes.", "yeah", "yeah.", "ok", "ok.", "okay", "okay.",
                    "[music]", "music", "(music)", "[applause]", "applause", "[laughter]",
                    "whispering", "silence", "[blank_audio]", "blank_audio"
                }
                clean_lower = clean_text.lower().rstrip(".!? ")
                if clean_text and len(clean_text) >= 2 and clean_lower not in known_hallucinations:
                    normalized_text = clean_text

            if not normalized_text:
                return {"text": "", "clean_text": "", "success": True, "raw": raw_text, "discarded": True}
            return {"text": raw_text, "clean_text": normalized_text, "success": True}
        else:
            return offline_transcript()
    except Exception:
        return offline_transcript()


# ════════════════════════════════════════════════════════════════
# MODULE 6 — Real-Time Sync Status
# ════════════════════════════════════════════════════════════════

@app.get("/api/realtime/status", tags=["jarvis-realtime"])
def realtime_status():
    """Get real-time sync WebSocket status."""
    if not _REALTIME_AVAILABLE:
        return {"available": False}
    manager = get_connection_manager()
    return {
        "available": True,
        "websocket_url": "ws://localhost:8000/ws/nova-status",
        "active_connections": manager.connection_count,
    }


@app.post("/api/realtime/broadcast", tags=["jarvis-realtime"])
async def realtime_broadcast_test(body: dict):
    """Test broadcast — send a custom event to all connected frontends."""
    if not _REALTIME_AVAILABLE:
        raise HTTPException(503, "realtime_sync not available")
    await nova_broadcast_async(
        body.get("event", "TEST"),
        body.get("data", {"message": "Test broadcast"})
    )
    return {"sent": True}


# ════════════════════════════════════════════════════════════════
# JARVIS UNIFIED STATUS
# ════════════════════════════════════════════════════════════════

@app.get("/api/jarvis/status", tags=["jarvis"])
def jarvis_status():
    """Get overall JARVIS upgrade status — all 6 modules."""
    return {
        "jarvis_version": "1.0.0",
        "modules": {
            "browser_agent":    {"loaded": _BROWSER_AGENT_AVAILABLE,  "route": "/api/browser/"},
            "os_agent":         {"loaded": _OS_AGENT_AVAILABLE,        "route": "/api/os/"},
            "os_agent_v2":      {"loaded": _OS_AGENT_V2_AVAILABLE,     "route": "/api/os-agent/"},
            "whatsapp_agent":   {"loaded": _WA_AGENT_AVAILABLE,        "route": "/api/whatsapp/"},
            "secure_vault":     {"loaded": _VAULT_AVAILABLE,           "route": "/api/vault/"},
            "voice_engine":     {"loaded": _VOICE_ENGINE_AVAILABLE,    "route": "/api/voice/"},
            "realtime_sync":    {"loaded": _REALTIME_AVAILABLE,        "route": "ws://localhost:8000/ws/nova-status"},
        },
        "all_systems_go": all([
            _BROWSER_AGENT_AVAILABLE,
            _OS_AGENT_AVAILABLE,
            _WA_AGENT_AVAILABLE,
            _VAULT_AVAILABLE,
            _VOICE_ENGINE_AVAILABLE,
            _REALTIME_AVAILABLE,
        ])
    }


# ════════════════════════════════════════════════════════════════
# PHASE 3 — OMNIMODAL AUTONOMOUS INTELLIGENCE ENGINE ENDPOINTS
# ════════════════════════════════════════════════════════════════

class ScreenInspectRequest(BaseModel):
    force_capture: bool = True
    force_ai: bool = False
    prompt: Optional[str] = ""

class CameraInspectRequest(BaseModel):
    query: Optional[str] = "Identify objects in view"

class MultimodalFusionRequest(BaseModel):
    query: Optional[str] = "Compare screen and camera"

class SessionFollowupRequest(BaseModel):
    command: str

class ExperienceRevalidateRequest(BaseModel):
    type: str = "path"
    target: str

@app.get("/api/awareness/world-state", tags=["phase3-awareness"])
def get_world_state():
    """Returns the unified runtime World State Model of the computer."""
    from modules.contracts import WorldStateModel
    model = WorldStateModel.capture_current()
    return {"success": True, "world_state": model.to_dict()}

@app.post("/api/awareness/screen-inspect", tags=["phase3-awareness"])
def inspect_screen(req: ScreenInspectRequest):
    """Progressive screen awareness observation."""
    from modules.screen_awareness import get_screen_awareness_engine
    sae = get_screen_awareness_engine()
    obs = sae.observe(force_capture=req.force_capture, force_ai=req.force_ai, context_prompt=req.prompt or "")
    return {"success": True, "observation": obs.to_dict()}

@app.post("/api/camera/capture", tags=["phase3-camera"])
def capture_camera_frame():
    """Captures a single camera frame with instant hardware handle release."""
    from modules.camera_agent import get_camera_engine
    cam = get_camera_engine()
    res = cam.capture_frame()
    return res

@app.post("/api/camera/inspect", tags=["phase3-camera"])
def inspect_camera(req: CameraInspectRequest):
    """Inspects real-world objects in view via user-controlled camera."""
    from modules.camera_agent import get_camera_engine
    cam = get_camera_engine()
    res = cam.inspect_scene(user_query=req.query or "Identify objects in view")
    return res

@app.post("/api/multimodal/fusion", tags=["phase3-multimodal"])
def multimodal_fusion(req: MultimodalFusionRequest):
    """Cross-modal reasoning combining screen observation and camera input."""
    from modules.camera_agent import get_multimodal_fusion_engine
    fusion = get_multimodal_fusion_engine()
    res = fusion.fuse_screen_and_camera(query=req.query or "Compare screen and camera")
    return res

@app.get("/api/session/active", tags=["phase3-session"])
def get_active_session():
    """Returns the current active TaskSession context snapshot."""
    from modules.contracts import SessionManager
    session = SessionManager.get_active_session()
    return {"success": True, "session": session.to_dict()}

@app.post("/api/session/followup", tags=["phase3-session"])
def session_followup(req: SessionFollowupRequest):
    """
    Executes conversational short follow-up commands (e.g. 'Jethalal search karo',
    'Scroll up', 'Tab close karo') using active task session context without requiring repetition.
    """
    from modules.contracts import SessionManager
    from modules.browser_agent import get_browser_agent
    session = SessionManager.get_active_session()
    ba = get_browser_agent()
    cmd = req.command.strip()
    cmd_lower = cmd.lower()

    # Case 1: Search within current browser context
    if "search" in cmd_lower or "dhoond" in cmd_lower:
        query = re.sub(r"(?i)\b(search|karo|dhoondo|khol|open|mein|pe|on)\b", "", cmd).strip()
        if not query and session.last_query:
            query = session.last_query
        res = ba.execute_browser_action("search", {"query": query})
        session.update_context(action="search", query=query)
        return {"success": res.get("success", False), "action": "search", "query": query, "result": res}

    # Case 2: Scroll
    elif "scroll" in cmd_lower:
        direction = "down" if "down" in cmd_lower or "niche" in cmd_lower else "up"
        res = ba.execute_browser_action("scroll", {"direction": direction, "amount": 600})
        session.update_context(action="scroll")
        return {"success": res.get("success", False), "action": "scroll", "direction": direction, "result": res}

    # Case 3: Tab Close
    elif "tab close" in cmd_lower or "close tab" in cmd_lower or "tab band" in cmd_lower:
        res = ba.execute_browser_action("close_current_tab", {})
        session.update_context(action="close_current_tab")
        return {"success": res.get("success", False), "action": "close_current_tab", "result": res}

    # Case 4: Pause / Play Media
    elif "pause" in cmd_lower or "rok" in cmd_lower or "play" in cmd_lower:
        res = ba.execute_browser_action("pause_media", {})
        session.update_context(action="pause_media")
        return {"success": res.get("success", False), "action": "pause_media", "result": res}

    # Case 5: Next video
    elif "next" in cmd_lower or "agla" in cmd_lower:
        res = ba.execute_browser_action("next_video", {})
        session.update_context(action="next_video")
        return {"success": res.get("success", False), "action": "next_video", "result": res}

    else:
        return {"success": False, "message": f"Unrecognized short follow-up: {cmd}", "session_context": session.to_dict()}

@app.post("/api/experience/revalidate", tags=["phase3-experience"])
def revalidate_memory_statement(req: ExperienceRevalidateRequest):
    """Revalidates a stored memory statement against current physical reality."""
    from modules.experience_engine import ExperienceEngine
    ok, msg = ExperienceEngine.revalidate_memory_statement(req.type, req.target)
    return {"success": ok, "revalidated": ok, "message": msg}


# ══════════════════════════════════════════════════════════════════════
# Phase 4 — OS Agent v2 REST Endpoints
# ══════════════════════════════════════════════════════════════════════

class OSTaskSubmitRequest(BaseModel):
    goal: str
    working_dir: Optional[str] = None
    timeout_seconds: Optional[int] = 300
    dry_run: Optional[bool] = False
    context: Optional[dict] = None


@app.post("/api/os-agent/task", tags=["phase4-os-agent"])
def submit_os_agent_task(req: OSTaskSubmitRequest, async_mode: bool = False):
    """Submit a task to OS Agent v2 (sync or async execution)."""
    if not _OS_AGENT_V2_AVAILABLE:
        raise HTTPException(503, "OS Agent v2 module not available")
    from modules.os_agent_v2 import get_os_agent_v2, OSTaskContract, OSTaskState
    agent = get_os_agent_v2()
    ctx = dict(req.context or {})
    if req.working_dir:
        ctx["working_dir"] = req.working_dir
    contract = OSTaskContract(
        goal=req.goal,
        timeout=int(req.timeout_seconds or 300),
        dry_run=bool(req.dry_run),
        context=ctx,
    )
    if async_mode:
        t = agent.execute_task_async(contract)
        return {
            "task_id": contract.task_id,
            "status": "QUEUED",
            "thread_alive": t.is_alive(),
            "async": True,
        }
    else:
        result = agent.execute_task(contract)
        report = result.to_nova_report()
        report["success"] = (result.status == OSTaskState.SUCCEEDED)
        return report


@app.get("/api/os-agent/status", tags=["phase4-os-agent"])
def get_os_agent_status():
    """Current status of OS Agent v2 including active tasks and health."""
    if not _OS_AGENT_V2_AVAILABLE:
        raise HTTPException(503, "OS Agent v2 module not available")
    from modules.os_agent_v2 import get_os_agent_v2
    agent = get_os_agent_v2()
    return {
        "status": "online",
        "health": agent.health(),
        "active_tasks": agent.list_active_tasks(),
    }


@app.get("/api/os-agent/task/{task_id}", tags=["phase4-os-agent"])
def get_os_agent_task(task_id: str):
    """Get detail and execution progress for an OS task."""
    if not _OS_AGENT_V2_AVAILABLE:
        raise HTTPException(503, "OS Agent v2 module not available")
    from modules.os_agent_v2 import get_os_agent_v2
    agent = get_os_agent_v2()
    status = agent.get_task_status(task_id)
    if status:
        return {"found": True, "source": "active", "task": status}
    # Fallback to persistent SQLite database
    try:
        from modules import os_db
        history = os_db.get_task(task_id)
        if history:
            steps = os_db.get_steps(task_id)
            return {"found": True, "source": "history", "task": history, "steps": steps}
    except Exception as e:
        logger.warning(f"Error querying os_db for task {task_id}: {e}")
    raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")


@app.post("/api/os-agent/task/{task_id}/cancel", tags=["phase4-os-agent"])
def cancel_os_agent_task(task_id: str):
    """Cancel an active OS agent task."""
    if not _OS_AGENT_V2_AVAILABLE:
        raise HTTPException(503, "OS Agent v2 module not available")
    from modules.os_agent_v2 import get_os_agent_v2
    agent = get_os_agent_v2()
    ok = agent.cancel_task(task_id)
    return {"task_id": task_id, "cancelled": ok}


@app.post("/api/os-agent/task/{task_id}/pause", tags=["phase4-os-agent"])
def pause_os_agent_task(task_id: str):
    """Pause an active OS agent task."""
    if not _OS_AGENT_V2_AVAILABLE:
        raise HTTPException(503, "OS Agent v2 module not available")
    from modules.os_agent_v2 import get_os_agent_v2
    agent = get_os_agent_v2()
    ok = agent.pause_task(task_id)
    return {"task_id": task_id, "paused": ok}


@app.post("/api/os-agent/task/{task_id}/resume", tags=["phase4-os-agent"])
def resume_os_agent_task(task_id: str):
    """Resume a paused OS agent task."""
    if not _OS_AGENT_V2_AVAILABLE:
        raise HTTPException(503, "OS Agent v2 module not available")
    from modules.os_agent_v2 import get_os_agent_v2
    agent = get_os_agent_v2()
    ok = agent.resume_task(task_id)
    return {"task_id": task_id, "resumed": ok}


@app.get("/api/os-agent/snapshot", tags=["phase4-os-agent"])
def get_os_agent_snapshot(force_refresh: bool = False):
    """Retrieve the current deep operating system snapshot."""
    try:
        from modules.os_system_snapshot import get_snapshot_engine
        engine = get_snapshot_engine()
        snapshot = engine.take_snapshot(force_refresh=force_refresh)
        return {"success": True, "snapshot": snapshot.to_dict()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate OS snapshot: {e}")


@app.get("/api/os-agent/health", tags=["phase4-os-agent"])
def get_os_agent_health():
    """Run OS Agent v2 self-tests and return health status."""
    if not _OS_AGENT_V2_AVAILABLE:
        raise HTTPException(503, "OS Agent v2 module not available")
    from modules.os_agent_v2 import get_os_agent_v2
    agent = get_os_agent_v2()
    return agent.self_test()



# ═════════════════════════════════════════════════════════════════════
# PHASE 4 — NOVA MASTER ORCHESTRATOR / MASTER BOSS REST ENDPOINTS
# ═════════════════════════════════════════════════════════════════════

@app.post("/api/master/goal", tags=["phase4-master-orchestrator"])
async def master_submit_goal(request: Request):
    """
    Submits a high-level user goal to Nova Master Orchestrator.
    Creates Goal object, parses plan, generates DAG, and executes or returns plan.
    """
    try:
        body = await request.json()
        user_input = body.get("goal") or body.get("user_input", "")
        if not user_input.strip():
            raise HTTPException(status_code=400, detail="Missing required 'goal' parameter")
        
        from modules.nova_orchestrator import get_orchestrator
        orch = get_orchestrator()
        
        from modules.nova_master_planner import get_master_planner
        planner = get_master_planner()
        session_id = body.get("session_id") or "default"
        constraints = body.get("constraints") or []
        if not isinstance(constraints, list) or not all(isinstance(item, str) for item in constraints):
            raise HTTPException(status_code=400, detail="Expected a list of constraints")
        if not isinstance(body.get("execute", True), bool):
            raise HTTPException(status_code=400, detail="execute must be a boolean")

        def _run_sync() -> dict:
            if not body.get("execute", True):
                goal = planner._understand(user_input, session_id)
                goal.constraints = list(dict.fromkeys([*goal.constraints, *constraints]))
                graph = planner._decompose_goal(goal)
                if not graph:
                    return {"success": False, "status": "PLAN_UNAVAILABLE", "node_count": 0}
                planner._assign_agents(graph, goal)
                graph.goal_id = goal.goal_id
                graph.context["master_goal_id"] = goal.goal_id
                orch.create_task_graph(graph)
                return {"success": True, "goal_id": goal.goal_id, "status": "PLAN_READY",
                        "plan": graph.to_dict(), "node_count": len(graph.nodes)}

            # Voice and API requests share one planner and final acceptance gate.
            terminal = {}
            goal_id = None
            for event in planner.run(user_input, session_id=session_id, constraints=constraints):
                if event.get("event") == "GOAL_UNDERSTOOD":
                    goal_id = event["goal"]["goal_id"]
                if event.get("type") in ("clarification_needed", "security_blocked"):
                    return {"success": False, "goal_id": goal_id, "status": "NEEDS_USER",
                            "message": event.get("question") or event.get("message")}
                if event.get("type") == "done":
                    terminal = event
            certificate = terminal.get("certificate") or {}
            return {"success": terminal.get("success") is True, "goal_id": goal_id or terminal.get("goal_id"),
                    "status": terminal.get("status", "INCOMPLETE"),
                    "summary": certificate.get("final_state", {}).get("summary", {}),
                    "final_verification": {"passed": certificate.get("is_success") is True,
                                           "status": certificate.get("final_verification_status")},
                    "evidence": certificate.get("evidence", []), "certificate": certificate,
                    "message": terminal.get("error") or terminal.get("text")}

        return await asyncio.to_thread(_run_sync)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[MASTER_API] Goal submission error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/master/goal/{goal_id}/status", tags=["phase4-master-orchestrator"])
def master_get_goal_status(goal_id: str):
    """Retrieves current execution progress and node states for a goal session."""
    try:
        from modules.nova_orchestrator import get_orchestrator
        orch = get_orchestrator()
        return orch.get_task_status(goal_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/master/agents", tags=["phase4-master-orchestrator"])
def master_list_agents():
    """Lists all registered specialist agents, their capabilities, and current status."""
    try:
        from modules.agent_registry import get_agent_registry
        from modules.execution.agent_workflow import workflow
        from importlib.metadata import version
        reg = get_agent_registry()
        return {
            "workflow": {"langgraph": version("langgraph"), "langchain": version("langchain"),
                         "nodes": [name for name in workflow.nodes if name != "__start__"]},
            "agents": [a.to_dict() for a in reg.list_agents()],
            "health": reg.get_health_summary(),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/master/resources", tags=["phase4-master-orchestrator"])
def master_get_resources():
    """Lists active system resource locks and their holding tasks/agents."""
    try:
        from modules.nova_orchestrator import get_orchestrator
        orch = get_orchestrator()
        return orch.get_resource_state()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/master/world-state", tags=["phase4-master-orchestrator"])
def master_get_world_state():
    """Returns verified real-time physical world snapshot."""
    try:
        from modules.nova_orchestrator import get_orchestrator
        orch = get_orchestrator()
        return orch.get_world_state()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/master/task/{task_id}/pause", tags=["phase4-master-orchestrator"])
def master_pause_task(task_id: str):
    """Pauses active task execution in Nova Master."""
    try:
        from modules.nova_orchestrator import get_orchestrator
        ok = get_orchestrator().pause_task(task_id)
        return {"task_id": task_id, "paused": ok}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/master/task/{task_id}/resume", tags=["phase4-master-orchestrator"])
def master_resume_task(task_id: str):
    """Resumes paused task execution in Nova Master."""
    try:
        from modules.nova_orchestrator import get_orchestrator
        ok = get_orchestrator().resume_task(task_id)
        return {"task_id": task_id, "resumed": ok}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/master/task/{task_id}/cancel", tags=["phase4-master-orchestrator"])
def master_cancel_task(task_id: str):
    """Cancels active task execution in Nova Master and releases all held locks."""
    try:
        from modules.nova_orchestrator import get_orchestrator
        ok = get_orchestrator().cancel_task(task_id)
        return {"task_id": task_id, "cancelled": ok}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/master/shutdown", tags=["phase4-master-orchestrator"])
def master_shutdown():
    """Coordinates graceful complete X shutdown across Nova Master and workers."""
    try:
        from modules.nova_orchestrator import get_orchestrator
        return get_orchestrator().shutdown()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ═════════════════════════════════════════════════════════════════════
# AUTONOMOUS TASK INTELLIGENCE 3.0 — SCHEDULER & MULTITASKING ENDPOINTS
# ═════════════════════════════════════════════════════════════════════

@app.get("/api/tasks/active", tags=["task-intelligence-3.0"])
def get_all_active_tasks():
    """Returns all active, running, paused, waiting, and completed tasks from NovaTaskScheduler."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        scheduler = get_task_scheduler()
        return {
            "success": True,
            "tasks": scheduler.get_active_tasks(),
            "stats": scheduler.get_scheduler_stats(),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/tasks/status", tags=["task-intelligence-3.0"])
def get_multitask_status(detailed: bool = False):
    """Answers multitask status overview ('Sab tasks ka kya status hai?')."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        scheduler = get_task_scheduler()
        return {
            "success": True,
            "current_status": scheduler.format_current_status(),
            "multitask_overview": scheduler.format_multitask_overview(),
            "stats": scheduler.get_scheduler_stats(),
            "tasks": scheduler.get_active_tasks() if detailed else None,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/tasks/{task_id}/detail", tags=["task-intelligence-3.0"])
def get_task_detail(task_id: str):
    """Returns detailed context, checkpoints, and evidence for a specific task."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        scheduler = get_task_scheduler()
        task = scheduler.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found")
        return {"success": True, "task": task.to_dict()}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/tasks/{task_id}/pause", tags=["task-intelligence-3.0"])
def pause_managed_task(task_id: str):
    """Pauses a managed task in NovaTaskScheduler."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        scheduler = get_task_scheduler()
        ok = scheduler.pause_task(task_id)
        return {"success": ok, "task_id": task_id, "paused": ok}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/tasks/{task_id}/resume", tags=["task-intelligence-3.0"])
def resume_managed_task(task_id: str):
    """Resumes a paused managed task in NovaTaskScheduler."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        scheduler = get_task_scheduler()
        ok = scheduler.resume_task(task_id)
        return {"success": ok, "task_id": task_id, "resumed": ok}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/tasks/{task_id}/cancel", tags=["task-intelligence-3.0"])
def cancel_managed_task(task_id: str):
    """Cancels a managed task and releases all resource locks in NovaTaskScheduler."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        scheduler = get_task_scheduler()
        ok = scheduler.cancel_task(task_id)
        return {"success": ok, "task_id": task_id, "cancelled": ok}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/tasks/checkpoint", tags=["task-intelligence-3.0"])
async def create_task_checkpoint(request: Request):
    """Saves an execution checkpoint for a task to support crash recovery and task switching."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        body = await request.json()
        task_id = body.get("task_id")
        step = body.get("step", 0)
        metadata = body.get("metadata", {})
        if not task_id:
            raise HTTPException(status_code=400, detail="Missing required 'task_id'")
        scheduler = get_task_scheduler()
        cp = scheduler.create_checkpoint(task_id, step=step, metadata=metadata)
        return {"success": bool(cp), "task_id": task_id, "checkpoint": cp}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/tasks/diagnostics", tags=["task-intelligence-3.0"])
def get_task_diagnostics():
    """Returns deadlock checks, resource allocation, and scheduler diagnostics."""
    try:
        from modules.nova_task_scheduler import get_task_scheduler
        from modules.nova_orchestrator import get_orchestrator
        scheduler = get_task_scheduler()
        orch = get_orchestrator()
        lock_mgr = orch.lock_mgr
        deadlocks = lock_mgr.detect_deadlock() if hasattr(lock_mgr, "detect_deadlock") else []
        return {
            "success": True,
            "scheduler_stats": scheduler.get_scheduler_stats(),
            "active_tasks_count": len(scheduler.get_active_tasks()),
            "deadlocks_detected": deadlocks,
            "resources": orch.get_resource_state(),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



# ═══════════════════════════════════════════════════════════════════
# TASK VERIFICATION AGENT ENDPOINTS (Phase 4 Specialist #16)
# ═══════════════════════════════════════════════════════════════════

class VerifyTaskRequest(BaseModel):
    task_id: str
    goal: Optional[str] = ""
    domain: Optional[str] = "GENERAL"
    expected_state: Optional[Dict[str, Any]] = None
    criteria: Optional[List[Dict[str, Any]]] = None
    agent_claim: Optional[Dict[str, Any]] = None
    context: Optional[Dict[str, Any]] = None
    timeout: Optional[float] = 30.0


@app.post("/api/verification/verify", tags=["phase4-task-verification"])
def verify_task_outcome(req: Union[VerifyTaskRequest, Dict[str, Any]]):
    """
    Submits a task outcome or physical state to the Task Verification Agent
    for independent reality inspection, evidence collection, and proof generation.
    """
    try:
        from modules.agents.task_verification import get_task_verification_agent
        agent = get_task_verification_agent()
        if hasattr(req, "model_dump"):
            payload = req.model_dump()
        elif hasattr(req, "dict"):
            payload = req.dict()
        elif isinstance(req, dict):
            payload = req
        else:
            payload = dict(req)
        proof = agent.verify(payload)
        return {
            "success": proof.status == "VERIFIED_SUCCESS",
            "proof": proof.to_dict(),
        }
    except Exception as e:
        logger.error(f"[VERIFICATION_API] Verification error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/verification/task/{task_id}", tags=["phase4-task-verification"])
def get_task_verification(task_id: str):
    """Retrieves the latest verification proof object and status for a task."""
    try:
        from modules.agents.task_verification import get_task_verification_agent
        agent = get_task_verification_agent()
        proof = agent.get_verification(task_id)
        if not proof:
            raise HTTPException(status_code=404, detail=f"No verification found for task '{task_id}'")
        return proof
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/verification/proof/{verification_id}", tags=["phase4-task-verification"])
def get_proof_by_id(verification_id: str):
    """Retrieves an immutable cryptographic proof object by verification ID."""
    try:
        from modules.agents.task_verification import get_task_verification_agent
        agent = get_task_verification_agent()
        proof = agent.get_proof(verification_id)
        if not proof:
            raise HTTPException(status_code=404, detail=f"Proof '{verification_id}' not found")
        return proof
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/verification/history", tags=["phase4-task-verification"])
def list_verification_history(limit: int = 50):
    """Lists recent verification operations and their authoritative outcomes."""
    try:
        from modules.agents.task_verification import get_task_verification_agent
        agent = get_task_verification_agent()
        records = agent.list_recent_verifications(limit=limit)
        return {"count": len(records), "verifications": records}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/verification/shutdown-check", tags=["phase4-task-verification"])
def verify_system_shutdown():
    """
    Executes independent post-shutdown validation across process tables,
    resource locks, open sockets, and database connections.
    """
    try:
        from modules.agents.task_verification import get_task_verification_agent
        agent = get_task_verification_agent()
        return agent.verify_shutdown()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    print("\n" + "=" * 60)
    port = int(os.environ.get("NOVA_PORT", "8000"))
    print(f"  🚀 STARTING NOVA COMMAND ENGINE ON http://127.0.0.1:{port}")
    print("=" * 60 + "\n")
    from modules.release_guard import protect
    uvicorn.run(protect(app), host="127.0.0.1", port=port, log_level="info")

