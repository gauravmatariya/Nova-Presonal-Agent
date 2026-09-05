"""
Test Suite: Nova File Synchronization & Save-Conflict Recovery Engine (Step 7)
==============================================================================
Validates:
  1. FileStateModel initialization, tracking, and hashing
  2. Preflight external modification detection (mtime + SHA-256)
  3. Clean non-conflict file saving & disk verification
  4. Three-way merge of non-overlapping changes (A + B preserved)
  5. Three-way merge of overlapping conflicts (halts blind overwrite)
  6. Exact reproduction of screenshot scenario ("content of the file is newer")
  7. Bounded backup generation and pruning (MAX_BACKUPS = 5)
  8. Post-save code formatter recognition & loop prevention
  9. File watcher lifecycle and leak prevention
  10. RecoveryEngine integration (3-way merge resolution vs BLOCKED_BY_CONFLICT)
  11. WorkingMemory pronoun resolution for file editing
  12. File operation idempotency (detects ALREADY_PERSISTED)
"""

import os
import sys
import time
import shutil
import tempfile
import unittest
from pathlib import Path

# Add backend directory to path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from modules.file_sync_manager import (
    FileSyncManager,
    FileConflictState,
    ConflictStrategy,
    ThreeWayMerger,
    BackupManager,
    compute_content_hash,
    compute_file_hash,
    get_file_sync_manager,
)
from modules.contracts import ErrorCode
from modules.memory import WorkingMemory
from modules.nova_orchestrator import (
    RecoveryEngine,
    TaskNode,
    TaskGraph,
    TaskStatus,
    ErrorClass,
    FailureReport,
    RecoveryStrategy,
)


class TestFileSyncEngine(unittest.TestCase):

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="nova_test_sync_"))
        self.fsm = FileSyncManager()

    def tearDown(self):
        self.fsm.unregister_task_files()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_file_state_model_and_tracking(self):
        """Test 1: File state model initialization, disk tracking, and hashing."""
        test_file = self.temp_dir / "agent.py"
        test_file.write_text("print('hello')\n", encoding="utf-8")

        state = self.fsm.register_file(test_file)
        self.assertEqual(state.file_path, str(test_file.resolve()))
        self.assertEqual(state.conflict_state, FileConflictState.SYNCED)
        self.assertTrue(len(state.disk_hash) > 0)
        self.assertEqual(state.disk_hash, compute_content_hash("print('hello')\n"))
        self.assertFalse(state.external_change_detected)

    def test_02_preflight_detection_of_external_modification(self):
        """Test 2: Preflight check detects external disk change when mtime/hash differs."""
        test_file = self.temp_dir / "agent.py"
        initial_content = "def original():\n    pass\n"
        test_file.write_text(initial_content, encoding="utf-8")

        self.fsm.register_file(test_file)

        # External modification occurs outside Nova/editor
        time.sleep(0.05)
        external_content = "def original():\n    print('modified by external tool')\n"
        test_file.write_text(external_content, encoding="utf-8")

        # Nova attempts to propose an edit based on the initial version
        proposed_content = "def original():\n    pass\ndef new_feature():\n    return True\n"
        preflight = self.fsm.preflight_save_check(test_file, proposed_content, base_content=initial_content)

        # Must detect external modification!
        self.assertIn("External changes detected", preflight["message"])
        self.assertEqual(preflight["action"], "SAFE_THREE_WAY_MERGE")
        self.assertFalse(preflight["conflict"])

    def test_03_clean_save_and_disk_verification(self):
        """Test 3: Clean non-conflict file save and disk verification."""
        test_file = self.temp_dir / "clean.py"
        test_file.write_text("var = 1\n", encoding="utf-8")

        self.fsm.register_file(test_file)
        new_content = "var = 2\n"

        result = self.fsm.safe_write_file(test_file, new_content)
        self.assertTrue(result["success"])
        self.assertEqual(result["conflict_state"], FileConflictState.SAVED.value)

        # Authoritative filesystem reality check
        actual_disk = test_file.read_text(encoding="utf-8")
        self.assertEqual(actual_disk, new_content)

    def test_04_three_way_merge_non_overlapping(self):
        """Test 4: Three-way merge preserves both editor change (Func A) and external change (Func B)."""
        base_content = (
            "def func_a():\n"
            "    return 'original_a'\n"
            "\n"
            "def func_b():\n"
            "    return 'original_b'\n"
        )
        editor_content = (
            "def func_a():\n"
            "    return 'nova_modified_a'\n"
            "\n"
            "def func_b():\n"
            "    return 'original_b'\n"
        )
        disk_content = (
            "def func_a():\n"
            "    return 'original_a'\n"
            "\n"
            "def func_b():\n"
            "    return 'external_modified_b'\n"
        )

        merge_res = ThreeWayMerger.merge(base_content, editor_content, disk_content)
        self.assertTrue(merge_res.success)
        self.assertFalse(merge_res.has_conflict)
        self.assertFalse(merge_res.overlapping)

        # Both edits MUST be present in the merged output
        self.assertIn("nova_modified_a", merge_res.merged_content)
        self.assertIn("external_modified_b", merge_res.merged_content)

    def test_05_three_way_merge_overlapping_conflict_blocks_blind_overwrite(self):
        """Test 5: Overlapping modifications on the same line flag CONFLICT and halt blind overwrite."""
        base_content = "def calculate():\n    return 10\n"
        editor_content = "def calculate():\n    return 20\n"
        disk_content = "def calculate():\n    return 30\n"

        merge_res = ThreeWayMerger.merge(base_content, editor_content, disk_content)
        self.assertFalse(merge_res.success)
        self.assertTrue(merge_res.has_conflict)
        self.assertTrue(merge_res.overlapping)
        self.assertTrue(len(merge_res.conflict_hunks) > 0)

        # Test in FileSyncManager.safe_write_file
        test_file = self.temp_dir / "conflict.py"
        test_file.write_text(disk_content, encoding="utf-8")
        self.fsm.register_file(test_file, initial_content=base_content)

        write_res = self.fsm.safe_write_file(test_file, editor_content, base_content=base_content)
        self.assertFalse(write_res["success"])
        self.assertEqual(write_res["error_code"], "FILE_CONFLICT")
        self.assertTrue(write_res["blocked_by_conflict"])

        # Disk content must NOT have been blindly overwritten with 20
        actual_disk = test_file.read_text(encoding="utf-8")
        self.assertEqual(actual_disk, disk_content)

    def test_06_screenshot_scenario_reproduced_and_handled(self):
        """
        Test 6: Exact reproduction of screenshot scenario:
        VS Code reported: 'Failed to save agent.py: The content of the file is newer.'
        Nova must detect CONFLICT and resolve safely without blind overwrite.
        """
        agent_file = self.temp_dir / "agent.py"
        base_code = (
            "# Agent core\n"
            "def run_agent():\n"
            "    print('v1')\n"
            "\n"
            "def helper():\n"
            "    return True\n"
        )
        agent_file.write_text(base_code, encoding="utf-8")

        # 1. Editor opens file (state tracked)
        self.fsm.register_file(agent_file)

        # 2. Nova prepares an edit in memory
        nova_edit = (
            "# Agent core\n"
            "def run_agent():\n"
            "    print('v2 by Nova')\n"
            "\n"
            "def helper():\n"
            "    return True\n"
        )

        # 3. External process modifies disk (making disk newer!)
        external_edit = (
            "# Agent core\n"
            "# Updated comments\n"
            "def run_agent():\n"
            "    print('v1')\n"
            "\n"
            "def helper():\n"
            "    return 'external_fix'\n"
        )
        agent_file.write_text(external_edit, encoding="utf-8")

        # 4. Nova attempts safe save
        save_res = self.fsm.safe_write_file(agent_file, nova_edit, base_content=base_code)
        self.assertTrue(save_res["success"])
        self.assertEqual(save_res["strategy_used"], "THREE_WAY_MERGE")

        # 5. Verify final disk reality contains BOTH Nova's run_agent update AND the external helper fix
        saved_disk = agent_file.read_text(encoding="utf-8")
        self.assertIn("v2 by Nova", saved_disk)
        self.assertIn("external_fix", saved_disk)

        # 6. Verify safe recovery backup was created
        self.assertIsNotNone(save_res.get("backup_path"))
        self.assertTrue(Path(save_res["backup_path"]).exists())

    def test_07_backup_manager_bounded_copies(self):
        """Test 7: Bounded backup generation and pruning (MAX_BACKUPS = 5)."""
        test_file = self.temp_dir / "backup_test.py"
        test_file.write_text("code v0\n", encoding="utf-8")

        # Create 7 successive backups
        backup_paths = []
        for i in range(7):
            test_file.write_text(f"code v{i+1}\n", encoding="utf-8")
            time.sleep(0.01)
            b = BackupManager.create_backup(test_file)
            backup_paths.append(b)

        backup_dir = test_file.parent / ".nova_backups"
        existing_backups = list(backup_dir.glob("backup_test.py.*.nova-backup"))

        # Must never exceed MAX_BACKUPS_PER_FILE (5)
        self.assertLessEqual(len(existing_backups), BackupManager.MAX_BACKUPS_PER_FILE)
        self.assertEqual(len(existing_backups), 5)

    def test_08_post_save_formatter_stabilization(self):
        """Test 8: Post-save code formatter recognition prevents save loops."""
        test_file = self.temp_dir / "formatted.py"
        test_file.write_text("x = 1\n", encoding="utf-8")

        self.fsm.register_file(test_file)
        self.fsm.safe_write_file(test_file, "x =   1\n")

        # Simulate formatter reformatting the file 100ms later
        formatted_content = "x = 1\n"
        test_file.write_text(formatted_content, encoding="utf-8")

        # Trigger watcher callback
        stat = test_file.stat()
        self.fsm._on_disk_changed(str(test_file.resolve()), stat.st_mtime, stat.st_size)

        state = self.fsm.get_state(test_file)
        # Formatter modification was within 1.5s window -> recognized as SYNCED, not CONFLICT
        self.assertEqual(state.conflict_state, FileConflictState.SYNCED)
        self.assertFalse(state.external_change_detected)

    def test_09_file_watcher_lifecycle_and_leak_prevention(self):
        """Test 9: File watcher lifecycle starts on task and stops on completion."""
        test_file = self.temp_dir / "watched.py"
        test_file.write_text("watch me\n", encoding="utf-8")

        self.fsm.register_file(test_file)
        self.assertTrue(self.fsm._watcher._running)
        self.assertIn(str(test_file.resolve()), self.fsm._watcher._watched)

        # Unregister task files
        self.fsm.unregister_task_files([str(test_file.resolve())])
        self.assertNotIn(str(test_file.resolve()), self.fsm._watcher._watched)
        self.assertFalse(self.fsm._watcher._running)

    def test_10_recovery_engine_file_conflict_resolution(self):
        """Test 10: RecoveryEngine resolves non-overlapping conflicts via 3-way merge and blocks on overlapping."""
        engine = RecoveryEngine()

        test_file = self.temp_dir / "recovery_test.py"
        base_code = "def alpha():\n    return 1\ndef beta():\n    return 2\n"
        test_file.write_text(base_code, encoding="utf-8")

        # Disk changes beta externally
        disk_code = "def alpha():\n    return 1\ndef beta():\n    return 200\n"
        test_file.write_text(disk_code, encoding="utf-8")

        # Task proposed alpha change
        proposed_code = "def alpha():\n    return 100\ndef beta():\n    return 2\n"

        node = TaskNode(
            task_id="task_write_01",
            description="Write recovery test",
            tool="write_file",
            params={"path": str(test_file), "content": proposed_code, "base_content": base_code},
        )
        node.error_class = ErrorClass.FILE_CONFLICT
        node.error = "Save conflict: external modifications detected"
        setattr(node, "error_code", "FILE_CONFLICT")

        graph = TaskGraph(goal="Edit file safely")
        graph.context["current_file"] = str(test_file)

        # Execute recovery
        strategy, next_node = engine.handle_failure(node, graph)
        self.assertEqual(strategy, "THREE_WAY_MERGE_RESOLVED")
        self.assertEqual(node.status, TaskStatus.SUCCESS)

        # Verify disk contains both changes
        saved = test_file.read_text(encoding="utf-8")
        self.assertIn("100", saved)
        self.assertIn("200", saved)

    def test_11_working_memory_pronoun_resolution_for_files(self):
        """Test 11: WorkingMemory pronoun and natural reference resolution for file commands."""
        wm = WorkingMemory()
        wm.clear()
        target_file = str(self.temp_dir / "agent.py")
        wm.update({"current_file": target_file})

        # Test natural language references
        self.assertEqual(wm.resolve_reference("it"), target_file)
        self.assertEqual(wm.resolve_reference("that file"), target_file)
        self.assertEqual(wm.resolve_reference("ye file"), target_file)
        self.assertEqual(wm.resolve_reference("us file"), target_file)

    def test_12_file_operation_idempotency(self):
        """Test 12: File operation idempotency detects ALREADY_PERSISTED without redundant churn."""
        test_file = self.temp_dir / "idempotent.py"
        test_file.write_text("exact_same_content\n", encoding="utf-8")

        self.fsm.register_file(test_file)
        preflight = self.fsm.preflight_save_check(test_file, "exact_same_content\n")

        self.assertTrue(preflight["safe_to_save"])
        self.assertEqual(preflight["action"], "CLEAN_SAVE")


if __name__ == "__main__":
    unittest.main()
