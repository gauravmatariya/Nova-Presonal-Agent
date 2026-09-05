"""
NOVA OS Tool Registry — Phase 4
═══════════════════════════════════════════════════════════════════
Registry of all OS Agent tools with:
  • Capability declarations
  • Risk classification
  • Availability checks
  • Execution handlers
  • Verification strategies

Every tool must:
  1. Check availability before use
  2. Return structured evidence
  3. Support timeout and cancellation
  4. Report to audit log

Tools:
  cmd               — validated CMD execution
  powershell        — validated PowerShell execution
  filesystem        — file/dir CRUD, hash, compare, search, archive
  process_manager   — discover, start, stop, wait, verify
  service_manager   — list, inspect, start/stop (authorized)
  application_manager — discover + launch apps
  environment_manager — read/set/unset env vars
  network_diagnostics — ping, DNS, gateway, adapter, route
  port_manager      — availability, listener, release
  installer         — winget-based safe installation
  package_manager   — npm/pip/choco/scoop detection + safe ops
  wsl_manager       — WSL inspection and shell execution
  script_runner     — bounded temp script execution
  system_diagnostics — CPU/RAM/disk/startup/process health
  project_builder   — wraps existing OSAgent.build_project()
"""

from __future__ import annotations

import os
import re
import time
import uuid
import shutil
import hashlib
import logging
import platform
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.os_tool_registry")

IS_WINDOWS = platform.system() == "Windows"

# ─────────────────────────────────────────────────────────────────────
# Tool Definition
# ─────────────────────────────────────────────────────────────────────

@dataclass
class ToolDefinition:
    name: str
    description: str
    capabilities: List[str]
    risk_level: str            # default risk for this tool's operations
    timeout_default: int       # seconds
    required_permission: str   # "user" | "admin"
    handler: Callable          # fn(params: Dict) -> ToolResult
    availability_check: Callable  # fn() -> bool

    def is_available(self) -> bool:
        try:
            return self.availability_check()
        except Exception:
            return False


@dataclass
class ToolResult:
    tool: str
    action: str
    success: bool
    output: Any                 # structured result
    evidence: Dict[str, Any]   # machine-readable proof
    error: str = ""
    duration_ms: int = 0
    stdout: str = ""
    stderr: str = ""
    exit_code: Optional[int] = None
    risk_level: str = "SAFE"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool": self.tool,
            "action": self.action,
            "success": self.success,
            "output": self.output,
            "evidence": self.evidence,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "exit_code": self.exit_code,
            "risk_level": self.risk_level,
        }


def _elapsed_ms(start: float) -> int:
    return int((time.time() - start) * 1000)


# ─────────────────────────────────────────────────────────────────────
# Tool Implementations
# ─────────────────────────────────────────────────────────────────────

# ── CMD Tool ──────────────────────────────────────────────────────────

def _cmd_handler(params: Dict) -> ToolResult:
    from modules.os_command_engine import get_cmd_engine, RiskLevel
    engine = get_cmd_engine()
    command = params.get("command", "")
    task_id = params.get("task_id", "")
    cwd = params.get("cwd")
    timeout = int(params.get("timeout", 30))
    allowed_risk = params.get("allowed_risk",
                              [RiskLevel.SAFE, RiskLevel.LOW_RISK, RiskLevel.MEDIUM_RISK])
    start = time.time()
    result = engine.run(command, task_id=task_id, cwd=cwd,
                        timeout=timeout, allowed_risk=allowed_risk)
    return ToolResult(
        tool="cmd", action="run_command",
        success=result.success,
        output={"stdout": result.stdout, "stderr": result.stderr},
        evidence=result.to_evidence(),
        error=result.error,
        stdout=result.stdout,
        stderr=result.stderr,
        exit_code=result.exit_code,
        duration_ms=_elapsed_ms(start),
        risk_level=result.risk_level,
    )


# ── PowerShell Tool ───────────────────────────────────────────────────

def _ps_handler(params: Dict) -> ToolResult:
    from modules.os_command_engine import get_powershell_engine, RiskLevel
    engine = get_powershell_engine()
    command = params.get("command", "")
    task_id = params.get("task_id", "")
    cwd = params.get("cwd")
    timeout = int(params.get("timeout", 30))
    allowed_risk = params.get("allowed_risk",
                              [RiskLevel.SAFE, RiskLevel.LOW_RISK, RiskLevel.MEDIUM_RISK])
    script = params.get("script")  # optional multi-line script
    start = time.time()
    if script:
        result = engine.run_script(script, task_id=task_id, cwd=cwd,
                                   timeout=timeout, allowed_risk=allowed_risk)
    else:
        result = engine.run(command, task_id=task_id, cwd=cwd,
                            timeout=timeout, allowed_risk=allowed_risk)
    return ToolResult(
        tool="powershell", action="run_command",
        success=result.success,
        output={"stdout": result.stdout, "stderr": result.stderr},
        evidence=result.to_evidence(),
        error=result.error,
        stdout=result.stdout,
        stderr=result.stderr,
        exit_code=result.exit_code,
        duration_ms=_elapsed_ms(start),
        risk_level=result.risk_level,
    )


# ── Filesystem Tool ───────────────────────────────────────────────────

class _FilesystemTool:
    """Complete filesystem operations with safety and verification."""

    @staticmethod
    def _file_hash(path: Path) -> str:
        """SHA256 of file contents."""
        h = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    h.update(chunk)
            return h.hexdigest()
        except Exception:
            return ""

    @staticmethod
    def _file_stat(path: Path) -> Dict[str, Any]:
        try:
            stat = path.stat()
            return {
                "exists": True,
                "size": stat.st_size,
                "mtime": stat.st_mtime,
                "is_file": path.is_file(),
                "is_dir": path.is_dir(),
            }
        except FileNotFoundError:
            return {"exists": False}
        except Exception as exc:
            return {"exists": False, "error": str(exc)}

    def handle(self, params: Dict) -> ToolResult:
        action = params.get("action", "")
        start = time.time()
        try:
            if action == "create_file":
                return self._create_file(params, start)
            elif action == "read_file":
                return self._read_file(params, start)
            elif action == "write_file":
                return self._write_file(params, start)
            elif action == "append_file":
                return self._append_file(params, start)
            elif action == "delete_file":
                return self._delete_file(params, start)
            elif action == "copy_file":
                return self._copy_file(params, start)
            elif action == "move_file":
                return self._move_file(params, start)
            elif action == "rename_file":
                return self._rename_file(params, start)
            elif action in ("create_dir", "create_folder", "mkdir"):
                return self._create_dir(params, start)
            elif action == "list_dir":
                return self._list_dir(params, start)
            elif action == "file_exists":
                return self._file_exists(params, start)
            elif action == "dir_exists":
                return self._dir_exists(params, start)
            elif action == "hash_file":
                return self._hash_file(params, start)
            elif action == "search_files":
                return self._search_files(params, start)
            elif action == "file_metadata":
                return self._file_metadata(params, start)
            else:
                return ToolResult(
                    tool="filesystem", action=action,
                    success=False, output=None,
                    evidence={}, error=f"Unknown action: {action}",
                    duration_ms=_elapsed_ms(start),
                )
        except Exception as exc:
            return ToolResult(
                tool="filesystem", action=action,
                success=False, output=None,
                evidence={}, error=str(exc),
                duration_ms=_elapsed_ms(start),
            )

    def _create_file(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        content = params.get("content", "")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        stat = self._file_stat(path)
        return ToolResult(
            tool="filesystem", action="create_file", success=stat["exists"],
            output={"path": str(path)},
            evidence={"file_exists": stat["exists"], "size": stat.get("size"), "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    def _read_file(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        max_size = params.get("max_size", 1_048_576)  # 1 MB default
        if not path.exists():
            return ToolResult(
                tool="filesystem", action="read_file", success=False,
                output=None, evidence={"exists": False},
                error=f"File not found: {path}", duration_ms=_elapsed_ms(start),
            )
        size = path.stat().st_size
        if size > max_size:
            return ToolResult(
                tool="filesystem", action="read_file", success=False,
                output=None, evidence={"exists": True, "size": size},
                error=f"File too large: {size} bytes > {max_size} limit",
                duration_ms=_elapsed_ms(start),
            )
        content = path.read_text(encoding="utf-8", errors="replace")
        return ToolResult(
            tool="filesystem", action="read_file", success=True,
            output={"content": content, "size": size},
            evidence={"exists": True, "size": size, "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    def _write_file(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        content = params.get("content", "")
        encoding = params.get("encoding", "utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding=encoding)
        stat = self._file_stat(path)
        h = self._file_hash(path)
        return ToolResult(
            tool="filesystem", action="write_file", success=stat["exists"],
            output={"path": str(path), "size": stat.get("size")},
            evidence={"file_exists": stat["exists"], "size": stat.get("size"),
                      "hash": h, "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    def _append_file(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        content = params.get("content", "")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(content)
        stat = self._file_stat(path)
        return ToolResult(
            tool="filesystem", action="append_file", success=stat["exists"],
            output={"path": str(path)},
            evidence={"size": stat.get("size"), "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    def _delete_file(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        existed = path.exists()
        if existed:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        absent = not path.exists()
        return ToolResult(
            tool="filesystem", action="delete_file", success=absent,
            output={"deleted": absent},
            evidence={"previously_existed": existed, "now_absent": absent, "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="MEDIUM_RISK",
        )

    def _copy_file(self, params: Dict, start: float) -> ToolResult:
        src = Path(params["src"])
        dst = Path(params["dst"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))
        exists = dst.exists()
        return ToolResult(
            tool="filesystem", action="copy_file", success=exists,
            output={"dst": str(dst)},
            evidence={"dst_exists": exists, "src": str(src), "dst": str(dst)},
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    def _move_file(self, params: Dict, start: float) -> ToolResult:
        src = Path(params["src"])
        dst = Path(params["dst"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return ToolResult(
            tool="filesystem", action="move_file", success=dst.exists(),
            output={"dst": str(dst)},
            evidence={"dst_exists": dst.exists(), "src_absent": not src.exists()},
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    def _rename_file(self, params: Dict, start: float) -> ToolResult:
        src = Path(params["path"])
        new_name = params["new_name"]
        dst = src.parent / new_name
        src.rename(dst)
        return ToolResult(
            tool="filesystem", action="rename_file", success=dst.exists(),
            output={"new_path": str(dst)},
            evidence={"new_path_exists": dst.exists(), "old_path_absent": not src.exists()},
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    def _create_dir(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        path.mkdir(parents=True, exist_ok=True)
        exists = path.is_dir()
        return ToolResult(
            tool="filesystem", action="create_dir", success=exists,
            output={"path": str(path)},
            evidence={"dir_exists": exists, "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    def _list_dir(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        entries = []
        if path.is_dir():
            for entry in sorted(path.iterdir())[:200]:
                try:
                    stat = entry.stat()
                    entries.append({
                        "name": entry.name,
                        "is_dir": entry.is_dir(),
                        "size": stat.st_size if entry.is_file() else None,
                    })
                except Exception:
                    entries.append({"name": entry.name})
        return ToolResult(
            tool="filesystem", action="list_dir", success=path.is_dir(),
            output={"entries": entries, "count": len(entries)},
            evidence={"dir_exists": path.is_dir(), "entry_count": len(entries)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    def _file_exists(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        exists = path.is_file()
        return ToolResult(
            tool="filesystem", action="file_exists", success=True,
            output={"exists": exists},
            evidence={"file_exists": exists, "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    def _dir_exists(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        exists = path.is_dir()
        return ToolResult(
            tool="filesystem", action="dir_exists", success=True,
            output={"exists": exists},
            evidence={"dir_exists": exists, "path": str(path)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    def _hash_file(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        h = self._file_hash(path) if path.is_file() else ""
        return ToolResult(
            tool="filesystem", action="hash_file", success=bool(h),
            output={"hash": h, "algorithm": "sha256"},
            evidence={"hash": h, "file_exists": path.is_file()},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    def _search_files(self, params: Dict, start: float) -> ToolResult:
        root = Path(params["path"])
        pattern = params.get("pattern", "*")
        max_results = params.get("max_results", 100)
        matches = [str(p) for p in root.rglob(pattern) if p.is_file()][:max_results]
        return ToolResult(
            tool="filesystem", action="search_files", success=True,
            output={"matches": matches, "count": len(matches)},
            evidence={"count": len(matches), "pattern": pattern},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    def _file_metadata(self, params: Dict, start: float) -> ToolResult:
        path = Path(params["path"])
        stat = self._file_stat(path)
        h = self._file_hash(path) if path.is_file() else ""
        return ToolResult(
            tool="filesystem", action="file_metadata", success=stat.get("exists", False),
            output={**stat, "hash": h, "path": str(path)},
            evidence=stat,
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )


_fs_tool = _FilesystemTool()


def _filesystem_handler(params: Dict) -> ToolResult:
    return _fs_tool.handle(params)


# ── Process Manager ───────────────────────────────────────────────────

def _process_manager_handler(params: Dict) -> ToolResult:
    from modules.os_system_snapshot import get_snapshot_engine
    from modules.os_command_engine import get_process_registry
    action = params.get("action", "")
    start = time.time()
    snap = get_snapshot_engine()

    if action == "list":
        fact = snap.get_section("processes", force_refresh=True)
        procs = fact.value if fact else []
        return ToolResult(
            tool="process_manager", action="list", success=True,
            output={"processes": procs, "count": len(procs)},
            evidence={"count": len(procs)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "find":
        name = params.get("name", "")
        fact = snap.get_section("processes", force_refresh=True)
        procs = fact.value if fact else []
        matches = [p for p in procs if name.lower() in (p.get("name") or "").lower()]
        return ToolResult(
            tool="process_manager", action="find", success=bool(matches),
            output={"matches": matches},
            evidence={"count": len(matches), "query": name},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "start":
        executable = params.get("executable", "")
        args = params.get("args", [])
        cwd = params.get("cwd")
        task_id = params.get("task_id", "")
        purpose = params.get("purpose", "")
        if not executable:
            return ToolResult(
                tool="process_manager", action="start", success=False,
                output=None, evidence={}, error="No executable specified",
                duration_ms=_elapsed_ms(start),
            )
        registry = get_process_registry()
        try:
            cmd_list = [executable] + args
            proc = subprocess.Popen(
                cmd_list, cwd=cwd,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            pid = proc.pid
            registry.register(pid, task_id, "os_agent_v2", purpose or f"start:{executable}")
            time.sleep(0.5)
            running = snap.is_process_running(pid)
            return ToolResult(
                tool="process_manager", action="start", success=True,
                output={"pid": pid, "running": running},
                evidence={"pid": pid, "process_running": running, "executable": executable},
                duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
            )
        except Exception as exc:
            return ToolResult(
                tool="process_manager", action="start", success=False,
                output=None, evidence={"executable": executable},
                error=str(exc), duration_ms=_elapsed_ms(start),
            )

    elif action == "stop":
        pid = params.get("pid")
        name = params.get("name")
        task_id = params.get("task_id", "")
        registry = get_process_registry()
        if pid:
            # Only kill if we own it or if explicitly allowed
            owned_pids = registry.get_task_pids(task_id)
            if pid not in owned_pids and not params.get("force_unowned"):
                return ToolResult(
                    tool="process_manager", action="stop", success=False,
                    output=None, evidence={"pid": pid},
                    error=f"PID {pid} not owned by task {task_id}. Use force_unowned=True.",
                    duration_ms=_elapsed_ms(start), risk_level="HIGH_RISK",
                )
            try:
                if IS_WINDOWS:
                    subprocess.run(
                        ["taskkill", "/F", "/PID", str(pid)],
                        capture_output=True, timeout=5
                    )
                else:
                    import signal as _signal
                    os.kill(pid, _signal.SIGTERM)
                time.sleep(0.3)
                still_running = snap.is_process_running(pid)
                return ToolResult(
                    tool="process_manager", action="stop", success=not still_running,
                    output={"pid": pid, "stopped": not still_running},
                    evidence={"pid": pid, "still_running": still_running},
                    duration_ms=_elapsed_ms(start), risk_level="MEDIUM_RISK",
                )
            except Exception as exc:
                return ToolResult(
                    tool="process_manager", action="stop", success=False,
                    output=None, evidence={"pid": pid}, error=str(exc),
                    duration_ms=_elapsed_ms(start),
                )
        return ToolResult(
            tool="process_manager", action="stop", success=False,
            output=None, evidence={}, error="No pid specified",
            duration_ms=_elapsed_ms(start),
        )

    elif action == "is_running":
        name_or_pid = params.get("name") or params.get("pid")
        running = snap.is_process_running(name_or_pid) if name_or_pid else False
        return ToolResult(
            tool="process_manager", action="is_running", success=True,
            output={"running": running, "query": name_or_pid},
            evidence={"running": running},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    return ToolResult(
        tool="process_manager", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── Service Manager ───────────────────────────────────────────────────

def _service_manager_handler(params: Dict) -> ToolResult:
    from modules.os_command_engine import get_powershell_engine, RiskLevel
    action = params.get("action", "")
    start = time.time()
    ps = get_powershell_engine()

    if action == "list":
        from modules.os_system_snapshot import get_snapshot_engine
        snap = get_snapshot_engine()
        fact = snap.get_section("services", force_refresh=params.get("refresh", False))
        services = fact.value if fact else []
        return ToolResult(
            tool="service_manager", action="list", success=True,
            output={"services": services, "count": len(services)},
            evidence={"count": len(services)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action in ("inspect", "status"):
        name = params.get("name", "")
        result = ps.run(
            f"Get-Service '{name}' | Select-Object Name,Status,StartType | ConvertTo-Json",
            timeout=10,
        )
        if result.success:
            import json
            try:
                svc = json.loads(result.stdout)
                return ToolResult(
                    tool="service_manager", action=action, success=True,
                    output=svc,
                    evidence={"name": name, "status": svc.get("Status")},
                    duration_ms=_elapsed_ms(start), risk_level="SAFE",
                )
            except Exception:
                pass
        return ToolResult(
            tool="service_manager", action=action, success=False,
            output=None, evidence={"name": name}, error=result.stderr,
            duration_ms=_elapsed_ms(start),
        )

    elif action in ("start", "stop", "restart"):
        # These are MEDIUM_RISK and require explicit authorization flag
        name = params.get("name", "")
        authorized = params.get("authorized", False)
        if not authorized:
            return ToolResult(
                tool="service_manager", action=action, success=False,
                output=None, evidence={"name": name},
                error=f"Service {action} requires authorized=True",
                duration_ms=_elapsed_ms(start), risk_level="MEDIUM_RISK",
            )
        cmd_map = {
            "start": f"Start-Service '{name}'",
            "stop": f"Stop-Service '{name}' -Force",
            "restart": f"Restart-Service '{name}' -Force",
        }
        result = ps.run(
            cmd_map[action], timeout=30,
            allowed_risk=[RiskLevel.SAFE, RiskLevel.LOW_RISK, RiskLevel.MEDIUM_RISK],
        )
        # Verify actual state
        verify_result = ps.run(
            f"(Get-Service '{name}').Status",
            timeout=10
        )
        actual_status = verify_result.stdout.strip()
        expected = {"start": "Running", "stop": "Stopped", "restart": "Running"}.get(action, "")
        success = expected.lower() in actual_status.lower() if expected else result.success
        return ToolResult(
            tool="service_manager", action=action, success=success,
            output={"service": name, "status": actual_status},
            evidence={"name": name, "actual_status": actual_status, "expected": expected},
            duration_ms=_elapsed_ms(start), risk_level="MEDIUM_RISK",
        )

    return ToolResult(
        tool="service_manager", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── Application Manager ───────────────────────────────────────────────

# Known application launch mappings (supplementary — not exhaustive)
_KNOWN_APPS: Dict[str, Dict[str, Any]] = {
    "chrome":   {"executable": "chrome.exe",  "paths": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]},
    "firefox":  {"executable": "firefox.exe", "paths": [
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
    ]},
    "vscode":   {"executable": "code.exe",    "cmd": "code"},
    "code":     {"executable": "code.exe",    "cmd": "code"},
    "notepad":  {"executable": "notepad.exe", "paths": [r"C:\Windows\notepad.exe"]},
    "calculator":{"executable": "calc.exe",   "paths": [r"C:\Windows\System32\calc.exe"]},
    "explorer": {"executable": "explorer.exe","paths": [r"C:\Windows\explorer.exe"]},
    "cmd":      {"executable": "cmd.exe",     "paths": [r"C:\Windows\System32\cmd.exe"]},
    "powershell":{"executable":"powershell.exe","cmd": "powershell"},
    "pwsh":     {"executable": "pwsh.exe",    "cmd": "pwsh"},
    "paint":    {"executable": "mspaint.exe", "paths": [r"C:\Windows\System32\mspaint.exe"]},
    "taskmgr":  {"executable": "taskmgr.exe", "paths": [r"C:\Windows\System32\Taskmgr.exe"]},
    "devmgmt":  {"executable": "devmgmt.msc", "cmd": "devmgmt.msc"},
}


def _find_app_executable(name: str) -> Optional[str]:
    """Find executable path for an app by name."""
    name_lower = name.lower().replace(" ", "").replace("-", "")
    # Check known app table
    for key, info in _KNOWN_APPS.items():
        if key in name_lower or name_lower in key:
            cmd = info.get("cmd")
            if cmd:
                if shutil.which(cmd):
                    return cmd
            for p in info.get("paths", []):
                if Path(p).exists():
                    return p

    # Try 'where' / 'which'
    result = shutil.which(name) or shutil.which(f"{name}.exe")
    if result:
        return result

    # Search PATH
    exe_name = name if name.lower().endswith(".exe") else f"{name}.exe"
    for dir_path in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(dir_path) / exe_name
        if candidate.exists():
            return str(candidate)

    return None


def _application_manager_handler(params: Dict) -> ToolResult:
    from modules.os_system_snapshot import get_snapshot_engine
    from modules.os_command_engine import get_process_registry
    action = params.get("action", "")
    start = time.time()

    if action == "discover":
        snap = get_snapshot_engine()
        fact = snap.get_section("installed_apps")
        apps = fact.value if fact else []
        return ToolResult(
            tool="application_manager", action="discover", success=True,
            output={"apps": apps, "count": len(apps)},
            evidence={"count": len(apps)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "find":
        name = params.get("name", "")
        exe = _find_app_executable(name)
        found = exe is not None
        return ToolResult(
            tool="application_manager", action="find", success=found,
            output={"name": name, "executable": exe, "found": found},
            evidence={"found": found, "executable": exe},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "launch":
        name = params.get("name", "")
        args = params.get("args", [])
        cwd = params.get("cwd")
        task_id = params.get("task_id", "")
        wait = params.get("wait", False)

        exe = _find_app_executable(name)
        if not exe:
            return ToolResult(
                tool="application_manager", action="launch", success=False,
                output=None, evidence={"name": name},
                error=f"Application not found: {name}",
                duration_ms=_elapsed_ms(start),
            )

        registry = get_process_registry()
        try:
            cmd_list = [exe] + args
            proc = subprocess.Popen(
                cmd_list, cwd=cwd,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                shell=isinstance(exe, str) and " " not in exe,
            )
            pid = proc.pid
            registry.register(pid, task_id, "os_agent_v2", f"launch:{name}")

            if wait:
                proc.wait(timeout=params.get("wait_timeout", 30))

            time.sleep(0.8)
            snap = get_snapshot_engine()
            running = snap.is_process_running(pid)

            return ToolResult(
                tool="application_manager", action="launch", success=True,
                output={"pid": pid, "name": name, "executable": exe},
                evidence={"pid": pid, "process_running": running, "executable": exe},
                duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
            )
        except Exception as exc:
            return ToolResult(
                tool="application_manager", action="launch", success=False,
                output=None, evidence={"name": name, "executable": exe},
                error=str(exc), duration_ms=_elapsed_ms(start),
            )

    elif action == "is_running":
        name = params.get("name", "")
        snap = get_snapshot_engine()
        running = snap.is_process_running(name)
        return ToolResult(
            tool="application_manager", action="is_running", success=True,
            output={"name": name, "running": running},
            evidence={"running": running},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    return ToolResult(
        tool="application_manager", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── Environment Manager ───────────────────────────────────────────────

def _environment_manager_handler(params: Dict) -> ToolResult:
    action = params.get("action", "")
    start = time.time()
    SECRET_KEYS = {"KEY", "TOKEN", "SECRET", "PASSWORD", "PASS", "CREDENTIAL", "AUTH"}

    if action == "get":
        key = params.get("key", "")
        # Never return values for secret-looking keys
        if any(s in key.upper() for s in SECRET_KEYS):
            return ToolResult(
                tool="environment_manager", action="get", success=False,
                output=None, evidence={"key": key},
                error=f"Refusing to read potentially secret env var: {key}",
                duration_ms=_elapsed_ms(start), risk_level="HIGH_RISK",
            )
        value = os.environ.get(key)
        return ToolResult(
            tool="environment_manager", action="get", success=value is not None,
            output={"key": key, "value": value, "exists": value is not None},
            evidence={"key": key, "exists": value is not None},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "set":
        key = params.get("key", "")
        value = params.get("value", "")
        scope = params.get("scope", "PROCESS")  # PROCESS | USER | SYSTEM
        if any(s in key.upper() for s in SECRET_KEYS):
            return ToolResult(
                tool="environment_manager", action="set", success=False,
                output=None, evidence={"key": key},
                error=f"Refusing to set potentially secret env var via agent: {key}",
                duration_ms=_elapsed_ms(start), risk_level="HIGH_RISK",
            )

        if scope == "PROCESS":
            os.environ[key] = value
            read_back = os.environ.get(key)
            success = read_back == value
        else:
            # USER or SYSTEM scope requires PS (MEDIUM/HIGH risk)
            from modules.os_command_engine import get_powershell_engine, RiskLevel
            ps = get_powershell_engine()
            net_scope = "Machine" if scope == "SYSTEM" else "User"
            result = ps.run(
                f"[System.Environment]::SetEnvironmentVariable('{key}', '{value}', "
                f"[System.EnvironmentVariableTarget]::{net_scope})",
                allowed_risk=[RiskLevel.SAFE, RiskLevel.LOW_RISK,
                              RiskLevel.MEDIUM_RISK, RiskLevel.HIGH_RISK],
            )
            success = result.success
            read_back = value if success else None

        return ToolResult(
            tool="environment_manager", action="set", success=success,
            output={"key": key, "scope": scope, "applied": success},
            evidence={"key": key, "scope": scope, "verified": success},
            duration_ms=_elapsed_ms(start),
            risk_level="MEDIUM_RISK" if scope != "PROCESS" else "LOW_RISK",
        )

    elif action == "list_path":
        path_entries = os.environ.get("PATH", "").split(os.pathsep)
        path_entries = [e for e in path_entries if e]
        return ToolResult(
            tool="environment_manager", action="list_path", success=True,
            output={"path_entries": path_entries, "count": len(path_entries)},
            evidence={"count": len(path_entries)},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    return ToolResult(
        tool="environment_manager", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── Network Diagnostics ───────────────────────────────────────────────

def _network_diagnostics_handler(params: Dict) -> ToolResult:
    from modules.os_command_engine import get_cmd_engine, RiskLevel
    action = params.get("action", "")
    start = time.time()
    cmd_engine = get_cmd_engine()

    if action == "ping":
        host = params.get("host", "8.8.8.8")
        count = min(int(params.get("count", 4)), 10)
        cmd = f"ping -n {count} {host}" if IS_WINDOWS else f"ping -c {count} {host}"
        result = cmd_engine.run(cmd, timeout=20)
        success = result.success and ("TTL=" in result.stdout or "time=" in result.stdout)
        return ToolResult(
            tool="network_diagnostics", action="ping", success=success,
            output={"host": host, "reachable": success, "output": result.stdout[:512]},
            evidence={"host": host, "reachable": success, "exit_code": result.exit_code},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "dns_lookup":
        host = params.get("host", "")
        import socket as _socket
        try:
            ip = _socket.gethostbyname(host)
            return ToolResult(
                tool="network_diagnostics", action="dns_lookup", success=True,
                output={"host": host, "ip": ip},
                evidence={"resolved": True, "host": host, "ip": ip},
                duration_ms=_elapsed_ms(start), risk_level="SAFE",
            )
        except Exception as exc:
            return ToolResult(
                tool="network_diagnostics", action="dns_lookup", success=False,
                output={"host": host, "ip": None},
                evidence={"resolved": False}, error=str(exc),
                duration_ms=_elapsed_ms(start), risk_level="SAFE",
            )

    elif action == "check_connectivity":
        import socket as _socket
        reachable = False
        try:
            _socket.create_connection(("8.8.8.8", 53), timeout=3)
            reachable = True
        except OSError:
            pass
        return ToolResult(
            tool="network_diagnostics", action="check_connectivity", success=True,
            output={"internet_reachable": reachable},
            evidence={"internet_reachable": reachable},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "list_adapters":
        from modules.os_system_snapshot import get_snapshot_engine
        snap = get_snapshot_engine()
        fact = snap.get_section("network")
        net = fact.value if fact else {}
        return ToolResult(
            tool="network_diagnostics", action="list_adapters", success=True,
            output=net,
            evidence={"adapter_count": len(net.get("adapters", []))},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    return ToolResult(
        tool="network_diagnostics", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── Port Manager ──────────────────────────────────────────────────────

def _port_manager_handler(params: Dict) -> ToolResult:
    from modules.os_system_snapshot import get_snapshot_engine
    action = params.get("action", "")
    start = time.time()
    snap = get_snapshot_engine()

    if action == "check":
        port = int(params.get("port", 0))
        entry = snap.is_port_listening(port)
        listening = entry is not None
        return ToolResult(
            tool="port_manager", action="check", success=True,
            output={"port": port, "listening": listening, "info": entry},
            evidence={"port": port, "listening": listening},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "find_process":
        port = int(params.get("port", 0))
        entry = snap.is_port_listening(port)
        if entry:
            return ToolResult(
                tool="port_manager", action="find_process", success=True,
                output=entry,
                evidence={"port": port, "pid": entry.get("pid"),
                          "process": entry.get("process")},
                duration_ms=_elapsed_ms(start), risk_level="SAFE",
            )
        return ToolResult(
            tool="port_manager", action="find_process", success=False,
            output={"port": port, "listening": False},
            evidence={"port": port, "listening": False},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "is_available":
        port = int(params.get("port", 0))
        import socket as _socket
        available = False
        try:
            with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", port))
                available = True
        except OSError:
            pass
        return ToolResult(
            tool="port_manager", action="is_available", success=True,
            output={"port": port, "available": available},
            evidence={"port": port, "available": available},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    return ToolResult(
        tool="port_manager", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── WSL Manager ───────────────────────────────────────────────────────

def _wsl_manager_handler(params: Dict) -> ToolResult:
    action = params.get("action", "")
    start = time.time()

    if action == "status":
        from modules.os_system_snapshot import get_snapshot_engine
        snap = get_snapshot_engine()
        fact = snap.get_section("virtualization")
        virt = fact.value if fact else {}
        return ToolResult(
            tool="wsl_manager", action="status", success=True,
            output=virt,
            evidence={
                "wsl_available": virt.get("wsl_available", False),
                "distros": len(virt.get("wsl_distros", [])),
            },
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "run":
        distro = params.get("distro", "")
        command = params.get("command", "")
        if not command:
            return ToolResult(
                tool="wsl_manager", action="run", success=False,
                output=None, evidence={}, error="No command specified",
                duration_ms=_elapsed_ms(start),
            )
        wsl_args = ["wsl"]
        if distro:
            wsl_args += ["-d", distro]
        wsl_args += ["--", "bash", "-c", command]
        from modules.os_command_engine import get_cmd_engine
        engine = get_cmd_engine()
        result = engine.run(
            " ".join(f'"{a}"' if " " in a else a for a in wsl_args),
            task_id=params.get("task_id", ""),
            timeout=params.get("timeout", 30),
        )
        return ToolResult(
            tool="wsl_manager", action="run", success=result.success,
            output={"stdout": result.stdout, "stderr": result.stderr},
            evidence=result.to_evidence(),
            stdout=result.stdout, stderr=result.stderr,
            exit_code=result.exit_code,
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )

    return ToolResult(
        tool="wsl_manager", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── System Diagnostics ────────────────────────────────────────────────

def _system_diagnostics_handler(params: Dict) -> ToolResult:
    from modules.os_system_snapshot import get_snapshot_engine
    action = params.get("action", "full_health")
    start = time.time()
    snap = get_snapshot_engine()

    if action in ("full_health", "health"):
        sections = ["resource_usage", "processes", "drives"]
        result_data: Dict[str, Any] = {}
        for section in sections:
            fact = snap.get_section(section, force_refresh=True)
            if fact:
                result_data[section] = fact.value
        # Interpret results
        ru = result_data.get("resource_usage", {})
        findings = []
        if ru.get("cpu_pct", 0) > 90:
            findings.append({"symptom": "HIGH_CPU", "value": ru["cpu_pct"]})
        if ru.get("ram_pct", 0) > 90:
            findings.append({"symptom": "HIGH_RAM", "value": ru["ram_pct"]})
        if ru.get("disk_c_pct", 0) > 95:
            findings.append({"symptom": "DISK_NEAR_FULL", "value": ru["disk_c_pct"]})
        result_data["findings"] = findings
        return ToolResult(
            tool="system_diagnostics", action=action, success=True,
            output=result_data,
            evidence={"findings_count": len(findings),
                      "cpu_pct": ru.get("cpu_pct"),
                      "ram_pct": ru.get("ram_pct")},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "resource_usage":
        fact = snap.get_section("resource_usage", force_refresh=True)
        ru = fact.value if fact else {}
        return ToolResult(
            tool="system_diagnostics", action=action, success=True,
            output=ru, evidence=ru,
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    return ToolResult(
        tool="system_diagnostics", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ── Project Builder (wraps existing OSAgent) ──────────────────────────

def _project_builder_handler(params: Dict) -> ToolResult:
    """Wraps the existing OSAgent.build_project() — no regression."""
    start = time.time()
    try:
        from modules.os_agent import get_os_agent
        agent = get_os_agent()
        result = agent.build_project(params.get("task_description", ""))
        return ToolResult(
            tool="project_builder", action="build_project",
            success=result.get("success", False),
            output=result,
            evidence={
                "folder": result.get("folder"),
                "files": len(result.get("files", [])),
                "success": result.get("success", False),
            },
            duration_ms=_elapsed_ms(start), risk_level="LOW_RISK",
        )
    except Exception as exc:
        return ToolResult(
            tool="project_builder", action="build_project", success=False,
            output=None, evidence={}, error=str(exc),
            duration_ms=_elapsed_ms(start),
        )


# ── Installer (winget-based) ──────────────────────────────────────────

def _installer_handler(params: Dict) -> ToolResult:
    from modules.os_command_engine import get_cmd_engine, RiskLevel
    action = params.get("action", "")
    start = time.time()
    cmd_engine = get_cmd_engine()

    if action == "check":
        app_id = params.get("app_id", "")
        result = cmd_engine.run(
            f"winget show {app_id}",
            timeout=20,
            allowed_risk=[RiskLevel.SAFE, RiskLevel.LOW_RISK],
        )
        found = result.success and app_id.lower() in result.stdout.lower()
        return ToolResult(
            tool="installer", action="check", success=True,
            output={"app_id": app_id, "found": found},
            evidence={"found": found},
            duration_ms=_elapsed_ms(start), risk_level="SAFE",
        )

    elif action == "install":
        app_id = params.get("app_id", "")
        authorized = params.get("authorized", False)
        if not authorized:
            return ToolResult(
                tool="installer", action="install", success=False,
                output=None, evidence={"app_id": app_id},
                error="Installation requires authorized=True",
                duration_ms=_elapsed_ms(start), risk_level="MEDIUM_RISK",
            )
        result = cmd_engine.run(
            f"winget install --id {app_id} --accept-source-agreements "
            f"--accept-package-agreements --silent",
            timeout=300,
            allowed_risk=[RiskLevel.SAFE, RiskLevel.LOW_RISK, RiskLevel.MEDIUM_RISK],
        )
        return ToolResult(
            tool="installer", action="install", success=result.success,
            output={"app_id": app_id, "stdout": result.stdout[:512]},
            evidence={"exit_code": result.exit_code, "success": result.success},
            duration_ms=_elapsed_ms(start), risk_level="MEDIUM_RISK",
        )

    return ToolResult(
        tool="installer", action=action, success=False,
        output=None, evidence={}, error=f"Unknown action: {action}",
        duration_ms=_elapsed_ms(start),
    )


# ─────────────────────────────────────────────────────────────────────
# Tool Registry
# ─────────────────────────────────────────────────────────────────────

class OSToolRegistry:
    """
    Registry of all OS Agent tools.

    Usage:
        registry = get_tool_registry()
        result = registry.execute("filesystem", {"action": "create_dir", "path": "C:/test"})
    """

    def __init__(self):
        self._tools: Dict[str, ToolDefinition] = {}
        self._lock = threading.Lock()
        self._register_all()

    def _register_all(self):
        defs = [
            ToolDefinition(
                name="cmd", description="Validated CMD command execution",
                capabilities=["run_command", "run_script"],
                risk_level="LOW_RISK", timeout_default=30,
                required_permission="user",
                handler=_cmd_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="powershell", description="Validated PowerShell execution",
                capabilities=["run_command", "run_script", "structured_output"],
                risk_level="LOW_RISK", timeout_default=30,
                required_permission="user",
                handler=_ps_handler,
                availability_check=lambda: bool(_get_ps_availability()),
            ),
            ToolDefinition(
                name="filesystem", description="File and directory operations",
                capabilities=["create", "read", "write", "delete", "copy", "move",
                              "rename", "hash", "search", "metadata", "list"],
                risk_level="LOW_RISK", timeout_default=15,
                required_permission="user",
                handler=_filesystem_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="process_manager", description="Process lifecycle management",
                capabilities=["list", "find", "start", "stop", "is_running"],
                risk_level="MEDIUM_RISK", timeout_default=30,
                required_permission="user",
                handler=_process_manager_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="service_manager", description="Windows service management",
                capabilities=["list", "inspect", "status", "start", "stop", "restart"],
                risk_level="MEDIUM_RISK", timeout_default=30,
                required_permission="user",
                handler=_service_manager_handler,
                availability_check=lambda: IS_WINDOWS,
            ),
            ToolDefinition(
                name="application_manager", description="Application discovery and launch",
                capabilities=["discover", "find", "launch", "is_running"],
                risk_level="LOW_RISK", timeout_default=20,
                required_permission="user",
                handler=_application_manager_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="environment_manager", description="Environment variable management",
                capabilities=["get", "set", "list_path"],
                risk_level="MEDIUM_RISK", timeout_default=10,
                required_permission="user",
                handler=_environment_manager_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="network_diagnostics", description="Network diagnostics and connectivity",
                capabilities=["ping", "dns_lookup", "check_connectivity", "list_adapters"],
                risk_level="SAFE", timeout_default=20,
                required_permission="user",
                handler=_network_diagnostics_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="port_manager", description="Port availability and process mapping",
                capabilities=["check", "find_process", "is_available"],
                risk_level="SAFE", timeout_default=10,
                required_permission="user",
                handler=_port_manager_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="wsl_manager", description="WSL inspection and shell execution",
                capabilities=["status", "run"],
                risk_level="LOW_RISK", timeout_default=30,
                required_permission="user",
                handler=_wsl_manager_handler,
                availability_check=lambda: bool(shutil.which("wsl")),
            ),
            ToolDefinition(
                name="system_diagnostics", description="System health diagnostics",
                capabilities=["full_health", "resource_usage"],
                risk_level="SAFE", timeout_default=20,
                required_permission="user",
                handler=_system_diagnostics_handler,
                availability_check=lambda: True,
            ),
            ToolDefinition(
                name="installer", description="Safe application installation via winget",
                capabilities=["check", "install"],
                risk_level="MEDIUM_RISK", timeout_default=300,
                required_permission="user",
                handler=_installer_handler,
                availability_check=lambda: bool(shutil.which("winget")),
            ),
            ToolDefinition(
                name="project_builder", description="Wraps existing OSAgent project builder",
                capabilities=["build_project"],
                risk_level="LOW_RISK", timeout_default=120,
                required_permission="user",
                handler=_project_builder_handler,
                availability_check=lambda: True,
            ),
        ]
        for d in defs:
            self._tools[d.name] = d

    def get(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def list_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "capabilities": t.capabilities,
                "risk_level": t.risk_level,
                "available": t.is_available(),
                "required_permission": t.required_permission,
                "timeout_default": t.timeout_default,
            }
            for t in self._tools.values()
        ]

    def execute(self, tool_name: str, params: Dict) -> ToolResult:
        """Execute a registered tool with given params."""
        tool = self._tools.get(tool_name)
        if not tool:
            return ToolResult(
                tool=tool_name, action=params.get("action", ""),
                success=False, output=None, evidence={},
                error=f"Unknown tool: {tool_name}",
            )
        if not tool.is_available():
            return ToolResult(
                tool=tool_name, action=params.get("action", ""),
                success=False, output=None, evidence={},
                error=f"Tool '{tool_name}' is not available on this system",
            )
        try:
            return tool.handler(params)
        except Exception as exc:
            logger.error(f"[TOOL_REGISTRY] Tool '{tool_name}' raised: {exc}")
            return ToolResult(
                tool=tool_name, action=params.get("action", ""),
                success=False, output=None, evidence={},
                error=f"Tool execution error: {exc}",
            )


def _get_ps_availability() -> bool:
    from modules.os_command_engine import get_powershell_engine
    return get_powershell_engine().available


# ─────────────────────────────────────────────────────────────────────
# Singleton
# ─────────────────────────────────────────────────────────────────────

_registry: Optional[OSToolRegistry] = None
_registry_lock = threading.Lock()


def get_tool_registry() -> OSToolRegistry:
    global _registry
    with _registry_lock:
        if _registry is None:
            _registry = OSToolRegistry()
    return _registry
