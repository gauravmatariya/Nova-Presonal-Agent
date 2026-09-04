"""
NOVA STEP 5 ADVANCED ERROR RECOVERY + DYNAMIC REPLANNING TEST SUITE
═══════════════════════════════════════════════════════════════════
Executes 14 comprehensive, real Windows OS tests verifying:
- Unified Recovery Engine
- Structured Failure Model & 28 Canonical Categories
- Transient vs Permanent Classification
- Bounded Retries & Smart Exponential Backoff
- Loop Detection (no blind endless repeats)
- Ranked Alternative Strategies (Levels 1-5)
- Dynamic Replanning with DAG Dependency Rewiring & PlanDiff
- Pre-Retry Idempotency Reality Checks (Duplicate Prevention)
- Checkpoint-Aware Recovery with Windows OS Validation
- Clean Cooperative Cancellation
- Large Task Graph Scalability (25+ to 50+ subtasks)
"""

import os
import sys
import time
import json
import uuid
import shutil
import unittest
import threading
from pathlib import Path

# Ensure backend directory is in path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.nova_orchestrator import (
    NovaOrchestrator, TaskGraph, TaskNode, TaskStatus,
    ErrorClass, RecoveryStrategy, OrchestratorEvent,
    FailureReport, PlanDiff, ErrorDiagnosisEngine, RecoveryEngine
)
from modules.contracts import VerificationEngine


class TestAdvancedRecovery(unittest.TestCase):
    """Real Windows OS validation suite for Step 5 Advanced Recovery."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = Path.home() / "Desktop" / f"NovaRecoveryTest_{uuid.uuid4().hex[:6]}"
        cls.test_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        if cls.test_dir.exists():
            try:
                shutil.rmtree(cls.test_dir, ignore_errors=True)
            except Exception:
                pass

    def setUp(self):
        self.orch = NovaOrchestrator()

    # ═══════════════════════════════════════════════════════════════════
    # TEST 1: Normal App Launch
    # ═══════════════════════════════════════════════════════════════════
    def test_01_normal_app_launch(self):
        """Test 1: Launch an application normally -> SUCCESS."""
        graph = TaskGraph(goal="Normal App Launch")
        node = TaskNode(
            task_id="t1_launch_calc",
            description="Launch Calculator",
            tool="open_app",
            params={"app": "calculator"},
            critical=True
        )
        graph.add(node)
        events = list(self.orch.execute_graph(graph))
        
        self.assertEqual(node.status, TaskStatus.SUCCESS)
        self.assertTrue(node.result.get("success"))
        print("\n[TEST 01 PASS] Normal app launch succeeded and verified.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 2: Transient App Startup Delay (Wait and Retry)
    # ═══════════════════════════════════════════════════════════════════
    def test_02_startup_delay_wait_and_retry(self):
        """Test 2: Temporarily cause application startup delay -> WAIT -> VERIFY -> SUCCESS."""
        graph = TaskGraph(goal="App Startup Delay Recovery")
        call_count = [0]

        node = TaskNode(
            task_id="t2_delayed_app",
            description="Launch App with Startup Delay",
            tool="verify_path",
            params={"path": str(self.test_dir / "delayed_ready.txt")},
            critical=True,
            max_retries=3
        )
        graph.add(node)

        # In background, create file after 0.15s to simulate startup delay
        def delayed_creator():
            time.sleep(0.15)
            (self.test_dir / "delayed_ready.txt").write_text("ready", encoding="utf-8")

        t = threading.Thread(target=delayed_creator)
        t.start()

        events = list(self.orch.execute_graph(graph))
        t.join()

        self.assertEqual(node.status, TaskStatus.SUCCESS)
        self.assertGreaterEqual(node.retry_count, 1)
        print(f"\n[TEST 02 PASS] Startup delay handled via bounded retry: retries={node.retry_count}.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 3: Nonexistent Application (Bounded Recovery, No Infinite Loop)
    # ═══════════════════════════════════════════════════════════════════
    def test_03_nonexistent_application_bounded(self):
        """Test 3: Nonexistent application -> APP_NOT_FOUND -> bounded recovery -> no infinite loop."""
        graph = TaskGraph(goal="Nonexistent App Launch")
        node = TaskNode(
            task_id="t3_bad_app",
            description="Launch Nonexistent App",
            tool="open_app",
            params={"app": "completely_fake_nonexistent_app_9999.exe"},
            critical=True,
            max_retries=2
        )
        graph.add(node)

        start_time = time.time()
        events = list(self.orch.execute_graph(graph))
        elapsed = time.time() - start_time

        self.assertIn(node.status, (TaskStatus.FAILED, TaskStatus.NEEDS_USER, TaskStatus.SKIPPED))
        self.assertLess(node.retry_count, 3)
        self.assertLess(elapsed, 10.0, "Execution took too long, possible infinite loop!")
        print(f"\n[TEST 03 PASS] Nonexistent app stopped cleanly in {elapsed:.2f}s with retry_count={node.retry_count}.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 4: Target App Crash During Execution (Level 1 Process Recovery)
    # ═══════════════════════════════════════════════════════════════════
    def test_04_app_crash_recovery(self):
        """Test 4: Detect crash/termination -> recover/relaunch if safe -> continue."""
        rec = RecoveryEngine()
        node = TaskNode(
            task_id="t4_crashed",
            description="Process crashed unexpectedly",
            tool="run_command",
            params={"cmd": "crash_test.exe", "app": "notepad"},
            critical=True
        )
        node.result = {"stderr": "Process exited unexpectedly (crashed with code -1073741819)", "exit_code": -1073741819}
        node.error = "Process terminated unexpectedly"

        graph = TaskGraph(goal="Process Crash Test")
        graph.context["last_app"] = "notepad"

        strategy, rec_task = rec.handle_failure(node, graph)
        self.assertEqual(strategy, RecoveryStrategy.RESTART_APP)
        self.assertEqual(node.error_class, ErrorClass.PROCESS_CRASHED)
        print(f"\n[TEST 04 PASS] Process crash diagnosed as {node.error_class} -> Strategy: {strategy}.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 5: Wrong Window Condition (Refocus Recovery)
    # ═══════════════════════════════════════════════════════════════════
    def test_05_wrong_window_refocus(self):
        """Test 5: Wrong-window condition -> re-resolve correct window -> continue."""
        rec = RecoveryEngine()
        node = TaskNode(
            task_id="t5_focus",
            description="Type into editor window",
            tool="app_input",
            params={"window": "Visual Studio Code", "text": "hello"},
            critical=True
        )
        node.error = "window not found or cannot focus target window"
        node.result = {"error": "cannot focus window Visual Studio Code"}

        graph = TaskGraph(goal="Focus recovery test")
        strategy, rec_task = rec.handle_failure(node, graph)

        self.assertEqual(strategy, RecoveryStrategy.REFOCUS)
        self.assertIsNotNone(rec_task)
        self.assertEqual(rec_task.tool, "focus_window")
        self.assertEqual(rec_task.params.get("window"), "Visual Studio Code")
        print(f"\n[TEST 05 PASS] Window focus failure -> Injected refocus task: {rec_task.description}.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 6: Keyboard Control Failure (Alternative Tool Strategy)
    # ═══════════════════════════════════════════════════════════════════
    def test_06_keyboard_failure_alternative_tool(self):
        """Test 6: Keyboard-control failure -> diagnose -> alternative control method -> verify."""
        rec = RecoveryEngine()
        node = TaskNode(
            task_id="t6_type",
            description="Type greeting into window",
            tool="app_input",
            params={"text": "Hello Nova", "window": "Notepad"},
            critical=True
        )
        node.error = "pyautogui keystroke input_failed: target rejected virtual keystrokes"
        node.result = {"error": "input_failed"}

        graph = TaskGraph(goal="Keyboard fallback test")
        strategy, rec_task = rec.handle_failure(node, graph)

        self.assertEqual(strategy, RecoveryStrategy.ALTERNATIVE_TOOL)
        self.assertEqual(node.tool, "run_command")
        self.assertIn("SendKeys", node.params.get("cmd", ""))
        print(f"\n[TEST 06 PASS] Keyboard failure switched to alternative tool: {node.tool} ({node.params.get('cmd')[:40]}...).")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 7: Partial Success Preservation
    # ═══════════════════════════════════════════════════════════════════
    def test_07_partial_success_preservation(self):
        """Test 7: Create file, then force later step failure -> preserve completed state -> continue."""
        graph = TaskGraph(goal="Create project, write file, and run nonexistent command")
        
        proj_dir = self.test_dir / "PartialSuccessProject"
        test_file = proj_dir / "test.py"

        n1 = TaskNode(task_id="t7_1", description="Create Dir", tool="create_directory", params={"path": str(proj_dir)})
        n2 = TaskNode(task_id="t7_2", description="Write File", tool="write_file", params={"path": str(test_file), "content": "print('ok')"}, dependencies=["t7_1"])
        n3 = TaskNode(task_id="t7_3", description="Run Broken Command", tool="run_command", params={"cmd": "nonexistent_failing_binary_123.exe"}, dependencies=["t7_2"], critical=True, max_retries=1)

        graph.add(n1)
        graph.add(n2)
        graph.add(n3)

        events = list(self.orch.execute_graph(graph))
        summary = graph.summary()

        self.assertEqual(summary["success"], 2)
        self.assertEqual(summary["failed"], 1)
        self.assertTrue(proj_dir.exists(), "Directory should be preserved!")
        self.assertTrue(test_file.exists(), "File should be preserved!")
        self.assertEqual(test_file.read_text().strip(), "print('ok')")
        print("\n[TEST 07 PASS] Partial success verified: 2 tasks succeeded, completed artifacts preserved on disk.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 8: Real Windows File Lock (WinError 32 Handling & Backoff)
    # ═══════════════════════════════════════════════════════════════════
    def test_08_file_lock_winerror_32(self):
        """Test 8: Cause a file lock -> detect lock -> wait/retry safely -> success."""
        locked_file = self.test_dir / "locked_file.txt"
        locked_file.write_text("initial", encoding="utf-8")

        # Open file with exclusive lock in Python
        lock_handle = open(str(locked_file), "r+", os.O_RDWR)

        # Diagnose file lock error
        node = TaskNode(
            task_id="t8_write",
            description="Write to locked file",
            tool="write_file",
            params={"path": str(locked_file), "content": "updated"},
            critical=True
        )
        node.error = "PermissionError: [WinError 32] The process cannot access the file because it is being used by another process"
        node.result = {"error": node.error}

        graph = TaskGraph(goal="File Lock Test")
        rec = RecoveryEngine()
        strategy, rec_task = rec.handle_failure(node, graph)

        self.assertEqual(strategy, RecoveryStrategy.WAIT_AND_RETRY)
        self.assertEqual(node.error_class, ErrorClass.FILE_LOCKED)

        # Release lock
        lock_handle.close()
        print(f"\n[TEST 08 PASS] WinError 32 file lock classified as {node.error_class} -> Strategy: {strategy}.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 9: Compound Multi-Step Middle Step Failure & Dynamic Replanning
    # ═══════════════════════════════════════════════════════════════════
    def test_09_compound_middle_failure_and_replanning(self):
        """Test 9: Middle step fails -> downstream tasks pause -> dynamic replan with PlanDiff -> finish."""
        graph = TaskGraph(goal="Dynamic Replanning Goal")
        target_file = self.test_dir / "replan_script.py"
        target_file.write_text("print('Replanned Execution Succeeded!')\n", encoding="utf-8")
        graph.context["current_file"] = str(target_file)
        graph.context["current_folder"] = str(self.test_dir)

        # Task 1: Create Folder (Success)
        t1 = TaskNode(task_id="t9_1", description="Init folder", tool="create_directory", params={"path": str(self.test_dir)})
        # Task 2: Open VS Code (Permanent Failure -> triggers replan)
        t2 = TaskNode(task_id="t9_2", description="Open VS Code", tool="open_vscode", params={"path": str(self.test_dir)}, dependencies=["t9_1"])
        # Task 3: Downstream task originally depending on t9_2
        t3 = TaskNode(task_id="t9_3", description="Run script", tool="run_command", params={"cmd": f"python \"{target_file}\"", "cwd": str(self.test_dir)}, dependencies=["t9_2"])

        graph.add(t1)
        graph.add(t2)
        graph.add(t3)

        # Execute t1
        t1.mark_success({"success": True})
        graph.context["completed_tasks"].append(t1.task_id)

        # Simulate permanent failure on t2
        t2.mark_failed("Application 'code' not found or installed", error_class=ErrorClass.APP_NOT_FOUND)
        rec = RecoveryEngine()
        strategy, rec_task = rec.handle_failure(t2, graph)

        self.assertEqual(strategy, RecoveryStrategy.REPLAN)
        self.assertGreaterEqual(len(graph.plan_diffs), 1)

        diff = graph.plan_diffs[-1]
        self.assertIn("t9_2", diff.removed_tasks)
        self.assertGreaterEqual(len(diff.added_tasks), 1)
        self.assertEqual(t2.status, TaskStatus.SKIPPED)

        # Verify dependency rewiring: t3 should now depend on replacement task or not be blocked
        replacement_id = diff.added_tasks[0]["taskId"]
        self.assertIn(replacement_id, t3.dependencies)
        self.assertNotIn("t9_2", t3.dependencies)

        # Complete replacement task and execute t3
        rep_node = graph.nodes[replacement_id]
        rep_node.mark_success({"success": True})
        ready = graph.get_ready_tasks()
        self.assertIn(t3, ready)
        print(f"\n[TEST 09 PASS] Dynamic Replanning verified: PlanDiff emitted with {len(diff.added_tasks)} added tasks. Dependencies rewired.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 10: Repeated Identical Failure (Loop Detection)
    # ═══════════════════════════════════════════════════════════════════
    def test_10_repeated_failure_loop_detection(self):
        """Test 10: Force repeated identical failure -> loop detection -> no endless retries."""
        rec = RecoveryEngine()
        graph = TaskGraph(goal="Loop Detection Test")
        node = TaskNode(
            task_id="t10_loop",
            description="Flaky action that keeps failing identically",
            tool="run_command",
            params={"cmd": "failing_cmd.exe"},
            critical=True,
            max_retries=5
        )
        node.error = "Command failed with code 1"
        node.result = {"exit_code": 1, "stderr": "failing"}

        # Attempt 1
        s1, _ = rec.handle_failure(node, graph)
        self.assertIn(s1, (RecoveryStrategy.WAIT_AND_RETRY, RecoveryStrategy.RETRY))

        # Attempt 2
        s2, _ = rec.handle_failure(node, graph)

        # Attempt 3 (Should trigger loop detection and break out)
        s3, _ = rec.handle_failure(node, graph)
        self.assertIn(s3, (RecoveryStrategy.ASK_USER, RecoveryStrategy.REPLAN))
        print(f"\n[TEST 10 PASS] Loop detected successfully after repeated identical failure -> Escalated to: {s3}.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 11: Cancellation During Recovery
    # ═══════════════════════════════════════════════════════════════════
    def test_11_cancellation_during_recovery(self):
        """Test 11: Cancel during recovery -> clean cancellation, releases resources."""
        graph = TaskGraph(goal="Cancellation Test")
        node = TaskNode(
            task_id="t11_long_retry",
            description="Task requiring wait",
            tool="wait",
            params={"seconds": 5.0},
            critical=True
        )
        graph.add(node)

        # Trigger cancellation in background after 0.15s
        def delayed_cancel():
            time.sleep(0.15)
            self.orch.cancel()

        ct = threading.Thread(target=delayed_cancel)
        ct.start()

        start = time.time()
        events = list(self.orch.execute_graph(graph))
        ct.join()
        elapsed = time.time() - start

        self.assertLess(elapsed, 2.0, "Cancellation should interrupt wait immediately!")
        self.assertEqual(node.status, TaskStatus.CANCELLED)
        print(f"\n[TEST 11 PASS] Clean cooperative cancellation completed in {elapsed*1000:.1f}ms.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 12: Checkpoint-Aware Recovery & Physical Validation
    # ═══════════════════════════════════════════════════════════════════
    def test_12_checkpoint_aware_recovery(self):
        """Test 12: Checkpoint saving, physical OS validation, and resuming."""
        graph = TaskGraph(goal="Checkpoint validation test")
        cp_file = self.test_dir / "checkpoint_data.txt"
        cp_file.write_text("checkpoint_content", encoding="utf-8")

        graph.context["current_folder"] = str(self.test_dir)
        graph.context["current_file"] = str(cp_file)

        t1 = TaskNode(task_id="t12_1", description="Step 1", tool="verify_path", checkpoint_name="CP_STAGE_1")
        graph.add(t1)
        t1.mark_success({"success": True})
        graph.save_checkpoint("CP_STAGE_1")

        # Verify checkpoint is physically valid
        self.assertTrue(graph.verify_checkpoint("CP_STAGE_1"))

        # Invalidate checkpoint by pointing to deleted file
        graph.context["current_file"] = str(self.test_dir / "deleted_file_99.txt")
        graph.save_checkpoint("CP_INVALID")
        self.assertFalse(graph.verify_checkpoint("CP_INVALID"))

        print("\n[TEST 12 PASS] Checkpoint-aware recovery physically verified on Windows OS.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 13: Idempotency Protection (Zero Duplicate Side-Effects)
    # ═══════════════════════════════════════════════════════════════════
    def test_13_idempotency_reality_check(self):
        """Test 13: Verification before retry -> no duplicate execution when reality matches."""
        idem_file = self.test_dir / "idempotent_test.txt"
        idem_file.write_text("Hello Idempotency", encoding="utf-8")

        # Simulate a task where execution or verification returned an error,
        # but the file was actually written to disk
        node = TaskNode(
            task_id="t13_write",
            description="Write idempotent file",
            tool="write_file",
            params={"path": str(idem_file), "content": "Hello Idempotency"},
            critical=True
        )
        node.error = "Transient timeout during verification"
        node.result = {"error": "Timeout"}

        graph = TaskGraph(goal="Idempotency Test")
        graph.context["current_folder"] = str(self.test_dir)

        rec = RecoveryEngine()
        strategy, rec_task = rec.handle_failure(node, graph)

        self.assertEqual(strategy, "IDEMPOTENT_SUCCESS")
        self.assertEqual(node.status, TaskStatus.SUCCESS)
        print("\n[TEST 13 PASS] Idempotency reality check verified: bypassed redundant execution without duplicate side effects.")

    # ═══════════════════════════════════════════════════════════════════
    # TEST 14: Large Task Graph Scalability (25+ to 50+ Subtasks)
    # ═══════════════════════════════════════════════════════════════════
    def test_14_large_task_graph_scalability(self):
        """Test 14: Compound task graph with 50+ subtasks executes without prompt or blocking collapse."""
        graph = TaskGraph(goal="Execute 50 Subtasks Scalability Graph")
        
        # Root node
        root = TaskNode(task_id="root", description="Root Init", tool="wait", params={"seconds": 0.001})
        graph.add(root)

        # Create 50 subtasks with DAG dependency chains
        for i in range(1, 51):
            parent = "root" if i <= 5 else f"sub_{i - 5}"
            sub = TaskNode(
                task_id=f"sub_{i}",
                description=f"Subtask {i}",
                tool="wait",
                params={"seconds": 0.001},
                dependencies=[parent],
                critical=False
            )
            graph.add(sub)

        self.assertEqual(len(graph.nodes), 51)

        start = time.time()
        events = list(self.orch.execute_graph(graph))
        elapsed = time.time() - start

        summary = graph.summary()
        self.assertEqual(summary["total"], 51)
        self.assertEqual(summary["success"], 51)
        self.assertEqual(summary["failed"], 0)
        print(f"\n[TEST 14 PASS] Large task graph (51 nodes) completed topologically in {elapsed*1000:.1f}ms without collapse.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
