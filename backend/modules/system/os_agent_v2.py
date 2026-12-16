"""
NOVA OS Agent v2 — Phase 4 — God-Level Specialist Worker
═══════════════════════════════════════════════════════════════════
Full production-grade OS/System Agent implementing:

  • 17-state task machine with illegal transition enforcement
  • Complete pipeline: RECEIVE → VALIDATE → UNDERSTAND → INSPECT →
    PLAN → CHECK_SAFETY → EXECUTE → OBSERVE → VERIFY → RECOVER →
    REPORT
  • Structured LLM planning (JSON plan, never raw shell)
  • Per-operation verification with evidence
  • Bounded recovery engine (max retries, no infinite loops)
  • Multitask support with resource conflict detection
  • Pause / Resume / Cancel lifecycle
  • Heartbeat for long-running tasks
  • Progress tracking derived from real task graph completion
  • Full Nova ↔ OS Agent IPC protocol
  • Audit trail via os_db
  • Model routing via existing brain.py providers
  • All process ownership via ProcessOwnershipRegistry

Nova remains the MASTER controller. OSAgentV2 is a specialist worker.
OSAgentV2 CANNOT override Nova orchestration authority.
OSAgentV2 NEVER reports success without verified evidence.
"""

from __future__ import annotations

import os
import json
import time
import uuid
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("nova.os_agent_v2")


# ─────────────────────────────────────────────────────────────────────
# Part 1 — Task State Machine
# ─────────────────────────────────────────────────────────────────────

class OSTaskState(str, Enum):
    RECEIVED               = "RECEIVED"
    VALIDATING             = "VALIDATING"
    UNDERSTANDING          = "UNDERSTANDING"
    INSPECTING             = "INSPECTING"
    PLANNING               = "PLANNING"
    WAITING_AUTHORIZATION  = "WAITING_AUTHORIZATION"
    EXECUTING              = "EXECUTING"
    OBSERVING              = "OBSERVING"
    VERIFYING              = "VERIFYING"
    RECOVERING             = "RECOVERING"
    REPLANNING             = "REPLANNING"
    PAUSED                 = "PAUSED"
    CANCELLED              = "CANCELLED"
    SUCCEEDED              = "SUCCEEDED"
    FAILED                 = "FAILED"
    TIMED_OUT              = "TIMED_OUT"
    BLOCKED                = "BLOCKED"


# Legal state transitions — only these are permitted
_LEGAL_TRANSITIONS: Dict[OSTaskState, Set[OSTaskState]] = {
    OSTaskState.RECEIVED:              {OSTaskState.VALIDATING, OSTaskState.CANCELLED},
    OSTaskState.VALIDATING:            {OSTaskState.UNDERSTANDING, OSTaskState.FAILED, OSTaskState.CANCELLED},
    OSTaskState.UNDERSTANDING:         {OSTaskState.INSPECTING, OSTaskState.FAILED, OSTaskState.CANCELLED},
    OSTaskState.INSPECTING:            {OSTaskState.PLANNING, OSTaskState.FAILED, OSTaskState.CANCELLED},
    OSTaskState.PLANNING:              {OSTaskState.WAITING_AUTHORIZATION, OSTaskState.EXECUTING,
                                        OSTaskState.FAILED, OSTaskState.CANCELLED},
    OSTaskState.WAITING_AUTHORIZATION: {OSTaskState.EXECUTING, OSTaskState.CANCELLED, OSTaskState.FAILED},
    OSTaskState.EXECUTING:             {OSTaskState.OBSERVING, OSTaskState.RECOVERING,
                                        OSTaskState.PAUSED, OSTaskState.CANCELLED,
                                        OSTaskState.TIMED_OUT, OSTaskState.FAILED},
    OSTaskState.OBSERVING:             {OSTaskState.VERIFYING, OSTaskState.RECOVERING,
                                        OSTaskState.CANCELLED},
    OSTaskState.VERIFYING:             {OSTaskState.SUCCEEDED, OSTaskState.EXECUTING, OSTaskState.RECOVERING,
                                        OSTaskState.FAILED, OSTaskState.CANCELLED},
    OSTaskState.RECOVERING:            {OSTaskState.REPLANNING, OSTaskState.EXECUTING, OSTaskState.BLOCKED,
                                        OSTaskState.FAILED, OSTaskState.CANCELLED},
    OSTaskState.REPLANNING:            {OSTaskState.PLANNING, OSTaskState.FAILED, OSTaskState.CANCELLED},
    OSTaskState.PAUSED:                {OSTaskState.EXECUTING, OSTaskState.CANCELLED},
    OSTaskState.CANCELLED:             set(),   # terminal
    OSTaskState.SUCCEEDED:             set(),   # terminal
    OSTaskState.FAILED:                set(),   # terminal
    OSTaskState.TIMED_OUT:             set(),   # terminal
    OSTaskState.BLOCKED:               {OSTaskState.EXECUTING, OSTaskState.FAILED, OSTaskState.CANCELLED},
}


# ─────────────────────────────────────────────────────────────────────
# Part 2 — Task Contract (Input)
# ─────────────────────────────────────────────────────────────────────

@dataclass
class OSTaskContract:
    """Structured input contract for every OS Agent task."""
    task_id: str = field(default_factory=lambda: f"os-{uuid.uuid4().hex[:8]}")
    parent_task_id: str = ""
    goal: str = ""
    subgoal: str = ""
    priority: int = 5                      # 1 (highest) – 10 (lowest)
    context: Dict[str, Any] = field(default_factory=dict)
    constraints: List[str] = field(default_factory=list)
    expected_result: str = ""
    verification_requirements: List[str] = field(default_factory=list)
    allowed_tools: List[str] = field(default_factory=list)   # empty = all
    prohibited_tools: List[str] = field(default_factory=list)
    timeout: int = 120                     # seconds for whole task
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {
        "max_retries": 3,
        "backoff_seconds": 2,
    })
    risk_level: str = "LOW_RISK"
    resource_scope: str = ""
    requesting_agent: str = "nova_orchestrator"
    request_timestamp: float = field(default_factory=time.time)
    dry_run: bool = False                  # plan-only mode, no execution

    def validate(self) -> Tuple[bool, str]:
        if not self.goal or not self.goal.strip():
            return False, "Goal is required"
        if self.timeout < 1 or self.timeout > 3600:
            return False, f"Timeout must be 1–3600 seconds, got {self.timeout}"
        if self.priority < 1 or self.priority > 10:
            return False, f"Priority must be 1–10, got {self.priority}"
        return True, ""


# ─────────────────────────────────────────────────────────────────────
# Part 3 — Task Result (Output)
# ─────────────────────────────────────────────────────────────────────

@dataclass
class OSTaskResult:
    """Structured output from every OS Agent task execution."""
    task_id: str = ""
    status: str = OSTaskState.RECEIVED
    progress: int = 0
    current_step: str = ""
    completed_steps: List[str] = field(default_factory=list)
    pending_steps: List[str] = field(default_factory=list)
    active_tool: str = ""
    observations: List[Dict[str, Any]] = field(default_factory=list)
    actions_taken: List[Dict[str, Any]] = field(default_factory=list)
    evidence: Dict[str, Any] = field(default_factory=dict)
    verification_status: str = "NOT_VERIFIED"
    error: str = ""
    recovery_actions: List[str] = field(default_factory=list)
    final_result: Any = None
    confidence: float = 0.0
    started_at: str = ""
    completed_at: str = ""
    # Internal — not exposed to Nova
    _state_history: List[Dict[str, Any]] = field(default_factory=list, repr=False)

    def to_nova_report(self) -> Dict[str, Any]:
        """Structured report for Nova Master — never exposes raw secrets."""
        return {
            "TASK":               self.task_id,
            "STATUS":             self.status,
            "PROGRESS":           f"{self.progress}%",
            "CURRENT_STEP":       self.current_step,
            "COMPLETED":          self.completed_steps,
            "PENDING":            self.pending_steps,
            "TOOLS":              list({a.get("tool") for a in self.actions_taken}),
            "ACTIONS":            self.actions_taken[-10:],     # last 10
            "OBSERVATIONS":       self.observations[-5:],       # last 5
            "EVIDENCE":           self.evidence,
            "VERIFICATION":       self.verification_status,
            "ERROR":              self.error,
            "RECOVERY":           self.recovery_actions,
            "CONFIDENCE":         self.confidence,
            "FINAL_RESULT":       self.final_result,
            "STARTED_AT":         self.started_at,
            "COMPLETED_AT":       self.completed_at,
        }


# ─────────────────────────────────────────────────────────────────────
# Part 4 — OS Task (internal runtime)
# ─────────────────────────────────────────────────────────────────────

class OSTask:
    """
    Runtime wrapper for an in-flight OS Agent task.
    Manages state transitions, heartbeat, and progress.
    """

    HEARTBEAT_INTERVAL = 15  # seconds

    def __init__(self, contract: OSTaskContract):
        self.contract = contract
        self.result = OSTaskResult(
            task_id=contract.task_id,
            started_at=_now(),
        )
        self._state = OSTaskState.RECEIVED
        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()   # not paused initially
        self._heartbeat_thread: Optional[threading.Thread] = None
        self._heartbeat_stop = threading.Event()
        self._on_progress: Optional[Callable] = None

    @property
    def state(self) -> OSTaskState:
        return self._state

    def transition(self, new_state: OSTaskState, reason: str = "") -> bool:
        """
        Attempt a state transition. Returns True if successful.
        Illegal transitions are rejected and logged.
        """
        with self._lock:
            if new_state == self._state:
                return True
            allowed = _LEGAL_TRANSITIONS.get(self._state, set())
            timed_out = new_state == OSTaskState.TIMED_OUT and bool(allowed)
            if new_state not in allowed and not timed_out:
                logger.error(
                    f"[OS_TASK] {self.contract.task_id}: "
                    f"ILLEGAL transition {self._state} → {new_state} "
                    f"(reason: {reason})"
                )
                return False
            old_state = self._state
            self._state = new_state
            self.result.status = new_state.value
            self.result._state_history.append({
                "from": old_state.value,
                "to": new_state.value,
                "ts": _now(),
                "reason": reason[:256],
            })
            logger.info(f"[OS_TASK] {self.contract.task_id}: {old_state} → {new_state}")
            return True

    def update_step(self, step: str, progress: int = -1):
        with self._lock:
            self.result.current_step = step
            if 0 <= progress <= 100:
                self.result.progress = progress
        self._broadcast_progress()

    def complete_step(self, step: str):
        with self._lock:
            self.result.completed_steps.append(step)
            if step in self.result.pending_steps:
                self.result.pending_steps.remove(step)

    def add_observation(self, observation: Dict[str, Any]):
        with self._lock:
            self.result.observations.append({**observation, "ts": _now()})

    def add_action(self, tool: str, action: str, success: bool,
                   evidence: Optional[Dict] = None):
        with self._lock:
            self.result.actions_taken.append({
                "tool": tool, "action": action,
                "success": success,
                "evidence": evidence or {},
                "ts": _now(),
            })
            self.result.active_tool = tool if not success else ""

    def set_evidence(self, key: str, value: Any):
        with self._lock:
            self.result.evidence[key] = value

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def cancel(self):
        self._cancel_event.set()
        self._pause_event.set()  # unblock if paused

    def pause(self):
        self._pause_event.clear()
        self.transition(OSTaskState.PAUSED, "User/Nova requested pause")

    def resume(self):
        self._pause_event.set()
        self.transition(OSTaskState.EXECUTING, "Resumed by Nova")

    def wait_if_paused(self, timeout: float = 300.0):
        """Block execution if task is paused. Returns when resumed or cancelled."""
        self._pause_event.wait(timeout=timeout)

    def check_timeout(self) -> bool:
        """Returns True if the task has exceeded its contract timeout."""
        elapsed = time.time() - self.contract.request_timestamp
        return elapsed > self.contract.timeout

    def start_heartbeat(self, on_heartbeat: Optional[Callable] = None):
        """Start periodic heartbeat emission."""
        self._heartbeat_stop.clear()
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            args=(on_heartbeat,),
            daemon=True,
            name=f"nova_os_heartbeat_{self.contract.task_id[:8]}",
        )
        self._heartbeat_thread.start()

    def stop_heartbeat(self):
        self._heartbeat_stop.set()

    def _heartbeat_loop(self, callback: Optional[Callable]):
        while not self._heartbeat_stop.wait(self.HEARTBEAT_INTERVAL):
            if self._state in (OSTaskState.SUCCEEDED, OSTaskState.FAILED,
                               OSTaskState.CANCELLED, OSTaskState.TIMED_OUT):
                break
            hb = {
                "type": "OS_AGENT_HEARTBEAT",
                "agent": "os_agent_v2",
                "task_id": self.contract.task_id,
                "state": self._state.value,
                "progress": self.result.progress,
                "current_step": self.result.current_step,
                "ts": _now(),
            }
            try:
                from modules.realtime_sync import nova_broadcast
                nova_broadcast("OS_AGENT_HEARTBEAT", hb)
            except Exception:
                pass
            if callback:
                try:
                    callback(hb)
                except Exception:
                    pass

    def _broadcast_progress(self):
        try:
            from modules.realtime_sync import nova_broadcast
            nova_broadcast("OS_AGENT_PROGRESS", {
                "task_id": self.contract.task_id,
                "state": self._state.value,
                "progress": self.result.progress,
                "current_step": self.result.current_step,
                "active_tool": self.result.active_tool,
                "ts": _now(),
            })
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────
# Part 5 — LLM Plan (structured output from brain)
# ─────────────────────────────────────────────────────────────────────

@dataclass
class OSTaskStep:
    step_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    description: str = ""
    tool: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    expected_result: str = ""
    verification: str = ""
    risk: str = "LOW_RISK"
    rollback: str = ""
    depends_on: List[str] = field(default_factory=list)


@dataclass
class OSPlan:
    goal: str = ""
    assumptions: List[str] = field(default_factory=list)
    required_observations: List[str] = field(default_factory=list)
    steps: List[OSTaskStep] = field(default_factory=list)
    max_risk: str = "LOW_RISK"
    requires_authorization: bool = False
    authorization_reason: str = ""

    @classmethod
    def from_dict(cls, data: Dict) -> "OSPlan":
        plan = cls(
            goal=data.get("goal", ""),
            assumptions=data.get("assumptions", []),
            required_observations=data.get("required_observations", []),
            max_risk=data.get("max_risk", "LOW_RISK"),
            requires_authorization=data.get("requires_authorization", False),
            authorization_reason=data.get("authorization_reason", ""),
        )
        for step_data in data.get("steps", []):
            plan.steps.append(OSTaskStep(
                description=step_data.get("description", ""),
                tool=step_data.get("tool", ""),
                params=step_data.get("params", {}),
                expected_result=step_data.get("expected_result", ""),
                verification=step_data.get("verification", ""),
                risk=step_data.get("risk", "LOW_RISK"),
                rollback=step_data.get("rollback", ""),
                depends_on=step_data.get("depends_on", []),
            ))
        return plan


# ─────────────────────────────────────────────────────────────────────
# Part 6 — Resource Lock Guard
# ─────────────────────────────────────────────────────────────────────

class OSResourceLock:
    """
    OS Agent resource locks — prevent conflicting concurrent operations.
    Registered names: FILE:<path>, SERVICE:<name>, PORT:<number>,
                      ENV_SYSTEM, ENV_USER, PROCESS:<name>
    """

    def __init__(self):
        self._locks: Dict[str, threading.Lock] = {}
        self._owners: Dict[str, str] = {}    # resource → task_id
        self._lock = threading.Lock()

    def acquire(self, resource: str, task_id: str, timeout: float = 10.0) -> bool:
        with self._lock:
            if resource not in self._locks:
                self._locks[resource] = threading.Lock()

        lock = self._locks[resource]
        acquired = lock.acquire(timeout=timeout)
        if acquired:
            with self._lock:
                self._owners[resource] = task_id
        else:
            owner = self._owners.get(resource, "unknown")
            logger.warning(
                f"[OS_LOCK] Task {task_id} could not acquire lock on "
                f"'{resource}' (held by {owner})"
            )
        return acquired

    def release(self, resource: str, task_id: str) -> bool:
        with self._lock:
            if self._owners.get(resource) != task_id:
                return False
            self._owners.pop(resource)
            self._locks[resource].release()
            return True

    def release_all(self, task_id: str) -> List[str]:
        released = []
        with self._lock:
            resources = [r for r, t in self._owners.items() if t == task_id]
        for resource in resources:
            if self.release(resource, task_id):
                released.append(resource)
        return released


_resource_lock = OSResourceLock()


def get_resource_lock() -> OSResourceLock:
    return _resource_lock


# ─────────────────────────────────────────────────────────────────────
# Part 7 — Planner (LLM-driven structured plan generation)
# ─────────────────────────────────────────────────────────────────────

_PLAN_SYSTEM_PROMPT = """You are the Nova OS Agent Planner.
Your job is to produce a STRUCTURED JSON EXECUTION PLAN for Windows OS tasks.
You NEVER generate raw shell commands directly. You produce a plan that will be
validated, risk-classified, and executed by specialist tools.

Available tools:
  cmd, powershell, filesystem, process_manager, service_manager,
  application_manager, environment_manager, network_diagnostics,
  port_manager, wsl_manager, system_diagnostics, installer, project_builder

Risk levels: SAFE, LOW_RISK, MEDIUM_RISK, HIGH_RISK, DESTRUCTIVE, PRIVILEGED

Return ONLY valid JSON:
{
  "goal": "...",
  "assumptions": ["..."],
  "required_observations": ["..."],
  "max_risk": "LOW_RISK",
  "requires_authorization": false,
  "authorization_reason": "",
  "steps": [
    {
      "description": "...",
      "tool": "...",
      "params": {"action": "...", "...": "..."},
      "expected_result": "...",
      "verification": "...",
      "risk": "SAFE",
      "rollback": "..."
    }
  ]
}
"""


def _generate_plan(
    goal: str,
    context: Dict[str, Any],
    snapshot_summary: str,
    task_id: str = "",
) -> Optional[OSPlan]:
    """Ask the LLM to produce a structured JSON plan. Never trust raw commands."""
    import re
    try:
        from modules.brain import get_brain
        brain = get_brain()
    except Exception as exc:
        logger.error(f"[OS_PLANNER] Brain unavailable: {exc}")
        return _fallback_plan(goal, context)

    user_prompt = f"""
OS Task Goal: {goal}

Context: {json.dumps(context, indent=2)[:1000]}

Current System State Summary:
{snapshot_summary[:800]}

Produce the JSON execution plan now.
"""
    try:
        response = brain.chat(
            [{"role": "user", "content": user_prompt}],
            system_prompt=_PLAN_SYSTEM_PROMPT
        )
        if not response:
            return _fallback_plan(goal, context)

        # Extract JSON from response
        json_match = re.search(r'\{[\s\S]+\}', response)
        if not json_match:
            return _fallback_plan(goal, context)

        data = json.loads(json_match.group())
        plan = OSPlan.from_dict(data)

        if not plan.steps:
            return _fallback_plan(goal, context)

        logger.info(f"[OS_PLANNER] Plan for task {task_id}: {len(plan.steps)} steps, "
                    f"max_risk={plan.max_risk}")
        return plan

    except json.JSONDecodeError as exc:
        logger.error(f"[OS_PLANNER] JSON parse failed: {exc}")
        return _fallback_plan(goal, context)
    except Exception as exc:
        logger.error(f"[OS_PLANNER] Plan generation failed: {exc}")
        return _fallback_plan(goal, context)


def _fallback_plan(goal: str, context: Optional[Dict[str, Any]] = None) -> OSPlan:
    """Deterministic plan when LLM is offline or unavailable. Uses structured context or diagnostics."""
    context = context or {}
    tool = str(context.get("tool", "")).lower()
    path = context.get("path") or context.get("target")

    steps = []
    if tool in ("create_folder", "create_directory") or (not tool and "create" in goal.lower() and ("folder" in goal.lower() or "directory" in goal.lower())):
        target_path = path or context.get("folder")
        if not target_path:
            import re
            m = re.search(r'(?:folder|dir|directory)\s+([^\s]+)', goal, re.IGNORECASE)
            if m:
                target_path = m.group(1).strip("'\"")
        if target_path:
            steps.append(
                OSTaskStep(
                    description=f"Create folder: {target_path}",
                    tool="filesystem",
                    params={"action": "create_dir", "path": str(target_path)},
                    expected_result="Folder created on disk",
                    verification=f"path {target_path} exists",
                    risk="LOW",
                )
            )
    elif tool in ("write_file", "create_file") or ("write" in goal.lower() and "file" in goal.lower()):
        target_path = path or context.get("file")
        content = context.get("content", "")
        if target_path:
            steps.append(
                OSTaskStep(
                    description=f"Write file: {target_path}",
                    tool="filesystem",
                    params={"action": "write_file", "path": str(target_path), "content": content},
                    expected_result="File created on disk",
                    verification=f"path {target_path} exists",
                    risk="LOW",
                )
            )
    elif tool in ("cmd", "run_command") or context.get("cmd") or context.get("command"):
        cmd = context.get("cmd") or context.get("command", "")
        if cmd:
            steps.append(
                OSTaskStep(
                    description=f"Run command: {cmd}",
                    tool="cmd",
                    params={"action": "execute", "command": cmd},
                    expected_result="Command executed with output",
                    verification="exit code 0",
                    risk="LOW",
                )
            )

    if not steps and (tool == "system_diagnostics" or
                      (not tool and "system health" in goal.lower())):
        steps.append(
            OSTaskStep(
                description="Inspect current OS state",
                tool="system_diagnostics",
                params={"action": "full_health"},
                expected_result="System health report",
                verification="output contains resource_usage",
                risk="SAFE",
            )
        )

    return OSPlan(
        goal=goal,
        assumptions=["Using deterministic plan based on task context and goal"],
        steps=steps,
    )


# ─────────────────────────────────────────────────────────────────────
# Part 8 — Verification Engine
# ─────────────────────────────────────────────────────────────────────

def _verify_step(
    step: OSTaskStep,
    tool_result: Any,
    task: "OSTask",
    snap_engine: Any,
) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Verify a completed step against its expected result.
    Returns (verified: bool, reason: str, evidence: dict).
    """
    evidence: Dict[str, Any] = {}
    if getattr(tool_result, "success", None) is not True:
        return False, getattr(tool_result, "error", "") or "Tool failed", {"tool_success": False}
    verification = step.verification.lower()
    if step.tool == "filesystem" and step.params.get("action") in ("create_dir", "mkdir", "create_folder"):
        path = step.params.get("path")
        ok = bool(path and os.path.isdir(path))
        return ok, "Directory verified" if ok else "Directory missing", {"path": path, "dir_exists": ok}

    # If no verification specified — use tool result as evidence
    if not verification:
        ok = getattr(tool_result, "success", True)
        evidence["tool_success"] = ok
        return ok, "Tool reported success" if ok else "Tool reported failure", evidence

    # File existence check
    if "exists" in verification and "dir_exists" not in verification:
        path_key = step.params.get("path") or step.params.get("dst")
        if path_key:
            from pathlib import Path
            exists = Path(path_key).exists()
            evidence["file_exists"] = exists
            evidence["path"] = path_key
            if exists:
                return True, f"Verified: {path_key} exists", evidence
            return False, f"Verification failed: {path_key} does not exist", evidence

    # Directory existence
    if "dir_exists" in verification:
        path_key = step.params.get("path")
        if path_key:
            from pathlib import Path
            exists = Path(path_key).is_dir()
            evidence["dir_exists"] = exists
            return exists, f"Dir {'exists' if exists else 'missing'}: {path_key}", evidence

    # Process running
    if "process_running" in verification or "process alive" in verification:
        name = step.params.get("name") or step.params.get("executable", "")
        running = snap_engine.is_process_running(name) if name else False
        evidence["process_running"] = running
        return running, f"Process {'running' if running else 'not running'}: {name}", evidence

    # Port listening
    if "port_listening" in verification or "listening port" in verification:
        port = step.params.get("port")
        if port:
            entry = snap_engine.is_port_listening(int(port))
            listening = entry is not None
            evidence["port_listening"] = listening
            evidence["port"] = port
            return listening, f"Port {port} {'listening' if listening else 'not listening'}", evidence

    # Command success (exit code)
    if "exit_code" in verification or "exit code" in verification or "command success" in verification:
        ec = getattr(tool_result, "exit_code", -1)
        ok = ec == 0
        evidence["exit_code"] = ec
        return ok, f"Command exit code: {ec}", evidence

    # Service status
    if "service" in verification:
        expected_status = "running" if "running" in verification else "stopped"
        svc_name = step.params.get("name", "")
        from modules.os_command_engine import get_powershell_engine
        ps = get_powershell_engine()
        if ps.available and svc_name:
            r = ps.run(f"(Get-Service '{svc_name}').Status", timeout=10)
            actual = r.stdout.strip().lower()
            ok = expected_status in actual
            evidence["service"] = svc_name
            evidence["status"] = actual
            return ok, f"Service {svc_name} status: {actual}", evidence

    # Default: trust tool result
    ok = getattr(tool_result, "success", True)
    evidence["tool_success"] = ok
    return ok, "Default verification: tool success", evidence


# ─────────────────────────────────────────────────────────────────────
# Part 9 — Recovery Engine
# ─────────────────────────────────────────────────────────────────────

_RISK_ORDER = ["SAFE", "LOW_RISK", "MEDIUM_RISK", "HIGH_RISK", "DESTRUCTIVE", "PRIVILEGED"]


def _classify_failure(error: str, tool_result: Any) -> str:
    """Classify what kind of failure occurred."""
    err_lower = error.lower()
    if "not found" in err_lower or "does not exist" in err_lower:
        return "NOT_FOUND"
    if "permission" in err_lower or "access denied" in err_lower:
        return "PERMISSION"
    if "timeout" in err_lower or "timed out" in err_lower:
        return "TIMEOUT"
    if "blocked" in err_lower or "risk" in err_lower:
        return "RISK_BLOCKED"
    if "unavailable" in err_lower or "not available" in err_lower:
        return "TOOL_UNAVAILABLE"
    if "network" in err_lower or "connect" in err_lower:
        return "NETWORK"
    return "UNKNOWN"


def _attempt_recovery(
    step: OSTaskStep,
    failure_type: str,
    attempt: int,
    task: "OSTask",
    registry: Any,
) -> Tuple[bool, str]:
    """
    Attempt recovery for a failed step.
    Returns (should_retry: bool, recovery_description: str).
    """
    # Only replay known idempotent operations. A timeout alone cannot
    # establish whether an arbitrary command already changed the machine.
    if failure_type in {"RISK_BLOCKED", "PERMISSION"}:
        return False, "Needs authorization"
    if step.tool != "filesystem" or step.params.get("action") not in {
            "create_dir", "create_folder", "mkdir", "read_file", "list_dir", "file_exists", "dir_exists"}:
        return False, "Cannot safely repeat this operation"
    if failure_type not in {"TIMEOUT", "NETWORK", "NOT_FOUND"}:
        return False, "No safe recovery identified"
    if attempt > task.contract.retry_policy.get("max_retries", 3):
        return False, f"Max retries ({attempt}) exhausted"

    backoff = task.contract.retry_policy.get("backoff_seconds", 2)
    if task._cancel_event.wait(min(backoff * attempt, task.contract.timeout)) or task.check_timeout():
        return False, "Task stopped during backoff"
    return True, f"Retry after {failure_type}"


# ─────────────────────────────────────────────────────────────────────
# Part 10 — OSAgentV2 — Main Agent
# ─────────────────────────────────────────────────────────────────────

class OSAgentV2:
    """
    God-Level Windows OS/System Specialist Agent.

    Nova sends OSTaskContract → OSAgentV2 executes → returns OSTaskResult.
    Nova remains master. This agent is a specialist worker.
    """

    AGENT_ID = "os_agent_v2"

    def __init__(self):
        self._active_tasks: Dict[str, OSTask] = {}
        self._tasks_lock = threading.Lock()
        self._registry = None    # lazy init
        self._snap_engine = None  # lazy init

    @property
    def registry(self):
        if self._registry is None:
            from modules.os_tool_registry import get_tool_registry
            self._registry = get_tool_registry()
        return self._registry

    @property
    def snap(self):
        if self._snap_engine is None:
            from modules.os_system_snapshot import get_snapshot_engine
            self._snap_engine = get_snapshot_engine()
        return self._snap_engine

    # ── Public API ────────────────────────────────────────────────────

    def execute_task(self, contract: OSTaskContract) -> OSTaskResult:
        """
        Main entry point. Execute a task synchronously.
        For async execution, use execute_task_async().
        """
        task = OSTask(contract)
        with self._tasks_lock:
            self._active_tasks[contract.task_id] = task

        task.start_heartbeat()

        try:
            result = self._run_pipeline(task)
        except Exception as exc:
            logger.error(f"[OS_AGENT_V2] Unhandled exception for task "
                         f"{contract.task_id}: {exc}", exc_info=True)
            task.transition(OSTaskState.FAILED, str(exc))
            task.result.error = str(exc)
            task.result.completed_at = _now()
            result = task.result
        finally:
            _resource_lock.release_all(contract.task_id)
            task.stop_heartbeat()
            with self._tasks_lock:
                self._active_tasks.pop(contract.task_id, None)

        # Early exits (authorization, timeouts and cancellation) must also
        # replace the initial RECEIVED row with the final status.
        try:
            import modules.os_db as db
            db.upsert_task(contract.task_id, contract.goal, task.state.value,
                           context=contract.context, risk_level=contract.risk_level,
                           result=result.to_nova_report(), error_summary=result.error,
                           confidence=result.confidence, progress=result.progress,
                           completed_at=result.completed_at)
        except Exception:
            logger.exception("Could not persist OS task %s", contract.task_id)
        # Emit final IPC message to Nova
        self._emit_to_nova(task)
        return result

    def execute_task_async(self, contract: OSTaskContract,
                           callback: Optional[Callable[[OSTaskResult], None]] = None
                           ) -> threading.Thread:
        """Execute task in background thread."""
        def _run():
            result = self.execute_task(contract)
            if callback:
                try:
                    callback(result)
                except Exception as exc:
                    logger.error(f"[OS_AGENT_V2] Callback error: {exc}")

        t = threading.Thread(
            target=_run,
            daemon=True,
            name=f"nova_os_agent_{contract.task_id[:8]}",
        )
        t.start()
        return t

    def cancel_task(self, task_id: str) -> bool:
        with self._tasks_lock:
            task = self._active_tasks.get(task_id)
        if not task:
            return False
        task.cancel()
        # Kill owned processes
        from modules.os_command_engine import get_process_registry
        killed = get_process_registry().kill_task_processes(task_id)
        # The worker releases its own locks after the active tool returns.
        logger.info(f"[OS_AGENT_V2] Cancelled task {task_id}, "
                    f"killed {len(killed)} processes")
        return True

    def pause_task(self, task_id: str) -> bool:
        with self._tasks_lock:
            task = self._active_tasks.get(task_id)
        if not task:
            return False
        task.pause()
        return True

    def resume_task(self, task_id: str) -> bool:
        with self._tasks_lock:
            task = self._active_tasks.get(task_id)
        if not task:
            return False
        task.resume()
        return True

    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._tasks_lock:
            task = self._active_tasks.get(task_id)
        if not task:
            # Check DB
            from modules.os_db import get_task
            return get_task(task_id)
        return task.result.to_nova_report()

    def list_active_tasks(self) -> List[Dict[str, Any]]:
        with self._tasks_lock:
            return [
                {
                    "task_id": t.contract.task_id,
                    "goal": t.contract.goal[:80],
                    "state": t.state.value,
                    "progress": t.result.progress,
                    "current_step": t.result.current_step,
                }
                for t in self._active_tasks.values()
            ]

    # ── Pipeline ──────────────────────────────────────────────────────

    def _run_pipeline(self, task: OSTask) -> OSTaskResult:
        """
        Main execution pipeline.
        Every stage checks: timeout | cancellation | pause.
        """
        contract = task.contract
        import modules.os_db as db

        # Persist to DB
        db.upsert_task(
            contract.task_id, contract.goal, "RECEIVED",
            parent_task_id=contract.parent_task_id,
            priority=contract.priority,
            risk_level=contract.risk_level,
            requesting_agent=contract.requesting_agent,
            context=contract.context,
            started_at=task.result.started_at,
        )

        # ── 1. VALIDATE ────────────────────────────────────────────
        if not task.transition(OSTaskState.VALIDATING, "Starting validation"):
            return task.result
        task.update_step("Validating task contract", progress=2)

        ok, reason = contract.validate()
        if not ok:
            task.result.error = reason
            task.transition(OSTaskState.FAILED, reason)
            task.result.completed_at = _now()
            db.upsert_task(contract.task_id, contract.goal, "FAILED",
                           error_summary=reason, completed_at=task.result.completed_at)
            db.audit("validate", contract.task_id, status="FAILED", detail=reason)
            return task.result

        if not self._check_lifecycle(task):
            return task.result

        # ── 2. UNDERSTAND ─────────────────────────────────────────
        task.transition(OSTaskState.UNDERSTANDING, "Parsing goal semantics")
        task.update_step("Understanding goal", progress=5)

        # ── 3. INSPECT CURRENT STATE ──────────────────────────────
        tool = str(contract.context.get("tool") or "").lower()
        target = contract.context.get("path") or contract.context.get("target") or contract.context.get("folder")
        direct_folder = tool in ("create_directory", "create_folder") and bool(target)
        direct_plan = _fallback_plan(contract.goal, contract.context) if (
            direct_folder
            or contract.context.get("command")
            or contract.context.get("cmd")
            or tool in ("write_file", "create_file", "cmd", "run_command", "system_diagnostics")
        ) else None
        if direct_folder:
            task.transition(OSTaskState.INSPECTING, "Checking folder target")
            task.update_step("Checking folder target", progress=10)
            task.add_observation({"type": "folder_target", "exists": os.path.isdir(target)})
        else:
            task.transition(OSTaskState.INSPECTING, "Taking system snapshot")
            task.update_step("Inspecting current system state", progress=10)

            snap_sections = ["os", "runtime_versions", "processes",
                             "environment", "developer_tools", "resource_usage"]
            # Add network section if goal mentions network
            goal_lower = contract.goal.lower()
            if any(k in goal_lower for k in ("network", "port", "server", "http", "url")):
                snap_sections.extend(["network", "ports"])
            if any(k in goal_lower for k in ("service", "svc")):
                snap_sections.append("services")
            if any(k in goal_lower for k in ("wsl", "linux", "kali")):
                snap_sections.append("virtualization")

            snapshot = self.snap.take_snapshot(snap_sections)
            snapshot_summary = self._summarize_snapshot(snapshot)
            task.add_observation({"type": "system_snapshot", "summary": snapshot_summary[:500]})

        if not self._check_lifecycle(task):
            return task.result

        # ── 4. PLAN ───────────────────────────────────────────────
        task.transition(OSTaskState.PLANNING, "Generating execution plan")
        task.update_step("Planning folder creation" if direct_folder else "Generating structured plan", progress=15)
        if direct_plan and direct_plan.steps:
            plan = direct_plan
        else:
            plan = _generate_plan(contract.subgoal or contract.goal, contract.context,
                                  snapshot_summary, task_id=contract.task_id)
        if not self._check_lifecycle(task):
            return task.result

        if not plan or not plan.steps:
            task.result.error = "Plan generation failed — no steps produced"
            task.transition(OSTaskState.FAILED, task.result.error)
            task.result.completed_at = _now()
            return task.result

        task.result.pending_steps = [s.description for s in plan.steps]
        task.add_observation({
            "type": "plan_created",
            "step_count": len(plan.steps),
            "max_risk": plan.max_risk,
            "requires_authorization": plan.requires_authorization,
        })

        # ── 5. CHECK SAFETY ───────────────────────────────────────
        task.update_step("Classifying risk", progress=18)
        if not contract.dry_run and (plan.requires_authorization or any(
                str(risk).upper() in {"HIGH", "HIGH_RISK", "CRITICAL", "CRITICAL_RISK", "DESTRUCTIVE", "PRIVILEGED"}
                for risk in (contract.risk_level, plan.max_risk, *(s.risk for s in plan.steps)))):
            task.transition(OSTaskState.WAITING_AUTHORIZATION,
                            plan.authorization_reason)
            task.result.error = (
                f"AUTHORIZATION_REQUIRED: {plan.authorization_reason}\n"
                f"Risk level: {plan.max_risk}\n"
                "Nova: please confirm to proceed."
            )
            # Resuming a paused task is not a grant of authorization.
            task.result.completed_at = _now()
            return task.result

        # Dry-run mode — report plan only, no execution
        if contract.dry_run:
            task.result.final_result = {
                "dry_run": True,
                "plan": {
                    "goal": plan.goal,
                    "steps": [
                        {"description": s.description, "tool": s.tool,
                         "risk": s.risk, "params": s.params}
                        for s in plan.steps
                    ],
                    "max_risk": plan.max_risk,
                    "requires_authorization": plan.requires_authorization,
                }
            }
            task.result.verification_status = "DRY_RUN"
            task.result.confidence = 0.5
            task.result.completed_at = _now()
            task.result.progress = 100
            # PLANNING → EXECUTING → SUCCEEDED (both are legal transitions)
            task.transition(OSTaskState.EXECUTING, "Dry-run: no actual execution")
            task.transition(OSTaskState.OBSERVING, "Dry-run: plan observation")
            task.transition(OSTaskState.VERIFYING, "Dry-run: plan verification")
            task.transition(OSTaskState.SUCCEEDED, "Dry-run complete")
            return task.result


        # ── 6. EXECUTE STEPS ──────────────────────────────────────
        if not task.transition(OSTaskState.EXECUTING, "Executing plan steps"):
            return task.result

        total_steps = len(plan.steps)

        for idx, step in enumerate(plan.steps):
            if not self._check_lifecycle(task):
                return task.result

            while not task._pause_event.wait(0.2):
                if not self._check_lifecycle(task):
                    return task.result
            if not self._check_lifecycle(task):
                return task.result

            step_progress = 20 + int((idx / total_steps) * 60)
            task.update_step(step.description, progress=step_progress)

            # Register step in DB
            db.insert_step(
                step.step_id, contract.task_id, idx,
                step.tool, step.description,
                risk_level=step.risk,
            )

            # Validate tool is allowed
            if contract.allowed_tools and step.tool not in contract.allowed_tools:
                logger.warning(f"[OS_AGENT_V2] Tool '{step.tool}' not in allowed_tools")
                db.update_step(step.step_id, "SKIPPED")
                task.result.error = f"Tool not allowed: {step.tool}"
                break
            if step.tool in contract.prohibited_tools:
                logger.warning(f"[OS_AGENT_V2] Tool '{step.tool}' is prohibited")
                db.update_step(step.step_id, "BLOCKED")
                task.result.error = f"Tool prohibited: {step.tool}"
                break

            # Resource lock
            resource_key = self._get_resource_key(step)
            if resource_key:
                remaining = contract.timeout - (time.time() - contract.request_timestamp)
                acquired = _resource_lock.acquire(resource_key, contract.task_id, timeout=max(0, min(10, remaining)))
                if not self._check_lifecycle(task):
                    return task.result
                if not acquired:
                    task.result.error = f"Resource conflict: {resource_key}"
                    task.add_observation({"type": "resource_conflict", "resource": resource_key})
                    db.update_step(step.step_id, "BLOCKED")
                    break

            # Add task_id to params for process ownership
            step.params["task_id"] = contract.task_id

            # ── Execute the step ──────────────────────────────────
            step_start = time.time()
            db.update_step(step.step_id, "RUNNING", started_at=_now())
            tool_result = self.registry.execute(step.tool, step.params)
            step_dur_ms = int((time.time() - step_start) * 1000)

            task.add_action(step.tool, step.params.get("action", "run"),
                            tool_result.success, tool_result.evidence)

            # ── Observe ───────────────────────────────────────────
            task.transition(OSTaskState.OBSERVING, f"Observing result of: {step.description}")
            task.add_observation({
                "step": step.description,
                "tool": step.tool,
                "success": tool_result.success,
                "error": tool_result.error[:200] if tool_result.error else "",
                "exit_code": tool_result.exit_code,
            })

            # ── Verify ────────────────────────────────────────────
            task.transition(OSTaskState.VERIFYING, f"Verifying: {step.description}")
            verified, verify_reason, verify_evidence = _verify_step(
                step, tool_result, task, self.snap
            )

            task.set_evidence(f"step_{idx}_{step.tool}", verify_evidence)

            db.update_step(
                step.step_id,
                "SUCCEEDED" if verified else "FAILED",
                exit_code=tool_result.exit_code,
                duration_ms=step_dur_ms,
                stdout_summary=tool_result.stdout[:256],
                stderr_summary=tool_result.stderr[:128] if tool_result.stderr else "",
                evidence=verify_evidence,
            )
            db.audit(
                step.description, contract.task_id,
                tool=step.tool, risk=step.risk,
                status="SUCCEEDED" if verified else "FAILED",
                duration_ms=step_dur_ms,
                verified=verified,
                detail=verify_reason,
            )
            db.record_tool_use(step.tool, verified, step_dur_ms)

            if verified:
                task.complete_step(step.description)
            else:
                # ── Recovery ──────────────────────────────────────
                task.transition(OSTaskState.RECOVERING,
                                f"Recovery for: {step.description}")
                failure_type = _classify_failure(
                    tool_result.error or verify_reason, tool_result
                )
                max_retries = max(0, min(3, int(contract.retry_policy.get("max_retries", 3))))

                retry_succeeded = False
                for retry_attempt in range(1, max_retries + 1):
                    if not self._check_lifecycle(task):
                        return task.result
                    should_retry, recovery_desc = _attempt_recovery(
                        step, failure_type, retry_attempt, task, self.registry
                    )
                    task.result.recovery_actions.append(
                        f"[Step {idx}] Attempt {retry_attempt}: {recovery_desc}"
                    )
                    db.record_recovery(
                        contract.task_id, failure_type, verify_reason,
                        recovery_desc, "RETRYING" if should_retry else "STOPPED", retry_attempt
                    )

                    if not self._check_lifecycle(task):
                        return task.result
                    if not should_retry:
                        # Escalate to Nova if needed
                        if failure_type in ("RISK_BLOCKED", "PERMISSION"):
                            task.transition(OSTaskState.BLOCKED,
                                            f"Escalating to Nova: {failure_type}")
                            task.result.error = (
                                f"ESCALATION_REQUIRED: {failure_type}\n"
                                f"Step: {step.description}\n"
                                f"Reason: {verify_reason}"
                            )
                            task.result.completed_at = _now()
                            return task.result
                        break

                    # Retry the step
                    task.transition(OSTaskState.EXECUTING,
                                    f"Retry attempt {retry_attempt}")
                    step.params["task_id"] = contract.task_id
                    retry_result = self.registry.execute(step.tool, step.params)
                    task.add_action(step.tool, step.params.get("action", "run"),
                                    retry_result.success, retry_result.evidence)
                    task.transition(OSTaskState.OBSERVING, "Observing retry")
                    task.transition(OSTaskState.VERIFYING, "Verifying retry")
                    retry_verified, retry_reason, retry_evidence = _verify_step(
                        step, retry_result, task, self.snap
                    )
                    db.update_step(step.step_id, "SUCCEEDED" if retry_verified else "FAILED",
                                   evidence=retry_evidence, exit_code=retry_result.exit_code)
                    if not retry_verified:
                        task.transition(OSTaskState.RECOVERING, retry_reason)
                        verify_reason = retry_reason
                        failure_type = _classify_failure(retry_result.error or retry_reason, retry_result)
                    if retry_verified:
                        retry_succeeded = True
                        task.complete_step(step.description)
                        task.set_evidence(f"step_{idx}_retry", retry_evidence)
                        db.record_recovery(
                            contract.task_id, failure_type, verify_reason,
                            recovery_desc, "SUCCEEDED", retry_attempt
                        )
                        break

                if not retry_succeeded and not task.is_cancelled:
                    task.result.error = verify_reason or "Step failed verification"
                    # The OS plan is sequential. Leave later work pending
                    # instead of running against a failed prerequisite.
                    break

            if resource_key:
                _resource_lock.release(resource_key, contract.task_id)

            # Transition back to EXECUTING for next step
            if idx < total_steps - 1 and task.state not in (OSTaskState.BLOCKED, OSTaskState.CANCELLED,
                                   OSTaskState.FAILED, OSTaskState.TIMED_OUT):
                task.transition(OSTaskState.EXECUTING, "Next step")

        # ── 7. FINAL VERIFICATION ─────────────────────────────────
        if not task.is_cancelled:
            task.update_step("Final verification", progress=90)

            final_verified = total_steps > 0 and not task.result.pending_steps
            confidence = len(task.result.completed_steps) / max(total_steps, 1)

            task.result.confidence = round(confidence, 2)
            task.result.verification_status = "VERIFIED" if final_verified else "PARTIAL"

            # Final summary evidence
            task.result.evidence["summary"] = {
                "total_steps": total_steps,
                "completed_steps": len(task.result.completed_steps),
                "failed_steps": total_steps - len(task.result.completed_steps),
                "confidence": task.result.confidence,
            }

            final_state = OSTaskState.SUCCEEDED if final_verified else OSTaskState.FAILED
            if not final_verified and not task.result.error:
                task.result.error = "Unverified steps: " + ", ".join(task.result.pending_steps)
            task.result.final_result = task.result.evidence
            task.result.progress = 100
            task.result.completed_at = _now()
            task.result.current_step = "Completed" if final_verified else "Incomplete"

            task.transition(final_state, f"Confidence: {confidence:.0%}")
        else:
            task.transition(OSTaskState.CANCELLED, "Task was cancelled")
            task.result.completed_at = _now()

        return task.result

    # ── Helpers ───────────────────────────────────────────────────────

    def _check_lifecycle(self, task: OSTask) -> bool:
        """Returns False if task should abort (cancelled or timed out)."""
        if task.is_cancelled:
            task.transition(OSTaskState.CANCELLED, "Cancelled")
            task.result.completed_at = _now()
            return False
        if task.check_timeout():
            task.transition(OSTaskState.TIMED_OUT,
                            f"Exceeded {task.contract.timeout}s timeout")
            task.result.error = "Task timed out"
            task.result.completed_at = _now()
            return False
        return True

    def _summarize_snapshot(self, snapshot) -> str:
        """Create a concise text summary of the OS snapshot for LLM context."""
        lines = []
        if snapshot.os and snapshot.os.value:
            os_info = snapshot.os.value
            lines.append(f"OS: {os_info.get('caption', os_info.get('platform', ''))} "
                         f"{os_info.get('release', '')}")
        if snapshot.runtime_versions and snapshot.runtime_versions.value:
            rv = snapshot.runtime_versions.value
            installed = [f"{k}={v}" for k, v in rv.items() if v]
            if installed:
                lines.append("Runtimes: " + ", ".join(installed[:8]))
        if snapshot.resource_usage and snapshot.resource_usage.value:
            ru = snapshot.resource_usage.value
            lines.append(f"Resources: CPU={ru.get('cpu_pct', '?')}% "
                         f"RAM={ru.get('ram_pct', '?')}%")
        if snapshot.developer_tools and snapshot.developer_tools.value:
            dt = snapshot.developer_tools.value
            available = [k for k, v in dt.items() if v]
            lines.append("Dev tools: " + ", ".join(available))
        return "\n".join(lines) or "OS snapshot unavailable"

    def _get_resource_key(self, step: OSTaskStep) -> Optional[str]:
        """Determine resource lock key for a step (if any)."""
        params = step.params
        path = params.get("path") or params.get("dst")
        if path and step.tool == "filesystem":
            action = params.get("action", "")
            if action in ("create_dir", "create_folder", "mkdir", "create_file",
                          "write_file", "delete_file", "move_file",
                          "rename_file", "append_file"):
                return f"FILE:{os.path.normcase(os.path.abspath(path))}"
        if step.tool == "service_manager" and params.get("action") in ("start", "stop", "restart"):
            return f"SERVICE:{params.get('name', '')}"
        if step.tool == "environment_manager" and params.get("scope") == "SYSTEM":
            return "ENV_SYSTEM"
        if step.tool == "environment_manager" and params.get("scope") == "USER":
            return "ENV_USER"
        return None

    def _emit_to_nova(self, task: OSTask):
        """Send final IPC message to Nova Master."""
        try:
            from modules.realtime_sync import nova_broadcast
            nova_broadcast("OS_AGENT_COMPLETED", {
                "agent_id": self.AGENT_ID,
                "task_id": task.contract.task_id,
                "status": task.state.value,
                "confidence": task.result.confidence,
                "progress": task.result.progress,
                "verification_status": task.result.verification_status,
                "ts": _now(),
            })
        except Exception:
            pass

    def health(self) -> Dict[str, Any]:
        """Agent health / diagnostics."""
        from modules.os_tool_registry import get_tool_registry
        tools = get_tool_registry().list_tools()
        available = [t for t in tools if t["available"]]
        with self._tasks_lock:
            active = len(self._active_tasks)
        return {
            "agent": self.AGENT_ID,
            "status": "RUNNING",
            "active_tasks": active,
            "available_tools": len(available),
            "total_tools": len(tools),
            "tool_availability": {t["name"]: t["available"] for t in tools},
        }

    def self_test(self) -> Dict[str, Any]:
        """
        Non-destructive self-test. Verifies core capabilities.
        Returns structured report.
        """
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        results = {}
        tests = [
            # (test_name, tool, params)
            ("cmd_available", "cmd", {"command": "echo nova_selftest_ok"}),
            ("powershell_available", "powershell", {"command": "echo nova_ps_ok"}),
            ("filesystem_list", "filesystem", {"action": "dir_exists",
                                               "path": os.path.expanduser("~")}),
            ("process_list", "process_manager", {"action": "list"}),
            ("network_connectivity", "network_diagnostics", {"action": "check_connectivity"}),
            ("port_check", "port_manager", {"action": "is_available", "port": 19999}),
            ("system_health", "system_diagnostics", {"action": "resource_usage"}),
            ("env_read", "environment_manager",
             {"action": "get", "key": "USERNAME"}),
        ]
        for name, tool, params in tests:
            try:
                result = registry.execute(tool, params)
                results[name] = {
                    "pass": result.success,
                    "tool": tool,
                    "error": result.error if not result.success else "",
                }
            except Exception as exc:
                results[name] = {"pass": False, "tool": tool, "error": str(exc)}

        passed = sum(1 for r in results.values() if r["pass"])
        return {
            "total": len(tests),
            "passed": passed,
            "failed": len(tests) - passed,
            "results": results,
        }


# ─────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ─────────────────────────────────────────────────────────────────────
# Singleton
# ─────────────────────────────────────────────────────────────────────

_agent: Optional[OSAgentV2] = None
_agent_lock = threading.Lock()


def get_os_agent_v2() -> OSAgentV2:
    global _agent
    with _agent_lock:
        if _agent is None:
            _agent = OSAgentV2()
    return _agent
