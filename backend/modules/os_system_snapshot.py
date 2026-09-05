"""
NOVA OS System Snapshot Engine — Phase 4
═══════════════════════════════════════════════════════════════════
Structured discovery of current Windows system state.

Design principles:
  • Targeted refresh — only re-scan what's needed
  • TTL-based caching — avoid redundant expensive scans
  • No continuous polling — event-driven or on-demand
  • Facts carry: source, timestamp, confidence, validity_seconds
  • Never exposes sensitive values (passwords, keys) in snapshot
  • Lazy initialization — only discovers what is asked for

Snapshot sections:
  os                — Windows version, build, arch
  runtime_versions  — Python, Node, Git, Java, Docker, PS, VS Code
  drives            — drive letters, type, free/total space
  processes         — name, pid, cpu%, mem_mb, status
  services          — name, display_name, status, start_type
  network           — adapters, IPs, DNS, gateway, connectivity
  installed_apps    — from registry + winget (cached, 1-hour TTL)
  environment       — PATH entries, critical vars (no secret values)
  developer_tools   — tool availability map
  virtualization    — Hyper-V, WSL, Docker
  ports             — listening ports + owning pid/process
  resource_usage    — CPU, RAM, disk summary
"""

from __future__ import annotations

import os
import re
import time
import json
import socket
import logging
import platform
import subprocess
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.os_snapshot")

IS_WINDOWS = platform.system() == "Windows"

# ─────────────────────────────────────────────────────────────────────
# Fact wrapper — every discovered value carries provenance
# ─────────────────────────────────────────────────────────────────────

@dataclass
class Fact:
    value: Any
    source: str
    timestamp: float = field(default_factory=time.time)
    confidence: float = 1.0
    validity_seconds: int = 300

    @property
    def is_valid(self) -> bool:
        return (time.time() - self.timestamp) < self.validity_seconds

    def to_dict(self) -> Dict[str, Any]:
        return {
            "value": self.value,
            "source": self.source,
            "timestamp": self.timestamp,
            "confidence": self.confidence,
            "valid": self.is_valid,
        }


def _fact(value: Any, source: str, confidence: float = 1.0,
          validity_seconds: int = 300) -> Fact:
    return Fact(value=value, source=source,
                confidence=confidence, validity_seconds=validity_seconds)


# ─────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────

def _run_cmd(args: List[str], timeout: int = 10) -> str:
    """Run a read-only command and return stdout. Empty string on error."""
    try:
        result = subprocess.run(
            args, capture_output=True, text=True,
            timeout=timeout, errors="replace"
        )
        return result.stdout.strip()
    except Exception:
        return ""


def _run_ps(command: str, timeout: int = 15) -> str:
    """Run a PowerShell command and return stdout."""
    from modules.os_command_engine import get_powershell_engine
    ps = get_powershell_engine()
    if not ps.available:
        return ""
    result = ps.run(command, timeout=timeout)
    return result.stdout.strip() if result.success else ""


def _safe_json_parse(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────
# Individual discovery functions (all read-only)
# ─────────────────────────────────────────────────────────────────────

def _discover_os() -> Dict[str, Any]:
    info = {
        "platform": platform.system(),
        "version": platform.version(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python_build": platform.python_build()[0],
    }
    if IS_WINDOWS:
        try:
            out = _run_ps("Get-CimInstance Win32_OperatingSystem | "
                          "Select-Object Caption,Version,BuildNumber,OSArchitecture "
                          "| ConvertTo-Json -Compress", timeout=10)
            if out:
                data = _safe_json_parse(out)
                if data:
                    info.update({
                        "caption": data.get("Caption", ""),
                        "build_number": data.get("BuildNumber", ""),
                        "os_arch": data.get("OSArchitecture", ""),
                    })
        except Exception:
            pass
    try:
        info["hostname"] = socket.gethostname()
    except Exception:
        pass
    return info


def _discover_runtime_versions() -> Dict[str, Optional[str]]:
    """Detect installed runtimes by running --version commands."""
    candidates = [
        ("python", ["python", "--version"]),
        ("python3", ["python3", "--version"]),
        ("node", ["node", "--version"]),
        ("npm", ["npm", "--version"]),
        ("git", ["git", "--version"]),
        ("java", ["java", "-version"]),
        ("docker", ["docker", "--version"]),
        ("code", ["code", "--version"]),
        ("winget", ["winget", "--version"]),
        ("pwsh", ["pwsh", "--version"]),
        ("powershell", ["powershell", "-Command", "$PSVersionTable.PSVersion.ToString()"]),
        ("pip", ["pip", "--version"]),
        ("dotnet", ["dotnet", "--version"]),
        ("go", ["go", "version"]),
        ("rust", ["rustc", "--version"]),
    ]
    versions: Dict[str, Optional[str]] = {}
    for name, args in candidates:
        try:
            result = subprocess.run(
                args, capture_output=True, text=True,
                timeout=5, errors="replace"
            )
            output = (result.stdout + result.stderr).strip()
            if output:
                # Extract version number
                m = re.search(r'(\d+\.\d+[\.\d]*)', output)
                versions[name] = m.group(1) if m else output[:40]
            else:
                versions[name] = None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            versions[name] = None
        except Exception:
            versions[name] = None
    return versions


def _discover_drives() -> List[Dict[str, Any]]:
    drives = []
    if IS_WINDOWS:
        try:
            out = _run_ps(
                "Get-PSDrive -PSProvider FileSystem | "
                "Select-Object Name,Root,Used,Free | ConvertTo-Json",
                timeout=10
            )
            if out:
                data = _safe_json_parse(out)
                if isinstance(data, list):
                    for d in data:
                        used = d.get("Used") or 0
                        free = d.get("Free") or 0
                        total = used + free
                        drives.append({
                            "name": d.get("Name", ""),
                            "root": d.get("Root", ""),
                            "used_gb": round(used / 1e9, 2) if total else 0,
                            "free_gb": round(free / 1e9, 2) if total else 0,
                            "total_gb": round(total / 1e9, 2),
                        })
                elif isinstance(data, dict):
                    drives.append(data)
        except Exception:
            pass
    if not drives:
        # Fallback for non-Windows / PS failure
        for letter in "CDEFGH":
            p = Path(f"{letter}:\\")
            if p.exists():
                try:
                    import shutil
                    total, used, free = shutil.disk_usage(str(p))
                    drives.append({
                        "name": letter,
                        "root": str(p),
                        "used_gb": round(used / 1e9, 2),
                        "free_gb": round(free / 1e9, 2),
                        "total_gb": round(total / 1e9, 2),
                    })
                except Exception:
                    drives.append({"name": letter, "root": str(p)})
    return drives


def _discover_processes(top_n: int = 30) -> List[Dict[str, Any]]:
    """Get top processes by memory usage."""
    processes = []
    try:
        import psutil
        procs = []
        for p in psutil.process_iter(
            ['pid', 'name', 'status', 'memory_info', 'cpu_percent']
        ):
            try:
                info = p.info
                mem_mb = (info.get('memory_info') and
                          info['memory_info'].rss / 1e6) or 0
                procs.append({
                    "pid": info['pid'],
                    "name": info['name'],
                    "status": info['status'],
                    "mem_mb": round(mem_mb, 1),
                    "cpu_pct": info.get('cpu_percent', 0.0),
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        procs.sort(key=lambda x: x['mem_mb'], reverse=True)
        processes = procs[:top_n]
    except ImportError:
        # Fallback: tasklist
        if IS_WINDOWS:
            out = _run_cmd(["tasklist", "/fo", "csv", "/nh"], timeout=10)
            for line in out.splitlines()[:top_n]:
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 4:
                    try:
                        mem_kb = int(parts[4].replace(',', '').replace(' K', ''))
                    except Exception:
                        mem_kb = 0
                    processes.append({
                        "name": parts[0],
                        "pid": int(parts[1]) if parts[1].isdigit() else 0,
                        "mem_mb": round(mem_kb / 1024, 1),
                    })
    return processes


def _discover_services(limit: int = 50) -> List[Dict[str, Any]]:
    services = []
    if not IS_WINDOWS:
        return services
    try:
        out = _run_ps(
            "Get-Service | Select-Object Name,DisplayName,Status,StartType "
            "| ConvertTo-Json",
            timeout=15
        )
        if out:
            data = _safe_json_parse(out)
            if isinstance(data, list):
                services = [
                    {
                        "name": s.get("Name", ""),
                        "display_name": s.get("DisplayName", ""),
                        "status": str(s.get("Status", "")),
                        "start_type": str(s.get("StartType", "")),
                    }
                    for s in data[:limit]
                ]
    except Exception:
        pass
    return services


def _discover_network() -> Dict[str, Any]:
    net: Dict[str, Any] = {
        "adapters": [],
        "dns_servers": [],
        "gateway": "",
        "connectivity": False,
    }
    # Basic connectivity
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=3)
        net["connectivity"] = True
    except OSError:
        net["connectivity"] = False

    if IS_WINDOWS:
        try:
            out = _run_ps(
                "Get-NetIPConfiguration | Select-Object InterfaceAlias,"
                "IPv4Address,DNSServer,IPv4DefaultGateway | ConvertTo-Json",
                timeout=15
            )
            if out:
                data = _safe_json_parse(out)
                if isinstance(data, dict):
                    data = [data]
                if isinstance(data, list):
                    for adapter in data:
                        entry: Dict[str, Any] = {
                            "alias": adapter.get("InterfaceAlias", ""),
                        }
                        ipv4 = adapter.get("IPv4Address")
                        if isinstance(ipv4, dict):
                            entry["ip"] = ipv4.get("IPAddress", "")
                        elif isinstance(ipv4, list) and ipv4:
                            entry["ip"] = ipv4[0].get("IPAddress", "")

                        dns = adapter.get("DNSServer")
                        if isinstance(dns, dict):
                            entry["dns"] = dns.get("ServerAddresses", [])
                        elif isinstance(dns, list):
                            entry["dns"] = [
                                d.get("ServerAddresses", []) for d in dns
                            ]

                        gw = adapter.get("IPv4DefaultGateway")
                        if isinstance(gw, dict):
                            entry["gateway"] = gw.get("NextHop", "")
                            if entry["gateway"] and not net["gateway"]:
                                net["gateway"] = entry["gateway"]
                        net["adapters"].append(entry)
        except Exception:
            pass
    return net


def _discover_environment() -> Dict[str, Any]:
    """Return PATH entries and key env vars. Never expose secret values."""
    secret_keys = {
        "API_KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD",
        "PRIVATE_KEY", "CREDENTIAL", "AUTH"
    }
    env_snapshot: Dict[str, Any] = {"path_entries": [], "vars": {}}

    path_val = os.environ.get("PATH", "")
    env_snapshot["path_entries"] = [
        e for e in path_val.split(os.pathsep) if e
    ]

    safe_keys = [
        "COMPUTERNAME", "USERNAME", "USERPROFILE", "HOMEDRIVE",
        "HOMEPATH", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
        "SYSTEMROOT", "WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)",
        "PROGRAMDATA", "COMSPEC", "OS", "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS", "NOVA_USER_DATA",
    ]
    for key in safe_keys:
        val = os.environ.get(key)
        if val:
            env_snapshot["vars"][key] = val

    return env_snapshot


def _discover_developer_tools() -> Dict[str, bool]:
    """Check presence of common developer tools."""
    tools = {}
    checks = [
        ("python", ["python", "--version"]),
        ("node", ["node", "--version"]),
        ("npm", ["npm", "--version"]),
        ("git", ["git", "--version"]),
        ("code", ["code", "--version"]),
        ("docker", ["docker", "--version"]),
        ("winget", ["winget", "--version"]),
        ("pip", ["pip", "--version"]),
        ("pwsh", ["pwsh", "--version"]),
        ("wsl", ["wsl", "--status"]),
    ]
    for name, args in checks:
        try:
            r = subprocess.run(args, capture_output=True, timeout=5)
            tools[name] = r.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired):
            tools[name] = False
        except Exception:
            tools[name] = False
    return tools


def _discover_virtualization() -> Dict[str, Any]:
    virt: Dict[str, Any] = {
        "wsl_available": False,
        "wsl_version": None,
        "wsl_distros": [],
        "docker_available": False,
        "hyper_v_enabled": False,
    }
    # WSL
    try:
        r = subprocess.run(
            ["wsl", "--list", "--verbose"],
            capture_output=True, text=True, timeout=10, errors="replace"
        )
        if r.returncode == 0 and r.stdout.strip():
            virt["wsl_available"] = True
            distros = []
            for line in r.stdout.splitlines()[1:]:
                parts = line.strip().split()
                if parts:
                    name = parts[0].lstrip("*").strip()
                    if name:
                        state = parts[1] if len(parts) > 1 else ""
                        distros.append({"name": name, "state": state})
            virt["wsl_distros"] = distros
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    except Exception:
        pass

    # WSL version
    try:
        r = subprocess.run(
            ["wsl", "--version"],
            capture_output=True, text=True, timeout=5, errors="replace"
        )
        if r.returncode == 0:
            m = re.search(r'(\d+\.\d+[\.\d]*)', r.stdout)
            if m:
                virt["wsl_version"] = m.group(1)
    except Exception:
        pass

    # Docker
    try:
        r = subprocess.run(
            ["docker", "--version"],
            capture_output=True, text=True, timeout=5
        )
        virt["docker_available"] = r.returncode == 0
    except Exception:
        pass

    # Hyper-V (Windows only)
    if IS_WINDOWS:
        out = _run_ps(
            "(Get-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V-All).State",
            timeout=15
        )
        virt["hyper_v_enabled"] = "Enabled" in out if out else False

    return virt


def _discover_listening_ports(limit: int = 50) -> List[Dict[str, Any]]:
    ports = []
    try:
        import psutil
        for conn in psutil.net_connections(kind="inet"):
            if conn.status == "LISTEN" and conn.laddr:
                entry = {
                    "port": conn.laddr.port,
                    "address": str(conn.laddr.ip),
                    "pid": conn.pid,
                    "process": "",
                }
                if conn.pid:
                    try:
                        p = psutil.Process(conn.pid)
                        entry["process"] = p.name()
                    except Exception:
                        pass
                ports.append(entry)
    except ImportError:
        if IS_WINDOWS:
            out = _run_cmd(["netstat", "-ano"], timeout=10)
            for line in out.splitlines():
                if "LISTENING" in line:
                    parts = line.split()
                    if len(parts) >= 4:
                        addr = parts[1]
                        pid = parts[-1]
                        try:
                            port = int(addr.rsplit(":", 1)[-1])
                            ports.append({
                                "port": port,
                                "address": addr.rsplit(":", 1)[0],
                                "pid": int(pid) if pid.isdigit() else None,
                                "process": "",
                            })
                        except Exception:
                            pass
    return ports[:limit]


def _discover_resource_usage() -> Dict[str, Any]:
    usage: Dict[str, Any] = {}
    try:
        import psutil
        usage["cpu_pct"] = psutil.cpu_percent(interval=0.5)
        vm = psutil.virtual_memory()
        usage["ram_total_gb"] = round(vm.total / 1e9, 2)
        usage["ram_used_gb"] = round(vm.used / 1e9, 2)
        usage["ram_pct"] = vm.percent
        disk = psutil.disk_usage("C:\\" if IS_WINDOWS else "/")
        usage["disk_c_free_gb"] = round(disk.free / 1e9, 2)
        usage["disk_c_pct"] = disk.percent
    except ImportError:
        pass
    return usage


def _discover_installed_apps(limit: int = 100) -> List[Dict[str, Any]]:
    """Discover installed apps via winget (if available) + registry."""
    apps = []
    # Try winget first
    try:
        r = subprocess.run(
            ["winget", "list", "--source", "winget"],
            capture_output=True, text=True, timeout=30, errors="replace"
        )
        if r.returncode == 0 and r.stdout:
            lines = r.stdout.splitlines()
            for line in lines[2:]:  # skip header rows
                line = line.strip()
                if not line or line.startswith("-"):
                    continue
                parts = line.split()
                if parts:
                    apps.append({
                        "name": " ".join(parts[:-2]) if len(parts) > 2 else parts[0],
                        "source": "winget",
                    })
                if len(apps) >= limit:
                    break
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    except Exception:
        pass

    # Registry fallback (top-level installed programs)
    if len(apps) < 10 and IS_WINDOWS:
        try:
            out = _run_ps(
                "Get-ItemProperty HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\* "
                "| Select-Object DisplayName,DisplayVersion,Publisher "
                "| Where-Object { $_.DisplayName } "
                "| ConvertTo-Json",
                timeout=20
            )
            if out:
                data = _safe_json_parse(out)
                if isinstance(data, list):
                    for app in data[:limit]:
                        if app.get("DisplayName"):
                            apps.append({
                                "name": app["DisplayName"],
                                "version": app.get("DisplayVersion", ""),
                                "publisher": app.get("Publisher", ""),
                                "source": "registry",
                            })
        except Exception:
            pass

    return apps[:limit]


# ─────────────────────────────────────────────────────────────────────
# Snapshot Engine
# ─────────────────────────────────────────────────────────────────────

@dataclass
class OSSystemSnapshot:
    """Complete point-in-time snapshot of OS state."""
    taken_at: float = field(default_factory=time.time)

    os: Optional[Fact] = None
    runtime_versions: Optional[Fact] = None
    drives: Optional[Fact] = None
    processes: Optional[Fact] = None
    services: Optional[Fact] = None
    network: Optional[Fact] = None
    installed_apps: Optional[Fact] = None
    environment: Optional[Fact] = None
    developer_tools: Optional[Fact] = None
    virtualization: Optional[Fact] = None
    ports: Optional[Fact] = None
    resource_usage: Optional[Fact] = None

    def to_dict(self, include_sections: Optional[List[str]] = None) -> Dict[str, Any]:
        all_sections = [
            "os", "runtime_versions", "drives", "processes", "services",
            "network", "installed_apps", "environment", "developer_tools",
            "virtualization", "ports", "resource_usage",
        ]
        sections = include_sections or all_sections
        result = {"taken_at": self.taken_at}
        for section in sections:
            fact = getattr(self, section, None)
            if fact is not None:
                result[section] = fact.to_dict()
        return result


class OSSnapshotEngine:
    """
    Targeted, TTL-aware OS state discovery engine.

    Usage:
        engine = OSSnapshotEngine()
        snap = engine.take_snapshot(["os", "runtime_versions", "processes"])
    """

    # TTL per section (seconds)
    _TTL = {
        "os": 3600,
        "runtime_versions": 600,
        "drives": 120,
        "processes": 15,
        "services": 60,
        "network": 30,
        "installed_apps": 3600,
        "environment": 300,
        "developer_tools": 600,
        "virtualization": 600,
        "ports": 15,
        "resource_usage": 10,
    }

    _DISCOVERERS = {
        "os": _discover_os,
        "runtime_versions": _discover_runtime_versions,
        "drives": _discover_drives,
        "processes": _discover_processes,
        "services": _discover_services,
        "network": _discover_network,
        "installed_apps": _discover_installed_apps,
        "environment": _discover_environment,
        "developer_tools": _discover_developer_tools,
        "virtualization": _discover_virtualization,
        "ports": _discover_listening_ports,
        "resource_usage": _discover_resource_usage,
    }

    def __init__(self):
        self._cache: Dict[str, Fact] = {}
        self._lock = threading.Lock()

    def get_section(self, section: str, force_refresh: bool = False) -> Optional[Fact]:
        """
        Get a snapshot section, using cache if still valid.
        """
        if section not in self._DISCOVERERS:
            logger.warning(f"[SNAPSHOT] Unknown section: {section}")
            return None

        with self._lock:
            cached = self._cache.get(section)
            if cached and not force_refresh and cached.is_valid:
                return cached

        # Discover (outside lock to avoid blocking other threads)
        try:
            discoverer = self._DISCOVERERS[section]
            value = discoverer()
            fact = _fact(value, source=f"snapshot:{section}",
                         validity_seconds=self._TTL.get(section, 300))
            with self._lock:
                self._cache[section] = fact
            return fact
        except Exception as exc:
            logger.error(f"[SNAPSHOT] Failed to discover '{section}': {exc}")
            return None

    def take_snapshot(
        self,
        sections: Optional[List[str]] = None,
        force_refresh: bool = False,
    ) -> OSSystemSnapshot:
        """
        Build a snapshot of the requested sections.
        Sections not requested are left as None.
        """
        all_sections = list(self._DISCOVERERS.keys())
        sections = sections or all_sections

        snap = OSSystemSnapshot()
        for section in sections:
            if section in all_sections:
                fact = self.get_section(section, force_refresh=force_refresh)
                setattr(snap, section, fact)
        return snap

    def invalidate(self, section: str) -> None:
        """Force a section to be re-discovered on next access."""
        with self._lock:
            self._cache.pop(section, None)

    def invalidate_all(self) -> None:
        with self._lock:
            self._cache.clear()

    def is_process_running(self, name_or_pid: Any) -> bool:
        """Quick check: is a process with given name or pid currently running?"""
        fact = self.get_section("processes", force_refresh=True)
        if fact and fact.value:
            procs = fact.value
            if isinstance(name_or_pid, int):
                if any(p.get("pid") == name_or_pid for p in procs):
                    return True
            else:
                name_lower = str(name_or_pid).lower()
                if any(name_lower in (p.get("name") or "").lower() for p in procs):
                    return True

        # Comprehensive fallback (process might be outside top N)
        try:
            import psutil
            if isinstance(name_or_pid, int):
                return psutil.pid_exists(name_or_pid)
            target = str(name_or_pid).lower()
            for p in psutil.process_iter(['name', 'pid']):
                try:
                    pname = (p.info.get('name') or '').lower()
                    if target in pname:
                        return True
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            return False
        except ImportError:
            pass

        if IS_WINDOWS:
            try:
                target_str = str(name_or_pid)
                filter_arg = f"PID eq {target_str}" if isinstance(name_or_pid, int) else f"IMAGENAME eq {target_str}*"
                out = _run_cmd(["tasklist", "/fi", filter_arg, "/nh"], timeout=5)
                return bool(out and "No tasks are running" not in out and "INFO:" not in out)
            except Exception:
                pass
        return False

    def is_port_listening(self, port: int) -> Optional[Dict[str, Any]]:
        """Check if a port is listening. Returns port info dict or None."""
        fact = self.get_section("ports", force_refresh=True)
        if not fact or not fact.value:
            return None
        for entry in fact.value:
            if entry.get("port") == port:
                return entry
        return None

    def get_runtime_version(self, runtime: str) -> Optional[str]:
        """Get version string for a runtime tool (e.g. 'node', 'python')."""
        fact = self.get_section("runtime_versions")
        if not fact or not fact.value:
            return None
        return fact.value.get(runtime)


# ─────────────────────────────────────────────────────────────────────
# Singleton
# ─────────────────────────────────────────────────────────────────────

_engine: Optional[OSSnapshotEngine] = None
_engine_lock = threading.Lock()


def get_snapshot_engine() -> OSSnapshotEngine:
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = OSSnapshotEngine()
    return _engine
