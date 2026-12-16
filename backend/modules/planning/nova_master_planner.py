"""
NOVA Master Planner -- Supreme 30-Step Executive Intelligence Loop
==================================================================
THE BOSS. The single canonical entry point that owns the entire Nova
execution lifecycle from user input to verified outcome.

Architecture (Spec Section 85 -- 30-Step Master Loop):
  HEAR -> UNDERSTAND -> RESOLVE_CONTEXT -> DEFINE_GOAL ->
  IDENTIFY_CONSTRAINTS -> DECOMPOSE -> CREATE_DAG ->
  ASSIGN_OWNERS -> SECURITY_CHECK ->
  ASK_PROMPT_CREATOR -> VALIDATE_PACKETS -> DISPATCH_AGENTS ->
  MONITOR -> OBSERVE -> COLLECT -> VERIFY -> UPDATE_WORLD_STATE ->
  DETECT_FAILURE -> DIAGNOSE -> RECOVER -> REPLAN -> RE-PROMPT ->
  RE-DISPATCH -> VERIFY_AGAIN -> CONTINUE ->
  FINAL_ACCEPTANCE_TEST -> TASK_VERIFICATION ->
  COMPLETION_CERTIFICATE -> USER_RESPONSE -> CLEANUP

Nova is FEMALE. This class speaks on behalf of her.

This module does NOT rewrite nova_orchestrator.py.
It WRAPS and WIRES all existing components as the supreme coordinator.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
import re
import logging
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Generator, List, Optional, Tuple

logger = logging.getLogger("nova.master_planner")


# ══════════════════════════════════════════════════════════════════
# Task Completion Certificate (Spec Section 74)
# ══════════════════════════════════════════════════════════════════

@dataclass
class TaskCompletionCertificate:
    """
    Authoritative Task Completion Certificate.
    Nova may ONLY report success when this certificate passes.
    Spec Section 74:
      - goal, acceptance_criteria, completed/failed subtasks,
        evidence, final verification, unresolved risks, final state, score.
    """
    goal: str
    goal_id: str
    acceptance_criteria: List[str] = field(default_factory=list)
    completed_subtasks: List[str] = field(default_factory=list)
    failed_subtasks: List[str] = field(default_factory=list)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    final_verification_status: str = "UNVERIFIED"  # VERIFIED_SUCCESS / VERIFIED_FAILURE / PARTIAL
    unresolved_risks: List[str] = field(default_factory=list)
    final_state: Dict[str, Any] = field(default_factory=dict)
    score: Dict[str, float] = field(default_factory=lambda: {
        "understanding": 0.0,
        "planning": 0.0,
        "execution": 0.0,
        "verification": 0.0,
        "reliability": 0.0,
        "safety": 1.0,
        "completion": 0.0,
    })
    issued_at: float = field(default_factory=time.time)

    @property
    def is_success(self) -> bool:
        """
        True only when:
          - final_verification_status is VERIFIED_SUCCESS
          - no failed critical subtasks remain
        """
        return (
            self.final_verification_status == "VERIFIED_SUCCESS"
            and not self.failed_subtasks
        )

    @property
    def overall_score(self) -> float:
        """Weighted average across all scoring dimensions."""
        weights = {
            "understanding": 0.15,
            "planning": 0.15,
            "execution": 0.20,
            "verification": 0.25,
            "reliability": 0.10,
            "safety": 0.10,
            "completion": 0.05,
        }
        total = sum(self.score.get(k, 0.0) * w for k, w in weights.items())
        return round(total, 3)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal": self.goal,
            "goal_id": self.goal_id,
            "acceptance_criteria": self.acceptance_criteria,
            "completed_subtasks": self.completed_subtasks,
            "failed_subtasks": self.failed_subtasks,
            "evidence": self.evidence,
            "final_verification_status": self.final_verification_status,
            "unresolved_risks": self.unresolved_risks,
            "final_state": self.final_state,
            "score": self.score,
            "overall_score": self.overall_score,
            "is_success": self.is_success,
            "issued_at": self.issued_at,
        }


# ══════════════════════════════════════════════════════════════════
# Goal Object (Spec Section 5)
# ══════════════════════════════════════════════════════════════════

@dataclass
class GoalObject:
    """Structured user intent extracted by the Conversation Engine."""
    goal: str
    goal_id: str = field(default_factory=lambda: f"goal_{uuid.uuid4().hex[:8]}")
    user_input: str = ""
    environment: str = ""
    domain_class: List[str] = field(default_factory=list)    # [INFORMATION, CODE, WEB, ...]
    target_site: str = ""
    search_query: str = ""
    output: str = ""
    verification_required: bool = True
    constraints: List[str] = field(default_factory=list)
    target_application: Optional[str] = None
    target_files: List[str] = field(default_factory=list)
    risk_level: str = "LOW"
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal": self.goal,
            "goal_id": self.goal_id,
            "user_input": self.user_input,
            "environment": self.environment,
            "domain_class": self.domain_class,
            "target_site": self.target_site,
            "search_query": self.search_query,
            "output": self.output,
            "verification_required": self.verification_required,
            "constraints": self.constraints,
            "target_application": self.target_application,
            "target_files": self.target_files,
            "risk_level": self.risk_level,
            "created_at": self.created_at,
        }


# ══════════════════════════════════════════════════════════════════
# Agent Capability Router (Spec Section 8, 57-58)
# ══════════════════════════════════════════════════════════════════

class AgentCapabilityRouter:
    """
    Maps domain_class / task capability -> best available agent_id.
    Uses live AgentRegistry to check health and availability.
    Never selects offline or unavailable agents.
    """

    # Domain -> preferred agent IDs (in priority order)
    DOMAIN_AGENT_MAP: Dict[str, List[str]] = {
        "INFORMATION":      ["research_agent"],
        "RESEARCH":         ["research_agent"],
        "WEB":              ["web_browsing_agent"],
        "CODE":             ["developer_agent"],
        "FILE":             ["file_document_agent"],
        "DOCUMENT":         ["file_document_agent"],
        "DATA":             ["data_excel_agent"],
        "EXCEL":            ["data_excel_agent"],
        "DATABASE":         ["database_agent"],
        "COMMUNICATION":    ["communications_agent"],
        "IMAGE":            ["image_agent"],
        "VIDEO":            ["video_media_agent"],
        "FINANCE":          ["finance_agent"],
        "SYSTEM":           ["os_system_agent"],
        "DEPLOYMENT":       ["devops_deployment_agent"],
        "SECURITY":         ["security_agent"],
        "COMPUTER_CONTROL": ["os_system_agent"],
        "VERIFICATION":     ["task_verification_agent"],
        "TESTING":          ["testing_qa_agent"],
        "DEVOPS":           ["devops_deployment_agent"],
    }

    def route(self, domain: str, task_description: str = "") -> Optional[str]:
        """
        Returns the best available agent_id for the given domain.
        Falls back to next in priority list if primary is unavailable.
        """
        candidates = self.DOMAIN_AGENT_MAP.get(domain.upper(), [])
        try:
            from modules.agent_registry import get_agent_registry, AgentStatus
            reg = get_agent_registry()
            for agent_id in candidates:
                desc = reg.get_agent(agent_id)
                if desc and desc.availability and desc.status == AgentStatus.ONLINE:
                    return agent_id
        except Exception as e:
            logger.debug("[CAPABILITY_ROUTER] Registry query error: %s", e)
        # Return first candidate even if status unknown (graceful degradation)
        return candidates[0] if candidates else None

    def route_multi_domain(self, domain_classes: List[str]) -> Dict[str, Optional[str]]:
        """Routes multiple domains simultaneously. Returns {domain: agent_id} map."""
        return {domain: self.route(domain) for domain in domain_classes}


# ══════════════════════════════════════════════════════════════════
# Security Gate (Spec Section 55)
# ══════════════════════════════════════════════════════════════════

class SecurityGate:
    """
    Pre-dispatch security gate for HIGH and CRITICAL risk tasks.
    Consults SecurityAgent before allowing execution.
    Enforces ALLOW / ALLOW_WITH_MONITORING / REQUIRE_CONFIRMATION / BLOCK / ESCALATE.
    """

    def check_graph(self, graph: Any) -> Tuple[bool, List[str]]:
        """
        Scans all HIGH/CRITICAL nodes in graph before execution begins.
        Returns (all_clear, [blocked_node_ids]).
        """
        blocked = []
        for node in graph.nodes.values():
            verdict, _ = self.check_node(node, None)
            if verdict not in ("ALLOW", "ALLOW_WITH_MONITORING"):
                blocked.append(node.task_id)
        return (not blocked, blocked)

    def check_node(self, node: Any, packet: Any) -> Tuple[str, str]:
        if str(getattr(node, "risk", "LOW")).upper() not in ("HIGH", "CRITICAL"):
            return "ALLOW", ""
        try:
            from modules.agents.security import get_security_agent
            params = node.params or {}
            result = get_security_agent().evaluate_task_packet({
                "task_id": node.task_id,
                "goal": node.description,
                "action_type": node.tool,
                "target": getattr(node, "target", "") or params.get("path") or params.get("url") or "",
                "command": params.get("cmd") or params.get("command") or "",
                "risk_level": node.risk,
            })
            if isinstance(result, dict):
                return result.get("decision", "BLOCK"), result.get("reason", "")
        except Exception as exc:
            logger.warning("[SECURITY_GATE] Could not check %s: %s", node.task_id, exc)
        return "BLOCK", "High-risk action could not be checked."


# ══════════════════════════════════════════════════════════════════
# Multitasking & Priority Engine (Spec Section 29-37, 75-85)
# ══════════════════════════════════════════════════════════════════

class TaskPriority:
    CRITICAL   = "CRITICAL"
    HIGH       = "HIGH"
    NORMAL     = "NORMAL"
    LOW        = "LOW"
    BACKGROUND = "BACKGROUND"

    @classmethod
    def weight(cls, p: str) -> int:
        weights = {cls.CRITICAL: 1, cls.HIGH: 2, cls.NORMAL: 3, cls.LOW: 4, cls.BACKGROUND: 5}
        return weights.get(str(p).upper(), 3)


class InterruptionType:
    MODIFY      = "MODIFY"       # e.g., ruk, pause, cancel, stop
    PRIORITY    = "PRIORITY"     # e.g., abhi karo, urgent, pehle ye karo
    INDEPENDENT = "INDEPENDENT"  # unrelated concurrent task
    FOLLOW_UP   = "FOLLOW_UP"    # references active context


@dataclass
class ActiveGoal:
    goal_id: str
    user_goal: str
    session_id: str
    priority: str = TaskPriority.NORMAL
    status: str = "RUNNING"  # "RUNNING", "PAUSED", "COMPLETED", "FAILED", "CANCELLED"
    graph: Optional[Any] = None
    certificate: Optional[TaskCompletionCertificate] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal_id": self.goal_id,
            "user_goal": self.user_goal,
            "session_id": self.session_id,
            "priority": self.priority,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "has_certificate": self.certificate is not None,
        }


class MultitaskingManager:
    """
    Manages concurrent active goals, priority scheduling, resource locks,
    and user interruptions (Rules 29-37 & 75-85).
    """
    def __init__(self):
        self._active_goals: Dict[str, ActiveGoal] = {}
        self._paused_goals: Dict[str, ActiveGoal] = {}
        self._completed_goals: Dict[str, ActiveGoal] = {}
        self._lock = threading.Lock()

    def register_goal(self, goal_id: str, goal_text: str, session_id: str, priority: str = TaskPriority.NORMAL, *, graph=None) -> ActiveGoal:
        with self._lock:
            g = ActiveGoal(
                goal_id=goal_id,
                user_goal=goal_text,
                session_id=session_id,
                priority=priority,
                status="RUNNING",
                graph=graph,
            )
            self._active_goals[goal_id] = g
            try:
                from modules.nova_task_scheduler import get_task_scheduler
                get_task_scheduler().register_task(
                    task_id=goal_id,
                    goal=goal_text,
                    session_id=session_id,
                    priority=priority,
                )
            except Exception:
                pass
            logger.info("[MULTITASKING] Registered active goal: %s (priority=%s)", goal_id, priority)
            return g

    def evaluate_interruption(self, new_message: str, session_id: str) -> Tuple[str, Optional[ActiveGoal]]:
        """
        Determines how a new user message interacts with currently running goals.
        Returns (interruption_type, active_goal).
        """
        from modules.nova_multitask_engine import NovaMultitaskEngine
        action = NovaMultitaskEngine._control_action(new_message)
        with self._lock:
            # A closed voice request has no waiting worker. Its saved graph
            # must go through the checked checkpoint resume path instead.
            live = []
            for g in self._active_goals.values():
                if g.session_id != session_id or g.metadata.get("detached"):
                    continue
                stop = getattr(g.graph, "_interaction_stop", None)
                if stop is None or not stop.is_set():
                    live.append(g)
            if action and live:
                # Prefer a paused goal for resume and a running goal for pause.
                # Repeated commands are acknowledged without starting a new plan.
                preferred = {"resume": "PAUSED", "pause": "RUNNING"}.get(action)
                target = next((g for g in reversed(live) if g.status == preferred), live[-1])
                return InterruptionType.MODIFY, target
            active_for_session = [g for g in live if g.status == "RUNNING"]
            if not active_for_session:
                return InterruptionType.INDEPENDENT, None

            current = active_for_session[-1]
            msg_lower = new_message.lower().strip()

            # Priority escalation commands
            if any(k in msg_lower for k in ("abhi karo", "urgent", "pehle ye karo", "immediately", "priority")):
                return InterruptionType.PRIORITY, current

            # Follow-up references to active context
            if any(k in msg_lower for k in ("search", "that tab", "us tab", "isko", "usko", "close", "band karo")):
                return InterruptionType.FOLLOW_UP, current

            # Otherwise independent concurrent task
            return InterruptionType.INDEPENDENT, current

    def detach_worker(self, goal: ActiveGoal) -> None:
        with self._lock:
            if self._active_goals.get(goal.goal_id) is goal:
                goal.metadata["detached"] = True
                goal.graph = None

    def pause_goal(self, goal_id: str) -> bool:
        with self._lock:
            g = self._active_goals.get(goal_id)
            if g and g.status == "RUNNING":
                g.status = "PAUSED"
                g.updated_at = time.time()
                self._paused_goals[goal_id] = g
                try:
                    from modules.nova_task_scheduler import get_task_scheduler
                    get_task_scheduler().pause_task(goal_id, reason="Paused by user")
                except Exception:
                    pass
                logger.info("[MULTITASKING] Goal %s paused", goal_id)
                return True
        return False

    def resume_goal(self, goal_id: str) -> bool:
        with self._lock:
            g = self._paused_goals.pop(goal_id, None) or self._active_goals.get(goal_id)
            if g:
                g.status = "RUNNING"
                g.updated_at = time.time()
                self._active_goals[goal_id] = g
                try:
                    from modules.nova_task_scheduler import get_task_scheduler
                    get_task_scheduler().resume_task(goal_id)
                except Exception:
                    pass
                logger.info("[MULTITASKING] Goal %s resumed", goal_id)
                return True
        return False

    def complete_goal(self, goal_id: str, certificate: TaskCompletionCertificate) -> None:
        with self._lock:
            g = self._active_goals.pop(goal_id, None)
            self._paused_goals.pop(goal_id, None)
            if g:
                cancelled = certificate.final_verification_status == "CANCELLED"
                g.status = "CANCELLED" if cancelled else ("COMPLETED" if certificate.is_success else "FAILED")
                g.graph = None
                g.certificate = certificate
                g.updated_at = time.time()
                self._completed_goals[goal_id] = g
                try:
                    from modules.nova_task_scheduler import get_task_scheduler
                    sched = get_task_scheduler()
                    st = sched.get_task(goal_id)
                    if st:
                        if cancelled:
                            sched.cancel_task(goal_id)
                        elif certificate.is_success:
                            st.mark_completed()
                        else:
                            st.mark_failed("; ".join(certificate.failed_subtasks or ["Verification failed"]))
                except Exception:
                    pass

    def list_active_goals(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [g.to_dict() for g in self._active_goals.values()]


class PromptRegenerator:
    """
    Diagnoses failed tasks and requests a revised specialist task packet
    from PromptCreatorAgent before re-dispatching (Rule 12 & 102).
    """
    def regenerate_packet_on_failure(self, node: Any, error_msg: str, current_world_state: Dict[str, Any]) -> Dict[str, Any]:
        try:
            from modules.agents.prompt_creator import PromptCreatorAgent
            pc = PromptCreatorAgent()
            diagnosis = f"Task '{node.task_id}' failed with error: {error_msg}. Target: {node.target}. Tool: {node.tool}."
            if hasattr(pc, "create_task_packet"):
                new_packet = pc.create_task_packet({
                    "task_id": node.task_id,
                    "objective": node.description,
                    "agent_id": node.agent_id,
                    "tool": node.tool,
                    "inputs": {**node.params, "failure_diagnosis": diagnosis, "current_world_state": current_world_state},
                    "constraints": ["avoid previous failure: " + error_msg[:100]],
                    "risk_level": getattr(node, "risk", "LOW"),
                    "expected_output": node.expected_result or "",
                })
                logger.info("[PROMPT_REGENERATOR] Regenerated prompt packet for node %r", node.task_id)
                return new_packet
        except Exception as e:
            logger.debug("[PROMPT_REGENERATOR] Prompt regeneration note: %s", e)
        return {"params": node.params}


# ══════════════════════════════════════════════════════════════════
# Nova Master Planner (Spec Section 85 -- 30-Step Loop)
# ══════════════════════════════════════════════════════════════════

class NovaMasterPlanner:
    """
    THE BOSS. Implements Nova's complete 30-step Master Loop.

    Does NOT rewrite existing components. WRAPS and WIRES:
      - NovaConversationEngine  (GAP-1: understand user)
      - NovaGoalPlanner         (existing: decompose into DAG)
      - AgentCapabilityRouter   (GAP-8: domain -> agent mapping)
      - SecurityGate            (GAP-7: pre-dispatch safety check)
      - MultitaskingManager     (Rules 29-37: concurrent goals & priorities)
      - PromptRegenerator       (Rule 12: closed-loop prompt healing)
      - NovaOrchestrator        (existing: execute DAG with recovery)
      - TaskVerificationAgent   (existing: reality gate)
      - TaskCompletionCertificate (GAP-6: authoritative result gate)
      - NovaVoiceManager        (GAP-5: canonical female voice)

    Nova is FEMALE. All responses from this class use female identity.
    """

    def __init__(self):
        self._capability_router = AgentCapabilityRouter()
        self._security_gate = SecurityGate()
        self._multitasking = MultitaskingManager()
        self._prompt_regenerator = PromptRegenerator()
        self._control_lock = threading.Lock()
        self._session_contexts: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        logger.info("[MASTER_PLANNER] NovaMasterPlanner initialized -- Nova is FEMALE and ready.")

    @property
    def multitasking(self) -> MultitaskingManager:
        return self._multitasking

    def control_live_task(self, message: str, session_id: str) -> Optional[dict]:
        """Only operate on a waiting/running graph in this session. Never submit work."""
        from modules.nova_multitask_engine import NovaMultitaskEngine
        action = NovaMultitaskEngine._control_action(message)
        if not action:
            return None
        with self._control_lock:
            kind, active = self._multitasking.evaluate_interruption(message, session_id)
            if kind != InterruptionType.MODIFY or not active or active.graph is None:
                return None
            controller = self._get_orchestrator()
            graph = active.graph
            goal_id = active.goal_id
            status, text = "UNCONFIRMED", "Active task ka status confirm nahi hua."
            if (graph is not None and controller.get_graph(graph.task_id) is graph
                    and not graph.cancelled and not graph.all_done()):
                if action == "pause":
                    if not graph._runnable.is_set():
                        status, text = "PAUSED", "Task pehle se paused hai."
                    elif controller.pause_task(graph.task_id):
                        self._multitasking.pause_goal(goal_id)
                        status, text = "PAUSED", "Active task pause kar diya."
                elif action == "resume":
                    if graph._runnable.is_set():
                        status, text = "RUNNING", "Kaam pehle se chal raha hai."
                    elif controller.resume_task(graph.task_id):
                        self._multitasking.resume_goal(goal_id)
                        status, text = "RESUMED", "Wahi task aage badha rahi hoon."
                elif action == "cancel" and controller.cancel_task(graph.task_id):
                    self._multitasking.complete_goal(goal_id, TaskCompletionCertificate(
                        goal=active.user_goal, goal_id=goal_id, final_verification_status="CANCELLED"))
                    status, text = "CANCELLED", "Task cancel kar diya."
            return {"type": "done", "success": status != "UNCONFIRMED", "status": status,
                    "interruption": status, "text": text, "goal_id": goal_id}

    # ── Main Entry Point ─────────────────────────────────────────

    def run(
        self,
        user_message: str,
        session_id: str = "default",
        stream: bool = True,
        stop_event: Optional[threading.Event] = None,
        constraints: Optional[List[str]] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        """
        30-step Master Loop entry point.
        Yields structured progress events to callers (SSE streaming, voice).
        This is the canonical entry point for ALL user requests.
        """
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        logger.info("[MASTER_PLANNER] === NEW RUN %s === '%s'", run_id, user_message[:80])

        # ── Step 0: Check for Live Status Questions & User Interruption ──
        msg_clean = user_message.lower().strip()
        if msg_clean in ("kya kar rahi ho", "kya kar rahi ho?", "kya chal raha hai", "what are you doing", "current task kya hai", "status kya hai", "kya kar rahi h"):
            from modules.nova_task_scheduler import get_task_scheduler
            sched = get_task_scheduler()
            status_text = sched.format_current_status(session_id)
            yield {"type": "sentence", "text": status_text}
            yield {"type": "done", "success": True, "status": "LIVE_STATUS_REPORTED", "text": status_text}
            return

        if msg_clean in ("sab tasks ka kya status hai", "sab tasks ka kya status hai?", "all tasks status", "all tasks", "multi task status", "all tasks status kya hai", "tasks ka status"):
            from modules.nova_task_scheduler import get_task_scheduler
            sched = get_task_scheduler()
            overview = sched.format_multitask_overview()
            summary_text = f"Boss, total {overview['total_tasks']} tasks hain. {overview['summary']}"
            yield {"type": "sentence", "text": summary_text}
            yield {"type": "done", "success": True, "status": "MULTITASK_STATUS_REPORTED", "overview": overview}
            return

        control = self.control_live_task(user_message, session_id)
        if control:
            yield {"type": "sentence", "text": control["text"]}
            yield control
            return
        interrupt_type, _ = self._multitasking.evaluate_interruption(user_message, session_id)

        # ── Step 1: HEAR ─────────────────────────────────────────
        yield {"type": "event", "event": "HEARD", "run_id": run_id, "input": user_message}

        # ── Step 1b: RESUME INTENT CHECK ─────────────────────────
        # Detect "Calculator wala continue karo" BEFORE normal planning.
        session_ctx = self.get_session_context(session_id)
        resume_context = self._check_resume_intent(user_message, session_ctx)
        if resume_context:
            yield {
                "type": "event",
                "event": "TASK_RESUME_DETECTED",
                "task_name": resume_context.get("task_name", ""),
                "project_path": resume_context.get("project_path", ""),
            }
            yield {
                "type": "sentence",
                "text": f"Theek hai Sir! '{resume_context.get('task_name', 'pichla kaam')}' resume kar rahi hoon...",
            }
            self._inject_resume_context(session_id, resume_context)

        # ── Step 2-3: UNDERSTAND + RESOLVE_CONTEXT + QUALITY GATE ─
        goal_obj = self._understand(user_message, session_id)
        if constraints:
            goal_obj.constraints = list(dict.fromkeys([*(goal_obj.constraints or []), *constraints]))

        # Keep a recalled path local to this run. Other jobs sharing a session
        # can be planning a different project at the same time.
        recall_ctx = None
        from modules.nova_goal_planner import explicit_project_name
        requested_name = explicit_project_name(user_message)
        if requested_name and explicit_project_name(goal_obj.goal) != requested_name:
            # A context-enriched goal must not replace the user's explicit target.
            goal_obj.goal = user_message
        fresh_project = bool(re.search(r"\b(?:new|naya|nayi|nai|alag)\b", user_message, re.I))
        try:
            from modules.nova_conversation_engine import get_conversation_engine
            if not fresh_project:
                recall_ctx = get_conversation_engine().recall_project_context(user_message, session_id)
                if recall_ctx and requested_name and not self._matches_name(
                        requested_name, recall_ctx.get("project_name"), recall_ctx.get("workspace_path")):
                    recall_ctx = None
            if recall_ctx:
                logger.info("[MEMORY_RECALL] Recalled project: %s (source=%s)",
                            recall_ctx.get("project_name"), recall_ctx.get("source"))
                # Inject recalled context into session for workspace resolution
                with self._lock:
                    ctx = self._session_contexts.setdefault(session_id, {})
                    ctx["recalled_project"] = recall_ctx
                    if recall_ctx.get("workspace_path"):
                        ctx["current_project"] = recall_ctx["workspace_path"]
                yield {
                    "type": "event",
                    "event": "PROJECT_RECALLED",
                    "project_name": recall_ctx.get("project_name", ""),
                    "workspace_path": recall_ctx.get("workspace_path", ""),
                    "source": recall_ctx.get("source", ""),
                }
        except Exception as _recall_e:
            logger.debug("[MEMORY_RECALL] Recall note: %s", _recall_e)

        yield {"type": "event", "event": "GOAL_UNDERSTOOD", "goal": goal_obj.to_dict()}

        try:
            from modules.nova_context_engine import get_target_memory, ConversationState
            tm = get_target_memory()
            actx = tm.get_active_context(session_id)
            actx.current_goal = goal_obj.goal
            actx.current_task_id = goal_obj.goal_id
            if goal_obj.target_application:
                actx.current_application = goal_obj.target_application
            if goal_obj.target_files:
                actx.current_file = goal_obj.target_files[-1]
            actx.transition_state(ConversationState.UNDERSTANDING, "Goal understood")
        except Exception as _ctx_e:
            logger.debug("[MASTER_PLANNER] Initial ActiveContext note: %s", _ctx_e)

        # Context Assembler & Quality Gate (Spec Section 7, 8, 75)
        try:
            from modules.nova_context_assembler import get_context_assembler
            casm = get_context_assembler()
            ctx_pkt = casm.assemble_packet(user_message, session_id=session_id)
            score, is_sufficient, clarif_q = casm.quality_gate.evaluate(ctx_pkt)
            yield {
                "type": "event",
                "event": "CONTEXT_QUALITY_EVALUATED",
                "completeness_score": score,
                "is_sufficient": is_sufficient,
            }
            if not is_sufficient and clarif_q and not getattr(goal_obj, "is_followup", False):
                yield {"type": "clarification_needed", "question": clarif_q, "goal": goal_obj.to_dict()}
                return
        except Exception as _qg_e:
            logger.debug("[MASTER_PLANNER] QualityGate note: %s", _qg_e)

        # Natural language status update
        domain_str = "/".join(goal_obj.domain_class) if goal_obj.domain_class else "general"
        yield {
            "type": "sentence",
            "text": f"Samajh liya Sir — {domain_str} task hai. Plan bana rahi hoon...",
        }


        # ── Step 4-5: DEFINE_GOAL + IDENTIFY_CONSTRAINTS ─────────
        if self._needs_clarification(goal_obj, user_message, session_id):
            clarification = self._build_clarification(goal_obj)
            yield {"type": "clarification_needed", "question": clarification, "goal": goal_obj.to_dict()}
            return

        # ── Step 6-7: DECOMPOSE + CREATE_DAG ─────────────────────
        try:
            from modules.nova_context_engine import get_target_memory, ConversationState
            get_target_memory().get_active_context(session_id).transition_state(ConversationState.PLANNING, "Decomposing DAG")
        except Exception:
            pass

        workspace_override = None
        # ── Scope Enforcement: Resolve existing project BEFORE decomposition ──
        scope_constraints = self._extract_scope_constraints(user_message)
        existing_path = None
        if recall_ctx and recall_ctx.get("workspace_path"):
            recalled = Path(recall_ctx["workspace_path"])
            if recalled.is_absolute() and recalled.is_dir():
                existing_path = str(recalled)
        if not fresh_project and not existing_path:
            _, existing_path = self._resolve_existing_project(goal_obj, session_id)
        if existing_path:
            workspace_override = existing_path
            logger.info("[SCOPE_ENFORCE] Reusing existing workspace: %s", existing_path)
        elif not requested_name and not fresh_project and re.search(r'\b(?:website|webapp|web app|site)\b', user_message, re.I) and re.search(r'\b(?:isme|usme|isi folder|usi folder|this folder|that folder)\b', user_message, re.I):
            try:
                from modules.nova_context_engine import get_active_context
                prior = get_active_context(session_id).current_folder
                if prior and Path(prior).is_absolute() and Path(prior).is_dir():
                    workspace_override = prior
            except Exception:
                pass

        # ── Task Complexity Classification ──
        complexity = self._classify_complexity(goal_obj, user_message)
        yield {"type": "event", "event": "COMPLEXITY_CLASSIFIED", "complexity": complexity}

        # A simple edit skips decomposition, but still uses the same dispatcher,
        # cancellation, checkpoints and final verification as a longer project.
        graph = None
        if complexity == "SIMPLE" and workspace_override:
            graph = self._simple_edit_graph(goal_obj, user_message, workspace_override)
        if graph is None:
            graph = self._decompose_goal(goal_obj, workspace_override) if workspace_override else self._decompose_goal(goal_obj)

        # Persist full brief + stack + acceptance criteria before dispatch so retries keep them intact.
        try:
            dev_node = next((n for n in (graph.nodes.values() if graph else []) if n.tool == "develop_project"), None)
            if dev_node and dev_node.params.get("workspace"):
                from modules.nova_project_memory import get_project_memory_store, ProjectRecord
                ws = str(dev_node.params["workspace"])
                pm = get_project_memory_store()
                existing_rec = pm.find_by_workspace(ws)
                req_list = list(dev_node.params.get("requirements") or [user_message])
                stack_val = dev_node.params.get("preferred_stack") or (existing_rec.framework if existing_rec else "static_html")
                if existing_rec:
                    existing_rec.last_brief = existing_rec.last_brief or user_message
                    existing_rec.framework = existing_rec.framework or stack_val
                    existing_rec.acceptance_criteria = list(dict.fromkeys([*(existing_rec.acceptance_criteria or []), *req_list]))
                    existing_rec.session_id = session_id or existing_rec.session_id
                    existing_rec.current_state = "IN_PROGRESS"
                    pm.save(existing_rec, active_session=session_id)
                else:
                    pm.save(ProjectRecord(
                        name=Path(ws).name or "Project",
                        project_type="website",
                        workspace_path=ws,
                        root_goal_id=goal_obj.goal_id,
                        created_by_task_id=graph.task_id,
                        technology="typescript" if stack_val == "nextjs" else "javascript",
                        framework=stack_val,
                        requirements=req_list,
                        last_brief=user_message,
                        acceptance_criteria=req_list,
                        current_state="IN_PROGRESS",
                        session_id=session_id,
                    ), active_session=session_id)
        except Exception as _pm_err:
            logger.debug("[MASTER_PLANNER] Pre-execution project record save note: %s", _pm_err)

        # ── Scope Enforcement: Validate plan against extracted constraints ──
        if graph and scope_constraints:
            graph = self._enforce_scope_constraints(graph, scope_constraints, workspace_override)

        if not self._valid_graph(graph):
            yield {"type": "sentence", "text": "Boss, is request ko plan mein convert nahi kar payi. Thoda aur detail mein bolo?"}
            yield {"type": "done", "success": False, "goal": goal_obj.goal}
            return

        graph._interaction_stop = stop_event
        graph._master_managed = True
        graph.context["session_id"] = session_id
        graph.context["task_id"] = graph.task_id
        graph.context["master_goal_id"] = goal_obj.goal_id
        graph.context["master_domains"] = list(goal_obj.domain_class)
        graph.context["constraints"] = list(goal_obj.constraints or [])

        # ── Step 8: ASSIGN_OWNERS ─────────────────────────────────
        self._assign_agents(graph, goal_obj)
        # ── Step 9: SECURITY_CHECK ───────────────────────────────
        all_clear, blocked_ids = self._security_gate.check_graph(graph)
        if not all_clear:
            yield {
                "type": "security_blocked",
                "blocked_tasks": blocked_ids,
                "message": f"Security gate ne {len(blocked_ids)} high-risk task(s) block kiye. Authorization chahiye.",
            }
            return

        # ── Steps 10-11: PROMPT_CREATOR + VALIDATE ───────────────
        if stop_event and stop_event.is_set():
            graph.context["status"] = "PAUSED"
            graph.save_checkpoint("interaction_closed")
            yield {"type": "event", "event": "TASK_PAUSED", "task_id": graph.task_id}
            return
        yield {
            "type": "event", "event": "PLAN_CREATED", "graph_id": graph.task_id,
            "total_tasks": len(graph.nodes),
            "tasks": [n.to_dict() for n in graph.nodes.values()],
        }
        self._enhance_packets_via_prompt_creator(graph, session_id=session_id)
        rejected = [n.task_id for n in graph.nodes.values() if n.params.get("rejection_status")]
        yield {"type": "event", "event": "PACKETS_REJECTED" if rejected else "PACKETS_VALIDATED",
               "task_count": len(graph.nodes), "rejected_tasks": rejected}

        # ── Steps 12-25: DISPATCH + MONITOR + VERIFY + RECOVER ───
        try:
            from modules.nova_context_engine import get_target_memory, ConversationState
            get_target_memory().get_active_context(session_id).transition_state(ConversationState.EXECUTING, "Executing DAG")
        except Exception:
            pass

        # Delegate to NovaOrchestrator which already implements the full
        # execute_graph loop with recovery, replanning, and TVA integration.
        orchestrator = self._get_orchestrator()
        urgent = interrupt_type == InterruptionType.PRIORITY
        registered = self._multitasking.register_goal(goal_obj.goal_id, goal_obj.goal, session_id,
                                         priority=TaskPriority.HIGH if urgent else TaskPriority.NORMAL, graph=graph)
        # The worker graph finishing is not the Master's final acceptance.
        # Keep its terminal event internal so stream consumers cannot stop
        # before the certificate and session context have been persisted.
        worker_finished = False
        worker_success = False
        finalize_result = {"passed": False}
        try:
            if urgent:
                from modules.nova_task_scheduler import get_task_scheduler
                get_task_scheduler().preempt_for_priority(run_id, urgent_priority="HIGH")
            for event in orchestrator.execute_graph(graph):
                if event.get("event") == "PLAN_CREATED":
                    continue
                if event.get("event") == "GOAL_COMPLETED":
                    worker_finished = True
                if event.get("type") == "done":
                    worker_success = event.get("success") is True
                    continue
                if worker_finished and event.get("type") == "sentence":
                    continue
                yield event
            if not (stop_event and stop_event.is_set()):
                result = orchestrator.finalize_goal(goal_obj.goal, graph)
                if isinstance(result, dict):
                    finalize_result = {**result, "passed": worker_success and result.get("passed") is True}
        except Exception:
            logger.exception("[MASTER_PLANNER] Worker or verification interrupted for %s", graph.task_id)
            # Never replay a step after an exception with unknown side effects.
            for node in graph.nodes.values():
                if node.status in ("RUNNING", "VERIFYING"):
                    node.status = "NEEDS_USER"
                    node.error_class = "WORKER_CRASHED"
        finally:
            if registered:
                self._multitasking.detach_worker(registered)
            if urgent:
                try:
                    from modules.nova_task_scheduler import get_task_scheduler
                    get_task_scheduler().resume_preempted(run_id)
                except Exception:
                    logger.exception("[MASTER_PLANNER] Failed to restore preempted goals")
        if stop_event and stop_event.is_set():
            self._multitasking.pause_goal(goal_obj.goal_id)
            return

        # ── Steps 26-28: FINAL_ACCEPTANCE + TVA + CERTIFICATE ────
        cancelled = graph.cancelled or any(n.status == "CANCELLED" for n in graph.nodes.values())
        if cancelled:
            finalize_result["passed"] = False
        certificate = self._issue_completion_certificate(goal_obj, graph, finalize_result)
        status = "CANCELLED" if cancelled else ("COMPLETED" if certificate.is_success else "INCOMPLETE")
        graph.context["status"] = status
        certificate.final_state["context"]["status"] = status
        try:
            from modules.nova_resume import get_resume_manager
            store = get_resume_manager().task_store
            store.save_task(graph.task_id, graph.goal, status, graph.to_dict())
            if status in ("COMPLETED", "CANCELLED"):
                store.update_status(graph.task_id, status)
        except Exception:
            logger.exception("[MASTER_PLANNER] Could not save final graph %s", graph.task_id)
            certificate.unresolved_risks.append("CHECKPOINT_SAVE_FAILED")
            if not cancelled:
                certificate.final_verification_status = "PARTIAL"
                status = graph.context["status"] = "INCOMPLETE"
                certificate.final_state["context"]["status"] = status
        try:
            from modules.memory import get_memory_manager
            get_memory_manager().record_episodic_event(
                event_type="task_completed" if certificate.is_success else "task_incomplete",
                summary=f"Goal '{graph.goal}' finished with status {status}",
                details={"summary": graph.summary(), "success": certificate.is_success, "status": status},
                task_id=graph.task_id, success=certificate.is_success, importance=4,
            )
        except Exception:
            logger.exception("[MASTER_PLANNER] Could not save task event %s", graph.task_id)
        self._update_session_context(session_id, goal_obj, certificate)
        yield {"type": "event", "event": "COMPLETION_CERTIFICATE", "certificate": certificate.to_dict()}

        # ── Step 29: USER_RESPONSE ───────────────────────────────
        if certificate.is_success:
            yield {
                "type": "sentence",
                "text": "Ho gaya Sir! Sab kuch verify ho gaya — task complete hai.",
            }
            terminal_event = {"type": "done", "success": True, "certificate": certificate.to_dict()}
        else:
            reason = "Task cancel ho gaya." if cancelled else self._failure_message(graph, finalize_result)
            if "CHECKPOINT_SAVE_FAILED" in certificate.unresolved_risks:
                reason = "Progress save nahi ho payi. Dobara chalane se pehle output check karna hoga."
            yield {"type": "sentence", "text": reason}
            terminal_event = {
                "type": "done",
                "success": False,
                "error": reason,
                "certificate": certificate.to_dict(),
                "unresolved_risks": certificate.unresolved_risks,
            }
        terminal_event["status"] = status

        logger.info(
            "[MASTER_PLANNER] Run %s complete. Status: %s | Score: %.2f",
            run_id, certificate.final_verification_status, certificate.overall_score
        )
        yield terminal_event

    def resume(self, task_id, session_id="default", stop_event=None):
        """Continue the saved DAG; never reconstruct its goal as a new plan."""
        from modules.nova_resume import get_resume_manager
        mgr = get_resume_manager()
        saved = mgr.task_store.get_task(task_id)
        is_dev_graph = bool(saved and any(
            n.get("tool") == "develop_project"
            for n in (saved.get("graph", {}).get("nodes", {}) or {}).values()
        ))
        def accept(graph):
            goal = GoalObject(goal=graph.goal, goal_id=graph.context.get("master_goal_id") or graph.task_id,
                              domain_class=graph.context.get("master_domains", []))
            result = self._get_orchestrator().finalize_goal(graph.goal, graph)
            certificate = self._issue_completion_certificate(goal, graph, result)
            self._update_session_context(session_id, goal, certificate)
            return {"success":certificate.is_success, "certificate":certificate.to_dict()}
        yield from mgr.resume_task(task_id, stop_event=stop_event, acceptance=accept, explicit_retry=is_dev_graph)

    # ── Step 2-3: Goal Understanding ─────────────────────────────

    def _understand(self, user_message: str, session_id: str) -> GoalObject:
        """
        Converts user message into structured GoalObject.
        Uses NovaConversationEngine if available, falls back to GoalModel extraction.
        Cognitive OS 5.0: Enhanced with Goal vs Entity disambiguation and Intent Simulator.
        """
        session_ctx = self._session_contexts.get(session_id, {})

        # 5.0 Goal vs Entity Disambiguation (Spec Section 8)
        domains_override = None
        target_app_override = None
        try:
            from modules.nova_intent_simulator import get_intent_simulator, GoalVsEntityDisambiguator
            action_type, entity = GoalVsEntityDisambiguator.disambiguate(user_message)
            sim_res = get_intent_simulator().simulate(user_message, session_ctx)
            cand = sim_res.chosen
            logger.info("[MASTER_PLANNER] 5.0 Intent: %s", sim_res.diagnostic_string)
            if cand.target_type == "CODE_PROJECT":
                domains_override = ["CODE"]
                target_app_override = None  # Do NOT open desktop app when asked to build/code!
            elif cand.intent == "OPEN_APP" and cand.target_type == "LOCAL_APPLICATION":
                domains_override = ["SYSTEM"]
                target_app_override = cand.target
        except Exception as _sim_e:
            logger.debug("[MASTER_PLANNER] 5.0 Intent disambiguation note: %s", _sim_e)

        try:
            from modules.nova_conversation_engine import get_conversation_engine
            ce = get_conversation_engine()
            res = ce.understand(user_message, session_ctx, session_id=session_id)
            if domains_override:
                res.domain_class = domains_override
            if target_app_override is not None:
                res.target_application = target_app_override
            return res
        except Exception as e:
            logger.debug("[MASTER_PLANNER] ConversationEngine note: %s", e)

        # Fallback: use existing GoalModel extraction from nova_goal_planner
        try:
            from modules.nova_goal_planner import extract_goal_model
            gm = extract_goal_model(user_message)
            domain_class = domains_override or self._classify_domain(user_message)
            target_app = target_app_override if target_app_override is not None else gm.target_application
            return GoalObject(
                goal=user_message,
                user_input=user_message,
                environment=target_app or "",
                domain_class=domain_class,
                target_application=target_app,
                target_files=gm.target_files,
                constraints=gm.constraints,
                verification_required=gm.verification_requirement,
                risk_level=gm.risk_level,
            )
        except Exception as e2:
            logger.debug("[MASTER_PLANNER] GoalModel extraction note: %s", e2)
            return GoalObject(goal=user_message, user_input=user_message)

    def _classify_domain(self, text: str) -> List[str]:
        """
        Domain classifier — Spec Section 9 + GAP-8.
        Returns list of applicable domains: INFORMATION/WEB/CODE/FILE/DATA/etc.
        Enhanced with Hinglish coding keywords for better Developer Agent routing.
        """
        t = text.lower()
        domains = []

        # CODE — most specific first to avoid false positives
        # Matches: programming language + action verb, OR explicit code keywords
        _LANG_KEYWORDS = ["python", "javascript", "js", "typescript", "ts", "react",
                          "node", "flask", "django", "fastapi", "c++", "java",
                          "rust", "go", "golang", "html", "css", "sql", "php",
                          "swift", "kotlin", "ruby", "rails", "vue", "angular",
                          "website", "web app", "webapp", "web-app", "e-commerce", "ecommerce",
                          "portfolio", "frontend", "backend", "fullstack"]
        _CODE_ACTIONS = ["bana", "banao", "banana", "create", "build", "make", "write",
                         "likh", "likho", "implement", "develop", "debug",
                         "fix", "run", "execute", "chalao", "test", "compile", "design"]
        _EXPLICIT_CODE = ["code", "program", "script", "function", "class",
                          "bug", "error fix", "refactor", "api", "algorithm",
                          "calculator", "app banao", "project banao", "website banao",
                          "site banao", "web app banao", "page banao", "frontend banao"]

        has_lang = any(k in t for k in _LANG_KEYWORDS)
        has_action = any(k in t for k in _CODE_ACTIONS)
        has_explicit = any(k in t for k in _EXPLICIT_CODE)

        if has_lang or has_explicit or (has_action and any(k in t for k in ["python", "js", "code", "script", "program", "project", "website", "site", "app", "page"])):
            domains.append("CODE")

        if any(k in t for k in ("search", "find", "research", "internet", "google", "bing")) or (("web" in t or "browser" in t) and "CODE" not in domains):
            domains.append("WEB")
        if any(k in t for k in ("excel", "spreadsheet", "csv", "chart", "dashboard", "data")):
            domains.append("DATA")
        if any(k in t for k in ("file", "folder", "document", "pdf", "report", "create")):
            # Only add FILE if CODE not already dominant
            if "CODE" not in domains:
                domains.append("FILE")
        if any(k in t for k in ("email", "send", "whatsapp", "message", "communicate")):
            domains.append("COMMUNICATION")
        if any(k in t for k in ("open", "launch", "close", "screenshot", "calculator", "notepad", "chalao", "kholo")):
            if "CODE" not in domains:  # Don't override CODE with SYSTEM
                domains.append("SYSTEM")
        if any(k in t for k in ("database", "sql", "query", "db", "table")):
            domains.append("DATABASE")
        if any(k in t for k in ("deploy", "build", "docker", "server", "cloud", "ci")):
            domains.append("DEPLOYMENT")
        if any(k in t for k in ("image", "picture", "photo", "generate image")):
            domains.append("IMAGE")
        if any(k in t for k in ("video", "mp4", "record", "caption")):
            domains.append("VIDEO")
        if any(k in t for k in ("finance", "stock", "money", "investment", "portfolio")):
            domains.append("FINANCE")
        if not domains:
            domains.append("INFORMATION")
        if len(domains) > 1:
            domains.append("MULTI-DOMAIN")
        return domains

    def _needs_clarification(self, goal: GoalObject, user_message: str, session_id: str) -> bool:
        """
        Returns True only when ambiguity materially changes the outcome.
        Do NOT ask for easily-resolvable references (use session context first).
        Spec Section 8: Ask only when 5+ equally plausible targets exist.
        """
        # If we have no goal at all
        if not goal.goal or len(goal.goal.strip()) < 3:
            return True
        # Single-word ambiguous pronouns with no session context
        session_ctx = self._session_contexts.get(session_id, {})
        vague_only = goal.goal.strip().lower() in ("it", "that", "this", "isko", "usko", "ye")
        if vague_only and not session_ctx.get("current_target"):
            return True
        return False


    # ── Scope Enforcement: Project Resolution & Constraint Extraction ──

    @staticmethod
    def _matches_name(requested_name, project_name, workspace):
        return requested_name.casefold() in {
            str(project_name or "").strip().casefold(), Path(workspace or "").name.casefold()
        }

    def _resolve_existing_project(self, goal_obj: GoalObject, session_id: str):
        """
        Check if the user's goal references an existing project.
        Returns (ProjectRecord, workspace_path) or (None, None).
        Prevents duplicate folder creation by reusing existing project directories.
        """
        try:
            from modules.nova_project_memory import get_project_memory_store
            store = get_project_memory_store()

            msg = goal_obj.goal.lower()

            # If user explicitly says "new" / "naya" / "nayi", skip reuse
            if re.search(r'\b(?:new|naya|nayi|nai|alag)\b', msg, re.I):
                logger.info("[SCOPE_ENFORCE] User explicitly requested NEW project — skipping reuse")
                return None, None

            from modules.nova_goal_planner import _extract_name, explicit_project_name
            explicit = explicit_project_name(goal_obj.goal)
            # 1. Check active project for this session
            active = store.get_active_for_session(session_id)
            if not active:
                recent_projects = [p for p in store.get_recent(limit=10) if p.workspace_path and Path(p.workspace_path).is_dir()]
                for candidate in recent_projects:
                    if (self._matches_name(explicit, candidate.name, candidate.workspace_path) if explicit
                            else self._goal_matches_project(msg, candidate)):
                        active = candidate
                        break
            if active and active.workspace_path:
                active_path = Path(active.workspace_path)
                if active_path.exists() and active_path.is_dir():
                    # Check if goal seems to reference this project
                    if (self._matches_name(explicit, active.name, active.workspace_path) if explicit
                            else self._goal_matches_project(msg, active)):
                        logger.info("[SCOPE_ENFORCE] Reusing active session project: %s at %s",
                                    active.name, active.workspace_path)
                        return active, active.workspace_path

            # 2. Search by keywords from the goal
            proj_name = _extract_name(goal_obj.goal)
            if proj_name:
                matches = store.find_by_name(proj_name, limit=30 if explicit else 3)
                for match in matches:
                    if explicit and not self._matches_name(explicit, match.name, match.workspace_path):
                        continue
                    if match.workspace_path and Path(match.workspace_path).is_dir():
                        logger.info("[SCOPE_ENFORCE] Found existing project '%s' at %s",
                                    match.name, match.workspace_path)
                        return match, match.workspace_path

            # 3. Check if the target directory already exists on disk
            if proj_name:
                desktop = Path(os.path.expanduser("~")) / "Desktop" / proj_name
                if desktop.exists() and desktop.is_dir():
                    # Check ProjectMemoryStore for this path
                    existing = store.find_by_workspace(str(desktop))
                    if existing:
                        logger.info("[SCOPE_ENFORCE] Found project at existing path: %s", desktop)
                        return existing, str(desktop)
                    else:
                        # Directory exists but no project record — still reuse the directory
                        logger.info("[SCOPE_ENFORCE] Directory exists on disk, reusing: %s", desktop)
                        return None, str(desktop)

            return None, None
        except Exception as e:
            logger.debug("[SCOPE_ENFORCE] Project resolution error: %s", e)
            return None, None

    def _goal_matches_project(self, goal_lower: str, project) -> bool:
        """Check if a goal text plausibly refers to a project."""
        if not project or not project.name:
            return False
        pname = project.name.lower().replace("_", " ").replace("-", " ")
        # Direct name match
        if pname in goal_lower or any(w in goal_lower for w in pname.split() if len(w) > 3):
            return True
        # Project type match
        if project.project_type and project.project_type in goal_lower:
            return True
        # Referential language ("isme", "usme", "isi mein", "continue", "modify")
        if re.search(r'\b(?:isme|usme|isi|usi|modify|update|change|fix|continue|resume|rewrite)\b', goal_lower):
            return True
        return False

    def _extract_scope_constraints(self, user_message: str) -> Dict[str, Any]:
        """
        Extract numerical and scope constraints from the user's message.
        Prevents the planner from creating more folders/files than requested.
        """
        constraints = {}
        msg = user_message.lower()

        # Folder count: "ek folder", "one folder", "1 folder", "single folder"
        folder_match = re.search(
            r'\b(?:ek|one|1|single|sirf\s+ek|only\s+one|bas\s+ek)\s+(?:folder|directory|project)\b',
            msg, re.I
        )
        if folder_match:
            constraints["max_folders"] = 1

        # Explicit folder name
        name_match = re.search(
            r'\b(?:named?|naam|called)\s+["\']?(\w[\w\-]*)["\']?',
            msg, re.I
        )
        from modules.nova_goal_planner import explicit_project_name
        explicit = explicit_project_name(user_message)
        if explicit or name_match:
            constraints["folder_name"] = explicit or name_match.group(1)

        # "inside it" / "iske andar" — single root constraint
        if re.search(r'\b(?:inside\s+it|iske?\s+andar|uske?\s+andar|same\s+folder|isi\s+mein)\b', msg, re.I):
            constraints["single_root"] = True

        # File count: "ek file", "one file"
        file_match = re.search(
            r'\b(?:ek|one|1|single|sirf\s+ek)\s+(?:file|page)\b',
            msg, re.I
        )
        if file_match:
            constraints["max_files"] = 1

        if constraints:
            logger.info("[SCOPE_ENFORCE] Extracted constraints: %s", constraints)

        return constraints

    # ── Simple Task Fast Execution ────────────────────────────────────

    def _simple_edit_graph(self, goal: GoalObject, message: str, workspace: str):
        """Plan one explicit modification to a known project without a second LLM plan."""
        if not re.search(
            r"\b(?:color|colour|rang|background|bg|font|size|border|margin|padding|width|height|"
            r"heading|title|text|content|css|style)\b"
            r".*\b(?:change|update|fix|badal|badlo|set|rakh|improve|enhance|polish|behtar)\b",
            message, re.I
        ):
            return None
        if not Path(workspace).is_absolute() or not Path(workspace).is_dir():
            return None
        from modules.nova_orchestrator import TaskGraph, TaskNode
        graph = TaskGraph(goal.goal)
        graph.goal_model = goal.to_dict()
        graph.context["project_path"] = workspace
        from modules.agents.coding import ProjectDiscovery
        project = ProjectDiscovery().discover(workspace)
        checks = {key: project[key] for key in ("test_command", "build_command") if project.get(key)}
        graph.add(TaskNode(
            task_id=f"{graph.task_id}_edit", goal=goal.goal, description=message,
            tool="develop_project", agent_id="developer_agent", target=workspace,
            params={"workspace": workspace, "task_type": "fix", "single_site_root": True, **checks,
                    "requirements": [message, "Edit the existing project in place and preserve unrelated files."]},
            required_locks=["PROJECT:" + workspace], max_retries=0,
            checkpoint_name="edit_verified",
        ))
        return graph

    # ── Task Complexity Classifier ──────────────────────────────────

    def _classify_complexity(self, goal_obj: GoalObject, user_message: str) -> str:
        """
        Classify task complexity to determine execution strategy.
        Returns: "SIMPLE" | "MEDIUM" | "COMPLEX"
        
        SIMPLE: Single file edit, color change, text change, add one element.
                Skips full DAG decomposition. Direct tool call.
        MEDIUM: Standard project creation, multi-file changes. Normal planning.
        COMPLEX: Multi-domain, multi-step, deployment, refactoring. Full 30-step loop.
        """
        msg = user_message.lower()
        word_count = len(msg.split())

        # SIMPLE indicators
        simple_patterns = [
            # Single file modifications
            r'\b(?:color|colour|rang)\s+(?:change|badal|badlo)',
            r'\b(?:font|size|text)\s+(?:change|badal|badlo|bada|chhota)',
            r'\b(?:heading|title|naam|name)\s+(?:change|badal|badlo)',
            r'\b(?:add|daal|daalo|jod)\s+(?:ek|one|1)?\s*(?:button|link|image|paragraph|section)',
            r'\b(?:background|bg)\s+(?:change|badal)',
            r'\b(?:css|style)\s+(?:change|update|fix|badal|improve|enhance|polish)',
            r'\b(?:ek|one|1)\s+(?:line|word|text|element)\s+(?:change|add|remove|delete|hatao|badal)',
            r'\b(?:sirf|just|only|bas)\s+',  # "sirf ye change karo" = SIMPLE
            r'\btypo\s+fix\b',
            r'\b(?:rename|naam\s+badal)\b',
        ]

        # COMPLEX indicators
        complex_patterns = [
            r'\b(?:full|complete|poora|entire|puri)\s+(?:website|app|project|system)',
            r'\b(?:e-?commerce|ecommerce|dashboard|admin\s+panel|cms)\b',
            r'\b(?:database|api|backend|server|deploy|docker|ci/cd)\b',
            r'\b(?:authentication|login|signup|oauth|jwt)\b',
            r'\b(?:multi|multiple|bahut|kayi)\s+(?:page|file|component|module)',
            r'\b(?:refactor|restructure|migrate|redesign)\b',
            r'\b(?:test\s+suite|integration|end.to.end|performance)\b',
        ]

        import re

        # Check SIMPLE
        is_simple = False
        for pat in simple_patterns:
            if re.search(pat, msg, re.I):
                is_simple = True
                break

        # Check COMPLEX
        is_complex = False
        for pat in complex_patterns:
            if re.search(pat, msg, re.I):
                is_complex = True
                break

        # Word count heuristic
        if word_count <= 8 and not is_complex:
            is_simple = True
        if word_count >= 30:
            is_complex = True

        # Domain count
        domains = goal_obj.domain_class or []
        if len([d for d in domains if d != "MULTI-DOMAIN"]) >= 3:
            is_complex = True

        if is_complex:
            result = "COMPLEX"
        elif is_simple and not is_complex:
            result = "SIMPLE"
        else:
            result = "MEDIUM"

        logger.info("[COMPLEXITY] Classified '%s...' as %s (words=%d, domains=%s)",
                    user_message[:40], result, word_count, domains)
        return result

    def _build_clarification(self, goal: GoalObject) -> str:
        return f"Sir, '{goal.user_input}' ke baare mein thoda aur bataiye — kya karna chahte hain exactly?"

    # ── Step 6-7: Decomposition ───────────────────────────────────

    def _decompose_goal(self, goal_obj: GoalObject, workspace_override=None) -> Optional[Any]:
        """Reject malformed plans before any action and try local rules once."""
        try:
            from modules.nova_goal_planner import NovaGoalPlanner
            planner = NovaGoalPlanner()
            graph = planner.plan(goal_obj.goal, workspace_override) if workspace_override else planner.plan(goal_obj.goal)
            if self._valid_graph(graph):
                graph.goal_model = goal_obj.to_dict()
                return graph
        except Exception as exc:
            logger.warning("[MASTER_PLANNER] Could not create plan: %s", exc)
        return self._build_adaptive_fallback_graph(goal_obj, workspace_override)

    @staticmethod
    def _valid_graph(graph):
        if (not graph or not graph.nodes or graph.detect_deadlock() or
                len(graph.order) != len(graph.nodes) or set(graph.order) != set(graph.nodes)):
            return False
        for node in graph.nodes.values():
            if any(dep not in graph.nodes for dep in node.dependencies):
                return False
            condition = node.conditions if isinstance(node.conditions, dict) else {}
            if condition.get("task_id") and condition["task_id"] not in graph.nodes:
                return False
        return True

    def _enforce_scope_constraints(self, graph, constraints: Dict[str, Any], workspace_override=None):
        """
        Post-decomposition validation: ensures the plan respects user's explicit constraints.
        Removes extra create_directory nodes if max_folders is exceeded.
        """
        try:
            max_folders = constraints.get("max_folders")
            if max_folders is not None:
                # Count create_directory nodes
                dir_nodes = [
                    nid for nid, node in graph.nodes.items()
                    if getattr(node, "tool", "") == "create_directory"
                ]
                if len(dir_nodes) > max_folders:
                    logger.warning(
                        "[SCOPE_ENFORCE] Plan has %d create_directory nodes but user requested max %d. Removing extras.",
                        len(dir_nodes), max_folders
                    )
                    # Keep only the first max_folders directory creation nodes
                    excess = dir_nodes[max_folders:]
                    for nid in excess:
                        # Remove node and update dependencies
                        if nid in graph.nodes:
                            del graph.nodes[nid]
                            graph.order.remove(nid)
                            # Update other nodes that depended on removed node
                            for other_nid, other_node in graph.nodes.items():
                                deps = getattr(other_node, "dependencies", [])
                                if nid in deps:
                                    deps.remove(nid)
                                    # Re-link to the kept directory node if applicable
                                    if other_nid != dir_nodes[0] and dir_nodes[0] not in deps and dir_nodes[0] in graph.nodes:
                                        deps.append(dir_nodes[0])

            # Enforce single_root constraint
            if constraints.get("single_root") and workspace_override:
                # Make sure all file operations target the same root
                for nid, node in graph.nodes.items():
                    params = getattr(node, "params", {}) or {}
                    path = params.get("path", "")
                    if path and not path.startswith(workspace_override):
                        # Rewrite path to be under workspace_override
                        basename = os.path.basename(path)
                        params["path"] = f"{workspace_override}/{basename}"
                        logger.info("[SCOPE_ENFORCE] Rewrote path %s -> %s", path, params["path"])

        except Exception as e:
            logger.debug("[SCOPE_ENFORCE] Constraint enforcement error: %s", e)

        return graph

    def _build_adaptive_fallback_graph(self, goal_obj: GoalObject, workspace_override=None) -> Optional[Any]:
        """Use matching local workflows only. Never substitute a starter file or arbitrary app."""
        try:
            from modules.nova_orchestrator import TaskGraph, TaskNode
            from modules.nova_goal_planner import _rule_based_plan
            graph = TaskGraph(goal_obj.goal)
            graph.goal_model = goal_obj.to_dict()
            for raw in _rule_based_plan(goal_obj.goal, workspace_override):
                params = raw.get("params") or {}
                node = TaskNode.from_dict({
                    **raw, "goal": goal_obj.goal,
                    "target": raw.get("target") or params.get("path") or params.get("window") or "",
                })
                if node.task_id in graph.nodes:
                    return None
                graph.add(node)
            if (not graph.nodes and goal_obj.target_application and "SYSTEM" in goal_obj.domain_class
                    and re.fullmatch(r"\s*(?:(?:open|launch)\s+.+|.+\s+kholo)\s*", goal_obj.goal, re.I)):
                graph.add(TaskNode(
                    task_id="open", goal=goal_obj.goal, description=goal_obj.goal,
                    tool="open_app", params={"app": goal_obj.target_application},
                ))
            return graph if self._valid_graph(graph) else None
        except Exception as exc:
            logger.warning("[MASTER_PLANNER] No safe fallback plan: %s", exc)
            return None

    # ── Step 8: Agent Assignment ───────────────────────────────────

    # Native steps require the exact params and output contract of ToolDispatcher.
    # A parent research goal must not turn "open_note" into another search.
    _NATIVE_TOOLS = frozenset({
        "create_directory", "create_folder", "open_note", "write_file", "create_file",
        "read_file", "view_file", "open_vscode", "open_explorer", "open_folder",
        "open_app", "launch_app", "check_capability", "verify_capability",
        "focus_window", "app_input", "type_text", "key_press", "key_combo",
        "read_calculator_result", "read_calc", "preview_project", "open_website",
        "open_url", "open_tab", "open_tabs", "list_files", "verify_path",
        "verify_process", "verify_output", "wait", "browser_action", "browser_control",
        "screen_observe", "observe_screen", "project_inspect", "inspect_project",
        "revalidate_memory", "revalidate_state", "run_code", "run_python",
    })

    def _assign_agents(self, graph: Any, goal_obj: GoalObject) -> None:
        """Assign a tool's owner first. Only infer from the parent for unknown tools."""
        for node in graph.nodes.values():
            if node.tool in self._NATIVE_TOOLS:
                node.agent_id = "action_engine"
                continue
            domain = self._tool_to_domain(node.tool)
            if domain is None:
                if node.agent_id and node.agent_id != "none":
                    continue
                domain = goal_obj.domain_class[0] if goal_obj.domain_class else "SYSTEM"
            agent_id = self._capability_router.route(domain, node.description)
            if agent_id:
                node.agent_id = agent_id

    def _tool_to_domain(self, tool: str) -> Optional[str]:
        return {
            "web_search": "RESEARCH", "search_web": "RESEARCH", "research_report": "RESEARCH",
            "run_command": "SYSTEM", "run_cmd": "SYSTEM", "cmd": "SYSTEM",
            "run_powershell": "SYSTEM", "powershell": "SYSTEM", "move_files": "SYSTEM",
            "develop_project": "CODE",
            "qa_project": "TESTING", "run_tests": "TESTING",
            "analyze_data": "DATA", "create_chart": "DATA", "create_excel": "DATA",
            "send_email": "COMMUNICATION", "send_whatsapp": "COMMUNICATION",
            "query_database": "DATABASE", "sql_query": "DATABASE",
            "generate_image": "IMAGE", "generate_video": "VIDEO",
            "create_report": "FILE", "create_pdf": "FILE",
            "deploy_app": "DEPLOYMENT", "docker_build": "DEPLOYMENT",
        }.get(tool)

    # ── Steps 10-11: Prompt Creator Enhancement ────────────────────

    def _enhance_packets_via_prompt_creator(self, graph: Any, session_id: str = "default") -> None:
        """
        Routes each specialist task through PromptCreatorAgent to produce
        specialist-optimized task packets (Spec Sections 16-18, GAP-2).
        Gracefully skips if PromptCreator unavailable.
        Injects ActiveContext (requirements, constraints, project, goal) into inputs.
        """
        try:
            from modules.agents.prompt_creator import PromptCreatorAgent
            from modules.nova_context_engine import get_target_memory
            pc = PromptCreatorAgent()
            actx = get_target_memory().get_active_context(session_id)
            requirements = list(getattr(actx, "requirements", []))
            neg_constraints = list(getattr(actx, "negative_constraints", []))
            if getattr(actx, "current_goal", "") != graph.goal:
                requirements, neg_constraints = [], []
            model = getattr(graph, "goal_model", {}) or {}
            if isinstance(model, dict):
                for constraint in model.get("constraints") or []:
                    if constraint not in neg_constraints:
                        neg_constraints.append(constraint)

            for node in graph.nodes.values():
                if not node.agent_id or node.agent_id in ("", "none", "action_engine"):
                    continue
                try:
                    node_inputs = {**(getattr(node, "inputs", {}) or {}), **node.params}
                    node_inputs.update(tool=node.tool, overall_goal=graph.goal, session_id=session_id,
                                       dependencies=list(node.dependencies))
                    if node.target:
                        node_inputs["target"] = node.target
                    if requirements and not node_inputs.get("requirements"):
                        node_inputs["requirements"] = requirements
                    project = (node_inputs.get("workspace") or node_inputs.get("system_under_test")
                               or graph.context.get("project_path"))
                    if project:
                        node_inputs.setdefault("project_path", project)

                    # Inject known-good operational strategy from AgentStrategyMemory
                    try:
                        from modules.memory import get_memory_manager
                        mm = get_memory_manager()
                        tool_name = node.tool or ""
                        domain_name = getattr(node, "domain", "general")
                        pref_strat = mm.get_preferred_agent_strategy(node.agent_id, domain_name, tool_name)
                        if pref_strat:
                            node_inputs["preferred_strategy"] = pref_strat
                    except Exception:
                        pass

                    if hasattr(pc, "enhance_task_node"):
                        pc.enhance_task_node(node)
                    elif hasattr(pc, "create_task_packet"):
                        enhanced = pc.create_task_packet({
                            "task_id": node.task_id,
                            "goal_id": graph.task_id,
                            "objective": node.description,
                            "agent_id": node.agent_id,
                            "tool": node.tool,
                            "context": node_inputs,
                            "dependencies": list(node.dependencies),
                            "timeout": node.timeout,
                            "retry_policy": {"max_retries": node.max_retries, **node.retry_policy},
                            "constraints": neg_constraints,
                            "risk_level": getattr(node, "risk", "LOW"),
                            "expected_result": node.expected_result or "",
                        }, target_agent_id=node.agent_id)
                        if enhanced:
                            enh_dict = enhanced.to_dict() if hasattr(enhanced, "to_dict") else (enhanced if isinstance(enhanced, dict) else {})
                            if hasattr(enhanced, "to_agent_assignment_packet"):
                                ctx_info = enhanced.to_agent_assignment_packet().context
                            else:
                                ctx_info = enh_dict.get("context", {})
                            if enh_dict.get("status") != "APPROVED":
                                ctx_info["rejection_status"] = enh_dict.get("status", "INVALID_PACKET")
                                ctx_info["rejection_reason"] = "; ".join(enh_dict.get("validation_issues", []))
                            if hasattr(node, "inputs") and isinstance(node.inputs, dict):
                                node.inputs.update(ctx_info)
                            if hasattr(node, "params") and isinstance(node.params, dict):
                                node.params.update(ctx_info)
                except Exception as ne:
                    logger.debug("[MASTER_PLANNER] PromptCreator note for %r: %s", node.task_id, ne)
        except Exception as e:
            logger.debug("[MASTER_PLANNER] PromptCreator not available: %s", e)

    # ── Steps 26-28: Completion Certificate ───────────────────────

    @staticmethod
    def _failure_message(graph, result):
        """Describe the first cause without speaking provider logs, paths or commands."""
        nodes = list(graph.nodes.values())
        node = next((n for n in nodes if n.status in ("FAILED", "NEEDS_USER")), None)
        if node is None:
            proof = result.get("graph_verification") or {}
            rejected = set(proof.get("failed_nodes") or []) | set(proof.get("unverified_nodes") or [])
            node = next((n for n in nodes if n.task_id in rejected or n.status != "SUCCESS"), None)
        if node is None:
            return "Steps chal gaye, lekin final result verify nahi hua. Output dobara check karna hoga."
        label = {
            "develop_project": "Project code", "qa_project": "Project tests",
            "preview_project": "Website preview", "verify_path": "File verification",
            "write_file": "File save", "open_note": "Notes kholne",
            "research_report": "Research", "create_directory": "Folder banane",
            "open_app": "App kholne", "run_command": "Command",
        }.get(node.tool, f"Step {nodes.index(node) + 1}")
        data = node.actual_result or node.result or {}
        data = data if isinstance(data, dict) else {}
        codes = {str(c).upper() for c in (node.error_class, node.status, data.get("error_code"),
                                         data.get("status"), node.params.get("rejection_status"))}
        if "WORKER_CRASHED" in codes or "AGENT_CRASH" in codes:
            reason = "worker ruk gaya. Dobara chalane se pehle output check karna hoga."
        elif codes & {"AUTHORIZATION_REQUIRED", "BLOCKED_BY_SECURITY", "NEEDS_USER", "PERMISSION_DENIED"}:
            reason = "aage badhne ke liye permission chahiye."
        elif codes & {"RATE_LIMIT", "SERVICE_UNAVAILABLE", "NETWORK_FAILURE", "TIMEOUT", "COMMAND_TIMEOUT"}:
            reason = "service se time par jawab nahi mila. Thodi der baad resume kar sakte ho."
        elif codes & {"AGENT_UNAVAILABLE", "BLOCKED_BY_CAPABILITY", "UNSUPPORTED_CAPABILITY", "RESOURCE_BUSY"}:
            reason = "required agent abhi available nahi hai."
        elif codes & {"FILE_NOT_FOUND", "PATH_INVALID", "MISSING_FILE", "WRONG_PATH"}:
            reason = "file ya folder nahi mila. Uski location check karni hogi."
        elif codes & {"AUTH_FAILURE", "AUTHENTICATION_FAILURE"}:
            reason = "service ka login verify nahi hua. Account settings check karni hongi."
        elif codes & {"DUPLICATE_DETECTED"}:
            reason = "same action pehle bheja gaya tha. Repeat karne se pehle result check karna hoga."
        elif node.tool == "develop_project":
            for key, step in (("builds_run", "build"), ("tests_run", "test")):
                runs = data.get(key)
                if isinstance(runs, list) and runs and isinstance(runs[-1], dict) and runs[-1].get("success") is False:
                    return f"Project ka {step} fail hua. Aage badhne se pehle {step} ka error fix karna hoga."
            reason = "code changes verify nahi hue. Project files check karni hongi."
        elif node.tool == "qa_project":
            reason = "test suite pass nahi hui. Test output check karna hoga."
        elif node.tool == "research_report":
            reason = "sources se jawab verify nahi hua."
        else:
            reason = "result verify nahi hua. Aage badhne se pehle output check karna hoga."
        return f"{label} mein dikkat aayi. {reason[0].upper()}{reason[1:]}"

    def _issue_completion_certificate(
        self,
        goal_obj: GoalObject,
        graph: Any,
        finalize_result: Dict[str, Any],
    ) -> TaskCompletionCertificate:
        """
        Issues the authoritative TaskCompletionCertificate.
        Only VERIFIED_SUCCESS if all mandatory tasks complete and TVA passes.
        """
        summary = graph.summary() if hasattr(graph, "summary") else {}
        # A recovered/replanned node may have stale entries in completed_tasks.
        # Use its final status when reporting or persisting unfinished work.
        completed = [nid for nid, n in graph.nodes.items() if n.status == "SUCCESS"]
        failed = [
            nid for nid, n in graph.nodes.items()
            if n.status in ("FAILED", "BLOCKED") and getattr(n, "critical", True)
        ] if hasattr(graph, "nodes") else []

        evidence = finalize_result.get("evidence", [])
        final_v_status = (finalize_result.get("graph_verification") or {}).get("status", "")
        passed = finalize_result.get("passed", False)

        incomplete = [nid for nid, node in graph.nodes.items()
                      if getattr(node, "critical", True) and node.status != "SUCCESS"]
        passed = passed is True and bool(graph.nodes) and not incomplete
        if passed and not failed:
            v_status = "VERIFIED_SUCCESS"
        elif summary.get("success", 0) > 0 and not passed:
            v_status = "PARTIAL"
        else:
            v_status = "VERIFIED_FAILURE"

        # A graph-only result cannot override failed physical goal acceptance.
        if final_v_status == "VERIFIED_FAILURE":
            v_status = "VERIFIED_FAILURE"

        total = summary.get("total", 1) or 1
        success_count = summary.get("success", 0)
        exec_score = round(success_count / total, 3)

        cert = TaskCompletionCertificate(
            goal=goal_obj.goal,
            goal_id=goal_obj.goal_id,
            acceptance_criteria=[f"All {total} tasks complete", "TVA verification passed"],
            completed_subtasks=completed,
            failed_subtasks=failed,
            evidence=evidence if isinstance(evidence, list) else [],
            final_verification_status=v_status,
            unresolved_risks=incomplete,
            final_state={
                "graph_id": graph.task_id,
                "agents_used": list(dict.fromkeys(
                    n.agent_id for n in graph.nodes.values() if n.agent_id and n.status in ("SUCCESS", "FAILED")
                )),
                "summary": summary,
                "unfinished_steps": [
                    {"task_id": nid, "tool": graph.nodes[nid].tool,
                     "agent": graph.nodes[nid].agent_id, "status": graph.nodes[nid].status,
                     "dependencies": list(graph.nodes[nid].dependencies)}
                    for nid in incomplete
                ],
                "context": {
                    k: v for k, v in (graph.context.items() if hasattr(graph, "context") else {}.items())
                    if isinstance(v, (str, int, float, bool)) or
                       (k in ("files_created", "files_modified") and isinstance(v, list)
                        and all(isinstance(path, str) for path in v))
                },
            },
            score={
                "understanding": 0.9,
                "planning": 0.9 if graph.nodes else 0.0,
                "execution": exec_score,
                "verification": 1.0 if v_status == "VERIFIED_SUCCESS" else 0.0,
                "reliability": exec_score,
                "safety": 1.0,
                "completion": 1.0 if v_status == "VERIFIED_SUCCESS" else exec_score,
            },
        )
        logger.info(
            "[MASTER_PLANNER] Certificate issued: status=%s | score=%.2f | success=%s",
            cert.final_verification_status, cert.overall_score, cert.is_success
        )
        return cert

    # ── Utilities ─────────────────────────────────────────────────

    def _get_orchestrator(self) -> Any:
        from modules.nova_orchestrator import get_orchestrator
        return get_orchestrator()

    def _update_session_context(
        self,
        session_id: str,
        goal_obj: GoalObject,
        certificate: TaskCompletionCertificate,
    ) -> None:
        """Persists session context for follow-up resolution and TargetMemory."""
        with self._lock:
            ctx = self._session_contexts.setdefault(session_id, {})
            ctx["last_goal"] = goal_obj.goal
            ctx["last_goal_id"] = goal_obj.goal_id
            ctx["last_domain"] = goal_obj.domain_class
            ctx["last_cert_status"] = certificate.final_verification_status
            ctx["last_completed"] = certificate.completed_subtasks
            ctx["last_graph_id"] = certificate.final_state.get("graph_id", "")
            ctx["last_unfinished"] = certificate.final_state.get("unfinished_steps", [])
            ctx["last_state"] = certificate.final_state.get("context", {})
            # Track project path for follow-up "isme" resolution
            final_state = certificate.final_state.get("context", {})
            project_path = final_state.get("project_path", "") or final_state.get("current_folder", "")
            if project_path:
                ctx["current_project"] = project_path

        # Complete in multitasking engine
        self._multitasking.complete_goal(goal_obj.goal_id, certificate)

        # ── Save to Episodic Task Store (persistent across restarts) ──
        try:
            from modules.nova_task_resume_engine import save_task_episode
            domain = (goal_obj.domain_class[0] if goal_obj.domain_class else "UNKNOWN")
            final_state = certificate.final_state.get("context", {})
            save_task_episode(
                goal=goal_obj.goal,
                task_name=self._make_task_name(goal_obj),
                status=certificate.final_verification_status.replace("VERIFIED_", ""),
                domain=domain,
                project_path=final_state.get("project_path", "") or final_state.get("current_folder", ""),
                project_language=final_state.get("language", ""),
                files_created=final_state.get("files_created", []) if isinstance(final_state.get("files_created"), list) else [],
                files_modified=final_state.get("files_modified", []),
                agents_used=certificate.final_state.get("agents_used", []),
                result_summary=certificate.final_verification_status,
                known_issues=certificate.unresolved_risks if isinstance(certificate.unresolved_risks, list) else [],
                unfinished_steps=[step["task_id"] for step in certificate.final_state.get("unfinished_steps", [])],
                verification_status=certificate.final_verification_status,
                session_id=session_id,
                episode_id=goal_obj.goal_id,
            )
            logger.info("[MASTER_PLANNER] Task episode saved: %s", goal_obj.goal_id)
        except Exception as e:
            logger.debug("[MASTER_PLANNER] Episodic save note: %s", e)

        # ── Write to Project Memory (persistent project context across restarts) ──
        try:
            from modules.nova_project_memory import writeback_task_memory
            writeback_task_memory(
                goal_text=goal_obj.goal,
                goal_id=goal_obj.goal_id,
                session_id=session_id,
                certificate=certificate.to_dict() if hasattr(certificate, "to_dict") else {
                    "is_success": certificate.is_success,
                    "final_verification_status": certificate.final_verification_status,
                    "final_state": certificate.final_state,
                    "completed_subtasks": certificate.completed_subtasks,
                    "failed_subtasks": certificate.failed_subtasks,
                },
                goal_obj=goal_obj,
            )
            logger.info("[MASTER_PLANNER] Project memory writeback completed for: %s", goal_obj.goal_id)
        except Exception as pm_err:
            logger.debug("[MASTER_PLANNER] Project memory writeback note: %s", pm_err)

        # Update TargetMemory & ActiveContext for live conversational continuity
        try:
            from modules.nova_context_engine import get_target_memory
            tm = get_target_memory()
            if goal_obj.target_application:
                tm.register_target("app", goal_obj.target_application, ownership=session_id)
            if goal_obj.target_files:
                for f in goal_obj.target_files:
                    tm.register_target("file", goal_obj.target_application or "system", resource_path=f, ownership=session_id)
            # Update ActiveContext
            actx = tm.get_active_context(session_id)
            actx.current_goal = goal_obj.goal
            actx.current_task_id = goal_obj.goal_id
            if project_path:
                actx.current_project = project_path
                actx.current_folder = project_path
                actx.current_target = project_path
            if goal_obj.target_application:
                actx.current_application = goal_obj.target_application
            if goal_obj.target_files:
                actx.current_file = goal_obj.target_files[-1]
            if certificate.is_success:
                actx.completed_actions.append({"goal": goal_obj.goal, "ts": time.time()})
                actx.last_result = {"status": "SUCCESS", "goal": goal_obj.goal}
            else:
                actx.failed_actions.append({"goal": goal_obj.goal, "ts": time.time()})
                actx.last_result = {"status": "FAILED", "goal": goal_obj.goal}
            tm.update_context(session_id=session_id)
        except Exception as te:
            logger.debug("[MASTER_PLANNER] TargetMemory update note: %s", te)

    def get_session_context(self, session_id: str) -> Dict[str, Any]:
        """Returns the current session context for a given session."""
        return dict(self._session_contexts.get(session_id, {}))

    def clear_session(self, session_id: str) -> None:
        """Clears session context (e.g., on user logout or explicit reset)."""
        with self._lock:
            self._session_contexts.pop(session_id, None)

    # ── Resume Helpers ───────────────────────────────────

    def _check_resume_intent(self, message: str, session_ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Detects resume/continue intent and returns resume context dict or None.
        Uses TaskResumeEngine for detection + episode lookup.
        """
        try:
            from modules.nova_task_resume_engine import get_resume_engine
            engine = get_resume_engine()
            if not engine.detect_resume(message):
                return None
            episode = engine.find_episode(message, session_ctx)
            if episode:
                ctx = engine.build_context(episode)
                logger.info(
                    "[MASTER_PLANNER] Resume intent detected: task='%s' age=%.1fh",
                    episode.task_name, episode.age_hours,
                )
                return ctx
        except Exception as e:
            logger.debug("[MASTER_PLANNER] Resume check note: %s", e)
        return None

    def _inject_resume_context(self, session_id: str, resume_ctx: Dict[str, Any]) -> None:
        """
        Injects resume context into session so ConversationEngine can use it
        for pronoun resolution (isme, usi project, etc.).
        """
        with self._lock:
            ctx = self._session_contexts.setdefault(session_id, {})
            if resume_ctx.get("project_path"):
                ctx["current_project"] = resume_ctx["project_path"]
                ctx["current_folder"] = resume_ctx["project_path"]
            if resume_ctx.get("task_name"):
                ctx["current_task_name"] = resume_ctx["task_name"]
            if resume_ctx.get("original_goal"):
                ctx["last_goal"] = resume_ctx["original_goal"]
            logger.debug(
                "[MASTER_PLANNER] Injected resume context: project=%s",
                resume_ctx.get("project_path", "?"),
            )

    def _make_task_name(self, goal_obj: Any) -> str:
        """
        Generates a human-readable task name from a GoalObject.
        Used when saving to episodic store.
        """
        goal_text = getattr(goal_obj, "goal", "") or getattr(goal_obj, "user_input", "")
        domain = ""
        domain_class = getattr(goal_obj, "domain_class", []) or []
        if domain_class:
            domain = domain_class[0]
        # Extract first meaningful words from goal
        words = goal_text.strip().split()[:5]
        name = " ".join(words)
        if domain and domain not in ("INFORMATION", "MULTI-DOMAIN"):
            return f"[{domain}] {name}"
        return name or "Unnamed Task"


# ══════════════════════════════════════════════════════════════════
# Singleton Access
# ══════════════════════════════════════════════════════════════════

_master_planner: Optional[NovaMasterPlanner] = None
_mp_lock = threading.Lock()


def get_master_planner() -> NovaMasterPlanner:
    """Returns the canonical NovaMasterPlanner singleton. Thread-safe."""
    global _master_planner
    if _master_planner is None:
        with _mp_lock:
            if _master_planner is None:
                _master_planner = NovaMasterPlanner()
    return _master_planner
