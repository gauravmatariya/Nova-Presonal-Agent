"""Regression tests for concurrent and repeated specialist dispatch."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from modules.agent_registry import AgentAssignmentPacket
from modules.agents import prompt_creator_db
from modules.agents.prompt_creator import (
    PacketQualityValidator, PacketStatus, PromptCreatorAgent, PromptCreatorBridge,
    PromptCreatorConfig, ValidationResult,
)


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setattr(prompt_creator_db, "_db_instance", None)
    return PromptCreatorAgent(PromptCreatorConfig(db_path=str(tmp_path / "assignments.db")))


def assignment(**context):
    return AgentAssignmentPacket("node", "goal", "Inspect local database schema", "Audit integrity",
                                 context=context)


@pytest.mark.parametrize("agent,key", [
    ("database_agent", "connection_reference"),
    ("testing_qa_agent", "test_cwd"),
    ("developer_agent", "workspace"),
])
def test_distinct_worker_inputs_are_not_duplicates(creator, tmp_path, agent, key):
    ctx = {key: str(tmp_path / "one"), "options": {"a": 1, "b": 2}}
    first = creator.create_task_packet(assignment(**ctx), agent)
    second = creator.create_task_packet(assignment(**{**ctx, key: str(tmp_path / "two")}), agent)
    repeated = assignment(options={"b": 2, "a": 1}, **{key: ctx[key]}, previous_attempts=["failed"])
    repeated.task_id = "other"
    third = creator.create_task_packet(repeated, agent)
    assert first.status == second.status == "APPROVED"
    assert first.packet_hash != second.packet_hash
    assert third.status == "DUPLICATE_DETECTED" and third.packet_hash == first.packet_hash


def test_history_cannot_remove_worker_parameters_or_enable_replay(creator):
    packet = assignment(test_cwd="fixtures", test_command="node --test",
                        task_results={"sibling": "output" * 3000}, current_file="old")
    packet.execution_keys = ["test_cwd", "test_command"]
    first = creator.create_task_packet(packet, "testing_qa_agent")
    assert first.status == "APPROVED"
    assert first.context["test_cwd"] == "fixtures"
    assert first.context["test_command"] == "node --test"
    assert "task_results" not in first.context
    packet.context.update(current_file="new", task_results={}, completed_tasks=["sibling"])
    assert creator.create_task_packet(packet, "testing_qa_agent").status == "DUPLICATE_DETECTED"


def test_dry_run_does_not_reserve_live_operation(creator):
    packet = assignment(path="demo")
    packet.dry_run = True
    dry = creator.create_task_packet(packet)
    assert dry.to_agent_assignment_packet().dry_run
    packet.dry_run = False
    assert creator.create_task_packet(packet).status == "APPROVED"
    assert creator.create_task_packet(packet).status == "DUPLICATE_DETECTED"


def test_explicit_retry_is_single_use_and_rechecks_risk(creator):
    original = creator.create_task_packet(assignment(path="demo"))
    assert original.status == "APPROVED"
    assert creator.create_task_packet(assignment(path="demo", force_dispatch="false")).status == "DUPLICATE_DETECTED"
    retry = creator.create_task_packet(assignment(path="demo", force_dispatch=True))
    assert retry.status == "APPROVED" and retry.packet_hash == original.packet_hash
    assert "force_dispatch" not in retry.context
    blocked = creator.create_task_packet(assignment(path="demo", destructive=True, force_dispatch=True))
    assert blocked.status == "AUTHORIZATION_REQUIRED"
    assert creator.create_task_packet(assignment(path="demo")).status == "DUPLICATE_DETECTED"


def test_validation_failure_does_not_reserve_assignment(creator, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(PacketQualityValidator, "validate",
                      lambda *args: ValidationResult(False, PacketStatus.REJECTED, ["invalid"]))
        rejected = creator.create_task_packet(assignment(path="demo"))
        assert rejected.status == "REJECTED"
        assert not creator.db.check_duplicate_packet(rejected.packet_hash)
    assert creator.create_task_packet(assignment(path="demo")).status == "APPROVED"


def test_database_reservation_is_atomic_across_connections(creator):
    agents = [PromptCreatorAgent(creator.config) for _ in range(5)]
    for agent in agents:
        agent.db = prompt_creator_db.PromptCreatorDB(creator.db.db_path)
    start = Barrier(len(agents))

    def reserve(agent):
        start.wait(timeout=5)
        return agent.create_task_packet(assignment(path="shared")).status

    with ThreadPoolExecutor(max_workers=len(agents)) as pool:
        results = list(pool.map(reserve, agents))
    assert results.count("APPROVED") == 1
    assert results.count("DUPLICATE_DETECTED") == len(agents) - 1


def test_storage_and_preparation_errors_block_dispatch(creator, monkeypatch):
    bridge = PromptCreatorBridge(creator)
    monkeypatch.setattr(creator.db, "save_packet", lambda **kwargs: False)
    packet = bridge.transform_task_packet(assignment(path="demo"), "database_agent")
    assert packet.context["rejection_status"] == "REJECTED"


def test_rejected_assignment_cannot_execute_after_conversion_or_restore(creator):
    from modules.execution.agent_workflow import run_assignment
    bridge = PromptCreatorBridge(creator)
    rejected = creator.create_task_packet(assignment(destructive=True)).to_agent_assignment_packet()
    assert rejected.context["rejection_status"] == "AUTHORIZATION_REQUIRED"
    for packet in (rejected, assignment(task_packet=rejected.context["task_packet"])):
        result = run_assignment("os_system_agent", packet, lambda _: pytest.fail("Dispatched rejected task"),
                                prepare_packet=bridge.transform_task_packet)
        assert result["status"] == "AUTHORIZATION_REQUIRED"


def test_preparation_error_blocks_dispatch(creator, monkeypatch):
    bridge = PromptCreatorBridge(creator)

    def unavailable(*args):
        raise ValueError("Invalid worker input")

    monkeypatch.setattr(creator, "create_task_packet", unavailable)
    packet = bridge.transform_task_packet(assignment(path="demo"), "database_agent")
    assert packet.context["rejection_status"] == "REJECTED"
