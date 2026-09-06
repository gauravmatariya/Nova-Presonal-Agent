"""
NOVA PHASE 4 — SPECIALIST AGENT #5: WEB & BROWSING AGENT TEST SUITE
═══════════════════════════════════════════════════════════════════
Validates the complete production-grade Web & Browsing Specialist Agent:
  1. Browser session lifecycle & tracking in SQLite DB (WAL mode)
  2. Single-tab continuity & target locking
  3. Contextual search intelligence (site search priority over Google/address bar)
  4. Scroll intelligence (direction, offset, and verification)
  5. Media playback & pause controls (HTML5 video / keyboard 'k')
  6. Tab management & tab closure verification
  7. Contextual language resolution (Hindi + English phrasing)
  8. Browser resource locking (prevent conflicting concurrent writes)
  9. Multi-task tab isolation (independent tabs per task)
 10. Secret scrubbing (redacts cookies, tokens, passwords, API keys)
 11. Audit logging and telemetry in nova_web_agent.db
 12. Site memory & learned selector patterns
 13. Failure detection & no fake success guarantee
 14. EXACT MANDATORY 6-STEP YOUTUBE FLOW (Open -> Search -> Scroll -> Play -> Pause -> Close)
 15. Nova Master AgentRegistry & adapter integration
"""

import os
import sys
import time
import pytest
from pathlib import Path

# Ensure backend root is on sys.path
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from modules.agents.web_browsing_db import WebBrowsingDB, get_web_browsing_db
from modules.agents.web_browsing import (
    WebBrowsingAgent,
    BrowserTaskContract,
    BrowserTaskResult,
    BrowserSessionState,
    PageState,
    SecretScrubber,
    TargetResolver,
    ActiveBrowserTarget,
    web_browsing_adapter,
)
from modules.agent_registry import AgentRegistry, AgentStatus, AgentAssignmentPacket, AgentCapability


# ─────────────────────────────────────────────────────────────────────
# Test 1: Session Lifecycle & Database Persistence
# ─────────────────────────────────────────────────────────────────────

def test_01_web_browsing_session_initialization_and_lifecycle():
    db = WebBrowsingDB(":memory:")
    sess_id = "sess_test_lifecycle"

    # Create session
    db.create_session(session_id=sess_id, browser_type="chrome", status="STARTING")
    sess = db.get_session(sess_id)
    assert sess is not None
    assert sess["session_id"] == sess_id
    assert sess["status"] == "STARTING"

    # Update lifecycle to READY -> ACTIVE -> CLOSED
    db.update_session(sess_id, status="READY", window_id="Window 1")
    sess = db.get_session(sess_id)
    assert sess is not None
    assert sess["status"] == "READY"
    assert sess["window_id"] == "Window 1"

    db.update_session(sess_id, status="ACTIVE", target_domain="youtube.com")
    sess = db.get_session(sess_id)
    assert sess is not None
    assert sess["status"] == "ACTIVE"
    assert sess["target_domain"] == "youtube.com"

    db.update_session(sess_id, status="CLOSED", closed=True)
    sess = db.get_session(sess_id)
    assert sess is not None
    assert sess["status"] == "CLOSED"
    assert sess["closed_at"] is not None


# ─────────────────────────────────────────────────────────────────────
# Test 2: Single-Tab Continuity & Target Locking (Part 4, 22)
# ─────────────────────────────────────────────────────────────────────

def test_02_single_tab_continuity_youtube_and_target_locking():
    db = WebBrowsingDB(":memory:")
    agent = WebBrowsingAgent(db=db)

    # 1. Navigate to YouTube
    c1 = BrowserTaskContract(
        task_id="task_nav_yt",
        action_type="navigate",
        target_url="https://www.youtube.com",
        objective="Nova YouTube kholo"
    )
    res1 = agent.execute_task(c1)
    assert res1.status == BrowserSessionState.COMPLETED.value
    assert agent.target_resolver.current_target.is_locked
    assert agent.target_resolver.current_target.is_youtube()
    assert agent.target_resolver.current_target.site_name == "YouTube"

    # 2. Verify target lock is retained across follow-up task
    c2 = BrowserTaskContract(
        task_id="task_check_lock",
        action_type="inspect",
        objective="Inspect active target"
    )
    res2 = agent.execute_task(c2)
    assert res2.current_target == "YouTube"
    assert res2.current_tab == agent.target_resolver.current_target.tab_id


# ─────────────────────────────────────────────────────────────────────
# Test 3: Contextual Search Intelligence (Part 15)
# ─────────────────────────────────────────────────────────────────────

def test_03_contextual_search_intelligence():
    db = WebBrowsingDB(":memory:")
    agent = WebBrowsingAgent(db=db)

    # Pre-lock YouTube target
    agent.target_resolver.update_target(
        session_id=agent.active_session_id,
        tab_id="tab_yt_1",
        url="https://www.youtube.com",
        title="YouTube"
    )

    action, query = agent.target_resolver.resolve_action_intent("Jethalal search karo")
    assert action == "search"
    assert query is not None and "Jethalal" in query

    c = BrowserTaskContract(
        task_id="task_search_jetha",
        objective="Jethalal search karo",
        action_type="auto"
    )
    res = agent.execute_task(c)
    assert res.status == BrowserSessionState.COMPLETED.value
    assert res.current_target == "YouTube"
    assert any(act.get("action") == "search" for act in res.actions_taken)
    assert any("Jethalal" in act.get("query", "") for act in res.actions_taken)


# ─────────────────────────────────────────────────────────────────────
# Test 4: Scroll Intelligence (Part 18)
# ─────────────────────────────────────────────────────────────────────

def test_04_scroll_intelligence():
    db = WebBrowsingDB(":memory:")
    agent = WebBrowsingAgent(db=db)

    # Scroll Up command
    c_up = BrowserTaskContract(
        task_id="task_scroll_up",
        objective="Scroll up",
        action_type="auto"
    )
    res_up = agent.execute_task(c_up)
    assert res_up.status == BrowserSessionState.COMPLETED.value
    assert any(act.get("action") == "scroll" and act.get("direction") == "up" for act in res_up.actions_taken)

    # Scroll Down command (Hindi phrasing)
    c_down = BrowserTaskContract(
        task_id="task_scroll_down",
        objective="Neeche scroll karo",
        action_type="auto"
    )
    res_down = agent.execute_task(c_down)
    assert res_down.status == BrowserSessionState.COMPLETED.value
    assert any(act.get("action") == "scroll" and act.get("direction") == "down" for act in res_down.actions_taken)


# ─────────────────────────────────────────────────────────────────────
# Test 5: Media Playback & Pause Controls (Part 5, 64)
# ─────────────────────────────────────────────────────────────────────

def test_05_media_playback_and_pause_controls():
    db = WebBrowsingDB(":memory:")
    agent = WebBrowsingAgent(db=db)

    # Play video
    c_play = BrowserTaskContract(
        task_id="task_play_vid",
        objective="Video chalao",
        action_type="auto"
    )
    res_play = agent.execute_task(c_play)
    assert res_play.status == BrowserSessionState.COMPLETED.value
    assert any(act.get("action") == "play" for act in res_play.actions_taken)

    # Pause video
    c_pause = BrowserTaskContract(
        task_id="task_pause_vid",
        objective="Pause karo",
        action_type="auto"
    )
    res_pause = agent.execute_task(c_pause)
    assert res_pause.status == BrowserSessionState.COMPLETED.value
    assert any(act.get("action") == "pause" for act in res_pause.actions_taken)


# ─────────────────────────────────────────────────────────────────────
# Test 6: Tab Management & Tab Closure (Part 21, 28)
# ─────────────────────────────────────────────────────────────────────

def test_06_tab_management_and_tab_closure():
    db = WebBrowsingDB(":memory:")
    agent = WebBrowsingAgent(db=db)

    # Setup active target tab
    agent.target_resolver.update_target(
        session_id=agent.active_session_id,
        tab_id="tab_close_target",
        url="https://www.youtube.com",
        title="YouTube"
    )
    db.upsert_tab(
        tab_id="tab_close_target",
        session_id=agent.active_session_id,
        url="https://www.youtube.com",
        title="YouTube",
        is_active=True
    )
    assert db.get_active_tab(agent.active_session_id) is not None

    # Close tab command
    c_close = BrowserTaskContract(
        task_id="task_close_tab",
        objective="Tab close karo",
        action_type="auto"
    )
    res_close = agent.execute_task(c_close)
    assert res_close.status == BrowserSessionState.COMPLETED.value
    assert any(act.get("action") == "close_tab" for act in res_close.actions_taken)

    # Verify target is cleared and tab removed from DB
    assert not agent.target_resolver.current_target.is_locked
    assert db.get_active_tab(agent.active_session_id) is None


# ─────────────────────────────────────────────────────────────────────
# Test 7: Contextual Language Resolution (Part 8)
# ─────────────────────────────────────────────────────────────────────

def test_07_contextual_language_resolution():
    resolver = TargetResolver()

    cases = [
        ("Nova YouTube kholo", "navigate", "https://www.youtube.com"),
        ("Jethalal search karo", "search", "Jethalal"),
        ("Isme Taarak Mehta search karo", "search", "Taarak Mehta"),
        ("Scroll up", "scroll_up", None),
        ("Upar scroll karo", "scroll_up", None),
        ("Neeche scroll karo", "scroll_down", None),
        ("Video chalao", "play_media", None),
        ("Pause", "pause_media", None),
        ("Tab close karo", "close_tab", None),
        ("Tab band karo", "close_tab", None),
    ]

    for text, expected_action, expected_param in cases:
        act, param = resolver.resolve_action_intent(text)
        assert act == expected_action, f"Failed for text '{text}': got {act}, expected {expected_action}"
        if expected_param:
            assert expected_param.lower() in (param or "").lower(), f"Failed param for '{text}': got {param}"


# ─────────────────────────────────────────────────────────────────────
# Test 8: Browser Resource Locking (Part 25)
# ─────────────────────────────────────────────────────────────────────

def test_08_browser_resource_locking():
    db = WebBrowsingDB(":memory:")

    # Task A acquires lock on tab_1
    assert db.acquire_lock("tab", "tab_1", "task_A", ttl_seconds=30.0) is True

    # Same task re-acquires (idempotent / extension)
    assert db.acquire_lock("tab", "tab_1", "task_A", ttl_seconds=30.0) is True

    # Task B tries to acquire same tab -> REJECTED
    assert db.acquire_lock("tab", "tab_1", "task_B", ttl_seconds=30.0) is False

    # Task A releases lock
    assert db.release_lock("tab", "tab_1", "task_A") is True

    # Task B now successfully acquires
    assert db.acquire_lock("tab", "tab_1", "task_B", ttl_seconds=30.0) is True


# ─────────────────────────────────────────────────────────────────────
# Test 9: Multi-Task Tab Isolation (Part 24, 43)
# ─────────────────────────────────────────────────────────────────────

def test_09_multi_task_tab_isolation():
    db = WebBrowsingDB(":memory:")
    sess_id = "sess_multitask"
    db.create_session(session_id=sess_id)

    # Register Tab A (YouTube) and Tab B (Gmail)
    db.upsert_tab("tab_A", sess_id, "https://www.youtube.com", "YouTube", is_active=False)
    db.upsert_tab("tab_B", sess_id, "https://mail.google.com", "Gmail", is_active=True)

    tabs = db.get_tabs(sess_id)
    assert len(tabs) == 2

    # Task A locks Tab A; Task B locks Tab B concurrently
    assert db.acquire_lock("tab", "tab_A", "task_A") is True
    assert db.acquire_lock("tab", "tab_B", "task_B") is True

    # Neither can cross-write
    assert db.acquire_lock("tab", "tab_A", "task_B") is False
    assert db.acquire_lock("tab", "tab_B", "task_A") is False

    db.release_all_locks_for_task("task_A")
    db.release_all_locks_for_task("task_B")


# ─────────────────────────────────────────────────────────────────────
# Test 10: Secret Scrubbing (Part 33, 74)
# ─────────────────────────────────────────────────────────────────────

def test_10_secret_scrubbing():
    sensitive_text = "Navigated with cookie sessionid=abcd1234efgh5678 and token gsk_99999888887777766666"
    scrubbed = SecretScrubber.scrub_text(sensitive_text)
    assert "abcd1234" not in scrubbed
    assert "gsk_" not in scrubbed
    assert "[REDACTED_SECRET]" in scrubbed

    sensitive_dict = {
        "url": "https://example.com",
        "cookie": "secret_cookie_data",
        "api_key": "sk-123456789012345678901234",
        "user": "nova_agent"
    }
    scrubbed_dict = SecretScrubber.scrub_dict(sensitive_dict)
    assert scrubbed_dict["cookie"] == "[REDACTED_SECRET]"
    assert scrubbed_dict["api_key"] == "[REDACTED_SECRET]"
    assert scrubbed_dict["user"] == "nova_agent"


# ─────────────────────────────────────────────────────────────────────
# Test 11: Audit Logging & Telemetry in DB (Part 54)
# ─────────────────────────────────────────────────────────────────────

def test_11_audit_logging_and_telemetry():
    db = WebBrowsingDB(":memory:")
    sess_id = "sess_audit"
    task_id = "task_audit_1"

    db.create_session(sess_id)
    audit_id = db.log_action(
        task_id=task_id,
        session_id=sess_id,
        action_type="SEARCH",
        tab_id="tab_1",
        target_element="input#search",
        input_data="Python async",
        observation="Search results loaded",
        verification_status="VERIFIED",
        duration_ms=250.0
    )
    assert audit_id > 0

    actions = db.get_actions_for_task(task_id)
    assert len(actions) == 1
    assert actions[0]["action_type"] == "SEARCH"
    assert actions[0]["target_element"] == "input#search"
    assert actions[0]["duration_ms"] == 250.0


# ─────────────────────────────────────────────────────────────────────
# Test 12: Site Memory & Learned Selector Patterns (Part 55, 56)
# ─────────────────────────────────────────────────────────────────────

def test_12_site_memory_and_learned_patterns():
    db = WebBrowsingDB(":memory:")

    db.remember_pattern(
        domain="youtube.com",
        pattern_type="search_box",
        selector="input#search"
    )
    sel = db.get_remembered_pattern("youtube.com", "search_box")
    assert sel == "input#search"

    # Updating updates count and selector
    db.remember_pattern(
        domain="youtube.com",
        pattern_type="search_box",
        selector="input[name='search_query']"
    )
    sel2 = db.get_remembered_pattern("youtube.com", "search_box")
    assert sel2 == "input[name='search_query']"


# ─────────────────────────────────────────────────────────────────────
# Test 13: Failure Detection & No Fake Success (Part 13, 37, 73)
# ─────────────────────────────────────────────────────────────────────

def test_13_failure_detection_and_no_fake_success():
    db = WebBrowsingDB(":memory:")
    agent = WebBrowsingAgent(db=db)

    # Acquire lock externally by another task to force a lock failure
    db.acquire_lock("tab", "tab_1", "other_blocking_task", ttl_seconds=60.0)

    contract = BrowserTaskContract(
        task_id="task_fail_lock",
        target_tab="tab_1",
        action_type="navigate",
        target_url="https://www.youtube.com"
    )
    res = agent.execute_task(contract)

    # Must NOT report success
    assert res.status != BrowserSessionState.COMPLETED.value
    assert res.verification_status == "FAILED"
    assert res.confidence == 0.0
    assert len(res.errors) > 0


# ─────────────────────────────────────────────────────────────────────
# Test 14: EXACT MANDATORY 6-STEP YOUTUBE FLOW (Part 5, 64)
# ─────────────────────────────────────────────────────────────────────

def test_14_exact_mandatory_six_step_youtube_flow():
    """
    Validates the exact 6-step conversational continuity flow:
      Step 1: 'Nova YouTube kholo' -> opens/reuses browser, navigates to YouTube, locks target Tab A
      Step 2: 'Jethalal search karo' -> resolves current target (YouTube Tab A), searches inside YouTube
      Step 3: 'Scroll up' -> active YouTube page scrolls up, verifies
      Step 4: 'Video chalao' -> active YouTube video plays, verifies
      Step 5: 'Pause' -> active YouTube video pauses, verifies
      Step 6: 'Tab close karo' -> target YouTube Tab A closes, verifies tab is closed & target unlocked
    """
    db = WebBrowsingDB(":memory:")
    agent = WebBrowsingAgent(db=db)

    # STEP 1: "Nova YouTube kholo."
    c1 = BrowserTaskContract(
        task_id="step_1_open_yt",
        objective="Nova YouTube kholo",
        target_url="https://www.youtube.com",
        action_type="navigate"
    )
    r1 = agent.execute_task(c1)
    assert r1.status == BrowserSessionState.COMPLETED.value
    assert agent.target_resolver.current_target.is_locked
    assert agent.target_resolver.current_target.site_name == "YouTube"
    target_tab_id = agent.target_resolver.current_target.tab_id
    assert target_tab_id != ""

    # STEP 2: "Jethalal search karo."
    c2 = BrowserTaskContract(
        task_id="step_2_search_jethalal",
        objective="Jethalal search karo",
        action_type="auto"
    )
    r2 = agent.execute_task(c2)
    assert r2.status == BrowserSessionState.COMPLETED.value
    # Target MUST remain YouTube Tab A
    assert r2.current_tab == target_tab_id
    assert r2.current_target == "YouTube"
    assert any(act.get("action") == "search" for act in r2.actions_taken)

    # STEP 3: "Scroll up."
    c3 = BrowserTaskContract(
        task_id="step_3_scroll_up",
        objective="Scroll up",
        action_type="auto"
    )
    r3 = agent.execute_task(c3)
    assert r3.status == BrowserSessionState.COMPLETED.value
    assert r3.current_tab == target_tab_id
    assert any(act.get("action") == "scroll" and act.get("direction") == "up" for act in r3.actions_taken)

    # STEP 4: "Video chalao."
    c4 = BrowserTaskContract(
        task_id="step_4_video_play",
        objective="Video chalao",
        action_type="auto"
    )
    r4 = agent.execute_task(c4)
    assert r4.status == BrowserSessionState.COMPLETED.value
    assert r4.current_tab == target_tab_id
    assert any(act.get("action") == "play" for act in r4.actions_taken)

    # STEP 5: "Pause."
    c5 = BrowserTaskContract(
        task_id="step_5_video_pause",
        objective="Pause",
        action_type="auto"
    )
    r5 = agent.execute_task(c5)
    assert r5.status == BrowserSessionState.COMPLETED.value
    assert r5.current_tab == target_tab_id
    assert any(act.get("action") == "pause" for act in r5.actions_taken)

    # STEP 6: "Tab close karo."
    c6 = BrowserTaskContract(
        task_id="step_6_close_tab",
        objective="Tab close karo",
        action_type="auto"
    )
    r6 = agent.execute_task(c6)
    assert r6.status == BrowserSessionState.COMPLETED.value
    assert any(act.get("action") == "close_tab" for act in r6.actions_taken)
    # Target lock must now be unlocked
    assert not agent.target_resolver.current_target.is_locked


# ─────────────────────────────────────────────────────────────────────
# Test 15: Nova Master AgentRegistry & Adapter Integration
# ─────────────────────────────────────────────────────────────────────

def test_15_nova_master_registry_adapter_integration():
    registry = AgentRegistry.get_instance()
    desc = registry.get_agent("web_browsing_agent")

    assert desc is not None
    assert desc.status == AgentStatus.ONLINE
    assert AgentCapability.WEB_BROWSING in desc.capabilities
    assert desc.adapter is not None

    packet = AgentAssignmentPacket(
        task_id="test_packet_web_1",
        goal_id="goal_web_root",
        goal="Nova YouTube kholo",
        subgoal="Open YouTube",
        context={"target_url": "https://www.youtube.com", "action_type": "navigate"},
        current_state={},
        required_resources=["web_navigation"],
        constraints=["retain_tab_context"],
        expected_result="YouTube active in browser",
        verification_requirements={"type": "dom_inspection"},
        risk_level="LOW",
        timeout=30.0
    )

    result_dict = desc.adapter(packet)
    assert result_dict["success"] is True
    assert result_dict["status"] == BrowserSessionState.COMPLETED.value
    assert result_dict["task_id"] == "test_packet_web_1"
    assert "nova_report" in result_dict
    assert len(result_dict["actions_taken"]) > 0
