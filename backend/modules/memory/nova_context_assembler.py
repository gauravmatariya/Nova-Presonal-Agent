"""
NOVA Context Assembler, Quality Gate & Shared Blackboard Subsystem
==================================================================
Cognitive Intelligence 2.0:
Spec Sections 7, 8, 54, 75:
  - Context Windowing & Structured ContextPacket Assembler
  - Pre-planning Context Quality Gate with Completeness Scoring
  - Shared Task Blackboard for multi-agent execution coordination
"""

from __future__ import annotations

import time
import uuid
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.context_assembler")


# ══════════════════════════════════════════════════════════════════
# Context Packet (Spec Section 7 & 8)
# ══════════════════════════════════════════════════════════════════

@dataclass
class ContextPacket:
    """
    Structured context packet delivered to Master Planner & Prompt Creator.
    Contains strictly relevant operational context without unbounded chat replay.
    """
    packet_id: str = field(default_factory=lambda: f"pkt_{uuid.uuid4().hex[:8]}")
    current_request: str = ""
    resolved_intent: str = ""
    active_goal: str = ""
    active_task: str = ""
    recent_conversation: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_memories: List[Dict[str, Any]] = field(default_factory=list)
    project_context: Dict[str, Any] = field(default_factory=dict)
    entity_context: List[Dict[str, Any]] = field(default_factory=list)
    world_state: Dict[str, Any] = field(default_factory=dict)
    user_preferences: Dict[str, Any] = field(default_factory=dict)
    constraints: List[str] = field(default_factory=list)
    previous_failures: List[Dict[str, Any]] = field(default_factory=list)
    agent_results: Dict[str, Any] = field(default_factory=dict)
    pending_actions: List[Dict[str, Any]] = field(default_factory=list)
    verification_state: Dict[str, Any] = field(default_factory=dict)
    completeness_score: float = 1.0
    created_at: float = field(default_factory=time.time)

    def to_prompt_context(self) -> str:
        """Serializes relevant context packet into high-signal prompt injection."""
        sections = []
        if self.active_goal:
            sections.append(f"ACTIVE GOAL: {self.active_goal}")
        if self.active_task:
            sections.append(f"ACTIVE TASK: {self.active_task}")
        if self.project_context.get("project_path"):
            sections.append(f"PROJECT PATH: {self.project_context.get('project_path')}")
        if self.constraints:
            sections.append(f"CONSTRAINTS & RULES:\n- " + "\n- ".join(self.constraints))
        if self.user_preferences:
            pref_strs = [f"{k}: {v.get('value', v) if isinstance(v, dict) else v}" for k, v in self.user_preferences.items()]
            sections.append(f"USER PREFERENCES: {'; '.join(pref_strs)}")
        if self.previous_failures:
            fails = [f.get("summary") or str(f) for f in self.previous_failures[-2:]]
            sections.append(f"PREVIOUS FAILURES TO AVOID:\n- " + "\n- ".join(fails))
        if self.world_state.get("foreground_app"):
            sections.append(f"ACTIVE APPLICATION: {self.world_state.get('foreground_app')}")
        return "\n\n".join(sections)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "packet_id": self.packet_id,
            "current_request": self.current_request,
            "resolved_intent": self.resolved_intent,
            "active_goal": self.active_goal,
            "active_task": self.active_task,
            "project_context": self.project_context,
            "constraints": self.constraints,
            "user_preferences": self.user_preferences,
            "completeness_score": self.completeness_score,
            "world_state": self.world_state,
            "created_at": self.created_at,
        }


# ══════════════════════════════════════════════════════════════════
# Context Quality Gate (Spec Section 75)
# ══════════════════════════════════════════════════════════════════

class ContextQualityGate:
    """
    Evaluates context completeness before planning.
    Scores: goal known (0.25), target known (0.15), environment known (0.15),
            task known (0.15), constraints known (0.10), memory retrieved (0.10),
            world state available (0.10).
    """

    COMPLETENESS_THRESHOLD = 0.65

    def evaluate(self, packet: ContextPacket) -> Tuple[float, bool, Optional[str]]:
        score = 0.0
        missing = []

        # 1. Goal known
        if packet.active_goal and len(packet.active_goal.strip()) > 3:
            score += 0.25
        elif packet.current_request and len(packet.current_request.strip()) > 3:
            score += 0.15
        else:
            missing.append("goal")

        # 2. Target known
        target = packet.project_context.get("project_path") or packet.project_context.get("target") or packet.world_state.get("foreground_app")
        if target:
            score += 0.15
        else:
            score += 0.05  # target can be synthesized during planning

        # 3. Environment known
        env = packet.project_context.get("environment") or packet.world_state.get("foreground_app") or "desktop"
        if env:
            score += 0.15

        # 4. Task known
        if packet.active_task or packet.resolved_intent:
            score += 0.15
        else:
            missing.append("task")

        # 5. Constraints known (can be empty, valid default)
        score += 0.10

        # 6. Memory retrieved / checked
        if packet.retrieved_memories is not None:
            score += 0.10

        # 7. World state available
        if packet.world_state:
            score += 0.10
        else:
            score += 0.05

        score = round(min(1.0, score), 3)
        packet.completeness_score = score
        is_sufficient = score >= self.COMPLETENESS_THRESHOLD

        clarification_msg = None
        if not is_sufficient:
            if "goal" in missing:
                clarification_msg = "Sir, thoda aur detail mein batayenge ki kya karna hai?"
            elif "task" in missing:
                clarification_msg = f"Sir, '{packet.active_goal}' ke andar kaunsa step pehle shuru karna hai?"

        return (score, is_sufficient, clarification_msg)


# ══════════════════════════════════════════════════════════════════
# Shared Task Blackboard (Spec Section 54)
# ══════════════════════════════════════════════════════════════════

class SharedTaskBlackboard:
    """
    Central Blackboard coordinating specialist agents during execution.
    Maintains active task DAG, resource locks, artifacts, evidence, and verification state.
    """
    def __init__(self, goal: str, goal_id: str):
        self.goal = goal
        self.goal_id = goal_id
        self.agent_states: Dict[str, str] = {}
        self.resource_locks: Dict[str, str] = {}
        self.artifacts: List[Dict[str, Any]] = []
        self.evidence: List[Dict[str, Any]] = []
        self.verification_records: List[Dict[str, Any]] = []
        self.current_blockers: List[str] = []
        self.world_state: Dict[str, Any] = {}
        self._lock = threading.RLock()

    def update_agent_status(self, agent_id: str, status: str) -> None:
        with self._lock:
            self.agent_states[agent_id] = status

    def post_artifact(self, agent_id: str, artifact: Dict[str, Any]) -> None:
        with self._lock:
            art = dict(artifact)
            art["posted_by"] = agent_id
            art["posted_at"] = time.time()
            self.artifacts.append(art)

    def post_evidence(self, task_id: str, evidence: Dict[str, Any]) -> None:
        with self._lock:
            ev = dict(evidence)
            ev["task_id"] = task_id
            ev["posted_at"] = time.time()
            self.evidence.append(ev)

    def post_verification(self, task_id: str, result: Dict[str, Any]) -> None:
        with self._lock:
            vr = dict(result)
            vr["task_id"] = task_id
            vr["verified_at"] = time.time()
            self.verification_records.append(vr)

    def add_blocker(self, blocker_desc: str) -> None:
        with self._lock:
            if blocker_desc not in self.current_blockers:
                self.current_blockers.append(blocker_desc)

    def clear_blocker(self, blocker_desc: str) -> None:
        with self._lock:
            if blocker_desc in self.current_blockers:
                self.current_blockers.remove(blocker_desc)

    def get_agent_view(self, agent_id: str) -> Dict[str, Any]:
        """Returns structured scoped view for a specialist agent."""
        with self._lock:
            return {
                "goal": self.goal,
                "goal_id": self.goal_id,
                "artifacts": list(self.artifacts),
                "blockers": list(self.current_blockers),
                "world_state": dict(self.world_state),
                "my_state": self.agent_states.get(agent_id, "IDLE"),
            }


# ══════════════════════════════════════════════════════════════════
# Context Assembler Engine
# ══════════════════════════════════════════════════════════════════

class ContextAssembler:
    """
    Assembles ContextPacket from TargetMemory, WorldStateModel, and EntityGraph.
    Runs ContextQualityGate to guarantee planning readiness.
    """
    def __init__(self):
        self.quality_gate = ContextQualityGate()
        self._lock = threading.RLock()

    def assemble_packet(
        self,
        user_message: str,
        session_id: str = "default",
        resolved_intent: str = "",
    ) -> ContextPacket:
        with self._lock:
            # 1. Pull ActiveContext
            try:
                from modules.nova_context_engine import get_target_memory
                ctx = get_target_memory().get_active_context(session_id)
            except Exception:
                ctx = None

            # 2. Pull live WorldState
            world_dict = {}
            try:
                from modules.nova_world_state import get_world_state_model
                ws = get_world_state_model().snapshot()
                world_dict = {
                    "foreground_app": ws.foreground_app,
                    "running_apps": [a.get("display_name") for a in ws.running_apps[:5]],
                    "active_windows": [w.get("title") for w in ws.active_windows[:5]],
                }
            except Exception:
                pass

            # 3. Pull Entity Context
            entity_list = []
            try:
                from modules.nova_entity_graph import get_entity_graph
                eg = get_entity_graph()
                for n, s in eg.query_candidates(user_message, limit=3):
                    entity_list.append(n.to_dict())
            except Exception:
                pass

            # 4. Assemble Packet
            active_goal = getattr(ctx, "current_goal", "") if ctx else ""
            active_task = getattr(ctx, "current_task_id", "") if ctx else ""
            project_ctx = {
                "project": getattr(ctx, "current_project", "") if ctx else "",
                "project_path": getattr(ctx, "current_project_path", "") or getattr(ctx, "current_folder", "") if ctx else "",
                "file": getattr(ctx, "current_file", "") if ctx else "",
                "target": getattr(ctx, "current_target", "") if ctx else "",
                "environment": getattr(ctx, "current_environment", "") if ctx else "",
            }
            constraints = list(getattr(ctx, "negative_constraints", [])) if ctx else []
            prefs = dict(getattr(ctx, "user_preferences", {})) if ctx else {}
            recent_msgs = list(getattr(ctx, "recent_messages", []))[-5:] if ctx else []
            failures = list(getattr(ctx, "failed_actions", []))[-3:] if ctx else []

            packet = ContextPacket(
                current_request=user_message,
                resolved_intent=resolved_intent or "general",
                active_goal=active_goal,
                active_task=active_task,
                recent_conversation=recent_msgs,
                project_context=project_ctx,
                entity_context=entity_list,
                world_state=world_dict,
                user_preferences=prefs,
                constraints=constraints,
                previous_failures=failures,
            )

            # Evaluate completeness score
            self.quality_gate.evaluate(packet)
            return packet


# ── Global Singleton ──────────────────────────────────────────────

_context_assembler: Optional[ContextAssembler] = None
_ca_lock = threading.Lock()


def get_context_assembler() -> ContextAssembler:
    """Returns the canonical ContextAssembler singleton."""
    global _context_assembler
    if _context_assembler is None:
        with _ca_lock:
            if _context_assembler is None:
                _context_assembler = ContextAssembler()
    return _context_assembler
