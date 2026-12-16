"""
NOVA Context Engine & Target Memory Subsystem
=============================================
Live persistent context, target memory with lifecycle invalidation,
loop tasking, and semantic pronoun/reference resolution.

Implements Rules 13-18 & 53-55 from the Nova Master Specification:
  - Live Task Context (Goal, Subtask, App, Window, Tab, Page, File, Folder, DB, etc.)
  - Context Continuity across conversation turns
  - Target Memory with confidence, state, ownership, and invalidation on close
  - Semantic Reference Resolution (Hinglish + English: isko/usko/ye/that/it/wahi/same/left wala...)
  - Loop Tasking (e.g. YouTube open -> search Jethalal in same tab -> close that tab)
"""

from __future__ import annotations

import os
import re
import json
import time
import uuid
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

logger = logging.getLogger("nova.context_engine")


# ══════════════════════════════════════════════════════════════════
# Application Context Model & Manager (Spec Section 8)
# ══════════════════════════════════════════════════════════════════

@dataclass
class ApplicationContext:
    """
    Spec Section 8: Maintain a context object per active application.
    Tracks OS application state, process PID, HWND, capabilities, and task ownership.
    """
    application: str                  # e.g., "notepad", "whatsapp", "chrome", "code"
    process: str = ""                 # e.g., "notepad.exe", "chrome.exe"
    pid: int = 0
    window_id: Any = None             # HWND on Windows
    title: str = ""                   # Window title e.g. "*Untitled - Notepad"
    path: str = ""                    # Executable path or project path
    capabilities: List[str] = field(default_factory=list) # e.g. ["typing", "shortcuts", "tabs"]
    focused: bool = False
    previously_focused: bool = False
    current_task: str = ""            # Task ID owning this app
    last_action: str = ""             # e.g. "type_note", "search", "open"
    last_result: Dict[str, Any] = field(default_factory=dict)
    last_known_state: Dict[str, Any] = field(default_factory=dict)
    screen_reference: Optional[Dict[str, Any]] = None
    target_elements: List[Dict[str, Any]] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "application": self.application,
            "process": self.process,
            "pid": self.pid,
            "window_id": self.window_id,
            "title": self.title,
            "path": self.path,
            "capabilities": list(self.capabilities),
            "focused": self.focused,
            "previously_focused": self.previously_focused,
            "current_task": self.current_task,
            "last_action": self.last_action,
            "last_result": self.last_result,
            "last_known_state": self.last_known_state,
            "screen_reference": self.screen_reference,
            "target_elements": self.target_elements,
            "timestamp": self.timestamp,
        }


@dataclass
class GroundedTarget:
    """
    Spec Section 13: Every interactive action needs a grounded target.
    Target record: type, identity, location, confidence, source, application, window, timestamp, ttl.
    """
    target_id: str = field(default_factory=lambda: f"gt_{uuid.uuid4().hex[:8]}")
    target_type: str = "element"  # element, window, button, field, tab, menu, file, folder, process, app, search_result, message_box
    identity: str = ""            # name / selector / text
    location: Optional[Tuple[int, int]] = None
    confidence: float = 1.0
    source: str = "structured"    # "dom", "accessibility", "win32", "entity_graph", "user_input"
    application: str = ""
    window: str = ""
    timestamp: float = field(default_factory=time.time)
    ttl: float = 300.0            # Valid for 300s by default; search results / dialogs have shorter TTL
    state: str = "VALID"          # "VALID", "STALE", "INVALIDATED", "CONSUMED"

    def is_valid(self, current_app: str = "") -> bool:
        if self.state != "VALID":
            return False
        if time.time() - self.timestamp > self.ttl:
            self.state = "STALE"
            return False
        if current_app and self.application and current_app.lower() != self.application.lower():
            # In-app targets like search results or fields become stale if user switched apps
            if self.target_type in ("element", "button", "field", "search_result", "tab"):
                return False
        return True

    def invalidate(self, reason: str = "invalidated") -> None:
        self.state = "INVALIDATED"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_id": self.target_id,
            "target_type": self.target_type,
            "identity": self.identity,
            "location": self.location,
            "confidence": self.confidence,
            "source": self.source,
            "application": self.application,
            "window": self.window,
            "timestamp": self.timestamp,
            "ttl": self.ttl,
            "state": self.state,
        }


# ══════════════════════════════════════════════════════════════════
# Media, Result-List, Document, Communication & Terminal Models (Spec 6.0 Sections 4, 5, 8, 21-28)
# ══════════════════════════════════════════════════════════════════

@dataclass
class MediaState:
    """Spec 6.0 Section 22: Media State Model for YouTube, Spotify, VLC, video players."""
    title: str = ""
    source: str = ""                    # e.g. "YouTube", "Spotify", "VLC"
    player: str = ""
    playing: bool = False
    paused: bool = False
    fullscreen: bool = False
    volume: int = 100                   # 0 - 100
    muted: bool = False
    progress: str = ""
    duration: str = ""
    url: str = ""
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "source": self.source,
            "player": self.player,
            "playing": self.playing,
            "paused": self.paused,
            "fullscreen": self.fullscreen,
            "volume": self.volume,
            "muted": self.muted,
            "progress": self.progress,
            "duration": self.duration,
            "url": self.url,
            "updated_at": self.updated_at,
        }


@dataclass
class SearchResultItem:
    """Spec 6.0 Section 8: Single structured search/list result item."""
    index: int = 1
    title: str = ""
    url: str = ""
    snippet: str = ""
    target_id: str = field(default_factory=lambda: f"sri_{uuid.uuid4().hex[:8]}")
    author_or_channel: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "target_id": self.target_id,
            "author_or_channel": self.author_or_channel,
            "metadata": self.metadata,
        }


@dataclass
class SearchResultList:
    """Spec 6.0 Section 8 & 21: Search Result Versioning & Result-List Memory."""
    query: str = ""
    version: int = 1
    source: str = "web"                 # "youtube", "google", "file_explorer", "whatsapp"
    items: List[SearchResultItem] = field(default_factory=list)
    active_item_index: Optional[int] = None
    timestamp: float = field(default_factory=time.time)
    is_stale: bool = False

    def get_item(self, index: int) -> Optional[SearchResultItem]:
        if self.is_stale:
            return None
        for it in self.items:
            if it.index == index:
                return it
        if 1 <= index <= len(self.items):
            return self.items[index - 1]
        return None

    def invalidate(self) -> None:
        self.is_stale = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "version": self.version,
            "source": self.source,
            "items": [it.to_dict() for it in self.items],
            "active_item_index": self.active_item_index,
            "timestamp": self.timestamp,
            "is_stale": self.is_stale,
        }


@dataclass
class DocumentState:
    """Spec 6.0 Section 25: Filesystem & Active Document State."""
    app: str = "notepad"
    file_path: str = ""
    title: str = "Untitled"
    content_preview: str = ""
    is_dirty: bool = False
    last_saved_ts: float = 0.0
    editor: str = "notepad"
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app": self.app,
            "file_path": self.file_path,
            "title": self.title,
            "content_preview": self.content_preview,
            "is_dirty": self.is_dirty,
            "last_saved_ts": self.last_saved_ts,
            "editor": self.editor,
            "updated_at": self.updated_at,
        }


@dataclass
class CommunicationState:
    """Spec 6.0 Section 28: Communication Context (WhatsApp/Email)."""
    app: str = "whatsapp"
    current_contact: str = ""
    current_thread: str = ""
    draft_text: str = ""
    last_message: str = ""
    recipient: str = ""
    send_state: str = "idle"            # "idle", "drafting", "sent", "failed"
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app": self.app,
            "current_contact": self.current_contact,
            "current_thread": self.current_thread,
            "draft_text": self.draft_text,
            "last_message": self.last_message,
            "recipient": self.recipient,
            "send_state": self.send_state,
            "updated_at": self.updated_at,
        }


@dataclass
class TerminalState:
    """Spec 6.0 Section 27: Terminal State Model."""
    terminal: str = "powershell"
    shell: str = "powershell"
    cwd: str = ""
    last_command: str = ""
    last_output: str = ""
    exit_code: int = 0
    pid: int = 0
    running_command: str = ""
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "terminal": self.terminal,
            "shell": self.shell,
            "cwd": self.cwd,
            "last_command": self.last_command,
            "last_output": self.last_output,
            "exit_code": self.exit_code,
            "pid": self.pid,
            "running_command": self.running_command,
            "updated_at": self.updated_at,
        }


@dataclass
class SemanticActionRecord:
    """Spec 6.0 Section 11, 12, 13: Semantic Action History & State Transition."""
    action_id: str = field(default_factory=lambda: f"act_{uuid.uuid4().hex[:8]}")
    action_type: str = ""
    target: str = ""
    description: str = ""               # Semantic description e.g. "Opened third YouTube search result"
    before_state: Dict[str, Any] = field(default_factory=dict)
    after_state: Dict[str, Any] = field(default_factory=dict)
    verification_evidence: List[str] = field(default_factory=list)
    verified: bool = False
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action_id": self.action_id,
            "action_type": self.action_type,
            "target": self.target,
            "description": self.description,
            "before_state": self.before_state,
            "after_state": self.after_state,
            "verification_evidence": self.verification_evidence,
            "verified": self.verified,
            "timestamp": self.timestamp,
        }


# ══════════════════════════════════════════════════════════════════
# Semantic Cursor, Result Collection, UI Scene & Action Ledger (Spec 7.0 Sections 2-7, 12, 13)
# ══════════════════════════════════════════════════════════════════

@dataclass
class SemanticCursor:
    """
    Spec 7.0 Section 2 & 3: Generic Semantic Cursor Model.
    Represents what live object the user is currently referring to across
    web, desktop, files, documents, VS Code, media, WhatsApp, email, Windows UI.
    """
    cursor_id: str = field(default_factory=lambda: f"cur_{uuid.uuid4().hex[:8]}")
    entity_type: str = "SEARCH_RESULT"  # APPLICATION, WINDOW, TAB, PAGE, BUTTON, INPUT, MENU, RESULT, SEARCH_RESULT, VIDEO, AUDIO, FILE, FOLDER, PROJECT, DOCUMENT, SHEET, CELL, CONTACT, CHAT, MESSAGE, PROCESS, SERVICE, DEVICE, SETTING, TERMINAL, DATABASE, RECORD
    entity_id: str = ""
    application: str = ""
    window_id: Any = None
    tab_id: Any = None
    page: str = ""
    parent_entity: Optional[str] = None
    children: List[str] = field(default_factory=list)
    relation: str = ""
    last_action: str = ""
    last_verified_state: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    source: str = "structured"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 300.0)

    def is_valid(self) -> bool:
        return time.time() < self.expires_at and self.confidence >= 0.3

    def touch(self, ttl: float = 300.0) -> None:
        self.updated_at = time.time()
        self.expires_at = self.updated_at + ttl

    def update(
        self,
        entity_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        application: Optional[str] = None,
        window_id: Any = None,
        tab_id: Any = None,
        page: Optional[str] = None,
        last_action: Optional[str] = None,
        last_verified_state: Optional[Dict[str, Any]] = None,
        confidence: Optional[float] = None,
        source: Optional[str] = None,
        ttl: float = 300.0,
    ) -> None:
        if entity_id is not None:
            self.entity_id = entity_id
        if entity_type is not None:
            self.entity_type = entity_type
        if application is not None:
            self.application = application
        if window_id is not None:
            self.window_id = window_id
        if tab_id is not None:
            self.tab_id = tab_id
        if page is not None:
            self.page = page
        if last_action is not None:
            self.last_action = last_action
        if last_verified_state is not None:
            self.last_verified_state = last_verified_state
        if confidence is not None:
            self.confidence = confidence
        if source is not None:
            self.source = source
        self.touch(ttl)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cursorId": self.cursor_id,
            "entityType": self.entity_type,
            "entityId": self.entity_id,
            "application": self.application,
            "windowId": self.window_id,
            "tabId": self.tab_id,
            "page": self.page,
            "parentEntity": self.parent_entity,
            "children": list(self.children),
            "relation": self.relation,
            "lastAction": self.last_action,
            "lastVerifiedState": self.last_verified_state,
            "confidence": self.confidence,
            "source": self.source,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "expiresAt": self.expires_at,
        }


@dataclass
class ResultCollection:
    """
    Spec 7.0 Section 12 & 13: Generic Result Collection Model.
    Exposes stable semantic indexing for lists (YouTube, Google, Explorer, WhatsApp, etc.)
    """
    collection_id: str = field(default_factory=lambda: f"rc_{uuid.uuid4().hex[:8]}")
    type: str = "SEARCH_RESULT"
    source: str = "web"
    query: str = ""
    items: List[Dict[str, Any]] = field(default_factory=list)
    ordering: str = "rank"
    page: int = 1
    timestamp: float = field(default_factory=time.time)
    validity: bool = True
    current_selection: Optional[int] = None

    def get_item(self, index: int) -> Optional[Dict[str, Any]]:
        if not self.validity:
            return None
        for it in self.items:
            if it.get("index") == index:
                return it
        if 1 <= index <= len(self.items):
            return self.items[index - 1]
        return None

    def set_selection(self, index: int) -> None:
        self.current_selection = index

    def invalidate(self) -> None:
        self.validity = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collectionId": self.collection_id,
            "type": self.type,
            "source": self.source,
            "query": self.query,
            "items": list(self.items),
            "ordering": self.ordering,
            "page": self.page,
            "timestamp": self.timestamp,
            "validity": self.validity,
            "currentSelection": self.current_selection,
        }


@dataclass
class UIScene:
    """
    Spec 7.0 Section 4 & 5: Interaction Scene Model.
    Represents the live scene context (application, window, tab, page, query, results, cursor, media, focus).
    """
    application: str = ""
    window: str = ""
    tab: str = ""
    url: str = ""
    page: str = ""
    query: str = ""
    results: Optional[ResultCollection] = None
    semantic_cursor: Optional[SemanticCursor] = None
    current_media: Optional[MediaState] = None
    focus: str = ""
    version: int = 1
    timestamp: float = field(default_factory=time.time)
    is_stale: bool = False

    def mark_stale(self) -> None:
        self.is_stale = True
        if self.results:
            self.results.invalidate()

    def rebuild(
        self,
        application: Optional[str] = None,
        window: Optional[str] = None,
        tab: Optional[str] = None,
        url: Optional[str] = None,
        page: Optional[str] = None,
        query: Optional[str] = None,
        results: Optional[ResultCollection] = None,
        semantic_cursor: Optional[SemanticCursor] = None,
        current_media: Optional[MediaState] = None,
        focus: Optional[str] = None,
    ) -> None:
        if application is not None:
            self.application = application
        if window is not None:
            self.window = window
        if tab is not None:
            self.tab = tab
        if url is not None:
            self.url = url
        if page is not None:
            self.page = page
        if query is not None:
            self.query = query
        if results is not None:
            self.results = results
        if semantic_cursor is not None:
            self.semantic_cursor = semantic_cursor
        if current_media is not None:
            self.current_media = current_media
        if focus is not None:
            self.focus = focus
        self.version += 1
        self.timestamp = time.time()
        self.is_stale = False

    def diff(self, other: UIScene) -> Dict[str, Any]:
        """Spec 7.0 Section 34: Detect changes between last known state vs current."""
        changes = {}
        if self.application != other.application:
            changes["application"] = {"old": self.application, "new": other.application}
        if self.window != other.window:
            changes["window"] = {"old": self.window, "new": other.window}
        if self.tab != other.tab:
            changes["tab"] = {"old": self.tab, "new": other.tab}
        if self.url != other.url:
            changes["url"] = {"old": self.url, "new": other.url}
        if self.page != other.page:
            changes["page"] = {"old": self.page, "new": other.page}
        if self.query != other.query:
            changes["query"] = {"old": self.query, "new": other.query}
        return changes

    def to_dict(self) -> Dict[str, Any]:
        return {
            "application": self.application,
            "window": self.window,
            "tab": self.tab,
            "url": self.url,
            "page": self.page,
            "query": self.query,
            "results": self.results.to_dict() if self.results else None,
            "semanticCursor": self.semantic_cursor.to_dict() if self.semantic_cursor else None,
            "currentMedia": self.current_media.to_dict() if self.current_media else None,
            "focus": self.focus,
            "version": self.version,
            "timestamp": self.timestamp,
            "isStale": self.is_stale,
        }


@dataclass
class LedgerEntry:
    entry_id: str = field(default_factory=lambda: f"led_{uuid.uuid4().hex[:8]}")
    action: str = ""
    target: str = ""
    application: str = ""
    description: str = ""
    verified: bool = False
    evidence: List[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entryId": self.entry_id,
            "action": self.action,
            "target": self.target,
            "application": self.application,
            "description": self.description,
            "verified": self.verified,
            "evidence": list(self.evidence),
            "timestamp": self.timestamp,
        }


class ActionLedger:
    """
    Spec 7.0 Section 6 & 7: Semantic Action Ledger & Action Chain Reasoning.
    Records operational history and infers follow-up action bindings.
    """
    def __init__(self, max_entries: int = 100):
        self.entries: List[LedgerEntry] = []
        self._max_entries = max_entries
        self._lock = threading.RLock()

    def record(
        self,
        action: str,
        target: str = "",
        application: str = "",
        description: str = "",
        verified: bool = False,
        evidence: Optional[List[str]] = None,
    ) -> LedgerEntry:
        with self._lock:
            entry = LedgerEntry(
                action=action,
                target=target,
                application=application,
                description=description,
                verified=verified,
                evidence=evidence or [],
            )
            self.entries.append(entry)
            if len(self.entries) > self._max_entries:
                self.entries = self.entries[-self._max_entries:]
            return entry

    def get_last_action(self, action_filter: Optional[str] = None) -> Optional[LedgerEntry]:
        with self._lock:
            if not self.entries:
                return None
            if not action_filter:
                return self.entries[-1]
            for ent in reversed(self.entries):
                if ent.action.lower() == action_filter.lower():
                    return ent
            return None

    def infer_chained_action(self, follow_up: str, active_cursor: Optional[SemanticCursor] = None) -> Dict[str, Any]:
        """
        Spec 7.0 Section 7: Action Chain Reasoning.
        Infers what object a short follow-up (e.g. 'fullscreen', 'volume up') acts on.
        """
        last_entry = self.get_last_action()
        target = active_cursor.entity_id if (active_cursor and active_cursor.is_valid()) else (last_entry.target if last_entry else "")
        app = active_cursor.application if (active_cursor and active_cursor.application) else (last_entry.application if last_entry else "")

        follow_up_clean = follow_up.lower().strip()
        if any(k in follow_up_clean for k in ("fullscreen", "full screen", "badi screen")):
            return {"action": "fullscreen", "target": target or "active_video", "application": app or "chrome"}
        if any(k in follow_up_clean for k in ("volume up", "volume increase", "volume badhao", "make it louder", "sound increase")):
            return {"action": "volume_up", "target": target or "active_media", "application": app or "chrome"}
        if any(k in follow_up_clean for k in ("volume down", "volume decrease", "volume kam", "sound kam")):
            return {"action": "volume_down", "target": target or "active_media", "application": app or "chrome"}
        if any(k in follow_up_clean for k in ("pause", "rok do", "stop")):
            return {"action": "pause", "target": target or "active_media", "application": app or "chrome"}
        if any(k in follow_up_clean for k in ("play", "resume", "chalao")):
            return {"action": "play", "target": target or "active_media", "application": app or "chrome"}
        if any(k in follow_up_clean for k in ("close", "close tab", "band karo")):
            return {"action": "close_tab", "target": target or "active_tab", "application": app or "chrome"}
        return {"action": "follow_up", "target": target, "application": app}

    def to_list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [e.to_dict() for e in self.entries]



class ApplicationContextManager:
    """
    Spec Section 8: Manages ApplicationContext objects across application switches.
    Preserves what happened in each app, which is active, and which task owns it.
    """
    _instance = None
    _shared_apps: Dict[str, ApplicationContext] = {}
    _shared_lock = threading.RLock()

    def __init__(self):
        self._apps = ApplicationContextManager._shared_apps
        self._active_app: Optional[str] = None
        self._lock = ApplicationContextManager._shared_lock

    @classmethod
    def get_instance(cls) -> ApplicationContextManager:
        if cls._instance is None:
            with cls._shared_lock:
                if cls._instance is None:
                    cls._instance = ApplicationContextManager()
        return cls._instance

    def switch_application(
        self,
        app_name: str,
        pid: int = 0,
        window_id: Any = None,
        title: str = "",
        path: str = "",
        task_id: str = "",
        capabilities: Optional[List[str]] = None,
    ) -> ApplicationContext:
        """
        When user switches application:
        save old ApplicationContext -> activate new ApplicationContext.
        """
        app_key = app_name.lower().strip()
        with self._lock:
            # 1. Update old active app if exists
            if self._active_app and self._active_app in self._apps:
                old_ctx = self._apps[self._active_app]
                old_ctx.focused = False
                old_ctx.previously_focused = True
                old_ctx.timestamp = time.time()

            # 2. Get or create new application context
            if app_key in self._apps:
                ctx = self._apps[app_key]
                if pid:
                    ctx.pid = pid
                if window_id:
                    ctx.window_id = window_id
                if title:
                    ctx.title = title
                if path:
                    ctx.path = path
                if task_id:
                    ctx.current_task = task_id
                if capabilities:
                    ctx.capabilities = capabilities
            else:
                ctx = ApplicationContext(
                    application=app_key,
                    process=f"{app_key}.exe" if not app_key.endswith(".exe") else app_key,
                    pid=pid,
                    window_id=window_id,
                    title=title,
                    path=path,
                    capabilities=capabilities or ["input", "window"],
                    current_task=task_id,
                )
                self._apps[app_key] = ctx

            ctx.focused = True
            ctx.previously_focused = False
            ctx.timestamp = time.time()
            self._active_app = app_key
            logger.info(f"[APP_CTX] Switched to application: {app_key} (PID: {pid}, HWND: {window_id})")
            return ctx

    def get_active_application(self) -> Optional[ApplicationContext]:
        with self._lock:
            return self._apps.get(self._active_app) if self._active_app else None

    def get_application(self, app_name: str) -> Optional[ApplicationContext]:
        app_key = app_name.lower().strip()
        with self._lock:
            return self._apps.get(app_key)

    def record_action(
        self,
        app_name: str,
        action: str,
        result: Optional[Union[Dict[str, Any], str]] = None,
        state: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
    ) -> Optional[ApplicationContext]:
        app_key = app_name.lower().strip()
        with self._lock:
            ctx = self._apps.get(app_key)
            if ctx:
                ctx.last_action = action
                if isinstance(result, str):
                    ctx.last_result = {"summary": result}
                elif isinstance(result, dict):
                    ctx.last_result = result
                if state:
                    ctx.last_known_state.update(state)
                if task_id:
                    ctx.current_task = task_id
                ctx.timestamp = time.time()
            return ctx

    def list_applications(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [ctx.to_dict() for ctx in self._apps.values()]


# ══════════════════════════════════════════════════════════════════
# Active Target Model (Spec Section 18)
# ══════════════════════════════════════════════════════════════════

@dataclass
class ActiveTarget:
    """
    Live computer target tracked by Nova.
    Spec Section 18: target_id, application, window, tab, page, resource,
    timestamp, state, ownership, confidence.
    """
    target_id: str = field(default_factory=lambda: f"tgt_{uuid.uuid4().hex[:8]}")
    target_type: str = "window"       # "browser_tab", "window", "file", "folder", "database", "app"
    application: str = ""             # e.g., "chrome", "code", "notepad", "calculator"
    window_title: str = ""            # e.g., "YouTube - Google Chrome", "calculator.py - Visual Studio Code"
    tab_title: str = ""               # e.g., "YouTube", "Jethalal - YouTube"
    page_url: str = ""                # e.g., "https://www.youtube.com/results?search_query=Jethalal"
    resource_path: str = ""           # e.g., "C:/Users/.../calculator.py"
    state: str = "ACTIVE"             # "ACTIVE", "MINIMIZED", "BACKGROUND", "CLOSED", "NAVIGATED"
    ownership: str = "user"           # task_id or session_id that owns this target
    confidence: float = 1.0           # 0.0 - 1.0 confidence score
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def is_valid(self) -> bool:
        """Returns True if the target is still active and valid."""
        return self.state in ("ACTIVE", "BACKGROUND", "MINIMIZED")

    def invalidate(self, reason: str = "closed") -> None:
        """Marks the target as closed or invalid."""
        self.state = "CLOSED"
        self.updated_at = time.time()
        self.metadata["invalidation_reason"] = reason

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_id": self.target_id,
            "target_type": self.target_type,
            "application": self.application,
            "window_title": self.window_title,
            "tab_title": self.tab_title,
            "page_url": self.page_url,
            "resource_path": self.resource_path,
            "state": self.state,
            "ownership": self.ownership,
            "confidence": self.confidence,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }


# ══════════════════════════════════════════════════════════════════
# Cognitive Intelligence 2.0 — Conversation State Machine (Spec Section 2)
# ══════════════════════════════════════════════════════════════════

class ConversationState:
    """15 discrete conversational states tracked by Nova's Cognitive State Machine."""
    NEW_CONVERSATION = "NEW_CONVERSATION"
    UNDERSTANDING    = "UNDERSTANDING"
    GOAL_ESTABLISHED = "GOAL_ESTABLISHED"
    PLANNING         = "PLANNING"
    EXECUTING        = "EXECUTING"
    WAITING          = "WAITING"
    RESPONDING       = "RESPONDING"
    FOLLOW_UP        = "FOLLOW_UP"
    INTERRUPTED      = "INTERRUPTED"
    RESUMING         = "RESUMING"
    TOPIC_SWITCH     = "TOPIC_SWITCH"
    TASK_SWITCH      = "TASK_SWITCH"
    COMPLETED        = "COMPLETED"
    FAILED           = "FAILED"
    STANDBY          = "STANDBY"


# ══════════════════════════════════════════════════════════════════
# Goal Stack & Subgoal Architecture (Spec Section 3)
# ══════════════════════════════════════════════════════════════════

@dataclass
class GoalNode:
    """Individual goal node supporting hierarchical subgoals and active requirements."""
    goal_id: str = field(default_factory=lambda: f"goal_{uuid.uuid4().hex[:8]}")
    goal_text: str = ""
    goal_type: str = "general"        # "creation", "coding", "web", "system", "workspace", etc.
    status: str = "ACTIVE"             # "ACTIVE", "PAUSED", "COMPLETED", "FAILED", "CANCELLED"
    subgoals: List["GoalNode"] = field(default_factory=list)
    requirements: List[str] = field(default_factory=list)
    negative_constraints: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def add_subgoal(self, subgoal_text: str, goal_type: str = "subtask") -> "GoalNode":
        sub = GoalNode(
            goal_text=subgoal_text,
            goal_type=goal_type,
            requirements=list(self.requirements),
            negative_constraints=list(self.negative_constraints),
        )
        self.subgoals.append(sub)
        self.updated_at = time.time()
        return sub

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal_id": self.goal_id,
            "goal_text": self.goal_text,
            "goal_type": self.goal_type,
            "status": self.status,
            "subgoals": [sg.to_dict() for sg in self.subgoals],
            "requirements": list(self.requirements),
            "negative_constraints": list(self.negative_constraints),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }


@dataclass
class GoalStack:
    """
    Hierarchical Goal Stack.
    Preserves parent goals when temporary interruptions or queries occur.
    """
    stack: List[GoalNode] = field(default_factory=list)

    def push(self, goal: GoalNode) -> None:
        self.stack.append(goal)

    def pop(self) -> Optional[GoalNode]:
        return self.stack.pop() if self.stack else None

    def peek(self) -> Optional[GoalNode]:
        return self.stack[-1] if self.stack else None

    def active_goal(self) -> Optional[GoalNode]:
        for g in reversed(self.stack):
            if g.status in ("ACTIVE", "RUNNING", "PLANNING", "EXECUTING"):
                return g
        return self.peek()

    def find_goal(self, query: str) -> Optional[GoalNode]:
        q = query.lower().strip()
        for g in reversed(self.stack):
            if q in g.goal_text.lower() or g.goal_text.lower() in q:
                return g
        return None

    def to_list(self) -> List[Dict[str, Any]]:
        return [g.to_dict() for g in self.stack]


# ══════════════════════════════════════════════════════════════════
# Task Stack & Multi-State Execution Model (Spec Section 4)
# ══════════════════════════════════════════════════════════════════

@dataclass
class TaskNode:
    """Tracks task state across CURRENT, PENDING, PAUSED, BLOCKED, COMPLETED, FAILED."""
    task_id: str = field(default_factory=lambda: f"tsk_{uuid.uuid4().hex[:8]}")
    name: str = ""
    state: str = "CURRENT"  # "CURRENT", "PENDING", "PAUSED", "BLOCKED", "COMPLETED", "FAILED"
    agent_id: str = ""
    tool: str = ""
    target: str = ""
    goal_id: str = ""
    result: Dict[str, Any] = field(default_factory=dict)
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "state": self.state,
            "agent_id": self.agent_id,
            "tool": self.tool,
            "target": self.target,
            "goal_id": self.goal_id,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class TaskStack:
    """Manages multi-state tasks for deterministic reference resolution."""
    tasks: Dict[str, TaskNode] = field(default_factory=dict)

    def add_task(self, task: TaskNode) -> None:
        self.tasks[task.task_id] = task

    def get_task(self, task_id: str) -> Optional[TaskNode]:
        return self.tasks.get(task_id)

    def get_by_state(self, state: str) -> List[TaskNode]:
        return [t for t in self.tasks.values() if t.state == state.upper()]

    def current_task(self) -> Optional[TaskNode]:
        curr = self.get_by_state("CURRENT")
        return curr[-1] if curr else None

    def paused_tasks(self) -> List[TaskNode]:
        return self.get_by_state("PAUSED")

    def completed_tasks(self) -> List[TaskNode]:
        return self.get_by_state("COMPLETED")

    def failed_tasks(self) -> List[TaskNode]:
        return self.get_by_state("FAILED")

    def resolve_reference(self, query: str) -> Optional[TaskNode]:
        q = query.lower().strip()
        for t in reversed(list(self.tasks.values())):
            if q in t.name.lower() or t.name.lower() in q:
                return t
        return self.current_task()


# ══════════════════════════════════════════════════════════════════
# Cognitive Trace & Active Resource Graph (Spec Section 27, 51)
# ══════════════════════════════════════════════════════════════════

@dataclass
class CognitiveTraceEntry:
    """Developer diagnostic entry without exposing chain-of-thought to users."""
    action: str
    details: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "details": self.details,
            "confidence": self.confidence,
            "timestamp": self.timestamp,
        }


class ActiveResourceGraph:
    """Tracks active system and OS resource locks to prevent concurrent interference."""
    def __init__(self):
        self._locks: Dict[str, str] = {}  # "resource_type:resource_id" -> owner_id
        self._lock = threading.RLock()

    def acquire(self, res_type: str, res_id: str, owner_id: str) -> bool:
        key = f"{res_type}:{res_id}".lower()
        with self._lock:
            current = self._locks.get(key)
            if current and current != owner_id:
                return False
            self._locks[key] = owner_id
            return True

    def release(self, res_type: str, res_id: str, owner_id: str) -> bool:
        key = f"{res_type}:{res_id}".lower()
        with self._lock:
            if self._locks.get(key) == owner_id:
                self._locks.pop(key, None)
                return True
            return False

    def is_locked(self, res_type: str, res_id: str) -> Tuple[bool, Optional[str]]:
        key = f"{res_type}:{res_id}".lower()
        with self._lock:
            owner = self._locks.get(key)
            return (owner is not None, owner)

    def release_all(self, owner_id: str) -> None:
        with self._lock:
            keys_to_remove = [k for k, v in self._locks.items() if v == owner_id]
            for k in keys_to_remove:
                self._locks.pop(k, None)


# ══════════════════════════════════════════════════════════════════
# Active Context & Live Cognitive State (Spec Section 1, 3, 13, 51, 52)
# ══════════════════════════════════════════════════════════════════

@dataclass
class ActiveContext:
    """
    Nova Cognitive Intelligence 2.0 Operational Cognitive State.
    Maintains persistent operational context, goal/task stacks, world state,
    resource locks, requirements, corrections, and developer traces across turns.
    """
    conversation_id: str = "default"
    session_id: str = "default"
    interaction_id: str = field(default_factory=lambda: f"act_{uuid.uuid4().hex[:8]}")

    # Conversation State Machine
    conversation_state: str = ConversationState.NEW_CONVERSATION

    # Active Goal, Subgoals & Goal Stack
    goal_id: str = ""
    current_goal: str = ""
    current_goal_type: str = ""        # "creation", "coding", "web", "system", "workspace", etc.
    goal_stack: GoalStack = field(default_factory=GoalStack)

    # Task Management & Task Stack
    current_task_id: str = ""
    current_subtask: str = ""
    task_stack: TaskStack = field(default_factory=TaskStack)
    status: str = "ACTIVE"             # "ACTIVE", "PAUSED", "COMPLETED", "INTERRUPTED"

    # Intent & Topic Tracking
    current_intent: str = ""
    previous_intent: str = ""
    current_topic: str = ""
    previous_topic: str = ""

    # Target & Reference Tracking
    current_target: str = ""           # Canonical active target string
    previous_target: str = ""
    current_target_id: Optional[str] = None

    # Project & Workspace State
    current_project: str = ""
    current_project_path: str = ""
    current_project_language: str = "" # "python", "javascript", etc.
    active_workspace: str = ""

    # OS & Computer Environment State
    current_application: str = ""
    current_window: str = ""
    current_tab: str = ""
    current_page: str = ""
    current_file: str = ""
    current_folder: str = ""
    current_database: str = ""
    current_account: str = ""
    current_resource: str = ""
    current_artifact: str = ""
    current_environment: str = ""      # "browser", "vscode", "terminal", etc.
    current_browser: str = "chrome"
    active_entities: Dict[str, Any] = field(default_factory=dict)
    spatial_layout: Dict[str, str] = field(default_factory=dict)

    # Plans & Execution
    current_plan: List[Dict[str, Any]] = field(default_factory=list)
    current_tasks: List[Dict[str, Any]] = field(default_factory=list)
    pending_actions: List[Dict[str, Any]] = field(default_factory=list)
    completed_actions: List[Dict[str, Any]] = field(default_factory=list)
    failed_actions: List[Dict[str, Any]] = field(default_factory=list)
    blocked_actions: List[Dict[str, Any]] = field(default_factory=list)

    # Decisions, Corrections & Preferences
    recent_decisions: List[Dict[str, Any]] = field(default_factory=list)
    recent_corrections: Dict[str, str] = field(default_factory=dict)
    user_preferences: Dict[str, Any] = field(default_factory=dict)
    requirements: List[str] = field(default_factory=list)
    negative_constraints: List[str] = field(default_factory=list)
    corrections: Dict[str, str] = field(default_factory=dict)

    # Conversational History & Intent Flow
    last_user_intent: str = ""
    last_assistant_intent: str = ""
    last_user_message: str = ""
    last_assistant_reply: str = ""
    last_agent: str = ""
    last_tool: str = ""
    last_result: Dict[str, Any] = field(default_factory=dict)
    last_verification: Dict[str, Any] = field(default_factory=dict)
    recent_messages: List[Dict[str, Any]] = field(default_factory=list)
    relevant_memories: List[Dict[str, Any]] = field(default_factory=list)
    current_world_state: Dict[str, Any] = field(default_factory=dict)
    unresolved_references: List[str] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)

    # Multi-task / Paused tasks map: topic -> serialized context dict
    paused_tasks: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    # Developer Observability & Cognitive Trace
    cognitive_traces: List[CognitiveTraceEntry] = field(default_factory=list)

    # Live Task Context 4.0 Operational Fields (Spec Section 3)
    last_action: str = ""
    current_selection: str = ""
    current_conversation: str = ""
    current_search_query: str = ""
    last_observed_state: Dict[str, Any] = field(default_factory=dict)
    last_verified_state: Dict[str, Any] = field(default_factory=dict)
    pending_action: Optional[Dict[str, Any]] = None
    active_agent: str = ""
    active_resource: str = ""
    recent_artifacts: List[str] = field(default_factory=list)
    recent_errors: List[str] = field(default_factory=list)
    reference_candidates: List[Dict[str, Any]] = field(default_factory=list)

    # ── Contextual Computer Model 6.0 (Spec Section 4, 5, 8, 21-28) ──
    current_process: str = ""
    current_window_id: Any = None
    current_website: str = ""
    current_document: str = ""
    current_media: MediaState = field(default_factory=MediaState)
    current_search_results: SearchResultList = field(default_factory=SearchResultList)
    current_dialog: str = ""
    current_focused_control: str = ""
    current_contact: str = ""
    current_message: str = ""
    current_terminal: str = ""
    current_document_state: DocumentState = field(default_factory=DocumentState)
    current_communication: CommunicationState = field(default_factory=CommunicationState)
    current_terminal_state: TerminalState = field(default_factory=TerminalState)
    semantic_action_history: List[SemanticActionRecord] = field(default_factory=list)

    # ── Contextual Computer Model 7.0 (Spec Section 2-7, 12, 13, 105) ──
    semantic_cursor: Optional[SemanticCursor] = None
    current_ui_scene: Optional[UIScene] = None
    action_ledger: ActionLedger = field(default_factory=ActionLedger)
    result_collections: Dict[str, ResultCollection] = field(default_factory=dict)
    world_confidence: float = 1.0
    expected_state: Dict[str, Any] = field(default_factory=dict)
    actual_state: Dict[str, Any] = field(default_factory=dict)
    next_action: str = ""

    confidence: float = 1.0
    uncertainty: float = 0.0
    history: List[Dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    _MAX_RECENT_MESSAGES = 15
    _MAX_TRACES = 50

    # ── Live Task Context 4.0, 6.0 & 7.0 Operational Properties ────────
    @property
    def semanticCursor(self) -> Optional[SemanticCursor]:
        return self.semantic_cursor

    @semanticCursor.setter
    def semanticCursor(self, val: Optional[SemanticCursor]) -> None:
        self.semantic_cursor = val

    @property
    def currentScene(self) -> Optional[UIScene]:
        return self.current_ui_scene

    @currentScene.setter
    def currentScene(self, val: Optional[UIScene]) -> None:
        self.current_ui_scene = val

    @property
    def actionLedger(self) -> ActionLedger:
        return self.action_ledger

    @property
    def currentMedia(self) -> MediaState:
        return self.current_media

    @property
    def currentSearchResults(self) -> SearchResultList:
        return self.current_search_results

    @property
    def currentProcess(self) -> str:
        return self.current_process

    @currentProcess.setter
    def currentProcess(self, val: str) -> None:
        self.current_process = val

    @property
    def currentWindowId(self) -> Any:
        return self.current_window_id

    @currentWindowId.setter
    def currentWindowId(self, val: Any) -> None:
        self.current_window_id = val

    @property
    def currentDocument(self) -> str:
        return self.current_document or self.current_file

    @currentDocument.setter
    def currentDocument(self, val: str) -> None:
        self.current_document = val
        if val:
            self.current_file = val

    @property
    def currentContact(self) -> str:
        return self.current_contact

    @currentContact.setter
    def currentContact(self, val: str) -> None:
        self.current_contact = val

    @property
    def currentMessage(self) -> str:
        return self.current_message

    @currentMessage.setter
    def currentMessage(self, val: str) -> None:
        self.current_message = val

    def record_semantic_action(
        self,
        action_type: str,
        target: str = "",
        description: str = "",
        before_state: Optional[Dict[str, Any]] = None,
        after_state: Optional[Dict[str, Any]] = None,
        verification_evidence: Optional[List[str]] = None,
        verified: bool = True,
        **kwargs,
    ) -> SemanticActionRecord:
        desc = description or f"Executed {action_type} on {target}"
        record = SemanticActionRecord(
            action_type=action_type,
            target=target,
            description=desc,
            before_state=before_state or {},
            after_state=after_state or {},
            verification_evidence=verification_evidence or [],
            verified=verified,
        )
        self.semantic_action_history.append(record)
        if len(self.semantic_action_history) > 50:
            self.semantic_action_history = self.semantic_action_history[-50:]
        self.action_ledger.record(
            action=action_type,
            target=target,
            application=self.current_application,
            description=desc,
            verified=verified,
            evidence=verification_evidence or [],
        )
        self.last_action = desc
        self.last_tool = action_type
        self.updated_at = time.time()
        return record

    def update_search_results(
        self,
        results_or_query: Any,
        query_or_results: Any = None,
        source: str = "web",
        **kwargs,
    ) -> SearchResultList:
        if isinstance(results_or_query, list):
            results = results_or_query
            query = str(query_or_results or kwargs.get("query", ""))
        else:
            query = str(results_or_query or "")
            results = query_or_results if isinstance(query_or_results, list) else kwargs.get("results", [])

        prev_version = self.current_search_results.version if self.current_search_results else 0
        sri_items = []
        for i, item in enumerate(results):
            sri_items.append(SearchResultItem(
                index=item.get("index", i + 1),
                title=item.get("title", ""),
                url=item.get("url", ""),
                snippet=item.get("snippet", ""),
                author_or_channel=item.get("channel", item.get("author", item.get("author_or_channel", ""))),
                metadata=item.get("metadata", {}),
            ))
        self.current_search_query = query
        self.current_search_results = SearchResultList(
            query=query,
            version=prev_version + 1,
            source=source,
            items=sri_items,
            timestamp=time.time(),
        )

        # 7.0 ResultCollection synchronization
        rc_items = [it.to_dict() for it in sri_items]
        rc = ResultCollection(
            type="SEARCH_RESULT",
            source=source,
            query=query,
            items=rc_items,
            timestamp=time.time(),
            validity=True,
        )
        self.result_collections[source] = rc
        if self.current_ui_scene:
            self.current_ui_scene.results = rc
            self.current_ui_scene.query = query

        self.updated_at = time.time()
        return self.current_search_results

    def invalidate_target_and_results(self, reason: str = "context_change") -> None:
        if self.current_search_results:
            self.current_search_results.invalidate()
        for rc in self.result_collections.values():
            rc.invalidate()
        if self.current_ui_scene:
            self.current_ui_scene.mark_stale()
        if self.semantic_cursor:
            self.semantic_cursor.confidence = 0.0
        self.current_target = ""
        self.current_target_id = None
        self.updated_at = time.time()

    def set_semantic_cursor(
        self,
        entity_id: str,
        entity_type: str = "SEARCH_RESULT",
        application: str = "",
        window_id: Any = None,
        tab_id: Any = None,
        page: str = "",
        last_action: str = "",
        confidence: float = 1.0,
        source: str = "structured",
        ttl: float = 300.0,
    ) -> SemanticCursor:
        """
        Spec 7.0 Section 2, 3 & 28: Establish or update the active semantic cursor.
        """
        app = application or self.current_application
        if self.semantic_cursor is None:
            self.semantic_cursor = SemanticCursor(
                entity_type=entity_type,
                entity_id=entity_id,
                application=app,
                window_id=window_id or self.current_window_id,
                tab_id=tab_id,
                page=page or self.current_page,
                last_action=last_action,
                confidence=confidence,
                source=source,
                expires_at=time.time() + ttl,
            )
        else:
            self.semantic_cursor.update(
                entity_id=entity_id,
                entity_type=entity_type,
                application=app,
                window_id=window_id or self.current_window_id,
                tab_id=tab_id,
                page=page or self.current_page,
                last_action=last_action,
                confidence=confidence,
                source=source,
                ttl=ttl,
            )
        self.current_target = entity_id
        if self.current_ui_scene:
            self.current_ui_scene.semantic_cursor = self.semantic_cursor
        self.updated_at = time.time()
        return self.semantic_cursor

    def rebuild_scene(
        self,
        application: Optional[str] = None,
        window: Optional[str] = None,
        tab: Optional[str] = None,
        url: Optional[str] = None,
        page: Optional[str] = None,
        query: Optional[str] = None,
        focus: Optional[str] = None,
    ) -> UIScene:
        """
        Spec 7.0 Section 4 & 5: Rebuild or refresh the current UI Scene.
        """
        app = application or self.current_application
        win = window or self.current_window
        t = tab or self.current_tab
        u = url or self.current_page
        p = page or self.current_page
        q = query or self.current_search_query
        f = focus or self.current_focused_control

        active_rc = self.result_collections.get("web") or (list(self.result_collections.values())[0] if self.result_collections else None)
        if self.current_ui_scene is None:
            self.current_ui_scene = UIScene(
                application=app,
                window=win,
                tab=t,
                url=u,
                page=p,
                query=q,
                results=active_rc,
                semantic_cursor=self.semantic_cursor,
                current_media=self.current_media,
                focus=f,
            )
        else:
            self.current_ui_scene.rebuild(
                application=app,
                window=win,
                tab=t,
                url=u,
                page=p,
                query=q,
                results=active_rc,
                semantic_cursor=self.semantic_cursor,
                current_media=self.current_media,
                focus=f,
            )
        self.updated_at = time.time()
        return self.current_ui_scene

    @property
    def current_task(self) -> str:
        return self.current_task_id or (self.current_tasks[0].get("name", "") if self.current_tasks else "")

    def get_diagnostics(self) -> Dict[str, Any]:
        """Spec 7.0 Section 105: Exposes all 16 required developer diagnostic fields."""
        last_action_rec = self.semantic_action_history[-1].to_dict() if self.semantic_action_history else None
        last_ledger_ent = self.action_ledger.get_last_action()
        return {
            "CURRENT_APP": self.current_application or (self.current_ui_scene.application if self.current_ui_scene else ""),
            "CURRENT_WINDOW": self.current_window or (self.current_ui_scene.window if self.current_ui_scene else ""),
            "CURRENT_TAB": self.current_tab or (self.current_ui_scene.tab if self.current_ui_scene else ""),
            "CURRENT_PAGE": self.current_page or (self.current_ui_scene.page if self.current_ui_scene else ""),
            "CURRENT_TARGET": self.current_target or (self.semantic_cursor.entity_id if self.semantic_cursor else ""),
            "SEMANTIC_CURSOR": self.semantic_cursor.to_dict() if self.semantic_cursor else None,
            "CURRENT_TASK": self.current_task,
            "LAST_ACTION": last_ledger_ent.to_dict() if last_ledger_ent else last_action_rec,
            "LAST_OBSERVATION": self.last_observed_state,
            "TARGET_CONFIDENCE": self.semantic_cursor.confidence if self.semantic_cursor else self.confidence,
            "WORLD_CONFIDENCE": self.world_confidence,
            "AGENT": self.active_agent,
            "TOOL": getattr(self, "last_tool", ""),
            "EXPECTED_STATE": self.expected_state,
            "ACTUAL_STATE": self.actual_state,
            "VERIFICATION": self.last_verified_state,
            "NEXT_ACTION": self.next_action,
        }

    @property
    def conversationId(self) -> str:
        return self.conversation_id

    @property
    def sessionId(self) -> str:
        return self.session_id

    @property
    def goalId(self) -> str:
        return self.goal_id

    @property
    def taskId(self) -> str:
        return self.current_task_id

    @property
    def subtaskId(self) -> str:
        return self.current_subtask

    @property
    def currentApplication(self) -> str:
        return self.current_application

    @currentApplication.setter
    def currentApplication(self, val: str) -> None:
        self.current_application = val

    @property
    def currentWindow(self) -> str:
        return self.current_window

    @currentWindow.setter
    def currentWindow(self, val: str) -> None:
        self.current_window = val

    @property
    def currentBrowser(self) -> str:
        return self.current_browser

    @property
    def currentTab(self) -> str:
        return self.current_tab

    @currentTab.setter
    def currentTab(self, val: str) -> None:
        self.current_tab = val

    @property
    def currentUrl(self) -> str:
        return self.current_page

    @currentUrl.setter
    def currentUrl(self, val: str) -> None:
        self.current_page = val

    @property
    def currentWebsite(self) -> str:
        return self.current_tab or self.current_application

    @property
    def currentProject(self) -> str:
        return self.current_project

    @property
    def currentFolder(self) -> str:
        return self.current_folder

    @property
    def currentFile(self) -> str:
        return self.current_file

    @property
    def currentSelection(self) -> str:
        return self.current_selection

    @property
    def currentConversation(self) -> str:
        return self.current_conversation

    @property
    def currentSearchQuery(self) -> str:
        return self.current_search_query

    @currentSearchQuery.setter
    def currentSearchQuery(self, val: str) -> None:
        self.current_search_query = val

    @property
    def currentEntities(self) -> Dict[str, Any]:
        return self.active_entities

    @property
    def lastAction(self) -> str:
        return self.last_tool or self.last_user_intent

    @property
    def lastObservedState(self) -> Dict[str, Any]:
        return self.last_observed_state or self.current_world_state

    @property
    def lastVerifiedState(self) -> Dict[str, Any]:
        return self.last_verified_state or self.last_verification

    @property
    def pendingAction(self) -> Optional[Dict[str, Any]]:
        return self.pending_action

    @property
    def activeAgent(self) -> str:
        return self.active_agent or self.last_agent

    @property
    def activeResource(self) -> str:
        return self.active_resource or self.current_resource

    @property
    def recentResults(self) -> Dict[str, Any]:
        return self.last_result

    @property
    def recentArtifacts(self) -> List[str]:
        return self.recent_artifacts

    @property
    def recentErrors(self) -> List[str]:
        return self.recent_errors

    @property
    def constraints(self) -> List[str]:
        return self.negative_constraints

    @property
    def userPreferences(self) -> Dict[str, Any]:
        return self.user_preferences

    @property
    def referenceCandidates(self) -> List[Dict[str, Any]]:
        return self.reference_candidates

    @property
    def timestamp(self) -> float:
        return self.updated_at

    def to_live_task_context(self) -> Dict[str, Any]:
        """
        Exports the canonical 31-field LIVE_TASK_CONTEXT dictionary (Spec Section 3).
        """
        return {
            "conversationId": self.conversation_id,
            "sessionId": self.session_id,
            "goalId": self.goal_id,
            "taskId": self.current_task_id,
            "subtaskId": self.current_subtask,
            "currentApplication": self.current_application,
            "currentWindow": self.current_window,
            "currentBrowser": self.current_browser,
            "currentTab": self.current_tab,
            "currentUrl": self.current_page,
            "currentWebsite": self.current_tab or self.current_application,
            "currentProject": self.current_project,
            "currentFolder": self.current_folder,
            "currentFile": self.current_file,
            "currentSelection": self.current_selection,
            "currentConversation": self.current_conversation,
            "currentSearchQuery": self.current_search_query,
            "currentEntities": dict(self.active_entities),
            "lastAction": self.lastAction,
            "lastObservedState": self.lastObservedState,
            "lastVerifiedState": self.lastVerifiedState,
            "pendingAction": self.pending_action,
            "activeAgent": self.activeAgent,
            "activeResource": self.activeResource,
            "recentResults": dict(self.last_result),
            "recentArtifacts": list(self.recent_artifacts),
            "recentErrors": list(self.recent_errors),
            "constraints": list(self.negative_constraints),
            "userPreferences": dict(self.user_preferences),
            "referenceCandidates": list(self.reference_candidates),
            "confidence": self.confidence,
            "timestamp": self.updated_at,
            "currentProcess": self.current_process,
            "currentWindowId": self.current_window_id,
            "currentDocument": self.currentDocument,
            "currentMedia": self.current_media.to_dict(),
            "currentSearchResults": self.current_search_results.to_dict(),
            "currentDialog": self.current_dialog,
            "currentFocusedControl": self.current_focused_control,
            "currentContact": self.current_contact,
            "currentMessage": self.current_message,
            "currentTerminal": self.current_terminal,
            "currentWorkspace": self.active_workspace,
            "semanticActionHistory": [s.to_dict() for s in self.semantic_action_history[-10:]],
        }

    # ── State Machine & Tracing ───────────────────────────────────

    def transition_state(self, new_state: str, reason: str = "") -> None:
        """Transitions conversation state with audit trace."""
        old_state = self.conversation_state
        self.conversation_state = new_state
        self.add_trace("STATE_TRANSITION", {"from": old_state, "to": new_state, "reason": reason})
        self.updated_at = time.time()

    def add_trace(self, action: str, details: Optional[Dict[str, Any]] = None, confidence: float = 1.0) -> None:
        """Adds structured reasoning diagnostic entry (no CoT leakage)."""
        entry = CognitiveTraceEntry(action=action, details=details or {}, confidence=confidence)
        self.cognitive_traces.append(entry)
        if len(self.cognitive_traces) > self._MAX_TRACES:
            self.cognitive_traces = self.cognitive_traces[-self._MAX_TRACES:]

    # ── Goal Stack Operations ─────────────────────────────────────

    def push_goal(self, goal_text: str, goal_type: str = "general", subgoals: Optional[List[str]] = None) -> GoalNode:
        """Pushes a new active goal to GoalStack, preserving parent context."""
        node = GoalNode(
            goal_text=goal_text,
            goal_type=goal_type,
            requirements=list(self.requirements),
            negative_constraints=list(self.negative_constraints),
        )
        if subgoals:
            for sg in subgoals:
                node.add_subgoal(sg)
        self.goal_stack.push(node)
        self.current_goal = goal_text
        self.current_goal_type = goal_type
        self.goal_id = node.goal_id
        self.transition_state(ConversationState.GOAL_ESTABLISHED, f"New goal: {goal_text[:30]}")
        self.add_trace("GOAL_PUSHED", {"goal": goal_text, "goal_id": node.goal_id})
        return node

    def pop_goal(self) -> Optional[GoalNode]:
        """Pops completed goal and restores prior parent goal."""
        completed = self.goal_stack.pop()
        prior = self.goal_stack.active_goal()
        if prior:
            self.current_goal = prior.goal_text
            self.current_goal_type = prior.goal_type
            self.goal_id = prior.goal_id
            self.requirements = list(prior.requirements)
            self.negative_constraints = list(prior.negative_constraints)
            self.transition_state(ConversationState.RESUMING, f"Restored parent goal: {prior.goal_text[:30]}")
            self.add_trace("GOAL_RESTORED", {"restored_goal": prior.goal_text, "goal_id": prior.goal_id})
        else:
            self.current_goal = ""
            self.transition_state(ConversationState.COMPLETED, "Goal stack empty")
        return completed

    # ── Requirement Accumulation & Corrections ────────────────────

    def add_requirement(self, req: str) -> None:
        """Add an accumulated user requirement without duplicating."""
        req_clean = req.strip()
        if req_clean and req_clean not in self.requirements:
            self.requirements.append(req_clean)
            cur_goal_node = self.goal_stack.active_goal()
            if cur_goal_node and req_clean not in cur_goal_node.requirements:
                cur_goal_node.requirements.append(req_clean)
            self.add_trace("REQUIREMENT_ADDED", {"requirement": req_clean})
            self.updated_at = time.time()

    def add_negative_constraint(self, constraint: str) -> None:
        """Add a negative constraint (e.g. 'backend mat chhedna')."""
        c_clean = constraint.strip()
        if c_clean and c_clean not in self.negative_constraints:
            self.negative_constraints.append(c_clean)
            cur_goal_node = self.goal_stack.active_goal()
            if cur_goal_node and c_clean not in cur_goal_node.negative_constraints:
                cur_goal_node.negative_constraints.append(c_clean)
            self.add_trace("CONSTRAINT_ADDED", {"constraint": c_clean})
            self.updated_at = time.time()

    def apply_correction(self, key: str, new_val: str, old_val: Optional[str] = None) -> None:
        """Apply a correction overriding previous requirement."""
        self.corrections[key] = new_val
        self.recent_corrections[key] = new_val
        if old_val:
            self.requirements = [r for r in self.requirements if old_val.lower() not in r.lower()]
        self.requirements.append(f"{key}: {new_val}")
        self.add_trace("CORRECTION_APPLIED", {"key": key, "new": new_val, "old": old_val})
        self.updated_at = time.time()

    def correct_requirement(self, old_val: str, new_val: str) -> None:
        """Correct or replace a requirement (e.g. 'blue' -> 'black')."""
        new_clean = new_val.strip()
        new_lower = new_clean.lower()

        color_set = {"blue", "black", "white", "red", "green", "yellow", "purple", "orange", "pink", "gray", "grey"}
        theme_set = {"dark theme", "light theme", "dark mode", "light mode", "dark", "light"}

        detected_old = old_val.lower().strip() if old_val else ""

        if not detected_old:
            if any(c in new_lower for c in color_set):
                for r in self.requirements:
                    r_lower = r.lower()
                    if any(c in r_lower for c in color_set):
                        detected_old = r
                        break
            elif any(t in new_lower for t in theme_set):
                for r in self.requirements:
                    r_lower = r.lower()
                    if any(t in r_lower for t in theme_set):
                        detected_old = r
                        break
            elif self.requirements:
                detected_old = self.requirements[-1]

        if detected_old:
            self.requirements = [r for r in self.requirements if detected_old.lower() not in r.lower() and r.lower() not in detected_old.lower()]

        if new_clean and new_clean not in self.requirements:
            self.requirements.append(new_clean)
        self.corrections[detected_old or "previous"] = new_clean
        self.recent_corrections[detected_old or "previous"] = new_clean
        self.add_trace("REQUIREMENT_CORRECTED", {"old": detected_old, "new": new_clean})
        self.updated_at = time.time()

    def record_decision(self, decision: str, rationale: str = "", category: str = "general") -> None:
        """Records an important architectural, design, or project decision."""
        entry = {
            "decision": decision,
            "rationale": rationale,
            "category": category,
            "timestamp": time.time(),
        }
        self.recent_decisions.append(entry)
        self.add_trace("DECISION_RECORDED", entry)
        self.updated_at = time.time()

    def record_user_preference(self, key: str, value: Any, scope: str = "global") -> None:
        """Records durable user preference."""
        self.user_preferences[key] = {"value": value, "scope": scope, "timestamp": time.time()}
        self.add_trace("PREFERENCE_RECORDED", {"key": key, "value": value, "scope": scope})
        self.updated_at = time.time()

    # ── Task Interruption & Resumption ────────────────────────────

    def pause_task(self, task_name: Optional[str] = None) -> None:
        """Pauses the current active task so an interruption can be processed."""
        if not self.current_goal:
            return
        tname = task_name or self.current_project or self.current_goal[:30]
        self.paused_tasks[tname] = {
            "goal": self.current_goal,
            "goal_type": self.current_goal_type,
            "project": self.current_project,
            "folder": self.current_folder,
            "file": self.current_file,
            "target": self.current_target,
            "requirements": list(self.requirements),
            "negative_constraints": list(self.negative_constraints),
            "ts": time.time(),
        }
        self.status = "PAUSED"
        self.transition_state(ConversationState.INTERRUPTED, f"Paused task '{tname}'")
        self.add_trace("TASK_PAUSED", {"task": tname})
        self.updated_at = time.time()

    def resume_task(self, query: str) -> str:
        """Resumes a paused task matching query. Returns the resumed goal string."""
        if not self.paused_tasks:
            return self.current_goal or ""
        q = query.lower().strip()
        matched_key = None
        for k in self.paused_tasks:
            if q in k.lower() or k.lower() in q:
                matched_key = k
                break
        if not matched_key:
            matched_key = sorted(self.paused_tasks.keys(), key=lambda x: self.paused_tasks[x].get("ts", 0), reverse=True)[0]

        snapshot = self.paused_tasks.pop(matched_key)
        self.current_goal = snapshot.get("goal", "")
        self.current_goal_type = snapshot.get("goal_type", "")
        self.current_project = snapshot.get("project", "")
        self.current_folder = snapshot.get("folder", "")
        self.current_file = snapshot.get("file", "")
        self.current_target = snapshot.get("target", "")
        self.requirements = list(snapshot.get("requirements", []))
        self.negative_constraints = list(snapshot.get("negative_constraints", []))
        self.status = "ACTIVE"
        self.transition_state(ConversationState.RESUMING, f"Resumed task '{matched_key}'")
        self.add_trace("TASK_RESUMED", {"task": matched_key, "goal": self.current_goal})
        self.updated_at = time.time()
        return self.current_goal

    def add_turn(self, role: str, content: str, actions: Optional[List[Dict[str, Any]]] = None) -> None:
        """Records a conversational turn in sliding window."""
        turn = {
            "role": role,
            "content": content,
            "actions": actions or [],
            "timestamp": time.time(),
        }
        self.recent_messages.append(turn)
        if len(self.recent_messages) > self._MAX_RECENT_MESSAGES:
            self.recent_messages = self.recent_messages[-self._MAX_RECENT_MESSAGES:]
        if role == "user":
            self.last_user_message = content
        elif role == "assistant":
            self.last_assistant_reply = content
        self.updated_at = time.time()

    def set_active_goal(self, goal: str, goal_type: str = "", task_id: str = "") -> None:
        """Sets or updates the primary active goal."""
        self.current_goal = goal
        if goal_type:
            self.current_goal_type = goal_type
        if task_id:
            self.current_task_id = task_id
            self.goal_id = task_id
        self.status = "ACTIVE"
        active_g = self.goal_stack.active_goal()
        if active_g is None or active_g.goal_text != goal:
            self.goal_stack.push(GoalNode(goal_text=goal, goal_type=goal_type or "general"))
        self.transition_state(ConversationState.GOAL_ESTABLISHED, f"Set active goal: {goal[:30]}")
        self.updated_at = time.time()

    def set_target(self, target: str, target_type: str = "", app: str = "", path: str = "") -> None:
        """Sets the primary active target entity."""
        self.previous_target = self.current_target
        self.current_target = target
        if target_type:
            self.current_target_id = target
        if app:
            self.current_application = app
        if path:
            if os.path.isdir(path):
                self.current_folder = path
                self.current_project_path = path
                self.current_project = os.path.basename(path)
            else:
                self.current_file = path
                self.current_folder = os.path.dirname(path)
        self.add_trace("TARGET_SET", {"target": target, "app": app, "path": path})
        self.updated_at = time.time()

    def update_world_state(self, **kwargs) -> None:
        """Updates live world state attributes."""
        for k, v in kwargs.items():
            if hasattr(self, k) and v is not None:
                setattr(self, k, v)
        self.updated_at = time.time()

    def get_semantic_summary(self) -> str:
        """Builds a compact semantic summary for LLM prompt injection."""
        lines = []
        if self.current_goal:
            lines.append(f"CURRENT GOAL: {self.current_goal}")
        if self.requirements:
            lines.append(f"USER REQUIREMENTS: {'; '.join(self.requirements)}")
        if self.negative_constraints:
            lines.append(f"CONSTRAINTS: {'; '.join(self.negative_constraints)}")
        lines.append(f"CONVERSATION STATE: {self.conversation_state}")
        lines.append(f"EXECUTION STATUS: {self.status}")
        if self.pending_actions:
            pending_desc = [a.get('type') or a.get('action') or str(a) for a in self.pending_actions[:3]]
            lines.append(f"PENDING: {', '.join(pending_desc)}")
        elif self.current_goal:
            lines.append("PENDING: Goal execution / next step")
        if self.current_target or self.current_project or self.current_file:
            ref = self.current_target or self.current_project or self.current_file
            lines.append(f"ACTIVE TARGET: {ref}")
        if self.last_user_message:
            lines.append(f"LAST REQUEST: {self.last_user_message}")
        if self.last_assistant_reply:
            lines.append(f"LAST ASSISTANT ACTION: {self.last_assistant_reply[:100]}")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "session_id": self.session_id,
            "interaction_id": self.interaction_id,
            "conversation_state": self.conversation_state,
            "goal_id": self.goal_id,
            "current_goal": self.current_goal,
            "current_goal_type": self.current_goal_type,
            "goal_stack": self.goal_stack.to_list(),
            "current_task_id": self.current_task_id,
            "current_subtask": self.current_subtask,
            "current_project": self.current_project,
            "current_project_path": self.current_project_path,
            "current_target": self.current_target,
            "previous_target": self.previous_target,
            "current_application": self.current_application,
            "current_window": self.current_window,
            "current_tab": self.current_tab,
            "current_page": self.current_page,
            "current_file": self.current_file,
            "current_folder": self.current_folder,
            "current_database": self.current_database,
            "current_account": self.current_account,
            "current_resource": self.current_resource,
            "current_artifact": self.current_artifact,
            "current_target_id": self.current_target_id,
            "current_entities": self.active_entities,
            "spatial_layout": self.spatial_layout,
            "requirements": self.requirements,
            "negative_constraints": self.negative_constraints,
            "corrections": self.corrections,
            "recent_decisions": self.recent_decisions,
            "user_preferences": self.user_preferences,
            "status": self.status,
            "confidence": self.confidence,
            "last_user_message": self.last_user_message,
            "last_assistant_reply": self.last_assistant_reply,
            "cognitive_traces": [t.to_dict() for t in self.cognitive_traces[-10:]],
            "current_process": self.current_process,
            "current_window_id": self.current_window_id,
            "current_document": self.currentDocument,
            "current_media": self.current_media.to_dict(),
            "current_search_results": self.current_search_results.to_dict(),
            "current_dialog": self.current_dialog,
            "current_focused_control": self.current_focused_control,
            "current_contact": self.current_contact,
            "current_message": self.current_message,
            "current_terminal": self.current_terminal,
            "current_document_state": self.current_document_state.to_dict(),
            "current_communication": self.current_communication.to_dict(),
            "current_terminal_state": self.current_terminal_state.to_dict(),
            "semantic_action_history": [s.to_dict() for s in self.semantic_action_history[-10:]],
            "updated_at": self.updated_at,
        }


# Canonical Aliases
NovaCognitiveState = ActiveContext
LiveTaskContext = ActiveContext


# ══════════════════════════════════════════════════════════════════
# Target Memory Engine
# ══════════════════════════════════════════════════════════════════

class TargetMemory:
    """
    Central Target Memory & Semantic Reference Resolver.
    Tracks all active computer targets and resolves natural language references.
    """

    def __init__(self):
        self._targets: Dict[str, ActiveTarget] = {}
        self._session_contexts: Dict[str, LiveTaskContext] = {}
        self._active_target_by_type: Dict[str, str] = {}  # type -> target_id
        self._last_active_target_id: Optional[str] = None
        self.resource_graph = ActiveResourceGraph()
        self.app_manager = ApplicationContextManager.get_instance()
        self._grounded_targets: Dict[str, GroundedTarget] = {}
        self._lock = threading.RLock()
        self._persist_db_path = self._resolve_persist_path()
        logger.info("[TARGET_MEMORY] TargetMemory initialized with ApplicationContextManager.")

    @staticmethod
    def _resolve_persist_path() -> Optional[str]:
        try:
            from pathlib import Path
            base = os.getenv("NOVA_USER_DATA") or str(Path(os.getenv("LOCALAPPDATA") or Path.home()) / "Nova")
            p = Path(base)
            p.mkdir(parents=True, exist_ok=True)
            db_path = str(p / "nova_live_context.db")
            import sqlite3
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS live_session_context ("
                    "session_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, updated_at REAL NOT NULL)"
                )
            return db_path
        except Exception:
            return None

    def _save_persisted_context(self, session_id: str, ctx: ActiveContext) -> None:
        if not self._persist_db_path or not session_id:
            return
        try:
            import sqlite3
            payload = json.dumps({
                "current_application": ctx.current_application,
                "current_page": ctx.current_page,
                "current_tab": ctx.current_tab,
                "current_target": ctx.current_target,
                "current_project": ctx.current_project,
                "current_project_path": ctx.current_project_path,
                "current_folder": ctx.current_folder,
                "last_scroll_direction": getattr(ctx, "last_scroll_direction", None),
                "last_scroll_target": getattr(ctx, "last_scroll_target", None),
                "research_sources": getattr(ctx, "research_sources", []),
                "updated_at": ctx.updated_at,
            })
            with sqlite3.connect(self._persist_db_path, timeout=2.0) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO live_session_context (session_id, state_json, updated_at) VALUES (?, ?, ?)",
                    (session_id, payload, time.time()),
                )
        except Exception:
            pass

    def _load_persisted_context(self, session_id: str, ctx: ActiveContext) -> None:
        if not self._persist_db_path or not session_id:
            return
        try:
            import sqlite3
            with sqlite3.connect(self._persist_db_path, timeout=2.0) as conn:
                row = conn.execute(
                    "SELECT state_json FROM live_session_context WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
            if row and row[0]:
                data = json.loads(row[0])
                for key in (
                    "current_application", "current_page", "current_tab", "current_target",
                    "current_project", "current_project_path", "current_folder",
                    "last_scroll_direction", "last_scroll_target", "research_sources",
                ):
                    if key in data and data[key] is not None:
                        setattr(ctx, key, data[key])
        except Exception:
            pass

    # ── Target Lifecycle ──────────────────────────────────────────

    def register_target(
        self,
        target_type: str,
        application: str,
        window_title: str = "",
        tab_title: str = "",
        page_url: str = "",
        resource_path: str = "",
        ownership: str = "default",
        metadata: Optional[Dict[str, Any]] = None,
        identity: str = "",
        confidence: float = 1.0,
        source: str = "structured",
        **kwargs,
    ) -> ActiveTarget:
        """Registers a new active target or updates existing target."""
        merged_meta = dict(metadata or {})
        if identity:
            merged_meta["identity"] = identity
        if kwargs:
            merged_meta.update(kwargs)
        effective_title = window_title or (identity if target_type != "window" else "")

        with self._lock:
            existing = self._find_matching_target(target_type, application, effective_title, tab_title, resource_path)
            if existing:
                existing.window_title = effective_title or existing.window_title
                existing.tab_title = tab_title or existing.tab_title
                existing.page_url = page_url or existing.page_url
                existing.resource_path = resource_path or existing.resource_path
                existing.state = "ACTIVE"
                existing.confidence = confidence
                existing.updated_at = time.time()
                existing.metadata.update(merged_meta)
                target = existing
            else:
                target = ActiveTarget(
                    target_type=target_type,
                    application=application.lower(),
                    window_title=effective_title,
                    tab_title=tab_title,
                    page_url=page_url,
                    resource_path=resource_path,
                    confidence=confidence,
                    ownership=ownership,
                    metadata=merged_meta,
                )
                self._targets[target.target_id] = target

            self._active_target_by_type[target_type] = target.target_id
            self._last_active_target_id = target.target_id

            # Register GroundedTarget
            gt = GroundedTarget(
                target_id=f"gt_{target.target_id}",
                target_type=target_type,
                identity=identity or effective_title or tab_title or target_type,
                confidence=confidence,
                source=source,
                application=application.lower(),
                window=effective_title,
            )
            self._grounded_targets[gt.target_id] = gt

            # Sync ApplicationContextManager (Spec Section 8)
            if application:
                self.app_manager.switch_application(
                    app_name=application,
                    title=window_title,
                    task_id=ownership,
                )

            # Update session context
            ctx = self._session_contexts.setdefault(ownership, LiveTaskContext(session_id=ownership))
            ctx.current_target_id = target.target_id
            if application:
                ctx.current_application = application
            if window_title:
                ctx.current_window = window_title
            if tab_title or "youtube" in page_url.lower():
                ctx.current_tab = tab_title or "YouTube"
                ctx.current_page = page_url
            if resource_path:
                if target_type == "folder" or (os.path.exists(resource_path) and os.path.isdir(resource_path)):
                    ctx.current_folder = resource_path
                    if not ctx.current_target:
                        ctx.current_target = os.path.basename(resource_path) or resource_path
                else:
                    ctx.current_file = resource_path
                    ctx.current_folder = os.path.dirname(resource_path)
                    if not ctx.current_target:
                        ctx.current_target = os.path.basename(resource_path) or resource_path
            elif not ctx.current_target and application:
                ctx.current_target = application

            if metadata:
                if "media" in metadata and isinstance(metadata["media"], dict):
                    for k, v in metadata["media"].items():
                        if hasattr(ctx.current_media, k):
                            setattr(ctx.current_media, k, v)
                if "search_results" in metadata and isinstance(metadata["search_results"], dict):
                    sr = metadata["search_results"]
                    if "items" in sr:
                        ctx.update_search_results(sr.get("query", ""), sr["items"], source=sr.get("source", "web"))
                if "contact" in metadata:
                    ctx.current_contact = str(metadata["contact"])
                if "document" in metadata:
                    ctx.current_document = str(metadata["document"])

            # Register in EntityGraph (Spec Section 5)
            try:
                from modules.nova_entity_graph import get_entity_graph, EntityType, RelationType
                eg = get_entity_graph()
                ent_name = tab_title or window_title or (os.path.basename(resource_path) if resource_path else application)
                ent_type = EntityType.APPLICATION
                if target_type == "browser_tab":
                    ent_type = EntityType.TAB
                elif target_type in ("file", "code"):
                    ent_type = EntityType.FILE
                elif target_type == "folder":
                    ent_type = EntityType.FOLDER

                node = eg.add_entity(
                    entity_id=target.target_id,
                    entity_type=ent_type,
                    name=ent_name,
                    attributes=target.to_dict(),
                )
                if application:
                    app_node = eg.add_entity(entity_type=EntityType.APPLICATION, name=application)
                    eg.add_relation(node.entity_id, RelationType.OPENED_IN, app_node.entity_id)
            except Exception as _eg_err:
                logger.debug("[TARGET_MEMORY] EntityGraph sync note: %s", _eg_err)

            logger.info(
                "[TARGET_MEMORY] Registered target: id=%s app=%s type=%s tab=%s win=%s",
                target.target_id, target.application, target.target_type, target.tab_title, target.window_title
            )
            return target

    # ── Grounded Targets (Spec Section 13, 54, 55) ─────────────────

    def register_grounded_target(
        self,
        target_type: str,
        identity: str,
        application: str = "",
        window: str = "",
        location: Optional[Tuple[int, int]] = None,
        confidence: float = 1.0,
        source: str = "structured",
        ttl: float = 300.0,
    ) -> GroundedTarget:
        """
        Spec Section 13: Registers a grounded interaction target.
        """
        with self._lock:
            gt = GroundedTarget(
                target_type=target_type,
                identity=identity,
                application=application.lower(),
                window=window,
                location=location,
                confidence=confidence,
                source=source,
                ttl=ttl,
            )
            self._grounded_targets[gt.target_id] = gt
            logger.info(f"[TARGET_MEMORY] Registered GroundedTarget: id={gt.target_id} type={gt.target_type} ident='{gt.identity}' app={gt.application}")
            return gt

    def get_grounded_target(self, target_id: str) -> Optional[GroundedTarget]:
        with self._lock:
            return self._grounded_targets.get(target_id)

    def get_grounded_targets(self, active_only: bool = True, current_app: str = "") -> List[GroundedTarget]:
        with self._lock:
            if not active_only:
                return list(self._grounded_targets.values())
            return [t for t in self._grounded_targets.values() if t.is_valid(current_app=current_app)]

    def invalidate_app_targets(self, app_name: str, reason: str = "app_switched") -> int:
        """
        Spec Section 54-55: Invalidates in-page targets when the user navigates away or switches app.
        Prevents clicking stale search results or inputs from a previous application.
        """
        count = 0
        app_key = app_name.lower().strip()
        with self._lock:
            for gt in self._grounded_targets.values():
                if gt.application == app_key and gt.state == "VALID":
                    gt.invalidate(reason)
                    count += 1
            if count > 0:
                logger.info(f"[TARGET_MEMORY] Invalidated {count} targets for app '{app_name}' ({reason})")
        return count

    def switch_application(
        self,
        app_name: str,
        pid: int = 0,
        window_id: Any = None,
        title: str = "",
        path: str = "",
        task_id: str = "",
        session_id: str = "default",
    ) -> ApplicationContext:
        """
        Spec Section 7 & 8: Cross-Application context switch.
        Saves old application context, activates new application context,
        and invalidates stale in-page targets of the previous application.
        """
        with self._lock:
            old_app = self.app_manager.get_active_application()
            old_app_name = old_app.application if old_app else ""
            if old_app_name and old_app_name != app_name.lower():
                self.invalidate_app_targets(old_app_name, reason=f"switched_to_{app_name.lower()}")

            # Spec Section 54-55: Invalidate in-page grounded targets for other applications
            for gt in self._grounded_targets.values():
                if gt.application and gt.application != app_name.lower() and gt.state == "VALID":
                    gt.invalidate(reason=f"switched_to_{app_name.lower()}")

            app_ctx = self.app_manager.switch_application(
                app_name=app_name,
                pid=pid,
                window_id=window_id,
                title=title,
                path=path,
                task_id=task_id,
            )

            # Update live session context
            ctx = self.get_context(session_id)
            ctx.current_application = app_ctx.application
            if title:
                ctx.current_window = title

            return app_ctx

    def _find_matching_target(
        self,
        target_type: str,
        application: str,
        window_title: str,
        tab_title: str,
        resource_path: str,
    ) -> Optional[ActiveTarget]:
        for t in self._targets.values():
            if not t.is_valid():
                continue
            if t.target_type == target_type and t.application.lower() == application.lower():
                if resource_path and t.resource_path == resource_path:
                    return t
                if tab_title and tab_title.lower() in t.tab_title.lower():
                    return t
                if window_title and window_title.lower() in t.window_title.lower():
                    return t
                if not resource_path and not tab_title and not window_title:
                    return t
        return None

    def get_target(self, target_id: str) -> Optional[ActiveTarget]:
        with self._lock:
            return self._targets.get(target_id)

    def get_active_target(self, target_type: Optional[str] = None) -> Optional[ActiveTarget]:
        """Returns the most recent active target of the given type, or overall."""
        with self._lock:
            if target_type and target_type in self._active_target_by_type:
                tid = self._active_target_by_type[target_type]
                tgt = self._targets.get(tid)
                if tgt and tgt.is_valid():
                    return tgt
            if self._last_active_target_id:
                tgt = self._targets.get(self._last_active_target_id)
                if tgt and tgt.is_valid():
                    return tgt
            # Fallback: search backwards through targets
            for t in reversed(list(self._targets.values())):
                if t.is_valid() and (target_type is None or t.target_type == target_type):
                    return t
            return None

    def invalidate_target(self, query_or_id: str, reason: str = "closed") -> bool:
        """Invalidates a target by target_id or by window/tab/app query."""
        with self._lock:
            target = self._targets.get(query_or_id)
            if not target:
                q = query_or_id.lower()
                for t in self._targets.values():
                    if t.is_valid() and (
                        q in t.application.lower()
                        or q in t.window_title.lower()
                        or q in t.tab_title.lower()
                        or q in t.resource_path.lower()
                    ):
                        target = t
                        break

            if target and target.is_valid():
                target.invalidate(reason)
                if self._last_active_target_id == target.target_id:
                    self._last_active_target_id = None
                if target.target_type in self._active_target_by_type:
                    if self._active_target_by_type[target.target_type] == target.target_id:
                        self._active_target_by_type.pop(target.target_type, None)
                logger.info("[TARGET_MEMORY] Target invalidated: %s (%s)", target.target_id, reason)
                return True
            return False

    # ── Session Context Management ────────────────────────────────

    def get_context(self, session_id: str = "default") -> ActiveContext:
        """Returns the active context for a session, restoring persisted state if available."""
        with self._lock:
            if session_id not in self._session_contexts:
                ctx = ActiveContext(session_id=session_id)
                self._load_persisted_context(session_id, ctx)
                self._session_contexts[session_id] = ctx
            return self._session_contexts[session_id]

    get_active_context = get_context

    def update_context(self, session_id: str = "default", **kwargs) -> ActiveContext:
        """Updates active context state for a session and persists key browser/workspace fields."""
        with self._lock:
            ctx = self.get_context(session_id)
            ctx.update_world_state(**kwargs)
            self._save_persisted_context(session_id, ctx)
            return ctx

    def record_turn(
        self,
        session_id: str,
        user_msg: str,
        assistant_reply: str = "",
        actions: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Records a user/assistant turn in the active context."""
        with self._lock:
            ctx = self.get_context(session_id)
            if user_msg:
                ctx.add_turn("user", user_msg)
            if assistant_reply:
                ctx.add_turn("assistant", assistant_reply, actions=actions)
            if actions:
                for act in actions:
                    if act.get("success", False):
                        ctx.completed_actions.append(act)
                    else:
                        ctx.failed_actions.append(act)

    def pause_task(self, session_id: str = "default", topic: str = "") -> None:
        """Saves current active task context into paused_tasks for interruption recovery."""
        with self._lock:
            ctx = self.get_context(session_id)
            task_key = topic or ctx.current_goal or f"task_{int(time.time())}"
            if ctx.current_goal:
                ctx.paused_tasks[task_key] = {
                    "goal": ctx.current_goal,
                    "goal_type": ctx.current_goal_type,
                    "target": ctx.current_target,
                    "project": ctx.current_project,
                    "project_path": ctx.current_project_path,
                    "requirements": list(ctx.requirements),
                    "negative_constraints": list(ctx.negative_constraints),
                    "corrections": dict(ctx.corrections),
                    "paused_at": time.time(),
                }
                ctx.status = "PAUSED"
                logger.info("[TARGET_MEMORY] Paused task '%s' for session '%s'", task_key, session_id)

    def resume_task(self, session_id: str = "default", topic: str = "") -> Optional[ActiveContext]:
        """Resumes a paused task matching topic or most recent paused task."""
        with self._lock:
            ctx = self.get_context(session_id)
            if not ctx.paused_tasks:
                return None
            target_key = None
            if topic:
                for k in ctx.paused_tasks:
                    if topic.lower() in k.lower() or any(w in k.lower() for w in topic.lower().split() if len(w) > 2):
                        target_key = k
                        break
            if not target_key:
                # Most recent paused task
                target_key = list(ctx.paused_tasks.keys())[-1]
            if target_key:
                saved = ctx.paused_tasks.pop(target_key)
                ctx.current_goal = saved.get("goal", ctx.current_goal)
                ctx.current_goal_type = saved.get("goal_type", ctx.current_goal_type)
                ctx.current_target = saved.get("target", ctx.current_target)
                ctx.current_project = saved.get("project", ctx.current_project)
                ctx.current_project_path = saved.get("project_path", ctx.current_project_path)
                ctx.requirements = saved.get("requirements", ctx.requirements)
                ctx.negative_constraints = saved.get("negative_constraints", ctx.negative_constraints)
                ctx.corrections = saved.get("corrections", ctx.corrections)
                ctx.status = "ACTIVE"
                logger.info("[TARGET_MEMORY] Resumed task '%s' for session '%s'", target_key, session_id)
                return ctx
            return None

    def get_semantic_summary(self, session_id: str = "default") -> str:
        """Returns compact semantic summary for session."""
        return self.get_context(session_id).get_semantic_summary()

    # ── Semantic Reference Resolution ─────────────────────────────

    def resolve_reference(self, text: str, session_id: str = "default") -> Tuple[str, Optional[ActiveTarget]]:
        """
        Resolves natural language references to concrete targets.
        Spec Section 16 & 53-55:
          ye, woh, isko, usko, isme, usme, yaha, waha, same, wahi,
          this, that, it, there, current one, active one,
          left wala, right wala, that tab, current tab, etc.

        Returns (resolved_text, resolved_target).
        """
        ctx = self.get_context(session_id)
        resolved = text
        matched_target: Optional[ActiveTarget] = None

        active_tab_tgt = self.get_active_target("browser_tab")
        active_win_tgt = self.get_active_target("window")
        active_file_tgt = self.get_active_target("file")
        active_any = self.get_active_target()

        # 1. Tab-specific references: "that tab", "current tab", "ye tab", "us tab", "wahi tab"
        tab_patterns = [
            r'\b(that tab|this tab|current tab|the tab|us tab|ye tab|yeh tab|wahi tab|same tab)\b',
            r'\b(that window|this window|current window|us window|ye window|yeh window)\b',
        ]
        for pat in tab_patterns:
            if re.search(pat, resolved, flags=re.IGNORECASE):
                target_to_use = active_tab_tgt or active_win_tgt or active_any
                if target_to_use:
                    matched_target = target_to_use
                    replacement = target_to_use.tab_title or target_to_use.window_title or target_to_use.application
                    resolved = re.sub(pat, replacement, resolved, flags=re.IGNORECASE)
                break

        # 2. Sequential search in current target: "search X" when current target is YouTube or Chrome
        # E.g., user says: "Jethalal search karo" while YouTube tab is open.
        # Never rewrite explicit platform searches ("YouTube par ...", "Spotify on ...") or compound chains.
        if active_tab_tgt and "youtube" in (active_tab_tgt.tab_title.lower() + active_tab_tgt.page_url.lower() + active_tab_tgt.application.lower()):
            explicit_platform = re.search(
                r'\b(?:youtube|yt|google|browser|chrome|bing|spotify|amazon|flipkart|netflix|github|wikipedia|reddit|instagram|twitter|maps)\b'
                r'|\b(?:par|pe|mein|me|on|in)\b.*\b(?:search|dhundho|dhundh|khojo|find)\b'
                r'|\b(?:and|aur|phir|then|fullscreen|full\s+screen|play|chalao|video)\b',
                resolved,
                flags=re.IGNORECASE,
            )
            m_search = None if explicit_platform else re.search(
                r'^(?:nova\s+)?([a-zA-Z0-9_\-\s]+?)\s+(?:search|dhundho|dhundh|khojo)\s*(?:karo|kar)?$',
                resolved,
                flags=re.IGNORECASE,
            )
            if m_search:
                query = m_search.group(1).strip()
                resolved = f"Search YouTube for '{query}' in current tab"
                matched_target = active_tab_tgt

        # 3. Project / Workspace / Location pronouns: "isme", "usme", "ismein", "usmein", "in this", "in that"
        location_target = (
            ctx.current_project_path
            or ctx.current_folder
            or ctx.current_file
            or ctx.current_project
            or (active_any.resource_path if active_any else "")
        )
        if location_target:
            location_patterns = [
                (r'\b(isme|is\s+mein|ismein)\b', location_target),
                (r'\b(usme|us\s+mein|usmein)\b', location_target),
                (r'\b(in this|in that|inside it|inside this|inside that)\b', f"in {location_target}"),
                (r'\b(same project|wahi project|usi project)\b', location_target),
            ]
            for pat, rep in location_patterns:
                if re.search(pat, resolved, flags=re.IGNORECASE):
                    resolved = re.sub(pat, rep, resolved, count=1, flags=re.IGNORECASE)
                    break

        # 4. Item / Entity pronouns: "isko", "usko", "isse", "usse", "ye", "woh", "this", "that", "it"
        # Check for intra-utterance entity definition (e.g. "Desktop par CD folder banao, usko VS Code me kholo...")
        _STOP_WORDS = {"ek", "naya", "nayi", "new", "this", "that", "par", "pe", "ka", "ki", "ke", "koi", "ye", "woh"}
        intra_f = re.search(r'([a-zA-Z0-9_\-\.]+)\s+(?:naam\s+ka\s+)?folder\s+(?:banao|bana|create|make)', text, flags=re.IGNORECASE)
        if not intra_f:
            intra_f = re.search(r'(?:create|make|banao)\s+(?:ek\s+)?(?:a\s+)?folder\s+(?:named\s+|called\s+)?([a-zA-Z0-9_\-\.]+)', text, flags=re.IGNORECASE)
        intra_folder = f"{intra_f.group(1).strip()} folder" if intra_f and intra_f.group(1).strip().lower() not in _STOP_WORDS else ""

        intra_file_m = re.search(r'([a-zA-Z0-9_\-\.]+)\s+(?:naam\s+ki\s+)?file\s+(?:banao|bana|create|make)', text, flags=re.IGNORECASE)
        if not intra_file_m:
            intra_file_m = re.search(r'(?:create|make|banao)\s+(?:ek\s+)?(?:a\s+)?file\s+(?:named\s+|called\s+)?([a-zA-Z0-9_\-\.]+)', text, flags=re.IGNORECASE)
        intra_file = intra_file_m.group(1).strip() if intra_file_m and intra_file_m.group(1).strip().lower() not in _STOP_WORDS else ""

        file_target = intra_file or ctx.current_file or (active_file_tgt.resource_path if active_file_tgt else "")
        folder_target = intra_folder or ctx.current_folder or (active_any.resource_path if active_any and active_any.target_type == "folder" else "")
        app_target = ctx.current_application or (active_win_tgt.application if active_win_tgt else "")
        primary_target_str = (
            intra_file
            or intra_folder
            or ctx.current_target
            or file_target
            or folder_target
            or ctx.current_project
            or app_target
            or (active_any.tab_title if active_any else "")
        )

        # "same file", "wahi file"
        if file_target:
            resolved = re.sub(r'\b(same file|wahi file|us file|is file)\b', file_target, resolved, flags=re.IGNORECASE)
        # "same folder", "wahi folder"
        if folder_target:
            resolved = re.sub(r'\b(same folder|wahi folder|us folder|is folder)\b', folder_target, resolved, flags=re.IGNORECASE)

        if primary_target_str:
            pronoun_patterns = [
                (r'\b(isko|is ko|is cheez ko|isse)\b', primary_target_str),
                (r'\b(usko|us ko|us cheez ko|usse)\b', primary_target_str),
                (r'\b(wahi wala|same wala|wahi|same)\b', primary_target_str),
                (r'\b(that|this|it)\b(?!\s+(?:tab|window|file|folder|project))', primary_target_str),
            ]
            for pat, rep in pronoun_patterns:
                if re.search(pat, resolved, flags=re.IGNORECASE):
                    resolved = re.sub(pat, rep, resolved, count=1, flags=re.IGNORECASE)
                    if active_any:
                        matched_target = active_any
                    break

        # 5. Spatial references: "left wala", "right wala", "upar wala", "niche wala"
        if ctx.spatial_layout:
            if "left" in ctx.spatial_layout and re.search(r'\b(left wala|left side wala|left window)\b', resolved, flags=re.IGNORECASE):
                left_app = ctx.spatial_layout["left"]
                resolved = re.sub(r'\b(left wala|left side wala|left window)\b', left_app, resolved, flags=re.IGNORECASE)
            if "right" in ctx.spatial_layout and re.search(r'\b(right wala|right side wala|right window)\b', resolved, flags=re.IGNORECASE):
                right_app = ctx.spatial_layout["right"]
                resolved = re.sub(r'\b(right wala|right side wala|right window)\b', right_app, resolved, flags=re.IGNORECASE)

        return resolved, matched_target


# ── Global Singleton ──────────────────────────────────────────────

_target_memory: Optional[TargetMemory] = None
_tm_lock = threading.Lock()


def get_target_memory() -> TargetMemory:
    """Returns the canonical TargetMemory singleton. Thread-safe."""
    global _target_memory
    if _target_memory is None:
        with _tm_lock:
            if _target_memory is None:
                _target_memory = TargetMemory()
    return _target_memory


def get_application_context_manager() -> ApplicationContextManager:
    """Returns the canonical ApplicationContextManager singleton."""
    return ApplicationContextManager.get_instance()


def get_active_context(session_id: str = "default") -> ActiveContext:
    """Returns the current ActiveContext from TargetMemory."""
    return get_target_memory().get_context(session_id)

