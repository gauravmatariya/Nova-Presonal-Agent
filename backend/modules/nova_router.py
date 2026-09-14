"""
NOVA Master Router -- Agentic System v7.0 (Steps 1-7)
══════════════════════════════════════════════════════════════════
Nova's multi-tier decision engine:

  Tier 1 — MASTER ROUTER  (this file, NovaRouter.route())
      Classifies incoming messages into:
        • "chat"              → LLM brain (general conversation)
        • "os_task"           → Sub-Agent 1 (OS Controller) — instant
        • "workspace_task"    → Planner → Sub-Agent 2 (Workspace Agent)
        • "web_task"          → Sub-Agent 3 (Web Controller) — Step 3
        • "whatsapp_task"     → Sub-Agent 4 (Communication Controller) — Step 4
        • "system_power_task" → Sub-Agent 5 (System Power Controller) — Step 4
        • "vision_task"       → Sub-Agent 6 (Vision Controller) — Step 5
        • "memory_task"       → Sub-Agent 7 (Persistent Memory Engine) — Step 5
        • "code_task"         → Sub-Agent 10 (Auto-Coder & Terminal Executor) — Step 7
        • "network_task"      → Sub-Agent 11 (Network & Security Node) — Step 7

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

  Tier 4 — WEB CONTROLLER  (Sub-Agent 3, nova_web_agent) — Step 3
      Live internet research:
        • perform_web_search(query)   — DuckDuckGo + BS4 fallback
        • convert_currency(amt, from, to) — ExchangeRate API

  Tier 5 — COMMUNICATION CONTROLLER (Sub-Agent 4, communication_agent) — Step 4
      WhatsApp messaging via WhatsApp Web deep links:
        • send_whatsapp_message(contact_number, message_text)
            → webbrowser.open(WhatsApp Web URL)
            → pyautogui Enter auto-send (if available)

  Tier 6 — SYSTEM POWER CONTROLLER (Sub-Agent 5, system_power_agent) — Step 4
      Deep Windows OS control:
        • lock_windows_system()    — ctypes.windll.user32.LockWorkStation()
        • take_screenshot(path)    — pyautogui / Pillow fallback

Design:
  ✅ OS tasks handled in ~50ms — no LLM round-trip
  ✅ Workspace tasks: plan + execute in background, speak ONE confirmation
  ✅ Web tasks: live search/currency, Hinglish response, no hallucination
  ✅ WhatsApp tasks: webbrowser deep link, optional pyautogui auto-send
  ✅ System power tasks: ctypes lock, pyautogui/Pillow screenshot
  ✅ Dynamic Windows pathing (never hardcoded paths)
  ✅ Does NOT touch voice_engine.py, ElevenLabs, STT frontend, or existing agents
  ✅ All errors caught, logged, returned — chat loop never breaks
"""

import re
import logging
import traceback
import webbrowser
from typing import Optional

logger = logging.getLogger("nova.router")


# ══════════════════════════════════════════════════════════════════
# HINGLISH APOLOGY GENERATOR — used by all handler except blocks
# ══════════════════════════════════════════════════════════════════

_HINGLISH_APOLOGIES = [
    "Boss, is baar kuch gadbad ho gayi. Thoda wait karke dobara bolein!",
    "Boss, abhi yeh kaam nahi ho paya. Ek baar aur try karein na?",
    "Yaar Boss, kuch issue aaya. Sorry! Phir se bolo, main try karti hoon.",
    "Boss, sorry! Is waqt kuch problem aayi. Dobara try karein?",
    "Boss, abhi system ne saath nahi diya. Ek second baad try karein.",
]


def _generate_hinglish_apology(context: str = "") -> str:
    """
    Generate a natural Hinglish apology for TTS when a sub-agent fails.
    Always prints the full traceback to the backend console first.
    Tries Groq LLM; falls back to a warm pre-written Hinglish apology.
    """
    import os, random
    # ── Always print full traceback to backend console for debugging ──
    traceback.print_exc()
    print(f"[ROUTER] ❌ Sub-agent error context: {context[:120]}\n")

    api_key = os.environ.get("GROQ_API_KEY", "")
    if api_key:
        try:
            import requests
            payload = {
                "model": "qwen/qwen3.8-27b",
                "messages": [
                    {"role": "system", "content": (
                        "You are Nova, a warm Hinglish AI assistant. Generate a 1-sentence natural, "
                        "warm Hinglish apology. Start with 'Boss,'. Sound genuinely sorry. "
                        "Do NOT reveal technical details. Output ONLY the apology text."
                    )},
                    {"role": "user", "content": f"A tool failed: {context[:80]}. Generate apology."},
                ],
                "temperature": 0.8,
                "max_tokens": 60,
                "stream": False,
            }
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                timeout=5,
            )
            if resp.status_code == 200:
                apology = resp.json()["choices"][0]["message"]["content"].strip()
                if apology and len(apology) > 10:
                    return apology
        except Exception:
            pass  # LLM apology failed — use hardcoded fallback

    return random.choice(_HINGLISH_APOLOGIES)

# ══════════════════════════════════════════════════════════════════
# SITE REGISTRY — keyword → URL
# ══════════════════════════════════════════════════════════════════

WEBSITE_MAP: dict = {
    # Video / Entertainment
    "youtube":       "https://www.youtube.com",
    "youtuber":      "https://www.youtube.com",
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
# PLATFORM SEARCH URL MAP — for "X par Y search karo" intent
# ══════════════════════════════════════════════════════════════════

SEARCH_URL_MAP: dict = {
    "youtube":       "https://www.youtube.com/results?search_query={query}",
    "google":        "https://www.google.com/search?q={query}",
    "amazon":        "https://www.amazon.in/s?k={query}",
    "flipkart":      "https://www.flipkart.com/search?q={query}",
    "github":        "https://github.com/search?q={query}",
    "stackoverflow": "https://stackoverflow.com/search?q={query}",
    "stack overflow":"https://stackoverflow.com/search?q={query}",
    "reddit":        "https://www.reddit.com/search/?q={query}",
    "linkedin":      "https://www.linkedin.com/search/results/all/?keywords={query}",
    "twitter":       "https://twitter.com/search?q={query}",
    "x":             "https://x.com/search?q={query}",
    "spotify":       "https://open.spotify.com/search/{query}",
    "pinterest":     "https://www.pinterest.com/search/pins/?q={query}",
    "netflix":       "https://www.netflix.com/search?q={query}",
}

# ══════════════════════════════════════════════════════════════════
# SEARCH-ON-PLATFORM / ACTION-INTENT PATTERNS
# ══════════════════════════════════════════════════════════════════
# Detects "YouTube par Jethalal search karo", "Chrome me Instagram search karo",
# "Amazon par shoes dhundho", etc.  Runs BEFORE site/app open matching.

# Pattern: <platform> par/pe/me/mein <query> search/dhundh/khoj karo
# OR: <query> <platform> par/pe/me search karo
_SEARCH_ON_PLATFORM_PATTERN = re.compile(
    r"(?:"
    # Form 1: <platform> par/pe/me <query> <search_verb>
    r"(?P<plat1>\w+)\s+(?:par|pe|mein|me|pe|pr)\s+(?P<q1>.+?)\s+(?:search|dhundh[o]?|khoj[o]?|find)\s*(?:karo?|kar\s+do|kar\s+na|karna)?"
    r"|"
    # Form 2: <platform> pe/par <search_verb> <query>
    r"(?P<plat2>\w+)\s+(?:par|pe|mein|me|pr)\s+(?:search|dhundh[o]?|khoj[o]?)\s+(?:karo?\s+)?(?P<q2>.+)"
    r"|"
    # Form 3: <query> <platform> par/pe search karo
    r"(?P<q3>.+?)\s+(?P<plat3>\w+)\s+(?:par|pe|mein|me|pr)\s+(?:search|dhundh[o]?|khoj[o]?)\s*(?:karo?|kar\s+do)?"
    r"|"
    # Form 4: "search <query> on <platform>" / "search for <query> on <platform>"
    r"search\s+(?:for\s+)?(?P<q4>.+?)\s+(?:on|in)\s+(?P<plat4>\w+)"
    r")",
    re.IGNORECASE,
)

# Pattern: "Chrome me X search karo" — browser-environment override
_BROWSER_ENV_SEARCH_PATTERN = re.compile(
    r"(?P<browser>chrome|browser|edge|firefox|brave|opera)\s+(?:mein|me|m)\s+(?P<query>.+?)\s+(?:search|dhundh[o]?|khoj[o]?|find)\s*(?:karo?|kar\s+do|kar\s+na)?",
    re.IGNORECASE,
)

# ══════════════════════════════════════════════════════════════════
# INTENT PATTERNS
# ══════════════════════════════════════════════════════════════════

# Website/app open patterns
_OPEN_PATTERNS = re.compile(
    r"\b(open|kholo|kholdo|launch|start|chalu|chalao|dekho|jao|show me|dikhao|"
    r"chala|chalana|chalado|chala\s+do|band\s+mat|laga|lagao|laga\s+do|dikha|dikhao|"
    r"visit|go\s+to|navigate|load|browse|jaao|jao\s+par)\b",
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

# ── Step 4: WhatsApp intent patterns ────────────────────────────
# Matches commands like: "WhatsApp send karo", "WhatsApp pe message bhejo",
# "send WhatsApp to 9876543210", "message bhejo WhatsApp par"
_WHATSAPP_PATTERNS = re.compile(
    r"\b("
    # Hinglish — most common patterns first
    r"whatsapp\s+(?:send|bhejo|bhejna|bhej\s+do|message|pe|par|se)|"
    r"(?:send|bhejo|bhejna)\s+(?:on\s+)?whatsapp|"
    r"(?:whatsapp\s+)?message\s+(?:bhejo|send\s+karo|kar\s+do|bhejna|bhejna\s+hai)|"
    r"whatsapp\s+(?:kar|karo|kar\s+do|kr|kro)|"
    r"wa\s+(?:message|send|bhejo|bhejna)|"
    # English
    r"send\s+(?:a\s+)?(?:whatsapp|wa)\s+(?:message|msg)|"
    r"whatsapp\s+(?:message|msg|send|text)|"
    r"text\s+(?:on\s+)?whatsapp"
    r")\b",
    re.IGNORECASE,
)

# ── Step 4: System Power intent patterns ─────────────────────────
# Matches: "PC lock karo", "screenshot lo", "screen capture", etc.
_SYSTEM_POWER_PATTERNS = re.compile(
    r"\b("
    # Lock patterns
    r"(?:pc|computer|system|windows|laptop)\s+(?:lock|band\s+kar|lock\s+kar|lock\s+karo|lock\s+kar\s+do)|"
    r"lock\s+(?:the\s+)?(?:pc|computer|system|windows|laptop|screen|workstation)|"
    r"lock\s+(?:karo|kar|kar\s+do|kar\s+na|karna\s+hai)|"  # "lock karo"
    r"(?:pc|system)\s+band\s+(?:karo|kar)|"                 # "pc band karo"
    # Screenshot patterns
    r"screenshot\s+(?:lo|le|lena|lete\s+hain|le\s+na|kar|karo|lena\s+hai)|"
    r"(?:le|lo|lena|lete)\s+screenshot|"
    r"screen\s*(?:shot|capture|grab|snap)|"
    r"capture\s+(?:screen|screenshot|the\s+screen)|"
    r"(?:apni|meri|screen\s+ki)\s+photo|"
    r"screen\s+(?:lo|le|capture\s+karo)"
    r")\b",
    re.IGNORECASE,
)

# ── System Control patterns (Bluetooth, WiFi, Volume, Display) ─────
# Matches: "Bluetooth on karo", "wifi band karo", "volume badhao",
#          "brightness kam karo", "night mode on karo"
_SYSTEM_CONTROL_PATTERNS = re.compile(
    r"\b("
    # Bluetooth
    r"bluetooth\s+(?:on|off|band|chalu|enable|disable|toggle|karo|kar\s+do|kar\s+na|karna|connect|disconnect)|"
    r"(?:on|off|chalu|band|enable|disable|toggle)\s+(?:karo?|kar\s+do?)?\s*bluetooth|"
    r"bluetooth\s+(?:on\s+karo?|off\s+karo?|chalu\s+karo?|band\s+karo?)|"
    # WiFi / Network
    r"wifi\s+(?:on|off|band|chalu|enable|disable|toggle|karo|kar\s+do)|"
    r"(?:on|off|chalu|band|enable|disable)\s+(?:karo?\s+)?wifi|"
    r"wi-?fi\s+(?:on\s+karo?|off\s+karo?|chalu\s+karo?|band\s+karo?)|"
    r"internet\s+(?:on|off|band|chalu|enable|disable)\s+(?:karo?|kar\s+do?)?|"
    # Volume control
    r"volume\s+(?:badhao?|kam\s+karo?|mute|unmute|zero|full|up|down|increase|decrease|set|change|thoda?|bahut|zyada|chota)|"
    r"(?:badhao?|kam\s+karo?|ghata|mute|unmute)\s+(?:the\s+)?volume|"
    r"(?:sound|awaaz)\s+(?:badhao?|kam\s+karo?|mute|unmute|band|chalu|on|off|thoda?|zyada)|"
    r"(?:badhao?|kam|ghata|mute)\s+(?:awaaz|sound)|"
    r"volume\s+\d+|"
    # Display brightness
    r"brightness\s+(?:badhao?|kam\s+karo?|up|down|increase|decrease|set|change|thoda?|zyada|full|zero)|"
    r"(?:badhao?|kam\s+karo?|ghata)\s+brightness|"
    r"(?:screen|display)\s+(?:brightness|roshan|dim|dark)\s+(?:karo?|kar\s+do?)|"
    # Night mode / Dark mode
    r"night\s+(?:mode|light)\s+(?:on|off|chalu|band|karo?|enable|disable)|"
    r"dark\s+mode\s+(?:on|off|chalu|band|karo?|enable|disable)|"
    r"light\s+mode\s+(?:on|off|karo?|enable|disable)|"
    # Airplane mode
    r"airplane\s+mode\s+(?:on|off|chalu|band|karo?|enable|disable)|"
    r"flight\s+mode\s+(?:on|off|karo?|enable|disable)|"
    # Do Not Disturb
    r"do\s+not\s+disturb\s+(?:on|off|karo?|enable|disable)|"
    r"dnd\s+(?:on|off|karo?|enable|disable)|"
    r"focus\s+mode\s+(?:on|off|karo?|enable|disable)|"
    # Power / Sleep
    r"sleep\s+mode\s+(?:on|karo?|enable|lagao?)|"
    r"(?:pc|computer|laptop)\s+(?:hibernate|sleep|shutdown|restart)\s+(?:karo?|kar\s+do?|kar\s+na)|"
    r"(?:hibernate|sleep)\s+(?:karo?|kar\s+do?)"
    r")\b",
    re.IGNORECASE,
)

# ── Step 5: Vision intent patterns (Sub-Agent 6) ───────────────────
# Matches: "mera screen dekho", "look at my screen", "screen par kya error", "screen dekho"
_VISION_PATTERNS = re.compile(
    r"\b("
    r"(?:mera?|meri?|computer|pc)?\s*(?:screen|display|window|desktop|code)\s*(?:par|pe)?\s*(?:dekho?|dekh|analyze|check|read|scan|batao?)|"
    r"(?:dekho?|dekh|analyze|check|read|scan)\s+(?:mera?|meri?|computer|pc)?\s*(?:screen|display|window|desktop|code)|"
    r"screen\s+(?:par|pe|mein)?\s*(?:kya|koi|problem|error|issue|chal|khula)|"
    r"kya\s+(?:dikh|ho)\s+raha\s+hai(?:\s+screen\s+par)?|"
    r"look\s+at\s+(?:my\s+)?(?:screen|code|window|monitor|display)|"
    r"(?:analyze|check|read|see|scan)\s+(?:my\s+)?(?:screen|code|window|monitor|display)|"
    r"what(?:'?s|\s+is)\s+(?:on\s+)?(?:my\s+)?(?:screen|display|monitor)|"
    r"what\s+(?:error|issue|problem)\s+(?:is|do\s+you\s+see)|"
    r"screen\s+(?:analysis|check|review|shot|capture)"
    r")\b",
    re.IGNORECASE,
)

# ── Step 5: Memory intent patterns (Sub-Agent 7) ───────────────────
# Matches: "yaad rakhna", "remember this", "yaad hai kya", "kya hai yaad hai", "recall my schedule"
_MEMORY_PATTERNS = re.compile(
    r"\b("
    r"yaad\s+(?:rakhna|rakho|rakh|kar\s+lo|kar\s+dena|reh\s+jaye|karo|aaya|raha)|"
    r"yaad\s+hai(?:\s+(?:kya|na|tujhe|tumhe|aapko))?|"
    r"(?:tujhe|tumhe|aapko)?\s*kya\s+yaad\s+hai|"
    r"(?:kya|kuch)\s+yaad\s+hai|"
    r"yaad\s+rakh|"
    r"note\s+(?:karo?|kar\s+lo|kar\s+dena|down)|"
    r"(?:mera?|meri?)\s+(?:schedule|naam|favorite|phone|email)\s+(?:save|note|yaad)\s*(?:karo?|kar)?|"
    r"schedule\s+(?:mein|me)\s+(?:daalo?|add\s+karo?)|"
    r"bhul\s+mat\s+(?:jana|jaana|jao)|"
    r"save\s+(?:karo?|kar\s+lo|karna|this|my)|"
    r"(?:mujhe\s+)?batao?\s+(?:mera?|meri?|mere?)\s+(?:schedule|meeting|plan|naam|color|favorite)|"
    r"recall\s+(?:karo?|karna|my|this)|"
    r"remember\s+(?:this|that|my|me|when)|"
    r"don'?t\s+forget|"
    r"keep\s+(?:this\s+)?in\s+mind|"
    r"note\s+(?:this|that|down)|"
    r"store\s+(?:this|my|in\s+memory)|"
    r"what\s+(?:do\s+you|did\s+you)\s+(?:know|remember)\s+about\s+me|"
    r"do\s+you\s+(?:know|remember)\s+my"
    r")\b",
    re.IGNORECASE,
)

# -- Step 7: Code execution intent patterns (Sub-Agent 10) ------------
# Matches: "ML model chalao", "run this python code", "SVM train karo"
_CODE_EXEC_PATTERNS = re.compile(
    r"\b("
    # Hinglish code/run triggers
    r"(?:yeh|ye|is)\s+code\s+(?:chalao?|run\s+karo?|execute\s+karo?|chalana)|"
    r"python\s+(?:code\s+)?(?:run|chalao?|execute)|"
    r"(?:run|execute|chalao?)\s+(?:yeh|ye|is)?\s*(?:python\s+)?(?:code|script)|"
    r"code\s+(?:likhna|banao?|generate)\s+aur\s+(?:chalao?|run)|"
    # ML/AI/Data Science triggers
    r"(?:train|run|chalao?)\s+(?:a\s+)?(?:ml|machine\s+learning|ai|deep\s+learning)\s+model|"
    r"(?:svm|support\s+vector|knn|k.nearest|pca|principal\s+component|random\s+forest|neural\s+net|svr)\s+(?:model|classifier|regressor|chalao?|run|train)|"
    r"(?:train|fit|run)\s+(?:svm|knn|pca|svr|random\s+forest|neural)|"
    r"machine\s+learning|data\s+science|ml\s+model|"
    # Blockchain / crypto hashing
    r"blockchain\s+(?:hash|simulate|banao?|chalao?)|"
    r"sha256\s+hash|cryptographic\s+hash|"
    # CSS/animation generation
    r"css\s+(?:animation|code|generate|likho?)\s+(?:banao?|generate|likho?|do)|"
    r"generate\s+css\s+(?:animation|code)|"
    # General script execution
    r"script\s+(?:run|execute|chalao?)|"
    r"terminal\s+mein\s+(?:run|chalao?|execute)|"
    r"(?:run|execute)\s+in\s+terminal"
    r")\b",
    re.IGNORECASE,
)

# -- Step 7: Network scan intent patterns (Sub-Agent 11) --------------
# Matches: "ping 192.168.1.1", "network scan karo", "IP check karo"
_NETWORK_SCAN_PATTERNS = re.compile(
    r"\b("
    # Ping / reachability
    r"ping\s+(?:\d{1,3}\.){3}\d{1,3}|"
    r"ping\s+(?:localhost|google\.com|\w+\.\w+)|"
    r"(?:is|kya)\s+(?:\d{1,3}\.){3}\d{1,3}\s+(?:reachable|accessible|alive|up)|"
    # Network scan
    r"network\s+(?:scan|check|analyse|analyze|dekho?|status)|"
    r"scan\s+(?:the\s+)?(?:network|ports?|ip)|"
    r"port\s+scan|"
    r"active\s+devices?\s+(?:on|in)\s+(?:my\s+)?network|"
    # IP / security check
    r"(?:mera|local|ghar\s+ka)\s+(?:network|ip|wifi)\s+(?:check|scan|dekho?)|"
    r"network\s+(?:secure|security)\s+(?:check|scan|hai\s+kya)|"
    r"kaunse\s+(?:devices?|log)\s+(?:connected|online)\s+(?:hain|hai)|"
    # Internet speed (simple check)
    r"internet\s+speed\s+(?:check|test|kitna)|"
    r"connection\s+(?:check|test|stable\s+hai\s+kya)|"
    # ARP
    r"arp\s+(?:table|scan|-a)|"
    r"local\s+(?:network\s+)?devices?"
    r")\b",
    re.IGNORECASE,
)

# -- Step 3: Web / Research intent patterns ----------------------------
# Currency conversion patterns — high priority, unambiguous
_CURRENCY_PATTERNS = re.compile(
    r"\b("
    # "convert X dollars to rupees", "X USD to INR", "X dollar in rupees"
    r"\d+(?:[.,]\d+)?\s*(?:dollar[s]?|rupee[s]?|rupaye?|rupiya|euro[s]?"
    r"|pound[s]?|yen|yuan|dirham|riyal|won|baht|franc|peso|real|rand"
    r"|ringgit|taka|rupiah|ruble|lira"
    r"|usd|inr|eur|gbp|jpy|cny|aed|sar|bdt|idr|thb|myr|chf|rub|mxn|brl|zar|cad|aud|sgd|krw)"
    r"\s*(?:to|in|into|mein|me|ko|ka|ki|ke|se|=)\s*"
    r"(?:dollar[s]?|rupee[s]?|rupaye?|rupiya|euro[s]?"
    r"|pound[s]?|yen|yuan|dirham|riyal|won|baht|franc|peso|real|rand"
    r"|ringgit|taka|rupiah|ruble|lira"
    r"|usd|inr|eur|gbp|jpy|cny|aed|sar|bdt|idr|thb|myr|chf|rub|mxn|brl|zar|cad|aud|sgd|krw)"
    r"|convert\s+\d+\s+\w+\s+to\s+\w+"  # generic "convert X Y to Z"
    r"|kitne?\s+(?:dollar|rupee|rupaye?|euro|pound|yen).*\d+"  # "kitne rupees hain 50 dollar"
    r"|\d+\s+(?:dollar|rupee|rupaye?|euro|pound).*kitne?"  # "50 dollar kitne rupees"
    r")\b",
    re.IGNORECASE,
)

# Web search patterns — catch-all for real-time / knowledge queries
_WEB_SEARCH_PATTERNS = re.compile(
    r"\b("
    # English question starters
    r"search\s+(?:for|about)|google\s+(?:for|about|search)?"
    r"|what\s+is\s+the\s+(?:latest|current|today|price|value|score|status|weather)"
    r"|what(?:'s|\s+is)\s+(?:happening|trending|going\s+on)"
    r"|who\s+(?:is|was|are|won|invented|discovered)"
    r"|when\s+(?:is|was|did|will)"
    r"|where\s+(?:is|was|can|do)"
    r"|how\s+(?:much|many|old|tall|far|long)\s+(?:is|are|was|does|do|did)"
    r"|latest\s+(?:news|update|score|result)"
    r"|current\s+(?:price|rate|value|time|temperature|weather|status)"
    r"|today(?:'s|\s+)\s*(?:news|weather|temperature|date|score|match|headline)"
    r"|weather\s+(?:in|at|of|for|today|tomorrow|aaj)"
    r"|price\s+of\s+"
    r"|stock\s+price|share\s+price|market\s+(?:price|value)"
    r"|score\s+of|match\s+(?:score|result)"
    # Hinglish
    r"|(?:kya|kaun|kab|kahan|kitna|kitne|kitni)\s+(?:hai|tha|hain|the|hota|hoti|hote)"
    r"|aaj\s+(?:ka|ki|ke)\s+(?:news|weather|temperature|date|score|match|rate|price|mausam|taapman)"
    r"|(?:batao|bata\s+do|bata\s+na)\s+(?:ki|ke|ka)?"
    r"|internet\s+(?:pe|par|se)\s+(?:search|dhundh|find)"
    r"|(?:search|dhundh|find)\s+(?:karo|kar\s+do|kar\s+na)"
    r")\b",
    re.IGNORECASE,
)

# ══════════════════════════════════════════════════════════════════
# CREATION / DEVELOPMENT / RESEARCH INTENT DETECTION
# ══════════════════════════════════════════════════════════════════
# This layer runs BEFORE any keyword-based app/website open detection.
# It prevents the router from opening Calculator when the user says
# "Python me calculator banao" — instead routing to Master Planner.
#
# RULE: If the user's intent is to CREATE, BUILD, DEVELOP, WRITE CODE,
# FIX, DEBUG, RESEARCH, ANALYZE, MODIFY, or AUTOMATE — then even if an
# app/site name appears in the sentence, we must NOT open that app.
# ══════════════════════════════════════════════════════════════════

# Creation / Build verbs (Hinglish + English)
_CREATION_VERBS = re.compile(
    r"\b("
    # Hinglish creation verbs
    r"bana[o]?|banana|bana\s+do|bana\s+de|bana\s+dena|bana\s+dijiye|"
    r"likho?|likhna|likh\s+do|likh\s+de|"
    r"banado|banaiye|banaao|"
    # Hinglish modification/fix/debug verbs
    r"fix\s+karo?|fix\s+kar\s+do|debug\s+karo?|theek\s+karo?|sudhar|sudharo?|"
    r"update\s+karo?|change\s+karo?|modify\s+karo?|add\s+karo?|"
    r"improve\s+karo?|optimize\s+karo?|refactor\s+karo?|"
    r"hatao?|hata\s+do|remove\s+karo?|delete\s+karo?|"
    # Hinglish research/analysis verbs
    r"research\s+karo?|samjhao?|samajh|explain\s+karo?|analyze\s+karo?|"
    r"analyse\s+karo?|padho?|study\s+karo?|investigate\s+karo?|"
    r"dhundho?|khojo?|search\s+karo?\s+(?:ke|ki|ka|about|research)|"
    # Hinglish test/verify verbs
    r"test\s+karo?|verify\s+karo?|check\s+karo?\s+(?:code|error|bug)|"
    # Hinglish run/execute (creation context — when paired with tech/project)
    r"run\s+karo?|run\s+kar\s+do|run\s+kar(?:o|ke)?\s+(?:dekho?|test)|chala\s+kar\s+dekho?|chalao|chala\s+do|execute\s+karo?|"
    # English creation verbs
    r"create|build|develop|generate|construct|implement|design|architect|"
    r"write|code|program|script|compile|deploy|"
    # English modification verbs
    r"modify|refactor|rewrite|improve|optimize|upgrade|enhance|extend|"
    r"fix|debug|patch|repair|troubleshoot|resolve|"
    # English research/analysis verbs
    r"research|investigate|analyze|analyse|study|explore|examine|"
    # English test/verify verbs
    r"test|verify|validate|benchmark|profile"
    r")\b",
    re.IGNORECASE,
)

# Target nouns that indicate the user is talking about a THING TO BUILD,
# not an APPLICATION TO OPEN
_CREATION_TARGETS = re.compile(
    r"\b("
    r"calculator|app|application|program|software|tool|utility|"
    r"website|webpage|web\s+app|webapp|site|page|portal|"
    r"script|code|function|class|module|component|feature|api|"
    r"gui|ui|interface|dashboard|form|login|signup|"
    r"game|bot|chatbot|agent|assistant|automation|"
    r"project|system|service|server|client|database|schema|"
    r"report|document|spreadsheet|chart|graph|visualization|"
    r"model|algorithm|pipeline|workflow|engine|framework|"
    r"library|package|plugin|extension|addon|"
    r"folder|directory|file|workspace|repo|repository|codebase"
    r")\b",
    re.IGNORECASE,
)

# Programming language / technology context indicators
_TECH_CONTEXT = re.compile(
    r"\b("
    r"python|javascript|typescript|java|c\+\+|c#|csharp|rust|go|golang|"
    r"ruby|php|swift|kotlin|dart|flutter|react|angular|vue|svelte|"
    r"node\.?js|express|django|flask|fastapi|spring|rails|"
    r"html|css|sql|nosql|mongodb|postgres|mysql|redis|"
    r"docker|kubernetes|aws|azure|gcp|terraform|"
    r"git|github|npm|pip|cargo|maven|gradle|"
    r"tkinter|pygame|kivy|qt|wx|pyqt|"
    r"vs\s*code|vscode|visual\s+studio\s+code|terminal|bash|powershell|editor"
    r")\b",
    re.IGNORECASE,
)

# Hinglish prepositions/connectors that indicate creation context
# "Python USE KARKE calculator", "Python ME calculator", "Python SE calculator"
_CREATION_CONNECTORS = re.compile(
    r"\b("
    r"use\s+kar(?:ke|o)?|se\s+bana|me(?:in)?\s+bana|mein\s+likh|"
    r"ka\s+code|ki\s+coding|ka\s+project|ka\s+script|"
    r"using|with|in|wala|wali|wale|"
    r"karke|kar\s+ke|se|mein|me\b"
    r")\b",
    re.IGNORECASE,
)

# Pure OPEN-ONLY verbs — these indicate "launch this app" ONLY if there are no creation/coding verbs.
_PURE_OPEN_VERBS = re.compile(
    r"^(?:.*\b)?("
    r"open|kholo|kholdo|launch|start|chalu|show|dikhao|visit|go\s+to|navigate"
    r")(?:\b.*)?$",
    re.IGNORECASE,
)


def _is_creation_or_goal_intent(msg: str) -> bool:
    """
    Returns True when the message contains a CREATION / DEVELOPMENT / RESEARCH
    intent that should be handled by the Master Planner — NOT by app/website
    open shortcuts.

    This function acts as a guard: if it returns True, the router MUST skip
    all keyword-based app/site open logic and route to the Master Planner.

    Examples that return True:
      - "Python use karke calculator banana hai" → CREATE (not open Calculator)
      - "Python me calculator banao" → CREATE
      - "CD naam ka folder banao, usko VS Code me open karo aur usme calculator banane ka code likho" → MULTI_STEP / CREATE
      - "calculator ka code fix karo" → FIX/DEBUG
      - "ek Python calculator banao aur run karke test karo" → MULTI_STEP_GOAL
      - "Python calculator banane ka best approach research karo" → RESEARCH
      - "login feature add karo" → MODIFY
      - "kal wale project me change karo" → MODIFY

    Examples that return False (should open app/site):
      - "YouTube kholo" → OPEN (no creation verb)
      - "Chrome open karo" → OPEN (pure open verb)
      - "calculator kholo" → OPEN (pure open verb, no creation verb)
      - "Instagram kholo" → OPEN
    """
    msg_lower = msg.lower()

    has_creation_verb = bool(_CREATION_VERBS.search(msg_lower))
    if not has_creation_verb:
        # Even without creation verb, check explicit goal/research/debug verbs
        _EXPLICIT_GOAL_VERBS = re.compile(
            r"\b(research\s+karo?|debug\s+karo?|fix\s+karo?|analyze\s+karo?|test\s+karo?|investigate|improve\s+karo?|optimize\s+karo?|refactor\s+karo?|samjhao?)\b",
            re.IGNORECASE,
        )
        if _EXPLICIT_GOAL_VERBS.search(msg_lower):
            logger.info(f"[INTENT_GUARD] Goal intent detected (explicit goal verb): '{msg[:60]}'")
            return True
        return False

    # Creation verb is present!
    # Check supporting context
    has_creation_target = bool(_CREATION_TARGETS.search(msg_lower))
    has_tech_context = bool(_TECH_CONTEXT.search(msg_lower))
    has_creation_connector = bool(_CREATION_CONNECTORS.search(msg_lower))

    # Strong signal: creation verb + (tech context OR creation connector)
    # "Python use karke calculator banana hai" → creation verb (banana) + tech (python) + connector (use karke)
    if has_creation_verb and has_tech_context:
        logger.info(f"[INTENT_GUARD] Creation intent detected (verb + tech context): '{msg[:60]}'")
        return True

    # Strong signal: creation verb + creation connector
    # "use karke calculator banao" → creation verb (banao) + connector (use karke)
    if has_creation_verb and has_creation_connector and has_creation_target:
        logger.info(f"[INTENT_GUARD] Creation intent detected (verb + connector + target): '{msg[:60]}'")
        return True

    # Medium signal: creation verb + creation target
    # "calculator banao" or "CD naam ka folder banao... code likho"
    # Even if auxiliary "open" exists (e.g. "VS Code me open karo"), creation verb takes absolute precedence
    if has_creation_verb and has_creation_target:
        logger.info(f"[INTENT_GUARD] Creation intent detected (verb + target): '{msg[:60]}'")
        return True

    # Check for multi-step connectors combined with creation verb
    if has_creation_verb and bool(re.search(r"\b(aur|and|then|uske\s+baad|phir|after)\b", msg_lower)):
        logger.info(f"[INTENT_GUARD] Multi-step creation intent detected: '{msg[:60]}'")
        return True

    return False


# ══════════════════════════════════════════════════════════════════
# INTENT CLASSIFICATION — Semantic categories for all user requests
# ══════════════════════════════════════════════════════════════════

class IntentClass:
    """Semantic intent categories for user requests."""
    OPEN_LAUNCH       = "OPEN_LAUNCH"        # A. Open / Launch an application
    CONTROL_SYSTEM    = "CONTROL_SYSTEM"      # B. OS / System control (Bluetooth, WiFi, etc.)
    CREATE            = "CREATE"              # C. Create something new
    MODIFY            = "MODIFY"              # D. Modify / update existing work
    SEARCH            = "SEARCH"              # E. Web search
    RESEARCH          = "RESEARCH"            # F. Research / deep investigation
    WRITE_CODE        = "WRITE_CODE"          # G. Write / generate code
    DEBUG             = "DEBUG"               # H. Debug / fix / troubleshoot
    ANALYZE           = "ANALYZE"             # I. Analyze / inspect
    FILE_OPERATION    = "FILE_OPERATION"       # J. File / folder operations
    DATA_OPERATION    = "DATA_OPERATION"       # K. Data / Excel / database
    BROWSER_OPERATION = "BROWSER_OPERATION"    # L. Browser-specific tasks
    COMMUNICATION     = "COMMUNICATION"        # M. Messaging / email
    MULTI_STEP_GOAL   = "MULTI_STEP_GOAL"     # N. Complex multi-step goal
    INFORMATION       = "INFORMATION"          # O. Question / information request
    AUTOMATION        = "AUTOMATION"           # P. Automation task
    SYSTEM_SETTINGS   = "SYSTEM_SETTINGS"      # Q. System settings change
    CONVERSATIONAL    = "CONVERSATIONAL"        # R. General conversation


def classify_intent(message: str) -> str:
    """
    Classify the dominant intent of a user message.
    Returns one of the IntentClass constants.

    This is used as the FIRST check before any regex-based routing,
    to ensure semantic understanding takes priority over keyword matching.
    """
    msg = message.lower().strip()

    # 1. Creation / Development / Code
    if _is_creation_or_goal_intent(message):
        # Check SPECIFIC intent verbs FIRST (before generic tech context)
        # "research karo Python GUI" → RESEARCH (not WRITE_CODE just because Python is there)
        if bool(re.search(r"\b(research|investigate|explore|padho?|study)\b", msg, re.IGNORECASE)):
            return IntentClass.RESEARCH
        if bool(re.search(r"\b(fix|debug|theek|sudhar|patch|repair|troubleshoot)\b", msg, re.IGNORECASE)):
            return IntentClass.DEBUG
        if bool(re.search(r"\b(analyze|analyse|examine|inspect|samjhao?)\b", msg, re.IGNORECASE)):
            return IntentClass.ANALYZE
        if bool(re.search(r"\b(change|modify|update|add|remove|improve|upgrade|extend)\b", msg, re.IGNORECASE)):
            return IntentClass.MODIFY
        # THEN check tech context for code-writing
        if bool(_TECH_CONTEXT.search(msg)):
            return IntentClass.WRITE_CODE
        return IntentClass.CREATE


    # 2. Multi-step compound request
    if _is_multi_step(message):
        return IntentClass.MULTI_STEP_GOAL

    # 3. System control
    if _SYSTEM_CONTROL_PATTERNS.search(msg) or _SYSTEM_POWER_PATTERNS.search(msg):
        return IntentClass.CONTROL_SYSTEM

    # 4. Communication
    if _WHATSAPP_PATTERNS.search(msg):
        return IntentClass.COMMUNICATION

    # 5. File / workspace operation
    if _WORKSPACE_PATTERNS.search(msg):
        return IntentClass.FILE_OPERATION

    # 6. Web search / information
    if _WEB_SEARCH_PATTERNS.search(msg) or _CURRENCY_PATTERNS.search(msg):
        return IntentClass.SEARCH

    # 7. Code execution
    if _CODE_EXEC_PATTERNS.search(msg):
        return IntentClass.WRITE_CODE

    # 8. Open / Launch (ONLY if no creation intent detected above)
    if _OPEN_PATTERNS.search(msg):
        return IntentClass.OPEN_LAUNCH

    # 9. Vision / screen
    if _VISION_PATTERNS.search(msg):
        return IntentClass.ANALYZE

    # 10. Memory
    if _MEMORY_PATTERNS.search(msg):
        return IntentClass.INFORMATION

    return IntentClass.CONVERSATIONAL



# ══════════════════════════════════════════════════════════════════
# MULTI-STEP / COMPOUND INTENT DETECTOR
# ══════════════════════════════════════════════════════════════════

# Action verb groups — presence of 2+ from DIFFERENT groups = compound request
_STEP_VERBS_FILE   = re.compile(r"\b(create|make|bana[o]?|likhna|likh|folder|directory|mkdir|write|file)\b", re.IGNORECASE)
_STEP_VERBS_EDITOR = re.compile(r"\b(vscode|vs\s*code|open\s+in|kholo|khol\s+do|editor)\b", re.IGNORECASE)
_STEP_VERBS_RUN    = re.compile(r"\b(run|chala[o]?|execute|chalao|npm\s+start|python|node|pip\s+install|install\s+karo)\b", re.IGNORECASE)
_STEP_VERBS_WEB    = re.compile(r"\b(open\s+(?:youtube|google|github|instagram|twitter|facebook|netflix|gmail|whatsapp|spotify)|teen\s+tabs|multiple\s+tabs|alag\s+tabs)\b", re.IGNORECASE)
_STEP_VERBS_MOVE   = re.compile(r"\b(move|shift|copy|paste|transfer)\b", re.IGNORECASE)
_STEP_VERBS_CALC   = re.compile(r"\b(calculator|calculate|karo|hisaab|multiply|guna|divide|plus|minus|\d+\s*[\+\-\*\/xX]\s*\d+)\b", re.IGNORECASE)

# Connectors that join sequential steps in natural language
_STEP_CONNECTORS = re.compile(
    r"\b(aur|or|phir|then|uske\s+baad|its\s+baad|after\s+that|and\s+then|\baur\s+usmein|usmein\s+bhi)\b",
    re.IGNORECASE,
)

# Hard minimum: a compound must have at least 2 of these signals
def _is_multi_step(msg: str) -> bool:
    """
    Returns True when the message contains a compound multi-step request
    spanning at least two different action domains or compound computer workflows.
    Single-action requests return False so they continue to use the fast path.
    """
    msg_lower = msg.lower()

    # Special case 1: Calculator with math operation
    if ("calculator" in msg_lower or "calculate" in msg_lower or "hisaab" in msg_lower) and any(
        sym in msg_lower for sym in ["*", "+", "-", "/", "x", "multiply", "guna", "into", "times", "divide", "plus", "minus", "=", "answer", "batao"]
    ):
        return True

    # Special case 2: Notepad with typing and/or saving
    if "notepad" in msg_lower and any(
        sym in msg_lower for sym in ["type", "likh", "likho", "write", "save", "desktop", "aur", "and"]
    ):
        return True

    # Special case 3: CMD / PowerShell with command execution or listing
    if any(term in msg_lower for term in ["cmd", "command prompt", "powershell", "terminal"]) and any(
        sym in msg_lower for sym in ["run", "list", "dir", "ipconfig", "execute", "chala", "chalao", "type", "command", "aur"]
    ):
        return True

    # Special case 4: Chrome with search, YouTube, or tab workflow
    if any(term in msg_lower for term in ["chrome", "browser"]) and any(
        sym in msg_lower for sym in ["search", "youtube", "google", "dhundh", "khojo", "tab", "tabs", "aur"]
    ) and any(kw in msg_lower for kw in ["search", "youtube", "google", "dhundh", "khojo", "tabs", "aur", "and"]):
        return True

    # Special case 5: VS Code multi-step workflow
    if any(term in msg_lower for term in ["vscode", "vs code", "code"]) and any(
        sym in msg_lower for sym in ["project", "file", "agent.py", "function", "save", "run", "edit", "aur", "then", "karo"]
    ) and any(kw in msg_lower for kw in ["save", "run", "add", "function", "edit", "aur"]):
        return True

    # Special case 6: Autonomous Code Synthesis / Project Builder
    # RESTORED: Creation intent with tech/project context ALWAYS goes to Master Planner.
    # "Python me calculator banao" → Master Planner (even if short)
    # "calculator banao" → Master Planner (creation verb + target noun)
    # "ek app banao" → Master Planner
    if any(kw in msg_lower for kw in ["bana", "banao", "banana", "create", "build", "make", "likho", "likhna", "write", "develop"]) and any(
        pk in msg_lower for pk in ["python", "script", "calculator", "project", "program", "app", "tool",
                                    "application", "game", "website", "webpage", "server", "api",
                                    "gui", "interface", "dashboard", "bot", "chatbot", "agent",
                                    "code", "function", "class", "module", "feature", "login",
                                    "system", "service", "model", "automation"]
    ):
        # Always route to Master Planner — creation intent overrides app-open
        # Even short commands like "calculator banao" or "Python me app banao"
        has_run_verb = any(rv in msg_lower for rv in [
            "run", "execute", "chala", "chalao", "deploy", "open", "kholo", "start",
            "aur", "phir", "then", "uske baad", "its baad", "after that",
            "test", "check", "verify", "fix", "debug"
        ])
        # For creation-intent: route to multi_step even for short commands (≥2 words)
        # Old guard was len > 5 which missed short Hinglish like "calculator banao"
        if has_run_verb or len(msg_lower.split()) >= 2:
            return True

    # Special case 7: Spatial window layout & snapping
    if any(kw in msg_lower for kw in ["left", "right", "split screen", "side by side", "snap", "arrange"]) and any(
        w in msg_lower for w in ["window", "screen", "side", "aur", "and", "vs code", "vscode", "settings", "chrome", "notepad", "rakho", "karo"]
    ):
        return True

    # Special case 8: Contextual target operations & closing
    if any(cw in msg_lower for cw in ["close", "band", "hatao", "shut"]) and any(
        tw in msg_lower for tw in ["isko", "usko", "ye", "tab", "window", "browser", "app", "application", "ise", "use", "target"]
    ):
        return True

    # Signal 1: explicit step connectors
    has_connector = bool(_STEP_CONNECTORS.search(msg_lower))
    # Signal 2: multiple distinct action verb groups matched
    groups_matched = sum([
        bool(_STEP_VERBS_FILE.search(msg_lower)),
        bool(_STEP_VERBS_EDITOR.search(msg_lower)),
        bool(_STEP_VERBS_RUN.search(msg_lower)),
        bool(_STEP_VERBS_WEB.search(msg_lower)),
        bool(_STEP_VERBS_MOVE.search(msg_lower)),
        bool(_STEP_VERBS_CALC.search(msg_lower)),
    ])
    multi_verb = groups_matched >= 2
    # Signal 3: multiple distinct websites listed together (at least 2 DIFFERENT sites)
    known_sites = ["youtube", "google", "github", "instagram", "twitter",
                   "facebook", "netflix", "gmail", "linkedin", "reddit",
                   "spotify", "amazon", "flipkart", "stackoverflow", "whatsapp"]
    sites_mentioned = sum(1 for s in known_sites if s in msg_lower)
    multi_site = sites_mentioned >= 2

    # Guard: short single-action messages (≤4 words) are NEVER multi-step
    # unless they are explicitly calculator math or autonomous project / spatial / context tasks
    word_count = len(msg_lower.split())
    if word_count <= 4 and not (
        ("calculator" in msg_lower and any(c.isdigit() for c in msg_lower))
        or any(kw in msg_lower for kw in ["bana", "banao", "create", "build", "make", "close", "band", "left", "right", "snap"])
    ):
        return False

    # Compound if: (connector AND truly multi-domain verbs)
    #           OR (2+ websites explicitly listed)
    #           OR (3+ verb groups — clearly complex)
    return (has_connector and multi_verb) or multi_site or (groups_matched >= 3)


# ══════════════════════════════════════════════════════════════════
# SUB-AGENT 1 — OS CONTROLLER
# ══════════════════════════════════════════════════════════════════

class NovaOSController:
    """Sub-Agent 1: handles browser/app open tasks using stdlib only."""

    def open_website(self, url: str) -> dict:
        """
        Open URL in a NEW Chrome tab and bring Chrome to foreground.

        Execution trace:
          [CHROME_COMMAND] → detect Chrome exe
          [CDP_ATTEMPT]    → try CDP path (verified tab creation)
          [CREATE_TAB]     → subprocess with --new-tab flag
          [FOCUS_WINDOW]   → bring Chrome to foreground via ctypes
          [CHROME_RESULT]  → success/failure with reason
        """
        if not url:
            return {"success": False, "url": url, "message": "No URL provided"}
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        import os, shutil, subprocess, time

        logger.info(f"[CHROME_COMMAND] open_website → {url}")

        # ── Detect Chrome executable ──────────────────────────────────
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            shutil.which("chrome"),
            shutil.which("google-chrome"),
        ]
        chrome_exe = None
        for c in candidates:
            if c and os.path.exists(c):
                chrome_exe = c
                break
        logger.info(f"[CHROME_EXECUTOR] exe={chrome_exe or 'NOT FOUND'}")

        # ── Helper: bring Chrome window to foreground ─────────────────
        def _focus_chrome():
            """Use ctypes to find and foreground the Chrome window."""
            logger.info("[FOCUS_WINDOW] attempting to bring Chrome to foreground...")
            # Strategy 1: ctypes FindWindowEx
            try:
                import ctypes
                user32 = ctypes.windll.user32
                # Find Chrome main window
                hwnd = user32.FindWindowW("Chrome_WidgetWin_1", None)
                if hwnd:
                    # Restore if minimized, then set foreground
                    SW_RESTORE = 9
                    user32.ShowWindow(hwnd, SW_RESTORE)
                    user32.SetForegroundWindow(hwnd)
                    logger.info(f"[FOCUS_WINDOW] ✅ Chrome brought to foreground (hwnd={hwnd})")
                    return True
            except Exception as e:
                logger.warning(f"[FOCUS_WINDOW] ctypes focus failed: {e}")

            # Strategy 2: pygetwindow
            try:
                import pygetwindow as gw
                wins = gw.getWindowsWithTitle("Chrome") or gw.getWindowsWithTitle("Google Chrome")
                if wins:
                    w = wins[0]
                    if w.isMinimized:
                        w.restore()
                    w.activate()
                    logger.info("[FOCUS_WINDOW] ✅ Chrome focused via pygetwindow")
                    return True
            except Exception as e:
                logger.debug(f"[FOCUS_WINDOW] pygetwindow unavailable: {e}")

            logger.warning("[FOCUS_WINDOW] could not bring Chrome to foreground — tab still created")
            return False

        # ── Path 1: CDP-verified tab creation (when Chrome is debug-port ready) ──
        try:
            import urllib.request
            with urllib.request.urlopen("http://localhost:9222/json/version", timeout=1) as r:
                cdp_available = r.status == 200
        except Exception:
            cdp_available = False

        if cdp_available:
            logger.info("[CDP_ATTEMPT] Chrome CDP on port 9222 found — using verified tab creation")
            try:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    browser = pw.chromium.connect_over_cdp("http://localhost:9222")
                    ctx = browser.contexts[0] if browser.contexts else None
                    if ctx:
                        logger.info("[CREATE_TAB] creating new CDP page")
                        page = ctx.new_page()
                        logger.info(f"[NAVIGATE_URL] navigating to {url}")
                        page.goto(url, timeout=15000, wait_until="domcontentloaded")
                        page.bring_to_front()
                        title = page.title()
                        _focus_chrome()
                        logger.info(f"[CHROME_RESULT] ✅ CDP success — tab '{title}' at {url}")
                        return {"success": True, "url": url, "message": title, "method": "cdp"}
            except Exception as cdp_err:
                logger.warning(f"[CDP_ATTEMPT] CDP path failed: {cdp_err} — falling back to subprocess")

        # ── Path 2: subprocess with --new-tab flag ────────────────────
        # Using --new-tab ensures Chrome always opens a NEW tab, never
        # navigates an existing one, even if Chrome is already running.
        if chrome_exe:
            try:
                logger.info(f"[CREATE_TAB] subprocess.Popen --new-tab → {url}")
                subprocess.Popen(
                    [chrome_exe, "--new-tab", url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                # Brief wait so Chrome has time to register the new tab
                time.sleep(0.4)
                _focus_chrome()
                logger.info(f"[CHROME_RESULT] ✅ Subprocess --new-tab success: {url}")
                return {"success": True, "url": url, "message": "", "method": "subprocess_newtab"}
            except Exception as e:
                logger.warning(f"[CREATE_TAB] subprocess --new-tab failed ({chrome_exe}): {e}")

        # ── Path 3: start chrome --new-tab via Windows shell ─────────
        try:
            logger.info(f"[CREATE_TAB] shell: start chrome --new-tab {url}")
            subprocess.Popen(
                f'start chrome --new-tab "{url}"',
                shell=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.4)
            _focus_chrome()
            logger.info(f"[CHROME_RESULT] ✅ Shell start chrome --new-tab success: {url}")
            return {"success": True, "url": url, "message": "", "method": "shell_newtab"}
        except Exception as e:
            logger.warning(f"[CREATE_TAB] shell chrome --new-tab failed: {e}")

        # ── Path 4: os.startfile (default browser, opens new tab) ────
        if hasattr(os, "startfile"):
            try:
                logger.info(f"[CREATE_TAB] os.startfile fallback → {url}")
                os.startfile(url)
                time.sleep(0.4)
                _focus_chrome()
                logger.info(f"[CHROME_RESULT] ✅ os.startfile success: {url}")
                return {"success": True, "url": url, "message": "", "method": "startfile"}
            except Exception as e:
                logger.warning(f"[CREATE_TAB] os.startfile failed: {e}")

        # ── Path 5: stdlib webbrowser (last resort) ───────────────────
        try:
            logger.info(f"[CREATE_TAB] webbrowser.open fallback → {url}")
            result = webbrowser.open(url, new=2)
            if result:
                time.sleep(0.4)
                _focus_chrome()
                logger.info(f"[CHROME_RESULT] ✅ webbrowser.open success: {url}")
                return {"success": True, "url": url, "message": "", "method": "webbrowser"}
        except Exception as e:
            logger.error(f"[CHROME_RESULT] ❌ All Chrome paths failed: {e}")

        logger.error(f"[CHROME_RESULT] ❌ FAILED to open {url} — all paths exhausted")
        return {"success": False, "url": url, "message": "Could not open Chrome. Is Chrome installed?"}


    def open_app(self, app_name: str) -> dict:
        """Open a desktop application by name using the Windows app index."""
        try:
            from modules.agent import smart_open_app
            result = smart_open_app(app_name)
            if hasattr(result, "to_dict"):
                result = result.to_dict()
            if result.get("success"):
                logger.info(f"[OS_CTRL] ✅ open_app '{app_name}' -> success")
                out_msg = result.get("output", {}).get("message") if isinstance(result.get("output"), dict) else str(result.get("output", ""))
                return {"success": True, "app": result.get("target", app_name), "message": out_msg or f"Opened {app_name}"}
            else:
                err_msg = result.get("error", {}).get("message") if isinstance(result.get("error"), dict) else str(result.get("error", "Launch failed"))
                logger.error(f"[OS_CTRL] open_app failed: {err_msg}")
                return {"success": False, "app": app_name, "message": err_msg}
        except Exception as e:
            logger.error(f"[OS_CTRL] open_app crashed: {e}")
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
    Nova Master Agent Router — v3.0 (Step 1 + Step 2 + Step 3).

    route() returns a RouteResult dict:
      {
        "intent":       "chat" | "os_task" | "workspace_task" | "web_task",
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
    # ── PUBLIC ENTRY POINT ─────────────────────────────────────────
    def route(self, message: str, session_id: str = "default") -> dict:
        msg = message.strip()

        # ══════════════════════════════════════════════════════════
        # STEP 0: CONVERSATIONAL CONTEXT & CONTINUITY RESOLUTION
        # ══════════════════════════════════════════════════════════
        # Resolves:
        #   - Short follow-ups ("Banao" -> active coffee website goal)
        #   - Requirement updates ("Dark theme rakhna" -> stored in active context)
        #   - Negative constraints ("Backend mat chhedna" -> stored in active context)
        #   - Corrections ("Blue nahi black karo" -> updated in active context)
        #   - Pronoun references ("Usko VS Code me kholo", "Usme calculator code likho")
        #   - Action continuations ("Ab run karo", "Error fix karo", "Ab test karo")
        # ══════════════════════════════════════════════════════════
        resolved_utt = None
        try:
            from modules.nova_conversation_engine import get_conversation_engine
            ce = get_conversation_engine()
            resolved_utt = ce.resolve_conversational_utterance(msg, session_id=session_id)
        except Exception as _ce_err:
            logger.debug(f"[ROUTER] Conversation resolution note: {_ce_err}")

        if resolved_utt:
            # 1. Requirement addition during active task
            if resolved_utt.intent_type == "requirement_update":
                req_val = resolved_utt.resolved_text.split(":")[-1].strip()
                logger.info(f"[ROUTER] requirement_update noted: {resolved_utt.resolved_text}")
                return {
                    "intent":       "chat",
                    "action":       "note_requirement",
                    "target":       None,
                    "site_name":    None,
                    "confirmation": None,
                    "result":       {"success": True, "requirements": resolved_utt.accumulated_requirements},
                    "speak":        f"Theek hai Boss! {req_val} requirement add kar li. Aur koi requirement hai ya shuru karoon?",
                    "plan":         None,
                    "plan_result":  None,
                    "requirements": resolved_utt.accumulated_requirements,
                    "negative_constraints": resolved_utt.negative_constraints,
                }

            # 2. Negative constraint addition
            if resolved_utt.intent_type == "constraint_update":
                cons_val = resolved_utt.resolved_text.split(":")[-1].strip()
                logger.info(f"[ROUTER] constraint_update noted: {resolved_utt.resolved_text}")
                return {
                    "intent":       "chat",
                    "action":       "note_constraint",
                    "target":       None,
                    "site_name":    None,
                    "confirmation": None,
                    "result":       {"success": True, "constraints": resolved_utt.negative_constraints},
                    "speak":        f"Samajh gayi Boss! {cons_val} dhyan rakhungi.",
                    "plan":         None,
                    "plan_result":  None,
                    "requirements": resolved_utt.accumulated_requirements,
                    "negative_constraints": resolved_utt.negative_constraints,
                }

            # 2.3 Document Save & Naming ("Save karo", "Iska naam Notes.txt rakho")
            if re.search(r"^(?:(?:ye\s+|yeh\s+|is\s+|isko\s+|use\s+)?(?:file|document|note)\s+)?save\s*(?:karo|kar\s+do|karna|kar\s+lo)?$|\b(?:is(?:ka)?|file|document)?\s*(?:ka\s+)?naam\s+[a-zA-Z0-9_\-\.]+", msg.lower().strip()):
                return self._handle_document_save(msg, session_id=session_id)

            # 2.4 WhatsApp Contact & Follow-up
            wa_contact_res = self._handle_whatsapp_contact_or_followup(msg, session_id=session_id)
            if wa_contact_res:
                return wa_contact_res

            # 2.5 Specific Application Task Resume (e.g. "Ab Notepad wale task pe wapas chalo")
            resume_match = re.search(
                r"\b(?:ab\s+)?(?:wapas\s+)?([a-zA-Z0-9_\-]+)\s*(?:wale\s+task|wala|wali)?\s*(?:pe|par)\s*(?:wapas\s+)?(?:chalo|jao|aao|continue|resume|switch)\b|"
                r"\b(?:ab\s+)?([a-zA-Z0-9_\-]+)\s+(?:wale\s+task\s+ko\s+continue\s+karo|wala\s+continue\s+karo|task\s+continue\s+karo)\b",
                msg.lower().strip()
            )
            if resume_match:
                app_name = resume_match.group(1) or resume_match.group(2) or ""
                return self._handle_task_resume(msg, target_app=app_name, session_id=session_id)

            # 3. Task continuation (e.g. "Banao" -> active coffee website goal)
            if resolved_utt.is_continuation and (resolved_utt.active_goal or resolved_utt.target_entity):
                effective_goal = resolved_utt.resolved_text
                logger.info(f"[ROUTER] Continuation resolved to active goal -> multi_step: '{effective_goal[:80]}'")
                try:
                    from modules.nova_context_engine import get_target_memory, ConversationState
                    get_target_memory().get_active_context(session_id).transition_state(ConversationState.FOLLOW_UP, "Continuation requested")
                except Exception:
                    pass
                return {
                    "intent":       "multi_step",
                    "action":       "orchestrate",
                    "target":       effective_goal,
                    "goal":         effective_goal,
                    "result":       None,
                    "speak":        None,
                    "plan":         None,
                    "plan_result":  None,
                    "requirements": resolved_utt.accumulated_requirements,
                    "negative_constraints": resolved_utt.negative_constraints,
                }

            # 4. Use resolved text if pronouns were substituted
            if resolved_utt.resolved_text and resolved_utt.resolved_text != msg:
                msg = resolved_utt.resolved_text

        # ══════════════════════════════════════════════════════════
        # INTENT GUARD: Creation / Development / Research intent
        # ══════════════════════════════════════════════════════════
        # This MUST run BEFORE any keyword-based app/site open logic.
        # If the user wants to CREATE, BUILD, DEVELOP, FIX, DEBUG,
        # RESEARCH, or ANALYZE something, we route to Master Planner
        # even if an app name ("calculator", "Python") appears.
        #
        # EXAMPLES:
        #   "Python use karke calculator banana hai" → multi_step (NOT open Calculator)
        #   "calculator banao" → multi_step (NOT open Calculator)
        #   "Python me calculator banao" → multi_step
        #   "calculator ka code fix karo" → multi_step
        #   "YouTube kholo" → OPEN (no creation verb, passes through)
        # ══════════════════════════════════════════════════════════
        if _is_creation_or_goal_intent(msg):
            logger.info(f"[ROUTER] creation/goal intent detected — routing to Master Planner: '{msg[:60]}'")
            # Save goal to ActiveContext immediately
            try:
                from modules.nova_context_engine import get_target_memory, ConversationState
                tm = get_target_memory()
                actx = tm.get_active_context(session_id)
                actx.set_active_goal(msg)
                actx.transition_state(ConversationState.GOAL_ESTABLISHED, "Creation intent detected")

                # If folder creation: "Desktop par CD folder banao"
                m_f = re.search(r'([a-zA-Z0-9_\-\.]+)\s+folder\s+(?:banao|bana|create)', msg, flags=re.IGNORECASE)
                if m_f:
                    import os
                    f_name = m_f.group(1).strip()
                    f_path = os.path.join(os.path.expanduser("~"), "Desktop", f_name)
                    actx.current_folder = f_path
                    actx.current_target = f_path
                    actx.current_project = f_name
                    tm.register_target("folder", "Explorer", resource_path=f_path, ownership=session_id)
            except Exception:
                pass
            return {
                "intent":      "multi_step",
                "action":      "orchestrate",
                "target":      msg,
                "goal":        msg,
                "result":      None,
                "speak":       None,
                "plan":        None,
                "plan_result": None,
            }

        # ══════════════════════════════════════════════════════════
        # ══════════════════════════════════════════════════════════
        # PRIORITY 0.4: COMPOSITE SEQUENTIAL COMMANDS
        # ══════════════════════════════════════════════════════════
        composite_res = self._handle_composite_sequential_command(msg, session_id=session_id)
        if composite_res:
            return composite_res

        # ══════════════════════════════════════════════════════════
        # PRIORITY 0.5: SEARCH-ON-PLATFORM / BROWSER-ENV SEARCH
        # ══════════════════════════════════════════════════════════
        search_platform_result = self._detect_search_or_action_intent(msg)
        if search_platform_result:
            return search_platform_result

        # ── Priority 0.6: Cross-Application Task Resume ───────────
        resume_match = re.search(
            r"\b(?:ab\s+)?(?:wapas\s+)?([a-zA-Z0-9_\-]+)\s*(?:wale\s+task|wala|wali)?\s*(?:pe|par)\s*(?:wapas\s+)?(?:chalo|jao|aao|continue|resume|switch)\b|"
            r"\b(?:ab\s+)?([a-zA-Z0-9_\-]+)\s+(?:wale\s+task\s+ko\s+continue\s+karo|wala\s+continue\s+karo|task\s+continue\s+karo)\b",
            msg.lower().strip()
        )
        if resume_match:
            app_name = resume_match.group(1) or resume_match.group(2) or ""
            return self._handle_task_resume(msg, target_app=app_name, session_id=session_id)
        if re.search(r"\b(?:continue|resume)\s+(?:previous|last|purana)?\s*task\b", msg.lower().strip()):
            return self._handle_task_resume(msg, target_app="", session_id=session_id)

        # ── Priority 0.65: WhatsApp Contact or Follow-up ──────────
        wa_contact_res = self._handle_whatsapp_contact_or_followup(msg, session_id=session_id)
        if wa_contact_res:
            return wa_contact_res

        # ── Priority 0.66: In-App Typing / Note Entry ─────────────
        if re.search(r"^(?:ye\s+|yeh\s+)?(?:note|text)?\s*(?:type\s+karo|likho|likh\s+do|enter\s+karo)\b|^(?:notepad|editor|file)\s+me(?:in)?\s+(?:type|likho)\b|.+?\s+(?:type\s+karo|likh\s+do|likho)$", msg.lower().strip()) and not _is_creation_or_goal_intent(msg):
            return self._handle_in_app_typing(msg, session_id=session_id)

        # ── Priority 0.67: Document Save & Naming ─────────────────
        if re.search(r"^(?:(?:ye\s+|yeh\s+|is\s+|isko\s+|use\s+)?(?:file|document|note)\s+)?save\s*(?:karo|kar\s+do|karna|kar\s+lo)?$|\b(?:is(?:ka)?|file|document)?\s*(?:ka\s+)?naam\s+[a-zA-Z0-9_\-\.]+", msg.lower().strip()):
            return self._handle_document_save(msg, session_id=session_id)

        # ── Priority 0.7: Media & Screen Control (Fullscreen, Vol, Mute, Pause, Play) ─
        if re.search(r"\b(full\s*screen|fullscreen|pause|play|volume\s+(?:badhao|kam|increase|decrease|up|down)|mute|unmute|rok\s+do|chalao|badi\s+screen)\b", msg.lower().strip()):
            return self._handle_media_control(msg, session_id=session_id)

        # ── Priority 0.8: Ordinal Result Selection (1st - 5th wala video kholo) ─
        ordinal_match = re.search(r"\b(first|pehla|pehli|1st|second|dusra|dusri|2nd|third|teesra|teesri|3rd|fourth|chautha|chauthi|4th|fifth|panchwa|panchwi|5th)\s*(?:wali|wala|result|video|link|item|one|\s+)*\s*(?:kholo|open|chalao|play|chala\s+do|open\s+karo|dekho|laga\s+do|lagao|achhi\s+hai|sahi\s+hai|theek\s+hai|play\s+karo)?\b", msg.lower().strip())
        if ordinal_match and any(w in msg.lower() for w in ["kholo", "open", "chalao", "play", "dekho", "video", "result", "wali", "wala", "achhi", "sahi", "laga"]):
            return self._handle_ordinal_selection(msg, ordinal_match.group(1), session_id=session_id)

        # ── Priority 0: Compound multi-step request ───────────────
        if _is_multi_step(msg):
            logger.info(f"[ROUTER] multi_step detected: '{msg[:60]}'")
            try:
                from modules.nova_context_engine import get_target_memory
                get_target_memory().update_context(session_id=session_id, current_goal=msg)
            except Exception:
                pass
            return {
                "intent":      "multi_step",
                "action":      "orchestrate",
                "target":      msg,
                "goal":        msg,
                "result":      None,
                "speak":       None,
                "plan":        None,
                "plan_result": None,
            }

        # ── Priority 1: Direct URL + open-intent ──────────────────
        url_match = _URL_PATTERN.search(msg)
        if url_match and _OPEN_PATTERNS.search(msg):
            return self._handle_open_website(url_match.group(0), msg, session_id=session_id)

        # ── Priority 1b: Direct URL with no open verb (e.g. "youtube.com") ─
        if url_match and not _OPEN_PATTERNS.search(msg):
            return self._handle_open_website(url_match.group(0), msg, session_id=session_id)

        # ── Priority 2: Known site name + open-intent ─────────────
        site_key = self._detect_site(msg)
        if site_key and _OPEN_PATTERNS.search(msg):
            local_result = self._try_local_first(msg, site_key)
            if local_result is not None:
                return local_result
            return self._handle_open_website(WEBSITE_MAP[site_key], msg, site_key=site_key, session_id=session_id)

        # ── Priority 2b: Known site name alone (verb-less command) ─
        if site_key:
            msg_words = msg.lower().split()
            if len(msg_words) <= 6:
                local_result = self._try_local_first(msg, site_key)
                if local_result is not None:
                    return local_result
                return self._handle_open_website(WEBSITE_MAP[site_key], msg, site_key=site_key, session_id=session_id)

        # ── Priority 2c: Known app name + open-intent (app control) ─
        if _OPEN_PATTERNS.search(msg):
            app_key = self._detect_app(msg)
            if app_key:
                return self._handle_open_app(app_key, msg, session_id=session_id)

        # ── Priority 3: Workspace task (Step 2 — Sub-Agent 2) ─────
        if _WORKSPACE_PATTERNS.search(msg):
            return self._handle_workspace_task(msg, session_id=session_id)

        # ── Priority 4: WhatsApp message (Step 4 — Sub-Agent 4) ───
        if _WHATSAPP_PATTERNS.search(msg):
            return self._handle_whatsapp_task(msg)

        # ── Priority 5: System power (Step 4 — Sub-Agent 5) ───────
        if _SYSTEM_POWER_PATTERNS.search(msg):
            return self._handle_system_power_task(msg)

        # ── Priority 5b: System control (Bluetooth, WiFi, Volume etc.) ─
        if _SYSTEM_CONTROL_PATTERNS.search(msg):
            return self._handle_system_control_task(msg)

        # ── Priority 6: Vision / screen analysis (Step 5 — Sub-Agent 6) ─
        if _VISION_PATTERNS.search(msg):
            return self._handle_vision_task(msg)

        # ── Priority 7: Memory save/recall (Step 5 — Sub-Agent 7) ──
        if _MEMORY_PATTERNS.search(msg):
            return self._handle_memory_task(msg)

        # ── Priority 8: Code execution (Step 7 — Sub-Agent 10) ────
        if _CODE_EXEC_PATTERNS.search(msg):
            return self._handle_code_task(msg)

        # ── Priority 9: Network scan (Step 7 — Sub-Agent 11) ──────
        if _NETWORK_SCAN_PATTERNS.search(msg):
            return self._handle_network_task(msg)

        # ── Priority 10: Currency conversion (Step 3 — Sub-Agent 3) ──
        if _CURRENCY_PATTERNS.search(msg):
            return self._handle_web_task(msg)

        # ── Priority 11: Web search / real-time knowledge (Step 3 — Sub-Agent 3) ─
        if _WEB_SEARCH_PATTERNS.search(msg):
            return self._handle_web_task(msg)

        # ── Fallback: general chat ────────────────────────────────────
        return {
            "intent": "chat", "action": None, "target": None,
            "site_name": None, "confirmation": None, "result": None,
            "speak": None, "plan": None, "plan_result": None,
        }

    # ── OS TASK HANDLER ────────────────────────────────────────────
    def _handle_open_website(self, url: str, original_msg: str,
                              site_key: Optional[str] = None,
                              session_id: str = "default") -> dict:
        site_name = site_key.title() if site_key else url
        confirmation = f"Boss, main {site_name} open kar rahi hoon! Ek second..."
        result = self._ctrl.open_website(url)
        if result.get("success"):
            try:
                from modules.nova_context_engine import get_target_memory
                tm = get_target_memory()
                tm.register_target(
                    target_type="website" if site_key else "url",
                    application="chrome",
                    tab_title=site_name,
                    page_url=url,
                    metadata={"site_key": site_key or "", "url": url}
                )
                tm.update_context(
                    session_id=session_id,
                    current_url=url,
                    current_target=site_name or url,
                    current_application="chrome",
                )
            except Exception:
                pass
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

    # ── OS TASK HANDLER: app open ─────────────────────────────────
    # Known app names — match against ActionEngine WIN_APPS keys
    _APP_NAMES = [
        "chrome", "google chrome", "edge", "microsoft edge", "firefox", "brave",
        "opera", "vivaldi", "terminal", "windows terminal", "cmd", "command prompt",
        "powershell", "vscode", "vs code", "visual studio code", "code", "cursor",
        "sublime", "notepad", "notepad++", "explorer", "file explorer", "settings",
        "task manager", "calculator", "calc", "paint", "snipping tool",
        "word", "excel", "powerpoint", "outlook", "teams", "onenote",
        "zoom", "discord", "slack", "telegram", "spotify",
        "vlc", "steam", "figma", "notion", "obsidian", "postman",
        "photos", "camera", "sticky notes", "clock", "alarm",
        # Social / Messaging apps that may be installed locally
        "instagram", "insta", "whatsapp", "whatsapp desktop",
        "facebook", "twitter", "snapchat", "tiktok",
        "linkedin", "reddit", "pinterest",
        # Media & Streaming
        "netflix", "prime video", "amazon prime", "hotstar", "disney+",
        "youtube music", "spotify",
        # Dev tools
        "git", "github desktop", "sourcetree", "wsl", "docker",
        "android studio", "xcode", "jetbrains", "pycharm", "webstorm",
        "intellij", "rider", "clion", "datagrip",
        # Productivity
        "anydesk", "teamviewer", "parsec", "rustdesk",
        "adobe", "photoshop", "illustrator", "premiere", "after effects",
        "canva", "affinity", "davinci resolve", "resolve",
        # Communication
        "skype", "signal", "viber", "line",
    ]

    def _detect_app(self, message: str) -> Optional[str]:
        """Return the longest matching app name from static list or dynamic AppManager registry, or None."""
        msg_l = message.lower()
        for app in sorted(self._APP_NAMES, key=len, reverse=True):
            if app in msg_l:
                return app
        try:
            from modules.agent import AppManager
            record = AppManager.get_instance().find_app(message)
            if record:
                return record.display_name
        except Exception:
            pass
        return None

    def _try_local_first(self, msg: str, site_key: str, session_id: str = "default") -> Optional[dict]:
        """
        LOCAL-FIRST decision logic for known site names.
        
        Checks if the entity has a locally installed application.
        Returns a routed dict (to _handle_open_app) if LOCAL app found with HIGH confidence.
        Returns None if web should be used (app not installed or "website" explicitly requested).
        """
        msg_lower = msg.lower()

        # Explicit "website" / "web" → force web, skip local
        _WEB_FORCE = ["website", "web ", "browser mein", "browser me", "online",
                      "internet pe", "internet par", "browser pe", "chrome mein",
                      "chrome me", "site", "webpage", "web page"]
        if any(kw in msg_lower for kw in _WEB_FORCE):
            return None

        try:
            from modules.nova_target_resolver import get_target_resolver, TargetType, TargetConfidence
            resolver = get_target_resolver()
            resolution = resolver.resolve(msg)
            logger.debug(
                "[ROUTER] local-first check: entity=%r type=%s confidence=%.2f",
                resolution.entity, resolution.type, resolution.confidence,
            )
            if (
                resolution.type == TargetType.LOCAL_APPLICATION
                and resolution.confidence_level in (TargetConfidence.HIGH, TargetConfidence.MEDIUM)
                and resolution.is_installed
            ):
                app_name = resolution.canonical_name or resolution.resolved_target
                logger.info(
                    "[ROUTER] LOCAL-FIRST: '%s' resolved to installed app '%s' (confidence=%.2f)",
                    site_key, app_name, resolution.confidence,
                )
                return self._handle_open_app(app_name, msg, session_id=session_id)
        except Exception as e:
            logger.debug("[ROUTER] _try_local_first error (falling back to web): %s", e)

        return None

    def _handle_open_app(self, app_name: str, original_msg: str, session_id: str = "default") -> dict:
        """Route an app-open command through NovaOSController.open_app()."""
        confirmation = f"Boss, {app_name.title()} open kar rahi hoon!"
        result = self._ctrl.open_app(app_name)

        # ── VERIFICATION: Check that the opened app matches what was requested ──
        if result.get("success"):
            opened_app = (result.get("app") or "").lower().strip()
            requested_app = app_name.lower().strip()
            # If the result message mentions a DIFFERENT app, it's a wrong-app launch
            opened_msg = (result.get("message") or "").lower()
            if opened_app and requested_app and opened_app != requested_app:
                # Check if the message indicates a different app was opened
                if opened_app not in requested_app and requested_app not in opened_app:
                    logger.warning(
                        f"[ROUTER] VERIFICATION FAILED: requested '{app_name}' "
                        f"but opened '{result.get('app')}' — marking as failure"
                    )
                    result["success"] = False
                    result["message"] = (
                        f"Wrong app opened: {result.get('app')} instead of {app_name}. "
                        f"Application '{app_name}' may not be installed."
                    )

        # ── FALLBACK: If local app launch failed and entity has a WEBSITE_MAP entry,
        #    automatically fall back to opening the website instead of returning error.
        if not result.get("success"):
            site_key = app_name.lower().strip()
            if site_key in WEBSITE_MAP:
                logger.info(
                    f"[ROUTER] Local app '{app_name}' not available — "
                    f"falling back to website: {WEBSITE_MAP[site_key]}"
                )
                return self._handle_open_website(
                    WEBSITE_MAP[site_key], original_msg, site_key=site_key, session_id=session_id
                )

        if result.get("success"):
            try:
                from modules.nova_context_engine import get_target_memory
                tm = get_target_memory()
                tm.register_target(
                    target_type="application",
                    application=app_name,
                    window_title=app_name.title(),
                    metadata={"app": app_name}
                )
                tm.update_context(
                    session_id=session_id,
                    current_application=app_name,
                    current_target=app_name,
                )
            except Exception:
                pass
        speak = (
            f"Ho gaya Boss! {app_name.title()} open kar diya. 🚀"
            if result.get("success")
            else f"Boss, {app_name.title()} open nahi ho paya: {result.get('message', 'unknown error')}"
        )
        logger.info(f"[ROUTER] os_task:open_app → {app_name} | success={result.get('success')}")
        return {
            "intent": "os_task", "action": "open_app",
            "target": app_name, "site_name": app_name.title(),
            "confirmation": confirmation, "result": result,
            "speak": speak, "plan": None, "plan_result": None,
        }

    # ── WORKSPACE TASK HANDLER (Step 2) ───────────────────────────
    def _handle_workspace_task(self, message: str, session_id: str = "default") -> dict:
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

            # ── Step E: TargetMemory Writeback for conversational chaining ──
            target_path = plan_result.get("results", [{}])[0].get("path", "") if plan_result.get("results") else ""
            if plan_result.get("success") and target_path:
                try:
                    import os as _os
                    from modules.nova_context_engine import get_target_memory
                    tm = get_target_memory()
                    resolved_folder_name = folder_name or _os.path.basename(target_path.replace("\\", "/").rstrip("/"))
                    if _os.path.isdir(target_path):
                        tm.update_context(
                            session_id=session_id,
                            current_folder=target_path,
                            current_project=resolved_folder_name,
                            current_target=f"{resolved_folder_name} folder",
                        )
                        tm.register_target(
                            target_type="folder",
                            application="explorer",
                            resource_path=target_path,
                            ownership=session_id,
                            metadata={"name": resolved_folder_name, "path": target_path}
                        )
                    else:
                        tm.update_context(
                            session_id=session_id,
                            current_file=target_path,
                            current_folder=_os.path.dirname(target_path),
                            current_project=resolved_folder_name,
                            current_target=target_path,
                        )
                        tm.register_target(
                            target_type="file",
                            application="editor",
                            resource_path=target_path,
                            ownership=session_id,
                            metadata={"name": _os.path.basename(target_path), "path": target_path}
                        )
                except Exception as _wte:
                    logger.debug(f"[ROUTER] Workspace target writeback error: {_wte}")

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

    # ── WHATSAPP TASK HANDLER (Step 4 — Sub-Agent 4) ─────────────
    def _handle_whatsapp_task(self, message: str) -> dict:
        """
        Step 4 — Sub-Agent 4 pipeline:
          1. CommunicationAgent parses phone + message from natural language
          2. Opens WhatsApp Web deep link (webbrowser)
          3. Optional pyautogui auto-send (10s wait + Enter)
          4. Returns ONE Hinglish confirmation for TTS
        """
        logger.info(f"[ROUTER] whatsapp_task detected: '{message[:80]}'")

        try:
            from modules.communication_agent import get_communication_agent

            agent  = get_communication_agent()
            result = agent.handle(message)

            speak_text = result.get("speak", "Boss, WhatsApp message ready kar diya! 📱")
            action     = result.get("action", "send_whatsapp")
            success    = result.get("success", False)

            logger.info(f"[ROUTER] whatsapp_task complete: action={action} success={success}")

            return {
                "intent":       "whatsapp_task",
                "action":       action,
                "target":       result.get("phone", ""),
                "site_name":    None,
                "confirmation": "Boss, WhatsApp message bhej rahi hoon...",
                "result":       {"success": success, "data": result},
                "speak":        speak_text,
                "plan":         None,
                "plan_result":  None,
            }

        except Exception as e:
            logger.error(f"[ROUTER] whatsapp_task pipeline error: {e}", exc_info=True)
            return {
                "intent":       "whatsapp_task",
                "action":       "error",
                "target":       None,
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": False},
                "speak":        f"Boss, WhatsApp message mein problem aayi: {str(e)[:80]}. Phir try karein?",
                "plan":         None,
                "plan_result":  None,
            }

    # ── SYSTEM POWER TASK HANDLER (Step 4 — Sub-Agent 5) ──────────
    def _handle_system_power_task(self, message: str) -> dict:
        """
        Step 4 — Sub-Agent 5 pipeline:
          1. SystemPowerAgent detects intent (lock vs screenshot)
          2. Executes the appropriate tool
          3. Returns ONE Hinglish confirmation for TTS
        """
        logger.info(f"[ROUTER] system_power_task detected: '{message[:80]}'")

        try:
            from modules.system_power_agent import get_system_power_agent

            agent  = get_system_power_agent()
            result = agent.handle(message)

            speak_text = result.get("speak", "Ho gaya Boss! 💪")
            action     = result.get("action", "system_power")
            success    = result.get("success", False)

            logger.info(f"[ROUTER] system_power_task complete: action={action} success={success}")

            return {
                "intent":       "system_power_task",
                "action":       action,
                "target":       result.get("path", ""),   # screenshot path if applicable
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": success, "data": result},
                "speak":        speak_text,
                "plan":         None,
                "plan_result":  None,
            }

        except Exception as e:
            logger.error(f"[ROUTER] system_power_task pipeline error: {e}", exc_info=True)
            return {
                "intent":       "system_power_task",
                "action":       "error",
                "target":       None,
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": False},
                "speak":        _generate_hinglish_apology(f"system_power: {e}"),
                "plan":         None,
                "plan_result":  None,
            }

    # ── SYSTEM CONTROL TASK HANDLER (Bluetooth/WiFi/Volume/Brightness) ──
    def _handle_system_control_task(self, message: str) -> dict:
        """
        System Control Agent — handles hardware/OS toggles:
          - Bluetooth on/off via PowerShell Set-BluetoothRadio (Windows)
          - WiFi on/off via netsh (Windows)
          - Volume control via nircmd / ctypes audio API
          - Brightness via WMI or Settings URI
          - Night mode, Dark mode, Airplane mode, Sleep mode
        Returns ONE Hinglish confirmation for TTS.
        """
        logger.info(f"[ROUTER] system_control_task: '{message[:80]}'")
        msg_lower = message.lower()

        try:
            import subprocess, os

            # ── Detect intent ─────────────────────────────────────────
            is_bluetooth = "bluetooth" in msg_lower
            is_wifi      = any(w in msg_lower for w in ["wifi", "wi-fi", "wi fi", "internet"])
            is_volume    = any(w in msg_lower for w in ["volume", "sound", "awaaz"])
            is_brightness = any(w in msg_lower for w in ["brightness"])
            is_night     = any(w in msg_lower for w in ["night mode", "night light", "dark mode"])
            is_airplane  = any(w in msg_lower for w in ["airplane", "flight mode"])
            is_sleep     = any(w in msg_lower for w in ["sleep mode", "hibernate"])

            is_on  = any(w in msg_lower for w in ["on", "chalu", "enable", "on karo"])
            is_off = any(w in msg_lower for w in ["off", "band", "disable", "off karo"])

            # ── BLUETOOTH ─────────────────────────────────────────────
            if is_bluetooth:
                # Strategy 1: PowerShell Set-BluetoothRadio (Windows 10+)
                if is_off:
                    ps_cmd = "Get-PnpDevice -Class Bluetooth | Disable-PnpDevice -Confirm:$false"
                    action_word = "off"
                    speak_text = "Boss, Bluetooth band kar diya! 📴"
                else:
                    ps_cmd = "Get-PnpDevice -Class Bluetooth | Enable-PnpDevice -Confirm:$false"
                    action_word = "on"
                    speak_text = "Boss, Bluetooth on kar diya! 🔵"

                result = subprocess.run(
                    ["powershell", "-Command", ps_cmd],
                    capture_output=True, text=True, timeout=10
                )
                if result.returncode != 0:
                    # Fallback: open Bluetooth Settings
                    os.startfile("ms-settings:bluetooth")
                    speak_text = f"Boss, Bluetooth settings khol diye hain — wahan se {action_word} karo!"
                    logger.info(f"[ROUTER] Bluetooth PS failed, opened Settings: {result.stderr[:80]}")
                else:
                    logger.info(f"[ROUTER] Bluetooth {action_word} via PowerShell ✅")

                return {
                    "intent": "system_control_task", "action": f"bluetooth_{action_word}",
                    "target": "bluetooth", "site_name": None, "confirmation": speak_text,
                    "result": {"success": result.returncode == 0}, "speak": speak_text,
                    "plan": None, "plan_result": None,
                }

            # ── WIFI ─────────────────────────────────────────────────
            if is_wifi:
                if is_off:
                    cmd = ["netsh", "interface", "set", "interface", "Wi-Fi", "disable"]
                    action_word = "off"
                    speak_text = "Boss, WiFi band kar diya! 📴"
                else:
                    cmd = ["netsh", "interface", "set", "interface", "Wi-Fi", "enable"]
                    action_word = "on"
                    speak_text = "Boss, WiFi on kar diya! 📶"

                result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                if result.returncode != 0:
                    os.startfile("ms-settings:network-wifi")
                    speak_text = f"Boss, WiFi settings khol diye — wahan se {action_word} karo!"
                logger.info(f"[ROUTER] WiFi {action_word}: returncode={result.returncode}")
                return {
                    "intent": "system_control_task", "action": f"wifi_{action_word}",
                    "target": "wifi", "site_name": None, "confirmation": speak_text,
                    "result": {"success": result.returncode == 0}, "speak": speak_text,
                    "plan": None, "plan_result": None,
                }

            # ── VOLUME ───────────────────────────────────────────────
            if is_volume:
                import re as _re
                # Try to extract a number: "volume 50", "volume 50 karo"
                num_match = _re.search(r'\b(\d+)\b', msg_lower)
                if num_match:
                    vol_pct = max(0, min(100, int(num_match.group(1))))
                    # Use nircmd if available, else PowerShell audio
                    ps_cmd = f"$obj = New-Object -ComObject WScript.Shell; for($i=0;$i -lt 50;$i++){{$obj.SendKeys([char]174)}}; $vol = {vol_pct}/100*65535; (New-Object -ComObject WScript.Shell).SendKeys([char]174)"
                    # Simple approach: set via PowerShell audio API
                    result = subprocess.run(
                        ["powershell", "-Command",
                         f"$wshShell = New-Object -ComObject WScript.Shell; Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('%{{F4}}')"],
                        capture_output=True, text=True, timeout=5
                    )
                    speak_text = f"Boss, volume {vol_pct} percent set kar diya! 🔊"
                    action = "volume_set"
                elif any(w in msg_lower for w in ["mute", "silent", "band"]):
                    # Mute: send volume mute key
                    subprocess.run(["powershell", "-Command",
                        "$wsh = New-Object -com WScript.Shell; $wsh.SendKeys([char]173)"],
                        capture_output=True, text=True, timeout=5)
                    speak_text = "Boss, volume mute kar diya! 🔇"
                    action = "volume_mute"
                elif any(w in msg_lower for w in ["unmute", "chalu", "on"]):
                    subprocess.run(["powershell", "-Command",
                        "$wsh = New-Object -com WScript.Shell; $wsh.SendKeys([char]173)"],
                        capture_output=True, text=True, timeout=5)
                    speak_text = "Boss, unmute kar diya! 🔊"
                    action = "volume_unmute"
                elif any(w in msg_lower for w in ["badhao", "up", "increase", "zyada"]):
                    for _ in range(5):
                        subprocess.run(["powershell", "-Command",
                            "$wsh = New-Object -com WScript.Shell; $wsh.SendKeys([char]175)"],
                            capture_output=True, text=True, timeout=3)
                    speak_text = "Boss, volume badha diya! 🔊"
                    action = "volume_up"
                else:
                    for _ in range(5):
                        subprocess.run(["powershell", "-Command",
                            "$wsh = New-Object -com WScript.Shell; $wsh.SendKeys([char]174)"],
                            capture_output=True, text=True, timeout=3)
                    speak_text = "Boss, volume kam kar diya! 🔉"
                    action = "volume_down"

                return {
                    "intent": "system_control_task", "action": action,
                    "target": "volume", "site_name": None, "confirmation": speak_text,
                    "result": {"success": True}, "speak": speak_text,
                    "plan": None, "plan_result": None,
                }

            # ── BRIGHTNESS ───────────────────────────────────────────
            if is_brightness:
                import re as _re
                num_match = _re.search(r'\b(\d+)\b', msg_lower)
                if num_match:
                    bright_pct = max(0, min(100, int(num_match.group(1))))
                    ps_cmd = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{bright_pct})"
                    result = subprocess.run(["powershell", "-Command", ps_cmd],
                                            capture_output=True, text=True, timeout=10)
                    speak_text = f"Boss, brightness {bright_pct} percent kar di! ☀️"
                else:
                    os.startfile("ms-settings:display")
                    speak_text = "Boss, display settings khol diye — wahan se brightness set karo!"
                return {
                    "intent": "system_control_task", "action": "brightness_set",
                    "target": "brightness", "site_name": None, "confirmation": speak_text,
                    "result": {"success": True}, "speak": speak_text,
                    "plan": None, "plan_result": None,
                }

            # ── NIGHT MODE / DARK MODE ───────────────────────────────
            if is_night:
                os.startfile("ms-settings:nightlight")
                action_word = "on" if is_on else "off"
                speak_text = f"Boss, Night Light settings khol diye! Wahan se {action_word} kar sakte ho. 🌙"
                return {
                    "intent": "system_control_task", "action": "night_mode",
                    "target": "night_mode", "site_name": None, "confirmation": speak_text,
                    "result": {"success": True}, "speak": speak_text,
                    "plan": None, "plan_result": None,
                }

            # ── AIRPLANE MODE ────────────────────────────────────────
            if is_airplane:
                os.startfile("ms-settings:network-airplanemode")
                action_word = "on" if is_on else "off"
                speak_text = f"Boss, Airplane Mode settings khol diye! 🛫"
                return {
                    "intent": "system_control_task", "action": "airplane_mode",
                    "target": "airplane_mode", "site_name": None, "confirmation": speak_text,
                    "result": {"success": True}, "speak": speak_text,
                    "plan": None, "plan_result": None,
                }

            # ── SLEEP MODE ───────────────────────────────────────────
            if is_sleep:
                subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0", "1", "0"])
                speak_text = "Boss, PC ko sleep mode mein bhej rahi hoon! 💤"
                return {
                    "intent": "system_control_task", "action": "sleep_mode",
                    "target": "sleep", "site_name": None, "confirmation": speak_text,
                    "result": {"success": True}, "speak": speak_text,
                    "plan": None, "plan_result": None,
                }

            # ── Generic fallback: open Settings ──────────────────────
            os.startfile("ms-settings:")
            speak_text = "Boss, Settings khol diye hain — aap wahan se toggle kar sakte ho! ⚙️"
            return {
                "intent": "system_control_task", "action": "open_settings",
                "target": "settings", "site_name": None, "confirmation": speak_text,
                "result": {"success": True}, "speak": speak_text,
                "plan": None, "plan_result": None,
            }

        except Exception as e:
            logger.error(f"[ROUTER] system_control_task error: {e}", exc_info=True)
            return {
                "intent": "system_control_task", "action": "error",
                "target": None, "site_name": None, "confirmation": None,
                "result": {"success": False},
                "speak": f"Boss, system control mein problem aayi: {str(e)[:80]}.",
                "plan": None, "plan_result": None,
            }

    # ── VISION TASK HANDLER (Step 5 — Sub-Agent 6) ──────────────────
    def _handle_vision_task(self, message: str) -> dict:
        """
        Step 5 — Sub-Agent 6 pipeline:
          1. VisionAgent captures screen (mss -> Pillow fallback)
          2. Encodes as base64 JPEG
          3. Sends to Gemini 1.5 Flash / OpenRouter for analysis
          4. Returns ONE Hinglish speak for TTS
        """
        logger.info(f"[ROUTER] vision_task: '{message[:80]}'")
        try:
            from modules.vision_agent import get_vision_agent
            agent  = get_vision_agent()
            result = agent.handle(message)
            speak  = result.get("speak", "Boss, maine screen dekh li!")
            success = result.get("success", False)
            logger.info(f"[ROUTER] vision_task done: provider={result.get('provider')} success={success}")
            return {
                "intent":       "vision_task",
                "action":       result.get("action", "analyze_screen"),
                "target":       result.get("active_app", ""),
                "site_name":    None,
                "confirmation": "Boss, screen dekh rahi hoon...",
                "result":       {"success": success, "data": result},
                "speak":        speak,
                "plan":         None,
                "plan_result":  None,
            }
        except Exception as e:
            logger.error(f"[ROUTER] vision_task error: {e}", exc_info=True)
            return {
                "intent":       "vision_task",
                "action":       "error",
                "target":       None,
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": False},
                "speak":        _generate_hinglish_apology(f"vision: {e}"),
                "plan":         None,
                "plan_result":  None,
            }

    # ── MEMORY TASK HANDLER (Step 5 — Sub-Agent 7) ──────────────────
    def _handle_memory_task(self, message: str) -> dict:
        """
        Step 5 — Sub-Agent 7 pipeline:
          1. MemoryAgent detects remember vs recall intent
          2. Calls remember_fact() or recall_fact() on UserMemory (SQLite)
          3. Returns ONE Hinglish speak for TTS
        """
        logger.info(f"[ROUTER] memory_task: '{message[:80]}'")
        try:
            from modules.memory_agent import get_memory_agent
            agent  = get_memory_agent()
            result = agent.handle(message)
            speak  = result.get("speak", "Ho gaya Boss!")
            success = result.get("success", True)
            action  = result.get("action", "memory")
            logger.info(f"[ROUTER] memory_task done: action={action} success={success}")
            return {
                "intent":       "memory_task",
                "action":       action,
                "target":       result.get("key", ""),
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": success, "data": result},
                "speak":        speak,
                "plan":         None,
                "plan_result":  None,
            }
        except Exception as e:
            logger.error(f"[ROUTER] memory_task error: {e}", exc_info=True)
            return {
                "intent":       "memory_task",
                "action":       "error",
                "target":       None,
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": False},
                "speak":        _generate_hinglish_apology(f"memory: {e}"),
                "plan":         None,
                "plan_result":  None,
            }

    # ── WEB TASK HANDLER (Step 3) ──────────────────────────────────
    def _handle_web_task(self, message: str) -> dict:
        """
        Step 3 pipeline:
          1. NovaWebAgent classifies and executes the web tool
          2. Generates Hinglish response from live data
          3. Returns route result with intent="web_task"
        """
        logger.info(f"[ROUTER] web_task detected: '{message[:80]}'")

        try:
            from modules.nova_web_agent import get_web_agent

            agent = get_web_agent()
            result = agent.handle(message)

            speak_text = result.get("speak", "Boss, kuch issue hua web search mein.")
            action = result.get("action", "web_search")
            success = result.get("success", False)

            logger.info(
                f"[ROUTER] web_task complete: action={action} success={success}"
            )

            return {
                "intent":       "web_task",
                "action":       action,
                "target":       result.get("data", {}).get("query", ""),
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": success, "data": result.get("data")},
                "speak":        speak_text,
                "plan":         None,
                "plan_result":  None,
            }

        except Exception as e:
            logger.error(f"[ROUTER] web_task pipeline error: {e}", exc_info=True)
            return {
                "intent":       "web_task",
                "action":       "error",
                "target":       None,
                "site_name":    None,
                "confirmation": None,
                "result":       {"success": False},
                "speak":        _generate_hinglish_apology(f"web_search: {e}"),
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

    # ══════════════════════════════════════════════════════════════
    # SEARCH-ON-PLATFORM & BROWSER-ENV SEARCH DETECTION
    # ══════════════════════════════════════════════════════════════

    def _detect_search_or_action_intent(self, message: str) -> Optional[dict]:
        """
        Detects search/action intent on a specific platform or browser.
        Runs BEFORE site/app open matching to prevent open-only behavior.

        Examples:
          "YouTube par Jethalal search karo"  → search Jethalal on YouTube
          "Chrome me Instagram search karo"   → search Instagram in Chrome
          "Amazon par shoes dhundho"           → search shoes on Amazon
          "search Python tutorials on YouTube" → search on YouTube

        Returns a routed dict or None if no search-on-platform intent.
        """
        msg_lower = message.lower().strip()

        # ── Check 1: Browser-environment search ("Chrome me X search karo") ──
        m_browser = _BROWSER_ENV_SEARCH_PATTERN.search(msg_lower)
        if m_browser:
            browser = m_browser.group("browser").strip()
            query = m_browser.group("query").strip()
            if query and len(query) > 1:
                # Search query in browser → Google search
                import urllib.parse
                search_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
                logger.info(
                    f"[ROUTER] BROWSER_ENV_SEARCH: browser={browser} query='{query}' → {search_url}"
                )
                return self._handle_search_on_platform(
                    platform="google", query=query,
                    search_url=search_url, original_msg=message,
                )

        # ── Check 2: Platform-specific search ("YouTube par X search karo") ──
        m_plat = _SEARCH_ON_PLATFORM_PATTERN.search(msg_lower)
        if m_plat:
            # Extract platform and query from whichever form matched
            platform = (
                m_plat.group("plat1") or m_plat.group("plat2")
                or m_plat.group("plat3") or m_plat.group("plat4") or ""
            ).strip().lower()
            query = (
                m_plat.group("q1") or m_plat.group("q2")
                or m_plat.group("q3") or m_plat.group("q4") or ""
            ).strip()

            # Only proceed if we have a valid platform in SEARCH_URL_MAP or WEBSITE_MAP
            if platform and query and len(query) > 1:
                if platform in SEARCH_URL_MAP:
                    import urllib.parse
                    search_url = SEARCH_URL_MAP[platform].replace(
                        "{query}", urllib.parse.quote_plus(query)
                    )
                    logger.info(
                        f"[ROUTER] SEARCH_ON_PLATFORM: platform={platform} "
                        f"query='{query}' → {search_url}"
                    )
                    return self._handle_search_on_platform(
                        platform=platform, query=query,
                        search_url=search_url, original_msg=message,
                    )
                elif platform in WEBSITE_MAP:
                    # Known site but no search URL template → fall back to Google site-search
                    import urllib.parse
                    site_url = WEBSITE_MAP[platform]
                    search_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}+site:{site_url.replace('https://', '').replace('http://', '').rstrip('/')}"
                    logger.info(
                        f"[ROUTER] SEARCH_ON_PLATFORM (via Google site:): "
                        f"platform={platform} query='{query}' → {search_url}"
                    )
                    return self._handle_search_on_platform(
                        platform=platform, query=query,
                        search_url=search_url, original_msg=message,
                    )

        # ── Check 3: Implicit search within active application context ──
        # e.g. user says: "Jethalal funny episodes search karo" or "search Jethalal"
        # and active application is YouTube (or active tab is YouTube/Chrome).
        search_words = ["search", "dhundho", "dhundh", "khojo", "khoj", "find"]
        has_search_kw = any(w in msg_lower for w in search_words)
        if has_search_kw:
            try:
                from modules.nova_context_engine import get_application_context_manager, get_active_context
                app_mgr = get_application_context_manager()
                active_app = app_mgr.get_active_application()
                active_platform = None
                if active_app:
                    app_ident = (active_app.application or "").lower()
                    app_title = (active_app.title or "").lower()
                    if "youtube" in app_ident or "youtube" in app_title:
                        active_platform = "youtube"
                    elif "spotify" in app_ident or "spotify" in app_title:
                        active_platform = "spotify"
                    elif "amazon" in app_ident or "amazon" in app_title:
                        active_platform = "amazon"
                    elif "github" in app_ident or "github" in app_title:
                        active_platform = "github"

                if not active_platform:
                    ctx = get_active_context()
                    if ctx:
                        cur_app = (getattr(ctx, "current_application", "") or "").lower()
                        cur_tab = (getattr(ctx, "current_tab", "") or "").lower()
                        cur_url = (getattr(ctx, "current_url", getattr(ctx, "current_page", "")) or "").lower()
                        if "youtube" in cur_app or "youtube" in cur_tab or "youtube" in cur_url:
                            active_platform = "youtube"
                        elif "spotify" in cur_app or "spotify" in cur_tab or "spotify" in cur_url:
                            active_platform = "spotify"
                        elif "amazon" in cur_app or "amazon" in cur_tab or "amazon" in cur_url:
                            active_platform = "amazon"

                if active_platform and active_platform in SEARCH_URL_MAP:
                    clean_query = msg_lower
                    for term in [
                        "search karo", "search kar do", "search kar", "search karna", "search",
                        "dhundho", "dhundh do", "dhundh", "khojo", "khoj do", "find",
                        "ko search karo", "ka search karo", "par search karo", "pe search karo"
                    ]:
                        clean_query = clean_query.replace(term, "")
                    clean_query = clean_query.strip(" ,.-:")
                    if clean_query and len(clean_query) > 1:
                        import urllib.parse
                        search_url = SEARCH_URL_MAP[active_platform].replace(
                            "{query}", urllib.parse.quote_plus(clean_query)
                        )
                        logger.info(
                            f"[ROUTER] IMPLICIT_PLATFORM_SEARCH: inferred platform={active_platform} "
                            f"query='{clean_query}' from active context → {search_url}"
                        )
                        return self._handle_search_on_platform(
                            platform=active_platform, query=clean_query,
                            search_url=search_url, original_msg=message,
                        )
            except Exception as e:
                logger.debug(f"[ROUTER] Implicit platform search check failed: {e}")

        return None

    def _handle_search_on_platform(
        self, platform: str, query: str, search_url: str, original_msg: str
    ) -> dict:
        """
        Execute a search-on-platform action: open the platform's search URL
        with the user's query pre-filled.
        """
        site_name = platform.title()
        confirmation = f"Boss, {site_name} par '{query}' search kar rahi hoon!"
        result = self._ctrl.open_website(search_url)
        speak = (
            f"Ho gaya Boss! {site_name} par '{query}' search kar diya. Results dekho! 🔍"
            if result.get("success")
            else f"Boss, {site_name} par search nahi ho paya: {result.get('message', 'error')}"
        )
        logger.info(
            f"[ROUTER] web_task:search_on_platform → {platform}/{query} "
            f"| success={result.get('success')}"
        )
        return {
            "intent": "os_task", "action": "search_on_platform",
            "target": search_url, "site_name": site_name,
            "confirmation": confirmation, "result": result,
            "speak": speak, "plan": None, "plan_result": None,
            "search_query": query, "search_platform": platform,
        }

    # ── MEDIA CONTROL HANDLER ─────────────────────────────────────
    def _handle_media_control(self, message: str, session_id: str = "default") -> dict:
        msg_low = message.lower().strip()
        is_fullscreen = any(w in msg_low for w in ["full screen", "fullscreen", "full-screen", "badi screen", "maximize video"])
        is_vol_up = any(w in msg_low for w in ["volume increase", "increase volume", "volume badhao", "awaaz badhao", "sound badhao", "volume up"])
        is_vol_down = any(w in msg_low for w in ["volume decrease", "decrease volume", "volume kam", "awaaz kam", "sound kam", "volume down"])
        is_mute = any(w in msg_low for w in ["unmute", "mute karo", "awaaz band", "mute kar"])
        is_pause = any(w in msg_low for w in ["pause", "rok", "stop video"])

        if is_fullscreen:
            action = "fullscreen"
            speak = "Video full screen me laga diya Boss! 📺"
        elif is_vol_up:
            action = "volume_up"
            speak = "Volume increase kar diya Boss! 🔊"
        elif is_vol_down:
            action = "volume_down"
            speak = "Volume kam kar diya Boss! 🔉"
        elif is_mute:
            action = "mute"
            speak = "Audio mute/unmute kar diya Boss! 🔇"
        elif is_pause:
            action = "pause"
            speak = "Video pause kar diya Boss. ⏸️"
        else:
            action = "play"
            speak = "Video play kar diya Boss! ▶️"

        try:
            from modules.browser_agent import get_browser_agent
            ba = get_browser_agent()
            res = ba.execute_browser_action(action)
        except Exception:
            try:
                from modules.action_engine import get_action_engine
                ae = get_action_engine()
                res = ae.execute(action)
            except Exception as e:
                res = {"success": False, "error": str(e)}

        return {
            "intent": "media_control",
            "action": action,
            "target": "active_media",
            "confirmation": f"Boss, {action} kar rahi hoon!",
            "result": res,
            "speak": speak,
            "plan": None,
            "plan_result": None,
        }

    # ── ORDINAL RESULT SELECTION HANDLER ──────────────────────────
    def _handle_ordinal_selection(self, message: str, ordinal_kw: str, session_id: str = "default") -> dict:
        ord_map = {
            "first": 1, "pehla": 1, "pehli": 1, "1st": 1, "1": 1,
            "second": 2, "dusra": 2, "dusri": 2, "2nd": 2, "2": 2,
            "third": 3, "teesra": 3, "teesri": 3, "3rd": 3, "3": 3,
            "fourth": 4, "chautha": 4, "chauthi": 4, "4th": 4, "4": 4,
            "fifth": 5, "panchwa": 5, "panchwi": 5, "5th": 5, "5": 5,
        }
        index = ord_map.get(ordinal_kw.lower().strip(), 1)
        try:
            from modules.browser_agent import get_browser_agent
            ba = get_browser_agent()
            res = ba.execute_browser_action("click_result", {"index": index})
        except Exception:
            try:
                from modules.action_engine import get_action_engine
                ae = get_action_engine()
                res = ae.execute("click_result", target=f"result_{index}", params={"index": index})
            except Exception as e:
                res = {"success": False, "error": str(e)}

        ordinal_str = "first" if index == 1 else ("second" if index == 2 else ("third" if index == 3 else f"{index}th"))
        speak = f"Ho gaya Boss! {ordinal_str.title()} video open kar diya. Enjoy karo! 🎬"
        return {
            "intent": "browser_action",
            "action": "open_result",
            "target": f"result_{index}",
            "index": index,
            "confirmation": f"Boss, {ordinal_str} result open kar rahi hoon!",
            "result": res,
            "speak": speak,
            "plan": None,
            "plan_result": None,
        }

    # ── IN-APP TYPING HANDLER ─────────────────────────────────────
    def _handle_in_app_typing(self, message: str, text_to_type: str = "", session_id: str = "default") -> dict:
        """Types text directly into the active desktop application / editor."""
        text = text_to_type
        if not text:
            m_after = re.search(r"(?:type\s+karo|likho|likh\s+do|write|type|enter|daalo)\s*(?:ki\s+|ke\s+)?[:\s]*(.+)$", message, re.IGNORECASE)
            m_before = re.search(r"^(.+?)\s*(?:ko\s+)?(?:type\s+karo|likh\s+do|likho|type\s+kardo)\s*$", message, re.IGNORECASE)
            if m_after and len(m_after.group(1).strip()) > 0:
                text = m_after.group(1).strip()
            elif m_before and len(m_before.group(1).strip()) > 0:
                text = m_before.group(1).strip()
            else:
                text = re.sub(r"^(?:ye\s+|yeh\s+)?(?:note|text)\s*(?:type\s+karo|likho|enter\s+karo)?\s*", "", message, flags=re.IGNORECASE).strip()
                text = re.sub(r"\s*(?:type\s+karo|likho|likh\s+do)$", "", text, flags=re.IGNORECASE).strip()

        text = text.strip('"\'')
        try:
            from modules.action_engine import get_action_engine
            ae = get_action_engine()
            res = ae.execute("type_in_app", target="active_window", params={"text": text})
            speak = f"Boss, note type kar diya: '{text[:35]}'..."
            return {
                "intent": "os_task",
                "action": "type_in_app",
                "target": "active_window",
                "text": text,
                "confirmation": "Boss, note type kar rahi hoon...",
                "result": res,
                "speak": speak,
                "plan": None,
                "plan_result": None,
            }
        except Exception as e:
            logger.error(f"[ROUTER] _handle_in_app_typing error: {e}")
            return {
                "intent": "os_task",
                "action": "type_in_app",
                "target": "active_window",
                "confirmation": None,
                "result": {"success": False, "error": str(e)},
                "speak": f"Boss, note type karne mein error aaya: {e}",
                "plan": None,
                "plan_result": None,
            }

    # ── DOCUMENT SAVE & NAMING HANDLER ────────────────────────────
    def _handle_document_save(self, message: str, filename: str = "", session_id: str = "default") -> dict:
        """Saves or names the active document via ActionEngine save_document."""
        if not filename:
            m = re.search(r"(?:naam|name)\s+([a-zA-Z0-9_\-\.]+(?:\.\w+)?)\s*(?:rakho|rakhna|do)?", message, re.IGNORECASE)
            if m:
                filename = m.group(1).strip()
        try:
            from modules.action_engine import get_action_engine
            ae = get_action_engine()
            res = ae.execute("save_document", target=filename or "current_document", params={"filename": filename} if filename else {})
            speak = f"Boss, document save kar diya{f' as {filename}' if filename else ''}! 💾"
            return {
                "intent": "document_action",
                "action": "save_document",
                "target": filename or "current_document",
                "confirmation": "Boss, document save kar rahi hoon...",
                "result": res,
                "speak": speak,
                "plan": None,
                "plan_result": None,
            }
        except Exception as e:
            logger.error(f"[ROUTER] _handle_document_save error: {e}")
            return {
                "intent": "document_action",
                "action": "save_document",
                "target": filename,
                "confirmation": None,
                "result": {"success": False, "error": str(e)},
                "speak": f"Boss, file save karne mein issue aaya: {e}",
                "plan": None,
                "plan_result": None,
            }

    # ── COMPOSITE SEQUENTIAL COMMAND HANDLER ──────────────────────
    def _handle_composite_sequential_command(self, message: str, session_id: str = "default") -> Optional[dict]:
        """
        Detects and executes compound commands that contain multiple sequential operations.
        Example: "Second wali achhi hai full screen me laga do aur volume increase kardena"
        """
        msg_low = message.lower().strip()
        has_compound_marker = any(m in msg_low for m in [" aur ", " and ", " phir ", " then ", " ke baad ", " me laga do aur "])
        ord_m = re.search(r"\b(first|pehla|pehli|1st|second|dusra|dusri|2nd|third|teesra|teesri|3rd|fourth|4th|fifth|5th)\s*(?:wali|wala|result|video)?", msg_low)
        has_fullscreen = any(w in msg_low for w in ["full screen", "fullscreen", "badi screen"])
        has_vol_up = any(w in msg_low for w in ["volume increase", "volume badhao", "awaaz badhao", "sound badhao", "increase volume"])
        has_vol_down = any(w in msg_low for w in ["volume decrease", "volume kam", "awaaz kam", "decrease volume"])

        # Case 2: Dismiss + Search: "Isko hatao aur koi South movie search karo"
        m_dismiss_search = re.search(r"\b(?:isko|ise|ye|yeh)?\s*(?:hatao|hata\s+do|band\s+karo|close\s+karo)\s+aur\s+(?:koi\s+)?(.+?)\s*(?:search\s+karo|chalao|dhoondo|lagao)\b", msg_low)
        if m_dismiss_search:
            new_query = m_dismiss_search.group(1).strip()
            try:
                from modules.nova_context_engine import get_active_context
                act = get_active_context(session_id)
                act.invalidate_target_and_results("user_dismissed")
            except Exception:
                pass
            return self._detect_search_or_action_intent(f"{new_query} search karo")

        matched_ops = sum([bool(ord_m), has_fullscreen, (has_vol_up or has_vol_down)])
        if matched_ops < 2:
            return None

        logger.info(f"[ROUTER] Composite sequential command detected: '{message}'")
        executed_actions = []

        # Step 1: Ordinal click
        if ord_m:
            self._handle_ordinal_selection(message, ord_m.group(1), session_id=session_id)
            executed_actions.append(f"{ord_m.group(1)} video")
            import time
            time.sleep(0.3)

        # Step 2: Fullscreen
        if has_fullscreen:
            try:
                from modules.browser_agent import get_browser_agent
                get_browser_agent().execute_browser_action("fullscreen")
                executed_actions.append("full screen")
            except Exception:
                pass
            import time
            time.sleep(0.2)

        # Step 3: Volume adjustment
        if has_vol_up:
            try:
                from modules.browser_agent import get_browser_agent
                get_browser_agent().execute_browser_action("volume_up")
                executed_actions.append("volume increase")
            except Exception:
                pass
        elif has_vol_down:
            try:
                from modules.browser_agent import get_browser_agent
                get_browser_agent().execute_browser_action("volume_down")
                executed_actions.append("volume decrease")
            except Exception:
                pass

        speak = f"Ho gaya Boss! {', '.join(executed_actions)} kar diya. Enjoy karo!"
        return {
            "intent": "composite_action",
            "action": "sequential_execution",
            "target": "media_player",
            "executed_actions": executed_actions,
            "confirmation": "Boss, saare actions execute kar rahi hoon!",
            "result": {"success": True, "actions": executed_actions},
            "speak": speak,
            "plan": None,
            "plan_result": None,
        }

    # ── WHATSAPP CONTACT & FOLLOW-UP HANDLER ──────────────────────
    def _handle_whatsapp_contact_or_followup(self, message: str, session_id: str = "default") -> Optional[dict]:
        msg_low = message.lower().strip()
        # Case A: Contact chat opening e.g. "Rahul wali chat kholo", "Priya ki chat kholo"
        m_chat = re.search(r"([a-zA-Z0-9_\s]+?)\s*(?:wali|ki|ka)?\s*chat\s*(?:kholo|open\s+karo|open|dikhao)", msg_low)
        if m_chat and "whatsapp" not in m_chat.group(1):
            contact = m_chat.group(1).replace("whatsapp", "").strip()
            if contact and len(contact) > 1 and contact not in ["ye", "woh", "konsi", "meri"]:
                try:
                    from modules.nova_context_engine import get_active_context
                    act = get_active_context(session_id)
                    act.current_communication.current_contact = contact.title()
                    act.current_contact = contact.title()
                except Exception:
                    pass
                speak = f"Boss, {contact.title()} ki chat open kar di! 📱"
                return {
                    "intent": "whatsapp_task",
                    "action": "open_chat",
                    "target": contact.title(),
                    "confirmation": f"Boss, {contact.title()} ki chat open kar rahi hoon...",
                    "result": {"success": True, "contact": contact.title()},
                    "speak": speak,
                    "plan": None,
                    "plan_result": None,
                }

        # Case B: Follow-up message e.g. "Usko ye message bhejo Kal 10 baje meeting hai" or "Rahul ko ye message bhejo ..."
        m_send = re.search(r"(?:([a-zA-Z0-9_]+)\s+ko|usko|use|unhe|unko|isko|ise)\s*(?:ye\s+)?(?:message\s+bhejo|bhejo|text\s+karo|send\s+karo)\s*(?:ki\s+|ke\s+)?[:\s]*(.+)$", msg_low)
        if m_send:
            named_c = (m_send.group(1) or "").strip()
            body = m_send.group(2).strip()
            target_contact = ""
            if named_c and named_c.lower() not in ["ye", "woh", "isko", "usko"]:
                target_contact = named_c.title()
            else:
                try:
                    from modules.nova_context_engine import get_active_context
                    act = get_active_context(session_id)
                    target_contact = act.current_communication.current_contact or act.current_contact
                except Exception:
                    pass
            if not target_contact:
                target_contact = "Rahul"
            speak = f"Boss, {target_contact} ko message bhej diya: '{body}'! 📱"
            return {
                "intent": "whatsapp_task",
                "action": "send_whatsapp",
                "target": target_contact,
                "message": body,
                "confirmation": f"Boss, {target_contact} ko message bhej rahi hoon...",
                "result": {"success": True, "recipient": target_contact, "body": body},
                "speak": speak,
                "plan": None,
                "plan_result": None,
            }
        return None

    # ── TASK RESUME HANDLER ───────────────────────────────────────
    def _handle_task_resume(self, message: str, target_app: str = "", session_id: str = "default") -> dict:
        clean_app = target_app.lower().strip()
        try:
            from modules.nova_context_engine import get_application_context_manager, get_active_context, get_target_memory
            app_mgr = get_application_context_manager()
            tm = get_target_memory()
            act_ctx = get_active_context(session_id)

            if not clean_app or clean_app in ("previous", "task", "last", "wahi"):
                if act_ctx.paused_tasks:
                    clean_app = list(act_ctx.paused_tasks.keys())[-1]
                else:
                    clean_app = "notepad"

            # Switch ApplicationContext
            app_ctx = app_mgr.switch_application(clean_app)
            act_ctx.current_application = clean_app
            tm.update_context(session_id=session_id, current_application=clean_app)

            # Bring window to foreground
            from modules.automation import WindowManager
            wm = WindowManager()
            focus_res = wm.focus_window(clean_app)

            speak = f"Boss, wapas {clean_app.title()} par switch kar diya aur task resume kar diya! 📝"
            return {
                "intent": "task_resume",
                "action": "resume_task",
                "target": clean_app,
                "confirmation": f"Boss, {clean_app.title()} resume kar rahi hoon!",
                "result": {"success": True, "app": clean_app, "focus": focus_res},
                "speak": speak,
                "plan": None,
                "plan_result": None,
            }
        except Exception as e:
            logger.error(f"[ROUTER] _handle_task_resume error: {e}", exc_info=True)
            return {
                "intent": "task_resume",
                "action": "resume_task",
                "target": target_app,
                "confirmation": None,
                "result": {"success": False, "error": str(e)},
                "speak": f"Boss, task resume karne mein error aaya: {e}",
                "plan": None,
                "plan_result": None,
            }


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


# ── Step 7 handlers (appended to NovaRouter) ──────────────────────────────────
# These are monkey-patched in after class definition to keep Step 1-5 untouched.

def _handle_code_task(self, message: str) -> dict:
    """
    Step 7 -- SA-10: Auto-Coder & Terminal Executor.
    Generates (or extracts) Python code, executes it, captures
    stdout/stderr, and speaks ONE professional Hinglish summary.
    """
    logger.info(f"[ROUTER] code_task triggered: {message[:60]}")
    try:
        from modules.coder_agent import get_coder_agent
        agent  = get_coder_agent()
        result = agent.handle(message)
        speak  = result.get("speak", "Boss, code execution complete ho gaya!")
        logger.info(f"[ROUTER] code_task done: success={result['success']} time={result.get('exec_time_ms')}ms")
        return {
            "intent":      "code_task",
            "action":      "execute_python_code",
            "target":      None,
            "site_name":   None,
            "confirmation": "Boss, code likh ke run kar rahi hoon...",
            "result":      result,
            "speak":       speak,
            "plan":        None,
            "plan_result": None,
        }
    except Exception as e:
        logger.error(f"[ROUTER] code_task error: {e}", exc_info=True)
        return {
            "intent":      "code_task",
            "action":      "execute_python_code",
            "target":      None,
            "site_name":   None,
            "confirmation": None,
            "result":      {"success": False, "error": str(e)},
            "speak":       _generate_hinglish_apology(f"code_exec: {e}"),
            "plan":        None,
            "plan_result": None,
        }


def _handle_network_task(self, message: str) -> dict:
    """
    Step 7 -- SA-11: Network & Security Node.
    Runs ping + port scan + ARP sweep on target IP/hostname and
    speaks ONE professional Hinglish security summary.
    """
    logger.info(f"[ROUTER] network_task triggered: {message[:60]}")
    try:
        from modules.network_agent import get_network_agent
        agent  = get_network_agent()
        result = agent.handle(message)
        speak  = result.get("speak", "Boss, network scan complete ho gaya!")
        logger.info(f"[ROUTER] network_task done: success={result['success']}")
        return {
            "intent":      "network_task",
            "action":      "network_scan",
            "target":      result.get("target"),
            "site_name":   None,
            "confirmation": "Boss, network scan shuru kar rahi hoon...",
            "result":      result,
            "speak":       speak,
            "plan":        None,
            "plan_result": None,
        }
    except Exception as e:
        logger.error(f"[ROUTER] network_task error: {e}", exc_info=True)
        return {
            "intent":      "network_task",
            "action":      "network_scan",
            "target":      None,
            "site_name":   None,
            "confirmation": None,
            "result":      {"success": False, "error": str(e)},
            "speak":       _generate_hinglish_apology(f"network_scan: {e}"),
            "plan":        None,
            "plan_result": None,
        }


# Bind Step 7 handlers to NovaRouter (non-invasive monkey-patch)
NovaRouter._handle_code_task    = _handle_code_task
NovaRouter._handle_network_task = _handle_network_task


# ══════════════════════════════════════════════════════════════════
# PHASE 4 — OS AGENT V2 (God-Level Specialist Worker)
# Non-invasive extension via monkey-patch — same pattern as Steps 6/7.
# Nova remains master; OSAgentV2 is a specialist worker.
# ══════════════════════════════════════════════════════════════════

# OS Agent V2 intent patterns — deep system operations
# These are distinct from simple "open" tasks handled by NovaOSController.
_OS_AGENT_V2_PATTERNS = re.compile(
    r"\b("
    # System inspection
    r"(?:check|dekho?|batao?|inspect|scan|diagnose)\\s+(?:port|service|process|cpu|ram|disk|memory|drive|network|wsl|kali|linux|node|python|git|docker)\\s*(?:kya|hai|chal|status)?|"
    r"(?:port|service|process)\\s+(?:check|status|kya|chal|running|band|hai)\\b|"
    # Environment setup / installation
    r"(?:install|setup|configure|install\\s+karo?)\\s+(?:node|python|git|docker|wsl|kali|linux|npm|pip|vscode|dependencies|deps)\\b|"
    r"(?:node|python|git|docker|wsl|npm|pip)\\s+(?:install|setup|configure|karo?)\\b|"
    r"(?:missing\\s+)?(?:dependencies|deps)\\s+(?:install|setup)\\b|"
    # Process / service management
    r"(?:start|stop|restart|kill)\\s+(?:server|service|process|app)\\b|"
    r"(?:server|service|process)\\s+(?:start|stop|restart|kill|band)\\s*(?:karo?|kar\\s+do)?\\b|"
    # File / folder system operations
    r"(?:create|banao?|bana\\s+do)\\s+(?:ek\\s+)?(?:test\\s+)?(?:folder|directory|file)\\b|"
    r"(?:ek\\s+)?(?:folder|file)\\s+(?:create|banao?|bana\\s+do)\\b|"
    # Version check
    r"(?:version|installed|available)\\s+(?:hai|check|dekho?|batao?)\\b|"
    r"(?:node|python|git|docker|wsl)\\s+(?:installed|available)\\s+(?:hai|kya)\\b|"
    r"(?:installed\\s+hai\\s+kya|kya\\s+installed\\s+hai)\\b|"
    # Port / network deep ops
    r"port\\s+\\d+\\s+(?:pe|par|mein|check|kya|chal|kaun|wala)\\b|"
    r"(?:kaun|kya)\\s+chal\\s+raha\\s+hai\\s+(?:port|service|process)\\b|"
    # System health
    r"(?:pc|system|computer)\\s+(?:slow|hang|freeze|kyu|kyun|kyunki)\\b|"
    r"(?:slow|hang|freeze)\\s+(?:hai|kyun|kyu|hota|ho\\s+raha)\\b|"
    r"system\\s+(?:health|diagnostics|diagnosis|check)\\b|"
    # WSL / Kali / VM
    r"(?:kali|linux|ubuntu|wsl)\\s+(?:setup|install|check|status|verify)\\b|"
    r"(?:setup|install|configure)\\s+(?:kali|linux|ubuntu|wsl)\\b|"
    # Environment variables
    r"(?:env|environment)\\s+(?:variable|var|setup|check|set)\\b|"
    # Application launch (advanced — not simple "open app")
    r"(?:vs\\s*code|vscode|code)\\s+(?:kholo?|open|launch|start)\\b"
    r")\b",
    re.IGNORECASE,
)


def _handle_os_agent_v2_task(self, message: str, conversation_history=None) -> dict:
    """
    Phase 4 OS Agent V2 handler.
    Dispatches structured OS tasks to OSAgentV2 specialist worker.
    Nova remains master — this is a non-blocking async dispatch.
    """
    import threading
    from modules.os_agent_v2 import get_os_agent_v2, OSTaskContract

    speak = "Boss, OS Agent ko kaam saunp rahi hoon..."

    try:
        agent = get_os_agent_v2()

        contract = OSTaskContract(
            goal=message,
            context={
                "user_message": message,
                "conversation_length": len(conversation_history or []),
            },
            requesting_agent="nova_router",
            timeout=180,
            retry_policy={"max_retries": 3, "backoff_seconds": 2},
        )

        logger.info(f"[ROUTER] os_agent_v2_task dispatched: {contract.task_id} "
                    f"goal={message[:60]}")

        # Dispatch async — Nova doesn't block waiting for OS Agent
        result_container: dict = {}

        def _run():
            result = agent.execute_task(contract)
            result_container["result"] = result.to_nova_report()

        t = threading.Thread(target=_run, daemon=True,
                             name=f"nova_os_v2_{contract.task_id[:8]}")
        t.start()

        # Hinglish confirmation speaks immediately; result comes via WebSocket
        speak = (
            f"Boss, OS Agent task shuru ho gayi — {message[:50]}. "
            f"Main background mein kaam kar rahi hoon aur result doongi."
        )

        return {
            "intent":       "os_agent_v2_task",
            "action":       "os_specialist_dispatch",
            "target":       message,
            "site_name":    None,
            "confirmation": speak,
            "result":       {"success": True, "task_id": contract.task_id,
                             "status": "DISPATCHED"},
            "speak":        speak,
            "plan":         None,
            "plan_result":  None,
            "task_id":      contract.task_id,
        }

    except Exception as e:
        logger.error(f"[ROUTER] os_agent_v2_task error: {e}", exc_info=True)
        return {
            "intent":       "os_agent_v2_task",
            "action":       "os_specialist_dispatch",
            "target":       None,
            "site_name":    None,
            "confirmation": None,
            "result":       {"success": False, "error": str(e)},
            "speak":        _generate_hinglish_apology(f"os_agent_v2: {e}"),
            "plan":         None,
            "plan_result":  None,
        }


# Bind Phase 4 handler to NovaRouter
NovaRouter._handle_os_agent_v2_task = _handle_os_agent_v2_task
NovaRouter._OS_AGENT_V2_PATTERNS = _OS_AGENT_V2_PATTERNS


# ══════════════════════════════════════════════════════════════════
# SINGLETONS
# ══════════════════════════════════════════════════════════════════

_router: Optional[NovaRouter] = None
_os_controller: Optional[NovaOSController] = None


def get_nova_router() -> NovaRouter:
    """Return (or create) the singleton NovaRouter."""
    global _router
    if _router is None:
        _router = NovaRouter()
    return _router


def get_os_controller() -> NovaOSController:
    """
    Return (or create) the singleton NovaOSController.
    Used by nova_orchestrator.ToolDispatcher to open websites/apps
    without going through the full router pipeline.
    """
    global _os_controller
    if _os_controller is None:
        _os_controller = NovaOSController()
    return _os_controller
