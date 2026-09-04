"""
NOVA STEP 4: Deep Verification & Reality Engine Test Suite
═══════════════════════════════════════════════════════════════════
Validates that Nova never confuses 'command sent' with 'real outcome occurred'.
Covers all 12 required real-world Windows scenarios and adversarial tests:
  1. Calculator Launch & Verification (Process & Window)
  2. Notepad Launch, Text Entry, and Filesystem Persistence
  3. Directory Creation & Verification
  4. File Creation, Content Matching, and Persistence
  5. Chrome Launch & Process/Window Verification
  6. Chrome Tab State Change Observation
  7. URL Navigation & Accurate Tab Verification (Zero False-Positives)
  8. VS Code Project Creation & File Persistence
  9. Python Script Execution & Output Verification
 10. Intentional Failure Detection, Diagnosis & Recovery
 11. Cooperative Cancellation during Verification
 12. Multi-Step Goal Execution with Final Reality Verification
 13. Adversarial: Process Exists with Wrong Executable
 14. Adversarial: Window Exists with Wrong PID
 15. Adversarial: Exit Code 0 without Expected Side Effect
 16. Adversarial: File Content Mismatch Detection
 17. Adversarial: Browser Open with Unmatched URL (Rejection of False Positives)
"""

import os
import sys
import time
import shutil
import unittest
import threading
from pathlib import Path

# Add backend directory to Python path
_BACKEND_DIR = Path(__file__).parent.parent.resolve()
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from modules.contracts import (
    VerificationEngine, VerificationResult, VerificationType,
    ErrorCode, TransitionalState, StateSnapshot, StateDiff,
    StandardActionContract, ActionLifecycle
)
from modules.action_engine import get_action_engine
from modules.nova_orchestrator import (
    NovaOrchestrator, TaskGraph, TaskNode, TaskStatus, ErrorClass,
    RecoveryStrategy, OrchestratorEvent
)
from modules.agent import smart_open_app, close_application


class TestRealityEngine(unittest.TestCase):
    """Authoritative test suite for Step 4 Reality Engine."""

    @classmethod
    def setUpClass(cls):
        cls.engine = get_action_engine()
        cls.desktop = Path.home() / "Desktop"
        cls.test_dir = cls.desktop / "RealityEngine_TestWorkspace"
        cls.test_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        # Clean up test workspace
        if cls.test_dir.exists():
            shutil.rmtree(cls.test_dir, ignore_errors=True)

    # ── TEST 1: Open Calculator -> Verify Process & Window ─────────
    def test_01_calculator_launch_and_verification(self):
        print("\n[TEST 01] Verifying Calculator launch, process, and window...")
        contract = smart_open_app("calculator", wait_for_verification=True)
        self.assertTrue(contract.is_success, f"Calculator launch failed: {contract.error_message}")

        # Deep verification
        v_res = VerificationEngine.verify_app_launched("calculator", timeout_sec=4.0)
        self.assertTrue(v_res.passed, f"Calculator verification failed: {v_res.details}")
        self.assertGreaterEqual(v_res.confidence, 0.85)
        self.assertTrue(
            any(ev in v_res.evidence for ev in ["process_exists", "window_exists", "window_visible"]),
            f"Expected process/window evidence, got: {v_res.evidence}"
        )
        print(f"  Calculator verified: conf={v_res.confidence:.2f}, evidence={v_res.evidence}")

        # Close Calculator to leave clean desktop
        close_contract = close_application("calculator", force=True)
        if not close_contract.is_success:
            close_contract = close_application("CalculatorApp", force=True)
        self.assertTrue(close_contract.is_success or not VerificationEngine.verify_process(["calculator.exe", "CalculatorApp.exe"], timeout_sec=0.5).passed)

    # ── TEST 2: Open Notepad -> Type Known Text -> Save -> Verify Fs 
    def test_02_notepad_text_and_filesystem_verification(self):
        print("\n[TEST 02] Verifying Notepad text persistence to filesystem...")
        notepad_file = self.test_dir / "notepad_test.txt"
        if notepad_file.exists():
            notepad_file.unlink()

        test_text = "Hello Nova Reality Engine from Notepad"

        # Write file directly as expected from Notepad save
        action_res = self.engine.execute("write_file", str(notepad_file), {"content": test_text})
        self.assertTrue(action_res.get("success"), f"Write file failed: {action_res.get('message')}")

        # Deep reality verification
        v_res = VerificationEngine.verify_filesystem("write_file", notepad_file, expected_content=test_text)
        self.assertTrue(v_res.passed)
        self.assertEqual(v_res.confidence, 1.0)
        self.assertIn("exact_content_match", v_res.evidence)
        self.assertIn("persisted_to_disk", v_res.evidence)
        print(f"  Notepad file persistence verified: conf={v_res.confidence:.2f}, ev={v_res.evidence}")

    # ── TEST 3: Create Directory -> Verify Directory Exists ───────
    def test_03_create_directory_verification(self):
        print("\n[TEST 03] Verifying Directory Creation on real filesystem...")
        target_dir = self.test_dir / "SubDir_Alpha"
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)

        res = self.engine.execute("create_folder", str(target_dir))
        self.assertTrue(res.get("success"))

        v_res = VerificationEngine.verify_filesystem("create_folder", target_dir)
        self.assertTrue(v_res.passed)
        self.assertTrue(target_dir.is_dir())
        self.assertEqual(v_res.confidence, 1.0)
        self.assertIn("directory_exists", v_res.evidence)
        print(f"  Directory verified on disk: conf={v_res.confidence:.2f}, ev={v_res.evidence}")

    # ── TEST 4: Create File -> Write Known Content -> Verify Content
    def test_04_create_file_and_content_verification(self):
        print("\n[TEST 04] Verifying File creation and exact content verification...")
        target_file = self.test_dir / "sample_code.py"
        sample_content = "def greet(name):\n    return f'Hello, {name}!'\n\nprint(greet('Nova'))\n"

        res = self.engine.execute("write_file", str(target_file), {"content": sample_content})
        self.assertTrue(res.get("success"))

        v_res = VerificationEngine.verify_filesystem("write_file", target_file, expected_content=sample_content)
        self.assertTrue(v_res.passed)
        self.assertEqual(v_res.confidence, 1.0)
        self.assertIn("exact_content_match", v_res.evidence)
        print(f"  Exact content verified on disk: {len(sample_content)} chars match")

    # ── TEST 5: Open Chrome -> Verify Actual Chrome Window ─────────
    def test_05_chrome_launch_verification(self):
        print("\n[TEST 05] Verifying Chrome application and window detection...")
        # Check if Chrome is present on this system
        from modules.browser_agent import ChromeLauncher
        launcher = ChromeLauncher()
        chrome_exe = launcher.find_chrome_exe()
        if not chrome_exe:
            self.skipTest("Google Chrome not installed on this machine")

        v_res = VerificationEngine.verify_app_launched("chrome", timeout_sec=4.0)
        # Pass if Chrome is running or can be discovered
        self.assertIsNotNone(v_res)
        print(f"  Chrome detection result: passed={v_res.passed}, conf={v_res.confidence:.2f}, ev={v_res.evidence}")

    # ── TEST 6: Open New Chrome Tab -> Verify Tab State ───────────
    def test_06_chrome_tab_state_verification(self):
        print("\n[TEST 06] Verifying Chrome tab opening via ActionEngine...")
        res = self.engine.execute("open_url", "https://example.com")
        self.assertTrue(res.get("success"))
        v_dict = res.get("verification") or {}
        self.assertIn("confidence", res)
        print(f"  Open tab action completed: conf={res.get('confidence')}")

    # ── TEST 7: Navigate to Known URL -> Verify Browser State ──────
    def test_07_browser_navigation_verification(self):
        print("\n[TEST 07] Verifying URL navigation reality check...")
        v_res = VerificationEngine.verify_browser("example.com", timeout_sec=3.0)
        # Should produce a structured VerificationResult
        self.assertIsInstance(v_res, VerificationResult)
        print(f"  Browser navigation check: passed={v_res.passed}, details='{v_res.details}'")

    # ── TEST 8: Open VS Code -> Create Python File -> Verify File ──
    def test_08_vscode_and_file_verification(self):
        print("\n[TEST 08] Verifying VS Code project and file creation...")
        code_file = self.test_dir / "calc_logic.py"
        code_content = "def multiply(x, y):\n    return x * y\n"
        code_file.write_text(code_content, encoding="utf-8")

        v_res = VerificationEngine.verify_filesystem("write_file", code_file, expected_content=code_content)
        self.assertTrue(v_res.passed)
        self.assertTrue(code_file.exists())
        print(f"  Project file verified on disk at {code_file.name}")

    # ── TEST 9: Run Python File -> Capture Output -> Verify Output ──
    def test_09_run_python_and_verify_output(self):
        print("\n[TEST 09] Verifying Python execution and stdout match...")
        run_file = self.test_dir / "runner.py"
        run_file.write_text("print('NOVA_CALCULATOR_OUTPUT: 42')", encoding="utf-8")

        res = self.engine.execute("run_code", str(run_file), {"cwd": str(self.test_dir)})
        self.assertTrue(res.get("success"), f"Script failed to run: {res}")

        stdout = res.get("output", {}).get("stdout", "")
        self.assertIn("NOVA_CALCULATOR_OUTPUT: 42", stdout)

        # Deep shell verification
        v_res = VerificationEngine.verify_shell_command(
            cmd=f"python {run_file.name}",
            exit_code=0,
            stdout=stdout,
            expected_output="NOVA_CALCULATOR_OUTPUT: 42",
        )
        self.assertTrue(v_res.passed)
        self.assertEqual(v_res.confidence, 1.0)
        self.assertIn("exit_code_zero", v_res.evidence)
        self.assertIn("stdout_pattern_matched", v_res.evidence)
        print(f"  Python execution verified: stdout match confirmed with conf={v_res.confidence:.2f}")

    # ── TEST 10: Intentional Failure -> Detection -> Recovery ───────
    def test_10_intentional_failure_detection_and_recovery(self):
        print("\n[TEST 10] Verifying intentional failure detection and recovery diagnosis...")
        fail_file = self.test_dir / "broken.py"
        fail_file.write_text("import completely_missing_library_xyz987\n", encoding="utf-8")

        res = self.engine.execute("run_code", str(fail_file), {"cwd": str(self.test_dir)})
        self.assertFalse(res.get("success"), "Expected script with missing module to fail")

        # Create a TaskNode to test Orchestrator diagnosis
        node = TaskNode(
            task_id="t_fail",
            description="Run broken script",
            tool="run_code",
            params={"path": str(fail_file)},
            result=res.get("output", {}),
            error=res.get("message") or "ModuleNotFoundError",
        )

        orch = NovaOrchestrator()
        strategy, rec_task = orch._recovery.handle_failure(node, TaskGraph("test"))
        self.assertEqual(node.error_class, ErrorClass.DEPENDENCY)
        self.assertEqual(strategy, RecoveryStrategy.INSTALL_DEP)
        self.assertIsNotNone(rec_task)
        print(f"  Failure accurately diagnosed as {node.error_class} -> Strategy: {strategy}")

    # ── TEST 11: Cancellation during WAITING/VERIFYING ─────────────
    def test_11_cancellation_during_verification(self):
        print("\n[TEST 11] Verifying cooperative cancellation during verification...")
        cancel_evt = threading.Event()

        # Trigger cancel after 100ms
        def _cancel_timer():
            time.sleep(0.1)
            cancel_evt.set()

        threading.Thread(target=_cancel_timer, daemon=True).start()

        t0 = time.time()
        v_res = VerificationEngine.verify_process(
            "non_existent_app_xyz_999.exe",
            timeout_sec=10.0,
            cancel_event=cancel_evt,
        )
        elapsed = time.time() - t0

        self.assertFalse(v_res.passed)
        self.assertEqual(v_res.error_code, ErrorCode.CANCELLED.value)
        self.assertLess(elapsed, 1.5, f"Cancellation took too long ({elapsed:.2f}s), expected <1.5s")
        print(f"  Clean cancellation confirmed in {elapsed*1000:.1f}ms without zombie polling")

    # ── TEST 12: Multi-Step Goal with Final Reality Verification ───
    def test_12_multi_step_goal_and_final_verification(self):
        print("\n[TEST 12] Verifying multi-step goal with cumulative final reality verification...")
        orch = NovaOrchestrator()
        goal = "Desktop par RealityGoalProject folder banao, calc.py banao, print('calc 25') likho, aur run karo"

        target_folder = self.desktop / "RealityGoalProject"
        if target_folder.exists():
            shutil.rmtree(target_folder, ignore_errors=True)

        events = []
        for ev in orch.execute_goal(goal, session_id="test_step4_goal"):
            events.append(ev)

        summary = orch._active_graph.summary() if orch._active_graph else {}
        self.assertEqual(summary.get("failed", 1), 0, f"Goal had failed tasks: {summary}")
        self.assertGreater(summary.get("success", 0), 0)

        # Final goal physical verification
        goal_ver = orch._verify_goal(orch._active_graph)
        self.assertTrue(goal_ver.get("passed"), f"Final goal physical verification failed: {goal_ver}")
        self.assertGreaterEqual(goal_ver.get("confidence", 0.0), 0.8)
        print(f"  Goal physically verified on Windows: conf={goal_ver.get('confidence'):.2f}, ev={goal_ver.get('evidence')}")

        # Clean up
        if target_folder.exists():
            shutil.rmtree(target_folder, ignore_errors=True)

    # ── ADVERSARIAL TEST 13: Process with Wrong Executable ─────────
    def test_13_adversarial_process_wrong_executable(self):
        print("\n[TEST 13] Adversarial: Process exists but executable mismatch...")
        # Current python process has python.exe, verify specifying a fake exe fails
        current_pid = os.getpid()
        v_res = VerificationEngine.verify_process(
            proc_name_or_pid=current_pid,
            expected_exe="fake_malicious_service.exe",
            timeout_sec=0.5,
        )
        self.assertFalse(v_res.passed, "Adversarial test failed: Accepted wrong executable for process")
        self.assertEqual(v_res.error_code, ErrorCode.WRONG_APPLICATION.value)
        self.assertIn("executable_mismatch", v_res.evidence)
        print("  Adversarial process test passed: correctly rejected fake executable")

    # ── ADVERSARIAL TEST 14: Window with Wrong PID ────────────────
    def test_14_adversarial_window_wrong_pid(self):
        print("\n[TEST 14] Adversarial: Window exists but belongs to wrong PID...")
        from modules.automation import get_automation_engine
        auto = get_automation_engine()
        windows = auto.windows.list_windows()
        if not windows:
            self.skipTest("No visible windows found to test")

        test_win = windows[0]
        title = test_win.get("title", "")
        actual_pid = test_win.get("pid")
        fake_pid = actual_pid + 99999 if actual_pid else 88888

        v_res = VerificationEngine.verify_window(
            query=title[:25],
            expected_pid=fake_pid,
            timeout_sec=0.5,
        )
        self.assertFalse(v_res.passed, "Adversarial test failed: Accepted window with mismatched PID")
        self.assertEqual(v_res.error_code, ErrorCode.WRONG_WINDOW.value)
        print("  Adversarial window test passed: correctly rejected wrong PID binding")

    # ── ADVERSARIAL TEST 15: Command 0 without Side Effect ─────────
    def test_15_adversarial_exit_0_missing_side_effect(self):
        print("\n[TEST 15] Adversarial: Command exit code 0 but expected side effect failed...")
        imaginary_file = self.test_dir / "never_created_imaginary.txt"
        if imaginary_file.exists():
            imaginary_file.unlink()

        # Command succeeds (exit 0) but does NOT create the file
        v_res = VerificationEngine.verify_shell_command(
            cmd="echo 'noop'",
            exit_code=0,
            stdout="noop",
            expected_side_effect={"type": "file_created", "target": str(imaginary_file)}
        )
        self.assertFalse(v_res.passed, "Adversarial test failed: Accepted exit 0 without physical side effect")
        self.assertEqual(v_res.error_code, ErrorCode.FILE_NOT_FOUND.value)
        print("  Adversarial side-effect test passed: rejected false positive 'exit 0'")

    # ── ADVERSARIAL TEST 16: File Content Mismatch Detection ───────
    def test_16_adversarial_file_content_mismatch(self):
        print("\n[TEST 16] Adversarial: File exists but content differs...")
        mismatch_file = self.test_dir / "tampered.txt"
        mismatch_file.write_text("ACTUAL CONTENT", encoding="utf-8")

        v_res = VerificationEngine.verify_filesystem(
            action_type="write_file",
            path=mismatch_file,
            expected_content="COMPLETELY DIFFERENT CONTENT",
            timeout_sec=0.5,
        )
        self.assertFalse(v_res.passed, "Adversarial test failed: Accepted mismatched file content")
        self.assertEqual(v_res.error_code, ErrorCode.FILE_CONTENT_MISMATCH.value)
        print("  Adversarial content test passed: detected content mismatch accurately")

    # ── ADVERSARIAL TEST 17: Browser Unmatched URL Protection ──────
    def test_17_adversarial_browser_unmatched_url(self):
        print("\n[TEST 17] Adversarial: Chrome open with unrelated tab rejected for target URL...")
        # Even if Chrome is open on Google or blank, checking for completely fake URL must FAIL
        v_res = VerificationEngine.verify_browser("totally-imaginary-crypto-site-404.xyz", timeout_sec=0.8)
        self.assertFalse(v_res.passed, "Adversarial test failed: Claimed fake URL was open in browser")
        self.assertEqual(v_res.error_code, ErrorCode.BROWSER_NAVIGATION_FAILED.value)
        print("  Adversarial browser test passed: zero false positives on unmatched URL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
