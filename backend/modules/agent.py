"""
JARVIS Universal Action Agent
═════════════════════════════════════════════════════════════════
Handles dynamic app discovery, universal URL parsing, and
multi-step task execution. No hardcoded app lists needed —
uses macOS Spotlight + fuzzy matching to find any installed app.

Future extension points:
  - file_action(path, operation)    → read, write, move files
  - system_control(action, value)   → volume, brightness, wifi
  - workflow(steps)                 → chain multiple actions
"""

import os
import re
import time
import logging
import subprocess
from difflib import SequenceMatcher
from typing import Optional

logger = logging.getLogger("jarvis.agent")

# ── Installed app cache ──────────────────────────────────────────
_app_cache: list[str] = []
_cache_time: float = 0.0
CACHE_TTL = 120  # seconds

def discover_installed_apps(force: bool = False) -> list[str]:
    """
    Discover all installed macOS applications using Spotlight (mdfind).
    Results are cached for CACHE_TTL seconds.

    Returns list of app names (without .app extension).
    """
    global _app_cache, _cache_time
    now = time.time()

    if not force and _app_cache and (now - _cache_time) < CACHE_TTL:
        return _app_cache

    apps = set()

    # Method 1: Spotlight — finds apps in all locations
    try:
        result = subprocess.run(
            ["mdfind", "kMDItemContentTypeTree == 'com.apple.application-bundle'"],
            capture_output=True, text=True, timeout=8
        )
        for line in result.stdout.strip().splitlines():
            line = line.strip()
            if line.endswith(".app"):
                name = os.path.basename(line)[:-4]  # strip .app
                apps.add(name)
    except Exception as e:
        logger.warning(f"mdfind failed: {e}")

    # Method 2: /Applications directory (fallback + supplement)
    for app_dir in ["/Applications", os.path.expanduser("~/Applications")]:
        try:
            if os.path.isdir(app_dir):
                for entry in os.listdir(app_dir):
                    if entry.endswith(".app"):
                        apps.add(entry[:-4])
        except Exception as e:
            logger.warning(f"listdir {app_dir} failed: {e}")

    _app_cache = sorted(apps, key=str.lower)
    _cache_time = now
    logger.info(f"Discovered {len(_app_cache)} installed apps")
    return _app_cache


def _similarity(a: str, b: str) -> float:
    """String similarity score 0-1."""
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def find_best_app_match(query: str, threshold: float = 0.55) -> Optional[str]:
    """
    Fuzzy-match a user query against all installed app names.
    Returns the best matching app name, or None if below threshold.

    Examples:
      "photoshop"     → "Adobe Photoshop 2024"
      "vscode"        → "Visual Studio Code"
      "whatsapp"      → "WhatsApp"
    """
    apps = discover_installed_apps()
    if not apps:
        return None

    q = query.strip().lower()

    # 1. Exact match (case-insensitive)
    for app in apps:
        if app.lower() == q:
            return app

    # 2. Starts with query
    candidates = [a for a in apps if a.lower().startswith(q)]
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        # Pick shortest (most likely the main app, not a helper)
        return min(candidates, key=len)

    # 3. Query is contained in app name
    contained = [a for a in apps if q in a.lower()]
    if contained:
        return min(contained, key=len)

    # 4. App name contains query words
    words = q.split()
    word_matches = []
    for app in apps:
        app_lower = app.lower()
        score = sum(1 for w in words if w in app_lower) / max(len(words), 1)
        if score >= 0.7:
            word_matches.append((score, app))
    if word_matches:
        word_matches.sort(reverse=True)
        return word_matches[0][1]

    # 5. Fuzzy similarity fallback
    scored = [(s, a) for a in apps if (s := _similarity(q, a)) >= threshold]
    if scored:
        scored.sort(reverse=True)
        return scored[0][1]

    return None


def smart_open_app(query: str) -> dict:
    """
    Intelligently open any macOS application.
    
    Strategy:
    1. Try `open -a <query>` directly (fastest path)
    2. Fuzzy-match against all installed apps
    3. Try title-cased version
    4. Return helpful error if not found
    """
    q = query.strip()

    # Step 1: Try exact/direct launch
    try:
        r = subprocess.run(
            ["open", "-a", q],
            capture_output=True, text=True, timeout=6
        )
        if r.returncode == 0:
            logger.info(f"Direct launch: {q}")
            return {"success": True, "app": q, "message": f"Opened {q}."}
    except Exception:
        pass

    # Step 2: Try title case
    q_title = q.title()
    if q_title != q:
        try:
            r = subprocess.run(
                ["open", "-a", q_title],
                capture_output=True, text=True, timeout=6
            )
            if r.returncode == 0:
                logger.info(f"Title-case launch: {q_title}")
                return {"success": True, "app": q_title, "message": f"Opened {q_title}."}
        except Exception:
            pass

    # Step 3: Fuzzy match from installed apps
    match = find_best_app_match(q)
    if match:
        try:
            r = subprocess.run(
                ["open", "-a", match],
                capture_output=True, text=True, timeout=6
            )
            if r.returncode == 0:
                logger.info(f"Fuzzy launch: {q} → {match}")
                return {
                    "success": True,
                    "app": match,
                    "message": f"Opened {match}.",
                    "matched_from": q
                }
        except Exception:
            pass

    # Step 4: Not found
    logger.warning(f"App not found: {q}")
    # Suggest close alternatives
    apps = discover_installed_apps()
    suggestions = sorted(
        [(s, a) for a in apps if (s := _similarity(q, a)) > 0.3],
        reverse=True
    )[:3]
    suggestion_text = ""
    if suggestions:
        names = ", ".join(a for _, a in suggestions)
        suggestion_text = f" Did you mean: {names}?"
    return {
        "success": False,
        "app": q,
        "message": f"'{q}' doesn't appear to be installed on this Mac.{suggestion_text}",
    }


# ── URL / Website Utilities ──────────────────────────────────────

# Regex: matches domain-like patterns with optional path
# Examples: amazon.com, reddit.com/r/python, chatgpt.com, x.com
DOMAIN_RE = re.compile(
    r'^(?:https?://)?'                     # optional scheme
    r'(?:www\.)?'                          # optional www.
    r'([a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?'  # hostname
    r'(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?)*)'  # subdomains
    r'\.'                                  # dot
    r'([a-zA-Z]{2,10})'                   # TLD (2-10 chars: com, io, co.uk, etc.)
    r'(\/[^\s]*)?$',                       # optional path
    re.IGNORECASE
)

def is_url(text: str) -> bool:
    """Return True if text looks like a URL or domain."""
    t = text.strip()
    if t.startswith(("http://", "https://")):
        return True
    return bool(DOMAIN_RE.match(t))

def normalize_url(text: str) -> str:
    """Convert a domain or URL string to a proper https:// URL."""
    t = text.strip()
    if t.startswith(("http://", "https://")):
        return t
    return "https://" + t.lstrip("www.")

def get_site_search_url(domain: str, query: str) -> Optional[str]:
    """
    For known sites, return a site-specific search URL.
    Falls back to a Google 'site:' search.
    """
    import urllib.parse
    q = urllib.parse.quote_plus(query)
    d = domain.lower().strip()

    SITE_SEARCHES = {
        "youtube.com":      f"https://www.youtube.com/results?search_query={q}",
        "youtube":          f"https://www.youtube.com/results?search_query={q}",
        "google.com":       f"https://www.google.com/search?q={q}",
        "google":           f"https://www.google.com/search?q={q}",
        "reddit.com":       f"https://www.reddit.com/search/?q={q}",
        "reddit":           f"https://www.reddit.com/search/?q={q}",
        "amazon.com":       f"https://www.amazon.com/s?k={q}",
        "amazon":           f"https://www.amazon.com/s?k={q}",
        "github.com":       f"https://github.com/search?q={q}",
        "github":           f"https://github.com/search?q={q}",
        "twitter.com":      f"https://x.com/search?q={q}",
        "x.com":            f"https://x.com/search?q={q}",
        "stackoverflow.com":f"https://stackoverflow.com/search?q={q}",
        "npm.com":          f"https://www.npmjs.com/search?q={q}",
        "npmjs.com":        f"https://www.npmjs.com/search?q={q}",
        "wikipedia.org":    f"https://en.wikipedia.org/w/index.php?search={q}",
        "bing.com":         f"https://www.bing.com/search?q={q}",
        "duckduckgo.com":   f"https://duckduckgo.com/?q={q}",
        "flipkart.com":     f"https://www.flipkart.com/search?q={q}",
        "ebay.com":         f"https://www.ebay.com/sch/i.html?_nkw={q}",
    }

    if d in SITE_SEARCHES:
        return SITE_SEARCHES[d]

    # Fallback: Google site: search
    site = d.replace("www.", "")
    return f"https://www.google.com/search?q={q}+site:{site}"


# ── Task Parser: Multi-step commands ────────────────────────────

def parse_multi_step(text: str) -> Optional[list[dict]]:
    """
    Parse compound commands like:
      "open youtube and search AI news"
      "open chatgpt and type hello"
      "go to amazon.com and search iPhone"

    Returns a list of step dicts, or None if not a compound command.
    """
    # Pattern: "<open/go to> <target> and <search/find/look for/type> <query>"
    m = re.match(
        r'^(?:open|go to|visit|launch|navigate to)\s+(.+?)'
        r'\s+and\s+(?:search|find|look for|look up|type|ask|query|search for)\s+(.+)$',
        text.strip(), re.IGNORECASE
    )
    if m:
        target = m.group(1).strip()
        query  = m.group(2).strip()
        return [
            {"step": "open",   "target": target},
            {"step": "search", "site": target, "query": query},
        ]

    # Pattern: "search <query> on <site>"
    m2 = re.match(
        r'^(?:search|find|look for|look up)\s+(.+?)\s+on\s+(.+)$',
        text.strip(), re.IGNORECASE
    )
    if m2:
        query  = m2.group(1).strip()
        target = m2.group(2).strip()
        return [
            {"step": "search", "site": target, "query": query},
        ]

    return None
