"""
NOVA Task Scheduler & Multitasking Engine — Autonomous Task Intelligence 3.0
═════════════════════════════════════════════════════════════════════════════
Provides production-grade multi-task scheduling, priority preemption,
task context isolation, checkpoint management, and real-time state tracking
across Nova Desktop and Nova Background Runtime (NBR).

Enforces Spec Sections 10-16, 58-62, 85-87:
  • Priority: CRITICAL > HIGH > NORMAL > LOW > BACKGROUND
  • Safe Preemption: Urgent foreground requests safely checkpoint & pause running tasks
  • Context Isolation: Memory, files, targets, and tabs never bleed across tasks
  • Live Status Queries: "Kya kar rahi ho?" & "Sab tasks ka kya status hai?"
  • Real-time WebSocket broadcasting (nova_broadcast)
"""

from __future__ import annotations

import os
import time
import uuid
import logging
import threading
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple
from dataclasses import dataclass, field, asdict

logger = logging.getLogger("nova.task_scheduler")


# ─────────────────────────────────────────────────────────────────────
# 1. Enums & Status Constants
# ─────────────────────────────────────────────────────────────────────

class TaskPriority(str, Enum):
    CRITICAL   = "CRITICAL"   # User safety / direct emergency override (weight 0)
    HIGH       = "HIGH"       # Interactive foreground user request (weight 1)
    NORMAL     = "NORMAL"     # Standard user task (weight 2)
    LOW        = "LOW"        # Deferred / maintenance task (weight 3)
    BACKGROUND = "BACKGROUND" # Long-running authorized headless job (weight 4)

    @classmethod
    def weight(cls, p: str) -> int:
        weights = {
            cls.CRITICAL.value: 0,
            cls.HIGH.value: 1,
            cls.NORMAL.value: 2,
            cls.LOW.value: 3,
            cls.BACKGROUND.value: 4,
        }
        return weights.get(str(p).upper(), 2)


class TaskExecutionState(str, Enum):
    PENDING    = "PENDING"
    RUNNING    = "RUNNING"
    WAITING    = "WAITING"
    PAUSED     = "PAUSED"
    BLOCKED    = "BLOCKED"
    FAILED     = "FAILED"
    COMPLETED  = "COMPLETED"
    CANCELLED  = "CANCELLED"


# ─────────────────────────────────────────────────────────────────────
# 2. Managed Task Model & Context Isolation
# ─────────────────────────────────────────────────────────────────────

@dataclass
class ManagedTask:
    task_id: str
    goal: str
    session_id: str = "default"
    priority: str = TaskPriority.NORMAL.value
    state: str = TaskExecutionState.PENDING.value
    graph: Optional[Any] = None

    # Context Isolation (Spec Section 14)
    active_project: str = ""
    active_folder: str = ""
    active_file: str = ""
    active_target: str = ""
    browser_tabs: List[str] = field(default_factory=list)
    assigned_agents: List[str] = field(default_factory=list)
    resource_locks: List[str] = field(default_factory=list)
    semantic_cursor: Optional[Dict[str, Any]] = None
    current_scene: Optional[Dict[str, Any]] = None

    # Checkpoint & Lifecycle Tracking
    total_steps: int = 0
    completed_steps: int = 0
    active_subtask: str = ""
    blockers: List[str] = field(default_factory=list)
    checkpoints: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    evidence: List[Dict[str, Any]] = field(default_factory=list)

    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    updated_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None

    preempted_by: Optional[str] = None
    failure_reason: Optional[str] = None

    @property
    def progress(self) -> float:
        """Derives real mathematical progress from completed DAG steps."""
        if self.state == TaskExecutionState.COMPLETED.value:
            return 1.0
        if self.total_steps <= 0:
            return 0.0
        return round(min(1.0, self.completed_steps / max(1, self.total_steps)), 2)

    def mark_running(self, subtask: str = ""):
        self.state = TaskExecutionState.RUNNING.value
        if not self.started_at:
            self.started_at = time.time()
        if subtask:
            self.active_subtask = subtask
        self.updated_at = time.time()

    def mark_paused(self, reason: str = ""):
        self.state = TaskExecutionState.PAUSED.value
        if reason:
            self.blockers.append(reason)
        self.updated_at = time.time()

    def mark_completed(self):
        self.state = TaskExecutionState.COMPLETED.value
        self.completed_at = time.time()
        self.updated_at = time.time()

    def mark_failed(self, reason: str):
        self.state = TaskExecutionState.FAILED.value
        self.failure_reason = reason
        self.completed_at = time.time()
        self.updated_at = time.time()

    def mark_cancelled(self, reason: str = ""):
        self.state = TaskExecutionState.CANCELLED.value
        if reason:
            self.failure_reason = reason
        self.completed_at = time.time()
        self.updated_at = time.time()

    def create_checkpoint(self, checkpoint_id: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Saves a durable execution checkpoint for safe resume."""
        ckpt = {
            "checkpoint_id": checkpoint_id,
            "task_id": self.task_id,
            "goal": self.goal,
            "completed_steps": self.completed_steps,
            "total_steps": self.total_steps,
            "active_subtask": self.active_subtask,
            "active_project": self.active_project,
            "active_file": self.active_file,
            "resource_locks": list(self.resource_locks),
            "data": data or {},
            "timestamp": time.time(),
        }
        self.checkpoints[checkpoint_id] = ckpt
        self.updated_at = time.time()
        return ckpt

    def to_dict(self) -> Dict[str, Any]:
        return {
            "taskId": self.task_id,
            "task_id": self.task_id,
            "goal": self.goal,
            "session_id": self.session_id,
            "priority": self.priority,
            "state": self.state,
            "progress": self.progress,
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "active_subtask": self.active_subtask,
            "active_project": self.active_project,
            "active_file": self.active_file,
            "assigned_agents": self.assigned_agents,
            "blockers": self.blockers,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "completed_at": self.completed_at,
            "failure_reason": self.failure_reason,
        }


# ─────────────────────────────────────────────────────────────────────
# 3. Dynamic Task Scheduler
# ─────────────────────────────────────────────────────────────────────

class NovaTaskScheduler:
    """
    Central scheduler coordinating concurrent task DAGs, priority preemption,
    context isolation, and WebSocket status broadcasts.
    """
    _instance: Optional[NovaTaskScheduler] = None
    _lock = threading.RLock()

    def __init__(self):
        self._tasks: Dict[str, ManagedTask] = {}
        self._preempted_stack: List[str] = []  # LIFO stack of preempted task IDs
        self._lock = threading.RLock()
        logger.info("[TASK_SCHEDULER] NovaTaskScheduler initialized.")

    @classmethod
    def get_instance(cls) -> NovaTaskScheduler:
        with cls._lock:
            if cls._instance is None:
                cls._instance = NovaTaskScheduler()
            return cls._instance

    def register_task(
        self,
        task_id: str,
        goal: str,
        session_id: str = "default",
        priority: str = TaskPriority.NORMAL.value,
        graph: Any = None,
        project: str = "",
        target: str = "",
    ) -> ManagedTask:
        """Registers a new managed task in the scheduler."""
        with self._lock:
            task = ManagedTask(
                task_id=task_id,
                goal=goal,
                session_id=session_id,
                priority=str(priority).upper(),
                graph=graph,
                active_project=project,
                active_target=target,
            )
            if graph and hasattr(graph, "nodes"):
                task.total_steps = len(graph.nodes)
            self._tasks[task_id] = task

            self._broadcast("TASK_REGISTERED", task.to_dict())
            logger.info("[TASK_SCHEDULER] Registered task %s ('%s', priority=%s)", task_id, goal[:40], priority)
            return task

    submit_task = register_task

    def preempt_for_priority(self, urgent_task_id: str, urgent_priority: str = TaskPriority.HIGH.value) -> List[str]:
        """
        Safely pauses and checkpoints any running tasks with lower priority
        to guarantee immediate execution for urgent foreground commands.
        Returns list of preempted task IDs.
        """
        urgent_weight = TaskPriority.weight(urgent_priority)
        preempted_ids = []

        with self._lock:
            for tid, t in self._tasks.items():
                if tid == urgent_task_id:
                    continue
                if t.state == TaskExecutionState.RUNNING.value:
                    task_weight = TaskPriority.weight(t.priority)
                    if task_weight > urgent_weight:  # Higher number = lower priority
                        # Checkpoint & pause
                        t.create_checkpoint(f"preempt_{urgent_task_id}", {"preempted_by": urgent_task_id})
                        t.mark_paused(f"Preempted by urgent task '{urgent_task_id}'")
                        t.preempted_by = urgent_task_id
                        self._preempted_stack.append(tid)
                        preempted_ids.append(tid)
                        self._broadcast("TASK_PAUSED", {"task_id": tid, "reason": f"Preempted by {urgent_task_id}"})
                        logger.info("[TASK_SCHEDULER] Preempted running task %s for urgent %s", tid, urgent_task_id)

        return preempted_ids

    def resume_preempted(self, urgent_task_id: str) -> List[str]:
        """
        Resumes previously preempted tasks once the urgent task completes.
        Returns list of resumed task IDs.
        """
        resumed_ids = []
        with self._lock:
            # Check stack in reverse order
            remaining_stack = []
            for tid in reversed(self._preempted_stack):
                t = self._tasks.get(tid)
                if t and t.preempted_by == urgent_task_id and t.state == TaskExecutionState.PAUSED.value:
                    t.preempted_by = None
                    t.blockers = [b for b in t.blockers if urgent_task_id not in b]
                    t.mark_running()
                    resumed_ids.append(tid)
                    self._broadcast("TASK_RESUMED", {"task_id": tid, "resumed_from": urgent_task_id})
                    logger.info("[TASK_SCHEDULER] Resumed preempted task %s", tid)
                else:
                    remaining_stack.append(tid)
            self._preempted_stack = list(reversed(remaining_stack))
        return resumed_ids

    def pause_task(self, task_id: str, reason: str = "") -> bool:
        with self._lock:
            t = self._tasks.get(task_id)
            if t and t.state in (TaskExecutionState.RUNNING.value, TaskExecutionState.PENDING.value):
                t.create_checkpoint(f"user_pause_{int(time.time())}", {"reason": reason})
                t.mark_paused(reason or "User requested pause")
                self._broadcast("TASK_PAUSED", {"task_id": task_id, "reason": reason})
                return True
        return False

    def resume_task(self, task_id: str) -> bool:
        with self._lock:
            t = self._tasks.get(task_id)
            if t and t.state == TaskExecutionState.PAUSED.value:
                t.mark_running()
                self._broadcast("TASK_RESUMED", {"task_id": task_id})
                return True
        return False

    def cancel_task(self, task_id: str, reason: str = "") -> bool:
        with self._lock:
            t = self._tasks.get(task_id)
            if t and t.state not in (TaskExecutionState.COMPLETED.value, TaskExecutionState.CANCELLED.value):
                t.mark_cancelled(reason or "User cancelled")
                self._broadcast("TASK_CANCELLED", {"task_id": task_id, "reason": reason})
                return True
        return False

    def get_task(self, task_id: str) -> Optional[ManagedTask]:
        with self._lock:
            return self._tasks.get(task_id)

    def get_current_foreground_task(self, session_id: Optional[str] = None) -> Optional[ManagedTask]:
        """Returns the highest priority actively running task."""
        with self._lock:
            candidates = [
                t for t in self._tasks.values()
                if t.state == TaskExecutionState.RUNNING.value and (session_id is None or t.session_id == session_id)
            ]
            if not candidates:
                # Check paused tasks
                paused = [
                    t for t in self._tasks.values()
                    if t.state == TaskExecutionState.PAUSED.value and (session_id is None or t.session_id == session_id)
                ]
                return paused[-1] if paused else None

            # Sort by priority weight (lower = higher priority), then by updated_at descending
            candidates.sort(key=lambda x: (TaskPriority.weight(x.priority), -x.updated_at))
            return candidates[0]

    def list_tasks(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            tasks = list(self._tasks.values())
            if status:
                st = status.upper().strip()
                tasks = [t for t in tasks if t.state == st]
            tasks.sort(key=lambda x: x.updated_at, reverse=True)
            return [t.to_dict() for t in tasks]

    def get_active_tasks(self) -> List[Dict[str, Any]]:
        """Returns all tasks in scheduler."""
        with self._lock:
            return [t.to_dict() for t in self._tasks.values()]

    def get_scheduler_stats(self) -> Dict[str, Any]:
        with self._lock:
            running = sum(1 for t in self._tasks.values() if t.state == TaskExecutionState.RUNNING.value)
            paused = sum(1 for t in self._tasks.values() if t.state == TaskExecutionState.PAUSED.value)
            completed = sum(1 for t in self._tasks.values() if t.state == TaskExecutionState.COMPLETED.value)
            failed = sum(1 for t in self._tasks.values() if t.state == TaskExecutionState.FAILED.value)
            waiting = sum(1 for t in self._tasks.values() if t.state == TaskExecutionState.WAITING.value)
            blocked = sum(1 for t in self._tasks.values() if t.state == TaskExecutionState.BLOCKED.value)
            return {
                "total_tasks": len(self._tasks),
                "running": running,
                "paused": paused,
                "waiting": waiting,
                "blocked": blocked,
                "completed": completed,
                "failed": failed,
                "preempted_stack_depth": len(self._preempted_stack),
            }

    def create_checkpoint(
        self,
        task_id: str,
        checkpoint_id: Optional[str] = None,
        step: int = 0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Creates a named checkpoint for a task."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task:
                cid = checkpoint_id or f"cp_{int(time.time()*1000)}"
                if step > 0:
                    task.completed_steps = step
                return task.create_checkpoint(cid, metadata)
        return None

    # ─────────────────────────────────────────────────────────────────
    # 4. Natural Status Formatters (Spec Section 58-60)
    # ─────────────────────────────────────────────────────────────────

    def format_current_status(self, session_id: str = "default") -> str:
        """
        Formats natural language answer to 'Kya kar rahi ho?' based on real state.
        Zero hallucination policy.
        """
        active = self.get_current_foreground_task(session_id)
        if not active:
            return "Abhi koi active task execute nahi ho raha hai Boss. Aap agla command de sakte hain."

        agent_str = f" ({', '.join(active.assigned_agents)})" if active.assigned_agents else ""
        step_str = f"Step {active.completed_steps}/{active.total_steps}" if active.total_steps > 0 else ""
        subtask_str = f": {active.active_subtask}" if active.active_subtask else ""

        if active.state == TaskExecutionState.PAUSED.value:
            return f"Boss, '{active.goal}' task abhi paused hai. Checkpoint saved hai, resume karne ke liye 'continue' bolein."

        if active.blockers:
            blocker_text = "; ".join(active.blockers[:2])
            return f"Boss, '{active.goal}' par kaam chal raha tha lekin blocker aaya hai: {blocker_text}."

        return f"Boss, abhi '{active.goal}' execute kar rahi hoon{agent_str}. {step_str}{subtask_str} chal raha hai. Progress {int(active.progress*100)}% hai."

    def format_multitask_overview(self) -> Dict[str, Any]:
        """
        Formats structured multi-task state for 'Sab tasks ka kya status hai?'.
        """
        with self._lock:
            running = [t.to_dict() for t in self._tasks.values() if t.state == TaskExecutionState.RUNNING.value]
            paused = [t.to_dict() for t in self._tasks.values() if t.state == TaskExecutionState.PAUSED.value]
            waiting = [t.to_dict() for t in self._tasks.values() if t.state == TaskExecutionState.WAITING.value]
            blocked = [t.to_dict() for t in self._tasks.values() if t.state == TaskExecutionState.BLOCKED.value]
            completed = [t.to_dict() for t in self._tasks.values() if t.state == TaskExecutionState.COMPLETED.value]
            failed = [t.to_dict() for t in self._tasks.values() if t.state == TaskExecutionState.FAILED.value]

            return {
                "total_tasks": len(self._tasks),
                "running": running,
                "paused": paused,
                "waiting": waiting,
                "blocked": blocked,
                "completed": completed,
                "failed": failed,
                "summary": f"{len(running)} running, {len(paused)} paused, {len(completed)} completed, {len(failed)} failed.",
            }

    def _broadcast(self, event_type: str, data: Dict[str, Any]) -> None:
        """Emits real-time WebSocket event via realtime_sync if available."""
        try:
            from modules.realtime_sync import nova_broadcast
            nova_broadcast(event_type, data)
        except Exception:
            pass


def get_task_scheduler() -> NovaTaskScheduler:
    return NovaTaskScheduler.get_instance()
