"""
PHASE 4 — NOVA MASTER ORCHESTRATOR / MASTER BOSS
Comprehensive Test Suite covering Part 67 Scenarios, Master Control APIs,
Agent Registry, Dual Verification, Resource Locking, Failure Containment, and Shutdown.
"""

import os
import sys
import time
import uuid
import pytest
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.agent_registry import (
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    AgentAssignmentPacket,
    PromptCreatorExtensionInterface,
    get_agent_registry,
    set_prompt_creator_bridge,
    get_prompt_creator_bridge,
    DefaultPromptCreatorBridge,
)
from modules.nova_goal_planner import NovaGoalPlanner, GoalModel
from modules.nova_orchestrator import (
    NovaOrchestrator,
    TaskGraph,
    TaskNode,
    TaskStatus,
    ResourceLockManager,
    get_orchestrator,
)


# ─────────────────────────────────────────────────────────────────────
# FIXTURES
# ─────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def cleanup_resources():
    """Ensure clean lock manager and fresh orchestrator state for every test."""
    orch = get_orchestrator()
    orch.reset_cancel()
    orch.resume_paused()
    orch._lock_manager.release_all()
    set_prompt_creator_bridge(DefaultPromptCreatorBridge())
    yield
    orch.reset_cancel()
    orch.resume_paused()
    orch._lock_manager.release_all()
    set_prompt_creator_bridge(DefaultPromptCreatorBridge())
    AgentRegistry._instance = None


# ─────────────────────────────────────────────────────────────────────
# 1. AGENT REGISTRY & BUILT-IN STATE TESTS
# ─────────────────────────────────────────────────────────────────────

def test_01_agent_registry_initialization():
    """Verify AgentRegistry initializes with active Phase 4 agents online, and remaining future agents UNAVAILABLE."""
    reg = get_agent_registry()
    agents = reg.list_agents()
    assert len(agents) >= 14, f"Expected at least 14 registered agents, found {len(agents)}"

    # OS Agent must be online and active
    os_agent = reg.get_agent("os_system_agent")
    assert os_agent is not None
    assert os_agent.status == AgentStatus.ONLINE
    assert os_agent.availability is True
    assert AgentCapability.SYSTEM_MANAGEMENT in os_agent.capabilities
    assert AgentCapability.FILE_SYSTEM in os_agent.capabilities

    # Research Agent (Phase 4 Specialist #3) must now be ONLINE
    research_agent = reg.get_agent("research_agent")
    assert research_agent is not None
    assert research_agent.status == AgentStatus.ONLINE, "Research agent must be ONLINE after Phase 4 implementation"
    assert research_agent.availability is True
    assert AgentCapability.RESEARCH in research_agent.capabilities
    assert research_agent.adapter is not None, "Research agent must have a real adapter"
    assert research_agent.version == "1.0.0", "Research agent must have production version"

    # Prompt Creator Agent (Phase 4 Specialist #2) must now be ONLINE
    prompt_agent = reg.get_agent("prompt_creator_agent")
    assert prompt_agent is not None
    assert prompt_agent.status == AgentStatus.ONLINE, "Prompt Creator agent must be ONLINE"
    assert prompt_agent.availability is True
    assert AgentCapability.PROMPT_CREATION in prompt_agent.capabilities
    assert prompt_agent.adapter is not None, "Prompt Creator agent must have a real adapter"
    assert prompt_agent.version == "2.0.0", "Prompt Creator agent must have production version"

    # Developer Agent (Phase 4 Specialist #6) must now be ONLINE
    dev_agent = reg.get_agent("developer_agent")
    assert dev_agent is not None
    assert dev_agent.status == AgentStatus.ONLINE, "Developer agent must be ONLINE after Phase 4 implementation"
    assert dev_agent.availability is True
    assert AgentCapability.CODE_DEVELOPMENT in dev_agent.capabilities
    assert dev_agent.adapter is not None, "Developer agent must have a real adapter"

    # Database Agent (Phase 4 Specialist #7) must now be ONLINE
    db_agent = reg.get_agent("database_agent")
    assert db_agent is not None
    assert db_agent.status == AgentStatus.ONLINE, "Database agent must be ONLINE after Phase 4 implementation"
    assert db_agent.availability is True
    assert AgentCapability.DATABASE_OPERATIONS in db_agent.capabilities
    assert db_agent.adapter is not None, "Database agent must have a real adapter"

    # Data / Excel Agent (Phase 4 Specialist #8) must now be ONLINE
    data_agent = reg.get_agent("data_excel_agent")
    assert data_agent is not None
    assert data_agent.status == AgentStatus.ONLINE, "Data / Excel agent must be ONLINE after Phase 4 implementation"
    assert data_agent.availability is True
    assert AgentCapability.DATA_EXCEL_ANALYSIS in data_agent.capabilities
    assert data_agent.adapter is not None, "Data / Excel agent must have a real adapter"

    # Testing / QA Agent (Phase 4 Specialist #9) must now be ONLINE
    qa_agent = reg.get_agent("testing_qa_agent")
    assert qa_agent is not None
    assert qa_agent.status == AgentStatus.ONLINE, "Testing / QA agent must be ONLINE after Phase 4 implementation"
    assert qa_agent.availability is True
    assert AgentCapability.TESTING_QA in qa_agent.capabilities
    assert qa_agent.adapter is not None, "Testing / QA agent must have a real adapter"

    # DevOps / Deployment Agent (Phase 4 Specialist #10) must now be ONLINE
    devops_agent = reg.get_agent("devops_deployment_agent")
    assert devops_agent is not None
    assert devops_agent.status == AgentStatus.ONLINE, "DevOps / Deployment agent must be ONLINE after Phase 4 implementation"
    assert devops_agent.availability is True
    assert AgentCapability.DEVOPS_DEPLOYMENT in devops_agent.capabilities
    assert devops_agent.adapter is not None, "DevOps / Deployment agent must have a real adapter"

    # Finance Agent (Phase 4 Specialist #14) must now be ONLINE
    fin_agent = reg.get_agent("finance_agent")
    assert fin_agent is not None
    assert fin_agent.status == AgentStatus.ONLINE, "Finance agent must be ONLINE after Phase 4 implementation"
    assert fin_agent.availability is True
    assert AgentCapability.FINANCIAL_ANALYSIS in fin_agent.capabilities
    assert fin_agent.adapter is not None, "Finance agent must have a real adapter"

    # Security Agent (Phase 4 Specialist #15) is now ONLINE
    sec_agent = reg.get_agent("security_agent")
    assert sec_agent is not None
    assert sec_agent.status == AgentStatus.ONLINE, "Security agent must be ONLINE after Phase 4 implementation"
    assert sec_agent.availability is True
    assert AgentCapability.SECURITY_AUDIT in sec_agent.capabilities
    assert sec_agent.adapter is not None, "Security agent must have a real adapter"


def test_02_unavailable_agent_rejection():
    """TEST 3: If an unavailable agent is assigned, Nova MUST NOT pretend it exists."""
    from modules.agent_registry import AgentDescriptor
    reg = get_agent_registry()
    # Register a truly unavailable future agent
    reg.register_agent(AgentDescriptor(
        agent_id="unavailable_future_agent",
        name="Unavailable Agent",
        version="0.0.1",
        status=AgentStatus.UNAVAILABLE,
        capabilities=set(),
        availability=False,
    ))
    packet = AgentAssignmentPacket(
        task_id="task_sec_01",
        goal_id="goal_sec_01",
        goal="Audit security tokens",
        subgoal="Audit secret permissions",
        expected_result="Verified security report",
    )
    # Direct dispatch to unavailable agent
    result = reg.dispatch_to_agent("unavailable_future_agent", packet)
    assert result["success"] is False
    assert result["status"] == "BLOCKED_BY_CAPABILITY"
    assert "unavailable" in result["error"].lower()


# ─────────────────────────────────────────────────────────────────────
# 2. OS AGENT ROUTING & REAL EXECUTION (TESTS 1 & 2)
# ─────────────────────────────────────────────────────────────────────

def test_03_os_agent_routing_create_folder(tmp_path):
    """TEST 1: Route real filesystem task to OS Agent, monitor, verify, and report."""
    test_folder = tmp_path / "nova_master_test_dir"
    assert not test_folder.exists()

    orch = get_orchestrator()
    graph = TaskGraph(goal="Create a test folder")
    
    node = TaskNode(
        task_id="create_dir_01",
        description="Create directory for master test",
        tool="create_folder",
        goal="Create a test folder",
        target=str(test_folder),
        params={"path": str(test_folder)},
        dependencies=[],
        agent_id="os_system_agent",
        critical=True,
    )
    graph.add(node)

    events = list(orch.execute_graph(graph))
    assert test_folder.exists(), "Physical folder was not created on disk by OS Agent"
    assert node.status == TaskStatus.SUCCESS
    assert graph.all_done()

    # Dual verification check
    ver_res = orch.verify_task(node)
    assert ver_res["passed"] is True
    assert ver_res["dual_verified"] is True


def test_04_os_agent_check_node():
    """TEST 2: Route system inspection to OS Agent, receive evidence, verify."""
    orch = get_orchestrator()
    graph = TaskGraph(goal="Check system node or python")
    
    node = TaskNode(
        task_id="check_runtime_01",
        description="Inspect python version",
        tool="run_command",
        goal="Check system node or python",
        params={"cmd": "python --version", "command": "python --version"},
        dependencies=[],
        agent_id="os_system_agent",
        critical=True,
    )
    graph.add(node)

    events = list(orch.execute_graph(graph))
    assert node.status == TaskStatus.SUCCESS
    assert node.result is not None
    assert "Python" in str(node.result) or "exit_code" in str(node.result) or node.exit_code == 0


# ─────────────────────────────────────────────────────────────────────
# 3. RESOURCE LOCKING & CONTENTION TESTS (TEST 5)
# ─────────────────────────────────────────────────────────────────────

def test_05_resource_lock_ownership():
    """TEST 5: Resource locks prevent simultaneous conflicting execution."""
    lock_mgr = ResourceLockManager()
    shared_file = "C:/test/database.sqlite"

    # Task A acquires lock
    acquired_a = lock_mgr.acquire([shared_file], task_id="task_A", agent_id="agent_1")
    assert acquired_a is True
    assert lock_mgr.is_locked(shared_file) is True

    holders = lock_mgr.get_lock_holders()
    assert shared_file in holders
    assert holders[shared_file]["owner"] == "task_A"
    assert holders[shared_file]["agent_id"] == "agent_1"

    # Task B attempts to acquire same resource -> MUST FAIL
    acquired_b = lock_mgr.acquire([shared_file], task_id="task_B", agent_id="agent_2")
    assert acquired_b is False

    # Release for Task A -> now available
    lock_mgr.release_all_for_task("task_A")
    assert lock_mgr.is_locked(shared_file) is False

    # Task B acquires cleanly
    acquired_b_retry = lock_mgr.acquire([shared_file], task_id="task_B", agent_id="agent_2")
    assert acquired_b_retry is True
    lock_mgr.release_all_for_task("task_B")


# ─────────────────────────────────────────────────────────────────────
# 4. SAFE PARALLELISM & INDEPENDENT TASKS (TEST 4)
# ─────────────────────────────────────────────────────────────────────

def test_06_safe_concurrency_independent_tasks(tmp_path):
    """TEST 4: Independent tasks with different resources run safely."""
    orch = get_orchestrator()
    graph = TaskGraph(goal="Run independent parallel tasks")

    f1 = tmp_path / "parallel_file_1.txt"
    f2 = tmp_path / "parallel_file_2.txt"

    n1 = TaskNode(
        task_id="task_p1",
        description="Write file 1",
        tool="write_file",
        goal="Write file 1",
        target=str(f1),
        params={"path": str(f1), "content": "Parallel Data 1"},
        required_locks=[str(f1)],
        agent_id="os_system_agent",
    )
    n2 = TaskNode(
        task_id="task_p2",
        description="Write file 2",
        tool="write_file",
        goal="Write file 2",
        target=str(f2),
        params={"path": str(f2), "content": "Parallel Data 2"},
        required_locks=[str(f2)],
        agent_id="os_system_agent",
    )
    graph.add(n1)
    graph.add(n2)

    # Both ready simultaneously
    ready = graph.get_ready_nodes()
    assert len(ready) == 2

    events = list(orch.execute_graph(graph))
    assert graph.all_done()
    assert f1.exists() and f2.exists()
    assert f1.read_text(encoding="utf-8") == "Parallel Data 1"
    assert f2.read_text(encoding="utf-8") == "Parallel Data 2"


# ─────────────────────────────────────────────────────────────────────
# 5. WORKER CRASH & FAILURE CONTAINMENT (TEST 7)
# ─────────────────────────────────────────────────────────────────────

def test_07_worker_failure_containment():
    """TEST 7: If a worker agent crashes, Nova Master survives and records the failure cleanly."""
    reg = get_agent_registry()
    orch = get_orchestrator()

    # Create a simulated crashing adapter
    def crashing_adapter(packet):
        raise RuntimeError("Simulated catastrophic agent crash!")

    crash_desc = reg.register_agent(
        reg.list_agents()[0].__class__(
            agent_id="crashing_test_worker",
            name="Crashing Worker",
            version="1.0.0",
            status=AgentStatus.ONLINE,
            capabilities={AgentCapability.SYSTEM_MANAGEMENT},
            adapter=crashing_adapter,
            availability=True,
        )
    )

    graph = TaskGraph(goal="Test agent crash containment")
    crash_node = TaskNode(
        task_id="crash_task_01",
        description="Perform task on crashing worker",
        tool="custom_crash_tool",
        agent_id="crashing_test_worker",
        critical=False,
    )
    graph.add(crash_node)

    events = list(orch.execute_graph(graph))
    # Master must remain alive
    assert crash_node.status == TaskStatus.FAILED
    assert "crashed" in str(crash_node.error).lower() or "catastrophic" in str(crash_node.error).lower()


# ─────────────────────────────────────────────────────────────────────
# 6. COOPERATIVE CANCELLATION (TEST 9)
# ─────────────────────────────────────────────────────────────────────

def test_08_cancellation_releases_locks():
    """TEST 9: Cancelling a task session releases all resource locks and stops execution."""
    orch = get_orchestrator()
    lock_mgr = orch._lock_manager

    res_lock = "system:exclusive_port_8080"
    lock_mgr.acquire([res_lock], task_id="active_task_99", agent_id="os_system_agent")
    assert lock_mgr.is_locked(res_lock) is True

    # Cancel task
    ok = orch.cancel_task("active_task_99")
    assert ok is True
    assert lock_mgr.is_locked(res_lock) is False


# ─────────────────────────────────────────────────────────────────────
# 7. MASTER CONTROL API (TEST 11 - PART 61)
# ─────────────────────────────────────────────────────────────────────

def test_09_master_control_api_part_61():
    """TEST 11: Full coverage of internal Master Control API methods."""
    orch = get_orchestrator()

    # 1. createGoal & understandGoal
    goal = orch.createGoal("Deploy personal website")
    assert goal.goal_id.startswith("goal_")
    assert goal.status in ("RECEIVED", "UNDERSTANDING")

    understood = orch.understandGoal(goal.goal_id)
    assert understood.goal_id == goal.goal_id
    assert understood.intent is not None
    assert understood.status == "UNDERSTANDING"

    # 2. createPlan & validatePlan
    plan = orch.createPlan(goal)
    assert plan is not None
    valid, errors = orch.validatePlan(plan)
    assert valid is True
    assert len(errors) == 0

    # 3. createTaskGraph
    graph = orch.createTaskGraph(plan)
    assert isinstance(graph, TaskGraph)

    # 4. assignTask
    test_node = TaskNode(
        task_id="test_node_api",
        description="Build project dist",
        tool="run_command",
        params={"cmd": "echo building"},
        agent_id="os_system_agent",
    )
    packet = orch.assignTask(test_node, goal_id=goal.goal_id)
    assert isinstance(packet, AgentAssignmentPacket)
    assert packet.task_id == "test_node_api"
    assert packet.goal_id == goal.goal_id

    # 5. getTaskStatus & getAgentStatus
    orch._active_graph = graph
    orch._active_graphs[graph.task_id] = graph
    status_info = orch.getTaskStatus(graph.task_id)
    assert status_info["found"] is True

    agent_status = orch.getAgentStatus("os_system_agent")
    assert agent_status["found"] is True
    assert agent_status["agent_id"] == "os_system_agent"

    # 6. getWorldState & getResourceState
    ws = orch.getWorldState()
    assert isinstance(ws, dict)
    res_state = orch.getResourceState()
    assert "locks" in res_state

    # 7. pauseTask & resumeTask
    assert orch.pauseTask(graph.task_id) is True
    assert orch.resumeTask(graph.task_id) is True

    # 8. finalizeGoal
    final_res = orch.finalizeGoal(goal, graph)
    assert "status" in final_res
    assert "passed" in final_res


# ─────────────────────────────────────────────────────────────────────
# 8. PROMPT CREATOR EXTENSION BOUNDARY (TEST 12 - PART 15)
# ─────────────────────────────────────────────────────────────────────

def test_10_prompt_creator_extension_boundary():
    """TEST 12: Prompt Creator extension bridge transforms packet without modifying Nova core."""
    reg = get_agent_registry()

    class CustomPromptCreatorBridge(PromptCreatorExtensionInterface):
        def transform_task_packet(self, packet: AgentAssignmentPacket, target_agent: str) -> AgentAssignmentPacket:
            # Inject specialist prompt optimization
            packet.context["prompt_optimized_by"] = "NovaPromptCreatorAgent"
            packet.context["injected_instructions"] = "Be extremely concise."
            return packet

    set_prompt_creator_bridge(CustomPromptCreatorBridge())

    test_packet = AgentAssignmentPacket(
        task_id="prompt_test_01",
        goal_id="g_prompt_01",
        goal="Run command",
        subgoal="Run echo",
        context={"base": True},
    )

    # When dispatched, bridge transforms packet
    bridge = reg._instance.get_agent("os_system_agent")
    transformed = get_prompt_creator_bridge().transform_task_packet(test_packet, "os_system_agent")
    assert transformed.context.get("prompt_optimized_by") == "NovaPromptCreatorAgent"
    assert transformed.context.get("injected_instructions") == "Be extremely concise."


# ─────────────────────────────────────────────────────────────────────
# 9. COMPLETE X SHUTDOWN COORDINATION (TEST 13 - PART 74)
# ─────────────────────────────────────────────────────────────────────

def test_11_complete_shutdown_coordination():
    """TEST 13: Coordinated shutdown cancels tasks, releases all locks, and sets agents offline."""
    orch = get_orchestrator()
    reg = get_agent_registry()

    # Hold a resource lock
    orch._lock_manager.acquire(["test:critical_res"], task_id="t_crit", agent_id="os_system_agent")
    assert orch._lock_manager.is_locked("test:critical_res") is True

    # Trigger coordinated shutdown
    shutdown_report = orch.shutdown()
    assert shutdown_report["shutdown"] is True
    assert shutdown_report["status"] == "STOPPED"
    assert orch._lock_manager.is_locked("test:critical_res") is False

    # Agents set offline
    os_agent = reg.get_agent("os_system_agent")
    assert os_agent.status == AgentStatus.OFFLINE

    # Re-enable online status for subsequent tests
    reg.update_agent_status("os_system_agent", AgentStatus.ONLINE)


# ─────────────────────────────────────────────────────────────────────
# 10. DUAL PHYSICAL VERIFICATION (TEST 14 - PART 25 & 26)
# ─────────────────────────────────────────────────────────────────────

def test_12_dual_verification_detects_false_claim(tmp_path):
    """TEST 14: Never accept 'done' without evidence; detect false success claims."""
    orch = get_orchestrator()
    missing_file = tmp_path / "non_existent_claimed_file.txt"

    # Worker falsely marks task SUCCESS, but physical file does not exist
    node = TaskNode(
        task_id="false_claim_01",
        description="Create ghost file",
        tool="create_file",
        params={"path": str(missing_file)},
        target=str(missing_file),
    )
    node.status = TaskStatus.SUCCESS
    node.evidence = ["worker_claimed_file_written"]

    # Verify task with Nova Master
    v = orch.verify_task(node)
    # Master physical verification MUST catch that file is missing on disk
    assert v["reality_passed"] is False, "Master failed to detect missing physical file on disk"
    assert v["dual_verified"] is False
