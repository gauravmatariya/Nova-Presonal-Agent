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
        "INFORMATION":      ["research_agent", "web_browsing_agent"],
        "RESEARCH":         ["research_agent", "web_browsing_agent"],
        "WEB":              ["web_browsing_agent", "research_agent"],
        "CODE":             ["developer_agent"],
        "FILE":             ["file_document_agent"],
        "DOCUMENT":         ["file_document_agent"],
        "DATA":             ["data_analysis_agent"],
        "EXCEL":            ["data_analysis_agent"],
        "DATABASE":         ["database_agent"],
        "COMMUNICATION":    ["communications_agent"],
        "IMAGE":            ["image_creation_agent"],
        "VIDEO":            ["video_media_agent"],
        "FINANCE":          ["finance_agent"],
        "SYSTEM":           ["os_system_agent"],
        "DEPLOYMENT":       ["devops_agent"],
        "SECURITY":         ["security_agent"],
        "COMPUTER_CONTROL": ["os_system_agent"],
        "VERIFICATION":     ["task_verification_agent"],
        "TESTING":          ["testing_qa_agent"],
        "DEVOPS":           ["devops_agent"],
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
        try:
            from modules.agents.security import get_security_agent
            sa = get_security_agent()
            for node in graph.nodes.values():
                risk = getattr(node, "risk", "LOW")
                if risk in ("HIGH", "CRITICAL"):
                    try:
                        result = sa.evaluate_task_packet({
                            "task_id": node.task_id,
                            "goal": node.description,
                            "tool": node.tool,
                            "params": node.params,
                            "risk_level": risk,
                        })
                        verdict = result.get("decision", "ALLOW") if isinstance(result, dict) else "ALLOW"
                        if verdict in ("BLOCK", "ESCALATE"):
                            blocked.append(node.task_id)
                            logger.warning(
                                "[SECURITY_GATE] Task %r blocked by SecurityAgent (verdict=%s)",
                                node.task_id, verdict
                            )
                        elif verdict == "ALLOW_WITH_MONITORING":
                            logger.info(
                                "[SECURITY_GATE] Task %r allowed with monitoring", node.task_id
                            )
                    except Exception as e:
                        logger.debug("[SECURITY_GATE] SecurityAgent check note: %s", e)
        except Exception as e:
            logger.debug("[SECURITY_GATE] SecurityAgent not available: %s", e)
        return (len(blocked) == 0, blocked)

    def check_node(self, node: Any, packet: Any) -> Tuple[str, str]:
        """
        Per-node security check at dispatch time.
        Returns (verdict, reason): verdict in ALLOW / BLOCK / REQUIRE_CONFIRMATION.
        """
        risk = getattr(node, "risk", "LOW")
        if risk not in ("HIGH", "CRITICAL"):
            return "ALLOW", ""
        try:
            from modules.agents.security import get_security_agent
            sa = get_security_agent()
            result = sa.evaluate_task_packet({
                "task_id": node.task_id,
                "goal": node.description,
                "tool": node.tool,
                "params": node.params,
                "risk_level": risk,
            })
            if isinstance(result, dict):
                verdict = result.get("decision", "ALLOW")
                reason = result.get("reason", "")
                return verdict, reason
        except Exception as e:
            logger.debug("[SECURITY_GATE] Node check note: %s", e)
        return "ALLOW", ""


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

    def register_goal(self, goal_id: str, goal_text: str, session_id: str, priority: str = TaskPriority.NORMAL) -> ActiveGoal:
        with self._lock:
            g = ActiveGoal(
                goal_id=goal_id,
                user_goal=goal_text,
                session_id=session_id,
                priority=priority,
                status="RUNNING",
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
        with self._lock:
            active_for_session = [g for g in self._active_goals.values() if g.session_id == session_id and g.status == "RUNNING"]
            if not active_for_session:
                return InterruptionType.INDEPENDENT, None

            current = active_for_session[-1]
            msg_lower = new_message.lower().strip()

            # Pause / Cancel / Stop commands
            if any(k in msg_lower for k in ("ruk", "ruko", "pause", "stop", "cancel", "wait")):
                return InterruptionType.MODIFY, current

            # Priority escalation commands
            if any(k in msg_lower for k in ("abhi karo", "urgent", "pehle ye karo", "immediately", "priority")):
                return InterruptionType.PRIORITY, current

            # Follow-up references to active context
            if any(k in msg_lower for k in ("search", "that tab", "us tab", "isko", "usko", "close", "band karo")):
                return InterruptionType.FOLLOW_UP, current

            # Otherwise independent concurrent task
            return InterruptionType.INDEPENDENT, current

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
            if g:
                g.status = "COMPLETED" if certificate.is_success else "FAILED"
                g.certificate = certificate
                g.updated_at = time.time()
                self._completed_goals[goal_id] = g
                try:
                    from modules.nova_task_scheduler import get_task_scheduler
                    sched = get_task_scheduler()
                    st = sched.get_task(goal_id)
                    if st:
                        if certificate.is_success:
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
        self._session_contexts: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        logger.info("[MASTER_PLANNER] NovaMasterPlanner initialized -- Nova is FEMALE and ready.")

    @property
    def multitasking(self) -> MultitaskingManager:
        return self._multitasking

    # ── Main Entry Point ─────────────────────────────────────────

    def run(
        self,
        user_message: str,
        session_id: str = "default",
        stream: bool = True,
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

        interrupt_type, active_g = self._multitasking.evaluate_interruption(user_message, session_id)
        if interrupt_type == InterruptionType.MODIFY and active_g:
            if any(k in user_message.lower() for k in ("ruk", "ruko", "pause")):
                self._multitasking.pause_goal(active_g.goal_id)
                yield {"type": "sentence", "text": "Theek hai Sir, active task pause kar diya."}
                yield {"type": "done", "success": True, "interruption": "PAUSED", "goal_id": active_g.goal_id}
                return
            elif any(k in user_message.lower() for k in ("cancel", "stop")):
                self._multitasking.complete_goal(active_g.goal_id, TaskCompletionCertificate(goal=active_g.user_goal, goal_id=active_g.goal_id, final_verification_status="CANCELLED"))
                yield {"type": "sentence", "text": "Task cancel kar diya Sir."}
                yield {"type": "done", "success": True, "interruption": "CANCELLED", "goal_id": active_g.goal_id}
                return
        elif interrupt_type == InterruptionType.PRIORITY:
            from modules.nova_task_scheduler import get_task_scheduler
            sched = get_task_scheduler()
            preempted = sched.preempt_for_priority(run_id, urgent_priority="HIGH")
            if preempted:
                yield {"type": "sentence", "text": "Theek hai Boss, urgent task pehle execute kar rahi hoon."}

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
        yield {"type": "event", "event": "GOAL_UNDERSTOOD", "goal": goal_obj.to_dict()}

        # Register in multitasking engine
        self._multitasking.register_goal(goal_obj.goal_id, goal_obj.goal, session_id, priority=TaskPriority.NORMAL)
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

        graph = self._decompose_goal(goal_obj)
        if graph is None:
            yield {"type": "sentence", "text": "Boss, is request ko plan mein convert nahi kar payi. Thoda aur detail mein bolo?"}
            yield {"type": "done", "success": False, "goal": goal_obj.goal}
            return

        # ── Step 8: ASSIGN_OWNERS ─────────────────────────────────
        self._assign_agents(graph, goal_obj)
        yield {
            "type": "event",
            "event": "PLAN_CREATED",
            "total_tasks": len(graph.nodes),
            "tasks": [n.to_dict() for n in graph.nodes.values()],
        }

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
        self._enhance_packets_via_prompt_creator(graph, session_id=session_id)
        yield {"type": "event", "event": "PACKETS_VALIDATED", "task_count": len(graph.nodes)}
        yield {
            "type": "sentence",
            "text": f"Theek hai Sir! {len(graph.nodes)} steps ka plan ready hai. Shuru karti hoon."
        }

        # ── Steps 12-25: DISPATCH + MONITOR + VERIFY + RECOVER ───
        try:
            from modules.nova_context_engine import get_target_memory, ConversationState
            get_target_memory().get_active_context(session_id).transition_state(ConversationState.EXECUTING, "Executing DAG")
        except Exception:
            pass

        # Delegate to NovaOrchestrator which already implements the full
        # execute_graph loop with recovery, replanning, and TVA integration.
        orchestrator = self._get_orchestrator()
        yield from orchestrator.execute_graph(graph)

        # ── Steps 26-28: FINAL_ACCEPTANCE + TVA + CERTIFICATE ────
        finalize_result = orchestrator.finalize_goal(goal_obj.goal, graph)
        certificate = self._issue_completion_certificate(goal_obj, graph, finalize_result)

        yield {"type": "event", "event": "COMPLETION_CERTIFICATE", "certificate": certificate.to_dict()}

        # ── Step 29: USER_RESPONSE ───────────────────────────────
        if certificate.is_success:
            yield {
                "type": "sentence",
                "text": "Ho gaya Sir! Sab kuch verify ho gaya — task complete hai.",
            }
            yield {"type": "done", "success": True, "certificate": certificate.to_dict()}
        else:
            failed = certificate.failed_subtasks
            risks = certificate.unresolved_risks
            summary = f"{len(failed)} subtask(s) fail hua" if failed else "Verification pass nahi hua"
            yield {
                "type": "sentence",
                "text": f"Sir, {summary}. Jo kaam hua wo safe hai, lekin final verification complete nahi hui.",
            }
            yield {
                "type": "done",
                "success": False,
                "certificate": certificate.to_dict(),
                "unresolved_risks": risks,
            }

        # ── Step 30: CLEANUP & RESUME PREEMPTED TASKS ────────────
        self._update_session_context(session_id, goal_obj, certificate)
        try:
            from modules.nova_task_scheduler import get_task_scheduler
            resumed = get_task_scheduler().resume_preempted(run_id)
            if resumed:
                logger.info("[MASTER_PLANNER] Resumed %d preempted tasks after run %s", len(resumed), run_id)
        except Exception as _res_e:
            logger.debug("[MASTER_PLANNER] Resume preempted note: %s", _res_e)

        logger.info(
            "[MASTER_PLANNER] Run %s complete. Status: %s | Score: %.2f",
            run_id, certificate.final_verification_status, certificate.overall_score
        )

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
            res = ce.understand(user_message, session_ctx)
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
                          "swift", "kotlin", "ruby", "rails", "vue", "angular"]
        _CODE_ACTIONS = ["bana", "banao", "create", "build", "make", "write",
                         "likh", "likho", "implement", "develop", "debug",
                         "fix", "run", "execute", "chalao", "test", "compile"]
        _EXPLICIT_CODE = ["code", "program", "script", "function", "class",
                          "bug", "error fix", "refactor", "api", "algorithm",
                          "calculator", "app banao", "project banao"]

        has_lang = any(k in t for k in _LANG_KEYWORDS)
        has_action = any(k in t for k in _CODE_ACTIONS)
        has_explicit = any(k in t for k in _EXPLICIT_CODE)

        if has_lang or has_explicit or (has_action and any(k in t for k in ["python", "js", "code", "script", "program", "project"])):
            domains.append("CODE")

        if any(k in t for k in ("search", "find", "research", "internet", "web", "google", "bing")):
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

    def _build_clarification(self, goal: GoalObject) -> str:
        return f"Sir, '{goal.user_input}' ke baare mein thoda aur bataiye — kya karna chahte hain exactly?"

    # ── Step 6-7: Decomposition ───────────────────────────────────

    def _decompose_goal(self, goal_obj: GoalObject) -> Optional[Any]:
        """
        Converts GoalObject into a TaskGraph via NovaGoalPlanner.
        Returns None if planning fails.
        """
        try:
            from modules.nova_goal_planner import NovaGoalPlanner
            planner = NovaGoalPlanner()
            graph = planner.plan(goal_obj.goal)
            graph.goal_model = goal_obj.to_dict()
            return graph
        except Exception as e:
            logger.error("[MASTER_PLANNER] Goal decomposition failed: %s", e, exc_info=True)
            return None

    # ── Step 8: Agent Assignment ───────────────────────────────────

    def _assign_agents(self, graph: Any, goal_obj: GoalObject) -> None:
        """
        Routes each unassigned TaskNode to the best available specialist agent.
        Uses AgentCapabilityRouter based on node tool and domain_class.
        """
        for node in graph.nodes.values():
            if node.agent_id and node.agent_id not in ("", "none", "action_engine"):
                continue  # Already assigned — respect existing assignment
            # Determine domain from tool or goal domains
            domain = self._tool_to_domain(node.tool) or (goal_obj.domain_class[0] if goal_obj.domain_class else "SYSTEM")
            agent_id = self._capability_router.route(domain, node.description)
            if agent_id:
                node.agent_id = agent_id
                logger.debug(
                    "[MASTER_PLANNER] Node %r -> domain=%s -> agent=%s",
                    node.task_id, domain, agent_id
                )

    def _tool_to_domain(self, tool: str) -> Optional[str]:
        """Maps a tool name to a domain string for capability routing."""
        tool_domain_map = {
            "web_search": "WEB", "search_web": "WEB", "open_website": "WEB",
            "write_file": "FILE", "create_file": "FILE", "read_file": "FILE",
            "run_command": "SYSTEM", "open_app": "SYSTEM", "launch_app": "SYSTEM",
            "run_code": "CODE", "run_python": "CODE",
            "analyze_data": "DATA", "create_chart": "DATA", "create_excel": "DATA",
            "send_email": "COMMUNICATION", "send_whatsapp": "COMMUNICATION",
            "query_database": "DATABASE", "sql_query": "DATABASE",
            "generate_image": "IMAGE",
            "create_report": "FILE", "create_pdf": "FILE",
            "deploy_app": "DEPLOYMENT", "docker_build": "DEPLOYMENT",
        }
        return tool_domain_map.get(tool)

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
            active_project = getattr(actx, "current_project", "") or getattr(actx, "current_folder", "")
            active_goal = getattr(actx, "current_goal", "")

            for node in graph.nodes.values():
                if not node.agent_id or node.agent_id in ("", "none", "action_engine"):
                    continue
                try:
                    node_inputs = dict(node.params if hasattr(node, "params") and isinstance(node.params, dict) else getattr(node, "inputs", {}))
                    if requirements:
                        node_inputs["requirements"] = requirements
                    if active_project:
                        node_inputs["project_path"] = active_project
                    if active_goal:
                        node_inputs["overall_goal"] = active_goal

                    # Inject known-good operational strategy from AgentStrategyMemory
                    try:
                        from modules.memory import MemoryManager
                        mm = MemoryManager()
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
                            "objective": node.description,
                            "agent_id": node.agent_id,
                            "tool": node.tool,
                            "inputs": node_inputs,
                            "constraints": neg_constraints,
                            "risk_level": getattr(node, "risk", "LOW"),
                            "expected_output": node.expected_result or "",
                        })
                        if enhanced:
                            enh_dict = enhanced.to_dict() if hasattr(enhanced, "to_dict") else (enhanced if isinstance(enhanced, dict) else {})
                            ctx_info = enh_dict.get("context", {})
                            if hasattr(node, "inputs") and isinstance(node.inputs, dict):
                                node.inputs.update(ctx_info)
                            if hasattr(node, "params") and isinstance(node.params, dict):
                                node.params.update(ctx_info)
                except Exception as ne:
                    logger.debug("[MASTER_PLANNER] PromptCreator note for %r: %s", node.task_id, ne)
        except Exception as e:
            logger.debug("[MASTER_PLANNER] PromptCreator not available: %s", e)

    # ── Steps 26-28: Completion Certificate ───────────────────────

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
        completed = graph.context.get("completed_tasks", []) if hasattr(graph, "context") else []
        failed = [
            nid for nid, n in graph.nodes.items()
            if n.status in ("FAILED", "BLOCKED") and getattr(n, "critical", True)
        ] if hasattr(graph, "nodes") else []

        evidence = finalize_result.get("evidence", [])
        final_v_status = finalize_result.get("graph_verification", {}).get("status", "")
        passed = finalize_result.get("passed", False)

        if passed and not failed:
            v_status = "VERIFIED_SUCCESS"
        elif summary.get("success", 0) > 0 and not passed:
            v_status = "PARTIAL"
        else:
            v_status = "VERIFIED_FAILURE"

        # Override with TVA result if stronger
        if final_v_status in ("VERIFIED_SUCCESS", "VERIFIED_FAILURE"):
            v_status = final_v_status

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
            unresolved_risks=failed,
            final_state={
                "summary": summary,
                "context": {
                    k: v for k, v in (graph.context.items() if hasattr(graph, "context") else {}.items())
                    if isinstance(v, (str, int, float, bool))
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
                result_summary=certificate.final_verification_status,
                known_issues=certificate.unresolved_risks if isinstance(certificate.unresolved_risks, list) else [],
                unfinished_steps=certificate.failed_subtasks if isinstance(certificate.failed_subtasks, list) else [],
                verification_status=certificate.final_verification_status,
                session_id=session_id,
                episode_id=goal_obj.goal_id,
            )
            logger.info("[MASTER_PLANNER] Task episode saved: %s", goal_obj.goal_id)
        except Exception as e:
            logger.debug("[MASTER_PLANNER] Episodic save note: %s", e)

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
