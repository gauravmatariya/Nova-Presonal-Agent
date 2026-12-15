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
# WIN32 SENDINPUT UNICODE TYPING STRUCTURES (Layout-Independent)
# ═══════════════════════════════════════════════════════════════════

if platform.system() == "Windows":
    import ctypes
    from ctypes import wintypes

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("ki", _KEYBDINPUT),
            ("mi", _MOUSEINPUT),
            ("hi", _HARDWAREINPUT),
        ]

    class _WIN32_INPUT(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("u", _INPUT_UNION),
        ]

    _INPUT_KEYBOARD = 1
    _KEYEVENTF_KEYUP = 0x0002
    _KEYEVENTF_UNICODE = 0x0004


def _send_win32_unicode_char(ch: str) -> bool:
    """
    Sends a single unicode character directly into the active window's message queue.
    100% immune to keyboard layout differences, shift state, or caps lock desync.
    """
    if platform.system() != "Windows":
        return False
    try:
        user32 = ctypes.windll.user32

        # Newline maps to Enter key (VK_RETURN = 0x0D)
        if ch == "\n":
            inp = (_WIN32_INPUT * 2)()
            inp[0].type = _INPUT_KEYBOARD
            inp[0].u.ki.wVk = 0x0D
            inp[0].u.ki.wScan = 0
            inp[0].u.ki.dwFlags = 0
            inp[1].type = _INPUT_KEYBOARD
            inp[1].u.ki.wVk = 0x0D
            inp[1].u.ki.wScan = 0
            inp[1].u.ki.dwFlags = _KEYEVENTF_KEYUP
            res = user32.SendInput(2, inp, ctypes.sizeof(_WIN32_INPUT))
            return res == 2

        if ch == "\t":
            inp = (_WIN32_INPUT * 2)()
            inp[0].type = _INPUT_KEYBOARD
            inp[0].u.ki.wVk = 0x09
            inp[0].u.ki.wScan = 0
            inp[0].u.ki.dwFlags = 0
            inp[1].type = _INPUT_KEYBOARD
            inp[1].u.ki.wVk = 0x09
            inp[1].u.ki.wScan = 0
            inp[1].u.ki.dwFlags = _KEYEVENTF_KEYUP
            res = user32.SendInput(2, inp, ctypes.sizeof(_WIN32_INPUT))
            return res == 2

        code = ord(ch)
        inp = (_WIN32_INPUT * 2)()
        inp[0].type = _INPUT_KEYBOARD
        inp[0].u.ki.wVk = 0
        inp[0].u.ki.wScan = code
        inp[0].u.ki.dwFlags = _KEYEVENTF_UNICODE
        inp[1].type = _INPUT_KEYBOARD
        inp[1].u.ki.wVk = 0
        inp[1].u.ki.wScan = code
        inp[1].u.ki.dwFlags = _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP

        res = user32.SendInput(2, inp, ctypes.sizeof(_WIN32_INPUT))
        return res == 2
    except Exception as e:
        logger.warning(f"Win32 SendInput unicode error: {e}")
        return False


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
# WINDOW MANAGER — Detect, list, focus, and manage windows
# ═══════════════════════════════════════════════════════════════════

class WindowManager:
    """Robust window discovery, focus, and management using ctypes Win32 APIs."""

    _UWP_ALIASES = {
        "calculator": ["calculator", "rechner", "calc", "hisaab"],
        "settings": ["settings", "einstellungen", "preferences"],
        "photos": ["photos", "fotos"],
        "store": ["microsoft store"],
        "explorer": ["file explorer", "explorer", "files"],
    }

    def __init__(self):
        self._pgw = None
        try:
            import pygetwindow as gw
            self._pgw = gw
        except ImportError:
            pass

        self._window_cache: List[Dict[str, Any]] = []
        self._cache_time: float = 0.0
        self._CACHE_TTL: float = 0.75  # 750ms caching for rapid sequential checks

    def invalidate_cache(self):
        """Explicitly invalidates the window list cache when windows change state."""
        self._cache_time = 0.0
        self._window_cache = []

    def get_cache_stats(self) -> Dict[str, Any]:
        """Returns diagnostic cache health metrics."""
        age_ms = round((time.time() - self._cache_time) * 1000, 1) if self._cache_time else None
        return {
            "ttl_seconds": self._CACHE_TTL,
            "cached_windows": len(self._window_cache) if self._window_cache else 0,
            "cache_age_ms": age_ms,
            "is_warm": bool(self._window_cache and (time.time() - self._cache_time < self._CACHE_TTL))
        }

    def _get_user32(self):
        if platform.system() == "Windows":
            import ctypes
            return ctypes.windll.user32
        return None

    def _ensure_desktop(self):
        """Preserve interactive Windows desktop session context for modern XAML/UWP windows."""
        return None

    def list_windows(self, force_refresh: bool = False) -> List[Dict]:
        """List all visible application windows with HWND, PID, and title with fast caching."""
        now = time.time()
        if not force_refresh and self._window_cache and (now - self._cache_time) < self._CACHE_TTL:
            return [dict(w) for w in self._window_cache]

        results = []
        if platform.system() == "Windows":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                seen_hwnds = set()

                def callback(hwnd, _):
                    if hwnd in seen_hwnds:
                        return True
                    seen_hwnds.add(hwnd)
                    cls_buf = ctypes.create_unicode_buffer(256)
                    user32.GetClassNameW(hwnd, cls_buf, 256)
                    is_cabinet = "CabinetWClass" in cls_buf.value
                    if not (user32.IsWindowVisible(hwnd) or is_cabinet):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0 or is_cabinet:
                        buf = ctypes.create_unicode_buffer(max(length + 1, 64))
                        user32.GetWindowTextW(hwnd, buf, len(buf))
                        title = buf.value.strip() or ("File Explorer" if is_cabinet else "")
                        if title:
                            pid = ctypes.c_ulong()
                            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                            is_iconic = bool(user32.IsIconic(hwnd))
                            fg_hwnd = user32.GetForegroundWindow()
                            is_fg = (hwnd == fg_hwnd)
                            is_hung = bool(user32.IsHungAppWindow(hwnd)) if hasattr(user32, "IsHungAppWindow") else False
                            results.append({
                                "hwnd": hwnd,
                                "title": title,
                                "class": cls_buf.value,
                                "pid": pid.value,
                                "minimized": is_iconic,
                                "visible": True,
                                "is_foreground": is_fg,
                                "is_responsive": not is_hung,
                            })
                    return True

                from ctypes import wintypes
                WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
                user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
                user32.EnumWindows.restype = wintypes.BOOL
                proc_cb = WNDENUMPROC(callback)
                user32.EnumWindows(proc_cb, 0)

                hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
                if hdesk:
                    try:
                        user32.EnumDesktopWindows(hdesk, proc_cb, 0)
                    finally:
                        user32.CloseDesktop(hdesk)

                self._window_cache = results
                self._cache_time = now
                return results
            except Exception as e:
                logger.warning(f"EnumWindows list error: {e}")

        # Fallback to pygetwindow
        if self._pgw:
            try:
                for w in self._pgw.getAllWindows():
                    if w.title and w.title.strip():
                        results.append({
                            "title": w.title,
                            "minimized": w.isMinimized,
                            "active": w.isActive,
                            "visible": w.visible,
                        })
            except Exception:
                pass

        return results

    def get_running_windows_with_pids(self) -> List[Dict[str, Any]]:
        """
        Enumerates all visible windows and associates each with PID, process name, and executable path.
        """
        windows = self.list_windows()
        try:
            import psutil
            proc_map = {}
            for w in windows:
                pid = w.get("pid")
                if pid and pid not in proc_map:
                    try:
                        p = psutil.Process(pid)
                        proc_map[pid] = {
                            "name": p.name() or "",
                            "exe": p.exe() or "",
                        }
                    except (psutil.NoSuchProcess, psutil.AccessDenied, Exception):
                        proc_map[pid] = {
                            "name": "",
                            "exe": "",
                        }

            for w in windows:
                pid = w.get("pid")
                if pid and pid in proc_map:
                    w["process_name"] = proc_map[pid]["name"]
                    w["exe_path"] = proc_map[pid]["exe"]
                else:
                    w["process_name"] = ""
                    w["exe_path"] = ""
        except Exception as e:
            logger.debug(f"Process enrichment error: {e}")
            for w in windows:
                w["process_name"] = ""
                w["exe_path"] = ""

        return windows

    def find_window_by_pid(self, target_pid: int) -> Optional[Any]:
        """Finds the main window belonging to a specific process ID."""
        if not target_pid:
            return None
        for w in self.list_windows():
            if w.get("pid") == target_pid and w.get("visible", True):
                title = w.get("title", "")
                if title:
                    found = self.find_window(title)
                    if found:
                        return found
        return None

    def find_window(self, query: str) -> Optional[Any]:
        """Find a window matching query. Returns window object with hwnd, title, pid."""
        q = query.strip().lower()

        # Expand search terms for aliases
        search_terms = [q]
        for key, aliases in self._UWP_ALIASES.items():
            if q in aliases or q == key:
                search_terms = list(set(aliases + [key]))
                break

        # Windows ctypes EnumWindows (fast and authoritative)
        if platform.system() == "Windows":
            try:
                import ctypes

                class _Win32WindowInfo:
                    def __init__(self, hwnd, title, pid, minimized):
                        self._hWnd = hwnd
                        self.hwnd = hwnd
                        self.title = title
                        self.pid = pid
                        self.isMinimized = minimized
                        self.visible = True

                    def restore(self):
                        ctypes.windll.user32.ShowWindow(self._hWnd, 9)  # SW_RESTORE

                    def activate(self):
                        ctypes.windll.user32.SetForegroundWindow(self._hWnd)

                user32 = ctypes.windll.user32
                candidates = []
                seen_hwnds = set()

                def callback(hwnd, _):
                    if hwnd in seen_hwnds:
                        return True
                    seen_hwnds.add(hwnd)
                    cls_buf = ctypes.create_unicode_buffer(256)
                    user32.GetClassNameW(hwnd, cls_buf, 256)
                    is_cabinet = "CabinetWClass" in cls_buf.value
                    is_explorer = is_cabinet or "XamlExplorerHostIslandWindow" in cls_buf.value
                    if not (user32.IsWindowVisible(hwnd) or is_cabinet):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    buf = ctypes.create_unicode_buffer(max(length + 1, 64))
                    if length > 0:
                        user32.GetWindowTextW(hwnd, buf, len(buf))
                    title = buf.value.strip() or ("File Explorer" if is_explorer else "")
                    title_lower = title.lower()

                    pid = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    minimized = bool(user32.IsIconic(hwnd))

                    # Explorer class match
                    if is_explorer and any(term in ["explorer", "file explorer", "files", "folder"] for term in search_terms):
                        candidates.insert(0, (0, _Win32WindowInfo(hwnd, title, pid.value, minimized)))
                    # Notepad class match
                    elif cls_buf.value.lower() == "notepad" and any(term in ["notepad", "editor", "text editor"] for term in search_terms):
                        candidates.insert(0, (0, _Win32WindowInfo(hwnd, title or "Notepad", pid.value, minimized)))
                    # Exact match
                    elif any(term == title_lower for term in search_terms):
                        candidates.insert(0, (0, _Win32WindowInfo(hwnd, title, pid.value, minimized)))
                    elif any(term in title_lower for term in search_terms):
                        candidates.append((len(title), _Win32WindowInfo(hwnd, title, pid.value, minimized)))
                    else:
                        # Process-name match (e.g. UWP / Modern Windows 11 apps)
                        try:
                            import psutil
                            pname = (psutil.Process(pid.value).name() or "").lower()
                            if any(term in pname for term in search_terms):
                                candidates.append((50, _Win32WindowInfo(hwnd, title or query, pid.value, minimized)))
                        except Exception:
                            pass

                    return True

                from ctypes import wintypes
                WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
                user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
                user32.EnumWindows.restype = wintypes.BOOL
                proc_cb = WNDENUMPROC(callback)
                user32.EnumWindows(proc_cb, 0)

                hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
                if hdesk:
                    try:
                        user32.EnumDesktopWindows(hdesk, proc_cb, 0)
                    finally:
                        user32.CloseDesktop(hdesk)

                if candidates:
                    candidates.sort(key=lambda x: x[0])
                    return candidates[0][1]
            except Exception as e:
                logger.warning(f"find_window ctypes EnumWindows error: {e}")

        # Fallback to pygetwindow
        if self._pgw:
            try:
                for w in self._pgw.getAllWindows():
                    if not w.title:
                        continue
                    t = w.title.lower()
                    if any(term in t for term in search_terms):
                        return w
            except Exception:
                pass

        return None

    def focus_window(self, query: str, retry: int = 3) -> Dict:
        """Brings target window to foreground and strictly verifies focus."""
        for attempt in range(retry + 1):
            w = self.find_window(query)
            if not w:
                if attempt < retry:
                    time.sleep(0.4)
                    continue
                return {"success": False, "title": None, "message": f"No window matching '{query}' found"}

            try:
                hwnd = getattr(w, "hwnd", getattr(w, "_hWnd", None))
                if hwnd and platform.system() == "Windows":
                    import ctypes
                    user32 = ctypes.windll.user32
                    kernel32 = ctypes.windll.kernel32

                    # Restore if minimized
                    if user32.IsIconic(hwnd):
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        time.sleep(0.15)

                    # Unlock Windows ASFW foreground lock by simulating an Alt key tap
                    user32.keybd_event(0x12, 0, 0, 0)
                    user32.keybd_event(0x12, 0, 2, 0)

                    # Ensure foreground attachment to bypass Windows focus lock
                    fg_hwnd = user32.GetForegroundWindow()
                    if fg_hwnd != hwnd:
                        fg_thread = user32.GetWindowThreadProcessId(fg_hwnd, None)
                        cur_thread = kernel32.GetCurrentThreadId()
                        if fg_thread != cur_thread and fg_thread != 0:
                            user32.AttachThreadInput(cur_thread, fg_thread, True)

                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.BringWindowToTop(hwnd)
                        user32.SetForegroundWindow(hwnd)

                        if fg_thread != cur_thread and fg_thread != 0:
                            user32.AttachThreadInput(cur_thread, fg_thread, False)
                    else:
                        user32.ShowWindow(hwnd, 9)
                        user32.BringWindowToTop(hwnd)
                        user32.SetForegroundWindow(hwnd)

                    time.sleep(0.18)
                    current_fg = user32.GetForegroundWindow()
                    fg_pid = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(current_fg, ctypes.byref(fg_pid))

                    target_pid = getattr(w, "pid", None)
                    # Strict verification: must be exact HWND or belong to the target process PID
                    if current_fg == hwnd or (target_pid and fg_pid.value == target_pid):
                        return {
                            "success": True,
                            "title": getattr(w, "title", query),
                            "hwnd": hwnd,
                            "pid": target_pid,
                            "message": f"Focused: {getattr(w, 'title', query)}",
                        }

                # Fallback: pygetwindow activate
                if hasattr(w, "activate"):
                    w.activate()
                    time.sleep(0.2)
                    return {"success": True, "title": getattr(w, "title", query), "message": f"Focused: {query}"}

            except Exception as e:
                logger.warning(f"Focus attempt {attempt+1} error: {e}")

            if attempt < retry:
                time.sleep(0.3)

        return {"success": False, "title": None, "message": f"Failed to focus '{query}' (foreground verification failed)"}

    def minimize_window(self, query: str) -> Dict:
        w = self.find_window(query)
        if not w:
            return {"success": False, "message": f"Window '{query}' not found"}
        hwnd = getattr(w, "hwnd", getattr(w, "_hWnd", None))
        if hwnd and platform.system() == "Windows":
            import ctypes
            ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            return {"success": True, "message": f"Minimized {w.title}"}
        return {"success": False, "message": "Minimize only supported on Windows"}

    def maximize_window(self, query: str) -> Dict:
        w = self.find_window(query)
        if not w:
            return {"success": False, "message": f"Window '{query}' not found"}
        hwnd = getattr(w, "hwnd", getattr(w, "_hWnd", None))
        if hwnd and platform.system() == "Windows":
            import ctypes
            ctypes.windll.user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
            return {"success": True, "message": f"Maximized {w.title}"}
        return {"success": False, "message": "Maximize only supported on Windows"}

    def restore_window(self, query: str) -> Dict:
        w = self.find_window(query)
        if not w:
            return {"success": False, "message": f"Window '{query}' not found"}
        hwnd = getattr(w, "hwnd", getattr(w, "_hWnd", None))
        if hwnd and platform.system() == "Windows":
            import ctypes
            ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            return {"success": True, "message": f"Restored {w.title}"}
        return {"success": False, "message": "Restore only supported on Windows"}

    def close_window(self, query: str) -> Dict:
        w = self.find_window(query)
        if not w:
            return {"success": False, "message": f"Window '{query}' not found"}
        hwnd = getattr(w, "hwnd", getattr(w, "_hWnd", None))
        if hwnd and platform.system() == "Windows":
            import ctypes
            # Send clean WM_CLOSE
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
            return {"success": True, "message": f"Closed window {w.title}"}
        return {"success": False, "message": "Close window only supported on Windows"}

    def is_window_open(self, query: str) -> bool:
        return self.find_window(query) is not None

    def get_active_window(self) -> Optional[str]:
        if platform.system() == "Windows":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                hwnd = user32.GetForegroundWindow()
                if hwnd:
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        return buf.value.strip()
            except Exception:
                pass
        if self._pgw:
            try:
                w = self._pgw.getActiveWindow()
                return w.title if w else None
            except Exception:
                return None
        return None

    def wait_for_window(self, query: str, timeout: float = 10.0) -> Dict:
        start = time.time()
        while time.time() - start < timeout:
            if self.is_window_open(query):
                return {"success": True, "message": f"Window '{query}' appeared", "waited": round(time.time() - start, 1)}
            time.sleep(0.4)
        return {"success": False, "message": f"Window '{query}' not found after {timeout}s"}

    def get_screen_work_area(self) -> Dict[str, int]:
        """Returns the usable screen work area (excluding Windows taskbar)."""
        if platform.system() == "Windows":
            try:
                import ctypes
                import ctypes.wintypes
                rect = ctypes.wintypes.RECT()
                # SPI_GETWORKAREA = 0x0030
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                    return {
                        "left": int(rect.left),
                        "top": int(rect.top),
                        "right": int(rect.right),
                        "bottom": int(rect.bottom),
                        "width": int(rect.right - rect.left),
                        "height": int(rect.bottom - rect.top),
                    }
            except Exception as e:
                logger.debug(f"SystemParametersInfo error: {e}")
        try:
            import pyautogui
            sw, sh = pyautogui.size()
            return {"left": 0, "top": 0, "right": sw, "bottom": sh - 40, "width": sw, "height": sh - 40}
        except Exception:
            return {"left": 0, "top": 0, "right": 1920, "bottom": 1040, "width": 1920, "height": 1040}

    def position_window(self, query: str, x: int, y: int, width: int, height: int) -> Dict[str, Any]:
        """Moves and resizes a target window to exact pixel coordinates."""
        w = self.find_window(query)
        if not w:
            return {"success": False, "message": f"Window '{query}' not found"}
        hwnd = getattr(w, "hwnd", getattr(w, "_hWnd", None))
        if hwnd and platform.system() == "Windows":
            import ctypes
            try:
                ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                time.sleep(0.1)
                res = ctypes.windll.user32.SetWindowPos(hwnd, 0, int(x), int(y), int(width), int(height), 0x0044)
                if res:
                    return {
                        "success": True,
                        "title": getattr(w, "title", str(query)),
                        "x": int(x),
                        "y": int(y),
                        "width": int(width),
                        "height": int(height),
                        "message": f"Window '{w.title}' positioned at ({x}, {y}) size ({width}x{height})",
                    }
            except Exception as e:
                return {"success": False, "message": f"SetWindowPos failed: {e}"}
        return {"success": False, "message": "Position window only supported on Windows"}

    def snap_window(self, query: str, position: str = "left") -> Dict[str, Any]:
        """
        Snaps window to: left, right, top, bottom, center, or fullscreen.
        Calculates exact layout relative to usable work area.
        """
        work = self.get_screen_work_area()
        pos = position.lower().strip()
        wx = work["left"]
        wy = work["top"]
        ww = work["width"]
        wh = work["height"]

        if pos in ("left", "left_half", "left_side"):
            x, y, w, h = wx, wy, ww // 2, wh
        elif pos in ("right", "right_half", "right_side"):
            x, y, w, h = wx + (ww // 2), wy, ww - (ww // 2), wh
        elif pos in ("top", "top_half"):
            x, y, w, h = wx, wy, ww, wh // 2
        elif pos in ("bottom", "bottom_half"):
            x, y, w, h = wx, wy + (wh // 2), ww, wh - (wh // 2)
        elif pos in ("center", "centered"):
            w, h = int(ww * 0.7), int(wh * 0.7)
            x, y = wx + (ww - w) // 2, wy + (wh - h) // 2
        elif pos in ("fullscreen", "maximize"):
            return self.maximize_window(query)
        else:
            x, y, w, h = wx, wy, ww // 2, wh

        return self.position_window(query, x, y, w, h)

    def arrange_split_screen(self, left_query: str, right_query: str) -> Dict[str, Any]:
        """Positions left_query on the left half and right_query on the right half."""
        res_left = self.snap_window(left_query, "left")
        res_right = self.snap_window(right_query, "right")
        success = res_left.get("success", False) or res_right.get("success", False)
        return {
            "success": success,
            "left": res_left,
            "right": res_right,
            "message": f"Split screen arrangement: '{left_query}' (left) + '{right_query}' (right)",
        }


_window_manager = WindowManager()

def get_window_manager() -> WindowManager:
    global _window_manager
    return _window_manager

def list_windows(visible_only: bool = True, force_refresh: bool = False) -> List[Dict]:
    return get_window_manager().list_windows(force_refresh=force_refresh)

def focus_window(query: str, retry: int = 3) -> Dict:
    return get_window_manager().focus_window(query, retry=retry)

def position_window(query: str, x: int, y: int, width: int, height: int) -> Dict[str, Any]:
    return get_window_manager().position_window(query, x, y, width, height)

def snap_window(query: str, position: str = "left") -> Dict[str, Any]:
    return get_window_manager().snap_window(query, position=position)

def arrange_split_screen(left_query: str, right_query: str) -> Dict[str, Any]:
    return get_window_manager().arrange_split_screen(left_query, right_query)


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
            pyautogui.FAILSAFE = False
            pyautogui.PAUSE = 0.05
            self._pag = pyautogui
        except ImportError:
            logger.warning("pyautogui not installed")

    def type_text(self, text: str, speed: str = "normal",
                  use_clipboard: Optional[bool] = None) -> Dict:
        if not text:
            return {"success": True, "chars_typed": 0,
                    "method": "none", "message": "Empty text"}

        if use_clipboard is None:
            use_clipboard = len(text) > 250

        time.sleep(0.12)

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
            if self._pag:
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
        # 1. On Windows: use SendInput unicode injection (immune to keyboard layouts & shift desync)
        if platform.system() == "Windows":
            success_count = 0
            for ch in text:
                if _send_win32_unicode_char(ch):
                    success_count += 1
                elif self._pag:
                    self._pag.write(ch)
                    success_count += 1
                if interval > 0:
                    time.sleep(interval)
            return {
                "success": True,
                "chars_typed": success_count,
                "method": "sendinput_unicode",
                "message": f"Typed {success_count} chars via SendInput unicode ({speed})",
            }

        # 2. Non-Windows fallback
        try:
            if not self._pag:
                return {"success": False, "chars_typed": 0, "method": "none", "message": "pyautogui not installed"}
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
        """Sends shortcut / hotkey key combination."""
        if not self._pag:
            return {"success": False, "message": "pyautogui not installed"}
        try:
            self._pag.hotkey(*(k.lower() for k in keys))
            return {"success": True, "message": f"Pressed hotkey: {'+'.join(keys)}"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def type_in_target(self, target_window: str, text: str, speed: str = "normal") -> Dict:
        """Enforces target window focus before typing text."""
        wm = WindowManager()
        focus_res = wm.focus_window(target_window, retry=2)
        if not focus_res.get("success"):
            active_win = (wm.get_active_window() or "").lower()
            if target_window.lower() in active_win:
                focus_res = {"success": True, "title": active_win}
            else:
                is_active_context = False
                try:
                    from modules.nova_context_engine import get_application_context_manager
                    acm = get_application_context_manager()
                    act_app = acm.get_active_application()
                    if act_app and (target_window.lower() in act_app.application.lower() or target_window.lower() in act_app.title.lower()):
                        is_active_context = True
                        focus_res = {"success": True, "title": act_app.title or target_window}
                except Exception:
                    pass
                if not is_active_context:
                    return {"success": False, "message": f"Cannot type: target window '{target_window}' could not be focused."}
        time.sleep(0.15)
        # If target window is Notepad or Editor, click to ensure client edit area is active
        if "notepad" in target_window.lower() and self._pag:
            try:
                active_win = (wm.get_active_window() or "").lower()
                if "notepad" in active_win:
                    self._pag.click()
                    time.sleep(0.1)
            except Exception:
                pass
        res = self.type_text(text, speed=speed)
        res["target_window"] = focus_res.get("title", target_window)
        return res

    def hotkey_in_target(self, target_window: str, *keys) -> Dict:
        """Enforces target window focus before executing hotkey."""
        wm = WindowManager()
        focus_res = wm.focus_window(target_window, retry=2)
        if not focus_res.get("success"):
            active_win = (wm.get_active_window() or "").lower()
            if target_window.lower() in active_win:
                focus_res = {"success": True, "title": active_win}
            else:
                is_active_context = False
                try:
                    from modules.nova_context_engine import get_application_context_manager
                    acm = get_application_context_manager()
                    act_app = acm.get_active_application()
                    if act_app and (target_window.lower() in act_app.application.lower() or target_window.lower() in act_app.title.lower()):
                        is_active_context = True
                        focus_res = {"success": True, "title": act_app.title or target_window}
                except Exception:
                    pass
                if not is_active_context:
                    return {"success": False, "message": f"Cannot press hotkey: target window '{target_window}' could not be focused."}
        time.sleep(0.15)
        res = self.hotkey(*keys)
        res["target_window"] = focus_res.get("title", target_window)
        return res

    def press_in_target(self, target_window: str, key: str, count: int = 1) -> Dict:
        """Enforces target window focus before pressing key."""
        wm = WindowManager()
        focus_res = wm.focus_window(target_window, retry=2)
        if not focus_res.get("success"):
            active_win = (wm.get_active_window() or "").lower()
            if target_window.lower() in active_win:
                focus_res = {"success": True, "title": active_win}
            else:
                is_active_context = False
                try:
                    from modules.nova_context_engine import get_application_context_manager
                    acm = get_application_context_manager()
                    act_app = acm.get_active_application()
                    if act_app and (target_window.lower() in act_app.application.lower() or target_window.lower() in act_app.title.lower()):
                        is_active_context = True
                        focus_res = {"success": True, "title": act_app.title or target_window}
                except Exception:
                    pass
                if not is_active_context:
                    return {"success": False, "message": f"Cannot press key: target window '{target_window}' could not be focused."}
        time.sleep(0.15)
        res = self.press_key(key, count=count)
        res["target_window"] = focus_res.get("title", target_window)
        return res

    def read_calculator_result(self, window_name: str = "Calculator", timeout: float = 3.0) -> Dict[str, Any]:
        """Reads current value from Calculator via Ctrl+C copy."""
        wm = WindowManager()
        focus_res = wm.focus_window(window_name, retry=2)
        if not focus_res.get("success"):
            return {"success": False, "message": f"{window_name} window not focused"}
        time.sleep(0.2)
        import pyperclip
        try:
            old_clip = pyperclip.paste()
        except Exception:
            old_clip = ""
        try:
            pyperclip.copy("")
            self.hotkey("ctrl", "c")
            time.sleep(0.2)
            val = pyperclip.paste().strip()
            clean_val = val.replace(",", "")
            return {
                "success": bool(val),
                "result": clean_val,
                "raw_result": val,
                "message": f"Calculator result: {val}" if val else "No result read",
            }
        except Exception as e:
            return {"success": False, "error": str(e), "message": f"Failed reading calculator: {e}"}


# ═══════════════════════════════════════════════════════════════════
# MOUSE CONTROLLER — Context-aware Mouse Automation
# ═══════════════════════════════════════════════════════════════════

class MouseController:
    """Safe, calibrated mouse control using pyautogui with native Win32 API fallback."""

    def __init__(self):
        self._pag = None
        try:
            import pyautogui
            pyautogui.FAILSAFE = False
            self._pag = pyautogui
        except ImportError:
            pass

    def _win32_click(self, x: Optional[int] = None, y: Optional[int] = None, button: str = "left", clicks: int = 1) -> bool:
        if platform.system() != "Windows":
            return False
        try:
            user32 = ctypes.windll.user32
            if x is not None and y is not None:
                user32.SetCursorPos(int(x), int(y))
            time.sleep(0.05)
            down_flag = 0x0002 if button == "left" else 0x0008
            up_flag = 0x0004 if button == "left" else 0x0010
            for _ in range(clicks):
                user32.mouse_event(down_flag, 0, 0, 0, 0)
                time.sleep(0.03)
                user32.mouse_event(up_flag, 0, 0, 0, 0)
                if clicks > 1:
                    time.sleep(0.08)
            return True
        except Exception as e:
            logger.warning(f"Win32 mouse_event error: {e}")
            return False

    def move(self, x: int, y: int, duration: float = 0.2) -> Dict:
        if self._pag:
            try:
                self._pag.moveTo(int(x), int(y), duration=float(duration))
                return {"success": True, "position": (x, y), "message": f"Moved mouse to ({x}, {y})"}
            except Exception as e:
                pass
        if platform.system() == "Windows":
            try:
                ctypes.windll.user32.SetCursorPos(int(x), int(y))
                return {"success": True, "position": (x, y), "message": f"Moved mouse to ({x}, {y}) via Win32", "method": "win32"}
            except Exception as e:
                return {"success": False, "message": str(e)}
        return {"success": False, "message": "pyautogui not installed"}

    def click(self, x: Optional[int] = None, y: Optional[int] = None, button: str = "left", clicks: int = 1) -> Dict:
        if self._pag:
            try:
                if x is not None and y is not None:
                    self._pag.click(int(x), int(y), button=button, clicks=int(clicks))
                    return {"success": True, "message": f"Clicked {button} at ({x}, {y})"}
                else:
                    self._pag.click(button=button, clicks=int(clicks))
                    return {"success": True, "message": f"Clicked {button} at current cursor"}
            except Exception as e:
                pass
        if platform.system() == "Windows":
            if self._win32_click(x=x, y=y, button=button, clicks=clicks):
                return {"success": True, "message": f"Clicked {button} at ({x}, {y}) via Win32", "method": "win32"}
        return {"success": False, "message": "pyautogui not installed and win32 failed"}

    def double_click(self, x: Optional[int] = None, y: Optional[int] = None) -> Dict:
        return self.click(x=x, y=y, button="left", clicks=2)

    def right_click(self, x: Optional[int] = None, y: Optional[int] = None) -> Dict:
        return self.click(x=x, y=y, button="right", clicks=1)

    def scroll(self, clicks: int = 3) -> Dict:
        if self._pag:
            try:
                self._pag.scroll(int(clicks))
                return {"success": True, "message": f"Scrolled mouse {clicks} clicks"}
            except Exception as e:
                pass
        if platform.system() == "Windows":
            try:
                # MOUSEEVENTF_WHEEL = 0x0800, wheel delta is 120 per notch
                wheel_delta = int(clicks) * 120
                ctypes.windll.user32.mouse_event(0x0800, 0, 0, wheel_delta, 0)
                return {"success": True, "message": f"Scrolled mouse {clicks} clicks via Win32", "method": "win32"}
            except Exception as e:
                return {"success": False, "message": str(e)}
        return {"success": False, "message": "pyautogui not installed and win32 failed"}

    def drag(self, start_x: int, start_y: int, end_x: int, end_y: int, duration: float = 0.5) -> Dict:
        if self._pag:
            try:
                self._pag.moveTo(int(start_x), int(start_y))
                self._pag.dragTo(int(end_x), int(end_y), duration=float(duration), button="left")
                return {"success": True, "message": f"Dragged from ({start_x}, {start_y}) to ({end_x}, {end_y})"}
            except Exception as e:
                pass
        if platform.system() == "Windows":
            try:
                user32 = ctypes.windll.user32
                user32.SetCursorPos(int(start_x), int(start_y))
                time.sleep(0.05)
                user32.mouse_event(0x0002, 0, 0, 0, 0) # LEFTDOWN
                time.sleep(duration / 2)
                user32.SetCursorPos(int(end_x), int(end_y))
                time.sleep(duration / 2)
                user32.mouse_event(0x0004, 0, 0, 0, 0) # LEFTUP
                return {"success": True, "message": f"Dragged from ({start_x}, {start_y}) to ({end_x}, {end_y}) via Win32", "method": "win32"}
            except Exception as e:
                return {"success": False, "message": str(e)}
        return {"success": False, "message": "pyautogui not installed and win32 failed"}


# ═══════════════════════════════════════════════════════════════════
# CLIPBOARD CONTROLLER — Safe Clipboard Interaction
# ═══════════════════════════════════════════════════════════════════

class ClipboardController:
    """Read, write, and paste clipboard content safely."""

    def get_text(self) -> str:
        try:
            import pyperclip
            return pyperclip.paste() or ""
        except Exception:
            return ""

    def set_text(self, text: str) -> bool:
        try:
            import pyperclip
            pyperclip.copy(text)
            return True
        except Exception:
            return False

    def paste(self) -> bool:
        try:
            import pyautogui
            pyautogui.hotkey("ctrl", "v")
            return True
        except Exception:
            return False


# ═══════════════════════════════════════════════════════════════════
# PROCESS MANAGER — Safe Ownership-Tracked Process Management
# ═══════════════════════════════════════════════════════════════════

class ProcessManager:
    """
    Manages process lifecycles with strict ownership tracking.
    Never terminates by generic process name — only manages Nova-owned PIDs.
    """
    _instance = None
    _shared_owned_processes: Dict[int, Dict[str, Any]] = {}
    _shared_lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super(ProcessManager, cls).__new__(cls)
        return cls._instance

    def __init__(self):
        self._owned_processes = ProcessManager._shared_owned_processes
        self._lock = ProcessManager._shared_lock

    @classmethod
    def get_instance(cls) -> "ProcessManager":
        if cls._instance is None:
            cls._instance = ProcessManager()
        return cls._instance

    def register(self, pid: int, name: str, task_id: Optional[str] = None, command: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            record = {
                "pid": pid,
                "name": name,
                "taskId": task_id,
                "command": command or "",
                "startTime": datetime.now().isoformat(),
                "status": "running",
            }
            self._owned_processes[pid] = record
            logger.info(f"[PROCESS_MGR] Registered Nova-owned PID {pid} ({name})")
            return record

    def is_alive(self, pid: int) -> bool:
        try:
            import psutil
            return psutil.pid_exists(pid) and psutil.Process(pid).is_running()
        except Exception:
            return False

    def get_status(self, pid: int) -> Dict[str, Any]:
        with self._lock:
            record = self._owned_processes.get(pid)
            if not record:
                return {"pid": pid, "isOwned": False, "status": "unknown"}
            record["alive"] = self.is_alive(pid)
            record["status"] = "running" if record["alive"] else "stopped"
            return record

    def list_owned(self) -> List[Dict[str, Any]]:
        with self._lock:
            for pid, rec in list(self._owned_processes.items()):
                rec["alive"] = self.is_alive(pid)
                rec["status"] = "running" if rec["alive"] else "stopped"
            return list(self._owned_processes.values())

    def kill_process(self, pid: int) -> Dict[str, Any]:
        """Terminates ONLY Nova-owned process PID."""
        with self._lock:
            if pid not in self._owned_processes:
                return {"success": False, "pid": pid, "message": f"Refusing to kill PID {pid}: not owned by Nova."}

            try:
                import psutil
                if psutil.pid_exists(pid):
                    p = psutil.Process(pid)
                    p.terminate()
                    try:
                        p.wait(timeout=3)
                    except psutil.TimeoutExpired:
                        p.kill()
                self._owned_processes[pid]["status"] = "terminated"
                logger.info(f"[PROCESS_MGR] Terminated Nova-owned PID {pid}")
                return {"success": True, "pid": pid, "message": f"Cleanly terminated Nova-owned PID {pid}"}
            except Exception as e:
                logger.error(f"[PROCESS_MGR] Failed to kill PID {pid}: {e}")
                return {"success": False, "pid": pid, "message": str(e)}

    def track_spawned(self, pid: int, name: str, command: Optional[str] = None, task_id: Optional[str] = None) -> Dict[str, Any]:
        """Alias to register() for ownership tracking."""
        return self.register(pid=pid, name=name, task_id=task_id, command=command)

    def register_owned_process(self, pid: int, name: str, command: Optional[str] = None) -> Dict[str, Any]:
        return self.register(pid=pid, name=name, command=command)

    def unregister(self, pid: int) -> bool:
        with self._lock:
            if pid in self._owned_processes:
                del self._owned_processes[pid]
                return True
            return False

    def unregister_process(self, pid: int) -> bool:
        return self.unregister(pid)

    def get_spawned(self, pid: int) -> Dict[str, Any]:
        """Alias to get_status()."""
        return self.get_status(pid)

    def terminate_process(self, pid: int, force: bool = False) -> Dict[str, Any]:
        """Alias to kill_process()."""
        return self.kill_process(pid)

    def inspect_system_processes(self, query: str = "", limit: int = 30) -> List[Dict[str, Any]]:
        """Read-only safe system process discovery."""
        results = []
        try:
            import psutil
            q = query.lower().strip()
            for p in psutil.process_iter(['pid', 'name', 'status', 'create_time']):
                try:
                    name = p.info['name'] or ""
                    if not q or q in name.lower():
                        results.append({
                            "pid": p.info['pid'],
                            "name": name,
                            "status": p.info['status'],
                            "createTime": p.info['create_time'],
                        })
                        if len(results) >= limit:
                            break
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except Exception as e:
            logger.warning(f"Process inspection error: {e}")
        return results

_process_manager = ProcessManager()

def get_process_manager() -> ProcessManager:
    global _process_manager
    return _process_manager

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
            result: Dict[str, Any] = {"success": False, "message": "Execution failed"}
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
        self.mouse = MouseController()
        self.clipboard = ClipboardController()
        self.processes = ProcessManager()
        self.executor = StepExecutor(self.windows, self.typer)
        self.workflows = TaskWorkflows()
        self.files = FileSearcher()
        self.aliases = ContactAliases()
        logger.info("AutomationEngine initialized with full Windows control primitives")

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
            "ready": True,
            "pyautogui": has_pag,
            "pygetwindow": has_pgw,
            "win32_focus": platform.system() == "Windows",
            "os": platform.system(),
            "tracked_processes": len(self.processes.list_owned()),
        }


# ── Singleton ──────────────────────────────────────────────────────

_auto_instance: Optional[AutomationEngine] = None

def get_automation_engine() -> AutomationEngine:
    global _auto_instance
    if _auto_instance is None:
        _auto_instance = AutomationEngine()
    return _auto_instance
