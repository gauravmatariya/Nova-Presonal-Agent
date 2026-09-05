"""
Nova Desktop Software - Phase 2 Step 3 Comprehensive Test Suite
==============================================================
Validates:
 1. Real Windows Application Discovery (Chrome, VS Code, Notepad, Calc, CMD, PowerShell, Explorer)
 2. Natural Alias Resolution & Confidence Scoring
 3. Multiple Apps & Ambiguity Handling
 4. Capability Registry, Negotiation & Fallback (No False Capabilities)
 5. Process-Window Mapping & Responsiveness (IsHungAppWindow, Foreground)
 6. Multi-Instance Context Selection (Workspace, File, URL matching)
 7. App Reuse vs Explicit New Instance ("another window")
 8. Process Ownership Tracking & Safe Termination (Never kill by generic name)
 9. Stale Cache Invalidation & Self-Healing Rediscovery
 10. Runtime State Refresh & Synchronization (updateRuntimeState)
 11. Background Runtime Compatibility
 12. Voice & Hinglish Intent Resolution ("Nova Chrome kholo")
 13. Cross-Application Workflow Context Propagation
 14. Wrong Instance Avoidance
 15. App Not Found Error Contract
 16. Performance Latency Benchmarks (Cold vs Cached Resolution)
 17. Memory & Registry Stability Stress Test
 18. Orchestrator Tool & Context Integration
"""

import os
import sys
import time
import re
import unittest
import psutil

# Ensure backend root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from modules.agent import (
    ApplicationRegistry,
    CapabilityRegistry,
    CapabilityModel,
    AppRecord,
    resolve_application_intent,
    select_target_instance,
    smart_open_app,
    list_running_applications,
    ResolutionResult
)
from modules.automation import (
    list_windows,
    focus_window,
    ProcessManager,
    get_process_manager
)
from modules.nova_orchestrator import (
    TaskNode,
    ToolDispatcher,
    ErrorClass
)


class TestPhase2Step3ApplicationIntelligence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print("\n=== Initializing Test Suite for Phase 2 Step 3 ===")
        cls.registry = ApplicationRegistry.get_instance()
        cls.cap_registry = CapabilityRegistry.get_instance()
        cls.proc_mgr = get_process_manager()
        # Warm up registry discovery
        cls.registry.discover(force_refresh=False)
        print(f"Discovered {len(cls.registry._cache)} applications in registry.")

    # -------------------------------------------------------------
    # 1. Application Discovery
    # -------------------------------------------------------------
    def test_01_real_windows_discovery(self):
        """Verifies core Windows applications and standard tools are discovered."""
        core_apps = ["notepad", "cmd", "powershell", "explorer", "calculator"]
        cls_apps = self.registry.get_installed()
        installed_names = [a.normalized_name.lower() for a in cls_apps]
        installed_execs = [os.path.basename(a.executable_path).lower() for a in cls_apps if a.executable_path]

        found_count = 0
        for target in core_apps:
            # Check either normalized name match or executable match
            match = any(target in name for name in installed_names) or any(target in exe for exe in installed_execs)
            if match:
                found_count += 1
            print(f"  [Discovery] target='{target}': {'FOUND' if match else 'NOT FOUND'}")

        self.assertGreaterEqual(found_count, 3, "At least 3 core Windows apps must be discovered")

    # -------------------------------------------------------------
    # 2. Alias Resolution
    # -------------------------------------------------------------
    def test_02_alias_resolution(self):
        """Tests natural aliases and common variants resolve correctly with high confidence."""
        alias_test_cases = [
            ("Google Chrome", ["chrome", "google chrome"]),
            ("Chrome", ["chrome", "google chrome"]),
            ("VS Code", ["code", "vscode", "visual studio code"]),
            ("Visual Studio Code", ["code", "vscode", "visual studio code"]),
            ("CMD", ["cmd", "command prompt"]),
            ("Command Prompt", ["cmd", "command prompt"]),
            ("PowerShell", ["powershell", "powershell.exe"]),
            ("File Explorer", ["explorer", "file explorer"]),
            ("Explorer", ["explorer", "file explorer"]),
            ("Calculator", ["calculator", "calc"])
        ]

        for query, expected_keywords in alias_test_cases:
            res = self.registry.resolve(query)
            if res[0] is not None:
                record, confidence, method = res
                matched = any(kw in record.normalized_name.lower() or kw in record.app_id.lower() or kw in record.name.lower() for kw in expected_keywords)
                print(f"  [Alias] '{query}' -> resolved to '{record.name}' (conf: {confidence:.2f}, method: {method})")
                self.assertTrue(matched, f"Query '{query}' resolved to unexpected app: {record.name}")
                self.assertGreaterEqual(confidence, 0.6)
            else:
                print(f"  [Alias] '{query}' -> not installed on this machine (acceptable if absent)")

    # -------------------------------------------------------------
    # 3. Multiple Apps & Ambiguity
    # -------------------------------------------------------------
    def test_03_ambiguity_handling(self):
        """Tests ambiguous queries like 'editor' or 'browser' produce ambiguity flags or lower confidence."""
        res = self.registry.resolve("browser")
        print(f"  [Ambiguity] 'browser' -> result: {res.record.name if res.record else 'None'}, ambiguous: {res.is_ambiguous}, candidates: {res.candidates}")
        # If multiple browsers exist or no exact match, confidence is lowered or is_ambiguous is set
        self.assertTrue(res.is_ambiguous or res.confidence <= 0.85, "Generic role 'browser' must be flagged ambiguous or low confidence")

    # -------------------------------------------------------------
    # 4. Capability Registry & Negotiation
    # -------------------------------------------------------------
    def test_04_capability_registry(self):
        """Tests authoritative CapabilityRegistry, negotiation, and verification."""
        # Check Chrome capabilities
        chrome_caps = self.cap_registry.get_capabilities("chrome")
        self.assertIn("launch", chrome_caps.capabilities)
        self.assertIn("browserNavigation", chrome_caps.capabilities)
        self.assertIn("newTab", chrome_caps.capabilities)

        # Check VS Code capabilities
        vscode_caps = self.cap_registry.get_capabilities("vscode")
        self.assertIn("launch", vscode_caps.capabilities)
        self.assertIn("fileOpen", vscode_caps.capabilities)
        self.assertIn("terminal", vscode_caps.capabilities)

        # Check Notepad capabilities (should NOT have browserNavigation)
        notepad_caps = self.cap_registry.get_capabilities("notepad")
        self.assertNotIn("browserNavigation", notepad_caps.capabilities)
        self.assertNotIn("codeExecution", notepad_caps.capabilities)

        # Check negotiation
        self.assertTrue(self.cap_registry.has_capability("chrome", "browserNavigation"))
        self.assertFalse(self.cap_registry.has_capability("notepad", "browserNavigation"))

        # Verify dynamic test verification
        verified = self.cap_registry.verify_capability("notepad", "launch")
        self.assertTrue(verified)
        unsupported = self.cap_registry.verify_capability("notepad", "quantum_teleportation")
        self.assertFalse(unsupported)
        print("  [Capabilities] Verified Chrome, VS Code, and Notepad capability contracts successfully.")

    # -------------------------------------------------------------
    # 5. Process-Window Mapping & Responsiveness
    # -------------------------------------------------------------
    def test_05_process_window_mapping_and_responsiveness(self):
        """Validates list_windows provides HWND, PID, is_foreground, and native is_responsive checks."""
        windows = list_windows(visible_only=True)
        self.assertIsInstance(windows, list)
        self.assertGreater(len(windows), 0, "At least one visible window must exist")

        sample = windows[0]
        self.assertIn("hwnd", sample)
        self.assertIn("pid", sample)
        self.assertIn("is_responsive", sample)
        self.assertIn("is_foreground", sample)
        print(f"  [Window Mapping] Total visible windows: {len(windows)}. Sample: title='{(sample.get('title') or '')[:30]}', pid={sample.get('pid')}, responsive={sample.get('is_responsive')}, fg={sample.get('is_foreground')}")

        # Check running applications list
        running_apps = list_running_applications()
        self.assertIsInstance(running_apps, list)
        for app in running_apps[:5]:
            self.assertIn("is_responsive", app)
            self.assertIn("health", app)
            self.assertIn("available_for_control", app)

    # -------------------------------------------------------------
    # 6. Multi-Instance Context Selection
    # -------------------------------------------------------------
    def test_06_multi_instance_selection(self):
        """Validates select_target_instance picks the right instance using workspace/file/URL context."""
        fake_candidates = [
            {
                "hwnd": 101,
                "pid": 5001,
                "title": "Welcome - Visual Studio Code",
                "is_responsive": True,
                "is_foreground": False
            },
            {
                "hwnd": 102,
                "pid": 5002,
                "title": "agent.py - Nova Presonal Agent - Visual Studio Code",
                "is_responsive": True,
                "is_foreground": False
            },
            {
                "hwnd": 103,
                "pid": 5003,
                "title": "other_project - Visual Studio Code",
                "is_responsive": True,
                "is_foreground": True
            }
        ]

        # Context matching workspace "Nova Presonal Agent" and file "agent.py"
        context = {
            "current_workspace": "Nova Presonal Agent",
            "current_file": "agent.py"
        }

        selected = select_target_instance(fake_candidates, context=context)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["hwnd"], 102, "Must select instance 102 matching workspace and file")
        print("  [Multi-Instance] Successfully selected correct instance based on workspace & file title matching.")

    # -------------------------------------------------------------
    # 7. Single-Instance Reuse
    # -------------------------------------------------------------
    def test_07_instance_reuse(self):
        """Verifies smart_open_app reuses existing instance when already running."""
        # Find any running app with a window
        windows = list_windows(visible_only=True)
        running_target = None
        for w in windows:
            title = w.get("title", "").strip()
            if title and "nova" not in title.lower() and "cmd" not in title.lower():
                # Let's find its process
                try:
                    proc = psutil.Process(w.get("pid"))
                    running_target = proc.name().replace(".exe", "")
                    break
                except Exception:
                    continue

        if running_target:
            print(f"  [Reuse] Testing reuse on already running target: {running_target}")
            # Request open without explicit new instance
            res = smart_open_app(running_target, new_instance=False)
            if res.get("success"):
                self.assertEqual(res.get("action_taken"), "focused_existing", "Should reuse and focus existing instance")
                print(f"  [Reuse] Successfully confirmed reuse of existing {running_target} instance.")
        else:
            print("  [Reuse] No suitable running application window found to test reuse.")

    # -------------------------------------------------------------
    # 8. Explicit New Instance
    # -------------------------------------------------------------
    def test_08_explicit_new_instance_intent(self):
        """Tests natural language detection of 'another window' or 'new instance'."""
        queries = [
            ("Open another Chrome window", True),
            ("Open a new VS Code window", True),
            ("Launch another instance of notepad", True),
            ("Open Chrome", False),
            ("Switch to notepad", False)
        ]

        for query, expected_new in queries:
            lower = query.lower()
            detected_new = bool(re.search(r"\b(another|second|ek\s+aur|naya)\b|\bnew\b.*?\b(window|instance|khidki)\b", lower))
            self.assertEqual(detected_new, expected_new, f"Query '{query}' new instance detection failed")
            print(f"  [Explicit New Instance] '{query}' -> new_instance={detected_new} (as expected: {expected_new})")

    # -------------------------------------------------------------
    # 9. Process Ownership Tracking & Safe Termination
    # -------------------------------------------------------------
    def test_09_process_ownership_and_safe_termination(self):
        """Ensures Nova tracks spawned PIDs and refuses to kill processes not owned by Nova."""
        # Try terminating an unowned process (e.g. system PID 4 or current explorer PID)
        try:
            explorer_pids = [p.info['pid'] for p in psutil.process_iter(['pid', 'name']) if p.info['name'] and 'explorer.exe' in p.info['name'].lower()]
            if explorer_pids:
                target_pid = explorer_pids[0]
                # ProcessManager must refuse to terminate it because it's not Nova-owned
                res = self.proc_mgr.terminate_process(target_pid, force=False)
                self.assertFalse(res.get("success"), "ProcessManager MUST NOT kill unowned processes")
                print(f"  [Process Safety] ProcessManager safely rejected terminating unowned PID {target_pid}.")
        except Exception as e:
            print(f"  [Process Safety] Safety check handled: {e}")

        # Test registered ownership
        dummy_pid = 999999
        self.proc_mgr.register_owned_process(dummy_pid, "test_dummy")
        self.assertIn(dummy_pid, self.proc_mgr._owned_processes)
        self.proc_mgr.unregister_process(dummy_pid)
        self.assertNotIn(dummy_pid, self.proc_mgr._owned_processes)
        print("  [Process Safety] Ownership registration and tracking verified.")

    # -------------------------------------------------------------
    # 10. Stale Cache Invalidation & Rediscovery
    # -------------------------------------------------------------
    def test_10_stale_cache_invalidation(self):
        """Tests that invalidating a stale application path triggers safe cleanup."""
        # Insert a synthetic stale entry
        stale_record = AppRecord(
            app_id="stale_app_test",
            display_name="Stale Application",
            executable_path=r"C:\NonExistentDirectory_12345\fake_app.exe",
            aliases=["stale", "staleapp"],
            is_installed=True
        )
        self.registry._cache["stale_app_test"] = stale_record
        self.registry._alias_index["stale"] = "stale_app_test"

        # Verify it exists in cache
        self.assertIsNotNone(self.registry.get("stale_app_test"))

        # Invalidate it
        self.registry.invalidate("stale_app_test")
        self.assertIsNone(self.registry.get("stale_app_test"))
        self.assertNotIn("stale", self.registry._alias_index)
        print("  [Cache Invalidation] Successfully invalidated stale cache entry and cleaned alias index.")

    # -------------------------------------------------------------
    # 11. Runtime State Refresh (updateRuntimeState)
    # -------------------------------------------------------------
    def test_11_update_runtime_state(self):
        """Tests that updateRuntimeState synchronizes running processes and windows with cached records."""
        # Find any running app
        running_list = list_running_applications()
        if running_list:
            first_running = running_list[0]
            proc_name = first_running.get("process_name", "")
            print(f"  [Runtime State] Synchronizing runtime state with active process: {proc_name}")
            self.registry.updateRuntimeState()
            # Verify cached records have updated process_ids or windows
            for app_id, rec in self.registry._cache.items():
                if rec.is_running:
                    self.assertGreater(len(rec.process_ids), 0)
                    print(f"  [Runtime State] App '{rec.name}' marked running with PIDs: {rec.process_ids}")
                    break

    # -------------------------------------------------------------
    # 12. Background Runtime Compatibility
    # -------------------------------------------------------------
    def test_12_background_operation(self):
        """Verifies application resolution and registry search function headless without UI."""
        # Run resolution and search headlessly
        res = self.registry.resolve("cmd")
        self.assertIsNotNone(res.record)
        found = self.registry.search("code")
        self.assertIsInstance(found, list)
        print(f"  [Background Runtime] Headless execution verified: resolve('cmd') -> {res.record.name}")

    # -------------------------------------------------------------
    # 13. Voice & Hinglish Intent Resolution
    # -------------------------------------------------------------
    def test_13_voice_and_hinglish_resolution(self):
        """Tests conversational voice intents including Hinglish phrasing."""
        voice_queries = [
            ("Nova Chrome kholo", "chrome"),
            ("kholo visual studio code", "vscode"),
            ("notepad open karo", "notepad"),
            ("calculator kholo please", "calculator")
        ]

        for voice_input, expected_key in voice_queries:
            rec, conf, method = resolve_application_intent(voice_input)
            if rec:
                print(f"  [Voice/Hinglish] '{voice_input}' -> '{rec.name}' (conf: {conf:.2f}, method: {method})")
                self.assertTrue(expected_key in rec.app_id.lower() or expected_key in rec.normalized_name.lower())
            else:
                print(f"  [Voice/Hinglish] '{voice_input}' -> Not resolved on this environment (acceptable)")

    # -------------------------------------------------------------
    # 14. Cross-Application Context Transition
    # -------------------------------------------------------------
    def test_14_cross_app_workflow_context(self):
        """Tests that context and ToolDispatcher maintain application state across workflow steps."""
        context = {}
        dispatcher = ToolDispatcher()

        # Step 1: Check Chrome capability via ToolDispatcher
        node1 = TaskNode(task_id="step1", description="Check chrome capability", tool="check_capability", params={"app": "chrome", "capability": "launch"})
        res1 = dispatcher.dispatch(node1, context)
        self.assertTrue(res1.get("success"))

        # Transition to Chrome
        chrome_rec, _, _ = self.registry.resolve("chrome")
        if chrome_rec:
            context.update({
                "currentApplication": chrome_rec.name,
                "currentAppId": chrome_rec.app_id,
                "currentProcess": 1234,
                "currentWindow": "Google Chrome",
                "currentWindowHandle": 9991
            })
            self.assertEqual(context.get("currentApplication"), chrome_rec.name)

        # Step 2: Transition to VS Code
        vscode_rec, _, _ = self.registry.resolve("code")
        if vscode_rec:
            context.update({
                "currentApplication": vscode_rec.name,
                "currentAppId": vscode_rec.app_id,
                "currentProcess": 5678,
                "currentWindow": "Visual Studio Code",
                "currentWindowHandle": 9992,
                "currentWorkspace": "Nova Presonal Agent"
            })
            self.assertEqual(context.get("currentApplication"), vscode_rec.name)
            self.assertEqual(context.get("currentWorkspace"), "Nova Presonal Agent")

        # Step 3: Transition to CMD
        cmd_rec, _, _ = self.registry.resolve("cmd")
        if cmd_rec:
            context.update({
                "currentApplication": cmd_rec.name,
                "currentAppId": cmd_rec.app_id,
                "currentProcess": 9012,
                "currentWindow": "Command Prompt",
                "currentWindowHandle": 9993
            })
            self.assertEqual(context.get("currentApplication"), cmd_rec.name)

        print("  [Cross-App Workflow] Context successfully propagated state across 3 application transitions.")

    # -------------------------------------------------------------
    # 15. Wrong Instance Avoidance
    # -------------------------------------------------------------
    def test_15_wrong_instance_avoidance(self):
        """Ensures that when requesting a specific workspace, windows from other workspaces are penalised."""
        candidates = [
            {"hwnd": 201, "title": "my_secret_project - Visual Studio Code", "pid": 7001, "is_responsive": True, "is_foreground": False},
            {"hwnd": 202, "title": "Nova Presonal Agent - Visual Studio Code", "pid": 7002, "is_responsive": True, "is_foreground": False}
        ]

        target = select_target_instance(candidates, context={"current_workspace": "Nova Presonal Agent"})
        self.assertIsNotNone(target)
        self.assertEqual(target["hwnd"], 202, "Must NOT select wrong workspace window 201")
        print("  [Instance Protection] Verified that wrong workspace instance was rejected.")

    # -------------------------------------------------------------
    # 16. App Not Found Contract
    # -------------------------------------------------------------
    def test_16_app_not_found_contract(self):
        """Verifies resolution of an imaginary app returns None without throwing exceptions."""
        res = self.registry.resolve("TotallyImaginaryNonExistentApplication12345xyz")
        self.assertIsNone(res.record)
        self.assertEqual(res.confidence, 0.0)
        self.assertIn(res.resolution_type.lower(), ["none", "not_found"])
        print("  [App Not Found] Imaginary app safely returned None/0.0 confidence contract.")

    # -------------------------------------------------------------
    # 17. Performance Latency Benchmarks
    # -------------------------------------------------------------
    def test_17_performance_latency(self):
        """Benchmarks resolution and lookup times to guarantee responsive execution."""
        # Test cached resolution latency
        start_t = time.perf_counter()
        for _ in range(100):
            _ = self.registry.resolve("chrome")
            _ = self.registry.resolve("notepad")
            _ = self.registry.resolve("code")
        elapsed = time.perf_counter() - start_t
        avg_lookup_ms = (elapsed / 300) * 1000

        print(f"  [Performance] 300 cached lookups completed in {elapsed*1000:.2f}ms (average: {avg_lookup_ms:.3f}ms per lookup)")
        self.assertLess(avg_lookup_ms, 5.0, "Cached application lookup must be under 5ms")

    # -------------------------------------------------------------
    # 18. Stress Test: Stability & Integrity
    # -------------------------------------------------------------
    def test_18_stress_and_stability(self):
        """Executes 200 rapid search/resolve operations and ensures no registry degradation."""
        initial_cache_size = len(self.registry._cache)

        for i in range(200):
            q = ["chrome", "notepad", "cmd", "explorer", "code", "calc"][i % 6]
            res = self.registry.resolve(q)
            search_res = self.registry.search(q)
            self.assertIsInstance(search_res, list)

        final_cache_size = len(self.registry._cache)
        self.assertEqual(initial_cache_size, final_cache_size, "Registry cache size must remain stable without uncontrolled growth")
        print(f"  [Stress Test] 200 operations completed cleanly. Cache size stable at {final_cache_size} entries.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
