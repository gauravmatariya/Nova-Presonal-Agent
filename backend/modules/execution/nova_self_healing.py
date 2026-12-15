"""
NOVA Self-Healing Engine & 17-Type Failure Taxonomy — Cognitive OS 5.0
═══════════════════════════════════════════════════════════════════════
Implements the 5.0 self-healing loop:
  DETECT -> CLASSIFY -> DIAGNOSE -> TRY_SAFE_RECOVERY -> OBSERVE -> VERIFY -> REPLAN -> CONTINUE

Features:
  1. 17-Type Failure Taxonomy (Spec Section 13):
     INTENT_FAILURE, TARGET_FAILURE, CONTEXT_FAILURE, MEMORY_FAILURE,
     AGENT_FAILURE, TOOL_FAILURE, PERMISSION_FAILURE, UI_FAILURE,
     NETWORK_FAILURE, AUTH_FAILURE, FILE_CONFLICT, RESOURCE_CONFLICT,
     TIMEOUT, STALE_STATE, VERIFICATION_FAILURE, MODEL_FAILURE, UNKNOWN_FAILURE.
  2. Loop Detection (Spec Section 14):
     Detects repeated actions, repeated agents, repeated tools, repeated failures,
     repeated target reopenings, and repeated recovery attempts.
  3. Safe Recovery Formulator:
     Selects targeted recovery strategies based on failure classification.
  4. Autonomous Execution Budget (Spec Section 56):
     Enforces maxRetries, maxRecovery, timeout, and prevents runaway operations.
"""

import time
import logging
from typing import Optional, Dict, List, Any, Tuple
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger("nova.self_healing")


class FailureType(str, Enum):
    """Exact 17 failure types as defined in Nova 5.0 specification Section 13."""
    INTENT_FAILURE = "INTENT_FAILURE"
    TARGET_FAILURE = "TARGET_FAILURE"
    CONTEXT_FAILURE = "CONTEXT_FAILURE"
    MEMORY_FAILURE = "MEMORY_FAILURE"
    AGENT_FAILURE = "AGENT_FAILURE"
    TOOL_FAILURE = "TOOL_FAILURE"
    PERMISSION_FAILURE = "PERMISSION_FAILURE"
    UI_FAILURE = "UI_FAILURE"
    NETWORK_FAILURE = "NETWORK_FAILURE"
    AUTH_FAILURE = "AUTH_FAILURE"
    FILE_CONFLICT = "FILE_CONFLICT"
    RESOURCE_CONFLICT = "RESOURCE_CONFLICT"
    TIMEOUT = "TIMEOUT"
    STALE_STATE = "STALE_STATE"
    VERIFICATION_FAILURE = "VERIFICATION_FAILURE"
    MODEL_FAILURE = "MODEL_FAILURE"
    UNKNOWN_FAILURE = "UNKNOWN_FAILURE"


@dataclass
class FailureDiagnostic:
    """Detailed forensic diagnostic of a failure."""
    failure_type: FailureType
    root_cause: str
    error_message: str
    affected_target: Optional[str] = None
    affected_tool: Optional[str] = None
    affected_agent: Optional[str] = None
    attempt_count: int = 1
    recovery_strategy: Optional[str] = None
    recovery_parameters: Dict[str, Any] = field(default_factory=dict)
    can_auto_recover: bool = True
    requires_user_clarification: bool = False
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "failure_type": self.failure_type.value,
            "root_cause": self.root_cause,
            "error_message": self.error_message,
            "affected_target": self.affected_target,
            "affected_tool": self.affected_tool,
            "affected_agent": self.affected_agent,
            "attempt_count": self.attempt_count,
            "recovery_strategy": self.recovery_strategy,
            "recovery_parameters": self.recovery_parameters,
            "can_auto_recover": self.can_auto_recover,
            "requires_user_clarification": self.requires_user_clarification,
            "timestamp": self.timestamp,
        }


@dataclass
class AutonomousBudget:
    """Execution budget limits per task (Spec Section 56)."""
    max_retries: int = 3
    max_recoveries: int = 3
    timeout_seconds: float = 60.0
    current_retries: int = 0
    current_recoveries: int = 0
    start_time: float = field(default_factory=time.time)

    def is_exhausted(self) -> Tuple[bool, Optional[str]]:
        if self.current_retries >= self.max_retries:
            return True, f"Max retries ({self.max_retries}) exceeded"
        if self.current_recoveries >= self.max_recoveries:
            return True, f"Max recoveries ({self.max_recoveries}) exceeded"
        elapsed = time.time() - self.start_time
        if elapsed > self.timeout_seconds:
            return True, f"Execution timeout ({elapsed:.1f}s > {self.timeout_seconds}s) exceeded"
        return False, None


class LoopDetector:
    """
    Detects repeated actions, tools, agents, targets, and failures to prevent infinite loops (Spec Section 14).
    """

    def __init__(self, loop_threshold: int = 3):
        self.loop_threshold = loop_threshold
        self._history: List[Dict[str, Any]] = []

    def record_action(
        self,
        action: str,
        tool: Optional[str] = None,
        agent: Optional[str] = None,
        target: Optional[str] = None,
        failure_type: Optional[FailureType] = None,
        recovery_type: Optional[str] = None,
    ) -> None:
        entry = {
            "action": action,
            "tool": tool or "",
            "agent": agent or "",
            "target": target or "",
            "failure_type": failure_type.value if failure_type else None,
            "recovery_type": recovery_type or "",
            "timestamp": time.time(),
        }
        self._history.append(entry)
        if len(self._history) > 50:
            self._history.pop(0)

    def detect_loop(self) -> Tuple[bool, Optional[str]]:
        """
        Evaluates history for repetition patterns.
        Returns (is_loop, reason).
        """
        if len(self._history) < self.loop_threshold:
            return False, None

        recent = self._history[-self.loop_threshold:]

        # 1. Same action repeated
        actions = [e["action"] for e in recent]
        if len(set(actions)) == 1 and actions[0]:
            return True, f"Loop detected: action '{actions[0]}' repeated {self.loop_threshold} times consecutively"

        # 2. Same tool repeated with failure
        failed_recent = [e for e in recent if e.get("failure_type")]
        if len(failed_recent) >= self.loop_threshold:
            tools = [e["tool"] for e in failed_recent]
            if len(set(tools)) == 1 and tools[0]:
                return True, f"Loop detected: tool '{tools[0]}' failed {self.loop_threshold} times consecutively"

            # 3. Same failure type repeated
            failures = [e["failure_type"] for e in failed_recent]
            if len(set(failures)) == 1 and failures[0]:
                return True, f"Loop detected: failure type '{failures[0]}' repeated {self.loop_threshold} times"

            # 4. Same target re-queried repeatedly with failure
            targets = [e["target"] for e in failed_recent if e.get("target")]
            if len(targets) >= self.loop_threshold and len(set(targets)) == 1:
                return True, f"Loop detected: target '{targets[0]}' failed {self.loop_threshold} times"

        # 5. Same recovery attempted repeatedly
        recoveries = [e["recovery_type"] for e in recent if e.get("recovery_type")]
        if len(recoveries) >= 2 and len(set(recoveries)) == 1:
            return True, f"Loop detected: recovery '{recoveries[0]}' attempted repeatedly without progress"

        return False, None

    def reset(self) -> None:
        self._history.clear()


class SelfHealingEngine:
    """
    Orchestrates the DETECT -> CLASSIFY -> DIAGNOSE -> TRY_SAFE_RECOVERY -> OBSERVE -> VERIFY loop.
    """

    def __init__(self):
        self.loop_detector = LoopDetector(loop_threshold=3)
        self._diagnostics_history: List[FailureDiagnostic] = []

    def classify_failure(
        self,
        error_message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> FailureType:
        """
        Classifies raw errors into the 17 standard failure taxonomy types.
        """
        msg = (error_message or "").lower()
        ctx = context or {}

        # 1. Permission / Elevation
        if any(w in msg for w in ["access denied", "permission denied", "administrator", "elevation", "eacces", "eperm"]):
            return FailureType.PERMISSION_FAILURE

        # 2. Stale State / Coordinates
        if any(w in msg for w in ["stale", "element is not attached", "detached", "window closed", "disappeared", "target moved"]):
            return FailureType.STALE_STATE

        # 3. Target Failure
        if any(w in msg for w in ["target not found", "window not found", "element not found", "cannot find window", "hwnd invalid", "no such window"]):
            return FailureType.TARGET_FAILURE

        # 4. Resource Conflict / Locking
        if any(w in msg for w in ["resource locked", "lock busy", "lock timeout", "contention", "in use by another", "deadlock"]):
            return FailureType.RESOURCE_CONFLICT

        # 5. File Conflict
        if any(w in msg for w in ["file locked", "being used by another process", "ebusy", "sharing violation", "file in use"]):
            return FailureType.FILE_CONFLICT

        # 6. Timeout
        if any(w in msg for w in ["timed out", "timeout", "waited too long", "did not respond in time"]):
            return FailureType.TIMEOUT

        # 7. Network / Socket
        if any(w in msg for w in ["connection refused", "network error", "dns_probe", "socket", "unreachable", "httperror", "connection reset"]):
            return FailureType.NETWORK_FAILURE

        # 8. Auth / Login
        if any(w in msg for w in ["unauthorized", "login required", "sign in", "401", "403 forbidden", "api key invalid", "authentication failed"]):
            return FailureType.AUTH_FAILURE

        # 9. UI Automation / Element Interactivity
        if any(w in msg for w in ["not clickable", "obscured", "out of bounds", "element not interactable", "ui error", "not visible"]):
            return FailureType.UI_FAILURE

        # 10. Verification Failure
        if any(w in msg for w in ["verification failed", "expected state mismatch", "actual state does not match", "hash mismatch", "assertion error"]):
            return FailureType.VERIFICATION_FAILURE

        # 11. Tool Failure
        if any(w in msg for w in ["tool error", "tool exited with code", "command failed", "execution error", "tool exception"]):
            return FailureType.TOOL_FAILURE

        # 12. Agent Failure
        if any(w in msg for w in ["agent crash", "agent timed out", "agent error", "agent degraded"]):
            return FailureType.AGENT_FAILURE

        # 13. Context / Memory Failure
        if any(w in msg for w in ["context lost", "missing context", "divergence with memory", "memory corrupted"]):
            return FailureType.CONTEXT_FAILURE

        # 14. Model Failure
        if any(w in msg for w in ["rate limit", "token limit", "model unavailable", "quota exceeded", "overloaded", "bad request to llm"]):
            return FailureType.MODEL_FAILURE

        # 15. Intent Ambiguity / Failure
        if any(w in msg for w in ["ambiguous intent", "conflicting goals", "unsupported intent"]):
            return FailureType.INTENT_FAILURE

        return FailureType.UNKNOWN_FAILURE

    def diagnose(
        self,
        error_message: str,
        context: Optional[Dict[str, Any]] = None,
        world_state_summary: Optional[Dict[str, Any]] = None,
    ) -> FailureDiagnostic:
        """
        Performs forensic diagnosis of a failure and determines recovery path.
        """
        ctx = context or {}
        ftype = self.classify_failure(error_message, ctx)
        target = ctx.get("target") or ctx.get("application") or ctx.get("window")
        tool = ctx.get("tool")
        agent = ctx.get("agent")
        attempt = ctx.get("attempt_count", 1)

        rec_strat = None
        rec_params = {}
        can_recover = True
        need_user = False

        if ftype == FailureType.STALE_STATE or ftype == FailureType.TARGET_FAILURE:
            rec_strat = "RE_RESOLVE_TARGET_AND_REFRESH_STATE"
            rec_params = {"action": "refresh_world_state", "target": target, "method": "re-inspect"}

        elif ftype == FailureType.UI_FAILURE or ftype == FailureType.TOOL_FAILURE:
            # Fallback cascade: DOM -> Accessibility -> Keyboard shortcut -> AppX/OS command
            current_method = ctx.get("method", "dom")
            if current_method == "dom":
                rec_strat = "FALLBACK_ACCESSIBILITY"
                rec_params = {"fallback_tool": "uia_control", "target": target}
            elif current_method == "accessibility":
                rec_strat = "FALLBACK_KEYBOARD_SHORTCUT"
                rec_params = {"keys": ["Enter"], "target": target}
            else:
                rec_strat = "FALLBACK_SYSTEM_LAUNCH"
                rec_params = {"method": "os_exec", "target": target}

        elif ftype == FailureType.RESOURCE_CONFLICT or ftype == FailureType.FILE_CONFLICT:
            rec_strat = "YIELD_AND_WAIT_FOR_RESOURCE"
            rec_params = {"wait_seconds": 2.0, "lock_name": ctx.get("resource", "unknown")}

        elif ftype == FailureType.TIMEOUT or ftype == FailureType.NETWORK_FAILURE:
            rec_strat = "EXPONENTIAL_BACKOFF_RETRY"
            backoff = min(10.0, 1.5 ** attempt)
            rec_params = {"delay_seconds": backoff}

        elif ftype == FailureType.PERMISSION_FAILURE:
            can_recover = False
            need_user = True
            rec_strat = "REQUEST_ELEVATION_OR_USER_AUTH"
            rec_params = {"target": target, "reason": "Requires elevated Windows permissions"}

        elif ftype == FailureType.VERIFICATION_FAILURE:
            rec_strat = "RETRY_WITH_STATE_RECONCILIATION"
            rec_params = {"action": "reconcile_world_state"}

        elif ftype == FailureType.MODEL_FAILURE:
            rec_strat = "SWITCH_MODEL_PROVIDER_OR_DEGRADE"
            rec_params = {"fallback_model": "rule_based"}

        else:
            rec_strat = "SAFE_RETRY_OR_REPLAN"
            rec_params = {"max_attempts": 2}

        diagnostic = FailureDiagnostic(
            failure_type=ftype,
            root_cause=f"Classified as {ftype.value}: {error_message[:120]}",
            error_message=error_message,
            affected_target=str(target) if target else None,
            affected_tool=str(tool) if tool else None,
            affected_agent=str(agent) if agent else None,
            attempt_count=attempt,
            recovery_strategy=rec_strat,
            recovery_parameters=rec_params,
            can_auto_recover=can_recover,
            requires_user_clarification=need_user,
        )

        self._diagnostics_history.append(diagnostic)
        return diagnostic

    def execute_recovery_pipeline(
        self,
        action: str,
        error_message: str,
        budget: AutonomousBudget,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executes the DETECT -> CLASSIFY -> DIAGNOSE -> RECOVERY step under budget and loop controls.
        """
        ctx = context or {}
        diagnostic = self.diagnose(error_message, ctx)

        # Check loop detector
        self.loop_detector.record_action(
            action=action,
            tool=diagnostic.affected_tool,
            agent=diagnostic.affected_agent,
            target=diagnostic.affected_target,
            failure_type=diagnostic.failure_type,
            recovery_type=diagnostic.recovery_strategy,
        )

        is_loop, loop_reason = self.loop_detector.detect_loop()
        if is_loop:
            logger.warning(f"[SELF-HEALING] Loop broken: {loop_reason}")
            return {
                "success": False,
                "loop_detected": True,
                "reason": loop_reason,
                "action": "HALT_LOOP_AND_ESCALATE",
                "diagnostic": diagnostic.to_dict(),
            }

        # Check budget
        budget_exhausted, budget_reason = budget.is_exhausted()
        if budget_exhausted:
            logger.warning(f"[SELF-HEALING] Budget exhausted: {budget_reason}")
            return {
                "success": False,
                "budget_exhausted": True,
                "reason": budget_reason,
                "action": "ESCALATE_TO_USER",
                "diagnostic": diagnostic.to_dict(),
            }

        budget.current_recoveries += 1

        return {
            "success": True,
            "loop_detected": False,
            "budget_exhausted": False,
            "recovery_strategy": diagnostic.recovery_strategy,
            "recovery_parameters": diagnostic.recovery_parameters,
            "requires_user_clarification": diagnostic.requires_user_clarification,
            "diagnostic": diagnostic.to_dict(),
        }


# Singleton instance
_self_healing_engine = SelfHealingEngine()

def get_self_healing_engine() -> SelfHealingEngine:
    return _self_healing_engine
