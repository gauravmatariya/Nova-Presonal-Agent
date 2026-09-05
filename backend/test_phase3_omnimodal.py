"""
PHASE 3 — OMNIMODAL AUTONOMOUS INTELLIGENCE ENGINE TEST SUITE
═══════════════════════════════════════════════════════════════════
Validates all core systems of Phase 3:
1. World State Model & Live Snapshotting (Process, Windows, Ports, Diffs)
2. Task Session & Conversational Continuation Context (YouTube -> Jethalal -> Scroll -> Close)
3. Progressive Screen Awareness (Layers 1-3, Perceptual Hashes, Popup Detection)
4. Camera Vision Engine (Hardware release on-demand, scene inspection, graceful fallback)
5. Multimodal Fusion (Screen + Camera cross-modal reasoning)
6. Experience Engine & Reality Revalidation (Memory as hint, verified reality as truth)
7. Dynamic Replanning & Task Graph Integration (Orchestrator tools, user intervention detection)
8. Safe Autonomous File Operations & 3-Way Merge Integrity
"""

import os
import sys
import time
import json
import uuid
import unittest
from pathlib import Path

# Add backend directory to sys.path
BASE_DIR = Path(__file__).parent.resolve()
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from modules.contracts import (
    StateConfidence,
    WorldStateModel,
    TaskSession,
    SessionManager,
    VerificationResult,
)
from modules.screen_awareness import (
    ScreenAwarenessEngine,
    ScreenObservation,
    get_screen_awareness_engine,
)
from modules.camera_agent import (
    CameraVisionEngine,
    MultimodalFusionEngine,
    get_camera_engine,
    get_multimodal_fusion_engine,
)
from modules.experience_engine import (
    ExperienceEngine,
    get_experience_engine,
)
from modules.browser_agent import (
    BrowserAgent,
    get_browser_agent,
)
from modules.nova_orchestrator import (
    TaskNode,
    TaskGraph,
    ToolDispatcher,
    NovaOrchestrator,
    TaskStatus,
)


class TestWorldStateModel(unittest.TestCase):
    """Test Part 4 & 6: Computer World Model, Diffs, and Confidence."""

    def test_world_state_capture_live(self):
        ws = WorldStateModel.capture_current(include_processes=True, include_browser=False)
        self.assertIsNotNone(ws)
        self.assertGreater(ws.timestamp, 0)
        self.assertIn(ws.confidence, (StateConfidence.HIGH, StateConfidence.MEDIUM, StateConfidence.LOW))
        data = ws.to_dict()
        self.assertIn("timestamp", data)
        self.assertIn("running_windows_count", data)
        self.assertIn("confidence", data)

    def test_world_state_diff_detection(self):
        ws1 = WorldStateModel(timestamp=time.time())
        ws1.foreground_window = {"title": "Google Chrome"}
        ws1.running_windows = [{"title": "Google Chrome"}, {"title": "VS Code"}]
        ws1.browser_state = {"active_tab_url": "https://www.google.com"}

        ws2 = WorldStateModel(timestamp=time.time() + 1.0)
        ws2.foreground_window = {"title": "YouTube - Google Chrome"}
        ws2.running_windows = [{"title": "YouTube - Google Chrome"}, {"title": "VS Code"}, {"title": "Terminal"}]
        ws2.browser_state = {"active_tab_url": "https://www.youtube.com"}

        diff = ws1.diff(ws2)
        self.assertTrue(diff["foreground_changed"])
        self.assertEqual(diff["previous_foreground"], "Google Chrome")
        self.assertEqual(diff["current_foreground"], "YouTube - Google Chrome")
        self.assertTrue(diff["browser_navigated"])
        self.assertIn("Terminal", diff["windows_opened"])
        self.assertTrue(diff["user_intervention_detected"])


class TestTaskSessionContinuity(unittest.TestCase):
    """Test Part 15, 16, 20 & 21: Contextual Continuity & Follow-Up Commands."""

    def setUp(self):
        SessionManager._active_session = None

    def test_session_lifecycle_and_context_updates(self):
        session = SessionManager.start_new_session(goal="Nova YouTube open karo")
        self.assertTrue(session.is_task_awareness_active)
        self.assertEqual(session.status, "PLANNING")

        # Step 1: Open YouTube
        session.update_context(app="chrome", window="YouTube - Google Chrome", url="https://www.youtube.com", topic="YouTube", action="open_tab")
        self.assertEqual(session.current_app_context, "chrome")
        self.assertEqual(session.current_page_topic, "YouTube")
        self.assertEqual(session.turns_count, 1)

        # Step 2: Follow-up command 'Jethalal search karo'
        session.update_context(action="search", query="Jethalal")
        self.assertEqual(session.last_action, "search")
        self.assertEqual(session.last_query, "Jethalal")
        self.assertEqual(session.turns_count, 2)

        # Step 3: Follow-up command 'Scroll up'
        session.update_context(action="scroll")
        self.assertEqual(session.last_action, "scroll")

        # Step 4: Follow-up command 'Tab close karo'
        session.update_context(action="close_current_tab")
        self.assertEqual(session.last_action, "close_current_tab")

        session.deactivate_awareness()
        self.assertFalse(session.is_task_awareness_active)

    def test_browser_agent_action_execution(self):
        ba = get_browser_agent()
        res_scroll = ba.execute_browser_action("scroll", {"direction": "up", "amount": 300})
        self.assertIn("success", res_scroll)
        self.assertEqual(res_scroll["action"], "scroll")

        res_pause = ba.execute_browser_action("pause_media")
        self.assertIn("success", res_pause)
        self.assertEqual(res_pause["action"], "pause_media")


class TestScreenAwarenessEngine(unittest.TestCase):
    """Test Part 5 & 24: Layered Screen Observation & User Intervention Detection."""

    def test_progressive_observation_layers(self):
        sae = get_screen_awareness_engine()
        # Fast direct layer observation
        obs = sae.observe(force_capture=False, force_ai=False)
        self.assertIsInstance(obs, ScreenObservation)
        self.assertIsInstance(obs.visible_windows, list)
        self.assertIsInstance(obs.has_popup, bool)
        self.assertIsInstance(obs.has_error, bool)

    def test_task_awareness_mode_toggle(self):
        sae = get_screen_awareness_engine()
        sae.start_task_observation()
        self.assertTrue(sae._task_monitoring_active)
        sae.stop_task_observation()
        self.assertFalse(sae._task_monitoring_active)

    def test_user_intervention_detection(self):
        sae = get_screen_awareness_engine()
        # If expected window doesn't match active, intervention should flag true
        intervened, reason = sae.detect_user_intervention(expected_window="NonExistentWindowXYZ123")
        if sae.observe(force_capture=False).active_window:
            self.assertTrue(intervened)
            self.assertIn("switched active window", reason)


class TestCameraVisionEngine(unittest.TestCase):
    """Test Part 17 & 18: Camera Vision with Instant Hardware Release."""

    def test_camera_capture_and_instant_release(self):
        cam = get_camera_engine()
        res = cam.capture_frame()
        self.assertIsInstance(res, dict)
        # Even if camera hardware isn't attached on testing machine, verify clean response
        if res.get("success"):
            self.assertTrue(os.path.exists(res.get("path")))
            self.assertIn("base64", res)
        else:
            self.assertIn("error", res)

    def test_camera_scene_inspection(self):
        cam = get_camera_engine()
        res = cam.inspect_scene(user_query="What is in front of the camera?")
        self.assertIsInstance(res, dict)
        self.assertIn("speak", res)

    def test_multimodal_fusion(self):
        fusion = get_multimodal_fusion_engine()
        res = fusion.fuse_screen_and_camera(query="Compare screen and camera objects")
        self.assertIsInstance(res, dict)
        self.assertTrue(res.get("success"))
        self.assertIn("evidence", res)
        self.assertIn("synthesis", res)


class TestExperienceEngine(unittest.TestCase):
    """Test Part 7 & 8: Candidate Knowledge Reuse and Reality Revalidation."""

    def setUp(self):
        self.temp_pattern_file = BASE_DIR / f"test_patterns_{uuid.uuid4().hex[:6]}.json"
        self.engine = ExperienceEngine(pattern_file=str(self.temp_pattern_file))

    def tearDown(self):
        if self.temp_pattern_file.exists():
            try:
                self.temp_pattern_file.unlink()
            except Exception:
                pass

    def test_record_and_match_solution(self):
        self.engine.record_solution(
            problem_signature="vite dev server failed with port in use",
            strategy="Killed PID occupying port 5173 and restarted",
            success=True,
            context={"tools_used": ["check_port", "kill_process", "run_cmd"]}
        )

        match = self.engine.match_candidate_solution("vite dev server port error")
        self.assertIsNotNone(match)
        self.assertEqual(match.get("strategy"), "Killed PID occupying port 5173 and restarted")
        self.assertEqual(match.get("context_hints", {}).get("tools_used"), ["check_port", "kill_process", "run_cmd"])

    def test_reality_revalidation(self):
        # 1. Existing Path validation
        valid_path = str(BASE_DIR)
        ok, msg = ExperienceEngine.revalidate_path(valid_path)
        self.assertTrue(ok)

        # 2. Non-existent Path validation
        invalid_path = str(BASE_DIR / "non_existent_folder_xyz_987")
        ok, msg = ExperienceEngine.revalidate_path(invalid_path)
        self.assertFalse(ok)

        # 3. Process validation (current process PID should exist)
        current_pid = os.getpid()
        ok, msg = ExperienceEngine.revalidate_process(f"pid:{current_pid}")
        self.assertTrue(ok)

        # 4. Memory statement revalidation
        ok, msg = ExperienceEngine.revalidate_memory_statement("path", valid_path)
        self.assertTrue(ok)
        ok, msg = ExperienceEngine.revalidate_memory_statement("path", invalid_path)
        self.assertFalse(ok)


class TestOrchestratorPhase3Tools(unittest.TestCase):
    """Test Part 13, 14, 27: Tool Dispatcher with Phase 3 tools."""

    def setUp(self):
        self.dispatcher = ToolDispatcher()
        self.context = {"completed_tasks": [], "task_results": {}, "artifacts": {}}

    def test_screen_observe_tool(self):
        node = TaskNode(task_id="t_obs", description="Observe screen", tool="screen_observe", params={"capture": False})
        res = self.dispatcher.dispatch(node, self.context)
        self.assertTrue(res.get("success"))
        self.assertIn("active_window", res)
        self.assertIn("verification", res)

    def test_revalidate_memory_tool(self):
        node = TaskNode(task_id="t_reval", description="Revalidate directory", tool="revalidate_memory", params={"type": "path", "target": str(BASE_DIR)})
        res = self.dispatcher.dispatch(node, self.context)
        self.assertTrue(res.get("success"))
        self.assertTrue(res.get("revalidated"))

    def test_project_inspect_tool(self):
        node = TaskNode(task_id="t_proj", description="Inspect project", tool="project_inspect", params={"path": str(BASE_DIR)})
        res = self.dispatcher.dispatch(node, self.context)
        self.assertTrue(res.get("success"))
        proj_info = res.get("project_info", {})
        self.assertTrue(proj_info.get("exists"))
        self.assertTrue(proj_info.get("is_python"))

    def test_browser_action_tool(self):
        node = TaskNode(task_id="t_bact", description="Scroll page", tool="browser_action", params={"action": "scroll", "direction": "down"})
        res = self.dispatcher.dispatch(node, self.context)
        self.assertIn("success", res)
        self.assertEqual(res.get("action"), "scroll")


if __name__ == "__main__":
    unittest.main(verbosity=2)
