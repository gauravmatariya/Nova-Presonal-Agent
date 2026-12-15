"""Exercise control signals without opening applications or calling a provider."""
import json
import threading
from unittest.mock import Mock, patch

import pytest

from modules.nova_master_planner import NovaMasterPlanner
from modules.nova_multitask_engine import NovaMultitaskEngine
from modules.nova_orchestrator import NovaOrchestrator, TaskGraph, TaskNode


@pytest.fixture
def live():
    master = NovaMasterPlanner()
    worker = NovaOrchestrator()
    master._get_orchestrator = Mock(return_value=worker)
    master._understand = Mock(side_effect=AssertionError("Control must not replan"))
    graphs = []
    with patch("modules.nova_task_scheduler.get_task_scheduler"):
        for name in ("mine", "other"):
            graph = TaskGraph("demo")
            graph.add(TaskNode("step", "Local check", "wait", {"seconds": 0}))
            graph._interaction_stop = threading.Event()
            worker._register_graph(graph)
            master.multitasking.register_goal(name + "-goal", "demo", name, graph=graph)
            graphs.append(graph)
        yield master, *graphs


def test_live_goal_stays_in_its_session_and_never_replans(live):
    master, first, other = live
    assert NovaMultitaskEngine._control_action("ruk jao") == "pause"
    for text, expected in [("ruk jao", "PAUSED"), ("pause", "PAUSED"), ("continue karo", "RESUMED"),
                           ("resume", "RUNNING"), ("pause", "PAUSED"), ("cancel", "CANCELLED")]:
        sentence, result = master.run(text, "mine")
        assert result["success"] and result["interruption"] == expected
        assert result["goal_id"] == "mine-goal" and result["text"] == sentence["text"]
        assert first._runnable.is_set() == (expected != "PAUSED")
        assert other._runnable.is_set() and not other.cancelled
    assert first.cancelled
    assert master.multitasking._completed_goals["mine-goal"].status == "CANCELLED"
    master._understand.assert_not_called()


def test_closed_interaction_and_specific_commands_skip_live_control(live):
    master, first, _ = live
    for text in ("stop video", "wifi band karo", "coffee wala continue karo", "don't cancel"):
        assert master.control_live_task(text, "mine") is None
    assert master.control_live_task("continue", "unknown") is None
    master.control_live_task("pause", "mine")
    first._interaction_stop.set()
    assert master.control_live_task("continue", "mine") is None
    assert not first._runnable.is_set()


def test_worker_resumes_pending_step_only(live):
    master, graph, _ = live
    worker = master._get_orchestrator()
    graph.add(TaskNode("next", "Second check", "wait", {"seconds": 0}, dependencies=["step"]))
    worker._dispatcher.dispatch = Mock(return_value={"success": True})
    graph._master_managed = True
    with patch("modules.nova_resume.get_resume_manager"), patch("modules.memory.get_memory_manager"), \
         patch("modules.screen_awareness.get_screen_awareness_engine"):
        stream = worker.execute_graph(graph)
        first = next(e for e in stream if e.get("event") == "TASK_RESULT")
        assert first["task_id"] == "step"
        assert master.control_live_task("pause", "mine")["success"]
        paused = next(e for e in stream if e.get("event") == "TASK_PAUSED")
        assert paused["task_id"] == graph.task_id
        assert master.control_live_task("continue", "mine")["success"]
        assert list(stream)[-1]["success"]
    assert [call.args[0].task_id for call in worker._dispatcher.dispatch.call_args_list] == ["step", "next"]


def test_chat_and_voice_control_one_graph_without_resubmission(live):
    import main
    from fastapi.testclient import TestClient
    master, first, other = live
    client = TestClient(main.app)
    try:
        with patch("modules.nova_master_planner.get_master_planner", return_value=master), \
             patch("modules.nova_multitask_engine.get_multitask_engine") as engine, \
             patch("main.get_nova_router") as router, patch("main.get_memory"), \
             patch("main.get_brain"), patch("main._record_memory_and_turn"):
            engine.return_value.has_control_request.return_value = False
            response = client.post("/api/chat", json={"session_id": "mine", "message": "pause"}).json()
            assert response["status"] == "PAUSED" and not first._runnable.is_set()
            response = client.post("/api/chat/stream", json={"session_id": "mine", "message": "aage badho"})
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            assert [e["type"] for e in events] == ["sentence", "done"]
            assert events[-1]["status"] == "RESUMED" and first._runnable.is_set()
            assert events[-1]["goal_id"] == "mine-goal"
            router.return_value.route.assert_not_called()
            engine.return_value.submit_request.assert_not_called()
            engine.return_value.has_control_request.return_value = True
            engine.return_value.submit_request.return_value = {"reply": "Paused"}
            response = client.post("/api/chat", json={"session_id": "mine", "message": "pause"}).json()
            assert response["provider"] == "nova_multitask_engine"
            assert first._runnable.is_set() and other._runnable.is_set()
    finally:
        client.close()
