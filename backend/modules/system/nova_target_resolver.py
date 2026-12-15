"""
NOVA Target Resolution Engine — Intelligence Upgrade
═══════════════════════════════════════════════════════════════════
Implements the LOCAL-vs-WEB decision layer that makes Nova a TRUE
intelligent master planner, not a keyword-to-web router.

Core Loop:
  USER REQUEST
  → Entity Extraction
  → Alias Resolution (Insta → Instagram, IG → Instagram)
  → Target Discovery (local app? running process? website?)
  → Target Classification (LOCAL_APPLICATION | WEB_APPLICATION | ...)
  → Confidence Scoring
  → TargetResolution

This module is called BEFORE agent routing to ensure:
  - Installed apps are preferred over web for "open" verbs
  - Web is only chosen when explicitly requested OR no local target found
  - Resolution confidence is tracked and stored

Design principles:
  - Fast (cached app registry, no LLM calls in hot path)
  - Local-first (installed > running > web)
  - Hinglish-aware alias expansion
  - Explicit "website" keyword forces WEB even if app is installed
  - No modification to existing modules — pure addition
"""

from __future__ import annotations

import re
import time
import logging
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("nova.target_resolver")


# ═══════════════════════════════════════════════════════════════════
# TARGET TYPES
# ═══════════════════════════════════════════════════════════════════

class TargetType(str, Enum):
    LOCAL_APPLICATION  = "LOCAL_APPLICATION"
    WEB_APPLICATION    = "WEB_APPLICATION"
    BROWSER_TAB        = "BROWSER_TAB"
    FILE               = "FILE"
    FOLDER             = "FOLDER"
    PROJECT            = "PROJECT"
    PROCESS            = "PROCESS"
    WINDOW             = "WINDOW"
    DATABASE           = "DATABASE"
    DEVICE             = "DEVICE"
    DOCUMENT           = "DOCUMENT"
    ACCOUNT            = "ACCOUNT"
    ONLINE_RESOURCE    = "ONLINE_RESOURCE"
    CURRENT_TASK       = "CURRENT_TASK"
    PREVIOUS_TASK      = "PREVIOUS_TASK"
    UNKNOWN            = "UNKNOWN"


class TargetConfidence(str, Enum):
    HIGH    = "HIGH"    # 0.85+   — execute without asking
    MEDIUM  = "MEDIUM"  # 0.60-0.84 — proceed but log
    LOW     = "LOW"     # 0.40-0.59 — ask user if target matters
    NONE    = "NONE"    # <0.40  — cannot resolve


@dataclass
class TargetResolution:
    """
    Authoritative result of target resolution for one user request.
    All routing decisions are made from this object, never from raw message text.
    """
    entity: str                          # Raw extracted entity name
    canonical_name: str                  # Resolved canonical name
    resolved_target: str                 # Executable path, URL, or identifier
    type: TargetType = TargetType.UNKNOWN
    confidence: float = 0.0              # 0.0-1.0
    confidence_level: TargetConfidence = TargetConfidence.NONE
    evidence: List[str] = field(default_factory=list)
    source: str = ""                     # "registry", "winreg", "start_menu", "alias_map", "web_map"
    is_running: bool = False
    is_installed: bool = False
    executable_path: str = ""
    web_url: str = ""
    app_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    resolved_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity": self.entity,
            "canonical_name": self.canonical_name,
            "resolved_target": self.resolved_target,
            "type": self.type.value if isinstance(self.type, TargetType) else str(self.type),
            "confidence": self.confidence,
            "confidence_level": self.confidence_level.value if isinstance(self.confidence_level, TargetConfidence) else str(self.confidence_level),
            "evidence": self.evidence,
            "source": self.source,
            "is_running": self.is_running,
            "is_installed": self.is_installed,
            "executable_path": self.executable_path,
            "web_url": self.web_url,
            "app_id": self.app_id,
        }


# ═══════════════════════════════════════════════════════════════════
# ALIAS REGISTRY
# Hinglish + English aliases → canonical app names
# ═══════════════════════════════════════════════════════════════════

# Format: alias_lowercase → canonical_name
_ALIAS_MAP: Dict[str, str] = {
    # Instagram
    "insta":             "Instagram",
    "ig":                "Instagram",
    "instagram":         "Instagram",
    # WhatsApp
    "whatsapp":          "WhatsApp",
    "whatsapp desktop":  "WhatsApp",
    "wa":                "WhatsApp",
    "wp":                "WhatsApp",
    # Spotify
    "spotify":           "Spotify",
    # VS Code
    "vs code":           "Visual Studio Code",
    "vscode":            "Visual Studio Code",
    "code":              "Visual Studio Code",
    "visual studio code":"Visual Studio Code",
    # Chrome
    "chrome":            "Google Chrome",
    "google chrome":     "Google Chrome",
    "google browser":    "Google Chrome",
    # Microsoft Edge
    "edge":              "Microsoft Edge",
    "msedge":            "Microsoft Edge",
    "microsoft edge":    "Microsoft Edge",
    # Discord
    "discord":           "Discord",
    # Telegram
    "telegram":          "Telegram",
    # Zoom
    "zoom":              "Zoom",
    # Teams
    "teams":             "Microsoft Teams",
    "ms teams":          "Microsoft Teams",
    # Slack
    "slack":             "Slack",
    # YouTube Music / YouTube — web only, no desktop app commonly
    # Notepad
    "notepad":           "Notepad",
    "notes":             "Notepad",
    # Calculator
    "calculator":        "Calculator",
    "calc":              "Calculator",
    "hisaab":            "Calculator",
    # VLC
    "vlc":               "VLC media player",
    "vlc player":        "VLC media player",
    # Steam
    "steam":             "Steam",
    # Notion
    "notion":            "Notion",
    # Obsidian
    "obsidian":          "Obsidian",
    # Figma
    "figma":             "Figma",
    # Postman
    "postman":           "Postman",
    # FileZilla
    "filezilla":         "FileZilla",
    # OBS
    "obs":               "OBS Studio",
    "obs studio":        "OBS Studio",
    # Paint
    "paint":             "Microsoft Paint",
    "ms paint":          "Microsoft Paint",
    # Snipping Tool
    "snipping tool":     "Snipping Tool",
    "snip":              "Snipping Tool",
    # Word
    "word":              "Microsoft Word",
    "ms word":           "Microsoft Word",
    # Excel
    "excel":             "Microsoft Excel",
    "ms excel":          "Microsoft Excel",
    # PowerPoint
    "powerpoint":        "Microsoft PowerPoint",
    "ppt":               "Microsoft PowerPoint",
    # Outlook
    "outlook":           "Microsoft Outlook",
    # Windows Explorer
    "explorer":          "File Explorer",
    "file explorer":     "File Explorer",
    "files":             "File Explorer",
    # Task Manager
    "task manager":      "Task Manager",
    # Settings
    "settings":          "Settings",
    # Control Panel
    "control panel":     "Control Panel",
}

# Web-only entities — these should NEVER be resolved to local apps
_WEB_ONLY_ENTITIES: Set[str] = {
    "youtube", "gmail", "google", "bing", "duckduckgo", "github",
    "stackoverflow", "twitter", "x", "facebook", "linkedin", "reddit",
    "pinterest", "tiktok", "netflix", "amazon prime", "hotstar",
    "disney+", "twitch", "chatgpt", "openai", "claude", "gemini",
    "perplexity", "amazon", "flipkart", "myntra", "meesho",
    "gaana", "jiosaavn", "paytm", "phonepe", "google drive",
    "google docs", "google sheets", "notion web", "vercel", "netlify",
    "aws", "replit", "huggingface",
}

# Web URLs for web-only entities
_WEB_URL_MAP: Dict[str, str] = {
    "youtube":        "https://www.youtube.com",
    "gmail":          "https://mail.google.com",
    "google":         "https://www.google.com",
    "twitter":        "https://twitter.com",
    "x":              "https://x.com",
    "facebook":       "https://www.facebook.com",
    "linkedin":       "https://www.linkedin.com",
    "reddit":         "https://www.reddit.com",
    "netflix":        "https://www.netflix.com",
    "amazon prime":   "https://www.primevideo.com",
    "hotstar":        "https://www.hotstar.com",
    "github":         "https://github.com",
    "stackoverflow":  "https://stackoverflow.com",
    "chatgpt":        "https://chat.openai.com",
    "instagram":      "https://www.instagram.com",
    "whatsapp":       "https://web.whatsapp.com",
    "spotify":        "https://open.spotify.com",
    "telegram":       "https://web.telegram.org",
    "discord":        "https://discord.com",
}

# Explicit "website" forcing keywords
_WEB_FORCE_KEYWORDS = [
    "website", "web", "browser mein", "browser me", "chrome mein", "chrome me",
    "online", "internet pe", "internet par", "browser pe", "browser par",
    "web page", "webpage", "site",
]

# Explicit "app" forcing keywords  
_APP_FORCE_KEYWORDS = [
    "app", "application", "installed", "install kiya", "install hua",
    "install kiya hua", "app kholo", "app chalao", "app open", "desktop app",
    "local app",
]


# ═══════════════════════════════════════════════════════════════════
# ENTITY EXTRACTOR
# Extracts the primary entity name from Hinglish+English message
# ═══════════════════════════════════════════════════════════════════

class EntityExtractor:
    """
    Extracts the primary target entity from a natural language message.
    Handles Hinglish + English patterns.
    
    Examples:
      "Instagram chalao" → "Instagram"
      "Insta ki website kholo" → "Insta"
      "Maine VS Code install kiya, open karo" → "VS Code"
      "Spotify band karo" → "Spotify"
    """

    # Common action verbs that precede entity names
    _PRE_VERBS = re.compile(
        r'\b(open|kholo|kholdo|launch|start|chalu|chalao|chala|band|close|dekho|'
        r'show|dikhao|run|execute|install|uninstall|switch|use|visit|go\s+to|'
        r'navigate|load|browse|jaao|jao|maine|mera|meri)\s+',
        re.IGNORECASE,
    )

    # Common action verbs that FOLLOW entity names
    _POST_VERBS = re.compile(
        r'\s+(chalao|kholo|kholdo|open|launch|start|chalu|chala|band|close|'
        r'karo|kar|kar\s+do|dekho|dikhao|run|execute|install|switch|use|'
        r'ki\s+website|ki\s+app|wala|wali|pe\s+jao|pe\s+jaao)',
        re.IGNORECASE,
    )

    def extract(self, message: str) -> List[str]:
        """
        Returns a list of candidate entity names from the message,
        most specific first.
        """
        candidates = []
        msg = message.strip()
        msg_lower = msg.lower()

        # 1. Check against known aliases directly
        for alias in sorted(_ALIAS_MAP.keys(), key=len, reverse=True):
            if alias in msg_lower:
                candidates.append(_ALIAS_MAP[alias])
                break

        # 2. Check against web-only entities
        for entity in sorted(_WEB_ONLY_ENTITIES, key=len, reverse=True):
            if entity in msg_lower:
                if entity not in [c.lower() for c in candidates]:
                    candidates.append(entity.title())
                break

        # 3. Extract noun after action verb
        pre_match = self._PRE_VERBS.search(msg)
        if pre_match:
            rest = msg[pre_match.end():].strip()
            # Take first 1-3 words
            words = rest.split()[:3]
            if words:
                entity_guess = " ".join(w for w in words if len(w) > 1 and not re.match(
                    r'^(karo|kar|do|lo|le|na|hai|se|me|mein|pe|par|ki|ke|ka)$', w, re.I
                ))
                if entity_guess and len(entity_guess) > 1:
                    candidates.append(entity_guess.strip())

        return [c for c in candidates if c]


# ═══════════════════════════════════════════════════════════════════
# TARGET RESOLUTION ENGINE
# ═══════════════════════════════════════════════════════════════════

class TargetResolutionEngine:
    """
    Resolves user entities to concrete targets with type and confidence.
    
    Resolution priority:
    1. Explicit web intent ("website kholo") → WEB immediately
    2. Explicit app intent ("app chalao") → LOCAL first
    3. Locally installed application found → LOCAL_APPLICATION
    4. Web-only entity (YouTube, Gmail) → WEB_APPLICATION
    5. Website in URL map → WEB_APPLICATION
    6. Unknown → UNKNOWN with LOW confidence
    
    Caches app registry for 60s to avoid repeated filesystem scans.
    """

    _REGISTRY_TTL = 60.0   # seconds
    _RUNNING_TTL  = 5.0    # seconds

    def __init__(self):
        self._entity_extractor = EntityExtractor()
        self._registry_cache: Optional[Dict] = None
        self._registry_cached_at: float = 0.0
        self._running_cache: Optional[List] = None
        self._running_cached_at: float = 0.0
        self._lock = threading.Lock()
        logger.info("[TARGET_RESOLVER] TargetResolutionEngine initialized")

    # ── Public API ──────────────────────────────────────────────────

    def resolve(
        self,
        message: str,
        session_context: Optional[Dict[str, Any]] = None,
    ) -> TargetResolution:
        """
        Main entry point. Resolves the primary entity in `message` to a
        concrete TargetResolution with type and confidence.
        
        Args:
            message: Raw user message (Hinglish or English)
            session_context: Current session working memory dict
        
        Returns:
            TargetResolution with all fields populated
        """
        session_context = session_context or {}
        msg_lower = message.lower()

        # Step 1: Check for explicit web forcing
        is_web_forced = any(kw in msg_lower for kw in _WEB_FORCE_KEYWORDS)
        is_app_forced = any(kw in msg_lower for kw in _APP_FORCE_KEYWORDS)

        # Step 2: Extract entities
        entities = self._entity_extractor.extract(message)
        if not entities:
            return self._make_unknown(message, "No entity extracted")

        primary_entity = entities[0]
        canonical = self._to_canonical(primary_entity)

        logger.debug(
            "[TARGET_RESOLVER] entity=%r canonical=%r web_forced=%s app_forced=%s",
            primary_entity, canonical, is_web_forced, is_app_forced,
        )

        # Step 3: If web explicitly requested → skip local check
        if is_web_forced and not is_app_forced:
            url = self._get_web_url(canonical)
            return TargetResolution(
                entity=primary_entity,
                canonical_name=canonical,
                resolved_target=url or f"https://www.google.com/search?q={canonical}",
                type=TargetType.WEB_APPLICATION,
                confidence=0.95,
                confidence_level=TargetConfidence.HIGH,
                evidence=["explicit web keyword in message"],
                source="web_force",
                web_url=url or "",
            )

        # Step 4: Web-only entities — always resolve to web (unless app forced)
        canonical_lower = canonical.lower()
        if canonical_lower in _WEB_ONLY_ENTITIES and not is_app_forced:
            url = _WEB_URL_MAP.get(canonical_lower, "")
            return TargetResolution(
                entity=primary_entity,
                canonical_name=canonical,
                resolved_target=url or f"https://www.google.com/search?q={canonical}",
                type=TargetType.WEB_APPLICATION,
                confidence=0.90,
                confidence_level=TargetConfidence.HIGH,
                evidence=["web-only entity in known map"],
                source="web_only_map",
                web_url=url,
            )

        # Step 5: Search local application registry
        local = self._find_local_app(canonical)
        if local:
            rec = local
            confidence = 0.90 if is_app_forced else 0.80

            # Check if it's also currently running
            running = self._find_running_app(canonical)
            is_running = running is not None

            evidence = [f"found in {rec.get('source', 'registry')}"]
            if is_app_forced:
                evidence.append("user explicitly requested installed app")
            if is_running:
                evidence.append("application is currently running")
                confidence = min(confidence + 0.08, 1.0)

            return TargetResolution(
                entity=primary_entity,
                canonical_name=canonical,
                resolved_target=rec.get("executable_path") or rec.get("executablePath") or rec.get("display_name") or rec.get("displayName", canonical),
                type=TargetType.LOCAL_APPLICATION,
                confidence=confidence,
                confidence_level=self._confidence_level(confidence),
                evidence=evidence,
                source=rec.get("source", "registry"),
                is_installed=True,
                is_running=is_running,
                executable_path=rec.get("executable_path") or rec.get("executablePath", ""),
                app_id=rec.get("app_id") or rec.get("appId", ""),
                metadata=rec,
            )

        # Step 6: Fall back to web resolution
        url = self._get_web_url(canonical)
        if url:
            return TargetResolution(
                entity=primary_entity,
                canonical_name=canonical,
                resolved_target=url,
                type=TargetType.WEB_APPLICATION,
                confidence=0.75,
                confidence_level=TargetConfidence.MEDIUM,
                evidence=["not found locally, resolved to web URL"],
                source="web_url_map",
                web_url=url,
            )

        # Step 7: Unknown
        return self._make_unknown(primary_entity, "entity not found locally or in web map")

    def resolve_entity(self, entity_name: str) -> TargetResolution:
        """Resolve a known entity name directly (no message parsing)."""
        canonical = self._to_canonical(entity_name)
        return self.resolve(canonical)

    def is_locally_installed(self, entity_name: str) -> bool:
        """Quick check: is this entity installed as a local application?"""
        canonical = self._to_canonical(entity_name)
        return self._find_local_app(canonical) is not None

    def is_web_only(self, entity_name: str) -> bool:
        """Check if entity is web-only (never has a local desktop app)."""
        return entity_name.lower() in _WEB_ONLY_ENTITIES

    # ── Internal Helpers ────────────────────────────────────────────

    def _to_canonical(self, raw: str) -> str:
        """Resolves alias to canonical app name."""
        low = raw.strip().lower()
        return _ALIAS_MAP.get(low, raw.strip().title())

    def _confidence_level(self, score: float) -> TargetConfidence:
        if score >= 0.85:
            return TargetConfidence.HIGH
        elif score >= 0.60:
            return TargetConfidence.MEDIUM
        elif score >= 0.40:
            return TargetConfidence.LOW
        return TargetConfidence.NONE

    def _get_web_url(self, canonical: str) -> str:
        """Get web URL for a canonical entity name."""
        low = canonical.lower()
        return _WEB_URL_MAP.get(low, "")

    def _get_registry(self) -> Dict[str, Any]:
        """Returns cached application registry (TTL: 60s)."""
        now = time.time()
        with self._lock:
            if self._registry_cache is None or (now - self._registry_cached_at) > self._REGISTRY_TTL:
                try:
                    from modules.agent import get_app_registry
                    self._registry_cache = get_app_registry()
                    self._registry_cached_at = now
                    logger.debug("[TARGET_RESOLVER] App registry refreshed (%d apps)", len(self._registry_cache))
                except Exception as e:
                    logger.warning("[TARGET_RESOLVER] App registry unavailable: %s", e)
                    self._registry_cache = {}
            return self._registry_cache or {}

    def _get_running_apps(self) -> List[Dict[str, Any]]:
        """Returns cached list of running applications (TTL: 5s)."""
        now = time.time()
        with self._lock:
            if self._running_cache is None or (now - self._running_cached_at) > self._RUNNING_TTL:
                try:
                    from modules.agent import list_running_applications
                    self._running_cache = list_running_applications()
                    self._running_cached_at = now
                except Exception as e:
                    logger.debug("[TARGET_RESOLVER] Running apps unavailable: %s", e)
                    self._running_cache = []
            return self._running_cache or []

    def _find_local_app(self, canonical_name: str) -> Optional[Dict[str, Any]]:
        """
        Search local application registry for a matching app.
        Tries: exact display name, alias match, partial match.
        Returns AppRecord dict or None.
        """
        registry = self._get_registry()
        name_lower = canonical_name.lower().strip()
        if not name_lower:
            return None

        def _rec_display_name(rec) -> str:
            if hasattr(rec, "display_name") and rec.display_name:
                return str(rec.display_name)
            if hasattr(rec, "to_dict"):
                d = rec.to_dict()
                return str(d.get("displayName") or d.get("display_name") or "")
            if isinstance(rec, dict):
                return str(rec.get("displayName") or rec.get("display_name") or "")
            return ""

        def _rec_aliases(rec) -> List[str]:
            if hasattr(rec, "aliases") and rec.aliases:
                return list(rec.aliases)
            if hasattr(rec, "to_dict"):
                d = rec.to_dict()
                return list(d.get("aliases") or [])
            if isinstance(rec, dict):
                return list(rec.get("aliases") or [])
            return []

        def _rec_app_id(rec, default_id: str = "") -> str:
            if hasattr(rec, "app_id") and rec.app_id:
                return str(rec.app_id)
            if hasattr(rec, "to_dict"):
                d = rec.to_dict()
                return str(d.get("appId") or d.get("app_id") or default_id)
            if isinstance(rec, dict):
                return str(rec.get("appId") or rec.get("app_id") or default_id)
            return default_id

        def _to_rec_dict(rec) -> Dict[str, Any]:
            if hasattr(rec, "to_dict"):
                return rec.to_dict()
            return dict(rec)

        # 1. Exact display name match
        for rec in registry.values():
            dname = _rec_display_name(rec).lower()
            if dname and dname == name_lower:
                return _to_rec_dict(rec)

        # 2. Alias match
        for rec in registry.values():
            aliases = _rec_aliases(rec)
            if any(a.lower() == name_lower for a in aliases):
                return _to_rec_dict(rec)

        # 3. App ID match
        target_app_id = name_lower.replace(" ", "_")
        for app_id, rec in registry.items():
            if app_id.lower() == target_app_id or _rec_app_id(rec).lower() == target_app_id:
                return _to_rec_dict(rec)

        # 4. Partial word-overlap match (strict: all query words must match)
        name_words = set(name_lower.split())
        best_match = None
        best_score = 0.0
        for rec in registry.values():
            dname = _rec_display_name(rec).lower()
            if not dname:
                continue
            dname_words = set(dname.split())
            common = name_words & dname_words
            if common and len(common) >= len(name_words):
                score = len(common) / max(len(name_words), len(dname_words))
                if score > best_score and score >= 0.6:
                    best_score = score
                    best_match = _to_rec_dict(rec)
        if best_match:
            return best_match

        # 5. Substring match on display name (strict: length >= 3, no empty strings)
        if len(name_lower) >= 3:
            for rec in registry.values():
                dname = _rec_display_name(rec).lower()
                if dname and len(dname) >= 3:
                    if name_lower == dname or name_lower in dname:
                        return _to_rec_dict(rec)

        return None

    def _find_running_app(self, canonical_name: str) -> Optional[Dict[str, Any]]:
        """Check if app is currently running. Returns running app info or None."""
        running = self._get_running_apps()
        name_lower = canonical_name.lower().strip()
        if not name_lower or len(name_lower) < 2:
            return None
        for app in running:
            if isinstance(app, dict):
                dname = (app.get("display_name") or app.get("displayName") or "").lower()
                proc = (app.get("process_name") or app.get("processName") or "").lower()
                if (dname and name_lower in dname) or (proc and name_lower in proc):
                    return app
        return None

    def _make_unknown(self, entity: str, reason: str) -> TargetResolution:
        return TargetResolution(
            entity=entity,
            canonical_name=entity,
            resolved_target="",
            type=TargetType.UNKNOWN,
            confidence=0.0,
            confidence_level=TargetConfidence.NONE,
            evidence=[reason],
            source="none",
        )


# ═══════════════════════════════════════════════════════════════════
# INTENT CLASSIFIER
# Determines whether user wants to: LAUNCH, CLOSE, SEARCH, BROWSE, etc.
# ═══════════════════════════════════════════════════════════════════

class IntentType(str, Enum):
    LAUNCH  = "LAUNCH"   # open/chalao/start
    CLOSE   = "CLOSE"    # close/band karo/hatao
    SEARCH  = "SEARCH"   # dhundho/search/find
    BROWSE  = "BROWSE"   # visit website/go to URL
    SWITCH  = "SWITCH"   # switch to/upar jao
    CREATE  = "CREATE"   # bana/create/make
    UNKNOWN = "UNKNOWN"


_LAUNCH_PATTERNS = re.compile(
    r'\b(open|kholo|kholdo|launch|start|chalu|chalao|chala|laga|lagao|run|chalana|chala\s+do)\b',
    re.IGNORECASE,
)
_CLOSE_PATTERNS = re.compile(
    r'\b(close|band|hatao|shut|exit|quit|band\s+karo|band\s+kar\s+do|close\s+karo)\b',
    re.IGNORECASE,
)
_SEARCH_PATTERNS = re.compile(
    r'\b(search|dhundh|find|google|bing|khojo|dhundho|dekho)\b',
    re.IGNORECASE,
)
_BROWSE_PATTERNS = re.compile(
    r'\b(website|web|browse|visit|go\s+to|navigate|browser\s+mein|online)\b',
    re.IGNORECASE,
)
_CREATE_PATTERNS = re.compile(
    r'\b(bana|banao|create|make|build|generate|likh|likho|write)\b',
    re.IGNORECASE,
)


def classify_intent(message: str) -> IntentType:
    """Classify the action intent from a user message."""
    if _CLOSE_PATTERNS.search(message):
        return IntentType.CLOSE
    if _BROWSE_PATTERNS.search(message):
        return IntentType.BROWSE
    if _SEARCH_PATTERNS.search(message):
        return IntentType.SEARCH
    if _LAUNCH_PATTERNS.search(message):
        return IntentType.LAUNCH
    if _CREATE_PATTERNS.search(message):
        return IntentType.CREATE
    return IntentType.UNKNOWN


# ═══════════════════════════════════════════════════════════════════
# SINGLETON ACCESS
# ═══════════════════════════════════════════════════════════════════

_resolver: Optional[TargetResolutionEngine] = None
_resolver_lock = threading.Lock()


def get_target_resolver() -> TargetResolutionEngine:
    """Returns the canonical TargetResolutionEngine singleton. Thread-safe."""
    global _resolver
    if _resolver is None:
        with _resolver_lock:
            if _resolver is None:
                _resolver = TargetResolutionEngine()
    return _resolver


def resolve_target(message: str, session_context: Optional[Dict[str, Any]] = None) -> TargetResolution:
    """Convenience function: resolve message to TargetResolution."""
    return get_target_resolver().resolve(message, session_context)


def is_local_app(entity_name: str) -> bool:
    """Quick check: is this entity a locally installed application?"""
    return get_target_resolver().is_locally_installed(entity_name)
