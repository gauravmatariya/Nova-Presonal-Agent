"""
JARVIS Backend — Command Engine v3.0
═══════════════════════════════════════════════════════════════════
A stable, production-quality FastAPI backend for macOS.

Endpoints:
  GET  /health                  → lightweight liveness probe
  GET  /api/status              → full platform status
  GET  /api/metrics             → live CPU/RAM/disk/network
  GET  /api/system-status       → macOS system info summary
  POST /api/chat                → AI conversation (brain + memory)
  POST /api/launch-app          → reliable macOS app launcher
  POST /api/search              → open search results in browser
  POST /api/action              → legacy action endpoint (compat)
  GET  /api/memory/{session}    → retrieve conversation history
  DELETE /api/memory/{session}  → clear session memory

Configuration: /Jarvis/jarvis.config.json
Logs: structured JSON with request IDs
"""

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

from datetime import datetime
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional

# ── Module imports ─────────────────────────────────────────────────
from modules.brain import get_brain, get_brain_info, BRAIN_CONFIG
from modules.memory import get_memory
from modules.agent import (
    smart_open_app,
    discover_installed_apps,
    is_url, normalize_url,
    get_site_search_url,
    parse_multi_step,
)

# ════════════════════════════════════════════════════════════════
# LOGGING — structured JSON
# ════════════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("jarvis")


# ════════════════════════════════════════════════════════════════
# CONFIG
# ════════════════════════════════════════════════════════════════

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../jarvis.config.json")

def _load_config() -> dict:
    try:
        with open(_CONFIG_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        logger.warning(f"jarvis.config.json not found at {_CONFIG_PATH} — using defaults")
        return {}
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in jarvis.config.json: {e}")
        return {}

CONFIG       = _load_config()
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
    Try to open a macOS application by name using `open -a`.
    Returns (success: bool, message: str).
    """
    try:
        result = subprocess.run(
            ["open", "-a", app_name],
            capture_output=True,
            text=True,
            timeout=6,
        )
        if result.returncode == 0:
            return True, app_name
        stderr = result.stderr.strip()
        return False, stderr
    except subprocess.TimeoutExpired:
        return False, f"Timed out opening {app_name}"
    except Exception as e:
        return False, str(e)


def launch_app(key: str) -> dict:
    """
    Launch a macOS app — static registry first, then dynamic discovery.
    """
    key_lower = key.strip().lower()
    entry = MAC_APPS.get(key_lower)

    if entry:
        friendly = entry["friendly"]
        for app_name in entry["names"]:
            success, detail = _try_open_app(app_name)
            if success:
                logger.info(f"Launched (registry): {app_name}")
                return {"success": True, "app": friendly, "message": f"Opened {friendly}."}
        # Registry entry found but failed — fall through to dynamic
        logger.warning(f"Registry launch failed for {friendly}, trying dynamic")

    # Dynamic discovery — works for ANY installed app
    result = smart_open_app(key)
    if result["success"]:
        logger.info(f"Launched (dynamic): {result['app']}")
    return result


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
    title="JARVIS Command Engine",
    version=CONFIG.get("version", "3.0.0"),
    description="JARVIS AI Platform — Backend Command Engine",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=SERVER_CFG.get("cors_origins", ["*"]),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
        "name":    "JARVIS",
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
    disk = psutil.disk_usage("/")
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
            "percent":      psutil.cpu_percent(interval=0.2),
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
    cpu = psutil.cpu_percent(interval=0.1)
    ram = psutil.virtual_memory().percent
    disk = psutil.disk_usage("/").percent

    # Network: calculate MB/s approximation from bytes diff
    net = psutil.net_io_counters()
    net_pct = min(99, round((net.bytes_sent + net.bytes_recv) / 1_073_741_824 * 10, 1))

    return {
        "cpu":       round(cpu, 1),
        "ram":       round(ram, 1),
        "gpu":       22.0,          # placeholder — use GPUtil or nvidia-smi for real GPU
        "net":       net_pct,
        "disk":      round(disk, 1),
        "timestamp": time.time(),
    }


# ════════════════════════════════════════════════════════════════
# CHAT
# ════════════════════════════════════════════════════════════════

@app.post("/api/chat", tags=["ai"])
def chat_endpoint(req: ChatRequest):
    """
    AI conversation endpoint.
    Uses the configured brain provider + persistent memory context.
    Returns 501 if brain is local → frontend uses its own engine.
    """
    brain  = get_brain()
    memory = get_memory()
    system_prompt = BRAIN_CONFIG.get(
        "system_prompt",
        "You are JARVIS, a concise intelligent AI assistant. Be direct, helpful, and natural. "
        "Keep replies under 3 sentences unless more detail is needed."
    )
    max_history = BRAIN_CONFIG.get("max_history", 10)

    history = memory.get_context_messages(req.session_id, limit=max_history)
    history.append({"role": "user", "content": req.message})
    memory.add(req.session_id, "user", req.message)

    try:
        reply = brain.chat(history, system_prompt=system_prompt)

        if reply is None:
            raise HTTPException(
                status_code=501,
                detail="Local brain active — frontend should use its own reply engine."
            )

        memory.add(req.session_id, "assistant", reply)
        logger.info(f"Chat reply [{req.session_id}]: {len(reply)} chars")
        return {
            "reply":    reply,
            "provider": BRAIN_CONFIG.get("provider", "local"),
            "session":  req.session_id,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Brain error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Brain error: {str(e)}")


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
            subprocess.Popen(["say", req.target])
            return {"success": True, "message": "Speaking via macOS TTS"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    if req.action == "notify":
        try:
            subprocess.Popen([
                "osascript", "-e",
                f'display notification "{req.target}" with title "JARVIS"'
            ])
            return {"success": True, "message": "Notification sent"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    logger.warning(f"Unknown action: {req.action}")
    return {"success": False, "message": f"Unknown action: '{req.action}'. Supported: open_app, speak, notify"}


# ════════════════════════════════════════════════════════════════
# MEMORY
# ════════════════════════════════════════════════════════════════

@app.get("/api/memory/{session_id}", tags=["memory"])
def get_memory_log(session_id: str = "default", limit: int = 20):
    """Retrieve conversation history for a session."""
    msgs = get_memory().get(session_id, limit=limit)
    return {"session_id": session_id, "messages": msgs, "count": len(msgs)}

@app.delete("/api/memory/{session_id}", tags=["memory"])
def clear_memory_endpoint(session_id: str = "default"):
    """Clear conversation memory for a session."""
    get_memory().clear(session_id)
    logger.info(f"Memory cleared: session={session_id}")
    return {"success": True, "message": f"Memory cleared for '{session_id}'"}


# ════════════════════════════════════════════════════════════════
# REGISTERED APPS LIST (for frontend autocomplete / debugging)
# ════════════════════════════════════════════════════════════════

@app.get("/api/apps", tags=["actions"])
def list_apps():
    """List all registered app keys (static registry)."""
    return {
        "apps": {key: val["friendly"] for key, val in MAC_APPS.items()},
        "count": len(MAC_APPS),
    }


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
        result = subprocess.run(
            ["open", url],
            capture_output=True, text=True, timeout=5
        )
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
# CHATGPT SEND — Open + Auto-Submit via macOS JXA
# ════════════════════════════════════════════════════════════════

class ChatGPTSendRequest(BaseModel):
    prompt: str
    tool: Optional[str] = "chatgpt"

@app.post("/api/chatgpt-send", tags=["browser"])
async def chatgpt_send_endpoint(req: ChatGPTSendRequest):
    """
    Open ChatGPT with a prompt and automatically submit it.

    Steps:
      1. Open https://chatgpt.com/?q=<prompt> via macOS 'open'
      2. Wait 4.5s for page load and ?q= population
      3. Use JXA (JavaScript for Automation) to click Send or press Enter
      4. Falls back gracefully — at minimum, the page is open with text pre-filled
    """
    import asyncio
    import urllib.parse
    import tempfile
    import subprocess
    import os

    prompt = req.prompt.strip()
    encoded = urllib.parse.quote_plus(prompt)
    url = f"https://chatgpt.com/?q={encoded}"

    # Step 1: Open in default browser
    open_result = subprocess.run(["open", url], capture_output=True, text=True, timeout=5)
    if open_result.returncode != 0:
        return {"success": False, "message": f"Could not open browser: {open_result.stderr}"}

    logger.info("ChatGPT send: URL opened, waiting for page load…")

    # Step 2: Wait for React hydration + ?q= population
    await asyncio.sleep(4.5)

    # Step 3: JXA automation — click Send button or dispatch Enter
    js_payload = (
        "(function(){"
        "var btn=document.querySelector('[data-testid=\"send-button\"]')"
        "  ||document.querySelector('button[aria-label*=\"Send\"]')"
        "  ||document.querySelector('button[aria-label*=\"send\"]')"
        "  ||document.querySelector('form button[type=\"submit\"]');"
        "if(btn&&!btn.disabled){btn.click();return 'btn-clicked';}"
        "var ta=document.querySelector('#prompt-textarea')"
        "  ||document.querySelector('[contenteditable=\"true\"]')"
        "  ||document.querySelector('textarea');"
        "if(ta){"
        "  ta.focus();"
        "  var ev=new KeyboardEvent('keydown',{"
        "    key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true,cancelable:true"
        "  });"
        "  ta.dispatchEvent(ev);"
        "  var form=ta.closest('form');"
        "  if(form&&form.requestSubmit)form.requestSubmit();"
        "  return 'enter-dispatched';"
        "}"
        "return 'not-found';"
        "})()"
    )

    jxa_script = f"""
function run() {{
  var js = {repr(js_payload)};
  try {{
    var chrome = Application("Google Chrome");
    if (chrome.running()) {{
      return "chrome:" + chrome.windows[0].activeTab.execute({{javascript: js}});
    }}
  }} catch(e) {{}}
  try {{
    var arc = Application("Arc");
    if (arc.running()) {{
      return "arc:" + arc.windows[0].activeTab.execute({{javascript: js}});
    }}
  }} catch(e) {{}}
  try {{
    var safari = Application("Safari");
    if (safari.running()) {{
      return "safari:" + safari.windows[0].currentTab.doJavaScript(js);
    }}
  }} catch(e) {{}}
  return "no-browser";
}}
"""

    automation_result = "skipped"
    try:
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.js', delete=False, prefix='jarvis_jxa_'
        ) as f:
            f.write(jxa_script)
            tmp_path = f.name

        jxa_run = subprocess.run(
            ["osascript", "-l", "JavaScript", tmp_path],
            capture_output=True, text=True, timeout=12
        )
        os.unlink(tmp_path)
        automation_result = jxa_run.stdout.strip() or jxa_run.stderr.strip() or "empty"
        logger.info(f"ChatGPT JXA result: {automation_result}")

    except subprocess.TimeoutExpired:
        automation_result = "jxa-timeout"
    except Exception as e:
        automation_result = f"jxa-error:{e}"
        logger.warning(f"ChatGPT JXA error: {e}")

    sent = any(k in automation_result for k in ("btn-clicked", "enter-dispatched"))

    return {
        "success": True,
        "sent": sent,
        "automation": automation_result,
        "url": url,
        "message": (
            "ChatGPT opened and message sent automatically."
            if sent else
            f"ChatGPT opened with prompt pre-filled. Auto-send: {automation_result}"
        ),
    }
