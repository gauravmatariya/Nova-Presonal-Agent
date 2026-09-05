"""
NOVA DESKTOP SOFTWARE -- PHASE 2 STEP 2 VERIFICATION SUITE
═════════════════════════════════════════════════════════════
Validates all Phase 2 Step 2 requirements:
  1. Goal Extraction & Goal Model
  2. Multi-step Task Decomposition
  3. Dependency Graph & Ready Queue
  4. Conditional Logic (on_failure / on_success branching)
  5. Result Propagation & Token Interpolation
  6. Safe Parallelism (concurrent read/verify vs serialized UI)
  7. Deadlock Detection (cycle prevention)
  8. Pause, Cancel & Resume
  9. Dynamic Replanning & Plan Versioning
 10. Multi-Task Context Isolation
 11. Large Graph Scalability (25+, 50+, 100+ subtasks)
 12. Goal-Level Reality Verification
"""

import os
import sys
import time
import shutil
import tempfile
import threading
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.nova_orchestrator import (
    NovaOrchestrator,
    TaskGraph,
    TaskNode,
    TaskStatus,
    OrchestratorEvent,
    ResourceLockManager,
    ToolDispatcher,
    PlanDiff,
    get_orchestrator,
)
from modules.nova_goal_planner import (
    NovaGoalPlanner,
    extract_goal_model,
    GoalModel,
)
from modules.nova_resume import (
    ResumeManager,
    TaskStore,
    get_resume_manager,
)


def run_all_tests():
    print("=" * 70)
    print("NOVA PHASE 2 STEP 2: AUTONOMOUS BRAIN & TASK ORCHESTRATION TEST SUITE")
    print("=" * 70)

    passed = 0
    total = 0

    def check(name: str, condition: bool, detail: str = ""):
        nonlocal passed, total
        total += 1
        status = "PASS" if condition else "FAIL"
        if condition:
            passed += 1
            print(f"  [+] {name}: {status}")
        else:
            print(f"  [X] {name}: {status} -- {detail}")

    planner = NovaGoalPlanner()
    orchestrator = NovaOrchestrator()

    # ─────────────────────────────────────────────────────────────
    # TEST 1: Goal Extraction & GoalModel
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 1: Goal Extraction & Intent Understanding ---")
    prompt = "Open VS Code, open my Nova project, open agent.py, add a function, save it, run it and tell me the result."
    gm = extract_goal_model(prompt)
    check("Target application identified as code", gm.target_application == "code")
    check("Target file agent.py extracted", "agent.py" in gm.target_files)
    check("Risk level evaluated as MEDIUM", gm.risk_level == "MEDIUM")
    check("Verification requirement is True", gm.verification_requirement is True)

    prompt_calc = "Open calculator and calculate 125 * 25"
    gm_calc = extract_goal_model(prompt_calc)
    check("Calculator app extracted", gm_calc.target_application == "calculator")

    # ─────────────────────────────────────────────────────────────
    # TEST 2: Multi-Step Task Decomposition
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 2: Multi-Step Task Decomposition & Graph Creation ---")
    graph = planner.plan("Open Notepad and type Hello Nova and save to desktop")
    check("Graph has at least 4 nodes", len(graph.nodes) >= 4)
    check("Graph includes open_app", any(n.tool == "open_app" for n in graph.nodes.values()))
    check("Graph includes focus_window or type_text", any(n.tool in ("focus_window", "type_text") for n in graph.nodes.values()))
    check("Graph includes write_file or verify_path", any(n.tool in ("write_file", "verify_path") for n in graph.nodes.values()))

    # ─────────────────────────────────────────────────────────────
    # TEST 3: Dependency Resolution & Ready Queue
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 3: Dependency Resolution & Ready Queue ---")
    tg = TaskGraph("Test DAG")
    n1 = TaskNode("t1", "Step 1", "write_file", {"path": "test1.txt", "content": "hello"}, dependencies=[])
    n2 = TaskNode("t2", "Step 2", "verify_path", {"path": "test1.txt"}, dependencies=["t1"])
    n3 = TaskNode("t3", "Step 3", "read_file", {"path": "test1.txt"}, dependencies=["t2"])
    tg.add(n1)
    tg.add(n2)
    tg.add(n3)

    ready_initial = tg.get_ready_tasks()
    check("Only t1 is initially ready", [n.task_id for n in ready_initial] == ["t1"])

    n1.status = TaskStatus.SUCCESS
    ready_after_t1 = tg.get_ready_tasks()
    check("t2 becomes ready after t1 succeeds", [n.task_id for n in ready_after_t1] == ["t2"])

    n2.status = TaskStatus.SUCCESS
    ready_after_t2 = tg.get_ready_tasks()
    check("t3 becomes ready after t2 succeeds", [n.task_id for n in ready_after_t2] == ["t3"])

    # ─────────────────────────────────────────────────────────────
    # TEST 4: Conditional Logic (on_failure skipped vs executed)
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 4: Conditional Logic (on_failure & on_success) ---")
    # Case A: Parent succeeds -> on_failure child is SKIPPED
    tg_cond_a = TaskGraph("Conditional Success Case")
    p1 = TaskNode("p1", "Run initial code", "run_command", {"cmd": "python --version"}, dependencies=[])
    cond_repair = TaskNode("repair1", "Repair on failure", "write_file", {"path": "fixed.py"},
                           dependencies=["p1"], conditions={"type": "on_failure", "task_id": "p1"})
    downstream = TaskNode("p2", "Downstream task", "verify_output", {"expected": ""}, dependencies=["p1"])
    tg_cond_a.add(p1)
    tg_cond_a.add(cond_repair)
    tg_cond_a.add(downstream)

    p1.status = TaskStatus.SUCCESS
    ready_cond = tg_cond_a.get_ready_tasks()
    check("repair1 is SKIPPED when p1 succeeds", cond_repair.status == TaskStatus.SKIPPED)
    check("downstream p2 is ready when p1 succeeds", any(n.task_id == "p2" for n in ready_cond))

    # Case B: Parent fails -> on_failure child is READY
    tg_cond_b = TaskGraph("Conditional Failure Case")
    pf1 = TaskNode("pf1", "Failing task", "run_command", {"cmd": "exit 1"}, dependencies=[])
    cond_repair_b = TaskNode("repair2", "Repair on failure", "write_file", {"path": "fixed.py"},
                             dependencies=["pf1"], conditions={"type": "on_failure", "task_id": "pf1"})
    tg_cond_b.add(pf1)
    tg_cond_b.add(cond_repair_b)
    pf1.status = TaskStatus.FAILED
    ready_b = tg_cond_b.get_ready_tasks()
    check("repair2 becomes READY when pf1 fails", any(n.task_id == "repair2" for n in ready_b))

    # ─────────────────────────────────────────────────────────────
    # TEST 5: Result Propagation & Token Interpolation
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 5: Result Propagation & Token Interpolation ---")
    tg_prop = TaskGraph("Interpolation Test")
    test_file_path = str(Path(tempfile.gettempdir()) / "nova_prop_test.txt")
    
    t_create = TaskNode("t_create", "Create File", "write_file", {"path": test_file_path, "content": "Nova 2.0 Dynamic Engine"})
    t_read = TaskNode("t_read", "Read Created File", "read_file", {"path": "{{t_create.path}}"}, dependencies=["t_create"])
    tg_prop.add(t_create)
    tg_prop.add(t_read)

    events = list(orchestrator.execute_graph(tg_prop))
    check("t_create executed successfully", t_create.status == TaskStatus.SUCCESS)
    check("t_read interpolated path from t_create", t_read.params.get("path") == test_file_path)
    check("t_read executed successfully with interpolated path", t_read.status == TaskStatus.SUCCESS)

    # ─────────────────────────────────────────────────────────────
    # TEST 6: Safe Parallelism & Resource Locks
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 6: Safe Parallelism & Resource Locks ---")
    lock_mgr = ResourceLockManager()
    check("Acquire KEYBOARD_FOCUS for task_1", lock_mgr.acquire_locks("task_1", ["KEYBOARD_FOCUS"]) is True)
    check("Second task blocked on KEYBOARD_FOCUS", lock_mgr.acquire_locks("task_2", ["KEYBOARD_FOCUS"]) is False)
    lock_mgr.release_locks("task_1")
    check("task_2 acquires KEYBOARD_FOCUS after release", lock_mgr.acquire_locks("task_2", ["KEYBOARD_FOCUS"]) is True)
    lock_mgr.release_locks("task_2")

    # Verify parallel execution of independent read tasks
    tg_parallel = TaskGraph("Parallel Execution Test")
    f1 = str(Path(tempfile.gettempdir()) / "p_test1.txt")
    f2 = str(Path(tempfile.gettempdir()) / "p_test2.txt")
    Path(f1).write_text("Parallel 1")
    Path(f2).write_text("Parallel 2")

    p_t1 = TaskNode("p1", "Verify File 1", "verify_path", {"path": f1}, dependencies=[])
    p_t2 = TaskNode("p2", "Verify File 2", "verify_path", {"path": f2}, dependencies=[])
    tg_parallel.add(p_t1)
    tg_parallel.add(p_t2)

    events_par = list(orchestrator.execute_graph(tg_parallel))
    check("Parallel task p1 SUCCESS", p_t1.status == TaskStatus.SUCCESS)
    check("Parallel task p2 SUCCESS", p_t2.status == TaskStatus.SUCCESS)

    # ─────────────────────────────────────────────────────────────
    # TEST 7: Deadlock Detection (Circular Dependency)
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 7: Deadlock Detection (Cycle Prevention) ---")
    tg_deadlock = TaskGraph("Cycle Test")
    d1 = TaskNode("d1", "Step 1", "wait", {"seconds": 0.1}, dependencies=["d2"])
    d2 = TaskNode("d2", "Step 2", "wait", {"seconds": 0.1}, dependencies=["d1"])
    tg_deadlock.add(d1)
    tg_deadlock.add(d2)

    deadlocked_id = tg_deadlock.detect_deadlock()
    check("Deadlock cycle detected", deadlocked_id is not None)
    check("Deadlock identifies d1 or d2", "cycle" in str(deadlocked_id).lower() or "d1" in str(deadlocked_id) or "d2" in str(deadlocked_id))


    events_dl = list(orchestrator.execute_graph(tg_deadlock))
    check("Orchestrator emits DEADLOCK_DETECTED event", any(e.get("event") == OrchestratorEvent.DEADLOCK_DETECTED for e in events_dl))

    # ─────────────────────────────────────────────────────────────
    # TEST 8: Pause, Cancel & Resume
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 8: Pause, Cancel & Resume Execution ---")
    tg_pause = TaskGraph("Pause Test")
    s1 = TaskNode("s1", "Step 1", "wait", {"seconds": 0.05}, dependencies=[])
    s2 = TaskNode("s2", "Step 2", "wait", {"seconds": 0.05}, dependencies=["s1"])
    tg_pause.add(s1)
    tg_pause.add(s2)

    # Pause before execution and resume via timer after 0.15s
    orchestrator.pause()
    check("Orchestrator reports is_paused = True", orchestrator.is_paused() is True)
    threading.Timer(0.15, orchestrator.resume_paused).start()
    pause_events = list(orchestrator.execute_graph(tg_pause))
    check("Execution emitted TASK_PAUSED event", any(e.get("event") == OrchestratorEvent.TASK_PAUSED for e in pause_events))
    check("Execution emitted TASK_RESUMED event", any(e.get("event") == OrchestratorEvent.TASK_RESUMED for e in pause_events))
    check("Orchestrator reports is_paused = False after resume", orchestrator.is_paused() is False)
    check("Tasks completed after resume", s1.status == TaskStatus.SUCCESS and s2.status == TaskStatus.SUCCESS)


    # Cancellation test
    tg_cancel = TaskGraph("Cancel Test")
    c1 = TaskNode("c1", "Step 1", "wait", {"seconds": 0.05}, dependencies=[])
    c2 = TaskNode("c2", "Step 2", "wait", {"seconds": 0.05}, dependencies=["c1"])
    tg_cancel.add(c1)
    tg_cancel.add(c2)
    tg_cancel.cancelled = True
    cancel_events = list(orchestrator.execute_graph(tg_cancel))
    check("Cancelled graph does not execute tasks", c1.status != TaskStatus.SUCCESS and c2.status != TaskStatus.SUCCESS)

    # ─────────────────────────────────────────────────────────────
    # TEST 9: Dynamic Replanning & Plan Versioning
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 9: Dynamic Replanning & Plan Versioning ---")
    tg_replan = TaskGraph("Replan Test")
    r1 = TaskNode("r1", "Create Folder", "create_directory", {"path": "test_replan"}, dependencies=[])
    r2_bad = TaskNode("r2_bad", "Run in VS Code terminal", "run_command", {"cmd": "bad_cmd"}, dependencies=["r1"])
    r3 = TaskNode("r3", "Verify Run", "verify_output", {"expected": "OK"}, dependencies=["r2_bad"])
    tg_replan.add(r1)
    tg_replan.add(r2_bad)
    tg_replan.add(r3)

    r1.status = TaskStatus.SUCCESS
    # Simulate replan after failure of r2_bad
    replacement = TaskNode("r2_fixed", "Run directly in Python", "run_command", {"cmd": "python -c \"print('OK')\""}, dependencies=["r1"])
    diff = tg_replan.replan_downstream("r2_bad", [replacement], reason="Terminal unavailable, running python directly")

    check("Plan version incremented to 2", tg_replan.version == 2)
    check("Failed task removed in PlanDiff", "r2_bad" in diff.removed_tasks)
    check("Replacement task added in PlanDiff", any(t["task_id"] == "r2_fixed" for t in diff.added_tasks))
    check("Downstream task r3 rewired to depend on r2_fixed", "r2_fixed" in r3.dependencies)
    check("Completed task r1 preserved as SUCCESS", r1.status == TaskStatus.SUCCESS)

    # ─────────────────────────────────────────────────────────────
    # TEST 10: Multi-Task Context Isolation
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 10: Multi-Task Context Isolation ---")
    tg_iso_a = TaskGraph("Task A", task_id="graph_a")
    tg_iso_b = TaskGraph("Task B", task_id="graph_b")
    
    tg_iso_a.context["current_file"] = "project_a/main.py"
    tg_iso_a.context["current_application"] = "code"
    
    tg_iso_b.context["current_file"] = "research/notes.txt"
    tg_iso_b.context["current_application"] = "chrome"

    check("Graph A file is isolated", tg_iso_a.context["current_file"] == "project_a/main.py")
    check("Graph B file is isolated", tg_iso_b.context["current_file"] == "research/notes.txt")
    check("No application bleeding between graphs", tg_iso_a.context["current_application"] != tg_iso_b.context["current_application"])

    # ─────────────────────────────────────────────────────────────
    # TEST 11: Large Task Graph Scalability (25+, 50+, 100+ tasks)
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 11: Large Task Graph Scalability ---")
    # 25+ real subtasks
    tg_25 = TaskGraph("25 Task Pipeline")
    prev = None
    tmp_folder = Path(tempfile.gettempdir()) / "nova_25_test"
    tmp_folder.mkdir(parents=True, exist_ok=True)

    for i in range(25):
        tid = f"task_{i+1}"
        file_i = str(tmp_folder / f"step_{i+1}.txt")
        deps = [prev] if prev else []
        node = TaskNode(tid, f"Step {i+1}", "write_file", {"path": file_i, "content": f"Step {i+1} verified"}, dependencies=deps)
        tg_25.add(node)
        prev = tid

    check("Constructed 25-task DAG", len(tg_25.nodes) == 25)
    events_25 = list(orchestrator.execute_graph(tg_25))
    all_25_success = all(n.status == TaskStatus.SUCCESS for n in tg_25.nodes.values())
    check("All 25 sequential tasks executed and verified", all_25_success)

    # 50+ & 100+ Architecture Test
    tg_50 = TaskGraph("50 Task Pipeline")
    for i in range(50):
        deps = [f"task_{i}"] if i > 0 else []
        tg_50.add(TaskNode(f"task_{i+1}", f"Subtask {i+1}", "wait", {"seconds": 0.001}, dependencies=deps))
    check("50-task graph created cleanly", len(tg_50.nodes) == 50)

    tg_100 = TaskGraph("100 Task Pipeline")
    for i in range(100):
        deps = [f"task_{i}"] if i > 0 else []
        tg_100.add(TaskNode(f"task_{i+1}", f"Subtask {i+1}", "wait", {"seconds": 0.0001}, dependencies=deps))
    check("100-task graph created cleanly", len(tg_100.nodes) == 100)
    check("100-task dependency resolution works", len(tg_100.get_ready_tasks()) == 1)

    # Clean up temp 25-task folder
    try:
        shutil.rmtree(tmp_folder, ignore_errors=True)
    except Exception:
        pass

    # ─────────────────────────────────────────────────────────────
    # TEST 12: Goal-Level Reality Verification
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 12: Goal-Level Reality Verification ---")
    tg_goal = TaskGraph("Final Goal Verification")
    final_file = str(Path(tempfile.gettempdir()) / "final_goal_calc.py")
    code = "print('Nova Autonomous Goal Verified: 3125')\n"
    
    t_gw = TaskNode("g1", "Write Calculator Script", "write_file", {"path": final_file, "content": code}, dependencies=[])
    t_gr = TaskNode("g2", "Execute Calculator Script", "run_command", {"cmd": f"python {final_file}"}, dependencies=["g1"])
    tg_goal.add(t_gw)
    tg_goal.add(t_gr)

    # Goal verification requirements in context
    tg_goal.context["verification_requirement"] = True
    tg_goal.context["expected_result"] = "3125"
    events_goal = list(orchestrator.execute_graph(tg_goal))
    
    check("Task g1 completed", t_gw.status == TaskStatus.SUCCESS)
    check("Task g2 completed", t_gr.status == TaskStatus.SUCCESS)
    check("Output contained expected 3125", "3125" in str(tg_goal.context.get("last_output", "")))
    check("Final goal verification passed", any(e.get("event") in (OrchestratorEvent.GOAL_VERIFIED, OrchestratorEvent.GOAL_COMPLETED) for e in events_goal))

    # ─────────────────────────────────────────────────────────────
    # TEST 13: Reality-Authoritative Checkpoint Validation
    # ─────────────────────────────────────────────────────────────
    print("\n--- TEST 13: Checkpoint Reality Validation ---")
    resume_mgr = ResumeManager()
    valid_cp = {
        "snapshot": {
            "context": {
                "current_folder": tempfile.gettempdir(),
                "current_file": final_file,
            },
            "completed_nodes": ["g1", "g2"],
            "checkpoint_name": "test_valid_checkpoint"
        }
    }
    val_result = resume_mgr.validate_checkpoint(valid_cp)
    check("Existing folder and file checkpoint is valid", val_result["is_valid"] is True)

    stale_cp = {
        "snapshot": {
            "context": {
                "current_folder": "C:/NonExistentDirectory_12345",
                "current_file": "C:/NonExistentFile_9999.py",
            },
            "completed_nodes": ["g1"],
            "checkpoint_name": "test_stale_checkpoint"
        }
    }
    stale_result = resume_mgr.validate_checkpoint(stale_cp)
    check("Non-existent paths flagged as stale checkpoint", stale_result["is_stale"] is True)

    # Clean up final file
    try:
        os.unlink(final_file)
    except Exception:
        pass

    # ─────────────────────────────────────────────────────────────
    # SUMMARY
    # ─────────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    pct = (passed / total * 100.0) if total > 0 else 0.0
    print(f"TEST SUMMARY: {passed} / {total} tests passed ({pct:.1f}%)")
    print("=" * 70)


    if passed == total:
        print("\n>>> ALL PHASE 2 STEP 2 ORCHESTRATION TESTS PASSED! <<<\n")
        return 0
    else:
        print(f"\n>>> FAILURES DETECTED: {total - passed} tests failed! <<<\n")
        return 1


if __name__ == "__main__":
    sys.exit(run_all_tests())
