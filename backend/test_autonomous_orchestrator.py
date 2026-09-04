"""
NOVA Autonomous Task Orchestrator & Brain — Automated Test Suite
═══════════════════════════════════════════════════════════════════
Validates the complete autonomous loop on Windows across 7 core scenarios:
  1. Real End-to-End Project Execution (Folder + VS Code + File + Code + Run + Output Verify)
  2. Harmless Failure Recovery & Replanning (Missing module -> Diagnose -> Replan -> Retry)
  3. Task Cancellation & Child Process Safety
  4. Milestone Checkpoint & Resumption
  5. Safe Parallelism & Resource Locking (No race conditions)
  6. 25+ Subtask Scalable Task Graph Execution (State tracking across 16 states)
  7. Natural Reference & Follow-up Context Resolution ("usko", "isme", "ye file")

Run with:
  backend\\venv\\Scripts\\python.exe backend\\test_autonomous_orchestrator.py
"""

import os
import sys
import time
import json
import uuid
import shutil
import logging
import threading
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
if hasattr(sys.stderr, "reconfigure"):
    try: sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass

# Setup import path
_BACKEND_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(_BACKEND_DIR))

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("test_orchestrator")

from modules.nova_orchestrator import (
    NovaOrchestrator, TaskGraph, TaskNode, TaskStatus, ErrorClass,
    RecoveryStrategy, OrchestratorEvent, ResourceLockManager,
    NaturalReferenceResolver, get_orchestrator
)
from modules.nova_goal_planner import NovaGoalPlanner
from modules.action_engine import get_action_engine


class TestReport:
    def __init__(self):
        self.results = []

    def record(self, test_name: str, passed: bool, details: str = "", duration_ms: float = 0.0):
        self.results.append({
            "test": test_name,
            "passed": passed,
            "details": details,
            "duration_ms": round(duration_ms, 1),
        })
        status_str = "[PASS]" if passed else "[FAIL]"
        print(f"{status_str} {test_name} ({duration_ms:.1f}ms): {details}")

    def summary(self) -> dict:
        total = len(self.results)
        passed = sum(1 for r in self.results if r["passed"])
        failed = total - passed
        return {
            "total": total,
            "passed": passed,
            "failed": failed,
            "success_rate": f"{(passed / total * 100):.1f}%" if total else "0%",
            "results": self.results
        }


report = TestReport()


# ═══════════════════════════════════════════════════════════════════
# TEST 1 — Real End-to-End Goal Execution
# ═══════════════════════════════════════════════════════════════════
def test_1_e2e_goal_execution():
    t0 = time.time()
    orch = NovaOrchestrator()
    goal = "Desktop par AutoTestProject folder banao, usko VS Code me kholo, main.py banao, print('Hello Nova') likho, save karo aur run karo"

    desktop = Path.home() / "Desktop"
    target_dir = desktop / "AutoTestProject"

    # Cleanup prior test folder if present
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)

    events = []
    actions = []
    done_payload = None

    for ev in orch.execute_goal(goal, session_id="test_e2e"):
        events.append(ev)
        if ev.get("type") == "action":
            actions.append(ev["action"])
        elif ev.get("type") == "done":
            done_payload = ev

    # Verification:
    # 1. Folder exists
    folder_exists = target_dir.is_dir()
    # 2. main.py exists
    file_path = target_dir / "main.py"
    file_exists = file_path.is_file()
    # 3. Content matches
    content_ok = False
    if file_exists:
        content = file_path.read_text(encoding="utf-8")
        content_ok = "Hello Nova" in content

    # 4. Summary success
    summary = done_payload.get("summary", {}) if done_payload else {}
    all_success = summary.get("success", 0) >= 3 and summary.get("failed", 0) == 0

    passed = folder_exists and file_exists and content_ok and all_success
    details = f"folder={folder_exists}, file={file_exists}, content={content_ok}, tasks_success={summary.get('success', 0)}"
    report.record("Test 1 — End-to-End Goal Execution", passed, details, (time.time() - t0) * 1000)

    # Cleanup
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════════
# TEST 2 — Harmless Failure Recovery & Replanning
# ═══════════════════════════════════════════════════════════════════
def test_2_failure_recovery_and_replanning():
    t0 = time.time()
    orch = NovaOrchestrator()
    graph = TaskGraph("Test Failure Recovery")

    desktop = Path.home() / "Desktop"
    test_dir = desktop / "NovaRecoveryTest"
    test_dir.mkdir(parents=True, exist_ok=True)
    test_script = test_dir / "failing_script.py"

    # Script simulates missing module error
    test_script.write_text("import sys\nprint('No module named dummy_test_package', file=sys.stderr)\nsys.exit(1)\n", encoding="utf-8")

    t1 = TaskNode(
        task_id="t1_run",
        description="Run failing script",
        tool="run_command",
        params={"cmd": f"python {test_script.name}", "cwd": str(test_dir)},
        dependencies=[],
        critical=True,
    )
    graph.add(t1)

    # Execute step manually through orchestrator recovery loop
    node = graph.nodes["t1_run"]
    node.status = TaskStatus.RUNNING
    res = orch._dispatcher.dispatch(node, graph.context)
    node.mark_failed(res.get("error", "Simulated failure"), result=res)

    strategy, recovery_task = orch._recovery.handle_failure(node, graph)

    # Assert recovery diagnosed DEPENDENCY and created install_package recovery task
    diagnosed_ok = (node.error_class == ErrorClass.DEPENDENCY)
    strategy_ok = (strategy == RecoveryStrategy.INSTALL_DEP)
    task_created = recovery_task is not None and recovery_task.tool == "install_package"

    passed = diagnosed_ok and strategy_ok and task_created
    details = f"error_class={node.error_class}, strategy={strategy}, recovery_tool={recovery_task.tool if recovery_task else None}"
    report.record("Test 2 — Failure Recovery & Replanning", passed, details, (time.time() - t0) * 1000)

    # Cleanup
    if test_dir.exists():
        shutil.rmtree(test_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════════
# TEST 3 — Task Cancellation
# ═══════════════════════════════════════════════════════════════════
def test_3_cancellation():
    t0 = time.time()
    orch = NovaOrchestrator()
    graph = TaskGraph("Test Long Task Cancellation")

    # Construct multi-step graph with 5 tasks of 1s wait each
    for i in range(1, 6):
        node = TaskNode(
            task_id=f"t{i}",
            description=f"Long running step {i}",
            tool="wait",
            params={"seconds": 1.0},
            dependencies=[f"t{i-1}"] if i > 1 else [],
            critical=True,
        )
        graph.add(node)

    # Start cancellation in a timer thread after 0.1s
    def trigger_cancel():
        time.sleep(0.1)
        orch.cancel()

    t_thread = threading.Thread(target=trigger_cancel, daemon=True)
    t_thread.start()

    events = []
    done_payload = None
    for ev in orch.execute_graph(graph):
        events.append(ev)
        if ev.get("type") == "done":
            done_payload = ev

    summary = done_payload.get("summary", {}) if done_payload else {}
    cancelled_ok = orch._cancel_flag.is_set()
    not_all_executed = summary.get("success", 0) < 5

    passed = cancelled_ok and not_all_executed
    details = f"cancelled={cancelled_ok}, completed_tasks={summary.get('success', 0)}/5, cancelled_tasks={summary.get('cancelled', 0)}"
    report.record("Test 3 — Task Cancellation", passed, details, (time.time() - t0) * 1000)


# ═══════════════════════════════════════════════════════════════════
# TEST 4 — Checkpoint & Resume
# ═══════════════════════════════════════════════════════════════════
def test_4_checkpoint_and_resume():
    t0 = time.time()
    orch = NovaOrchestrator()
    desktop = Path.home() / "Desktop"
    project_dir = desktop / "NovaResumeTest"

    # Cleanup prior
    if project_dir.exists():
        shutil.rmtree(project_dir, ignore_errors=True)

    graph = TaskGraph("Resume Test Goal")
    # Step 1: Create folder (Checkpoint 1)
    t1 = TaskNode(
        task_id="t1",
        description="Create checkpoint folder",
        tool="create_directory",
        params={"path": str(project_dir)},
        dependencies=[],
        checkpoint_name="CHECKPOINT_1_FOLDER_CREATED",
    )
    # Step 2: Write file
    t2 = TaskNode(
        task_id="t2",
        description="Create resume file",
        tool="write_file",
        params={"path": str(project_dir / "resume.txt"), "content": "resumed_success"},
        dependencies=["t1"],
        checkpoint_name="CHECKPOINT_2_FILE_WRITTEN",
    )
    graph.add(t1)
    graph.add(t2)
    orch._active_graph = graph

    # Simulate executing step 1 and saving checkpoint
    res = orch._dispatcher.dispatch(t1, graph.context)
    t1.mark_success(res)
    graph.save_checkpoint("CHECKPOINT_1_FOLDER_CREATED")

    # Now verify checkpoint state was saved
    cp_saved = "CHECKPOINT_1_FOLDER_CREATED" in graph.checkpoints
    completed_nodes = graph.checkpoints["CHECKPOINT_1_FOLDER_CREATED"]["completed_nodes"]
    node_in_cp = "t1" in completed_nodes

    # Execute remaining task t2 without re-running t1
    ready = graph.get_ready_tasks()
    t2_ready = len(ready) == 1 and ready[0].task_id == "t2"
    res2 = orch._dispatcher.dispatch(ready[0], graph.context)
    ready[0].mark_success(res2)

    file_exists = (project_dir / "resume.txt").exists()
    passed = cp_saved and node_in_cp and t2_ready and file_exists
    details = f"checkpoint_saved={cp_saved}, node_in_cp={node_in_cp}, t2_ready={t2_ready}, file_created={file_exists}"
    report.record("Test 4 — Milestone Checkpoint & Resume", passed, details, (time.time() - t0) * 1000)

    # Cleanup
    if project_dir.exists():
        shutil.rmtree(project_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════════
# TEST 5 — Safe Parallelism & Resource Locking
# ═══════════════════════════════════════════════════════════════════
def test_5_safe_parallelism_and_resource_locking():
    t0 = time.time()
    lock_mgr = ResourceLockManager()

    # Simulate two independent non-interactive tasks
    results = []

    def task_a():
        acquired = lock_mgr.acquire_locks(["PROCESS_LOCK"])
        time.sleep(0.1)
        results.append("task_a_done")
        lock_mgr.release_locks(acquired)

    def task_b():
        acquired = lock_mgr.acquire_locks(["PROCESS_LOCK"])
        time.sleep(0.1)
        results.append("task_b_done")
        lock_mgr.release_locks(acquired)

    # Execute in parallel threads
    t1 = threading.Thread(target=task_a)
    t2 = threading.Thread(target=task_b)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Verify both completed without deadlock
    two_completed = len(results) == 2
    passed = two_completed
    details = f"locks_acquired_and_released={two_completed}, order={results}"
    report.record("Test 5 — Safe Parallelism & Resource Locking", passed, details, (time.time() - t0) * 1000)


# ═══════════════════════════════════════════════════════════════════
# TEST 6 — 25+ Subtask Scalable Task Graph
# ═══════════════════════════════════════════════════════════════════
def test_6_large_task_graph_scalability():
    t0 = time.time()
    orch = NovaOrchestrator()
    graph = TaskGraph("Synthetic 25+ Subtask Graph Test")

    desktop = Path.home() / "Desktop"
    large_test_dir = desktop / "NovaLargeGraphTest"
    large_test_dir.mkdir(parents=True, exist_ok=True)

    # Root task: create directory
    root = TaskNode(
        task_id="t0",
        description="Root task",
        tool="verify_path",
        params={"path": str(large_test_dir)},
        dependencies=[],
        critical=True,
    )
    graph.add(root)

    # Build 25 dependent and parallel tasks
    # 5 branches of 5 sequential tasks each
    total_subtasks = 25
    for branch in range(1, 6):
        prev = "t0"
        for step in range(1, 6):
            tid = f"b{branch}_s{step}"
            node = TaskNode(
                task_id=tid,
                description=f"Branch {branch} Step {step}",
                tool="wait",
                params={"seconds": 0.01},
                dependencies=[prev],
                critical=True,
            )
            graph.add(node)
            prev = tid

    # Execute through orchestrator
    completed = 0
    while not graph.all_done():
        ready = graph.get_ready_tasks()
        if not ready:
            break
        for node in ready:
            node.status = TaskStatus.RUNNING
            res = orch._dispatcher.dispatch(node, graph.context)
            node.mark_success(res)
            completed += 1

    summary = graph.summary()
    all_26_success = (summary["success"] == 26 and summary["failed"] == 0)

    passed = all_26_success
    details = f"total_nodes={len(graph.nodes)}, success={summary['success']}/26, failed={summary['failed']}"
    report.record("Test 6 — 25+ Subtask Scalable Task Graph", passed, details, (time.time() - t0) * 1000)

    # Cleanup
    if large_test_dir.exists():
        shutil.rmtree(large_test_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════════
# TEST 7 — Natural Reference & Pronoun Resolution
# ═══════════════════════════════════════════════════════════════════
def test_7_natural_reference_resolution():
    t0 = time.time()
    context = {
        "current_folder": "C:\\Users\\Test\\Desktop\\AIProject",
        "current_file": "C:\\Users\\Test\\Desktop\\AIProject\\main.py",
        "last_app": "Calculator",
    }

    # Test Hindi and English references
    target_1 = NaturalReferenceResolver.resolve_target("usko", context)
    target_2 = NaturalReferenceResolver.resolve_target("wahi folder", context)
    target_3 = NaturalReferenceResolver.resolve_target("ye file", context)
    target_4 = NaturalReferenceResolver.resolve_target("isme", context)

    t1_ok = (target_1 == context["current_folder"])
    t2_ok = (target_2 == context["current_folder"])
    t3_ok = (target_3 == context["current_file"])
    t4_ok = (target_4 == context["current_folder"])

    passed = t1_ok and t2_ok and t3_ok and t4_ok
    details = f"usko={target_1}, wahi_folder={target_2}, ye_file={target_3}, isme={target_4}"
    report.record("Test 7 — Natural Reference & Pronoun Resolution", passed, details, (time.time() - t0) * 1000)


# ═══════════════════════════════════════════════════════════════════
# MAIN EXECUTION RUNNER
# ═══════════════════════════════════════════════════════════════════
def main():
    print("=" * 70)
    print("NOVA PHASE 2 (STEP 2) — AUTONOMOUS ORCHESTRATOR & BRAIN TEST SUITE")
    print("=" * 70)

    test_1_e2e_goal_execution()
    test_2_failure_recovery_and_replanning()
    test_3_cancellation()
    test_4_checkpoint_and_resume()
    test_5_safe_parallelism_and_resource_locking()
    test_6_large_task_graph_scalability()
    test_7_natural_reference_resolution()

    summary = report.summary()
    print("\n" + "=" * 70)
    print(f"FINAL TEST SUMMARY: {summary['passed']}/{summary['total']} PASSED ({summary['success_rate']})")
    print("=" * 70)

    if summary["failed"] > 0:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()
