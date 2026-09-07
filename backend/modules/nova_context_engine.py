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
import time
import uuid
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.context_engine")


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
# Live World & Task Context (Spec Section 13, 51, 52)
# ══════════════════════════════════════════════════════════════════

@dataclass
class LiveTaskContext:
    """
    Live task and computer state snapshot for a session or task.
    Spec Section 13 & 51-52.
    """
    session_id: str
    goal_id: str = ""
    current_goal: str = ""
    current_subtask: str = ""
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
    current_target_id: Optional[str] = None
    spatial_layout: Dict[str, str] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)
    updated_at: float = field(default_factory=time.time)

    def update_world_state(self, **kwargs) -> None:
        for k, v in kwargs.items():
            if hasattr(self, k) and v:
                setattr(self, k, v)
        self.updated_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "goal_id": self.goal_id,
            "current_goal": self.current_goal,
            "current_subtask": self.current_subtask,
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
            "spatial_layout": self.spatial_layout,
            "updated_at": self.updated_at,
        }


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
        self._lock = threading.Lock()
        logger.info("[TARGET_MEMORY] TargetMemory initialized.")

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
    ) -> ActiveTarget:
        """Registers a new active target or updates existing target."""
        with self._lock:
            existing = self._find_matching_target(target_type, application, window_title, tab_title, resource_path)
            if existing:
                existing.window_title = window_title or existing.window_title
                existing.tab_title = tab_title or existing.tab_title
                existing.page_url = page_url or existing.page_url
                existing.resource_path = resource_path or existing.resource_path
                existing.state = "ACTIVE"
                existing.updated_at = time.time()
                if metadata:
                    existing.metadata.update(metadata)
                target = existing
            else:
                target = ActiveTarget(
                    target_type=target_type,
                    application=application.lower(),
                    window_title=window_title,
                    tab_title=tab_title,
                    page_url=page_url,
                    resource_path=resource_path,
                    ownership=ownership,
                    metadata=metadata or {},
                )
                self._targets[target.target_id] = target

            self._active_target_by_type[target_type] = target.target_id
            self._last_active_target_id = target.target_id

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
                if os.path.isdir(resource_path):
                    ctx.current_folder = resource_path
                else:
                    ctx.current_file = resource_path
                    ctx.current_folder = os.path.dirname(resource_path)

            logger.info(
                "[TARGET_MEMORY] Registered target: id=%s app=%s type=%s tab=%s win=%s",
                target.target_id, target.application, target.target_type, target.tab_title, target.window_title
            )
            return target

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

    def get_context(self, session_id: str) -> LiveTaskContext:
        with self._lock:
            return self._session_contexts.setdefault(session_id, LiveTaskContext(session_id=session_id))

    def update_context(self, session_id: str, **kwargs) -> None:
        with self._lock:
            ctx = self._session_contexts.setdefault(session_id, LiveTaskContext(session_id=session_id))
            ctx.update_world_state(**kwargs)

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
        # E.g., user says: "Jethalal search karo" while YouTube tab is open
        if active_tab_tgt and "youtube" in (active_tab_tgt.tab_title.lower() + active_tab_tgt.page_url.lower() + active_tab_tgt.application.lower()):
            m_search = re.search(r'^(?:nova\s+)?([a-zA-Z0-9_\-\s]+?)\s+(?:search|dhundho|dhundh|khojo)\s*(?:karo|kar)?$', resolved, flags=re.IGNORECASE)
            if m_search and not any(kw in resolved.lower() for kw in ("google", "browser", "bing")):
                query = m_search.group(1).strip()
                resolved = f"Search YouTube for '{query}' in current tab"
                matched_target = active_tab_tgt

        # 3. File / Item pronouns: "isko", "usko", "isme", "usme", "ye", "woh", "this", "that", "it"
        file_target = ctx.current_file or (active_file_tgt.resource_path if active_file_tgt else "")
        folder_target = ctx.current_folder or (active_any.resource_path if active_any and active_any.target_type == "folder" else "")
        app_target = ctx.current_application or (active_win_tgt.application if active_win_tgt else "")

        # "same file", "wahi file"
        if file_target:
            resolved = re.sub(r'\b(same file|wahi file|us file|is file)\b', file_target, resolved, flags=re.IGNORECASE)
        # "same folder", "wahi folder"
        if folder_target:
            resolved = re.sub(r'\b(same folder|wahi folder|us folder|is folder)\b', folder_target, resolved, flags=re.IGNORECASE)

        # Pronouns: isko, usko
        primary_target_str = file_target or folder_target or app_target or (active_any.tab_title if active_any else "")
        if primary_target_str:
            pronoun_patterns = [
                (r'\b(isko|is ko|is cheez ko)\b', primary_target_str),
                (r'\b(usko|us ko|us cheez ko)\b', primary_target_str),
                (r'\b(that|this|it)\b(?!\s+(?:tab|window|file|folder))', primary_target_str),
            ]
            for pat, rep in pronoun_patterns:
                if re.search(pat, resolved, flags=re.IGNORECASE):
                    resolved = re.sub(pat, rep, resolved, count=1, flags=re.IGNORECASE)
                    if active_any:
                        matched_target = active_any
                    break

        # 4. Spatial references: "left wala", "right wala", "upar wala", "niche wala"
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
