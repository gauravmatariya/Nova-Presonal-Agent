"""
NOVA Cognitive Intelligence 2.0 — Comprehensive Verification Suite
==================================================================
Tests all 13 core cognitive capabilities and specification benchmarks:
  1. Direct continuation ("Coffee website banao" -> "Banao")
  2. Multi-turn requirement accumulation (Dark theme, responsive, animation)
  3. Requirement correction ("Blue theme" -> "Nahi black karo")
  4. Multi-turn entity chain & pronoun resolution ("CD folder" -> "usko" -> "usme" -> "run" -> "fix" -> "test")
  5. Goal stack & task interruption (Goal A -> side query -> resume Goal A)
  6. Entity memory graph traversal & relations
  7. Temporal reasoning ("Kal jo website banayi thi")
  8. Referent resolution engine with 11-dimension candidate scoring
  9. Agent strategy learning & failure memory
  10. Context quality gate & completeness scoring
  11. Active resource graph locks
  12. Memory conflict resolution hierarchy
  13. Master planner handshake & state machine transitions
"""

import os
import sys
import time
import pytest
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).parent
sys.path.insert(0, str(backend_dir))
sys.path.insert(0, str(backend_dir / "modules"))

from modules.nova_context_engine import (
    get_target_memory,
    ActiveContext,
    ConversationState,
    GoalNode,
    GoalStack,
    TaskNode,
    TaskStack,
    ActiveResourceGraph,
)
from modules.nova_entity_graph import (
    get_entity_graph,
    EntityType,
    RelationType,
)
from modules.nova_referent_resolver import (
    get_referent_resolver,
    ReferentCandidate,
)
from modules.nova_context_assembler import (
    get_context_assembler,
    ContextPacket,
    SharedTaskBlackboard,
)
from modules.nova_conversation_engine import (
    get_conversation_engine,
    ConversationContext,
)
from modules.nova_router import get_nova_router
from modules.nova_task_resume_engine import save_task_episode, get_resume_engine
from modules.memory import (
    MemoryManager,
    MemoryType,
    AgentStrategyMemoryStore,
)


def test_1_direct_continuation():
    """TEST 1: User says 'Coffee website banao' -> 'Banao'. Continues active goal without asking 'Kya banao?'"""
    router = get_nova_router()
    sess = f"sess_cont_{int(time.time()*1000)}"

    # Turn 1: Initial Goal
    r1 = router.route("Mere liye coffee ki website banao", session_id=sess)
    assert r1.get("intent") == "multi_step"
    assert "coffee" in (r1.get("goal") or "").lower()

    # Turn 2: Pure continuation
    r2 = router.route("Banao.", session_id=sess)
    assert r2.get("intent") == "multi_step", f"Expected multi_step but got {r2.get('intent')}"
    assert "coffee" in (r2.get("goal") or "").lower(), f"Expected coffee goal but got {r2.get('goal')}"

    # Verify conversation state is tracked
    tm = get_target_memory()
    ctx = tm.get_active_context(sess)
    assert ctx.current_goal != ""
    assert ctx.conversation_state in (ConversationState.GOAL_ESTABLISHED, ConversationState.PLANNING, ConversationState.EXECUTING, ConversationState.FOLLOW_UP)


def test_2_multi_turn_requirement_accumulation():
    """TEST 2: Requirements accumulate across turns without dropping earlier constraints."""
    router = get_nova_router()
    sess = f"sess_accum_{int(time.time()*1000)}"

    # Turn 1: Initial goal
    router.route("Coffee website banao", session_id=sess)

    # Turn 2: Requirement 1
    r2 = router.route("Dark theme rakhna", session_id=sess)
    assert "dark theme" in [r.lower() for r in r2.get("requirements", [])]

    # Turn 3: Requirement 2
    r3 = router.route("Responsive bhi", session_id=sess)
    reqs = [r.lower() for r in r3.get("requirements", [])]
    assert any("dark" in r for r in reqs)
    assert any("responsive" in r for r in reqs)

    # Turn 4: Final continuation
    r4 = router.route("Banao", session_id=sess)
    assert r4.get("intent") == "multi_step"
    goal_str = (r4.get("goal") or "").lower()
    assert "coffee" in goal_str
    assert "dark" in goal_str
    assert "responsive" in goal_str


def test_3_requirement_correction():
    """TEST 3: Correction 'Blue nahi black karo' overrides earlier requirement."""
    router = get_nova_router()
    sess = f"sess_corr_{int(time.time()*1000)}"

    router.route("Portfolio website banao", session_id=sess)
    router.route("Blue theme rakho", session_id=sess)
    r_corr = router.route("Blue nahi black karo", session_id=sess)

    # Check that blue is removed and black is present
    tm = get_target_memory()
    ctx = tm.get_active_context(sess)
    reqs_lower = [r.lower() for r in ctx.requirements]
    assert any("black" in r for r in reqs_lower)
    assert not any("blue" in r for r in reqs_lower)

    # Final execution
    r_fin = router.route("Banao", session_id=sess)
    fin_goal = (r_fin.get("goal") or "").lower()
    assert "black" in fin_goal
    assert "blue" not in fin_goal


def test_4_entity_chain_and_pronoun_resolution():
    """TEST 4: 'CD folder banao' -> 'Usko VS Code me kholo' -> 'Usme calculator code likho' -> 'Run karo' -> 'Fix error' -> 'Test karo'."""
    router = get_nova_router()
    sess = f"sess_chain_{int(time.time()*1000)}"
    tm = get_target_memory()

    # Step 1: Create folder CD
    router.route("Desktop par CD folder banao", session_id=sess)
    ctx = tm.get_active_context(sess)
    assert "cd" in (ctx.current_folder or ctx.current_target).lower()

    # Step 2: "Usko VS Code me kholo"
    r2 = router.route("Usko VS Code me kholo", session_id=sess)
    # The folder CD must be bound to VS Code
    target2 = (r2.get("target") or r2.get("goal") or "").lower()
    assert "cd" in target2 or "code" in target2

    # Step 3: "Usme calculator ka code likho"
    r3 = router.route("Usme calculator ka code likho", session_id=sess)
    assert r3.get("intent") == "multi_step"
    assert "calculator" in (r3.get("goal") or "").lower()

    # Step 4: "Run karo"
    r4 = router.route("Run karo", session_id=sess)
    assert r4.get("intent") in ("multi_step", "system_command", "run")
    assert "calculator" in (r4.get("goal") or r4.get("target") or "").lower() or "cd" in (r4.get("goal") or r4.get("target") or "").lower()

    # Step 5: "Error fix karo"
    r5 = router.route("Error fix karo", session_id=sess)
    assert "fix" in (r5.get("goal") or "").lower()

    # Step 6: "Ab test karo"
    r6 = router.route("Ab test karo", session_id=sess)
    assert "test" in (r6.get("goal") or "").lower()


def test_5_goal_stack_and_interruption():
    """TEST 5: Hierarchical GoalStack preserves parent goal during side questions."""
    sess = f"sess_stack_{int(time.time()*1000)}"
    tm = get_target_memory()
    ctx = tm.get_active_context(sess)

    # Push primary goal
    g1 = ctx.push_goal("Create coffee website", goal_type="creation")
    assert ctx.current_goal == "Create coffee website"
    assert ctx.goal_stack.peek().goal_id == g1.goal_id

    # User interrupts with side question
    ctx.pause_task("Create coffee website")
    assert ctx.status == "PAUSED"
    assert ctx.conversation_state == ConversationState.INTERRUPTED

    # Side task pushed
    g2 = ctx.push_goal("Check Bluetooth status", goal_type="system")
    assert ctx.current_goal == "Check Bluetooth status"

    # Answer side task and pop
    popped = ctx.pop_goal()
    assert popped.goal_text == "Check Bluetooth status"

    # Resume primary task
    resumed = ctx.resume_task("coffee")
    assert "coffee" in resumed.lower()
    assert ctx.status == "ACTIVE"
    assert ctx.conversation_state == ConversationState.RESUMING


def test_6_entity_memory_graph_traversal():
    """TEST 6: EntityGraph allows multi-relational queries and candidate search."""
    eg = get_entity_graph()

    # Add entities
    user = eg.add_entity(entity_type=EntityType.PERSON, name="Boss")
    project = eg.add_entity(entity_type=EntityType.PROJECT, name="CoffeeShop")
    folder = eg.add_entity(entity_type=EntityType.FOLDER, name="src", attributes={"resource_path": "C:/Projects/CoffeeShop/src"})
    file_node = eg.add_entity(entity_type=EntityType.CODE_FILE, name="app.py", attributes={"resource_path": "C:/Projects/CoffeeShop/src/app.py"})
    app_node = eg.add_entity(entity_type=EntityType.APPLICATION, name="Visual Studio Code")

    # Add relations
    eg.add_relation(user.entity_id, RelationType.OWNS, project.entity_id)
    eg.add_relation(project.entity_id, RelationType.CONTAINS, folder.entity_id)
    eg.add_relation(folder.entity_id, RelationType.CONTAINS, file_node.entity_id)
    eg.add_relation(project.entity_id, RelationType.OPENED_IN, app_node.entity_id)

    # Query relations
    contains_nodes = eg.find_connected(project.entity_id, relation_type=RelationType.CONTAINS)
    assert any(n.name == "src" for n in contains_nodes)

    opened_in_apps = eg.find_connected(project.entity_id, relation_type=RelationType.OPENED_IN)
    assert any("Visual Studio Code" in n.name for n in opened_in_apps)

    # Candidate query
    candidates = eg.query_candidates("CoffeeShop app")
    assert len(candidates) > 0
    best_cand, score = candidates[0]
    assert "coffee" in best_cand.name.lower()


def test_7_temporal_reasoning():
    """TEST 7: Resolves 'Kal jo website banayi thi' against historical episode."""
    # Save a past episode simulating yesterday
    episode_id = f"ep_yesterday_{int(time.time())}"
    save_task_episode(
        goal="Organic Coffee Roasters Landing Page",
        task_name="Coffee Roasters Landing",
        status="SUCCESS",
        domain="CODE",
        project_path="C:\\Users\\gaura\\Desktop\\CoffeeWeb",
        files_created=["index.html", "style.css"],
        result_summary="SUCCESS",
        known_issues=[],
        unfinished_steps=[],
        verification_status="VERIFIED_SUCCESS",
        session_id="past_session_yesterday",
        episode_id=episode_id,
    )

    router = get_nova_router()
    sess = f"sess_temporal_{int(time.time()*1000)}"
    r = router.route("Kal coffee website banayi thi uska hero section change karo", session_id=sess)
    assert r.get("intent") == "multi_step"
    assert "coffee" in (r.get("goal") or "").lower()


def test_8_candidate_scoring_arbitration():
    """TEST 8: ReferentResolutionEngine scores candidates on 11 dimensions."""
    resolver = get_referent_resolver()
    ctx = ActiveContext(session_id="test_scoring")
    ctx.current_file = "C:/Projects/Coffee/app.py"
    ctx.current_project = "Coffee"
    ctx.current_application = "Visual Studio Code"

    # High confidence resolution for "isko" when active file exists
    res = resolver.resolve("isko run karo", ctx, action_hint="run")
    assert not res.clarification_needed
    assert "app.py" in res.resolved_target
    assert res.confidence >= 0.70

    # Ambiguous resolution when context is empty
    empty_ctx = ActiveContext(session_id="empty_sess")
    res_ambig = resolver.resolve("isko run karo", empty_ctx)
    assert res_ambig.clarification_needed or res_ambig.confidence < 0.60


def test_9_agent_strategy_learning():
    """TEST 9: Operational strategy learning records success/failure and prefers known-good method."""
    mm = MemoryManager()
    agent = "web_browsing_agent"
    domain = "WEB"
    tool = "web_search"

    # Strategy 1 fails twice
    mm.record_agent_strategy(agent, domain, tool, strategy="css_selector", success=False, error="ElementNotFound")
    mm.record_agent_strategy(agent, domain, tool, strategy="css_selector", success=False, error="ElementNotFound")

    # Strategy 2 succeeds 3 times
    mm.record_agent_strategy(agent, domain, tool, strategy="accessibility_tree", success=True)
    mm.record_agent_strategy(agent, domain, tool, strategy="accessibility_tree", success=True)
    mm.record_agent_strategy(agent, domain, tool, strategy="accessibility_tree", success=True)

    # Preferred strategy should be accessibility_tree
    best_strat = mm.get_preferred_agent_strategy(agent, domain, tool)
    assert best_strat == "accessibility_tree"


def test_10_context_quality_gate():
    """TEST 10: ContextQualityGate computes completeness score and flags missing goals."""
    casm = get_context_assembler()

    # Complete packet
    complete_pkt = ContextPacket(
        current_request="Coffee website banao",
        active_goal="Coffee website creation",
        active_task="init_project",
        project_context={"project_path": "C:/Projects/Coffee", "environment": "vscode"},
        world_state={"foreground_app": "Code"},
    )
    score, is_suff, clarif = casm.quality_gate.evaluate(complete_pkt)
    assert score >= 0.65
    assert is_suff is True
    assert clarif is None

    # Incomplete packet (empty goal and empty request)
    empty_pkt = ContextPacket(current_request="", active_goal="")
    score_empty, is_suff_empty, clarif_empty = casm.quality_gate.evaluate(empty_pkt)
    assert score_empty < 0.65
    assert is_suff_empty is False
    assert clarif_empty is not None


def test_11_active_resource_graph_locks():
    """TEST 11: ActiveResourceGraph manages mutually exclusive locks across tasks."""
    res_graph = ActiveResourceGraph()

    # Task 1 acquires keyboard lock
    assert res_graph.acquire("system", "keyboard", owner_id="task_1") is True
    # Task 2 cannot acquire while locked
    assert res_graph.acquire("system", "keyboard", owner_id="task_2") is False

    # Check lock status
    locked, owner = res_graph.is_locked("system", "keyboard")
    assert locked is True
    assert owner == "task_1"

    # Task 1 releases lock
    assert res_graph.release("system", "keyboard", owner_id="task_1") is True

    # Now Task 2 can acquire
    assert res_graph.acquire("system", "keyboard", owner_id="task_2") is True


def test_12_conflict_resolution_hierarchy():
    """TEST 12: Conflict resolution obeys hierarchy (world_state > correction > verified > conversation > semantic)."""
    mm = MemoryManager()

    candidates = [
        {"source": "semantic", "value": "Blue theme", "timestamp": time.time() - 7200},
        {"source": "conversation", "value": "Yellow theme", "timestamp": time.time() - 3600},
        {"source": "user_correction", "value": "Black theme", "timestamp": time.time() - 60},
    ]

    best = mm.resolve_memory_conflict(candidates)
    assert best["value"] == "Black theme"
    assert best["source"] == "user_correction"

    # If world_state exists, it wins over user_correction
    candidates.append({"source": "world_state", "value": "Dark mode active in OS", "timestamp": time.time()})
    best2 = mm.resolve_memory_conflict(candidates)
    assert best2["source"] == "world_state"


def test_13_master_planner_handshake_and_blackboard():
    """TEST 13: SharedTaskBlackboard coordinates agent state, evidence, and verification."""
    bb = SharedTaskBlackboard(goal="Create coffee website", goal_id="goal_test_123")

    # Post agent status
    bb.update_agent_status("developer_agent", "BUSY")
    view = bb.get_agent_view("developer_agent")
    assert view["my_state"] == "BUSY"

    # Post artifact
    bb.post_artifact("developer_agent", {"name": "index.html", "path": "/src/index.html"})
    assert len(bb.artifacts) == 1
    assert bb.artifacts[0]["name"] == "index.html"

    # Post evidence & verification
    bb.post_evidence("task_1", {"output": "Compiled successfully", "exit_code": 0})
    bb.post_verification("task_1", {"verified": True, "method": "unit_test"})
    assert len(bb.evidence) == 1
    assert len(bb.verification_records) == 1
    assert bb.verification_records[0]["verified"] is True
