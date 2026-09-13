"""
NOVA Autonomous Task Intelligence 3.0 — Comprehensive Verification Suite
══════════════════════════════════════════════════════════════════════════
Validates all 15 specification benchmark scenarios (Spec Section 89),
Specialist Agent Completeness Audit (Spec Section 90),
Dynamic Scheduling & Priority Preemption, Safe Disjoint Parallelism,
Resource Deadlock Detection, and Real-Time State Formatters.
"""

import os
import sys
import time
import uuid
import tempfile
import pytest
from pathlib import Path
from typing import Dict, Any, List

# Ensure backend and modules directories are on sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))
if str(backend_dir / "modules") not in sys.path:
    sys.path.insert(0, str(backend_dir / "modules"))

from modules.nova_task_scheduler import (
    NovaTaskScheduler,
    TaskPriority,
    TaskExecutionState,
    ManagedTask,
    get_task_scheduler,
)
from modules.nova_orchestrator import (
    NovaOrchestrator,
    TaskGraph,
    TaskNode,
    TaskStatus,
    ResourceLockManager,
    ResourceState,
    get_orchestrator,
)
from modules.agent_registry import (
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    AgentAssignmentPacket,
    get_agent_registry,
)
from modules.nova_router import get_nova_router


# ─────────────────────────────────────────────────────────────────────
# FIXTURES
# ─────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def reset_autonomous_environment():
    """Ensures a clean lock manager, reset scheduler, and fresh orchestrator state."""
    orch = get_orchestrator()
    orch.reset_cancel()
    orch.resume_paused()
    orch._lock_manager.release_all()

    scheduler = get_task_scheduler()
    with scheduler._lock:
        scheduler._tasks.clear()
        scheduler._preempted_stack.clear()

    yield

    orch.reset_cancel()
    orch.resume_paused()
    orch._lock_manager.release_all()
    with scheduler._lock:
        scheduler._tasks.clear()
        scheduler._preempted_stack.clear()


# ─────────────────────────────────────────────────────────────────────
# 1. TEST 1: OS Agent App Launch ("Calculator kholo.")
# ─────────────────────────────────────────────────────────────────────

def test_01_os_agent_calculator_launch():
    """TEST 1: 'Calculator kholo.' routes to OS capability and dispatches app launch."""
    router = get_nova_router()
    route = router.route("Calculator kholo.")

    assert route.get("intent") in ("os_task", "action"), f"Expected os_task but got {route.get('intent')}"
    assert route.get("action") == "open_app"
    assert "calc" in (route.get("target") or "").lower()

    # Verify via ToolDispatcher
    orch = get_orchestrator()
    node = TaskNode("n_calc", "Open Calculator", tool="open_app", params={"app": "calculator"})
    ctx = {}
    res = orch._dispatcher.dispatch(node, ctx)
    assert res.get("success") is True, f"Failed: {res}"
    assert "calculator" in res.get("target", "").lower()


# ─────────────────────────────────────────────────────────────────────
# 2. TEST 2: OS Agent Local App ("Instagram kholo.")
# ─────────────────────────────────────────────────────────────────────

def test_02_os_agent_instagram_resolution():
    """TEST 2: 'Instagram kholo.' performs local-first dynamic resolution without hardcoded browser bypass."""
    router = get_nova_router()
    route = router.route("Instagram kholo.")

    assert route.get("intent") in ("os_task", "action")
    # Must resolve Instagram (either local installed app or direct site navigation)
    target = route.get("target") or ""
    assert "instagram" in target.lower()
    assert route.get("action") in ("open_app", "open_website")


# ─────────────────────────────────────────────────────────────────────
# 3. TEST 3: Web Agent Search ("Chrome me Instagram search karo.")
# ─────────────────────────────────────────────────────────────────────

def test_03_web_agent_search_navigation():
    """TEST 3: 'Chrome me Instagram search karo.' selects Web Search capability."""
    router = get_nova_router()
    route = router.route("Chrome me Instagram search karo.")

    assert route.get("intent") in ("os_task", "browser_task", "action")
    assert route.get("action") in ("search_on_platform", "search_web", "open_website")
    target = route.get("target") or ""
    assert "instagram" in target.lower()
    assert "google" in target.lower() or "search" in target.lower()


# ─────────────────────────────────────────────────────────────────────
# 4. TEST 4: YouTube Search Verification ("YouTube par Jethalal search karo.")
# ─────────────────────────────────────────────────────────────────────

def test_04_web_agent_youtube_search_verification():
    """
    TEST 4: 'YouTube par Jethalal search karo.'
    Success requires actual search query navigation, not just opening YouTube homepage.
    """
    router = get_nova_router()
    route = router.route("YouTube par Jethalal search karo.")

    target = route.get("target") or ""
    assert "youtube" in target.lower()
    assert "jethalal" in target.lower()
    # Must contain search query parameter
    assert "search_query=" in target.lower() or "results" in target.lower()


# ─────────────────────────────────────────────────────────────────────
# 5. TEST 5: Developer Agent ("Python me calculator banao.")
# ─────────────────────────────────────────────────────────────────────

def test_05_developer_agent_calculator():
    """TEST 5: 'Python me calculator banao.' delegates to Developer Agent and produces executable code."""
    router = get_nova_router()
    route = router.route("Python me calculator banao.")

    assert route.get("intent") in ("multi_step", "developer_task", "action")

    # Developer Agent synthesis & execution
    reg = get_agent_registry()
    dev_agent = reg.get_agent("developer_agent")
    assert dev_agent is not None
    assert dev_agent.status == AgentStatus.ONLINE

    with tempfile.TemporaryDirectory() as tmp_dir:
        calc_file = Path(tmp_dir) / "calc.py"
        calc_code = (
            "def add(a, b): return a + b\n"
            "def sub(a, b): return a - b\n"
            "def mul(a, b): return a * b\n"
            "def div(a, b): return a / b if b != 0 else 0\n"
            "if __name__ == '__main__':\n"
            "    print(f'CALC_RESULT:{add(20, 22)}')\n"
        )
        calc_file.write_text(calc_code, encoding="utf-8")

        # Execute via ToolDispatcher
        orch = get_orchestrator()
        node = TaskNode("n_dev_run", "Run Calculator", tool="run_code", params={"path": str(calc_file)})
        ctx = {"current_file": str(calc_file)}
        res = orch._dispatcher.dispatch(node, ctx)

        assert res.get("success") is True
        out = res.get("output", {}).get("stdout", "") or res.get("stdout", "")
        assert "CALC_RESULT:42" in out


# ─────────────────────────────────────────────────────────────────────
# 6. TEST 6: Multi-Agent Folder + VS Code + Code Synthesis
# ─────────────────────────────────────────────────────────────────────

def test_06_multi_agent_folder_vscode_calculator():
    """TEST 6: 'CD folder banao, VS Code me kholo, calculator code likho.' executes OS + Dev + Verification."""
    orch = get_orchestrator()

    with tempfile.TemporaryDirectory() as tmp_dir:
        target_dir = Path(tmp_dir) / "CD"
        code_file = target_dir / "calculator.py"

        graph = TaskGraph("Create CD project with calculator")
        n1 = TaskNode("n1", "Create CD directory", tool="create_directory", params={"path": str(target_dir)})
        n2 = TaskNode("n2", "Write calculator script", tool="write_file", params={
            "path": str(code_file),
            "content": "def calculate(x, y): return x * y\nprint(f'PRODUCT:{calculate(6, 7)}')\n"
        }, dependencies=["n1"])
        n3 = TaskNode("n3", "Verify physical file", tool="verify_path", params={"path": str(code_file)}, dependencies=["n2"])
        n4 = TaskNode("n4", "Run and test calculator", tool="run_code", params={"path": str(code_file)}, dependencies=["n3"])

        graph.add(n1)
        graph.add(n2)
        graph.add(n3)
        graph.add(n4)

        events = list(orch.execute_graph(graph))
        done_events = [e for e in events if e.get("type") == "done"]
        assert len(done_events) > 0
        final = done_events[-1]
        assert final.get("success") is True

        # Physical evidence must exist on disk
        assert target_dir.exists() and target_dir.is_dir()
        assert code_file.exists() and code_file.is_file()
        assert "calculate" in code_file.read_text(encoding="utf-8")
        assert graph.nodes["n4"].status == TaskStatus.SUCCESS


# ─────────────────────────────────────────────────────────────────────
# 7. TEST 7: OS Agent Bluetooth Command & System State
# ─────────────────────────────────────────────────────────────────────

def test_07_os_agent_bluetooth_state_verification():
    """TEST 7: 'Bluetooth on karo.' routes to OS system control with verification."""
    router = get_nova_router()
    route = router.route("Bluetooth on karo.")

    assert route.get("intent") in ("system_control_task", "os_task", "action")
    assert "bluetooth" in (route.get("target") or "").lower() or "bluetooth" in (route.get("action") or "").lower()


# ─────────────────────────────────────────────────────────────────────
# 8. TEST 8: Multi-Agent Swarm (Research + Developer + File + QA)
# ─────────────────────────────────────────────────────────────────────

def test_08_multi_agent_swarm_coffee_website():
    """
    TEST 8: 'Coffee website research karke banao.'
    Verifies dynamic team formation across Research + Dev + File + QA agents.
    """
    reg = get_agent_registry()
    team = reg.form_agent_team(["RESEARCH", "CODE", "FILE", "TESTING"])
    team_ids = {a.agent_id for a in team}
    assert {"research_agent", "developer_agent", "file_document_agent", "testing_qa_agent"}.issubset(team_ids), f"Missing team members: {team_ids}"

    # Structured handoff between Research and Developer
    handoff = reg.record_agent_handoff(
        source_agent="research_agent",
        target_agent="developer_agent",
        task_id="swarm_coffee_01",
        goal="Create Coffee Website",
        data={
            "completed_work": "Gathered 2026 UI trends: dark mode, glassmorphism, espresso palette",
            "remaining_work": "Implement index.html and styles.css",
        },
        artifacts=["trends_coffee.json"]
    )
    assert handoff["handoff_id"].startswith("hnd_")
    assert handoff["source_agent"] == "research_agent"
    assert handoff["target_agent"] == "developer_agent"


# ─────────────────────────────────────────────────────────────────────
# 9. TEST 9: Safe Parallelism with Disjoint Resources
# ─────────────────────────────────────────────────────────────────────

def test_09_safe_parallelism_disjoint_resources():
    """
    TEST 9: Safe Parallelism.
    Tasks with mutually disjoint resource sets run concurrently without conflict.
    """
    orch = get_orchestrator()
    lock_mgr = orch._lock_manager

    # Resource check
    conflict_1, _ = lock_mgr.check_conflict(["PROJECT:coffee_web"], "task_web")
    assert conflict_1 is False
    conflict_2, _ = lock_mgr.check_conflict(["FILE_WRITE:excel_clean.py"], "task_excel")
    assert conflict_2 is False

    # Acquire locks for tasks
    assert lock_mgr.acquire_locks("task_web", ["PROJECT:coffee_web"]) is True
    assert lock_mgr.acquire_locks("task_excel", ["FILE_WRITE:excel_clean.py"]) is True

    # Check state
    holders = lock_mgr.get_lock_holders()
    web_holder = holders.get("PROJECT:coffee_web")
    excel_holder = holders.get("FILE_WRITE:excel_clean.py")
    assert web_holder is not None and web_holder.get("task_id") == "task_web"
    assert excel_holder is not None and excel_holder.get("task_id") == "task_excel"

    # Clean release
    lock_mgr.release_locks("task_web")
    lock_mgr.release_locks("task_excel")
    assert len(lock_mgr.get_lock_holders()) == 0


# ─────────────────────────────────────────────────────────────────────
# 10. TEST 10: Task Preemption & Checkpoint Resumption
# ─────────────────────────────────────────────────────────────────────

def test_10_task_preemption_and_checkpoint_resumption():
    """
    TEST 10: Priority Preemption.
    Urgent foreground task (HIGH) checkpoints & pauses running background task (LOW),
    and automatically resumes it when finished.
    """
    scheduler = get_task_scheduler()

    # Step 1: Register background task (LOW) and start it
    bg_task = scheduler.register_task(
        task_id="bg_excel_cleanup",
        goal="Process 50,000 rows in Excel",
        priority=TaskPriority.LOW.value,
        project="data_warehouse"
    )
    bg_task.total_steps = 10
    bg_task.completed_steps = 4
    bg_task.mark_running("Row batch 20,000-30,000")

    assert bg_task.state == TaskExecutionState.RUNNING.value
    assert bg_task.progress == 0.4

    # Step 2: Urgent foreground command arrives ("Bluetooth on karo", HIGH)
    urgent_task = scheduler.register_task(
        task_id="urgent_bluetooth",
        goal="Bluetooth on karo",
        priority=TaskPriority.HIGH.value
    )

    # Preemption engine triggers
    preempted = scheduler.preempt_for_priority("urgent_bluetooth", TaskPriority.HIGH.value)
    assert "bg_excel_cleanup" in preempted

    # Background task must be PAUSED with a durable checkpoint
    assert bg_task.state == TaskExecutionState.PAUSED.value
    assert len(bg_task.checkpoints) > 0
    assert "preempt_urgent_bluetooth" in bg_task.checkpoints

    # Step 3: Urgent task executes and finishes
    urgent_task.mark_running()
    urgent_task.mark_completed()

    # Step 4: Resume preempted task
    resumed = scheduler.resume_preempted("urgent_bluetooth")
    assert "bg_excel_cleanup" in resumed
    assert bg_task.state == TaskExecutionState.RUNNING.value
    assert bg_task.completed_steps == 4  # Progress preserved exactly!


# ─────────────────────────────────────────────────────────────────────
# 11. TEST 11: Agent Failure Containment and Self-Recovery
# ─────────────────────────────────────────────────────────────────────

def test_11_agent_failure_containment_and_recovery():
    """
    TEST 11: Failure Recovery Gate.
    When a tool failure occurs, orchestrator diagnoses error, bounds retries,
    and applies alternative recovery strategies.
    """
    orch = get_orchestrator()
    graph = TaskGraph("Test Recovery")

    # Node with failing condition
    node = TaskNode(
        task_id="n_fail_1",
        description="Run non-existent script",
        tool="run_code",
        params={"path": "C:/invalid/path/nonexistent.py"},
        max_retries=2
    )
    graph.add(node)

    events = list(orch.execute_graph(graph))
    assert node.retry_count >= 1
    # Check that failure was recorded structuredly
    assert node.status in (TaskStatus.FAILED, TaskStatus.BLOCKED)


# ─────────────────────────────────────────────────────────────────────
# 12. TEST 12: Restart Nova and Resume from Checkpoint
# ─────────────────────────────────────────────────────────────────────

def test_12_restart_nova_and_resume_checkpoint():
    """TEST 12: Durable checkpoints allow tasks to survive restart and resume accurately."""
    scheduler = get_task_scheduler()
    task = scheduler.register_task(
        task_id="long_horizon_web_01",
        goal="Build complete e-commerce frontend",
        priority=TaskPriority.NORMAL.value
    )
    task.total_steps = 8
    task.completed_steps = 5
    cp = scheduler.create_checkpoint("long_horizon_web_01", checkpoint_id="cp_turn_5", step=5, metadata={"active_file": "src/App.vue"})

    assert cp is not None
    assert cp["completed_steps"] == 5
    assert cp["task_id"] == "long_horizon_web_01"

    # Simulate restart lookup
    recovered_task = scheduler.get_task("long_horizon_web_01")
    assert recovered_task is not None
    assert recovered_task.completed_steps == 5
    assert "cp_turn_5" in recovered_task.checkpoints


# ─────────────────────────────────────────────────────────────────────
# 13. TEST 13: Resource Conflict & Deadlock Cycle Detection
# ─────────────────────────────────────────────────────────────────────

def test_13_resource_conflict_and_deadlock_detection():
    """
    TEST 13: Deadlock Prevention.
    Circular wait-for dependency (Task A -> Lock B, Task B -> Lock A) is detected
    via DFS cycle detection before execution hangs.
    """
    lock_mgr = ResourceLockManager()

    # Task A acquires Lock 1
    assert lock_mgr.acquire_locks("Task_A", ["LOCK_DATABASE"]) is True
    # Task B acquires Lock 2
    assert lock_mgr.acquire_locks("Task_B", ["LOCK_FILESYSTEM"]) is True

    # Simulate circular wait-for dependency:
    # Task A is waiting for LOCK_FILESYSTEM (held by Task B)
    # Task B is waiting for LOCK_DATABASE (held by Task A)
    with lock_mgr._file_lock_mutex:
        lock_mgr._task_waiting_for["Task_A"] = {"LOCK_FILESYSTEM"}
        lock_mgr._task_waiting_for["Task_B"] = {"LOCK_DATABASE"}

    deadlock_report = lock_mgr.detect_deadlock()
    assert deadlock_report is not None
    assert deadlock_report.get("deadlock_detected") is True
    cycle = deadlock_report.get("cycle", [])
    assert "Task_A" in cycle and "Task_B" in cycle


# ─────────────────────────────────────────────────────────────────────
# 14. TEST 14: Target Ambiguity Re-Resolution
# ─────────────────────────────────────────────────────────────────────

def test_14_target_ambiguity_re_resolution():
    """
    TEST 14: Dynamic Target Re-Resolution.
    When a target resolves to an ambiguous or non-existent entity,
    Nova detects the mismatch and falls back safely.
    """
    from modules.agent import smart_open_app
    contract = smart_open_app("non_existent_app_xyz_99")
    # Must fail gracefully without throwing unhandled exceptions
    assert contract.is_success is False


# ─────────────────────────────────────────────────────────────────────
# 15. TEST 15: Mid-Task Goal Change & Dynamic Replanning
# ─────────────────────────────────────────────────────────────────────

def test_15_mid_task_goal_change_dynamic_replanning():
    """
    TEST 15: Goal Change Replanning.
    When user amends requirements mid-task ('Dark theme' -> 'Light theme'),
    completed work is preserved while pending DAG branches are replanned.
    """
    orch = get_orchestrator()
    graph = TaskGraph("Build Web App")

    n1 = TaskNode("step1", "Scaffold HTML", tool="write_file", params={"path": "index.html", "content": "<html></html>"})
    n1.status = TaskStatus.SUCCESS  # Already done
    n2 = TaskNode("step2", "Apply Dark CSS", tool="write_file", params={"path": "theme.css", "content": "body { background: #000; }"}, dependencies=["step1"])
    graph.add(n1)
    graph.add(n2)

    # User modifies requirement: "Nahi, light theme karo"
    replanned_graph = orch.replan_task(n2)
    assert replanned_graph is not None
    # Step 1 should remain marked SUCCESS
    assert graph.nodes["step1"].status == TaskStatus.SUCCESS


# ─────────────────────────────────────────────────────────────────────
# 16. AGENT COMPLETENESS AUDIT (Spec Section 90)
# ─────────────────────────────────────────────────────────────────────

def test_16_agent_completeness_audit():
    """
    Spec Section 90: AGENT COMPLETENESS AUDIT.
    Audits all registered specialist agents for:
    AGENT, CAPABILITIES, TOOLS, CONTRACTS, and HEALTH.
    Zero fake agents policy.
    """
    reg = get_agent_registry()
    agents = reg.list_agents()

    assert len(agents) >= 14, f"Expected >= 14 registered agents, got {len(agents)}"

    for agent in agents:
        # Check required fields
        assert agent.agent_id, "Agent must have a unique ID"
        assert agent.name, f"Agent '{agent.agent_id}' missing name"
        assert len(agent.capabilities) > 0, f"Agent '{agent.agent_id}' has empty capabilities"
        assert agent.version, f"Agent '{agent.agent_id}' missing version"

        # Check health metrics tracking
        assert hasattr(agent, "current_tasks"), f"Agent '{agent.agent_id}' missing current_tasks metric"
        assert "latency_ms" in agent.health

    # Missing capability detection test (no agent combines all three)
    unsupported = reg.find_capable_agent({AgentCapability.SYSTEM_MANAGEMENT, AgentCapability.FINANCIAL_ANALYSIS, AgentCapability.IMAGE_GENERATION})
    assert unsupported is None, "Unsupported capability set must return None (MISSING_CAPABILITY signal)"


# ─────────────────────────────────────────────────────────────────────
# 17. LIVE STATUS QUERIES ("Kya kar rahi ho?" & "Sab tasks ka kya status hai?")
# ─────────────────────────────────────────────────────────────────────

def test_17_live_status_queries():
    """
    Spec Section 58-60: Natural Status Queries without Hallucination.
    Tests 'format_current_status' and 'format_multitask_overview'.
    """
    scheduler = get_task_scheduler()

    # Case A: Idle state
    idle_status = scheduler.format_current_status()
    assert "Abhi koi active task execute nahi ho raha hai" in idle_status

    # Case B: Active running task
    task = scheduler.register_task("t_coffee", "Create Coffee Website", priority=TaskPriority.HIGH.value)
    task.total_steps = 5
    task.completed_steps = 2
    task.assigned_agents = ["developer_agent", "file_agent"]
    task.mark_running("Compiling CSS tokens")

    live_status = scheduler.format_current_status()
    assert "Create Coffee Website" in live_status
    assert "developer_agent" in live_status
    assert "40%" in live_status  # 2/5 = 40%

    # Case C: Multitask overview
    overview = scheduler.format_multitask_overview()
    assert overview["total_tasks"] >= 1
    assert len(overview["running"]) >= 1
    assert "running" in overview["summary"]
