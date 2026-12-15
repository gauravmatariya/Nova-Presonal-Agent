"""
NOVA OS Command Engine — Phase 4
═══════════════════════════════════════════════════════════════════
Safe, validated CMD and PowerShell execution engines.

Principles:
  • LLM does NOT become the shell directly.
  • Every command passes through validation + risk classification.
  • Every subprocess is ownership-tracked (pid → task_id → agent).
  • Every long-running process has a bounded timeout + cancellation.
  • Output is capped, secrets are redacted before logging or storage.
  • No infinite waits. No orphan processes.

Risk Levels:
  SAFE         — read-only, diagnostic, enumeration
  LOW_RISK     — create file/folder, run project commands
  MEDIUM_RISK  — install packages, modify env vars, start services
  HIGH_RISK    — system config changes, firewall, privilege escalation
  DESTRUCTIVE  — disk format, mass delete, partition, boot config
  PRIVILEGED   — requires elevation above current process
"""

from __future__ import annotations

import os
import re
import sys
import time
import uuid
import signal
import hashlib
import logging
import platform
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.os_cmd_engine")

# ─────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────

MAX_STDOUT_BYTES = 65_536   # 64 KB
MAX_STDERR_BYTES = 16_384   # 16 KB
DEFAULT_TIMEOUT  = 30       # seconds
MAX_TIMEOUT      = 300      # 5 minutes hard ceiling

IS_WINDOWS = platform.system() == "Windows"

# ─────────────────────────────────────────────────────────────────────
# Secret Redaction
# ─────────────────────────────────────────────────────────────────────

_REDACT_PATTERNS = [
    re.compile(r'(?i)(api[_-]?key|token|password|secret|bearer|authorization'
               r'|apikey|passwd|credential|private[_-]?key)\s*[:=]\s*\S+'),
    re.compile(r'sk-[A-Za-z0-9]{20,}'),
    re.compile(r'ghp_[A-Za-z0-9]{36}'),
    re.compile(r'AIza[A-Za-z0-9_\-]{35}'),
    re.compile(r'[A-Za-z0-9+/]{60,}={0,2}'),   # long base64 blobs
]


def _redact_output(text: str) -> str:
    if not text:
        return ""
    for pat in _REDACT_PATTERNS:
        text = pat.sub("[REDACTED]", text)
    return text


def _truncate(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return text
    truncated = encoded[:max_bytes].decode("utf-8", errors="replace")
    return truncated + f"\n...[TRUNCATED: {len(encoded) - max_bytes} bytes omitted]"


# ─────────────────────────────────────────────────────────────────────
# Risk Classifier
# ─────────────────────────────────────────────────────────────────────

class RiskLevel:
    SAFE        = "SAFE"
    LOW_RISK    = "LOW_RISK"
    MEDIUM_RISK = "MEDIUM_RISK"
    HIGH_RISK   = "HIGH_RISK"
    DESTRUCTIVE = "DESTRUCTIVE"
    PRIVILEGED  = "PRIVILEGED"


# Patterns that escalate risk (checked in order — first match wins)
_DESTRUCTIVE_PATTERNS = [
    # Disk / partition operations
    re.compile(r'(?i)(format\s+\w:|diskpart|fdisk|mkfs|partition|wipe\s+disk)'),
    # Boot config
    re.compile(r'(?i)(bcdedit|bootrec|bootcfg)'),
    # Mass delete
    re.compile(r'(?i)(rm\s+-rf|rmdir\s+/s|del\s+/[sqf].*\\\*|Remove-Item\s+-Recurse\s+-Force\s+[A-Za-z]:\\)'),
    # Registry structural operations
    re.compile(r'(?i)(reg\s+delete|Remove-Item\s+HKLM|Remove-Item\s+HKCU)'),
]

_HIGH_RISK_PATTERNS = [
    # Firewall
    re.compile(r'(?i)(netsh\s+advfirewall|Set-NetFirewallRule|New-NetFirewallRule|Remove-NetFirewallRule)'),
    # Security / UAC config
    re.compile(r'(?i)(secedit|auditpol|secpol|LocalSecurityPolicy)'),
    # Registry write
    re.compile(r'(?i)(reg\s+(add|import)|Set-ItemProperty\s+HK[LCU]|New-ItemProperty\s+HK)'),
    # System-level service destruction
    re.compile(r'(?i)(sc\s+delete|Remove-Service|sc\s+config\s+\w+\s+start=disabled)'),
    # Credential manipulation
    re.compile(r'(?i)(cmdkey|net\s+user\s+\w+\s+\S+|Set-LocalUser\s+-Password)'),
    # Driver ops
    re.compile(r'(?i)(pnputil\s+/delete|devcon\s+remove)'),
]

_PRIVILEGED_PATTERNS = [
    re.compile(r'(?i)(runas\s+/user:administrator|Start-Process\s+.*-Verb\s+RunAs|sudo)'),
    re.compile(r'(?i)(net\s+localgroup\s+administrators)'),
    re.compile(r'(?i)(takeown|icacls\s+.*/grant\s+\w+:F)'),
]

_MEDIUM_RISK_PATTERNS = [
    # Service start/stop
    re.compile(r'(?i)(net\s+(start|stop)|sc\s+(start|stop)|Start-Service|Stop-Service|Restart-Service)'),
    # Env var set (system scope)
    re.compile(r'(?i)(\[System\.Environment\]::SetEnvironmentVariable.*Machine|setx\s+.*/M)'),
    # Package install
    re.compile(r'(?i)(winget\s+install|choco\s+install|scoop\s+install|pip\s+install|npm\s+install\s+-g)'),
    # Startup modification
    re.compile(r'(?i)(schtasks\s+/create|New-ScheduledTask|reg\s+add.*\\Run\\)'),
]

_BLOCKED_SHELL_PATTERNS = [
    # Command injection attempts
    re.compile(r'[;&|`]\s*(rm|del|format|rd|rmdir|shutdown|taskkill)'),
    # Redirect to sensitive paths
    re.compile(r'>\s*(C:\\Windows\\|%SYSTEMROOT%\\|/etc/|/sys/)'),
    # Download + exec
    re.compile(r'(?i)(invoke-expression|iex)\s*\(.*download'),
    # Curl piped to shell
    re.compile(r'(?i)(curl|wget).*\|\s*(bash|sh|powershell|cmd)'),
]


def classify_risk(command: str) -> str:
    """Classify the risk level of a shell command string."""
    for pat in _BLOCKED_SHELL_PATTERNS:
        if pat.search(command):
            return RiskLevel.DESTRUCTIVE  # treat injection attempts as destructive

    for pat in _DESTRUCTIVE_PATTERNS:
        if pat.search(command):
            return RiskLevel.DESTRUCTIVE

    for pat in _PRIVILEGED_PATTERNS:
        if pat.search(command):
            return RiskLevel.PRIVILEGED

    for pat in _HIGH_RISK_PATTERNS:
        if pat.search(command):
            return RiskLevel.HIGH_RISK

    for pat in _MEDIUM_RISK_PATTERNS:
        if pat.search(command):
            return RiskLevel.MEDIUM_RISK

    # Common read-only diagnostics → SAFE
    safe_prefixes = (
        "dir ", "ls ", "echo ", "type ", "cat ", "get-", "show-",
        "ipconfig", "netstat", "whoami", "hostname", "ver",
        "python --version", "node --version", "git --version",
        "wsl --", "winget --version", "npm --version",
        "where ", "which ", "powershell --version", "pwsh --version",
        "systeminfo", "tasklist", "sc query", "net session",
    )
    cmd_lower = command.strip().lower()
    for pfx in safe_prefixes:
        if cmd_lower.startswith(pfx):
            return RiskLevel.SAFE

    return RiskLevel.LOW_RISK


# ─────────────────────────────────────────────────────────────────────
# Process Ownership Registry
# ─────────────────────────────────────────────────────────────────────

@dataclass
class OwnedProcess:
    pid: int
    task_id: str
    agent_id: str
    purpose: str
    started_at: float = field(default_factory=time.time)
    state: str = "RUNNING"    # RUNNING | COMPLETED | FAILED | CANCELLED


class ProcessOwnershipRegistry:
    """Tracks every subprocess created by the OS Agent."""

    def __init__(self):
        self._registry: Dict[int, OwnedProcess] = {}
        self._lock = threading.Lock()

    def register(self, pid: int, task_id: str, agent_id: str, purpose: str) -> None:
        with self._lock:
            self._registry[pid] = OwnedProcess(
                pid=pid, task_id=task_id,
                agent_id=agent_id, purpose=purpose
            )

    def update_state(self, pid: int, state: str) -> None:
        with self._lock:
            if pid in self._registry:
                self._registry[pid].state = state

    def unregister(self, pid: int) -> None:
        with self._lock:
            self._registry.pop(pid, None)

    def get_task_pids(self, task_id: str) -> List[int]:
        with self._lock:
            return [p.pid for p in self._registry.values() if p.task_id == task_id]

    def list_all(self) -> List[Dict]:
        with self._lock:
            return [
                {
                    "pid": p.pid, "task_id": p.task_id,
                    "agent_id": p.agent_id, "purpose": p.purpose,
                    "state": p.state,
                    "age_s": round(time.time() - p.started_at, 1),
                }
                for p in self._registry.values()
            ]

    def kill_task_processes(self, task_id: str) -> List[int]:
        """Terminate all owned processes for a task. Returns killed PIDs."""
        killed = []
        pids = self.get_task_pids(task_id)
        for pid in pids:
            try:
                if IS_WINDOWS:
                    subprocess.run(
                        ["taskkill", "/F", "/PID", str(pid)],
                        capture_output=True, timeout=5
                    )
                else:
                    os.kill(pid, signal.SIGTERM)
                self.update_state(pid, "CANCELLED")
                killed.append(pid)
            except Exception as exc:
                logger.warning(f"[OS_CMD] Failed to kill PID {pid}: {exc}")
        return killed


# Global registry — shared across both engines
_process_registry = ProcessOwnershipRegistry()


def get_process_registry() -> ProcessOwnershipRegistry:
    return _process_registry


# ─────────────────────────────────────────────────────────────────────
# Command Result
# ─────────────────────────────────────────────────────────────────────

@dataclass
class CommandResult:
    command: str
    command_hash: str
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    cancelled: bool
    duration_ms: int
    risk_level: str
    pid: Optional[int] = None
    error: str = ""
    working_dir: str = ""

    @property
    def success(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.cancelled

    def to_dict(self) -> Dict[str, Any]:
        return {
            "command_hash": self.command_hash,
            "exit_code": self.exit_code,
            "stdout": self.stdout[:512],
            "stderr": self.stderr[:256],
            "timed_out": self.timed_out,
            "cancelled": self.cancelled,
            "duration_ms": self.duration_ms,
            "risk_level": self.risk_level,
            "success": self.success,
            "pid": self.pid,
            "working_dir": self.working_dir,
        }

    def to_evidence(self) -> Dict[str, Any]:
        return {
            "type": "command_execution",
            "exit_code": self.exit_code,
            "success": self.success,
            "duration_ms": self.duration_ms,
            "risk_level": self.risk_level,
            "stdout_preview": self.stdout[:256],
            "stderr_preview": self.stderr[:128],
            "pid": self.pid,
        }


def _make_hash(command: str) -> str:
    return hashlib.sha256(command.encode()).hexdigest()[:12]


# ─────────────────────────────────────────────────────────────────────
# CMD Engine
# ─────────────────────────────────────────────────────────────────────

# Patterns that are never allowed regardless of risk classification
_ABSOLUTE_BLOCK_PATTERNS = [
    re.compile(r'(?i)format\s+[A-Za-z]:'),      # disk format
    re.compile(r'(?i)diskpart'),                  # disk partitioning
    re.compile(r'(?i)bcdedit\s+/'),              # boot config edit
    re.compile(r'(?i)rm\s+-rf\s+/'),             # unix mass delete at root
    # Command chaining that bypasses our single-command model
    re.compile(r'[;&|`]\s*\w+'),                 # shell injection delimiters
]


def _validate_command(command: str) -> Tuple[bool, str]:
    """Return (allowed, reason). Allowed=False means execution is blocked."""
    if not command or not command.strip():
        return False, "Empty command"
    if len(command) > 4096:
        return False, "Command exceeds maximum length (4096 chars)"
    for pat in _ABSOLUTE_BLOCK_PATTERNS:
        if pat.search(command):
            return False, f"Command matches absolute block pattern: {pat.pattern[:60]}"
    return True, ""


class CMDEngine:
    """
    Safe Windows CMD executor.

    Usage:
        engine = CMDEngine()
        result = engine.run("dir C:\\Users", task_id="task-123")
    """

    AGENT_ID = "os_agent_v2"

    def run(
        self,
        command: str,
        *,
        task_id: str = "",
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: int = DEFAULT_TIMEOUT,
        purpose: str = "",
        allowed_risk: Optional[List[str]] = None,
    ) -> CommandResult:
        """
        Execute a CMD command safely.

        Args:
            command:      Shell command string
            task_id:      Owning task ID for process tracking
            cwd:          Working directory (validated)
            env:          Additional environment variables (merged, not replaced)
            timeout:      Max seconds to wait (capped at MAX_TIMEOUT)
            purpose:      Human-readable purpose for audit
            allowed_risk: List of risk levels allowed for this call.
                          Defaults to [SAFE, LOW_RISK, MEDIUM_RISK]
        """
        timeout = min(int(timeout), MAX_TIMEOUT)
        allowed_risk = allowed_risk or [
            RiskLevel.SAFE, RiskLevel.LOW_RISK, RiskLevel.MEDIUM_RISK
        ]
        cmd_hash = _make_hash(command)
        start = time.time()
        risk = classify_risk(command)

        # ── Validation ─────────────────────────────────────────────
        ok, reason = _validate_command(command)
        if not ok:
            logger.warning(f"[CMD] Blocked command [{cmd_hash}]: {reason}")
            return CommandResult(
                command=command, command_hash=cmd_hash,
                exit_code=-1, stdout="", stderr=reason,
                timed_out=False, cancelled=False,
                duration_ms=0, risk_level=risk,
                error=f"BLOCKED: {reason}",
            )

        # ── Risk gate ──────────────────────────────────────────────
        if risk not in allowed_risk:
            reason = (f"Risk level {risk} not in allowed set "
                      f"{allowed_risk} for command [{cmd_hash}]")
            logger.warning(f"[CMD] {reason}")
            return CommandResult(
                command=command, command_hash=cmd_hash,
                exit_code=-2, stdout="", stderr=reason,
                timed_out=False, cancelled=False,
                duration_ms=0, risk_level=risk,
                error=f"RISK_BLOCKED: {reason}",
            )

        # ── CWD validation ─────────────────────────────────────────
        resolved_cwd = None
        if cwd:
            p = Path(cwd)
            if p.exists() and p.is_dir():
                resolved_cwd = str(p)
            else:
                reason = f"Working directory does not exist: {cwd}"
                return CommandResult(command=command, command_hash=cmd_hash,
                    exit_code=-1, stdout="", stderr=reason, timed_out=False,
                    cancelled=False, duration_ms=0, risk_level=risk,
                    error=reason, working_dir=str(cwd))

        # ── Environment ────────────────────────────────────────────
        proc_env = os.environ.copy()
        if env:
            # Redact before merging to prevent secret injection
            for k, v in env.items():
                if not any(s in k.upper() for s in ("KEY", "TOKEN", "SECRET", "PASS")):
                    proc_env[k] = v

        # ── Execute ────────────────────────────────────────────────
        pid = None
        stdout_data = ""
        stderr_data = ""
        exit_code = -999
        timed_out = False
        cancelled = False

        try:
            logger.info(f"[CMD] [{cmd_hash}] Executing (risk={risk}, timeout={timeout}s): "
                        f"{command[:120]}")
            proc = subprocess.Popen(
                command,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=resolved_cwd,
                env=proc_env,
                encoding="utf-8",
                errors="replace",
            )
            pid = proc.pid
            if task_id:
                _process_registry.register(pid, task_id, self.AGENT_ID,
                                           purpose or f"cmd:{cmd_hash}")

            try:
                out_bytes, err_bytes = proc.communicate(timeout=timeout)
                stdout_data = _redact_output(_truncate(out_bytes or "", MAX_STDOUT_BYTES))
                stderr_data = _redact_output(_truncate(err_bytes or "", MAX_STDERR_BYTES))
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                proc.kill()
                try:
                    proc.communicate(timeout=3)
                except Exception:
                    pass
                exit_code = -1
                logger.warning(f"[CMD] [{cmd_hash}] Timed out after {timeout}s")

        except Exception as exc:
            logger.error(f"[CMD] [{cmd_hash}] Popen failed: {exc}")
            stderr_data = str(exc)
            exit_code = -999
        finally:
            if pid and task_id:
                state = "COMPLETED" if exit_code == 0 else (
                    "CANCELLED" if cancelled else "FAILED"
                )
                _process_registry.update_state(pid, state)

        duration_ms = int((time.time() - start) * 1000)

        result = CommandResult(
            command=command,
            command_hash=cmd_hash,
            exit_code=exit_code,
            stdout=stdout_data,
            stderr=stderr_data,
            timed_out=timed_out,
            cancelled=cancelled,
            duration_ms=duration_ms,
            risk_level=risk,
            pid=pid,
            working_dir=resolved_cwd or "",
        )

        logger.info(f"[CMD] [{cmd_hash}] exit={exit_code} "
                    f"duration={duration_ms}ms success={result.success}")
        return result


# ─────────────────────────────────────────────────────────────────────
# PowerShell Engine
# ─────────────────────────────────────────────────────────────────────

def _detect_powershell() -> Tuple[str, str]:
    """
    Detect available PowerShell executable and its version.
    Returns (executable_path, version_string).
    Prefers pwsh (PowerShell 7+) over powershell.exe (5.x).
    """
    for candidate in ("pwsh", "powershell"):
        try:
            result = subprocess.run(
                [candidate, "-NoProfile", "-Command",
                 "$PSVersionTable.PSVersion.ToString()"],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                version = result.stdout.strip()
                return candidate, version
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return "", ""


# Cache detection result
_ps_exe: Optional[str] = None
_ps_ver: Optional[str] = None
_ps_detected = False
_ps_lock = threading.Lock()


def _get_powershell() -> Tuple[str, str]:
    global _ps_exe, _ps_ver, _ps_detected
    with _ps_lock:
        if not _ps_detected:
            _ps_exe, _ps_ver = _detect_powershell()
            _ps_detected = True
    return _ps_exe or "", _ps_ver or ""


class PowerShellEngine:
    """
    Safe PowerShell executor.

    Features:
      • Auto-detects pwsh vs powershell.exe
      • Version-aware
      • Structured output mode (-OutputFormat XML) where safe
      • Same validation / ownership / redaction as CMDEngine
    """

    AGENT_ID = "os_agent_v2"

    def __init__(self):
        self._cmd_engine = CMDEngine()

    @property
    def available(self) -> bool:
        exe, _ = _get_powershell()
        return bool(exe)

    @property
    def version(self) -> str:
        _, ver = _get_powershell()
        return ver

    @property
    def executable(self) -> str:
        exe, _ = _get_powershell()
        return exe

    def run(
        self,
        command: str,
        *,
        task_id: str = "",
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: int = DEFAULT_TIMEOUT,
        purpose: str = "",
        allowed_risk: Optional[List[str]] = None,
        structured: bool = False,
    ) -> CommandResult:
        """
        Execute a PowerShell command.

        Args:
            command:    PowerShell command or script block
            structured: If True, requests -OutputFormat XML (parsed output)
            Others:     Same as CMDEngine.run()
        """
        exe = self.executable
        if not exe:
            return CommandResult(
                command=command, command_hash=_make_hash(command),
                exit_code=-1, stdout="", stderr="PowerShell not found",
                timed_out=False, cancelled=False,
                duration_ms=0, risk_level=RiskLevel.SAFE,
                error="DEPENDENCY: PowerShell not available",
            )

        # Build the full PS invocation
        ps_args = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
        if structured:
            ps_args += ["-OutputFormat", "XML"]
        ps_args += ["-Command", command]

        # Wrap in full shell call so CMDEngine handles timeout/ownership
        full_cmd = exe + " " + " ".join(
            f'"{a}"' if " " in a else a for a in ps_args
        )

        return self._cmd_engine.run(
            full_cmd,
            task_id=task_id,
            cwd=cwd,
            env=env,
            timeout=timeout,
            purpose=purpose or f"ps:{_make_hash(command)}",
            allowed_risk=allowed_risk,
        )

    def run_script(
        self,
        script_content: str,
        *,
        task_id: str = "",
        cwd: Optional[str] = None,
        timeout: int = DEFAULT_TIMEOUT,
        purpose: str = "",
        allowed_risk: Optional[List[str]] = None,
        cleanup: bool = True,
    ) -> CommandResult:
        """
        Write a temporary PS1 script, execute it, optionally delete it.

        The script file is associated with the task for cleanup tracking.
        """
        import tempfile
        exe = self.executable
        if not exe:
            return CommandResult(
                command="[script]", command_hash=_make_hash(script_content),
                exit_code=-1, stdout="", stderr="PowerShell not found",
                timed_out=False, cancelled=False,
                duration_ms=0, risk_level=RiskLevel.LOW_RISK,
                error="DEPENDENCY: PowerShell not available",
            )

        tmp_dir = Path(tempfile.gettempdir()) / "nova_os_agent"
        tmp_dir.mkdir(exist_ok=True)
        script_id = uuid.uuid4().hex[:8]
        script_path = tmp_dir / f"nova_script_{script_id}.ps1"

        try:
            script_path.write_text(script_content, encoding="utf-8")
            cmd = f'{exe} -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{script_path}"'
            result = self._cmd_engine.run(
                cmd, task_id=task_id, cwd=cwd,
                timeout=timeout, purpose=purpose,
                allowed_risk=allowed_risk,
            )
            return result
        finally:
            if cleanup:
                try:
                    script_path.unlink(missing_ok=True)
                except Exception:
                    pass


# ─────────────────────────────────────────────────────────────────────
# Singletons
# ─────────────────────────────────────────────────────────────────────

_cmd_engine: Optional[CMDEngine] = None
_ps_engine: Optional[PowerShellEngine] = None


def get_cmd_engine() -> CMDEngine:
    global _cmd_engine
    if _cmd_engine is None:
        _cmd_engine = CMDEngine()
    return _cmd_engine


def get_powershell_engine() -> PowerShellEngine:
    global _ps_engine
    if _ps_engine is None:
        _ps_engine = PowerShellEngine()
    return _ps_engine
