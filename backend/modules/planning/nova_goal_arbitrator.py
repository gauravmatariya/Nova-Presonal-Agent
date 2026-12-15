"""
NOVA Goal Arbitration & Structured Goal Stack — Cognitive Operating System 5.0
═══════════════════════════════════════════════════════════════════════════════
Implements Spec Sections 5, 6, 28, 68:
  • Goal Classification: MAIN_GOAL, SUB_GOAL, BACKGROUND_GOAL, TEMPORARY_GOAL, USER_INTERRUPTION
  • Goal Stack: ROOT_GOAL, SUB_GOALS, ACTIVE_GOAL, PAUSED_GOALS (LIFO), BACKGROUND_GOALS, COMPLETED_GOALS
  • Goal Attributes: goalId, parentGoal, priority, status, successCriteria, constraints,
    currentTask, dependencies, checkpoint, owner, createdAt, updatedAt
  • Arbitration: Highest-priority legitimate goal gets execution priority.
  • Automatic Resumption: Temporary goal completion automatically pops and resumes paused main goal.
"""

from __future__ import annotations

import time
import uuid
import logging
import threading
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field

logger = logging.getLogger("nova.goal_arbitrator")


# ─────────────────────────────────────────────────────────────────────
# 1. Goal Classification Enums & Data Model
# ─────────────────────────────────────────────────────────────────────

class GoalType(str, Enum):
    MAIN_GOAL         = "MAIN_GOAL"
    SUB_GOAL          = "SUB_GOAL"
    TEMPORARY_GOAL    = "TEMPORARY_GOAL"
    BACKGROUND_GOAL   = "BACKGROUND_GOAL"
    USER_INTERRUPTION = "USER_INTERRUPTION"
    FOLLOW_UP         = "FOLLOW_UP"


class GoalStatus(str, Enum):
    PENDING   = "PENDING"
    ACTIVE    = "ACTIVE"
    PAUSED    = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED    = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass
class ArbitratedGoal:
    """
    Spec Section 6: Comprehensive goal representation with full lineage and metadata.
    """
    goal_id: str = field(default_factory=lambda: f"goal_{uuid.uuid4().hex[:8]}")
    goal_type: str = GoalType.MAIN_GOAL.value
    user_text: str = ""
    parent_goal_id: Optional[str] = None
    priority: int = 2  # 0: CRITICAL, 1: HIGH, 2: NORMAL, 3: LOW, 4: BACKGROUND
    status: str = GoalStatus.PENDING.value
    success_criteria: List[str] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    current_task_id: Optional[str] = None
    dependencies: List[str] = field(default_factory=list)
    checkpoint: Dict[str, Any] = field(default_factory=dict)
    owner: str = "master"
    target_application: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    preempted_by: Optional[str] = None

    # Aliases matching Spec Section 6 naming convention
    @property
    def goalId(self) -> str:
        return self.goal_id

    @property
    def parentGoal(self) -> Optional[str]:
        return self.parent_goal_id

    @property
    def successCriteria(self) -> List[str]:
        return self.success_criteria

    @property
    def currentTask(self) -> Optional[str]:
        return self.current_task_id

    @property
    def createdAt(self) -> float:
        return self.created_at

    @property
    def updatedAt(self) -> float:
        return self.updated_at

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goalId": self.goal_id,
            "goal_id": self.goal_id,
            "goal_type": self.goal_type,
            "user_text": self.user_text,
            "parentGoal": self.parent_goal_id,
            "priority": self.priority,
            "status": self.status,
            "successCriteria": self.success_criteria,
            "constraints": self.constraints,
            "currentTask": self.current_task_id,
            "dependencies": self.dependencies,
            "checkpoint": self.checkpoint,
            "owner": self.owner,
            "target_application": self.target_application,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "completed_at": self.completed_at,
            "preempted_by": self.preempted_by,
        }


# ─────────────────────────────────────────────────────────────────────
# 2. Structured Goal Stack
# ─────────────────────────────────────────────────────────────────────

@dataclass
class GoalStack:
    """
    Spec Section 6: Goal Stack maintaining active and paused goal relationships.
    """
    root_goal: Optional[ArbitratedGoal] = None
    sub_goals: List[ArbitratedGoal] = field(default_factory=list)
    active_goal: Optional[ArbitratedGoal] = None
    paused_goals: List[ArbitratedGoal] = field(default_factory=list)      # LIFO stack
    background_goals: List[ArbitratedGoal] = field(default_factory=list)
    completed_goals: List[ArbitratedGoal] = field(default_factory=list)
    pending_goals: List[ArbitratedGoal] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root_goal": self.root_goal.to_dict() if self.root_goal else None,
            "sub_goals": [g.to_dict() for g in self.sub_goals],
            "active_goal": self.active_goal.to_dict() if self.active_goal else None,
            "paused_goals": [g.to_dict() for g in self.paused_goals],
            "pending_goals": [g.to_dict() for g in self.pending_goals],
            "background_goals": [g.to_dict() for g in self.background_goals],
            "completed_goals": [g.to_dict() for g in self.completed_goals],
        }


# ─────────────────────────────────────────────────────────────────────
# 3. Goal Arbitrator Engine
# ─────────────────────────────────────────────────────────────────────

class GoalArbitrator:
    """
    Spec Section 5: Goal Arbitration Engine.
    Arbitrates priorities across main goals, subgoals, background tasks, and user interruptions.
    """

    def __init__(self):
        self._stack = GoalStack()
        self._goals_by_id: Dict[str, ArbitratedGoal] = {}
        self._lock = threading.RLock()
        logger.info("[GOAL_ARBITRATOR] GoalArbitrator initialized.")

    def classify_goal_intent(self, text: str) -> Tuple[str, int]:
        """
        Infers whether an incoming command is a temporary interruption,
        a background task, or a main goal with priority weight.
        """
        t = text.lower().strip()

        # Temporary interruptions (device toggle, quick question, volume, bluetooth)
        temp_patterns = (
            "bluetooth", "wifi", "volume", "brightness", "battery",
            "kya time hai", "time kya hai", "screenshot", "mute", "unmute"
        )
        if any(p in t for p in temp_patterns):
            return GoalType.TEMPORARY_GOAL.value, 1  # High priority temporary task

        # Background tasks
        bg_patterns = ("background me", "in background", "research karo", "download", "scrape", "clean data")
        if any(p in t for p in bg_patterns):
            return GoalType.BACKGROUND_GOAL.value, 3

        # Direct user interruption / override
        override_patterns = ("ruk", "stop", "pause", "cancel", "pehle ye karo", "urgent", "abhi ke abhi")
        if any(p in t for p in override_patterns):
            return GoalType.USER_INTERRUPTION.value, 0  # Critical

        # Continuation of existing task
        continue_patterns = ("continue karo", "wapas jao", "chalu rakho", "aage badho")
        if any(p in t for p in continue_patterns):
            return GoalType.FOLLOW_UP.value, 1

        return GoalType.MAIN_GOAL.value, 2

    def submit_goal(
        self,
        goal_text: str,
        goal_type: Optional[str] = None,
        priority: Optional[int] = None,
        parent_goal_id: Optional[str] = None,
        target_application: Optional[str] = None,
        constraints: Optional[List[str]] = None,
        success_criteria: Optional[List[str]] = None,
        goal_id: Optional[str] = None,
    ) -> ArbitratedGoal:
        """
        Spec Section 5 & 6: Submits a new goal to the arbitration pipeline.
        If priority warrants, automatically preempts and pauses the current active goal.
        """
        inferred_type, inferred_prio = self.classify_goal_intent(goal_text)
        gtype = goal_type or inferred_type
        gprio = priority if priority is not None else inferred_prio

        with self._lock:
            goal = ArbitratedGoal(
                goal_type=gtype,
                user_text=goal_text,
                parent_goal_id=parent_goal_id,
                priority=gprio,
                status=GoalStatus.ACTIVE.value,
                success_criteria=success_criteria or [f"Complete: {goal_text}"],
                constraints=constraints or [],
                target_application=target_application,
            )
            self._goals_by_id[goal.goal_id] = goal
            if goal_id:
                self._goals_by_id.pop(goal.goal_id)
                goal.goal_id = goal_id
                goal.current_task_id = goal_id
                self._goals_by_id[goal_id] = goal

            # If background goal: register without interrupting active foreground
            if gtype == GoalType.BACKGROUND_GOAL.value:
                goal.status = GoalStatus.ACTIVE.value
                self._stack.background_goals.append(goal)
                logger.info(f"[GOAL_ARBITRATOR] Registered background goal '{goal.goal_id}': {goal_text}")
                return goal

            # If current active goal exists
            cur_active = self._stack.active_goal
            if cur_active and cur_active.status == GoalStatus.ACTIVE.value:
                # Preemption rule: if new goal is TEMPORARY or higher/equal priority
                if gprio <= cur_active.priority:
                    logger.info(
                        f"[GOAL_ARBITRATOR] Preempting active goal '{cur_active.goal_id}' for incoming {gtype} '{goal.goal_id}'"
                    )
                    self._pause_goal(cur_active, preempted_by=goal.goal_id)
                else:
                    goal.status = GoalStatus.PENDING.value
                    self._stack.pending_goals.append(goal)
                    return goal

            # Activate new goal
            self._stack.active_goal = goal
            if not self._stack.root_goal:
                self._stack.root_goal = goal
            elif parent_goal_id:
                self._stack.sub_goals.append(goal)

            logger.info(f"[GOAL_ARBITRATOR] Activated goal '{goal.goal_id}' ({gtype}, prio={gprio}): {goal_text}")
            return goal

    def _pause_goal(self, goal: ArbitratedGoal, preempted_by: str = "") -> None:
        """Pauses goal and pushes to LIFO paused stack with checkpoint."""
        goal.status = GoalStatus.PAUSED.value
        goal.updated_at = time.time()
        goal.preempted_by = preempted_by
        goal.checkpoint = {
            "paused_at": time.time(),
            "preempted_by": preempted_by,
            "target_app": goal.target_application,
        }
        if goal not in self._stack.paused_goals:
            self._stack.paused_goals.append(goal)

    def complete_goal(self, goal_id: str, success: bool = True) -> Optional[ArbitratedGoal]:
        """
        Spec Section 5 & 28: Marks goal completed and automatically resumes the previous paused goal.
        """
        with self._lock:
            goal = self._goals_by_id.get(goal_id)
            if not goal:
                return None
            if goal.status in (GoalStatus.COMPLETED.value, GoalStatus.FAILED.value, GoalStatus.CANCELLED.value):
                return None

            goal.status = GoalStatus.COMPLETED.value if success else GoalStatus.FAILED.value
            goal.completed_at = time.time()
            goal.updated_at = time.time()
            self._stack.completed_goals.append(goal)
            self._stack.paused_goals = [g for g in self._stack.paused_goals if g.goal_id != goal_id]
            self._stack.pending_goals = [g for g in self._stack.pending_goals if g.goal_id != goal_id]
            self._stack.background_goals = [g for g in self._stack.background_goals if g.goal_id != goal_id]

            if self._stack.active_goal and self._stack.active_goal.goal_id == goal_id:
                self._stack.active_goal = None

            # Spec Section 5: After temporary or interrupted work completes, auto-resume previous goal
            resumed = self.resume_previous_goal() if self._stack.active_goal is None else None
            return resumed

    def resume_previous_goal(self) -> Optional[ArbitratedGoal]:
        """
        Pops the most recently paused goal from LIFO stack and reactivates it.
        """
        with self._lock:
            if self._stack.active_goal and self._stack.active_goal.status == GoalStatus.ACTIVE.value:
                return None
            if not self._stack.paused_goals:
                if self._stack.pending_goals:
                    self._stack.pending_goals.sort(key=lambda g: (g.priority, g.created_at))
                    prev = self._stack.pending_goals.pop(0)
                    prev.status = GoalStatus.ACTIVE.value
                    prev.updated_at = time.time()
                    self._stack.active_goal = prev
                    return prev
                logger.info("[GOAL_ARBITRATOR] No paused goals to resume.")
                return None

            prev = self._stack.paused_goals.pop()
            prev.status = GoalStatus.ACTIVE.value
            prev.preempted_by = None
            prev.updated_at = time.time()
            self._stack.active_goal = prev
            logger.info(f"[GOAL_ARBITRATOR] Automatically resumed previous goal '{prev.goal_id}': {prev.user_text}")
            return prev

    def get_active_goal(self) -> Optional[ArbitratedGoal]:
        with self._lock:
            return self._stack.active_goal

    def get_paused_goals(self) -> List[ArbitratedGoal]:
        with self._lock:
            return list(self._stack.paused_goals)

    def get_goal(self, goal_id: str) -> Optional[ArbitratedGoal]:
        with self._lock:
            return self._goals_by_id.get(goal_id)

    def get_stack(self) -> GoalStack:
        with self._lock:
            return self._stack


# ─────────────────────────────────────────────────────────────────────
# 4. Global Singleton Accessor
# ─────────────────────────────────────────────────────────────────────

_goal_arbitrator: Optional[GoalArbitrator] = None
_ga_lock = threading.Lock()


def get_goal_arbitrator() -> GoalArbitrator:
    global _goal_arbitrator
    if _goal_arbitrator is None:
        with _ga_lock:
            if _goal_arbitrator is None:
                _goal_arbitrator = GoalArbitrator()
    return _goal_arbitrator
