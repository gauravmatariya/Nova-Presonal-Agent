"""Master completion must follow final verification and context persistence."""
from unittest.mock import Mock

import pytest

from modules.nova_master_planner import NovaMasterPlanner, GoalObject
from modules.nova_orchestrator import TaskGraph, TaskNode, TaskStatus


@pytest.mark.parametrize("verified", [True, False])
def test_worker_done_cannot_terminate_master_before_certificate(monkeypatch, verified):
    from modules import nova_context_assembler, nova_task_scheduler

    assembler = Mock()
    assembler.quality_gate.evaluate.return_value = (1.0, True, "")
    monkeypatch.setattr(nova_context_assembler, "get_context_assembler", lambda: assembler)
    scheduler = Mock()
    scheduler.resume_preempted.return_value = []
    monkeypatch.setattr(nova_task_scheduler, "get_task_scheduler", lambda: scheduler)

    master = NovaMasterPlanner()
    master._multitasking = Mock()
    master._multitasking.evaluate_interruption.return_value = (None, None)
    master._check_resume_intent = Mock(return_value=None)
    master._understand = Mock(return_value=GoalObject(goal="Build acceptance fixture", domain_class=["CODE"]))
    master._needs_clarification = Mock(return_value=False)
    graph = TaskGraph(goal="Build acceptance fixture")
    node = TaskNode(task_id="build", description="Build", tool="run_command")
    node.status = TaskStatus.SUCCESS
    graph.add(node)
    master._decompose_goal = Mock(return_value=graph)
    master._assign_agents = Mock()
    master._enhance_packets_via_prompt_creator = Mock()
    master._security_gate.check_graph = Mock(return_value=(True, []))
    master._update_session_context = Mock()
    worker = Mock()
    worker.execute_graph.return_value = iter([
        {"type": "event", "event": "GOAL_VERIFICATION", "verification": {"passed": verified}},
        {"type": "event", "event": "GOAL_COMPLETED"},
        {"type": "sentence", "text": "Premature worker success"},
        {"type": "done", "success": True},
    ])
    worker.finalize_goal.return_value = {
        "passed": verified, "evidence": [],
        "graph_verification": {"status": "VERIFIED_SUCCESS" if verified else "VERIFIED_FAILURE"},
    }
    master._get_orchestrator = Mock(return_value=worker)

    events = []
    stream = master.run("Build acceptance fixture", session_id="completion-order-test")
    for event in stream:
        events.append(event)
        if event["type"] == "done":
            # Real SSE consumers stop here, so cleanup cannot be deferred.
            master._update_session_context.assert_called_once()
            worker.finalize_goal.assert_called_once()
            break
    stream.close()
    assert sum(event["type"] == "done" for event in events) == 1
    certificate_index = next(i for i, event in enumerate(events) if event.get("event") == "COMPLETION_CERTIFICATE")
    assert certificate_index < len(events) - 1
    assert events[-1]["success"] is verified
    assert events[-1]["certificate"]["is_success"] is verified
    assert not any(event.get("text") == "Premature worker success" for event in events)


def test_graph_success_cannot_override_failed_physical_acceptance():
    master = NovaMasterPlanner()
    graph = TaskGraph(goal="Acceptance failure")
    node = TaskNode(task_id="build", description="Build", tool="run_command")
    node.status = TaskStatus.SUCCESS
    graph.add(node)
    cert = master._issue_completion_certificate(GoalObject(goal=graph.goal), graph, {
        "passed": False, "graph_verification": {"status": "VERIFIED_SUCCESS"},
    })
    assert cert.is_success is False
