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
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nova.world_state")


class DeltaType:
    APP_OPENED = "APP_OPENED"
    APP_CLOSED = "APP_CLOSED"
    WINDOW_CHANGED = "WINDOW_CHANGED"
    TAB_CHANGED = "TAB_CHANGED"
    URL_CHANGED = "URL_CHANGED"
    FILE_CREATED = "FILE_CREATED"
    FILE_MODIFIED = "FILE_MODIFIED"
    PROCESS_STARTED = "PROCESS_STARTED"
    PROCESS_STOPPED = "PROCESS_STOPPED"
    PROJECT_CHANGED = "PROJECT_CHANGED"
    FOCUS_CHANGED = "FOCUS_CHANGED"
    DEVICE_STATE_CHANGED = "DEVICE_STATE_CHANGED"
    TASK_STARTED = "TASK_STARTED"
    TASK_COMPLETED = "TASK_COMPLETED"


@dataclass
class WorldModelDelta:
    """Spec Section 4: Event-driven World Model Delta representation."""
    delta_type: str
    entity_id: str
    details: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "delta_type": self.delta_type,
            "entity_id": self.entity_id,
            "details": self.details,
            "timestamp": self.timestamp,
        }


# ═══════════════════════════════════════════════════════════════════
# WORLD STATE DATACLASS
# ═══════════════════════════════════════════════════════════════════

@dataclass
class WorldState:
    """
    Spec Section 2: Point-in-time snapshot of the real computer state across 21 dimensions.
    All fields represent CURRENT reality, not past state.
    """
    # 1. Applications
    applications: List[Dict[str, Any]] = field(default_factory=list)
    running_apps: List[Dict[str, Any]] = field(default_factory=list)
    installed_apps: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    # 2. Windows & Foreground Window
    windows: List[Dict[str, Any]] = field(default_factory=list)
    active_windows: List[Dict[str, Any]] = field(default_factory=list)
    foreground_app: Optional[str] = None
    foreground_process: Optional[str] = None
    foreground_window: Optional[Dict[str, Any]] = None

    # 3. Processes
    processes: List[Dict[str, Any]] = field(default_factory=list)
    active_processes: List[Dict[str, Any]] = field(default_factory=list)

    # 4. Browsers, 5. Tabs, 6. URLs
    browsers: List[Dict[str, Any]] = field(default_factory=list)
    tabs: List[Dict[str, Any]] = field(default_factory=list)
    urls: List[str] = field(default_factory=list)

    # 7. Files, 8. Folders, 9. Projects, 10. Workspaces
    files: List[Dict[str, Any]] = field(default_factory=list)
    folders: List[str] = field(default_factory=list)
    projects: List[Dict[str, Any]] = field(default_factory=list)
    workspaces: List[str] = field(default_factory=list)

    # 11. Terminals, 12. Databases
    terminals: List[Dict[str, Any]] = field(default_factory=list)
    databases: List[Dict[str, Any]] = field(default_factory=list)

    # 13. Devices, 14. Network, 15. Services
    devices: Dict[str, Any] = field(default_factory=dict)
    network: Dict[str, Any] = field(default_factory=dict)
    services: List[Dict[str, Any]] = field(default_factory=list)

    # 16. Clipboard, 17. Foreground Window, 18. Keyboard State, 19. Mouse State
    clipboard: Dict[str, Any] = field(default_factory=dict)
    keyboard_state: Dict[str, Any] = field(default_factory=dict)
    mouse_state: Dict[str, Any] = field(default_factory=dict)

    # 20. Active Tasks, 21. Agents, User Session
    active_tasks: List[Dict[str, Any]] = field(default_factory=list)
    agents: Dict[str, str] = field(default_factory=dict)
    current_user_session: Dict[str, Any] = field(default_factory=dict)

    # System Metrics & Metadata
    system_info: Dict[str, Any] = field(default_factory=dict)
    snapshot_at: float = field(default_factory=time.time)
    scan_duration_ms: int = 0
    is_partial: bool = False
    observation_status: Dict[str, Any] = field(default_factory=dict)
    remembered_context: Dict[str, Any] = field(default_factory=dict)

    def is_app_running(self, name: str) -> bool:
        """Check if an application (by name) is currently running."""
        name_lower = name.lower()
        if not name_lower.strip():
            return False
        search_list = self.applications or self.running_apps
        for app in search_list:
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
        search_list = self.applications or self.running_apps
        for app in search_list:
            dname = app.get("display_name", "").lower()
            proc = app.get("process_name", "").lower()
            if name_lower in dname or name_lower in proc:
                return app
        return None

    def to_dict(self) -> Dict[str, Any]:
        """Converts WorldState into a serializable dictionary."""
        from dataclasses import asdict
        return asdict(self)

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
        apps = self.applications or self.running_apps
        return {
            "running_apps": [
                {
                    "name": a.get("display_name", a.get("process_name", "?")),
                    "pid": a.get("pid"),
                    "is_foreground": a.get("is_foreground", False),
                }
                for a in apps[:20]
            ],
            "foreground_app": self.foreground_app,
            "installed_app_count": len(self.installed_apps),
            "open_tab_count": len(self.tabs),
            "open_project_count": len(self.projects),
            "active_task_count": len(self.active_tasks),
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
        self._delta_history: List[WorldModelDelta] = []
        self._scan_errors: Dict[str, str] = {}
        self._scan_lock = threading.Lock()
        logger.info("[WORLD_STATE] WorldStateModel 5.0 initialized")

    def record_delta(
        self,
        delta_type: str,
        entity_id: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> WorldModelDelta:
        """
        Spec Section 4: Records an event-driven world model delta.
        Prevents full rescanning by applying fine-grained state updates.
        """
        d = WorldModelDelta(
            delta_type=delta_type,
            entity_id=entity_id,
            details=details or {},
            timestamp=time.time(),
        )
        with self._lock:
            self._delta_history.append(d)
            if delta_type in (DeltaType.APP_OPENED, DeltaType.APP_CLOSED,
                              DeltaType.WINDOW_CHANGED, DeltaType.FOCUS_CHANGED):
                self._running_cached_at = 0.0
            if delta_type in (DeltaType.PROCESS_STARTED, DeltaType.PROCESS_STOPPED,
                              DeltaType.DEVICE_STATE_CHANGED):
                self._system_cached_at = 0.0
            if len(self._delta_history) > 500:
                self._delta_history = self._delta_history[-250:]
        logger.debug("[WORLD_STATE_DELTA] %s: %s (%s)", delta_type, entity_id, details)
        return d

    def get_recent_deltas(self, limit: int = 50) -> List[WorldModelDelta]:
        """Returns the most recent world model deltas."""
        with self._lock:
            return list(self._delta_history[-limit:])

    def reconcile_with_memory(
        self,
        memory_target: str,
        memory_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Spec Section 3: World Model Observation Gate.
        MEMORY = what happened.
        WORLD MODEL = what exists now.
        Rule: Current World State ALWAYS WINS over memory for execution.
        """
        ws = self.snapshot()
        t_clean = memory_target.lower().strip()
        mem_state = memory_state or {}
        assumed_open = mem_state.get("open", True)
        is_running = ws.is_app_running(t_clean)

        if not t_clean or ws.observation_status.get("applications", {}).get("status") != "observed":
            return {"divergence": None, "winner": "unknown", "world_state": "UNKNOWN",
                    "memory_state": "OPEN" if assumed_open else "CLOSED",
                    "recovery_required": True, "recovery_action": "observe",
                    "target": memory_target, "message": "A current application observation is required."}

        if assumed_open and not is_running:
            logger.warning(
                "[WORLD_RECONCILE] Discrepancy detected: memory assumes '%s' is open, but world model detects it is CLOSED. World wins.",
                memory_target,
            )
            return {
                "divergence": True,
                "winner": "world",
                "world_state": "CLOSED",
                "memory_state": "OPEN",
                "recovery_required": True,
                "recovery_action": "open_app",
                "target": memory_target,
                "message": f"World state discrepancy: '{memory_target}' is currently closed on this machine.",
            }

        return {
            "divergence": False,
            "winner": "world",
            "world_state": "OPEN" if is_running else "CLOSED",
            "memory_state": "OPEN" if assumed_open else "CLOSED",
            "recovery_required": False,
            "recovery_action": "none",
            "target": memory_target,
            "message": f"World state matches memory assumption for '{memory_target}'.",
        }

    def snapshot(self) -> WorldState:
        """
        Returns current world state. Uses cached data within TTL.
        This is the fast path for most callers.
        """
        with self._scan_lock:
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

    def get_application_context(self, app_name: str) -> Dict[str, Any]:
        """
        Spec Section 19: Application Context Object.
        Maintains application, process, pid, window, windowId, title,
        focused, workspace, browserTab, url, currentTarget, lastAction,
        lastResult, taskOwner, lastVerifiedState, timestamp.
        """
        ws = self.snapshot()
        name_clean = (app_name or "").lower().strip()
        matched_app = None
        for app in ws.running_apps:
            if name_clean and (name_clean in str(app.get("display_name", "")).lower() or name_clean in str(app.get("process_name", "")).lower()):
                matched_app = app
                break

        is_focused = False
        if ws.foreground_app and name_clean and name_clean in ws.foreground_app.lower():
            is_focused = True

        return {
            "application": app_name,
            "process": matched_app.get("process_name", "") if matched_app else "",
            "pid": matched_app.get("pid") if matched_app else None,
            "window": matched_app.get("window_title", "") if matched_app else "",
            "windowId": matched_app.get("hwnd") if matched_app else None,
            "title": matched_app.get("window_title", "") if matched_app else "",
            "focused": is_focused,
            "workspace": matched_app.get("workspace", "") if matched_app else "",
            "browserTab": None,
            "url": None,
            "currentTarget": None,
            "lastAction": None,
            "lastResult": None,
            "taskOwner": None,
            "lastVerifiedState": ("UNKNOWN" if ws.observation_status.get("applications", {}).get("status") != "observed"
                                  else "ACTIVE" if matched_app else "CLOSED"),
            "timestamp": ws.observation_status.get("applications", {}).get("observed_at"),
        }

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
                previous = {(a.get("pid"), a.get("hwnd")): a for a in self._cached_running}
                current = {(a.get("pid"), a.get("hwnd")): a for a in apps}
                for key in current.keys() - previous.keys():
                    self._delta_history.append(WorldModelDelta(DeltaType.APP_OPENED, str(key), deepcopy(current[key])))
                for key in previous.keys() - current.keys():
                    self._delta_history.append(WorldModelDelta(DeltaType.APP_CLOSED, str(key), deepcopy(previous[key])))
                for key in current.keys() & previous.keys():
                    if current[key].get("window_title") != previous[key].get("window_title"):
                        self._delta_history.append(WorldModelDelta(DeltaType.WINDOW_CHANGED, str(key), deepcopy(current[key])))
                if fg_app != getattr(self, "_cached_fg_app", None):
                    self._delta_history.append(WorldModelDelta(DeltaType.FOCUS_CHANGED, str(fg_proc), {"title": fg_app}))
                self._delta_history = self._delta_history[-500:]
                self._scan_errors.pop("applications", None)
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
                self._scan_errors["applications"] = str(e)
                self._running_cached_at = time.time()

    def _scan_installed(self):
        """Scan installed application registry."""
        start = time.time()
        try:
            from modules.agent import get_app_registry
            registry = get_app_registry()
            installed = {}
            for app_id, rec in registry.items():
                rec_dict = rec.to_dict() if hasattr(rec, "to_dict") else (vars(rec) if hasattr(rec, "__dict__") else {})
                installed[app_id] = rec_dict
            with self._lock:
                self._scan_errors.pop("installed_apps", None)
                self._cached_installed = installed
                self._installed_cached_at = time.time()
            logger.debug(
                "[WORLD_STATE] Installed scan: %d apps (%.0fms)",
                len(installed), (time.time() - start) * 1000,
            )
        except Exception as e:
            logger.debug("[WORLD_STATE] Installed scan partial failure: %s", e)
            with self._lock:
                self._scan_errors["installed_apps"] = str(e)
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
                self._scan_errors.pop("system", None)
                self._cached_processes = procs
                self._cached_system = info
                self._system_cached_at = time.time()
        except ImportError:
            with self._lock:
                self._scan_errors["system"] = "psutil unavailable"
                self._cached_system = {}
                self._system_cached_at = time.time()
        except Exception as e:
            logger.debug("[WORLD_STATE] System scan partial failure: %s", e)
            with self._lock:
                self._scan_errors["system"] = str(e)
                self._cached_system = {}
                self._system_cached_at = time.time()

    def _build_state(self) -> WorldState:
        """
        Spec Section 2: Build complete 21-dimension WorldState.
        Integrates ApplicationContextManager, TargetMemory, TaskScheduler, and OS reality.
        """
        tabs = []
        urls = []
        projects = []
        files = []
        active_tasks = []
        agent_statuses = {}
        remembered_context = {}

        # Integrate ApplicationContextManager (Spec Section 8)
        try:
            from modules.nova_context_engine import get_application_context_manager, get_active_context
            acm = get_application_context_manager()
            actx = get_active_context()

            if actx:
                remembered_context = {
                    "application": getattr(actx, "current_application", ""),
                    "page": getattr(actx, "current_page", ""),
                    "tab": getattr(actx, "current_tab", ""),
                    "project": getattr(actx, "current_project_path", ""),
                    "file": getattr(actx, "current_file", ""),
                    "source": "memory", "verified_current": False,
                }
                if getattr(actx, "current_tab", ""):
                    tabs.append({"title": actx.current_tab, "url": getattr(actx, "current_page", "")})
                if getattr(actx, "current_page", ""):
                    urls.append(actx.current_page)
                if getattr(actx, "current_project", ""):
                    projects.append({"name": actx.current_project, "path": getattr(actx, "current_project_path", "")})
                if getattr(actx, "current_file", ""):
                    files.append({"path": actx.current_file, "application": getattr(actx, "current_application", "")})

            for app_dict in acm.list_applications():
                if app_dict.get("title") and "chrome" in app_dict.get("application", ""):
                    tabs.append({"title": app_dict["title"], "url": app_dict.get("path", "")})
        except Exception:
            pass

        # Remembered tabs are not observations. Only report filesystem entries
        # that can be revalidated now; browser observations come from its own tools.
        tabs = []
        urls = []
        projects = [p for p in projects if p.get("path") and os.path.isdir(p["path"])]
        files = [f for f in files if f.get("path") and os.path.isfile(f["path"])]

        # Integrate NovaTaskScheduler (Spec Section 10)
        try:
            from modules.nova_task_scheduler import get_task_scheduler
            sched = get_task_scheduler()
            for t in sched.list_tasks():
                if t.get("state") in ("COMPLETED", "FAILED", "CANCELLED"):
                    continue
                active_tasks.append({
                    "task_id": t.get("task_id", ""),
                    "goal": t.get("goal", ""),
                    "state": t.get("state", ""),
                    "priority": t.get("priority", ""),
                })
        except Exception:
            pass

        # Integrate AgentRegistry statuses (Spec Section 37)
        try:
            from modules.agent_registry import get_agent_registry
            reg = get_agent_registry()
            for a in reg.list_agents():
                agent_statuses[a.agent_id] = getattr(a.status, "value", str(a.status))
        except Exception:
            pass

        with self._lock:
            fg_app_name = getattr(self, "_cached_fg_app", None)
            fg_proc_name = getattr(self, "_cached_fg_proc", None)
            fg_win = next((deepcopy(a) for a in self._cached_running if a.get("is_foreground")), None)

            running_apps_list = list(self._cached_running)
            active_windows_list = list(self._cached_windows)
            active_procs_list = list(self._cached_processes)

            return WorldState(
                # 1. Applications
                applications=running_apps_list,
                running_apps=running_apps_list,
                installed_apps=dict(self._cached_installed),
                # 2. Windows & Foreground Window
                windows=active_windows_list,
                active_windows=active_windows_list,
                foreground_app=fg_app_name,
                foreground_process=fg_proc_name,
                foreground_window=fg_win,
                # 3. Processes
                processes=active_procs_list,
                active_processes=active_procs_list,
                # 4. Browsers, 5. Tabs, 6. URLs
                browsers=[{"name": "chrome", "running": any("chrome" in a.get("process_name", "").lower() for a in running_apps_list)}],
                tabs=tabs,
                urls=urls,
                # 7. Files, 8. Folders, 9. Projects, 10. Workspaces
                files=files,
                folders=[p.get("path", "") for p in projects if p.get("path")],
                projects=projects,
                workspaces=[p.get("path", "") for p in projects if p.get("path")],
                # 11. Terminals, 12. Databases
                terminals=[{"name": "powershell", "active": any("powershell" in a.get("process_name", "").lower() for a in running_apps_list)}],
                databases=[],
                # 13. Devices, 14. Network, 15. Services
                devices={"status": "unknown"},
                network={"status": "unknown", "online": None},
                services=[],
                # 16. Clipboard, 17. Foreground Window, 18. Keyboard, 19. Mouse
                clipboard={"status": "unknown"},
                keyboard_state={"status": "unknown"},
                mouse_state={"status": "unknown"},
                # 20. Active Tasks, 21. Agents, User Session
                active_tasks=active_tasks,
                agents=agent_statuses,
                current_user_session={},
                # System Metrics
                system_info=dict(self._cached_system),
                snapshot_at=time.time(),
                is_partial=True,  # Not every world dimension has an observer.
                remembered_context=remembered_context,
                observation_status={
                    key: {"status": "stale" if key in self._scan_errors else "observed",
                          "observed_at": stamp if key not in self._scan_errors else None,
                          "error": self._scan_errors.get(key)}
                    for key, stamp in (("applications", self._running_cached_at),
                                       ("installed_apps", self._installed_cached_at),
                                       ("system", self._system_cached_at))
                },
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
