"""
NOVA Web Research Sub-Agent — JARVIS Step 3
══════════════════════════════════════════════════════════════════
Sub-Agent 3: gives Nova the ability to browse the internet for
real-time information, search results, and live currency conversion.

Tools:
  • perform_web_search(query)  → top 3 DuckDuckGo snippets
  • convert_currency(amount, from_currency, to_currency) → live rate

Flow:
  User message
    → NovaWebAgent.handle(message)
        → Groq LLM classifies intent + extracts params (or regex fallback)
        → Calls the appropriate tool silently
        → Groq LLM generates ONE sweet Hinglish response from raw data
        → Returns {"intent":"web_task", "speak":"...", "data":{...}}

Design:
  ✅ DuckDuckGo primary search — no API key needed
  ✅ BeautifulSoup Google scrape fallback if ddg library unavailable
  ✅ Free ExchangeRate API — no key needed
  ✅ Rule-based regex fallback when Groq unavailable
  ✅ All network errors caught — chat loop never breaks
  ✅ Does NOT touch voice_engine.py or ElevenLabs
"""

import os
import re
import json
import logging
import traceback
from typing import Optional

logger = logging.getLogger("nova.web_agent")

# ══════════════════════════════════════════════════════════════════
# GROQ CONFIG — same model as planner for consistency
# ══════════════════════════════════════════════════════════════════

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "qwen/qwen3.8-27b"


# ══════════════════════════════════════════════════════════════════
# TOOL 1: WEB SEARCH — DuckDuckGo primary, BS4 Google fallback
# ══════════════════════════════════════════════════════════════════

def perform_web_search(query: str, max_results: int = 3) -> dict:
    """
    Fetch the top N search snippets for a query.

    Strategy:
      1. Try duckduckgo-search library (fast, no API key)
      2. Fallback: requests + BeautifulSoup scraping DuckDuckGo HTML

    Returns:
      {
        "success": True/False,
        "query": "original query",
        "snippets": [{"title": "...", "body": "...", "url": "..."}, ...],
        "source": "ddgs_library" | "bs4_scrape" | "error"
      }
    """
    if not query or not query.strip():
        return {"success": False, "query": query, "snippets": [], "source": "error",
                "error": "Empty query"}

    query = query.strip()

    # ── Strategy 1: duckduckgo-search library ──────────────────────
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))
        if results:
            snippets = []
            for r in results[:max_results]:
                snippets.append({
                    "title": r.get("title", ""),
                    "body":  r.get("body", r.get("snippet", "")),
                    "url":   r.get("href", r.get("link", "")),
                })
            logger.info(f"[WEB] DuckDuckGo search OK: '{query}' → {len(snippets)} results")
            return {"success": True, "query": query, "snippets": snippets,
                    "source": "ddgs_library"}
    except ImportError:
        logger.warning("[WEB] duckduckgo-search not installed — trying BS4 fallback")
    except Exception as e:
        logger.warning(f"[WEB] DuckDuckGo library failed: {e} — trying BS4 fallback")

    # ── Strategy 2: requests + BeautifulSoup scrape ────────────────
    try:
        import requests
        from bs4 import BeautifulSoup

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        }
        url = f"https://html.duckduckgo.com/html/?q={requests.utils.quote(query)}"
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "html.parser")
        snippets = []

        # DuckDuckGo HTML results are in <div class="result">
        for result_div in soup.select(".result")[:max_results]:
            title_el = result_div.select_one(".result__title a, .result__a")
            snippet_el = result_div.select_one(".result__snippet")
            link = ""
            if title_el and title_el.get("href"):
                link = title_el["href"]
                # DDG wraps links — extract actual URL
                if "uddg=" in link:
                    import urllib.parse
                    parsed = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
                    link = parsed.get("uddg", [link])[0]

            snippets.append({
                "title": title_el.get_text(strip=True) if title_el else "",
                "body":  snippet_el.get_text(strip=True) if snippet_el else "",
                "url":   link,
            })

        if snippets:
            logger.info(f"[WEB] BS4 scrape OK: '{query}' → {len(snippets)} results")
            return {"success": True, "query": query, "snippets": snippets,
                    "source": "bs4_scrape"}
        else:
            logger.warning(f"[WEB] BS4 scrape returned no results for: '{query}'")
            return {"success": False, "query": query, "snippets": [],
                    "source": "bs4_scrape", "error": "No results found"}

    except ImportError as ie:
        logger.error(f"[WEB] Missing dependency for BS4 fallback: {ie}")
        return {"success": False, "query": query, "snippets": [],
                "source": "error", "error": f"Missing dependency: {ie}"}
    except Exception as e:
        logger.error(f"[WEB] BS4 scrape failed: {e}", exc_info=True)
        return {"success": False, "query": query, "snippets": [],
                "source": "error", "error": str(e)[:200]}


# ══════════════════════════════════════════════════════════════════
# TOOL 2: CURRENCY CONVERSION — Free ExchangeRate API
# ══════════════════════════════════════════════════════════════════

# Common currency name → ISO code mapping
CURRENCY_ALIASES: dict = {
    # Major currencies
    "dollar":   "USD", "dollars":  "USD", "usd": "USD", "us dollar": "USD",
    "rupee":    "INR", "rupees":   "INR", "inr": "INR", "indian rupee": "INR",
    "rupaye":   "INR", "rupay":    "INR", "rupiya": "INR",
    "euro":     "EUR", "euros":    "EUR", "eur": "EUR",
    "pound":    "GBP", "pounds":   "GBP", "gbp": "GBP", "british pound": "GBP",
    "yen":      "JPY", "jpy":     "JPY", "japanese yen": "JPY",
    "yuan":     "CNY", "cny":     "CNY", "renminbi": "CNY", "rmb": "CNY",
    "won":      "KRW", "krw":     "KRW",
    # Gulf & neighbours
    "dirham":   "AED", "aed":     "AED",
    "riyal":    "SAR", "sar":     "SAR",
    "taka":     "BDT", "bdt":     "BDT",
    "rupiah":   "IDR", "idr":     "IDR",
    # Crypto-adjacent
    "bitcoin":  "BTC", "btc":     "BTC",
    # Others
    "baht":     "THB", "thb":     "THB",
    "ringgit":  "MYR", "myr":     "MYR",
    "franc":    "CHF", "chf":     "CHF", "swiss franc": "CHF",
    "lira":     "TRY", "try":     "TRY",
    "ruble":    "RUB", "rub":     "RUB",
    "peso":     "MXN", "mxn":     "MXN",
    "real":     "BRL", "brl":     "BRL",
    "rand":     "ZAR", "zar":     "ZAR",
    "canadian dollar": "CAD", "cad": "CAD",
    "australian dollar": "AUD", "aud": "AUD",
    "singapore dollar": "SGD", "sgd": "SGD",
}


def _resolve_currency(name: str) -> str:
    """Resolve a currency name/alias to its ISO code."""
    name_lower = name.strip().lower()
    # Direct ISO code check (3 uppercase letters)
    if len(name_lower) == 3 and name_lower.isalpha():
        return name_lower.upper()
    return CURRENCY_ALIASES.get(name_lower, name.strip().upper())


def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    """
    Convert an amount between two currencies using live exchange rates.

    Uses: https://api.exchangerate-api.com/v4/latest/{FROM}
    Free tier — no API key required, ~1500 req/month.

    Returns:
      {
        "success": True/False,
        "amount": 50.0,
        "from": "USD",
        "to": "INR",
        "rate": 83.12,
        "result": 4156.0,
        "error": "..." (only on failure)
      }
    """
    try:
        import requests

        from_code = _resolve_currency(from_currency)
        to_code = _resolve_currency(to_currency)

        if not from_code or not to_code:
            return {"success": False, "amount": amount, "from": from_currency,
                    "to": to_currency, "rate": 0, "result": 0,
                    "error": "Could not resolve currency codes"}

        url = f"https://api.exchangerate-api.com/v4/latest/{from_code}"
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()

        data = resp.json()
        rates = data.get("rates", {})

        if to_code not in rates:
            return {"success": False, "amount": amount, "from": from_code,
                    "to": to_code, "rate": 0, "result": 0,
                    "error": f"Currency '{to_code}' not found in exchange rates"}

        rate = rates[to_code]
        result = round(amount * rate, 2)

        logger.info(f"[WEB] Currency: {amount} {from_code} → {result} {to_code} (rate={rate})")
        return {"success": True, "amount": amount, "from": from_code,
                "to": to_code, "rate": rate, "result": result}

    except Exception as e:
        logger.error(f"[WEB] Currency conversion failed: {e}", exc_info=True)
        return {"success": False, "amount": amount, "from": from_currency,
                "to": to_currency, "rate": 0, "result": 0,
                "error": str(e)[:200]}


# ══════════════════════════════════════════════════════════════════
# GROQ HELPERS — Classification + Hinglish Response Generation
# ══════════════════════════════════════════════════════════════════

_CLASSIFY_SYSTEM_PROMPT = """\
You are a tool classifier for an AI assistant. Given a user message, determine which tool to use.

TOOLS:
  1. "web_search" — for any question about current events, news, weather, general knowledge, people, places, prices, facts, etc.
  2. "currency_convert" — for money/currency conversion requests (e.g., "50 dollars to rupees", "convert 100 euro to yen")

OUTPUT: Return ONLY a raw JSON object. NO explanation. NO markdown.

For web_search:
  {"tool": "web_search", "query": "<clean search query>"}

For currency_convert:
  {"tool": "currency_convert", "amount": <number>, "from": "<currency name or code>", "to": "<currency name or code>"}

Examples:
  User: "What is the weather in Delhi today?" → {"tool": "web_search", "query": "weather in Delhi today"}
  User: "Convert 50 dollars to rupees" → {"tool": "currency_convert", "amount": 50, "from": "USD", "to": "INR"}
  User: "50 dollar kitne rupaye hote hain" → {"tool": "currency_convert", "amount": 50, "from": "USD", "to": "INR"}
  User: "Latest AI news" → {"tool": "web_search", "query": "latest AI news 2026"}
"""

_RESPONSE_SYSTEM_PROMPT = """\
You are NOVA, a warm Hinglish-speaking AI assistant. Generate ONE natural, sweet Hinglish response from the raw data below.

RULES:
  - Mix Hindi and English naturally (Hinglish style)
  - Start with "Boss," or "Haan Boss," or "Bilkul Boss,"
  - Be concise — 1-3 sentences max
  - Include the KEY data/numbers from the results
  - Use ₹ symbol for Indian Rupees, $ for USD, etc.
  - Sound confident and helpful, like a smart personal assistant
  - Do NOT say "according to search results" or mention tool names
  - For currency: state the converted amount clearly
  - For search: summarize the most relevant snippet in simple language

OUTPUT: Return ONLY the response text. Nothing else.
"""


def _call_groq(system_prompt: str, user_content: str, api_key: str,
               max_tokens: int = 300, temperature: float = 0.3) -> str:
    """Generic Groq call helper — returns raw text response."""
    if os.getenv("NOVA_MANAGED_AI") == "1":
        from modules.intelligence.brain import call_cloud_gateway
        return call_cloud_gateway([{"role":"user","content":user_content}], system_prompt=system_prompt,
                                  task_type="research", max_tokens=max_tokens, temperature=temperature,
                                  timeout=12) or ""
    import requests

    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_content},
        ],
        "temperature": temperature,
        "max_tokens":  max_tokens,
        "stream":      False,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type":  "application/json",
    }

    resp = requests.post(GROQ_API_URL, json=payload, headers=headers, timeout=15)
    if resp.status_code == 200:
        return resp.json()["choices"][0]["message"]["content"]
    else:
        err = resp.json().get("error", {}).get("message", resp.text[:200])
        raise ValueError(f"Groq API error {resp.status_code}: {err}")


def _extract_tool_json(raw_text: str) -> dict:
    """Extract a JSON object from Groq's classification response."""
    if not raw_text:
        raise ValueError("Empty classification response")

    text = raw_text.strip()

    # Strip markdown fences
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = text.replace("```", "").strip()

    # Find JSON object
    obj_match = re.search(r"\{.*\}", text, re.DOTALL)
    if obj_match:
        try:
            result = json.loads(obj_match.group(0))
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

    raise ValueError(f"Could not extract JSON from: {raw_text[:200]}")


# ══════════════════════════════════════════════════════════════════
# REGEX FALLBACK — extract currency params without LLM
# ══════════════════════════════════════════════════════════════════

# Matches patterns like: "50 dollars to rupees", "convert 100 USD to INR",
# "100 euro mein kitne rupaye", etc.
_CURRENCY_EXTRACT = re.compile(
    r"(?:convert\s+)?"
    r"(\d+(?:[.,]\d+)?)\s*"                          # amount
    r"(dollar[s]?|rupee[s]?|rupaye?|rupiya|euro[s]?"
    r"|pound[s]?|yen|yuan|dirham|riyal|won|baht|franc"
    r"|peso|real|rand|ringgit|taka|rupiah|ruble|lira"
    r"|usd|inr|eur|gbp|jpy|cny|aed|sar|bdt|idr|thb"
    r"|myr|chf|try|rub|mxn|brl|zar|cad|aud|sgd|krw)"
    r"\s*(?:to|in|into|mein|me|ko|ka|ki|ke|se|equals?|=)\s*"
    r"(dollar[s]?|rupee[s]?|rupaye?|rupiya|euro[s]?"
    r"|pound[s]?|yen|yuan|dirham|riyal|won|baht|franc"
    r"|peso|real|rand|ringgit|taka|rupiah|ruble|lira"
    r"|usd|inr|eur|gbp|jpy|cny|aed|sar|bdt|idr|thb"
    r"|myr|chf|try|rub|mxn|brl|zar|cad|aud|sgd|krw)",
    re.IGNORECASE,
)

# Reverse pattern: "kitne rupees hain 50 dollars mein"
_CURRENCY_EXTRACT_REV = re.compile(
    r"(?:kitne?|kitni|how\s+much|how\s+many)\s+"
    r"(dollar[s]?|rupee[s]?|rupaye?|euro[s]?|pound[s]?|yen|yuan"
    r"|usd|inr|eur|gbp|jpy|cny|aed)\s+"
    r".*?"
    r"(\d+(?:[.,]\d+)?)\s*"
    r"(dollar[s]?|rupee[s]?|rupaye?|euro[s]?|pound[s]?|yen|yuan"
    r"|usd|inr|eur|gbp|jpy|cny|aed)",
    re.IGNORECASE,
)


def _regex_extract_currency(message: str) -> Optional[dict]:
    """Try to extract currency conversion params via regex."""
    m = _CURRENCY_EXTRACT.search(message)
    if m:
        amount_str = m.group(1).replace(",", "")
        try:
            amount = float(amount_str)
        except ValueError:
            return None
        return {
            "tool": "currency_convert",
            "amount": amount,
            "from": _resolve_currency(m.group(2)),
            "to": _resolve_currency(m.group(3)),
        }

    m = _CURRENCY_EXTRACT_REV.search(message)
    if m:
        amount_str = m.group(2).replace(",", "")
        try:
            amount = float(amount_str)
        except ValueError:
            return None
        return {
            "tool": "currency_convert",
            "amount": amount,
            "from": _resolve_currency(m.group(3)),
            "to": _resolve_currency(m.group(1)),
        }

    return None


def _build_hinglish_currency_response(data: dict) -> str:
    """Build a Hinglish currency response without LLM."""
    if not data.get("success"):
        return f"Boss, currency conversion mein problem aayi: {data.get('error', 'unknown error')}. Phir se try karein?"

    amount = data["amount"]
    from_c = data["from"]
    to_c = data["to"]
    rate = data["rate"]
    result = data["result"]

    # Format with commas (Indian style for INR)
    if to_c == "INR":
        # Indian comma format: 1,00,000
        result_str = f"₹{result:,.2f}"
    elif to_c == "USD":
        result_str = f"${result:,.2f}"
    elif to_c == "EUR":
        result_str = f"€{result:,.2f}"
    elif to_c == "GBP":
        result_str = f"£{result:,.2f}"
    else:
        result_str = f"{result:,.2f} {to_c}"

    from_symbol = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}.get(from_c, from_c)
    amount_str = f"{from_symbol}{amount:g}" if from_c in ("USD", "INR", "EUR", "GBP") else f"{amount:g} {from_c}"

    return (
        f"Boss, aaj ki rate ke hisaab se {amount_str} ki value "
        f"lagbhag {result_str} hai. "
        f"(Rate: 1 {from_c} = {rate:.2f} {to_c}) 💰"
    )


def _build_hinglish_search_response(data: dict) -> str:
    """Build a Hinglish search response without LLM."""
    if not data.get("success") or not data.get("snippets"):
        return f"Boss, maine search kiya '{data.get('query', '')}' lekin kuch results nahi mile. Internet connection check karein?"

    top = data["snippets"][0]
    title = top.get("title", "")
    body = top.get("body", "")

    # Take first 200 chars of the body for a concise answer
    summary = body[:200].rstrip()
    if len(body) > 200:
        summary += "..."

    return f"Boss, maine search kiya aur yeh mila: {summary} 🔍"


# ══════════════════════════════════════════════════════════════════
# NOVA WEB AGENT — Main Class
# ══════════════════════════════════════════════════════════════════

class NovaWebAgent:
    """
    Sub-Agent 3: Web Research Controller.

    Handles two tools:
      • Web search (DuckDuckGo)
      • Currency conversion (ExchangeRate API)

    Uses Groq LLM for classification + Hinglish response generation,
    with regex fallback if Groq is unavailable.
    """

    def __init__(self):
        self._api_key = os.environ.get("GROQ_API_KEY", "")
        self._use_llm = bool(self._api_key) or os.getenv("NOVA_MANAGED_AI") == "1"
        if self._use_llm:
            logger.info("[WEB_AGENT] Classifier ready")
        else:
            logger.warning("[WEB_AGENT] GROQ_API_KEY not set — will use regex fallback only")

    def handle(self, message: str) -> dict:
        """
        Process a web/research query.

        Returns:
          {
            "intent": "web_task",
            "action": "web_search" | "currency_convert",
            "speak": "Hinglish response string",
            "data": { ... raw tool output ... },
            "success": True/False,
          }
        """
        logger.info(f"[WEB_AGENT] Processing: '{message[:80]}'")

        try:
            # ── Step 1: Classify intent + extract params ────────────
            tool_info = self._classify(message)
            logger.info(f"[WEB_AGENT] Classified: {tool_info}")

            # ── Step 2: Execute the tool ────────────────────────────
            if tool_info.get("tool") == "currency_convert":
                data = convert_currency(
                    amount=float(tool_info.get("amount", 0)),
                    from_currency=str(tool_info.get("from", "USD")),
                    to_currency=str(tool_info.get("to", "INR")),
                )
                action = "currency_convert"

            else:
                # Default to web search
                search_query = tool_info.get("query", message)
                data = perform_web_search(search_query)
                action = "web_search"

            # ── Step 3: Generate Hinglish response ──────────────────
            speak = self._generate_response(action, data, message)

            return {
                "intent":  "web_task",
                "action":  action,
                "speak":   speak,
                "data":    data,
                "success": data.get("success", False),
            }

        except Exception as e:
            # ── CRITICAL: Always print full traceback to backend console ──
            print(f"\n[WEB_AGENT] ❌ handle() EXCEPTION — Full traceback:")
            traceback.print_exc()
            print(f"[WEB_AGENT] Input was: '{message[:120]}'\n")
            logger.error(f"[WEB_AGENT] handle() failed: {e}", exc_info=True)
            # Generate a natural Hinglish apology (not a hardcoded error string)
            apology = self._generate_apology(str(e))
            return {
                "intent":  "web_task",
                "action":  "error",
                "speak":   apology,
                "data":    {"error": str(e)},
                "success": False,
            }

    def _classify(self, message: str) -> dict:
        """
        Classify message → tool + params.
        Strategy: regex first (fast, deterministic), LLM if regex fails.
        """
        # ── Try regex extraction first (instant, no API call) ──────
        currency_params = _regex_extract_currency(message)
        if currency_params:
            logger.debug("[WEB_AGENT] Regex classified: currency_convert")
            return currency_params

        # ── Try LLM classification ─────────────────────────────────
        if self._use_llm:
            try:
                raw = _call_groq(_CLASSIFY_SYSTEM_PROMPT, message, self._api_key,
                                 max_tokens=150, temperature=0.1)
                tool_info = _extract_tool_json(raw)
                if tool_info.get("tool"):
                    return tool_info
            except Exception as e:
                print(f"[WEB_AGENT] LLM classification error — traceback:")
                traceback.print_exc()
                logger.warning(f"[WEB_AGENT] LLM classification failed: {e}")

        # ── Fallback: treat as web search ──────────────────────────
        # Clean up the query — remove filler words
        clean = re.sub(
            r"\b(search|for|tell|me|about|kya|hai|batao|bata|do|na|please|karo)\b",
            " ", message, flags=re.IGNORECASE
        ).strip()
        clean = re.sub(r"\s+", " ", clean).strip()

        return {"tool": "web_search", "query": clean or message}

    def _generate_response(self, action: str, data: dict, original_message: str) -> str:
        """
        Generate a sweet Hinglish response from the raw tool data.
        Uses Groq LLM if available, otherwise rule-based.
        """
        # ── Try LLM response generation ───────────────────────────
        if self._use_llm and data.get("success"):
            try:
                if action == "currency_convert":
                    user_content = (
                        f"User asked: \"{original_message}\"\n"
                        f"Tool result: {data['amount']} {data['from']} = {data['result']} {data['to']} "
                        f"(exchange rate: 1 {data['from']} = {data['rate']} {data['to']})"
                    )
                else:
                    snippets_text = "\n".join(
                        f"- {s.get('title', 'N/A')}: {s.get('body', 'N/A')}"
                        for s in data.get("snippets", [])[:3]
                    )
                    user_content = (
                        f"User asked: \"{original_message}\"\n"
                        f"Search results:\n{snippets_text}"
                    )

                speak = _call_groq(
                    _RESPONSE_SYSTEM_PROMPT, user_content, self._api_key,
                    max_tokens=200, temperature=0.7
                )
                if speak and len(speak.strip()) > 10:
                    return speak.strip()
            except Exception as e:
                print(f"[WEB_AGENT] LLM response generation error — traceback:")
                traceback.print_exc()
                logger.warning(f"[WEB_AGENT] LLM response generation failed: {e}")

        # ── Fallback: rule-based Hinglish ──────────────────────────
        if action == "currency_convert":
            return _build_hinglish_currency_response(data)
        else:
            return _build_hinglish_search_response(data)

    def _generate_apology(self, error_context: str = "") -> str:
        """
        Generate a natural Hinglish apology via Groq LLM when a tool fails.
        Falls back to a warm hardcoded Hinglish string if LLM is unavailable.
        """
        if self._use_llm:
            try:
                apology_prompt = (
                    "You are Nova, a warm Hinglish AI assistant. A tool just failed with this error: "
                    f"'{error_context[:80]}'. Generate a short, natural, warm Hinglish apology "
                    "(1-2 sentences). Start with 'Boss,' and sound genuinely sorry. "
                    "Do NOT mention technical details. Output ONLY the apology text."
                )
                apology = _call_groq(
                    "You are a warm Hinglish AI assistant.",
                    apology_prompt,
                    self._api_key,
                    max_tokens=80,
                    temperature=0.8,
                )
                if apology and len(apology.strip()) > 10:
                    return apology.strip()
            except Exception as apology_err:
                print(f"[WEB_AGENT] Apology generation also failed: {apology_err}")

        # Hardcoded fallback — still natural Hinglish, NOT a generic error string
        apologies = [
            "Boss, abhi web search mein kuch dikkat aayi. Ek baar phir try karein? 🙏",
            "Yaar Boss, is baar kuch gadbad ho gayi. Thoda wait karke dobara bolein!",
            "Boss, sorry! Abhi internet se connect nahi ho paya. Phir se try karein na.",
        ]
        import random
        return random.choice(apologies)


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_web_agent: Optional[NovaWebAgent] = None

def get_web_agent() -> NovaWebAgent:
    """Get (or create) the singleton NovaWebAgent instance."""
    global _web_agent
    if _web_agent is None:
        _web_agent = NovaWebAgent()
    return _web_agent
