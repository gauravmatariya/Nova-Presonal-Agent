"""
Test Suite: Fast Intent Routing — _try_fast_path()
===================================================
Covers all 10 required scenarios from the NOVA performance upgrade task.

1.  Instant Wake Activation   – fast path returns in < 50ms
2.  Direct YouTube Execution  – "YouTube kholo" → os_task / open_website
3.  Simple App Opening        – "Calculator kholo" → os_task / open_app
4.  Complex Task Routing      – complex commands → fall-through (None)
5.  Negated Command           – "Don't open YouTube" → fall-through (None)
6.  Discussion Not Execution  – "YouTube kya hai?" → fall-through (None)
7.  Repeated Wake Word        – same command twice → same deterministic result
8.  UI Responsiveness         – (requires live Electron; marked skip)
9.  Consecutive Fast Commands – 5 different commands in sequence, all correct
10. Existing Functionality    – search, multi-step, system control unchanged
"""

import sys
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

# ── Setup ──────────────────────────────────────────────────────────
backend_dir = Path(__file__).parent
os.chdir(backend_dir)
sys.path.insert(0, str(backend_dir))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from dotenv import load_dotenv
    load_dotenv(backend_dir / ".env", override=True)
except Exception:
    pass

from modules.nova_router import NovaRouter

# ── Helpers ────────────────────────────────────────────────────────

def _make_router():
    """Create a NovaRouter with mocked OS controller to avoid real app/browser launches."""
    r = NovaRouter()
    mock_ctrl = MagicMock()
    mock_ctrl.open_website.return_value = {"success": True, "method": "mock", "url": "mock"}
    mock_ctrl.open_app.return_value = {"success": True, "app": "mock", "message": "ok"}
    r._ctrl = mock_ctrl
    return r


class TestFastIntentRouting(unittest.TestCase):
    """Core fast-path routing tests."""

    @classmethod
    def setUpClass(cls):
        cls.router = _make_router()
        cls.sid = "test_fast_path"

    # ──────────────────────────────────────────────────────────────
    # TEST 1: Instant Wake Activation — speed check
    # ──────────────────────────────────────────────────────────────
    def test_01_fast_path_speed(self):
        """_try_fast_path for 'YouTube kholo' should complete in < 50ms."""
        t0 = time.monotonic()
        result = self.router._try_fast_path("YouTube kholo", self.sid)
        elapsed_ms = (time.monotonic() - t0) * 1000
        self.assertIsNotNone(result, "Fast path should match 'YouTube kholo'")
        self.assertLess(elapsed_ms, 50, f"Fast path took {elapsed_ms:.1f}ms (target < 50ms)")
        print(f"  [PERF] _try_fast_path('YouTube kholo') = {elapsed_ms:.2f}ms")

    # ──────────────────────────────────────────────────────────────
    # TEST 2: Direct YouTube Execution
    # ──────────────────────────────────────────────────────────────
    def test_02_youtube_kholo(self):
        """'YouTube kholo' → intent=os_task, action=open_website."""
        result = self.router._try_fast_path("YouTube kholo", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["intent"], "os_task")
        self.assertEqual(result["action"], "open_website")
        self.assertIn("youtube", result.get("target", "").lower())

    def test_02b_open_youtube(self):
        """'Open YouTube' (English) → same result."""
        result = self.router._try_fast_path("Open YouTube", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["intent"], "os_task")
        self.assertEqual(result["action"], "open_website")

    def test_02c_youtube_open_karo(self):
        """'YouTube open karo' → same result."""
        result = self.router._try_fast_path("YouTube open karo", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["intent"], "os_task")
        self.assertEqual(result["action"], "open_website")

    def test_02d_launch_youtube(self):
        """'Launch YouTube' → same result."""
        result = self.router._try_fast_path("Launch YouTube", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["intent"], "os_task")
        self.assertEqual(result["action"], "open_website")

    # ──────────────────────────────────────────────────────────────
    # TEST 3: Simple App Opening
    # ──────────────────────────────────────────────────────────────
    def test_03_calculator_kholo(self):
        """'Calculator kholo' → intent=os_task, action=open_app."""
        result = self.router._try_fast_path("Calculator kholo", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["intent"], "os_task")
        self.assertEqual(result["action"], "open_app")

    def test_03b_open_notepad(self):
        """'Open Notepad' → intent=os_task, action=open_app."""
        result = self.router._try_fast_path("Open Notepad", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["intent"], "os_task")
        self.assertEqual(result["action"], "open_app")

    def test_03c_notepad_open_karo(self):
        """'Notepad open karo' → intent=os_task, action=open_app."""
        result = self.router._try_fast_path("Notepad open karo", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["intent"], "os_task")
        self.assertEqual(result["action"], "open_app")

    # ──────────────────────────────────────────────────────────────
    # TEST 4: Complex Task → fall-through (None)
    # ──────────────────────────────────────────────────────────────
    def test_04_complex_task_fallthrough(self):
        """Complex build request must NOT match fast path."""
        commands = [
            "Build a responsive e-commerce website with authentication",
            "Desktop par CD folder banao, usko VS Code me kholo aur Python calculator banao",
            "Ek full website banao with dark theme aur login system",
        ]
        for cmd in commands:
            result = self.router._try_fast_path(cmd, self.sid)
            self.assertIsNone(result, f"Complex command should fall through: '{cmd[:50]}'")

    # ──────────────────────────────────────────────────────────────
    # TEST 5: Negated Command → fall-through
    # ──────────────────────────────────────────────────────────────
    def test_05_negated_command(self):
        """Negated commands must NOT trigger fast path execution."""
        commands = [
            "Don't open YouTube",
            "YouTube mat kholo",
            "YouTube nahi kholna",
            "Do not open YouTube",
            "YouTube band karo",
            "Delete the project",
        ]
        for cmd in commands:
            result = self.router._try_fast_path(cmd, self.sid)
            self.assertIsNone(result, f"Negated command should fall through: '{cmd}'")

    # ──────────────────────────────────────────────────────────────
    # TEST 6: Discussion / Question → fall-through
    # ──────────────────────────────────────────────────────────────
    def test_06_discussion_not_execution(self):
        """Questions/discussions about a site must NOT open the site."""
        commands = [
            "How does YouTube work?",
            "YouTube kya hai?",
            "Can you explain how YouTube works?",
            "What is YouTube used for?",
            "Tell me about YouTube",
        ]
        for cmd in commands:
            result = self.router._try_fast_path(cmd, self.sid)
            self.assertIsNone(result, f"Discussion command should fall through: '{cmd}'")

    # ──────────────────────────────────────────────────────────────
    # TEST 7: Repeated Wake Word — idempotency
    # ──────────────────────────────────────────────────────────────
    def test_07_repeated_same_command(self):
        """Same command called twice should produce identical intent/action."""
        r1 = self.router._try_fast_path("YouTube kholo", self.sid)
        r2 = self.router._try_fast_path("YouTube kholo", self.sid)
        self.assertIsNotNone(r1)
        self.assertIsNotNone(r2)
        self.assertEqual(r1["intent"], r2["intent"])
        self.assertEqual(r1["action"], r2["action"])
        self.assertEqual(r1["target"], r2["target"])

    # ──────────────────────────────────────────────────────────────
    # TEST 8: UI Responsiveness during LLM work — skip (requires Electron)
    # ──────────────────────────────────────────────────────────────
    @unittest.skip("Requires live Electron environment — manual test only")
    def test_08_ui_responsiveness(self):
        """UI must remain responsive while LLM backend is processing."""
        pass

    # ──────────────────────────────────────────────────────────────
    # TEST 9: Consecutive Fast Commands — all produce correct results
    # ──────────────────────────────────────────────────────────────
    def test_09_consecutive_fast_commands(self):
        """Five different fast commands in sequence, each correct."""
        expectations = [
            ("YouTube kholo",       "open_website"),
            ("Open Google",         "open_website"),
            ("Instagram open karo", "open_website"),
            ("Calculator kholo",    "open_app"),
            ("Open Notepad",        "open_app"),
        ]
        for cmd, expected_action in expectations:
            result = self.router._try_fast_path(cmd, self.sid)
            self.assertIsNotNone(result, f"Should match fast path: '{cmd}'")
            self.assertEqual(result["action"], expected_action,
                             f"'{cmd}' → expected action '{expected_action}', got '{result['action']}'")

    # ──────────────────────────────────────────────────────────────
    # TEST 10: Existing Functionality — guards don't swallow other intents
    # ──────────────────────────────────────────────────────────────
    def test_10_search_on_platform_falls_through(self):
        """Search-on-platform commands must NOT match fast path."""
        commands = [
            "YouTube par Jethalal search karo",
            "Google pe restaurants search karo",
        ]
        for cmd in commands:
            result = self.router._try_fast_path(cmd, self.sid)
            self.assertIsNone(result, f"Search command should fall through: '{cmd}'")

    def test_10b_creation_intent_falls_through(self):
        """Creation/build commands must NOT match fast path."""
        commands = [
            "YouTube jaisa app banao",
            "Google jaisi website create karo",
        ]
        for cmd in commands:
            result = self.router._try_fast_path(cmd, self.sid)
            self.assertIsNone(result, f"Creation command should fall through: '{cmd}'")

    def test_10c_long_command_falls_through(self):
        """Commands with > 8 words must NOT match fast path."""
        long_cmd = "please open youtube and then search for funny cat videos"
        result = self.router._try_fast_path(long_cmd, self.sid)
        self.assertIsNone(result, "Long command (>8 words) should fall through")


class TestFastPathSiteVariations(unittest.TestCase):
    """Test that common Hindi/English/Hinglish variations work."""

    @classmethod
    def setUpClass(cls):
        cls.router = _make_router()
        cls.sid = "test_variations"

    def test_google_kholo(self):
        result = self.router._try_fast_path("Google kholo", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["action"], "open_website")

    def test_twitter_kholo(self):
        result = self.router._try_fast_path("Twitter kholo", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["action"], "open_website")

    def test_github_open_karo(self):
        result = self.router._try_fast_path("GitHub open karo", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["action"], "open_website")

    def test_just_youtube(self):
        """Short utterance with no verb: 'YouTube' (≤ 4 words) → open_website."""
        result = self.router._try_fast_path("YouTube", self.sid)
        self.assertIsNotNone(result)
        self.assertEqual(result["action"], "open_website")


class TestFastPathPerformanceBatch(unittest.TestCase):
    """Batch performance test: 20 commands under 200ms total."""

    @classmethod
    def setUpClass(cls):
        cls.router = _make_router()

    def test_batch_performance(self):
        """20 fast-path calls should complete in < 200ms total."""
        commands = [
            "YouTube kholo", "Open Google", "Instagram open karo",
            "Calculator kholo", "Open Notepad", "Twitter kholo",
            "GitHub open karo", "Facebook kholo", "Open Chrome",
            "LinkedIn kholo",
            # These should fall through (None), but must be fast too:
            "Don't open YouTube", "YouTube kya hai?",
            "YouTube par video search karo", "YouTube jaisa app banao",
            "Build a website with dark theme and login",
            "Open YouTube", "Launch YouTube", "Notepad open karo",
            "Open Calculator", "Google kholo",
        ]
        t0 = time.monotonic()
        for cmd in commands:
            self.router._try_fast_path(cmd, "perf_test")
        elapsed_ms = (time.monotonic() - t0) * 1000
        print(f"\n  [PERF] 20 fast-path calls = {elapsed_ms:.2f}ms ({elapsed_ms/20:.2f}ms/call)")
        self.assertLess(elapsed_ms, 200, f"Batch took {elapsed_ms:.1f}ms (target < 200ms)")


if __name__ == "__main__":
    print("=" * 65)
    print("  NOVA Fast Intent Routing — Test Suite")
    print("=" * 65)
    unittest.main(verbosity=2)

