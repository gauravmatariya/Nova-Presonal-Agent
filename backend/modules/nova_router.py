"""
NOVA Master Router — Agentic System v2.0 (Step 1 + Step 2)
══════════════════════════════════════════════════════════════════
Nova's three-tier decision engine:

  Tier 1 — MASTER ROUTER  (this file, NovaRouter.route())
      Classifies incoming messages into:
        • "chat"            → LLM brain (general conversation)
        • "os_task"         → Sub-Agent 1 (OS Controller) — instant
        • "workspace_task"  → Planner → Sub-Agent 2 (Workspace Agent)

  Tier 2a — OS CONTROLLER  (Sub-Agent 1, NovaOSController)
      Browser / app open tasks:
        • open_website(url)     — webbrowser.open()
        • open_app(name)        — delegates to main.py launch_app()

  Tier 2b — PLANNER ENGINE  (nova_planner.NovaPlanner)
      Decomposes complex workspace requests into JSON step plans.
      Uses Groq/compound-mini LLM → bulletproof JSON extraction →
      rule-based fallback if LLM unavailable.

  Tier 3 — WORKSPACE AGENT  (Sub-Agent 2, nova_workspace_agent)
      Executes plans step-by-step:
        • create_directory(path)
        • write_file(path, content)
        • open_in_vscode(path)   → os.startfile fallback
        • open_file_explorer(path)
        • run_command(cmd, cwd)

Design:
  ✅ OS tasks handled in ~50ms — no LLM round-trip
  ✅ Workspace tasks: plan + execute in background, speak ONE confirmation
  ✅ Dynamic Windows pathing (never hardcoded paths)
  ✅ Does NOT touch voice_engine.py or ElevenLabs module
  ✅ All errors caught, logged, returned — chat loop never breaks
"""

import re
import logging
import webbrowser
from typing import Optional

logger = logging.getLogger("nova.router")

# ══════════════════════════════════════════════════════════════════
# SITE REGISTRY — keyword → URL
# ══════════════════════════════════════════════════════════════════

WEBSITE_MAP: dict = {
    # Video / Entertainment
    "youtube":       "https://www.youtube.com",
    "netflix":       "https://www.netflix.com",
    "primevideo":    "https://www.primevideo.com",
    "amazon prime":  "https://www.primevideo.com",
    "hotstar":       "https://www.hotstar.com",
    "disney":        "https://www.disneyplus.com",
    "twitch":        "https://www.twitch.tv",
    # Social Media
    "instagram":     "https://www.instagram.com",
    "twitter":       "https://twitter.com",
    "x":             "https://x.com",
    "facebook":      "https://www.facebook.com",
    "linkedin":      "https://www.linkedin.com",
    "reddit":        "https://www.reddit.com",
    "pinterest":     "https://www.pinterest.com",
    "snapchat":      "https://www.snapchat.com",
    "tiktok":        "https://www.tiktok.com",
    # Dev / Tech
    "github":        "https://github.com",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow":"https://stackoverflow.com",
    "google":        "https://www.google.com",
    "gmail":         "https://mail.google.com",
    "google drive":  "https://drive.google.com",
    "google docs":   "https://docs.google.com",
    "google sheets": "https://sheets.google.com",
    "notion":        "https://www.notion.so",
    "figma":         "https://www.figma.com",
    "replit":        "https://replit.com",
    "vercel":        "https://vercel.com",
    "netlify":       "https://app.netlify.com",
    "aws":           "https://aws.amazon.com",
    # AI Tools
    "chatgpt":       "https://chat.openai.com",
    "openai":        "https://chat.openai.com",
    "claude":        "https://claude.ai",
    "gemini":        "https://gemini.google.com",
    "perplexity":    "https://www.perplexity.ai",
    "huggingface":   "https://huggingface.co",
    # Shopping
    "amazon":        "https://www.amazon.in",
    "flipkart":      "https://www.flipkart.com",
    "myntra":        "https://www.myntra.com",
    "meesho":        "https://www.meesho.com",
    # Music
    "spotify":       "https://open.spotify.com",
    "gaana":         "https://gaana.com",
    "jiosaavn":      "https://www.jiosaavn.com",
    # Productivity / Communication / Finance
    "whatsapp web":  "https://web.whatsapp.com",
    "whatsapp":      "https://web.whatsapp.com",
    "telegram":      "https://web.telegram.org",
    "maps":          "https://maps.google.com",
    "google maps":   "https://maps.google.com",
    "paytm":         "https://paytm.com",
    "phonepe":       "https://phonepe.com",
}

# ══════════════════════════════════════════════════════════════════
# INTENT PATTERNS
# ══════════════════════════════════════════════════════════════════

# Website/app open patterns
_OPEN_PATTERNS = re.compile(
    r"\b(open|kholo|kholdo|launch|start|chalu|chalao|dekho|jao|show me|dikhao)\b",
    re.IGNORECASE,
)

_URL_PATTERN = re.compile(
    r"https?://[^\s]+|www\.[a-z0-9\-]+\.[a-z]{2,}",
    re.IGNORECASE,
)

# ── Workspace task patterns (Step 2) ──────────────────────────────
# These trigger the Planner + WorkspaceAgent pipeline
_WORKSPACE_PATTERNS = re.compile(
    r"\b("
    # English
    r"create\s+(a\s+)?(project|folder|directory|file)|"
    r"make\s+(a\s+)?(project|folder|directory|file)|"
    r"setup\s+(a\s+)?project|"
    r"initialize\s+(a\s+)?(project|repo)|"
    r"new\s+project|new\s+folder|"
    r"write\s+(a\s+)?file|create\s+(a\s+)?file|"
    # Hinglish
    r"folder\s+bana[o]?|project\s+bana[o]?|"
    r"bana[o]?\s+folder|bana[o]?\s+project|"
    r"folder\s+banado|project\s+banado|"
    r"(desktop\s+(pe|par|mein|pey|pe?\s+)?(folder|project))|"
    r"((folder|project)\s+(desktop\s+)?(pe|par|mein|pey))"
    r")\b",
    re.IGNORECASE,
)

# VS Code specific patterns
_VSCODE_PATTERNS = re.compile(
    r"\b(vscode|vs\s+code|visual\s+studio\s+code|code\s+(mein|me|editor)|"
    r"code\s+open|open\s+(in\s+)?code)\b",
    re.IGNORECASE,
)


# ══════════════════════════════════════════════════════════════════
# SUB-AGENT 1 — OS CONTROLLER
# ══════════════════════════════════════════════════════════════════

class NovaOSController:
    """Sub-Agent 1: handles browser/app open tasks using stdlib only."""

    def open_website(self, url: str) -> dict:
        if not url:
            return {"success": False, "url": url, "message": "No URL provided"}
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        try:
            result = webbrowser.open(url, new=2)
            if result:
                logger.info(f"[OS_CTRL] ✅ Opened: {url}")
                return {"success": True, "url": url, "message": ""}
            return {"success": False, "url": url,
                    "message": "webbrowser.open returned False — no default browser configured?"}
        except Exception as e:
            logger.error(f"[OS_CTRL] open_website failed: {e}", exc_info=True)
            return {"success": False, "url": url, "message": str(e)}

    def open_app(self, app_name: str) -> dict:
        try:
            from main import launch_app
            result = launch_app(app_name)
            logger.info(f"[OS_CTRL] open_app '{app_name}' → {result}")
            return result
        except Exception as e:
            logger.error(f"[OS_CTRL] open_app failed: {e}", exc_info=True)
            return {"success": False, "app": app_name, "message": str(e)}


_os_controller: Optional[NovaOSController] = None

def get_os_controller() -> NovaOSController:
    global _os_controller
    if _os_controller is None:
        _os_controller = NovaOSController()
    return _os_controller


# ══════════════════════════════════════════════════════════════════
# HINGLISH CONFIRMATION BUILDER
# ══════════════════════════════════════════════════════════════════

def _build_workspace_confirmation(plan: list, plan_result: dict, folder_name: str = "") -> str:
    """
    Build ONE sweet Hinglish confirmation spoken after workspace task completes.
    Varies based on what actions were taken.
    """
    if not plan_result.get("success"):
        failed = plan_result.get("first_failure", "kuch unknown problem")
        return (
            f"Boss, maine try kiya, lekin ek chhoti si problem aayi: {failed}. "
            f"Phir se try karein?"
        )

    # Identify what was done
    actions = [step.get("action", "") for step in plan]
    opened_with = ""
    for res in plan_result.get("results", []):
        if res.get("opened_with"):
            opened_with = res["opened_with"]
            break
        if res.get("tool") in ("open_in_vscode", "open_vscode"):
            opened_with = "vscode"
            break
        if res.get("tool") in ("open_file_explorer", "open_explorer"):
            opened_with = "explorer"
            break

    has_create = any(a in ("create_directory", "create_folder", "mkdir") for a in actions)
    has_file   = any(a in ("write_file", "create_file") for a in actions)
    has_vscode = "vscode" in opened_with
    has_expl   = "explorer" in opened_with

    name_part = f" '{folder_name}'" if folder_name else ""

    if has_create and has_vscode:
        return f"Ho gaya Boss! Maine Desktop par{name_part} project folder bana diya aur VS Code mein ready kar diya hai. Ab aap kaam shuru kar sakte hain! 🚀"
    elif has_create and has_expl:
        return f"Boss, maine{name_part} folder Desktop par bana diya aur File Explorer mein open kar diya hai. VS Code nahi mila — install karein aur PATH mein add karein. 📁"
    elif has_create and has_file:
        return f"Ho gaya Boss! Maine{name_part} project folder aur files bana diye hain. 📂"
    elif has_create:
        return f"Boss, maine{name_part} folder successfully bana diya hai Desktop par! 📁"
    else:
        return "Ho gaya Boss! Aapka kaam complete ho gaya hai. 😊"


# ══════════════════════════════════════════════════════════════════
# MASTER ROUTER — Nova's decision engine
# ══════════════════════════════════════════════════════════════════

class NovaRouter:
    """
    Nova Master Agent Router — v2.0 (Step 1 + Step 2).

    route() returns a RouteResult dict:
      {
        "intent":       "chat" | "os_task" | "workspace_task",
        "action":       str | None,
        "target":       str | None,
        "site_name":    str | None,
        "confirmation": str | None,   # immediate feedback BEFORE exec
        "result":       dict | None,  # execution result
        "speak":        str | None,   # final TTS text after exec
        "plan":         list | None,  # workspace step plan (Step 2)
        "plan_result":  dict | None,  # workspace plan execution result
      }
    """

    def __init__(self):
        self._ctrl = get_os_controller()

    # ── PUBLIC ENTRY POINT ─────────────────────────────────────────
    def route(self, message: str) -> dict:
        msg = message.strip()

        # ── Priority 1: Direct URL + open-intent ──────────────────
        url_match = _URL_PATTERN.search(msg)
        if url_match and _OPEN_PATTERNS.search(msg):
            return self._handle_open_website(url_match.group(0), msg)

        # ── Priority 2: Known site name + open-intent ─────────────
        site_key = self._detect_site(msg)
        if site_key and _OPEN_PATTERNS.search(msg):
            return self._handle_open_website(WEBSITE_MAP[site_key], msg, site_key=site_key)

        # ── Priority 3: Workspace task (Step 2) ───────────────────
        if _WORKSPACE_PATTERNS.search(msg):
            return self._handle_workspace_task(msg)

        # ── Fallback: general chat ─────────────────────────────────
        return {
            "intent": "chat", "action": None, "target": None,
            "site_name": None, "confirmation": None, "result": None,
            "speak": None, "plan": None, "plan_result": None,
        }

    # ── OS TASK HANDLER ────────────────────────────────────────────
    def _handle_open_website(self, url: str, original_msg: str,
                              site_key: Optional[str] = None) -> dict:
        site_name = site_key.title() if site_key else url
        confirmation = f"Boss, main {site_name} open kar rahi hoon! Ek second..."
        result = self._ctrl.open_website(url)
        speak = (
            f"Ho gaya Boss! {site_name} open kar diya. Enjoy karo! 😊"
            if result["success"]
            else f"Yaar, {site_name} open nahi ho paya. Error: {result['message']}"
        )
        logger.info(f"[ROUTER] os_task:open_website → {url} | success={result['success']}")
        return {
            "intent": "os_task", "action": "open_website",
            "target": url, "site_name": site_name,
            "confirmation": confirmation, "result": result,
            "speak": speak, "plan": None, "plan_result": None,
        }

    # ── WORKSPACE TASK HANDLER (Step 2) ───────────────────────────
    def _handle_workspace_task(self, message: str) -> dict:
        """
        Full Step 2 pipeline:
          1. NovaPlanner generates a JSON plan (LLM or rule-based)
          2. NovaWorkspaceAgent executes the plan step-by-step
          3. Build ONE Hinglish confirmation string
        """
        logger.info(f"[ROUTER] workspace_task detected: '{message[:80]}'")

        # Immediate confirmation so voice responds fast
        confirmation = "Boss, ek second... main aapka kaam kar rahi hoon!"

        try:
            # ── Step A: Get plan from Planner ─────────────────────
            from modules.nova_planner import get_planner, _extract_folder_name
            from modules.nova_workspace_agent import get_workspace_agent

            planner = get_planner()
            plan = planner.make_plan(message)
            logger.info(f"[ROUTER] Plan ready ({len(plan)} steps): {plan}")

            # ── Step B: Execute plan ───────────────────────────────
            agent = get_workspace_agent()
            plan_result = agent.execute_plan(plan)

            # ── Step C: Extract folder name from the plan (not raw message) ──
            # Use the first path in the plan to get a clean folder name
            folder_name = ""
            for step in plan:
                if step.get("path"):
                    import os as _os
                    folder_name = _os.path.basename(step["path"].replace("\\", "/").rstrip("/"))
                    break
            if not folder_name:
                folder_name = _extract_folder_name(message)

            # ── Step D: Build Hinglish confirmation ───────────────
            speak = _build_workspace_confirmation(plan, plan_result, folder_name)

            logger.info(
                f"[ROUTER] workspace_task complete: "
                f"{plan_result['steps_done']}/{plan_result['steps_total']} steps. "
                f"Success={plan_result['success']}"
            )

            return {
                "intent":       "workspace_task",
                "action":       "execute_plan",
                "target":       plan_result.get("results", [{}])[0].get("path", ""),
                "site_name":    None,
                "confirmation": confirmation,
                "result":       {"success": plan_result["success"]},
                "speak":        speak,
                "plan":         plan,
                "plan_result":  plan_result,
            }

        except Exception as e:
            logger.error(f"[ROUTER] workspace_task pipeline error: {e}", exc_info=True)
            return {
                "intent":       "workspace_task",
                "action":       "execute_plan",
                "target":       None,
                "site_name":    None,
                "confirmation": confirmation,
                "result":       {"success": False},
                "speak":        f"Boss, kuch issue hua: {str(e)[:100]}. Phir se try karein?",
                "plan":         None,
                "plan_result":  None,
            }

    # ── INTERNAL HELPERS ───────────────────────────────────────────
    def _detect_site(self, message: str) -> Optional[str]:
        msg_lower = message.lower()
        for key in sorted(WEBSITE_MAP.keys(), key=len, reverse=True):
            if key in msg_lower:
                return key
        return None


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_router: Optional[NovaRouter] = None

def get_nova_router() -> NovaRouter:
    """Get (or create) the singleton NovaRouter instance."""
    global _router
    if _router is None:
        _router = NovaRouter()
    return _router
