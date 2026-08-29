"""
NOVA Communication Agent — Sub-Agent 4 (Step 4)
══════════════════════════════════════════════════════════════════
Gives Nova the ability to send WhatsApp messages via WhatsApp Web
deep links — no Playwright, no QR scans, no extra dependencies.

How it works:
  • send_whatsapp_message(contact_number, message_text)
      → Opens: https://web.whatsapp.com/send?phone=<number>&text=<encoded>
      → If pyautogui is available: waits 10s, presses Enter to auto-send
      → Otherwise: message is pre-filled and ready for one-click send

Phone number format:
  • Pass digits only, or with country code: "919876543210", "+91 98765 43210"
  • Strips all non-digit chars automatically (except leading +)
  • Always opens WhatsApp Web — works whether WhatsApp Desktop is installed or not

Design:
  ✅ Uses stdlib only (webbrowser + urllib.parse) — zero extra installs
  ✅ pyautogui auto-send is OPTIONAL — graceful degradation if not installed
  ✅ All exceptions caught — never raises, never breaks the main loop
  ✅ Does NOT touch voice_engine.py, ElevenLabs, STT, or any existing agent
  ✅ Nova speaks ONE short Hinglish confirmation after execution
"""

import os
import re
import time
import shutil
import logging
import subprocess
import threading
import webbrowser
import urllib.parse
import platform
from typing import Optional, Dict, Any

logger = logging.getLogger("nova.communication_agent")

# ══════════════════════════════════════════════════════════════════
# PHONE NUMBER NORMALIZER
# ══════════════════════════════════════════════════════════════════

def _normalize_phone(raw: str) -> str:
    """
    Normalize a phone number for WhatsApp Web deep links.

    Examples:
      "+91 98765 43210"  → "919876543210"
      "98765-43210"      → "9198765432100"  (adds India code if <10 digits)
      "919876543210"     → "919876543210"

    Returns digits-only string (no leading +).
    """
    # Strip everything except digits
    digits = re.sub(r"\D", "", raw)

    # If 10 digits and doesn't start with country code → assume India (+91)
    if len(digits) == 10:
        digits = "91" + digits

    return digits


# ══════════════════════════════════════════════════════════════════
# CONTACT NUMBER EXTRACTOR — pulls phone from natural language
# ══════════════════════════════════════════════════════════════════

_PHONE_PATTERN = re.compile(
    # Indian mobile: +91 optional (with spaces/dashes), then 10 digits (can have spaces)
    r"(?:\+?91[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}"
    # International: +CC (1-3 digits), then 10-12 digits
    r"|(?:\+\d{1,3}[\s\-]?)?\d{10,12}",
    re.IGNORECASE,
)

def _extract_phone_from_message(message: str) -> Optional[str]:
    """Extract the first phone number found in a natural-language command."""
    m = _PHONE_PATTERN.search(message)
    if m:
        return _normalize_phone(m.group(0))
    return None


# ══════════════════════════════════════════════════════════════════
# MESSAGE TEXT EXTRACTOR — pulls message body from natural language
# ══════════════════════════════════════════════════════════════════

_MESSAGE_DELIMITERS = [
    # "... ko likhna: Hello bhai"   or  "... message: Hello bhai"
    r"(?:ko\s+)?(?:likhna|likho|bhejo|send\s+karo|message)[:\-\s]+(.+)",
    # "... ko message Hello bhai"
    r"(?:ko\s+message)\s+(.+)",
    # "send ... saying Hello bhai"
    r"saying\s+(.+)",
    # Quoted: "Hello bhai"  or  'Hello bhai'
    r'["\'](.+?)["\']',
]

_MESSAGE_DELIMITERS_RE = [re.compile(p, re.IGNORECASE | re.DOTALL) for p in _MESSAGE_DELIMITERS]

def _extract_message_text(user_command: str) -> str:
    """
    Extract the actual message body from the user's WhatsApp command.
    Falls back to a sensible default if none found.
    """
    for pattern in _MESSAGE_DELIMITERS_RE:
        m = pattern.search(user_command)
        if m:
            text = m.group(1).strip()
            # Strip leading Hinglish noise words captured before delimiter
            # e.g. "ko likhna: Tera kaam" → "Tera kaam"
            text = re.sub(
                r"^\s*(?:ko\s+)?(?:likhna|likho|bhejna|bhejdo|send\s+karo)?\s*:?\s*",
                "", text, flags=re.IGNORECASE
            ).strip()
            # Remove embedded phone numbers from the message body
            text = _PHONE_PATTERN.sub("", text).strip()
            if text:
                return text
    return "Hey! Nova here. \U0001f44b"   # Friendly fallback


# ══════════════════════════════════════════════════════════════════
# SUB-AGENT 4 — COMMUNICATION CONTROLLER
# ══════════════════════════════════════════════════════════════════

class CommunicationAgent:
    """
    Sub-Agent 4: WhatsApp Communication Controller.

    Core tool: send_whatsapp_message(contact_number, message_text)
      • Opens WhatsApp Web deep link in the default browser
      • Optional pyautogui auto-send (waits 10s, presses Enter)
      • Returns structured result with speak text for TTS

    Also exposes: handle(user_command) for router integration.
    """

    def __init__(self):
        self._pyautogui_available = self._check_pyautogui()

    def _check_pyautogui(self) -> bool:
        """Check if pyautogui is importable."""
        try:
            import pyautogui  # noqa: F401
            logger.info("[COMM] pyautogui available — WhatsApp auto-send enabled ✓")
            return True
        except ImportError:
            logger.info("[COMM] pyautogui not installed — WhatsApp tab will open ready to send")
            return False

    # ── CORE TOOL ─────────────────────────────────────────────────

    def send_whatsapp_message(
        self,
        contact_number: str,
        message_text: str,
    ) -> Dict[str, Any]:
        """
        Send a WhatsApp message via WhatsApp Web deep link.

        Args:
            contact_number: Phone number (digits, country code optional)
            message_text:   The message to send

        Returns:
            {
              "success":  bool,
              "method":   "whatsapp_web_link" | "error",
              "phone":    normalized number,
              "message":  message text sent,
              "speak":    Hinglish confirmation for TTS,
              "error":    str (on failure only),
            }
        """
        logger.info(f"[COMM] send_whatsapp_message → phone={contact_number[:6]}... msg={message_text[:40]}")

        try:
            # Normalize phone number
            phone = _normalize_phone(contact_number)
            if not phone or len(phone) < 10:
                return {
                    "success": False,
                    "method":  "error",
                    "phone":   phone,
                    "message": message_text,
                    "speak":   (
                        "Boss, phone number sahi nahi hai. "
                        "Please valid number dijiye, jaise +91 98765 43210."
                    ),
                    "error": f"Invalid phone number: '{contact_number}' → '{phone}'",
                }

            # URL-encode the message text
            encoded_msg = urllib.parse.quote(message_text)

            # Build WhatsApp Web deep link
            wa_url = f"https://web.whatsapp.com/send?phone={phone}&text={encoded_msg}"

            logger.info(f"[COMM] Opening WhatsApp Web: {wa_url[:80]}...")

            # Open explicitly in Google Chrome on Windows
            opened = False
            candidates = [
                os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
                shutil.which("chrome"),
                shutil.which("google-chrome"),
            ]

            for exe in candidates:
                if exe and os.path.exists(exe):
                    try:
                        subprocess.Popen([exe, wa_url])
                        opened = True
                        break
                    except Exception:
                        pass

            if not opened:
                try:
                    subprocess.Popen(f'start chrome "{wa_url}"', shell=True)
                    opened = True
                except Exception:
                    pass

            if not opened:
                if hasattr(os, "startfile"):
                    try:
                        os.startfile(wa_url)
                        opened = True
                    except Exception:
                        pass

            if not opened:
                try:
                    opened = bool(webbrowser.open(wa_url, new=2))
                except Exception:
                    opened = False

            if not opened:
                return {
                    "success": False,
                    "method":  "error",
                    "phone":   phone,
                    "message": message_text,
                    "speak":   "Boss, Google Chrome open nahi ho paya. Ek baar browser check karein.",
                    "error":   "Could not launch Chrome or browser",
                }

            # ── Non-blocking auto-send via background thread ──────────
            auto_sent = False
            if self._pyautogui_available:
                def _background_auto_send():
                    try:
                        import pyautogui
                        logger.info("[COMM] Background thread: waiting 10s for WhatsApp Web to load...")
                        time.sleep(10)
                        pyautogui.press("enter")
                        logger.info("[COMM] ✅ Background thread: Enter pressed — message auto-sent")
                    except Exception as pag_err:
                        logger.warning(f"[COMM] Background pyautogui auto-send failed: {pag_err}")

                threading.Thread(target=_background_auto_send, daemon=True).start()
                auto_sent = True

            # Build Hinglish confirmation
            speak = (
                f"Boss, maine WhatsApp par message ready kar diya hai aur send ho raha hai! "
                f"\"{message_text[:40]}{'...' if len(message_text) > 40 else ''}\" 📱"
            )

            logger.info(f"[COMM] WhatsApp task complete. auto_sent={auto_sent}")

            return {
                "success":   True,
                "method":    "whatsapp_web_link",
                "phone":     phone,
                "message":   message_text,
                "auto_sent": auto_sent,
                "speak":     speak,
            }

        except Exception as e:
            logger.error(f"[COMM] send_whatsapp_message failed: {e}", exc_info=True)
            return {
                "success": False,
                "method":  "error",
                "phone":   contact_number,
                "message": message_text,
                "speak":   f"Boss, WhatsApp message mein problem aayi: {str(e)[:80]}. Phir try karein?",
                "error":   str(e),
            }

    # ── ROUTER HANDLER — parse natural language command ───────────

    def handle(self, user_command: str) -> Dict[str, Any]:
        """
        Parse a natural-language WhatsApp command and execute.

        Examples:
          "WhatsApp send karo +919876543210 ko — tera kaam ho gaya"
          "WhatsApp pe bhejo 9876543210 message: Hello bhai"
          "Send WhatsApp message to +91-98765-43210 saying Ready for meeting"

        Extracts phone number and message text, then calls send_whatsapp_message().
        """
        logger.info(f"[COMM] handle: '{user_command[:80]}'")

        # Extract phone number
        phone = _extract_phone_from_message(user_command)
        if not phone:
            return {
                "success": False,
                "action":  "send_whatsapp",
                "speak":   (
                    "Boss, phone number nahi mila command mein. "
                    "Please number bhi batao, jaise: "
                    "'WhatsApp send karo 9876543210 ko — hello bhai'."
                ),
                "error": "No phone number found in command",
            }

        # Extract message text
        message_text = _extract_message_text(user_command)

        # Execute
        result = self.send_whatsapp_message(phone, message_text)
        result["action"] = "send_whatsapp"
        return result


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_comm_agent: Optional[CommunicationAgent] = None

def get_communication_agent() -> CommunicationAgent:
    """Get (or create) the singleton CommunicationAgent instance."""
    global _comm_agent
    if _comm_agent is None:
        _comm_agent = CommunicationAgent()
    return _comm_agent
