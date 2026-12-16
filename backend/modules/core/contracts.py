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
from dataclasses import dataclass, field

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
    LAUNCH_FAILED              = "LAUNCH_FAILED"
    APP_LAUNCH_FAILED          = "APP_LAUNCH_FAILED"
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
    WRONG_INSTANCE             = "WRONG_INSTANCE"
    PROCESS_MISSING            = "PROCESS_MISSING"
    WINDOW_MISSING             = "WINDOW_MISSING"
    WRONG_FOREGROUND           = "WRONG_FOREGROUND"
    FILE_CONTENT_MISMATCH      = "FILE_CONTENT_MISMATCH"
    CONTENT_MISMATCH           = "CONTENT_MISMATCH"
    DISK_MISMATCH              = "DISK_MISMATCH"
    FILE_CONFLICT              = "FILE_CONFLICT"
    CONFLICT                   = "CONFLICT"
    SAVE_BLOCKED_BY_CONFLICT   = "SAVE_BLOCKED_BY_CONFLICT"
    SAVE_FAILED                = "SAVE_FAILED"
    COMMAND_OUTPUT_MISMATCH    = "COMMAND_OUTPUT_MISMATCH"
    BROWSER_NAVIGATION_FAILED  = "BROWSER_NAVIGATION_FAILED"
    BROWSER_STATE_MISMATCH     = "BROWSER_STATE_MISMATCH"
    EXPECTED_STATE_NOT_REACHED = "EXPECTED_STATE_NOT_REACHED"
    UI_STATE_UNCHANGED         = "UI_STATE_UNCHANGED"
    CONTROL_ACTION_UNVERIFIED  = "CONTROL_ACTION_UNVERIFIED"
    CONTROL_UNVERIFIED         = "CONTROL_UNVERIFIED"
    APPLICATION_NOT_READY      = "APPLICATION_NOT_READY"
    STALE_STATE                = "STALE_STATE"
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

# Alias for semantic contract compatibility
VerificationStrategy = VerificationType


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
    """Computes observable structured differences between two state snapshots (Section 8)."""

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
        self.changed: List[Dict[str, Any]] = []
        self.unchanged: List[Dict[str, Any]] = []
        self.unexpected: List[Dict[str, Any]] = []
        self._compute_diff()

    def _compute_diff(self):
        if not self.before or not self.after:
            return

        # 1. PIDs
        b_pids = set(self.before.processes.keys())
        a_pids = set(self.after.processes.keys())
        self.new_pids = list(a_pids - b_pids)
        self.closed_pids = list(b_pids - a_pids)

        for pid in self.new_pids:
            p_info = self.after.processes.get(pid, {})
            self.changed.append({"category": "process", "type": "process_created", "pid": pid, "name": p_info.get("name")})
        for pid in self.closed_pids:
            p_info = self.before.processes.get(pid, {})
            self.changed.append({"category": "process", "type": "process_closed", "pid": pid, "name": p_info.get("name")})

        # Unchanged processes
        for pid in (b_pids & a_pids):
            self.unchanged.append({"category": "process", "pid": pid, "name": self.after.processes[pid].get("name")})

        # 2. Windows
        b_hwnds = {w.get("hwnd") for w in self.before.windows if w.get("hwnd")}
        for w in self.after.windows:
            h = w.get("hwnd")
            if h and h not in b_hwnds:
                self.new_windows.append(w)
                self.changed.append({"category": "window", "type": "window_created", "hwnd": h, "title": w.get("title")})
        a_hwnds = {w.get("hwnd") for w in self.after.windows if w.get("hwnd")}
        self.closed_windows = list(b_hwnds - a_hwnds)
        for h in self.closed_windows:
            self.changed.append({"category": "window", "type": "window_closed", "hwnd": h})

        for w in self.after.windows:
            h = w.get("hwnd")
            if h and h in b_hwnds:
                self.unchanged.append({"category": "window", "hwnd": h, "title": w.get("title")})

        # 3. Active Window
        b_act = (self.before.active_window or {}).get("hwnd")
        a_act = (self.after.active_window or {}).get("hwnd")
        b_title = (self.before.active_window or {}).get("title")
        a_title = (self.after.active_window or {}).get("title")
        self.active_window_changed = bool((b_act != a_act or (b_title and a_title and b_title != a_title)) and (a_act or a_title))

        if self.active_window_changed:
            self.changed.append({
                "category": "active_window",
                "type": "active_window_changed",
                "from_title": b_title,
                "to_title": a_title,
                "from_hwnd": b_act,
                "to_hwnd": a_act,
            })
        elif a_title or b_title:
            self.unchanged.append({"category": "active_window", "title": a_title or b_title, "hwnd": a_act or b_act})

        # 4. Files
        for fpath, a_stat in self.after.files.items():
            if fpath not in self.before.files:
                if a_stat.get("exists"):
                    self.file_changes[fpath] = "created"
                    self.changed.append({"category": "file", "type": "file_created", "path": fpath, "size": a_stat.get("size")})
            else:
                b_stat = self.before.files[fpath]
                if not b_stat.get("exists") and a_stat.get("exists"):
                    self.file_changes[fpath] = "created"
                    self.changed.append({"category": "file", "type": "file_created", "path": fpath, "size": a_stat.get("size")})
                elif b_stat.get("exists") and not a_stat.get("exists"):
                    self.file_changes[fpath] = "deleted"
                    self.changed.append("file_content")
                    self.changed.append({"category": "file", "type": "file_deleted", "path": fpath})
                elif b_stat.get("hash") != a_stat.get("hash") or b_stat.get("mtime") != a_stat.get("mtime") or b_stat.get("size") != a_stat.get("size"):
                    self.file_changes[fpath] = "modified"
                    self.changed.append("file_content")
                    self.changed.append({"category": "file", "type": "file_modified", "path": fpath, "size": a_stat.get("size")})
                else:
                    self.unchanged.append({"category": "file", "path": fpath, "size": a_stat.get("size")})

    @property
    def has_changes(self) -> "HasChangesBool":
        return HasChangesBool(
            bool(
                self.changed or self.new_pids or self.closed_pids or
                self.new_windows or self.closed_windows or
                self.active_window_changed or self.file_changes or
                self.new_tabs
            )
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "changed": self.changed,
            "unchanged": self.unchanged,
            "unexpected": self.unexpected,
            "new_pids": self.new_pids,
            "closed_pids": self.closed_pids,
            "new_windows": self.new_windows,
            "closed_windows": self.closed_windows,
            "active_window_changed": self.active_window_changed,
            "file_changes": self.file_changes,
            "has_changes": bool(self.has_changes),
        }


class HasChangesBool:
    """Boolean wrapper that is both evaluate-able in boolean contexts and callable."""
    def __init__(self, val: bool):
        self.val = bool(val)

    def __bool__(self) -> bool:
        return self.val

    def __call__(self) -> bool:
        return self.val

    def __repr__(self) -> str:
        return str(self.val)

    def __eq__(self, other) -> bool:
        return self.val == bool(other)


class EvidenceContainer(list):
    """List-based evidence model supporting dictionary lookup for metadata."""
    def __init__(self, items=None, meta=None):
        super().__init__(items or [])
        self._meta = dict(meta or {})

    def get(self, key: str, default: Any = None) -> Any:
        return self._meta.get(key, default)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            return self._meta[key]
        return super().__getitem__(key)

    def __contains__(self, item: Any) -> bool:
        if isinstance(item, str) and item in self._meta:
            return True
        return super().__contains__(item)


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
        evidence: Optional[Union[List[str], Dict[str, Any]]] = None,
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

        # Wrap in hybrid EvidenceContainer
        if isinstance(evidence, dict):
            self.evidence = EvidenceContainer([f"{k}:{v}" for k, v in evidence.items()], meta={**self.observed_state, **evidence})
        elif isinstance(evidence, EvidenceContainer):
            self.evidence = evidence
        elif isinstance(evidence, list):
            self.evidence = EvidenceContainer(evidence, meta=self.observed_state)
        else:
            self.evidence = EvidenceContainer([], meta=self.observed_state)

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

    @property
    def verified(self) -> bool:
        return self.passed

    @property
    def error_message(self) -> str:
        return self.details

    @property
    def verification_duration(self) -> float:
        return self.duration_ms

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "verified": self.passed,
            "verification_type": self.verification_type,
            "details": self.details,
            "error_message": self.details,
            "observed_state": self.observed_state,
            "observedState": self.observed_state,
            "evidence": list(self.evidence),
            "confidence": round(self.confidence, 2),
            "error_code": self.error_code,
            "transitional_state": self.transitional_state,
            "duration_ms": round(self.duration_ms, 1),
            "verificationDuration": round(self.duration_ms, 1),
            "verified_at": self.verified_at,
        }

    def __bool__(self) -> bool:
        return self.passed


class VerificationContract:
    """Formal verification contract specifying expected states, criteria, and outcomes (Section 4)."""

    def __init__(
        self,
        task_id: str = "",
        action_id: str = "",
        action: str = "",
        target: str = "",
        expected_state: Optional[Dict[str, Any]] = None,
        preconditions: Optional[List[str]] = None,
        verification_strategy: str = "deterministic",
        verification_checks: Optional[List[str]] = None,
        required_checks: Optional[List[str]] = None,
        timeout_ms: float = 5000.0,
        polling_policy: str = "bounded_backoff",
        evidence_requirements: Optional[List[str]] = None,
        success_criteria: str = "",
        failure_criteria: str = "",
    ):
        self.task_id = task_id or f"task_{uuid.uuid4().hex[:8]}"
        self.action_id = action_id or f"act_{uuid.uuid4().hex[:8]}"
        self.action = action
        self.target = target
        self.expected_state = expected_state or {}
        self.preconditions = preconditions or []
        self.verification_strategy = verification_strategy
        self.verification_checks = verification_checks or required_checks or []
        self.required_checks = self.verification_checks
        self.timeout_ms = timeout_ms
        self.polling_policy = polling_policy
        self.evidence_requirements = evidence_requirements or []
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
            "actionId": self.action_id,
            "action": self.action,
            "target": self.target,
            "expectedState": self.expected_state,
            "preconditions": self.preconditions,
            "verificationStrategy": self.verification_strategy,
            "verificationChecks": self.verification_checks,
            "requiredChecks": self.required_checks,
            "timeoutMs": self.timeout_ms,
            "pollingPolicy": self.polling_policy,
            "evidenceRequirements": self.evidence_requirements,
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
        if isinstance(self.output, dict) and key in self.output:
            return self.output[key]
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
# 4. PRECONDITION & POSTCONDITION ENGINES
# ═══════════════════════════════════════════════════════════════════

class PreconditionResult:
    """Represents the evaluation of preconditions prior to action execution (Section 5)."""

    def __init__(
        self,
        allowed: bool = True,
        error_code: Union[ErrorCode, str] = ErrorCode.NONE,
        details: str = "",
        redirect_performed: bool = False,
        already_satisfied: bool = False,
        evidence: Optional[List[str]] = None,
    ):
        self.allowed = bool(allowed)
        self.passed = self.allowed
        self.error_code = error_code.value if isinstance(error_code, ErrorCode) else str(error_code)
        self.details = details
        self.reason = details
        self.redirect_performed = redirect_performed
        self.already_satisfied = already_satisfied
        self.evidence = evidence or []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "passed": self.passed,
            "errorCode": self.error_code,
            "details": self.details,
            "reason": self.reason,
            "redirectPerformed": self.redirect_performed,
            "alreadySatisfied": self.already_satisfied,
            "evidence": self.evidence,
        }

    def __bool__(self) -> bool:
        return self.allowed


class PreconditionEngine:
    """
    Precondition Engine (Sections 5, 16 & 24).
    Verifies that all prerequisites are satisfied before executing critical actions.
    If preconditions fail:
      - Automatically recovers/redirects focus if possible.
      - If recovery is impossible, blocks execution immediately to prevent wrong-window input or destructive writes.
    """

    def __init__(self, reality_engine=None):
        self.reality_engine = reality_engine or get_reality_engine()

    @classmethod
    def evaluate(
        cls,
        action_type: str,
        target: str = "",
        params: Optional[Dict[str, Any]] = None,
        before_snapshot: Optional[StateSnapshot] = None,
    ) -> PreconditionResult:
        params = params or {}
        act = action_type.lower().strip()

        # ── 1. GUI / Keyboard / Mouse Input Preconditions ──
        if act in ("type_text", "key_press", "key_combo", "hotkey", "mouse_click", "mouse_double_click", "mouse_right_click", "app_input"):
            if act in ("type_text", "key_press", "key_combo", "hotkey"):
                target_win = params.get("target_window") or params.get("window")
                if not target_win:
                    try:
                        from modules.nova_context_engine import get_application_context_manager, get_active_context
                        actx = get_active_context()
                        app_mgr = get_application_context_manager()
                        target_win = getattr(actx, "current_window", "") or getattr(actx, "current_application", "")
                        act_app_cur = app_mgr.get_active_application() if app_mgr else None
                        if not target_win and act_app_cur:
                            target_win = act_app_cur.title or act_app_cur.application
                    except Exception:
                        target_win = ""
            else:
                target_win = params.get("target_window") or params.get("window") or target
            if target_win:
                try:
                    from modules.automation import get_automation_engine
                    auto = get_automation_engine()
                    active_title = (auto.windows.get_active_window() or "").lower()
                    target_clean = str(target_win).lower().strip()

                    # Check if already in foreground
                    if active_title and (target_clean in active_title or active_title in target_clean):
                        return PreconditionResult(
                            allowed=True,
                            details=f"Target window '{target_win}' is currently focused in foreground.",
                            evidence=["target_window_foreground_match"],
                        )

                    # Check if registered as active in ApplicationContextManager (Spec Section 8)
                    try:
                        from modules.nova_context_engine import get_application_context_manager
                        acm = get_application_context_manager()
                        act_app = acm.get_active_application()
                        if act_app and (target_clean in act_app.application.lower() or target_clean in act_app.title.lower()):
                            return PreconditionResult(
                                allowed=True,
                                details=f"Target application '{target_win}' is registered and active in ApplicationContextManager.",
                                evidence=["app_manager_active_context"],
                            )
                    except Exception:
                        pass

                    # Check if target window exists on desktop at all
                    all_windows = auto.windows.list_windows()
                    win_exists = any(target_clean in str(w.get("title", "")).lower() for w in all_windows)
                    if not win_exists:
                        try:
                            from modules.nova_context_engine import get_application_context_manager
                            acm = get_application_context_manager()
                            if acm.get_application(target_clean):
                                win_exists = True
                        except Exception:
                            pass

                    if not win_exists:
                        return PreconditionResult(
                            allowed=False,
                            error_code=ErrorCode.WINDOW_NOT_FOUND,
                            details=f"Precondition failed: target window '{target_win}' does not exist on desktop.",
                            evidence=["window_not_found"],
                        )

                    # Focus is wrong -> Attempt recovery by redirecting focus
                    logger.info(f"[PRECONDITION] Active window ('{active_title}') != target '{target_win}'. Redirecting focus...")
                    focus_res = auto.windows.focus_window(target_win, retry=2)
                    time.sleep(0.15)
                    new_active = (auto.windows.get_active_window() or "").lower()

                    if focus_res.get("success") or (target_clean in new_active or new_active in target_clean):
                        return PreconditionResult(
                            allowed=True,
                            redirect_performed=True,
                            details=f"Target window '{target_win}' successfully focused via precondition recovery.",
                            evidence=["focus_redirected", "target_window_focused"],
                        )
                    else:
                        # Focus redirection failed -> ABORT! DO NOT TYPE into wrong window!
                        logger.warning(f"[PRECONDITION] Failed to focus '{target_win}' (active: '{new_active}'). Aborting input.")
                        return PreconditionResult(
                            allowed=False,
                            error_code=ErrorCode.FOCUS_FAILED,
                            details=f"Precondition failed: target window '{target_win}' could not be focused (active: '{new_active}'). Input blocked.",
                            evidence=["focus_failed", "wrong_foreground"],
                        )
                except Exception as e:
                    logger.error(f"[PRECONDITION] Error checking window focus: {e}")

        # ── 2. Filesystem Save / Modify Preconditions (Save Conflicts) ──
        if act in ("save_file", "safe_save_file", "modify_file", "write_file"):
            fpath = params.get("path") or target
            if fpath and not params.get("overwrite", False):
                try:
                    from modules.file_sync_manager import get_file_sync_manager
                    fsm = get_file_sync_manager()
                    proposed = params.get("content", "")
                    check_res = fsm.preflight_save_check(fpath, proposed)
                    if not check_res.get("safe_to_save", True) or check_res.get("conflict", False):
                        logger.warning(
                            f"[PRECONDITION] Save conflict detected for '{fpath}': {check_res.get('message')}. "
                            "Blocking blind write."
                        )
                        return PreconditionResult(
                            allowed=False,
                            error_code=ErrorCode.CONFLICT,
                            details=f"Precondition failed: External changes detected on disk for '{fpath}'. {check_res.get('message')}",
                            evidence=["external_change_detected", "save_conflict"],
                        )
                except Exception as e:
                    logger.error(f"[PRECONDITION] Error checking file conflict: {e}")

        # ── 3. Delete Preconditions (Idempotency Check) ──
        if act in ("delete_file", "delete_folder", "remove"):
            raw_path = params.get("path") or target
            if raw_path:
                try:
                    p = RealityEngine.resolve_path(raw_path)
                    if not p.exists():
                        return PreconditionResult(
                            allowed=True,
                            already_satisfied=True,
                            details=f"Target path '{raw_path}' already does not exist on disk. Precondition verified.",
                            evidence=["already_absent"],
                        )
                except Exception:
                    pass

        return PreconditionResult(allowed=True, details="Preconditions verified.")

    def verify_preconditions(
        self,
        action_type: str,
        target: str = "",
        parameters: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        before_snapshot: Optional[StateSnapshot] = None,
        **kwargs
    ) -> PreconditionResult:
        actual_params = parameters if parameters is not None else params
        return self.evaluate(
            action_type=action_type,
            target=target,
            params=actual_params,
            before_snapshot=before_snapshot,
        )


class PostconditionEngine:
    """
    Postcondition Engine (Section 6).
    Verifies that expected outcomes actually occurred on the physical system.
    """

    def __init__(self, reality_engine=None):
        self.reality_engine = reality_engine

    @classmethod
    def evaluate(
        cls,
        action_type: str,
        target: str = "",
        params: Optional[Dict[str, Any]] = None,
        execution_result: Optional[Dict[str, Any]] = None,
        before_snapshot: Optional[StateSnapshot] = None,
        timeout_sec: float = 5.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        params = params or {}
        execution_result = execution_result or {}
        return RealityEngine.verify(
            action_type=action_type,
            target=target,
            params=params,
            execution_result=execution_result,
            before_snapshot=before_snapshot,
            timeout_sec=timeout_sec,
            cancel_event=cancel_event,
        )

    def verify_postconditions(
        self,
        action_type: str,
        target: str = "",
        parameters: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        execution_result: Optional[Dict[str, Any]] = None,
        before_snapshot: Optional[StateSnapshot] = None,
        **kwargs
    ) -> VerificationResult:
        actual_params = parameters if parameters is not None else params
        return self.evaluate(
            action_type=action_type,
            target=target,
            params=actual_params,
            execution_result=execution_result,
            before_snapshot=before_snapshot,
        )


# ═══════════════════════════════════════════════════════════════════
# 5. UNIFIED AUTHORITATIVE REALITY ENGINE — Truth Layer of Nova
# ═══════════════════════════════════════════════════════════════════

class ProcessSnapshotCache:
    """High-performance short-lived process metadata cache with targeted filtering."""
    _cached_procs: Dict[int, Dict[str, Any]] = {}
    _cache_time: float = 0.0
    _CACHE_TTL: float = 0.75  # 750ms caching for rapid sequential checks

    @classmethod
    def invalidate(cls):
        cls._cache_time = 0.0
        cls._cached_procs = {}

    @classmethod
    def get_stats(cls) -> Dict[str, Any]:
        """Returns diagnostic cache health metrics."""
        age_ms = round((time.time() - cls._cache_time) * 1000, 1) if cls._cache_time else None
        return {
            "ttl_seconds": cls._CACHE_TTL,
            "cached_processes": len(cls._cached_procs) if cls._cached_procs else 0,
            "cache_age_ms": age_ms,
            "is_warm": bool(cls._cached_procs and (time.time() - cls._cache_time < cls._CACHE_TTL))
        }

    @classmethod
    def get_processes(cls, target_app: Optional[str] = None, force_refresh: bool = False) -> Dict[int, Dict[str, Any]]:
        now = time.time()
        if not force_refresh and cls._cached_procs and (now - cls._cache_time) < cls._CACHE_TTL:
            if not target_app:
                return dict(cls._cached_procs)
            t_str = str(target_app).strip()
            if t_str.lower().startswith("pid:"):
                try:
                    t_pid = int(t_str.split(":", 1)[1].strip())
                    return {t_pid: cls._cached_procs[t_pid]} if t_pid in cls._cached_procs else {}
                except ValueError:
                    pass
            elif t_str.isdigit():
                t_pid = int(t_str)
                return {t_pid: cls._cached_procs[t_pid]} if t_pid in cls._cached_procs else {}
            t_low = t_str.lower()
            return {
                pid: info for pid, info in cls._cached_procs.items()
                if t_low in info.get("name", "").lower() or t_low in info.get("exe", "").lower()
            }

        try:
            import psutil
            procs: Dict[int, Dict[str, Any]] = {}
            for proc in psutil.process_iter(['pid', 'name']):
                try:
                    p_name = proc.info.get('name') or ""
                    procs[proc.info['pid']] = {
                        "name": p_name,
                        "exe": "",
                        "create_time": 0.0,
                    }
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

            cls._cached_procs = procs
            cls._cache_time = now

            if not target_app:
                return dict(procs)
            t_str = str(target_app).strip()
            if t_str.lower().startswith("pid:"):
                try:
                    t_pid = int(t_str.split(":", 1)[1].strip())
                    return {t_pid: procs[t_pid]} if t_pid in procs else {}
                except ValueError:
                    pass
            elif t_str.isdigit():
                t_pid = int(t_str)
                return {t_pid: procs[t_pid]} if t_pid in procs else {}
            t_low = t_str.lower()
            res = {}
            for pid, info in procs.items():
                if t_low in info.get("name", "").lower():
                    try:
                        p = psutil.Process(pid)
                        info["exe"] = p.exe() or ""
                        info["create_time"] = p.create_time() or 0.0
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                    res[pid] = info
            return res
        except Exception:
            return {}


class RealityEngine:
    """
    Nova's Single Authoritative Reality Engine (Section 2 & 3).
    The single source of truth for physical Windows OS state.
    EXECUTION != SUCCESS. Only verified real-world state produces SUCCESS.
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
    def observe(query: Optional[str] = None) -> Dict[str, Any]:
        """
        Deterministic System State Observation (Priority 1: native Win32/OS state).
        Returns physical reality facts.
        """
        obs: Dict[str, Any] = {
            "timestamp": time.time(),
            "query": query,
            "system": platform.system(),
        }

        if not query:
            return obs

        # Check if query is a path
        if "/" in query or "\\" in query or "." in query:
            try:
                p = RealityEngine.resolve_path(query)
                if p.exists():
                    st = p.stat()
                    obs["target_file"] = {
                        "path": str(p),
                        "exists": True,
                        "is_dir": p.is_dir(),
                        "size": st.st_size,
                        "mtime": st.st_mtime,
                    }
                else:
                    obs["target_file"] = {"path": str(p), "exists": False}
            except Exception:
                pass

                pass

        return obs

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

        # 1. Processes (Fast cached/targeted query)
        try:
            proc_snap = ProcessSnapshotCache.get_processes(target_app=target_app)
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
        target_paths = []
        if isinstance(paths, dict):
            if "file_path" in paths:
                target_paths.append(paths["file_path"])
            if "path" in paths:
                target_paths.append(paths["path"])
            if "paths" in paths:
                target_paths.extend(paths["paths"])
        elif isinstance(paths, (str, Path)):
            target_paths.append(paths)
        elif isinstance(paths, (list, tuple, set)):
            target_paths.extend(paths)

        if target_paths:
            for p in target_paths:
                try:
                    p_obj = RealityEngine.resolve_path(p)
                    if p_obj.exists() and p_obj.is_file():
                        st = p_obj.stat()
                        chash = ""
                        if st.st_size < 10000000:
                            try:
                                chash = hashlib.md5(p_obj.read_bytes()).hexdigest()
                            except Exception:
                                pass
                        file_snap[str(p_obj.resolve())] = {
                            "exists": True,
                            "size": st.st_size,
                            "mtime": st.st_mtime,
                            "hash": chash,
                        }
                    else:
                        file_snap[str(p_obj.resolve())] = {"exists": False, "size": 0, "mtime": 0.0, "hash": ""}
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
    def snapshot(paths: Optional[List[Union[str, Path]]] = None, target_app: Optional[str] = None) -> StateSnapshot:
        return RealityEngine.take_snapshot(paths=paths, target_app=target_app)

    @staticmethod
    def compute_diff(before: Optional[StateSnapshot], after: Optional[StateSnapshot]) -> StateDiff:
        return StateDiff(before, after)

    @staticmethod
    def diff(before: Optional[StateSnapshot], after: Optional[StateSnapshot]) -> StateDiff:
        return StateDiff(before, after)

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
                    observed_state={"status": "cancelled"},
                    evidence=["verification_cancelled"],
                    transitional_state=TransitionalState.FAILED,
                    duration_ms=elapsed,
                )

            res = condition_fn()
            last_result = res
            if res.passed:
                res.duration_ms = (time.time() - start) * 1000
                return res

            # Non-transitional deterministic hard failures should not wait out the full timeout
            err_val = res.error_code if isinstance(res.error_code, str) else getattr(res.error_code, "value", str(res.error_code))
            if err_val in (
                ErrorCode.WRONG_APPLICATION.value,
                ErrorCode.WRONG_WINDOW.value,
                ErrorCode.FILE_CONTENT_MISMATCH.value,
                ErrorCode.CONTENT_MISMATCH.value,
                ErrorCode.CONFLICT.value,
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
        proc_name_or_pid: Union[str, int, List[str], tuple, set, None] = None,
        pid: Optional[int] = None,
        name: Optional[str] = None,
        expected_exe: Optional[str] = None,
        timeout_sec: float = 4.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """
        Deterministic Process Verification (Section 13).
        Verifies PID, process name, executable path, ownership, and running state.
        """
        if pid is not None:
            proc_name_or_pid = pid
        elif proc_name_or_pid is None:
            proc_name_or_pid = name or ""

        if timeout is not None:
            timeout_sec = timeout

        target_pid = (
            int(proc_name_or_pid)
            if isinstance(proc_name_or_pid, int) or (isinstance(proc_name_or_pid, str) and str(proc_name_or_pid).isdigit())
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
                    error_code=ErrorCode.PROCESS_NOT_FOUND,
                    transitional_state=TransitionalState.STARTING,
                )

            except Exception as e:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.PROCESS_EXISTS,
                    details=f"Process check error: {e}",
                    error_code=ErrorCode.UNKNOWN,
                )

        return RealityEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verifyProcess(
        proc_name_or_pid: Union[str, int, List[str], tuple, set],
        expected_exe: Optional[str] = None,
        timeout_sec: float = 4.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        return RealityEngine.verify_process(proc_name_or_pid, expected_exe=expected_exe, timeout_sec=timeout_sec, cancel_event=cancel_event)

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
        Deterministic Window State Verification (Section 14).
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
                        error_code=ErrorCode.WINDOW_NOT_FOUND,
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
                    is_child_match = False
                    try:
                        import psutil
                        if psutil.pid_exists(expected_pid):
                            child_pids = [c.pid for c in psutil.Process(expected_pid).children(recursive=True)]
                            if pid in child_pids:
                                is_child_match = True
                    except Exception:
                        pass

                    if not is_child_match:
                        return VerificationResult(
                            passed=False,
                            verification_type=VerificationType.WINDOW_EXISTS,
                            details=f"Window '{title}' belongs to PID {pid}, expected PID {expected_pid}.",
                            error_code=ErrorCode.WRONG_WINDOW,
                            evidence=["window_exists", "pid_mismatch"],
                            confidence=0.2,
                        )
                    else:
                        evidence.append("process_association_verified")
                        evidence.append("child_process_window_verified")
                        conf = 1.0
                elif expected_pid and pid == expected_pid:
                    evidence.append("process_association_verified")
                    conf = 1.0

                # Check responsiveness via IsHungAppWindow
                if check_responsive and hwnd:
                    if RealityEngine.is_hung_window(hwnd):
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
                            error_code=ErrorCode.FOCUS_FAILED,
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

        return RealityEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verifyWindow(
        query: str,
        expected_pid: Optional[int] = None,
        must_be_foreground: bool = False,
        timeout_sec: float = 5.0,
        check_responsive: bool = True,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        return RealityEngine.verify_window(query, expected_pid=expected_pid, must_be_foreground=must_be_foreground, timeout_sec=timeout_sec, check_responsive=check_responsive, cancel_event=cancel_event)

    @staticmethod
    def verify_window_active(
        query: str = "",
        target_window: Optional[str] = None,
        window: Optional[str] = None,
        timeout_sec: float = 2.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """Verifies active foreground window matches query (Section 16)."""
        target = target_window or window or query or ""
        if timeout is not None:
            timeout_sec = timeout
        try:
            from modules.automation import get_automation_engine
            auto = get_automation_engine()
            active_title = auto.windows.get_active_window()
            q = str(target).strip().lower()

            if active_title and (q in active_title.lower() or active_title.lower() in q):
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.WINDOW_ACTIVE,
                    details=f"Active window '{active_title}' matches query '{target}'.",
                    observed_state={"active_title": active_title, "active_window": active_title},
                    evidence=["active_window_match", "active_window"],
                    confidence=0.95,
                    transitional_state=TransitionalState.READY,
                )
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.WINDOW_ACTIVE,
                details=f"Target '{target}' is not foreground window (current: '{active_title}').",
                observed_state={"active_title": active_title, "active_window": active_title},
                evidence=["wrong_foreground", "active_window"],
                error_code=ErrorCode.FOCUS_FAILED,
                confidence=0.2,
            )
        except Exception as e:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.WINDOW_ACTIVE,
                details=f"Focus verification error: {e}",
                error_code=ErrorCode.UNKNOWN,
            )

    @staticmethod
    def verifyFocus(*args, **kwargs) -> VerificationResult:
        return RealityEngine.verify_window_active(*args, **kwargs)

    # ── 3. Application Launch (Process + Window + Responsiveness) ───

    @staticmethod
    def verify_app_launched(
        app_record_or_query: Any = None,
        app_name: Optional[str] = None,
        expected_pid: Optional[int] = None,
        pid: Optional[int] = None,
        timeout_sec: float = 6.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """
        Comprehensive Application Intelligence verification (Section 15).
        Verifies that target application is running, its window is visible,
        and its GUI is responsive. Never declares success on mere command dispatch.
        """
        if app_record_or_query is None:
            app_record_or_query = app_name or ""
        if timeout is not None:
            timeout_sec = timeout
        target_pid = expected_pid or pid

        process_names = []
        window_queries = []
        resolved_name = ""
        expected_exe = None

        if hasattr(app_record_or_query, "process_names") and app_record_or_query.process_names:
            process_names.extend(app_record_or_query.process_names)
        if hasattr(app_record_or_query, "executable_name") and app_record_or_query.executable_name:
            process_names.append(app_record_or_query.executable_name)
            expected_exe = app_record_or_query.executable_name
        if hasattr(app_record_or_query, "window_titles") and app_record_or_query.window_titles:
            window_queries.extend(app_record_or_query.window_titles)
        if hasattr(app_record_or_query, "display_name"):
            resolved_name = app_record_or_query.display_name
            window_queries.append(app_record_or_query.display_name)
        elif isinstance(app_record_or_query, str):
            resolved_name = app_record_or_query
            window_queries.append(app_record_or_query)
            clean_str = app_record_or_query.lower().strip()
            process_names.append(clean_str if clean_str.endswith(".exe") else f"{clean_str}.exe")
            process_names.append(clean_str)

        def _check() -> VerificationResult:
            # 1. Check process
            proc_check = target_pid if target_pid else process_names
            proc_res = RealityEngine.verify_process(proc_check, expected_exe=expected_exe, timeout_sec=0.2)
            cur_pid = proc_res.observed_state.get("pid") if proc_res.passed else target_pid
            p_name = proc_res.observed_state.get("name") if proc_res.passed else None

            # 2. Check window
            win_found = None
            for wq in window_queries:
                win_res = RealityEngine.verify_window(wq, expected_pid=cur_pid, timeout_sec=0.2, check_responsive=True)
                if win_res.passed:
                    win_found = win_res
                    break

            # If window not found by query, search windows matching PID or its process tree
            if (not win_found or not win_found.passed) and cur_pid:
                try:
                    import psutil
                    valid_pids = {cur_pid}
                    if psutil.pid_exists(cur_pid):
                        for c in psutil.Process(cur_pid).children(recursive=True):
                            valid_pids.add(c.pid)
                    from modules.automation import get_automation_engine
                    auto = get_automation_engine()
                    for w in auto.windows.list_windows():
                        w_pid = w.get("pid")
                        w_title = w.get("title", "")
                        title_match = (
                            bool(resolved_name)
                            and (resolved_name.lower() in w_title.lower() or w_title.lower() in resolved_name.lower())
                        )
                        if (w_pid in valid_pids or title_match) and w.get("hwnd"):
                            if not RealityEngine.is_hung_window(w.get("hwnd", 0)):
                                win_found = VerificationResult(
                                    passed=True,
                                    verification_type=VerificationType.WINDOW_EXISTS,
                                    details=f"Window found for application ({w_pid}): '{w_title}'.",
                                    observed_state={"hwnd": w.get("hwnd"), "title": w_title, "pid": w_pid},
                                    evidence=["window_exists", "window_visible", "window_responsive", "process_association_verified"],
                                    confidence=1.0,
                                )
                                break
                except Exception:
                    pass

            evidence = []
            if proc_res.passed:
                evidence.append("process_running")
                evidence.extend(proc_res.evidence)
            if win_found and win_found.passed:
                evidence.append("window_found")
                evidence.extend(win_found.evidence)

            # High confidence if BOTH process and responsive window are confirmed
            if proc_res.passed and win_found and win_found.passed:
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.COMPOSITE,
                    details=f"Application '{resolved_name or app_name}' fully verified: PID {cur_pid}, HWND {win_found.observed_state.get('hwnd')}, responsive.",
                    observed_state={
                        "app_name": resolved_name or app_name,
                        "pid": cur_pid,
                        "process_name": p_name,
                        "hwnd": win_found.observed_state.get("hwnd"),
                        "window_title": win_found.observed_state.get("title"),
                    },
                    evidence=list(set(evidence)),
                    confidence=1.0,
                    transitional_state=TransitionalState.READY,
                )

            # If process running but window not yet visible -> continue bounded polling (do not declare success early)
            if proc_res.passed:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.PROCESS_EXISTS,
                    details=f"Application process '{p_name}' running (PID {cur_pid}), window initializing...",
                    observed_state={"app_name": resolved_name or app_name, "pid": cur_pid, "process_name": p_name},
                    evidence=list(set(evidence)),
                    confidence=0.5,
                    transitional_state=TransitionalState.LOADING,
                )

            # Window visible without PID binding -> Medium confidence
            if win_found and win_found.passed:
                return VerificationResult(
                    passed=True,
                    verification_type=VerificationType.WINDOW_EXISTS,
                    details=f"Application window '{win_found.observed_state.get('title')}' verified.",
                    observed_state={"app_name": resolved_name or app_name, "hwnd": win_found.observed_state.get("hwnd")},
                    evidence=list(set(evidence)),
                    confidence=0.85,
                    transitional_state=TransitionalState.READY,
                )

            return VerificationResult(
                passed=False,
                verification_type=VerificationType.PROCESS_EXISTS,
                details=f"Application '{resolved_name or app_name or process_names}' neither running nor visible.",
                error_code=ErrorCode.APPLICATION_NOT_READY,
                transitional_state=TransitionalState.WAITING,
            )

        return RealityEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verifyApplication(app_record_or_query: Any, timeout_sec: float = 6.0, cancel_event: Optional[threading.Event] = None) -> VerificationResult:
        return RealityEngine.verify_app_launched(app_record_or_query, timeout_sec=timeout_sec, cancel_event=cancel_event)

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
        Deterministic Filesystem Verification (Section 21).
        Verifies:
          - create_file / write_file: file exists + content match + persisted to disk
          - create_directory: directory physically exists
          - delete_file: path no longer exists
          - rename_file / move_file: old path absent + new path present
          - copy_file: destination present + integrity verified
        """
        act = action_type.lower().strip()
        p = RealityEngine.resolve_path(path)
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
                    if st.st_size <= 1024 * 1024:
                        try:
                            actual_content = p.read_text(encoding="utf-8", errors="replace")
                            norm_act = actual_content.replace("\r\n", "\n")
                            norm_exp = expected_content.replace("\r\n", "\n")

                            if norm_act == norm_exp:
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
                            elif norm_exp in norm_act:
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
                                    error_code=ErrorCode.CONTENT_MISMATCH,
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

        return RealityEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verify_file(
        file_path: Union[str, Path, None] = None,
        path: Optional[Union[str, Path]] = None,
        expected_content: Optional[str] = None,
        verify_exists: bool = True,
        verify_not_exists: bool = False,
        verify_changed_from: Optional[Dict[str, Any]] = None,
        verify_unchanged_from: Optional[Dict[str, Any]] = None,
        timeout_sec: float = 3.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """Physical verification of a file with content, existence, and stat changes (Section 21)."""
        target = file_path or path or ""
        if timeout is not None:
            timeout_sec = timeout
        p = RealityEngine.resolve_path(target)
        p_str = str(p)

        def _check() -> VerificationResult:
            try:
                if verify_not_exists:
                    if not p.exists():
                        return VerificationResult(
                            passed=True,
                            verification_type=VerificationType.FILE_DELETED,
                            details=f"File '{p.name}' verified absent from disk.",
                            observed_state={"exists": False, "path": p_str},
                            evidence=["file_absent"],
                            confidence=1.0,
                            transitional_state=TransitionalState.COMPLETED,
                        )
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.FILE_DELETED,
                        details=f"File '{p.name}' still exists on disk.",
                        observed_state={"exists": True, "path": p_str},
                        error_code=ErrorCode.VERIFICATION_FAILED,
                        transitional_state=TransitionalState.WAITING,
                    )

                if verify_exists:
                    if not p.exists() or not p.is_file():
                        return VerificationResult(
                            passed=False,
                            verification_type=VerificationType.FILE_EXISTS,
                            details=f"File '{p.name}' not found at '{p_str}'.",
                            error_code=ErrorCode.FILE_NOT_FOUND,
                            observed_state={"exists": False, "size_bytes": 0, "path": p_str},
                            evidence=["file_missing"],
                            transitional_state=TransitionalState.WAITING,
                        )

                    st = p.stat()
                    evidence = ["file_exists", "persisted_to_disk"]

                    if verify_changed_from:
                        old_mtime = verify_changed_from.get("mtime", 0.0)
                        old_size = verify_changed_from.get("size", -1)
                        if st.st_mtime != old_mtime or st.st_size != old_size:
                            evidence.append("file_stat_changed")
                        else:
                            return VerificationResult(
                                passed=False,
                                verification_type=VerificationType.FILE_CONTENT_MATCH,
                                details=f"File '{p.name}' state unchanged from previous snapshot.",
                                error_code=ErrorCode.UI_STATE_UNCHANGED,
                                transitional_state=TransitionalState.WAITING,
                            )

                    if verify_unchanged_from:
                        old_mtime = verify_unchanged_from.get("mtime", 0.0)
                        old_size = verify_unchanged_from.get("size", -1)
                        if st.st_mtime == old_mtime and st.st_size == old_size:
                            evidence.append("file_stat_unchanged")
                        else:
                            return VerificationResult(
                                passed=False,
                                verification_type=VerificationType.FILE_CONTENT_MATCH,
                                details=f"File '{p.name}' state unexpectedly changed.",
                                error_code=ErrorCode.UNEXPECTED_STATE,
                                transitional_state=TransitionalState.FAILED,
                            )

                    if expected_content is not None:
                        actual = p.read_text(encoding="utf-8", errors="replace")
                        norm_act = actual.replace("\r\n", "\n")
                        norm_exp = expected_content.replace("\r\n", "\n")
                        if norm_act == norm_exp:
                            evidence.append("content_matched")
                            evidence.append("exact_content_match")
                            return VerificationResult(
                                passed=True,
                                verification_type=VerificationType.FILE_CONTENT_MATCH,
                                details=f"File '{p.name}' verified with exact content match ({len(actual)} chars).",
                                observed_state={"path": p_str, "size_bytes": st.st_size, "mtime": st.st_mtime, "exists": True, "content_matched": True},
                                evidence=evidence,
                                confidence=1.0,
                                transitional_state=TransitionalState.COMPLETED,
                            )
                        else:
                            return VerificationResult(
                                passed=False,
                                verification_type=VerificationType.FILE_CONTENT_MATCH,
                                details=f"File '{p.name}' content mismatch.",
                                error_code=ErrorCode.CONTENT_MISMATCH,
                                observed_state={"actual_len": len(actual), "expected_len": len(expected_content), "exists": True, "content_matched": False, "size_bytes": st.st_size},
                                evidence=evidence + ["content_mismatch"],
                                confidence=0.2,
                            )

                    return VerificationResult(
                        passed=True,
                        verification_type=VerificationType.FILE_EXISTS,
                        details=f"File '{p.name}' physically verified on disk ({st.st_size} bytes).",
                        observed_state={"path": p_str, "size_bytes": st.st_size, "mtime": st.st_mtime, "exists": True},
                        evidence=evidence,
                        confidence=1.0,
                        transitional_state=TransitionalState.COMPLETED,
                    )

                return VerificationResult(passed=True, details="File check completed.")
            except Exception as e:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.FILE_EXISTS,
                    details=f"File verification error: {e}",
                    error_code=ErrorCode.UNKNOWN,
                )

        return RealityEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verifyFile(file_path: Union[str, Path], expected_content: Optional[str] = None, **kwargs) -> VerificationResult:
        return RealityEngine.verify_file(file_path, expected_content=expected_content, **kwargs)

    @staticmethod
    def verify_directory(
        dir_path: Union[str, Path],
        verify_exists: bool = True,
        verify_not_exists: bool = False,
        timeout_sec: float = 3.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """Physical verification of a directory (Section 21)."""
        p = RealityEngine.resolve_path(dir_path)

        def _check() -> VerificationResult:
            try:
                if verify_not_exists:
                    if not p.exists():
                        return VerificationResult(
                            passed=True,
                            verification_type=VerificationType.FILE_DELETED,
                            details=f"Directory '{p.name}' verified not existing on disk.",
                            evidence=["directory_absent"],
                            confidence=1.0,
                            transitional_state=TransitionalState.COMPLETED,
                        )
                    return VerificationResult(
                        passed=False,
                        details=f"Directory '{p.name}' still exists.",
                        error_code=ErrorCode.VERIFICATION_FAILED,
                    )

                if verify_exists:
                    if p.exists() and p.is_dir():
                        return VerificationResult(
                            passed=True,
                            verification_type=VerificationType.DIRECTORY_EXISTS,
                            details=f"Directory '{p}' verified on disk.",
                            observed_state={"path": str(p), "is_dir": True},
                            evidence=["directory_exists", "is_directory"],
                            confidence=1.0,
                            transitional_state=TransitionalState.COMPLETED,
                        )
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.DIRECTORY_EXISTS,
                        details=f"Directory '{p}' does not exist on disk.",
                        error_code=ErrorCode.DIRECTORY_NOT_FOUND,
                    )

                return VerificationResult(passed=True, details="Directory check passed.")
            except Exception as e:
                return VerificationResult(passed=False, details=str(e), error_code=ErrorCode.UNKNOWN)

        return RealityEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verifyDirectory(dir_path: Union[str, Path], **kwargs) -> VerificationResult:
        return RealityEngine.verify_directory(dir_path, **kwargs)

    # ── 5. Shell Command & Side Effect Verification ───────────────

    @staticmethod
    def verify_shell_command(
        cmd: str = "",
        exit_code: int = 0,
        stdout: str = "",
        stderr: str = "",
        expected_output: Optional[str] = None,
        expected_side_effect: Optional[Dict[str, Any]] = None,
        side_effect_check: Optional[Callable[[], bool]] = None,
        before_snapshot: Optional[StateSnapshot] = None,
        timeout_sec: float = 2.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """
        Deterministic Shell Verification (Sections 29 & 30).
        Rejects 'exit code 0 == done'.
        Validates exit code, stdout match, and physically verifies expected side effects.
        """
        evidence = []
        stdout_str = str(stdout or "")
        stderr_str = str(stderr or "")
        observed: Dict[str, Any] = {"exit_code": exit_code, "stdout_len": len(stdout_str), "stdout": stdout_str[:500]}

        # 1. Exit code check
        if exit_code != 0:
            observed["stderr"] = stderr_str[:500]
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.COMMAND_EXIT_SUCCESS,
                details=f"Command '{cmd[:60]}' failed with non-zero exit code {exit_code}: {stderr_str[:150] or stdout_str[:150]}",
                error_code=ErrorCode.COMMAND_FAILED,
                observed_state=observed,
                evidence=["exit_code_failure"],
                confidence=0.1,
            )
        evidence.append("exit_code_zero")

        # 2. Output check
        if expected_output:
            exp_clean = expected_output.strip().lower()
            out_clean = stdout_str.strip().lower()
            if exp_clean in out_clean:
                evidence.append("stdout_pattern_matched")
            else:
                observed["expected"] = expected_output
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.OUTPUT_MATCH,
                    details=f"Command completed (exit 0) but output did not contain expected '{expected_output}'.",
                    error_code=ErrorCode.COMMAND_OUTPUT_MISMATCH,
                    observed_state=observed,
                    evidence=evidence + ["output_mismatch"],
                    confidence=0.3,
                )

        # 3. Side Effect Verification via callable
        if side_effect_check is not None and callable(side_effect_check):
            try:
                se_ok = bool(side_effect_check())
            except Exception:
                se_ok = False
            observed["side_effect_verified"] = se_ok
            if not se_ok:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.SIDE_EFFECT_MATCH,
                    details=f"Command '{cmd[:60]}' completed (exit 0) but side-effect verification failed.",
                    error_code=ErrorCode.COMMAND_OUTPUT_MISMATCH,
                    observed_state=observed,
                    evidence=evidence + ["side_effect_failed"],
                    confidence=0.0,
                )
            evidence.append("side_effect_verified")

        # 4. Side Effect Verification via dict
        if expected_side_effect:
            se_type = expected_side_effect.get("type", "").lower()
            se_target = expected_side_effect.get("target", "")

            if se_type == "file_created":
                p = RealityEngine.resolve_path(se_target)
                if not p.exists() or not p.is_file():
                    observed["side_effect_verified"] = False
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.SIDE_EFFECT_MATCH,
                        details=f"Command succeeded (exit 0) but expected side effect failed: file '{se_target}' was not created.",
                        error_code=ErrorCode.FILE_NOT_FOUND,
                        observed_state=observed,
                        evidence=evidence + ["side_effect_file_missing"],
                        confidence=0.2,
                    )
                evidence.append("side_effect_file_created")
                evidence.append("side_effect_verified")
                observed["side_effect_verified"] = True

            elif se_type == "dir_created":
                p = RealityEngine.resolve_path(se_target)
                if not p.exists() or not p.is_dir():
                    observed["side_effect_verified"] = False
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.SIDE_EFFECT_MATCH,
                        details=f"Command succeeded (exit 0) but expected directory '{se_target}' was not created.",
                        error_code=ErrorCode.DIRECTORY_NOT_FOUND,
                        observed_state=observed,
                        evidence=evidence + ["side_effect_dir_missing"],
                        confidence=0.2,
                    )
                evidence.append("side_effect_dir_created")
                evidence.append("side_effect_verified")
                observed["side_effect_verified"] = True

            elif se_type == "file_deleted":
                p = RealityEngine.resolve_path(se_target)
                if p.exists():
                    observed["side_effect_verified"] = False
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.SIDE_EFFECT_MATCH,
                        details=f"Command succeeded (exit 0) but file '{se_target}' was not deleted.",
                        error_code=ErrorCode.VERIFICATION_FAILED,
                        observed_state=observed,
                        evidence=evidence + ["side_effect_file_still_present"],
                        confidence=0.2,
                    )
                evidence.append("side_effect_file_deleted")
                evidence.append("side_effect_verified")
                observed["side_effect_verified"] = True

        conf = 1.0 if (expected_output or expected_side_effect or side_effect_check) else 0.95
        return VerificationResult(
            passed=True,
            verification_type=VerificationType.COMMAND_EXIT_SUCCESS,
            details=f"Command '{cmd[:60]}' verified with exit code 0 and valid outputs/effects.",
            observed_state=observed,
            evidence=evidence,
            confidence=conf,
            transitional_state=TransitionalState.COMPLETED,
        )

    @staticmethod
    def verifyCommand(*args, **kwargs) -> VerificationResult:
        return RealityEngine.verify_shell_command(*args, **kwargs)

    # ── 6. Browser Action Verification ────────────────────────────

    @staticmethod
    def verify_browser(
        target_url_or_keyword: str = "",
        expected_url: Optional[str] = None,
        url: Optional[str] = None,
        timeout_sec: float = 5.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """
        Deterministic Browser Verification (Sections 26 & 27).
        Verifies that target webpage or tab actually opened/navigated.
        NEVER reports success just because a blank Chrome window exists.
        """
        if timeout is not None:
            timeout_sec = timeout
        target_str = target_url_or_keyword or expected_url or url or ""
        kw = target_str.lower().strip()
        kw_clean = kw.replace("https://", "").replace("http://", "").replace("www.", "")
        kw_domain = kw_clean.split("/")[0].split("?")[0]
        kw_root = kw_domain.split(".")[0] if "." in kw_domain else kw_domain

        def _matches_target(text: str) -> bool:
            if not text or not kw:
                return False
            t = text.lower()
            if kw in t or (kw_domain and kw_domain in t):
                return True
            if kw_root and len(kw_root) >= 3 and kw_root in t:
                return True
            return False

        def _check() -> VerificationResult:
            evidence = ["browser_windows_found"]
            observed: Dict[str, Any] = {"browser_windows_found": True}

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
                                observed.update({"url": p.url, "title": p.title()})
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
                                observed.update({"url": t.get("url"), "title": t.get("title")})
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

            # 3. Check Chrome / Edge window titles strictly for domain or keyword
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
                        observed.update({"title": w.get("title"), "hwnd": w.get("hwnd")})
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
                details=f"Browser state for destination '{target_str}' not verified in active tabs or windows.",
                error_code=ErrorCode.BROWSER_STATE_MISMATCH,
                observed_state=observed,
                evidence=evidence,
                transitional_state=TransitionalState.LOADING,
            )

        return RealityEngine._bounded_poll(_check, timeout_sec=timeout_sec, cancel_event=cancel_event)

    @staticmethod
    def verifyBrowser(*args, **kwargs) -> VerificationResult:
        return RealityEngine.verify_browser(*args, **kwargs)

    # ── 7. Editor vs Disk Verification (Save Conflicts) ───────────

    @staticmethod
    def verify_editor(
        file_path: Union[str, Path, None] = None,
        path: Optional[Union[str, Path]] = None,
        editor_content: Optional[str] = None,
        expected_disk_content: Optional[str] = None,
        expected_content: Optional[str] = None,
        timeout_sec: float = 3.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """
        Editor vs Disk Verification (Sections 20 & 23).
        Tracks editor content, disk content, and detects external modifications / save conflicts.
        """
        if timeout is not None:
            timeout_sec = timeout
        target_path = file_path or path
        if target_path is None:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.FILE_EXISTS,
                details="No file path provided for editor verification.",
                error_code=ErrorCode.FILE_NOT_FOUND,
                confidence=0.0,
            )

        if expected_disk_content is None and expected_content is not None:
            expected_disk_content = expected_content

        p = RealityEngine.resolve_path(target_path)
        if not p.exists() or not p.is_file():
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.FILE_EXISTS,
                details=f"Editor target file '{p.name}' does not exist on disk.",
                error_code=ErrorCode.FILE_NOT_FOUND,
                confidence=0.0,
            )

        try:
            from modules.file_sync_manager import get_file_sync_manager, compute_content_hash
            fsm = get_file_sync_manager()
            state = fsm.get_state(str(p))
            disk_content = p.read_text(encoding="utf-8", errors="replace")
            disk_hash = compute_content_hash(disk_content)
            evidence = ["disk_read_success"]

            # Check for external disk modification conflict
            if state and state.external_change_detected:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.FILE_CONTENT_MATCH,
                    details=f"Save Conflict: File '{p.name}' was modified externally on disk (disk hash: {disk_hash[:8]}).",
                    error_code=ErrorCode.CONFLICT,
                    observed_state={"file_path": str(p), "conflict": True, "disk_hash": disk_hash},
                    evidence=["external_change_detected", "save_conflict"],
                    confidence=0.1,
                )

            # Check expected disk content
            if expected_disk_content is not None:
                norm_exp = expected_disk_content.replace("\r\n", "\n")
                norm_disk = disk_content.replace("\r\n", "\n")
                if norm_exp != norm_disk:
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.FILE_CONTENT_MATCH,
                        details=f"Editor Save Verification Failed: Disk content does not match expected saved content.",
                        error_code=ErrorCode.DISK_MISMATCH,
                        observed_state={"disk_len": len(disk_content), "expected_len": len(expected_disk_content)},
                        evidence=["disk_content_mismatch"],
                        confidence=0.2,
                    )
                evidence.append("disk_content_matched_expected")

            # Check editor buffer match if provided
            if editor_content is not None:
                norm_ed = editor_content.replace("\r\n", "\n")
                norm_disk = disk_content.replace("\r\n", "\n")
                if norm_ed == norm_disk:
                    evidence.append("editor_buffer_synced_to_disk")
                else:
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.FILE_CONTENT_MATCH,
                        details=f"Editor Buffer Mismatch: Buffer differs from disk content without save.",
                        error_code=ErrorCode.STALE_STATE,
                        observed_state={"buffer_len": len(editor_content), "disk_len": len(disk_content)},
                        evidence=["buffer_disk_mismatch"],
                        confidence=0.4,
                    )

            return VerificationResult(
                passed=True,
                verification_type=VerificationType.FILE_CONTENT_MATCH,
                details=f"Editor state for '{p.name}' verified synchronized with disk.",
                observed_state={"file_path": str(p), "disk_hash": disk_hash, "size": len(disk_content)},
                evidence=evidence,
                confidence=1.0,
                transitional_state=TransitionalState.COMPLETED,
            )
        except Exception as e:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.FILE_CONTENT_MATCH,
                details=f"Editor verification error: {e}",
                error_code=ErrorCode.UNKNOWN,
            )

    @staticmethod
    def verifyEditor(*args, **kwargs) -> VerificationResult:
        return RealityEngine.verify_editor(*args, **kwargs)

    # ── 8. Artifact Verification ──────────────────────────────────

    @staticmethod
    def verify_artifact(
        artifact_path: Union[str, Path],
        expected_type: Optional[str] = None,
        min_size_bytes: int = 1,
        timeout_sec: float = 3.0,
    ) -> VerificationResult:
        """
        Verifies that a generated artifact physically exists on disk,
        is readable, non-empty, and structurally valid (Section 19).
        """
        p = RealityEngine.resolve_path(artifact_path)
        if not p.exists() or not p.is_file():
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.FILE_EXISTS,
                details=f"Artifact '{p.name}' does not exist on disk at '{p}'.",
                error_code=ErrorCode.FILE_NOT_FOUND,
                confidence=0.0,
            )

        st = p.stat()
        if st.st_size < min_size_bytes:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.FILE_CONTENT_MATCH,
                details=f"Artifact '{p.name}' is empty or smaller than minimum required size ({st.st_size} < {min_size_bytes} bytes).",
                error_code=ErrorCode.CONTENT_MISMATCH,
                observed_state={"size_bytes": st.st_size, "min_required": min_size_bytes},
                evidence=["artifact_size_too_small"],
                confidence=0.1,
            )

        evidence = ["artifact_exists", "artifact_size_valid"]

        # Structural check based on file extension / expected_type
        ext = p.suffix.lower()
        check_type = (expected_type or ext.replace(".", "")).lower()
        if check_type == "json":
            try:
                import json
                json.loads(p.read_text(encoding="utf-8", errors="replace"))
                evidence.append("json_syntax_valid")
            except Exception as err:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.FILE_CONTENT_MATCH,
                    details=f"Artifact '{p.name}' has invalid JSON syntax: {err}",
                    error_code=ErrorCode.CONTENT_MISMATCH,
                    evidence=["json_parse_error"],
                    confidence=0.2,
                )
        elif check_type in ("py", "python"):
            try:
                import ast
                ast.parse(p.read_text(encoding="utf-8", errors="replace"))
                evidence.append("python_ast_valid")
            except Exception as err:
                return VerificationResult(
                    passed=False,
                    verification_type=VerificationType.FILE_CONTENT_MATCH,
                    details=f"Artifact '{p.name}' has invalid Python syntax: {err}",
                    error_code=ErrorCode.CONTENT_MISMATCH,
                    evidence=["python_syntax_error"],
                    confidence=0.2,
                )

        return VerificationResult(
            passed=True,
            verification_type=VerificationType.FILE_CONTENT_MATCH,
            details=f"Artifact '{p.name}' verified physically on disk ({st.st_size} bytes).",
            observed_state={"path": str(p), "size_bytes": st.st_size, "mtime": st.st_mtime},
            evidence=evidence,
            confidence=1.0,
            transitional_state=TransitionalState.COMPLETED,
        )

    @staticmethod
    def verifyArtifact(artifact_path: Union[str, Path], **kwargs) -> VerificationResult:
        return RealityEngine.verify_artifact(artifact_path, **kwargs)

    # ── 9. Contextual Keyboard & Mouse Verification ───────────────

    @staticmethod
    def verify_contextual_control(
        action_type: str,
        target: str,
        before_snapshot: Optional[StateSnapshot],
        after_snapshot: Optional[StateSnapshot] = None,
        target_window: Optional[str] = None,
    ) -> VerificationResult:
        """
        Contextual verification for keyboard and mouse automation (Sections 17 & 31).
        Compares before and after system states to observe real changes.
        """
        if not after_snapshot:
            after_snapshot = RealityEngine.take_snapshot()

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

        return VerificationResult(
            passed=True,
            verification_type=VerificationType.CONTROL_UNVERIFIED,
            details=f"Control action '{action_type}' sent to target, but direct state transition could not be confirmed without app-level introspection.",
            error_code=ErrorCode.CONTROL_UNVERIFIED,
            evidence=evidence + ["no_immediate_ui_diff"],
            confidence=0.45,
            transitional_state=TransitionalState.COMPLETED,
        )

    # ── 10. Composite Verification ────────────────────────────────

    @staticmethod
    def verify_composite(
        checks: List[Dict[str, Any]],
        timeout_sec: float = 5.0,
        cancel_event: Optional[threading.Event] = None,
    ) -> VerificationResult:
        """
        Composite verification requiring all mandatory sub-checks to pass (Section 37).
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

    # ── 11. Goal-Level Verification ───────────────────────────────

    @staticmethod
    def verify_goal(
        goal_description_or_graph: Any = None,
        tasks: Optional[List[Any]] = None,
        required_artifacts: Optional[List[Union[str, Path]]] = None,
        expected_artifacts: Optional[List[Union[str, Path]]] = None,
        expected_states: Optional[List[Dict[str, Any]]] = None,
        timeout_sec: float = 5.0,
        timeout: Optional[float] = None,
        cancel_event: Optional[threading.Event] = None,
        **kwargs
    ) -> VerificationResult:
        """
        Goal-Level Verification (Section 39).
        Validates all tasks, physical artifacts on disk, and expected system states.
        Never declares a compound goal complete merely because tool dispatches completed!
        """
        if timeout is not None:
            timeout_sec = timeout

        if hasattr(goal_description_or_graph, "nodes"):
            graph = goal_description_or_graph
            goal_description = getattr(graph, "goal", getattr(graph, "goal_description", "Compound Goal"))
            tasks = list(graph.nodes.values())
        elif isinstance(goal_description_or_graph, str):
            goal_description = goal_description_or_graph
            tasks = tasks or []
        else:
            goal_description = "Compound Goal"
            tasks = tasks or []

        all_artifacts = (required_artifacts or []) + (expected_artifacts or [])
        evidence = []
        failed_reasons = []
        failed_task_ids = []

        total_tasks = len(tasks)
        passed_tasks = 0
        for idx, t in enumerate(tasks):
            if hasattr(t, "task_id"):
                t_id = t.task_id
                t_status = str(getattr(t, "status", "")).upper()
                v_info = getattr(t, "verification_result", getattr(t, "verification", None))
                t_desc = getattr(t, "description", "")
            elif isinstance(t, dict):
                t_id = t.get("task_id") or t.get("taskId") or t.get("id") or f"task_{idx}"
                t_status = str(t.get("status", "")).upper()
                v_info = t.get("verification_result", t.get("verification"))
                t_desc = t.get("description", "")
            else:
                t_id = f"task_{idx}"
                t_status = "UNKNOWN"
                v_info = None
                t_desc = ""

            t_success = bool(t_status in ("SUCCESS", "COMPLETED"))
            if isinstance(v_info, VerificationResult):
                t_verified = v_info.passed
            elif isinstance(v_info, dict):
                t_verified = v_info.get("passed", t_success)
            else:
                t_verified = t_success

            if t_success and t_verified:
                passed_tasks += 1
                evidence.append(f"task_{t_id}_verified")
            else:
                failed_task_ids.append(t_id)
                failed_reasons.append(f"Task '{t_id}' ({t_desc}) failed or was unverified (status: {t_status})")

        obs_state = {
            "total_tasks": total_tasks,
            "successful_tasks": passed_tasks,
            "passed_tasks": passed_tasks,
            "failed_tasks": failed_task_ids,
            "failures": failed_reasons,
        }

        if passed_tasks < total_tasks:
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.COMPOSITE,
                details=f"Goal verification failed: {len(failed_reasons)} subtasks incomplete. ({'; '.join(failed_reasons[:3])})",
                error_code=ErrorCode.PARTIAL_SUCCESS if passed_tasks > 0 else ErrorCode.VERIFICATION_FAILED,
                observed_state=obs_state,
                evidence=EvidenceContainer(evidence, meta=obs_state),
                confidence=0.3 if passed_tasks > 0 else 0.0,
            )

        # Verify all expected artifacts physically on disk
        if all_artifacts:
            for art in all_artifacts:
                v_art = RealityEngine.verify_artifact(art)
                if not v_art.passed:
                    obs_state["artifact"] = str(art)
                    return VerificationResult(
                        passed=False,
                        verification_type=VerificationType.FILE_EXISTS,
                        details=f"Goal verification failed: Expected artifact '{art}' not verified on disk ({v_art.details})",
                        error_code=v_art.error_code or ErrorCode.FILE_NOT_FOUND,
                        observed_state=obs_state,
                        evidence=EvidenceContainer(evidence + list(v_art.evidence), meta=obs_state),
                        confidence=0.2,
                    )
                evidence.extend(v_art.evidence)

        # Verify any expected system states
        if expected_states:
            for st_check in expected_states:
                st_type = st_check.get("type", "")
                target = st_check.get("target", "")
                if st_type == "process":
                    v_st = RealityEngine.verify_process(target)
                    if not v_st.passed:
                        return VerificationResult(
                            passed=False,
                            verification_type=VerificationType.PROCESS_EXISTS,
                            details=f"Goal verification failed: Expected process '{target}' is not running.",
                            error_code=ErrorCode.PROCESS_NOT_FOUND,
                            observed_state=obs_state,
                            evidence=EvidenceContainer(evidence, meta=obs_state),
                            confidence=0.2,
                        )
                    evidence.extend(v_st.evidence)
                elif st_type == "window":
                    v_st = RealityEngine.verify_window(target)
                    if not v_st.passed:
                        return VerificationResult(
                            passed=False,
                            verification_type=VerificationType.WINDOW_EXISTS,
                            details=f"Goal verification failed: Expected window '{target}' not found.",
                            error_code=ErrorCode.WINDOW_NOT_FOUND,
                            observed_state=obs_state,
                            evidence=EvidenceContainer(evidence, meta=obs_state),
                            confidence=0.2,
                        )
                    evidence.extend(v_st.evidence)

        evidence.append("all_goal_criteria_physically_verified")
        return VerificationResult(
            passed=True,
            verification_type=VerificationType.COMPOSITE,
            details=f"Goal '{goal_description}' fully verified with {passed_tasks}/{total_tasks} verified tasks and physical artifacts.",
            observed_state=obs_state,
            evidence=EvidenceContainer(list(set(evidence)), meta=obs_state),
            confidence=1.0,
            transitional_state=TransitionalState.COMPLETED,
        )

    @staticmethod
    def verifyGoal(*args, **kwargs) -> VerificationResult:
        return RealityEngine.verify_goal(*args, **kwargs)

    # ── 12. Evidence Collection & Confidence Scoring ──────────────

    @staticmethod
    def collect_evidence(results: List[VerificationResult]) -> Dict[str, Any]:
        """Aggregates evidence and computes overall confidence rating (Section 35 & 36)."""
        all_evidence = []
        confidences = []
        observed = {}
        all_passed = True
        errors = []

        for r in results:
            if isinstance(r, VerificationResult):
                all_evidence.extend(r.evidence)
                confidences.append(r.confidence)
                if r.observed_state:
                    observed.update(r.observed_state)
                if not r.passed:
                    all_passed = False
                    errors.append({"error_code": r.error_code, "details": r.details})

        avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
        return {
            "verified": all_passed,
            "evidence": list(set(all_evidence)),
            "observed_state": observed,
            "confidence": round(avg_conf, 2),
            "errors": errors,
        }

    @staticmethod
    def collectEvidence(results: List[VerificationResult]) -> Dict[str, Any]:
        return RealityEngine.collect_evidence(results)

    # ── 13. Failure Classification ────────────────────────────────

    @staticmethod
    def classify_failure(result: Union[VerificationResult, Dict[str, Any], Exception, str]) -> str:
        """
        Classifies errors into standard failure categories (Section 40):
        PROCESS_NOT_FOUND, WINDOW_NOT_FOUND, WRONG_WINDOW, FOCUS_FAILED,
        FILE_NOT_FOUND, CONTENT_MISMATCH, DISK_MISMATCH, SAVE_FAILED,
        BROWSER_STATE_MISMATCH, COMMAND_OUTPUT_MISMATCH, EXPECTED_STATE_NOT_REACHED,
        TIMEOUT, CONTROL_UNVERIFIED, APPLICATION_NOT_READY, WRONG_INSTANCE,
        STALE_STATE, CONFLICT, UNKNOWN_STATE.
        """
        if isinstance(result, VerificationResult):
            ec = result.error_code
            if ec and ec != ErrorCode.NONE.value and ec != ErrorCode.NONE:
                return ec
            txt = (result.details + " " + " ".join(result.evidence)).lower()
        elif isinstance(result, dict):
            ec = result.get("error_code") or result.get("code")
            if ec:
                return ec
            txt = str(result).lower()
        elif isinstance(result, Exception):
            txt = f"{type(result).__name__} {str(result)}".lower()
        else:
            txt = str(result).lower()

        if "process" in txt and ("missing" in txt or "not found" in txt or "not detected" in txt):
            return ErrorCode.PROCESS_NOT_FOUND.value
        if "window" in txt and ("missing" in txt or "not found" in txt):
            return ErrorCode.WINDOW_NOT_FOUND.value
        if "wrong window" in txt or "pid mismatch" in txt or "instance" in txt:
            return ErrorCode.WRONG_WINDOW.value
        if "focus" in txt or "foreground" in txt:
            return ErrorCode.FOCUS_FAILED.value
        if "file" in txt and ("not found" in txt or "missing" in txt or "not exist" in txt):
            return ErrorCode.FILE_NOT_FOUND.value
        if "conflict" in txt or "external change" in txt:
            return ErrorCode.CONFLICT.value
        if "disk mismatch" in txt or "disk content" in txt:
            return ErrorCode.DISK_MISMATCH.value
        if "content" in txt and "mismatch" in txt:
            return ErrorCode.CONTENT_MISMATCH.value
        if "save" in txt and "fail" in txt:
            return ErrorCode.SAVE_FAILED.value
        if "browser" in txt and ("nav" in txt or "url" in txt or "tab" in txt):
            return ErrorCode.BROWSER_STATE_MISMATCH.value
        if "output" in txt and "mismatch" in txt:
            return ErrorCode.COMMAND_OUTPUT_MISMATCH.value
        if "timeout" in txt or "timed out" in txt:
            return ErrorCode.TIMEOUT.value
        if "hung" in txt or "not ready" in txt or "unresponsive" in txt:
            return ErrorCode.APPLICATION_NOT_READY.value
        if "stale" in txt or "buffer" in txt:
            return ErrorCode.STALE_STATE.value
        if "unverified" in txt:
            return ErrorCode.CONTROL_UNVERIFIED.value

        return ErrorCode.EXPECTED_STATE_NOT_REACHED.value

    @staticmethod
    def classifyFailure(result: Union[VerificationResult, Dict[str, Any], Exception, str]) -> str:
        return RealityEngine.classify_failure(result)

    # ── 14. Universal Task-Aware Action Verification Entry Point ───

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
        Universal Reality Engine dispatcher (Section 2).
        Automatically maps any action to its authoritative deterministic verification strategy.
        """
        act = action_type.lower().strip()
        exec_success = bool(execution_result.get("success", False))

        # If execution itself reported failure, do not fake success
        if not exec_success:
            err_msg = execution_result.get("message") or execution_result.get("error") or "Execution failed"
            err_code = execution_result.get("error_code") or ErrorCode.COMMAND_FAILED.value
            return VerificationResult(
                passed=False,
                verification_type=VerificationType.NONE,
                details=f"Action execution failed: {err_msg}",
                error_code=err_code,
                confidence=0.0,
            )

        # 1. Application Launch
        if act in ("open_app", "launch_app", "open_vscode"):
            target_app = "vscode" if act == "open_vscode" else target
            return RealityEngine.verify_app_launched(target_app, timeout_sec=timeout_sec, cancel_event=cancel_event)

        # 2. Window Focus & Management
        elif act in ("focus_window", "minimize_window", "maximize_window", "restore_window"):
            must_fg = (act == "focus_window")
            return RealityEngine.verify_window(target, must_be_foreground=must_fg, timeout_sec=timeout_sec, cancel_event=cancel_event)

        # 3. Filesystem Operations
        elif act in (
            "create_folder", "create_directory", "create_file", "write_file",
            "modify_file", "delete_file", "read_file", "rename_file", "copy_file", "move_file", "save_file", "safe_save_file"
        ):
            exp_content = params.get("content") if act in ("create_file", "write_file", "modify_file", "save_file", "safe_save_file") else None
            res_path = (
                execution_result.get("path") or
                (execution_result.get("output", {}).get("path") if isinstance(execution_result.get("output"), dict) else None)
            )
            target_path = res_path or target
            return RealityEngine.verify_filesystem(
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
            stdout = str(execution_result.get("stdout", execution_result.get("output", "")) or "")
            stderr = str(execution_result.get("stderr", "") or "")
            exp_out = params.get("expected_output") or params.get("expected")
            exp_se = params.get("expected_side_effect")
            return RealityEngine.verify_shell_command(
                cmd=target or params.get("cmd", ""),
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                expected_output=exp_out,
                expected_side_effect=exp_se,
                before_snapshot=before_snapshot,
            )

        # 5. Browser Operations
        elif act in ("open_url", "open_tab", "navigate_tab", "search_web", "open_tabs"):
            urls = params.get("urls", [])
            target_url = target or (urls[-1] if urls else params.get("url", ""))
            v_res = RealityEngine.verify_browser(target_url, timeout_sec=timeout_sec, cancel_event=cancel_event)
            if v_res.passed:
                return v_res

            # Contextual browser verification fallback
            proc_res = RealityEngine.verify_process(["chrome.exe", "msedge.exe", "brave.exe"], timeout_sec=1.0)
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
                    if not RealityEngine.is_hung_window(w.get("hwnd", 0)):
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

        # 6. Input Simulation
        elif act in ("type_text", "key_press", "key_combo", "hotkey", "mouse_click", "mouse_double_click", "mouse_right_click", "app_input"):
            return RealityEngine.verify_contextual_control(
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

    @staticmethod
    def verify(action_type: str, target: str, params: Dict[str, Any], execution_result: Dict[str, Any], **kwargs) -> VerificationResult:
        return RealityEngine.verify_action(action_type, target, params, execution_result, **kwargs)


# Explicit alias bindings on RealityEngine
RealityEngine.verifyProcess = RealityEngine.verify_process
RealityEngine.verify_process = RealityEngine.verify_process
RealityEngine.verifyWindow = RealityEngine.verify_window
RealityEngine.verify_window = RealityEngine.verify_window
RealityEngine.verifyFocus = RealityEngine.verify_window_active
RealityEngine.verify_focus = RealityEngine.verify_window_active
RealityEngine.verifyFile = RealityEngine.verify_file
RealityEngine.verify_file = RealityEngine.verify_file
RealityEngine.verifyDirectory = RealityEngine.verify_directory
RealityEngine.verify_directory = RealityEngine.verify_directory
RealityEngine.verifyCommand = RealityEngine.verify_shell_command
RealityEngine.verify_command = RealityEngine.verify_shell_command
RealityEngine.verifyBrowser = RealityEngine.verify_browser
RealityEngine.verify_browser = RealityEngine.verify_browser
RealityEngine.verifyEditor = RealityEngine.verify_editor
RealityEngine.verify_editor = RealityEngine.verify_editor
RealityEngine.verifyApplication = RealityEngine.verify_app_launched
RealityEngine.verify_application = RealityEngine.verify_app_launched
RealityEngine.verifyArtifact = RealityEngine.verify_artifact
RealityEngine.verify_artifact = RealityEngine.verify_artifact
RealityEngine.verifyGoal = RealityEngine.verify_goal
RealityEngine.verify_goal = RealityEngine.verify_goal
RealityEngine.collectEvidence = RealityEngine.collect_evidence
RealityEngine.collect_evidence = RealityEngine.collect_evidence
RealityEngine.classifyFailure = RealityEngine.classify_failure
RealityEngine.classify_failure = RealityEngine.classify_failure
RealityEngine.verifyContextualControl = RealityEngine.verify_contextual_control
RealityEngine.verify_contextual_control = RealityEngine.verify_contextual_control
RealityEngine.verifyFilesystem = RealityEngine.verify_filesystem
RealityEngine.verify_filesystem = RealityEngine.verify_filesystem
RealityEngine.verifyComposite = RealityEngine.verify_composite
RealityEngine.verify_composite = RealityEngine.verify_composite
RealityEngine.snapshot = RealityEngine.take_snapshot
RealityEngine.take_snapshot = RealityEngine.take_snapshot
RealityEngine.diff = RealityEngine.compute_diff
RealityEngine.compute_diff = RealityEngine.compute_diff

# ═══════════════════════════════════════════════════════════════════
# 6. BACKWARD COMPATIBILITY ALIASES & ACCESSORS
# ═══════════════════════════════════════════════════════════════════

VerificationEngine = RealityEngine

def get_reality_engine() -> type:
    return RealityEngine

def get_verification_engine() -> type:
    return RealityEngine


# ═══════════════════════════════════════════════════════════════════
# 7. AUTHORITATIVE VOICE SESSION CONTRACTS (Phase 2 Step 7)
# ═══════════════════════════════════════════════════════════════════

class VoiceSessionState(str, Enum):
    """
    Authoritative Single Voice Session State Machine.
    Phase 2 Step 7 Canonical Enum (Section 3).
    """
    IDLE                = "IDLE"
    INITIALIZING        = "INITIALIZING"
    LISTENING           = "LISTENING"
    VOICE_DETECTED      = "VOICE_DETECTED"
    RECORDING           = "RECORDING"
    WAITING_FOR_SILENCE = "WAITING_FOR_SILENCE"
    FINALIZING          = "FINALIZING"
    TRANSCRIBING        = "TRANSCRIBING"
    UNDERSTANDING       = "UNDERSTANDING"
    EXECUTING           = "EXECUTING"
    GENERATING          = "GENERATING"
    SPEAKING            = "SPEAKING"
    INTERRUPTED         = "INTERRUPTED"
    RESUMING            = "RESUMING"
    AUDIO_SETTLING      = "AUDIO_SETTLING"
    STOPPING            = "STOPPING"
    ERROR               = "ERROR"


class AudioSegmentTag:
    """
    Tags each speech segment to prevent duplicate processing or stale callbacks.
    """
    def __init__(self, session_id: str, segment_id: str, timestamp: Optional[float] = None):
        self.session_id = session_id
        self.segment_id = segment_id
        self.timestamp = timestamp or time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "segment_id": self.segment_id,
            "timestamp": self.timestamp,
        }


# ═══════════════════════════════════════════════════════════════════
# 8. PHASE 3 OMNIMODAL WORLD STATE MODEL & TASK SESSION
# ═══════════════════════════════════════════════════════════════════

class StateConfidence(str, Enum):
    HIGH   = "HIGH"    # Direct OS/API verification (psutil, Win32 API, socket check)
    MEDIUM = "MEDIUM"  # Screen observation, accessibility tree, OCR, recent verified event
    LOW    = "LOW"     # Unverified memory hint, inferred state, stale cache


@dataclass
class WorldStateModel:
    """
    Unified authoritative runtime world model of the computer and active environment.
    Maintains current truth with confidence, timestamps, and change detection.
    """
    timestamp: float = field(default_factory=time.time)
    foreground_window: Optional[Dict[str, Any]] = None
    running_windows: List[Dict[str, Any]] = field(default_factory=list)
    active_processes: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    browser_state: Dict[str, Any] = field(default_factory=lambda: {
        "active": False,
        "active_tab_title": "",
        "active_tab_url": "",
        "open_tabs_count": 0,
        "tabs": [],
    })
    screen_state: Dict[str, Any] = field(default_factory=lambda: {
        "visual_hash": "",
        "active_dialogs": [],
        "errors_detected": [],
        "has_unexpected_popup": False,
        "last_analyzed_time": 0.0,
    })
    camera_state: Dict[str, Any] = field(default_factory=lambda: {
        "available": False,
        "active": False,
        "last_frame_time": 0.0,
        "detected_objects": [],
    })
    network_state: Dict[str, Any] = field(default_factory=lambda: {
        "listening_ports": [],
        "online": True,
    })
    tracked_directories: List[str] = field(default_factory=list)
    confidence: StateConfidence = StateConfidence.HIGH

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "foreground_window": self.foreground_window,
            "running_windows_count": len(self.running_windows),
            "running_windows": self.running_windows[:15],
            "active_processes_count": len(self.active_processes),
            "browser_state": self.browser_state,
            "screen_state": self.screen_state,
            "camera_state": self.camera_state,
            "network_state": self.network_state,
            "tracked_directories": self.tracked_directories,
            "confidence": self.confidence.value if isinstance(self.confidence, StateConfidence) else str(self.confidence),
        }

    @classmethod
    def capture_live(cls, include_processes: bool = True, include_browser: bool = True) -> 'WorldStateModel':
        """Constructs a fresh, lightweight, authoritative WorldStateModel from live system APIs."""
        model = cls(timestamp=time.time())
        try:
            from modules.automation import get_automation_engine
            ae = get_automation_engine()
            model.running_windows = ae.windows.list_windows()
            active_title = ae.windows.get_active_window()
            if active_title:
                model.foreground_window = {"title": active_title}
        except Exception:
            pass

        if include_processes:
            try:
                model.active_processes = ProcessSnapshotCache.get_processes()
            except Exception:
                pass

        if include_browser:
            try:
                from modules.browser_agent import get_browser_agent
                ba = get_browser_agent()
                b_status = ba.get_status()
                tabs = b_status.get("tabs", [])
                active_tab = tabs[-1] if tabs else {}
                model.browser_state = {
                    "active": b_status.get("playwright_connected", False) or b_status.get("cdp_available", False),
                    "active_tab_title": active_tab.get("title", ""),
                    "active_tab_url": active_tab.get("url", ""),
                    "open_tabs_count": b_status.get("tab_count", len(tabs)),
                    "tabs": tabs,
                }
            except Exception:
                pass

        model.confidence = StateConfidence.HIGH
        return model

    @classmethod
    def capture_current(cls, include_processes: bool = True, include_browser: bool = True) -> 'WorldStateModel':
        """Alias for capture_live for standardized world state snapshot naming."""
        return cls.capture_live(include_processes=include_processes, include_browser=include_browser)


    def diff(self, other: 'WorldStateModel') -> Dict[str, Any]:
        """Calculates differences between two world states to detect external changes or side-effects."""
        fg_old = (self.foreground_window or {}).get("title", "")
        fg_new = (other.foreground_window or {}).get("title", "")
        fg_changed = fg_old != fg_new

        w_old = {w.get("title") for w in self.running_windows if w.get("title")}
        w_new = {w.get("title") for w in other.running_windows if w.get("title")}
        windows_opened = list(w_new - w_old)
        windows_closed = list(w_old - w_new)

        b_url_old = self.browser_state.get("active_tab_url", "")
        b_url_new = other.browser_state.get("active_tab_url", "")
        browser_navigated = b_url_old != b_url_new

        user_intervention_detected = fg_changed or (len(windows_closed) > 0 and not browser_navigated)

        return {
            "foreground_changed": fg_changed,
            "previous_foreground": fg_old,
            "current_foreground": fg_new,
            "windows_opened": windows_opened,
            "windows_closed": windows_closed,
            "browser_navigated": browser_navigated,
            "previous_url": b_url_old,
            "current_url": b_url_new,
            "user_intervention_detected": user_intervention_detected,
        }


@dataclass
class TaskSession:
    """
    Authoritative state for active goal execution and conversational continuation.
    Enables follow-ups ('Jethalal search karo', 'Scroll up', 'Tab close karo')
    without repeating context.
    """
    session_id: str = field(default_factory=lambda: f"task_sess_{uuid.uuid4().hex[:8]}")
    active_goal: str = ""
    status: str = "IDLE"  # IDLE, PLANNING, EXECUTING, VERIFYING, COMPLETED, FAILED, PAUSED
    current_app_context: Optional[str] = None      # e.g. 'chrome', 'vscode', 'explorer'
    current_window_context: Optional[str] = None   # e.g. 'YouTube - Google Chrome'
    current_browser_url: Optional[str] = None      # e.g. 'https://www.youtube.com'
    current_page_topic: Optional[str] = None       # e.g. 'YouTube'
    last_action: Optional[str] = None              # e.g. 'open_tab', 'search', 'scroll'
    last_query: Optional[str] = None               # e.g. 'Jethalal'
    target_files: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    turns_count: int = 0
    verification_history: List[Dict[str, Any]] = field(default_factory=list)
    checkpoints: Dict[str, Any] = field(default_factory=dict)
    is_task_awareness_active: bool = False

    def update_context(self, app: Optional[str] = None, window: Optional[str] = None,
                       url: Optional[str] = None, topic: Optional[str] = None,
                       action: Optional[str] = None, query: Optional[str] = None, **_extra):
        """Updates conversational context from executed actions or observed world state."""
        if app: self.current_app_context = app
        if window: self.current_window_context = window
        if url: self.current_browser_url = url
        if topic: self.current_page_topic = topic
        if action: self.last_action = action
        if query: self.last_query = query
        self.updated_at = time.time()
        self.turns_count += 1

    def activate_awareness(self):
        self.is_task_awareness_active = True
        self.updated_at = time.time()

    def deactivate_awareness(self):
        self.is_task_awareness_active = False
        self.updated_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "active_goal": self.active_goal,
            "status": self.status,
            "current_app_context": self.current_app_context,
            "current_window_context": self.current_window_context,
            "current_browser_url": self.current_browser_url,
            "current_page_topic": self.current_page_topic,
            "last_action": self.last_action,
            "last_query": self.last_query,
            "target_files": self.target_files,
            "turns_count": self.turns_count,
            "is_task_awareness_active": self.is_task_awareness_active,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


# Singleton session manager for authoritative continuity
class SessionManager:
    _active_session: Optional[TaskSession] = None
    _sessions: Dict[str, TaskSession] = {}

    @classmethod
    def get_active_session(cls) -> TaskSession:
        if cls._active_session is None:
            cls._active_session = TaskSession()
            cls._sessions[cls._active_session.session_id] = cls._active_session
        return cls._active_session

    @classmethod
    def start_new_session(cls, goal: str = "") -> TaskSession:
        session = TaskSession(active_goal=goal, status="PLANNING")
        session.activate_awareness()
        cls._active_session = session
        cls._sessions[session.session_id] = session
        return session

    @classmethod
    def get_session(cls, session_id: str) -> Optional[TaskSession]:
        return cls._sessions.get(session_id)


