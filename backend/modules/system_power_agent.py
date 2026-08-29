"""
NOVA System Power Agent — Sub-Agent 5 (Step 4)
══════════════════════════════════════════════════════════════════
Gives Nova deep OS control over this Windows machine.

Tools:
  lock_windows_system()       → Lock the Windows workstation immediately
  take_screenshot(save_path)  → Capture full screen, save to Desktop (or path)

Design:
  ✅ lock_windows_system uses ctypes.windll — zero extra dependencies
  ✅ take_screenshot tries pyautogui first, falls back to Pillow ImageGrab
  ✅ Auto-resolves Desktop path dynamically (no hardcoded C:\\Users)
  ✅ Windows-only guard on lock (raises clear error on other OS)
  ✅ All exceptions caught — never raises, never breaks the main loop
  ✅ Does NOT touch voice_engine.py, ElevenLabs, STT, or any existing agent
  ✅ Nova speaks ONE short Hinglish confirmation after each tool
"""

import os
import time
import logging
import platform
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any

logger = logging.getLogger("nova.system_power_agent")

# ══════════════════════════════════════════════════════════════════
# DESKTOP PATH RESOLVER — dynamic, no hardcoded paths
# ══════════════════════════════════════════════════════════════════

def _get_desktop_path() -> Path:
    """
    Dynamically resolve the Desktop path on Windows.
    Tries shell API first, falls back to ~\\Desktop.
    """
    try:
        import ctypes.wintypes
        buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x0000, None, 0, buf)
        desktop = Path(buf.value) / "Desktop"
        if desktop.exists():
            return desktop
    except Exception:
        pass

    # Fallback: standard Windows Desktop path
    desktop = Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    return desktop


# ══════════════════════════════════════════════════════════════════
# SUB-AGENT 5 — SYSTEM POWER CONTROLLER
# ══════════════════════════════════════════════════════════════════

class SystemPowerAgent:
    """
    Sub-Agent 5: Windows System Power Controller.

    Core tools:
      lock_windows_system()           — Lock workstation via ctypes
      take_screenshot(save_path=None) — Capture & save screen (pyautogui or Pillow)

    Also exposes: handle(user_command) for router integration.
    """

    def __init__(self):
        self._pyautogui_available = self._check_pyautogui()
        self._pillow_available    = self._check_pillow()

    def _check_pyautogui(self) -> bool:
        try:
            import pyautogui  # noqa: F401
            logger.info("[POWER] pyautogui available — screenshot via pyautogui ✓")
            return True
        except ImportError:
            logger.info("[POWER] pyautogui not installed — will try Pillow ImageGrab")
            return False

    def _check_pillow(self) -> bool:
        try:
            from PIL import ImageGrab  # noqa: F401
            logger.info("[POWER] Pillow ImageGrab available — screenshot fallback ready ✓")
            return True
        except ImportError:
            logger.warning("[POWER] Pillow not installed — screenshots unavailable")
            return False

    # ── TOOL 1: LOCK WINDOWS SYSTEM ──────────────────────────────

    def lock_windows_system(self) -> Dict[str, Any]:
        """
        Lock the Windows workstation immediately.

        Uses: ctypes.windll.user32.LockWorkStation()
        Safe: Returns error dict (does not raise) on non-Windows or failure.

        Returns:
            {"success": bool, "speak": str, "error": str (on failure)}
        """
        logger.info("[POWER] lock_windows_system() called")

        # Guard: Windows only
        if platform.system() != "Windows":
            msg = f"lock_windows_system is Windows-only. Current OS: {platform.system()}"
            logger.warning(f"[POWER] {msg}")
            return {
                "success": False,
                "speak":   "Boss, ye feature sirf Windows par kaam karta hai.",
                "error":   msg,
            }

        try:
            import ctypes
            result = ctypes.windll.user32.LockWorkStation()

            if result:
                logger.info("[POWER] ✅ Windows workstation locked successfully")
                return {
                    "success": True,
                    "speak":   "Boss, system lock kiya ja raha hai. Apna kaam safe hai! 🔒",
                }
            else:
                # LockWorkStation returns 0 on failure
                error_code = ctypes.get_last_error()
                msg = f"LockWorkStation() returned 0, error code: {error_code}"
                logger.error(f"[POWER] {msg}")
                return {
                    "success": False,
                    "speak":   "Boss, system lock nahi ho paya. Admin permissions check karein.",
                    "error":   msg,
                }

        except Exception as e:
            logger.error(f"[POWER] lock_windows_system failed: {e}", exc_info=True)
            return {
                "success": False,
                "speak":   f"Boss, system lock mein problem aayi: {str(e)[:80]}.",
                "error":   str(e),
            }

    # ── TOOL 2: TAKE SCREENSHOT ───────────────────────────────────

    def take_screenshot(self, save_path: Optional[str] = None) -> Dict[str, Any]:
        """
        Capture the full screen and save as PNG.

        Args:
            save_path: Optional full file path. If None, saves to Desktop
                       as "Nova_Screenshot_YYYYMMDD_HHMMSS.png".

        Priority:
          1. pyautogui.screenshot()   — if installed
          2. PIL.ImageGrab.grab()     — Pillow fallback

        Returns:
            {
              "success": bool,
              "path":    str (saved file path),
              "speak":   str (Hinglish confirmation),
              "error":   str (on failure only),
            }
        """
        logger.info(f"[POWER] take_screenshot() called, save_path={save_path}")

        if not self._pyautogui_available and not self._pillow_available:
            return {
                "success": False,
                "path":    None,
                "speak":   (
                    "Boss, screenshot ke liye pyautogui ya Pillow chahiye. "
                    "Run: pip install pyautogui Pillow"
                ),
                "error": "Neither pyautogui nor Pillow is installed",
            }

        # Resolve save path
        if not save_path:
            timestamp  = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename   = f"Nova_Screenshot_{timestamp}.png"
            save_path  = str(_get_desktop_path() / filename)

        # Ensure parent directory exists
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)

        # ── Method 1: mss (Fastest, works on virtual screens) ──────
        try:
            import mss
            from PIL import Image
            with mss.mss() as sct:
                monitor = sct.monitors[0]
                raw = sct.grab(monitor)
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                img.save(save_path)
            logger.info(f"[POWER] ✅ Screenshot saved via mss: {save_path}")
            return {
                "success": True,
                "path":    save_path,
                "speak":   "Boss, screenshot le liya! Desktop par save ho gaya. 📸",
                "method":  "mss",
            }
        except Exception as mss_err:
            logger.debug(f"[POWER] mss screenshot fallback: {mss_err}")

        # ── Method 2: pyautogui ──────────────────────────────────
        if self._pyautogui_available:
            try:
                import pyautogui
                img = pyautogui.screenshot()
                img.save(save_path)
                logger.info(f"[POWER] ✅ Screenshot saved via pyautogui: {save_path}")
                return {
                    "success": True,
                    "path":    save_path,
                    "speak":   "Boss, screenshot le liya! Desktop par save ho gaya. 📸",
                    "method":  "pyautogui",
                }
            except Exception as pag_err:
                logger.debug(f"[POWER] pyautogui screenshot fallback: {pag_err}")

        # ── Method 3: Pillow ImageGrab fallback ──────────────────
        if self._pillow_available:
            try:
                from PIL import ImageGrab
                img = ImageGrab.grab()
                img.save(save_path)
                logger.info(f"[POWER] ✅ Screenshot saved via Pillow: {save_path}")
                return {
                    "success": True,
                    "path":    save_path,
                    "speak":   "Boss, screenshot le liya! Desktop par save ho gaya. 📸",
                    "method":  "pillow",
                }
            except Exception as pil_err:
                logger.debug(f"[POWER] Pillow screenshot fallback: {pil_err}")

        # If all 3 methods failed
        return {
            "success": False,
            "path":    None,
            "speak":   "Boss, screenshot capture nahi ho paya. Ek baar display settings check karein.",
            "error":   "All screenshot capture methods failed",
        }

    # ── ROUTER HANDLER — parse natural language command ───────────

    def handle(self, user_command: str) -> Dict[str, Any]:
        """
        Parse a natural-language system power command and execute.

        Routes to:
          lock_windows_system()  — if "lock" / "lock karo" etc. detected
          take_screenshot()      — if "screenshot" / "screen capture" etc. detected
        """
        msg = user_command.lower()
        logger.info(f"[POWER] handle: '{user_command[:80]}'")

        # Screenshot detection (check before lock — "screenshot lo" is unambiguous)
        screenshot_keywords = [
            "screenshot", "screen capture", "capture screen",
            "screen shot", "screengrab", "screen grab",
            "snap screen", "screen lo", "screen le",
        ]
        if any(kw in msg for kw in screenshot_keywords):
            result = self.take_screenshot()
            result["action"] = "take_screenshot"
            return result

        # Lock detection
        lock_keywords = [
            "lock", "lock karo", "lock kar", "lock system", "lock pc",
            "lock computer", "lock windows", "system lock", "pc lock",
        ]
        if any(kw in msg for kw in lock_keywords):
            result = self.lock_windows_system()
            result["action"] = "lock_system"
            return result

        # Unknown sub-command
        return {
            "success": False,
            "action":  "unknown",
            "speak":   "Boss, main samjhi nahi — lock karna tha ya screenshot lena tha?",
            "error":   f"Unrecognized system power command: '{user_command[:60]}'",
        }


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_power_agent: Optional[SystemPowerAgent] = None

def get_system_power_agent() -> SystemPowerAgent:
    """Get (or create) the singleton SystemPowerAgent instance."""
    global _power_agent
    if _power_agent is None:
        _power_agent = SystemPowerAgent()
    return _power_agent
