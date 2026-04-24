"""
JARVIS AI Browser Agent
═══════════════════════════════════════════════════════════════════
Modular agent that opens AI tools and auto-submits prompts.

Supported tools (data-driven — add new ones in AI_TOOL_CONFIGS):
  - chatgpt    → chatgpt.com
  - claude     → claude.ai
  - gemini     → gemini.google.com
  - codex      → chat.openai.com (alias of chatgpt)
  - perplexity → perplexity.ai
  - grok       → grok.com
  - copilot    → copilot.microsoft.com

Submit strategy (layered fallback, executed in order):
  1. Click visible Send button  (data-testid="send-button" or aria-label)
  2. requestSubmit() on closest <form>
  3. Enter keydown event on the focused textarea
  4. Re-focus input + Enter again (after 2s confirm check)

Confirmation:
  Polls for a user message bubble or streaming response indicator
  to verify the message was actually sent.

macOS JXA (JavaScript for Automation):
  Runs in the active tab of Chrome / Arc / Safari via osascript.
"""

import os
import asyncio
import logging
import tempfile
import subprocess
import urllib.parse

logger = logging.getLogger("jarvis.agents.browser")


# ── Tool Configurations ──────────────────────────────────────────
# Add new AI tools here — no other code changes needed.
#
# Fields:
#   url_builder   : callable(encoded_prompt) → full URL with ?q= pre-fill
#   page_load_wait: seconds to wait after opening URL before automation
#   browsers      : JXA app names to try, in priority order
#
AI_TOOL_CONFIGS: dict = {
    "chatgpt": {
        "name": "ChatGPT",
        "url_builder": lambda p: f"https://chatgpt.com/?q={p}",
        "page_load_wait": 5.0,       # ChatGPT React hydration is slow
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "codex": {
        "name": "OpenAI Codex (ChatGPT)",
        "url_builder": lambda p: f"https://chatgpt.com/?q={p}",
        "page_load_wait": 5.0,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "claude": {
        "name": "Claude",
        "url_builder": lambda p: f"https://claude.ai/new?q={p}",
        "page_load_wait": 4.0,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "gemini": {
        "name": "Gemini",
        "url_builder": lambda p: f"https://gemini.google.com/app?q={p}",
        "page_load_wait": 4.5,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "perplexity": {
        "name": "Perplexity",
        "url_builder": lambda p: f"https://www.perplexity.ai/search?q={p}",
        "page_load_wait": 3.5,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "grok": {
        "name": "Grok",
        "url_builder": lambda p: f"https://grok.com/?q={p}",
        "page_load_wait": 4.0,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "copilot": {
        "name": "Microsoft Copilot",
        "url_builder": lambda p: f"https://copilot.microsoft.com/?q={p}",
        "page_load_wait": 4.0,
        "browsers": ["Microsoft Edge", "Google Chrome", "Arc", "Safari"],
    },
}

# ── JXA: Submit prompt in active tab ────────────────────────────
# This script is injected into the browser tab after the page loads.
# Strategy: Send button → form.requestSubmit() → Enter keydown → fallback Enter
_SUBMIT_JS = r"""
(function() {
  'use strict';

  // ── Helper: simulate a realistic Enter keydown ────────────────
  function pressEnter(el) {
    ['keydown', 'keypress', 'keyup'].forEach(function(type) {
      el.dispatchEvent(new KeyboardEvent(type, {
        key: 'Enter', code: 'Enter', keyCode: 13, which: 13,
        bubbles: true, cancelable: true, composed: true
      }));
    });
  }

  // ── 1. Find input element ─────────────────────────────────────
  var input = (
    document.querySelector('#prompt-textarea') ||
    document.querySelector('[data-testid="prompt-textarea"]') ||
    document.querySelector('div[contenteditable="true"][aria-label]') ||
    document.querySelector('div[contenteditable="true"]') ||
    document.querySelector('textarea[placeholder]') ||
    document.querySelector('textarea')
  );

  if (!input) return 'ERROR:no-input';

  // ── 2. Focus the input ────────────────────────────────────────
  input.focus();

  // ── 3. Strategy A: Click Send button (primary) ────────────────
  var btn = (
    document.querySelector('[data-testid="send-button"]:not([disabled])') ||
    document.querySelector('button[aria-label*="Send"]:not([disabled])') ||
    document.querySelector('button[aria-label*="send"]:not([disabled])') ||
    document.querySelector('button[data-testid*="send"]:not([disabled])') ||
    document.querySelector('form button[type="submit"]:not([disabled])')
  );

  if (btn) {
    btn.click();
    return 'OK:btn-clicked';
  }

  // ── 4. Strategy B: form.requestSubmit() ──────────────────────
  var form = input.closest('form');
  if (form && typeof form.requestSubmit === 'function') {
    try {
      form.requestSubmit();
      return 'OK:form-submitted';
    } catch(e) {}
  }

  // ── 5. Strategy C: Enter keydown on input ────────────────────
  pressEnter(input);
  return 'OK:enter-dispatched';
})()
"""

# ── JXA: Confirm message was sent ───────────────────────────────
# Checks for signs that the message was successfully delivered:
#   - A user message bubble appeared in the conversation
#   - A streaming/loading response indicator started
_CONFIRM_JS = r"""
(function() {
  'use strict';

  // ChatGPT: user message appears in [data-message-author-role="user"]
  var userMsg = (
    document.querySelector('[data-message-author-role="user"]') ||
    document.querySelector('.message.user') ||
    document.querySelector('[class*="user-message"]') ||
    document.querySelector('[data-testid*="user-message"]')
  );
  if (userMsg) return 'CONFIRMED:user-bubble';

  // Any streaming indicator / loading state
  var loading = (
    document.querySelector('[data-testid="stop-button"]') ||
    document.querySelector('button[aria-label*="Stop"]') ||
    document.querySelector('[class*="streaming"]') ||
    document.querySelector('[class*="loading"][class*="response"]')
  );
  if (loading) return 'CONFIRMED:streaming';

  // Send button disabled means the form was submitted and response is generating
  var sentBtn = document.querySelector('[data-testid="send-button"][disabled]');
  if (sentBtn) return 'CONFIRMED:send-btn-disabled';

  return 'PENDING';
})()
"""


def _build_jxa_runner(js_payload: str, browsers: list[str]) -> str:
    """
    Wrap a JS payload in a JXA runner that tries each browser in order.
    Uses the active/front tab of each browser.
    """
    js_repr = repr(js_payload)

    cases = []
    for browser_name in browsers:
        if browser_name == "Safari":
            # Safari uses currentTab.doJavaScript (different API)
            cases.append(f"""
  try {{
    var safari = Application("{browser_name}");
    if (safari.running()) {{
      var stab = safari.windows[0].currentTab;
      if (stab && stab.url() && stab.url().indexOf('http') === 0) {{
        return "{browser_name}:" + stab.doJavaScript({js_repr});
      }}
    }}
  }} catch(e) {{ /* {browser_name} not available */ }}""")
        else:
            cases.append(f"""
  try {{
    var app_{browser_name.replace(' ', '_')} = Application("{browser_name}");
    if (app_{browser_name.replace(' ', '_')}.running()) {{
      var tab_{browser_name.replace(' ', '_')} = app_{browser_name.replace(' ', '_')}.windows[0].activeTab;
      if (tab_{browser_name.replace(' ', '_')} && tab_{browser_name.replace(' ', '_')}.url() && tab_{browser_name.replace(' ', '_')}.url().indexOf('http') === 0) {{
        return "{browser_name}:" + tab_{browser_name.replace(' ', '_')}.execute({{javascript: {js_repr}}});
      }}
    }}
  }} catch(e) {{ /* {browser_name} not available */ }}""")

    return "function run() {{\n" + "\n".join(cases) + "\n  return 'NO-BROWSER';\n}}"


async def _run_jxa(jxa_script: str, timeout: int = 12) -> str:
    """Write a JXA script to a temp file, run it via osascript, return stdout."""
    try:
        with tempfile.NamedTemporaryFile(
            mode='w', suffix='.js', delete=False, prefix='jarvis_jxa_'
        ) as f:
            f.write(jxa_script)
            tmp_path = f.name

        result = await asyncio.wait_for(
            asyncio.get_event_loop().run_in_executor(
                None,
                lambda: subprocess.run(
                    ["osascript", "-l", "JavaScript", tmp_path],
                    capture_output=True, text=True, timeout=timeout
                )
            ),
            timeout=timeout + 2
        )
        os.unlink(tmp_path)
        return (result.stdout.strip() or result.stderr.strip() or "empty").lower()

    except asyncio.TimeoutError:
        return "jxa-timeout"
    except Exception as e:
        logger.warning(f"JXA run error: {e}")
        return f"jxa-error:{e}"
    finally:
        try:
            if 'tmp_path' in locals():
                os.unlink(tmp_path)
        except Exception:
            pass


class AIBrowserAgent:
    """
    Modular AI tool browser agent.

    Opens any supported AI tool, injects the prompt via ?q= URL parameter,
    then uses macOS JXA to auto-submit with a layered fallback strategy.

    Usage:
        agent = AIBrowserAgent()
        result = await agent.send_prompt("chatgpt", "Write prime number code in Python")
    """

    def __init__(self, config: dict = None):
        self.config = config or {}
        logger.info("AIBrowserAgent initialized")

    def supported_tools(self) -> list[str]:
        return list(AI_TOOL_CONFIGS.keys())

    async def send_prompt(self, tool_key: str, prompt: str) -> dict:
        """
        Open an AI tool and auto-submit the prompt.

        Returns:
          {
            "success": bool,
            "sent": bool,          # True if submit was confirmed
            "tool": str,
            "url": str,
            "automation": str,     # Raw JXA result for debugging
            "confirm": str,        # Confirmation probe result
            "message": str,
          }
        """
        tool_key = tool_key.lower().strip()
        cfg = AI_TOOL_CONFIGS.get(tool_key)

        if not cfg:
            return {
                "success": False,
                "sent": False,
                "tool": tool_key,
                "message": f"Unknown AI tool '{tool_key}'. Supported: {', '.join(AI_TOOL_CONFIGS)}",
            }

        # ── Step 1: Build URL and open in default browser ─────────
        encoded = urllib.parse.quote_plus(prompt)
        url = cfg["url_builder"](encoded)

        logger.info(f"AIBrowserAgent [{cfg['name']}]: opening URL…")
        open_result = subprocess.run(
            ["open", url], capture_output=True, text=True, timeout=5
        )
        if open_result.returncode != 0:
            return {
                "success": False, "sent": False, "tool": tool_key, "url": url,
                "message": f"Could not open browser: {open_result.stderr.strip()}",
            }

        # ── Step 2: Human-like wait for page load + React hydration
        load_wait = cfg.get("page_load_wait", 5.0)
        logger.info(f"AIBrowserAgent: waiting {load_wait}s for page load…")
        await asyncio.sleep(load_wait)

        # Small extra jitter — mimics human reaction time
        await asyncio.sleep(0.3)

        # ── Step 3: Primary submit attempt ────────────────────────
        browsers = cfg.get("browsers", ["Google Chrome", "Arc", "Safari"])
        submit_jxa = _build_jxa_runner(_SUBMIT_JS, browsers)
        logger.info("AIBrowserAgent: running submit JXA…")
        submit_result = await _run_jxa(submit_jxa, timeout=14)
        logger.info(f"AIBrowserAgent submit result: {submit_result}")

        # ── Step 4: Wait 2s then check if message was sent ────────
        await asyncio.sleep(2.0)
        confirm_jxa = _build_jxa_runner(_CONFIRM_JS, browsers)
        confirm_result = await _run_jxa(confirm_jxa, timeout=10)
        logger.info(f"AIBrowserAgent confirm result: {confirm_result}")

        sent_primary = any(k in submit_result for k in ("btn-clicked", "form-submitted", "enter-dispatched"))
        confirmed = "confirmed" in confirm_result

        # ── Step 5: Fallback retry if not confirmed ───────────────
        if not confirmed and sent_primary:
            logger.info("AIBrowserAgent: not confirmed yet — retrying submit…")
            await asyncio.sleep(1.5)

            # Re-focus + Enter retry
            refocus_js = r"""
(function() {
  var input = (
    document.querySelector('#prompt-textarea') ||
    document.querySelector('div[contenteditable="true"]') ||
    document.querySelector('textarea')
  );
  if (!input) return 'RETRY:no-input';
  input.focus();
  ['keydown','keypress','keyup'].forEach(function(t) {
    input.dispatchEvent(new KeyboardEvent(t, {
      key:'Enter', code:'Enter', keyCode:13, which:13,
      bubbles:true, cancelable:true, composed:true
    }));
  });
  return 'RETRY:enter-sent';
})()
"""
            retry_jxa = _build_jxa_runner(refocus_js, browsers)
            retry_result = await _run_jxa(retry_jxa, timeout=10)
            logger.info(f"AIBrowserAgent retry result: {retry_result}")

            await asyncio.sleep(2.0)
            confirm_result2 = await _run_jxa(confirm_jxa, timeout=10)
            logger.info(f"AIBrowserAgent confirm2 result: {confirm_result2}")
            confirmed = "confirmed" in confirm_result2
            submit_result = f"{submit_result} → retry:{retry_result}"

        # ── Step 6: Return result ─────────────────────────────────
        sent = confirmed or sent_primary  # primary success counts if confirm probe fails on some browsers

        return {
            "success": True,
            "sent": sent,
            "confirmed": confirmed,
            "tool": tool_key,
            "tool_name": cfg["name"],
            "url": url,
            "automation": submit_result,
            "confirm": confirm_result,
            "message": (
                f"{cfg['name']} opened and message sent automatically."
                if confirmed else
                f"{cfg['name']} opened with prompt pre-filled. Submit attempted ({submit_result}). "
                "Press Enter if not sent."
            ),
        }

    def status(self) -> dict:
        return {
            "name": "AI Browser Agent",
            "status": "active",
            "supported_tools": self.supported_tools(),
            "submit_strategy": ["send-button", "form-requestSubmit", "enter-keydown", "retry-enter"],
            "browsers_tried": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
        }


# Singleton
_agent: AIBrowserAgent | None = None

def get_ai_browser_agent() -> AIBrowserAgent:
    global _agent
    if _agent is None:
        _agent = AIBrowserAgent()
    return _agent

