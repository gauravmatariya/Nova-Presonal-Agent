"""
NOVA WhatsApp Agent — Module 3
══════════════════════════════════════════════════════════════════
Sends WhatsApp messages through your existing WhatsApp Web session
in Chrome — no QR scans, no manual clicks.

How it works:
  • Attaches to your active Chrome (same CDP connection as browser_agent)
  • Finds the WhatsApp Web tab (already logged in)
  • Searches for the contact by name
  • Types and sends the message

Prerequisites:
  • Chrome running with --remote-debugging-port=9222 (browser_agent handles this)
  • WhatsApp Web logged in at least once in Chrome's NovaProfile
  • After first login, session persists forever (no re-scan needed)

Usage:
    agent = get_whatsapp_agent()
    result = agent.send_message("Rahul", "Hey bhai, kya chal raha hai?")
    # → {"success": True, "contact": "Rahul", "message": "...", "timestamp": "..."}
"""

import re
import time
import logging
import urllib.parse
from typing import Optional, Dict, Any

from modules.realtime_sync import nova_broadcast

logger = logging.getLogger("nova.whatsapp_agent")

WHATSAPP_WEB_URL = "https://web.whatsapp.com"

# WhatsApp Web selectors (verified as of 2024–2026)
# These may need updating if WhatsApp changes their UI
WA_SELECTORS = {
    "search_box": 'div[contenteditable="true"][data-tab="3"]',
    "search_box_alt": 'div[title="Search input textbox"]',
    "contact_result": 'div[role="listitem"] span[title="{name}"]',
    "contact_list_item": 'div[aria-label="Search results."] div[role="listitem"]',
    "message_box": 'div[contenteditable="true"][data-tab="10"]',
    "message_box_alt": 'div[role="textbox"][title="Type a message"]',
    "send_button": 'button[data-testid="compose-btn-send"]',
    "send_button_alt": 'span[data-testid="send"]',
    "chat_area": 'div[data-testid="conversation-panel-body"]',
    "typing_indicator": 'span[data-testid="status"]',
}


class WhatsAppAgent:
    """
    Automates WhatsApp Web through your active Chrome window.
    Uses Playwright CDP — same connection as browser_agent.
    """

    def __init__(self):
        self._page = None    # WhatsApp Web Playwright Page object
        self._ready = False

    def _get_whatsapp_page(self) -> Optional[Any]:
        """
        Find or open the WhatsApp Web tab in active Chrome.
        Returns a Playwright Page object.
        """
        try:
            from modules.browser_agent import get_browser_agent
            browser = get_browser_agent()

            # Try to find existing WhatsApp tab
            wa_page = browser.find_tab_by_url("web.whatsapp.com")
            if wa_page:
                logger.info("[WA] Found existing WhatsApp Web tab ✓")
                wa_page.bring_to_front()
                return wa_page

            # Open a new WhatsApp Web tab
            nova_broadcast("BROWSER_ACTION", {
                "message": "Opening WhatsApp Web...",
                "url": WHATSAPP_WEB_URL,
            })

            ctx = browser._get_active_context()
            if not ctx:
                return None

            wa_page = ctx.new_page()
            wa_page.goto(WHATSAPP_WEB_URL, timeout=30000, wait_until="domcontentloaded")
            wa_page.bring_to_front()

            # Wait for WhatsApp to load (chat list appears when logged in)
            try:
                wa_page.wait_for_selector(
                    'div[data-testid="chat-list"]',
                    timeout=20000
                )
                logger.info("[WA] WhatsApp Web loaded ✓")
            except Exception:
                # Check if QR code is showing
                try:
                    qr = wa_page.query_selector('canvas[aria-label="Scan me!"]')
                    if qr:
                        nova_broadcast("STEP_ERROR", {
                            "message": "⚠️ WhatsApp QR scan required. Please scan once in Chrome, then try again.",
                        })
                        return None
                except Exception:
                    pass
                logger.warning("[WA] WhatsApp load timeout — proceeding anyway")

            return wa_page

        except Exception as e:
            logger.error(f"[WA] Could not access WhatsApp Web: {e}")
            return None

    def send_message(self, contact_name: str, message: str) -> Dict[str, Any]:
        """
        Send a WhatsApp message to a contact by name.

        Args:
            contact_name: Name of the contact (exact or partial match)
            message: Message text to send

        Returns:
            {"success": bool, "contact": str, "message": str, "timestamp": str}
        """
        nova_broadcast("BROWSER_ACTION", {
            "message": f"📱 Sending WhatsApp to {contact_name}...",
        })

        # Try Playwright method first
        result = self._send_via_playwright(contact_name, message)
        if result["success"]:
            return result

        # Fallback: pywhatkit (opens browser tab automatically)
        logger.warning("[WA] Playwright method failed — trying pywhatkit fallback")
        return self._send_via_pywhatkit(contact_name, message)

    def _send_via_playwright(self, contact_name: str, message: str) -> Dict[str, Any]:
        """Send via Playwright by directly manipulating WhatsApp Web."""
        page = self._get_whatsapp_page()
        if not page:
            return {"success": False, "error": "Could not open WhatsApp Web"}

        try:
            # ── Step 1: Click search box ──────────────────────────────
            nova_broadcast("BROWSER_ACTION", {
                "message": f"Searching for contact: {contact_name}...",
            })

            search_box = None
            for selector in [WA_SELECTORS["search_box"], WA_SELECTORS["search_box_alt"],
                              'div[contenteditable="true"]']:
                try:
                    search_box = page.wait_for_selector(selector, timeout=5000)
                    if search_box:
                        break
                except Exception:
                    continue

            if not search_box:
                return {"success": False, "error": "WhatsApp search box not found"}

            search_box.click()
            time.sleep(0.3)

            # Clear existing search and type contact name
            page.keyboard.press("Control+A")
            page.keyboard.press("Delete")
            page.keyboard.type(contact_name, delay=80)
            time.sleep(1.5)  # Wait for search results

            # ── Step 2: Find and click the contact ───────────────────
            # Try exact name match first
            contact_found = False

            # Try multiple selector strategies
            contact_selectors = [
                f'span[title="{contact_name}"]',
                f'span[title*="{contact_name}"]',
                'div[role="listitem"]',
            ]

            for selector in contact_selectors:
                try:
                    contacts = page.query_selector_all(selector)
                    if contacts:
                        # Click the first matching contact
                        contacts[0].click()
                        contact_found = True
                        logger.info(f"[WA] Contact found and clicked: {contact_name}")
                        break
                except Exception:
                    continue

            if not contact_found:
                # Try clicking first search result
                try:
                    first_result = page.query_selector(WA_SELECTORS["contact_list_item"])
                    if first_result:
                        first_result.click()
                        contact_found = True
                except Exception:
                    pass

            if not contact_found:
                return {
                    "success": False,
                    "error": f"Contact '{contact_name}' not found in WhatsApp",
                }

            time.sleep(1.0)  # Wait for chat to open

            # ── Step 3: Type and send message ────────────────────────
            nova_broadcast("BROWSER_ACTION", {
                "message": f"Typing message...",
            })

            # Find message input box
            msg_box = None
            for selector in [WA_SELECTORS["message_box"], WA_SELECTORS["message_box_alt"],
                              'div[contenteditable="true"][data-tab="10"]',
                              'footer div[contenteditable="true"]']:
                try:
                    msg_box = page.wait_for_selector(selector, timeout=5000)
                    if msg_box:
                        break
                except Exception:
                    continue

            if not msg_box:
                return {"success": False, "error": "WhatsApp message box not found"}

            msg_box.click()
            time.sleep(0.3)

            # Type message
            msg_box.type(message, delay=40)
            time.sleep(0.3)

            # ── Step 4: Send ──────────────────────────────────────────
            # Try send button first
            send_success = False
            for send_selector in [WA_SELECTORS["send_button"], WA_SELECTORS["send_button_alt"],
                                   'button[data-testid="compose-btn-send"]']:
                try:
                    send_btn = page.query_selector(send_selector)
                    if send_btn:
                        send_btn.click()
                        send_success = True
                        break
                except Exception:
                    continue

            # Fallback: press Enter
            if not send_success:
                page.keyboard.press("Enter")
                send_success = True

            time.sleep(0.5)

            nova_broadcast("BROWSER_ACTION", {
                "message": f"✅ Message sent to {contact_name}!",
            })

            logger.info(f"[WA] Message sent to {contact_name}: {message[:50]}")
            return {
                "success": True,
                "contact": contact_name,
                "message": message,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "method": "playwright_cdp",
            }

        except Exception as e:
            logger.error(f"[WA] Playwright send failed: {e}")
            return {"success": False, "error": str(e)}

    def _send_via_pywhatkit(self, contact_name: str, message: str) -> Dict[str, Any]:
        """
        Fallback method using pywhatkit.
        Note: pywhatkit requires phone number, not contact name.
        This method opens WhatsApp Web with a deep link for known numbers.
        """
        nova_broadcast("BROWSER_ACTION", {
            "message": f"Using WhatsApp link for {contact_name}...",
        })

        try:
            # Try to find phone number from Nova's memory
            phone_number = None
            try:
                from modules.secure_vault import get_secure_vault
                vault = get_secure_vault()
                result = vault.recall(f"phone number of {contact_name}")
                if result.get("found"):
                    phone_number = re.sub(r'\D', '', result["value"])
            except Exception:
                pass

            if phone_number:
                # Use WhatsApp direct link
                encoded_msg = urllib.parse.quote(message)
                wa_link = f"https://wa.me/{phone_number}?text={encoded_msg}"
                from modules.browser_agent import get_browser_agent
                browser = get_browser_agent()
                browser.open_tab(wa_link)
                return {
                    "success": True,
                    "contact": contact_name,
                    "message": message,
                    "method": "wa_link",
                    "note": "Click Send in the opened WhatsApp tab",
                }
            else:
                # Can't send without phone number — open WhatsApp Web for manual
                from modules.browser_agent import get_browser_agent
                browser = get_browser_agent()
                browser.open_tab(WHATSAPP_WEB_URL)
                return {
                    "success": False,
                    "error": f"Contact '{contact_name}' not found. Phone number unknown. "
                             f"Tell Nova: 'Remember {contact_name}'s number is +91XXXXXXXXXX'",
                }
        except ImportError:
            return {"success": False, "error": "pywhatkit not installed"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def send_file(self, contact_name: str, file_path: str,
                  caption: str = "") -> Dict[str, Any]:
        """Send a file attachment to a WhatsApp contact."""
        page = self._get_whatsapp_page()
        if not page:
            return {"success": False, "error": "WhatsApp Web not available"}

        nova_broadcast("BROWSER_ACTION", {
            "message": f"📎 Sending file to {contact_name}...",
        })
        
        try:
            # Navigate to contact first
            result = self.send_message(contact_name, "")
            if not result["success"]:
                return result

            # Click attachment button
            attach_btn = page.query_selector('span[data-testid="clip"]')
            if attach_btn:
                attach_btn.click()
                time.sleep(0.5)

                # Click "Document" option
                doc_btn = page.query_selector('input[accept="*"]')
                if doc_btn:
                    doc_btn.set_input_files(file_path)
                    time.sleep(1)

                    # Add caption if provided
                    if caption:
                        caption_box = page.query_selector('div[contenteditable="true"]')
                        if caption_box:
                            caption_box.type(caption)

                    # Send
                    page.keyboard.press("Enter")
                    return {
                        "success": True,
                        "contact": contact_name,
                        "file": file_path,
                        "caption": caption,
                    }

            return {"success": False, "error": "Attachment button not found"}

        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_unread_messages(self) -> list:
        """Get unread message counts from WhatsApp Web."""
        page = self._get_whatsapp_page()
        if not page:
            return []

        try:
            unread = page.query_selector_all('span[data-testid="icon-unread-count"]')
            return [{"count": el.inner_text()} for el in unread[:10]]
        except Exception:
            return []


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_whatsapp_agent: Optional[WhatsAppAgent] = None


def get_whatsapp_agent() -> WhatsAppAgent:
    """Get singleton WhatsAppAgent instance."""
    global _whatsapp_agent
    if _whatsapp_agent is None:
        _whatsapp_agent = WhatsAppAgent()
    return _whatsapp_agent
