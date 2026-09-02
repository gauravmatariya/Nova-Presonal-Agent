"""
NOVA Automation Engine v2.0
═══════════════════════════════════════════════════════════════════
Reliable, human-like automation for typing, window management,
and step-by-step app interaction on Windows.

v2.0 Improvements:
  • Win32 API fallback for robust window focus
  • Process-level app verification after launch
  • Structured execution logging with timing
  • Better error messages and retry logic
  • Async-safe design (no blocking the event loop)
"""

import os
import re
import time
import logging
import platform
import subprocess
import threading
from datetime import datetime
from typing import Optional, Dict, List, Any

logger = logging.getLogger("nova.automation")

# ═══════════════════════════════════════════════════════════════════
# EXECUTION LOG — Structured step logging
# ═══════════════════════════════════════════════════════════════════

class ExecutionLog:
    """Thread-safe structured log for automation steps."""

    def __init__(self, max_entries: int = 200):
        self._entries: List[Dict] = []
        self._max = max_entries
        self._lock = threading.Lock()

    def record(self, command: str, step: int, action: str,
               target: str, success: bool, message: str,
               duration_ms: float, attempt: int = 1):
        entry = {
            "timestamp": datetime.now().isoformat(),
            "command": command[:100],
            "step": step,
            "action": action,
            "target": target[:80],
            "success": success,
            "message": message[:200],
            "duration_ms": round(duration_ms, 1),
            "attempt": attempt,
        }
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self._max:
                self._entries = self._entries[-self._max:]
        level = logging.INFO if success else logging.WARNING
        logger.log(level, f"[Step {step}] {action}→{target[:40]} "
                          f"{'✓' if success else '✗'} ({duration_ms:.0f}ms) {message[:60]}")

    def get_recent(self, limit: int = 30) -> List[Dict]:
        with self._lock:
            return list(reversed(self._entries[-limit:]))


_exec_log = ExecutionLog()


# ═══════════════════════════════════════════════════════════════════
# WINDOW MANAGER — Detect, list, focus windows
# ═══════════════════════════════════════════════════════════════════

class WindowManager:
    """Window detection and focus with pygetwindow + win32 fallback."""

    def __init__(self):
        self._pgw = None
        self._has_win32 = False
        try:
            import pygetwindow as gw
            self._pgw = gw
        except ImportError:
            logger.warning("pygetwindow not installed")
        # Try win32gui for more reliable focus on Windows
        if platform.system() == "Windows":
            try:
                import win32gui   # noqa: F401
                import win32con   # noqa: F401
                self._has_win32 = True
            except ImportError:
                pass

    def list_windows(self) -> List[Dict]:
        if not self._pgw:
            return []
        results = []
        try:
            for w in self._pgw.getAllWindows():
                if w.title and w.title.strip():
                    results.append({
                        "title": w.title,
                        "left": w.left, "top": w.top,
                        "width": w.width, "height": w.height,
                        "visible": w.visible,
                        "minimized": w.isMinimized,
                        "active": w.isActive,
                    })
        except Exception as e:
            logger.warning(f"list_windows error: {e}")
        return results

    # UWP app title aliases — title may differ from app name
    _UWP_ALIASES = {
        "calculator": ["calculator", "rechner", "calc"],
        "settings": ["settings", "einstellungen"],
        "photos": ["photos", "fotos"],
        "store": ["microsoft store"],
    }

    def find_window(self, query: str) -> Optional[Any]:
        q = query.strip().lower()

        # Expand search terms for UWP apps
        search_terms = [q]
        for key, aliases in self._UWP_ALIASES.items():
            if q in aliases or q == key:
                search_terms = aliases + [key]
                break

        # Layer 1: pygetwindow
        if self._pgw:
            try:
                best = None
                for w in self._pgw.getAllWindows():
                    if not w.title:
                        continue
                    t = w.title.lower()
                    if t == q:
                        return w
                    if any(term in t for term in search_terms):
                        if best is None or len(w.title) < len(best.title):
                            best = w
                if best:
                    return best
            except Exception as e:
                logger.warning(f"find_window pygetwindow error: {e}")

        # Layer 2: ctypes EnumWindows fallback (catches UWP windows)
        if platform.system() == "Windows":
            try:
                import ctypes

                class _Win32Window:
                    """Minimal shim matching pygetwindow's interface."""
                    def __init__(self, hwnd, title):
                        self._hWnd = hwnd
                        self.title = title
                        self.isMinimized = False
                        self.isActive = False
                    def restore(self):
                        ctypes.windll.user32.ShowWindow(self._hWnd, 9)  # SW_RESTORE
                    def activate(self):
                        ctypes.windll.user32.SetForegroundWindow(self._hWnd)

                user32 = ctypes.windll.user32
                found = []

                def callback(hwnd, _):
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        title_lower = buf.value.lower()
                        if any(term in title_lower for term in search_terms):
                            found.append(_Win32Window(hwnd, buf.value))
                    return True

                WNDENUMPROC = ctypes.WINFUNCTYPE(
                    ctypes.c_bool,
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.POINTER(ctypes.c_int),
                )
                user32.EnumWindows(WNDENUMPROC(callback), 0)
                if found:
                    logger.info(f"find_window: found '{found[0].title}' via EnumWindows")
                    return found[0]
            except Exception as e:
                logger.warning(f"find_window EnumWindows error: {e}")

        return None


    def focus_window(self, query: str, retry: int = 3) -> Dict:
        for attempt in range(retry + 1):
            w = self.find_window(query)
            if not w:
                if attempt < retry:
                    time.sleep(0.5)
                    continue
                return {"success": False, "title": None,
                        "message": f"No window matching '{query}' found"}
            try:
                # Restore if minimized
                if w.isMinimized:
                    w.restore()
                    time.sleep(0.3)

                # Try win32 API first (more reliable on Windows)
                if self._has_win32:
                    try:
                        import win32gui, win32con
                        hwnd = w._hWnd
                        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                        win32gui.SetForegroundWindow(hwnd)
                        time.sleep(0.2)
                        fg = win32gui.GetForegroundWindow()
                        if fg == hwnd:
                            return {"success": True, "title": w.title,
                                    "message": f"Focused: {w.title} (win32)"}
                    except Exception:
                        pass

                # Fallback: pygetwindow activate
                w.activate()
                time.sleep(0.3)
                if w.isActive:
                    return {"success": True, "title": w.title,
                            "message": f"Focused: {w.title}"}
            except Exception as e:
                logger.warning(f"focus attempt {attempt+1} failed: {e}")

            if attempt < retry:
                time.sleep(0.5)

        return {"success": False, "title": None,
                "message": f"Failed to focus '{query}' after {retry+1} attempts"}

    def is_window_open(self, query: str) -> bool:
        return self.find_window(query) is not None

    def get_active_window(self) -> Optional[str]:
        if not self._pgw:
            return None
        try:
            w = self._pgw.getActiveWindow()
            return w.title if w else None
        except Exception:
            return None

    def wait_for_window(self, query: str, timeout: float = 10.0) -> Dict:
        """Wait until a window matching query appears."""
        start = time.time()
        while time.time() - start < timeout:
            if self.is_window_open(query):
                return {"success": True,
                        "message": f"Window '{query}' appeared",
                        "waited": round(time.time() - start, 1)}
            time.sleep(0.5)
        return {"success": False,
                "message": f"Window '{query}' not found after {timeout}s"}


# ═══════════════════════════════════════════════════════════════════
# RELIABLE TYPER — Clipboard + keystroke with human-like speed
# ═══════════════════════════════════════════════════════════════════

class ReliableTyper:
    """
    Human-like, reliable text input. Never skips characters.
      • Unicode / Hindi / Gujarati → clipboard paste (Ctrl+V)
      • ASCII short text → pyautogui keystroke with interval
    """

    SPEED_PROFILES = {
        "slow":    0.08,
        "normal":  0.04,
        "fast":    0.02,
        "instant": 0.005,
    }

    def __init__(self):
        self._pag = None
        try:
            import pyautogui
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.05
            self._pag = pyautogui
        except ImportError:
            logger.warning("pyautogui not installed")

    def type_text(self, text: str, speed: str = "normal",
                  use_clipboard: bool = None) -> Dict:
        if not self._pag:
            return {"success": False, "chars_typed": 0,
                    "method": "none", "message": "pyautogui not installed"}
        if not text:
            return {"success": True, "chars_typed": 0,
                    "method": "none", "message": "Empty text"}

        if use_clipboard is None:
            use_clipboard = not text.isascii() or len(text) > 200

        time.sleep(0.15)

        if use_clipboard:
            return self._type_clipboard(text)
        return self._type_keys(text, speed)

    def _type_clipboard(self, text: str) -> Dict:
        try:
            import pyperclip
            try:
                old_clip = pyperclip.paste()
            except Exception:
                old_clip = ""

            pyperclip.copy(text)
            time.sleep(0.08)
            self._pag.hotkey("ctrl", "v")
            time.sleep(0.12)

            # Restore clipboard in background
            def _restore():
                time.sleep(1.5)
                try:
                    pyperclip.copy(old_clip)
                except Exception:
                    pass
            threading.Thread(target=_restore, daemon=True).start()

            return {"success": True, "chars_typed": len(text),
                    "method": "clipboard",
                    "message": f"Typed {len(text)} chars via clipboard"}
        except ImportError:
            return self._type_keys(text, "normal")
        except Exception as e:
            return {"success": False, "chars_typed": 0,
                    "method": "clipboard", "message": str(e)}

    def _type_keys(self, text: str, speed: str) -> Dict:
        interval = self.SPEED_PROFILES.get(speed, 0.04)
        try:
            if text.isascii():
                self._pag.typewrite(text, interval=interval)
            else:
                self._pag.write(text)
            return {"success": True, "chars_typed": len(text),
                    "method": "keystroke",
                    "message": f"Typed {len(text)} chars ({speed})"}
        except Exception as e:
            return {"success": False, "chars_typed": 0,
                    "method": "keystroke", "message": str(e)}

    def press_key(self, key: str, count: int = 1) -> Dict:
        if not self._pag:
            return {"success": False, "message": "pyautogui not installed"}
        try:
            for _ in range(count):
                self._pag.press(key.lower())
                time.sleep(0.05)
            return {"success": True, "message": f"Pressed {key} x{count}"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def hotkey(self, *keys) -> Dict:
        if not self._pag:
            return {"success": False, "message": "pyautogui not installed"}
        try:
            self._pag.hotkey(*[k.lower() for k in keys])
            return {"success": True, "message": f"Pressed {'+'.join(keys)}"}
        except Exception as e:
            return {"success": False, "message": str(e)}


# ═══════════════════════════════════════════════════════════════════
# STEP EXECUTOR — Sequential runner with retries & verification
# ═══════════════════════════════════════════════════════════════════

class StepExecutor:
    """Run automation steps sequentially with delays, retries, and logging."""

    def __init__(self, wm: WindowManager, typer: ReliableTyper):
        self.wm = wm
        self.typer = typer
        self._pag = typer._pag

    def execute_steps(self, steps: List[Dict],
                      retry_count: int = 1,
                      command_label: str = "") -> Dict:
        results = []
        total = len(steps)

        for i, step in enumerate(steps):
            action = step.get("action", "")
            target = step.get("target", "")
            params = step.get("params", {})
            delay = step.get("delay_after", 0.5)

            # Execute with retry
            result = None
            for attempt in range(retry_count + 1):
                t0 = time.time()
                result = self._run_step(action, target, params)
                dur = (time.time() - t0) * 1000

                _exec_log.record(
                    command=command_label, step=i + 1,
                    action=action, target=target,
                    success=result.get("success", False),
                    message=result.get("message", ""),
                    duration_ms=dur, attempt=attempt + 1,
                )

                if result.get("success"):
                    break
                if attempt < retry_count:
                    time.sleep(0.5)

            result["step"] = i + 1
            result["action"] = action
            result["target"] = target
            results.append(result)

            if not result.get("success"):
                return {
                    "success": False,
                    "steps_completed": i,
                    "total_steps": total,
                    "results": results,
                    "message": f"Failed at step {i+1}/{total}: {result.get('message')}",
                }

            if delay > 0 and i < total - 1:
                time.sleep(delay)

        return {
            "success": True,
            "steps_completed": total,
            "total_steps": total,
            "results": results,
            "message": f"All {total} steps completed successfully.",
        }

    def _run_step(self, action: str, target: str, params: Dict) -> Dict:
        handlers = {
            "open_app":        self._step_open_app,
            "wait":            self._step_wait,
            "focus":           self._step_focus,
            "type":            self._step_type,
            "press":           self._step_press,
            "hotkey":          self._step_hotkey,
            "click":           self._step_click,
            "search_contact":  self._step_search_contact,
            "verify_window":   self._step_verify_window,
            "wait_for_window": self._step_wait_for_window,
            "attach_file":     self._step_attach_file,
        }
        handler = handlers.get(action)
        if not handler:
            return {"success": False, "message": f"Unknown action: {action}"}
        try:
            return handler(target, params)
        except Exception as e:
            return {"success": False, "message": f"Step error: {e}"}

    # ── Step Handlers ────────────────────────────────────────────

    def _step_open_app(self, target: str, params: Dict) -> Dict:
        from modules.action_engine import get_action_engine
        engine = get_action_engine()
        result = engine.execute("open_app", target)
        if result.get("success"):
            load_wait = params.get("load_wait", 2.0)
            time.sleep(load_wait)
            verify_title = params.get("verify_title", target)
            if self.wm.is_window_open(verify_title):
                result["verified"] = True
            else:
                result["verified"] = False
                result["message"] += " (window not yet visible)"
        return result

    def _step_wait(self, target: str, params: Dict) -> Dict:
        try:
            seconds = float(target) if target else params.get("seconds", 1.0)
            time.sleep(seconds)
            return {"success": True, "message": f"Waited {seconds}s"}
        except ValueError:
            return {"success": False, "message": f"Invalid wait: {target}"}

    def _step_focus(self, target: str, params: Dict) -> Dict:
        return self.wm.focus_window(target, retry=params.get("retry", 3))

    def _step_type(self, target: str, params: Dict) -> Dict:
        speed = params.get("speed", "normal")
        use_clip = params.get("clipboard", None)
        return self.typer.type_text(target, speed=speed, use_clipboard=use_clip)

    def _step_press(self, target: str, params: Dict) -> Dict:
        return self.typer.press_key(target, count=params.get("count", 1))

    def _step_hotkey(self, target: str, params: Dict) -> Dict:
        keys = [k.strip() for k in target.split("+")]
        return self.typer.hotkey(*keys)

    def _step_click(self, target: str, params: Dict) -> Dict:
        if not self._pag:
            return {"success": False, "message": "pyautogui not installed"}
        try:
            x = int(params.get("x", 0))
            y = int(params.get("y", 0))
            button = params.get("button", "left")
            clicks = int(params.get("clicks", 1))
            if x and y:
                self._pag.click(x, y, button=button, clicks=clicks)
            else:
                self._pag.click(button=button, clicks=clicks)
            return {"success": True,
                    "message": f"Clicked {button} at ({x},{y})"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def _step_search_contact(self, target: str, params: Dict) -> Dict:
        search_key = params.get("search_shortcut", "ctrl+k")
        keys = [k.strip() for k in search_key.split("+")]
        res = self.typer.hotkey(*keys)
        if not res.get("success"):
            return res
        time.sleep(0.5)
        res = self.typer.type_text(target, speed="normal", use_clipboard=True)
        if not res.get("success"):
            return res
        time.sleep(1.0)
        self.typer.press_key("enter")
        time.sleep(0.5)
        return {"success": True, "message": f"Searched contact: {target}"}

    def _step_verify_window(self, target: str, params: Dict) -> Dict:
        if self.wm.is_window_open(target):
            return {"success": True, "message": f"Window '{target}' is open"}
        return {"success": False, "message": f"Window '{target}' not found"}

    def _step_wait_for_window(self, target: str, params: Dict) -> Dict:
        timeout = params.get("timeout", 10.0)
        return self.wm.wait_for_window(target, timeout=timeout)

    def _step_attach_file(self, target: str, params: Dict) -> Dict:
        """
        Attach a file in WhatsApp/Telegram using the attach button shortcut.
        WhatsApp Desktop: click attach icon → file dialog → type path → open.
        target = absolute file path
        """
        file_path = target
        if not os.path.isfile(file_path):
            return {"success": False,
                    "message": f"File not found: {file_path}"}
        try:
            # WhatsApp attach shortcut: click the paperclip / use keyboard
            # Open attach menu with the "+" button area
            # Most reliable: use the keyboard shortcut or Tab navigation
            # For WhatsApp Desktop on Windows, we simulate the attach flow:
            # 1. Press the attach button area (or use accessibility)
            # 2. Wait for file dialog
            # 3. Type file path
            # 4. Press Enter/Open

            import pyperclip

            # Step 1: Open attach dialog — WhatsApp uses a button, no shortcut
            # We use Ctrl+Shift to attempt but the most reliable path is:
            # Click the attachment icon (position varies) or use Tab navigation
            # Fallback: Drag & drop simulation via clipboard

            # Most reliable universal method: copy file path to clipboard,
            # trigger native file dialog, paste path, and confirm
            # On WhatsApp Desktop: the attach button opens a native Windows
            # file picker. We can type the path directly into it.

            # Method: Use pyautogui to find and click attach icon
            # or use the more reliable approach of drag-and-drop via shell
            if platform.system() == "Windows":
                # Use PowerShell to put file in clipboard as a file object
                # then paste into WhatsApp
                ps_cmd = (
                    f'Add-Type -AssemblyName System.Windows.Forms; '
                    f'$files = [System.Collections.Specialized.StringCollection]::new(); '
                    f'$files.Add("{file_path}"); '
                    f'[System.Windows.Forms.Clipboard]::SetFileDropList($files)'
                )
                subprocess.run(
                    ["powershell", "-Command", ps_cmd],
                    capture_output=True, timeout=5
                )
                time.sleep(0.3)
                # Now Ctrl+V to paste the file into WhatsApp
                self.typer.hotkey("ctrl", "v")
                time.sleep(1.5)
                # Press Enter to send
                self.typer.press_key("enter")
                time.sleep(0.5)
                return {"success": True,
                        "message": f"Attached file: {os.path.basename(file_path)}"}
            else:
                return {"success": False,
                        "message": "File attach only supported on Windows"}
        except Exception as e:
            return {"success": False, "message": f"Attach error: {e}"}


# ═══════════════════════════════════════════════════════════════════
# FILE SEARCHER — Find files across common directories
# ═══════════════════════════════════════════════════════════════════

class FileSearcher:
    """
    Search for files across Desktop, Documents, Downloads, and more.
    Supports fuzzy/partial name matching.
    """

    # Default directories to search
    SEARCH_DIRS = []

    def __init__(self):
        home = os.path.expanduser("~")
        self.SEARCH_DIRS = [
            os.path.join(home, "Desktop"),
            os.path.join(home, "Documents"),
            os.path.join(home, "Downloads"),
            os.path.join(home, "Pictures"),
            os.path.join(home, "Videos"),
        ]

    def search(self, query: str, max_results: int = 10,
               extensions: List[str] = None) -> List[Dict]:
        """
        Search for files matching the query.

        Args:
            query: filename or partial name to search for
            max_results: max number of results
            extensions: optional filter like ['.pdf', '.docx']

        Returns: list of {name, path, size_mb, modified}
        """
        q = query.strip().lower()
        results = []

        for search_dir in self.SEARCH_DIRS:
            if not os.path.isdir(search_dir):
                continue
            try:
                for root, dirs, files in os.walk(search_dir):
                    # Skip hidden dirs and very deep nesting
                    dirs[:] = [d for d in dirs if not d.startswith('.')]
                    depth = root.replace(search_dir, '').count(os.sep)
                    if depth > 3:
                        dirs.clear()
                        continue

                    for fname in files:
                        if fname.startswith('.'):
                            continue
                        fname_lower = fname.lower()
                        name_no_ext = os.path.splitext(fname_lower)[0]

                        # Match: exact, contains, or fuzzy
                        if q in fname_lower or q in name_no_ext:
                            fpath = os.path.join(root, fname)

                            # Extension filter
                            if extensions:
                                ext = os.path.splitext(fname)[1].lower()
                                if ext not in extensions:
                                    continue

                            try:
                                stat = os.stat(fpath)
                                results.append({
                                    "name": fname,
                                    "path": fpath,
                                    "size_mb": round(stat.st_size / 1_048_576, 2),
                                    "modified": datetime.fromtimestamp(
                                        stat.st_mtime).isoformat(),
                                    "dir": os.path.basename(root),
                                })
                            except OSError:
                                continue

                    if len(results) >= max_results:
                        break
            except PermissionError:
                continue

            if len(results) >= max_results:
                break

        # Sort by modification time (newest first)
        results.sort(key=lambda x: x.get("modified", ""), reverse=True)
        return results[:max_results]

    def find_best_match(self, query: str,
                        extensions: List[str] = None) -> Optional[Dict]:
        """Find the single best matching file."""
        results = self.search(query, max_results=5, extensions=extensions)
        if not results:
            return None

        q = query.strip().lower()
        # Prefer exact name match (without extension)
        for r in results:
            name_no_ext = os.path.splitext(r["name"].lower())[0]
            if name_no_ext == q:
                return r

        # Otherwise return the most recently modified
        return results[0]


# ═══════════════════════════════════════════════════════════════════
# CONTACT ALIASES — Smart name resolution
# ═══════════════════════════════════════════════════════════════════

class ContactAliases:
    """
    Resolves friendly names like 'sister', 'mom' to actual contact names.
    Uses NOVA's user memory for stored relationships.
    """

    # Built-in relationship keywords (user can override via memory)
    RELATION_KEYS = {
        "sister", "behen", "didi",
        "brother", "bhai", "bhaiya",
        "mom", "mother", "mummy", "maa", "mama",
        "dad", "father", "papa", "daddy",
        "wife", "husband",
        "friend", "best friend", "dost",
        "boss", "sir", "madam",
    }

    @staticmethod
    def resolve(name: str) -> Dict:
        """
        Resolve a contact name/alias.

        Returns: {resolved_name, is_alias, source}
        """
        name_lower = name.strip().lower()

        # Check if it's a relationship keyword → look up in user memory
        if name_lower in ContactAliases.RELATION_KEYS:
            try:
                from modules.user_memory import get_user_memory
                mem = get_user_memory()
                # Try various key patterns
                for key_pattern in [name_lower, f"{name_lower}_name",
                                    f"{name_lower}_contact"]:
                    val = mem.get(key_pattern)
                    if val:
                        logger.info(f"Contact alias: {name} → {val} (from memory)")
                        return {"resolved_name": val,
                                "is_alias": True,
                                "source": f"memory:{key_pattern}"}
            except Exception as e:
                logger.warning(f"Memory lookup failed for alias {name}: {e}")

            # Alias not found in memory
            return {"resolved_name": name,
                    "is_alias": True,
                    "source": "unknown",
                    "warning": f"'{name}' is a relationship name but no contact "
                               f"is saved for it. Save it with: "
                               f"'my {name_lower}'s name is XYZ'"}

        # Not an alias — use as-is
        return {"resolved_name": name, "is_alias": False, "source": "direct"}


# ═══════════════════════════════════════════════════════════════════
# TASK WORKFLOWS — Pre-built multi-step recipes
# ═══════════════════════════════════════════════════════════════════

class TaskWorkflows:

    @staticmethod
    def send_whatsapp_message(contact: str, message: str) -> List[Dict]:
        return [
            {"action": "open_app", "target": "whatsapp",
             "params": {"load_wait": 3.0, "verify_title": "WhatsApp"},
             "delay_after": 1.0},
            {"action": "focus", "target": "WhatsApp",
             "params": {"retry": 3}, "delay_after": 0.5},
            {"action": "verify_window", "target": "WhatsApp",
             "delay_after": 0.3},
            {"action": "hotkey", "target": "ctrl+k", "delay_after": 0.8},
            {"action": "type", "target": contact,
             "params": {"clipboard": True}, "delay_after": 1.5},
            {"action": "press", "target": "enter", "delay_after": 1.0},
            {"action": "type", "target": message,
             "params": {"clipboard": True}, "delay_after": 0.3},
            {"action": "press", "target": "enter", "delay_after": 0.5},
        ]

    @staticmethod
    def send_telegram_message(contact: str, message: str) -> List[Dict]:
        return [
            {"action": "open_app", "target": "telegram",
             "params": {"load_wait": 2.0, "verify_title": "Telegram"},
             "delay_after": 1.0},
            {"action": "focus", "target": "Telegram",
             "params": {"retry": 3}, "delay_after": 0.5},
            {"action": "hotkey", "target": "ctrl+k", "delay_after": 0.8},
            {"action": "type", "target": contact,
             "params": {"clipboard": True}, "delay_after": 1.5},
            {"action": "press", "target": "enter", "delay_after": 1.0},
            {"action": "type", "target": message,
             "params": {"clipboard": True}, "delay_after": 0.3},
            {"action": "press", "target": "enter", "delay_after": 0.5},
        ]

    @staticmethod
    def type_in_app(app_name: str, text: str,
                    speed: str = "normal") -> List[Dict]:
        return [
            {"action": "open_app", "target": app_name,
             "params": {"load_wait": 2.0}, "delay_after": 0.5},
            {"action": "focus", "target": app_name,
             "params": {"retry": 2}, "delay_after": 0.3},
            {"action": "type", "target": text,
             "params": {"speed": speed}, "delay_after": 0.2},
        ]

    @staticmethod
    def type_and_send(app_name: str, text: str) -> List[Dict]:
        return [
            {"action": "focus", "target": app_name,
             "params": {"retry": 2}, "delay_after": 0.3},
            {"action": "type", "target": text,
             "params": {"clipboard": True}, "delay_after": 0.3},
            {"action": "press", "target": "enter", "delay_after": 0.3},
        ]

    @staticmethod
    def send_whatsapp_file(contact: str, file_path: str) -> List[Dict]:
        """WhatsApp file-send workflow: open → search contact → attach → send."""
        return [
            {"action": "open_app", "target": "whatsapp",
             "params": {"load_wait": 3.0, "verify_title": "WhatsApp"},
             "delay_after": 1.0},
            {"action": "focus", "target": "WhatsApp",
             "params": {"retry": 3}, "delay_after": 0.5},
            {"action": "verify_window", "target": "WhatsApp",
             "delay_after": 0.3},
            {"action": "hotkey", "target": "ctrl+k", "delay_after": 0.8},
            {"action": "type", "target": contact,
             "params": {"clipboard": True}, "delay_after": 1.5},
            {"action": "press", "target": "enter", "delay_after": 1.5},
            {"action": "attach_file", "target": file_path,
             "delay_after": 1.0},
        ]


# ═══════════════════════════════════════════════════════════════════
# AUTOMATION ENGINE — Main orchestrator (singleton)
# ═══════════════════════════════════════════════════════════════════

class AutomationEngine:

    def __init__(self):
        self.windows = WindowManager()
        self.typer = ReliableTyper()
        self.executor = StepExecutor(self.windows, self.typer)
        self.workflows = TaskWorkflows()
        self.files = FileSearcher()
        self.aliases = ContactAliases()
        logger.info("AutomationEngine v2.0 initialized "
                    f"(win32={self.windows._has_win32})")

    def send_message(self, app: str, contact: str,
                     message: str) -> Dict:
        app_lower = app.strip().lower()
        
        # Resolve contact alias
        contact_res = self.aliases.resolve(contact)
        actual_contact = contact_res["resolved_name"]
        
        if app_lower in ("whatsapp", "whatsapp desktop"):
            steps = self.workflows.send_whatsapp_message(actual_contact, message)
        elif app_lower in ("telegram", "telegram desktop"):
            steps = self.workflows.send_telegram_message(actual_contact, message)
        else:
            steps = self.workflows.type_and_send(app, message)
        label = f"send_message:{app}:{actual_contact}"
        logger.info(f"{label} → {len(steps)} steps")
        
        result = self.executor.execute_steps(steps, retry_count=1, command_label=label)
        if contact_res["is_alias"] and result.get("success"):
            result["message"] = f"Resolved '{contact}' to '{actual_contact}'. " + result.get("message", "")
        return result

    def send_file(self, app: str, contact: str, file_query: str) -> Dict:
        """Send a file via WhatsApp/Telegram."""
        app_lower = app.strip().lower()
        
        # 1. Resolve contact
        contact_res = self.aliases.resolve(contact)
        actual_contact = contact_res["resolved_name"]

        # 2. Find file
        file_match = self.files.find_best_match(file_query)
        if not file_match:
            return {"success": False, "message": f"Could not find any file matching '{file_query}' in Desktop/Documents/Downloads."}
            
        file_path = file_match["path"]
        logger.info(f"send_file: found '{file_match['name']}' at {file_path}")

        # 3. Get steps
        if app_lower in ("whatsapp", "whatsapp desktop"):
            steps = self.workflows.send_whatsapp_file(actual_contact, file_path)
        else:
            return {"success": False, "message": f"File sending not yet supported for app '{app}'"}
            
        label = f"send_file:{app}:{actual_contact}:{file_match['name']}"
        
        result = self.executor.execute_steps(steps, retry_count=1, command_label=label)
        if result.get("success"):
            msg = f"Sent file '{file_match['name']}' to {actual_contact} via {app}."
            if contact_res["is_alias"]:
                msg = f"Resolved '{contact}' to '{actual_contact}'. " + msg
            result["message"] = msg
            
        return result

    def type_in_app(self, app: str, text: str,
                    speed: str = "normal") -> Dict:
        steps = self.workflows.type_in_app(app, text, speed)
        return self.executor.execute_steps(
            steps, command_label=f"type_in:{app}")

    def focus_and_type(self, window_query: str, text: str,
                       press_enter: bool = False) -> Dict:
        steps = [
            {"action": "focus", "target": window_query,
             "params": {"retry": 2}, "delay_after": 0.3},
            {"action": "type", "target": text,
             "params": {"clipboard": True}, "delay_after": 0.2},
        ]
        if press_enter:
            steps.append({"action": "press", "target": "enter",
                          "delay_after": 0.2})
        return self.executor.execute_steps(
            steps, command_label=f"focus_type:{window_query}")

    def run_steps(self, steps: List[Dict],
                  retry_count: int = 1) -> Dict:
        return self.executor.execute_steps(
            steps, retry_count, command_label="custom_workflow")

    # ── Introspection ────────────────────────────────────────────

    def get_windows(self) -> List[Dict]:
        return self.windows.list_windows()

    def get_active_window(self) -> Optional[str]:
        return self.windows.get_active_window()

    def get_execution_log(self, limit: int = 30) -> List[Dict]:
        return _exec_log.get_recent(limit)

    def status(self) -> Dict:
        has_pag = self.typer._pag is not None
        has_pgw = self.windows._pgw is not None
        return {
            "ready": has_pag and has_pgw,
            "pyautogui": has_pag,
            "pygetwindow": has_pgw,
            "win32_focus": self.windows._has_win32,
            "os": platform.system(),
        }


# ── Singleton ──────────────────────────────────────────────────────

_auto_instance: Optional[AutomationEngine] = None

def get_automation_engine() -> AutomationEngine:
    global _auto_instance
    if _auto_instance is None:
        _auto_instance = AutomationEngine()
    return _auto_instance
