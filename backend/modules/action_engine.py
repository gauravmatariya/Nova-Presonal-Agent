"""
NOVA Secure Action Engine v1.0
═══════════════════════════════════════════════════════════════════
Controlled local action execution with safety validation and logging.

Supported action categories (Task 1 scope):
  • app_control   — open/close applications
  • input_sim     — keyboard typing, key combos
  • web_auto      — open URLs, perform searches
  • navigate      — open folders in explorer

Blocked (out of scope):
  • file_delete, software_install, registry_edit, admin_commands

Every action is validated → logged → executed → result confirmed.
"""

import os
import re
import time
import sqlite3
import logging
import platform
import subprocess
import threading
import webbrowser
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, List, Any

logger = logging.getLogger("nova.action_engine")

_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).parent.parent))
_DB_PATH = _BACKEND_DIR / "nova_actions.db"

# ═══════════════════════════════════════════════════════════════════
# SAFETY DEFINITIONS
# ═══════════════════════════════════════════════════════════════════

# Actions allowed in Task 1 scope
ALLOWED_ACTIONS = {
    "open_app", "close_app",
    "type_text", "key_press", "key_combo", "hotkey",
    "open_url", "search_web",
    "open_folder", "create_folder",
    "mouse_click", "mouse_move",
    "focus_window", "send_message", "send_file", "run_workflow",
    "run_command", "write_file", "wait",
}

# Permanently blocked — never execute
BLOCKED_ACTIONS = {
    "delete_file", "delete_folder", "format_disk",
    "install_software", "uninstall_software",
    "registry_edit", "system_restore",
    "shutdown", "restart",
    "run_as_admin",
}

# Actions that need user confirmation before execution
CONFIRM_REQUIRED = {
    "close_app", "execute_command",
}

# Blocked shell patterns (prevent injection)
_DANGEROUS_PATTERNS = re.compile(
    r"(rm\s+-rf|del\s+/[sfq]|format\s+[a-z]:|shutdown|restart|"
    r"reg\s+delete|net\s+user|taskkill\s+/f|powershell\s+-enc|"
    r"Remove-Item.*-Recurse|Start-Process.*-Verb\s+RunAs)",
    re.IGNORECASE,
)

# Windows app registry (reused from main.py pattern)
WIN_APPS = {
    "chrome": "chrome", "google chrome": "chrome",
    "edge": "msedge", "microsoft edge": "msedge",
    "firefox": "firefox", "brave": "brave",
    "opera": "opera", "vivaldi": "vivaldi",
    "terminal": "wt", "windows terminal": "wt",
    "cmd": "cmd", "command prompt": "cmd",
    "powershell": "powershell",
    "vscode": "code", "code": "code", "vs code": "code",
    "visual studio code": "code",
    "cursor": "cursor", "sublime": "subl",
    "notepad": "notepad", "notepad++": "notepad++",
    "explorer": "explorer", "file explorer": "explorer",
    "settings": "ms-settings:", "task manager": "taskmgr",
    "calculator": "calc", "paint": "mspaint",
    "snipping tool": "snippingtool",
    "word": "winword", "excel": "excel",
    "powerpoint": "powerpnt", "outlook": "outlook",
    "teams": "ms-teams:", "onenote": "onenote",
    "zoom": "zoom", "discord": "discord", "slack": "slack",
    "telegram": "telegram", "whatsapp": "whatsapp",
    "spotify": "spotify", "vlc": "vlc",
    "steam": "steam", "figma": "figma",
    "notion": "notion", "obsidian": "obsidian",
    "postman": "postman", "git bash": "git-bash",
    "photos": "ms-photos:", "camera": "microsoft.windows.camera:",
    "sticky notes": "ms-stickynotes:",
    "clock": "ms-clock:", "alarm": "ms-clock:",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "sound": "ms-settings:sound",
    "display": "ms-settings:display",
}

WEB_APPS = {
    "instagram": "https://instagram.com",
    "facebook": "https://facebook.com",
    "youtube": "https://youtube.com",
    "twitter": "https://x.com", "x": "https://x.com",
    "linkedin": "https://linkedin.com",
    "netflix": "https://netflix.com",
    "chatgpt": "https://chatgpt.com",
    "github": "https://github.com",
    "reddit": "https://reddit.com",
    "amazon": "https://amazon.com",
    "flipkart": "https://flipkart.com",
    "whatsapp web": "https://web.whatsapp.com",
}


# ═══════════════════════════════════════════════════════════════════
# ACTION LOG — SQLite audit trail
# ═══════════════════════════════════════════════════════════════════

class ActionLog:
    """SQLite-backed action audit log."""

    def __init__(self, db_path: Path = _DB_PATH):
        self._db_path = db_path
        self._lock = threading.RLock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS action_log (
                        id          INTEGER PRIMARY KEY AUTOINCREMENT,
                        action_type TEXT NOT NULL,
                        target      TEXT,
                        params      TEXT,
                        status      TEXT NOT NULL DEFAULT 'pending',
                        result_msg  TEXT,
                        source      TEXT DEFAULT 'ai',
                        timestamp   TEXT NOT NULL
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_action_time ON action_log(timestamp)")
                conn.commit()
            finally:
                conn.close()

    def log(self, action_type: str, target: str, params: str = "",
            status: str = "pending", result_msg: str = "", source: str = "ai") -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("""
                    INSERT INTO action_log (action_type, target, params, status, result_msg, source, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (action_type, target, params, status, result_msg, source, now))
                conn.commit()
                return cur.lastrowid
            finally:
                conn.close()

    def update(self, log_id: int, status: str, result_msg: str):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    "UPDATE action_log SET status = ?, result_msg = ? WHERE id = ?",
                    (status, result_msg, log_id)
                )
                conn.commit()
            finally:
                conn.close()

    def get_recent(self, limit: int = 50) -> List[Dict]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM action_log ORDER BY timestamp DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def get_stats(self) -> Dict:
        with self._lock:
            conn = self._get_conn()
            try:
                total = conn.execute("SELECT COUNT(*) as c FROM action_log").fetchone()["c"]
                success = conn.execute(
                    "SELECT COUNT(*) as c FROM action_log WHERE status='success'"
                ).fetchone()["c"]
                failed = conn.execute(
                    "SELECT COUNT(*) as c FROM action_log WHERE status='failed'"
                ).fetchone()["c"]
                return {"total": total, "success": success, "failed": failed,
                        "success_rate": round(success / max(total, 1) * 100, 1)}
            finally:
                conn.close()


# ═══════════════════════════════════════════════════════════════════
# SECURE ACTION ENGINE
# ═══════════════════════════════════════════════════════════════════

class ActionEngine:
    """
    Secure, validated, logged action execution for NOVA.
    All actions go through: validate → log → execute → confirm.
    """

    def __init__(self):
        self._log = ActionLog()
        self._pyautogui = None  # lazy-loaded
        self._automation = None  # lazy-loaded
        logger.info("ActionEngine initialized (app_control, input_sim, web_auto, automation)")

    # ── Lazy import pyautogui ─────────────────────────────────────

    def _get_pyautogui(self):
        if self._pyautogui is None:
            try:
                import pyautogui
                pyautogui.FAILSAFE = True   # move mouse to corner to abort
                pyautogui.PAUSE = 0.1       # small delay between actions
                self._pyautogui = pyautogui
            except ImportError:
                logger.warning("pyautogui not installed — input simulation disabled")
                return None
        return self._pyautogui

    # ── PUBLIC: Execute Action ────────────────────────────────────

    def execute(self, action_type: str, target: str = "",
                params: Dict[str, Any] = None, source: str = "ai") -> Dict:
        """
        Main entry point. Validates, logs, executes, and returns result.
        
        Returns: {success, action, target, message, log_id}
        """
        params = params or {}

        # Step 1: Validate
        validation = self._validate(action_type, target, params)
        if not validation["allowed"]:
            log_id = self._log.log(action_type, target, str(params),
                                   "blocked", validation["reason"], source)
            logger.warning(f"Action BLOCKED: {action_type}:{target} — {validation['reason']}")
            return {
                "success": False, "action": action_type, "target": target,
                "message": validation["reason"], "log_id": log_id, "blocked": True,
            }

        # Step 2: Log as pending
        log_id = self._log.log(action_type, target, str(params), "pending", "", source)

        # Step 3: Execute
        try:
            result = self._dispatch(action_type, target, params)
            status = "success" if result["success"] else "failed"
            self._log.update(log_id, status, result.get("message", ""))
            result["log_id"] = log_id
            logger.info(f"Action {status.upper()}: {action_type}:{target} — {result.get('message', '')}")
            return result
        except Exception as e:
            self._log.update(log_id, "failed", str(e))
            logger.error(f"Action ERROR: {action_type}:{target} — {e}")
            return {
                "success": False, "action": action_type, "target": target,
                "message": f"Execution error: {e}", "log_id": log_id,
            }

    # ── Validation Layer ──────────────────────────────────────────

    def _validate(self, action_type: str, target: str, params: Dict) -> Dict:
        """Check if action is allowed and safe."""
        # Block permanently banned actions
        if action_type in BLOCKED_ACTIONS:
            return {"allowed": False, "reason": f"Action '{action_type}' is permanently blocked for safety."}

        # Only allow whitelisted actions
        if action_type not in ALLOWED_ACTIONS:
            return {"allowed": False, "reason": f"Action '{action_type}' is not in the allowed list."}

        # Check for dangerous shell patterns in target
        if _DANGEROUS_PATTERNS.search(target):
            return {"allowed": False, "reason": "Target contains a blocked dangerous command pattern."}

        # Check for dangerous patterns in params
        for v in params.values():
            if isinstance(v, str) and _DANGEROUS_PATTERNS.search(v):
                return {"allowed": False, "reason": "Parameters contain a blocked dangerous pattern."}

        return {"allowed": True, "reason": "ok"}

    def needs_confirmation(self, action_type: str) -> bool:
        """Check if an action requires user confirmation."""
        return action_type in CONFIRM_REQUIRED

    # ── Dispatcher ────────────────────────────────────────────────

    def _get_automation(self):
        """Lazy-load the automation engine."""
        if self._automation is None:
            try:
                from modules.automation import get_automation_engine
                self._automation = get_automation_engine()
            except Exception as e:
                logger.warning(f"Automation engine not available: {e}")
        return self._automation

    def _dispatch(self, action_type: str, target: str, params: Dict) -> Dict:
        """Route to the correct handler."""
        handlers = {
            "open_app":      self._open_app,
            "close_app":     self._close_app,
            "type_text":     self._type_text,
            "key_press":     self._key_press,
            "key_combo":     self._key_combo,
            "hotkey":        self._key_combo,
            "open_url":      self._open_url,
            "search_web":    self._search_web,
            "open_folder":   self._open_folder,
            "create_folder": self._create_folder,
            "run_command":   self._run_command,
            "write_file":    self._write_file,
            "wait":          self._wait_action,
            "mouse_click":   self._mouse_click,
            "mouse_move":    self._mouse_move,
            "focus_window":  self._focus_window,
            "send_message":  self._send_message,
            "send_file":     self._send_file,
            "run_workflow":  self._run_workflow,
        }
        handler = handlers.get(action_type)
        if not handler:
            return {"success": False, "action": action_type, "target": target,
                    "message": f"No handler for '{action_type}'"}
        return handler(target, params)

    # ═══════════════════════════════════════════════════════════════
    # ACTION HANDLERS
    # ═══════════════════════════════════════════════════════════════

    # ── App Control ───────────────────────────────────────────────

    def _open_app(self, target: str, params: Dict) -> Dict:
        key = target.strip().lower()

        # Check web apps first — open in browser
        if key in WEB_APPS:
            url = WEB_APPS[key]
            return self._open_url(url, {})

        # Windows
        if platform.system() == "Windows":
            exe = WIN_APPS.get(key, key)
            try:
                # Use os.startfile for ms-settings: and ms-* protocol URIs
                if exe.startswith("ms-"):
                    os.startfile(exe)
                    return {"success": True, "action": "open_app", "target": target,
                            "message": f"Opened {target}."}
                # For regular apps, use Popen (non-blocking)
                subprocess.Popen(
                    ["cmd", "/c", "start", "", exe],
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
                    close_fds=True,
                )
                return {"success": True, "action": "open_app", "target": target,
                        "message": f"Opened {target}."}
            except Exception as e:
                return {"success": False, "action": "open_app", "target": target,
                        "message": str(e)}

        # macOS
        elif platform.system() == "Darwin":
            try:
                subprocess.Popen(["open", "-a", target])
                return {"success": True, "action": "open_app", "target": target,
                        "message": f"Opened {target}."}
            except Exception as e:
                return {"success": False, "action": "open_app", "target": target,
                        "message": str(e)}

        return {"success": False, "action": "open_app", "target": target,
                "message": f"Unsupported OS: {platform.system()}"}

    def _close_app(self, target: str, params: Dict) -> Dict:
        if platform.system() == "Windows":
            proc_name = WIN_APPS.get(target.strip().lower(), target.strip())
            # Add .exe if needed
            if not proc_name.endswith(".exe") and ":" not in proc_name:
                proc_name += ".exe"
            try:
                result = subprocess.run(
                    ["taskkill", "/IM", proc_name, "/F"],
                    capture_output=True, text=True, timeout=8,
                )
                if result.returncode == 0:
                    return {"success": True, "action": "close_app", "target": target,
                            "message": f"Closed {target}."}
                return {"success": False, "action": "close_app", "target": target,
                        "message": f"Could not close {target}: {result.stderr.strip()}"}
            except Exception as e:
                return {"success": False, "action": "close_app", "target": target,
                        "message": str(e)}
        return {"success": False, "action": "close_app", "target": target,
                "message": "close_app only supported on Windows currently."}

    # ── Input Simulation (upgraded: clipboard-based, reliable) ────

    def _type_text(self, target: str, params: Dict) -> Dict:
        """Reliable text typing — uses clipboard for Unicode, keystroke for ASCII."""
        auto = self._get_automation()
        if auto:
            speed = params.get("speed", "normal")
            use_clip = params.get("clipboard", None)
            result = auto.typer.type_text(target, speed=speed, use_clipboard=use_clip)
            result["action"] = "type_text"
            result["target"] = target[:50]
            return result

        # Fallback: legacy pyautogui
        pag = self._get_pyautogui()
        if not pag:
            return {"success": False, "action": "type_text", "target": target,
                    "message": "pyautogui not installed. Run: pip install pyautogui"}
        try:
            interval = params.get("interval", 0.03)
            time.sleep(0.3)
            pag.typewrite(target, interval=float(interval)) if target.isascii() else pag.write(target)
            return {"success": True, "action": "type_text", "target": target[:50],
                    "message": f"Typed: {target[:60]}"}
        except Exception as e:
            return {"success": False, "action": "type_text", "target": target[:50],
                    "message": str(e)}

    def _key_press(self, target: str, params: Dict) -> Dict:
        pag = self._get_pyautogui()
        if not pag:
            return {"success": False, "action": "key_press", "target": target,
                    "message": "pyautogui not installed. Run: pip install pyautogui"}
        try:
            count = int(params.get("count", 1))
            for _ in range(count):
                pag.press(target.lower())
            return {"success": True, "action": "key_press", "target": target,
                    "message": f"Pressed {target} x{count}"}
        except Exception as e:
            return {"success": False, "action": "key_press", "target": target,
                    "message": str(e)}

    def _key_combo(self, target: str, params: Dict) -> Dict:
        """Execute a keyboard shortcut like 'ctrl+c', 'alt+tab'."""
        pag = self._get_pyautogui()
        if not pag:
            return {"success": False, "action": "key_combo", "target": target,
                    "message": "pyautogui not installed. Run: pip install pyautogui"}
        try:
            keys = [k.strip().lower() for k in target.split("+")]
            pag.hotkey(*keys)
            return {"success": True, "action": "key_combo", "target": target,
                    "message": f"Pressed {target}"}
        except Exception as e:
            return {"success": False, "action": "key_combo", "target": target,
                    "message": str(e)}

    # ── Mouse ─────────────────────────────────────────────────────

    def _mouse_click(self, target: str, params: Dict) -> Dict:
        pag = self._get_pyautogui()
        if not pag:
            return {"success": False, "action": "mouse_click", "target": target,
                    "message": "pyautogui not installed."}
        try:
            x = int(params.get("x", 0))
            y = int(params.get("y", 0))
            button = params.get("button", "left")
            clicks = int(params.get("clicks", 1))
            if x and y:
                pag.click(x, y, button=button, clicks=clicks)
            else:
                pag.click(button=button, clicks=clicks)
            return {"success": True, "action": "mouse_click", "target": f"({x},{y})",
                    "message": f"Clicked {button} at ({x},{y})"}
        except Exception as e:
            return {"success": False, "action": "mouse_click", "target": target,
                    "message": str(e)}

    def _mouse_move(self, target: str, params: Dict) -> Dict:
        pag = self._get_pyautogui()
        if not pag:
            return {"success": False, "action": "mouse_move", "target": target,
                    "message": "pyautogui not installed."}
        try:
            x = int(params.get("x", 0))
            y = int(params.get("y", 0))
            duration = float(params.get("duration", 0.3))
            pag.moveTo(x, y, duration=duration)
            return {"success": True, "action": "mouse_move", "target": f"({x},{y})",
                    "message": f"Moved mouse to ({x},{y})"}
        except Exception as e:
            return {"success": False, "action": "mouse_move", "target": target,
                    "message": str(e)}

    # ── Web Automation ────────────────────────────────────────────

    def _open_url(self, target: str, params: Dict) -> Dict:
        url = target.strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        try:
            if platform.system() == "Windows":
                # os.startfile is the most reliable way to open URLs in Windows
                # It uses the Shell association — works even from background services
                os.startfile(url)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", url])
            else:
                subprocess.Popen(["xdg-open", url])
            logger.info(f"Opened URL: {url}")
            return {"success": True, "action": "open_url", "target": url,
                    "message": f"Opened {url}"}
        except Exception as e:
            # Fallback to Chrome / webbrowser
            try:
                import shutil
                candidates = [
                    os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                    os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                    os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
                    shutil.which("chrome"),
                    shutil.which("google-chrome"),
                ]
                opened = False
                for exe in candidates:
                    if exe and os.path.exists(exe):
                        try:
                            subprocess.Popen([exe, url])
                            opened = True
                            break
                        except Exception:
                            pass
                if not opened:
                    try:
                        subprocess.Popen(f'start chrome "{url}"', shell=True)
                        opened = True
                    except Exception:
                        pass
                if not opened and hasattr(os, "startfile"):
                    try:
                        os.startfile(url)
                        opened = True
                    except Exception:
                        pass
                if not opened:
                    webbrowser.open(url, new=2)

                return {"success": True, "action": "open_url", "target": url,
                        "message": f"Opened {url} in Chrome"}
            except Exception as e2:
                return {"success": False, "action": "open_url", "target": url,
                        "message": str(e2)}

    def _search_web(self, target: str, params: Dict) -> Dict:
        engine = params.get("engine", "google").lower()
        engines = {
            "google": "https://www.google.com/search?q=",
            "youtube": "https://www.youtube.com/results?search_query=",
            "bing": "https://www.bing.com/search?q=",
            "duckduckgo": "https://duckduckgo.com/?q=",
        }
        base = engines.get(engine, engines["google"])
        url = base + urllib.parse.quote_plus(target)
        return self._open_url(url, {})

    # ── Folder Navigation ─────────────────────────────────────────

    def _open_folder(self, target: str, params: Dict) -> Dict:
        path = target.strip()
        if not os.path.isdir(path):
            return {"success": False, "action": "open_folder", "target": path,
                    "message": f"Folder not found: {path}"}
        try:
            if platform.system() == "Windows":
                subprocess.run(["explorer", path], timeout=5)
            elif platform.system() == "Darwin":
                subprocess.run(["open", path], timeout=5)
            else:
                subprocess.run(["xdg-open", path], timeout=5)
            return {"success": True, "action": "open_folder", "target": path,
                    "message": f"Opened folder: {path}"}
        except Exception as e:
            return {"success": False, "action": "open_folder", "target": path,
                    "message": str(e)}

    # ── Window Focus ──────────────────────────────────────────────

    def _focus_window(self, target: str, params: Dict) -> Dict:
        """Focus a window by title query."""
        auto = self._get_automation()
        if not auto:
            return {"success": False, "action": "focus_window", "target": target,
                    "message": "Automation engine not available"}
        result = auto.windows.focus_window(target, retry=params.get("retry", 2))
        result["action"] = "focus_window"
        return result

    # ── Messaging Workflow ───────────────────────────────────────

    def _send_message(self, target: str, params: Dict) -> Dict:
        """Send a message via WhatsApp/Telegram/etc."""
        auto = self._get_automation()
        if not auto:
            return {"success": False, "action": "send_message", "target": target,
                    "message": "Automation engine not available"}
        app = params.get("app", "whatsapp")
        contact = params.get("contact", target)
        message = params.get("message", target)
        result = auto.send_message(app, contact, message)
        result["action"] = "send_message"
        return result

    def _send_file(self, target: str, params: Dict) -> Dict:
        """Send a file via WhatsApp/Telegram."""
        auto = self._get_automation()
        if not auto:
            return {"success": False, "action": "send_file", "target": target,
                    "message": "Automation engine not available"}
        app = params.get("app", "whatsapp")
        contact = params.get("contact", target)
        file_query = params.get("file", target)
        result = auto.send_file(app, contact, file_query)
        result["action"] = "send_file"
        return result

    # ── Generic Workflow ─────────────────────────────────────────

    def _run_workflow(self, target: str, params: Dict) -> Dict:
        """Run a generic step-by-step workflow."""
        auto = self._get_automation()
        if not auto:
            return {"success": False, "action": "run_workflow", "target": target,
                    "message": "Automation engine not available"}
        steps = params.get("steps", [])
        if not steps:
            return {"success": False, "action": "run_workflow", "target": target,
                    "message": "No steps provided"}
        result = auto.run_steps(steps, retry_count=params.get("retry", 1))
        result["action"] = "run_workflow"
        return result

    # ── File System Actions ────────────────────────────────────────

    def _create_folder(self, target: str, params: Dict) -> Dict:
        """Create a folder (and all parents) at the given path."""
        # Expand environment variables like %USERPROFILE%
        path = os.path.expandvars(target.strip())
        try:
            os.makedirs(path, exist_ok=True)
            logger.info(f"Created folder: {path}")
            return {"success": True, "action": "create_folder", "target": path,
                    "message": f"Folder created: {path}"}
        except Exception as e:
            return {"success": False, "action": "create_folder", "target": path,
                    "message": f"Failed to create folder: {e}"}

    def _write_file(self, target: str, params: Dict) -> Dict:
        """
        Write content to a file. Target format: 'filepath|content'
        or pass content in params['content'].
        """
        content = params.get("content", "")
        filepath = target.strip()
        
        if "|" in target and not content:
            parts = target.split("|", 1)
            filepath = parts[0].strip()
            content = parts[1]

        filepath = os.path.expandvars(filepath)
        try:
            # Create parent directories if needed
            os.makedirs(os.path.dirname(filepath), exist_ok=True)
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            logger.info(f"Wrote file: {filepath} ({len(content)} chars)")
            return {"success": True, "action": "write_file", "target": filepath,
                    "message": f"File written: {filepath}"}
        except Exception as e:
            return {"success": False, "action": "write_file", "target": filepath,
                    "message": f"Failed to write file: {e}"}

    def _run_command(self, target: str, params: Dict) -> Dict:
        """
        Run a safe shell command (PowerShell on Windows).
        Blocked patterns are checked first.
        """
        cmd = target.strip()
        
        # Safety check
        if _DANGEROUS_PATTERNS.search(cmd):
            return {"success": False, "action": "run_command", "target": cmd,
                    "message": "Command blocked: contains dangerous pattern"}
        
        try:
            if platform.system() == "Windows":
                # Run via PowerShell, non-interactive
                result = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                    capture_output=True, text=True, timeout=15
                )
            else:
                result = subprocess.run(
                    cmd, shell=True, capture_output=True, text=True, timeout=15
                )
            
            success = result.returncode == 0
            output = (result.stdout or result.stderr or "").strip()[:200]
            logger.info(f"Command {'OK' if success else 'FAILED'}: {cmd[:60]} → {output[:80]}")
            return {
                "success": success,
                "action": "run_command",
                "target": cmd,
                "message": output if output else ("Done" if success else "Command failed"),
                "returncode": result.returncode,
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "action": "run_command", "target": cmd,
                    "message": "Command timed out (15s)"}
        except Exception as e:
            return {"success": False, "action": "run_command", "target": cmd,
                    "message": f"Command error: {e}"}

    def _wait_action(self, target: str, params: Dict) -> Dict:
        """Wait for N seconds."""
        try:
            secs = float(target) if target else float(params.get("seconds", 1.0))
            secs = min(secs, 10.0)  # max 10s wait
            time.sleep(secs)
            return {"success": True, "action": "wait", "target": target,
                    "message": f"Waited {secs}s"}
        except Exception as e:
            return {"success": False, "action": "wait", "target": target,
                    "message": str(e)}



    # ── Introspection ─────────────────────────────────────────────

    def get_log(self, limit: int = 50) -> List[Dict]:
        return self._log.get_recent(limit)

    def get_stats(self) -> Dict:
        return self._log.get_stats()

    def get_capabilities(self) -> Dict:
        pag_available = False
        try:
            import pyautogui
            pag_available = True
        except ImportError:
            pass
        auto = self._get_automation()
        auto_status = auto.status() if auto else {"ready": False}
        return {
            "allowed_actions": sorted(ALLOWED_ACTIONS),
            "blocked_actions": sorted(BLOCKED_ACTIONS),
            "confirm_required": sorted(CONFIRM_REQUIRED),
            "input_simulation": pag_available,
            "automation": auto_status,
            "os": platform.system(),
        }


# ── Singleton ──────────────────────────────────────────────────────

_engine_instance: Optional[ActionEngine] = None

def get_action_engine() -> ActionEngine:
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = ActionEngine()
    return _engine_instance
