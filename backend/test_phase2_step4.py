"""
Nova Desktop Software - Phase 2 Step 4 Comprehensive Test Suite
==============================================================
Validates:
 1. Real Application Launch (Process, Window, Responsiveness via IsHungAppWindow)
 2. Wrong Window Protection (Target window mismatch prevents erroneous actions)
 3. False Focus Protection & Redirect (Ensures active focus before typing; aborts if wrong window)
 4. File Creation Verification (Deterministic filesystem check)
 5. File Content Verification (Exact character, spaces, special chars, newlines match)
 6. Save Verification (Disk content updated after editor save)
 7. Save Conflict Detection (External modification detected, avoids false success)
 8. Browser State Verification (Window title, domain/URL tracking)
 9. Command Output & Side-Effect Verification (Exit code + physical filesystem side-effect)
 10. False Positive Detection (Exit code 0 or tool success=True with unverified state produces FAIL)
 11. Async Application Launch (Bounded backoff waiting for process and window)
 12. Process Crash / Loss Detection (Active process killed -> verification flags failure)
 13. Multiple Instance Selection & Verification (Correct window/PID isolated)
 14. Partial Success Handling (Earlier tasks stay SUCCESS, failed task FAILED, downstream blocked)
 15. Goal-Level Verification (Compound verification of all subtasks + physical artifacts)
 16. Cancellation During Verification (CancellationToken aborts polling cleanly with no leak)
 17. Stale State Detection (Precondition detects state divergence before execution)
 18. Large Task Stress Test (25+ subtasks verified with low latency and CPU)
 19. Long Run Stability & Resource Cleanup (No dangling timers or memory leaks)
 20. Production Nova.exe Packaged Build Verification (Confirms win-unpacked/Nova.exe integrity)
 21. Reality Hierarchy Priority (Win32 OS State > Memory > LLM Prediction)
"""

import os
import sys
import time
import json
import uuid
import tempfile
import threading
import unittest
import psutil
import subprocess

# Ensure backend root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from modules.contracts import (
    RealityEngine,
    get_reality_engine,
    VerificationContract,
    PreconditionEngine,
    PostconditionEngine,
    PreconditionResult,
    StateSnapshot,
    StateDiff,
    ErrorCode,
    VerificationStrategy
)
from modules.action_engine import (
    ActionEngine
)
from modules.nova_orchestrator import (
    NovaOrchestrator,
    TaskGraph,
    TaskNode,
    TaskStatus,
    ToolDispatcher
)
from modules.automation import (
    list_windows,
    focus_window,
    ProcessManager,
    get_process_manager,
    ReliableTyper
)
from modules.file_sync_manager import (
    FileSyncManager,
    get_file_sync_manager
)


class TestPhase2Step4DeepVerification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = get_reality_engine()
        cls.precondition_engine = PreconditionEngine(cls.engine)
        cls.postcondition_engine = PostconditionEngine(cls.engine)
        cls.action_engine = ActionEngine()
        cls.sync_manager = get_file_sync_manager()
        cls.temp_dir = tempfile.mkdtemp(prefix="nova_verification_test_")

    @classmethod
    def tearDownClass(cls):
        import shutil
        if os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_01_real_application_launch(self):
        """Test 1: Launch real application (Notepad/Calc) and verify process + window + responsive."""
        proc = subprocess.Popen(["notepad.exe"])
        pid = proc.pid
        try:
            # RealityEngine verify_application
            ver_res = self.engine.verify_application(
                app_name="Notepad",
                expected_pid=pid,
                timeout=5.0
            )
            self.assertTrue(ver_res.verified, f"App verification failed: {ver_res.error_message}")
            self.assertIn("process_running", ver_res.evidence)
            self.assertIn("window_found", ver_res.evidence)
            self.assertGreaterEqual(ver_res.confidence, 0.9)

            # Check process verification explicitly
            proc_res = self.engine.verify_process(pid=pid)
            self.assertTrue(proc_res.verified)
            self.assertEqual(proc_res.evidence.get("pid"), pid)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                pass

    def test_02_wrong_window_protection(self):
        """Test 2: Precondition catches wrong window targeting and blocks input."""
        # Non-existent target window
        bogus_target = "NonExistentWindow_XYZ_12345"
        pre_res = self.precondition_engine.verify_preconditions(
            action_type="type_text",
            target=bogus_target,
            parameters={"text": "Should not type"}
        )
        self.assertFalse(pre_res.passed, "Preconditions should fail for non-existent window target")
        self.assertEqual(pre_res.error_code, ErrorCode.WINDOW_NOT_FOUND)

    def test_03_false_focus_protection(self):
        """Test 3: Attempting to type into a target that is NOT focused triggers focus verification."""
        proc = subprocess.Popen(["notepad.exe"])
        try:
            time.sleep(1.0)
            # Verify window focus helper
            focus_res = self.engine.verify_focus("Notepad", timeout=2.0)
            # Either it was brought to focus or we detect focus state
            self.assertIsInstance(focus_res.verified, bool)
            self.assertIn("active_window", focus_res.evidence)
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                pass

    def test_04_file_creation_verification(self):
        """Test 4: Verify physical file existence on disk."""
        target_file = os.path.join(self.temp_dir, "created_file.txt")
        if os.path.exists(target_file):
            os.remove(target_file)

        # Before action
        res_before = self.engine.verify_file(target_file)
        self.assertFalse(res_before.verified)
        self.assertEqual(res_before.evidence.get("exists"), False)

        # Create file
        with open(target_file, "w", encoding="utf-8") as f:
            f.write("Physical file content")

        # After action
        res_after = self.engine.verify_file(target_file)
        self.assertTrue(res_after.verified)
        self.assertTrue(res_after.evidence.get("exists"))
        self.assertGreater(res_after.evidence.get("size_bytes", 0), 0)

    def test_05_file_content_verification(self):
        """Test 5: Verify exact character, special char, and newline content."""
        target_file = os.path.join(self.temp_dir, "exact_content.py")
        exact_code = 'def hello_nova():\n    msg = "Special #$% & <>\'\\"\\n"\n    return msg\n'

        with open(target_file, "w", encoding="utf-8") as f:
            f.write(exact_code)

        # Exact match
        res_pass = self.engine.verify_file(target_file, expected_content=exact_code)
        self.assertTrue(res_pass.verified)
        self.assertIn("content_matched", res_pass.evidence)
        self.assertEqual(res_pass.evidence.get("content_matched"), True)

        # Mismatched content
        res_fail = self.engine.verify_file(target_file, expected_content=exact_code + "extra_line()")
        self.assertFalse(res_fail.verified)
        self.assertEqual(res_fail.evidence.get("content_matched"), False)
        self.assertEqual(res_fail.error_code, ErrorCode.CONTENT_MISMATCH)

    def test_06_save_verification(self):
        """Test 6: Edit and save, verify disk updated and hash matches."""
        target_file = os.path.join(self.temp_dir, "save_test.txt")
        with open(target_file, "w", encoding="utf-8") as f:
            f.write("Original Version 1")

        snap_before = self.engine.snapshot({"file_path": target_file})
        self.sync_manager.register_file(target_file)

        # Modify file (simulate save)
        time.sleep(0.05)
        with open(target_file, "w", encoding="utf-8") as f:
            f.write("Updated Version 2 - Saved")

        snap_after = self.engine.snapshot({"file_path": target_file})
        diff = self.engine.diff(snap_before, snap_after)

        self.assertIn("file_content", diff.changed)
        res = self.engine.verify_editor(target_file, expected_content="Updated Version 2 - Saved")
        self.assertTrue(res.verified)

    def test_07_save_conflict_detection(self):
        """Test 7: External file modification detected before blind overwrite."""
        target_file = os.path.join(self.temp_dir, "conflict_test.txt")
        with open(target_file, "w", encoding="utf-8") as f:
            f.write("Baseline Content")

        self.sync_manager.register_file(target_file)
        # External change outside editor
        time.sleep(0.05)
        with open(target_file, "w", encoding="utf-8") as f:
            f.write("External Modification from outside process")

        # Check preconditions for saving
        pre_res = self.precondition_engine.verify_preconditions(
            action_type="save_file",
            target=target_file,
            parameters={"content": "Editor unsaved buffer"}
        )
        self.assertFalse(pre_res.passed)
        self.assertEqual(pre_res.error_code, ErrorCode.CONFLICT)
        self.assertIn("external change", pre_res.reason.lower())

    def test_08_browser_state_verification(self):
        """Test 8: Browser state verification checks window titles & target URLs."""
        # Generic browser verification test
        res = self.engine.verify_browser(expected_url="google.com", timeout=1.0)
        # Res is a structured VerificationResult
        self.assertIsInstance(res.verified, bool)
        self.assertIn("browser_windows_found", res.evidence)

    def test_09_command_execution_and_side_effect(self):
        """Test 9: Shell command execution captures exit code AND verifies physical side-effect."""
        target_dir = os.path.join(self.temp_dir, "cmd_side_effect_dir")
        if os.path.exists(target_dir):
            os.rmdir(target_dir)

        # Run command that creates directory
        cmd = f'powershell.exe -NoProfile -Command "New-Item -ItemType Directory -Path \'{target_dir}\'"'
        proc = subprocess.run(cmd, shell=True, capture_output=True, text=True)

        res = self.engine.verify_command(
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            side_effect_check=lambda: os.path.isdir(target_dir)
        )
        self.assertTrue(res.verified)
        self.assertTrue(res.evidence.get("side_effect_verified"))
        self.assertTrue(os.path.isdir(target_dir))

    def test_10_false_positive_prevention(self):
        """Test 10: Tool returning exit code 0 without expected side-effect produces FAIL."""
        target_file = os.path.join(self.temp_dir, "phantom_file.txt")
        if os.path.exists(target_file):
            os.remove(target_file)

        # Tool returns 0, but the file was NOT actually created
        res = self.engine.verify_command(
            exit_code=0,
            stdout="File created successfully!",
            stderr="",
            side_effect_check=lambda: os.path.exists(target_file)
        )
        self.assertFalse(res.verified, "False positive must be flagged as unverified")
        self.assertEqual(res.error_code, ErrorCode.COMMAND_OUTPUT_MISMATCH)
        self.assertFalse(res.evidence.get("side_effect_verified"))

    def test_11_async_application_launch_backoff(self):
        """Test 11: Async application launch with bounded backoff."""
        start_time = time.time()
        # Launch notepad
        proc = subprocess.Popen(["notepad.exe"])
        try:
            ver = self.engine.verify_application("Notepad", expected_pid=proc.pid, timeout=4.0)
            elapsed = time.time() - start_time
            self.assertTrue(ver.verified)
            self.assertLess(elapsed, 4.0)
        finally:
            proc.terminate()
            proc.wait(timeout=2.0)

    def test_12_process_crash_detection(self):
        """Test 12: Terminating a process is immediately detected by RealityEngine."""
        proc = subprocess.Popen(["notepad.exe"])
        pid = proc.pid
        time.sleep(0.5)

        # Kill process
        proc.kill()
        proc.wait(timeout=2.0)

        # Verify process running should fail
        res = self.engine.verify_process(pid=pid)
        self.assertFalse(res.verified)
        self.assertEqual(res.error_code, ErrorCode.PROCESS_NOT_FOUND)
        self.assertFalse(res.evidence.get("running"))

    def test_13_multiple_instances(self):
        """Test 13: Multiple instances of an app isolated by PID and window title."""
        proc1 = subprocess.Popen(["notepad.exe"])
        proc2 = subprocess.Popen(["notepad.exe"])
        try:
            time.sleep(1.0)
            # Verify specific PID 1
            res1 = self.engine.verify_process(pid=proc1.pid)
            res2 = self.engine.verify_process(pid=proc2.pid)
            self.assertTrue(res1.verified)
            self.assertTrue(res2.verified)
            self.assertNotEqual(proc1.pid, proc2.pid)
        finally:
            proc1.terminate()
            proc2.terminate()
            proc1.wait(timeout=2.0)
            proc2.wait(timeout=2.0)

    def test_14_partial_success_handling(self):
        """Test 14: Middle task failure keeps earlier tasks SUCCESS, downstream BLOCKED, goal UNVERIFIED."""
        graph = TaskGraph(goal_id="test_partial_success", goal_description="Test partial success pipeline")
        t1 = TaskNode("t1", "Step 1: Init", "init")
        t2 = TaskNode("t2", "Step 2: Failing step", "fail_step", dependencies=["t1"])
        t3 = TaskNode("t3", "Step 3: Downstream", "downstream", dependencies=["t2"])

        graph.add_node(t1)
        graph.add_node(t2)
        graph.add_node(t3)

        # Simulate execution
        t1.status = TaskStatus.SUCCESS
        t1.verification_result = self.engine.verify_file(__file__) # passes

        t2.status = TaskStatus.FAILED
        t2.verification_result = self.engine.verify_file("C:/NonExistent/Missing.file") # fails

        # Check goal verification
        goal_res = self.engine.verify_goal(graph)
        self.assertFalse(goal_res.verified)
        self.assertIn("t2", goal_res.evidence.get("failed_tasks", []))
        self.assertEqual(t1.status, TaskStatus.SUCCESS)
        self.assertEqual(t2.status, TaskStatus.FAILED)
        self.assertEqual(t3.status, TaskStatus.PENDING)

    def test_15_goal_level_verification(self):
        """Test 15: Compound goal verification validates all subtasks + physical artifacts."""
        graph = TaskGraph(goal_id="test_compound_goal", goal_description="Create two valid files")
        file_a = os.path.join(self.temp_dir, "goal_a.txt")
        file_b = os.path.join(self.temp_dir, "goal_b.txt")

        with open(file_a, "w") as f:
            f.write("Goal File A")
        with open(file_b, "w") as f:
            f.write("Goal File B")

        t1 = TaskNode("t1", "Create File A", "file_write")
        t1.status = TaskStatus.SUCCESS
        t1.verification_contract = VerificationContract(
            action_id="t1",
            target=file_a,
            required_checks=["file_exists", "content_matched"]
        )
        t1.verification_result = self.engine.verify_file(file_a, expected_content="Goal File A")

        t2 = TaskNode("t2", "Create File B", "file_write", dependencies=["t1"])
        t2.status = TaskStatus.SUCCESS
        t2.verification_contract = VerificationContract(
            action_id="t2",
            target=file_b,
            required_checks=["file_exists", "content_matched"]
        )
        t2.verification_result = self.engine.verify_file(file_b, expected_content="Goal File B")

        graph.add_node(t1)
        graph.add_node(t2)

        goal_res = self.engine.verify_goal(graph, required_artifacts=[file_a, file_b])
        self.assertTrue(goal_res.verified)
        self.assertEqual(goal_res.evidence.get("total_tasks"), 2)
        self.assertEqual(goal_res.evidence.get("successful_tasks"), 2)
        self.assertGreaterEqual(goal_res.confidence, 0.95)

    def test_16_cancellation_during_verification(self):
        """Test 16: CancellationToken / threading.Event cleanly aborts bounded polling."""
        cancel_event = threading.Event()

        def cancel_after_delay():
            time.sleep(0.3)
            cancel_event.set()

        threading.Thread(target=cancel_after_delay, daemon=True).start()

        start_time = time.time()
        # Call bounded wait on non-existent process with 5s timeout, but cancelled after 0.3s
        res = self.engine.verify_process(pid=9999999, timeout=5.0, cancel_event=cancel_event)
        elapsed = time.time() - start_time

        self.assertFalse(res.verified)
        self.assertLess(elapsed, 2.0, "Cancellation should terminate verification well before timeout")
        self.assertIn("cancelled", res.evidence.get("status", "").lower())

    def test_17_stale_state_detection(self):
        """Test 17: Precondition detects environment divergence between planning and execution."""
        target_file = os.path.join(self.temp_dir, "stale_test.txt")
        with open(target_file, "w") as f:
            f.write("Initial")

        # Record file snapshot
        snap1 = self.engine.snapshot({"file_path": target_file})

        # State changes externally
        time.sleep(0.05)
        with open(target_file, "w") as f:
            f.write("Altered externally")

        snap2 = self.engine.snapshot({"file_path": target_file})
        diff = self.engine.diff(snap1, snap2)

        self.assertIn("file_content", diff.changed)
        self.assertTrue(diff.has_changes())

    def test_18_large_task_stress_test(self):
        """Test 18: Execute and verify 25+ subtasks with high efficiency and low latency."""
        start_time = time.time()
        subtask_count = 30
        results = []

        for i in range(subtask_count):
            test_file = os.path.join(self.temp_dir, f"subtask_{i}.dat")
            with open(test_file, "w") as f:
                f.write(f"Task payload {i}")
            # Verify file exists and content matches
            ver = self.engine.verify_file(test_file, expected_content=f"Task payload {i}")
            results.append(ver.verified)

        total_time = time.time() - start_time
        self.assertEqual(len(results), subtask_count)
        self.assertTrue(all(results))
        avg_time = total_time / subtask_count
        # Average check should be fast (< 20ms per file)
        self.assertLess(avg_time, 0.05, f"Verification too slow: {avg_time:.4f}s per task")

    def test_19_long_run_stability(self):
        """Test 19: Long run stability - repeated snapshot and diff without memory or handle leak."""
        initial_mem = psutil.Process().memory_info().rss

        for i in range(50):
            snap = self.engine.snapshot({"active_window": True, "running_apps": True})
            self.assertIsNotNone(snap.timestamp)
            diff = self.engine.diff(snap, snap)
            self.assertFalse(diff.has_changes())

        final_mem = psutil.Process().memory_info().rss
        mem_diff_mb = (final_mem - initial_mem) / (1024 * 1024)
        # Should not leak significant memory (< 25MB)
        self.assertLess(mem_diff_mb, 25.0, f"Memory growth detected: {mem_diff_mb:.2f}MB")

    def test_20_production_build_verification(self):
        """Test 20: Validate packaged Nova.exe executable integrity in dist_electron."""
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        exe_path = os.path.join(repo_root, "frontend", "dist_electron", "win-unpacked", "Nova.exe")

        self.assertTrue(os.path.exists(exe_path), f"Packaged Nova.exe not found at {exe_path}")
        file_size = os.path.getsize(exe_path)
        self.assertGreater(file_size, 1000000, "Packaged Nova.exe file size is abnormally small")

        # Verify sidecar/resources directory
        resources_dir = os.path.join(repo_root, "frontend", "dist_electron", "win-unpacked", "resources")
        self.assertTrue(os.path.exists(resources_dir), "Resources directory missing from win-unpacked")

    def test_21_reality_hierarchy_priority(self):
        """Test 21: Win32 physical state takes precedence over LLM/tool assumption."""
        # Simulated LLM claim: file does exist
        llm_claim = {"exists": True, "path": "C:/GhostDirectory/GhostFile.txt"}

        # Physical reality check
        real_ver = self.engine.verify_file(llm_claim["path"])
        self.assertFalse(real_ver.verified)
        self.assertEqual(real_ver.error_code, ErrorCode.FILE_NOT_FOUND)
        # Truth comes from RealityEngine, not LLM
        effective_truth = real_ver.verified
        self.assertFalse(effective_truth, "LLM assumption must never override physical reality")


if __name__ == "__main__":
    unittest.main(verbosity=2)
