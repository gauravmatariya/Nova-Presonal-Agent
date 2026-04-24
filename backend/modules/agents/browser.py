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

Tab detection fix:
  Scans ALL windows and ALL tabs for one matching the target domain.
  This fixes "no-browser" when ChatGPT is not the front-most tab.

macOS JXA (JavaScript for Automation):
  Runs in the matching tab of Chrome / Arc / Safari via osascript.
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
#   name          : display name
#   url_builder   : callable(encoded_prompt) → full URL with ?q= pre-fill
#   domain        : domain string used by tab scanner (e.g. "chatgpt.com")
#   page_load_wait: seconds to wait after opening URL before automation
#   browsers      : JXA app names to try, in priority order
#
AI_TOOL_CONFIGS: dict = {
    "chatgpt": {
        "name": "ChatGPT",
        "url_builder": lambda p: f"https://chatgpt.com/?q={p}",
        "domain": "chatgpt.com",
        "page_load_wait": 5.0,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "codex": {
        "name": "OpenAI Codex (ChatGPT)",
        "url_builder": lambda p: f"https://chatgpt.com/?q={p}",
        "domain": "chatgpt.com",
        "page_load_wait": 5.0,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "claude": {
        "name": "Claude",
        "url_builder": lambda p: f"https://claude.ai/new?q={p}",
        "domain": "claude.ai",
        "page_load_wait": 4.0,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "gemini": {
        "name": "Gemini",
        "url_builder": lambda p: f"https://gemini.google.com/app?q={p}",
        "domain": "gemini.google.com",
        "page_load_wait": 4.5,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "perplexity": {
        "name": "Perplexity",
        "url_builder": lambda p: f"https://www.perplexity.ai/search?q={p}",
        "domain": "perplexity.ai",
        "page_load_wait": 3.5,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "grok": {
        "name": "Grok",
        "url_builder": lambda p: f"https://grok.com/?q={p}",
        "domain": "grok.com",
        "page_load_wait": 4.0,
        "browsers": ["Google Chrome", "Arc", "Safari", "Brave Browser", "Firefox"],
    },
    "copilot": {
        "name": "Microsoft Copilot",
        "url_builder": lambda p: f"https://copilot.microsoft.com/?q={p}",
        "domain": "copilot.microsoft.com",
        "page_load_wait": 4.0,
        "browsers": ["Microsoft Edge", "Google Chrome", "Arc", "Safari"],
    },
}

# ── JXA: Submit prompt in active tab ────────────────────────────
_SUBMIT_JS = r"""
(function() {
  'use strict';

  function pressEnter(el) {
    ['keydown', 'keypress', 'keyup'].forEach(function(type) {
      el.dispatchEvent(new KeyboardEvent(type, {
        key: 'Enter', code: 'Enter', keyCode: 13, which: 13,
        bubbles: true, cancelable: true, composed: true
      }));
    });
  }

  var input = (
    document.querySelector('#prompt-textarea') ||
    document.querySelector('[data-testid="prompt-textarea"]') ||
    document.querySelector('div[contenteditable="true"][aria-label]') ||
    document.querySelector('div[contenteditable="true"]') ||
    document.querySelector('textarea[placeholder]') ||
    document.querySelector('textarea')
  );
  if (!input) return 'ERROR:no-input';

  input.focus();

  // Strategy A: Click Send button
  var btn = (
    document.querySelector('[data-testid="send-button"]:not([disabled])') ||
    document.querySelector('button[aria-label*="Send"]:not([disabled])') ||
    document.querySelector('button[aria-label*="send"]:not([disabled])') ||
    document.querySelector('button[data-testid*="send"]:not([disabled])') ||
    document.querySelector('form button[type="submit"]:not([disabled])')
  );
  if (btn) { btn.click(); return 'OK:btn-clicked'; }

  // Strategy B: form.requestSubmit()
  var form = input.closest('form');
  if (form && typeof form.requestSubmit === 'function') {
    try { form.requestSubmit(); return 'OK:form-submitted'; } catch(e) {}
  }

  // Strategy C: Enter keydown
  pressEnter(input);
  return 'OK:enter-dispatched';
})()
"""

# ── JXA: Confirm message was sent ───────────────────────────────
_CONFIRM_JS = r"""
(function() {
  'use strict';

  var userMsg = (
    document.querySelector('[data-message-author-role="user"]') ||
    document.querySelector('.message.user') ||
    document.querySelector('[class*="user-message"]') ||
    document.querySelector('[data-testid*="user-message"]')
  );
  if (userMsg) return 'CONFIRMED:user-bubble';

  var loading = (
    document.querySelector('[data-testid="stop-button"]') ||
    document.querySelector('button[aria-label*="Stop"]') ||
    document.querySelector('[class*="streaming"]') ||
    document.querySelector('[class*="loading"][class*="response"]')
  );
  if (loading) return 'CONFIRMED:streaming';

  var sentBtn = document.querySelector('[data-testid="send-button"][disabled]');
  if (sentBtn) return 'CONFIRMED:send-btn-disabled';

  return 'PENDING';
})()
"""


def _build_jxa_runner(js_payload: str, browsers: list, target_domain: str = "") -> str:
    """
    Wrap a JS payload in a JXA runner that tries each browser in order.

    Key improvement: scans ALL windows + ALL tabs for one whose URL
    contains target_domain — fixes "no-browser" when ChatGPT is not
    the front-most tab in the browser.
    """
    js_repr = repr(js_payload)
    # Use target_domain in the URL check; fall back to any http tab if no domain
    domain_expr = f"u.indexOf('{target_domain}') !== -1" if target_domain else "u.indexOf('http') === 0"

    cases = []
    for browser_name in browsers:
        safe = browser_name.replace(' ', '_').replace('-', '_')

        if browser_name == "Safari":
            cases.append(f"""
  try {{
    var {safe} = Application("Safari");
    if ({safe}.running() && {safe}.windows.length > 0) {{
      var {safe}_tab = {safe}.windows[0].currentTab;
      if ({safe}_tab && {safe}_tab.url()) {{
        return "Safari:" + {safe}_tab.doJavaScript({js_repr});
      }}
    }}
  }} catch(_e) {{}}""")
        else:
            cases.append(f"""
  try {{
    var {safe} = Application("{browser_name}");
    if ({safe}.running() && {safe}.windows.length > 0) {{
      var {safe}_wins = {safe}.windows();
      for (var _wi = 0; _wi < {safe}_wins.length; _wi++) {{
        try {{
          var {safe}_tabs = {safe}_wins[_wi].tabs();
          for (var _ti = 0; _ti < {safe}_tabs.length; _ti++) {{
            try {{
              var u = {safe}_tabs[_ti].url();
              if (u && {domain_expr}) {{
                {safe}_wins[_wi].index = 1;
                {safe}_wins[_wi].activeTab = {safe}_tabs[_ti];
                delay(0.4);
                return "{browser_name}:tab-found:" + {safe}_tabs[_ti].execute({{javascript: {js_repr}}});
              }}
            }} catch(_te) {{}}
          }}
        }} catch(_we) {{}}
      }}
      var {safe}_at = {safe}.windows[0].activeTab;
      if ({safe}_at && {safe}_at.url()) {{
        return "{browser_name}:active-tab:" + {safe}_at.execute({{javascript: {js_repr}}});
      }}
    }}
  }} catch(_e) {{}}""")

    return "function run() {{\n" + "\n".join(cases) + "\n  return 'NO-BROWSER';\n}}"


async def _run_jxa(jxa_script: str, timeout: int = 12) -> str:
    """Write a JXA script to a temp file, run it via osascript, return stdout."""
    tmp_path = None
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
        return (result.stdout.strip() or result.stderr.strip() or "empty").lower()

    except asyncio.TimeoutError:
        return "jxa-timeout"
    except Exception as e:
        logger.warning(f"JXA run error: {e}")
        return f"jxa-error:{e}"
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


class AIBrowserAgent:
    """
    Modular AI tool browser agent.

    Opens any supported AI tool, injects the prompt via ?q= URL,
    then uses macOS JXA to auto-submit with layered fallback.

    Usage:
        agent = AIBrowserAgent()
        result = await agent.send_prompt("chatgpt", "Write prime number code in Python")
    """

    def __init__(self, config: dict = None):
        self.config = config or {}
        logger.info("AIBrowserAgent initialized")

    def supported_tools(self) -> list:
        return list(AI_TOOL_CONFIGS.keys())

    async def send_prompt(self, tool_key: str, prompt: str) -> dict:
        """
        Open an AI tool and auto-submit the prompt.
        Returns short user-facing message + debug fields.
        """
        tool_key = tool_key.lower().strip()
        cfg = AI_TOOL_CONFIGS.get(tool_key)

        if not cfg:
            return {
                "success": False, "sent": False, "tool": tool_key,
                "message": f"Unknown tool: {tool_key}",
            }

        target_domain = cfg.get("domain", "")

        # ── Step 1: Open URL ──────────────────────────────────────
        encoded = urllib.parse.quote_plus(prompt)
        url = cfg["url_builder"](encoded)
        logger.info(f"AIBrowserAgent [{cfg['name']}]: opening URL…")

        open_result = subprocess.run(
            ["open", url], capture_output=True, text=True, timeout=5
        )
        if open_result.returncode != 0:
            return {
                "success": False, "sent": False, "tool": tool_key, "url": url,
                "message": f"Browser open failed: {open_result.stderr.strip()}",
            }

        # ── Step 2: Wait for page load ────────────────────────────
        load_wait = cfg.get("page_load_wait", 5.0)
        logger.info(f"Waiting {load_wait}s for page load…")
        await asyncio.sleep(load_wait)
        await asyncio.sleep(0.3)  # human-like jitter

        # ── Step 3: Primary submit ────────────────────────────────
        browsers = cfg.get("browsers", ["Google Chrome", "Arc", "Safari"])
        submit_jxa = _build_jxa_runner(_SUBMIT_JS, browsers, target_domain)
        submit_result = await _run_jxa(submit_jxa, timeout=14)
        logger.info(f"Submit JXA: {submit_result}")

        # ── Step 4: Confirm sent ──────────────────────────────────
        await asyncio.sleep(2.0)
        confirm_jxa = _build_jxa_runner(_CONFIRM_JS, browsers, target_domain)
        confirm_result = await _run_jxa(confirm_jxa, timeout=10)
        logger.info(f"Confirm JXA: {confirm_result}")

        sent_primary = any(k in submit_result for k in (
            "btn-clicked", "form-submitted", "enter-dispatched",
            "tab-found", "active-tab"
        ))
        confirmed = "confirmed" in confirm_result

        # ── Step 5: Retry if unconfirmed ─────────────────────────
        if not confirmed and sent_primary:
            logger.info("Not confirmed — retrying…")
            await asyncio.sleep(1.5)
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
            retry_jxa = _build_jxa_runner(refocus_js, browsers, target_domain)
            retry_result = await _run_jxa(retry_jxa, timeout=10)
            logger.info(f"Retry JXA: {retry_result}")
            await asyncio.sleep(2.0)
            confirm2 = await _run_jxa(confirm_jxa, timeout=10)
            logger.info(f"Confirm2 JXA: {confirm2}")
            confirmed = "confirmed" in confirm2
            submit_result = f"{submit_result}→retry:{retry_result}"

        # ── Step 6: Result ────────────────────────────────────────
        sent = confirmed or sent_primary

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
                f"✅ {cfg['name']} — message sent."
                if confirmed else
                f"✅ {cfg['name']} opened. Prompt submitted."
                if sent_primary else
                f"✅ {cfg['name']} opened with prompt pre-filled."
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
_agent = None

def get_ai_browser_agent() -> AIBrowserAgent:
    global _agent
    if _agent is None:
        _agent = AIBrowserAgent()
    return _agent
