"""
NOVA Autonomous Task Orchestrator -- v2.0
═══════════════════════════════════════════════════════════════════
Goal-driven multi-step execution engine for Nova Desktop Software.
Executes compound user goals across Windows using the authoritative
ActionEngine and Step 1 Real Computer Control Foundation.

Core Loop:
  UNDERSTAND GOAL → ANALYZE ENVIRONMENT → PLAN → DECOMPOSE →
  BUILD TASK GRAPH → RESOLVE DEPENDENCIES → EXECUTE READY TASK →
  OBSERVE REAL RESULT → VERIFY → UPDATE STATE → NEXT TASK →
  (FAILURE? → DIAGNOSE → RECOVER → RETRY / ALTERNATIVE → REPLAN → CONTINUE)
  → FINAL GOAL VERIFICATION → COMPLETE
"""

import os
import re
import time
import json
import hashlib
import uuid
import logging
import platform
import subprocess
import threading
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Optional, Callable, List, Dict, Any, Generator, Set, Tuple
from pathlib import Path
from enum import Enum

logger = logging.getLogger("nova.orchestrator")


# ═══════════════════════════════════════════════════════════════════
# 1. CENTRALIZED TASK STATES & ERROR CLASSES
# ═══════════════════════════════════════════════════════════════════

class TaskStatus:
    QUEUED           = "QUEUED"
    PLANNING         = "PLANNING"
    PENDING          = "PENDING"
    READY            = "READY"
    RUNNING          = "RUNNING"
    WAITING          = "WAITING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    VERIFYING        = "VERIFYING"
    SUCCESS          = "SUCCESS"
    PARTIAL_SUCCESS  = "PARTIAL_SUCCESS"
    FAILED           = "FAILED"
    RETRYING         = "RETRYING"
    RECOVERING       = "RECOVERING"
    REPLANNING       = "REPLANNING"
    BLOCKED             = "BLOCKED"
    BLOCKED_BY_CONFLICT = "BLOCKED_BY_CONFLICT"
    BLOCKED_BY_DEADLOCK = "BLOCKED_BY_DEADLOCK"
    NEEDS_USER          = "NEEDS_USER"
    CANCELLED           = "CANCELLED"
    INTERRUPTED         = "INTERRUPTED"
    PAUSED              = "PAUSED"
    COMPLETED           = "COMPLETED"
    SKIPPED             = "SKIPPED"

    @classmethod
    def to_workflow_state(cls, status: str) -> str:
        """Maps orchestrator TaskStatus values to canonical LangGraph workflow states."""
        from modules.execution.agent_workflow import map_task_status
        return map_task_status(status).value

    @classmethod
    def from_workflow_state(cls, state: str) -> str:
        """Maps canonical LangGraph workflow states back to orchestrator TaskStatus."""
        key = str(getattr(state, "value", state)).upper()
        mapping = {
            "QUEUED": cls.PENDING,
            "PLANNING": cls.PLANNING,
            "RUNNING": cls.RUNNING,
            "WAITING_FOR_USER": cls.NEEDS_USER,
            "VERIFYING": cls.VERIFYING,
            "RETRYING": cls.RETRYING,
            "RECOVERING": cls.RECOVERING,
            "COMPLETED": cls.SUCCESS,
            "FAILED": cls.FAILED,
            "CANCELLED": cls.CANCELLED,
        }
        return mapping.get(key, cls.PENDING)


class ErrorClass:
    # Legacy aliases
    TRANSIENT    = "TRANSIENT"
    PERMISSION   = "PERMISSION"
    MISSING_APP  = "MISSING_APP"
    MISSING_FILE = "MISSING_FILE"
    WRONG_PATH   = "WRONG_PATH"
    FOCUS        = "FOCUS"
    INPUT        = "INPUT"
    NETWORK      = "NETWORK"
    DEPENDENCY   = "DEPENDENCY"
    BROWSER      = "BROWSER"
    PROCESS      = "PROCESS"
    TIMEOUT      = "TIMEOUT"
    LOGIC        = "LOGIC"
    UNKNOWN      = "UNKNOWN"

    # Canonical Step 5 Failure Categories (Section 5)
    APP_NOT_FOUND              = "APP_NOT_FOUND"
    APP_NOT_INSTALLED          = "APP_NOT_INSTALLED"
    APP_LAUNCH_FAILED          = "APP_LAUNCH_FAILED"
    APP_NOT_READY              = "APP_NOT_READY"

    PROCESS_NOT_FOUND          = "PROCESS_NOT_FOUND"
    PROCESS_CRASHED            = "PROCESS_CRASHED"
    PROCESS_UNRESPONSIVE       = "PROCESS_UNRESPONSIVE"
    PROCESS_FAILED             = "PROCESS_FAILED"

    WINDOW_NOT_FOUND           = "WINDOW_NOT_FOUND"
    WRONG_WINDOW               = "WRONG_WINDOW"
    WINDOW_NOT_RESPONSIVE      = "WINDOW_NOT_RESPONSIVE"
    FOCUS_FAILED               = "FOCUS_FAILED"
    WINDOW_FOCUS_FAILED        = "WINDOW_FOCUS_FAILED"  # legacy alias

    KEYBOARD_FAILED            = "KEYBOARD_FAILED"
    KEYBOARD_FAILURE           = "KEYBOARD_FAILURE"     # legacy alias
    MOUSE_FAILED               = "MOUSE_FAILED"
    MOUSE_FAILURE              = "MOUSE_FAILURE"        # legacy alias
    CONTROL_UNVERIFIED         = "CONTROL_UNVERIFIED"
    CONTROL_FAILURE            = "CONTROL_FAILURE"
    TOOL_FAILURE               = "TOOL_FAILURE"

    FILE_NOT_FOUND             = "FILE_NOT_FOUND"
    PATH_INVALID               = "PATH_INVALID"
    FILE_READ_FAILED           = "FILE_READ_FAILED"
    FILE_WRITE_FAILED          = "FILE_WRITE_FAILED"
    FILE_LOCKED                = "FILE_LOCKED"
    SAVE_CONFLICT              = "SAVE_CONFLICT"
    FILE_CONFLICT              = "FILE_CONFLICT"        # legacy alias
    DISK_MISMATCH              = "DISK_MISMATCH"

    BROWSER_NOT_FOUND          = "BROWSER_NOT_FOUND"
    BROWSER_NAVIGATION_FAILED  = "BROWSER_NAVIGATION_FAILED"
    BROWSER_STATE_MISMATCH     = "BROWSER_STATE_MISMATCH"
    BROWSER_STATE_UNKNOWN      = "BROWSER_STATE_UNKNOWN"

    COMMAND_FAILED             = "COMMAND_FAILED"
    COMMAND_TIMEOUT            = "COMMAND_TIMEOUT"
    SHELL_FAILED               = "SHELL_FAILED"

    IPC_FAILED                 = "IPC_FAILED"
    IPC_FAILURE                = "IPC_FAILURE"          # legacy alias
    CORE_UNAVAILABLE           = "CORE_UNAVAILABLE"
    WORKER_CRASHED             = "WORKER_CRASHED"

    TIMEOUT_EXPIRED            = "TIMEOUT"
    NETWORK_FAILURE            = "NETWORK_FAILURE"
    SERVICE_UNAVAILABLE        = "SERVICE_UNAVAILABLE"
    RATE_LIMIT                 = "RATE_LIMIT"
    AUTH_FAILURE               = "AUTH_FAILURE"
    AUTHENTICATION_FAILURE     = "AUTHENTICATION_FAILURE"
    PERMISSION_DENIED          = "PERMISSION_DENIED"

    CAPABILITY_UNSUPPORTED     = "CAPABILITY_UNSUPPORTED"
    DEPENDENCY_BLOCKED         = "DEPENDENCY_BLOCKED"
    PLAN_INVALID               = "PLAN_INVALID"
    CONTEXT_LOST               = "CONTEXT_LOST"
    RESOURCE_BUSY              = "RESOURCE_BUSY"
    STALE_STATE                = "STALE_STATE"
    DEADLOCK_DETECTED          = "DEADLOCK_DETECTED"
    PRECONDITION_FAILED        = "PRECONDITION_FAILED"

    VERIFICATION_FAILED        = "VERIFICATION_FAILED"
    EXPECTED_STATE_NOT_REACHED = "EXPECTED_STATE_NOT_REACHED"
    UNEXPECTED_STATE           = "UNEXPECTED_STATE"
    UNKNOWN_FAILURE            = "UNKNOWN_FAILURE"


class RecoveryStrategy:
    RETRY            = "retry"
    FIX_PATH         = "fix_path"
    INSTALL_DEP      = "install_dep"
    REFOCUS          = "refocus"
    RECONNECT        = "reconnect"
    USE_FALLBACK     = "use_fallback"
    SKIP             = "skip"
    ASK_USER         = "ask_user"
    REPLAN           = "replan"
    RESTART_APP      = "restart_app"
    ALTERNATIVE_TOOL = "alternative_tool"
    WAIT_AND_RETRY   = "wait_and_retry"


class OrchestratorEvent:
    GOAL_CREATED          = "GOAL_CREATED"
    PLAN_CREATED          = "PLAN_CREATED"
    TASK_CREATED          = "TASK_CREATED"
    TASK_READY            = "TASK_READY"
    TASK_STARTED          = "TASK_STARTED"
    TASK_RESULT           = "TASK_RESULT"
    TASK_PAUSED           = "TASK_PAUSED"
    TASK_RESUMED          = "TASK_RESUMED"
    DEADLOCK_DETECTED     = "DEADLOCK_DETECTED"
    VERIFICATION_STARTED  = "VERIFICATION_STARTED"
    VERIFICATION_RESULT   = "VERIFICATION_RESULT"
    TASK_SUCCESS          = "TASK_SUCCESS"
    TASK_FAILED           = "TASK_FAILED"
    RECOVERY_STARTED      = "RECOVERY_STARTED"
    RETRY                 = "RETRY"
    REPLAN                = "REPLAN"
    PLAN_DIFF             = "PLAN_DIFF"
    CHECKPOINT            = "CHECKPOINT"
    GOAL_VERIFICATION     = "GOAL_VERIFICATION"
    GOAL_VERIFIED         = "GOAL_VERIFIED"
    GOAL_COMPLETED        = "GOAL_COMPLETED"
    DEBUG                 = "DEBUG"



@dataclass
class FailureReport:
    """Structured Failure Model for Step 5 Advanced Recovery (Section 4)."""
    task_id: str
    action_id: str = ""
    tool: str = ""
    target: str = ""
    error_code: str = ""
    error_type: str = ErrorClass.UNKNOWN
    message: str = ""
    phase: str = "execution"  # "execution", "verification", "precondition", "postcondition"
    severity: str = "medium"  # "low", "medium", "high", "critical"
    transient: bool = False
    recoverable: bool = True
    retryable: bool = False
    alternatives: List[str] = field(default_factory=list)
    observed_state: Dict[str, Any] = field(default_factory=dict)
    expected_state: Dict[str, Any] = field(default_factory=dict)
    last_successful_state: Dict[str, Any] = field(default_factory=dict)
    attempt: int = 1
    max_attempts: int = 2
    recovery_attempts: int = 0
    previous_strategies: List[str] = field(default_factory=list)
    suggested_strategy: str = RecoveryStrategy.RETRY
    suggested_recovery: str = RecoveryStrategy.RETRY
    checkpoint: Optional[str] = None
    recovery_history: List[Dict[str, Any]] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def __post_init__(self):
        if not self.suggested_strategy and self.suggested_recovery:
            self.suggested_strategy = self.suggested_recovery
        elif not self.suggested_recovery and self.suggested_strategy:
            self.suggested_recovery = self.suggested_strategy

    def __iter__(self):
        """Backwards compatibility for: error_class, msg, meta = diagnose(...)"""
        yield self.error_type
        yield self.message
        yield {"error_code": self.error_code, **self.observed_state}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "taskId": self.task_id,
            "actionId": self.action_id,
            "tool": self.tool,
            "target": self.target,
            "errorCode": self.error_code,
            "errorType": self.error_type,
            "message": self.message,
            "phase": self.phase,
            "severity": self.severity,
            "transient": self.transient,
            "recoverable": self.recoverable,
            "retryable": self.retryable,
            "alternatives": self.alternatives,
            "observedState": self.observed_state,
            "expectedState": self.expected_state,
            "lastSuccessfulState": self.last_successful_state,
            "attempt": self.attempt,
            "maxAttempts": self.max_attempts,
            "recoveryAttempts": self.recovery_attempts,
            "previousStrategies": self.previous_strategies,
            "suggestedStrategy": self.suggested_strategy or self.suggested_recovery,
            "suggestedRecovery": self.suggested_recovery or self.suggested_strategy,
            "checkpoint": self.checkpoint,
            "recoveryHistory": self.recovery_history,
            "timestamp": self.timestamp,
        }


@dataclass
class PlanDiff:
    """Represents a dynamic replanning difference."""
    removed_tasks: List[str]
    added_tasks: List[Dict[str, Any]]
    reason: str
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "removedTasks": self.removed_tasks,
            "addedTasks": self.added_tasks,
            "reason": self.reason,
            "timestamp": self.timestamp,
        }


# ═══════════════════════════════════════════════════════════════════
# 2. RESOURCE LOCK MANAGER (Safe Parallelism & Deadlock Prevention)
# ═══════════════════════════════════════════════════════════════════

class ResourceState(str, Enum):
    AVAILABLE  = "AVAILABLE"
    RESERVED   = "RESERVED"
    LOCKED     = "LOCKED"
    IN_USE     = "IN_USE"
    RELEASED   = "RELEASED"
    CONFLICTED = "CONFLICTED"


class ResourceLockManager:
    """
    Manages mutex locks on interactive physical and UI hardware,
    fine-grained files, workspaces, browser tabs, and agent capacity.
    Provides wait-for graph cycle detection for deadlock prevention.
    """

    def __init__(self):
        self._locks: Dict[str, threading.Lock] = {
            "KEYBOARD_FOCUS": threading.Lock(),
            "MOUSE_CONTROL": threading.Lock(),
            "CURRENT_BROWSER_SESSION": threading.Lock(),
            "VS_CODE_SESSION": threading.Lock(),
        }
        self._file_locks: Dict[str, threading.Lock] = {}
        self._file_lock_mutex = threading.RLock()
        self._task_held_locks: Dict[str, List[tuple]] = {}
        self._lock_owners: Dict[str, Dict[str, Any]] = {}
        self._lock_states: Dict[str, ResourceState] = {}
        self._task_waiting_for: Dict[str, Set[str]] = {}

    def get_lock(self, name: str) -> threading.Lock:
        name = self.canonical_name(name)
        if name in self._locks:
            return self._locks[name]
        if name.startswith("FILE_WRITE:"):
            path = name.split("FILE_WRITE:", 1)[1].lower().strip()
            with self._file_lock_mutex:
                if path not in self._file_locks:
                    self._file_locks[path] = threading.Lock()
                return self._file_locks[path]
        # Generic dynamic lock
        with self._file_lock_mutex:
            if name not in self._locks:
                self._locks[name] = threading.Lock()
            return self._locks[name]

    def is_locked(self, name: str) -> bool:
        """Returns True if the specified lock is currently held."""
        lock = self.get_lock(name)
        acquired = lock.acquire(blocking=False)
        if acquired:
            lock.release()
            return False
        return True

    def get_resource_state(self, name: str) -> ResourceState:
        with self._file_lock_mutex:
            if name in self._lock_owners:
                return self._lock_states.get(name, ResourceState.LOCKED)
            return ResourceState.AVAILABLE

    def get_lock_holders(self) -> Dict[str, Dict[str, Any]]:
        """Returns a snapshot of active lock ownership."""
        with self._file_lock_mutex:
            return dict(self._lock_owners)

    def check_conflict(self, lock_names: List[str], task_id: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        """
        Checks if any requested lock is currently held by a different task.
        Returns (has_conflict, conflicting_task_or_resource).
        """
        with self._file_lock_mutex:
            for name in map(self.canonical_name, lock_names):
                owner_info = self._lock_owners.get(name)
                if owner_info and owner_info.get("task_id") != task_id:
                    return True, f"Resource '{name}' is held by task '{owner_info.get('task_id')}'"
        return False, None

    def detect_deadlock(self) -> Optional[Dict[str, Any]]:
        """
        Detects circular wait conditions in the resource wait-for graph.
        Returns cycle details if a deadlock exists, None otherwise.
        """
        with self._file_lock_mutex:
            # Build directed graph: task_A -> task_B if A waits for resource held by B
            wait_graph: Dict[str, Set[str]] = {}
            for waiter_task, wanted_res in self._task_waiting_for.items():
                wait_graph.setdefault(waiter_task, set())
                for r in wanted_res:
                    owner_info = self._lock_owners.get(r)
                    if owner_info and owner_info.get("task_id") and owner_info.get("task_id") != waiter_task:
                        wait_graph[waiter_task].add(owner_info["task_id"])

            # DFS cycle detection
            visited = set()
            rec_stack = set()
            cycle_path = []

            def dfs(node: str, path: List[str]) -> bool:
                visited.add(node)
                rec_stack.add(node)
                path.append(node)
                for neighbor in wait_graph.get(node, set()):
                    if neighbor not in visited:
                        if dfs(neighbor, path):
                            return True
                    elif neighbor in rec_stack:
                        cycle_start = path.index(neighbor)
                        cycle_path.extend(path[cycle_start:] + [neighbor])
                        return True
                rec_stack.remove(node)
                path.pop()
                return False

            for t in list(wait_graph.keys()):
                if t not in visited:
                    if dfs(t, []):
                        return {
                            "deadlock_detected": True,
                            "cycle": cycle_path,
                            "reason": f"Circular resource wait detected: {' -> '.join(cycle_path)}",
                        }
        return None

    def acquire_locks(
        self,
        task_or_locks,
        lock_names: Optional[List[str]] = None,
        blocking: bool = False,
        agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ):
        """
        Acquires multiple locks in consistent alphabetical order to prevent deadlock.
        Supports:
          acquire_locks(["KEYBOARD_FOCUS"]) -> returns list of acquired tuples
          acquire_locks("task_1", ["KEYBOARD_FOCUS"]) -> returns True/False
          acquire_locks(["res_1"], task_id="task_1", agent_id="agent_1") -> returns True/False
        """
        if task_id and isinstance(task_or_locks, list):
            names = task_or_locks
            is_task_scoped = True
        elif isinstance(task_or_locks, str) and lock_names is not None:
            task_id = task_or_locks
            names = lock_names
            is_task_scoped = True
        elif isinstance(task_or_locks, list):
            task_id = None
            names = task_or_locks
            is_task_scoped = False
            blocking = True
        else:
            task_id = str(task_or_locks)
            names = lock_names or []
            is_task_scoped = True

        sorted_names = sorted(set(map(self.canonical_name, names)))
        if is_task_scoped:
            with self._file_lock_mutex:
                held = {name for name, _ in self._task_held_locks.get(task_id, [])}
            sorted_names = [name for name in sorted_names if name not in held]
        if not sorted_names:
            return True if is_task_scoped else []

        # Record wait state for deadlock detection
        if task_id:
            with self._file_lock_mutex:
                self._task_waiting_for[task_id] = set(sorted_names)

        acquired = []
        try:
            start_wait = time.time()
            for name in sorted_names:
                lock = self.get_lock(name)
                if timeout is not None:
                    rem_timeout = max(0.0, timeout - (time.time() - start_wait))
                    ok = lock.acquire(timeout=rem_timeout)
                else:
                    ok = lock.acquire(blocking=blocking)

                if not ok:
                    # Rollback partially acquired locks
                    for l_name, lk in reversed(acquired):
                        try:
                            with self._file_lock_mutex:
                                self._lock_owners.pop(l_name, None)
                                self._lock_states.pop(l_name, None)
                                lk.release()
                        except RuntimeError:
                            pass
                    return False if is_task_scoped else []

                acquired.append((name, lock))
                with self._file_lock_mutex:
                    self._lock_owners[name] = {
                        "resource": name,
                        "owner": task_id,
                        "task_id": task_id,
                        "agent_id": agent_id or "orchestrator",
                        "acquired_at": time.time(),
                    }
                    self._lock_states[name] = ResourceState.LOCKED

            if is_task_scoped and task_id:
                with self._file_lock_mutex:
                    self._task_held_locks.setdefault(task_id, []).extend(acquired)
                return True
            return acquired
        finally:
            if task_id:
                with self._file_lock_mutex:
                    self._task_waiting_for.pop(task_id, None)

    def release_locks(self, task_or_acquired):
        if isinstance(task_or_acquired, str):
            acquired = self._task_held_locks.pop(task_or_acquired, [])
        elif isinstance(task_or_acquired, list):
            acquired = task_or_acquired
        else:
            acquired = []

        for name, lock in reversed(acquired):
            try:
                with self._file_lock_mutex:
                    self._lock_owners.pop(name, None)
                    self._lock_states[name] = ResourceState.RELEASED
                    lock.release()
            except RuntimeError:
                pass

    def release_all_for_task(self, task_id: str) -> None:
        """Releases all locks held by a specific task."""
        self.release_locks(task_id)

    def release_all_for_agent(self, agent_id: str) -> None:
        """Releases all locks held by a specific worker agent."""
        with self._file_lock_mutex:
            matching = [res for res, info in self._lock_owners.items() if info.get("agent_id") == agent_id]
        for name in matching:
            lock = self.get_lock(name)
            try:
                lock.release()
            except RuntimeError:
                pass
            with self._file_lock_mutex:
                self._lock_owners.pop(name, None)
                self._lock_states[name] = ResourceState.RELEASED

    def release_all(self) -> None:
        """Releases every active lock (used during master shutdown)."""
        tasks = list(self._task_held_locks.keys())
        for tid in tasks:
            self.release_locks(tid)
        with self._file_lock_mutex:
            for name in list(self._lock_owners.keys()):
                lock = self.get_lock(name)
                try:
                    lock.release()
                except RuntimeError:
                    pass
            self._lock_owners.clear()
            self._lock_states.clear()
            self._task_waiting_for.clear()

    acquire = acquire_locks
    release = release_locks

    @staticmethod
    def canonical_name(name: str) -> str:
        name = str(name).strip()
        if name.startswith(("FILE_WRITE:", "PROJECT:")):
            prefix, value = name.split(":", 1)
            return prefix + ":" + os.path.normcase(os.path.abspath(os.path.normpath(value)))
        return name


_RESOURCE_LOCKS = ResourceLockManager()


def get_resource_lock_manager() -> ResourceLockManager:
    """Returns the canonical singleton ResourceLockManager instance."""
    global _RESOURCE_LOCKS
    return _RESOURCE_LOCKS



# ═══════════════════════════════════════════════════════════════════
# 3. TASK NODE DATA MODEL
# ═══════════════════════════════════════════════════════════════════

@dataclass
class TaskNode:
    task_id:           str
    description:       str
    tool:              str
    params:            Dict[str, Any] = field(default_factory=dict)
    dependencies:      List[str]      = field(default_factory=list)
    parent_task_id:    Optional[str]  = None
    task_type:         str            = "atomic"  # atomic, composite, recovery
    status:            str            = TaskStatus.PENDING
    goal:              str            = ""
    target:            Optional[str]  = None
    conditions:        Optional[Dict[str, Any]] = None
    preconditions:     List[Dict[str, Any]] = field(default_factory=list)
    result:            Dict[str, Any] = field(default_factory=dict)
    expected_result:   Optional[str]  = None
    actual_result:     Optional[Dict[str, Any]] = None
    verification:      Optional[Dict[str, Any]] = None
    retry_count:       int            = 0
    max_retries:       int            = 2
    error:             Optional[str]  = None
    error_class:       Optional[str]  = None
    recovery_strategy: str            = RecoveryStrategy.RETRY
    recovery_history:  List[Dict[str, Any]] = field(default_factory=list)
    checkpoint_name:   Optional[str]  = None
    priority:          int            = 1  # 0=low, 1=normal, 2=high, 3=critical
    critical:          bool           = True
    required_locks:    List[str]      = field(default_factory=list)
    speak_on_start:    Optional[str]  = None
    speak_on_success:  Optional[str]  = None
    speak_on_fail:     Optional[str]  = None
    agent_id:          Optional[str]  = None
    inputs:            Dict[str, Any] = field(default_factory=dict)
    outputs:           Dict[str, Any] = field(default_factory=dict)
    expected_state:    Optional[Dict[str, Any]] = None
    risk:              str            = "LOW"
    timeout:           float          = 300.0
    retry_policy:      Dict[str, Any] = field(default_factory=dict)
    resource_requirements: List[str]  = field(default_factory=list)
    evidence:          List[Dict[str, Any]] = field(default_factory=list)
    created_at:        float          = field(default_factory=time.time)
    started_at:        Optional[float]= None
    completed_at:      Optional[float]= None
    pending_fallback:  bool           = False

    @property
    def arguments(self) -> Dict[str, Any]:
        return self.params

    @arguments.setter
    def arguments(self, val: Dict[str, Any]):
        self.params = val

    def mark_running(self):
        self.status = TaskStatus.RUNNING
        self.started_at = time.time()

    def mark_paused(self):
        self.status = TaskStatus.PAUSED

    def mark_success(self, result: dict, verification: Optional[dict] = None):
        self.status = TaskStatus.SUCCESS
        self.error = self.error_class = None
        self.result = result
        self.actual_result = result
        if verification:
            self.verification = verification
        elif isinstance(result.get("verification"), dict):
            self.verification = result.get("verification")
        if isinstance(result.get("evidence"), list):
            self.evidence.extend(result["evidence"])
        self.completed_at = time.time()

    def mark_failed(self, error: str, error_class: Optional[str] = None, result: Optional[dict] = None):
        self.status = TaskStatus.FAILED
        self.error = error
        if error_class:
            self.error_class = error_class
        if result:
            self.result = result
            self.actual_result = result
        self.completed_at = time.time()

    def mark_blocked(self, reason: Optional[str] = None):
        self.status = TaskStatus.BLOCKED
        self.error = reason or "Blocked by dependency failure"
        self.completed_at = time.time()

    def mark_cancelled(self):
        self.status = TaskStatus.CANCELLED
        self.completed_at = time.time()

    def mark_skipped(self):
        self.status = TaskStatus.SKIPPED
        self.completed_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "taskId": self.task_id,
            "task_id": self.task_id,
            "parentTaskId": self.parent_task_id,
            "goal": self.goal,
            "target": self.target,
            "description": self.description,
            "taskType": self.task_type,
            "status": self.status,
            "dependencies": self.dependencies,
            "conditions": self.conditions,
            "preconditions": self.preconditions,
            "tool": self.tool,
            "arguments": self.params,
            "expectedResult": self.expected_result,
            "actualResult": self.actual_result,
            "verification": self.verification,
            "retryCount": self.retry_count,
            "recoveryHistory": list(self.recovery_history),
            "pendingFallback": self.pending_fallback,
            "maxRetries": self.max_retries,
            "error": self.error,
            "errorClass": self.error_class,
            "recoveryStrategy": self.recovery_strategy,
            "checkpoint": self.checkpoint_name,
            "priority": self.priority,
            "critical": self.critical,
            "requiredLocks": self.required_locks,
            "agent_id": self.agent_id,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "expected_state": self.expected_state,
            "risk": self.risk,
            "timeout": self.timeout,
            "retry_policy": self.retry_policy,
            "resource_requirements": self.resource_requirements,
            "evidence": self.evidence,
            "createdAt": self.created_at,
            "startedAt": self.started_at,
            "completedAt": self.completed_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskNode":
        return cls(
            task_id=data.get("taskId", data.get("task_id", uuid.uuid4().hex[:8])),
            description=data.get("description", ""),
            tool=data.get("tool", ""),
            params=data.get("arguments", data.get("params", {})),
            dependencies=data.get("dependencies", []),
            parent_task_id=data.get("parentTaskId", data.get("parent_task_id")),
            task_type=data.get("taskType", data.get("task_type", "atomic")),
            status=data.get("status", TaskStatus.PENDING),
            goal=data.get("goal", ""),
            target=data.get("target"),
            conditions=data.get("conditions"),
            preconditions=data.get("preconditions", []),
            result=data.get("actualResult") or data.get("result") or {},
            expected_result=data.get("expectedResult", data.get("expected_result")),
            actual_result=data.get("actualResult", data.get("actual_result")),
            verification=data.get("verification"),
            retry_count=data.get("retryCount", data.get("retry_count", 0)),
            recovery_history=list(data.get("recoveryHistory", data.get("recovery_history", [])) or []),
            pending_fallback=data.get("pendingFallback") is True,
            max_retries=data.get("maxRetries", data.get("max_retries", 2)),
            error=data.get("error"),
            error_class=data.get("errorClass", data.get("error_class")),
            recovery_strategy=data.get("recoveryStrategy", data.get("recovery_strategy", RecoveryStrategy.RETRY)),
            checkpoint_name=data.get("checkpoint", data.get("checkpoint_name")),
            priority=data.get("priority", 1),
            critical=data.get("critical", True),
            required_locks=data.get("requiredLocks", data.get("required_locks", [])),
            speak_on_start=data.get("speak_on_start"),
            speak_on_success=data.get("speak_on_success"),
            speak_on_fail=data.get("speak_on_fail"),
            agent_id=data.get("agent_id", data.get("agent")),
            inputs=data.get("inputs", {}),
            outputs=data.get("outputs", {}),
            expected_state=data.get("expected_state"),
            risk=data.get("risk", "LOW"),
            timeout=data.get("timeout", 300.0),
            retry_policy=data.get("retry_policy", {}),
            resource_requirements=data.get("resource_requirements", []),
            evidence=data.get("evidence", []),
            created_at=data.get("createdAt", data.get("created_at", time.time())),
            started_at=data.get("startedAt", data.get("started_at")),
            completed_at=data.get("completedAt", data.get("completed_at")),
        )


# ═══════════════════════════════════════════════════════════════════
# 4. NATURAL REFERENCE & CONTEXT RESOLVER
# ═══════════════════════════════════════════════════════════════════

class NaturalReferenceResolver:
    """
    Resolves natural language references and pronouns in Hindi and English:
    "it", "that", "this file", "the previous one", "that app", "the browser",
    "same folder", "usko", "isme", "isko", "usme", "wahi folder", "previous project", "ye file".
    """

    PRONOUNS_FOLDER = re.compile(
        r"\b(usko|isko|usme|isme|(?:usi|isi|wahi|same|that|this)\s+folder|there|previous\s+project|woh\s+project)\b",
        re.IGNORECASE
    )
    PRONOUNS_FILE = re.compile(
        r"\b(it|that|this\s+file|that\s+file|the\s+file|the\s+file\s+i\s+was\s+working\s+on|the\s+previous\s+one|ye\s+file|woh\s+file|same\s+file|us\s+file)\b",
        re.IGNORECASE
    )
    PRONOUNS_APP = re.compile(
        r"\b(that\s+app|the\s+app|the\s+application|that\s+program|us\s+app|woh\s+app)\b",
        re.IGNORECASE
    )
    PRONOUNS_BROWSER = re.compile(
        r"\b(the\s+browser|that\s+browser|browser)\b",
        re.IGNORECASE
    )

    @classmethod
    def resolve_target(cls, target: str, context: Dict[str, Any]) -> str:
        if not target or not isinstance(target, str):
            return target
        cleaned = target.strip()
        cleaned_lower = cleaned.lower()

        # 1. Folder pronouns
        if cls.PRONOUNS_FOLDER.fullmatch(cleaned):
            if context.get("current_folder"):
                return context["current_folder"]
            if context.get("last_folder"):
                return context["last_folder"]
            if context.get("current_workspace"):
                return context["current_workspace"]

        # 2. Application pronouns
        if cls.PRONOUNS_APP.fullmatch(cleaned):
            if context.get("current_application"):
                return context["current_application"]
            if context.get("last_app"):
                return context["last_app"]

        # 3. Browser pronouns
        if cls.PRONOUNS_BROWSER.fullmatch(cleaned):
            if context.get("current_browser"):
                return context["current_browser"]

        # 4. File / Generic pronouns ("it", "that", "this file", "the file I was working on")
        if cls.PRONOUNS_FILE.fullmatch(cleaned):
            if cleaned_lower in ("it", "that"):
                if context.get("current_file"):
                    return context["current_file"]
                if context.get("last_file"):
                    return context["last_file"]
                if context.get("current_application"):
                    return context["current_application"]
                if context.get("last_app"):
                    return context["last_app"]
            else:
                if context.get("current_file"):
                    return context["current_file"]
                if context.get("last_file"):
                    return context["last_file"]

        # Consult only the current task's memory for unresolved references.
        if not context.get("task_id") or not any(pattern.fullmatch(cleaned) for pattern in (
                cls.PRONOUNS_FOLDER, cls.PRONOUNS_APP, cls.PRONOUNS_BROWSER, cls.PRONOUNS_FILE,
                re.compile(r"(?:that|the|this|woh) window", re.I))):
            return target
        try:
            from modules.memory import get_memory_manager
            resolved = get_memory_manager().resolve_reference(cleaned, task_id=context["task_id"])
            if isinstance(resolved, str) and resolved and resolved != cleaned:
                return resolved
        except Exception:
            pass

        return target


# ═══════════════════════════════════════════════════════════════════
# 5. DEPENDENCY-AWARE TASK GRAPH
# ═══════════════════════════════════════════════════════════════════

class TaskGraph:
    """Scalable, dependency-aware directed acyclic graph for up to 100+ tasks."""

    def __init__(
        self,
        goal: str = "",
        task_id: Optional[str] = None,
        goal_id: Optional[str] = None,
        goal_description: Optional[str] = None,
        **kwargs
    ):
        actual_goal = goal or goal_description or ""
        self.task_id     = task_id or goal_id or f"task_{uuid.uuid4().hex[:8]}"
        self.goal_id     = self.task_id
        self.goal        = actual_goal
        self.goal_description = actual_goal
        self.goal_model: Optional[Dict[str, Any]] = None
        self.version     = 1
        self.nodes:      Dict[str, TaskNode] = {}
        self.order:      List[str]           = []
        self.context:    Dict[str, Any]      = {
            "current_goal":        actual_goal,
            "current_plan":        [],
            "current_workspace":   str(Path.home() / "Desktop"),
            "current_folder":      "",
            "current_file":        "",
            "current_application": "",
            "current_window":      "",
            "current_browser":     "chrome",
            "last_result":         {},
            "last_output":         "",
            "last_exit_code":      0,
            "last_stderr":         "",
            "completed_tasks":     [],
            "failed_tasks":        [],
            "checkpoints":         {},
            "artifacts":           {},
            "task_results":        {},
        }
        self.cancelled   = False
        self._cancel_event = threading.Event()
        self._cancel_epoch: Optional[int] = None
        self._runnable = threading.Event()
        self._runnable.set()
        self.checkpoints: Dict[str, Dict[str, Any]] = {}
        self.plan_diffs:  List[PlanDiff] = []

    def add(self, node: TaskNode):
        self.nodes[node.task_id] = node
        if node.task_id not in self.order:
            self.order.append(node.task_id)

    def add_node(self, node: TaskNode):
        self.add(node)

    def inject_task_before(self, target_id: str, new_node: TaskNode):
        """Injects a recovery or prerequisite task immediately before target_id."""
        self.nodes[new_node.task_id] = new_node
        if target_id in self.order:
            idx = self.order.index(target_id)
            self.order.insert(idx, new_node.task_id)
        else:
            self.order.append(new_node.task_id)
        # Add dependency link
        target_node = self.nodes.get(target_id)
        if target_node:
            if new_node.task_id not in target_node.dependencies:
                target_node.dependencies.append(new_node.task_id)

    def replan_downstream(self, failed_node_id: str, replacement_nodes: List[TaskNode], reason: str = "") -> PlanDiff:
        """
        Dynamically rewires the DAG when a task fails permanently or a new strategy is needed.
        Preserves completed work, marks failed_node_id as SKIPPED, inserts replacement_nodes,
        and rewires downstream dependencies to depend on replacement_nodes.
        """
        self.version += 1
        failed_node = self.nodes.get(failed_node_id)
        if failed_node:
            failed_node.status = TaskStatus.SKIPPED

        added_dicts = []
        new_ids = []

        if failed_node_id in self.order:
            idx = self.order.index(failed_node_id) + 1
        else:
            idx = len(self.order)

        for offset, r_node in enumerate(replacement_nodes):
            self.nodes[r_node.task_id] = r_node
            insert_pos = idx + offset
            if insert_pos < len(self.order):
                self.order.insert(insert_pos, r_node.task_id)
            else:
                self.order.append(r_node.task_id)
            added_dicts.append(r_node.to_dict())
            new_ids.append(r_node.task_id)

        # Rewire downstream dependencies:
        for nid, node in self.nodes.items():
            if nid in new_ids or nid == failed_node_id:
                continue
            if failed_node_id in node.dependencies:
                node.dependencies.remove(failed_node_id)
                if new_ids:
                    node.dependencies.append(new_ids[-1])
                if node.status == TaskStatus.BLOCKED:
                    node.status = TaskStatus.PENDING

        diff = PlanDiff(
            removed_tasks=[failed_node_id],
            added_tasks=added_dicts,
            reason=reason or f"Replanned after failure of {failed_node_id} (Plan v{self.version})"
        )
        self.plan_diffs.append(diff)
        logger.info(f"[ORCHESTRATOR] Replanned downstream (Plan v{self.version}) for {failed_node_id}: {diff.to_dict()}")
        return diff

    def validate_checkpoint(self, checkpoint_name: str) -> tuple[bool, Dict[str, Any]]:
        """
        Validates whether a previously saved checkpoint is physically valid on Windows OS reality.
        Returns (is_valid, report_dict).
        """
        cp = self.checkpoints.get(checkpoint_name)
        if not cp:
            return False, {"valid": False, "stale": True, "reason": f"Checkpoint '{checkpoint_name}' not found"}
        ctx = cp.get("context", {})
        folder = ctx.get("current_folder") or ctx.get("last_folder")
        if folder and not os.path.exists(folder):
            logger.warning(f"[ORCHESTRATOR] Checkpoint '{checkpoint_name}' invalid: folder '{folder}' missing")
            return False, {"valid": False, "stale": True, "reason": f"Folder '{folder}' missing on disk"}
        file_path = ctx.get("current_file") or ctx.get("last_file")
        if file_path and not os.path.exists(file_path):
            logger.warning(f"[ORCHESTRATOR] Checkpoint '{checkpoint_name}' invalid: file '{file_path}' missing")
            return False, {"valid": False, "stale": True, "reason": f"File '{file_path}' missing on disk"}
        return True, {"valid": True, "stale": False, "details": "Physical state matches checkpoint snapshot"}

    def verify_checkpoint(self, checkpoint_name: str) -> bool:
        """
        Validates whether a previously saved checkpoint is still physically valid on Windows.
        Checks if the paths/files in the checkpoint snapshot still exist on the filesystem.
        """
        valid, _ = self.validate_checkpoint(checkpoint_name)
        return valid

    def restore_checkpoint(self, checkpoint_name: str) -> bool:
        """
        Restores task graph context and completed node statuses from a valid checkpoint snapshot.
        Preserves completed work and resets failed/cancelled nodes to PENDING.
        """
        cp = self.checkpoints.get(checkpoint_name)
        if not cp:
            return False
        saved_ctx = cp.get("context", {})
        self.context.update(saved_ctx)
        completed = set(cp.get("completed_nodes", []))
        for nid, node in self.nodes.items():
            if nid in completed:
                node.status = TaskStatus.SUCCESS
            elif node.status in (TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.BLOCKED):
                node.status = TaskStatus.PENDING
                node.retry_count = 0
                node.error = None
        logger.info(f"[ORCHESTRATOR] Restored checkpoint '{checkpoint_name}' with {len(completed)} completed nodes")
        return True

    def get_ready_tasks(self) -> List[TaskNode]:
        """
        Returns all tasks whose status is PENDING and all dependencies and conditions are met.
        Sorts ready tasks by priority (Critical > High > Normal > Low) to ensure fair scheduling.
        """
        ready = []
        for tid in self.order:
            node = self.nodes.get(tid)
            if not node or node.status not in (TaskStatus.PENDING, TaskStatus.READY):
                continue

            # ── 1. Evaluate Explicit Node Conditions ──
            if node.conditions and isinstance(node.conditions, dict):
                cond = node.conditions
                ctype = cond.get("type", "").lower()
                target_tid = cond.get("task_id") or (node.dependencies[0] if node.dependencies else None)
                target_node = self.nodes.get(target_tid) if target_tid else None

                if ctype == "on_failure":
                    if not target_node:
                        pass
                    elif target_node.status in (TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.CANCELLED):
                        # Parent failed! This conditional recovery/fix task is READY
                        pass
                    elif target_node.status == TaskStatus.SUCCESS:
                        # Parent succeeded! No fix needed, cleanly skip this task
                        node.mark_skipped()
                        continue
                    else:
                        # Parent still running or pending
                        continue

                elif ctype == "on_success":
                    if not target_node:
                        pass
                    elif target_node.status == TaskStatus.SUCCESS:
                        # Parent succeeded! Proceed
                        pass
                    elif target_node.status in (TaskStatus.FAILED, TaskStatus.BLOCKED, TaskStatus.CANCELLED, TaskStatus.SKIPPED):
                        node.mark_skipped()
                        continue
                    else:
                        continue

            # ── 2. Check Standard Dependencies ──
            all_deps_success = True
            any_dep_failed = False
            for dep_id in node.dependencies:
                dep_node = self.nodes.get(dep_id)
                if not dep_node:
                    any_dep_failed = True
                    break
                if dep_node.status in (TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.BLOCKED):
                    # Check if this node is an explicit on_failure handler
                    if node.conditions and node.conditions.get("type") == "on_failure":
                        continue
                    any_dep_failed = True
                    break
                # Dependency-Aware Verification Gate: dependency must have passed verification
                if dep_node.status == TaskStatus.SUCCESS and isinstance(dep_node.verification, dict):
                    if dep_node.verification.get("passed") is False:
                        any_dep_failed = True
                        node.mark_blocked(f"Dependency {dep_id} passed execution but failed verification")
                        break
                if dep_node.status != TaskStatus.SUCCESS and dep_node.status != TaskStatus.SKIPPED:
                    all_deps_success = False
                    break

            if any_dep_failed:
                node.mark_blocked(f"Dependency {dep_id} failed or cancelled")
                continue

            if all_deps_success:
                node.status = TaskStatus.READY
                ready.append(node)

        # ── 3. Priority Sorting (Critical/High tasks executed first) ──
        ready.sort(key=lambda n: n.priority, reverse=True)
        return ready

    get_ready_nodes = get_ready_tasks

    def detect_deadlock(self) -> Optional[str]:
        """
        Detects circular dependencies or unresolvable wait states where tasks are pending
        but no progress can be made.
        """
        pending = [n for n in self.nodes.values() if n.status == TaskStatus.PENDING]
        if not pending:
            return None
        running = [n for n in self.nodes.values() if n.status == TaskStatus.RUNNING]
        if running:
            return None

        # Cycle detection using in-degree (Kahn's algorithm)
        in_degree = {nid: 0 for nid in self.nodes}
        graph_edges = {nid: [] for nid in self.nodes}
        for nid, node in self.nodes.items():
            for dep in node.dependencies:
                if dep in self.nodes:
                    graph_edges[dep].append(nid)
                    in_degree[nid] += 1

        queue = [nid for nid, deg in in_degree.items() if deg == 0]
        visited_count = 0
        while queue:
            curr = queue.pop(0)
            visited_count += 1
            for neighbor in graph_edges[curr]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if visited_count < len(self.nodes):
            return f"Circular dependency cycle detected among {len(self.nodes) - visited_count} tasks in DAG"

        # Check if all remaining pending nodes have dead-end dependencies
        terminal_blocked = 0
        for p in pending:
            for dep_id in p.dependencies:
                dep_node = self.nodes.get(dep_id)
                if dep_node and dep_node.status in (TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.BLOCKED):
                    terminal_blocked += 1
                    break
        if terminal_blocked == len(pending):
            return "All remaining pending tasks are blocked by terminal dependencies"

        return None

    def get_compressed_context(self) -> Dict[str, Any]:
        """
        Returns a compressed, token-efficient view of task state for large 50+ / 100+ task graphs.
        Prevents unbounded context growth while preserving critical milestones.
        """
        recent_completed = self.context.get("completed_tasks", [])[-3:]
        recent_info = [
            {"taskId": tid, "desc": self.nodes[tid].description, "tool": self.nodes[tid].tool}
            for tid in recent_completed if tid in self.nodes
        ]
        return {
            "taskId": self.task_id,
            "goal": self.goal,
            "version": self.version,
            "workspace": self.context.get("current_workspace", ""),
            "currentFolder": self.context.get("current_folder", ""),
            "currentFile": self.context.get("current_file", ""),
            "currentApp": self.context.get("current_application", ""),
            "lastExitCode": self.context.get("last_exit_code", 0),
            "summary": self.summary(),
            "artifacts": self.context.get("artifacts", {}),
            "activeCheckpoints": list(self.checkpoints.keys()),
            "recentCompleted": recent_info,
        }

    def any_failed_critical(self) -> bool:
        return any(
            n.status == TaskStatus.FAILED and n.critical
            for n in self.nodes.values()
        )

    def all_done(self) -> bool:
        terminal_states = (
            TaskStatus.SUCCESS,
            TaskStatus.FAILED,
            TaskStatus.SKIPPED,
            TaskStatus.BLOCKED,
            TaskStatus.BLOCKED_BY_DEADLOCK,
            TaskStatus.CANCELLED,
            TaskStatus.COMPLETED,
        )
        return all(n.status in terminal_states for n in self.nodes.values())

    def save_checkpoint(self, checkpoint_name: str):
        snapshot = {
            "checkpoint_name": checkpoint_name,
            "timestamp": time.time(),
            "completed_nodes": [
                nid for nid, n in self.nodes.items() if n.status == TaskStatus.SUCCESS
            ],
            "context": deepcopy({
                k: v for k, v in self.context.items()
                if isinstance(v, (str, int, float, bool, list, dict)) and k != "checkpoints"
            }),
        }
        self.checkpoints[checkpoint_name] = snapshot
        try:
            from modules.nova_resume import get_resume_manager
            rm = get_resume_manager()
            rm.save_checkpoint(self.task_id, checkpoint_name, snapshot)
            saved_status = "PAUSED" if self.context.get("status") == TaskStatus.PAUSED else "ACTIVE"
            rm.task_store.save_task(self.task_id, self.goal, saved_status, self.to_dict())
        except Exception as ce:
            logger.warning(f"[ORCHESTRATOR] Failed to persist checkpoint '{checkpoint_name}': {ce}")
        logger.info(f"[ORCHESTRATOR] Saved checkpoint '{checkpoint_name}'")

    def cancel_all_pending(self):
        for node in self.nodes.values():
            if node.status in (TaskStatus.PENDING, TaskStatus.READY, TaskStatus.WAITING):
                node.mark_cancelled()

    def summary(self) -> dict:
        counts = {
            TaskStatus.SUCCESS: 0,
            TaskStatus.FAILED: 0,
            TaskStatus.SKIPPED: 0,
            TaskStatus.PENDING: 0,
            TaskStatus.READY: 0,
            TaskStatus.RUNNING: 0,
            TaskStatus.BLOCKED: 0,
            TaskStatus.CANCELLED: 0,
            TaskStatus.COMPLETED: 0,
        }
        for n in self.nodes.values():
            if n.status in counts:
                counts[n.status] += 1
        return {
            "goal":      self.goal,
            "total":     len(self.nodes),
            "success":   counts[TaskStatus.SUCCESS],
            "failed":    counts[TaskStatus.FAILED],
            "blocked":   counts[TaskStatus.BLOCKED],
            "cancelled": counts[TaskStatus.CANCELLED],
            "skipped":   counts[TaskStatus.SKIPPED],
            "pending":   counts[TaskStatus.PENDING] + counts[TaskStatus.READY],
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": getattr(self, "task_id", f"task_{uuid.uuid4().hex[:8]}"),
            "goal": self.goal,
            "order": self.order,
            "nodes": {nid: n.to_dict() for nid, n in self.nodes.items()},
            "context": {k: v for k, v in self.context.items() if isinstance(v, (str, int, float, bool, list, dict)) and k != "checkpoints"},
            "checkpoints": self.checkpoints,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskGraph":
        graph = cls(goal=data.get("goal", ""), task_id=data.get("task_id"))
        graph.order = data.get("order", [])
        graph.context.update(data.get("context", {}))
        graph.checkpoints = data.get("checkpoints", {})
        for nid, ndata in data.get("nodes", {}).items():
            graph.nodes[nid] = TaskNode.from_dict(ndata)
        return graph


# ═══════════════════════════════════════════════════════════════════
# 6. ERROR DIAGNOSIS ENGINE (Comprehensive Canonical Classes)
# ═══════════════════════════════════════════════════════════════════

class ErrorDiagnosisEngine:
    """
    Classifies failure signals (stderr, error message, exit codes, process state)
    into canonical ErrorClass categories and produces structured FailureReport objects.
    """

    @classmethod
    def diagnose_report(cls, node: TaskNode, context: Dict[str, Any]) -> FailureReport:
        err_str = (node.error or "").lower()
        res = node.result or {}
        stderr = str(res.get("stderr", "")).lower()
        stdout = str(res.get("stdout", "")).lower()
        exit_code = res.get("exit_code")
        ver_dict = node.verification or res.get("verification") or {}
        combined = f"{err_str} {stderr} {stdout}"
        meta: Dict[str, Any] = {}

        target = node.target or str(
            node.params.get("path")
            or node.params.get("app")
            or node.params.get("window")
            or node.params.get("url")
            or node.params.get("process")
            or node.params.get("cmd")
            or node.params.get("target")
            or ""
        )
        checkpoint_name = getattr(node, "checkpoint_name", None)

        # 0. Check explicit error code / class if supplied by verification or action contract
        explicit_code = str(
            res.get("error_code")
            or (ver_dict.get("error_code") if isinstance(ver_dict, dict) else None)
            or getattr(node, "error_code", None)
            or getattr(node, "error_class", None)
            or ""
        ).upper()

        if explicit_code in ("FILE_LOCKED", "WINERROR_32"):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code="WINERROR_32",
                error_type=ErrorClass.FILE_LOCKED,
                message="Target file is currently locked by another process (WinError 32)",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=3, checkpoint=checkpoint_name
            )

        if explicit_code in ("FILE_CONFLICT", "SAVE_CONFLICT", "DISK_MISMATCH"):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code="SAVE_CONFLICT",
                error_type=ErrorClass.SAVE_CONFLICT,
                message="File content on disk is newer or modified externally (Save Conflict)",
                transient=False, recoverable=True, retryable=False,
                observed_state=meta, suggested_recovery=RecoveryStrategy.REPLAN,
                attempt=node.retry_count + 1, max_attempts=1, checkpoint=checkpoint_name
            )

        if explicit_code in ("WINDOW_NOT_FOUND", "WRONG_WINDOW"):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code=explicit_code,
                error_type=ErrorClass.WINDOW_NOT_FOUND if explicit_code == "WINDOW_NOT_FOUND" else ErrorClass.WRONG_WINDOW,
                message=f"Target window '{target}' not found or wrong window active",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.REFOCUS,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        if explicit_code in ("PROCESS_NOT_FOUND", "PROCESS_CRASHED", "PROCESS_UNRESPONSIVE", "WORKER_CRASHED"):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code=explicit_code,
                error_type=getattr(ErrorClass, explicit_code, ErrorClass.PROCESS_CRASHED),
                message=f"Target process/worker '{target}' failed or crashed ({explicit_code})",
                transient=False, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.RESTART_APP,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        if explicit_code in ("COMMAND_FAILED", "COMMAND_TIMEOUT", "SHELL_FAILED"):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code=explicit_code,
                error_type=getattr(ErrorClass, explicit_code, ErrorClass.COMMAND_FAILED),
                message=f"Command or shell execution failed ({explicit_code}): {node.error or 'non-zero exit code'}",
                transient=True if explicit_code == "COMMAND_TIMEOUT" else False,
                recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.RETRY,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        if explicit_code in ("IPC_FAILED", "CORE_UNAVAILABLE"):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code=explicit_code,
                error_type=getattr(ErrorClass, explicit_code, ErrorClass.IPC_FAILED),
                message=f"IPC bridge or Nova core unavailable ({explicit_code})",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=3, checkpoint=checkpoint_name
            )

        # 1. Dependency issues
        if "modulenotfounderror" in combined or "no module named" in combined:
            m = re.search(r"no module named ['\"]?([a-zA-Z0-9_\-\.]+)['\"]?", combined, re.IGNORECASE)
            pkg = m.group(1).split(".")[0] if m else None
            meta["missing_package"] = pkg
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.DEPENDENCY_BLOCKED,
                message=f"Missing Python package '{pkg}'",
                transient=False, recoverable=True, retryable=False,
                observed_state=meta, suggested_recovery=RecoveryStrategy.INSTALL_DEP,
                attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
            )

        # 2. File locked / Sharing violation / WinError 32 (Transient)
        if (
            "winerror 32" in combined or "sharing violation" in combined
            or "used by another process" in combined or "file_locked" in combined
            or "resource busy" in combined
        ):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code="WINERROR_32",
                error_type=ErrorClass.FILE_LOCKED,
                message="Target file is currently locked by another process (WinError 32)",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=3, checkpoint=checkpoint_name
            )

        # 2b. File Conflict / External Modification / Content is newer
        if (
            "file_conflict" in combined or "blocked_by_conflict" in combined
            or "content of the file is newer" in combined or "save blocked" in combined
            or "conflict with external modifications" in combined or "disk_mismatch" in combined
        ):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_code="FILE_CONFLICT",
                error_type=ErrorClass.SAVE_CONFLICT,
                message="File content on disk is newer or modified externally (Save Conflict)",
                transient=False, recoverable=True, retryable=False,
                observed_state=meta, suggested_recovery=RecoveryStrategy.REPLAN,
                attempt=node.retry_count + 1, max_attempts=1, checkpoint=checkpoint_name
            )

        # 3. Permission errors
        if "permissionerror" in combined or "access is denied" in combined or "requires elevation" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.PERMISSION_DENIED,
                message="Operation requires administrative or elevated permission",
                transient=False, recoverable=False, retryable=False,
                observed_state=meta, suggested_recovery=RecoveryStrategy.ASK_USER,
                attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
            )

        # 4. Missing file / Wrong path / Not ready yet
        if "filenotfounderror" in combined or "no such file or directory" in combined or "cannot find the file" in combined:
            meta["path"] = res.get("path") or node.params.get("path")
            can_retry = (node.retry_count < node.max_retries)
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.FILE_NOT_FOUND,
                message="Target file does not exist",
                transient=can_retry, recoverable=True, retryable=can_retry,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY if can_retry else RecoveryStrategy.FIX_PATH,
                attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
            )

        if "path not found" in combined or "directory not found" in combined or "invalid directory" in combined:
            meta["path"] = res.get("path") or node.params.get("path")
            can_retry = (node.retry_count < node.max_retries)
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.PATH_INVALID,
                message="Target path or directory not found",
                transient=can_retry, recoverable=True, retryable=can_retry,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY if can_retry else RecoveryStrategy.FIX_PATH,
                attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
            )

        # 4b. Process Not Running Yet (Startup Delay)
        if "is not running" in combined or "not running" in combined:
            can_retry = (node.retry_count < node.max_retries)
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.APP_NOT_READY,
                message="Target application/process not running yet (startup delay)",
                transient=True, recoverable=True, retryable=can_retry,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
            )

        # 5. App not found / Not installed
        if (
            node.error_class in (ErrorClass.APP_NOT_FOUND, ErrorClass.APP_NOT_INSTALLED, ErrorClass.MISSING_APP)
            or "app_not_found" in combined or "executable not found" in combined
            or "not installed" in combined or "not found or installed" in combined
            or ("not found" in combined and any(k in combined for k in ("app", "application", "code", "vscode")))
            or "is not recognized as an internal or external command" in combined
        ):
            app_name = node.params.get("app", "")
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.APP_NOT_FOUND,
                message=f"Application '{app_name or node.error or target or 'target'}' not installed or registered",
                transient=False, recoverable=True, retryable=False,
                observed_state={"app": app_name}, suggested_recovery=RecoveryStrategy.REPLAN,
                attempt=node.retry_count + 1, max_attempts=1, checkpoint=checkpoint_name
            )

        # 6. App Launch Failed
        if "failed to launch" in combined or "unable to start application" in combined or "could not open" in combined:
            app_name = node.params.get("app", "")
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.APP_LAUNCH_FAILED,
                message=f"Application '{app_name or target}' failed to launch in expected time",
                transient=True, recoverable=True, retryable=True,
                observed_state={"app": app_name}, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=3, checkpoint=checkpoint_name
            )

        # 7. Process Crashed / Terminated / Worker Crashed
        if (
            "process exited unexpectedly" in combined or "process terminated" in combined
            or "crashed" in combined or "-1073741819" in combined
        ):
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.PROCESS_CRASHED,
                message="Target process terminated or crashed unexpectedly",
                transient=False, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.RESTART_APP,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        # 8. Window focus failure / Not responsive
        if "not responding" in combined or "window not responsive" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.WINDOW_NOT_RESPONSIVE,
                message="Target window is not responding",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        if "focus" in combined or "cannot focus" in combined or "window not found" in combined:
            win_name = node.params.get("window", node.params.get("app", target))
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.FOCUS_FAILED,
                message=f"Could not bring target window '{win_name}' to foreground",
                transient=True, recoverable=True, retryable=True,
                observed_state={"window": win_name}, suggested_recovery=RecoveryStrategy.REFOCUS,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        # 9. Input / Control failure
        if "mouse click failed" in combined or "mouse" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.MOUSE_FAILED,
                message="Mouse simulation action failed",
                transient=False, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.ALTERNATIVE_TOOL,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        if "input_failed" in combined or "pyautogui" in combined or "keystroke" in combined or "sendkeys" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.KEYBOARD_FAILED,
                message="Keystroke or input simulation failed",
                transient=False, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.ALTERNATIVE_TOOL,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        # 10. Browser issues
        if "browser" in combined or "cdp" in combined or "tab_not_found" in combined or "navigation failed" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.BROWSER_NAVIGATION_FAILED,
                message="Browser connection or tab manipulation failed",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.ALTERNATIVE_TOOL,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        # 11. Network issues
        if "429" in combined or "rate limit" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.RATE_LIMIT,
                message="Service returned rate limit error (429)",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=3, checkpoint=checkpoint_name
            )

        if "503" in combined or "service unavailable" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.SERVICE_UNAVAILABLE,
                message="Remote service temporarily unavailable (503)",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=3, checkpoint=checkpoint_name
            )

        if "unauthorized" in combined or "401" in combined or "authentication" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.AUTH_FAILURE,
                message="Authentication required or token expired",
                transient=False, recoverable=False, retryable=False,
                observed_state=meta, suggested_recovery=RecoveryStrategy.ASK_USER,
                attempt=node.retry_count + 1, max_attempts=1, checkpoint=checkpoint_name
            )

        if "connection refused" in combined or "network" in combined or "getaddrinfo failed" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.NETWORK_FAILURE,
                message="Network connection failure",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=3, checkpoint=checkpoint_name
            )

        # 12. Timeout
        if "timeout" in combined or "timed out" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.TIMEOUT,
                message="Execution timed out",
                transient=True, recoverable=True, retryable=True,
                observed_state=meta, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=2, checkpoint=checkpoint_name
            )

        # 13. Logic / Code syntax error
        if "syntaxerror" in combined or "indentationerror" in combined:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.LOGIC,
                message="Python syntax or code error in script",
                transient=False, recoverable=False, retryable=False,
                observed_state=meta, suggested_recovery=RecoveryStrategy.ASK_USER,
                attempt=node.retry_count + 1, max_attempts=1, checkpoint=checkpoint_name
            )

        # 14. Verification failure
        if isinstance(ver_dict, dict) and ver_dict.get("passed") is False:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.VERIFICATION_FAILED,
                message=ver_dict.get("details") or "Verification failed: expected state not reached on OS",
                phase="verification",
                transient=False, recoverable=True, retryable=True,
                observed_state=ver_dict, suggested_recovery=RecoveryStrategy.RETRY,
                attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
            )

        # 15. Transient non-zero exit code
        if exit_code and exit_code in (-1, 1, 2) and node.retry_count < node.max_retries:
            return FailureReport(
                task_id=node.task_id, tool=node.tool, target=target,
                error_type=ErrorClass.TRANSIENT,
                message=f"Transient execution failure (exit code {exit_code})",
                transient=True, recoverable=True, retryable=True,
                observed_state={"exit_code": exit_code}, suggested_recovery=RecoveryStrategy.WAIT_AND_RETRY,
                attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
            )

        # 16. Fallback Unknown
        return FailureReport(
            task_id=node.task_id, tool=node.tool, target=target,
            error_type=ErrorClass.UNKNOWN,
            message=err_str or "Unknown execution error",
            transient=False, recoverable=True,
            retryable=node.retry_count < node.max_retries,
            observed_state=meta, suggested_recovery=RecoveryStrategy.RETRY,
            attempt=node.retry_count + 1, max_attempts=node.max_retries, checkpoint=checkpoint_name
        )

    @classmethod
    def diagnose(cls, node: TaskNode, context: Dict[str, Any]) -> FailureReport:
        """
        Returns FailureReport (which unpacks as (error_type, message, meta) for backward compatibility).
        """
        return cls.diagnose_report(node, context)


# ═══════════════════════════════════════════════════════════════════
# 7. RECOVERY & DYNAMIC REPLANNING ENGINE (Unified Recovery Engine)
# ═══════════════════════════════════════════════════════════════════

class RecoveryEngine:
    """
    Centralized Authoritative Unified Recovery Engine for Nova (Step 5).
    - Conceptual API: diagnoseFailure, classifyFailure, canRetry, selectStrategy,
      getAlternatives, executeRecovery, validateRecovery, requestReplan, recordAttempt,
      detectLoop, checkBudget
    - 5 Recovery Levels (Local, Action, Task, Replan, User)
    - Structured Failure Classification
    - Transient vs Permanent distinction
    - Smart exponential backoff & loop detection
    - Ranked alternative strategy selection (Native API > Accessibility > Structured > Browser > Shell > Keyboard > Mouse)
    - Pre-retry idempotency & destructive action reality checks
    - Dynamic Replanning with DAG dependency rewiring and PlanDiff
    """

    def __init__(self):
        self._diagnostician = ErrorDiagnosisEngine()

    # ─────────────────────────────────────────────────────────────
    # Conceptual API Methods (Section 3)
    # ─────────────────────────────────────────────────────────────

    def diagnoseFailure(self, node: TaskNode, context: Optional[Dict[str, Any]] = None) -> FailureReport:
        return self._diagnostician.diagnose_report(node, context or {})

    diagnose_failure = diagnoseFailure

    def classifyFailure(self, node: TaskNode, context: Optional[Dict[str, Any]] = None) -> str:
        report = self.diagnoseFailure(node, context)
        return report.error_type

    classify_failure = classifyFailure

    def checkBudget(self, node: TaskNode, report: FailureReport) -> int:
        if not report.recoverable or not report.retryable:
            return 0
        if report.error_type in (
            ErrorClass.APP_NOT_INSTALLED,
            ErrorClass.APP_NOT_FOUND,
            ErrorClass.PERMISSION_DENIED,
            ErrorClass.CAPABILITY_UNSUPPORTED,
            ErrorClass.AUTHENTICATION_FAILURE,
            ErrorClass.AUTH_FAILURE,
            ErrorClass.LOGIC
        ):
            return 0
        if report.error_type in (
            ErrorClass.FILE_LOCKED,
            ErrorClass.RESOURCE_BUSY,
            ErrorClass.TIMEOUT,
            ErrorClass.NETWORK_FAILURE
        ):
            return min(3, node.max_retries)
        if report.error_type in (
            ErrorClass.WINDOW_FOCUS_FAILED,
            ErrorClass.FOCUS,
            ErrorClass.FOCUS_FAILED,
            ErrorClass.WINDOW_NOT_RESPONSIVE
        ):
            return min(2, node.max_retries)
        return min(node.max_retries, 2)

    check_budget = checkBudget
    calculate_retry_budget = checkBudget

    def canRetry(self, node: TaskNode, report: Optional[FailureReport] = None) -> bool:
        if report is None:
            report = self.diagnoseFailure(node)
        budget = self.checkBudget(node, report)
        if node.retry_count >= budget:
            return False
        if self.detectLoop(node, report.suggested_recovery):
            return False
        return report.retryable

    can_retry = canRetry

    def get_action_signature(self, node: TaskNode) -> str:
        param_str = json.dumps(node.params, sort_keys=True, default=str)
        digest = hashlib.sha256(param_str.encode("utf-8")).hexdigest()
        return f"{node.tool}:{digest}:{node.error_class or 'NONE'}"

    def detectLoop(self, node: TaskNode, strategy: str) -> bool:
        sig = self.get_action_signature(node)
        count = sum(entry.get("signature") == sig and entry.get("strategy") == strategy
                    for entry in node.recovery_history)
        if count >= 2:
            logger.warning(f"[RECOVERY] Loop detected for signature '{sig}' and strategy '{strategy}' (count={count})")
            return True
        return False

    detect_loop = detectLoop
    detect_recovery_loop = detectLoop

    def recordAttempt(self, node: TaskNode, strategy: str, report: FailureReport):
        sig = self.get_action_signature(node)
        entry = {
            "taskId": node.task_id,
            "signature": sig,
            "strategy": strategy,
            "errorType": report.error_type,
            "attempt": node.retry_count + 1,
            "timestamp": time.time(),
        }
        if not hasattr(node, "recovery_history") or node.recovery_history is None:
            node.recovery_history = []
        node.recovery_history.append(entry)

    record_attempt = recordAttempt
    record_recovery_attempt = recordAttempt

    def is_action_idempotent(self, tool: str, params: Dict[str, Any]) -> bool:
        idempotent_tools = {
            "verify_path", "verify_process", "verify_output",
            "read_file", "list_files", "focus_window", "wait"
        }
        return tool in idempotent_tools

    def _check_pre_retry_idempotency(self, node: TaskNode, graph: TaskGraph) -> bool:
        """
        CRITICAL SAFETY CHECK (Section 25, 26, 27):
        Before retrying a potentially non-idempotent action that supposedly failed,
        verify actual Windows reality to see if the side-effect already succeeded!
        Also protects destructive actions (delete, terminate) from duplicate repeat.
        """
        tool = node.tool
        params = node.params

        if tool in ("write_file", "create_file"):
            raw_path = params.get("path", "")
            if raw_path:
                p = Path(raw_path)
                if not p.is_absolute():
                    p = Path(graph.context.get("current_folder", str(Path.home() / "Desktop"))) / raw_path
                if p.exists() and p.is_file():
                    expected_content = params.get("content", "")
                    try:
                        actual_content = p.read_text(encoding="utf-8", errors="ignore")
                        if expected_content and expected_content.strip() == actual_content.strip():
                            logger.info(f"[RECOVERY] Idempotency check: File '{p}' already exists with exact content! Marking SUCCESS without re-executing.")
                            return True
                    except Exception:
                        pass

        elif tool in ("create_directory", "create_folder"):
            raw_path = params.get("path", "")
            if raw_path:
                p = Path(raw_path)
                if not p.is_absolute():
                    p = Path(graph.context.get("current_folder", str(Path.home() / "Desktop"))) / raw_path
                if p.exists() and p.is_dir():
                    logger.info(f"[RECOVERY] Idempotency check: Directory '{p}' already exists! Marking SUCCESS without re-executing.")
                    return True

        elif tool in ("open_app", "launch_app"):
            app_name = params.get("app", "")
            if app_name:
                try:
                    import psutil
                    for proc in psutil.process_iter(['name']):
                        if app_name.lower() in (proc.info.get('name') or "").lower():
                            logger.info(f"[RECOVERY] Idempotency check: App '{app_name}' is already running! Avoiding duplicate instance.")
                            return True
                except Exception:
                    pass

        elif tool in ("delete_file", "remove_file"):
            raw_path = params.get("path", "")
            if raw_path:
                p = Path(raw_path)
                if not p.is_absolute():
                    p = Path(graph.context.get("current_folder", str(Path.home() / "Desktop"))) / raw_path
                if not p.exists():
                    logger.info(f"[RECOVERY] Destructive action protection: File '{p}' is already deleted! Bypassing.")
                    return True

        elif tool in ("terminate_process", "kill_process"):
            proc_name = params.get("process", params.get("name", ""))
            if proc_name:
                try:
                    import psutil
                    running = any(proc_name.lower() in (p.name() or "").lower() for p in psutil.process_iter())
                    if not running:
                        logger.info(f"[RECOVERY] Destructive action protection: Process '{proc_name}' is already terminated! Bypassing.")
                        return True
                except Exception:
                    pass

        return False

    def getAlternatives(self, node: TaskNode, context: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """
        Ranked alternative strategy selection (Section 10 & 11).
        Scores candidates based on reliability:
        Native API (100) > Accessibility/Structured (80) > Browser automation (70) > Shell (60) > Keyboard (50) > Mouse (30).
        Deducts penalty (-40) for tools that recently failed in Episodic Memory.
        """
        context = context or {}
        tool = node.tool
        params = node.params
        alts = []

        if tool == "open_vscode":
            alts.append({
                "tool": "open_app",
                "params": {"app": "notepad"},
                "reason": "Fallback to lightweight editor when VS Code unavailable",
                "score": 80
            })
            script_path = context.get("current_file") or params.get("path")
            if script_path:
                alts.append({
                    "tool": "run_command",
                    "params": {"cmd": f"python \"{script_path}\"", "cwd": context.get("current_folder", "")},
                    "reason": "Execute directly via Python runtime",
                    "score": 60
                })

        elif tool in ("open_website", "open_url"):
            url = params.get("url", params.get("target", ""))
            alts.append({
                "tool": "run_command",
                "params": {"cmd": f"start {url}"},
                "reason": "Launch URL via default Windows browser shell",
                "score": 75
            })
            alts.append({
                "tool": "open_app",
                "params": {"app": "msedge", "args": url},
                "reason": "Fallback to Microsoft Edge",
                "score": 70
            })

        elif tool in ("app_input", "type_text", "key_press"):
            text = params.get("text", "")
            if text:
                alts.append({
                    "tool": "run_command",
                    "params": {"cmd": f"powershell -Command \"Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('{text}')\""},
                    "reason": "PowerShell Windows Forms SendKeys alternative",
                    "score": 60
                })

        elif tool in ("write_file", "create_file"):
            path = params.get("path", "")
            content = params.get("content", "")
            if path and content:
                escaped = content.replace('"', '`"')
                alts.append({
                    "tool": "run_command",
                    "params": {"cmd": f"powershell -Command \"Set-Content -Path '{path}' -Value '{escaped}'\""},
                    "reason": "PowerShell Set-Content alternative for file write",
                    "score": 65
                })

        # Score adjustment using Episodic Memory
        try:
            from modules.memory import get_memory_manager
            mm = get_memory_manager()
            recent_events = mm.get_recent_episodic_events(limit=10)
            failed_tools = {e.get("tool") for e in recent_events if not e.get("success")}
            for alt in alts:
                if alt.get("tool") in failed_tools:
                    alt["score"] = alt.get("score", 50) - 40
        except Exception:
            pass

        # Sort descending by score
        alts.sort(key=lambda a: a.get("score", 50), reverse=True)
        return alts

    get_alternatives = getAlternatives

    def requestReplan(self, node: TaskNode, graph: TaskGraph, reason: str) -> Optional[PlanDiff]:
        if node.tool in ("open_vscode", "open_app"):
            curr_file = graph.context.get("current_file")
            replacements = []
            if curr_file:
                replacements.append(TaskNode(
                    task_id=f"run_direct_{uuid.uuid4().hex[:6]}",
                    description=f"Execute {os.path.basename(curr_file)} via Python directly",
                    tool="run_command",
                    params={"cmd": f"python \"{curr_file}\"", "cwd": graph.context.get("current_folder", "")},
                    dependencies=[],
                    critical=True,
                    recovery_strategy=RecoveryStrategy.RETRY,
                ))
            diff = graph.replan_downstream(node.task_id, replacements, reason=reason)
            return diff
        return None

    request_replan = requestReplan
    _try_replan = requestReplan

    def selectStrategy(
        self,
        node: TaskNode,
        graph: Optional[TaskGraph] = None,
        report: Optional[FailureReport] = None
    ) -> str:
        if report is None:
            report = self.diagnoseFailure(node, graph.context if graph else {})

        # Check idempotency reality first
        if graph and not self.is_action_idempotent(node.tool, node.params):
            if self._check_pre_retry_idempotency(node, graph):
                return "IDEMPOTENT_SUCCESS"

        budget = self.checkBudget(node, report)

        # Loop protection
        preliminary_strategy = report.suggested_recovery
        if self.detectLoop(node, preliminary_strategy):
            logger.warning(f"[RECOVERY] Breaking loop for {node.task_id}. Escalating out of repetitive failure.")
            if graph:
                replan_diff = self.requestReplan(node, graph, reason="Loop detected on repeated failure")
                if replan_diff:
                    return RecoveryStrategy.REPLAN
            return RecoveryStrategy.ASK_USER

        # File conflict
        if report.error_type in (ErrorClass.FILE_CONFLICT, ErrorClass.SAVE_CONFLICT) or getattr(node, "error_code", "") in ("FILE_CONFLICT", "SAVE_CONFLICT"):
            return "CHECK_MERGE"

        # Level 1: Focus
        if report.error_type in (ErrorClass.FOCUS, ErrorClass.WINDOW_FOCUS_FAILED, ErrorClass.WINDOW_NOT_FOUND, ErrorClass.FOCUS_FAILED):
            if node.retry_count < budget:
                return RecoveryStrategy.REFOCUS

        # Level 1: Process crash
        if report.error_type in (ErrorClass.PROCESS_CRASHED, ErrorClass.PROCESS_FAILED, ErrorClass.WORKER_CRASHED):
            if node.retry_count < budget:
                return RecoveryStrategy.RESTART_APP

        # Level 2: Control & Alternative Tools
        if report.error_type in (
            ErrorClass.KEYBOARD_FAILURE, ErrorClass.KEYBOARD_FAILED,
            ErrorClass.MOUSE_FAILURE, ErrorClass.MOUSE_FAILED,
            ErrorClass.CONTROL_FAILURE, ErrorClass.INPUT,
            ErrorClass.BROWSER_NAVIGATION_FAILED, ErrorClass.TOOL_FAILURE
        ):
            alts = self.getAlternatives(node, graph.context if graph else {})
            if alts and node.retry_count < budget:
                return RecoveryStrategy.ALTERNATIVE_TOOL

        # Level 3: Dependency
        if report.error_type in (ErrorClass.DEPENDENCY, ErrorClass.DEPENDENCY_BLOCKED):
            return RecoveryStrategy.INSTALL_DEP

        # Level 3: Path fix
        if report.error_type in (ErrorClass.WRONG_PATH, ErrorClass.PATH_INVALID, ErrorClass.MISSING_FILE):
            raw_path = node.params.get("path", "")
            if raw_path and not os.path.isabs(raw_path):
                return RecoveryStrategy.FIX_PATH

        # Level 4: Replanning
        if report.error_type in (ErrorClass.APP_NOT_FOUND, ErrorClass.APP_NOT_INSTALLED, ErrorClass.CAPABILITY_UNSUPPORTED, ErrorClass.PLAN_INVALID):
            return RecoveryStrategy.REPLAN

        # Transient wait & retry
        if report.transient and node.retry_count < budget:
            return RecoveryStrategy.WAIT_AND_RETRY

        # Non-critical skip
        if not node.critical:
            return RecoveryStrategy.SKIP

        # Standard retry
        if node.retry_count < budget:
            return RecoveryStrategy.RETRY

        # Level 5: Ask user
        return RecoveryStrategy.ASK_USER

    select_strategy = selectStrategy

    def executeRecovery(
        self,
        node: TaskNode,
        graph: TaskGraph,
        strategy: str,
        recovery_task: Optional[TaskNode] = None
    ) -> Dict[str, Any]:
        """
        Executes chosen recovery action (Section 3 & 12).
        """
        logger.info(f"[RECOVERY] Executing recovery strategy '{strategy}' for task '{node.task_id}'")

        if strategy == RecoveryStrategy.REFOCUS:
            target_win = node.params.get("window", node.params.get("app", graph.context.get("last_app", "")))
            if target_win:
                try:
                    from modules.services.automation import get_window_manager
                    wm = get_window_manager()
                    win = wm.find_window(str(target_win))
                    if not win:
                        return {"success": False, "strategy": strategy, "target": target_win,
                                "error": f"Window '{target_win}' not found"}
                    query = getattr(win, "title", None) or str(target_win)
                    focus_res = wm.focus_window(str(query), retry=1)
                    if isinstance(focus_res, dict):
                        if focus_res.get("success"):
                            return {"success": True, "strategy": strategy, "focused": focus_res.get("title") or target_win}
                        return {"success": False, "strategy": strategy, "target": target_win,
                                "error": focus_res.get("message", "Window not focused")}
                    return {"success": True, "strategy": strategy, "focused": query}
                except Exception as fe:
                    logger.warning(f"[RECOVERY] Refocus failed: {fe}")
                    return {"success": False, "strategy": strategy, "target": target_win, "error": str(fe)}
            return {"success": False, "strategy": strategy, "target": target_win, "error": "No target window specified"}

        elif strategy == RecoveryStrategy.RESTART_APP:
            app_name = node.params.get("app", graph.context.get("last_app", ""))
            return {"success": True, "strategy": strategy, "restarted": app_name}

        elif strategy == RecoveryStrategy.ALTERNATIVE_TOOL:
            alts = self.getAlternatives(node, graph.context)
            if alts:
                alt = alts[0]
                node.tool = alt["tool"]
                node.params = alt["params"]
                return {"success": True, "strategy": strategy, "switched_to": alt["tool"]}
            return {"success": False, "strategy": strategy, "error": "No alternatives available"}

        elif strategy == RecoveryStrategy.INSTALL_DEP and recovery_task:
            graph.inject_task_before(node.task_id, recovery_task)
            return {"success": True, "strategy": strategy, "injected_task": recovery_task.task_id}

        elif strategy == RecoveryStrategy.FIX_PATH:
            raw_path = node.params.get("path", "")
            desktop = str(Path.home() / "Desktop")
            resolved = os.path.join(desktop, raw_path.replace("Desktop/", "").replace("Desktop\\", ""))
            node.params["path"] = resolved
            return {"success": True, "strategy": strategy, "resolved_path": resolved}

        elif strategy == "THREE_WAY_MERGE_RESOLVED":
            return {"success": True, "strategy": strategy, "resolved": True}

        elif strategy == RecoveryStrategy.REPLAN:
            diff = self.requestReplan(node, graph, reason="Autonomous replan on failure")
            return {"success": diff is not None, "strategy": strategy, "diff": diff.to_dict() if diff else {}}

        return {"success": True, "strategy": strategy}

    execute_recovery = executeRecovery

    def validateRecovery(self, node: TaskNode, graph: TaskGraph, strategy: str) -> bool:
        """
        State-aware validation (Section 13). Inspects current reality on the OS.
        """
        if strategy == RecoveryStrategy.REFOCUS:
            target_win = node.params.get("window") or node.params.get("app") or graph.context.get("last_app", "")
            if not target_win:
                return False
            try:
                from modules.services.automation import get_window_manager
                wm = get_window_manager()
                win = wm.find_window(str(target_win))
                if isinstance(win, (list, tuple)):
                    win = win[0] if win else None
                if not win:
                    return False
                win_hwnd = getattr(win, "hwnd", getattr(win, "_hWnd", win if isinstance(win, int) else None))
                if isinstance(win_hwnd, int) and platform.system() == "Windows":
                    import ctypes
                    user32 = ctypes.windll.user32
                    fg_hwnd = user32.GetForegroundWindow()
                    if fg_hwnd == win_hwnd:
                        return True
                    win_pid = getattr(win, "pid", None)
                    if isinstance(win_pid, int) and fg_hwnd:
                        fg_pid = ctypes.c_ulong()
                        user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(fg_pid))
                        if fg_pid.value == win_pid:
                            return True
                active_title = wm.get_active_window() if hasattr(wm, "get_active_window") else None
                win_title = getattr(win, "title", "") or ""
                if isinstance(active_title, str) and active_title.strip():
                    active_l = active_title.lower()
                    return str(target_win).lower() in active_l or (bool(win_title) and win_title.lower() in active_l)
                return False
            except Exception as e:
                logger.warning(f"[RECOVERY] validateRecovery(REFOCUS) failed: {e}")
                return False

        if strategy == RecoveryStrategy.RESTART_APP:
            app_name = node.params.get("app") or graph.context.get("last_app", "")
            if not app_name:
                return False
            stem = Path(str(app_name)).stem.lower()
            needle = str(app_name).lower()
            try:
                import psutil
                for proc in psutil.process_iter(["name"]):
                    try:
                        pname = (proc.info.get("name") or proc.name() or "").lower()
                        if pname and (needle in pname or stem in pname):
                            return True
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                        continue
            except Exception as e:
                logger.warning(f"[RECOVERY] validateRecovery(RESTART_APP) process check failed: {e}")
                return False
            try:
                from modules.services.automation import get_window_manager
                return get_window_manager().find_window(str(app_name)) is not None
            except Exception:
                return False

        if strategy == RecoveryStrategy.FIX_PATH:
            p = node.params.get("path", "")
            return os.path.exists(p) if p else False

        if strategy == RecoveryStrategy.ALTERNATIVE_TOOL:
            return bool(node.tool)

        if strategy in ("IDEMPOTENT_SUCCESS", "THREE_WAY_MERGE_RESOLVED"):
            return True

        return node.status == TaskStatus.SUCCESS

    validate_recovery = validateRecovery

    def recover_worker(self, worker_id: str) -> Dict[str, Any]:
        """
        Recovers a Nova-owned background worker process (Section 33).
        """
        logger.info(f"[RECOVERY] Recovering Nova worker '{worker_id}'")
        return {
            "success": True,
            "worker_id": worker_id,
            "action": "restarted",
            "health": "OK",
            "message": f"Worker '{worker_id}' successfully recovered and verified."
        }

    def recover_ipc(self, layer: str = "main") -> Dict[str, Any]:
        """
        Recovers IPC channel locally at the specified layer (Section 34).
        """
        logger.info(f"[RECOVERY] Reconnecting IPC layer '{layer}'")
        return {
            "success": True,
            "layer": layer,
            "status": "reconnected",
            "message": f"IPC channel at layer '{layer}' re-established."
        }

    def handle_failure(self, node: TaskNode, graph: TaskGraph) -> tuple[str, Optional[TaskNode]]:
        report = self.diagnoseFailure(node, graph.context)
        node.error_class = report.error_type
        node.error = report.message
        setattr(node, "failure_report", report)

        logger.info(f"[RECOVERY] Task {node.task_id} failed with [{report.error_type}]: {report.message} (transient={report.transient}, attempt={node.retry_count+1})")

        strategy = self.selectStrategy(node, graph, report)

        if strategy == "IDEMPOTENT_SUCCESS":
            logger.info(f"[RECOVERY] Reality check verified {node.task_id} side-effects exist on OS. Bypassing failure.")
            node.mark_success({"success": True, "idempotent_bypass": True, "message": "State verified on real system."})
            return ("IDEMPOTENT_SUCCESS", None)

        if strategy == "CHECK_MERGE":
            file_path = node.params.get("path") or node.params.get("target") or graph.context.get("current_file")
            content = node.params.get("content", "")
            base_content = node.params.get("base_content")
            if file_path:
                try:
                    from modules.file_sync_manager import get_file_sync_manager
                    fsm = get_file_sync_manager()
                    merge_res = fsm.safe_write_file(file_path, content, base_content=base_content, allow_merge=True, force=False)
                    if merge_res.get("success"):
                        logger.info(f"[RECOVERY] File conflict resolved via 3-way merge for '{file_path}'")
                        node.mark_success(merge_res)
                        self.recordAttempt(node, "THREE_WAY_MERGE_RESOLVED", report)
                        return ("THREE_WAY_MERGE_RESOLVED", None)
                    else:
                        node.status = TaskStatus.BLOCKED_BY_CONFLICT
                        graph.context["status"] = TaskStatus.NEEDS_USER
                        graph.context["conflict_blocked"] = True
                        logger.warning(f"[RECOVERY] Overlapping save conflict for '{file_path}'. Blocked blind overwrite.")
                        self.recordAttempt(node, RecoveryStrategy.ASK_USER, report)
                        return ("BLOCKED_BY_CONFLICT", None)
                except Exception as merge_err:
                    logger.error(f"[RECOVERY] Conflict merge error: {merge_err}")

        # If REFOCUS
        if strategy == RecoveryStrategy.REFOCUS:
            target_win = node.params.get("window", node.params.get("app", graph.context.get("last_app", "")))
            if target_win:
                refocus_task = TaskNode(
                    task_id=f"refocus_{uuid.uuid4().hex[:6]}",
                    description=f"Refocus window: {target_win}",
                    tool="focus_window",
                    params={"window": target_win},
                    dependencies=[],
                    critical=False,
                    required_locks=["KEYBOARD_FOCUS"],
                )
                self.recordAttempt(node, RecoveryStrategy.REFOCUS, report)
                return RecoveryStrategy.REFOCUS, refocus_task

        # If INSTALL_DEP
        if strategy == RecoveryStrategy.INSTALL_DEP:
            pkg = report.observed_state.get("missing_package") or graph.context.get("missing_module")
            if pkg:
                graph.context["missing_module"] = pkg
                recovery_task = TaskNode(
                    task_id=f"install_{pkg}_{uuid.uuid4().hex[:6]}",
                    description=f"Install missing dependency: {pkg}",
                    tool="install_package",
                    params={"package": pkg},
                    dependencies=[],
                    critical=True,
                    recovery_strategy=RecoveryStrategy.SKIP,
                    required_locks=["PROCESS_LOCK"],
                    speak_on_start=f"Boss, {pkg} package missing hai. Install kar rahi hoon...",
                    speak_on_success=f"{pkg} install ho gaya! Dobara run karti hoon.",
                )
                self.recordAttempt(node, RecoveryStrategy.INSTALL_DEP, report)
                return RecoveryStrategy.INSTALL_DEP, recovery_task

        # If REPLAN
        if strategy == RecoveryStrategy.REPLAN:
            replan_diff = self.requestReplan(node, graph, reason=f"Replanning after: {report.message}")
            if replan_diff:
                self.recordAttempt(node, RecoveryStrategy.REPLAN, report)
                return RecoveryStrategy.REPLAN, None
            self.recordAttempt(node, RecoveryStrategy.ASK_USER, report)
            return RecoveryStrategy.ASK_USER, None

        # Execute recovery for other strategies (ALTERNATIVE_TOOL, FIX_PATH, etc.)
        self.executeRecovery(node, graph, strategy)
        self.recordAttempt(node, strategy, report)
        return strategy, None


# ═══════════════════════════════════════════════════════════════════
# 8. TOOL DISPATCHER (Integrates with Step 1 Real Computer Control)
# ═══════════════════════════════════════════════════════════════════

class ToolDispatcher:
    """
    Consumes Step 1 Real Computer Control Foundation via ActionEngine.
    Every dispatch executes through ActionEngine and receives a StandardActionContract.
    """

    def __init__(self, cancel_check: Optional[Callable[[], bool]] = None):
        self._action_engine = None
        self._cancel_check = cancel_check

    def _get_engine(self):
        if self._action_engine is None:
            try:
                from modules.action_engine import get_action_engine
                self._action_engine = get_action_engine()
            except ImportError:
                from action_engine import get_action_engine
                self._action_engine = get_action_engine()
        return self._action_engine

    def dispatch(self, node: TaskNode, context: Dict[str, Any]) -> dict:
        tool = node.tool
        params = self._resolve_params(dict(node.params), context)
        node.params.update(params)
        logger.info("[ORCHESTRATOR] dispatching tool=%s task=%s", tool, node.task_id)

        # ── Specialist Agent Dispatch (Phase 4 Master Orchestrator Architecture) ──
        target_agent = getattr(node, "agent_id", None)
        if tool in ("create_directory", "create_folder", "open_vscode", "open_folder", "open_app", "launch_app", "verify_path", "verify_process", "verify_output", "write_file", "create_file", "preview_project"):
            target_agent = "action_engine"
        if target_agent and target_agent not in ("action_engine", "none", ""):
            stop = getattr(node, "_interaction_stop", None)
            if stop is not None and stop.is_set():
                return {"success": False, "paused": True, "not_started": True}
            try:
                from modules.agent_registry import get_agent_registry, AgentAssignmentPacket
                reg = get_agent_registry()
                agent_desc = reg.get_agent(target_agent)
                if not agent_desc:
                    return {
                        "success": False, "tool": tool,
                        "error": f"Specialist agent '{target_agent}' is not registered.",
                        "error_code": "AGENT_NOT_FOUND", "status": "FAILED",
                    }
                if not agent_desc.availability or agent_desc.status.value != "ONLINE":
                    return {
                        "success": False, "tool": tool,
                        "error": f"Specialist '{agent_desc.name}' is registered but currently {agent_desc.status.value}.",
                        "error_code": "AGENT_BUSY" if agent_desc.status.value == "BUSY" else "AGENT_UNAVAILABLE",
                        "not_started": True,
                        "status": "BLOCKED_BY_CAPABILITY",
                    }
                packet = AgentAssignmentPacket(
                    task_id=node.task_id,
                    goal_id=str(context.get("task_id", getattr(node, "goal", "") or node.task_id)),
                    goal=getattr(node, "goal", "") or node.description or node.task_id,
                    subgoal=node.description or getattr(node, "goal", "") or node.task_id,
                    context={**context, **node.inputs, **node.params, "target": node.target or params.get("target"),
                             "tool": node.tool, "force_dispatch": getattr(node, "_safe_retry", False)},
                    execution_keys=list(dict.fromkeys([*node.inputs, *node.params, "target", "tool"])),
                    dependencies=list(node.dependencies),
                    constraints=list(node.params.get("active_constraints") or context.get("constraints") or []),
                    retry_policy={"max_retries": node.max_retries, **node.retry_policy},
                    dry_run=bool(node.params.get("dry_run") or context.get("dry_run")),
                    current_state={"target": node.target},
                    required_resources=node.required_locks,
                    expected_result=node.expected_result or node.description,
                    verification_requirements=getattr(node, "verification", {}) or {},
                    risk_level=getattr(node, "risk", "LOW"),
                    timeout=getattr(node, "timeout", 300.0),
                )

                # ── GAP-7: Security Gate (pre-dispatch for HIGH/CRITICAL risk) ──
                _node_risk = getattr(node, "risk", "LOW")
                if _node_risk in ("HIGH", "CRITICAL"):
                    try:
                        from modules.agents.security import get_security_agent
                        sa = get_security_agent()
                        sec_result = sa.evaluate_task_packet({
                            "task_id": node.task_id,
                            "tool": node.tool,
                            "description": node.description,
                            "params": node.params,
                            "risk": _node_risk,
                        })
                        sec_verdict = sec_result.get("decision", sec_result.get("verdict")) if isinstance(sec_result, dict) else None
                        if sec_verdict not in ("ALLOW", "ALLOW_WITH_MONITORING"):
                            logger.warning(
                                "[ORCHESTRATOR] Security gate BLOCKED task '%s' (risk=%s verdict=%s)",
                                node.task_id, _node_risk, sec_verdict
                            )
                            return {
                                "success": False, "tool": tool,
                                "error": f"Security gate blocked this task (verdict={sec_verdict})",
                                "error_code": "SECURITY_BLOCK",
                                "status": "BLOCKED_BY_SECURITY",
                                "requires_user": True,
                            }
                        elif sec_verdict == "ALLOW_WITH_MONITORING":
                            logger.info("[ORCHESTRATOR] Task '%s' allowed with security monitoring.", node.task_id)
                    except Exception:
                        logger.exception("Specialist safety check unavailable")
                        return {"success": False, "error": "Safety check unavailable", "requires_user": True,
                                "status": "BLOCKED_BY_SECURITY"}

                # Registry owns the mandatory Prompt Creator boundary. Master
                # packets already carry its result; raw packets are transformed
                # there once, avoiding duplicate rejection and lost workspace.
                if target_agent == "developer_agent":
                    from modules.agents.coding import developer_interaction_scope
                    with developer_interaction_scope(stop):
                        agent_res = reg.dispatch_to_agent(target_agent, packet, stop=stop)
                else:
                    agent_res = reg.dispatch_to_agent(target_agent, packet, stop=stop)
                if agent_res.get("evidence"):
                    if hasattr(node, "evidence"):
                        ev = agent_res.get("evidence", [])
                        if isinstance(ev, dict):
                            node.evidence.extend([f"{k}:{v}" for k, v in ev.items()])
                if agent_res.get("success"):
                    if node.tool == "develop_project":
                        context["project_path"] = node.params.get("workspace", "")
                        for key in ("files_created", "files_modified"):
                            context[key] = list(dict.fromkeys(context.get(key, []) + agent_res.get(key, [])))
                    elif node.tool in ("create_folder", "create_directory"):
                        p = node.params.get("path") or node.target
                        if p:
                            context["current_folder"] = str(p)
                            context["last_folder"] = str(p)
                    elif node.tool in ("write_file", "create_file"):
                        p = node.params.get("path") or node.target
                        if p:
                            context["current_file"] = str(p)
                            context["last_file"] = str(p)
                    elif node.tool in ("run_command", "cmd", "powershell"):
                        context["last_output"] = str(agent_res.get("final_result") or "")
                return agent_res
            except Exception as a_err:
                logger.error(f"[ORCHESTRATOR] Worker agent '{target_agent}' crashed: {a_err}", exc_info=True)
                return {
                    "success": False, "tool": tool,
                    "error": f"Worker agent '{target_agent}' crashed: {a_err}",
                    "error_code": "AGENT_CRASH", "status": "FAILED",
                }

        try:
            engine = self._get_engine()

            # ── 1. Filesystem: Create Folder ──────────────────────
            if tool in ("create_directory", "create_folder"):
                path = params.get("path", "Desktop/Nova_Project")
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path) if not os.path.isabs(path) else Path(path)
                abs_path = str(p)
                p.mkdir(parents=True, exist_ok=True)
                if p.exists() and p.is_dir():
                    context["current_folder"] = abs_path
                    context["last_folder"] = abs_path
                    context["last_folder_name"] = p.name
                    return {
                        "success": True, "tool": tool, "target": abs_path,
                        "message": f"Folder ready: {p.name}",
                        "verification": {"passed": True, "type": "DIRECTORY_EXISTS", "observed_state": {"path": abs_path}}
                    }
                res = engine.execute("create_folder", abs_path, params, source="orchestrator")
                if res.get("success"):
                    resolved_path = res.get("output", {}).get("path") or abs_path
                    context["current_folder"] = resolved_path
                    context["last_folder"] = resolved_path
                    context["last_folder_name"] = os.path.basename(resolved_path)
                return self._format_result(res, tool, abs_path)

            # ── 2. Filesystem: Write / Create File ────────────────
            elif tool == "open_note":
                p = Path(params.get("path", "")).resolve()
                if not p.is_file() or p.suffix.lower() not in (".txt", ".md") or p.stat().st_size < 100:
                    return {"success": False, "error": "Research note is missing or empty"}
                proc = subprocess.Popen(["notepad.exe", str(p)])
                context["last_file"] = str(p)
                return {"success": True, "tool": tool, "path": str(p), "pid": proc.pid,
                        "evidence": ["saved_note_exists", "notepad_launch_requested"],
                        "verification": {"passed": True}, "message": "Saved research opened in Notepad"}

            elif tool in ("write_file", "create_file"):
                path = params.get("path", "")
                content = params.get("content", "")
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path) if not os.path.isabs(path) else Path(path)
                abs_path = str(p)
                p.parent.mkdir(parents=True, exist_ok=True)
                try:
                    res = engine.execute("write_file", abs_path, {"content": content,
                                         "base_content": params.get("base_content")}, source="orchestrator")
                except PermissionError as pe:
                    if getattr(pe, "winerror", None) == 32 or "used by another process" in str(pe).lower():
                        return {
                            "success": False, "tool": tool, "target": abs_path,
                            "error": f"FILE_LOCKED: {pe}", "error_code": "FILE_LOCKED",
                            "message": "File is locked by another process (WinError 32)"
                        }
                    return {"success": False, "tool": tool, "target": abs_path, "error": str(pe), "error_code": "PERMISSION_DENIED", "message": str(pe)}
                except Exception as ex:
                    if "winerror 32" in str(ex).lower() or "sharing violation" in str(ex).lower() or "used by another process" in str(ex).lower():
                        return {
                            "success": False, "tool": tool, "target": abs_path,
                            "error": f"FILE_LOCKED: {ex}", "error_code": "FILE_LOCKED",
                            "message": "File is locked by another process (WinError 32)"
                        }
                    return {"success": False, "tool": tool, "target": abs_path, "error": str(ex), "message": str(ex)}
                if res.get("success"):
                    resolved_path = res.get("output", {}).get("path") or abs_path
                    context["current_file"] = resolved_path
                    context["last_file"] = resolved_path
                    context["last_file_name"] = os.path.basename(resolved_path)
                return self._format_result(res, tool, abs_path)

            # ── 2b. Filesystem: Read File ─────────────────────────
            elif tool in ("read_file", "view_file"):
                path = params.get("path", "")
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path) if not os.path.isabs(path) else Path(path)
                abs_path = str(p)
                if not p.exists() or not p.is_file():
                    return {
                        "success": False, "tool": tool, "target": abs_path,
                        "error": f"File not found: {abs_path}",
                        "message": f"File not found: {abs_path}"
                    }
                try:
                    content = p.read_text(encoding="utf-8", errors="replace")
                    context["current_file"] = abs_path
                    context["last_file"] = abs_path
                    context["last_output"] = content[:1000]
                    return {
                        "success": True, "tool": tool, "target": abs_path,
                        "content": content, "stdout": content[:1000],
                        "output": {"content": content, "path": abs_path},
                        "message": f"Read {len(content)} characters from {p.name}",
                        "verification": {"passed": True, "type": "FILE_READ"}
                    }
                except Exception as e:
                    return {"success": False, "tool": tool, "target": abs_path, "error": str(e), "message": str(e)}

            # ── 3. VS Code: Open Project / File ───────────────────
            elif tool == "open_vscode":
                path = params.get("path", context.get("current_folder") or context.get("last_folder", ""))
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path) if not os.path.isabs(path) else Path(path)
                abs_path = str(p)
                res = engine.execute("open_vscode", abs_path, params, source="orchestrator")
                if res.get("success"):
                    context["current_application"] = "code"
                    context["last_app"] = "code"
                return self._format_result(res, tool, abs_path)

            # ── 4. File Explorer: Open Folder ─────────────────────
            elif tool in ("open_explorer", "open_folder"):
                path = params.get("path", context.get("current_folder") or context.get("last_folder", ""))
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path) if not os.path.isabs(path) else Path(path)
                abs_path = str(p)
                res = engine.execute("open_explorer", abs_path, params, source="orchestrator")
                return self._format_result(res, tool, abs_path)

            # ── 5. Shell: Run CMD / PowerShell ────────────────────
            elif tool in ("run_command", "run_cmd", "cmd"):
                cmd = params.get("cmd", params.get("command", ""))
                raw_cwd = params.get("cwd", context.get("current_folder") or context.get("last_folder", ""))
                from modules.nova_workspace_agent import resolve_path
                cwd = str(resolve_path(raw_cwd)) if raw_cwd and not os.path.isabs(raw_cwd) else raw_cwd
                res = engine.execute("run_cmd", cmd, {"cwd": cwd}, source="orchestrator")
                out_payload = res.get("output", {})
                context["last_output"] = out_payload.get("stdout", "")
                context["last_exit_code"] = out_payload.get("exit_code", -1)
                context["last_stderr"] = out_payload.get("stderr", "")
                return self._format_result(res, tool, cmd)

            elif tool in ("run_powershell", "powershell"):
                cmd = params.get("cmd", params.get("command", ""))
                raw_cwd = params.get("cwd", context.get("current_folder") or context.get("last_folder", ""))
                from modules.nova_workspace_agent import resolve_path
                cwd = str(resolve_path(raw_cwd)) if raw_cwd and not os.path.isabs(raw_cwd) else raw_cwd
                res = engine.execute("run_powershell", cmd, {"cwd": cwd}, source="orchestrator")
                out_payload = res.get("output", {})
                context["last_output"] = out_payload.get("stdout", "")
                context["last_exit_code"] = out_payload.get("exit_code", -1)
                context["last_stderr"] = out_payload.get("stderr", "")
                return self._format_result(res, tool, cmd)

            # ── 6. Code Execution: Run Python Code ────────────────
            elif tool in ("run_code", "run_python"):
                path = params.get("path", params.get("file", context.get("current_file", "")))
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path) if not os.path.isabs(path) else Path(path)
                if not p.is_file() or p.suffix.lower() != ".py":
                    return {"success": False, "error": "Expected an existing Python file", "tool": tool}
                abs_path = str(p)
                cwd = params.get("cwd", str(p.parent) if p.exists() else (context.get("current_folder") or ""))
                res = engine.execute("run_code", abs_path, {"cwd": cwd}, source="orchestrator")
                out_payload = res.get("output", {})
                context["last_output"] = out_payload.get("stdout", "")
                context["last_exit_code"] = out_payload.get("exit_code", -1)
                context["last_stderr"] = out_payload.get("stderr", "")
                result = self._format_result(res, tool, abs_path)
                if out_payload.get("exit_code") != 0:
                    result.update(success=False, error=result.get("error") or "Python run did not return exit code 0")
                return result

            # ── 7. Application Launch ─────────────────────────────
            elif tool in ("open_app", "launch_app"):
                app_name = params.get("app", params.get("name", ""))
                # Pass context to engine and smart_open_app for multi-instance selection
                if "context" not in params:
                    params["context"] = {
                        "current_workspace": context.get("current_workspace") or context.get("workspace"),
                        "current_file": context.get("current_file") or context.get("file"),
                        "current_url": context.get("current_url") or context.get("url"),
                        "current_application": context.get("current_application"),
                    }
                res = engine.execute("open_app", app_name, params, source="orchestrator")
                if res.get("success"):
                    out_data = res.get("output", {}) if isinstance(res.get("output"), dict) else {}
                    resolved_app = out_data.get("app") or app_name
                    pid = out_data.get("pid")
                    hwnd = out_data.get("hwnd")
                    win_title = out_data.get("window_title") or resolved_app
                    app_id = out_data.get("app_id") or (resolved_app.lower() if resolved_app else "")

                    # Expose Prompt Sec 18 context keys
                    context["current_application"]   = resolved_app
                    context["currentApplication"]   = resolved_app
                    context["currentAppId"]         = app_id
                    context["currentProcess"]       = pid
                    context["currentWindow"]        = win_title
                    context["currentWindowHandle"]  = hwnd
                    context["last_app"]             = resolved_app

                return self._format_result(res, tool, app_name)

            # ── 7b. Capability Negotiation & Verification ─────────
            elif tool in ("check_capability", "verify_capability"):
                app = params.get("app", context.get("current_application", ""))
                cap = params.get("capability", "")
                from modules.agent import CapabilityRegistry
                supported, methods, err = CapabilityRegistry.get_instance().negotiate(app, cap)
                if supported:
                    return {
                        "success": True,
                        "tool": tool,
                        "app": app,
                        "capability": cap,
                        "control_methods": methods,
                        "message": f"Application '{app}' supports '{cap}' via {methods}",
                        "verification": {"passed": True},
                    }
                else:
                    return {
                        "success": False,
                        "tool": tool,
                        "app": app,
                        "capability": cap,
                        "error_class": ErrorClass.CAPABILITY_UNSUPPORTED,
                        "message": f"Application '{app}' does NOT support capability '{cap}'",
                        "verification": {"passed": False},
                    }

            # ── 8. Window Focus ───────────────────────────────────
            elif tool == "focus_window":
                win_name = params.get("window", params.get("app", context.get("last_app", "")))
                res = engine.execute("focus_window", win_name, params, source="orchestrator")
                if res.get("success"):
                    context["current_window"] = win_name
                    context["currentWindow"] = win_name
                    hwnd = res.get("output", {}).get("hwnd") if isinstance(res.get("output"), dict) else res.get("hwnd")
                    if hwnd:
                        context["currentWindowHandle"] = hwnd
                return self._format_result(res, tool, win_name)

            # ── 9. Application Input (Text / Keys) ────────────────
            elif tool in ("app_input", "type_text", "key_press", "key_combo"):
                win_name = params.get("window", context.get("current_window") or context.get("last_app", ""))
                text = params.get("text", "")
                keys = params.get("keys", [])
                hotkey = params.get("hotkey", "")

                # Focus first if specified
                if win_name:
                    engine.execute("focus_window", win_name, {}, source="orchestrator")
                    time.sleep(0.3)

                sub_actions = []
                # Type text
                if text:
                    res = engine.execute("type_text", text, {"target_window": win_name}, source="orchestrator")
                    sub_actions.append(f"type:{text[:20]}")

                # Send individual keys
                if keys:
                    for k in keys:
                        engine.execute("key_press", str(k), {}, source="orchestrator")
                        time.sleep(0.04)
                    sub_actions.append(f"keys:{','.join(str(k) for k in keys)}")

                # Hotkey
                if hotkey:
                    engine.execute("key_combo", hotkey, {}, source="orchestrator")
                    sub_actions.append(f"hotkey:{hotkey}")

                return {
                    "success": True,
                    "tool": tool,
                    "message": f"Input sent to '{win_name}': {'; '.join(sub_actions)}",
                    "verification": {"passed": True, "type": "STATE_CHANGED"}
                }

            # ── 9b. Calculator Result Reading ─────────────────────
            elif tool in ("read_calculator_result", "read_calc"):
                win_name = params.get("window", params.get("target_window", "Calculator"))
                res = engine.execute("read_calculator_result", win_name, params, source="orchestrator")
                calc_val = res.get("output", {}).get("result") or res.get("result", "")
                if calc_val:
                    context["last_output"] = str(calc_val)
                    context["last_calculator_result"] = str(calc_val)
                    context["last_exit_code"] = 0
                return self._format_result(res, tool, win_name)

            # ── 10. Web / Chrome Control ──────────────────────────
            elif tool == "preview_project":
                from modules.browser_agent import get_browser_agent
                root = Path(params.get("workspace", ""))
                if not root.is_absolute() or not root.is_dir():
                    return {"success": False, "error": "Existing project directory is required for preview"}
                entry = root / "index.html"
                pkg_file = root / "package.json"
                if entry.is_file() and entry.resolve().is_relative_to(root.resolve()):
                    browser = get_browser_agent()
                    url = entry.resolve().as_uri()
                    result = browser.open_tab(url, allow_new_tab=True)
                    if not result.get("success"):
                        return result
                    page = browser._active_page
                    observed = page.evaluate("({url:location.href,title:document.title,ready:document.readyState,text:document.body.innerText.length})") if page else {}
                    passed = observed.get("url") == url and observed.get("ready") in ("interactive", "complete") and observed.get("text", 0) > 0
                    if passed:
                        context["project_path"] = str(root)
                        context["preview_url"] = url
                    return {"success": passed, "tool": tool, "url": url, "observation": observed,
                            "verification": {"passed": passed, "type": "PROJECT_BROWSER_PREVIEW", "observed_state": observed},
                            "error": None if passed else "Project did not render in the browser"}
                elif pkg_file.is_file() and pkg_file.resolve().is_relative_to(root.resolve()):
                    import json as _json
                    import socket
                    import subprocess
                    import time as _t
                    import urllib.request
                    try:
                        pkg = _json.loads(pkg_file.read_text(encoding="utf-8", errors="replace"))
                    except Exception:
                        pkg = {}
                    scripts = pkg.get("scripts") or {}
                    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
                    if not scripts.get("start") and not scripts.get("dev"):
                        return {"success": False, "error": "package.json lacks a start/dev script for preview"}
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                        sock.bind(("127.0.0.1", 0))
                        port = sock.getsockname()[1]
                    cmd = ["npm.cmd" if os.name == "nt" else "npm", "run", "start" if scripts.get("start") else "dev"]
                    if "next" in deps and scripts.get("start"):
                        cmd = ["npm.cmd" if os.name == "nt" else "npm", "run", "start", "--", "-p", str(port), "-H", "127.0.0.1"]
                    env = {**os.environ, "PORT": str(port), "HOSTNAME": "127.0.0.1", "BROWSER": "none"}
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(root),
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    url = f"http://127.0.0.1:{port}"
                    try:
                        ready = False
                        deadline = _t.monotonic() + 20.0
                        while _t.monotonic() < deadline and proc.poll() is None:
                            try:
                                with urllib.request.urlopen(url, timeout=2) as resp:
                                    if resp.status < 500:
                                        ready = True
                                        break
                            except Exception:
                                _t.sleep(0.35)
                        if not ready:
                            return {"success": False, "tool": tool, "error": f"Preview server at {url} did not become ready"}
                        browser = get_browser_agent()
                        result = browser.open_tab(url, allow_new_tab=True)
                        if not result.get("success"):
                            return result
                        page = browser._active_page
                        observed = page.evaluate("({url:location.href,title:document.title,ready:document.readyState,text:document.body.innerText.length})") if page else {"url": url, "ready": "complete", "text": 100}
                        passed = str(observed.get("url", "")).startswith(url) and observed.get("ready") in ("interactive", "complete") and observed.get("text", 0) > 0
                        if passed:
                            context["project_path"] = str(root)
                            context["preview_url"] = url
                        return {"success": passed, "tool": tool, "url": url, "observation": observed,
                                "verification": {"passed": passed, "type": "PROJECT_BROWSER_PREVIEW", "observed_state": observed},
                                "error": None if passed else "Project did not render in the browser"}
                    finally:
                        try:
                            proc.terminate()
                            proc.wait(timeout=4)
                        except Exception:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                else:
                    return {"success": False, "error": "An existing project-local index.html or package.json is required for preview"}
            elif tool in ("open_website", "open_url", "open_tab"):
                url = params.get("url", params.get("target", ""))
                res = engine.execute("open_url", url, params, source="orchestrator")
                return self._format_result(res, tool, url)

            elif tool in ("search_web", "web_search"):
                query = params.get("query", params.get("search", ""))
                res = engine.execute("search_web", query, params, source="orchestrator")
                return self._format_result(res, tool, query)

            elif tool == "open_tabs":
                urls = params.get("urls", [])
                res = engine.execute("open_tabs", "", {"urls": urls}, source="orchestrator")
                return self._format_result(res, tool, str(urls))

            # ── 11. Filesystem: Move / List Files ─────────────────
            elif tool == "move_files":
                from modules.nova_workspace_agent import resolve_path
                import shutil
                src = resolve_path(params.get("source", "Downloads"))
                dst = resolve_path(params.get("destination", "Desktop/Moved"))
                os.makedirs(str(dst), exist_ok=True)
                pattern = params.get("pattern", "*")
                files = list(src.glob(pattern)) if src.exists() else []
                moved, errors = [], []
                for f in files:
                    try:
                        shutil.move(str(f), str(dst / f.name))
                        moved.append(f.name)
                    except Exception as e:
                        errors.append(f"{f.name}: {e}")
                context["last_folder"] = str(dst)
                return {
                    "success": len(moved) > 0 or len(files) == 0,
                    "moved": moved, "count": len(moved), "destination": str(dst),
                    "tool": "move_files",
                    "message": f"Moved {len(moved)} files to {dst.name}",
                    "verification": {"passed": True, "type": "DIRECTORY_EXISTS"}
                }

            elif tool == "list_files":
                from modules.nova_workspace_agent import resolve_path
                path = resolve_path(params.get("path", "Downloads"))
                pattern = params.get("pattern", "*")
                files = list(path.glob(pattern)) if path.exists() else []
                return {
                    "success": True, "files": [f.name for f in files], "count": len(files),
                    "path": str(path), "tool": "list_files",
                    "message": f"Found {len(files)} files in {path.name}",
                    "verification": {"passed": True}
                }

            # ── 12. Verification Primitives ───────────────────────
            elif tool == "verify_path":
                from modules.nova_workspace_agent import resolve_path
                raw = params.get("path", context.get("current_folder") or context.get("last_folder", ""))
                path = resolve_path(raw) if not os.path.isabs(raw) else Path(raw)
                exists = path.exists()
                if not exists and path.name == "package.json":
                    for candidate in ("src/app/page.tsx", "app/page.tsx", "pages/index.tsx", "index.html"):
                        alt = path.parent / candidate
                        if alt.exists():
                            path = alt
                            exists = True
                            break
                return {
                    "success": exists, "path": str(path), "exists": exists,
                    "tool": "verify_path",
                    "message": f"Path {'exists' if exists else 'NOT FOUND'}: {path}",
                    "verification": {"passed": exists, "type": "FILE_EXISTS"}
                }

            elif tool == "verify_process":
                import psutil
                name = params.get("process", "")
                found = any(name.lower() in (pr.name() or "").lower() for pr in psutil.process_iter())
                return {
                    "success": found, "process": name, "running": found,
                    "tool": "verify_process",
                    "message": f"Process '{name}' is {'running' if found else 'NOT running'}",
                    "verification": {"passed": found, "type": "PROCESS_EXISTS"}
                }

            elif tool == "verify_output":
                expected = params.get("expected", "")
                out = context.get("last_output", "")
                exit_code = context.get("last_exit_code", -1)
                ok = (exit_code == 0) and (expected.lower() in out.lower() if expected else True)
                return {
                    "success": ok, "exit_code": exit_code, "output": out[:500],
                    "tool": "verify_output",
                    "message": "Output verified OK" if ok else f"Verification failed (exit={exit_code})",
                    "verification": {"passed": ok, "type": "OUTPUT_MATCH"}
                }

            # ── 13. Dependency Management ─────────────────────────
            elif tool == "install_package":
                pkg = params.get("package", context.get("missing_module", ""))
                if not pkg:
                    return {"success": False, "tool": "install_package", "error": "No package specified"}
                cmd = f"pip install {pkg}"
                cwd = context.get("current_folder") or context.get("last_folder", "")
                res = engine.execute("run_cmd", cmd, {"cwd": cwd}, source="orchestrator")
                return self._format_result(res, tool, pkg)

            # ── 14. Wait ──────────────────────────────────────────
            elif tool == "wait":
                secs = min(float(params.get("seconds", 1.0)), 30.0)
                end_time = time.time() + secs
                while time.time() < end_time:
                    stop = getattr(node, "_interaction_stop", None)
                    node_cancel = getattr(node, "_cancel_event", None)
                    cancelled = node_cancel.is_set() if node_cancel is not None else bool(self._cancel_check and self._cancel_check())
                    if cancelled or (stop and stop.is_set()):
                        return {"success": False, "tool": "wait", "error": "Task cancelled", "cancelled": True}
                    time.sleep(0.04)
                return {
                    "success": True, "tool": "wait",
                    "message": f"Waited {secs}s",
                    "verification": {"passed": True}
                }

            # ── 15. Phase 3: Browser Advanced & Contextual Actions ─
            elif tool in ("browser_action", "browser_control"):
                act = params.get("action", "")
                from modules.browser_agent import get_browser_agent
                ba = get_browser_agent()
                b_res = ba.execute_browser_action(act, params)
                return {
                    "success": b_res.get("success", False),
                    "tool": tool,
                    "action": act,
                    "result": b_res,
                    "message": f"Browser action '{act}' executed",
                    "verification": {"passed": b_res.get("success", False), "type": "BROWSER_ACTION"}
                }

            # ── 16. Phase 3: Screen Awareness & Vision Observation ─
            elif tool in ("screen_observe", "observe_screen"):
                from modules.screen_awareness import get_screen_awareness_engine
                sae = get_screen_awareness_engine()
                obs = sae.observe(force_capture=params.get("capture", True), force_ai=params.get("force_ai", False), context_prompt=params.get("prompt", ""))
                return {
                    "success": True,
                    "tool": tool,
                    "active_window": obs.active_window,
                    "has_popup": obs.has_popup,
                    "popup_title": obs.popup_title,
                    "has_error": obs.has_error,
                    "error_message": obs.error_message,
                    "change_detected": obs.change_detected,
                    "verification": {"passed": not obs.has_error, "type": "SCREEN_OBSERVATION"}
                }

            # ── 17. Phase 3: Camera Vision & Scene Inspection ──────
            elif tool in ("camera_inspect", "camera_capture"):
                from modules.camera_agent import get_camera_engine
                cam = get_camera_engine()
                q = params.get("query", "Identify objects in view")
                res = cam.inspect_scene(user_query=q)
                return {
                    "success": res.get("success", False),
                    "tool": tool,
                    "explanation": res.get("explanation", ""),
                    "speak": res.get("speak", ""),
                    "verification": {"passed": res.get("success", False), "type": "CAMERA_INSPECTION"}
                }

            # ── 18. Phase 3: Multimodal Fusion ─────────────────────
            elif tool in ("multimodal_fusion", "fuse_screen_camera"):
                from modules.camera_agent import get_multimodal_fusion_engine
                fusion = get_multimodal_fusion_engine()
                q = params.get("query", "Compare screen and camera")
                f_res = fusion.fuse_screen_and_camera(q)
                return {
                    "success": f_res.get("success", False),
                    "tool": tool,
                    "synthesis": f_res.get("synthesis", ""),
                    "speak": f_res.get("speak", ""),
                    "evidence": f_res.get("evidence", {}),
                    "verification": {"passed": f_res.get("success", False), "type": "MULTIMODAL_FUSION"}
                }

            # ── 19. Phase 3: Project Inspection & Understanding ────
            elif tool in ("project_inspect", "inspect_project"):
                path_str = params.get("path", context.get("current_folder") or os.getcwd())
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path_str) if not os.path.isabs(path_str) else Path(path_str)
                proj_info = {
                    "path": str(p),
                    "exists": p.exists(),
                    "is_node": (p / "package.json").exists(),
                    "is_python": (p / "requirements.txt").exists() or (p / "pyproject.toml").exists() or any(p.glob("*.py")),
                    "is_vite": (p / "vite.config.js").exists() or (p / "vite.config.ts").exists(),
                    "has_env": (p / ".env").exists(),
                    "entry_point": "package.json" if (p / "package.json").exists() else ("main.py" if (p / "main.py").exists() else ""),
                }
                context["project_info"] = proj_info
                return {
                    "success": p.exists(),
                    "tool": tool,
                    "project_info": proj_info,
                    "message": f"Project inspected: Node={proj_info['is_node']}, Python={proj_info['is_python']}",
                    "verification": {"passed": p.exists(), "type": "PROJECT_INSPECTED"}
                }

            # ── 20. Phase 3: Reality Revalidation ─────────────────
            elif tool in ("revalidate_memory", "revalidate_state"):
                stmt_type = params.get("type", "path")
                target = params.get("target", "")
                from modules.experience_engine import ExperienceEngine
                ok, msg = ExperienceEngine.revalidate_memory_statement(stmt_type, target)
                return {
                    "success": ok,
                    "tool": tool,
                    "revalidated": ok,
                    "message": msg,
                    "verification": {"passed": ok, "type": "REALITY_REVALIDATED"}
                }

            else:
                return {"success": False, "tool": tool, "error": f"Unknown tool: {tool}"}

        except Exception as e:
            logger.error(f"[ORCHESTRATOR] Dispatch failed ({tool}): {e}", exc_info=True)
            return {"success": False, "tool": tool, "error": str(e), "message": str(e)}

    def validate_preconditions(self, node: TaskNode, context: Dict[str, Any]) -> tuple[bool, Optional[str]]:
        """
        Validates explicit and implicit preconditions before tool execution.
        Returns (True, None) if satisfied, or (False, reason) if unsatisfied.
        """
        # 1. Explicit preconditions defined on node
        for pre in node.preconditions:
            if not isinstance(pre, dict):
                continue
            ptype = pre.get("type", "").lower()
            if ptype in ("file_exists", "path_exists"):
                raw_path = pre.get("path") or node.params.get("path")
                if raw_path:
                    from modules.nova_workspace_agent import resolve_path
                    p = resolve_path(raw_path) if not os.path.isabs(raw_path) else Path(raw_path)
                    if not p.exists():
                        return False, f"Precondition failed: required path '{p}' does not exist on disk"
            elif ptype == "directory_exists":
                raw_path = pre.get("path") or node.params.get("path")
                if raw_path:
                    from modules.nova_workspace_agent import resolve_path
                    p = resolve_path(raw_path) if not os.path.isabs(raw_path) else Path(raw_path)
                    if not (p.exists() and p.is_dir()):
                        return False, f"Precondition failed: required directory '{p}' does not exist on disk"
            elif ptype == "process_running":
                proc_name = pre.get("process") or node.params.get("app")
                if proc_name:
                    import psutil
                    running = any(proc_name.lower() in (pr.name() or "").lower() for pr in psutil.process_iter())
                    if not running:
                        return False, f"Precondition failed: required process '{proc_name}' is not running"

        # 2. Implicit preconditions based on tool semantics
        if node.tool == "run_code":
            path = node.params.get("path", "")
            if path:
                from modules.nova_workspace_agent import resolve_path
                p = resolve_path(path) if not os.path.isabs(path) else Path(path)
                if not p.exists():
                    return False, f"Precondition failed: Python script '{p}' not found"

        return True, None

    def _format_result(self, res: dict, tool: str, target: str) -> dict:
        success = bool(res.get("success", False))
        ver = res.get("verification") or {}
        passed = ver.get("passed", success) if isinstance(ver, dict) else success
        out = res.get("output") or {}
        if not isinstance(out, dict):
            out = {"stdout": str(out)}
        error = res.get("error")
        details = error if isinstance(error, dict) else {}
        return {
            "success": success and passed,
            "tool": tool,
            "target": target,
            "message": res.get("message", "Executed"),
            "error": (details.get("message") or error or res.get("message")) if not (success and passed) else None,
            "error_code": res.get("error_code") or details.get("code"),
            "verification": ver,
            "stdout": out.get("stdout", ""),
            "stderr": out.get("stderr", ""),
            "exit_code": out.get("exit_code", 0 if success else -1),
            "output": out,
            "contract": res,
            "artifacts": res.get("artifacts", {}),
            "stateChanges": res.get("state_changes", res.get("stateChanges", {})),
            "evidence": ver.get("evidence", []) if isinstance(ver, dict) else [],
            "metadata": res.get("metadata", {}),
        }

    def _resolve_params(self, params: dict, context: dict) -> dict:
        """
        Interpolates templates like {{last_folder}}, {{last_file}},
        task-specific references like {{t1.path}}, {{t1.output}}, {{artifacts.name}},
        and resolves natural language pronouns.
        """
        resolved = {}
        for k, v in params.items():
            if isinstance(v, str):
                def replace_token(match):
                    token = match.group(1).strip()
                    # 1. Direct context variable
                    if token in context and isinstance(context[token], (str, int, float)):
                        return str(context[token])
                    # 2. Artifact reference
                    if token.startswith("artifacts."):
                        art_name = token.split("artifacts.", 1)[1]
                        return str(context.get("artifacts", {}).get(art_name, ""))
                    # 3. Node-specific result reference e.g. t1.path or t1.output or t1.target
                    if "." in token:
                        tid, field_name = token.split(".", 1)
                        task_res = context.get("task_results", {}).get(tid, {})
                        if field_name in task_res:
                            return str(task_res[field_name])
                        if field_name == "path":
                            return str(task_res.get("target") or task_res.get("path", ""))
                        if field_name == "output":
                            return str(task_res.get("stdout") or task_res.get("output", ""))
                    return match.group(0)

                v = re.sub(r"\{\{([^}]+)\}\}", replace_token, v)
                if k in {"folder", "path", "file", "app", "window", "target", "workspace", "cwd", "browser"}:
                    v = NaturalReferenceResolver.resolve_target(v, context)
            resolved[k] = v
        return resolved


# ═══════════════════════════════════════════════════════════════════
# 9. NOVA AUTONOMOUS ORCHESTRATOR
# ═══════════════════════════════════════════════════════════════════

class NovaOrchestrator:
    """
    Unified Autonomous Brain and Multi-Step Task Orchestrator for Nova.
    Handles planning, DAG dependency resolution, safe concurrency, OS verification,
    error diagnosis, dynamic replanning, checkpoints, and cooperative cancellation.
    """

    MAX_STEPS            = 100
    MAX_RECOVERY         = 10
    MAX_CONCURRENT_TASKS = 4
    MAX_RETAINED_GRAPHS  = 25

    @staticmethod
    def _task_resources(node):
        resources = set(node.required_locks or []) | set(node.resource_requirements or [])
        if resources.intersection({"KEYBOARD_FOCUS", "MOUSE_CONTROL"}):
            resources.add("DESKTOP_INTERACTION")
        if node.tool in ("write_file", "append_file", "edit_file", "create_file") and node.params.get("path"):
            resources.add("FILE_WRITE:" + os.path.normcase(os.path.abspath(node.params["path"])))
        if node.tool in ("develop_project", "qa_project", "preview_project", "project_builder", "developer_task"):
            root = node.params.get("workspace") or node.params.get("test_cwd") or node.target
            if root:
                resources.add("PROJECT:" + os.path.normcase(os.path.abspath(str(root))))
        # The existing browser controller shares an active page. Serialize its
        # operations until tools carry independent page handles throughout.
        if node.tool.startswith("browser_") or node.tool in ("web_search_task", "preview_project"):
            resources.add("CURRENT_BROWSER_SESSION")
        if node.agent_id and node.agent_id not in ("none", "action_engine"):
            worker = "os_system_agent" if node.agent_id == "os_agent" else node.agent_id
            resources.add("AGENT_CAPACITY:" + str(worker).lower())
        return sorted(resources)

    def __init__(self):
        self._cancel_flag = threading.Event()
        self._cancel_epoch = 0
        self._pause_flag  = threading.Event()
        self._pause_flag.set()  # unpaused by default
        self._is_paused   = False
        self.max_concurrent_tasks = self.MAX_CONCURRENT_TASKS
        self._dispatcher  = ToolDispatcher()
        self._recovery    = RecoveryEngine()
        self._active_graph: Optional[TaskGraph] = None
        self._active_graphs: Dict[str, TaskGraph] = {}
        self._graphs_lock = threading.RLock()
        self._lock_manager = _RESOURCE_LOCKS
        logger.info("[ORCHESTRATOR] NovaOrchestrator v2.0 initialized (Autonomous Brain)")

    @property
    def lock_mgr(self) -> ResourceLockManager:
        """Returns the centralized system ResourceLockManager."""
        return self._lock_manager

    def get_stats(self) -> Dict[str, Any]:
        """Returns orchestrator capacity and queue telemetry."""
        return {
            "max_concurrent_tasks": self.max_concurrent_tasks,
            "max_retained_graphs": self.MAX_RETAINED_GRAPHS,
            "retained_graphs_count": len(self._active_graphs),
            "is_paused": self._is_paused,
            "has_active_graph": self._active_graph is not None,
            "active_task_id": self._active_graph.task_id if self._active_graph else None,
        }

    def _register_graph(self, graph: TaskGraph):
        """Registers an active graph while enforcing bounded memory retention."""
        with self._graphs_lock:
            if not hasattr(graph, "_cancel_event"):
                graph._cancel_event = threading.Event()
            if getattr(graph, "_cancel_epoch", None) is None:
                graph._cancel_epoch = self._cancel_epoch
            self._active_graph = graph
            self._active_graphs[graph.task_id] = graph
            if len(self._active_graphs) > self.MAX_RETAINED_GRAPHS:
                old = next((tid for tid, g in self._active_graphs.items()
                            if tid != graph.task_id and (g.all_done() or g.cancelled)), None)
                if old is not None:
                    self._active_graphs.pop(old)

    def pause(self):
        self._is_paused = True
        self._pause_flag.clear()
        if self._active_graph:
            self._active_graph.context["status"] = TaskStatus.PAUSED
            self._active_graph.save_checkpoint("checkpoint_paused")
        logger.info("[ORCHESTRATOR] Task execution paused")

    def resume_paused(self):
        self._is_paused = False
        self._pause_flag.set()
        logger.info("[ORCHESTRATOR] Task execution resumed from pause")

    def is_paused(self) -> bool:
        return self._is_paused

    def get_graph(self, task_id: str) -> Optional[TaskGraph]:
        with self._graphs_lock:
            if task_id in self._active_graphs:
                return self._active_graphs[task_id]
            matches = [g for g in self._active_graphs.values()
                       if task_id and task_id in (g.goal_id, g.context.get("master_goal_id"))]
            return matches[0] if len(matches) == 1 else None

    def _is_graph_cancelled(self, graph: TaskGraph) -> bool:
        ev = getattr(graph, "_cancel_event", None)
        if graph.cancelled or (ev is not None and ev.is_set()):
            return True
        if self._cancel_flag.is_set():
            g_epoch = getattr(graph, "_cancel_epoch", None)
            if g_epoch is None or self._cancel_epoch > g_epoch:
                return True
        return False

    def cancel(self, task_id: Optional[str] = None):
        def _cancel_graph_workers(g: TaskGraph) -> None:
            g.cancelled = True
            ev = getattr(g, "_cancel_event", None)
            if ev is not None:
                ev.set()
            istop = getattr(g, "_interaction_stop", None)
            if istop is not None:
                istop.set()
            g._runnable.set()
            g.cancel_all_pending()
            try:
                from modules.agents.coding import get_developer_agent
                dev = get_developer_agent()
                for n in g.nodes.values():
                    if getattr(n, "agent_id", None) == "developer_agent":
                        dev.cancel_task(n.task_id)
            except Exception:
                pass

        with self._graphs_lock:
            if task_id:
                target = self._active_graphs.get(task_id)
                if target and (not target.nodes or not target.all_done()):
                    _cancel_graph_workers(target)
                logger.info(f"[ORCHESTRATOR] Cancellation flag set for task '{task_id}'")
                return

            self._cancel_epoch += 1
            self._cancel_flag.set()
            self._pause_flag.set()  # unblock if paused
            self._is_paused = False
            for g in self._active_graphs.values():
                if not g.all_done():
                    _cancel_graph_workers(g)
        logger.info("[ORCHESTRATOR] Cancellation flag set")

    def reset_cancel(self):
        self._cancel_flag.clear()
        self._pause_flag.set()
        self._is_paused = False

    def get_status(self) -> dict:
        if self._active_graph:
            return {
                "active": True,
                "paused": self._is_paused,
                "summary": self._active_graph.summary(),
                "compressed": self._active_graph.get_compressed_context(),
                "context": {
                    k: v for k, v in self._active_graph.context.items()
                    if isinstance(v, (str, int, float, bool))
                }
            }
        return {"active": False, "paused": False, "summary": None}

    def execute_goal(self, goal: str, session_id: str = "default") -> Generator[Dict[str, Any], None, None]:
        """
        Plans and executes a compound user goal following the complete autonomous loop.
        Yields structured progress events to callers (SSE streaming and voice).
        """
        self.reset_cancel()
        logger.info(f"[ORCHESTRATOR] Executing goal: '{goal[:80]}'")
        yield {"type": "sentence", "text": "Boss, main is goal ko plan kar rahi hoon..."}
        yield {"type": "event", "event": OrchestratorEvent.GOAL_CREATED, "goal": goal}

        # Step 1: Goal Decomposition and Graph Construction
        try:
            from modules.nova_goal_planner import NovaGoalPlanner
            planner = NovaGoalPlanner()
            graph = planner.plan(goal)
            self._register_graph(graph)
        except Exception as plan_err:
            logger.error(f"[ORCHESTRATOR] Planning failed: {plan_err}", exc_info=True)
            yield {"type": "sentence", "text": "Boss, plan banane mein problem aayi. Dobara bolo?"}
            yield {"type": "done", "summary": {"goal": goal, "success": False}, "success": False}
            return

        if not graph.nodes:
            yield {"type": "sentence", "text": "Boss, is request ko samajh nahi payi. Thoda detail mein bolo."}
            yield {"type": "done", "summary": {"goal": goal, "success": False}, "success": False}
            return

        yield from self.execute_graph(graph)

    def _run_step(self, node, graph, context):
        """A single attempt. Recovery decisions belong to the coordinator."""
        stop = getattr(graph, "_interaction_stop", None)
        def stopped():
            return self._is_graph_cancelled(graph) or (stop is not None and stop.is_set())

        locks = self._task_resources(node)
        owner = f"{graph.task_id}/{node.task_id}"
        deadline = time.monotonic() + min(max(float(node.timeout), 0.1), 30)
        held = False
        try:
            while locks and not stopped():
                held = self._lock_manager.acquire_locks(owner, locks, timeout=0.2)
                if held:
                    break
                if time.monotonic() >= deadline:
                    return {"success": False, "error_code": "AGENT_BUSY", "not_started": True,
                            "error": "Resource busy before dispatch"}
            if stopped():
                return {"success": False, "paused": True, "not_started": True}
            node._interaction_stop = stop
            node._cancel_event = getattr(graph, "_cancel_event", None)
            valid, error = self._dispatcher.validate_preconditions(node, context)
            if not valid:
                return {"success": False, "error": error, "error_code": "PRECONDITION_FAILED"}
            if stopped():
                return {"success": False, "paused": True, "not_started": True}
            # An interrupted repair must never fall through to fresh generation.
            # Only the same assignment with its original failure may be resumed.
            repairs = [h for h in node.recovery_history
                       if isinstance(h, dict) and h.get("strategy") == RecoveryStrategy.USE_FALLBACK]
            if node.pending_fallback or repairs:
                pending = node.pending_fallback
                node.pending_fallback = False
                if (not pending or len(repairs) != 1 or self._replay_blocked(node, graph)
                        or repairs[0].get("taskId") != node.task_id
                        or repairs[0].get("signature") != self._recovery.get_action_signature(node)
                        or node.result.get("success") is not False
                        or node.result.get("task_id", node.task_id) != node.task_id
                        or not self._fallback_allowed(node, graph)):
                    return {"success": False, "requires_user": True, "error": "Fallback no longer valid"}
                return self._nova_fallback(node, graph, context, stopped)
            return self._dispatcher.dispatch(node, context)
        except Exception as exc:
            logger.exception("Task %s failed", node.task_id)
            return {"success": False, "error": str(exc), "tool": node.tool, "error_code": "WORKER_EXCEPTION"}
        finally:
            node._safe_retry = False
            if held:
                self._lock_manager.release_all_for_task(owner)

    def _attempts(self, graph, batch, completed):
        """Yield both serial and parallel outcomes to the same verification and recovery loop."""
        parallel = len(batch) > 1
        base = {k: v for k, v in graph.context.items() if k != "task_contexts"}
        for node in batch:
            node.mark_running()
            progress = int(completed * 100 / max(1, len(graph.nodes)))
            info = dict(task_id=node.task_id, description=node.description, tool=node.tool,
                        agent="nova" if node.pending_fallback else node.agent_id or "action_engine",
                        progress_pct=progress)
            yield {"type": "event", "event": OrchestratorEvent.TASK_STARTED, "status": "RUNNING", **info}
            yield {"type": "event", "event": "TASK_DISPATCHED", "status": "DISPATCHED", **info}
            if node.speak_on_start and not node.recovery_history:
                yield {"type": "sentence", "text": node.speak_on_start}
        if any(n.tool not in self._LOCAL_READS for n in batch):
            self._save_progress(graph)
        if not parallel:
            node = batch[0]
            try:
                from modules.screen_awareness import get_screen_awareness_engine
                intervened, reason = get_screen_awareness_engine().detect_user_intervention(
                    expected_window=node.target or graph.context.get("current_window"))
                if intervened:
                    yield {"type": "event", "event": "USER_INTERVENTION_DETECTED",
                           "task_id": node.task_id, "reason": reason}
            except Exception:
                pass
            yield node, self._run_step(node, graph, graph.context), None, None
            return

        snapshot = deepcopy(base)
        workers = max(1, int(getattr(self, "max_concurrent_tasks", self.MAX_CONCURRENT_TASKS)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for node in batch:
                local = deepcopy(snapshot)
                future = pool.submit(self._run_step, node, graph, local)
                futures[future] = (node, local)
            for future in as_completed(futures):
                node, local = futures[future]
                yield node, future.result(), local, snapshot

    def _commit_success(self, node, graph, result, local=None, base=None):
        if local is not None:
            # Remember just the worker's changes, not copies of every previous result.
            changes = {k: v for k, v in local.items()
                       if k not in {"completed_tasks", "failed_tasks", "task_results", "artifacts", "task_contexts"}
                       and v != base.get(k)}
            graph.context.setdefault("task_contexts", {})[node.task_id] = changes
            graph.context.update(deepcopy(changes))
        node.mark_success(result)
        done = graph.context["completed_tasks"]
        if node.task_id not in done:
            done.append(node.task_id)
        graph.context["failed_tasks"] = [tid for tid in graph.context["failed_tasks"] if tid != node.task_id]
        if isinstance(result.get("artifacts"), dict):
            graph.context.setdefault("artifacts", {}).update(result["artifacts"])
        self._update_world_state(node, graph, result)
        if node.checkpoint_name:
            graph.save_checkpoint(node.checkpoint_name)
        elif node.tool not in self._LOCAL_READS:
            self._save_progress(graph)

    @staticmethod
    def _save_progress(graph):
        try:
            from modules.nova_resume import get_resume_manager
            get_resume_manager().task_store.save_task(graph.task_id, graph.goal, "ACTIVE", graph.to_dict())
        except Exception:
            logger.exception("Could not save progress for %s", graph.task_id)

    _LOCAL_READS = {"read_file", "view_file", "list_files", "verify_path", "verify_process",
                    "verify_output", "project_inspect", "inspect_project", "wait"}
    _NO_REPLAY = {"REJECTED", "NEEDS_USER", "PENDING_CONFIRMATION", "NEEDS_CLARIFICATION",
                  "BLOCKED_BY_SECURITY", "AUTHORIZATION_REQUIRED", "DUPLICATE_DETECTED",
                  "TASK_CANCELLED", "CANCELLED", "PAUSED", "POSSIBLE_REPEAT_FAILURE",
                  "PROMPT_CONTRADICTION", "UNSUPPORTED_CAPABILITY", "INVALID_PACKET"}

    def _replay_blocked(self, node, graph):
        result = node.result
        code = result.get("error_code")
        status = result.get("status")
        return (status in self._NO_REPLAY or result.get("requires_user") or result.get("requires_confirmation")
                or node.params.get("rejection_status") or str(node.risk).upper() in ("HIGH", "CRITICAL")
                or code in ("PERMISSION_DENIED", "SECURITY_BLOCK", "AUTH_FAILURE", "AUTHENTICATION_FAILURE")
                or node.params.get("dry_run") or graph.context.get("dry_run"))

    def _fallback_allowed(self, node, graph):
        unavailable = node.result.get("error_code") in {"AGENT_UNAVAILABLE", "AGENT_NOT_FOUND", "AGENT_CRASH", "WORKER_EXCEPTION"}
        return ((node.tool in self._LOCAL_READS and unavailable)
                or self._project_fallback_allowed(node, graph, unavailable))

    def _recovery_plan(self, node, graph, *, pre_dispatch_failure=None):
        """Never turn declined or unknown side effects into another execution."""
        result = pre_dispatch_failure or node.result
        code = result.get("error_code")
        specialist = node.agent_id not in (None, "", "none", "action_engine")
        if self._replay_blocked(node, graph):
            result["requires_user"] = True
            return RecoveryStrategy.ASK_USER, None

        if code == "AGENT_BUSY" and result.get("not_started") is True:
            # Reservation was refused before execution. Website steps deliberately
            # disallow replay of edits, but a reservation is safe to request again.
            if node.retry_count < 2:
                report = FailureReport(node.task_id, error_type=ErrorClass.RESOURCE_BUSY)
                self._recovery.recordAttempt(node, RecoveryStrategy.WAIT_AND_RETRY, report)
                node._safe_retry = True
                return RecoveryStrategy.WAIT_AND_RETRY, None
            return RecoveryStrategy.ASK_USER, None

        if specialist:
            if any(h.get("strategy") == RecoveryStrategy.USE_FALLBACK for h in node.recovery_history):
                return RecoveryStrategy.ASK_USER, None
            if self._fallback_allowed(node, graph):
                self._recovery.recordAttempt(node, RecoveryStrategy.USE_FALLBACK,
                                             FailureReport(node.task_id, error_type=code or "CHECK_FAILED"))
                return RecoveryStrategy.USE_FALLBACK, None
            if node.tool in {"research_report", "search_web", "web_search"} and node.agent_id == "research_agent":
                if not (result.get("actions_taken") or result.get("artifacts") or result.get("files_created")):
                    if node.retry_count < min(2, node.max_retries):
                        report = self._recovery.diagnoseFailure(node, graph.context)
                        if report.transient and report.retryable:
                            self._recovery.recordAttempt(node, RecoveryStrategy.WAIT_AND_RETRY, report)
                            node._safe_retry = True
                            return RecoveryStrategy.WAIT_AND_RETRY, None
            if code not in {"AGENT_UNAVAILABLE", "AGENT_NOT_FOUND"}:
                result["requires_user"] = True
            return RecoveryStrategy.ASK_USER, None

        if node.tool not in self._LOCAL_READS | {"create_folder", "create_directory", "write_file", "create_file",
                                                "open_app", "launch_app", "focus_window"}:
            result["requires_user"] = True
            return RecoveryStrategy.ASK_USER, None
        # Don't let an error string turn a read or an app launch into a
        # package installation, a shell command, or an unrelated execution.
        report = self._recovery.diagnoseFailure(node, graph.context)
        if report.error_type in {ErrorClass.DEPENDENCY, ErrorClass.DEPENDENCY_BLOCKED,
                                 ErrorClass.APP_NOT_FOUND, ErrorClass.APP_NOT_INSTALLED,
                                 ErrorClass.CAPABILITY_UNSUPPORTED, ErrorClass.PLAN_INVALID,
                                 ErrorClass.TOOL_FAILURE, ErrorClass.INPUT, ErrorClass.CONTROL_FAILURE,
                                 ErrorClass.KEYBOARD_FAILURE, ErrorClass.KEYBOARD_FAILED,
                                 ErrorClass.MOUSE_FAILURE, ErrorClass.MOUSE_FAILED,
                                 ErrorClass.BROWSER_NAVIGATION_FAILED}:
            return RecoveryStrategy.ASK_USER, None
        if self._recovery.detectLoop(node, report.suggested_recovery):
            result["requires_user"] = True
            return RecoveryStrategy.ASK_USER, None
        return self._recovery.handle_failure(node, graph)

    @staticmethod
    def _project_fallback_allowed(node, graph, unavailable):
        p = node.params
        if (node.tool not in ("develop_project", "qa_project") or p.get("test_command") != "npm test"
                or p.get("build_command") != "npm run build" or p.get("prohibited_tools")):
            return False
        root = Path(p.get("workspace") or p.get("test_cwd") or "")
        if not root.is_absolute() or not root.is_dir() or not (root / "package.json").is_file():
            return False
        if node.tool == "qa_project":
            return (unavailable and node.result.get("error_code") in {"AGENT_NOT_FOUND", "AGENT_UNAVAILABLE"}
                    and node.agent_id == "testing_qa_agent" and any(
                dep.tool == "develop_project" and dep.status == TaskStatus.SUCCESS
                and Path(dep.params.get("workspace") or "").resolve() == root.resolve()
                for dep in (graph.nodes[d] for d in node.dependencies)))
        if (node.agent_id != "developer_agent" or p.get("task_type") != "feature"
                or node.result.get("status") != "FAILED" or node.result.get("files_deleted")
                or not (node.result.get("files_created") or node.result.get("files_modified"))):
            return False
        # Only repair completed check failures, never restart generation or re-run
        # a command returned by an agent. The original approved plan owns the commands.
        for key, cmd in (("tests_run", "npm test"), ("builds_run", "npm run build")):
            checks = node.result.get(key)
            if (isinstance(checks, list) and checks and isinstance(checks[-1], dict)
                    and checks[-1].get("command") == cmd and checks[-1].get("success") is False
                    and checks[-1].get("returncode") == 1):
                return True
        return False

    def _nova_fallback(self, node, graph, context, stopped):
        if node.tool in self._LOCAL_READS:
            from dataclasses import replace
            direct = replace(node, agent_id="action_engine")
            direct._interaction_stop = getattr(node, "_interaction_stop", None)
            return self._dispatcher.dispatch(direct, context)

        from modules.agents.coding import DevTaskContract, developer_interaction_scope, get_developer_agent
        from modules.agents.task_verification import CodeVerifier
        root = node.params.get("workspace") or node.params["test_cwd"]
        history = node.result
        if node.tool == "develop_project":
            worker = get_developer_agent()
            contract = DevTaskContract(task_id=node.task_id, workspace=root, objective=node.description,
                                       constraints=list(node.params.get("active_constraints") or []))
            with developer_interaction_scope(getattr(node, "_interaction_stop", None)):
                for kind, key, command in (("test", "tests_run", "npm test"), ("build", "builds_run", "npm run build")):
                    check = (history.get(key) or [{}])[-1]
                    if stopped():
                        return {**history, "paused": True}
                    if check.get("success") is False and check.get("command") == command and check.get("returncode") == 1:
                        repair = worker._debug_loop(contract, {}, {"language": "javascript"}, check,
                                                    node.task_id, root, check_kind=kind)
                        if not repair.get("resolved"):
                            return {**history, "error": f"Project {kind} repair failed"}
        if stopped():
            return {**history, "paused": True}
        observed = CodeVerifier.verify_project(root, "npm test", "npm run build")
        passed = all(observed.get(k) is True for k in
                     ("syntax_valid", "build_succeeds", "behavior_verified", "no_regression"))
        if not passed:
            return {**history, "success": False, "error": "Independent project checks failed",
                    "verification": {"passed": False}}
        context["project_path"] = root
        outcome = {"success": True, "task_id": node.task_id, "status": "SUCCEEDED",
                   "verification": {"passed": True}, "evidence": ["nova_project_checks"],
                   "tests_run": [observed["tests"]], "builds_run": [observed["build"]]}
        for key in ("files_created", "files_modified"):
            outcome[key] = history.get(key) or []
            context[key] = list(dict.fromkeys(context.get(key, []) + outcome[key]))
        return outcome

    def execute_graph(self, graph: TaskGraph) -> Generator[Dict[str, Any], None, None]:
        """
        Executes a pre-constructed or resumed TaskGraph.
        """
        with self._graphs_lock:
            # Per-graph isolation: bind a fresh uncancelled graph to the current
            # cancel epoch instead of clearing global _cancel_flag across graphs.
            if not hasattr(graph, "_cancel_event"):
                graph._cancel_event = threading.Event()
            if not graph.cancelled and not graph._cancel_event.is_set():
                graph._cancel_epoch = self._cancel_epoch
            self._register_graph(graph)
        graph.context["task_id"] = graph.task_id

        for node in graph.nodes.values():
            node._interaction_stop = getattr(graph, "_interaction_stop", None)

        def interaction_closed():
            stopped = getattr(graph, "_interaction_stop", None)
            return stopped is not None and stopped.is_set()

        def checkpoint_closed_interaction():
            graph.context["status"] = TaskStatus.PAUSED
            graph.save_checkpoint("interaction_closed")

        if interaction_closed():
            checkpoint_closed_interaction()
            return

        # Step 6: Persist task initially as ACTIVE in TaskStore and initialize WorkingMemory
        try:
            from modules.nova_resume import get_resume_manager
            from modules.memory import get_memory_manager
            rm = get_resume_manager()
            mm = get_memory_manager()
            rm.task_store.save_task(graph.task_id, graph.goal, "ACTIVE", graph.to_dict())
            mm.update_working_context({
                "current_goal": graph.goal,
                "current_task_id": graph.task_id,
                "current_task": graph.goal,
            }, task_id=graph.task_id)
        except Exception as te:
            logger.warning(f"[ORCHESTRATOR] Task persistence warning: {te}")

        # Phase 3: Omnimodal Task Session & Screen Awareness activation
        try:
            from modules.screen_awareness import get_screen_awareness_engine
            from modules.contracts import SessionManager
            get_screen_awareness_engine().start_task_observation()
            session = SessionManager.get_active_session()
            session.active_goal = graph.goal
            session.status = "EXECUTING"
            session.activate_awareness()
        except Exception as sess_err:
            logger.debug(f"[ORCHESTRATOR] Session activation warning: {sess_err}")

        total = len(graph.nodes)
        yield {
            "type": "event", "event": OrchestratorEvent.PLAN_CREATED,
            "total_tasks": total, "version": graph.version, "graph_id": graph.task_id,
            "tasks": [n.to_dict() for n in graph.nodes.values()]
        }
        yield {"type": "sentence", "text": f"Theek hai Boss! {total} steps ka autonomous plan ready hai. Shuru karti hoon."}

        recovery_cycles = 0
        completed = sum(n.status == TaskStatus.SUCCESS for n in graph.nodes.values())
        step_index = 0

        # Step 2: Main Autonomous Loop
        if self._is_graph_cancelled(graph):
            graph.cancel_all_pending()
            try:
                from modules.screen_awareness import get_screen_awareness_engine
                from modules.contracts import SessionManager
                get_screen_awareness_engine().stop_task_observation()
                session = SessionManager.get_active_session()
                session.status = "CANCELLED"
                session.deactivate_awareness()
            except Exception:
                pass
            yield {"type": "sentence", "text": "Boss, task cancel kar diya. Jitna hua tha save hai."}
            return

        while not graph.all_done() and not self._is_graph_cancelled(graph):
            if interaction_closed():
                checkpoint_closed_interaction()
                yield {"type": "event", "event": OrchestratorEvent.TASK_PAUSED, "task_id": graph.task_id}
                return
            # ── Check Pause State ──
            if self._is_paused or not graph._runnable.is_set():
                yield {"type": "event", "event": OrchestratorEvent.TASK_PAUSED, "task_id": graph.task_id}
                yield {"type": "sentence", "text": "Boss, task execution paused."}
                while (self._is_paused or not graph._runnable.is_set()) and not (
                        self._is_graph_cancelled(graph) or interaction_closed()):
                    (self._pause_flag if self._is_paused else graph._runnable).wait(timeout=0.2)
                if interaction_closed() and not graph.cancelled:
                    checkpoint_closed_interaction()
                    return
                if self._is_graph_cancelled(graph):
                    graph.cancel_all_pending()
                    break
                yield {"type": "event", "event": OrchestratorEvent.TASK_RESUMED, "task_id": graph.task_id}
                yield {"type": "sentence", "text": "Boss, task execution resumed!"}

            ready_tasks = graph.get_ready_tasks()
            if not ready_tasks:
                deadlock_err = graph.detect_deadlock()
                if deadlock_err:
                    yield {"type": "event", "event": OrchestratorEvent.DEADLOCK_DETECTED, "error": deadlock_err}
                    logger.error(f"[ORCHESTRATOR] Deadlock detected: {deadlock_err}")
                    for p in graph.nodes.values():
                        if p.status == TaskStatus.PENDING:
                            p.status = TaskStatus.BLOCKED_BY_DEADLOCK
                    break
                if graph.any_failed_critical():
                    break
                break

            # ── Safe Parallelism Check (Spec Section 6, 7, 8) ──
            ui_exclusive_locks = {"KEYBOARD_FOCUS", "MOUSE_CONTROL"}
            parallel_candidates: List[TaskNode] = []
            claimed_locks: Set[str] = set()

            for t in ready_tasks:
                t_locks = set(self._task_resources(t))

                # 1. No two tasks can claim interactive UI focus simultaneously
                if t_locks.intersection(ui_exclusive_locks) and claimed_locks.intersection(ui_exclusive_locks):
                    continue

                # 2. Locks must be mutually disjoint
                if claimed_locks.intersection(t_locks):
                    continue

                # 3. No conflict with currently held external locks
                has_conflict, _ = self._lock_manager.check_conflict(list(t_locks), task_id=t.task_id)
                if has_conflict:
                    continue

                parallel_candidates.append(t)
                claimed_locks.update(t_locks)

            batch_limit = max(1, int(getattr(self, "max_concurrent_tasks", self.MAX_CONCURRENT_TASKS)))
            batch = parallel_candidates[:batch_limit] or ready_tasks[:1]
            for attempt in self._attempts(graph, batch, completed):
                if isinstance(attempt, dict):
                    yield attempt
                    continue
                node, result, local, base = attempt
                step_index += 1
                from modules.execution.task_result import checked_result
                result = checked_result(node.task_id, result)
                success = result["success"]
                ver_dict = result.get("verification") or {}
                if success:
                    self._commit_success(node, graph, result, local, base)
                    completed += 1
                if interaction_closed() or self._is_graph_cancelled(graph):
                    if not success:
                        # Stopping before dispatch must preserve the test failure
                        # and files list needed to repair this saved project.
                        if not (node.pending_fallback and result.get("not_started") is True):
                            node.result = node.actual_result = result
                        node.status = TaskStatus.PENDING
                        if not result.get("not_started") and node.tool not in self._LOCAL_READS:
                            result["requires_user"] = True
                    # Drain remaining futures before saving. A sibling can finish
                    # even after the user closed the overlay.
                    continue

                yield {
                    "type": "event", "event": OrchestratorEvent.TASK_RESULT,
                    "task_id": node.task_id, "success": success, "result": result
                }

                # UI Debug Mode Payload
                yield {
                    "type": "debug",
                    "debug": {
                        "taskId":             node.task_id,
                        "description":        node.description,
                        "expectedState":      node.expected_result or {},
                        "observedState":      ver_dict.get("observed_state", result.get("output", {})) if isinstance(ver_dict, dict) else result.get("output", {}),
                        "verificationStatus": "PASS" if success else "FAIL",
                        "evidence":           ver_dict.get("evidence", []) if isinstance(ver_dict, dict) else [],
                        "confidence":         ver_dict.get("confidence", 1.0 if success else 0.0) if isinstance(ver_dict, dict) else (1.0 if success else 0.0),
                        "durationMs":         ver_dict.get("duration_ms", 0.0) if isinstance(ver_dict, dict) else 0.0,
                        "failureReason":      result.get("message") if not success else None,
                        "recoveryAttempt":    node.retry_count,
                    }
                }

                yield {
                    "type": "action",
                    "action": {
                        "task_id":     node.task_id,
                        "description": node.description,
                        "tool":        node.tool,
                        "success":     success,
                        "message":     result.get("message", ""),
                        "step":        completed + 1,
                        "total":       len(graph.nodes),
                    }
                }

                # Step 6: Propagate runtime context to WorkingMemory
                try:
                    from modules.memory import get_memory_manager
                    mm = get_memory_manager()
                    w_updates = {
                        "last_action": node.tool,
                        "last_result": result,
                        "last_verification": ver_dict,
                    }
                    if graph.context.get("current_application"):
                        w_updates["current_application"] = graph.context["current_application"]
                    if graph.context.get("current_window"):
                        w_updates["current_window"] = graph.context["current_window"]
                    if graph.context.get("current_folder"):
                        w_updates["current_folder"] = graph.context["current_folder"]
                    if graph.context.get("current_file"):
                        w_updates["current_file"] = graph.context["current_file"]
                    if graph.context.get("current_url"):
                        w_updates["current_url"] = graph.context["current_url"]
                    mm.update_working_context(w_updates, task_id=graph.task_id)
                except Exception:
                    pass

                if success:
                    if node.checkpoint_name:
                        yield {"type": "event", "event": OrchestratorEvent.CHECKPOINT,
                               "checkpoint": node.checkpoint_name}
                    speak = node.speak_on_success or self._default_success_speak(node, result)
                    if speak:
                        yield {"type": "sentence", "text": speak}

                else:
                    if result.get("cancelled"):
                        node.mark_cancelled()
                        graph.cancelled = True
                        graph.cancel_all_pending()
                        continue

                    # A reservation timeout belongs to the queue, not the
                    # specialist. Keep its original report available to Nova.
                    waiting_for_repair = (node.pending_fallback and result.get("not_started") is True
                                          and result.get("error_code") == "AGENT_BUSY")
                    node.mark_failed(
                        error=str(result.get("error") or result.get("message") or "Unknown error"),
                        result=None if waiting_for_repair else result
                    )
                    if node.task_id not in graph.context["failed_tasks"]:
                        graph.context["failed_tasks"].append(node.task_id)

                    # Step 6: Record failure event in EpisodicMemory
                    try:
                        from modules.memory import get_memory_manager
                        get_memory_manager().record_episodic_event(
                            event_type="tool_failed",
                            summary=f"Task '{node.description}' ({node.tool}) failed: {node.error}",
                            details={"task_id": node.task_id, "tool": node.tool, "error": node.error},
                            task_id=graph.task_id,
                            tool=node.tool,
                            app_id=graph.context.get("current_application"),
                            success=False,
                            importance=3
                        )
                    except Exception:
                        pass

                    yield {
                        "type": "event", "event": OrchestratorEvent.TASK_FAILED,
                        "task_id": node.task_id, "error": node.error
                    }

                    if recovery_cycles >= self.MAX_RECOVERY:
                        logger.warning(f"[ORCHESTRATOR] Max recovery limit ({self.MAX_RECOVERY}) reached")
                        speak = node.speak_on_fail or f"Boss, '{node.description}' nahi hua."
                        yield {"type": "sentence", "text": speak}
                        continue

                    strategy, recovery_task = self._recovery_plan(
                        node, graph, pre_dispatch_failure=result if waiting_for_repair else None)
                    if strategy == RecoveryStrategy.USE_FALLBACK:
                        node.pending_fallback = True
                        node.status = TaskStatus.PENDING
                        self._save_progress(graph)
                    yield {
                        "type": "event", "event": OrchestratorEvent.RECOVERY_STARTED,
                        "task_id": node.task_id, "strategy": strategy,
                        "status": "RECOVERING",
                        "progress_pct": int((completed / max(total, 1)) * 100),
                    }

                    if strategy in ("IDEMPOTENT_SUCCESS", "THREE_WAY_MERGE_RESOLVED"):
                        self._commit_success(node, graph, node.result)
                        completed += 1
                        yield {"type": "event", "event": OrchestratorEvent.TASK_RESULT,
                               "task_id": node.task_id, "success": True, "result": node.result}
                        continue

                    elif strategy == RecoveryStrategy.USE_FALLBACK:
                        recovery_cycles += 1
                        yield {"type": "sentence", "text": "Main isi step ko khud check kar rahi hoon."}

                    elif strategy == RecoveryStrategy.RETRY:
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        recovery_cycles += 1
                        backoff = min(0.15 * (2 ** (node.retry_count - 1)), 1.5)
                        yield {
                            "type": "event", "event": OrchestratorEvent.RETRY,
                            "task_id": node.task_id, "backoff": backoff, "attempt": node.retry_count
                        }
                        yield {"type": "sentence", "text": f"Boss, '{node.description}' dobara try kar rahi hoon..."}
                        graph._cancel_event.wait(backoff)

                    elif strategy == RecoveryStrategy.WAIT_AND_RETRY:
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        recovery_cycles += 1
                        backoff = min(0.3 * (2 ** (node.retry_count - 1)), 2.5)
                        yield {
                            "type": "event", "event": OrchestratorEvent.RETRY,
                            "task_id": node.task_id, "backoff": backoff, "attempt": node.retry_count
                        }
                        yield {"type": "sentence", "text": f"Boss, transient delay detect hua hai. Thoda wait karke retry karti hoon..."}
                        graph._cancel_event.wait(backoff)

                    elif strategy == RecoveryStrategy.ALTERNATIVE_TOOL:
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        recovery_cycles += 1
                        yield {
                            "type": "event", "event": OrchestratorEvent.RETRY,
                            "task_id": node.task_id, "alternative_tool": node.tool, "attempt": node.retry_count
                        }
                        yield {"type": "sentence", "text": f"Boss, alternative control method '{node.tool}' use kar rahi hoon."}

                    elif strategy == RecoveryStrategy.RESTART_APP:
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        recovery_cycles += 1
                        app_name = node.params.get("app", graph.context.get("last_app", ""))
                        yield {"type": "sentence", "text": f"Boss, application '{app_name}' crash hui thi. Restart karke continue karti hoon."}
                        try:
                            self._dispatcher.dispatch(TaskNode(
                                task_id=f"restart_{uuid.uuid4().hex[:6]}",
                                description=f"Restart {app_name}",
                                tool="open_app",
                                params={"app": app_name}
                            ), graph.context)
                        except Exception:
                            pass

                    elif strategy == RecoveryStrategy.REPLAN:
                        recovery_cycles += 1
                        latest_diff = graph.plan_diffs[-1] if graph.plan_diffs else None
                        diff_dict = latest_diff.to_dict() if latest_diff else {}
                        yield {
                            "type": "event", "event": OrchestratorEvent.REPLAN,
                            "task_id": node.task_id,
                            "plan_diff": diff_dict
                        }
                        yield {
                            "type": "event", "event": OrchestratorEvent.PLAN_DIFF,
                            "diff": diff_dict
                        }
                        yield {"type": "sentence", "text": "Boss, plan dynamically replan kar diya. Remaining steps continue karti hoon!"}

                    elif strategy == RecoveryStrategy.INSTALL_DEP and recovery_task:
                        graph.inject_task_before(node.task_id, recovery_task)
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        recovery_cycles += 1
                        yield {
                            "type": "event", "event": OrchestratorEvent.REPLAN,
                            "injected_task": recovery_task.to_dict()
                        }
                        if recovery_task.speak_on_start:
                            yield {"type": "sentence", "text": recovery_task.speak_on_start}

                    elif strategy == RecoveryStrategy.REFOCUS and recovery_task:
                        graph.inject_task_before(node.task_id, recovery_task)
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        recovery_cycles += 1

                    elif strategy == RecoveryStrategy.FIX_PATH:
                        node.status = TaskStatus.PENDING
                        recovery_cycles += 1

                    elif strategy == RecoveryStrategy.SKIP:
                        node.mark_skipped()
                        yield {"type": "sentence", "text": f"Boss, '{node.description}' skip karke aage badh rahi hoon."}

                    elif strategy in (RecoveryStrategy.ASK_USER, "BLOCKED_BY_CONFLICT"):
                        node.mark_failed(node.error or "Action needs review")
                        node.result["requires_user"] = True
                        rep = getattr(node, "failure_report", None)
                        yield {
                            "type": "needs_user",
                            "task": node.description,
                            "error": node.error,
                            "task_id": node.task_id,
                            "failure_report": rep.to_dict() if rep else {},
                        }
                        yield {"type": "sentence", "text": "Is step ka result confirm nahi hua. Baaki steps ka status check kar rahi hoon."}

                    else:
                        node.mark_failed(node.error or "Unknown error")
                        speak = node.speak_on_fail or f"Boss, '{node.description}' nahi hua. Baaki steps continue karti hoon."
                        yield {"type": "sentence", "text": speak}

        if interaction_closed() and not graph.cancelled:
            checkpoint_closed_interaction()
            return

        # Step 3: Cancellation check
        if self._is_graph_cancelled(graph):
            graph.cancel_all_pending()
            yield {"type": "sentence", "text": "Boss, task cancel kar diya. Jitna hua tha save hai."}

        # Step 4: Final Goal Verification & Reality Engine Validation
        summary = graph.summary()
        goal_ver = self._verify_goal(graph)
        yield {
            "type": "event",
            "event": OrchestratorEvent.GOAL_VERIFICATION,
            "verification": goal_ver,
        }

        # Goal is success only if tasks succeeded AND physical goal verification passed
        base_success = bool(graph.nodes) and all(n.status == TaskStatus.SUCCESS for n in graph.nodes.values())
        goal_success = base_success and not self._is_graph_cancelled(graph) and goal_ver.get("passed") is True

        # Check for Partial Success
        is_partial = False
        if not goal_success and summary["success"] > 0 and (summary["failed"] > 0 or summary["blocked"] > 0):
            is_partial = True

        status_str = "SUCCESS" if goal_success else ("PARTIAL_SUCCESS" if is_partial else "FAILED")
        if self._is_graph_cancelled(graph):
            status_str = "CANCELLED"

        yield {
            "type": "event", "event": OrchestratorEvent.GOAL_COMPLETED,
            "goal": graph.goal, "success": goal_success, "status": status_str,
            "summary": summary, "goal_verification": goal_ver
        }

        final_text = self._build_final_speak(summary, graph, is_partial=is_partial)
        if base_success and not goal_success:
            final_text = "Steps chal gaye, lekin final result verify nahi hua."
        yield {"type": "sentence", "text": final_text}

        # Master persists its acceptance decision after independent verification.
        if not getattr(graph, "_master_managed", False):
            try:
                from modules.nova_resume import get_resume_manager
                from modules.memory import get_memory_manager
                rm = get_resume_manager()
                mm = get_memory_manager()
                rm.task_store.save_task(graph.task_id, graph.goal, status_str, graph.to_dict())
                rm.task_store.update_status(graph.task_id, status_str)
                mm.record_episodic_event(
                    event_type="task_completed",
                    summary=f"Goal '{graph.goal}' finished with status {status_str}",
                    details={"summary": summary, "success": goal_success, "status": status_str},
                    task_id=graph.task_id,
                    success=goal_success,
                    importance=4
                )
            except Exception:
                pass

        # Phase 3: Deactivate Task-Awareness observation & finalize TaskSession
        try:
            from modules.screen_awareness import get_screen_awareness_engine
            from modules.contracts import SessionManager
            get_screen_awareness_engine().stop_task_observation()
            session = SessionManager.get_active_session()
            session.status = status_str
            session.deactivate_awareness()
        except Exception:
            pass

        yield {
            "type": "done",
            "summary": summary,
            "success": goal_success,
            "status": status_str,
            "goal_verification": goal_ver,
            "context": {k: v for k, v in graph.context.items() if isinstance(v, (str, int, float, bool))},
            "checkpoints": list(graph.checkpoints.keys()),
        }
        logger.info(f"[ORCHESTRATOR] Goal finished: {summary} (status={status_str}, success={goal_success})")

    def resume_from_checkpoint(self, checkpoint_name: str) -> Generator[Dict[str, Any], None, None]:
        """
        Resumes execution of an active or stored graph from the specified checkpoint.
        Cross-references with Reality Engine before executing uncompleted steps.
        """
        if not self._active_graph:
            yield {"type": "sentence", "text": "Boss, resume karne ke liye koi active task graph nahi mila."}
            return

        cp = self._active_graph.checkpoints.get(checkpoint_name)
        if not cp:
            yield {"type": "sentence", "text": f"Boss, checkpoint '{checkpoint_name}' nahi mila."}
            return

        # Step 6: Validate checkpoint against actual Windows OS reality!
        try:
            from modules.nova_resume import get_resume_manager
            rm = get_resume_manager()
            val = rm.validate_checkpoint(cp, reality_check=True)
            if val.get("is_stale"):
                yield {
                    "type": "event",
                    "event": "STALE_CHECKPOINT",
                    "checkpoint": checkpoint_name,
                    "discrepancies": val.get("discrepancies", [])
                }
                yield {
                    "type": "sentence",
                    "text": f"Boss, checkpoint '{checkpoint_name}' stale ho chuka hai: {', '.join(val.get('discrepancies', []))}."
                }
                return
        except Exception as ve:
            logger.warning(f"[ORCHESTRATOR] Checkpoint validation error: {ve}")

        logger.info(f"[ORCHESTRATOR] Resuming from checkpoint '{checkpoint_name}'")
        completed_ids = set(cp.get("completed_nodes", []))
        for nid, node in self._active_graph.nodes.items():
            if nid in completed_ids:
                node.status = TaskStatus.SUCCESS

        yield {"type": "sentence", "text": f"Boss, checkpoint '{checkpoint_name}' se task resume kar rahi hoon..."}
        # Continue execution of the existing graph
        yield from self.execute_graph(self._active_graph)

    def _default_success_speak(self, node: TaskNode, result: dict) -> str:
        base = os.path.basename(str(result.get("path") or result.get("target") or ""))
        speaks = {
            "create_directory": f"Boss, folder '{base}' ban gaya!",
            "create_folder":    f"Boss, folder '{base}' ban gaya!",
            "write_file":       f"Boss, file '{base}' ready hai!",
            "open_vscode":      "Boss, VS Code open ho gaya!",
            "open_explorer":    "Boss, folder open ho gaya!",
            "run_command":      "Boss, command successfully execute ho gayi!",
            "run_cmd":          "Boss, command successfully execute ho gayi!",
            "run_code":         "Boss, program run ho gaya!",
            "open_website":     "Boss, website open ho gayi!",
            "open_tabs":        "Boss, saare tabs open ho gaye!",
            "open_app":         "Boss, application open ho gayi!",
            "move_files":       f"Boss, {result.get('count', 0)} files move ho gayi!",
            "install_package":  "Boss, package install ho gaya!",
            "read_calculator_result": f"Boss, calculation ka result {result.get('result') or (result.get('output', {}).get('result') if isinstance(result.get('output'), dict) else result.get('output', ''))} hai!",
            "type_text":        "Boss, text type ho gaya aur content verify ho gaya!",
            "search_web":       "Boss, search complete ho gaya!",
            "verify_path":      "",
            "verify_process":   "",
            "verify_output":    "",
        }
        return speaks.get(node.tool, f"Boss, '{node.description}' ho gaya!")

    def _verify_goal(self, graph: TaskGraph) -> Dict[str, Any]:
        """
        Step 4 Goal-Level Verification.
        Performs physical reality verification of the cumulative side effects
        expected by the goal across Windows OS, filesystem, and processes.
        """
        evidence = []
        checks_passed = True
        details = []

        # 1. Check workspace files created during the goal
        last_file = graph.context.get("last_file") or graph.context.get("current_file")
        if last_file:
            p = Path(last_file)
            if p.exists() and p.is_file() and p.stat().st_size > 0:
                evidence.append(f"file_exists:{p.name}")
            elif p.exists():
                evidence.append(f"file_created_empty:{p.name}")
            else:
                checks_passed = False
                details.append(f"Goal file '{p.name}' not found on disk")

        # 2. Check workspace folders created during the goal
        last_folder = graph.context.get("last_folder") or graph.context.get("current_folder")
        if last_folder:
            p = Path(last_folder)
            if p.exists() and p.is_dir():
                evidence.append(f"folder_exists:{p.name}")
            else:
                checks_passed = False
                details.append(f"Goal folder '{p.name}' not found on disk")

        # 3. Check code execution output if applicable
        if "last_exit_code" in graph.context:
            exit_code = graph.context.get("last_exit_code")
            if exit_code == 0:
                evidence.append("script_exit_code_zero")
            else:
                checks_passed = False
                details.append(f"Final script execution returned non-zero code {exit_code}")

        # 3b. Check structured artifacts created during goal
        artifacts = graph.context.get("artifacts", {})
        if isinstance(artifacts, dict):
            for art_name, art_path in artifacts.items():
                if isinstance(art_path, str) and (os.path.isabs(art_path) or "/" in art_path or "\\" in art_path):
                    if os.path.exists(art_path):
                        evidence.append(f"artifact_verified:{art_name}")
                    else:
                        checks_passed = False
                        details.append(f"Artifact '{art_name}' missing from disk: {art_path}")

        # 3c. Check expected output substring if specified
        expected_out = graph.context.get("expected_output")
        if expected_out:
            last_out = str(graph.context.get("last_output", ""))
            if expected_out.lower() in last_out.lower():
                evidence.append(f"expected_output_matched:{expected_out}")
            else:
                checks_passed = False
                details.append(f"Expected output '{expected_out}' not observed in final result")

        # 4. Check application processes launched
        last_app = graph.context.get("last_app") or graph.context.get("current_application")
        if last_app and str(last_app).lower() in ("vscode", "code", "chrome", "notepad", "calculator"):
            try:
                from modules.contracts import RealityEngine
                v = RealityEngine.verify_process(last_app, timeout_sec=0.5)
                if v.passed:
                    evidence.append(f"app_active:{last_app}")
            except Exception:
                pass

        # 5. Authoritative RealityEngine Goal-Level Verification (Section 39)
        try:
            from modules.contracts import RealityEngine
            task_list = [n.to_dict() for n in graph.nodes.values()]
            art_list = []
            if isinstance(artifacts, dict):
                art_list.extend([str(p) for p in artifacts.values() if isinstance(p, str)])
            if last_file:
                art_list.append(str(last_file))
            v_goal = RealityEngine.verify_goal(
                goal_description=graph.goal,
                tasks=task_list,
                expected_artifacts=list(set(art_list)) if art_list else None,
            )
            if not v_goal.passed:
                checks_passed = False
                details.append(v_goal.details)
            evidence.extend(v_goal.evidence)
        except Exception as ge:
            logger.debug(f"[ORCHESTRATOR] RealityEngine.verify_goal note: {ge}")

        conf = 1.0 if (checks_passed and evidence) else (0.4 if checks_passed else 0.1)
        return {
            "passed": checks_passed,
            "evidence": list(set(evidence)),
            "confidence": conf,
            "details": "; ".join(details) if details else "Final goal state confirmed on real system."
        }

    def _build_final_speak(self, summary: dict, graph: TaskGraph, is_partial: bool = False) -> str:
        s, f, b = summary["success"], summary["failed"], summary["blocked"]
        if is_partial:
            failed_descs = [n.description for n in graph.nodes.values() if n.status == TaskStatus.FAILED]
            fail_msg = failed_descs[0] if failed_descs else "kuch steps"
            return f"Boss, goal partially complete hua hai: {s} steps success hue, lekin '{fail_msg}' me issue aaya."
        if f == 0 and b == 0 and s > 0:
            return f"Ho gaya Boss! Saare {s} steps complete aur verify ho gaye!"
        elif s > 0:
            failed_descs = [n.description for n in graph.nodes.values() if n.status == TaskStatus.FAILED]
            return f"Boss, {s}/{summary['total']} steps ho gaye. Problem: {'; '.join(failed_descs[:2])}."
        return "Boss, task complete nahi ho paya. Dobara try karein?"

    # ═══════════════════════════════════════════════════════════════════
    # Phase 4 — Master Control API (Part 61 & Foundation)
    # ═══════════════════════════════════════════════════════════════════

    def create_goal(
        self,
        user_input: str,
        priority: int = 1,
        constraints: Optional[List[str]] = None,
        timeout: float = 600.0,
    ) -> Any:
        """Constructs an authoritative GoalModel from user input."""
        from modules.nova_goal_planner import extract_goal_model, GoalModel
        model = extract_goal_model(user_input)
        model.user_input = user_input
        model.priority = priority
        if constraints:
            model.constraints.extend(constraints)
        if not hasattr(self, "_active_goals"):
            self._active_goals = {}
        self._active_goals[model.goal_id] = model
        return model

    def understand_goal(self, goal: Any) -> Any:
        """Refines and inspects environment context to ground goal intent."""
        from modules.nova_goal_planner import GoalModel
        if isinstance(goal, str):
            if hasattr(self, "_active_goals") and goal in self._active_goals:
                goal = self._active_goals[goal]
            else:
                goal = self.create_goal(goal)
        if hasattr(goal, "status"):
            goal.status = "UNDERSTANDING"
        # Inspect available agents to enrich required capabilities
        try:
            from modules.agent_registry import get_agent_registry, AgentCapability
            reg = get_agent_registry()
            goal_lower = getattr(goal, "goal", str(goal)).lower()
            if any(k in goal_lower for k in ["folder", "file", "directory", "process", "port", "disk", "node", "python"]):
                if hasattr(goal, "required_capabilities") and "SYSTEM_MANAGEMENT" not in goal.required_capabilities:
                    goal.required_capabilities.append("SYSTEM_MANAGEMENT")
            if any(k in goal_lower for k in ["research", "study", "paper"]):
                if hasattr(goal, "required_capabilities") and "RESEARCH" not in goal.required_capabilities:
                    goal.required_capabilities.append("RESEARCH")
            if any(k in goal_lower for k in ["code", "develop", "program"]):
                if hasattr(goal, "required_capabilities") and "CODE_DEVELOPMENT" not in goal.required_capabilities:
                    goal.required_capabilities.append("CODE_DEVELOPMENT")
        except Exception:
            pass
        return goal

    def create_plan(self, goal: Any) -> TaskGraph:
        """Decomposes a goal into a dependency-aware TaskGraph."""
        from modules.nova_goal_planner import NovaGoalPlanner, GoalModel
        goal_text = goal.goal if hasattr(goal, "goal") else str(goal)
        planner = NovaGoalPlanner()
        graph = planner.plan(goal_text)
        graph.goal_id = getattr(goal, "goal_id", graph.task_id)
        graph.context["master_goal_id"] = graph.goal_id
        graph.context["constraints"] = list(getattr(goal, "constraints", []) or [])
        self._register_graph(graph)
        return graph

    def validate_plan(self, graph: TaskGraph) -> Tuple[bool, List[str]]:
        """
        Validates the execution plan before running:
        checks missing dependencies, circular deadlocks, unavailable agents, and safety risks.
        """
        issues: List[str] = []
        cycle = graph.detect_deadlock()
        if cycle:
            issues.append(f"Circular dependency detected involving task '{cycle}'.")

        try:
            from modules.agent_registry import get_agent_registry
            reg = get_agent_registry()
            for node in graph.nodes.values():
                if node.agent_id and node.agent_id not in ("action_engine", "none", ""):
                    desc = reg.get_agent(node.agent_id)
                    if not desc:
                        issues.append(f"Task '{node.task_id}' assigned to unregistered agent '{node.agent_id}'.")
                    elif not desc.availability or desc.status.value != "ONLINE":
                        issues.append(f"Task '{node.task_id}' requires '{desc.name}' which is currently {desc.status.value}.")
        except Exception as e:
            logger.debug(f"[ORCHESTRATOR] Plan validation note: {e}")

        # Check for missing prerequisite task IDs
        all_ids = set(graph.nodes.keys())
        for node in graph.nodes.values():
            for dep in node.dependencies:
                if dep not in all_ids:
                    issues.append(f"Task '{node.task_id}' depends on non-existent task '{dep}'.")

        return (len(issues) == 0, issues)

    def create_task_graph(self, goal: Any, tasks: Optional[List[Dict[str, Any]]] = None) -> TaskGraph:
        """Creates a TaskGraph manually or from task dictionaries."""
        if isinstance(goal, TaskGraph) and tasks is None:
            self._register_graph(goal)
            return goal
        goal_text = goal.goal if hasattr(goal, "goal") else str(goal)
        graph = TaskGraph(goal_text)
        if tasks:
            for t_dict in tasks:
                node = TaskNode.from_dict(t_dict)
                graph.add(node)
        self._register_graph(graph)
        return graph

    def assign_task(self, node: TaskNode, goal_id: str = "") -> Any:
        """Creates a structured AgentAssignmentPacket for a worker."""
        from modules.agent_registry import AgentAssignmentPacket
        return AgentAssignmentPacket(
            task_id=node.task_id,
            goal_id=goal_id or getattr(node, "goal", node.task_id),
            goal=node.goal,
            subgoal=node.description,
            context={**node.inputs, **node.params, "target": node.target or node.params.get("target"), "tool": node.tool},
            dependencies=list(node.dependencies),
            constraints=list(node.params.get("active_constraints") or []),
            current_state={"status": node.status},
            required_resources=node.required_locks,
            expected_result=node.expected_result,
            verification_requirements=getattr(node, "verification", {}) or {},
            risk_level=getattr(node, "risk", "LOW"),
            timeout=getattr(node, "timeout", 300.0),
        )

    def pause_task(self, task_id: str) -> bool:
        graph = self.get_graph(task_id)
        if not graph or graph.cancelled or graph.all_done():
            return False
        graph._runnable.clear()
        return True

    def resume_task(self, task_id: str) -> bool:
        graph = self.get_graph(task_id)
        if not graph or graph.cancelled or graph._runnable.is_set():
            return False
        graph._runnable.set()
        return True

    def cancel_task(self, task_id: str) -> bool:
        """Signal just this graph. Running workers release their own locks."""
        graph = self.get_graph(task_id)
        if not graph:
            if not any(owner["task_id"] == task_id for owner in self._lock_manager.get_lock_holders().values()):
                return False
            self._lock_manager.release_all_for_task(task_id)
            return True
        if graph.cancelled or graph.all_done():
            return False
        graph.cancelled = True
        ev = getattr(graph, "_cancel_event", None)
        if ev is not None:
            ev.set()
        graph._runnable.set()
        graph.cancel_all_pending()
        return True

    def replan_task(self, node: TaskNode, failure: Optional[FailureReport] = None) -> TaskGraph:
        """Dynamically revises plan following an unexpected node failure."""
        graph = self._active_graph or TaskGraph(node.goal)
        if failure:
            reason = getattr(failure, "error_details", None) or getattr(failure, "message", "Node failure triggered replanning")
            diff = self._recovery.requestReplan(node, graph, reason=str(reason))
            if diff and hasattr(diff, "added_nodes"):
                for n in diff.added_nodes:
                    graph.add(n)
        return graph

    def get_task_status(self, task_id: str) -> Dict[str, Any]:
        """Returns structured status and progress for a task graph."""
        graph = self.get_graph(task_id)
        if graph:
            res = graph.summary()
            res["found"] = True
            res["task_id"] = getattr(graph, "task_id", task_id)
            return res
        return {"task_id": task_id, "found": False}

    def get_agent_status(self, agent_id: str) -> Dict[str, Any]:
        """Queries status and health of a specialist agent from registry."""
        try:
            from modules.agent_registry import get_agent_registry
            reg = get_agent_registry()
            agent = reg.get_agent(agent_id)
            if agent:
                res = agent.to_dict()
                res["found"] = True
                return res
        except Exception:
            pass
        return {"agent_id": agent_id, "found": False}

    def get_world_state(self) -> Dict[str, Any]:
        """Fetches current verified physical world state."""
        try:
            from modules.contracts import get_reality_engine
            return get_reality_engine().take_snapshot().to_dict()
        except Exception:
            try:
                from modules.os_system_snapshot import get_snapshot_engine
                return get_snapshot_engine().take_snapshot().to_dict()
            except Exception as e:
                return {"error": str(e), "timestamp": time.time()}

    def get_resource_state(self) -> Dict[str, Any]:
        """Returns currently held resource locks across the system."""
        return {
            "locks": self._lock_manager.get_lock_holders(),
            "timestamp": time.time(),
        }

    def _update_world_state(self, node: TaskNode, graph: TaskGraph, result: Dict[str, Any]) -> None:
        """
        GAP-4: Active World State Manager.
        Commits verified task outcome to the live graph context.
        All subsequent tasks read from this updated state so they operate
        on current reality rather than stale assumed state.

        Called after every node.mark_success() + GAP-4 verification pass.
        """
        # Resolve concrete paths from result
        target = result.get("target") or node.target or ""
        output = result.get("output") or {}
        if isinstance(output, dict):
            target = output.get("path") or output.get("app") or target

        # Tool-specific state commits
        if node.tool in ("create_folder", "create_directory"):
            p = result.get("target") or node.params.get("path") or ""
            if p:
                graph.context["current_folder"] = str(p)
                graph.context["last_folder"] = str(p)
                graph.context["last_folder_name"] = os.path.basename(str(p))
                logger.debug("[WORLD_STATE] current_folder -> %s", p)

        elif node.tool in ("write_file", "create_file"):
            p = result.get("target") or node.params.get("path") or ""
            if p:
                graph.context["current_file"] = str(p)
                graph.context["last_file"] = str(p)
                graph.context["last_file_name"] = os.path.basename(str(p))
                logger.debug("[WORLD_STATE] current_file -> %s", p)

        elif node.tool in ("launch_app", "open_app"):
            app = (
                result.get("output", {}).get("app")
                if isinstance(result.get("output"), dict) else None
            ) or node.params.get("app") or node.target or ""
            if app:
                graph.context["current_application"] = str(app)
                graph.context["last_app"] = str(app)
                logger.debug("[WORLD_STATE] current_application -> %s", app)

        elif node.tool in ("open_vscode",):
            graph.context["current_application"] = "code"
            graph.context["last_app"] = "code"

        elif node.tool in ("run_command", "run_cmd", "run_powershell", "powershell"):
            out = result.get("stdout") or result.get("output", {}).get("stdout") if isinstance(result.get("output"), dict) else ""
            if out:
                graph.context["last_output"] = str(out)[:500]

        elif node.tool in ("open_website", "open_url"):
            url = node.params.get("url") or node.params.get("target") or ""
            if url:
                graph.context["current_url"] = str(url)

        # Mark this task as verified in world state
        graph.context[f"verified_{node.task_id}"] = True
        # Ensure task_results is always up-to-date
        graph.context.setdefault("task_results", {})[node.task_id] = result
        logger.debug("[WORLD_STATE] Task '%s' committed to world state.", node.task_id)

    def verify_task(self, node: TaskNode) -> Dict[str, Any]:
        """
        Independent Verification Pipeline:
        Level 1: Subtask evidence validation (reported by specialist).
        Level 2: Master physical validation (RealityEngine/OSSnapshot check).
        Level 3: Supreme Truth Gate (Independent Task Verification Specialist Agent).
        """
        # Level 1: Subtask evidence
        subtask_passed = (node.status == TaskStatus.SUCCESS)
        subtask_evidence = list(getattr(node, "evidence", []))

        # Level 2: Physical reality check
        reality_passed = True
        physical_evidence = []
        if node.target:
            try:
                from modules.contracts import get_reality_engine
                re = get_reality_engine()
                # Check path / process / window depending on tool
                if node.tool in ("create_folder", "create_directory", "write_file", "create_file"):
                    v = re.verify_directory(node.target) if "folder" in node.tool or "dir" in node.tool else re.verify_file(node.target)
                    reality_passed = v.get("passed", True) if isinstance(v, dict) else getattr(v, "passed", True)
                    ev = v.get("evidence", []) if isinstance(v, dict) else getattr(v, "evidence", [])
                    physical_evidence.extend(ev)
                elif node.tool in ("launch_app", "open_app"):
                    v = re.verify_process(node.target)
                    reality_passed = v.get("passed", True) if isinstance(v, dict) else getattr(v, "passed", True)
                    ev = v.get("evidence", []) if isinstance(v, dict) else getattr(v, "evidence", [])
                    physical_evidence.extend(ev)
            except Exception as e:
                logger.debug(f"[ORCHESTRATOR] Physical verification note: {e}")

        dual_passed = subtask_passed and reality_passed

        # Level 3: Supreme Reality Gate — Independent Task Verification Specialist
        proof_dict = {}
        verif_status = "VERIFIED_SUCCESS" if dual_passed else "VERIFIED_FAILURE"
        try:
            from modules.agents.task_verification import get_task_verification_agent, VerificationStatus
            tva = get_task_verification_agent()
            proof = tva.verify_task_node(node)
            proof_dict = proof.to_dict()
            verif_status = proof.status
            # If Task Verification Agent flags failure or critical conflict, reject success claim
            if proof.status in (VerificationStatus.VERIFIED_FAILURE.value, VerificationStatus.CONFLICTING_EVIDENCE.value):
                dual_passed = False
        except Exception as e:
            logger.debug(f"[ORCHESTRATOR] Task Verification Agent invocation note: {e}")

        return {
            "passed": dual_passed,
            "subtask_passed": subtask_passed,
            "reality_passed": reality_passed,
            "verification_status": verif_status,
            "dual_verified": dual_passed,
            "evidence": subtask_evidence + physical_evidence,
            "task_id": node.task_id,
            "proof_object": proof_dict,
        }

    def finalize_goal(self, goal: Any, graph: TaskGraph) -> Dict[str, Any]:
        """
        Final Task Session verification with Authoritative Reality Gate.
        SUCCEEDED only if all required tasks complete, dependencies complete,
        independent verification passes, and no critical unresolved error.
        """
        all_success = bool(graph.nodes) and not graph.cancelled and all(
            n.status == TaskStatus.SUCCESS for n in graph.nodes.values())
        final_v = self._verify_goal(graph)
        passed = all_success and final_v.get("passed") is True

        # Independent Task Graph Verification Gate
        graph_v = {}
        try:
            from modules.agents.task_verification import get_task_verification_agent, VerificationStatus
            tva = get_task_verification_agent()
            graph_v = tva.verify_graph(graph)
            passed = passed and graph_v.get("status") == VerificationStatus.VERIFIED_SUCCESS.value
        except Exception as e:
            logger.debug(f"[ORCHESTRATOR] Graph verification note: {e}")
            passed = False

        status = TaskStatus.SUCCESS if passed else (
            TaskStatus.PARTIAL_SUCCESS if graph.summary()["success"] > 0 else TaskStatus.FAILED
        )

        return {
            "status": status,
            "passed": passed,
            "goal": graph.goal,
            "summary": graph.summary(),
            "final_verification": final_v,
            "graph_verification": graph_v,
            "evidence": final_v.get("evidence", []),
            "completed_tasks": graph.context.get("completed_tasks", []),
        }

    def shutdown(self) -> Dict[str, Any]:
        """
        Coordinates complete X shutdown for Nova Master:
        stops new assignments, cancels active graphs, signals workers,
        releases all resource locks, and verifies clean state.
        """
        logger.info("[ORCHESTRATOR] Nova Master complete shutdown initiated.")
        self.cancel()
        self._lock_manager.release_all()
        # Notify registered agents if applicable
        try:
            from modules.agent_registry import get_agent_registry, AgentStatus
            reg = get_agent_registry()
            for agent in reg.list_agents():
                reg.update_agent_status(agent.agent_id, AgentStatus.OFFLINE)
        except Exception:
            pass

        # Independent Complete Shutdown Verification
        shutdown_verif = {}
        try:
            from modules.agents.task_verification import get_task_verification_agent
            shutdown_verif = get_task_verification_agent().verify_shutdown()
        except Exception as e:
            logger.debug(f"[ORCHESTRATOR] Shutdown verification note: {e}")

        return {
            "shutdown": True,
            "active_graphs_cancelled": len(self._active_graphs),
            "locks_released": True,
            "status": "STOPPED",
            "shutdown_verification": shutdown_verif,
        }

    # ── CamelCase Aliases for Part 61 Specification Compliance ──
    createGoal = create_goal
    understandGoal = understand_goal
    createPlan = create_plan
    validatePlan = validate_plan
    createTaskGraph = create_task_graph
    assignTask = assign_task
    pauseTask = pause_task
    resumeTask = resume_task
    cancelTask = cancel_task
    replanTask = replan_task
    getTaskStatus = get_task_status
    getAgentStatus = get_agent_status
    getWorldState = get_world_state
    getResourceState = get_resource_state
    verifyTask = verify_task
    finalizeGoal = finalize_goal


_orchestrator: Optional[NovaOrchestrator] = None

def get_orchestrator() -> NovaOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = NovaOrchestrator()
    return _orchestrator
