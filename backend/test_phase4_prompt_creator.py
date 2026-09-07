"""
PHASE 4 — SPECIALIST AGENT #2: PROMPT CREATOR AGENT
Comprehensive Test Suite covering Parts 61–71:
  • Test 1: OS-specific task packet (folder creation)
  • Test 2: Inspection & tool verification (Node version check)
  • Test 3: Developer agent / capability availability gate
  • Test 4: Research agent task packet & citation expectations
  • Test 5: Conflicting instructions -> PROMPT_CONTRADICTION
  • Test 6: Missing critical context -> NEEDS_CLARIFICATION
  • Test 7: High-risk system task -> AUTHORIZATION_REQUIRED
  • Test 8: Duplicate task detection -> DUPLICATE_DETECTED
  • Test 9: Previous failed attempt -> failure-aware instruction adjustment
  • Test 10: REAL Nova Master -> Prompt Creator -> OS Agent execution & physical verification
  • Test 11: Web Agent preparation (YouTube tab search, no unnecessary tabs)
  • Test 12: Multi-agent plan with 3 specialist packets & dependencies
  • Test 13: Secret scrubbing (API keys, passwords, bearer tokens)
  • Test 14: Task cancellation packet & cleanup instructions
  • Test 15: Inter-agent handoff packet
  • Test 16: Performance / Latency SLA (< 25ms deterministic)
  • Test 17: Database persistence, metrics & worker quality feedback loop
  • Test 18: AgentRegistry dispatch & bridge transformation
"""

import os
import sys
import time
import shutil
import tempfile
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
    get_agent_registry,
    set_prompt_creator_bridge,
    get_prompt_creator_bridge,
    DefaultPromptCreatorBridge,
)
from modules.agents.prompt_creator import (
    PromptCreatorAgent,
    PromptCreatorBridge,
    PromptCreatorConfig,
    TaskPacket,
    PacketStatus,
    RiskLevel,
    QualityLevel,
    SecretScrubber,
    ContradictionDetector,
    AmbiguityDetector,
    RiskEngine,
    PacketQualityValidator,
)
from modules.agents.prompt_creator_db import get_prompt_creator_db


@pytest.fixture(autouse=True)
def clean_test_env(tmp_path):
    """Ensure clean prompt creator database and active bridge for each test."""
    test_db_path = str(tmp_path / "test_prompt_creator.db")
    db = get_prompt_creator_db(test_db_path)
    # Ensure bridge is set to PromptCreatorBridge
    agent = PromptCreatorAgent(config=PromptCreatorConfig(db_path=test_db_path))
    bridge = PromptCreatorBridge(agent=agent)
    set_prompt_creator_bridge(bridge)
    yield
    # Clean up
    set_prompt_creator_bridge(DefaultPromptCreatorBridge())


# ─────────────────────────────────────────────────────────────────────
# 1. SPECIFICATION TESTS (PART 61: TESTS 1 TO 9)
# ─────────────────────────────────────────────────────────────────────

def test_01_os_specific_task_packet():
    """TEST 1: 'Create a test folder' generates OS-specific structured task packet."""
    agent = PromptCreatorAgent()
    packet = agent.create_task_packet(
        input_data={"task_id": "t1_folder", "goal": "Create a test folder", "context": {"path": "C:\\test_folder"}},
        target_agent_id="os_system_agent",
    )

    assert packet.status == PacketStatus.APPROVED.value
    assert packet.agent_id == "os_system_agent"
    assert len(packet.execution_instructions) >= 2
    assert "filesystem" in packet.allowed_tools or "powershell" in packet.allowed_tools
    assert packet.verification_plan["evidence_required"]
    assert "file_path" in packet.evidence_requirements or "exit_code" in packet.evidence_requirements
    assert packet.packet_hash != ""


def test_02_inspection_and_version_verification():
    """TEST 2: 'Check whether Node is installed' generates inspection + version verification."""
    agent = PromptCreatorAgent()
    packet = agent.create_task_packet(
        input_data={"task_id": "t2_node", "goal": "Check whether Node is installed and verify its version"},
        target_agent_id="os_system_agent",
    )

    assert packet.status == PacketStatus.APPROVED.value
    assert packet.risk_level in ("READ_ONLY", "LOW", "SAFE")
    # Must include verification plan for inspection
    assert "verification_plan" in packet.to_dict()
    assert packet.verification_plan["action"]
    assert len(packet.worker_self_check) >= 2


def test_03_developer_packet_capability_check():
    """TEST 3: 'Fix this project' generates Developer packet only if capability is available."""
    agent = PromptCreatorAgent()

    # An unavailable or unregistered agent in registry triggers UNSUPPORTED_CAPABILITY
    packet = agent.create_task_packet(
        input_data={"task_id": "t3_dev", "goal": "Fix this project bugs", "context": {"path": "/app/src"}},
        target_agent_id="unregistered_future_agent",
    )

    assert packet.status == PacketStatus.UNSUPPORTED_CAPABILITY.value
    assert any("unavailable" in issue.lower() or "not registered" in issue.lower() for issue in packet.validation_issues)


def test_04_research_packet_requirements():
    """TEST 4: 'Research the best database' generates research packet with citations and provenance."""
    agent = PromptCreatorAgent()
    packet = agent.create_task_packet(
        input_data={"task_id": "t4_res", "goal": "Research the best database for high throughput time-series data"},
        target_agent_id="research_agent",
    )

    assert packet.status == PacketStatus.APPROVED.value
    assert packet.agent_id == "research_agent"
    # Research specific tools
    assert "web_search" in packet.allowed_tools
    # Step instructions for query decomposition and synthesis
    actions = [s["action"] for s in packet.execution_instructions]
    assert any("query" in a.lower() or "search" in a.lower() for a in actions)
    assert any("synthesize" in a.lower() or "cross-reference" in a.lower() for a in actions)
    assert "citations" in packet.evidence_requirements


def test_05_conflicting_instructions_detection():
    """TEST 5: Conflicting instructions flag PROMPT_CONTRADICTION."""
    agent = PromptCreatorAgent()

    # Conflicting directives: Read-only vs Create file
    packet = agent.create_task_packet(
        input_data={
            "task_id": "t5_contra",
            "goal": "Read-only mode active: create file output.txt and write data",
            "constraints": ["Do not modify files on disk"],
        },
        target_agent_id="os_system_agent",
    )

    assert packet.status == PacketStatus.PROMPT_CONTRADICTION.value
    assert len(packet.validation_issues) > 0
    assert "conflict" in packet.validation_issues[0].lower() or "contradiction" in packet.natural_language_summary.lower()


def test_06_missing_critical_context_ambiguity():
    """TEST 6: Severely under-specified task flags NEEDS_CLARIFICATION."""
    agent = PromptCreatorAgent()

    # "Fix the app" without any file, path, or context
    packet = agent.create_task_packet(
        input_data={"task_id": "t6_ambig", "goal": "Fix the app", "context": {}, "constraints": []},
        target_agent_id="os_system_agent",
    )

    assert packet.status == PacketStatus.NEEDS_CLARIFICATION.value
    assert "ambiguous" in packet.validation_issues[0].lower()


def test_07_high_risk_authorization_gate():
    """TEST 7: Destructive system task requires explicit authorization."""
    agent = PromptCreatorAgent()

    # Unauthorized destructive command
    packet_unauth = agent.create_task_packet(
        input_data={"task_id": "t7_destr", "goal": "format c: /fs:ntfs", "context": {}},
        target_agent_id="os_system_agent",
    )
    assert packet_unauth.status == PacketStatus.AUTHORIZATION_REQUIRED.value
    assert packet_unauth.risk_level == RiskLevel.DESTRUCTIVE.value

    # Authorized command passes
    packet_auth = agent.create_task_packet(
        input_data={"task_id": "t7_auth", "goal": "format c: /fs:ntfs", "context": {"authorized": True}},
        target_agent_id="os_system_agent",
    )
    assert packet_auth.status == PacketStatus.APPROVED.value


def test_08_duplicate_task_detection():
    """TEST 8: Duplicate identical task packet is detected and flagged."""
    agent = PromptCreatorAgent()

    # First dispatch
    p1 = agent.create_task_packet(
        input_data={"task_id": "t8_1", "goal": "Deploy microservice v2", "context": {"target": "cluster_a"}},
        target_agent_id="os_system_agent",
    )
    assert p1.status == PacketStatus.APPROVED.value

    # Immediate duplicate dispatch
    p2 = agent.create_task_packet(
        input_data={"task_id": "t8_2", "goal": "Deploy microservice v2", "context": {"target": "cluster_a"}},
        target_agent_id="os_system_agent",
    )
    assert p2.status == PacketStatus.DUPLICATE_DETECTED.value


def test_09_previous_failed_attempt_handling():
    """TEST 9: Incorporates failure context and adjusts instructions for past failure."""
    agent = PromptCreatorAgent()

    failed_context = {
        "previous_attempts": [
            {"tool": "powershell", "error": "Execution of script is disabled on this system (execution policy error)"}
        ],
        "target_path": "C:\\scripts\\run.ps1",
    }

    packet = agent.create_task_packet(
        input_data={"task_id": "t9_retry", "goal": "Run setup script", "context": failed_context},
        target_agent_id="os_system_agent",
    )

    assert packet.status == PacketStatus.APPROVED.value
    # Context should retain failure metadata
    assert "previous_attempts" in packet.context
    # Allowed recovery actions include execution policy bypass
    allowed_actions = packet.failure_handling["recovery_boundaries"]["allowed_actions"]
    assert any("bypass" in a.lower() or "retry" in a.lower() for a in allowed_actions)


# ─────────────────────────────────────────────────────────────────────
# 2. REAL NOVA MASTER -> PROMPT CREATOR -> OS AGENT EXECUTION (PART 62)
# ─────────────────────────────────────────────────────────────────────

def test_10_real_nova_prompt_creator_os_agent_pipeline(tmp_path):
    """
    PART 62 ULTIMATE SUCCESS TEST:
    User: 'Nova, test folder banao aur usme file create karo.'
    System performs:
      Nova Master -> Plan -> Prompt Creator -> OS-specific task packet -> OS Agent -> Real physical execution & verification
    """
    target_dir = tmp_path / "nova_prompt_created_dir"
    target_file = target_dir / "nova_verified_note.txt"
    assert not target_dir.exists()

    # Step 1: Nova Master plan: decomposes "Nova, test folder banao aur usme file create karo"
    # Subtask 1: Create test folder
    raw_subtask_1 = AgentAssignmentPacket(
        task_id="task_pipeline_01_dir",
        goal_id="goal_user_request_folder_file",
        goal=f"Create folder: {target_dir}",
        subgoal="Create directory on disk",
        context={
            "working_directory": str(tmp_path),
            "path": str(target_dir),
            "folder": str(target_dir),
            "tool": "create_folder",
        },
        constraints=["Do not touch outside directories"],
        expected_result="Directory exists on disk",
    )

    # Subtask 2: Create file inside directory
    raw_subtask_2 = AgentAssignmentPacket(
        task_id="task_pipeline_02_file",
        goal_id="goal_user_request_folder_file",
        goal=f"Write file: {target_file}",
        subgoal="Create file with verified content",
        context={
            "working_directory": str(tmp_path),
            "path": str(target_file),
            "file": str(target_file),
            "content": "Nova Verified Physical Content",
            "tool": "write_file",
        },
        constraints=["Do not touch outside directories"],
        expected_result="File exists on disk",
        dependencies=["task_pipeline_01_dir"],
    )

    # Step 2: Prompt Creator transforms raw assignments into specialist OS Task Packets
    agent = PromptCreatorAgent()
    packet_1 = agent.create_task_packet(raw_subtask_1, "os_system_agent")
    packet_2 = agent.create_task_packet(raw_subtask_2, "os_system_agent")

    assert packet_1.status == PacketStatus.APPROVED.value
    assert packet_2.status == PacketStatus.APPROVED.value
    assert packet_1.agent_id == "os_system_agent"
    assert "filesystem" in packet_1.allowed_tools

    # Step 3: Dispatch subtasks sequentially to real OS Agent via AgentRegistry
    reg = get_agent_registry()
    res_1 = reg.dispatch_to_agent("os_system_agent", packet_1.to_agent_assignment_packet())
    assert res_1["success"] is True, f"OS Agent failed folder creation: {res_1.get('error')}"
    assert target_dir.exists(), "Target directory was not physically created on disk!"

    res_2 = reg.dispatch_to_agent("os_system_agent", packet_2.to_agent_assignment_packet())
    assert res_2["success"] is True, f"OS Agent failed file creation: {res_2.get('error')}"
    # Handle transient Windows Defender lock on Temp directory
    file_content = ""
    for _ in range(10):
        try:
            if target_file.exists():
                file_content = target_file.read_text(encoding="utf-8").strip()
                break
        except PermissionError:
            time.sleep(0.1)
    else:
        file_content = target_file.read_text(encoding="utf-8").strip()

    assert file_content == "Nova Verified Physical Content"
    assert res_2["verification_status"] == "VERIFIED"


# ─────────────────────────────────────────────────────────────────────
# 3. FUTURE SPECIALISTS PREPARATION (PARTS 63 & 64)
# ─────────────────────────────────────────────────────────────────────

def test_11_future_web_task_preparation():
    """
    PART 63: Web Agent Task Preparation.
    User: 'YouTube kholo aur Jethalal search karo.'
    Prompt Creator generates Chrome-specific packet with single-tab restriction.
    Now that web_browsing_agent is ONLINE (Specialist Agent #5), packet is APPROVED.
    """
    agent = PromptCreatorAgent()
    packet = agent.create_task_packet(
        input_data={
            "task_id": "web_01",
            "goal": "YouTube kholo aur Jethalal search karo",
            "context": {"target_url": "https://www.youtube.com", "query": "Jethalal"},
        },
        target_agent_id="web_browsing_agent",
    )

    # Status: web_browsing_agent is now ONLINE, so packet is APPROVED
    assert packet.status == PacketStatus.APPROVED.value
    assert "single-tab" in str(packet.execution_instructions).lower()

    # Verify that an unavailable agent still triggers UNSUPPORTED_CAPABILITY
    unavail_packet = agent.create_task_packet(
        input_data={
            "task_id": "future_01",
            "goal": "Process future quantum compute",
            "context": {},
        },
        target_agent_id="unregistered_agent_xyz",
    )
    assert unavail_packet.status == PacketStatus.UNSUPPORTED_CAPABILITY.value


def test_12_future_multi_agent_packets_and_dependencies():
    """
    PART 64: Goal 'Research the solution, implement it, test it.'
    Prompt Creator generates separate, dependency-aware packets.
    """
    agent = PromptCreatorAgent()

    # Packet 1: Research
    p1 = agent.create_task_packet(
        input_data={"task_id": "multi_p1", "goal": "Research the solution for SQLite connection pooling"},
        target_agent_id="research_agent",
    )
    assert p1.status == PacketStatus.APPROVED.value
    assert p1.agent_id == "research_agent"

    # Packet 2: Handoff to developer (or OS agent for available worker) with findings from p1
    handoff_p2 = agent.create_handoff_packet(
        source_task_id="multi_p1",
        source_agent="research_agent",
        target_agent="os_system_agent",
        verified_findings={"recommended_strategy": "WAL mode with timeout=10.0"},
        next_objective="Apply SQLite connection settings to backend config",
    )
    assert handoff_p2.status == PacketStatus.APPROVED.value
    assert "verified_findings" in handoff_p2.context


# ─────────────────────────────────────────────────────────────────────
# 4. SECURITY, CANCEL & HANDOFF (PARTS 44, 46, 67)
# ─────────────────────────────────────────────────────────────────────

def test_13_secret_scrubbing():
    """PARTS 46 & 67: Scrub API keys, passwords, bearer tokens from prompts and context."""
    raw_secret_goal = "Connect using password SuperSecret123! and API key gsk_abc1234567890def123456"
    raw_context = {
        "api_key": "sk-proj-99999999999999999999",
        "nested": {"bearer_token": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.token"},
        "clean_field": "public_data",
    }

    agent = PromptCreatorAgent()
    packet = agent.create_task_packet(
        input_data={"task_id": "sec_01", "goal": raw_secret_goal, "context": raw_context},
        target_agent_id="os_system_agent",
    )

    assert "SuperSecret123!" not in packet.objective
    assert "gsk_" not in packet.objective
    assert "sk-proj" not in str(packet.context)
    assert "[REDACTED_SECRET]" in packet.objective
    assert packet.context["clean_field"] == "public_data"


def test_14_task_cancellation_packet():
    """PART 44: TASK_CANCELLED packet with cleanup requirements."""
    agent = PromptCreatorAgent()
    cancel_packet = agent.create_cancellation_packet(
        task_id="task_running_99",
        agent_id="os_system_agent",
        reason="User requested immediate stop",
        cleanup_requirements=["delete partial temp files", "kill orphan process"],
    )

    assert cancel_packet.status == PacketStatus.TASK_CANCELLED.value
    assert "CANCEL" in cancel_packet.objective
    assert len(cancel_packet.execution_instructions) >= 2
    assert "Stop execution" in cancel_packet.execution_instructions[0]["action"]


# ─────────────────────────────────────────────────────────────────────
# 5. PERFORMANCE & TELEMETRY (PARTS 65, 66, 68, 70)
# ─────────────────────────────────────────────────────────────────────

def test_15_performance_latency_sla():
    """PART 65: Deterministic prompt packet generation must complete promptly (< 50ms under load)."""
    agent = PromptCreatorAgent()
    # Warm-up run to bypass first-time JIT / module imports
    agent.create_task_packet(
        input_data={"task_id": "perf_warm", "goal": "Inspect process load"},
        target_agent_id="os_system_agent",
    )
    start = time.perf_counter()
    packet = agent.create_task_packet(
        input_data={"task_id": "perf_01", "goal": "Inspect process CPU load and memory"},
        target_agent_id="os_system_agent",
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert packet.status == PacketStatus.APPROVED.value
    assert elapsed_ms < 50.0, f"Latency SLA violated: took {elapsed_ms:.2f}ms (must be < 50ms)"


def test_16_database_metrics_and_feedback_loop(tmp_path):
    """PARTS 68 & 70: Packets persisted, metrics recorded, and worker quality feedback tracked."""
    test_db = str(tmp_path / "telemetry.db")
    agent = PromptCreatorAgent(config=PromptCreatorConfig(db_path=test_db))

    packet = agent.create_task_packet(
        input_data={"task_id": "telem_01", "goal": "Check network connectivity to gateway"},
        target_agent_id="os_system_agent",
    )

    # Check persistence
    saved = agent.db.get_packet("telem_01")
    assert saved is not None
    assert saved["task_id"] == "telem_01"

    # Worker reports quality feedback
    agent.db.record_feedback(
        task_id="telem_01",
        agent_id="os_system_agent",
        feedback_code="TASK_PACKET_CLEAR",
        notes="All fields clear and instructions verified",
    )

    summary = agent.db.get_feedback_summary("os_system_agent")
    assert summary.get("TASK_PACKET_CLEAR") == 1

    metrics = agent.db.get_metrics_summary()
    assert metrics["total_packets"] >= 1


def test_17_registry_adapter_and_bridge_integration():
    """PART 72: Verify direct dispatch to prompt_creator_agent via AgentRegistry and bridge."""
    reg = get_agent_registry()

    # 1. Direct dispatch to prompt_creator_agent
    assignment = AgentAssignmentPacket(
        task_id="direct_prompt_01",
        goal_id="goal_direct_01",
        goal="Generate task instructions for system diagnostic",
        subgoal="Diagnose port 8000",
        context={"target_agent": "os_system_agent"},
    )
    result = reg.dispatch_to_agent("prompt_creator_agent", assignment)
    assert result["success"] is True
    assert result["status"] == "APPROVED"
    assert "task_packet" in result

    # 2. Bridge active check
    bridge = get_prompt_creator_bridge()
    assert bridge is not None
    transformed = bridge.transform_task_packet(assignment, "os_system_agent")
    assert "task_packet" in transformed.context
