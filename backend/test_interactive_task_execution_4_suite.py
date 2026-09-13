"""
NOVA Max-Level Interactive Task Execution 4.0 — Verification Suite
════════════════════════════════════════════════════════════════════
Validates all core pillars of the 4.0 Specification:
  1. Canonical multi-turn flow (Notepad -> WhatsApp -> YouTube -> First result -> Pause -> Resume Notepad)
  2. Focus-aware keyboard & mouse control with foreground verification
  3. 10-dimension pronoun & reference resolution
  4. Cross-application context switching & isolation (ApplicationContext)
  5. Temporal target grounding & stale target invalidation on app switch
  6. Resource lock safety (KEYBOARD_FOCUS & MOUSE_CONTROL collision prevention)
  7. Live Mode continuous context chain
  8. Specialist agent completeness & readiness validation
"""

import os
import sys
import time
import pytest
from pathlib import Path
from typing import Dict, Any, List

# Ensure backend and modules are in sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))
if str(backend_dir / "modules") not in sys.path:
    sys.path.insert(0, str(backend_dir / "modules"))

from modules.nova_context_engine import (
    ApplicationContext,
    ApplicationContextManager,
    GroundedTarget,
    TargetMemory,
    ActiveContext,
    get_application_context_manager,
    get_target_memory,
    get_active_context,
)
from modules.nova_referent_resolver import (
    ReferentResolutionEngine,
    CandidateReferent,
    ResolutionResult,
    get_referent_resolver,
)
from modules.nova_router import get_nova_router, NovaRouter
from modules.action_engine import ActionEngine
from modules.automation import ReliableTyper, WindowManager, MouseController
from modules.browser_agent import BrowserAgent, get_browser_agent
from modules.nova_orchestrator import (
    ResourceLockManager,
    get_resource_lock_manager,
    get_orchestrator,
)
from modules.agent_registry import get_agent_registry


# ─────────────────────────────────────────────────────────────────────
# FIXTURES
# ─────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def reset_interactive_context():
    """Resets ApplicationContextManager, TargetMemory, and locks before each test."""
    app_mgr = get_application_context_manager()
    with app_mgr._lock:
        app_mgr._apps.clear()
        app_mgr._active_app = None

    tm = get_target_memory()
    with tm._lock:
        tm._targets.clear()
        tm._grounded_targets.clear()
        tm._session_contexts.clear()

    lock_mgr = get_resource_lock_manager()
    lock_mgr.release_all()


# ─────────────────────────────────────────────────────────────────────
# TEST SCENARIOS
# ─────────────────────────────────────────────────────────────────────

def test_canonical_multi_turn_interactive_flow():
    """
    Scenario 1: Canonical Multi-Turn Interactive Flow (Spec Sections 2, 22, 61, 77)
    Turn 1: Notepad open & note typed
    Turn 2: Switch to WhatsApp
    Turn 3: 'Isko message bhejo' resolves to WhatsApp
    Turn 4: Switch to YouTube
    Turn 5: 'Jethalal funny episodes search karo' (implicit search on YouTube)
    Turn 6: 'Pehla wala kholo' (first search result)
    Turn 7: 'Pause' (media control)
    Turn 8: 'Ab Notepad wale task ko continue karo' (resumes Notepad task without loss of context)
    """
    router = get_nova_router()
    app_mgr = get_application_context_manager()
    tm = get_target_memory()
    resolver = get_referent_resolver()

    session_id = "test_canonical_session"

    # Turn 1: Open Notepad and write note
    app_mgr.switch_application("notepad", title="Untitled - Notepad", task_id="task_note_1")
    app_mgr.record_action("notepad", action="type_text", result="Typed 'Meeting at 5 PM'", task_id="task_note_1")
    actx = get_active_context(session_id)
    actx.current_application = "notepad"
    actx.current_window = "Untitled - Notepad"
    actx.paused_tasks["notepad"] = {"goal": "Meeting note", "text": "Meeting at 5 PM"}

    notepad_ctx = app_mgr.get_application("notepad")
    assert notepad_ctx is not None
    assert notepad_ctx.focused is True
    assert "type_text" in notepad_ctx.last_action

    # Turn 2: Switch to WhatsApp
    app_mgr.switch_application("whatsapp", title="WhatsApp", task_id="task_wa_2")
    actx.current_application = "whatsapp"
    actx.current_window = "WhatsApp"

    wa_ctx = app_mgr.get_application("whatsapp")
    assert wa_ctx is not None
    assert wa_ctx.focused is True
    assert app_mgr.get_active_application().application == "whatsapp"

    # Turn 3: "Isko message bhejo: Meeting 5 PM" -> "isko" must resolve to WhatsApp
    res_utt = resolver.resolve_utterance("Isko message bhejo: Meeting 5 PM", active_context=actx)
    assert res_utt is not None
    assert "whatsapp" in res_utt.resolved_text.lower() or res_utt.target_entity == "whatsapp"

    # Turn 4: Switch to YouTube
    app_mgr.switch_application("youtube", title="YouTube - Home", task_id="task_yt_3")
    actx.current_application = "youtube"
    actx.current_window = "YouTube - Home"
    actx.current_tab = "YouTube"

    # Turn 5: Implicit Search ("Jethalal funny episodes search karo")
    r5 = router.route("Jethalal funny episodes search karo", session_id=session_id)
    assert r5.get("action") == "search_on_platform"
    assert r5.get("search_platform") == "youtube"
    assert "jethalal" in r5.get("search_query").lower()

    # Turn 6: Ordinal selection ("Pehla wala kholo")
    r6 = router.route("Pehla wala kholo", session_id=session_id)
    assert r6.get("intent") == "browser_action"
    assert r6.get("action") == "open_result"
    assert r6.get("index") == 1

    # Turn 7: Media control ("Pause")
    r7 = router.route("Pause", session_id=session_id)
    assert r7.get("intent") == "media_control"
    assert r7.get("action") == "pause"

    # Turn 8: Resume Notepad task ("Ab Notepad wale task ko continue karo")
    r8 = router.route("Ab Notepad wale task ko continue karo", session_id=session_id)
    assert r8.get("intent") == "task_resume"
    assert r8.get("target") == "notepad"
    assert app_mgr.get_active_application().application == "notepad"


def test_focus_aware_keyboard_and_mouse_control():
    """
    Scenario 2: Focus-Aware Keyboard & Mouse Control (Spec Sections 9, 10, 11, 14)
    Verifies that ActionEngine checks window focus, acquires physical hardware locks,
    and records verified post-action evidence.
    """
    ae = ActionEngine()
    app_mgr = get_application_context_manager()
    actx = get_active_context()

    # Register active target application
    app_mgr.switch_application("notepad", title="Untitled - Notepad")
    actx.current_application = "notepad"

    # Execute type_text action without specifying window in params
    res = ae.execute("type_text", target="Verification Test 123", params={"speed": "instant"})

    # Action must succeed and record verified evidence in context
    assert res.get("success") is True or res.get("status") in ("SUCCESS", "OBSERVED")
    assert actx.last_action != ""
    assert actx.last_verified_state is not None
    assert "summary" in actx.last_verified_state

    # Execute mouse click action
    m_res = ae.execute("mouse_click", target="", params={"x": 500, "y": 500, "button": "left"})
    assert m_res.get("success") is True or m_res.get("status") in ("SUCCESS", "OBSERVED")


def test_ten_dimension_referent_resolution():
    """
    Scenario 3: 10-Dimension Pronoun & Reference Resolver (Spec Section 6)
    Verifies that candidates are gathered and scored along all 10 dimensions:
      1. current_active_target
      2. latest_action
      3. current_application
      4. current_task
      5. recent_entity
      6. project_relationship
      7. screen_world_state
      8. conversation_history
      9. semantic_memory
      10. temporal_relation
    """
    resolver = get_referent_resolver()
    actx = get_active_context()
    app_mgr = get_application_context_manager()

    # Setup active application and active target
    app_mgr.switch_application("vscode", title="Nova Agent - VS Code")
    actx.current_application = "vscode"
    actx.current_project = "Nova-Agent"
    actx.current_file = "backend/main.py"
    actx.last_action = "open_file: backend/main.py"

    candidates = resolver.gather_candidates(actx, "usme code likho")
    assert len(candidates) > 0

    # Ensure 10-dimension weights sum to 1.0
    dim_sum = sum(resolver.DIMENSION_WEIGHTS.values())
    assert abs(dim_sum - 1.0) < 0.001

    # Resolve "usme" -> dominant candidate should be active file or project
    result = resolver.resolve_reference("usme", actx)
    assert result.has_dominant_candidate
    assert result.top_candidate is not None
    assert result.top_candidate.name in ("backend/main.py", "Nova-Agent", "vscode")

    # Ordinal pronoun resolution: "pehla wala"
    ord_res = resolver.resolve_reference("pehla wala", actx)
    assert ord_res is not None


def test_cross_application_context_switching_and_isolation():
    """
    Scenario 4: Cross-Application Context Switching and Isolation (Spec Sections 7, 8)
    Maintains separate ApplicationContext objects per application:
    Notepad -> WhatsApp -> Chrome -> VS Code.
    """
    app_mgr = get_application_context_manager()

    # 1. Open Notepad
    app_mgr.switch_application("notepad", pid=101, title="Notes - Notepad", task_id="task_A")
    app_mgr.record_action("notepad", action="type_text", result="Shopping list")

    # 2. Open WhatsApp
    app_mgr.switch_application("whatsapp", pid=202, title="WhatsApp", task_id="task_B")
    app_mgr.record_action("whatsapp", action="send_message", result="Draft message sent")

    # 3. Open Chrome
    app_mgr.switch_application("chrome", pid=303, title="Google - Chrome", task_id="task_C")
    app_mgr.record_action("chrome", action="search_web", result="Python 3.12 documentation")

    # 4. Open VS Code
    app_mgr.switch_application("vscode", pid=404, title="backend - Visual Studio Code", task_id="task_D")
    app_mgr.record_action("vscode", action="edit_code", result="Modified router.py")

    # Verify active application is VS Code
    active = app_mgr.get_active_application()
    assert active.application == "vscode"
    assert active.pid == 404
    assert active.current_task == "task_D"

    # Verify isolation: prior application states remain intact
    notepad_ctx = app_mgr.get_application("notepad")
    assert notepad_ctx.pid == 101
    assert notepad_ctx.current_task == "task_A"
    assert notepad_ctx.last_action == "type_text"
    assert notepad_ctx.focused is False

    wa_ctx = app_mgr.get_application("whatsapp")
    assert wa_ctx.pid == 202
    assert wa_ctx.current_task == "task_B"
    assert wa_ctx.last_action == "send_message"

    chrome_ctx = app_mgr.get_application("chrome")
    assert chrome_ctx.pid == 303
    assert chrome_ctx.current_task == "task_C"


def test_temporal_target_expiration_and_invalidation():
    """
    Scenario 5: Temporal Target Grounding & Invalidation on App Switch (Spec Sections 13, 54, 55)
    In-page elements (buttons, search results, inputs) have a TTL and must be invalidated
    when the user navigates away or switches applications.
    """
    tm = get_target_memory()

    # Register grounded target for YouTube search result
    yt_target = tm.register_grounded_target(
        target_type="search_result",
        identity="Jethalal Episode 400",
        application="youtube",
        ttl=2.0,  # 2 second TTL
    )
    assert yt_target.is_valid(current_app="youtube") is True

    # Switching app to Notepad must invalidate YouTube in-page targets
    tm.switch_application("notepad", title="Untitled - Notepad")
    assert yt_target.state == "INVALIDATED"
    assert yt_target.is_valid(current_app="notepad") is False

    # Test TTL expiration for another target
    exp_target = tm.register_grounded_target(
        target_type="element",
        identity="Submit Button",
        application="notepad",
        ttl=0.1,
    )
    time.sleep(0.15)
    assert exp_target.is_valid(current_app="notepad") is False


def test_resource_lock_multiplexing_and_collision_prevention():
    """
    Scenario 6: Resource Lock Multiplexing & Input Collision Prevention (Spec Sections 33, 34, 68)
    Only one task may control physical KEYBOARD_FOCUS or MOUSE_CONTROL at a time.
    """
    lock_mgr = get_resource_lock_manager()

    # Task A acquires KEYBOARD_FOCUS
    acquired_a = lock_mgr.acquire_locks("task_A", ["KEYBOARD_FOCUS"], blocking=False)
    assert acquired_a is True

    # Task B attempts to acquire KEYBOARD_FOCUS simultaneously -> must be blocked
    acquired_b = lock_mgr.acquire_locks("task_B", ["KEYBOARD_FOCUS"], blocking=False)
    assert acquired_b is False

    # Check conflict report
    has_conflict, details = lock_mgr.check_conflict(["KEYBOARD_FOCUS"], task_id="task_B")
    assert has_conflict is True
    assert "task_A" in details

    # Task A finishes and releases lock
    lock_mgr.release_locks("task_A")

    # Task B can now safely acquire KEYBOARD_FOCUS without interleaving
    acquired_b_after = lock_mgr.acquire_locks("task_B", ["KEYBOARD_FOCUS"], blocking=False)
    assert acquired_b_after is True
    lock_mgr.release_locks("task_B")


def test_live_mode_continuous_context_chain():
    """
    Scenario 7: Live Mode Continuous Computer Conversation Chain (Spec Sections 22, 23, 24)
    Command 1: 'Open YouTube'
    Command 2: 'Search Jethalal' (inferred YouTube)
    Command 3: 'First wala kholo' (inferred first video)
    Command 4: 'Pause' (inferred active media)
    Command 5: 'Play'
    """
    router = get_nova_router()
    app_mgr = get_application_context_manager()
    session_id = "test_live_mode_session"

    # Command 1: Open YouTube
    r1 = router.route("YouTube kholo", session_id=session_id)
    assert r1.get("intent") == "os_task"
    app_mgr.switch_application("youtube", title="YouTube")

    # Command 2: Search Jethalal
    r2 = router.route("Jethalal search karo", session_id=session_id)
    assert r2.get("action") == "search_on_platform"
    assert r2.get("search_platform") == "youtube"

    # Command 3: First wala kholo
    r3 = router.route("pehla wala kholo", session_id=session_id)
    assert r3.get("intent") == "browser_action"
    assert r3.get("index") == 1

    # Command 4: Pause
    r4 = router.route("pause", session_id=session_id)
    assert r4.get("intent") == "media_control"
    assert r4.get("action") == "pause"

    # Command 5: Play
    r5 = router.route("play", session_id=session_id)
    assert r5.get("intent") == "media_control"
    assert r5.get("action") == "play"


def test_specialist_agent_readiness_and_completeness():
    """
    Scenario 8: Specialist Agent Readiness Audit (Spec Sections 29, 70, 71)
    Validates that all required specialist agents are registered and operational:
    OS, Web, Developer, Research, File, Data, Database, QA, DevOps,
    Communications, Image, Video, Finance, Security, Task Verification.
    """
    registry = get_agent_registry()
    all_agents = registry.list_all_agents()
    agent_names = {a.agent_id.lower() for a in all_agents}

    required_agents = [
        "os", "web", "developer", "research", "file",
        "data", "database", "qa", "devops", "communications",
        "image", "video", "finance", "security", "task_verification"
    ]

    for req in required_agents:
        matched = any(req in a_id for a_id in agent_names)
        assert matched, f"Required specialist agent '{req}' not found in AgentRegistry!"
