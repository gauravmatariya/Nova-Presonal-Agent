"""
NOVA Universal Action Agent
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
import glob
import winreg
from pathlib import Path
from difflib import SequenceMatcher
from typing import Optional

logger = logging.getLogger("nova.agent")

# ── Installed app cache ──────────────────────────────────────────
_app_cache: dict[str, str] = {}
_cache_time: float = 0.0
CACHE_TTL = 300  # seconds

def discover_installed_apps(force: bool = False) -> dict[str, str]:
    """
    Discover all installed Windows applications using Start Menu shortcuts.
    Results are cached for CACHE_TTL seconds.

    Returns dict mapping app names to their executable/shortcut paths.
    """
    global _app_cache, _cache_time
    now = time.time()

    if not force and _app_cache and (now - _cache_time) < CACHE_TTL:
        return _app_cache

    apps = {}

    start_menu_paths = [
        os.path.join(os.environ.get('PROGRAMDATA', 'C:\\ProgramData'), r'Microsoft\Windows\Start Menu\Programs'),
        os.path.join(os.environ.get('APPDATA', ''), r'Microsoft\Windows\Start Menu\Programs')
    ]

    for sm_path in start_menu_paths:
        if not os.path.isdir(sm_path):
            continue
        for root, dirs, files in os.walk(sm_path):
            for file in files:
                if file.endswith('.lnk') or file.endswith('.url'):
                    name = os.path.splitext(file)[0]
                    # Ignore common uninstallers/helpers
                    if any(x in name.lower() for x in ['uninstall', 'setup', 'help', 'readme', 'website', 'update']):
                        continue
                    apps[name] = os.path.join(root, file)
                    
    # Also manually add common paths if missing
    common = {
        "Calculator": "calc.exe",
        "Notepad": "notepad.exe",
        "Paint": "mspaint.exe",
        "Command Prompt": "cmd.exe",
        "PowerShell": "powershell.exe",
        "Explorer": "explorer.exe",
        "Settings": "ms-settings:"
    }
    for name, cmd in common.items():
        if name not in apps:
            apps[name] = cmd

    _app_cache = apps
    _cache_time = now
    logger.info(f"Discovered {len(_app_cache)} installed Windows apps")
    return _app_cache


def _similarity(a: str, b: str) -> float:
    """String similarity score 0-1."""
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def find_best_app_match(query: str, threshold: float = 0.55) -> Optional[tuple[str, str]]:
    """
    Fuzzy-match a user query against all installed app names.
    Returns (app_name, app_path), or None if below threshold.
    """
    apps = discover_installed_apps()
    if not apps:
        return None

    q = query.strip().lower()
    app_names = list(apps.keys())

    # 1. Exact match (case-insensitive)
    for app in app_names:
        if app.lower() == q:
            return app, apps[app]

    # 2. Starts with query
    candidates = [a for a in app_names if a.lower().startswith(q)]
    if len(candidates) == 1:
        return candidates[0], apps[candidates[0]]
    if len(candidates) > 1:
        best = min(candidates, key=len)
        return best, apps[best]

    # 3. Query is contained in app name
    contained = [a for a in app_names if q in a.lower()]
    if contained:
        best = min(contained, key=len)
        return best, apps[best]

    # 4. App name contains query words
    words = q.split()
    word_matches = []
    for app in app_names:
        app_lower = app.lower()
        score = sum(1 for w in words if w in app_lower) / max(len(words), 1)
        if score >= 0.7:
            word_matches.append((score, app))
    if word_matches:
        word_matches.sort(reverse=True)
        best = word_matches[0][1]
        return best, apps[best]

    # 5. Fuzzy similarity fallback
    scored = [(s, a) for a in app_names if (s := _similarity(q, a)) >= threshold]
    if scored:
        scored.sort(reverse=True)
        best = scored[0][1]
        return best, apps[best]

    return None


def smart_open_app(query: str) -> dict:
    """
    Intelligently open any Windows application.
    """
    q = query.strip()

    # Fast path for known commands in PATH (e.g., 'code', 'chrome')
    try:
        r = subprocess.run(
            f'start "" "{q}"',
            shell=True,
            capture_output=True,
            timeout=5
        )
        if r.returncode == 0:
            logger.info(f"Direct start launch: {q}")
            return {"success": True, "app": q, "message": f"Opened {q} directly."}
    except Exception:
        pass

    # Fuzzy match from installed apps list
    match = find_best_app_match(q)
    if match:
        name, path = match
        try:
            os.startfile(path)
            logger.info(f"Fuzzy launch: {q} → {name} ({path})")
            return {
                "success": True,
                "app": name,
                "message": f"Opened {name}.",
                "matched_from": q,
                "path": path
            }
        except Exception as e:
            logger.error(f"Failed to launch {name}: {e}")
            return {"success": False, "error": f"Failed to launch {name}: {e}"}

    # Not found
    logger.warning(f"App not found: {q}")
    apps = list(discover_installed_apps().keys())
    suggestions = sorted(
        [(s, a) for a in apps if (s := _similarity(q, a)) > 0.3],
        reverse=True
    )[:3]
    suggestion_text = ""
    if suggestions:
        suggestion_text = " Did you mean: " + ", ".join(a for _, a in suggestions) + "?"
        
    return {
        "success": False,
        "error": f"Could not find application '{q}'.{suggestion_text}"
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
