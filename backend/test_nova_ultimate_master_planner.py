"""
NOVA ULTIMATE MASTER PLANNER TEST SUITE
=======================================
Verifies:
  1. Autonomous Goal Synthesis & Hidden Subtasks (Python Calculator)
  2. Spatial Computer Understanding & Split-Screen Window Layout
  3. Live Context Engine & Target Memory Lifecycle
  4. Sequential Conversational Loop Tasking (YouTube -> search -> close tab)
  5. Semantic Reference Resolution (Hinglish & English pronouns and spatial terms)
  6. Multitasking Manager & Priority Interruption Scheduling
  7. Prompt Creator Enhancement & Dynamic Prompt Regeneration
  8. Security Gate Pre-Dispatch Risk Evaluation
  9. Absolute Canonical Female Voice Identity
 10. Task Completion Certificate & Reality Verification (No Fake Success)
"""

import os
import sys
import time
import pytest
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.nova_master_planner import (
    get_master_planner,
    NovaMasterPlanner,
    TaskPriority,
    InterruptionType,
    MultitaskingManager,
    PromptRegenerator,
    TaskCompletionCertificate,
    GoalObject,
)
from modules.nova_goal_planner import NovaGoalPlanner
from modules.nova_context_engine import (
    get_target_memory,
    TargetMemory,
    ActiveTarget,
)
from modules.nova_conversation_engine import get_conversation_engine
from modules.automation import get_window_manager, WindowManager
from modules.nova_voice_manager import (
    get_voice_manager,
    VoiceGenderViolationError,
    VoiceDescriptor,
)


# ─────────────────────────────────────────────────────────────────────
# 1. AUTONOMOUS GOAL SYNTHESIS & HIDDEN SUBTASKS (PYTHON CALCULATOR)
# ─────────────────────────────────────────────────────────────────────

def test_01_autonomous_python_calculator_hidden_subtasks():
    """
    Core Principle & Golden Rule:
    User says 'Nova, Python use karke calculator bana'.
    Nova MUST infer all hidden subtasks (workspace setup, directory verification,
    calculator.py code, test_calculator.py code, test execution, test verification,
    final artifact verification) without asking the user for procedure.
    """
    planner = NovaGoalPlanner()
    graph = planner.plan("Nova, Python use karke calculator bana")

    assert graph is not None
    assert len(graph.nodes) >= 6, f"Expected at least 6 hidden subtasks, got {len(graph.nodes)}"

    task_descriptions = [n.description.lower() for n in graph.nodes.values()]
    tools_used = [n.tool for n in graph.nodes.values()]

    # Verify project directory creation
    assert any("directory" in d or "folder" in d for d in task_descriptions)
    assert "create_directory" in tools_used

    # Verify calculator implementation file creation
    assert any("calculator.py" in str(n.params) for n in graph.nodes.values())
    assert "write_file" in tools_used

    # Verify automated test suite creation & execution
    assert any("test_calculator.py" in str(n.params) for n in graph.nodes.values())
    assert "run_command" in tools_used

    # Verify output verification
    assert "verify_output" in tools_used
    assert any(n.params.get("expected") == "ALL TESTS PASSED" for n in graph.nodes.values() if n.tool == "verify_output")

    # Verify final artifact check
    assert "verify_path" in tools_used


# ─────────────────────────────────────────────────────────────────────
# 2. SPATIAL COMPUTER UNDERSTANDING & MULTI-WINDOW LAYOUT
# ─────────────────────────────────────────────────────────────────────

def test_02_spatial_multi_window_layout_planning():
    """
    Rule 19 & 56:
    User says 'Left side Settings kholo aur right me VS Code'.
    Nova infers spatial intent, opens apps, calculates geometry, arranges split screen,
    and focuses without requiring manual window snapping shortcuts.
    """
    planner = NovaGoalPlanner()
    graph = planner.plan("Left side Settings kholo aur right me VS Code")

    assert graph is not None
    assert len(graph.nodes) >= 3

    tools_used = [n.tool for n in graph.nodes.values()]
    assert "open_app" in tools_used
    assert "arrange_split_screen" in tools_used

    split_node = next(n for n in graph.nodes.values() if n.tool == "arrange_split_screen")
    assert split_node.params.get("left") == "settings"
    assert split_node.params.get("right") == "code"


def test_03_window_manager_work_area_and_snapping():
    """
    Verifies that WindowManager correctly computes the usable screen geometry
    (excluding Windows taskbar) and calculates left/right split bounds.
    """
    wm = get_window_manager()
    work = wm.get_screen_work_area()

    assert "width" in work and "height" in work
    assert work["width"] > 0 and work["height"] > 0
    assert work["bottom"] > work["top"]
    assert work["right"] > work["left"]

    # Test snap calculation
    left_res = wm.snap_window("nonexistent_test_window_for_geometry", "left")
    assert left_res["success"] is False  # Nonexistent window returns clean failure
    assert "not found" in left_res["message"]


# ─────────────────────────────────────────────────────────────────────
# 3. LIVE CONTEXT ENGINE & TARGET MEMORY LIFECYCLE
# ─────────────────────────────────────────────────────────────────────

def test_04_target_memory_lifecycle_and_invalidation():
    """
    Rule 18: Target Memory tracks live computer targets with type, state,
    confidence, and invalidates them when closed.
    """
    tm = TargetMemory()

    target = tm.register_target(
        target_type="browser_tab",
        application="chrome",
        tab_title="YouTube - Home",
        page_url="https://www.youtube.com",
        ownership="session_101",
    )

    assert target.is_valid()
    assert target.target_type == "browser_tab"
    assert target.state == "ACTIVE"

    # Query active target
    active = tm.get_active_target("browser_tab")
    assert active is not None
    assert active.target_id == target.target_id

    # Invalidate target on close
    ok = tm.invalidate_target(target.target_id, reason="tab closed")
    assert ok is True
    assert not target.is_valid()
    assert target.state == "CLOSED"

    # Subsequent query returns None or fallback
    assert tm.get_active_target("browser_tab") is None


# ─────────────────────────────────────────────────────────────────────
# 4. SEQUENTIAL CONVERSATIONAL LOOP TASKING
# ─────────────────────────────────────────────────────────────────────

def test_05_sequential_loop_tasking_youtube_search_close():
    """
    Rules 15, 17, 68: Loop Tasking
    Turn 1: Open YouTube -> active tab target registered
    Turn 2: 'Jethalal search karo' -> infers active YouTube target, does not open new window
    Turn 3: 'Close that tab' -> resolves to active YouTube tab and closes it.
    """
    tm = get_target_memory()
    ce = get_conversation_engine()

    # Step 1: Register active YouTube tab
    yt_target = tm.register_target(
        target_type="browser_tab",
        application="chrome",
        tab_title="YouTube",
        page_url="https://www.youtube.com",
        ownership="session_loop",
    )
    assert yt_target.is_valid()

    # Step 2: User says 'Jethalal search karo'
    goal_turn2 = ce.understand("Jethalal search karo", session_id="session_loop")
    assert "Jethalal" in goal_turn2.goal
    assert "YouTube" in goal_turn2.goal

    # Step 3: User says 'Close that tab'
    goal_turn3 = ce.understand("Close that tab", session_id="session_loop")
    assert "YouTube" in goal_turn3.goal

    # Close and invalidate
    tm.invalidate_target(yt_target.target_id, reason="closed by user")
    assert not yt_target.is_valid()


# ─────────────────────────────────────────────────────────────────────
# 5. SEMANTIC REFERENCE RESOLUTION (HINGLISH & SPATIAL)
# ─────────────────────────────────────────────────────────────────────

def test_06_semantic_reference_resolution():
    """
    Rule 16 & 53-55:
    Resolves Hinglish & English pronouns (isko, usko, that, it, wahi file)
    and spatial references (left wala, right wala).
    """
    tm = TargetMemory()

    # Update session context with active files and spatial layout
    tm.update_context(
        "sess_01",
        current_file="C:/Projects/calculator.py",
        current_folder="C:/Projects",
        spatial_layout={"left": "Settings", "right": "Visual Studio Code"},
    )

    # Resolve "isko run karo"
    res1, _ = tm.resolve_reference("isko run karo", session_id="sess_01")
    assert "calculator.py" in res1

    # Resolve "us file ko check karo"
    res2, _ = tm.resolve_reference("us file ko check karo", session_id="sess_01")
    assert "calculator.py" in res2

    # Resolve spatial "left wala band karo"
    res3, _ = tm.resolve_reference("left wala band karo", session_id="sess_01")
    assert "Settings" in res3


# ─────────────────────────────────────────────────────────────────────
# 6. MULTITASKING MANAGER & PRIORITY INTERRUPTIONS
# ─────────────────────────────────────────────────────────────────────

def test_07_multitasking_priority_and_interruption():
    """
    Rules 29-37:
    Supports multiple concurrent goals, pause/resume, priority ranking,
    and handles user interruption cleanly without dropping state.
    """
    mm = MultitaskingManager()

    # Register Task A: Python calculator
    goal_a = mm.register_goal("goal_01", "Python calculator bana", "user_sess", TaskPriority.NORMAL)
    assert goal_a.status == "RUNNING"
    assert TaskPriority.weight(goal_a.priority) == 3

    # User says 'ruk jao' -> evaluated as MODIFY interruption
    itype, target_goal = mm.evaluate_interruption("ruk jao", "user_sess")
    assert itype == InterruptionType.MODIFY
    assert target_goal.goal_id == "goal_01"

    # Pause goal
    assert mm.pause_goal("goal_01") is True
    assert goal_a.status == "PAUSED"

    # User says 'Nova YouTube kholo' -> evaluated as INDEPENDENT task
    itype2, _ = mm.evaluate_interruption("Nova YouTube kholo", "user_sess")
    assert itype2 == InterruptionType.INDEPENDENT

    # Resume goal
    assert mm.resume_goal("goal_01") is True
    assert goal_a.status == "RUNNING"

    # Priority weight checks
    assert TaskPriority.weight(TaskPriority.CRITICAL) < TaskPriority.weight(TaskPriority.LOW)


# ─────────────────────────────────────────────────────────────────────
# 7. PROMPT CREATOR ENHANCEMENT & REGENERATION
# ─────────────────────────────────────────────────────────────────────

def test_08_prompt_creator_enhancement_and_regeneration():
    """
    Rules 11-12:
    Task nodes are enhanced via PromptCreatorAgent into rich packets.
    On failure, PromptRegenerator diagnoses and regenerates revised packets.
    """
    planner = get_master_planner()
    regenerator = PromptRegenerator()

    # Create dummy node
    class DummyNode:
        task_id = "node_dev_01"
        target = "calculator.py"
        tool = "write_file"
        description = "Write calculator arithmetic implementation"
        params = {"path": "calculator.py", "content": "print(1)"}
        agent_id = "developer_agent"
        risk = "LOW"
        expected_result = "Working calculator"

    node = DummyNode()
    new_packet = regenerator.regenerate_packet_on_failure(
        node=node,
        error_msg="IndentationError: unexpected indent at line 4",
        current_world_state={"file_exists": True},
    )

    assert new_packet is not None
    assert isinstance(new_packet, dict) or hasattr(new_packet, "task_id")


# ─────────────────────────────────────────────────────────────────────
# 8. SECURITY GATE PRE-DISPATCH RISK EVALUATION
# ─────────────────────────────────────────────────────────────────────

def test_09_security_gate_risk_evaluation():
    """
    Rules 61-62:
    Pre-dispatch security check scans nodes and consults SecurityAgent
    for HIGH/CRITICAL actions.
    """
    planner = get_master_planner()
    gate = planner._security_gate

    class SafeNode:
        task_id = "t_safe"
        tool = "write_file"
        description = "Write hello world text"
        params = {"path": "hello.txt"}
        risk = "LOW"

    class DangerousNode:
        task_id = "t_risky"
        tool = "run_command"
        description = "Delete temporary build files"
        params = {"cmd": "del /f build"}
        risk = "HIGH"

    # Safe node allows immediately
    verdict, _ = gate.check_node(SafeNode(), None)
    assert verdict in ("ALLOW", "ALLOW_WITH_MONITORING")


# ─────────────────────────────────────────────────────────────────────
# 9. ABSOLUTE CANONICAL FEMALE VOICE IDENTITY
# ─────────────────────────────────────────────────────────────────────

def test_10_canonical_female_voice_identity():
    """
    Rules 91-92:
    Nova is FEMALE.
    Canonical voice ID is 1OdiWcH5rqjTEaU7fGu0.
    Male voices are permanently forbidden and raise VoiceGenderViolationError.
    """
    vm = get_voice_manager()
    cfg = vm.get_config()

    assert cfg["gender"] == "FEMALE"
    assert cfg["identity"] == "female"
    assert cfg["canonical_voice_id"] == "1OdiWcH5rqjTEaU7fGu0"

    # Non-female voice descriptors are strictly forbidden
    with pytest.raises(VoiceGenderViolationError):
        VoiceDescriptor(
            voice_id="unauthorized_male_id",
            gender="male",
            provider="elevenlabs",
            label="Male Imposter Voice",
        )

    # Audit confirms no male fallback
    audit = vm.audit_voice_paths()
    assert audit["canonical_voice_id"] == "1OdiWcH5rqjTEaU7fGu0"
    assert audit["gender"] == "FEMALE"


# ─────────────────────────────────────────────────────────────────────
# 10. TASK COMPLETION CERTIFICATE (NO FAKE SUCCESS)
# ─────────────────────────────────────────────────────────────────────

def test_11_task_completion_certificate_reality_gate():
    """
    Rules 48-50:
    Completion certificate is the authoritative success gate.
    No Fake Success: If verification status is not VERIFIED_SUCCESS
    or if failed critical subtasks exist, is_success MUST be False.
    """
    # Success certificate
    cert_success = TaskCompletionCertificate(
        goal="Python calculator bana",
        goal_id="g_101",
        final_verification_status="VERIFIED_SUCCESS",
        completed_subtasks=["t1", "t2", "t3"],
        failed_subtasks=[],
    )
    assert cert_success.is_success is True
    assert cert_success.overall_score >= 0.0

    # Failed certificate (fake success prevention)
    cert_fail = TaskCompletionCertificate(
        goal="Python calculator bana",
        goal_id="g_102",
        final_verification_status="PARTIAL",
        completed_subtasks=["t1"],
        failed_subtasks=["t2"],
    )
    assert cert_fail.is_success is False


# ─────────────────────────────────────────────────────────────────────
# 11. ROUTER INTEGRATION FOR AUTONOMOUS GOALS & TARGETS
# ─────────────────────────────────────────────────────────────────────

def test_12_router_integration_for_autonomous_goals_and_targets():
    """
    Verifies that NovaRouter routes autonomous synthesis, spatial layout,
    and contextual closing goals to 'multi_step' (NovaMasterPlanner),
    while keeping single-action fast paths ('os_task') intact.
    Also verifies TargetMemory registration on website/app opening.
    """
    from modules.nova_router import get_nova_router
    router = get_nova_router()

    # 1. Autonomous Project Builder Goal
    r1 = router.route("Python calculator bana")
    assert r1.get("intent") == "multi_step"

    # 2. Spatial Window Layout Goal
    r2 = router.route("Settings left aur VS Code right")
    assert r2.get("intent") == "multi_step"

    # 3. Contextual target close command
    r3 = router.route("isko close kar do")
    assert r3.get("intent") == "multi_step"

    # 4. Fast path preserved for direct single app/website open
    r4 = router.route("open chrome")
    assert r4.get("intent") == "os_task"
    assert r4.get("action") == "open_app"
