"""Compatibility facade over Nova's existing Master, not a second executor.

Preview cycles never complete goals or learn. Real cycles consume Master events.
"""
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List


@dataclass
class CognitiveCycleResult:
    cycle_id: str
    user_input: str
    perceived_input: str
    disambiguated_intent: Dict[str, Any]
    world_model_state: Dict[str, Any]
    reconciliation: Dict[str, Any]
    arbitrated_goal: Dict[str, Any]
    plan_dag: Dict[str, Any]
    critical_path: List[str]
    safe_batches: List[List[str]]
    executed_steps: List[Dict[str, Any]] = field(default_factory=list)
    verifications: List[Dict[str, Any]] = field(default_factory=list)
    diagnostics: List[Dict[str, Any]] = field(default_factory=list)
    recoveries: List[Dict[str, Any]] = field(default_factory=list)
    learned_strategies: List[Dict[str, Any]] = field(default_factory=list)
    resumed_goals: List[Dict[str, Any]] = field(default_factory=list)
    success: bool = False
    final_message: str = "Execution has not been verified."
    duration_seconds: float = 0.0

    def to_dict(self):
        return asdict(self)


class CognitiveOperatingLoop:
    def run_cycle(self, user_message: str, session_id: str = "default",
                  execute_simulation: bool = True) -> CognitiveCycleResult:
        from modules.nova_world_state import get_world_state
        started = time.monotonic()
        result = CognitiveCycleResult(
            cycle_id=f"cog_{uuid.uuid4().hex[:8]}", user_input=user_message,
            perceived_input=user_message.strip(), disambiguated_intent={},
            world_model_state=get_world_state().snapshot().to_dict(),
            reconciliation={}, arbitrated_goal={}, plan_dag={},
            critical_path=[], safe_batches=[],
        )
        if execute_simulation:
            result.diagnostics.append({"status": "PREVIEW_ONLY", "executed": False})
            result.final_message = "Preview only: no task was executed or verified."
        else:
            from modules.nova_master_planner import get_master_planner
            for event in get_master_planner().run(user_message, session_id=session_id):
                kind = event.get("event")
                if kind == "GOAL_UNDERSTOOD":
                    result.arbitrated_goal = event.get("goal", {})
                elif kind == "PLAN_CREATED":
                    for task in event.get("tasks", []):
                        result.plan_dag[task.get("task_id", task.get("id", ""))] = task
                elif kind == "TASK_RESULT":
                    result.executed_steps.append(event)
                elif kind == "GOAL_VERIFICATION":
                    result.verifications.append(event.get("verification", {}))
                elif kind == "COMPLETION_CERTIFICATE":
                    cert = event.get("certificate", {})
                    result.success = cert.get("final_verification_status") == "VERIFIED_SUCCESS" and bool(cert.get("evidence"))
                    result.verifications.append(cert)
                elif event.get("type") in ("security_blocked", "clarification_needed", "error"):
                    result.diagnostics.append(event)
                    result.success = False
                if event.get("type") == "sentence":
                    result.final_message = event.get("text", result.final_message)
            if not result.success:
                result.final_message = "Execution was not fully verified. See diagnostics and verification evidence."
        result.duration_seconds = round(time.monotonic() - started, 3)
        return result


_cognitive_loop = CognitiveOperatingLoop()


def get_cognitive_loop():
    return _cognitive_loop
