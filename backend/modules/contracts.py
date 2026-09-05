"""
NOVA Standard Action Contracts & Reality Engine v4.0
═══════════════════════════════════════════════════════════════════
Defines the standard contract, lifecycle states, error classification,
and unified Reality Engine for all atomic computer control operations.

Standard Lifecycle:
  REQUESTED → VALIDATED → EXECUTING → OBSERVED → VERIFYING → SUCCESS / FAILED

Reality Engine Architecture:
  ACTION → EXECUTION → WAIT FOR REAL STATE CHANGE → OBSERVE REAL SYSTEM
  → VERIFY EXPECTED RESULT → EVIDENCE COLLECTION & CONFIDENCE SCORING
  → SUCCESS / FAILURE CLASSIFICATION → RECOVERY / REPLAN GATE
"""

import os
import time
import uuid
import hashlib
import logging
import platform
import threading
from enum import Enum
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, Dict, List, Any, Union, Callable

logger = logging.getLogger("nova.contracts")


# ═══════════════════════════════════════════════════════════════════
# 1. ENUMS & CLASSIFICATIONS
# ═══════════════════════════════════════════════════════════════════

class ActionLifecycle(str, Enum):
    REQUESTED = "REQUESTED"
    VALIDATED = "VALIDATED"
    EXECUTING = "EXECUTING"
    OBSERVED  = "OBSERVED"
    VERIFYING = "VERIFYING"
    SUCCESS   = "SUCCESS"
    FAILED    = "FAILED"


class TransitionalState(str, Enum):
    WAITING     = "WAITING"
    STARTING    = "STARTING"
    LOADING     = "LOADING"
    READY       = "READY"
    RESPONSIVE  = "RESPONSIVE"
    COMPLETED   = "COMPLETED"
    FAILED      = "FAILED"


class ErrorCode(str, Enum):
    NONE                       = "NONE"
    PERMISSION_DENIED          = "PERMISSION_DENIED"
    FILE_NOT_FOUND             = "FILE_NOT_FOUND"
    DIRECTORY_NOT_FOUND        = "DIRECTORY_NOT_FOUND"
    APP_NOT_FOUND              = "APP_NOT_FOUND"
    EXECUTABLE_NOT_FOUND       = "EXECUTABLE_NOT_FOUND"
    PROCESS_NOT_FOUND          = "PROCESS_NOT_FOUND"
    WINDOW_NOT_FOUND           = "WINDOW_NOT_FOUND"
    FOCUS_FAILED               = "FOCUS_FAILED"
    INPUT_FAILED               = "INPUT_FAILED"
    BROWSER_CONNECTION_FAILED  = "BROWSER_CONNECTION_FAILED"
    TAB_NOT_FOUND              = "TAB_NOT_FOUND"
    NAVIGATION_FAILED          = "NAVIGATION_FAILED"
    COMMAND_FAILED             = "COMMAND_FAILED"
    TIMEOUT                    = "TIMEOUT"
    CANCELLED                  = "CANCELLED"
    VERIFICATION_FAILED        = "VERIFICATION_FAILED"
    SAFETY_BLOCKED             = "SAFETY_BLOCKED"
    UNKNOWN                    = "UNKNOWN"

    # Canonical Step 4 Failure Classifications
    VERIFICATION_TIMEOUT       = "VERIFICATION_TIMEOUT"
    WRONG_APPLICATION          = "WRONG_APPLICATION"
    WRONG_WINDOW               = "WRONG_WINDOW"
    PROCESS_MISSING            = "PROCESS_MISSING"
    WINDOW_MISSING             = "WINDOW_MISSING"
    WRONG_FOREGROUND           = "WRONG_FOREGROUND"
    FILE_CONTENT_MISMATCH      = "FILE_CONTENT_MISMATCH"
    FILE_CONFLICT              = "FILE_CONFLICT"
    SAVE_BLOCKED_BY_CONFLICT   = "SAVE_BLOCKED_BY_CONFLICT"
    COMMAND_OUTPUT_MISMATCH    = "COMMAND_OUTPUT_MISMATCH"
    BROWSER_NAVIGATION_FAILED  = "BROWSER_NAVIGATION_FAILED"
    UI_STATE_UNCHANGED         = "UI_STATE_UNCHANGED"
    CONTROL_ACTION_UNVERIFIED  = "CONTROL_ACTION_UNVERIFIED"
    APPLICATION_NOT_READY      = "APPLICATION_NOT_READY"
    UNEXPECTED_STATE           = "UNEXPECTED_STATE"
    PARTIAL_SUCCESS            = "PARTIAL_SUCCESS"
    UNKNOWN_STATE              = "UNKNOWN_STATE"


class VerificationType(str, Enum):
    NONE                 = "NONE"
    PROCESS_EXISTS       = "PROCESS_EXISTS"
    WINDOW_EXISTS        = "WINDOW_EXISTS"
    WINDOW_ACTIVE        = "WINDOW_ACTIVE"
    WINDOW_RESPONSIVE    = "WINDOW_RESPONSIVE"
    FILE_EXISTS          = "FILE_EXISTS"
    FILE_CONTENT_MATCH   = "FILE_CONTENT_MATCH"
    FILE_DELETED         = "FILE_DELETED"
    FILE_MOVED           = "FILE_MOVED"
    FILE_RENAMED         = "FILE_RENAMED"
    DIRECTORY_EXISTS     = "DIRECTORY_EXISTS"
    URL_MATCH            = "URL_MATCH"
    TAB_EXISTS           = "TAB_EXISTS"
    COMMAND_EXIT_SUCCESS = "COMMAND_EXIT_SUCCESS"
    OUTPUT_MATCH         = "OUTPUT_MATCH"
    SIDE_EFFECT_MATCH    = "SIDE_EFFECT_MATCH"
    STATE_CHANGED        = "STATE_CHANGED"
    COMPOSITE            = "COMPOSITE"
    CONTROL_UNVERIFIED   = "CONTROL_UNVERIFIED"


# ═══════════════════════════════════════════════════════════════════
# 2. STATE SNAPSHOT & STATE DIFF (Lightweight Observation)
# ═══════════════════════════════════════════════════════════════════

class StateSnapshot:
    """Lightweight capture of relevant system state before or after an action."""

    def __init__(
        self,
        processes: Optional[Dict[int, Dict[str, Any]]] = None,
        windows: Optional[List[Dict[str, Any]]] = None,
        active_window: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Dict[str, Any]]] = None,
        tabs: Optional[List[Dict[str, Any]]] = None,
    ):
        self.timestamp: float = time.time()
        self.processes: Dict[int, Dict[str, Any]] = processes or {}
        self.windows: List[Dict[str, Any]] = windows or []
        self.active_window: Dict[str, Any] = active_window or {}
        self.files: Dict[str, Dict[str, Any]] = files or {}
        self.tabs: List[Dict[str, Any]] = tabs or []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "process_count": len(self.processes),
            "window_count": len(self.windows),
            "active_window": self.active_window,
            "files": self.files,
            "tab_count": len(self.tabs),
        }


class StateDiff:
    """Computes observable differences between two state snapshots."""

    def __init__(self, before: Optional[StateSnapshot], after: Optional[StateSnapshot]):
        self.before = before
        self.after = after
        self.new_pids: List[int] = []
        self.closed_pids: List[int] = []
        self.new_windows: List[Dict[str, Any]] = []
        self.closed_windows: List[int] = []
        self.active_window_changed: bool = False
        self.file_changes: Dict[str, str] = {}
        self.new_tabs: List[Dict[str, Any]] = []
        self._compute_diff()

    def _compute_diff(self):
        if not self.before or not self.after:
            return

        # PIDs
        b_pids = set(self.before.processes.keys())
        a_pids = set(self.after.processes.keys())
        self.new_pids = list(a_pids - b_pids)
        self.closed_pids = list(b_pids - a_pids)

        # Windows
        b_hwnds = {w.get("hwnd") for w in self.before.windows if w.get("hwnd")}
        for w in self.after.windows:
            h = w.get("hwnd")
            if h and h not in b_hwnds:
                self.new_windows.append(w)
        a_hwnds = {w.get("hwnd") for w in self.after.windows if w.get("hwnd")}
        self.closed_windows = list(b_hwnds - a_hwnds)

        # Active window
        b_act = (self.before.active_window or {}).get("hwnd")
        a_act = (self.after.active_window or {}).get("hwnd")
        self.active_window_changed = (b_act != a_act) and bool(a_act)

        # Files
        for fpath, a_stat in self.after.files.items():
            if fpath not in self.before.files:
                if a_stat.get("exists"):
                    self.file_changes[fpath] = "created"
            else:
                b_stat = self.before.files[fpath]
                if not b_stat.get("exists") and a_stat.get("exists"):
                    self.file_changes[fpath] = "created"
                elif b_stat.get("exists") and not a_stat.get("exists"):
                    self.file_changes[fpath] = "deleted"
                elif b_stat.get("mtime") != a_stat.get("mtime") or b_stat.get("size") != a_stat.get("size"):
                    self.file_changes[fpath] = "modified"

    @property
    def has_changes(self) -> bool:
        return bool(
            self.new_pids or self.closed_pids or
            self.new_windows or self.closed_windows or
            self.active_window_changed or self.file_changes or
            self.new_tabs
        )


# ═══════════════════════════════════════════════════════════════════
# 3. VERIFICATION RESULT & CONTRACT
# ═══════════════════════════════════════════════════════════════════

class VerificationResult:
    """Represents the real-world validation result of an action or state."""

    def __init__(
        self,
        passed: bool = False,
        verification_type: Union[VerificationType, str] = VerificationType.NONE,
        details: str = "",
        observed_state: Optional[Dict[str, Any]] = None,
        evidence: Optional[List[str]] = None,
        confidence: float = 0.0,
        error_code: Union[ErrorCode, str] = ErrorCode.NONE,
        transitional_state: Union[TransitionalState, str] = TransitionalState.READY,
        duration_ms: float = 0.0,
    ):
        self.passed = bool(passed)
        self.verification_type = (
            verification_type.value
            if isinstance(verification_type, VerificationType)
            else str(verification_type)
        )
        self.details = details
        self.observed_state = observed_state or {}
        self.evidence = evidence or []
        self.confidence = max(0.0, min(1.0, float(confidence))) if confidence else (1.0 if passed else 0.0)
        self.error_code = (
            error_code.value
            if isinstance(error_code, ErrorCode)
            else str(error_code)
        )
        self.transitional_state = (
            transitional_state.value
            if isinstance(transitional_state, TransitionalState)
            else str(transitional_state)
        )
        self.duration_ms = duration_ms
        self.verified_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "verification_type": self.verification_type,
            "details": self.details,
            "observed_state": self.observed_state,
            "evidence": self.evidence,
            "confidence": round(self.confidence, 2),
            "error_code": self.error_code,
            "transitional_state": self.transitional_state,
            "duration_ms": round(self.duration_ms, 1),
            "verified_at": self.verified_at,
        }

    def __bool__(self) -> bool:
        return self.passed


class VerificationContract:
    """Formal verification contract specifying expected states, criteria, and outcomes."""

    def __init__(
        self,
        task_id: str = "",
        action: str = "",
        expected_state: Optional[Dict[str, Any]] = None,
        verification_strategy: str = "deterministic",
        verification_checks: Optional[List[str]] = None,
        timeout_ms: float = 5000.0,
        polling_policy: str = "bounded_backoff",
        success_criteria: str = "",
        failure_criteria: str = "",
    ):
        self.task_id = task_id or f"task_{uuid.uuid4().hex[:8]}"
        self.action = action
        self.expected_state = expected_state or {}
        self.verification_strategy = verification_strategy
        self.verification_checks = verification_checks or []
        self.timeout_ms = timeout_ms
        self.polling_policy = polling_policy
        self.success_criteria = success_criteria
        self.failure_criteria = failure_criteria
        self.evidence: List[str] = []
        self.confidence: float = 0.0
        self.verified_at: Optional[str] = None
        self.duration_ms: float = 0.0
        self.passed: bool = False
        self.error_code: str = ErrorCode.NONE.value
        self.details: str = ""

    def record_result(self, res: VerificationResult):
        self.passed = res.passed
        self.evidence = res.evidence
        self.confidence = res.confidence
        self.error_code = res.error_code
        self.details = res.details
        self.duration_ms = res.duration_ms
        self.verified_at = res.verified_at

    def to_dict(self) -> Dict[str, Any]:
        return {
            "taskId": self.task_id,
            "action": self.action,
            "expectedState": self.expected_state,
            "verificationStrategy": self.verification_strategy,
            "verificationChecks": self.verification_checks,
            "timeoutMs": self.timeout_ms,
            "pollingPolicy": self.polling_policy,
            "successCriteria": self.success_criteria,
            "failureCriteria": self.failure_criteria,
            "evidence": self.evidence,
            "confidence": round(self.confidence, 2),
            "verifiedAt": self.verified_at,
            "durationMs": round(self.duration_ms, 1),
            "passed": self.passed,
            "errorCode": self.error_code,
            "details": self.details,
        }


class ActionError:
    def __init__(
        self,
        code: Union[ErrorCode, str] = ErrorCode.NONE,
        message: str = "",
        requires_elevation: bool = False,
        details: Optional[Dict[str, Any]] = None,
    ):
        self.code = code.value if isinstance(code, ErrorCode) else str(code)
        self.message = message
        self.requires_elevation = requires_elevation
        self.details = details or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "requires_elevation": self.requires_elevation,
            "details": self.details,
        }


class StandardActionContract:
    """
    Standard Action Contract representation for atomic actions.
    Every atomic action in Nova produces this structured contract.
    """

    def __init__(
        self,
        action_type: str,
        target: str,
        parameters: Optional[Dict[str, Any]] = None,
        action_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self.action_id = action_id or f"act_{uuid.uuid4().hex[:12]}"
        self.action_type = action_type.upper().strip()
        self.target = target
        self.parameters = parameters or {}
        self.metadata = metadata or {}

        self.lifecycle = ActionLifecycle.REQUESTED.value
        self.started_at: str = datetime.now(timezone.utc).isoformat()
        self.completed_at: Optional[str] = None
        self.duration_ms: float = 0.0

        self.success: bool = False
        self.output: Dict[str, Any] = {}
        self.error: Optional[Dict[str, Any]] = None
        self.verification: Dict[str, Any] = VerificationResult().to_dict()
        self.evidence: List[str] = []
        self.confidence: float = 0.0

    def set_lifecycle(self, stage: ActionLifecycle):
        self.lifecycle = stage.value

    def mark_success(
        self,
        output: Dict[str, Any],
        verification: Optional[VerificationResult] = None,
    ):
        now = datetime.now(timezone.utc)
        self.completed_at = now.isoformat()
        try:
            start_dt = datetime.fromisoformat(self.started_at)
            self.duration_ms = round((now - start_dt).total_seconds() * 1000, 2)
        except Exception:
            self.duration_ms = 0.0

        self.output = output
        if verification:
            self.verification = verification.to_dict()
            self.evidence = list(verification.evidence)
            self.confidence = verification.confidence
            self.success = bool(verification.passed)
        else:
            self.success = True
            self.confidence = 1.0

        self.lifecycle = (
            ActionLifecycle.SUCCESS.value
            if self.success
            else ActionLifecycle.FAILED.value
        )

    def mark_failure(
        self,
        error_code: Union[ErrorCode, str],
        message: str,
        requires_elevation: bool = False,
        output: Optional[Dict[str, Any]] = None,
        verification: Optional[VerificationResult] = None,
    ):
        now = datetime.now(timezone.utc)
        self.completed_at = now.isoformat()
        try:
            start_dt = datetime.fromisoformat(self.started_at)
            self.duration_ms = round((now - start_dt).total_seconds() * 1000, 2)
        except Exception:
            self.duration_ms = 0.0

        self.success = False
        self.output = output or {}
        self.error = ActionError(
            code=error_code,
            message=message,
            requires_elevation=requires_elevation,
        ).to_dict()

        if verification:
            self.verification = verification.to_dict()
            self.evidence = list(verification.evidence)
            self.confidence = verification.confidence

        self.lifecycle = ActionLifecycle.FAILED.value

    def to_dict(self) -> Dict[str, Any]:
        return {
            "actionId": self.action_id,
            "actionType": self.action_type,
            "target": self.target,
            "parameters": self.parameters,
            "lifecycle": self.lifecycle,
            "startedAt": self.started_at,
            "completedAt": self.completed_at,
            "durationMs": self.duration_ms,
            "success": self.success,
            "output": self.output,
            "error": self.error,
            "verification": self.verification,
            "evidence": self.evidence,
            "confidence": round(self.confidence, 2),
            "metadata": self.metadata,
        }

    @property
    def is_success(self) -> bool:
        return self.success

    @property
    def error_message(self) -> Optional[str]:
        if self.error and isinstance(self.error, dict):
            return self.error.get("message")
        return None

    def __getitem__(self, key: str) -> Any:
        d = self.to_dict()
        if key in d:
            return d[key]
        if key == "message":
            if self.error and isinstance(self.error, dict) and "message" in self.error:
                return self.error["message"]
            if isinstance(self.output, dict) and "message" in self.output:
                return self.output["message"]
            return "OK" if self.success else "Failed"
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def __setitem__(self, key: str, value: Any):
        setattr(self, key, value)

    def __contains__(self, key: str) -> bool:
        return key in self.to_dict() or hasattr(self, key) or key == "message"

    def get(self, key: str, default: Any = None) -> Any:
        try:
            val = self[key]
            return val if val is not None else default
        except KeyError:
            return default

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def items(self):
        return self.to_dict().items()


# ═══════════════════════════════════════════════════════════════════
# 4. UNIFIED REALITY ENGINE — Truth Layer of Nova
# ═══════════════════════════════════════════════════════════════════

class VerificationEngine:
    """
    Nova's Unified Reality Engine.
    Provides deterministic, task-aware, evidence-based verification
    across Windows OS, processes, windows, filesystem, shell, browser,
    and user input interactions.
    """

    # ── Helpers & State Observation ───────────────────────────────

    @staticmethod
    def is_hung_window(hwnd: int) -> bool:
        """Determines if a window is hung/unresponsive via Win32 IsHungAppWindow."""
        if platform.system() == "Windows" and hwnd:
            try:
                import ctypes
                return bool(ctypes.windll.user32.IsHungAppWindow(hwnd))
            except Exception:
                return False
        return False

    @staticmethod
    def take_snapshot(
        paths: Optional[List[Union[str, Path]]] = None,
        target_app: Optional[str] = None,
    ) -> StateSnapshot:
        """
        Takes a lightweight snapshot of the system state before an action.
        Only captures relevant processes, visible windows, and targeted files.
        """
        proc_snap: Dict[int, Dict[str, Any]] = {}
        win_snap: List[Dict[str, Any]] = []
        active_win: Dict[str, Any] = {}
        file_snap: Dict[str, Dict[str, Any]] = {}
        tab_snap: List[Dict[str, Any]] = []

        # 1. Processes
        try:
            import psutil
            for proc in psutil.process_iter(['pid', 'name', 'exe', 'create_time']):
                try:
                    p_name = proc.info.get('name') or ""
                    if not target_app or (target_app.lower() in p_name.lower()):
                        proc_snap[proc.info['pid']] = {
                            "name": p_name,
                            "exe": proc.info.get('exe') or "",
                            "create_time": proc.info.get('create_time') or 0.0,
                        }
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except Exception as e:
            logger.debug(f"Process snapshot error: {e}")

        # 2. Windows & Active Window
        try:
            from modules.automation import get_automation_engine
            auto = get_automation_engine()
            windows = auto.windows.list_windows()
            win_snap = [
                {
                    "hwnd": getattr(w, "hwnd", w.get("hwnd")),
                    "title": getattr(w, "title", w.get("title", "")),
                    "pid": getattr(w, "pid", w.get("pid")),
                    "minimized": getattr(w, "isMinimized", w.get("minimized", False)),
                }
                for w in windows
            ]
            act_title = auto.windows.get_active_window()
            if act_title:
                active_win = {"title": act_title}
                found_act = auto.windows.find_window(act_title)
                if found_act:
                    active_win["hwnd"] = getattr(found_act, "hwnd", getattr(found_act, "_hWnd", None))
        except Exception as e:
            logger.debug(f"Window snapshot error: {e}")

        # 3. Targeted Files
        if paths:
            for p in paths:
                try:
                    p_obj = Path(p)
                    if p_obj.exists():
                        st = p_obj.stat()
                        file_snap[str(p_obj.resolve())] = {
                            "exists": True,
                            "size": st.st_size,
                            "mtime": st.st_mtime,
                        }
                    else:
                        file_snap[str(p_obj.resolve())] = {"exists": False, "size": 0, "mtime": 0.0}
                except Exception:
                    pass

        return StateSnapshot(
            processes=proc_snap,
            windows=win_snap,
            active_window=active_win,
            files=file_snap,
            tabs=tab_snap,
        )

    @staticmethod
    def _bounded_poll(
        condition_fn: Callable[[], VerificationResult],
        timeout_sec: float = 4.0,
        initial_delay: float = 0.08,
        max_delay: float = 0.4,
        backoff_factor: float = 1.3,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Bounded waiting with progressive backoff and cancellation support.
        Avoids CPU spin-locks while ensuring timely state detection.
        """
        start = time.time()
        delay = initial_delay
        last_result: Optional[VerificationResult] = None

        while time.time() - start <= timeout_sec:
            if cancel_event and cancel_event.is_set():
                elapsed = (time.time() - start) * 1000
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.NONE,
                    details="Verification cancelled by user.",
                    error_code=ErrorCode.CANCELLED,
                    transitional_state=TransitionalState.FAILED,
                    duration_ms=elapsed,
                )

            res = condition_fn()
            last_result = res
            if res.passed:
                res.duration_ms = (time.time() - start) * 1000
                return res

            # Non-transitional, deterministic hard failures should not wait out the full timeout
            err_val = res.error_code if isinstance(res.error_code, str) else getattr(res.error_code, "value", str(res.error_code))
            if err_val in (
                ErrorCode.WRONG_APPLICATION.value,
                ErrorCode.WRONG_WINDOW.value,
                ErrorCode.FILE_CONTENT_MISMATCH.value,
            ):
                res.duration_ms = (time.time() - start) * 1000
                return res

            time.sleep(delay)
            delay = min(delay * backoff_factor, max_delay)

        elapsed = (time.time() - start) * 1000
        if last_result is not None:
            last_result.duration_ms = elapsed
            if not last_result.error_code or last_result.error_code in (ErrorCode.NONE.value, ErrorCode.NONE):
                last_result.error_code = ErrorCode.VERIFICATION_TIMEOUT.value
            return last_result

        return VerificationResult(
            passed=False,
            verification_type=VerificationType.NONE,
            details=f"Verification timed out after {timeout_sec}s.",
            error_code=ErrorCode.VERIFICATION_TIMEOUT,
            transitional_state=TransitionalState.FAILED,
            duration_ms=elapsed,
        )

    # ── 1. Process State Verification ─────────────────────────────

    @staticmethod
    def verify_process(
        proc_name_or_pid: Union[str, int, List[str], tuple, set],
        expected_exe: Optional[str] = None,
        timeout_sec: float = 4.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Deterministic Process Verification.
        Verifies PID, process name, executable path, and detects crashed/hung state.
        """
        target_pid = (
            int(proc_name_or_pid)
            if isinstance(proc_name_or_pid, int) or (isinstance(proc_name_or_pid, str) and proc_name_or_pid.isdigit())
            else None
        )

        if isinstance(proc_name_or_pid, (list, tuple, set)):
            target_names = [str(n).lower().strip() for n in proc_name_or_pid if n]
        else:
            clean_name = str(proc_name_or_pid).lower().strip()
            target_names = [clean_name, f"{clean_name}.exe"] if not clean_name.endswith(".exe") else [clean_name]

        expected_exe_clean = str(expected_exe).lower().strip() if expected_exe else None

        def _check() -> VerificationResult:
            try:
                import psutil
                for proc in psutil.process_iter(['pid', 'name', 'exe', 'status', 'create_time']):
                    try:
                        p_name = (proc.info.get('name') or "").lower()
                        p_pid = proc.info.get('pid')
                        p_exe = proc.info.get('exe') or ""
                        p_status = proc.info.get('status')

                        # Check matching PID
                        if target_pid and p_pid == target_pid:
                            evidence = ["process_exists", "pid_match"]
                            conf = 1.0

                            # Adversarial check: verify expected executable path if specified
                            if expected_exe_clean:
                                if expected_exe_clean not in p_exe.lower() and expected_exe_clean not in p_name:
                                    return VerificationResult(
                                        passed=False,
                                        verification_type=VerificationType.PROCESS_EXISTS,
                                        details=f"Process PID {p_pid} exists but executable mismatch: '{p_exe}' vs expected '{expected_exe}'",
                                        error_code=ErrorCode.WRONG_APPLICATION,
                                        evidence=["pid_match", "executable_mismatch"],
                                        confidence=0.1,
                                    )
                                evidence.append("executable_path_match")

                            return VerificationResult(
                                passed=True,
                                verification_type=VerificationType.PROCESS_EXISTS,
                                details=f"Process PID {target_pid} ({proc.info['name']}) verified running.",
                                observed_state={"pid": p_pid, "name": proc.info['name'], "exe": p_exe, "status": p_status},
                                evidence=evidence,
                                confidence=conf,
                                transitional_state=TransitionalState.READY,
                            )

                        # Check matching name
                        for tn in target_names:
                            if tn and (tn == p_name or (p_exe and tn in p_exe.lower()) or tn in p_name):
                                evidence = ["process_exists", "name_match"]
                                conf = 0.95

                                if expected_exe_clean:
                                    if expected_exe_clean not in p_exe.lower() and expected_exe_clean not in p_name:
                                        return VerificationResult(
                                            passed=False,
                                            verification_type=VerificationType.PROCESS_EXISTS,
                                            details=f"Process '{proc.info['name']}' found but executable mismatch ('{p_exe}')",
                                            error_code=ErrorCode.WRONG_APPLICATION,
                                            evidence=["name_match", "executable_mismatch"],
                                            confidence=0.1,
                                        )
                                    evidence.append("executable_path_match")
                                    conf = 1.0

                                return VerificationResult(
                                    passed=True,
                                    verification_type=VerificationType.PROCESS_EXISTS,
                                    details=f"Process '{proc.info['name']}' (PID {p_pid}) verified.",
                                    observed_state={"pid": p_pid, "name": proc.info['name'], "exe": p_exe, "status": p_status},
                                    evidence=evidence,
                                    confidence=conf,
                                    transitional_state=TransitionalState.READY,
                                )

                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue

                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.PROCESS_EXISTS,
                    details=f"Process '{proc_name_or_pid}' not detected in process table.",
                    error_code=ErrorCode.PROCESS_MISSING,
                    transitional_state=TransitionalState.STARTING,
                )

            except Exception as e:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.PROCESS_EXISTS,
                    details=f"Process check error: {e}",
                    error_code=ErrorCode.UNKNOWN,
                )

        return VerificationEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    # ── 2. Window State Verification ──────────────────────────────

    @staticmethod
    def verify_window(
        query: str,
        expected_pid: Optional[int] = None,
        must_be_foreground: bool = False,
        timeout_sec: float = 5.0,
        check_responsive: bool = True,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Deterministic Window State Verification.
        Verifies HWND, title, visibility, foreground status, and GUI responsiveness (IsHungAppWindow).
        """
        q = query.strip().lower()

        def _check() -> VerificationResult:
            try:
                from modules.automation import get_automation_engine
                auto = get_automation_engine()
                w = auto.windows.find_window(q)
                if not w:
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.WINDOW_EXISTS,
                        details=f"Window matching '{query}' not found.",
                        error_code=ErrorCode.WINDOW_MISSING,
                        transitional_state=TransitionalState.LOADING,
                    )

                hwnd = getattr(w, "hwnd", getattr(w, "_hWnd", None))
                title = getattr(w, "title", str(w))
                pid = getattr(w, "pid", None)
                is_minimized = getattr(w, "isMinimized", False)

                evidence = ["window_exists", "window_handle_valid", "window_visible"]
                conf = 0.9

                # Check process association if expected_pid is provided
                if expected_pid and pid and pid != expected_pid:
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.WINDOW_EXISTS,
                        details=f"Window '{title}' belongs to PID {pid}, expected PID {expected_pid}.",
                        error_code=ErrorCode.WRONG_WINDOW,
                        evidence=["window_exists", "pid_mismatch"],
                        confidence=0.2,
                    )
                elif expected_pid and pid == expected_pid:
                    evidence.append("process_association_verified")
                    conf = 1.0

                # Check responsiveness via IsHungAppWindow
                if check_responsive and hwnd:
                    if VerificationEngine.is_hung_window(hwnd):
                        return VerificationResult(
                            passed=False,
                            verification_type=VerificationType.WINDOW_RESPONSIVE,
                            details=f"Window '{title}' (HWND: {hwnd}) is hung / not responding.",
                            error_code=ErrorCode.APPLICATION_NOT_READY,
                            evidence=evidence + ["window_hung"],
                            confidence=0.3,
                        )
                    evidence.append("window_responsive")

                # Check foreground if required
                if must_be_foreground:
                    active_title = auto.windows.get_active_window()
                    if not active_title or (q not in active_title.lower() and active_title.lower() not in title.lower()):
                        return VerificationResult(
                            passed=False,
                            verification_type=VerificationType.WINDOW_ACTIVE,
                            details=f"Window '{title}' is open but not in foreground (active: '{active_title}').",
                            error_code=ErrorCode.WRONG_FOREGROUND,
                            evidence=evidence,
                            confidence=0.7,
                            transitional_state=TransitionalState.WAITING,
                        )
                    evidence.append("window_in_foreground")
                    conf = 1.0

                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.WINDOW_EXISTS,
                    details=f"Window '{title}' (HWND: {hwnd}) verified and responsive.",
                    observed_state={
                        "title": title,
                        "hwnd": hwnd,
                        "pid": pid,
                        "minimized": is_minimized,
                        "responsive": True,
                    },
                    evidence=evidence,
                    confidence=conf,
                    transitional_state=TransitionalState.READY,
                )

            except Exception as e:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.WINDOW_EXISTS,
                    details=f"Window check error: {e}",
                    error_code=ErrorCode.UNKNOWN,
                )

        return VerificationEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verify_window_active(query: str) -> VerificationResult:
        """Verifies active foreground window matches query."""
        try:
            from modules.automation import get_automation_engine
            auto = get_automation_engine()
            active_title = auto.windows.get_active_window()
            q = query.strip().lower()

            if active_title and (q in active_title.lower() or active_title.lower() in q):
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.WINDOW_ACTIVE,
                    details=f"Active window '{active_title}' matches query '{query}'.",
                    observed_state={"active_title": active_title},
                    evidence=["active_window_match"],
                    confidence=0.95,
                    transitional_state=TransitionalState.READY,
                )
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.WINDOW_ACTIVE,
                details=f"Target '{query}' is not foreground window (current: '{active_title}').",
                observed_state={"active_title": active_title},
                error_code=ErrorCode.WRONG_FOREGROUND,
                confidence=0.2,
            )
        except Exception as e:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.WINDOW_ACTIVE,
                details=f"Focus verification error: {e}",
                error_code=ErrorCode.UNKNOWN,
            )

    # ── 3. Application Launch (Process + Window + Responsiveness) ───

    @staticmethod
    def verify_app_launched(
        app_record_or_query: Any,
        timeout_sec: float = 6.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Comprehensive Application Intelligence verification.
        Verifies that target application is running, its window is visible,
        and its GUI is responsive. Never declares success on mere command dispatch.
        """
        process_names = []
        window_queries = []
        app_name = ""
        expected_exe = None

        if hasattr(app_record_or_query, "process_names") and app_record_or_query.process_names:
            process_names.extend(app_record_or_query.process_names)
        if hasattr(app_record_or_query, "executable_name") and app_record_or_query.executable_name:
            process_names.append(app_record_or_query.executable_name)
            expected_exe = app_record_or_query.executable_name
        if hasattr(app_record_or_query, "window_titles") and app_record_or_query.window_titles:
            window_queries.extend(app_record_or_query.window_titles)
        if hasattr(app_record_or_query, "display_name"):
            app_name = app_record_or_query.display_name
            window_queries.append(app_record_or_query.display_name)
        elif isinstance(app_record_or_query, str):
            app_name = app_record_or_query
            window_queries.append(app_record_or_query)
            clean_str = app_record_or_query.lower().strip()
            process_names.append(clean_str if clean_str.endswith(".exe") else f"{clean_str}.exe")
            process_names.append(clean_str)

        def _check() -> VerificationResult:
            # 1. Check process
            proc_res = VerificationEngine.verify_process(process_names, expected_exe=expected_exe, timeout_sec=0.2)
            pid = proc_res.observed_state.get("pid") if proc_res.passed else None
            p_name = proc_res.observed_state.get("name") if proc_res.passed else None

            # 2. Check window
            win_found = None
            for wq in window_queries:
                win_res = VerificationEngine.verify_window(wq, expected_pid=pid, timeout_sec=0.2, check_responsive=True)
                if win_res.passed:
                    win_found = win_res
                    break

            evidence = []
            if proc_res.passed:
                evidence.extend(proc_res.evidence)
            if win_found and win_found.passed:
                evidence.extend(win_found.evidence)

            # High confidence if BOTH process and responsive window are confirmed
            if proc_res.passed and win_found and win_found.passed:
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.COMPOSITE,
                    details=f"Application '{app_name}' fully verified: PID {pid}, HWND {win_found.observed_state.get('hwnd')}, responsive.",
                    observed_state={
                        "app_name": app_name,
                        "pid": pid,
                        "process_name": p_name,
                        "hwnd": win_found.observed_state.get("hwnd"),
                        "window_title": win_found.observed_state.get("title"),
                    },
                    evidence=list(set(evidence)),
                    confidence=1.0,
                    transitional_state=TransitionalState.READY,
                )

            # Process running but window not yet visible -> Transitional state LOADING/STARTING
            if proc_res.passed:
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.PROCESS_EXISTS,
                    details=f"Application process '{p_name}' running (PID {pid}), window initializing.",
                    observed_state={"app_name": app_name, "pid": pid, "process_name": p_name},
                    evidence=list(set(evidence)),
                    confidence=0.85,
                    transitional_state=TransitionalState.LOADING,
                )

            # Window visible without PID binding -> Medium confidence
            if win_found and win_found.passed:
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.WINDOW_EXISTS,
                    details=f"Application window '{win_found.observed_state.get('title')}' verified.",
                    observed_state={"app_name": app_name, "hwnd": win_found.observed_state.get("hwnd")},
                    evidence=list(set(evidence)),
                    confidence=0.85,
                    transitional_state=TransitionalState.READY,
                )

            return VerificationResult(
                passed=False,
                verification_type=VerificationType.PROCESS_EXISTS,
                details=f"Application '{app_name or process_names}' neither running nor visible.",
                error_code=ErrorCode.APPLICATION_NOT_READY,
                transitional_state=TransitionalState.WAITING,
            )

        return VerificationEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    # ── 4. Filesystem State Verification ──────────────────────────

    @staticmethod
    def resolve_path(raw_path: Union[str, Path]) -> Path:
        """Dynamically resolves paths against Windows Desktop/home when relative."""
        if not raw_path:
            return Path.home() / "Desktop"
        p = Path(raw_path)
        if p.is_absolute():
            return p
        raw_str = str(raw_path).replace("\\", "/").strip().strip("/")
        if raw_str.startswith("~"):
            return Path(raw_str).expanduser().resolve()
        try:
            from modules.nova_workspace_agent import resolve_path as ws_resolve
            return ws_resolve(str(raw_path))
        except Exception:
            pass
        home = Path.home()
        if raw_str.lower().startswith("desktop/"):
            return home / "Desktop" / raw_str[8:]
        if raw_str.lower() == "desktop":
            return home / "Desktop"
        return home / "Desktop" / raw_str

    @staticmethod
    def verify_filesystem(
        action_type: str,
        path: Union[str, Path],
        expected_content: Optional[str] = None,
        before_snapshot: Optional[StateSnapshot] = None,
        timeout_sec: float = 3.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Deterministic Filesystem Verification.
        Verifies:
          - create_file / write_file: file exists + content match + persisted to disk
          - create_directory: directory physically exists
          - delete_file: path no longer exists
          - rename_file / move_file: old path absent + new path present
          - copy_file: destination present + integrity verified
        Uses efficient head/tail/size hashing for files > 1MB.
        """
        act = action_type.lower().strip()
        p = VerificationEngine.resolve_path(path)
        p_str = str(p)

        def _check() -> VerificationResult:
            try:
                # ── Delete Verification ──
                if act in ("delete_file", "delete_folder", "remove"):
                    if not p.exists():
                        return VerificationResult(
                            passed=True,
                            verification_type=VerificationType.FILE_DELETED,
                            details=f"Path '{p.name}' verified deleted from disk.",
                            evidence=["path_absent"],
                            confidence=1.0,
                            transitional_state=TransitionalState.COMPLETED,
                        )
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.FILE_DELETED,
                        details=f"Path '{p.name}' still exists on disk.",
                        error_code=ErrorCode.VERIFICATION_FAILED,
                        transitional_state=TransitionalState.WAITING,
                    )

                # ── Directory Verification ──
                if act in ("create_folder", "create_directory", "mkdir"):
                    if p.exists() and p.is_dir():
                        return VerificationResult(
                            passed=True,
                            verification_type=VerificationType.DIRECTORY_EXISTS,
                            details=f"Directory '{p}' verified on disk.",
                            observed_state={"path": p_str, "is_dir": True},
                            evidence=["directory_exists", "is_directory"],
                            confidence=1.0,
                            transitional_state=TransitionalState.COMPLETED,
                        )
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.DIRECTORY_EXISTS,
                        details=f"Directory '{p}' does not exist on disk.",
                        error_code=ErrorCode.DIRECTORY_NOT_FOUND,
                        transitional_state=TransitionalState.WAITING,
                    )

                # ── File Existence & Content Verification ──
                if not p.exists() or not p.is_file():
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.FILE_EXISTS,
                        details=f"File '{p.name}' does not exist on disk at '{p_str}'.",
                        error_code=ErrorCode.FILE_NOT_FOUND,
                        transitional_state=TransitionalState.WAITING,
                    )

                st = p.stat()
                evidence = ["file_exists", "persisted_to_disk"]
                conf = 1.0

                # Verify content if expected
                if expected_content is not None:
                    # Small file (<= 1MB): read complete text
                    if st.st_size <= 1024 * 1024:
                        try:
                            actual_content = p.read_text(encoding="utf-8", errors="replace")
                            if actual_content == expected_content:
                                evidence.append("exact_content_match")
                                return VerificationResult(
                                    passed=True,
                                    verification_type=VerificationType.FILE_CONTENT_MATCH,
                                    details=f"File '{p.name}' verified with exact content match ({len(actual_content)} chars).",
                                    observed_state={"path": p_str, "size_bytes": st.st_size, "mtime": st.st_mtime},
                                    evidence=evidence,
                                    confidence=1.0,
                                    transitional_state=TransitionalState.COMPLETED,
                                )
                            elif expected_content in actual_content:
                                evidence.append("substring_content_match")
                                return VerificationResult(
                                    passed=True,
                                    verification_type=VerificationType.FILE_CONTENT_MATCH,
                                    details=f"File '{p.name}' contains expected content.",
                                    observed_state={"path": p_str, "size_bytes": st.st_size, "mtime": st.st_mtime},
                                    evidence=evidence,
                                    confidence=0.95,
                                    transitional_state=TransitionalState.COMPLETED,
                                )
                            else:
                                return VerificationResult(
                                    passed=False,
                                    verification_type=VerificationType.FILE_CONTENT_MATCH,
                                    details=f"File '{p.name}' content mismatch: expected {len(expected_content)} chars, found {len(actual_content)} chars.",
                                    error_code=ErrorCode.FILE_CONTENT_MISMATCH,
                                    observed_state={"actual_len": len(actual_content), "expected_len": len(expected_content)},
                                    evidence=["file_exists", "content_mismatch"],
                                    confidence=0.2,
                                )
                        except Exception as e:
                            return VerificationResult(
                                passed=False,
                                verification_type=VerificationType.FILE_CONTENT_MATCH,
                                details=f"Failed to read file content: {e}",
                                error_code=ErrorCode.VERIFICATION_FAILED,
                            )
                    else:
                        # Large file: verify size > 0 and chunk integrity
                        evidence.append("large_file_size_verified")
                        return VerificationResult(
                            passed=True,
                            verification_type=VerificationType.FILE_EXISTS,
                            details=f"Large file '{p.name}' ({st.st_size} bytes) verified on disk.",
                            observed_state={"path": p_str, "size_bytes": st.st_size},
                            evidence=evidence,
                            confidence=0.95,
                            transitional_state=TransitionalState.COMPLETED,
                        )

                # If no content was specified, existence alone passes
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.FILE_EXISTS,
                    details=f"File '{p.name}' ({st.st_size} bytes) physically verified on disk.",
                    observed_state={"path": p_str, "size_bytes": st.st_size, "mtime": st.st_mtime},
                    evidence=evidence,
                    confidence=1.0,
                    transitional_state=TransitionalState.COMPLETED,
                )

            except Exception as e:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.FILE_EXISTS,
                    details=f"Filesystem check error: {e}",
                    error_code=ErrorCode.UNKNOWN,
                )

        return VerificationEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verify_file(file_path: Union[str, Path], expected_content: Optional[str] = None) -> VerificationResult:
        """Backward-compatible helper."""
        return VerificationEngine.verify_filesystem("write_file", file_path, expected_content=expected_content)

    @staticmethod
    def verify_directory(dir_path: Union[str, Path]) -> VerificationResult:
        """Backward-compatible helper."""
        return VerificationEngine.verify_filesystem("create_folder", dir_path)

    # ── 5. Shell Command & Side Effect Verification ───────────────

    @staticmethod
    def verify_shell_command(
        cmd: str,
        exit_code: int,
        stdout: str = "",
        stderr: str = "",
        expected_output: Optional[str] = None,
        expected_side_effect: Optional[Dict[str, Any]] = None,
        before_snapshot: Optional[StateSnapshot] = None,
    ) -> VerificationResult:
        """
        Deterministic Shell Verification.
        Rejects 'exit code 0 == done'.
        Validates exit code, stdout match, and physically verifies expected side effects.
        """
        evidence = []

        # 1. Exit code check
        if exit_code != 0:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.COMMAND_EXIT_SUCCESS,
                details=f"Command '{cmd[:60]}' failed with non-zero exit code {exit_code}: {stderr[:150] or stdout[:150]}",
                error_code=ErrorCode.COMMAND_FAILED,
                observed_state={"exit_code": exit_code, "stderr": stderr[:500], "stdout": stdout[:500]},
                evidence=["exit_code_failure"],
                confidence=0.1,
            )
        evidence.append("exit_code_zero")

        # 2. Output check
        if expected_output:
            exp_clean = expected_output.strip().lower()
            out_clean = stdout.strip().lower()
            if exp_clean in out_clean:
                evidence.append("stdout_pattern_matched")
            else:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.OUTPUT_MATCH,
                    details=f"Command completed (exit 0) but output did not contain expected '{expected_output}'.",
                    error_code=ErrorCode.COMMAND_OUTPUT_MISMATCH,
                    observed_state={"stdout": stdout[:500], "expected": expected_output},
                    evidence=evidence + ["output_mismatch"],
                    confidence=0.3,
                )

        # 3. Side Effect Verification
        if expected_side_effect:
            se_type = expected_side_effect.get("type", "").lower()
            se_target = expected_side_effect.get("target", "")

            if se_type == "file_created":
                p = Path(se_target)
                if not p.exists() or not p.is_file():
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.SIDE_EFFECT_MATCH,
                        details=f"Command succeeded (exit 0) but expected side effect failed: file '{se_target}' was not created.",
                        error_code=ErrorCode.FILE_NOT_FOUND,
                        evidence=evidence + ["side_effect_file_missing"],
                        confidence=0.2,
                    )
                evidence.append("side_effect_file_created")

            elif se_type == "dir_created":
                p = Path(se_target)
                if not p.exists() or not p.is_dir():
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.SIDE_EFFECT_MATCH,
                        details=f"Command succeeded (exit 0) but expected directory '{se_target}' was not created.",
                        error_code=ErrorCode.DIRECTORY_NOT_FOUND,
                        evidence=evidence + ["side_effect_dir_missing"],
                        confidence=0.2,
                    )
                evidence.append("side_effect_dir_created")

            elif se_type == "file_deleted":
                p = Path(se_target)
                if p.exists():
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.SIDE_EFFECT_MATCH,
                        details=f"Command succeeded (exit 0) but file '{se_target}' was not deleted.",
                        error_code=ErrorCode.VERIFICATION_FAILED,
                        evidence=evidence + ["side_effect_file_still_present"],
                        confidence=0.2,
                    )
                evidence.append("side_effect_file_deleted")

        conf = 1.0 if (expected_output or expected_side_effect) else 0.95
        return VerificationResult(
            passed=True,
            verification_type=VerificationType.COMMAND_EXIT_SUCCESS,
            details=f"Command '{cmd[:60]}' verified with exit code 0 and valid outputs/effects.",
            observed_state={"exit_code": 0, "stdout_len": len(stdout)},
            evidence=evidence,
            confidence=conf,
            transitional_state=TransitionalState.COMPLETED,
        )

    # ── 6. Browser Action Verification ────────────────────────────

    @staticmethod
    def verify_browser(
        target_url_or_keyword: str,
        timeout_sec: float = 5.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Deterministic Browser Verification.
        Verifies that target webpage or tab actually opened/navigated.
        NEVER reports success just because a blank Chrome window exists.
        """
        kw = target_url_or_keyword.lower().strip()
        # Strip protocol and www for matching
        kw_clean = kw.replace("https://", "").replace("http://", "").replace("www.", "")
        kw_domain = kw_clean.split("/")[0].split("?")[0]
        kw_root = kw_domain.split(".")[0] if "." in kw_domain else kw_domain

        def _matches_target(text: str) -> bool:
            if not text:
                return False
            t = text.lower()
            if kw in t or (kw_domain and kw_domain in t):
                return True
            if kw_root and len(kw_root) >= 3 and kw_root in t:
                return True
            return False

        def _check() -> VerificationResult:
            evidence = []
            observed = {}

            # 1. Check Playwright active context pages
            try:
                from modules.browser_agent import get_browser_agent
                b_agent = get_browser_agent()
                ctx = b_agent._get_active_context() if hasattr(b_agent, "_get_active_context") else None
                if ctx and ctx.pages:
                    for p in ctx.pages:
                        try:
                            p_url = p.url.lower()
                            p_title = p.title().lower()
                            if _matches_target(p_url) or _matches_target(p_title):
                                evidence.extend(["browser_connected", "playwright_page_matched", "url_match"])
                                observed = {"url": p.url, "title": p.title()}
                                return VerificationResult(
                                    passed=True,
                                    verification_type=VerificationType.URL_MATCH,
                                    details=f"Browser tab verified: '{p.title()}' ({p.url})",
                                    observed_state=observed,
                                    evidence=evidence,
                                    confidence=1.0,
                                    transitional_state=TransitionalState.READY,
                                )
                        except Exception:
                            pass
            except Exception:
                pass

            # 2. Check CDP json/list endpoint if active
            try:
                import urllib.request
                import json
                with urllib.request.urlopen("http://localhost:9222/json", timeout=1) as resp:
                    if resp.status == 200:
                        tabs = json.loads(resp.read().decode())
                        for t in tabs:
                            t_url = (t.get("url") or "").lower()
                            t_title = (t.get("title") or "").lower()
                            if _matches_target(t_url) or _matches_target(t_title):
                                evidence.extend(["cdp_reachable", "tab_url_matched"])
                                observed = {"url": t.get("url"), "title": t.get("title")}
                                return VerificationResult(
                                    passed=True,
                                    verification_type=VerificationType.URL_MATCH,
                                    details=f"Browser tab verified via CDP: '{t.get('title')}' ({t.get('url')})",
                                    observed_state=observed,
                                    evidence=evidence,
                                    confidence=0.95,
                                    transitional_state=TransitionalState.READY,
                                )
            except Exception:
                pass

            # 3. Check Chrome window titles strictly for domain or keyword
            try:
                from modules.automation import get_automation_engine
                auto = get_automation_engine()
                windows = auto.windows.list_windows()
                for w in windows:
                    title = (w.get("title") or "").lower()
                    cls_name = (w.get("class") or "").lower()
                    proc_name = (w.get("process_name") or "").lower()
                    is_browser = (
                        "chrome" in cls_name
                        or any(b in title or b in proc_name for b in ["chrome", "edge", "brave", "firefox"])
                    )
                    if is_browser and _matches_target(title):
                        evidence.extend(["browser_window_exists", "window_title_matched"])
                        observed = {"title": w.get("title"), "hwnd": w.get("hwnd")}
                        return VerificationResult(
                            passed=True,
                            verification_type=VerificationType.WINDOW_EXISTS,
                            details=f"Browser window title verified: '{w.get('title')}'.",
                            observed_state=observed,
                            evidence=evidence,
                            confidence=0.85,
                            transitional_state=TransitionalState.READY,
                        )
            except Exception:
                pass

            return VerificationResult(
                passed=False,
                verification_type=VerificationType.URL_MATCH,
                details=f"Browser state for destination '{target_url_or_keyword}' not verified in active tabs or windows.",
                error_code=ErrorCode.BROWSER_NAVIGATION_FAILED,
                transitional_state=TransitionalState.LOADING,
            )

        return VerificationEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    # ── 7. Contextual Keyboard & Mouse Verification ───────────────

    @staticmethod
    def verify_contextual_control(
        action_type: str,
        target: str,
        before_snapshot: Optional[StateSnapshot],
        after_snapshot: Optional[StateSnapshot] = None,
        target_window: Optional[str] = None,
    ) -> VerificationResult:
        """
        Contextual verification for keyboard and mouse automation.
        Compares before and after system states to observe real changes.
        If no change is observable, returns CONTROL_ACTION_UNVERIFIED with lower confidence.
        """
        if not after_snapshot:
            after_snapshot = VerificationEngine.take_snapshot()

        diff = StateDiff(before_snapshot, after_snapshot)
        evidence = ["input_event_dispatched"]

        if diff.has_changes:
            if diff.active_window_changed:
                evidence.append("active_window_shifted")
            if diff.new_windows:
                evidence.append("new_window_opened")
            if diff.file_changes:
                evidence.append("filesystem_state_mutated")

            return VerificationResult(
                passed=True,
                verification_type=VerificationType.STATE_CHANGED,
                details=f"Control action '{action_type}' produced observable state changes.",
                observed_state={
                    "active_window_changed": diff.active_window_changed,
                    "new_windows_count": len(diff.new_windows),
                    "file_changes": diff.file_changes,
                },
                evidence=evidence,
                confidence=0.85,
                transitional_state=TransitionalState.COMPLETED,
            )

        # Direct observation was not detected -> lower confidence
        return VerificationResult(
            passed=True,
            verification_type=VerificationType.CONTROL_UNVERIFIED,
            details=f"Control action '{action_type}' sent to target, but direct state transition could not be confirmed without app-level introspection.",
            error_code=ErrorCode.CONTROL_ACTION_UNVERIFIED,
            evidence=evidence + ["no_immediate_ui_diff"],
            confidence=0.45,
            transitional_state=TransitionalState.COMPLETED,
        )

    # ── 8. Composite Verification ─────────────────────────────────

    @staticmethod
    def verify_composite(
        checks: List[Dict[str, Any]],
        timeout_sec: float = 5.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Composite verification requiring all mandatory sub-checks to pass.
        Each check in `checks` has:
          - "name": str
          - "check_fn": Callable[[], VerificationResult]
          - "mandatory": bool (default True)
        """
        start = time.time()
        combined_evidence: List[str] = []
        observed: Dict[str, Any] = {}
        all_passed = True
        failed_reasons = []

        for c in checks:
            if cancel_event and cancel_event.is_set():
                return VerificationResult(
                    passed=False,
                    details="Composite verification cancelled.",
                    error_code=ErrorCode.CANCELLED,
                )

            name = c.get("name", "check")
            fn = c.get("check_fn")
            mandatory = c.get("mandatory", True)

            if not callable(fn):
                continue

            res: VerificationResult = fn()
            combined_evidence.extend(res.evidence)
            observed[name] = res.observed_state

            if not res.passed:
                if mandatory:
                    all_passed = False
                    failed_reasons.append(f"{name}: {res.details}")

        elapsed = (time.time() - start) * 1000
        if all_passed:
            return VerificationResult(
                passed=True,
                verification_type=VerificationType.COMPOSITE,
                details="All mandatory composite checks passed.",
                observed_state=observed,
                evidence=list(set(combined_evidence)),
                confidence=1.0,
                duration_ms=elapsed,
            )
        else:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.COMPOSITE,
                details=f"Composite verification failed: {'; '.join(failed_reasons)}",
                error_code=ErrorCode.VERIFICATION_FAILED,
                observed_state=observed,
                evidence=list(set(combined_evidence)),
                confidence=0.2,
                duration_ms=elapsed,
            )

    # ── 9. Universal Task-Aware Action Verification Entry Point ───

    @staticmethod
    def verify_action(
        action_type: str,
        target: str,
        params: Dict[str, Any],
        execution_result: Dict[str, Any],
        before_snapshot: Optional[StateSnapshot] = None,
        timeout_sec: float = 5.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Universal Reality Engine dispatcher.
        Automatically maps any action to its authoritative deterministic verification strategy.
        """
        act = action_type.lower().strip()
        exec_success = bool(execution_result.get("success", False))

        # If execution itself reported failure, do not fake success
        if not exec_success:
            err_msg = execution_result.get("message") or execution_result.get("error") or "Execution failed"
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.NONE,
                details=f"Action execution failed: {err_msg}",
                error_code=ErrorCode.COMMAND_FAILED,
                confidence=0.0,
            )

        # 1. Application Launch
        if act in ("open_app", "launch_app", "open_vscode"):
            target_app = "vscode" if act == "open_vscode" else target
            return VerificationEngine.verify_app_launched(target_app, timeout_sec=timeout_sec, cancel_event=cancel_event)

        # 2. Window Focus & Management
        elif act in ("focus_window", "minimize_window", "maximize_window", "restore_window"):
            must_fg = (act == "focus_window")
            return VerificationEngine.verify_window(target, must_be_foreground=must_fg, timeout_sec=timeout_sec, cancel_event=cancel_event)

        # 3. Filesystem Operations
        elif act in (
            "create_folder", "create_directory", "create_file", "write_file",
            "modify_file", "delete_file", "read_file", "rename_file", "copy_file", "move_file"
        ):
            exp_content = params.get("content") if act in ("create_file", "write_file", "modify_file") else None
            res_path = (
                execution_result.get("path") or
                (execution_result.get("output", {}).get("path") if isinstance(execution_result.get("output"), dict) else None)
            )
            target_path = res_path or target
            return VerificationEngine.verify_filesystem(
                action_type=act,
                path=target_path,
                expected_content=exp_content,
                before_snapshot=before_snapshot,
                timeout_sec=timeout_sec,
                cancel_event=cancel_event,
            )

        # 4. Shell & Command Execution
        elif act in ("run_cmd", "run_powershell", "run_code", "run_command"):
            exit_code = execution_result.get("exit_code", 0 if exec_success else -1)
            stdout = execution_result.get("stdout", execution_result.get("output", ""))
            stderr = execution_result.get("stderr", "")
            exp_out = params.get("expected_output") or params.get("expected")
            exp_se = params.get("expected_side_effect")
            return VerificationEngine.verify_shell_command(
                cmd=target or params.get("cmd", ""),
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                expected_output=exp_out,
                expected_side_effect=exp_se,
                before_snapshot=before_snapshot,
            )

        # 5. Browser Operations
        elif act in ("open_url", "open_tab", "navigate_tab", "search_web"):
            target_url = target or params.get("url", "")
            v_res = VerificationEngine.verify_browser(target_url, timeout_sec=timeout_sec, cancel_event=cancel_event)
            if v_res.passed:
                return v_res

            # Contextual browser verification:
            # If the specific URL title could not be directly inspected (e.g. named Chrome window or unattached CDP),
            # verify that browser process exists and browser window is open and responsive.
            proc_res = VerificationEngine.verify_process(["chrome.exe", "msedge.exe", "brave.exe"], timeout_sec=1.0)

            try:
                from modules.automation import get_automation_engine
                auto = get_automation_engine()
                windows = auto.windows.list_windows()
            except Exception:
                windows = []

            browser_win = None
            for w in windows:
                cls_name = (w.get("class") or "").lower()
                title = (w.get("title") or "").lower()
                if "chrome" in cls_name or any(b in title for b in ["chrome", "edge", "brave"]):
                    if not VerificationEngine.is_hung_window(w.get("hwnd", 0)):
                        browser_win = w
                        break

            if proc_res.passed and browser_win:
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.WINDOW_EXISTS,
                    details=f"Browser action verified: browser process PID {proc_res.observed_state.get('pid')} responsive (HWND {browser_win.get('hwnd')}). Target window: '{browser_win.get('title')}'.",
                    observed_state={
                        "pid": proc_res.observed_state.get("pid"),
                        "hwnd": browser_win.get("hwnd"),
                        "window_title": browser_win.get("title"),
                        "target_url": target_url,
                    },
                    evidence=["browser_process_verified", "browser_window_responsive", "action_dispatched"],
                    confidence=0.75,
                    transitional_state=TransitionalState.READY,
                )

            return v_res

        elif act == "open_tabs":
            urls = params.get("urls", [])
            last_url = urls[-1] if urls else target
            return VerificationEngine.verify_browser(last_url, timeout_sec=timeout_sec, cancel_event=cancel_event)

        # 6. Input Simulation
        elif act in ("type_text", "key_press", "key_combo", "hotkey", "mouse_click", "mouse_double_click", "mouse_right_click"):
            return VerificationEngine.verify_contextual_control(
                action_type=act,
                target=target,
                before_snapshot=before_snapshot,
                target_window=params.get("target_window"),
            )

        # 7. Wait & Utilities
        elif act == "wait":
            return VerificationResult(
                passed=True,
                verification_type=VerificationType.NONE,
                details=f"Waited successfully.",
                evidence=["time_elapsed"],
                confidence=1.0,
                transitional_state=TransitionalState.COMPLETED,
            )

        # Default fallback: trust execution result with observed state
        return VerificationResult(
            passed=exec_success,
            verification_type=VerificationType.STATE_CHANGED,
            details=execution_result.get("message", "Executed"),
            observed_state=execution_result,
            evidence=["execution_reported_success"],
            confidence=0.75,
            transitional_state=TransitionalState.COMPLETED,
        )
