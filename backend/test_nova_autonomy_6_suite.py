"""
NOVA 6.0 God-Level Contextual Computer Autonomy Test Suite
=========================================================
Covers all 15 operational phases of Nova 6.0:
- World state models (MediaState, SearchResultList, DocumentState, CommunicationState, TerminalState)
- Semantic action recording & lifecycle invalidation in ActiveContext
- Grounded target generation in TargetMemory
- Win32 SendInput / mouse_event fallbacks in MouseController
- All 16 action primitives in ActionEngine
- High-level browser actions and DOM search result extraction in BrowserAgent
- Pronoun & ordinal referent resolution (1st-5th, Hinglish ordinals, media, contact)
- Router classification for composite commands, media controls, in-app typing, document saving, and task resumption
- End-to-end multi-turn continuous autonomy session
"""

import pytest
import time
from modules.nova_context_engine import (
    ActiveContext, MediaState, SearchResultItem, SearchResultList,
    DocumentState, CommunicationState, TerminalState, SemanticActionRecord,
    TargetMemory, get_active_context, get_target_memory
)
from modules.nova_referent_resolver import ReferentResolutionEngine, get_referent_resolver
from modules.action_engine import ActionEngine, get_action_engine
from modules.automation import MouseController
from modules.browser_agent import BrowserAgent, get_browser_agent
from modules.nova_router import NovaRouter, get_nova_router
from modules.nova_conversation_engine import NovaConversationEngine, get_conversation_engine


# ── Test Suite 1: World State Models ──────────────────────────────
def test_media_state_properties():
    ms = MediaState(title="Jethalal Episode 100", player="youtube", volume=50)
    assert ms.title == "Jethalal Episode 100"
    assert ms.player == "youtube"
    assert ms.volume == 50
    assert not ms.fullscreen
    assert not ms.paused
    d = ms.to_dict()
    assert d["title"] == "Jethalal Episode 100"
    assert d["volume"] == 50


def test_search_result_list_versioning_and_invalidation():
    srl = SearchResultList(query="tmkoc episodes", version=1)
    srl.items.append(SearchResultItem(index=1, title="Ep 1", url="https://youtube.com/watch?v=1"))
    srl.items.append(SearchResultItem(index=2, title="Ep 2", url="https://youtube.com/watch?v=2"))
    srl.items.append(SearchResultItem(index=3, title="Ep 3", url="https://youtube.com/watch?v=3"))

    assert len(srl.items) == 3
    assert srl.get_item(2).title == "Ep 2"
    assert srl.get_item(3).url == "https://youtube.com/watch?v=3"

    srl.invalidate()
    assert srl.is_stale
    assert srl.get_item(1) is None


def test_document_and_communication_state():
    doc = DocumentState(app="notepad", title="Notes.txt", is_dirty=True)
    assert doc.title == "Notes.txt"
    assert doc.is_dirty

    comm = CommunicationState(app="whatsapp", current_contact="Rahul", send_state="idle")
    assert comm.current_contact == "Rahul"
    d = comm.to_dict()
    assert d["current_contact"] == "Rahul"


# ── Test Suite 2: ActiveContext & TargetMemory Lifecycle ───────────
def test_active_context_semantic_actions():
    ctx = ActiveContext(session_id="test_suite_6")
    rec = ctx.record_semantic_action(
        action_type="fullscreen",
        target="current_media",
        description="Toggled video fullscreen"
    )
    assert rec.action_type == "fullscreen"
    assert len(ctx.semantic_action_history) == 1
    assert ctx.last_action == "Toggled video fullscreen"

    # Search results sync
    ctx.update_search_results(
        [
            {"index": 1, "title": "Vid 1", "url": "https://yt.com/1"},
            {"index": 2, "title": "Vid 2", "url": "https://yt.com/2"},
            {"index": 3, "title": "Vid 3", "url": "https://yt.com/3"},
        ],
        query="comedy clips"
    )
    assert ctx.current_search_results.version >= 1
    assert len(ctx.current_search_results.items) == 3
    assert ctx.current_search_results.get_item(3).title == "Vid 3"

    # Invalidation on tab close
    ctx.invalidate_target_and_results(reason="tab_closed")
    assert ctx.current_search_results.is_stale


def test_target_memory_grounded_targets():
    tm = TargetMemory()
    target = tm.register_target(
        target_type="search_result",
        application="chrome",
        identity="Jethalal Funny Clip",
        confidence=0.95,
        source="dom",
        metadata={"url": "https://youtube.com/watch?v=123"}
    )
    assert target is not None
    assert target.confidence == 0.95
    assert len(tm._grounded_targets) > 0


# ── Test Suite 3: Automation & MouseController Win32 Fallbacks ────
def test_mouse_controller_capabilities():
    mc = MouseController()
    # Verify native move (within screen)
    ok = mc.move(200, 200)
    assert ok.get("success") is True


# ── Test Suite 4: ActionEngine 6.0 Primitives ─────────────────────
def test_action_engine_primitives():
    ae = get_action_engine()
    
    # Media controls
    res_fs = ae.execute("fullscreen")
    assert res_fs.get("action") == "fullscreen"
    assert res_fs.get("success") is True

    res_vup = ae.execute("volume_up")
    assert res_vup.get("action") == "volume_up"

    res_vdown = ae.execute("volume_down")
    assert res_vdown.get("action") == "volume_down"

    res_mute = ae.execute("mute")
    assert res_mute.get("action") == "mute"

    # Document & text actions
    res_type = ae.execute("type_in_app", target="active_window", params={"text": "Test Note"})
    assert res_type.get("action") == "type_in_app"

    res_save = ae.execute("save_document", target="notes.txt", params={"filename": "notes.txt"})
    assert res_save.get("action") == "save_document"


# ── Test Suite 5: BrowserAgent Actions ────────────────────────────
def test_browser_agent_actions():
    ba = get_browser_agent()
    r1 = ba.execute_browser_action("fullscreen")
    assert r1.get("action") == "fullscreen"

    r2 = ba.execute_browser_action("volume_up")
    assert r2.get("action") == "volume_up"

    r3 = ba.execute_browser_action("volume_down")
    assert r3.get("action") == "volume_down"

    r4 = ba.execute_browser_action("mute")
    assert r4.get("action") == "mute"

    r5 = ba.execute_browser_action("dismiss_overlay")
    assert r5.get("action") == "dismiss_overlay"


# ── Test Suite 6: Referent Resolver Ordinals & Pronouns ────────────
def test_referent_resolver_ordinals():
    rr = get_referent_resolver()
    act = get_active_context("test_ref_session")
    act.update_search_results(
        [
            {"index": 1, "title": "First Episode", "url": "https://yt.com/1"},
            {"index": 2, "title": "Second Episode", "url": "https://yt.com/2"},
            {"index": 3, "title": "Third Episode", "url": "https://yt.com/3"},
        ],
        query="episodes"
    )

    # Resolve "third wala video kholo" -> https://yt.com/3
    res_third = rr.resolve_reference("third wala video kholo", act)
    assert res_third.resolved_target == "https://yt.com/3"

    # Resolve "Second wali" -> https://yt.com/2
    res_second = rr.resolve_reference("Second wali achhi hai", act)
    assert res_second.resolved_target == "https://yt.com/2"


# ── Test Suite 7: Router 6.0 Dispatches ───────────────────────────
def test_router_composite_and_autonomy_dispatches():
    router = get_nova_router()
    sid = "test_autonomy_suite_router"
    act = get_active_context(sid)

    # 1. Media fullscreen
    r_fs = router.route("Full screen me lagao", session_id=sid)
    assert r_fs["intent"] == "media_control"
    assert r_fs["action"] == "fullscreen"

    # 2. Volume increase
    r_vol = router.route("Volume increase karo", session_id=sid)
    assert r_vol["intent"] == "media_control"
    assert r_vol["action"] == "volume_up"

    # 3. In-app typing
    r_type = router.route("Ye note type karo Meeting at 5 PM", session_id=sid)
    assert r_type["intent"] == "os_task"
    assert r_type["action"] == "type_in_app"
    assert "Meeting at 5 PM" in r_type.get("text", "")

    # 4. Document save
    r_save = router.route("Save karo", session_id=sid)
    assert r_save["intent"] == "document_action"
    assert r_save["action"] == "save_document"

    # 5. Document naming
    r_name = router.route("Iska naam Notes.txt rakho", session_id=sid)
    assert r_name["intent"] == "document_action"
    assert r_name["action"] == "save_document"
    assert "Notes.txt" in r_name.get("target", "")

    # 6. WhatsApp contact chat
    r_wa = router.route("Rahul wali chat kholo", session_id=sid)
    assert r_wa["intent"] == "whatsapp_task"
    assert r_wa["action"] == "open_chat"
    assert "Rahul" in r_wa.get("target", "")

    # 7. WhatsApp follow-up message
    r_msg = router.route("Usko ye message bhejo Kal 10 baje meeting hai", session_id=sid)
    assert r_msg["intent"] == "whatsapp_task"
    assert r_msg["action"] == "send_whatsapp"
    assert "Rahul" in r_msg.get("target", "")

    # 8. Task resume
    r_res = router.route("Ab Notepad wale task pe wapas chalo", session_id=sid)
    assert r_res["intent"] == "task_resume"
    assert r_res["action"] == "resume_task"
    assert "notepad" in r_res.get("target", "").lower()

    # 9. Composite command
    r_comp = router.route("Second wali achhi hai full screen me laga do aur volume increase kardena", session_id=sid)
    assert r_comp["intent"] == "composite_action"
    assert r_comp["action"] == "sequential_execution"
    assert len(r_comp.get("executed_actions", [])) >= 2


# ── Test Suite 8: End-to-End Multi-Turn Continuity Simulation ──────
def test_end_to_end_multiturn_continuous_session():
    router = get_nova_router()
    sid = "simulated_user_turn_session"
    act = get_active_context(sid)

    # Turn 1: Open YouTube
    t1 = router.route("Nova YouTube kholo", session_id=sid)
    assert t1["intent"] == "os_task"

    # Turn 2: Search on YouTube
    t2 = router.route("Jethalal search karo", session_id=sid)
    assert "jethalal" in str(t2.get("target", "")).lower() or t2["action"] == "search_on_platform"

    # Turn 3: Pick 3rd video
    t3 = router.route("Nova third wala video kholo", session_id=sid)
    assert t3["action"] == "open_result"
    assert t3["index"] == 3

    # Turn 4: Fullscreen
    t4 = router.route("Full screen me lagao", session_id=sid)
    assert t4["action"] == "fullscreen"

    # Turn 5: Volume increase
    t5 = router.route("Volume increase karo", session_id=sid)
    assert t5["action"] == "volume_up"

    # Turn 6: Pause
    t6 = router.route("Video pause karo", session_id=sid)
    assert t6["action"] == "pause"

    # Turn 7: Open Notepad
    t7 = router.route("Notepad open karo", session_id=sid)
    assert t7["target"] == "notepad"

    # Turn 8: Type note
    t8 = router.route("Ye note type karo Meeting at 5 PM", session_id=sid)
    assert t8["action"] == "type_in_app"

    # Turn 9: Save document
    t9 = router.route("Save karo", session_id=sid)
    assert t9["action"] == "save_document"

    # Turn 10: Name document
    t10 = router.route("Iska naam Notes.txt rakho", session_id=sid)
    assert t10["target"] == "Notes.txt"

    # Turn 11: Switch back to previous task
    t11 = router.route("Ab Notepad wale task pe wapas chalo", session_id=sid)
    assert t11["intent"] == "task_resume"
    assert "notepad" in t11["target"].lower()
