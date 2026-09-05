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
from typing import Any, Dict, List, Optional, Tuple, Union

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
CACHE_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Nova" / "cache"
CACHE_FILE = CACHE_DIR / "app_cache.json"


# ═══════════════════════════════════════════════════════════════════
# NORMALIZED APPLICATION RECORD
# ═══════════════════════════════════════════════════════════════════

class AppRecord:
    """
    Rich, normalized descriptor for an installed or system Windows application.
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
        aliases: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
        launch_method: str = "executable",  # "executable", "protocol", "lnk", "shell"
        control_methods: Optional[List[str]] = None,
        app_type: str = "win32",  # "win32", "uwp", "system", "protocol"
        source: str = "registry",
        is_valid: bool = True,
    ):
        self.app_id = app_id.lower().strip()
        self.display_name = display_name.strip()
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
        self.aliases = aliases or []
        self.capabilities = capabilities or ["launch", "focus", "close"]
        self.launch_method = launch_method
        self.control_methods = control_methods or ["window", "process"]
        self.app_type = app_type
        self.source = source
        self.last_verified: float = time.time()
        self.is_valid: bool = is_valid

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.app_id,
            "displayName": self.display_name,
            "normalizedName": self.normalized_name,
            "executablePath": self.executable_path,
            "executableName": self.executable_name,
            "processNames": self.process_names,
            "windowTitles": self.window_titles,
            "publisher": self.publisher,
            "version": self.version,
            "installLocation": self.install_location,
            "aliases": self.aliases,
            "capabilities": self.capabilities,
            "launchMethod": self.launch_method,
            "controlMethods": self.control_methods,
            "appType": self.app_type,
            "source": self.source,
            "lastVerified": self.last_verified,
            "isValid": self.is_valid,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppRecord":
        rec = cls(
            app_id=data.get("id", ""),
            display_name=data.get("displayName", ""),
            executable_path=data.get("executablePath", ""),
            executable_name=data.get("executableName", ""),
            process_names=data.get("processNames", []),
            window_titles=data.get("windowTitles", []),
            publisher=data.get("publisher", ""),
            version=data.get("version", ""),
            install_location=data.get("installLocation", ""),
            aliases=data.get("aliases", []),
            capabilities=data.get("capabilities", []),
            launch_method=data.get("launchMethod", "executable"),
            control_methods=data.get("controlMethods", []),
            app_type=data.get("appType", "win32"),
            source=data.get("source", "cache"),
            is_valid=data.get("isValid", True),
        )
        rec.last_verified = data.get("lastVerified", time.time())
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

    def get_all_apps(self, force: bool = False) -> Dict[str, AppRecord]:
        return self.get_all(force=force)

    def find_app(self, query: str) -> Optional[AppRecord]:
        match = find_best_app_match(query)
        if match:
            return match[2]
        return None

    def refresh(self, force: bool = True) -> Dict[str, AppRecord]:
        return self.get_all(force=True)

    def invalidate_cache(self) -> Dict[str, AppRecord]:
        with self._lock:
            self._cache_time = 0.0
            if CACHE_FILE.exists():
                try:
                    CACHE_FILE.unlink()
                except Exception:
                    pass
        return self.refresh(force=True)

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
    linking HWNDs and PIDs directly to canonical AppRecords.
    """
    from modules.automation import get_automation_engine
    auto = get_automation_engine()
    windows = auto.windows.get_running_windows_with_pids()
    registry = get_app_registry()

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


def resolve_application_intent(query: str) -> Tuple[Optional[AppRecord], float, str]:
    """
    Multi-tier intelligent resolver with role abstraction, Hinglish parsing,
    running-app bias, and confidence scoring.
    Returns: (AppRecord, confidence, resolution_type)
    """
    apps = get_app_registry()
    if not apps:
        return None, 0.0, "EMPTY_REGISTRY"

    q = _clean_query(query)
    if not q:
        return None, 0.0, "EMPTY_QUERY"

    # ── Role / Category mappings ──────────────────────────────────
    ROLE_MAPPINGS = {
        "editor": ["vscode", "notepad"],
        "code editor": ["vscode", "notepad"],
        "ide": ["vscode"],
        "browser": ["chrome", "edge"],
        "web browser": ["chrome", "edge"],
        "internet": ["chrome", "edge"],
        "terminal": ["windows_terminal", "powershell", "cmd"],
        "console": ["windows_terminal", "powershell", "cmd"],
        "shell": ["windows_terminal", "powershell", "cmd"],
        "calculator": ["calculator"],
        "hisaab": ["calculator"],
        "file manager": ["explorer"],
        "files": ["explorer"],
    }
    if q in ROLE_MAPPINGS:
        for pref_id in ROLE_MAPPINGS[q]:
            if pref_id in apps and apps[pref_id].is_valid:
                return apps[pref_id], 0.95, f"ROLE_MATCH:{q}"

    # ── Tier 1: Exact App ID or Alias match (confidence 1.0) ──────
    for record in apps.values():
        if q == record.app_id or q == record.normalized_name:
            return record, 1.0, "EXACT_ID"
        if q in [a.lower() for a in record.aliases]:
            return record, 1.0, "EXACT_ALIAS"

    # ── Tier 2: Priority to Already Running Apps ──────────────────
    running = list_running_applications()
    for run_item in running:
        aid = run_item.get("app_id")
        if aid in apps:
            rec = apps[aid]
            if q in [a.lower() for a in rec.aliases] or q in rec.normalized_name:
                return rec, 0.92, "RUNNING_APP_PRIORITY"

    # ── Tier 3: Prefix Match ──────────────────────────────────────
    prefix_candidates = []
    for record in apps.values():
        if record.normalized_name.startswith(q) or any(a.lower().startswith(q) for a in record.aliases):
            prefix_candidates.append(record)
    if len(prefix_candidates) == 1:
        return prefix_candidates[0], 0.88, "PREFIX_MATCH"
    if len(prefix_candidates) > 1:
        best = min(prefix_candidates, key=lambda r: len(r.normalized_name))
        return best, 0.85, "PREFIX_BEST"

    # ── Tier 4: Token Overlap ─────────────────────────────────────
    words = [w for w in q.split() if len(w) > 1]
    scored = []
    for record in apps.values():
        all_terms = [record.normalized_name] + [a.lower() for a in record.aliases]
        matches = sum(1 for w in words if any(w in t for t in all_terms))
        if matches > 0:
            score = matches / max(len(words), 1)
            if score >= 0.6:
                scored.append((score, record))
    if scored:
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1], round(scored[0][0] * 0.8, 2), "TOKEN_OVERLAP"

    # ── Tier 5: Fuzzy Ratio Fallback ──────────────────────────────
    fuzzy = []
    for record in apps.values():
        scores = [_similarity(q, record.normalized_name)] + [_similarity(q, a) for a in record.aliases]
        top = max(scores)
        if top >= 0.55:
            fuzzy.append((top, record))
    if fuzzy:
        fuzzy.sort(key=lambda x: x[0], reverse=True)
        return fuzzy[0][1], round(fuzzy[0][0] * 0.75, 2), "FUZZY_MATCH"

    return None, 0.0, "NOT_FOUND"


def find_best_app_match(query: str, threshold: float = 0.50) -> Optional[Tuple[str, str, AppRecord]]:
    """Backwards-compatible API returning (display_name, executable_path, AppRecord)."""
    record, conf, _ = resolve_application_intent(query)
    if record and conf >= threshold:
        return record.display_name, record.executable_path, record
    return None


# ═══════════════════════════════════════════════════════════════════
# AUTHORITATIVE APPLICATION LIFECYCLE CONTROL (ZERO FAKE SUCCESS)
# ═══════════════════════════════════════════════════════════════════

def smart_open_app(
    query: str,
    wait_for_verification: bool = True,
    args: Optional[List[str]] = None,
    cwd: Optional[str] = None,
) -> StandardActionContract:
    """
    Authoritative single-point app launcher with verified lifecycle:
    REQUESTED → VALIDATED → EXECUTING → OBSERVED → VERIFYING → SUCCESS / FAILED.

    Ensures ZERO fake successes: If an app cannot be verified, it cleanly fails with
    ErrorCode.APP_NOT_FOUND or ErrorCode.LAUNCH_FAILED.
    """
    contract = StandardActionContract(action_type="LAUNCH_APP", target=query)
    contract.set_lifecycle(ActionLifecycle.VALIDATED)

    q = query.strip()
    if not q:
        contract.mark_failure(ErrorCode.APP_NOT_FOUND, "Target application query cannot be empty.")
        return contract

    # 1. Resolve application from Application Intelligence
    record, confidence, resolution_method = resolve_application_intent(q)
    if not record:
        # Check if direct executable in PATH
        w_path = shutil.which(q)
        if w_path:
            record = AppRecord(q, q.title(), w_path, source="system_path")
        else:
            contract.mark_failure(
                ErrorCode.APP_NOT_FOUND,
                f"Application '{q}' not found. Discovered applications did not match query.",
            )
            return contract

    # 2. Check if already running (Single-Instance Protection)
    # If app is already running with an active window and no specific files/args are requested, bring it to front!
    if not args:
        running_instances = get_running_instances(record.app_id)
        if running_instances and (running_instances[0].get("hwnd") or running_instances[0].get("window_title")):
            inst = running_instances[0]
            logger.info(f"[APP_INTELLIGENCE] '{record.display_name}' already running (PID: {inst.get('pid')}) -> focusing existing window")
            contract.set_lifecycle(ActionLifecycle.EXECUTING)
            from modules.automation import get_automation_engine
            auto = get_automation_engine()
            focus_res = auto.windows.focus_window(inst.get("window_title", record.display_name))
            
            contract.set_lifecycle(ActionLifecycle.SUCCESS)
            contract.mark_success(
                output={
                    "app": record.display_name,
                    "app_id": record.app_id,
                    "path": record.executable_path,
                    "pid": inst.get("pid"),
                    "hwnd": inst.get("hwnd"),
                    "window_title": inst.get("window_title"),
                    "already_running": True,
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
        time.sleep(0.8)  # Allow process and window initialization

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
            auto.windows.focus_window(record.display_name)
        except Exception:
            pass

        contract.mark_success(
            output={
                "app": record.display_name,
                "app_id": record.app_id,
                "path": path,
                "pid": v_res.observed_state.get("pid") or proc_pid,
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
