"""One bounded specialist assignment per graph invocation with explicit task states."""
from dataclasses import dataclass, replace
from enum import Enum
from threading import Event
from typing import Callable, List, TypedDict

from langchain.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from modules.agent_registry import AgentAssignmentPacket
from modules.execution.task_result import (
    build_handoff_metadata,
    checked_result,
    failure,
    normalize_specialist_result,
)


class WorkflowState(str, Enum):
    QUEUED = "QUEUED"
    PLANNING = "PLANNING"
    RUNNING = "RUNNING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    VERIFYING = "VERIFYING"
    RETRYING = "RETRYING"
    RECOVERING = "RECOVERING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TaskLifecycleState = WorkflowState
TASK_STATES = tuple(s.value for s in WorkflowState)

_NON_RETRYABLE_STATUSES = {
    "PAUSED", "CANCELLED", "TASK_CANCELLED", "REJECTED", "NEEDS_USER",
    "WAITING_FOR_USER", "PENDING_CONFIRMATION", "NEEDS_CLARIFICATION",
    "BLOCKED_BY_SECURITY", "AUTHORIZATION_REQUIRED", "DUPLICATE_DETECTED",
    "INVALID_PACKET", "UNSUPPORTED_CAPABILITY", "BLOCKED_BY_CAPABILITY",
}

_STATUS_TO_WORKFLOW = {
    "QUEUED": WorkflowState.QUEUED,
    "PENDING": WorkflowState.QUEUED,
    "READY": WorkflowState.QUEUED,
    "PLANNING": WorkflowState.PLANNING,
    "RUNNING": WorkflowState.RUNNING,
    "IN_PROGRESS": WorkflowState.RUNNING,
    "WAITING": WorkflowState.WAITING_FOR_USER,
    "WAITING_FOR_USER": WorkflowState.WAITING_FOR_USER,
    "WAITING_AUTHORIZATION": WorkflowState.WAITING_FOR_USER,
    "PENDING_CONFIRMATION": WorkflowState.WAITING_FOR_USER,
    "AUTHORIZATION_REQUIRED": WorkflowState.WAITING_FOR_USER,
    "NEEDS_USER": WorkflowState.WAITING_FOR_USER,
    "NEEDS_CLARIFICATION": WorkflowState.WAITING_FOR_USER,
    "PAUSED": WorkflowState.WAITING_FOR_USER,
    "BLOCKED": WorkflowState.WAITING_FOR_USER,
    "BLOCKED_BY_CONFLICT": WorkflowState.WAITING_FOR_USER,
    "BLOCKED_BY_DEADLOCK": WorkflowState.WAITING_FOR_USER,
    "BLOCKED_BY_CAPABILITY": WorkflowState.FAILED,
    "BLOCKED_BY_SECURITY": WorkflowState.FAILED,
    "VERIFYING": WorkflowState.VERIFYING,
    "RETRYING": WorkflowState.RETRYING,
    "RECOVERING": WorkflowState.RECOVERING,
    "REPLANNING": WorkflowState.RECOVERING,
    "SUCCESS": WorkflowState.COMPLETED,
    "SUCCEEDED": WorkflowState.COMPLETED,
    "COMPLETED": WorkflowState.COMPLETED,
    "SKIPPED": WorkflowState.COMPLETED,
    "FAILED": WorkflowState.FAILED,
    "VERIFIED_FAILURE": WorkflowState.FAILED,
    "INTERRUPTED": WorkflowState.FAILED,
    "TIMED_OUT": WorkflowState.FAILED,
    "REJECTED": WorkflowState.FAILED,
    "CANCELLED": WorkflowState.CANCELLED,
    "TASK_CANCELLED": WorkflowState.CANCELLED,
}


def map_task_status(status: str) -> WorkflowState:
    """Maps NovaOrchestrator / specialist statuses to canonical WorkflowState."""
    key = str(getattr(status, "value", status) or "QUEUED").upper().strip()
    return _STATUS_TO_WORKFLOW.get(key, WorkflowState.FAILED)


@dataclass(frozen=True)
class Assignment:
    agent_id: str
    packet: AgentAssignmentPacket
    adapter: Callable
    prepare: Callable | None = None
    stop: Event | None = None
    max_retries: int = 0
    recover: Callable | None = None
    verify: Callable | None = None


class State(TypedDict, total=False):
    task_id: str
    packet: AgentAssignmentPacket
    result: dict
    task_state: str
    state_history: List[str]
    attempts: int
    max_attempts: int


def _record_state(history: List[str] | None, target: WorkflowState) -> tuple[str, List[str]]:
    trail = list(history or [WorkflowState.QUEUED.value])
    if not trail or trail[-1] != target.value:
        trail.append(target.value)
    return target.value, trail


def prepare(state: State, runtime: Runtime[Assignment]):
    job = runtime.context
    task_state, history = _record_state(state.get("state_history"), WorkflowState.PLANNING)
    if job.stop is not None and job.stop.is_set():
        _, history = _record_state(history, WorkflowState.WAITING_FOR_USER)
        return {
            "result": failure(state["task_id"], "PAUSED", "Interaction closed"),
            "task_state": WorkflowState.WAITING_FOR_USER.value,
            "state_history": history,
        }
    packet = job.prepare(job.packet, job.agent_id) if job.prepare else job.packet
    rejection = (packet.context or {}).get("rejection_status")
    if rejection:
        mapped = map_task_status(rejection)
        _, history = _record_state(history, mapped)
        return {
            "result": failure(state["task_id"], rejection, packet.context.get("rejection_reason", rejection)),
            "task_state": mapped.value,
            "state_history": history,
        }
    if packet.task_id != state["task_id"]:
        _, history = _record_state(history, WorkflowState.FAILED)
        return {
            "result": failure(state["task_id"], "FAILED", "Assignment ID changed during preparation"),
            "task_state": WorkflowState.FAILED.value,
            "state_history": history,
        }
    if job.packet.dry_run and not packet.dry_run:
        packet = replace(packet, dry_run=True)
    return {
        "packet": packet,
        "task_state": task_state,
        "state_history": history,
        "attempts": state.get("attempts", 0),
        "max_attempts": max(1, 1 + max(0, int(job.max_retries))),
    }


def execute(state: State, runtime: Runtime[Assignment]):
    job = runtime.context
    attempt_num = int(state.get("attempts", 0)) + 1
    task_state, history = _record_state(state.get("state_history"), WorkflowState.RUNNING)
    packet = state["packet"]
    ctx = packet.context if isinstance(getattr(packet, "context", None), dict) else {}
    handoff = build_handoff_metadata(
        state["task_id"],
        original_request=ctx.get("original_request") or getattr(packet, "goal", ""),
        parent_step=ctx.get("parent_step") or getattr(packet, "goal_id", ""),
        session_id=ctx.get("session_id", ""),
        project_id=ctx.get("project_id", ""),
        browser_handle=ctx.get("browser_handle"),
        dependencies=getattr(packet, "dependencies", None),
        attempt=attempt_num,
    )

    @tool(job.agent_id)
    def specialist(task_id: str) -> dict:
        """Execute the prepared Nova assignment bound to this task ID."""
        if task_id != packet.task_id:
            raise ValueError("Unexpected task ID")
        if job.stop is not None and job.stop.is_set():
            return failure(task_id, "PAUSED", "Interaction closed", retryable=False, handoff=handoff)
        try:
            raw = job.adapter(packet)
        except Exception as exc:
            raw = exc
        return normalize_specialist_result(
            task_id,
            raw,
            agent_id=job.agent_id,
            source=f"agent_workflow:{job.agent_id}",
            attempt=attempt_num,
            handoff=handoff,
        )

    result = specialist.invoke({"task_id": state["task_id"]})
    task_state, history = _record_state(history, WorkflowState.VERIFYING)
    return {
        "result": result,
        "attempts": attempt_num,
        "task_state": task_state,
        "state_history": history,
    }


def verify(state: State, runtime: Runtime[Assignment]):
    job = runtime.context
    history = list(state.get("state_history") or [WorkflowState.QUEUED.value])
    result = checked_result(state["task_id"], state.get("result"))
    if result.get("success") and job.verify is not None:
        try:
            ver = job.verify(state["packet"], result)
            if isinstance(ver, dict):
                result = checked_result(state["task_id"], {**result, **ver})
            elif ver is False:
                result = checked_result(state["task_id"], {**result, "success": False, "error": "Verification rejected"})
        except Exception as exc:
            result = failure(state["task_id"], "FAILED", f"Verification error: {exc}")

    if result.get("success"):
        final_state, history = _record_state(history, WorkflowState.COMPLETED)
        return {"result": result, "task_state": final_state, "state_history": history}

    status_u = str(result.get("status", "")).upper()
    if (status_u in _NON_RETRYABLE_STATUSES or result.get("requires_user")
            or result.get("requires_confirmation")
            or (result.get("retryable") is False and job.recover is None)
            or (job.stop is not None and job.stop.is_set())):
        mapped = WorkflowState.WAITING_FOR_USER if (
            result.get("requires_user") or result.get("requires_confirmation")
        ) and status_u not in _NON_RETRYABLE_STATUSES else map_task_status(status_u or "FAILED")
        final_state, history = _record_state(history, mapped)
        return {"result": result, "task_state": final_state, "state_history": history}

    attempts = int(state.get("attempts", 1))
    max_attempts = int(state.get("max_attempts", max(1, 1 + max(0, int(job.max_retries)))))
    if attempts < max_attempts:
        rec_state, history = _record_state(history, WorkflowState.RECOVERING)
        return {"result": result, "task_state": rec_state, "state_history": history}

    fail_state, history = _record_state(history, map_task_status(status_u or "FAILED"))
    return {"result": result, "task_state": fail_state, "state_history": history}


def recover(state: State, runtime: Runtime[Assignment]):
    job = runtime.context
    history = list(state.get("state_history") or [])
    if job.stop is not None and job.stop.is_set():
        st, history = _record_state(history, WorkflowState.WAITING_FOR_USER)
        return {
            "result": failure(state["task_id"], "PAUSED", "Interaction closed"),
            "task_state": st,
            "state_history": history,
        }
    packet = state["packet"]
    if job.recover is not None:
        try:
            outcome = job.recover(packet, state.get("result") or {})
            if outcome is False or (isinstance(outcome, dict) and outcome.get("abort")):
                st, history = _record_state(history, WorkflowState.FAILED)
                return {"task_state": st, "state_history": history}
            if isinstance(outcome, AgentAssignmentPacket) and outcome.task_id == packet.task_id:
                packet = outcome
        except Exception as exc:
            st, history = _record_state(history, WorkflowState.FAILED)
            return {
                "result": failure(state["task_id"], "FAILED", f"Recovery error: {exc}"),
                "task_state": st,
                "state_history": history,
            }
    st, history = _record_state(history, WorkflowState.RETRYING)
    return {"packet": packet, "task_state": st, "state_history": history}


def _route_after_verify(state: State) -> str:
    return "recover" if state.get("task_state") == WorkflowState.RECOVERING.value else END


def _route_after_recover(state: State) -> str:
    if state.get("task_state") in (
        WorkflowState.FAILED.value,
        WorkflowState.WAITING_FOR_USER.value,
        WorkflowState.CANCELLED.value,
    ):
        return END
    return "execute"


builder = StateGraph(State, context_schema=Assignment)
builder.add_node("prepare", prepare)
builder.add_node("execute", execute)
builder.add_node("verify", verify)
builder.add_node("recover", recover)
builder.add_edge(START, "prepare")
builder.add_conditional_edges("prepare", lambda state: END if "result" in state else "execute")
builder.add_edge("execute", "verify")
builder.add_conditional_edges("verify", _route_after_verify)
builder.add_conditional_edges("recover", _route_after_recover)
workflow = builder.compile()


def run_assignment_with_state(
    agent_id,
    packet,
    adapter,
    *,
    prepare_packet=None,
    stop=None,
    max_retries: int = 0,
    recover_fn=None,
    verify_fn=None,
):
    """Executes one bounded assignment and returns the full final workflow State."""
    job = Assignment(
        agent_id=agent_id,
        packet=packet,
        adapter=adapter,
        prepare=prepare_packet,
        stop=stop,
        max_retries=max_retries,
        recover=recover_fn,
        verify=verify_fn,
    )
    init_state: State = {
        "task_id": packet.task_id,
        "task_state": WorkflowState.QUEUED.value,
        "state_history": [WorkflowState.QUEUED.value],
        "attempts": 0,
        "max_attempts": max(1, 1 + max(0, int(max_retries))),
    }
    # Desktop context and tool outputs stay out of hosted traces.
    with tracing_context(enabled=False):
        return workflow.invoke(init_state, context=job)


def run_assignment(
    agent_id,
    packet,
    adapter,
    *,
    prepare_packet=None,
    stop=None,
    max_retries: int = 0,
    recover_fn=None,
    verify_fn=None,
):
    final = run_assignment_with_state(
        agent_id,
        packet,
        adapter,
        prepare_packet=prepare_packet,
        stop=stop,
        max_retries=max_retries,
        recover_fn=recover_fn,
        verify_fn=verify_fn,
    )
    res = final["result"]
    if isinstance(res, dict):
        res = {
            **res,
            "task_state": final.get("task_state"),
            "lifecycle_state": final.get("task_state"),
            "state_history": final.get("state_history"),
        }
    return res
