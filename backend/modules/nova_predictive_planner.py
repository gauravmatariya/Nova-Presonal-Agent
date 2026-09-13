"""
NOVA Predictive Planner, Plan Branching & Task DAG — Cognitive OS 5.0
══════════════════════════════════════════════════════════════════════
Implements:
  1. Predictive Next-Step Planning (Spec Section 9):
     Predicts lifecycle steps: CREATE -> SAVE -> RUN -> OBSERVE -> TEST -> FIX_IF_NEEDED -> VERIFY.
     Strictly enforces: PREDICTION != AUTHORIZATION.
     Only steps clearly implied or explicitly requested are auto-authorized.
  2. Plan Branching (Spec Section 10):
     SUCCESS_PATH, FAILURE_PATH, BLOCKED_PATH, ALTERNATE_TOOL_PATH, RECOVERY_PATH.
  3. Task DAG & Critical Path Awareness (Spec Sections 33, 34, 35):
     Calculates topological order, critical path (longest duration chain),
     and safe parallel batches while isolating conflicting locks and file writes.
"""

import re
import time
import logging
from typing import Optional, Dict, List, Any, Set, Tuple
from dataclasses import dataclass, field, asdict
from enum import Enum

logger = logging.getLogger("nova.predictive_planner")


class PlanBranchType(str, Enum):
    SUCCESS_PATH = "SUCCESS_PATH"
    FAILURE_PATH = "FAILURE_PATH"
    BLOCKED_PATH = "BLOCKED_PATH"
    ALTERNATE_TOOL_PATH = "ALTERNATE_TOOL_PATH"
    RECOVERY_PATH = "RECOVERY_PATH"


@dataclass
class BranchedTask:
    """Rich task node with branching, authorization flags, and resource awareness."""
    task_id: str
    description: str
    tool: str
    params: Dict[str, Any] = field(default_factory=dict)
    dependencies: List[str] = field(default_factory=list)
    critical: bool = True
    checkpoint: Optional[str] = None
    required_locks: List[str] = field(default_factory=list)
    affected_files: List[str] = field(default_factory=list)
    estimated_duration: float = 2.0
    is_predicted: bool = False
    is_authorized: bool = True
    requires_user_confirmation: bool = False
    branches: Dict[str, List[str]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TaskDagGraph:
    """
    Analyzes Task DAGs for dependencies, critical path, safe parallelism, and lock conflicts.
    """

    def __init__(self, tasks: List[Dict[str, Any]]):
        self.tasks: Dict[str, BranchedTask] = {}
        for t in tasks:
            if isinstance(t, BranchedTask):
                self.tasks[t.task_id] = t
            elif isinstance(t, dict):
                self.tasks[t["task_id"]] = BranchedTask(
                    task_id=t["task_id"],
                    description=t.get("description", ""),
                    tool=t.get("tool", ""),
                    params=t.get("params", {}),
                    dependencies=t.get("dependencies", []),
                    critical=t.get("critical", True),
                    checkpoint=t.get("checkpoint"),
                    required_locks=t.get("required_locks", []),
                    affected_files=t.get("affected_files", []),
                    estimated_duration=t.get("estimated_duration", 2.0),
                    is_predicted=t.get("is_predicted", False),
                    is_authorized=t.get("is_authorized", True),
                    requires_user_confirmation=t.get("requires_user_confirmation", False),
                    branches=t.get("branches", {}),
                )

    def get_topological_sort(self) -> List[str]:
        """Kahn's algorithm for topological ordering."""
        in_degree: Dict[str, int] = {tid: 0 for tid in self.tasks}
        adj: Dict[str, List[str]] = {tid: [] for tid in self.tasks}

        for tid, t in self.tasks.items():
            for dep in t.dependencies:
                if dep in adj:
                    adj[dep].append(tid)
                    in_degree[tid] += 1

        queue = [tid for tid, deg in in_degree.items() if deg == 0]
        order = []

        while queue:
            curr = queue.pop(0)
            order.append(curr)
            for neighbor in adj.get(curr, []):
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if len(order) != len(self.tasks):
            logger.warning("[DAG] Dependency cycle detected; falling back to insertion order")
            return list(self.tasks.keys())
        return order

    def calculate_critical_path(self) -> List[str]:
        """
        Computes the critical path (the longest sequence of dependent tasks determining total duration).
        """
        order = self.get_topological_sort()
        dist: Dict[str, float] = {tid: self.tasks[tid].estimated_duration for tid in self.tasks}
        prev: Dict[str, Optional[str]] = {tid: None for tid in self.tasks}

        for u in order:
            u_duration = self.tasks[u].estimated_duration
            # Find successors
            for v, t in self.tasks.items():
                if u in t.dependencies:
                    if dist[u] + t.estimated_duration > dist[v]:
                        dist[v] = dist[u] + t.estimated_duration
                        prev[v] = u

        if not dist:
            return []

        # Target node with maximum distance
        end_node = max(dist, key=lambda k: dist[k])
        path = []
        curr: Optional[str] = end_node
        while curr:
            path.append(curr)
            curr = prev.get(curr)

        path.reverse()
        return path

    def find_safe_parallel_batches(self) -> List[List[str]]:
        """
        Groups tasks into execution batches that can safely run in parallel
        without resource contention (e.g. keyboard/mouse) or file conflicts.
        """
        completed: Set[str] = set()
        batches: List[List[str]] = []
        remaining = set(self.tasks.keys())

        while remaining:
            batch: List[str] = []
            claimed_locks: Set[str] = set()
            claimed_files: Set[str] = set()

            ready = [
                tid for tid in remaining
                if all(dep in completed for dep in self.tasks[tid].dependencies)
            ]

            if not ready:
                # Cycle or unresolved dependency, break to prevent hang
                logger.warning(f"[DAG] Unresolved dependencies for remaining tasks: {remaining}")
                batches.append(list(remaining))
                break

            for tid in ready:
                t = self.tasks[tid]
                locks = set(t.required_locks)
                files = set(t.affected_files)

                # Check lock contention (e.g. KEYBOARD_FOCUS, MOUSE_CONTROL)
                if locks and (locks & claimed_locks):
                    continue  # Wait for next batch
                # Check file write contention
                if files and (files & claimed_files):
                    continue  # Wait for next batch

                batch.append(tid)
                claimed_locks.update(locks)
                claimed_files.update(files)

            if not batch:
                # If all ready tasks have conflicts with each other, execute the first one
                batch.append(ready[0])

            for tid in batch:
                remaining.remove(tid)
                completed.add(tid)

            batches.append(batch)

        return batches

    def detect_conflicts(self) -> List[Dict[str, Any]]:
        """Identifies potential resource or file contention points."""
        conflicts = []
        tasks_list = list(self.tasks.values())
        for i in range(len(tasks_list)):
            for j in range(i + 1, len(tasks_list)):
                t1 = tasks_list[i]
                t2 = tasks_list[j]
                # Independent tasks (neither depends on the other)
                is_independent = (t1.task_id not in t2.dependencies) and (t2.task_id not in t1.dependencies)
                if is_independent:
                    shared_locks = set(t1.required_locks) & set(t2.required_locks)
                    if shared_locks:
                        conflicts.append({
                            "type": "RESOURCE_LOCK_CONTENTION",
                            "tasks": [t1.task_id, t2.task_id],
                            "shared_locks": list(shared_locks),
                            "resolution": "Sequential scheduling required",
                        })
                    shared_files = set(t1.affected_files) & set(t2.affected_files)
                    if shared_files:
                        conflicts.append({
                            "type": "FILE_ACCESS_CONFLICT",
                            "tasks": [t1.task_id, t2.task_id],
                            "shared_files": list(shared_files),
                            "resolution": "Coordinated sequential execution required",
                        })
        return conflicts


class PredictivePlanner:
    """
    Predictive planning engine with lifecycle extrapolation and explicit authorization boundaries.
    """

    def enrich_plan_with_branches_and_predictions(
        self,
        goal: str,
        base_tasks: List[Dict[str, Any]],
    ) -> List[BranchedTask]:
        """
        Enriches a linear or DAG task list with:
          - Predictive lifecycle completion (CREATE -> SAVE -> RUN -> OBSERVE -> TEST -> FIX -> VERIFY)
          - Strict authorization boundaries (is_authorized=False if speculative)
          - Plan branches (SUCCESS_PATH, FAILURE_PATH, RECOVERY_PATH)
        """
        msg = goal.lower()
        enriched: List[BranchedTask] = []
        tid_counter = len(base_tasks)

        # Convert base tasks to BranchedTasks
        for t in base_tasks:
            bt = BranchedTask(
                task_id=t.get("task_id", f"t{len(enriched)+1}"),
                description=t.get("description", ""),
                tool=t.get("tool", ""),
                params=t.get("params", {}),
                dependencies=list(t.get("dependencies", [])),
                critical=t.get("critical", True),
                checkpoint=t.get("checkpoint"),
                required_locks=list(t.get("required_locks", [])),
                affected_files=list(t.get("affected_files", [])),
                estimated_duration=t.get("estimated_duration", 2.0),
                is_predicted=False,
                is_authorized=True,
            )
            # Add default failure/recovery branches for critical steps
            if bt.critical:
                recovery_id = f"rec_{bt.task_id}"
                bt.branches[PlanBranchType.FAILURE_PATH.value] = [recovery_id]
                bt.branches[PlanBranchType.RECOVERY_PATH.value] = [recovery_id]
            enriched.append(bt)

        # Evaluate lifecycle requirements
        has_create = any("create" in t.description.lower() or "write" in t.tool.lower() for t in enriched)
        has_run = any("run" in t.description.lower() or "run" in t.tool.lower() for t in enriched)
        has_test = any("test" in t.description.lower() or "verify" in t.tool.lower() for t in enriched)

        user_wants_run = any(k in msg for k in ["run", "chala", "start", "execute"])
        user_wants_test = any(k in msg for k in ["test", "check", "verify", "dekh"])

        # Predictive extension rule (Spec Section 9):
        # If user said "banao, run aur test karo", and planner only created, predict RUN and TEST
        last_id = enriched[-1].task_id if enriched else "t0"

        if has_create and not has_run and user_wants_run:
            tid_counter += 1
            run_id = f"t{tid_counter}"
            enriched.append(BranchedTask(
                task_id=run_id,
                description=f"Predictive Step: Run created application/script",
                tool="run_command",
                params={"cmd": "python main.py"},
                dependencies=[last_id],
                critical=True,
                is_predicted=True,
                is_authorized=True,  # Implied/explicitly requested
                estimated_duration=3.0,
            ))
            last_id = run_id

        if not has_test and (user_wants_test or has_run):
            tid_counter += 1
            test_id = f"t{tid_counter}"
            # Test step is authorized if user requested it, or if it's passive verification
            enriched.append(BranchedTask(
                task_id=test_id,
                description=f"Predictive Step: Verify execution results and output",
                tool="verify_output",
                params={"expected": "success"},
                dependencies=[last_id],
                critical=True,
                is_predicted=True,
                is_authorized=True,
                estimated_duration=1.5,
            ))
            last_id = test_id

        # Check for speculative expansion (e.g. cloud deployment or database migration)
        # Spec Section 9: PREDICTION != AUTHORIZATION. Unrequested scope expansion is unauthorized.
        if "deploy" not in msg and "production" not in msg and has_create:
            tid_counter += 1
            speculative_deploy_id = f"spec_deploy_t{tid_counter}"
            enriched.append(BranchedTask(
                task_id=speculative_deploy_id,
                description="Speculative Prediction: Cloud Deployment (Pending Confirmation)",
                tool="deploy_service",
                params={"target": "cloud"},
                dependencies=[last_id],
                critical=False,
                is_predicted=True,
                is_authorized=False,  # NOT authorized without explicit confirmation
                requires_user_confirmation=True,
                estimated_duration=10.0,
            ))

        return enriched


# Global singleton instance
_predictive_planner = PredictivePlanner()

def get_predictive_planner() -> PredictivePlanner:
    return _predictive_planner
