"""
NOVA World State Model — Live Reality Layer
═══════════════════════════════════════════════════════════════════
Provides a unified, cached snapshot of the current computer state.

WORLD STATE ≠ MEMORY.
  World State = what is true RIGHT NOW on this machine.
  Memory      = what happened BEFORE (task history, preferences).

When both exist:
  CURRENT WORLD STATE ALWAYS WINS over memory.

Architecture:
  WorldStateModel (singleton)
    ├── snapshot()  → fast cached read (default)
    ├── refresh()   → force fresh scan
    └── WorldState dataclass
          ├── running_apps     (from list_running_applications)
          ├── installed_apps   (from get_app_registry)
          ├── active_windows   (window titles + HWNDs)
          ├── foreground_app   (which app has focus)
          ├── active_processes (process names + PIDs)
          └── system_info      (CPU, RAM, disk)

Cache TTLs:
  running_apps + foreground:  5s
  installed_apps:            60s
  system_info:               30s
"""

from __future__ import annotations

import os
import time
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nova.world_state")


# ═══════════════════════════════════════════════════════════════════
# WORLD STATE DATACLASS
# ═══════════════════════════════════════════════════════════════════

@dataclass
class WorldState:
    """
    Point-in-time snapshot of the real computer state.
    All fields represent CURRENT reality, not past state.
    """
    # Running applications + linked window info
    running_apps: List[Dict[str, Any]] = field(default_factory=list)
    # Installed application registry (app_id → metadata dict)
    installed_apps: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # All visible windows (title, hwnd, pid, process_name)
    active_windows: List[Dict[str, Any]] = field(default_factory=list)
    # Currently focused app (window title + process name)
    foreground_app: Optional[str] = None
    foreground_process: Optional[str] = None
    # Active processes (pid, name, exe)
    active_processes: List[Dict[str, Any]] = field(default_factory=list)
    # Basic system info
    system_info: Dict[str, Any] = field(default_factory=dict)
    # Snapshot metadata
    snapshot_at: float = field(default_factory=time.time)
    scan_duration_ms: int = 0
    is_partial: bool = False   # True if some scans failed gracefully

    def is_app_running(self, name: str) -> bool:
        """Check if an application (by name) is currently running."""
        name_lower = name.lower()
        for app in self.running_apps:
            dname = app.get("display_name", "").lower()
            proc = app.get("process_name", "").lower()
            title = app.get("window_title", "").lower()
            if name_lower in dname or name_lower in proc or name_lower in title:
                return True
        return False

    def is_app_installed(self, name: str) -> bool:
        """Check if an application (by name) is installed on this system."""
        name_lower = name.lower()
        for app_id, meta in self.installed_apps.items():
            dname = meta.get("display_name", "").lower()
            aliases = [a.lower() for a in meta.get("aliases", [])]
            if name_lower == dname or name_lower in aliases or name_lower in app_id:
                return True
        return False

    def get_running_app_info(self, name: str) -> Optional[Dict[str, Any]]:
        """Get full info for a running app by name. Returns None if not running."""
        name_lower = name.lower()
        for app in self.running_apps:
            dname = app.get("display_name", "").lower()
            proc = app.get("process_name", "").lower()
            if name_lower in dname or name_lower in proc:
                return app
        return None

    def get_installed_app_info(self, name: str) -> Optional[Dict[str, Any]]:
        """Get full info for an installed app by name."""
        name_lower = name.lower()
        for app_id, meta in self.installed_apps.items():
            dname = meta.get("display_name", "").lower()
            if name_lower == dname or name_lower in app_id:
                return meta
        return None

    def to_summary_dict(self) -> Dict[str, Any]:
        """Returns a concise summary dict for use in prompts and logs."""
        return {
            "running_apps": [
                {
                    "name": a.get("display_name", a.get("process_name", "?")),
                    "pid": a.get("pid"),
                    "is_foreground": a.get("is_foreground", False),
                }
                for a in self.running_apps[:20]  # cap for prompt size
            ],
            "foreground_app": self.foreground_app,
            "installed_app_count": len(self.installed_apps),
            "snapshot_age_s": round(time.time() - self.snapshot_at, 1),
            "is_partial": self.is_partial,
        }


# ═══════════════════════════════════════════════════════════════════
# WORLD STATE MODEL
# ═══════════════════════════════════════════════════════════════════

class WorldStateModel:
    """
    Singleton that maintains a continuously updated view of the
    current computer reality.
    
    Usage:
        from modules.nova_world_state import get_world_state
        ws = get_world_state().snapshot()
        if ws.is_app_running("Instagram"):
            ...
    """

    _RUNNING_TTL   = 5.0    # seconds — how fresh running/window state must be
    _INSTALLED_TTL = 60.0   # seconds — installed apps don't change often
    _SYSTEM_TTL    = 30.0   # seconds — CPU/RAM info

    def __init__(self):
        self._lock = threading.Lock()
        self._state: Optional[WorldState] = None
        self._running_cached_at: float = 0.0
        self._installed_cached_at: float = 0.0
        self._system_cached_at: float = 0.0
        # Cached sub-components
        self._cached_running: List[Dict] = []
        self._cached_installed: Dict[str, Dict] = {}
        self._cached_windows: List[Dict] = []
        self._cached_processes: List[Dict] = []
        self._cached_system: Dict[str, Any] = {}
        logger.info("[WORLD_STATE] WorldStateModel initialized")

    def snapshot(self) -> WorldState:
        """
        Returns current world state. Uses cached data within TTL.
        This is the fast path for most callers.
        """
        self._refresh_stale()
        return self._build_state()

    def refresh(self) -> WorldState:
        """
        Forces a complete fresh scan of all world state components.
        Use when you need guaranteed current data (e.g., before critical actions).
        """
        with self._lock:
            # Reset all cache timestamps to force refresh
            self._running_cached_at = 0.0
            self._installed_cached_at = 0.0
            self._system_cached_at = 0.0
        return self.snapshot()

    def is_app_running(self, name: str) -> bool:
        """Quick check: is app currently running? Uses cached running list."""
        return self.snapshot().is_app_running(name)

    def is_app_installed(self, name: str) -> bool:
        """Quick check: is app installed? Uses cached registry."""
        return self.snapshot().is_app_installed(name)

    def get_foreground_app(self) -> Optional[str]:
        """Returns the name of the currently focused application."""
        return self.snapshot().foreground_app

    def get_world_context_for_prompt(self) -> str:
        """
        Returns a compact text description of world state for LLM prompts.
        Keeps token count low while providing enough context.
        """
        ws = self.snapshot()
        lines = []

        fg = ws.foreground_app
        if fg:
            lines.append(f"Foreground app: {fg}")

        running_names = list({
            a.get("display_name", a.get("process_name", ""))
            for a in ws.running_apps
            if a.get("display_name") or a.get("process_name")
        })[:15]
        if running_names:
            lines.append(f"Running apps: {', '.join(running_names)}")

        lines.append(f"Installed apps: {len(ws.installed_apps)} apps in registry")

        return "\n".join(lines)

    # ── Internal refresh logic ──────────────────────────────────────

    def _refresh_stale(self):
        """Refresh only the components that have exceeded their TTL."""
        now = time.time()

        if (now - self._running_cached_at) > self._RUNNING_TTL:
            self._scan_running()
        if (now - self._installed_cached_at) > self._INSTALLED_TTL:
            self._scan_installed()
        if (now - self._system_cached_at) > self._SYSTEM_TTL:
            self._scan_system()

    def _scan_running(self):
        """Scan running applications and windows."""
        start = time.time()
        try:
            from modules.agent import list_running_applications
            apps = list_running_applications()
            windows = []
            fg_app = None
            fg_proc = None
            for app in apps:
                if isinstance(app, dict):
                    if app.get("is_foreground"):
                        fg_app = app.get("display_name") or app.get("window_title")
                        fg_proc = app.get("process_name")
                    w = {
                        "title": app.get("window_title", ""),
                        "hwnd": app.get("hwnd"),
                        "pid": app.get("pid"),
                        "process_name": app.get("process_name", ""),
                    }
                    windows.append(w)
            with self._lock:
                self._cached_running = apps
                self._cached_windows = windows
                self._cached_fg_app = fg_app
                self._cached_fg_proc = fg_proc
                self._running_cached_at = time.time()
            logger.debug(
                "[WORLD_STATE] Running scan: %d apps, fg=%s (%.0fms)",
                len(apps), fg_app, (time.time() - start) * 1000,
            )
        except Exception as e:
            logger.debug("[WORLD_STATE] Running scan partial failure: %s", e)
            with self._lock:
                self._cached_running = []
                self._running_cached_at = time.time()

    def _scan_installed(self):
        """Scan installed application registry."""
        start = time.time()
        try:
            from modules.agent import get_app_registry
            registry = get_app_registry()
            installed = {}
            for app_id, rec in registry.items():
                rec_dict = rec.to_dict() if hasattr(rec, "to_dict") else dict(rec)
                installed[app_id] = rec_dict
            with self._lock:
                self._cached_installed = installed
                self._installed_cached_at = time.time()
            logger.debug(
                "[WORLD_STATE] Installed scan: %d apps (%.0fms)",
                len(installed), (time.time() - start) * 1000,
            )
        except Exception as e:
            logger.debug("[WORLD_STATE] Installed scan partial failure: %s", e)
            with self._lock:
                self._cached_installed = {}
                self._installed_cached_at = time.time()

    def _scan_system(self):
        """Scan basic system metrics."""
        start = time.time()
        info: Dict[str, Any] = {}
        try:
            import psutil
            info["cpu_percent"] = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            info["ram_percent"] = mem.percent
            info["ram_available_gb"] = round(mem.available / (1024 ** 3), 1)
            # Top processes by memory
            procs = []
            for p in sorted(
                psutil.process_iter(["pid", "name", "memory_percent"]),
                key=lambda p: p.info.get("memory_percent") or 0,
                reverse=True,
            )[:10]:
                procs.append({
                    "pid": p.info.get("pid"),
                    "name": p.info.get("name", ""),
                    "memory_percent": round(p.info.get("memory_percent") or 0, 1),
                })
            with self._lock:
                self._cached_processes = procs
                self._cached_system = info
                self._system_cached_at = time.time()
        except ImportError:
            with self._lock:
                self._cached_system = {}
                self._system_cached_at = time.time()
        except Exception as e:
            logger.debug("[WORLD_STATE] System scan partial failure: %s", e)
            with self._lock:
                self._cached_system = {}
                self._system_cached_at = time.time()

    def _build_state(self) -> WorldState:
        """Build a WorldState from cached components."""
        with self._lock:
            return WorldState(
                running_apps=list(self._cached_running),
                installed_apps=dict(self._cached_installed),
                active_windows=list(self._cached_windows),
                foreground_app=getattr(self, "_cached_fg_app", None),
                foreground_process=getattr(self, "_cached_fg_proc", None),
                active_processes=list(self._cached_processes),
                system_info=dict(self._cached_system),
                snapshot_at=time.time(),
                is_partial=(len(self._cached_installed) == 0 and len(self._cached_running) == 0),
            )


# ═══════════════════════════════════════════════════════════════════
# SINGLETON ACCESS
# ═══════════════════════════════════════════════════════════════════

_world_state_model: Optional[WorldStateModel] = None
_wsm_lock = threading.Lock()


def get_world_state() -> WorldStateModel:
    """Returns the canonical WorldStateModel singleton. Thread-safe."""
    global _world_state_model
    if _world_state_model is None:
        with _wsm_lock:
            if _world_state_model is None:
                _world_state_model = WorldStateModel()
    return _world_state_model


get_world_state_model = get_world_state


def world_snapshot() -> WorldState:
    """Convenience: get current world state snapshot."""
    return get_world_state().snapshot()
