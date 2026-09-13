"""
NOVA Cognitive Operating System 5.0 — Ultimate Intelligence Test Suite
═════════════════════════════════════════════════════════════════════
Comprehensive test suite validating all 16 specification requirements:
  1. Live World Model 5.0 & Delta Event Stream (Spec Sec 2, 3, 4)
  2. Reality Rule: World State Always Wins Over Memory (Spec Sec 3)
  3. Goal Arbitration & Structured Goal Stack (Spec Sec 5, 6)
  4. LIFO Goal Preemption & Automatic Goal Resumption (Spec Sec 5, 6, 28)
  5. User Intent Simulation & Diagnostic Logging (Spec Sec 7, 15)
  6. Goal vs. Entity Disambiguation (Spec Sec 8)
  7. Predictive Next-Step Planning & Authorization Boundary (Spec Sec 9)
  8. Plan Branching & Recovery Routes (Spec Sec 10)
  9. Strategy Memory & Bayesian Learning (Spec Sec 11, 38, 50)
 10. Procedural Memory & Reusable Runbooks (Spec Sec 49)
 11. Self-Healing & 17-Type Failure Taxonomy (Spec Sec 12, 13)
 12. Loop Detection & Repetition Guard (Spec Sec 14)
 13. Autonomous Execution Budget (Spec Sec 56)
 14. System Health Graph & 15 Subsystems (Spec Sec 51, 52)
 15. Proactive Diagnostics & Strategy Switching (Spec Sec 53)
 16. Full 20-Step Cognitive Operating Loop (Spec Sec 1, 65, 73)
"""

import sys
import time
import pytest
from pathlib import Path

# Add backend and backend/modules to sys.path
_BACKEND_DIR = Path(__file__).resolve().parent
_MODULES_DIR = _BACKEND_DIR / "modules"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))
if str(_MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(_MODULES_DIR))

from modules.nova_world_state import get_world_state, DeltaType, WorldState
from modules.nova_goal_arbitrator import get_goal_arbitrator, GoalType, GoalStatus
from modules.nova_intent_simulator import get_intent_simulator, GoalVsEntityDisambiguator, UserBehaviorModel
from modules.nova_self_healing import get_self_healing_engine, FailureType, AutonomousBudget, LoopDetector
from modules.nova_strategy_memory import get_strategy_memory, get_procedural_memory, get_correction_memory
from modules.nova_system_health import get_system_health_graph, Subsystem, HealthState
from modules.nova_predictive_planner import get_predictive_planner, TaskDagGraph, PlanBranchType
from modules.nova_cognitive_loop import get_cognitive_loop


# ═════════════════════════════════════════════════════════════════════
# 1. Live World Model 5.0 & Delta Event Stream (Spec Sec 2, 4)
# ═════════════════════════════════════════════════════════════════════
def test_world_model_dimensions_and_deltas():
    ws_model = get_world_state()
    snapshot = ws_model.snapshot()
    
    # Verify 21 categories are represented
    assert hasattr(snapshot, "applications")
    assert hasattr(snapshot, "windows")
    assert hasattr(snapshot, "processes")
    assert hasattr(snapshot, "browsers")
    assert hasattr(snapshot, "tabs")
    assert hasattr(snapshot, "urls")
    assert hasattr(snapshot, "files")
    assert hasattr(snapshot, "folders")
    assert hasattr(snapshot, "projects")
    assert hasattr(snapshot, "workspaces")
    assert hasattr(snapshot, "terminals")
    assert hasattr(snapshot, "databases")
    assert hasattr(snapshot, "devices")
    assert hasattr(snapshot, "network")
    assert hasattr(snapshot, "services")
    assert hasattr(snapshot, "clipboard")
    assert hasattr(snapshot, "foreground_window")
    assert hasattr(snapshot, "keyboard_state")
    assert hasattr(snapshot, "mouse_state")
    assert hasattr(snapshot, "active_tasks")
    assert hasattr(snapshot, "agents")

    # Record event-driven delta
    delta = ws_model.record_delta(
        delta_type=DeltaType.APP_OPENED,
        entity_id="notepad.exe",
        details={"pid": 1234, "title": "Untitled - Notepad"},
    )
    assert delta.delta_type == DeltaType.APP_OPENED
    assert delta.entity_id == "notepad.exe"
    
    recent = ws_model.get_recent_deltas(10)
    assert any(d.entity_id == "notepad.exe" for d in recent)


# ═════════════════════════════════════════════════════════════════════
# 2. Reality Rule: World State Always Wins Over Memory (Spec Sec 3)
# ═════════════════════════════════════════════════════════════════════
def test_world_state_wins_over_memory():
    ws_model = get_world_state()
    
    # Scenario: Memory assumes an app is running, but physical world detects closed
    res = ws_model.reconcile_with_memory(
        memory_target="NonExistentDummyApp12345",
        memory_state={"open": True},
    )
    assert res["divergence"] is True
    assert res["winner"] == "world"
    assert res["world_state"] == "CLOSED"
    assert res["recovery_required"] is True
    assert res["recovery_action"] == "open_app"


# ═════════════════════════════════════════════════════════════════════
# 3. Goal Arbitration & Structured Goal Stack (Spec Sec 5, 6)
# ═════════════════════════════════════════════════════════════════════
def test_goal_arbitration_classification_and_stack():
    arbitrator = get_goal_arbitrator()
    
    # Classify goals
    gtype_temp, _ = arbitrator.classify_goal_intent("Bluetooth on karo")
    assert gtype_temp == GoalType.TEMPORARY_GOAL.value

    gtype_bg, _ = arbitrator.classify_goal_intent("Download dataset in background")
    assert gtype_bg == GoalType.BACKGROUND_GOAL.value

    gtype_main, _ = arbitrator.classify_goal_intent("Build coffee shop website")
    assert gtype_main == GoalType.MAIN_GOAL.value

    # Submit a main goal
    main_g = arbitrator.submit_goal("Build portfolio website", goal_type=GoalType.MAIN_GOAL.value)
    assert main_g.goal_id is not None
    assert arbitrator.get_stack().active_goal.goal_id == main_g.goal_id
    assert main_g.success_criteria is not None


# ═════════════════════════════════════════════════════════════════════
# 4. LIFO Preemption & Automatic Resumption (Spec Sec 5, 6, 28)
# ═════════════════════════════════════════════════════════════════════
def test_goal_preemption_and_lifo_auto_resume():
    arbitrator = get_goal_arbitrator()
    
    # 1. Main task active
    main_g = arbitrator.submit_goal("Main Task: Develop React App", goal_type=GoalType.MAIN_GOAL.value)
    assert arbitrator.get_stack().active_goal.goal_id == main_g.goal_id

    # 2. Urgent temporary interruption arrives
    temp_g = arbitrator.submit_goal("Temporary Task: Mute sound", goal_type=GoalType.TEMPORARY_GOAL.value)
    
    # Main task must be paused and stacked
    stack = arbitrator.get_stack()
    assert stack.active_goal.goal_id == temp_g.goal_id
    assert any(g.goal_id == main_g.goal_id for g in stack.paused_goals)

    # 3. Complete temporary task -> Main task must auto-resume
    arbitrator.complete_goal(temp_g.goal_id)
    assert arbitrator.get_stack().active_goal.goal_id == main_g.goal_id
    assert arbitrator.get_stack().active_goal.user_text == "Main Task: Develop React App"


# ═════════════════════════════════════════════════════════════════════
# 5. User Intent Simulation & Diagnostic Logging (Spec Sec 7, 15)
# ═════════════════════════════════════════════════════════════════════
def test_intent_simulation_and_diagnostic():
    sim = get_intent_simulator()
    
    # "Instagram kholo" -> local desktop application preferred
    res = sim.simulate("Instagram kholo")
    assert res.chosen.intent == "OPEN_APP"
    assert res.chosen.target.lower() == "instagram"
    assert res.chosen.confidence >= 0.90
    
    # Verify diagnostic string matches Spec Section 7 format
    diag = res.diagnostic_string
    assert "INTENT = OPEN_APP" in diag
    assert "TARGET = " in diag and "instagram" in diag.lower()
    assert "CONFIDENCE =" in diag


# ═════════════════════════════════════════════════════════════════════
# 6. Goal vs. Entity Disambiguation (Spec Sec 8)
# ═════════════════════════════════════════════════════════════════════
def test_goal_vs_entity_disambiguation():
    # The named entity "calculator" must NOT dictate action alone
    a1, e1 = GoalVsEntityDisambiguator.disambiguate("calculator kholo")
    assert a1 == "OPEN_APP"
    assert e1 == "calculator"

    a2, e2 = GoalVsEntityDisambiguator.disambiguate("calculator banao")
    assert a2 == "CREATE_PROJECT"
    assert e2 == "calculator"

    a3, e3 = GoalVsEntityDisambiguator.disambiguate("calculator ka code likho")
    assert a3 == "CODING"
    assert e3 == "calculator"

    a4, e4 = GoalVsEntityDisambiguator.disambiguate("calculator par research karo")
    assert a4 == "RESEARCH"
    assert e4 == "calculator"

    a5, e5 = GoalVsEntityDisambiguator.disambiguate("calculator ka bug fix karo")
    assert a5 == "DEBUG"
    assert e5 == "calculator"


# ═════════════════════════════════════════════════════════════════════
# 7. Predictive Planning & Authorization Boundary (Spec Sec 9)
# ═════════════════════════════════════════════════════════════════════
def test_predictive_planning_and_authorization_boundary():
    planner = get_predictive_planner()
    base_tasks = [
        {"task_id": "t1", "description": "Write Python script", "tool": "write_file"},
    ]
    
    enriched = planner.enrich_plan_with_branches_and_predictions(
        "Python calculator banao, run aur test karo",
        base_tasks,
    )
    
    # Must predict RUN and TEST
    descriptions = [t.description.lower() for t in enriched]
    assert any("run" in d for d in descriptions)
    assert any("verify" in d or "test" in d for d in descriptions)

    # Enforce: PREDICTION != AUTHORIZATION
    # Speculative cloud deploy must NOT be auto-authorized
    speculative_tasks = [t for t in enriched if not t.is_authorized]
    assert len(speculative_tasks) > 0
    assert speculative_tasks[0].requires_user_confirmation is True


# ═════════════════════════════════════════════════════════════════════
# 8. Plan Branching & Recovery Paths (Spec Sec 10)
# ═════════════════════════════════════════════════════════════════════
def test_plan_branching():
    planner = get_predictive_planner()
    base_tasks = [
        {"task_id": "t1", "description": "Compile project", "tool": "run_command", "critical": True},
    ]
    enriched = planner.enrich_plan_with_branches_and_predictions("compile code", base_tasks)
    
    t1 = enriched[0]
    assert PlanBranchType.FAILURE_PATH.value in t1.branches
    assert PlanBranchType.RECOVERY_PATH.value in t1.branches


# ═════════════════════════════════════════════════════════════════════
# 9. Task DAG, Critical Path & Safe Parallelism (Spec Sec 33, 34, 35)
# ═════════════════════════════════════════════════════════════════════
def test_task_dag_critical_path_and_parallelism():
    tasks = [
        {"task_id": "t1", "description": "Research design", "tool": "web_search", "estimated_duration": 3.0, "dependencies": []},
        {"task_id": "t2", "description": "Clean Excel data", "tool": "data_tool", "estimated_duration": 2.0, "dependencies": []},
        {"task_id": "t3", "description": "Build website", "tool": "write_file", "estimated_duration": 5.0, "dependencies": ["t1"]},
    ]
    dag = TaskDagGraph(tasks)
    
    # Critical Path: t1 (3.0) -> t3 (5.0) = 8.0s (longer than t2)
    cp = dag.calculate_critical_path()
    assert cp == ["t1", "t3"]

    # Safe parallel batches: t1 and t2 have no dependencies and can run concurrently
    batches = dag.find_safe_parallel_batches()
    assert len(batches) >= 2
    assert "t1" in batches[0] and "t2" in batches[0]
    assert "t3" in batches[1]


# ═════════════════════════════════════════════════════════════════════
# 10. Strategy Memory & Procedural Memory (Spec Sec 11, 38, 49)
# ═════════════════════════════════════════════════════════════════════
def test_strategy_and_procedural_memory():
    sm = get_strategy_memory()
    
    # Lookup learned strategy
    strat = sm.get_best_strategy("search", "youtube")
    assert strat is not None
    assert strat.method == "dom_search_input"
    assert strat.confidence >= 0.85

    # Record outcome & verify Bayesian confidence update
    initial_count = strat.success_count
    sm.record_outcome(strat.strategy_id, success=True, intent="search", target_type="youtube")
    updated = sm.get_best_strategy("search", "youtube")
    assert updated is not None
    assert updated.success_count > initial_count

    # Procedural memory
    pm = get_procedural_memory()
    proc = pm.find_procedure("project start karo")
    assert proc is not None
    assert proc.procedure_name == "start_dev_project"
    assert len(proc.steps) == 3


# ═════════════════════════════════════════════════════════════════════
# 11. Self-Healing & 17-Type Failure Taxonomy (Spec Sec 12, 13)
# ═════════════════════════════════════════════════════════════════════
def test_self_healing_17_type_taxonomy():
    she = get_self_healing_engine()
    
    # Test taxonomy classification across categories
    assert she.classify_failure("Access Denied: administrator rights required") == FailureType.PERMISSION_FAILURE
    assert she.classify_failure("Element is detached from DOM and stale") == FailureType.STALE_STATE
    assert she.classify_failure("Cannot find window with title WhatsApp") == FailureType.TARGET_FAILURE
    assert she.classify_failure("Resource locked by another thread: KEYBOARD") == FailureType.RESOURCE_CONFLICT
    assert she.classify_failure("Request timed out after 30000ms") == FailureType.TIMEOUT
    assert she.classify_failure("Element is not clickable at coordinates") == FailureType.UI_FAILURE
    assert she.classify_failure("Verification failed: actual file hash does not match expected") == FailureType.VERIFICATION_FAILURE

    # Forensic Diagnosis
    diag = she.diagnose("Element is not clickable at coordinates", context={"target": "search_box", "method": "dom"})
    assert diag.failure_type == FailureType.UI_FAILURE
    assert diag.recovery_strategy == "FALLBACK_ACCESSIBILITY"
    assert diag.can_auto_recover is True


# ═════════════════════════════════════════════════════════════════════
# 12. Loop Detection & Repetition Guard (Spec Sec 14)
# ═════════════════════════════════════════════════════════════════════
def test_loop_detector():
    detector = LoopDetector(loop_threshold=3)
    
    detector.record_action("click_button", tool="browser_click")
    assert detector.detect_loop()[0] is False

    detector.record_action("click_button", tool="browser_click")
    assert detector.detect_loop()[0] is False

    detector.record_action("click_button", tool="browser_click")
    is_loop, reason = detector.detect_loop()
    assert is_loop is True
    assert "repeated 3 times" in reason


# ═════════════════════════════════════════════════════════════════════
# 13. Autonomous Execution Budget (Spec Sec 56)
# ═════════════════════════════════════════════════════════════════════
def test_autonomous_budget():
    budget = AutonomousBudget(max_retries=2, max_recoveries=2, timeout_seconds=10.0)
    
    exhausted, _ = budget.is_exhausted()
    assert exhausted is False

    budget.current_retries = 2
    exhausted, reason = budget.is_exhausted()
    assert exhausted is True
    assert "Max retries (2) exceeded" in reason


# ═════════════════════════════════════════════════════════════════════
# 14. System Health Graph & 15 Subsystems (Spec Sec 51, 52)
# ═════════════════════════════════════════════════════════════════════
def test_system_health_graph():
    hg = get_system_health_graph()
    diag = hg.diagnose_system()
    
    assert diag["total_subsystems"] == 15
    # Verify all 15 subsystems are present
    expected_subs = [
        "NBR", "VOICE", "STT", "TTS", "MASTER", "PLANNER", "MEMORY", "WORLD_MODEL",
        "AGENT_ROUTER", "AGENTS", "TOOLS", "IPC", "DATABASE", "BROWSER", "OS_CONTROL"
    ]
    for sub in expected_subs:
        assert sub in diag["all_subsystems"]


# ═════════════════════════════════════════════════════════════════════
# 15. Proactive Diagnostics & Strategy Switching (Spec Sec 53)
# ═════════════════════════════════════════════════════════════════════
def test_proactive_diagnostics_and_strategy_switch():
    hg = get_system_health_graph()
    
    # Simulate recurring browser failures
    for i in range(3):
        hg.record_failure(Subsystem.BROWSER, f"Connection failure {i}")
        
    sh = hg.get_health(Subsystem.BROWSER)
    assert sh.state in (HealthState.DEGRADED, HealthState.FAILED)

    fallback = hg.get_suggested_fallback(Subsystem.BROWSER)
    assert fallback is not None
    assert fallback["fallback_type"] == "USE_OS_SHELL_OR_SYSTEM_BROWSER"


# ═════════════════════════════════════════════════════════════════════
# 16. Complete 20-Step Cognitive Operating Loop (Spec Sec 1, 65, 73)
# ═════════════════════════════════════════════════════════════════════
def test_complete_20_step_cognitive_loop():
    cog_loop = get_cognitive_loop()
    
    # Canonical user compound request
    result = cog_loop.run_cycle("Python calculator banao, run aur test karo")
    
    assert result.success is True
    assert result.cycle_id.startswith("cog_")
    assert result.disambiguated_intent["intent"] == "CREATE_PROJECT"
    assert result.disambiguated_intent["target_type"] == "CODE_PROJECT"
    assert "INTENT =" in result.disambiguated_intent["diagnostic"]
    assert len(result.critical_path) > 0
    assert len(result.safe_batches) > 0
    assert len(result.executed_steps) > 0
    assert len(result.verifications) > 0
    assert result.reconciliation["winner"] == "world"


if __name__ == "__main__":
    pytest.main(["-v", __file__])
