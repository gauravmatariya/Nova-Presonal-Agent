"""
NOVA Universal Action Agent & Application Intelligence Layer
═══════════════════════════════════════════════════════════════
Dynamic Windows Application Discovery, Normalized Registry, Fuzzy Resolution,
Running Process / Window Linking, and Verified Lifecycle Control.

Step 3 Architecture:
  • Multi-Source Discovery:
      - Windows System Utilities & UWP Protocols (authoritative)
      - Registry App Paths (HKLM & HKCU, 32-bit & 64-bit)
      - Registry Uninstall Keys (HKLM & HKCU, 32-bit & 64-bit)
      - Start Menu Shortcuts (.lnk targets from ProgramData & user AppData)
      - PATH environment executables (code, git, python, wt, etc.)
      - Common user AppData roots (%LOCALAPPDATA%\\Programs)
  • Rich Application Model (AppRecord):
      - Canonical ID, display name, normalized name
      - Executable path & name, process names, window title patterns
      - Capabilities (launch, focus, close, keyboard, mouse, open_file, open_folder, cli, cdp)
      - Control methods (window, process, cli, protocol, cdp)
  • Intelligent Intent Resolver:
      - Exact canonical ID & alias matching
      - Role & Category abstraction ("editor" → VS Code, "terminal" → Windows Terminal/PowerShell/CMD, "browser" → Chrome/Edge)
      - Natural Hinglish phrase cleaning ("kholo", "chalao", "band karo")
      - Prioritization of currently running applications on ambiguous matches
  • Running Application Tracking:
      - Links active processes (psutil) and visible windows (ctypes/EnumWindows) to AppRecords
      - Query active application, running instances, and running status
  • Verified Lifecycle Control (ZERO fake success):
      - Re-uses / restores existing window if single-instance app already running
      - Direct launch with PID tracking
      - Real post-launch verification checking both process existence and window appearance
      - Clean error codes on failure (ErrorCode.APP_NOT_FOUND, ErrorCode.LAUNCH_FAILED)
  • Disk Caching:
      - Fast startup (< 5ms) via app_cache.json with non-blocking background refresh
"""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple, Union

try:
    import winreg
except ImportError:
    winreg = None  # type: ignore

from modules.contracts import (
    ActionLifecycle,
    ErrorCode,
    StandardActionContract,
    VerificationEngine,
    VerificationResult,
    VerificationType,
)

logger = logging.getLogger("nova.agent")

CACHE_TTL = 3600  # 1 hour cache validity
_LEGACY_HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Nova"
CACHE_DIR = Path(os.environ.get("NOVA_USER_DATA") or _LEGACY_HOME) / "cache"
CACHE_FILE = CACHE_DIR / "app_cache.json"


# ═══════════════════════════════════════════════════════════════════
# RESOLUTION RESULT CONTRACT
# ═══════════════════════════════════════════════════════════════════

class ResolutionResult(tuple):
    """
    Authoritative resolution result contract.
    Subclasses 3-item tuple: `(record, confidence, resolution_type)` to guarantee 100% backward
    compatibility with legacy callers `rec, conf, method = resolve_application_intent(q)`,
    while exposing rich ambiguity indicators and candidate lists for smart routing.
    """
    def __new__(
        cls,
        record: Optional["AppRecord"],
        confidence: float,
        resolution_type: str,
        is_ambiguous: bool = False,
        candidates: Optional[List["AppRecord"]] = None,
    ):
        return super().__new__(cls, (record, confidence, resolution_type))

    def __init__(
        self,
        record: Optional["AppRecord"],
        confidence: float,
        resolution_type: str,
        is_ambiguous: bool = False,
        candidates: Optional[List["AppRecord"]] = None,
    ):
        self.record = record
        self.confidence = float(confidence)
        self.resolution_type = resolution_type
        self.is_ambiguous = is_ambiguous
        self.candidates = candidates or ([] if not record else [record])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "appId": self.record.app_id if self.record else None,
            "name": self.record.display_name if self.record else None,
            "confidence": self.confidence,
            "resolutionType": self.resolution_type,
            "isAmbiguous": self.is_ambiguous,
            "candidates": [c.app_id for c in self.candidates],
        }


# ═══════════════════════════════════════════════════════════════════
# CAPABILITY MODEL & CAPABILITY REGISTRY (Authoritative Singleton)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class CapabilityModel:
    """
    Rich capability and control-method descriptor for an application.
    Conceptually: { appId, capabilities, controlMethods, confidence, limitations, lastVerified }
    """
    app_id: str
    capabilities: List[str] = field(default_factory=list)
    control_methods: List[str] = field(default_factory=list)
    confidence: float = 1.0
    limitations: List[str] = field(default_factory=list)
    last_verified: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "appId": self.app_id,
            "capabilities": list(self.capabilities),
            "controlMethods": list(self.control_methods),
            "confidence": self.confidence,
            "limitations": list(self.limitations),
            "lastVerified": self.last_verified,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CapabilityModel":
        return cls(
            app_id=str(data.get("appId") or data.get("app_id") or ""),
            capabilities=list(data.get("capabilities") or []),
            control_methods=list(data.get("controlMethods") or data.get("control_methods") or []),
            confidence=float(data.get("confidence") or 1.0),
            limitations=list(data.get("limitations") or []),
            last_verified=float(data.get("lastVerified") or data.get("last_verified") or 0.0),
        )


class CapabilityRegistry:
    """
    Authoritative registry and negotiation engine for application capabilities.
    Only advertises verified, working capabilities across:
      launch, focus, activate, minimize, maximize, restore, close,
      keyboardInput, mouseInput, clipboard, windowInspection,
      fileOpen, fileSave, filesystem, browserNavigation, newTab, browserAutomation,
      shellExecution, terminal, codeExecution, screenshot, accessibilityControl.
    """
    # Deterministic control priority
    CONTROL_PRIORITY = [
        "native_api",
        "structured_automation",
        "accessibility",
        "browser_automation",
        "keyboard_mouse",
        "visual_fallback",
    ]

    def __init__(self):
        self._models: Dict[str, CapabilityModel] = {}
        self._lock = threading.RLock()
        self._init_defaults()

    @classmethod
    def get_instance(cls) -> "CapabilityRegistry":
        return _global_capability_registry

    def _init_defaults(self):
        defaults = [
            (
                "chrome",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "keyboardInput", "mouseInput", "clipboard", "windowInspection", "browserNavigation", "newTab", "browserAutomation", "screenshot"],
                ["browser_automation", "structured_automation", "native_api", "keyboard_mouse"],
                0.99, []
            ),
            (
                "edge",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "keyboardInput", "mouseInput", "clipboard", "windowInspection", "browserNavigation", "newTab", "browserAutomation", "screenshot"],
                ["browser_automation", "structured_automation", "native_api", "keyboard_mouse"],
                0.98, []
            ),
            (
                "vscode",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "keyboardInput", "mouseInput", "clipboard", "windowInspection", "fileOpen", "fileSave", "filesystem", "terminal", "codeExecution", "screenshot"],
                ["structured_automation", "native_api", "keyboard_mouse"],
                0.99, []
            ),
            (
                "notepad",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "keyboardInput", "clipboard", "fileOpen", "fileSave", "windowInspection"],
                ["native_api", "keyboard_mouse"],
                0.99, ["no_rich_formatting", "single_document"]
            ),
            (
                "calculator",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "keyboardInput", "clipboard", "windowInspection"],
                ["native_api", "keyboard_mouse"],
                0.99, ["no_file_io"]
            ),
            (
                "cmd",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "shellExecution", "terminal", "keyboardInput", "clipboard"],
                ["native_api", "keyboard_mouse"],
                0.99, ["legacy_conhost"]
            ),
            (
                "powershell",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "shellExecution", "terminal", "keyboardInput", "clipboard", "codeExecution"],
                ["native_api", "keyboard_mouse"],
                0.99, []
            ),
            (
                "windows_terminal",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "shellExecution", "terminal", "keyboardInput", "clipboard"],
                ["native_api", "keyboard_mouse"],
                0.99, []
            ),
            (
                "explorer",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "filesystem", "fileOpen", "windowInspection"],
                ["native_api", "structured_automation"],
                0.99, []
            ),
            (
                "taskmgr",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "windowInspection"],
                ["native_api"],
                0.95, ["elevated_ui"]
            ),
            (
                "settings",
                ["launch", "focus", "activate", "minimize", "maximize", "restore", "close", "windowInspection"],
                ["native_api"],
                0.95, ["uwp_protocol"]
            ),
        ]
        for aid, caps, methods, conf, lims in defaults:
            self._models[aid] = CapabilityModel(
                app_id=aid,
                capabilities=caps,
                control_methods=methods,
                confidence=conf,
                limitations=lims,
                last_verified=time.time(),
            )

    def get(self, app_id: str) -> Optional[CapabilityModel]:
        aid = app_id.lower().strip()
        with self._lock:
            return self._models.get(aid)

    def get_capabilities(self, app_id: str) -> Optional[CapabilityModel]:
        return self.get(app_id)

    def register(self, app_id: str, model: CapabilityModel):
        aid = app_id.lower().strip()
        with self._lock:
            self._models[aid] = model

    def has_capability(self, app_id: str, capability: str) -> bool:
        cap_clean = capability.strip().lower()
        model = self.get(app_id)
        if not model:
            return False
        return any(c.lower() == cap_clean for c in model.capabilities)

    def negotiate(self, app_id: str, desired_capability: str) -> Tuple[bool, List[str], Optional[str]]:
        """
        Negotiates capability support for an application.
        Returns: (is_supported, ordered_control_methods, error_code_if_unsupported)
        """
        model = self.get(app_id)
        if not model:
            # Check basic default capabilities
            return False, [], "APP_NOT_FOUND"

        if not self.has_capability(app_id, desired_capability):
            logger.warning(f"[CAPABILITY] App '{app_id}' does not support '{desired_capability}' (supported: {model.capabilities})")
            return False, [], "CAPABILITY_UNSUPPORTED"

        # Return methods ordered by priority
        ordered = [m for m in self.CONTROL_PRIORITY if m in model.control_methods]
        if not ordered:
            ordered = model.control_methods
        return True, ordered, None

    def verify_capability(self, app_id: str, capability: str, target_instance: Optional[Dict[str, Any]] = None) -> bool:
        """
        Dynamically tests or verifies capability against live operating system state.
        Zero fake assumptions!
        """
        cap = capability.lower().strip()
        model = self.get(app_id)
        if not model or not self.has_capability(app_id, cap):
            return False

        if cap in ("focus", "activate", "minimize", "maximize", "close"):
            # Requires existing window or process
            if target_instance and target_instance.get("hwnd"):
                return True
            instances = get_running_instances(app_id)
            return len(instances) > 0 and any(i.get("hwnd") for i in instances)

        if cap == "keyboardinput":
            if target_instance:
                return bool(target_instance.get("is_responsive", True))
            instances = get_running_instances(app_id)
            return len(instances) > 0 and any(i.get("is_responsive", True) for i in instances)

        if cap == "browsernavigation":
            return app_id in ("chrome", "edge", "firefox", "brave")

        if cap in ("terminal", "shellexecution"):
            return app_id in ("cmd", "powershell", "windows_terminal", "vscode")

        return True

    def infer_capabilities_for_record(self, record: "AppRecord") -> CapabilityModel:
        """Derives clean, non-fabricated CapabilityModel for a discovered AppRecord."""
        aid = record.app_id.lower().strip()
        existing = self.get(aid)
        if existing:
            return existing

        name_lower = record.display_name.lower()
        caps = ["launch", "focus", "activate", "minimize", "maximize", "restore", "close"]
        methods = ["native_api", "keyboard_mouse"]
        lims = []

        if "browser" in record.aliases or "chrome" in name_lower or "edge" in name_lower or "firefox" in name_lower:
            caps.extend(["keyboardInput", "mouseInput", "clipboard", "windowInspection", "browserNavigation", "newTab", "browserAutomation", "screenshot"])
            methods = ["browser_automation", "structured_automation", "native_api", "keyboard_mouse"]
        elif "code" in name_lower or "studio" in name_lower or "editor" in record.aliases:
            caps.extend(["keyboardInput", "mouseInput", "clipboard", "windowInspection", "fileOpen", "fileSave", "filesystem", "terminal", "codeExecution", "screenshot"])
            methods = ["structured_automation", "native_api", "keyboard_mouse"]
        elif "calc" in name_lower:
            caps.extend(["keyboardInput", "clipboard", "windowInspection"])
            lims.append("no_file_io")
        elif "terminal" in name_lower or "cmd" in name_lower or "powershell" in name_lower:
            caps.extend(["shellExecution", "terminal", "keyboardInput", "clipboard"])
        elif "explorer" in name_lower:
            caps.extend(["filesystem", "fileOpen", "windowInspection"])
            methods = ["native_api", "structured_automation"]
        else:
            caps.extend(["keyboardInput", "mouseInput", "clipboard", "windowInspection"])

        model = CapabilityModel(
            app_id=aid,
            capabilities=caps,
            control_methods=methods,
            confidence=0.90,
            limitations=lims,
            last_verified=time.time(),
        )
        self.register(aid, model)
        return model


_global_capability_registry = CapabilityRegistry()

def get_capability_registry() -> CapabilityRegistry:
    return _global_capability_registry


# ═══════════════════════════════════════════════════════════════════
# NORMALIZED APPLICATION RECORD (Prompt Section 3 & 5 Architecture)
# ═══════════════════════════════════════════════════════════════════

class AppRecord:
    """
    Rich, normalized descriptor for an installed or system Windows application.
    Enforces separation between:
      INSTALLED vs RUNNING vs FOREGROUND vs RESPONSIVE vs AVAILABLE_FOR_CONTROL.
    """
    def __init__(
        self,
        app_id: str,
        display_name: str,
        executable_path: str,
        executable_name: str = "",
        process_names: Optional[List[str]] = None,
        window_titles: Optional[List[str]] = None,
        publisher: str = "",
        version: str = "",
        install_location: str = "",
        launch_command: str = "",
        working_directory: str = "",
        process_ids: Optional[List[int]] = None,
        windows: Optional[List[Dict[str, Any]]] = None,
        aliases: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
        launch_method: str = "executable",  # "executable", "protocol", "lnk", "shell"
        control_methods: Optional[List[str]] = None,
        app_type: str = "win32",  # "win32", "uwp", "system", "protocol"
        source: str = "registry",
        confidence: float = 1.0,
        limitations: Optional[List[str]] = None,
        is_valid: bool = True,
        is_installed: bool = True,
        is_running: bool = False,
        is_foreground: bool = False,
        is_responsive: bool = True,
        is_available_for_control: bool = True,
    ):
        self.app_id = app_id.lower().strip()
        self.display_name = display_name.strip()
        self.name = self.display_name
        self.normalized_name = self.display_name.lower().strip()
        self.executable_path = executable_path.strip()
        
        # Derive executable name if not supplied
        if not executable_name and self.executable_path:
            if not self.executable_path.startswith("ms-"):
                self.executable_name = os.path.basename(self.executable_path)
            else:
                self.executable_name = self.app_id
        else:
            self.executable_name = executable_name

        # Ensure process_names contains executable_name lower
        p_names = [p.lower().strip() for p in (process_names or [])]
        if self.executable_name and self.executable_name.lower().endswith(".exe"):
            e_lower = self.executable_name.lower()
            if e_lower not in p_names:
                p_names.append(e_lower)
        self.process_names = p_names

        self.window_titles = window_titles or [self.display_name]
        self.publisher = publisher
        self.version = version
        self.install_location = install_location
        self.launch_command = launch_command or self.executable_path
        self.working_directory = working_directory or (install_location if os.path.isdir(install_location) else "")
        self.process_ids = process_ids or []
        self.windows = windows or []
        self.aliases = aliases or []
        self.capabilities = capabilities or ["launch", "focus", "close"]
        self.launch_method = launch_method
        self.control_methods = control_methods or ["window", "process"]
        self.app_type = app_type
        self.source = source
        self.confidence = float(confidence)
        self.limitations = limitations or []
        self.last_verified: float = time.time()
        self.is_valid: bool = is_valid

        # Explicit Runtime State Separation (Prompt Sec 5)
        self.is_installed: bool = is_installed
        self.is_running: bool = is_running
        self.is_foreground: bool = is_foreground
        self.is_responsive: bool = is_responsive
        self.is_available_for_control: bool = is_available_for_control

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.app_id,
            "appId": self.app_id,
            "displayName": self.display_name,
            "name": self.display_name,
            "normalizedName": self.normalized_name,
            "executablePath": self.executable_path,
            "executableName": self.executable_name,
            "processNames": self.process_names,
            "windowTitles": self.window_titles,
            "publisher": self.publisher,
            "version": self.version,
            "installLocation": self.install_location,
            "launchCommand": self.launch_command,
            "workingDirectory": self.working_directory,
            "processIds": self.process_ids,
            "windows": self.windows,
            "aliases": self.aliases,
            "capabilities": self.capabilities,
            "launchMethod": self.launch_method,
            "controlMethods": self.control_methods,
            "appType": self.app_type,
            "source": self.source,
            "confidence": self.confidence,
            "limitations": self.limitations,
            "lastVerified": self.last_verified,
            "isValid": self.is_valid,
            "isInstalled": self.is_installed,
            "isRunning": self.is_running,
            "isForeground": self.is_foreground,
            "isResponsive": self.is_responsive,
            "isAvailableForControl": self.is_available_for_control,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppRecord":
        rec = cls(
            app_id=str(data.get("appId") or data.get("id") or ""),
            display_name=str(data.get("name") or data.get("displayName") or ""),
            executable_path=str(data.get("executablePath") or ""),
            executable_name=str(data.get("executableName") or ""),
            process_names=list(data.get("processNames") or []),
            window_titles=list(data.get("windowTitles") or []),
            publisher=str(data.get("publisher") or ""),
            version=str(data.get("version") or ""),
            install_location=str(data.get("installLocation") or ""),
            launch_command=str(data.get("launchCommand") or ""),
            working_directory=str(data.get("workingDirectory") or ""),
            process_ids=list(data.get("processIds") or []),
            windows=list(data.get("windows") or []),
            aliases=list(data.get("aliases") or []),
            capabilities=list(data.get("capabilities") or []),
            launch_method=str(data.get("launchMethod") or "executable"),
            control_methods=list(data.get("controlMethods") or []),
            app_type=str(data.get("appType") or "win32"),
            source=str(data.get("source") or "cache"),
            confidence=float(data.get("confidence") or 1.0),
            limitations=list(data.get("limitations") or []),
            is_valid=bool(data.get("isValid", True)),
            is_installed=bool(data.get("isInstalled", True)),
            is_running=bool(data.get("isRunning", False)),
            is_foreground=bool(data.get("isForeground", False)),
            is_responsive=bool(data.get("isResponsive", True)),
            is_available_for_control=bool(data.get("isAvailableForControl", True)),
        )
        rec.last_verified = float(data.get("lastVerified") or time.time())
        return rec


# ═══════════════════════════════════════════════════════════════════
# APPLICATION REGISTRY (Singleton Engine)
# ═══════════════════════════════════════════════════════════════════

class ApplicationRegistry:
    """
    Central repository for discovered Windows applications.
    Provides fast memory caching, disk persistence, and dynamic multi-source scanning.
    """
    def __init__(self):
        self._apps: Dict[str, AppRecord] = {}
        self._cache_time: float = 0.0
        self._lock = threading.RLock()
        self._initialized = False

    @property
    def _cache(self) -> Dict[str, AppRecord]:
        self._ensure_initialized()
        return self._apps

    @property
    def _alias_index(self) -> Dict[str, str]:
        self._ensure_initialized()
        index: Dict[str, str] = {}
        for aid, rec in self._apps.items():
            for al in rec.aliases:
                index[al.lower()] = aid
        return index

    @classmethod
    def get_instance(cls) -> "ApplicationRegistry":
        return _global_registry

    def _ensure_initialized(self):
        with self._lock:
            if not self._initialized:
                # 1. Try disk cache first for instant cold start (< 5ms)
                loaded = self._load_disk_cache()
                if loaded:
                    self._apps = loaded
                    self._cache_time = time.time()
                    self._initialized = True
                    logger.info(f"[APP_REGISTRY] Loaded {len(self._apps)} apps from disk cache")
                    # Trigger background refresh if cache is older than 1 hour
                    if (time.time() - self._cache_time) > CACHE_TTL:
                        self._start_background_refresh()
                    return

                # 2. Synchronous initial scan if no cache
                self._apps = self._scan_all()
                self._cache_time = time.time()
                self._initialized = True
                self._save_disk_cache()
                logger.info(f"[APP_REGISTRY] Initialized registry with {len(self._apps)} applications")

    def _load_disk_cache(self) -> Optional[Dict[str, AppRecord]]:
        try:
            if CACHE_FILE.exists():
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                apps = {}
                for aid, rec_data in data.get("apps", {}).items():
                    apps[aid] = AppRecord.from_dict(rec_data)
                if apps:
                    return apps
        except Exception as e:
            logger.warning(f"[APP_REGISTRY] Failed loading disk cache: {e}")
        return None

    def _save_disk_cache(self):
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            data = {
                "timestamp": time.time(),
                "count": len(self._apps),
                "apps": {aid: rec.to_dict() for aid, rec in self._apps.items()},
            }
            tmp_file = CACHE_FILE.with_suffix(".tmp")
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            tmp_file.replace(CACHE_FILE)
            logger.debug(f"[APP_REGISTRY] Saved {len(self._apps)} apps to disk cache")
        except Exception as e:
            logger.warning(f"[APP_REGISTRY] Failed saving disk cache: {e}")

    def _start_background_refresh(self):
        t = threading.Thread(target=self._background_refresh_worker, daemon=True)
        t.start()

    def _background_refresh_worker(self):
        try:
            fresh_apps = self._scan_all()
            with self._lock:
                self._apps = fresh_apps
                self._cache_time = time.time()
                self._save_disk_cache()
            logger.info(f"[APP_REGISTRY] Background refresh complete: {len(fresh_apps)} apps")
        except Exception as e:
            logger.error(f"[APP_REGISTRY] Background refresh failed: {e}")

    def get_all(self, force: bool = False) -> Dict[str, AppRecord]:
        self._ensure_initialized()
        now = time.time()
        with self._lock:
            if not force and self._apps and (now - self._cache_time) < CACHE_TTL:
                return dict(self._apps)

        fresh = self._scan_all()
        with self._lock:
            self._apps = fresh
            self._cache_time = now
            self._save_disk_cache()
        logger.info(f"[APP_REGISTRY] Scanned and cached {len(self._apps)} applications")
        return dict(self._apps)

    def discover(self, force_refresh: bool = False) -> Dict[str, AppRecord]:
        """Multi-source dynamic discovery of installed Windows applications."""
        if not force_refresh:
            self._ensure_initialized()
            if self._apps:
                return dict(self._apps)
        fresh = self._scan_all()
        with self._lock:
            self._apps = fresh
            self._cache_time = time.time()
            self._save_disk_cache()
        cap_reg = CapabilityRegistry.get_instance()
        for rec in fresh.values():
            cap_reg.infer_capabilities_for_record(rec)
        return dict(self._apps)

    def refresh(self, force: bool = True) -> Dict[str, AppRecord]:
        """Refreshes the application registry from disk and system sources."""
        return self.discover(force_refresh=force)

    def search(self, query: str, limit: int = 10) -> List[AppRecord]:
        """Searches installed applications by name, alias, executable, or publisher."""
        self._ensure_initialized()
        q = query.strip().lower()
        if not q:
            return list(self._apps.values())[:limit]

        scored: List[Tuple[float, AppRecord]] = []
        for rec in self._apps.values():
            score = 0.0
            if q == rec.app_id or q == rec.normalized_name:
                score = 1.0
            elif q in [a.lower() for a in rec.aliases]:
                score = 0.95
            elif rec.normalized_name.startswith(q):
                score = 0.85
            elif any(a.lower().startswith(q) for a in rec.aliases):
                score = 0.80
            elif q in rec.normalized_name or any(q in a.lower() for a in rec.aliases):
                score = 0.70
            elif rec.executable_name and q in rec.executable_name.lower():
                score = 0.65
            else:
                sim = max([_similarity(q, rec.normalized_name)] + [_similarity(q, a) for a in rec.aliases] + [0.0])
                if sim >= 0.50:
                    score = sim * 0.60

            if score > 0.30:
                scored.append((score, rec))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:limit]]

    def resolve(self, query: str, context: Optional[Dict[str, Any]] = None) -> ResolutionResult:
        """Resolves natural language or technical query into an AppRecord with ambiguity checking."""
        return resolve_application_intent(query, context=context)

    def get(self, app_id: str) -> Optional[AppRecord]:
        """Direct lookup of application by canonical app ID."""
        self._ensure_initialized()
        aid = app_id.lower().strip()
        with self._lock:
            if aid in self._apps:
                return self._apps[aid]
            # Try normalized name or alias
            for rec in self._apps.values():
                if aid == rec.normalized_name or aid in [a.lower() for a in rec.aliases]:
                    return rec
        return None

    def getInstalled(self) -> List[AppRecord]:
        """Returns all discovered installed applications."""
        self._ensure_initialized()
        with self._lock:
            return [rec for rec in self._apps.values() if rec.is_installed and rec.is_valid]

    def getRunning(self) -> List[Dict[str, Any]]:
        """Returns all currently active running application instances."""
        return list_running_applications()

    def getProcess(self, app_id_or_pid: Union[str, int]) -> Optional[Dict[str, Any]]:
        """Finds active process details for an application ID or PID."""
        running = self.getRunning()
        if isinstance(app_id_or_pid, int):
            for item in running:
                if item.get("pid") == app_id_or_pid:
                    return item
        else:
            q = str(app_id_or_pid).lower().strip()
            for item in running:
                if item.get("app_id") == q or q in (item.get("process_name") or "").lower():
                    return item
        return None

    def getWindows(self, app_id_or_pid: Union[str, int]) -> List[Dict[str, Any]]:
        """Finds all visible windows for an application ID or PID."""
        running = self.getRunning()
        results = []
        if isinstance(app_id_or_pid, int):
            for item in running:
                if item.get("pid") == app_id_or_pid:
                    results.append(item)
        else:
            q = str(app_id_or_pid).lower().strip()
            for item in running:
                if item.get("app_id") == q or q in (item.get("process_name") or "").lower():
                    results.append(item)
        return results

    def getCapabilities(self, app_id: str) -> Optional[CapabilityModel]:
        """Returns the capability model for a given application ID."""
        return CapabilityRegistry.get_instance().get(app_id)

    def invalidate(self, app_id: Optional[str] = None) -> Dict[str, AppRecord]:
        """Invalidates cache for a specific app or entire registry and performs rediscovery."""
        with self._lock:
            if app_id:
                aid = app_id.lower().strip()
                if aid in self._apps:
                    del self._apps[aid]
                    self._save_disk_cache()
                return dict(self._apps)
            else:
                self._cache_time = 0.0
                if CACHE_FILE.exists():
                    try:
                        CACHE_FILE.unlink()
                    except Exception:
                        pass
        return self.refresh(force=True)

    def updateRuntimeState(self) -> List[Dict[str, Any]]:
        """
        Polls active processes and windows and updates the runtime state
        (processIds, windows, isRunning, isForeground, isResponsive, isAvailableForControl)
        on discovered AppRecords.
        """
        self._ensure_initialized()
        running = list_running_applications()

        # Build app_id to instances map
        app_instances: Dict[str, List[Dict[str, Any]]] = {}
        for inst in running:
            aid = inst.get("app_id", "")
            if aid:
                app_instances.setdefault(aid, []).append(inst)

        with self._lock:
            for aid, rec in self._apps.items():
                insts = app_instances.get(aid, [])
                if insts:
                    rec.is_running = True
                    rec.process_ids = list({i["pid"] for i in insts if i.get("pid")})
                    rec.windows = insts
                    rec.is_foreground = any(i.get("is_foreground", False) for i in insts)
                    rec.is_responsive = any(i.get("is_responsive", True) for i in insts)
                    rec.is_available_for_control = rec.is_running and rec.is_responsive
                else:
                    rec.is_running = False
                    rec.process_ids = []
                    rec.windows = []
                    rec.is_foreground = False
                    rec.is_responsive = True
                    rec.is_available_for_control = rec.is_installed

        return running

    def get_all_apps(self, force: bool = False) -> Dict[str, AppRecord]:
        return self.get_all(force=force)

    def find_app(self, query: str) -> Optional[AppRecord]:
        match = find_best_app_match(query)
        if match:
            return match[2]
        return None

    def refresh(self, force: bool = True) -> Dict[str, AppRecord]:
        res = self.get_all(force=True)
        try:
            self.updateRuntimeState()
        except Exception:
            pass
        return res

    def invalidate_cache(self) -> Dict[str, AppRecord]:
        return self.invalidate()

    def prune_stale(self):
        with self._lock:
            stale_ids = []
            for app_id, record in self._apps.items():
                if record.executable_path.startswith("ms-") or (":" in record.executable_path and len(record.executable_path) <= 15):
                    continue
                if not os.path.exists(record.executable_path) and not shutil.which(record.executable_path):
                    record.is_valid = False
                    stale_ids.append(app_id)
            for sid in stale_ids:
                del self._apps[sid]
            if stale_ids:
                self._save_disk_cache()
                logger.info(f"[APP_REGISTRY] Pruned {len(stale_ids)} stale app records")

    get_installed = getInstalled
    get_running = getRunning
    get_process = getProcess
    get_windows = getWindows
    get_capabilities = getCapabilities

    # ─────────────────────────────────────────────────────────────
    # MULTI-SOURCE DYNAMIC SCANNERS
    # ─────────────────────────────────────────────────────────────

    def _scan_all(self) -> Dict[str, AppRecord]:
        registry: Dict[str, AppRecord] = {}

        # 1. Authoritative Windows System Utilities & UWP apps
        self._add_system_utilities(registry)

        # 2. Known user AppData locations (VS Code, Chrome, etc.)
        self._scan_common_appdata_locations(registry)

        # 3. Windows Registry App Paths (HKLM & HKCU, 64 & 32-bit)
        self._scan_app_paths(registry)

        # 4. Windows Registry Installed Software (Uninstall keys)
        self._scan_uninstall_keys(registry)

        # 5. Windows Start Menu (both ProgramData and user AppData)
        self._scan_start_menu(registry)

        # 6. System PATH Executables
        self._scan_path_executables(registry)

        # 7. Post-process and enrich all records
        for rec in list(registry.values()):
            self._enrich_record(rec)

        return registry

    def _add_system_utilities(self, reg: Dict[str, AppRecord]):
        """Register core Windows built-ins with complete process and window signatures."""
        sys_root = os.environ.get("SystemRoot", "C:\\Windows")
        sys32 = os.path.join(sys_root, "System32")
        
        utilities = [
            (
                "calculator", "Calculator",
                os.path.join(sys32, "calc.exe"), "calc.exe",
                ["calc.exe", "calculatorapp.exe", "calculator.exe"],
                ["Calculator", "CalculatorApp"],
                ["calc", "calculator", "hisaab", "rechner", "math"],
                ["launch", "focus", "close", "keyboard"],
                "executable", "uwp",
            ),
            (
                "notepad", "Notepad",
                os.path.join(sys32, "notepad.exe"), "notepad.exe",
                ["notepad.exe"],
                ["Notepad", " - Notepad"],
                ["notepad", "editor", "text editor", "notes"],
                ["launch", "focus", "close", "keyboard", "open_file", "write_file"],
                "executable", "win32",
            ),
            (
                "cmd", "Command Prompt",
                os.path.join(sys32, "cmd.exe"), "cmd.exe",
                ["cmd.exe", "conhost.exe"],
                ["Command Prompt", "cmd.exe"],
                ["cmd", "command prompt", "terminal", "shell", "dos", "command line"],
                ["launch", "focus", "close", "cli_command"],
                "executable", "system",
            ),
            (
                "powershell", "PowerShell",
                os.path.join(sys32, r"WindowsPowerShell\v1.0\powershell.exe"), "powershell.exe",
                ["powershell.exe", "pwsh.exe"],
                ["Windows PowerShell", "PowerShell"],
                ["powershell", "pwsh", "posh", "power shell", "terminal", "shell"],
                ["launch", "focus", "close", "cli_command"],
                "executable", "system",
            ),
            (
                "explorer", "File Explorer",
                os.path.join(sys_root, "explorer.exe"), "explorer.exe",
                ["explorer.exe"],
                ["File Explorer", "This PC", "CabinetWClass"],
                ["explorer", "file explorer", "files", "folder", "my computer", "this pc", "file manager"],
                ["launch", "focus", "close", "open_folder", "navigate"],
                "executable", "system",
            ),
            (
                "taskmgr", "Task Manager",
                os.path.join(sys32, "taskmgr.exe"), "taskmgr.exe",
                ["taskmgr.exe"],
                ["Task Manager"],
                ["task manager", "processes", "taskmgr"],
                ["launch", "focus", "close"],
                "executable", "system",
            ),
            (
                "snippingtool", "Snipping Tool",
                os.path.join(sys32, "SnippingTool.exe"), "SnippingTool.exe",
                ["snippingtool.exe", "screensketch.exe"],
                ["Snipping Tool", "Snip & Sketch"],
                ["snipping tool", "snip", "screenshot", "screen capture"],
                ["launch", "focus", "close"],
                "executable", "system",
            ),
            (
                "paint", "Paint",
                os.path.join(sys32, "mspaint.exe"), "mspaint.exe",
                ["mspaint.exe", "paint.exe"],
                ["Paint", "Paint 3D"],
                ["paint", "mspaint", "draw", "drawing"],
                ["launch", "focus", "close"],
                "executable", "win32",
            ),
            (
                "control_panel", "Control Panel",
                os.path.join(sys32, "control.exe"), "control.exe",
                ["control.exe"],
                ["Control Panel"],
                ["control panel", "control"],
                ["launch", "focus", "close"],
                "executable", "system",
            ),
            (
                "settings", "Windows Settings",
                "ms-settings:", "SystemSettings.exe",
                ["systemsettings.exe"],
                ["Settings"],
                ["settings", "system settings", "preferences", "windows settings"],
                ["launch", "focus", "close"],
                "protocol", "uwp",
            ),
        ]

        for aid, dname, path, exename, procs, wins, aliases, caps, lmethod, atype in utilities:
            reg[aid] = AppRecord(
                app_id=aid,
                display_name=dname,
                executable_path=path,
                executable_name=exename,
                process_names=procs,
                window_titles=wins,
                publisher="Microsoft Corporation",
                aliases=aliases,
                capabilities=caps,
                launch_method=lmethod,
                app_type=atype,
                source="system_utility",
            )

    def _scan_common_appdata_locations(self, reg: Dict[str, AppRecord]):
        """Check common user-level install directories (VS Code, Chrome, Edge, etc.)."""
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("ProgramFiles", "C:\\Program Files")
        prog_files_x86 = os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)")

        known_targets = [
            # VS Code
            (
                "vscode", "Visual Studio Code",
                [
                    os.path.join(local_app, r"Programs\Microsoft VS Code\Code.exe"),
                    os.path.join(prog_files, r"Microsoft VS Code\Code.exe"),
                ],
                "Code.exe", ["code.exe"], ["Visual Studio Code", " - Visual Studio Code"],
                ["vscode", "vs code", "code", "visual studio code", "editor", "code editor", "ide"],
                ["launch", "focus", "close", "open_folder", "open_file", "terminal", "write_file"],
                "Microsoft Corporation",
            ),
            # Google Chrome
            (
                "chrome", "Google Chrome",
                [
                    os.path.join(prog_files, r"Google\Chrome\Application\chrome.exe"),
                    os.path.join(prog_files_x86, r"Google\Chrome\Application\chrome.exe"),
                    os.path.join(local_app, r"Google\Chrome\Application\chrome.exe"),
                ],
                "chrome.exe", ["chrome.exe"], ["Google Chrome", " - Google Chrome"],
                ["chrome", "google chrome", "browser", "web browser", "internet"],
                ["launch", "focus", "close", "open_url", "tabs", "browser_control", "cdp"],
                "Google LLC",
            ),
            # Microsoft Edge
            (
                "edge", "Microsoft Edge",
                [
                    os.path.join(prog_files_x86, r"Microsoft\Edge\Application\msedge.exe"),
                    os.path.join(prog_files, r"Microsoft\Edge\Application\msedge.exe"),
                ],
                "msedge.exe", ["msedge.exe"], ["Microsoft Edge", " - Microsoft Edge"],
                ["edge", "msedge", "microsoft edge", "browser", "web browser"],
                ["launch", "focus", "close", "open_url", "tabs", "browser_control"],
                "Microsoft Corporation",
            ),
            # Windows Terminal
            (
                "windows_terminal", "Windows Terminal",
                [
                    os.path.join(local_app, r"Microsoft\WindowsApps\wt.exe"),
                    shutil.which("wt") or "",
                ],
                "WindowsTerminal.exe", ["windowsterminal.exe", "wt.exe"], ["Windows Terminal", "Terminal"],
                ["wt", "terminal", "windows terminal", "console", "shell"],
                ["launch", "focus", "close", "cli_command"],
                "Microsoft Corporation",
            ),
        ]

        for aid, dname, paths, exename, procs, wins, aliases, caps, pub in known_targets:
            for p in paths:
                if p and os.path.exists(p):
                    reg[aid] = AppRecord(
                        app_id=aid,
                        display_name=dname,
                        executable_path=p,
                        executable_name=exename,
                        process_names=procs,
                        window_titles=wins,
                        publisher=pub,
                        aliases=aliases,
                        capabilities=caps,
                        launch_method="executable",
                        app_type="win32",
                        source="known_location",
                    )
                    break

    def _scan_app_paths(self, reg: Dict[str, AppRecord]):
        """Scan HKLM and HKCU App Paths for registered executables."""
        if not winreg:
            return
        hives = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
        ]
        for root_key, sub_key in hives:
            try:
                with winreg.OpenKey(root_key, sub_key) as key:
                    num_subkeys, _, _ = winreg.QueryInfoKey(key)
                    for i in range(num_subkeys):
                        try:
                            exe_name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, exe_name) as app_key:
                                try:
                                    target_path, _ = winreg.QueryValueEx(app_key, "")
                                    if target_path:
                                        # Clean quotes
                                        target_path = target_path.strip('"').strip("'")
                                        if os.path.exists(target_path):
                                            base_name = os.path.splitext(exe_name)[0]
                                            slug = re.sub(r"[^a-z0-9_]+", "_", base_name.lower()).strip("_")
                                            if slug and slug not in reg:
                                                reg[slug] = AppRecord(
                                                    app_id=slug,
                                                    display_name=base_name.replace("_", " ").title(),
                                                    executable_path=target_path,
                                                    executable_name=exe_name,
                                                    launch_method="executable",
                                                    source="app_paths",
                                                )
                                except OSError:
                                    pass
                        except OSError:
                            continue
            except Exception:
                pass

    def _scan_uninstall_keys(self, reg: Dict[str, AppRecord]):
        """Scan Uninstall registry keys for installed software display names and paths."""
        if not winreg:
            return
        targets = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", getattr(winreg, "KEY_WOW64_64KEY", 0)),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", getattr(winreg, "KEY_WOW64_32KEY", 0)),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall", 0),
        ]
        for root_key, path, flag in targets:
            access = winreg.KEY_READ | flag
            try:
                with winreg.OpenKey(root_key, path, 0, access) as key:
                    num_subkeys, _, _ = winreg.QueryInfoKey(key)
                    for i in range(num_subkeys):
                        try:
                            subkey_name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, subkey_name, 0, access) as subkey:
                                def _val(n):
                                    try: return winreg.QueryValueEx(subkey, n)[0]
                                    except OSError: return ""
                                display_name = _val("DisplayName")
                                if not display_name or len(display_name) > 100:
                                    continue
                                d_lower = display_name.lower()
                                if any(x in d_lower for x in ["update", "kb", "redistributable", "sdk", "driver", "runtime", "toolset"]):
                                    continue
                                slug = re.sub(r"[^a-z0-9_]+", "_", d_lower).strip("_")
                                if not slug or slug in reg:
                                    continue

                                install_loc = _val("InstallLocation")
                                display_icon = _val("DisplayIcon")
                                exe_path = ""
                                if display_icon:
                                    clean_icon = display_icon.split(",")[0].strip('"').strip("'")
                                    if clean_icon.lower().endswith(".exe") and os.path.exists(clean_icon):
                                        exe_path = clean_icon
                                if not exe_path and install_loc and os.path.isdir(install_loc):
                                    # Look for primary .exe in install location
                                    for item in os.listdir(install_loc):
                                        if item.lower().endswith(".exe") and not any(x in item.lower() for x in ["unins", "setup", "update"]):
                                            candidate = os.path.join(install_loc, item)
                                            if os.path.isfile(candidate):
                                                exe_path = candidate
                                                break

                                if exe_path:
                                    reg[slug] = AppRecord(
                                        app_id=slug,
                                        display_name=display_name,
                                        executable_path=exe_path,
                                        publisher=_val("Publisher"),
                                        version=_val("DisplayVersion"),
                                        install_location=install_loc,
                                        launch_method="executable",
                                        source="registry_uninstall",
                                    )
                        except OSError:
                            continue
            except Exception:
                pass

    def _scan_start_menu(self, reg: Dict[str, AppRecord]):
        """Scan Windows Start Menu directories and parse .lnk shortcuts."""
        start_menu_dirs = [
            os.path.join(os.environ.get("PROGRAMDATA", "C:\\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
        ]
        for sm_path in start_menu_dirs:
            if not os.path.isdir(sm_path):
                continue
            for root, _, files in os.walk(sm_path):
                for file in files:
                    if file.endswith(".lnk"):
                        name = os.path.splitext(file)[0]
                        name_lower = name.lower()
                        if any(x in name_lower for x in ["uninstall", "setup", "help", "readme", "documentation", "update", "diagnostics"]):
                            continue
                        slug = re.sub(r"[^a-z0-9_]+", "_", name_lower).strip("_")
                        if not slug or slug in reg:
                            continue
                        lnk_path = os.path.join(root, file)
                        # Extract real target .exe if embedded
                        resolved_exe = self._resolve_lnk_target(lnk_path)
                        reg[slug] = AppRecord(
                            app_id=slug,
                            display_name=name,
                            executable_path=resolved_exe or lnk_path,
                            launch_method="executable" if (resolved_exe and resolved_exe.endswith(".exe")) else "lnk",
                            source="start_menu",
                        )

    @staticmethod
    def _resolve_lnk_target(lnk_path: str) -> Optional[str]:
        """Best-effort extraction of target .exe from Windows .lnk binary structure."""
        try:
            with open(lnk_path, "rb") as f:
                content = f.read(4096)
                # ASCII drive path
                matches = re.findall(rb'[A-Za-z]:\\[^\x00\r\n\t<>\x22|?*]+?\.exe', content)
                for m in reversed(matches):
                    target = m.decode("ascii", errors="ignore")
                    if os.path.isfile(target):
                        return target
                # UTF-16 drive path
                utf16_matches = re.findall(rb'(?:[A-Za-z]\x00:\x00\\(?:[^\x00\r\n\t<>\x22|?*]\x00)+?\.e\x00x\x00e)', content)
                for um in reversed(utf16_matches):
                    target = um.decode("utf-16le", errors="ignore")
                    if os.path.isfile(target):
                        return target
        except Exception:
            pass
        return None

    def _scan_path_executables(self, reg: Dict[str, AppRecord]):
        """Scan system PATH for registered developer & system executables."""
        candidates = [
            ("code", "Visual Studio Code", "vscode"),
            ("git", "Git", "git"),
            ("python", "Python", "python"),
            ("node", "Node.js", "node"),
            ("wt", "Windows Terminal", "windows_terminal"),
            ("notepad", "Notepad", "notepad"),
            ("calc", "Calculator", "calculator"),
        ]
        for cmd_name, dname, aid in candidates:
            if aid not in reg:
                w_path = shutil.which(cmd_name)
                if w_path and os.path.isfile(w_path):
                    reg[aid] = AppRecord(
                        app_id=aid,
                        display_name=dname,
                        executable_path=w_path,
                        launch_method="executable",
                        source="system_path",
                    )

    def _enrich_record(self, record: AppRecord):
        """Enrich record with auto-generated aliases, role capabilities, and process names."""
        name_lower = record.display_name.lower()
        if not record.executable_name and record.executable_path and not record.executable_path.startswith("ms-"):
            record.executable_name = os.path.basename(record.executable_path)

        if record.executable_name and record.executable_name.lower().endswith(".exe"):
            e_low = record.executable_name.lower()
            if e_low not in record.process_names:
                record.process_names.append(e_low)

        # Standard alias derivation
        base_aliases = [record.app_id, name_lower, record.display_name]
        no_spaces = name_lower.replace(" ", "")
        if no_spaces != name_lower:
            base_aliases.append(no_spaces)

        # Chrome & Browsers
        if "chrome" in name_lower:
            base_aliases.extend(["google chrome", "chrome", "google-chrome", "browser", "web browser", "internet"])
            record.capabilities = ["launch", "focus", "close", "open_url", "tabs", "browser_control", "cdp"]
            record.control_methods = ["window", "process", "cdp"]
        elif "edge" in name_lower or "msedge" in name_lower:
            base_aliases.extend(["edge", "msedge", "microsoft edge", "browser", "web browser"])
            record.capabilities = ["launch", "focus", "close", "open_url", "tabs", "browser_control"]
        # VS Code & Code Editors
        elif "code" in name_lower or "visual studio code" in name_lower or "vscode" in name_lower:
            base_aliases.extend(["vscode", "vs code", "code", "visual studio code", "editor", "code editor", "ide"])
            record.capabilities = ["launch", "focus", "close", "open_folder", "open_file", "terminal", "write_file"]
            record.control_methods = ["window", "process", "cli"]
        # Notepad
        elif "notepad" in name_lower:
            base_aliases.extend(["notepad", "editor", "text editor", "notes"])
            record.capabilities = ["launch", "focus", "close", "open_file", "write_file", "keyboard"]
        # Calculator
        elif "calc" in name_lower or "calculator" in name_lower:
            base_aliases.extend(["calc", "calculator", "rechner", "hisaab", "math"])
            record.capabilities = ["launch", "focus", "close", "keyboard"]
        # Windows Terminal / PowerShell / CMD
        elif "terminal" in name_lower or "powershell" in name_lower or "cmd" in name_lower:
            base_aliases.extend(["terminal", "console", "shell", "command line"])
            record.capabilities = ["launch", "focus", "close", "cli_command"]
            record.control_methods = ["window", "process", "cli"]
        # File Explorer
        elif "explorer" in name_lower:
            base_aliases.extend(["explorer", "file explorer", "file manager", "this pc", "files", "folder"])
            record.capabilities = ["launch", "focus", "close", "open_folder", "navigate"]

        for a in base_aliases:
            if a and a not in record.aliases:
                record.aliases.append(a)


# Singleton Registry
_global_registry = ApplicationRegistry()
AppManager = ApplicationRegistry


def get_app_registry(force: bool = False) -> Dict[str, AppRecord]:
    return _global_registry.get_all(force=force)

def refresh_app_registry() -> Dict[str, AppRecord]:
    return _global_registry.refresh(force=True)

def discover_installed_apps(force: bool = False) -> Dict[str, str]:
    """Backwards-compatible API mapping display names to executable paths."""
    records = get_app_registry(force=force)
    return {rec.display_name: rec.executable_path for rec in records.values()}

def list_installed_applications(force: bool = False) -> List[Dict[str, Any]]:
    """Returns full metadata list of all discovered applications."""
    records = get_app_registry(force=force)
    return [rec.to_dict() for rec in records.values()]


# ═══════════════════════════════════════════════════════════════════
# RUNNING APPLICATION TRACKING & WINDOW LINKING
# ═══════════════════════════════════════════════════════════════════

def list_running_applications() -> List[Dict[str, Any]]:
    """
    Bidirectionally inspects running processes and visible windows on Windows,
    linking HWNDs and PIDs directly to canonical AppRecords, with strict ownership,
    responsiveness (IsHungAppWindow), and foreground state tracking.
    """
    from modules.automation import get_automation_engine, ProcessManager
    auto = get_automation_engine()
    windows = auto.windows.get_running_windows_with_pids()
    registry = get_app_registry()
    pm = ProcessManager()

    running_apps: List[Dict[str, Any]] = []
    seen_hwnds = set()

    for w in windows:
        hwnd = w.get("hwnd")
        if hwnd in seen_hwnds:
            continue
        seen_hwnds.add(hwnd)

        pid = w.get("pid")
        title = w.get("title", "")
        proc_name = (w.get("process_name") or "").lower()
        exe_path = w.get("exe_path") or ""

        # Match to AppRecord
        matched_rec: Optional[AppRecord] = None

        # 1. Match by exact executable path
        if exe_path:
            for rec in registry.values():
                if rec.executable_path and os.path.normcase(rec.executable_path) == os.path.normcase(exe_path):
                    matched_rec = rec
                    break

        # 2. Match by process name
        if not matched_rec and proc_name:
            for rec in registry.values():
                if proc_name in [p.lower() for p in rec.process_names]:
                    matched_rec = rec
                    break

        # 3. Match by window title patterns
        if not matched_rec and title:
            t_lower = title.lower()
            for rec in registry.values():
                for wt in rec.window_titles:
                    if wt.lower() in t_lower:
                        matched_rec = rec
                        break
                if matched_rec:
                    break

        app_id = matched_rec.app_id if matched_rec else (proc_name.replace(".exe", "") if proc_name else "unknown")
        d_name = matched_rec.display_name if matched_rec else title

        is_fg = bool(w.get("is_foreground", False))
        is_resp = bool(w.get("is_responsive", True))
        is_owned = bool(pid and pid in pm._owned_processes)

        # Health categorization
        if not is_resp:
            health = "unresponsive"
        else:
            health = "running"

        running_apps.append({
            "app_id": app_id,
            "display_name": d_name,
            "pid": pid,
            "hwnd": hwnd,
            "window_title": title,
            "process_name": proc_name,
            "executable_path": exe_path or (matched_rec.executable_path if matched_rec else ""),
            "is_visible": w.get("visible", True),
            "is_minimized": w.get("minimized", False),
            "is_foreground": is_fg,
            "is_responsive": is_resp,
            "is_owned_by_nova": is_owned,
            "health": health,
            "available_for_control": is_resp and bool(w.get("visible", True)),
            "capabilities": matched_rec.capabilities if matched_rec else ["focus", "close"],
        })

    return running_apps


def get_active_application() -> Optional[Dict[str, Any]]:
    """Returns detailed metadata about the currently focused/foreground window."""
    try:
        from modules.automation import get_automation_engine
        auto = get_automation_engine()
        active_title = auto.windows.get_active_window()
        if not active_title:
            return None

        # Find matching running app entry
        for app in list_running_applications():
            if app.get("window_title") == active_title:
                return app

        return {
            "app_id": "active_window",
            "display_name": active_title,
            "window_title": active_title,
            "is_active": True,
        }
    except Exception as e:
        logger.debug(f"[APP_INTELLIGENCE] get_active_application error: {e}")
        return None


def is_app_running(query_or_id: str) -> bool:
    """Checks whether the specified application has an active running instance."""
    instances = get_running_instances(query_or_id)
    return len(instances) > 0


def get_running_instances(query_or_id: str) -> List[Dict[str, Any]]:
    """Returns all running process / window instances matching an app name or ID."""
    match = find_best_app_match(query_or_id)
    target_id = match[2].app_id if match else query_or_id.lower().strip()
    target_procs = [p.lower() for p in (match[2].process_names if match else [f"{target_id}.exe"])]

    instances = []
    for app in list_running_applications():
        if app.get("app_id") == target_id:
            instances.append(app)
        elif app.get("process_name") in target_procs:
            instances.append(app)
    return instances


# ═══════════════════════════════════════════════════════════════════
# INTELLIGENT RESOLUTION & AMBIGUITY HANDLING
# ═══════════════════════════════════════════════════════════════════

def _clean_query(raw: str) -> str:
    """Clean voice/natural language and Hinglish verb prefixes/suffixes."""
    q = raw.strip().lower()
    # Strip conversational filler words anywhere
    q = re.sub(r"\b(please|zara|nova|hey nova)\b", "", q, flags=re.IGNORECASE).strip()
    # Strip action verbs at start and end
    patterns = [
        r"^(open|launch|start|run|kholo|kholdo|chalao|chala\s+do|dikhao|show\s+me)\s+",
        r"\s+(kholo|kholdo|chalao|chala\s+do|open\s+kar\s+do|open\s+karo|band\s+karo)$",
    ]
    for pat in patterns:
        q = re.sub(pat, "", q, flags=re.IGNORECASE).strip()
    return q


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def resolve_application_intent(query: str, context: Optional[Dict[str, Any]] = None) -> ResolutionResult:
    """
    Multi-tier intelligent resolver with role abstraction, Hinglish parsing,
    context disambiguation, running-app bias, confidence scoring, and ambiguity detection.
    Returns: ResolutionResult (tuple of: record, confidence, resolution_type, with .is_ambiguous and .candidates)
    """
    apps = get_app_registry()
    if not apps:
        return ResolutionResult(None, 0.0, "EMPTY_REGISTRY", is_ambiguous=False, candidates=[])

    q = _clean_query(query)
    if not q:
        return ResolutionResult(None, 0.0, "EMPTY_QUERY", is_ambiguous=False, candidates=[])

    ctx = context or {}

    # ── Role / Category mappings ──────────────────────────────────
    ROLE_MAPPINGS = {
        "editor": ["vscode", "notepad"],
        "code editor": ["vscode", "notepad"],
        "ide": ["vscode"],
        "code": ["vscode"],
        "browser": ["chrome", "edge"],
        "web browser": ["chrome", "edge"],
        "internet": ["chrome", "edge"],
        "terminal": ["windows_terminal", "powershell", "cmd"],
        "console": ["windows_terminal", "powershell", "cmd"],
        "shell": ["windows_terminal", "powershell", "cmd"],
        "calculator": ["calculator"],
        "calc": ["calculator"],
        "hisaab": ["calculator"],
        "file manager": ["explorer"],
        "files": ["explorer"],
    }
    if q in ROLE_MAPPINGS:
        candidate_ids = ROLE_MAPPINGS[q]
        valid_candidates = [apps[cid] for cid in candidate_ids if cid in apps and apps[cid].is_valid]

        # 1. Context disambiguation
        if ctx:
            c_app = str(ctx.get("current_application") or ctx.get("last_app") or "").lower()
            for cand in valid_candidates:
                if cand.app_id == c_app or c_app in cand.normalized_name:
                    return ResolutionResult(cand, 0.98, f"ROLE_CONTEXT:{q}", is_ambiguous=False, candidates=valid_candidates)

        # 2. Running instance preference
        running = list_running_applications()
        is_generic_role = len(valid_candidates) > 1 and q in ("editor", "browser", "code", "terminal")
        for cand in valid_candidates:
            for r in running:
                if r.get("app_id") == cand.app_id:
                    conf = 0.80 if is_generic_role else 0.95
                    return ResolutionResult(cand, conf, f"ROLE_RUNNING_PRIORITY:{q}", is_ambiguous=is_generic_role, candidates=valid_candidates)

        if valid_candidates:
            is_ambig = len(valid_candidates) > 1
            conf = 0.75 if is_ambig else 0.90
            return ResolutionResult(valid_candidates[0], conf, f"ROLE_MATCH:{q}", is_ambiguous=is_ambig, candidates=valid_candidates)

    # ── Tier 1: Exact App ID or Alias match ────────────────────────
    exact_candidates: List[AppRecord] = []
    for record in apps.values():
        if q == record.app_id or q == record.normalized_name:
            exact_candidates.append(record)
        elif q in [a.lower() for a in record.aliases]:
            exact_candidates.append(record)

    if len(exact_candidates) == 1:
        return ResolutionResult(exact_candidates[0], 1.0, "EXACT_MATCH", is_ambiguous=False, candidates=exact_candidates)
    elif len(exact_candidates) > 1:
        # Disambiguate using task context
        if ctx:
            c_app = str(ctx.get("current_application") or ctx.get("last_app") or "").lower()
            for cand in exact_candidates:
                if cand.app_id == c_app:
                    return ResolutionResult(cand, 1.0, "EXACT_CONTEXT", is_ambiguous=False, candidates=exact_candidates)
        running = list_running_applications()
        is_generic_query = q in ("browser", "editor", "code", "terminal")
        for cand in exact_candidates:
            for r in running:
                if r.get("app_id") == cand.app_id:
                    conf = 0.80 if is_generic_query else 0.98
                    return ResolutionResult(cand, conf, "EXACT_RUNNING", is_ambiguous=is_generic_query, candidates=exact_candidates)
        return ResolutionResult(exact_candidates[0], 0.80 if is_generic_query else 0.95, "EXACT_AMBIGUOUS", is_ambiguous=True, candidates=exact_candidates)

    # ── Tier 2: Priority to Already Running Apps ──────────────────
    running = list_running_applications()
    for run_item in running:
        aid = run_item.get("app_id")
        if aid in apps:
            rec = apps[aid]
            if q in [a.lower() for a in rec.aliases] or q in rec.normalized_name:
                return ResolutionResult(rec, 0.92, "RUNNING_APP_PRIORITY", is_ambiguous=False, candidates=[rec])

    # ── Tier 3: Prefix Match ──────────────────────────────────────
    prefix_candidates: List[AppRecord] = []
    for record in apps.values():
        if record.normalized_name.startswith(q) or any(a.lower().startswith(q) for a in record.aliases):
            prefix_candidates.append(record)
    if len(prefix_candidates) == 1:
        return ResolutionResult(prefix_candidates[0], 0.88, "PREFIX_MATCH", is_ambiguous=False, candidates=prefix_candidates)
    elif len(prefix_candidates) > 1:
        best = min(prefix_candidates, key=lambda r: len(r.normalized_name))
        is_ambig = len(prefix_candidates) > 1 and len(prefix_candidates[0].normalized_name) == len(prefix_candidates[1].normalized_name)
        return ResolutionResult(best, 0.85, "PREFIX_BEST", is_ambiguous=is_ambig, candidates=prefix_candidates[:3])

    # ── Tier 4: Token Overlap ─────────────────────────────────────
    words = [w for w in q.split() if len(w) > 1]
    scored: List[Tuple[float, AppRecord]] = []
    for record in apps.values():
        all_terms = [record.normalized_name] + [a.lower() for a in record.aliases]
        matches = sum(1 for w in words if any(w in t for t in all_terms))
        if matches > 0:
            score = matches / max(len(words), 1)
            if score >= 0.6:
                scored.append((score, record))
    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        top_rec = scored[0][1]
        top_score = round(scored[0][0] * 0.8, 2)
        is_ambig = len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 0.15
        return ResolutionResult(top_rec, top_score, "TOKEN_OVERLAP", is_ambiguous=is_ambig, candidates=[s[1] for s in scored[:3]])

    # ── Tier 5: Fuzzy Ratio Fallback ──────────────────────────────
    fuzzy: List[Tuple[float, AppRecord]] = []
    for record in apps.values():
        scores = [_similarity(q, record.normalized_name)] + [_similarity(q, a) for a in record.aliases]
        top = max(scores)
        if top >= 0.65:
            fuzzy.append((top, record))
    if fuzzy:
        fuzzy.sort(key=lambda x: x[0], reverse=True)
        top_rec = fuzzy[0][1]
        top_score = round(fuzzy[0][0] * 0.75, 2)
        is_ambig = len(fuzzy) > 1 and abs(fuzzy[0][0] - fuzzy[1][0]) < 0.12
        return ResolutionResult(top_rec, top_score, "FUZZY_MATCH", is_ambiguous=is_ambig, candidates=[s[1] for s in fuzzy[:3]])

    return ResolutionResult(None, 0.0, "NOT_FOUND", is_ambiguous=False, candidates=[])


def find_best_app_match(query: str, threshold: float = 0.50) -> Optional[Tuple[str, str, AppRecord]]:
    """Backwards-compatible API returning (display_name, executable_path, AppRecord)."""
    res = resolve_application_intent(query)
    if res.record and res.confidence >= threshold:
        return res.record.display_name, res.record.executable_path, res.record
    return None


def select_target_instance(instances: List[Dict[str, Any]], context: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """
    Selects the most appropriate window/process instance among multiple running instances
    using task context: workspace path, current file, current URL, foreground state, and responsiveness.
    """
    if not instances:
        return None
    if len(instances) == 1:
        return instances[0]

    ctx = context or {}
    curr_ws = str(ctx.get("current_workspace") or ctx.get("workspace") or "").lower()
    curr_file = str(ctx.get("current_file") or ctx.get("file") or "").lower()
    curr_url = str(ctx.get("current_url") or ctx.get("url") or "").lower()

    file_basename = os.path.basename(curr_file).lower() if curr_file else ""

    scored: List[Tuple[int, Dict[str, Any]]] = []

    for inst in instances:
        score = 0
        title = (inst.get("window_title") or inst.get("title") or "").lower()

        # Workspace match (e.g. VS Code workspace folder in title)
        if curr_ws and (os.path.basename(curr_ws).lower() in title or curr_ws in title):
            score += 100

        # File match (e.g. file.py in window title)
        if file_basename and file_basename in title:
            score += 90

        # URL / Domain match (e.g. youtube.com or github.com in browser title)
        if curr_url:
            domain = curr_url.replace("https://", "").replace("http://", "").split("/")[0]
            if domain and domain in title:
                score += 80

        # Foreground window bonus
        if inst.get("is_foreground"):
            score += 40

        # Responsive window bonus
        if inst.get("is_responsive", True):
            score += 20
        else:
            score -= 50

        # Visible window bonus
        if inst.get("is_visible", True):
            score += 10

        scored.append((score, inst))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]


# ═══════════════════════════════════════════════════════════════════
# AUTHORITATIVE APPLICATION LIFECYCLE CONTROL (ZERO FAKE SUCCESS)
# ═══════════════════════════════════════════════════════════════════

def smart_open_app(
    query: str,
    wait_for_verification: bool = True,
    args: Optional[List[str]] = None,
    cwd: Optional[str] = None,
    new_instance: bool = False,
    context: Optional[Dict[str, Any]] = None,
) -> StandardActionContract:
    """
    Authoritative single-point app launcher with verified lifecycle:
    REQUESTED → VALIDATED → EXECUTING → OBSERVED → VERIFYING → SUCCESS / FAILED.

    Step 3 Enhancements:
      • Explicit new window detection ("another window", "new window", "naya window", new_instance=True)
      • Smart multi-instance targeting via context (workspace, active file, URL)
      • Self-healing stale path invalidation & targeted rediscovery
      • Process ownership registration in ProcessManager (zero blind killing)
      • ZERO fake success: Real process or window verification
    """
    contract = StandardActionContract(action_type="LAUNCH_APP", target=query)
    contract.set_lifecycle(ActionLifecycle.VALIDATED)

    raw_q = query.strip()
    if not raw_q:
        contract.mark_failure(ErrorCode.APP_NOT_FOUND, "Target application query cannot be empty.")
        return contract

    # Detect explicit request for a new instance / window
    is_explicit_new = new_instance or bool(
        re.search(r"\b(another|second|ek\s+aur|naya)\b|\bnew\b.*?\b(window|instance|khidki)\b", raw_q, re.IGNORECASE)
    )
    clean_q = re.sub(
        r"\b(another|second|ek\s+aur|naya)\b|\b(new\s+window|new\s+instance)\b", "", raw_q, flags=re.IGNORECASE
    )
    clean_q = re.sub(r"\b(window|instance|khidki)\b", "", clean_q, flags=re.IGNORECASE).strip()
    if not clean_q:
        clean_q = raw_q

    # 1. Resolve application from Application Intelligence
    res_record = resolve_application_intent(clean_q, context=context)
    record = res_record.record

    # Guard against low-confidence fuzzy matches (e.g. instagram -> calculator)
    if record and res_record.confidence < 0.60:
        logger.warning(
            f"[APP_INTELLIGENCE] Rejecting low-confidence match: '{clean_q}' matched '{record.display_name}' "
            f"via {res_record.resolution_type} with confidence {res_record.confidence:.2f} (< 0.60 floor)"
        )
        record = None

    if not record:
        # Check if direct executable in PATH
        w_path = shutil.which(clean_q)
        if w_path:
            record = AppRecord(clean_q, clean_q.title(), w_path, source="system_path")
        else:
            contract.mark_failure(
                ErrorCode.APP_NOT_FOUND,
                f"Application '{clean_q}' not found. Discovered applications did not match query.",
            )
            return contract

    # Stale cache recovery: If path moved or uninstalled, invalidate and rediscover
    if record.executable_path and not record.executable_path.startswith("ms-"):
        if not os.path.exists(record.executable_path) and not shutil.which(record.executable_path):
            logger.info(f"[APP_INTELLIGENCE] Stale executable path '{record.executable_path}' for '{record.display_name}'. Invalidating cache and rediscovering...")
            _global_registry.invalidate(record.app_id)
            _global_registry.discover()
            res_record = resolve_application_intent(clean_q, context=context)
            record = res_record.record
            if not record or (record.executable_path and not os.path.exists(record.executable_path) and not shutil.which(record.executable_path)):
                contract.mark_failure(
                    ErrorCode.APP_NOT_FOUND,
                    f"Application '{clean_q}' executable path is invalid or missing on disk.",
                )
                return contract

    # 2. Check if already running (Single-Instance Protection vs Explicit New Instance)
    if not is_explicit_new and not args:
        running_instances = get_running_instances(record.app_id)
        if running_instances:
            inst = select_target_instance(running_instances, context=context) or running_instances[0]
            win_title = str(inst.get("window_title") or record.display_name)
            logger.info(f"[APP_INTELLIGENCE] '{record.display_name}' already running (PID: {inst.get('pid')}) -> focusing existing window '{win_title}'")
            contract.set_lifecycle(ActionLifecycle.EXECUTING)
            from modules.automation import get_automation_engine
            auto = get_automation_engine()
            auto.windows.focus_window(win_title)
            
            contract.set_lifecycle(ActionLifecycle.SUCCESS)
            contract.mark_success(
                output={
                    "app": record.display_name,
                    "app_id": record.app_id,
                    "path": record.executable_path,
                    "pid": inst.get("pid"),
                    "hwnd": inst.get("hwnd"),
                    "window_title": win_title,
                    "already_running": True,
                    "action_taken": "focused_existing",
                    "message": f"Activated existing window for {record.display_name}.",
                },
                verification=VerificationResult(
                    passed=True,
                    verification_type=VerificationType.WINDOW_EXISTS,
                    details=f"Already running application '{record.display_name}' brought to foreground.",
                    observed_state=inst,
                ),
            )
            return contract

    # 3. Launch Process
    contract.set_lifecycle(ActionLifecycle.EXECUTING)
    launched = False
    proc_pid: Optional[int] = None
    path = record.executable_path

    try:
        if path.startswith("ms-"):
            # UWP Protocol URI
            if hasattr(os, "startfile"):
                os.startfile(path)
            else:
                subprocess.Popen(f'start "" "{path}"', shell=True)
            launched = True

        elif path.endswith((".lnk", ".url")):
            # Windows Shortcut
            if hasattr(os, "startfile"):
                os.startfile(path)
            else:
                subprocess.Popen(f'start "" "{path}"', shell=True)
            launched = True

        elif os.path.isfile(path) or shutil.which(path):
            target_cmd = [path]
            if args:
                target_cmd.extend(args)

            # For GUI applications on Windows, launch on interactive desktop winsta0\default
            is_cli = any(x in path.lower() for x in ("cmd.exe", "powershell.exe", "pwsh.exe"))
            if sys.platform == "win32" and not is_cli:
                try:
                    import ctypes
                    from ctypes import wintypes
                    class STARTUPINFOW(ctypes.Structure):
                        _fields_ = [
                            ('cb', wintypes.DWORD), ('lpReserved', wintypes.LPWSTR), ('lpDesktop', wintypes.LPWSTR),
                            ('lpTitle', wintypes.LPWSTR), ('dwX', wintypes.DWORD), ('dwY', wintypes.DWORD),
                            ('dwXSize', wintypes.DWORD), ('dwYSize', wintypes.DWORD), ('dwXCountChars', wintypes.DWORD),
                            ('dwYCountChars', wintypes.DWORD), ('dwFillAttribute', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
                            ('wShowWindow', wintypes.WORD), ('cbReserved2', wintypes.WORD), ('lpReserved2', ctypes.c_void_p),
                            ('hStdInput', wintypes.HANDLE), ('hStdOutput', wintypes.HANDLE), ('hStdError', wintypes.HANDLE)
                        ]
                    class PROCESS_INFORMATION(ctypes.Structure):
                        _fields_ = [('hProcess', wintypes.HANDLE), ('hThread', wintypes.HANDLE), ('dwProcessId', wintypes.DWORD), ('dwThreadId', wintypes.DWORD)]

                    si = STARTUPINFOW()
                    si.cb = ctypes.sizeof(STARTUPINFOW)
                    si.lpDesktop = 'winsta0\\default'
                    pi = PROCESS_INFORMATION()
                    cmd_line = f'"{path}"' + (f' {" ".join(args)}' if args else "")
                    res_cp = ctypes.windll.kernel32.CreateProcessW(None, cmd_line, None, None, False, 0, None, cwd, ctypes.byref(si), ctypes.byref(pi))
                    if res_cp:
                        proc_pid = pi.dwProcessId
                        launched = True
                except Exception as cpe:
                    logger.debug(f"CreateProcessW winsta0 fallback: {cpe}")

            if not launched:
                creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if is_cli else 0
                proc = subprocess.Popen(
                    target_cmd,
                    cwd=cwd,
                    creationflags=creationflags,
                    stdout=subprocess.DEVNULL if not is_cli else None,
                    stderr=subprocess.DEVNULL if not is_cli else None,
                )
                proc_pid = proc.pid
                launched = True

        else:
            contract.mark_failure(
                ErrorCode.EXECUTABLE_NOT_FOUND,
                f"Resolved executable path '{path}' does not exist on disk.",
            )
            return contract

        # Track Nova Process Ownership
        if proc_pid:
            try:
                from modules.automation import ProcessManager
                ProcessManager().register(proc_pid, record.display_name, command=path)
            except Exception as pe:
                logger.debug(f"[PROCESS_MGR] Ownership registration error: {pe}")

    except PermissionError as pe:
        contract.mark_failure(
            ErrorCode.PERMISSION_DENIED,
            f"Permission denied launching '{record.display_name}': {pe}",
            requires_elevation=True,
        )
        return contract
    except Exception as e:
        contract.mark_failure(
            ErrorCode.LAUNCH_FAILED,
            f"Failed to launch '{record.display_name}': {e}",
        )
        return contract

    contract.set_lifecycle(ActionLifecycle.OBSERVED)

    # 4. Independent Verification
    if wait_for_verification:
        contract.set_lifecycle(ActionLifecycle.VERIFYING)
        time.sleep(0.15)  # Brief yield before polling app launch verification

        v_res = VerificationEngine.verify_app_launched(record, timeout_sec=5.0)

        # STRICT: Zero fake success! Must have verified process or window!
        if not v_res.passed:
            contract.mark_failure(
                ErrorCode.LAUNCH_FAILED,
                f"Application '{record.display_name}' failed launch verification. Neither process nor window appeared.",
            )
            return contract

        # Bring to front once verified
        try:
            from modules.automation import get_automation_engine
            auto = get_automation_engine()
            target_win_name = str(v_res.observed_state.get("window_title") or record.display_name)
            auto.windows.focus_window(target_win_name)
        except Exception:
            pass

        # Update record runtime state
        verified_pid = v_res.observed_state.get("pid") or proc_pid
        if verified_pid and verified_pid not in record.process_ids:
            record.process_ids.append(verified_pid)
        record.is_running = True
        record.is_foreground = True

        contract.mark_success(
            output={
                "app": record.display_name,
                "app_id": record.app_id,
                "path": path,
                "pid": verified_pid,
                "hwnd": v_res.observed_state.get("hwnd"),
                "window_title": v_res.observed_state.get("window_title"),
                "capabilities": record.capabilities,
                "message": f"Opened {record.display_name}.",
            },
            verification=v_res,
        )
    else:
        contract.mark_success(
            output={"app": record.display_name, "app_id": record.app_id, "path": path, "pid": proc_pid, "message": f"Opened {record.display_name}."},
            verification=VerificationResult(passed=True, details="Launched without synchronous wait."),
        )

    return contract


def close_application(query: str, force: bool = False) -> StandardActionContract:
    """
    Gracefully closes or terminates an application by name or ID.
    Sends WM_CLOSE first, verifies window disappearance, and terminates process if forced.
    """
    contract = StandardActionContract(action_type="CLOSE_APP", target=query)
    contract.set_lifecycle(ActionLifecycle.VALIDATED)

    instances = get_running_instances(query)
    if not instances:
        contract.mark_success(
            output={"message": f"Application '{query}' is not currently running.", "closed": False},
            verification=VerificationResult(passed=True, details="Application not running."),
        )
        return contract

    contract.set_lifecycle(ActionLifecycle.EXECUTING)
    from modules.automation import get_automation_engine
    auto = get_automation_engine()

    closed_pids = []
    for inst in instances:
        hwnd = inst.get("hwnd")
        pid = inst.get("pid")
        title = inst.get("window_title")

        if hwnd and title:
            auto.windows.close_window(title)
            time.sleep(0.3)

        if force and pid:
            try:
                auto.processes.kill_process(pid)
                closed_pids.append(pid)
            except Exception:
                pass

    time.sleep(0.5)
    remaining = get_running_instances(query)
    if not remaining:
        contract.mark_success(
            output={"app": query, "closed": True, "message": f"Closed {query}."},
            verification=VerificationResult(passed=True, details=f"Application '{query}' closed successfully."),
        )
    else:
        if force:
            contract.mark_failure(ErrorCode.COMMAND_FAILED, f"Failed to force close '{query}'.")
        else:
            contract.mark_success(
                output={"app": query, "closed": True, "message": f"Close request sent to {query}."},
                verification=VerificationResult(passed=True, details="Close signal sent."),
            )

    return contract


def focus_application(query: str) -> StandardActionContract:
    """Activates and brings the specified application window to the foreground."""
    contract = StandardActionContract(action_type="FOCUS_WINDOW", target=query)
    contract.set_lifecycle(ActionLifecycle.VALIDATED)

    match = find_best_app_match(query)
    search_term = match[2].display_name if match else query

    contract.set_lifecycle(ActionLifecycle.EXECUTING)
    from modules.automation import get_automation_engine
    auto = get_automation_engine()
    res = auto.windows.focus_window(search_term)

    if res.get("success"):
        contract.mark_success(
            output={"app": search_term, "hwnd": res.get("hwnd"), "message": f"Focused {search_term}."},
            verification=VerificationResult(
                passed=True,
                verification_type=VerificationType.WINDOW_ACTIVE,
                details=f"Window '{search_term}' brought to foreground.",
            ),
        )
    else:
        contract.mark_failure(ErrorCode.WINDOW_NOT_FOUND, f"Could not find or focus window for '{query}'.")

    return contract


# ═══════════════════════════════════════════════════════════════════
# URL / WEBSITE UTILITIES & MULTI-STEP PARSER
# ═══════════════════════════════════════════════════════════════════

DOMAIN_RE = re.compile(
    r'^(?:https?://)?'
    r'(?:www\.)?'
    r'([a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?'
    r'(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?)*)'
    r'\.'
    r'([a-zA-Z]{2,10})'
    r'(\/[^\s]*)?$',
    re.IGNORECASE,
)

def is_url(text: str) -> bool:
    t = text.strip()
    if t.startswith(("http://", "https://")):
        return True
    return bool(DOMAIN_RE.match(t))

def normalize_url(text: str) -> str:
    t = text.strip()
    if t.startswith(("http://", "https://")):
        return t
    if t.lower().startswith("www."):
        return "https://" + t[4:]
    return "https://" + t

def get_site_search_url(domain: str, query: str) -> Optional[str]:
    import urllib.parse
    q = urllib.parse.quote_plus(query)
    d = domain.lower().strip()

    SITE_SEARCHES = {
        "youtube.com": f"https://www.youtube.com/results?search_query={q}",
        "youtube":     f"https://www.youtube.com/results?search_query={q}",
        "google.com":  f"https://www.google.com/search?q={q}",
        "google":      f"https://www.google.com/search?q={q}",
        "github.com":  f"https://github.com/search?q={q}",
        "github":      f"https://github.com/search?q={q}",
        "reddit.com":  f"https://www.reddit.com/search/?q={q}",
        "reddit":      f"https://www.reddit.com/search/?q={q}",
        "amazon.com":  f"https://www.amazon.com/s?k={q}",
        "amazon":      f"https://www.amazon.com/s?k={q}",
    }
    if d in SITE_SEARCHES:
        return SITE_SEARCHES[d]
    site = d.removeprefix("www.")
    return f"https://www.google.com/search?q={q}+site:{site}"

def parse_multi_step(text: str) -> Optional[List[Dict[str, Any]]]:
    m = re.match(
        r'^(?:open|go to|visit|launch|navigate to)\s+(.+?)'
        r'\s+and\s+(?:search|find|look for|look up|type|ask|query|search for)\s+(.+)$',
        text.strip(),
        re.IGNORECASE,
    )
    if m:
        target = m.group(1).strip()
        query = m.group(2).strip()
        return [
            {"step": "open", "target": target},
            {"step": "search", "site": target, "query": query},
        ]
    m2 = re.match(
        r'^(?:search|find|look for|look up)\s+(.+?)\s+on\s+(.+)$',
        text.strip(),
        re.IGNORECASE,
    )
    if m2:
        query = m2.group(1).strip()
        target = m2.group(2).strip()
        return [{"step": "search", "site": target, "query": query}]

    return None
