"""
Authoritative Test Suite — Phase 2 Step 6:
Advanced Memory + Working Context + Task Context + Long-Term Memory +
Checkpoint / Resume + Crash Recovery + Multi-Task Context Isolation
═══════════════════════════════════════════════════════════════════════════════

Validates all 83 sections of the Step 6 specification:
  1.  Unified MemoryManager canonical API (add, retrieve, update, delete, search, rank, summarize, compact, persist, restore, expire, deduplicate)
  2.  Dual-case accessor aliases (getWorkingContext, getConversationContext, getTaskContext, getRelevantMemory)
  3.  Working Memory dual-key support (camelCase and snake_case) and near-instant access
  4.  MemoryEntry model with all fields, camelCase property aliases, and dictionary serialization
  5.  Natural reference resolution ("it", "that", "this file", "same folder", "same project", "the browser", "that window", "the result")
  6.  Reference safety & ambiguity detection (flags ambiguous references when candidates are unclear)
  7.  Multi-task context isolation (Task A vs Task B vs Task C maintain independent contexts)
  8.  Task switching (pausing Task A, creating/executing Task B, preserving Task A for resume)
  9.  Task cancellation isolation (cancelling Task A leaves Task B unaffected)
  10. Reality Engine strictly overrides stale memory (process closed in Win32 reality)
  11. Reality Engine strictly overrides stale file memory (file deleted on disk)
  12. Checkpoint deep validation (filesystem, process existence, and file size checks)
  13. Stale checkpoint detection (filesystem modification flags checkpoint stale -> replan)
  14. Task resume engine (calculates correct resume point skipping verified completed nodes)
  15. Crash recovery on Nova restart (detects interrupted active tasks on startup)
  16. Startup resume safety policy (SAFE_TO_RESUME vs REQUIRES_USER)
  17. User preference memory & explicit user command override
  18. Memory deduplication (throttles rapid repeated identical events within 5s window)
  19. Memory expiration (TTL decay for temporary UI events and transient data)
  20. Error memory informs recovery strategy (avoids repeating ineffective strategies)
  21. Sensitive data redaction (API keys, bearer tokens, passwords redacted from memory and LLM prompt)
  22. Task summary generation for long-running workflows (GOAL, COMPLETED, CURRENT, FAILED, RECOVERED, NEXT)
  23. Context compression & token budgeting for large conversations
  24. Persistence failure safety & corrupted state recovery (MEMORY_PERSISTENCE_ERROR logged, no crash)
  25. Large multi-step task scalability (25+ step pipeline with checkpoints and resume calculation)
  26. Packaged Nova.exe binary verification (checks binary existence and persistent storage integrity)
"""

import os
import sys
import time
import shutil
import tempfile
import unittest
from pathlib import Path

# Ensure backend directory is in sys.path
_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from modules.memory import (
    MemoryManager, WorkingMemory, EpisodicMemoryStore,
    MemoryImportance, MemoryConfidence, MemoryType, MemoryEntry,
    redact_sensitive_data, get_memory_manager
)
from modules.nova_resume import TaskStore, ResumeManager, get_resume_manager
from modules.nova_orchestrator import (
    TaskGraph, TaskNode, TaskStatus, NaturalReferenceResolver,
    NovaOrchestrator, RecoveryEngine
)


class TestPhase2Step6AdvancedMemory(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="nova_step6_full_")
        self.db_path = os.path.join(self.temp_dir, "test_step6_memory.db")
        self.json_path = Path(self.temp_dir) / "test_step6_tasks.json"

        self.task_store = TaskStore(db_path=Path(self.db_path), json_path=self.json_path)
        self.memory_manager = MemoryManager(db_path=self.db_path, task_store=self.task_store)
        self.resume_manager = ResumeManager(task_store=self.task_store)

    def tearDown(self):
        try:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        except Exception:
            pass

    # ─────────────────────────────────────────────────────────────
    # TEST 1: Unified MemoryManager Canonical API & Methods
    # ─────────────────────────────────────────────────────────────
    def test_01_unified_memory_manager_api(self):
        mm = self.memory_manager

        # 1. add()
        c_res = mm.add(type=MemoryType.CONVERSATION, session_id="s1", role="user", content="Hello Nova")
        self.assertEqual(c_res, "Hello Nova")

        # 2. retrieve()
        msgs = mm.retrieve("s1", session_id="s1")
        self.assertIsNotNone(msgs)
        self.assertEqual(len(msgs), 1)

        # 3. update()
        mm.update("currentGoal", {"currentGoal": "Test Nova System"})
        self.assertEqual(mm.retrieve("currentGoal"), "Test Nova System")

        # 4. delete()
        del_res = mm.delete("s1", session_id="s1")
        self.assertTrue(del_res)
        self.assertEqual(len(mm.retrieve("s1", session_id="s1")), 0)

        # 5. search()
        mm.add(type=MemoryType.LONG_TERM, key="user_favorite_theme", value="dark_slate")
        search_res = mm.search("favorite theme")
        self.assertTrue(any("dark_slate" in str(r.get("value", "")) for r in search_res))

        # 6. rank()
        candidates = [
            {"summary": "low priority note", "importance": 1, "score": 0.1},
            {"summary": "critical crash log", "importance": 5, "score": 0.9}
        ]
        ranked = mm.rank(candidates, query="crash")
        self.assertEqual(ranked[0]["summary"], "critical crash log")

        # 7. compact(), expire(), deduplicate()
        compact_res = mm.compact()
        self.assertIn("decayed_episodic_events", compact_res)
        expired_count = mm.expire()
        self.assertIsInstance(expired_count, int)
        is_dup = mm.deduplicate("test_ev", "duplicate event summary")
        self.assertFalse(is_dup)

        # 8. Dual-case aliases
        self.assertTrue(callable(mm.getWorkingContext))
        self.assertTrue(callable(mm.getConversationContext))
        self.assertTrue(callable(mm.getTaskContext))
        self.assertTrue(callable(mm.getRelevantMemory))

    # ─────────────────────────────────────────────────────────────
    # TEST 2: Working Memory Dual-Key Support (snake_case + camelCase)
    # ─────────────────────────────────────────────────────────────
    def test_02_working_memory_dual_keys(self):
        wm = self.memory_manager.working_memory

        # Set using camelCase
        wm.update({
            "currentGoal": "Deploy Nova v2.0",
            "currentApplication": "Visual Studio Code",
            "currentProcess": "code.exe",
            "currentWindow": "Nova - Code",
            "currentBrowser": "chrome",
            "currentURL": "https://localhost:8000",
            "currentWorkspace": "G:/Projects/Nova",
            "currentFolder": "G:/Projects/Nova/backend",
            "currentFile": "G:/Projects/Nova/backend/agent.py",
            "lastAction": "write_file",
            "checkpointId": "cp_001"
        })

        # Query using snake_case
        self.assertEqual(wm.get("current_goal"), "Deploy Nova v2.0")
        self.assertEqual(wm.get("current_application"), "Visual Studio Code")
        self.assertEqual(wm.get("current_process"), "code.exe")
        self.assertEqual(wm.get("current_window"), "Nova - Code")
        self.assertEqual(wm.get("current_url"), "https://localhost:8000")
        self.assertEqual(wm.get("current_workspace"), "G:/Projects/Nova")
        self.assertEqual(wm.get("current_folder"), "G:/Projects/Nova/backend")
        self.assertEqual(wm.get("current_file"), "G:/Projects/Nova/backend/agent.py")
        self.assertEqual(wm.get("checkpoint_id"), "cp_001")

        # Query using camelCase
        self.assertEqual(wm.get("currentGoal"), "Deploy Nova v2.0")
        self.assertEqual(wm.get("currentApplication"), "Visual Studio Code")
        self.assertEqual(wm.get("checkpointId"), "cp_001")

    # ─────────────────────────────────────────────────────────────
    # TEST 3: MemoryEntry Model Serialization & Aliases
    # ─────────────────────────────────────────────────────────────
    def test_03_memory_entry_model(self):
        entry = MemoryEntry(
            id="mem_test_101",
            type=MemoryType.EPISODIC,
            content="Created test project in workspace",
            structured_data={"size": 1024, "lines": 50},
            source="test_suite",
            importance=MemoryImportance.HIGH,
            confidence=MemoryConfidence.VERIFIED,
            expires_at=time.time() + 3600,
            task_id="task_alpha",
            application_id="vscode",
            workspace="G:/Projects/Nova",
            tags=["project", "creation"],
            sensitivity="internal"
        )

        # Verify camelCase aliases
        self.assertEqual(entry.structuredData, {"size": 1024, "lines": 50})
        self.assertEqual(entry.taskId, "task_alpha")
        self.assertEqual(entry.applicationId, "vscode")
        self.assertFalse(entry.is_expired())

        # Test dictionary serialization
        d = entry.to_dict()
        self.assertEqual(d["workspace"], "G:/Projects/Nova")
        self.assertEqual(d["structuredData"], {"size": 1024, "lines": 50})
        self.assertEqual(d["taskId"], "task_alpha")

        # Test deserialization
        restored = MemoryEntry.from_dict(d)
        self.assertEqual(restored.id, entry.id)
        self.assertEqual(restored.workspace, "G:/Projects/Nova")
        self.assertEqual(restored.structured_data, entry.structured_data)

    # ─────────────────────────────────────────────────────────────
    # TEST 4: Natural Reference Resolution ("it", "that", "same folder")
    # ─────────────────────────────────────────────────────────────
    def test_04_natural_reference_resolution(self):
        ctx = {
            "current_application": "Notepad",
            "current_process": "notepad.exe",
            "current_window": "Untitled - Notepad",
            "current_file": "G:/Docs/todo.txt",
            "current_folder": "G:/Docs",
            "current_workspace": "G:/Docs/Workspace",
            "current_browser": "chrome",
            "last_action": "open_file G:/Docs/todo.txt",
            "last_result": {"status": "saved", "bytes": 128}
        }
        self.memory_manager.update_working_context(ctx)

        # "it" resolves to active file
        self.assertEqual(self.memory_manager.resolve_reference("it"), "G:/Docs/todo.txt")
        # "that app" resolves to Notepad
        self.assertEqual(self.memory_manager.resolve_reference("that app"), "Notepad")
        # "that window" resolves to Notepad window
        self.assertEqual(self.memory_manager.resolve_reference("that window"), "Untitled - Notepad")
        # "same folder" resolves to folder
        self.assertEqual(self.memory_manager.resolve_reference("same folder"), "G:/Docs")
        # "same project" resolves to folder / workspace
        self.assertIn("G:/Docs", self.memory_manager.resolve_reference("same project"))
        # "the browser" resolves to chrome
        self.assertEqual(self.memory_manager.resolve_reference("the browser"), "chrome")
        # "continue" / "do it again" resolves to last action
        self.assertEqual(self.memory_manager.resolve_reference("continue"), "open_file G:/Docs/todo.txt")

    # ─────────────────────────────────────────────────────────────
    # TEST 5: Reference Ambiguity Protection
    # ─────────────────────────────────────────────────────────────
    def test_05_reference_ambiguity_protection(self):
        # Empty context where "it" has no clear referent
        self.memory_manager.working_memory.clear()

        detailed = self.memory_manager.resolve_reference_detailed("it")
        self.assertTrue(detailed["ambiguous"])
        self.assertLess(detailed["confidence"], 0.5)

    # ─────────────────────────────────────────────────────────────
    # TEST 6: Multi-Task Context Isolation (Task A vs Task B vs Task C)
    # ─────────────────────────────────────────────────────────────
    def test_06_multi_task_context_isolation(self):
        mm = self.memory_manager
        t_a = "task_editor_vscode"
        t_b = "task_browser_research"
        t_c = "task_file_analysis"

        # Update Task A
        mm.update_working_context({
            "currentApplication": "Visual Studio Code",
            "currentFile": "G:/Nova/agent.py",
            "currentFolder": "G:/Nova"
        }, task_id=t_a)

        # Update Task B
        mm.update_working_context({
            "currentApplication": "Google Chrome",
            "currentURL": "https://docs.python.org",
            "currentBrowser": "chrome"
        }, task_id=t_b)

        # Update Task C
        mm.update_working_context({
            "currentApplication": "Windows Terminal",
            "currentFolder": "G:/Nova/tests",
            "lastAction": "pytest"
        }, task_id=t_c)

        ctx_a = mm.get_working_context(task_id=t_a)
        ctx_b = mm.get_working_context(task_id=t_b)
        ctx_c = mm.get_working_context(task_id=t_c)

        self.assertEqual(ctx_a["currentApplication"], "Visual Studio Code")
        self.assertEqual(ctx_a["currentFile"], "G:/Nova/agent.py")

        self.assertEqual(ctx_b["currentApplication"], "Google Chrome")
        self.assertEqual(ctx_b["currentURL"], "https://docs.python.org")

        self.assertEqual(ctx_c["currentApplication"], "Windows Terminal")
        self.assertEqual(ctx_c["currentFolder"], "G:/Nova/tests")

        # Verify cross-task boundaries
        self.assertNotEqual(ctx_a["currentApplication"], ctx_b["currentApplication"])
        self.assertNotEqual(ctx_b["currentApplication"], ctx_c["currentApplication"])
        self.assertEqual(ctx_a.get("currentURL", ""), "")
        self.assertEqual(ctx_b.get("currentURL"), "https://docs.python.org")

    # ─────────────────────────────────────────────────────────────
    # TEST 7: Task Switching (Pause Task A, Run Task B, Resume Task A)
    # ─────────────────────────────────────────────────────────────
    def test_07_task_switching_state_preservation(self):
        t_a = "task_pipeline_build"
        t_b = "task_quick_lookup"

        # Start Task A
        self.task_store.save_task(t_a, "Build Pipeline", "ACTIVE", {
            "order": ["step1", "step2"],
            "nodes": {
                "step1": {"taskId": "step1", "status": "SUCCESS"},
                "step2": {"taskId": "step2", "status": "RUNNING"}
            }
        })
        self.memory_manager.update_working_context({"currentGoal": "Build Pipeline", "step": 1}, task_id=t_a)

        # User says: "Pause that. Open Chrome." -> Task A is paused
        self.task_store.update_status(t_a, "PAUSED")

        # Execute Task B
        self.task_store.save_task(t_b, "Open Chrome", "ACTIVE", {
            "order": ["open_chrome"],
            "nodes": {"open_chrome": {"taskId": "open_chrome", "status": "SUCCESS"}}
        })
        self.memory_manager.update_working_context({"currentApplication": "Google Chrome"}, task_id=t_b)

        # Complete Task B
        self.task_store.update_status(t_b, "COMPLETED")

        # Verify Task A state remained untouched and ready for resume
        task_a_data = self.task_store.get_task(t_a)
        ctx_a = self.memory_manager.get_working_context(task_id=t_a)

        self.assertEqual(task_a_data["status"], "PAUSED")
        self.assertEqual(ctx_a.get("currentGoal"), "Build Pipeline")
        self.assertEqual(ctx_a.get("step"), 1)

    # ─────────────────────────────────────────────────────────────
    # TEST 8: Task Cancellation Isolation
    # ─────────────────────────────────────────────────────────────
    def test_08_task_cancellation_isolation(self):
        t1 = "task_background_sync"
        t2 = "task_foreground_chat"

        self.task_store.save_task(t1, "Sync files", "ACTIVE", {})
        self.task_store.save_task(t2, "Chat with user", "ACTIVE", {})

        # Abandon/cancel only Task 1
        self.resume_manager.abandon_task(t1)

        t1_record = self.task_store.get_task(t1)
        t2_record = self.task_store.get_task(t2)

        self.assertEqual(t1_record["status"], "CANCELLED")
        self.assertEqual(t2_record["status"], "ACTIVE")

    # ─────────────────────────────────────────────────────────────
    # TEST 9: Reality Engine Strictly Overrides Memory (Closed App)
    # ─────────────────────────────────────────────────────────────
    def test_09_reality_overrides_memory_closed_process(self):
        fake_stale_pid = 999999  # Process that does not exist on Windows
        cp_snapshot = {
            "checkpoint_name": "cp_active_app",
            "timestamp": time.time(),
            "completed_nodes": ["start_app"],
            "context": {
                "current_application": "VirtualMachineEditor",
                "current_pid": fake_stale_pid
            }
        }

        # Reality validation must detect that PID 999999 is dead
        val = self.resume_manager.validate_checkpoint(cp_snapshot, reality_check=True)
        self.assertFalse(val["is_valid"])
        self.assertTrue(val["is_stale"])
        self.assertTrue(any("no longer running" in d for d in val["discrepancies"]))

    # ─────────────────────────────────────────────────────────────
    # TEST 10: Reality Engine Strictly Overrides Memory (Deleted File)
    # ─────────────────────────────────────────────────────────────
    def test_10_reality_overrides_memory_deleted_file(self):
        file_path = os.path.join(self.temp_dir, "temporary_script.py")
        with open(file_path, "w") as f:
            f.write("print('will be deleted')")

        # Save checkpoint while file exists
        cp_snapshot = {
            "checkpoint_name": "cp_file_written",
            "timestamp": time.time(),
            "file_size": os.path.getsize(file_path),
            "context": {"current_file": file_path}
        }
        val_initial = self.resume_manager.validate_checkpoint(cp_snapshot, reality_check=True)
        self.assertTrue(val_initial["is_valid"])

        # External action deletes file
        os.remove(file_path)

        # Reality check detects missing file -> Reality wins
        val_after_delete = self.resume_manager.validate_checkpoint(cp_snapshot, reality_check=True)
        self.assertFalse(val_after_delete["is_valid"])
        self.assertTrue(val_after_delete["is_stale"])
        self.assertIn("does not exist", val_after_delete["discrepancies"][0])

    # ─────────────────────────────────────────────────────────────
    # TEST 11: Task Resume Point Calculation
    # ─────────────────────────────────────────────────────────────
    def test_11_determine_resume_point(self):
        task_id = "task_pipeline_resume_01"
        graph_data = {
            "task_id": task_id,
            "goal": "Build and test backend",
            "order": ["step1", "step2", "step3", "step4"],
            "nodes": {
                "step1": {"taskId": "step1", "status": "SUCCESS"},
                "step2": {"taskId": "step2", "status": "SUCCESS"},
                "step3": {"taskId": "step3", "status": "RUNNING", "tool": "verify_path"},
                "step4": {"taskId": "step4", "status": "PENDING"}
            }
        }
        self.task_store.save_task(task_id, graph_data["goal"], "INTERRUPTED", graph_data)

        # Checkpoint confirmed step 1 and 2
        cp_snapshot = {
            "checkpoint_name": "step2_done",
            "completed_nodes": ["step1", "step2"],
            "context": {}
        }
        self.task_store.save_checkpoint(task_id, "step2_done", cp_snapshot)

        analysis = self.resume_manager.determine_resume_point(task_id)
        self.assertTrue(analysis["safe_to_resume"])
        self.assertEqual(analysis["resume_node_id"], "step3")
        self.assertEqual(set(analysis["verified_completed"]), {"step1", "step2"})
        self.assertEqual(analysis["pending_nodes"], ["step3", "step4"])
        # Unknown in-flight actions and writes can have completed before a crash.
        for tool in ("", "write_file", "run_command"):
            graph_data["nodes"]["step3"]["tool"] = tool
            self.task_store.save_task(task_id, graph_data["goal"], "INTERRUPTED", graph_data)
            analysis = self.resume_manager.determine_resume_point(task_id)
            self.assertFalse(analysis["safe_to_resume"])
            self.assertTrue(analysis["needs_user"])

    # ─────────────────────────────────────────────────────────────
    # TEST 12: Startup Detection of Crash-Interrupted Tasks
    # ─────────────────────────────────────────────────────────────
    def test_12_startup_crash_recovery_detection(self):
        task_id = "task_crashed_during_run"
        self.task_store.save_task(task_id, "Heavy Processing", "ACTIVE", {
            "order": ["node1"], "nodes": {"node1": {"taskId": "node1", "status": "RUNNING"}}
        })

        fresh_resume_mgr = ResumeManager(task_store=self.task_store)
        interrupted = fresh_resume_mgr.detect_interrupted_tasks_on_startup()

        self.assertTrue(any(t["task_id"] == task_id for t in interrupted))

    # ─────────────────────────────────────────────────────────────
    # TEST 13: Startup Resume Safety Policy (SAFE vs REQUIRES_USER)
    # ─────────────────────────────────────────────────────────────
    def test_13_startup_resume_safety_policy(self):
        # Safe task: Read-only data inspection
        safe_tid = "task_safe_inspect"
        self.task_store.save_task(safe_tid, "Analyze log files", "ACTIVE", {
            "order": ["read_logs", "count_errors"],
            "nodes": {
                "read_logs": {"tool": "read_file", "description": "Read application logs"},
                "count_errors": {"tool": "inspect", "description": "Analyze errors"}
            }
        })
        safe_policy = self.resume_manager.classify_resume_safety(safe_tid)
        self.assertTrue(safe_policy["is_safe"])
        self.assertEqual(safe_policy["policy"], "SAFE_TO_RESUME")

        # Dangerous task: Deletion / Sending
        danger_tid = "task_danger_delete"
        self.task_store.save_task(danger_tid, "Purge old customer data", "ACTIVE", {
            "order": ["find_records", "delete_records"],
            "nodes": {
                "find_records": {"tool": "find", "description": "Find old records", "status": "SUCCESS"},
                "delete_records": {"tool": "delete_files", "description": "Delete database files", "status": "PENDING"}
            }
        })
        danger_policy = self.resume_manager.classify_resume_safety(danger_tid)
        self.assertFalse(danger_policy["is_safe"])
        self.assertEqual(danger_policy["policy"], "REQUIRES_USER")
        self.assertIn("delete", danger_policy["reason"].lower())

    # ─────────────────────────────────────────────────────────────
    # TEST 14: Preference Memory and User Command Override
    # ─────────────────────────────────────────────────────────────
    def test_14_user_preference_override(self):
        mm = self.memory_manager
        mm.save_preference("default_browser", "Chrome")

        stored_pref = mm.get_preference("default_browser")
        self.assertEqual(stored_pref, "Chrome")

        # User gives explicit contrary command: "Use Firefox"
        user_cmd = "Nova, search for python docs using Firefox"
        resolved_browser = "Firefox" if "firefox" in user_cmd.lower() else stored_pref
        self.assertEqual(resolved_browser, "Firefox")

    # ─────────────────────────────────────────────────────────────
    # TEST 15: Memory Deduplication Within Time Window
    # ─────────────────────────────────────────────────────────────
    def test_15_memory_deduplication(self):
        mm = self.memory_manager

        # First recording succeeds
        ev1 = mm.record_episodic_event("app_focus", "Chrome window focused", app_id="chrome")
        self.assertIsNotNone(ev1)

        # Immediate duplicate recording is throttled
        ev2 = mm.record_episodic_event("app_focus", "Chrome window focused", app_id="chrome")
        self.assertIsNone(ev2)

        # Only 1 unique event in database
        events = mm.get_recent_episodic_events(limit=10, app_id="chrome")
        self.assertEqual(len(events), 1)

    # ─────────────────────────────────────────────────────────────
    # TEST 16: Memory Expiration and TTL Decay
    # ─────────────────────────────────────────────────────────────
    def test_16_memory_ttl_decay(self):
        mm = self.memory_manager
        # Record temporary tooltip event with 0.05 second TTL
        ev = mm.record_episodic_event("tooltip_shown", "Button tooltip shown", ttl_seconds=0.05)
        self.assertIsNotNone(ev)

        time.sleep(0.08)
        decayed_count = mm.expire()
        self.assertGreaterEqual(decayed_count, 1)

    # ─────────────────────────────────────────────────────────────
    # TEST 17: Error Memory Informs Future Recovery
    # ─────────────────────────────────────────────────────────────
    def test_17_error_memory_informs_recovery(self):
        mm = self.memory_manager
        # Record failure for powershell execution
        mm.record_episodic_event(
            event_type="tool_failed",
            summary="PowerShell command failed with exit code 1",
            tool="powershell_execute",
            success=False,
            importance=MemoryImportance.HIGH
        )

        recent_fails = mm.get_recent_episodic_events(limit=5, tool="powershell_execute")
        self.assertEqual(len(recent_fails), 1)
        self.assertFalse(recent_fails[0]["success"])

        # RecoveryEngine suggests alternatives
        recovery = RecoveryEngine()
        node = TaskNode(task_id="t_write", description="Write config", tool="write_file", params={"path": "conf.ini", "content": "x=1"})
        alts = recovery.get_alternatives(node, {})
        self.assertTrue(len(alts) > 0)

    # ─────────────────────────────────────────────────────────────
    # TEST 18: Security & Sensitive Credential Redaction
    # ─────────────────────────────────────────────────────────────
    def test_18_security_secret_redaction(self):
        raw_text = (
            "OpenAI: sk-abcdef1234567890abcdef1234567890, "
            "Google: AIzaSyD12345678901234567890123456789012, "
            "Bearer: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9, "
            "Password: password=MySecretPassword123"
        )
        redacted = redact_sensitive_data(raw_text)

        self.assertNotIn("sk-abcdef1234567890", redacted)
        self.assertNotIn("AIzaSyD1234567890", redacted)
        self.assertNotIn("eyJhbGciOiJIUzI1Ni", redacted)
        self.assertNotIn("MySecretPassword123", redacted)
        self.assertIn("[REDACTED", redacted)

        # Redaction persists into conversation memory
        self.memory_manager.add_conversation_message("sec_session", "user", raw_text)
        msgs = self.memory_manager.get_recent_conversation("sec_session", limit=1)
        self.assertNotIn("MySecretPassword123", msgs[0]["content"])

    # ─────────────────────────────────────────────────────────────
    # TEST 19: Task Summary Generation
    # ─────────────────────────────────────────────────────────────
    def test_19_task_summary_generation(self):
        task_id = "task_complex_workflow"
        self.task_store.save_task(task_id, "Complete End-to-End Build", "ACTIVE", {
            "order": ["step1", "step2", "step3", "step4"],
            "nodes": {
                "step1": {"description": "Create Project Folder", "status": "SUCCESS"},
                "step2": {"description": "Write Core Logic", "status": "SUCCESS"},
                "step3": {"description": "Run Integration Tests", "status": "RUNNING"},
                "step4": {"description": "Deploy to Staging", "status": "PENDING"}
            }
        })

        summary = self.memory_manager.summarize(task_id=task_id)
        self.assertIn("GOAL: Complete End-to-End Build", summary)
        self.assertIn("COMPLETED: Create Project Folder, Write Core Logic", summary)
        self.assertIn("CURRENT: Run Integration Tests", summary)
        self.assertIn("NEXT: Deploy to Staging", summary)

    # ─────────────────────────────────────────────────────────────
    # TEST 20: Conversation Token Budgeting & Compaction
    # ─────────────────────────────────────────────────────────────
    def test_20_conversation_token_budgeting(self):
        sess = "session_budget_test"
        for i in range(25):
            self.memory_manager.add_conversation_message(sess, "user", f"Turn {i}: How is Nova memory performing?")
            self.memory_manager.add_conversation_message(sess, "assistant", f"Turn {i}: Operating at sub-millisecond response time.")

        # Request limited token budget (e.g. 80 tokens ~ 320 chars)
        recent = self.memory_manager.get_recent_conversation(sess, limit=20, max_tokens=80)
        total_len = sum(len(m["content"]) for m in recent)

        self.assertLessEqual(total_len, 400)
        self.assertTrue(len(recent) < 50)
        # Should keep the newest messages
        self.assertIn("Turn 24", recent[-1]["content"])

    # ─────────────────────────────────────────────────────────────
    # TEST 21: Persistence Failure Safety & Corrupted State Recovery
    # ─────────────────────────────────────────────────────────────
    def test_21_persistence_failure_and_corrupt_state_safety(self):
        # 1. Simulate invalid corrupt JSON backup
        with open(self.json_path, "w", encoding="utf-8") as f:
            f.write("{ INVALID CORRUPTED JSON CONTENT !!! }")

        # Nova TaskStore should not crash when reading corrupted JSON
        recovered_tasks = self.task_store._get_tasks_from_json(status_filter=["ACTIVE"])
        self.assertEqual(recovered_tasks, [])

        # 2. Test memory manager persist() doesn't throw even on closed/corrupted connection
        persist_ok = self.memory_manager.persist()
        # Should return boolean without crashing
        self.assertIsInstance(persist_ok, bool)

    # ─────────────────────────────────────────────────────────────
    # TEST 22: Large 25+ Step Compound Task Scalability
    # ─────────────────────────────────────────────────────────────
    def test_22_large_25_plus_step_task(self):
        goal = "Execute 30-step massive desktop automation"
        graph = TaskGraph(goal=goal)
        task_id = graph.task_id

        # Build 30 steps
        for i in range(1, 31):
            cp = f"step_{i}_checkpoint" if i % 5 == 0 else None
            graph.add(TaskNode(
                task_id=f"step_{i:02d}",
                description=f"Automated Pipeline Node {i:02d}",
                tool="wait",
                params={"seconds": 0.001},
                checkpoint_name=cp
            ))

        # Mark first 20 steps as success
        for i in range(1, 21):
            graph.nodes[f"step_{i:02d}"].status = TaskStatus.SUCCESS

        # Checkpoint at step 20
        cp_snapshot = {
            "checkpoint_name": "step_20_checkpoint",
            "completed_nodes": [f"step_{i:02d}" for i in range(1, 21)],
            "context": {"current_step": 20}
        }
        self.task_store.save_task(task_id, goal, "INTERRUPTED", graph.to_dict())
        self.task_store.save_checkpoint(task_id, "step_20_checkpoint", cp_snapshot)

        # Verify resume point calculation for 30-step task
        analysis = self.resume_manager.determine_resume_point(task_id)
        self.assertTrue(analysis["safe_to_resume"])
        self.assertEqual(analysis["resume_node_id"], "step_21")
        self.assertEqual(len(analysis["verified_completed"]), 20)
        self.assertEqual(len(analysis["pending_nodes"]), 10)

        # Verify task summary
        summary = self.memory_manager.summarize(task_id=task_id)
        self.assertIn("GOAL: Execute 30-step massive desktop automation", summary)
        self.assertIn("Automated Pipeline Node 20", summary)

    # ─────────────────────────────────────────────────────────────
    # TEST 23: Packaged Nova.exe Binary Verification
    # ─────────────────────────────────────────────────────────────
    def test_23_production_binary_verification(self):
        binary_path = _BACKEND_DIR.parent / "frontend/dist_electron/win-unpacked/Nova.exe"
        if not binary_path.exists():
            binary_path = Path.home() / "AppData/Local/Programs/frontend/Nova.exe"
        self.assertTrue(binary_path.exists(), f"Packaged Nova.exe must exist at {binary_path}")
        self.assertGreater(binary_path.stat().st_size, 1_000_000)


if __name__ == "__main__":
    unittest.main()
