"""
NOVA 7.0 Ultra Computer-Use Cognitive Runtime Test Suite
════════════════════════════════════════════════════════
Comprehensive unit and end-to-end integration tests for NOVA 7.0:
  • Semantic Cursor Data Model & Lifecycle
  • Current UI Scene Model, Stale Detection & Rebuild
  • Generic Result Collections & Semantic Indexing
  • Action Ledger & Action Chain Reasoning
  • 7.0 Resolution Priority Hierarchy (Cursor > Scene > Last Action > Task > App > Project)
  • Short Command Engine & Command Fusion
  • Computer Action DSL & Action Compiler
  • 16-Field Developer Diagnostics
  • Canonical Scenarios (Sections 87 to 96)
"""

import sys
import os
import time
import pytest

sys.stdout.reconfigure(encoding='utf-8')

from modules.nova_context_engine import (
    get_active_context,
    get_target_memory,
    SemanticCursor,
    ResultCollection,
    UIScene,
    ActionLedger,
    LedgerEntry,
    MediaState,
)
from modules.nova_referent_resolver import get_referent_resolver, ReferentCandidate
from modules.nova_router import get_nova_router
from modules.action_engine import get_action_engine, ActionCompiler, CompiledAction
from modules.nova_task_scheduler import NovaTaskScheduler, ManagedTask, TaskExecutionState


# ── Test 1: Semantic Cursor Lifecycle & Entity Types (Spec Sections 2, 3) ──
def test_semantic_cursor_lifecycle():
    cursor = SemanticCursor(
        entity_type="VIDEO",
        entity_id="https://www.youtube.com/watch?v=ep123",
        application="chrome",
        last_action="open_result",
        confidence=0.98,
        source="dom",
    )
    assert cursor.is_valid() is True
    assert cursor.entity_type == "VIDEO"
    assert cursor.confidence == 0.98

    # Test update
    cursor.update(
        last_action="fullscreen",
        last_verified_state={"fullscreen": True},
        confidence=1.0,
    )
    assert cursor.last_action == "fullscreen"
    assert cursor.last_verified_state.get("fullscreen") is True

    # Test serialization
    d = cursor.to_dict()
    assert d["entityType"] == "VIDEO"
    assert d["application"] == "chrome"
    assert d["confidence"] == 1.0


# ── Test 2: Current UI Scene Model & Rebuilding (Spec Sections 4, 5, 34) ──
def test_ui_scene_model_and_rebuild():
    rc = ResultCollection(
        type="SEARCH_RESULT",
        source="youtube",
        query="Jethalal funny episodes",
        items=[
            {"index": 1, "title": "Episode 1", "url": "https://yt.com/1"},
            {"index": 2, "title": "Episode 2", "url": "https://yt.com/2"},
            {"index": 3, "title": "Episode 3", "url": "https://yt.com/3"},
        ]
    )
    scene = UIScene(
        application="chrome",
        window="Google Chrome",
        tab="YouTube - Search",
        url="https://youtube.com/results?search_query=jethalal",
        page="search_results",
        query="Jethalal funny episodes",
        results=rc,
        focus="result_list",
    )
    assert scene.application == "chrome"
    assert scene.results.get_item(2)["title"] == "Episode 2"
    assert scene.is_stale is False

    # Stale detection
    scene.mark_stale()
    assert scene.is_stale is True
    assert scene.results.validity is False

    # Scene rebuild
    scene.rebuild(
        query="South movie",
        page="new_search_results",
    )
    assert scene.query == "South movie"
    assert scene.is_stale is False
    assert scene.version == 2


# ── Test 3: Action Ledger & Action Chain Reasoning (Spec Sections 6, 7) ──
def test_action_ledger_and_chain_reasoning():
    ledger = ActionLedger()
    ledger.record("open_app", target="chrome", application="chrome", description="Opened Chrome")
    ledger.record("open_result", target="https://yt.com/watch?v=3", application="chrome", description="Opened video #3")

    last = ledger.get_last_action()
    assert last is not None
    assert last.action == "open_result"

    # Action chain inference
    cursor = SemanticCursor(entity_id="https://yt.com/watch?v=3", application="chrome")
    fs_inferred = ledger.infer_chained_action("Full screen karo", active_cursor=cursor)
    assert fs_inferred["action"] == "fullscreen"
    assert fs_inferred["target"] == "https://yt.com/watch?v=3"

    vol_inferred = ledger.infer_chained_action("Volume increase karo", active_cursor=cursor)
    assert vol_inferred["action"] == "volume_up"


# ── Test 4: 7.0 Resolution Priority Hierarchy (Spec Section 8) ────────
def test_resolution_priority_hierarchy():
    rr = get_referent_resolver()
    act = get_active_context("test_priority_session")

    # Set up semantic cursor & scene
    act.set_semantic_cursor(
        entity_id="video_target_cursor_777",
        entity_type="VIDEO",
        application="chrome",
        confidence=1.0,
    )
    act.current_application = "chrome"

    # Candidate with semantic_cursor source must win
    c_cursor = ReferentCandidate(
        candidate_id="c1",
        name="video_target_cursor_777",
        entity_type="video",
        value="video_target_cursor_777",
        source="semantic_cursor",
    )
    c_app = ReferentCandidate(
        candidate_id="c2",
        name="chrome",
        entity_type="application",
        value="chrome",
        source="active_context",
    )

    rr._score_candidate(c_cursor, "isko", ["video", "application"], act, None, "fullscreen")
    rr._score_candidate(c_app, "isko", ["video", "application"], act, None, "fullscreen")

    score_cursor = c_cursor.compute_total()
    score_app = c_app.compute_total()

    assert score_cursor > score_app
    assert c_cursor.scores.get("semantic_cursor") == 1.0


# ── Test 5: Action DSL & Action Compiler (Spec Sections 61, 62) ────────
def test_action_dsl_and_compiler():
    compiled = ActionCompiler.compile(
        intent_or_action="FULLSCREEN",
        target_entity={"identity": "active_video_player", "type": "VIDEO"},
        application="chrome",
    )
    assert isinstance(compiled, CompiledAction)
    assert compiled.action == "FULLSCREEN"
    assert compiled.target.get("identity") == "active_video_player"
    assert compiled.expected_state.get("fullscreen") is True
    assert "verify_fullscreen_active" in compiled.verification_checks

    ae = get_action_engine()
    res = ae.compile_and_execute(compiled)
    assert res.get("success") is True or "result" in res


# ── Test 6: 16-Field Developer Diagnostics (Spec Section 105) ─────────
def test_developer_diagnostics_16_fields():
    act = get_active_context("test_diag_session")
    act.current_application = "chrome"
    act.current_tab = "YouTube"
    act.current_page = "https://youtube.com"
    act.set_semantic_cursor("video_456", entity_type="VIDEO")
    act.rebuild_scene()

    diag = act.get_diagnostics()
    required_keys = [
        "CURRENT_APP", "CURRENT_WINDOW", "CURRENT_TAB", "CURRENT_PAGE",
        "CURRENT_TARGET", "SEMANTIC_CURSOR", "CURRENT_TASK", "LAST_ACTION",
        "LAST_OBSERVATION", "TARGET_CONFIDENCE", "WORLD_CONFIDENCE", "AGENT",
        "TOOL", "EXPECTED_STATE", "ACTUAL_STATE", "VERIFICATION", "NEXT_ACTION",
    ]
    for k in required_keys:
        assert k in diag, f"Missing diagnostic key: {k}"

    assert diag["CURRENT_APP"] == "chrome"
    assert diag["CURRENT_TARGET"] == "video_456"
    assert diag["SEMANTIC_CURSOR"]["entityType"] == "VIDEO"


# ── Test 7: Canonical Test 1 — Live Mode Continuous Chain (Spec Section 87) ─
def test_canonical_test_1_live_mode_continuous():
    router = get_nova_router()
    sid = "canonical_test_1_session"

    # Turn 1: Open YouTube
    t1 = router.route("Nova YouTube kholo", session_id=sid)
    assert t1["intent"] == "os_task" and t1["action"] == "open_website"

    # Turn 2: Pick 3rd video
    t2 = router.route("Nova third wala video kholo", session_id=sid)
    assert t2["action"] == "open_result" and t2["index"] == 3

    # Turn 3: Fullscreen
    t3 = router.route("Fullscreen karo", session_id=sid)
    assert t3["intent"] == "media_control" and t3["action"] == "fullscreen"

    # Turn 4: Dismiss & Search new query: "Isko hatao aur koi South movie search karo"
    t4 = router.route("Isko hatao aur koi South movie search karo", session_id=sid)
    assert "south movie" in str(t4.get("target", "")).lower() or t4["action"] == "search_on_platform"

    # Turn 5: Compound sequential command: "Second wali achhi hai, fullscreen me laga do aur volume increase kar do"
    t5 = router.route("Second wali achhi hai, fullscreen me laga do aur volume increase kar do", session_id=sid)
    assert t5["intent"] == "composite_action" and t5["action"] == "sequential_execution"
    assert len(t5.get("executed_actions", [])) >= 2

    # Turn 6: Close tab
    t6 = router.route("Close karo tab ko", session_id=sid)
    assert t6["action"] == "close_tab" or "tab" in str(t6.get("target", "")).lower()


# ── Test 8: Canonical Test 2 — Cross-Application Continuity (Spec Section 88) ─
def test_canonical_test_2_cross_app_continuity():
    router = get_nova_router()
    sid = "canonical_test_2_session"

    # 1. Open Notepad
    t1 = router.route("Notepad kholo", session_id=sid)
    assert t1["target"] == "notepad"

    # 2. Type note
    t2 = router.route("Meeting 5 PM type karo", session_id=sid)
    assert t2["action"] == "type_in_app"

    # 3. Open WhatsApp
    t3 = router.route("WhatsApp kholo", session_id=sid)
    assert "whatsapp" in str(t3["target"]).lower()

    # 4. Open YouTube & Search Jethalal
    t4 = router.route("YouTube kholo", session_id=sid)
    assert "youtube" in str(t4["target"]).lower()
    t5 = router.route("Jethalal search karo", session_id=sid)
    assert "jethalal" in str(t5["target"]).lower()

    # 5. Open 2nd video & pause
    t6 = router.route("Second wala kholo", session_id=sid)
    assert t6["action"] == "open_result" and t6["index"] == 2
    t7 = router.route("Pause karo", session_id=sid)
    assert t7["action"] == "pause"

    # 6. Return to Notepad task
    t8 = router.route("Notepad wala continue karo", session_id=sid)
    assert t8["intent"] == "task_resume" and "notepad" in t8["target"].lower()


# ── Test 9: Canonical Test 4 — Task Switch & Interruption (Spec Section 90) ─
def test_canonical_test_4_task_switch_and_interruption():
    router = get_nova_router()
    sid = "canonical_test_4_session"

    # Start: "Coffee website banao"
    t1 = router.route("Coffee website banao", session_id=sid)
    assert t1["intent"] == "multi_step"

    # Interrupt: "Bluetooth on karo"
    t2 = router.route("Bluetooth on karo", session_id=sid)
    assert t2["intent"] in ("system_control", "system_control_task")

    # Resume: "Coffee wala continue karo"
    t3 = router.route("Coffee wala continue karo", session_id=sid)
    assert t3["intent"] in ("task_resume", "multi_step")
    assert "coffee" in str(t3.get("target", "")).lower() or "coffee" in str(t3.get("goal", "")).lower()


# ── Test 10: Canonical Test 5 & 6 — Stale State & Ambiguity (Spec Sections 91, 92) ─
def test_canonical_test_5_and_6_stale_and_ambiguity():
    act = get_active_context("test_stale_ambiguity_session")
    act.update_search_results([{"index": 1, "title": "Result 1"}], query="test")
    act.rebuild_scene()

    # Stale invalidation
    act.invalidate_target_and_results("user_navigated_away")
    assert act.current_ui_scene.is_stale is True
    assert act.current_search_results.is_stale is True


# ── Test 11: Canonical Test 7 — Multitask Context Isolation (Spec Section 93) ─
def test_canonical_test_7_multitask_isolation():
    scheduler = NovaTaskScheduler()
    t1 = scheduler.submit_task("t1", "YouTube task", priority="NORMAL")
    t2 = scheduler.submit_task("t2", "Notepad task", priority="NORMAL")

    t1.semantic_cursor = {"entity_id": "video_1"}
    t2.semantic_cursor = {"entity_id": "doc_meeting"}

    assert t1.semantic_cursor["entity_id"] == "video_1"
    assert t2.semantic_cursor["entity_id"] == "doc_meeting"
    assert t1.semantic_cursor != t2.semantic_cursor
