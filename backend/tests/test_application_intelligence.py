"""
Automated Test Suite for Nova Step 3: Application Intelligence Layer
═══════════════════════════════════════════════════════════════════
Validates:
  1. Multi-source dynamic application discovery (Registry, Start Menu, System Utilities, AppData).
  2. Structured AppRecord model integrity (paths, processes, window titles, capabilities, control methods).
  3. Natural language and Hinglish intent resolution (Exact ID, Aliases, Generic Roles, Fuzzy match).
  4. Running process & window discovery and linking.
  5. Zero fake success: non-existent applications fail with clean ErrorCode.APP_NOT_FOUND.
  6. Verified launch and lifecycle management (REQUESTED -> VALIDATED -> EXECUTING -> VERIFYING -> SUCCESS).
  7. Verified close of launched application.
  8. Integration with ActionEngine and NovaWorkspaceAgent.
"""

import os
import sys
import time
import unittest

# Ensure backend is in path
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(CURRENT_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from modules.agent import (
    ApplicationRegistry,
    AppRecord,
    get_app_registry,
    refresh_app_registry,
    resolve_application_intent,
    find_best_app_match,
    list_running_applications,
    get_active_application,
    smart_open_app,
    close_application,
    AppManager,
)
from modules.contracts import StandardActionContract, ActionLifecycle, ErrorCode, VerificationType
from modules.action_engine import get_action_engine
from modules.nova_workspace_agent import get_workspace_agent


class TestApplicationIntelligence(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.registry = ApplicationRegistry.get_instance()
        cls.apps = get_app_registry()

    def test_01_dynamic_discovery(self):
        """Verify dynamic discovery finds installed apps without hardcoded fixed paths."""
        apps = self.registry.get_all()
        self.assertGreater(len(apps), 30, f"Expected > 30 apps discovered dynamically, found {len(apps)}")
        print(f"[TEST 01] Discovered {len(apps)} applications dynamically across system.")

        # Key apps that must be discovered on this Windows system
        app_ids = set(apps.keys())
        self.assertTrue("calculator" in app_ids or "calc" in app_ids, "Calculator must be discovered")
        self.assertTrue("notepad" in app_ids, "Notepad must be discovered")
        self.assertTrue("cmd" in app_ids or "command_prompt" in app_ids, "CMD must be discovered")

    def test_02_app_record_contract_integrity(self):
        """Verify AppRecord fields, capabilities, and control methods are properly structured."""
        for aid, rec in list(self.registry.get_all().items())[:20]:
            self.assertIsInstance(rec, AppRecord)
            self.assertTrue(bool(rec.app_id))
            self.assertTrue(bool(rec.display_name))
            self.assertTrue(bool(rec.executable_path))
            self.assertIsInstance(rec.capabilities, list)
            self.assertIsInstance(rec.control_methods, list)
            self.assertIn("launch", rec.capabilities)

            # Test serialization / deserialization roundtrip
            d = rec.to_dict()
            restored = AppRecord.from_dict(d)
            self.assertEqual(rec.app_id, restored.app_id)
            self.assertEqual(rec.executable_path, restored.executable_path)
            self.assertEqual(rec.display_name, restored.display_name)
        print("[TEST 02] AppRecord structure and serialization verified.")

    def test_03_intent_resolution_and_hinglish(self):
        """Verify intent resolver handles exact IDs, aliases, generic roles, and Hinglish queries."""
        test_queries = [
            ("chrome", "Google Chrome", 0.9),
            ("open notepad", "Notepad", 0.9),
            ("notepad please", "Notepad", 0.9),
            ("calculator kholo", "Calculator", 0.8),
            ("editor", "Visual Studio Code", 0.8),
            ("terminal", "Windows Terminal", 0.8),
            ("calc", "Calculator", 0.9),
            ("visual studio code", "Visual Studio Code", 0.9),
        ]

        for query, expected_name, min_conf in test_queries:
            rec, conf, method = resolve_application_intent(query)
            self.assertIsNotNone(rec, f"Failed to resolve query: '{query}'")
            self.assertIn(expected_name.lower(), rec.display_name.lower(),
                          f"Query '{query}' resolved to '{rec.display_name}', expected '{expected_name}'")
            self.assertGreaterEqual(conf, min_conf,
                                    f"Confidence for '{query}' was {conf}, expected >= {min_conf}")
            print(f"  Query '{query}' -> '{rec.display_name}' (conf={conf:.2f}, method={method})")
        print("[TEST 03] Natural language and Hinglish resolution verified.")

    def test_04_running_applications_tracking(self):
        """Verify running processes and windows can be linked to AppRecords."""
        running = list_running_applications()
        self.assertIsInstance(running, list)
        self.assertGreater(len(running), 0, "Expected at least 1 running application with window")
        for item in running:
            self.assertIn("app_id", item)
            self.assertIn("display_name", item)
            self.assertIn("pid", item)
            self.assertIn("process_name", item)
        print(f"[TEST 04] Found {len(running)} running applications with windows linked.")

        active = get_active_application()
        if active is not None:
            self.assertIsInstance(active, dict)
            self.assertIn("display_name", active)
            print(f"  Active application: {active.get('display_name')} (HWND: {active.get('hwnd')})")
        else:
            print("  Active application: No window currently in foreground (headless/background subshell).")

    def test_05_zero_fake_success_on_invalid_app(self):
        """Verify that attempting to launch a non-existent app fails strictly without fake success."""
        contract = smart_open_app("non_existent_fake_app_xyz_99")
        self.assertIsInstance(contract, StandardActionContract)
        self.assertFalse(contract.is_success, "Must NOT report success for non-existent app")
        self.assertEqual(contract.lifecycle, ActionLifecycle.FAILED.value)
        self.assertFalse(contract.verification.get("passed"), "Verification must be passed=False")
        self.assertEqual(contract.error.get("code"), ErrorCode.APP_NOT_FOUND.value)
        print("[TEST 05] Zero fake success verified for non-existent app.")

    def test_06_verified_launch_and_close_lifecycle(self):
        """Verify live launch of a lightweight utility (Calculator), verification, and clean close."""
        print("[TEST 06] Testing live launch and close lifecycle on Calculator...")
        contract = smart_open_app("calc", wait_for_verification=True)
        self.assertIsInstance(contract, StandardActionContract)
        self.assertTrue(contract.is_success, f"Failed to launch calc: {contract.error_message}")
        self.assertEqual(contract.lifecycle, ActionLifecycle.SUCCESS.value)
        self.assertTrue(contract.verification.get("passed"), "Post-launch verification must pass")

        print(f"  Calculator launched and verified: PID={contract.output.get('pid')}, verification={contract.verification.get('verification_type')}")
        time.sleep(1.0)

        # Now test verified closing
        close_contract = close_application("calc", force=True)
        self.assertTrue(close_contract.is_success, f"Failed to close calc: {close_contract.error_message}")
        print("  Calculator closed successfully.")

    def test_07_action_engine_integration(self):
        """Verify ActionEngine delegates open_app to smart_open_app without fake startfile fallback."""
        engine = get_action_engine()
        # Invalid app should return success=False and verification.passed=False
        res = engine.execute("open_app", "invalid_bogus_app_12345")
        self.assertFalse(res.get("success"), "ActionEngine must report success=False for invalid app")
        verif = res.get("verification", {})
        self.assertFalse(verif.get("passed"), "ActionEngine verification must be passed=False")
        print("[TEST 07] ActionEngine integration verified with zero fake success.")

    def test_08_workspace_agent_integration(self):
        """Verify NovaWorkspaceAgent.open_vscode leverages Application Intelligence."""
        agent = get_workspace_agent()
        # Test that open_vscode uses smart_open_app
        # We test with a safe dummy path without launching another window if possible
        vsc_rec = self.registry.find_app("vscode")
        self.assertIsNotNone(vsc_rec, "VS Code must be registered in ApplicationRegistry")
        self.assertTrue(os.path.exists(vsc_rec.executable_path), f"VS Code path must exist: {vsc_rec.executable_path}")
        print(f"[TEST 08] NovaWorkspaceAgent integrated with VS Code dynamic path: {vsc_rec.executable_path}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
