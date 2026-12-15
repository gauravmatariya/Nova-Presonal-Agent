"""Exercise the real voice/typed stream with inert workers and no desktop I/O."""
import json
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
import main
from modules.nova_multitask_engine import NovaMultitaskEngine, decompose_multi_goal
from modules.nova_router import NovaRouter


def planned_events():
    yield {"type": "event", "event": "PLAN_CREATED", "graph_id": "graph",
           "tasks": [{"task_id": "a", "status": "SUCCESS"}, {"task_id": "b"}]}
    yield {"type": "event", "event": "TASK_STARTED", "task_id": "b", "description": "PRIVATE"}
    yield {"type": "event", "event": "TASK_DISPATCHED", "task_id": "b"}
    yield {"type": "event", "event": "TASK_RESULT", "task_id": "b", "success": False}
    yield {"type": "event", "event": "TASK_STARTED", "task_id": "b", "agent": "nova"}
    yield {"type": "event", "event": "TASK_RESULT", "task_id": "b", "success": True}
    yield {"type": "done", "success": True, "full_text": "Finished"}


def test_stream_progress_counts_and_session_scoped_follow_up():
    engine = NovaMultitaskEngine()
    router = Mock()
    router.route.return_value = {"intent": "multi_step", "goal": "Build coffee website"}
    with patch.object(main, "restricted", return_value=False), patch.object(main, "get_memory"), \
         patch.object(main, "_record_memory_and_turn"), patch.object(main, "get_nova_router", return_value=router), \
         patch("modules.nova_multitask_engine.get_multitask_engine", return_value=engine), \
         patch("modules.nova_master_planner.get_master_planner") as planner:
        planner.return_value.run.return_value = planned_events()
        response = TestClient(main.app).post("/api/chat/stream", json={"message": "Build coffee website", "session_id": "mine"})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        progress = [e for e in events if e["type"] == "task_progress" and "total" in e]
        assert [(e["completed"], e["total"]) for e in progress] == [(1, 2)] * 4 + [(2, 2)]
        assert "PRIVATE" not in str(progress)
        assert events[-1]["success"] is True
        planner.return_value.run.assert_called_once()
        real = NovaRouter.__new__(NovaRouter)
        for query in ["Hey Nova, pichhle task ka kya hua?", "website ka status", "कितना काम हुआ", "is my task done?"]:
            answer = real.route(query, "mine")
            assert answer["action"] == "multitask_status"
            assert "coffee" in answer["speak"] and "2/2" in answer["speak"]
            assert "coffee" not in real.route(query, "other")["speak"]


def test_status_during_plan_and_no_success_on_exhaustion_or_bad_verification():
    engine = NovaMultitaskEngine()
    it = engine.observe_plan(iter(list(planned_events())[:-1]), "first website", "s")
    next(it)
    assert "first website" in engine.status_query("kya kar rahi ho", "s")["reply"]
    assert not engine.has_control_request("stop", "s")
    list(it)
    assert "failed" in engine.status_query("task status", "s")["reply"]
    event = {"type": "done", "success": True, "certificate": {"is_success": False}}
    assert not list(engine.observe_plan([event], "another", "s"))[-1]["success"]
    assert engine.status_query("battery status", "s") is None
    assert engine.status_query("research status", "s") is None


def test_action_tags_use_actual_result_once_and_never_claim_failed_work_completed():
    with patch.object(main, "get_action_engine"), patch("modules.task_planner.get_autonomous_agent") as agent, \
         patch("modules.screen_agent.get_screen_agent") as screen:
        agent.return_value.run.return_value = {"success": True, "completed_steps": 2, "total_steps": 2,
                                               "final_verification": {"verified": True}}
        screen.return_value.execute_task.return_value = {"success": True, "steps_completed": 1, "total_steps": 1,
                                                         "final_verification": {"verified": False}}
        reply, actions = main._execute_chat_actions("All done [ACTION:autonomous_plan:first] [ACTION:autonomous:second]")
        assert [a["success"] for a in actions] == [True, False]
        assert "All done" not in reply and "second" in reply
        agent.return_value.run.assert_called_once_with("first")
        screen.return_value.execute_task.assert_called_once_with(task="second")


def test_dependent_steps_are_not_parallel_goals():
    for command in ("Create a folder and build the website in it", "Research India and save it in notes",
                    "Create a website and test it in Chrome", "Folder banao aur usmein website banao"):
        assert decompose_multi_goal(command) == [command]


def test_workspace_no_results_is_not_a_success_by_default():
    router = Mock()
    router.route.return_value = {"intent": "workspace_task", "speak": "Plan failed.",
                                 "plan_result": {"success": False, "results": []}}
    with patch.object(main, "restricted", return_value=False), patch.object(main, "get_memory"), \
         patch.object(main, "_record_memory_and_turn"), patch.object(main, "get_nova_router", return_value=router), \
         patch.object(main, "get_brain", side_effect=AssertionError("Do not replay failed task")):
        client = TestClient(main.app)
        payload = {"message": "create folder", "session_id": "workspace-test"}
        assert client.post("/api/chat", json=payload).json()["success"] is False
        sse = client.post("/api/chat/stream", json=payload)
        assert json.loads(sse.text.strip().split("data: ")[-1])["success"] is False


def test_background_plan_progress_survives_failed_retry_and_matches_direct_plan():
    engine = NovaMultitaskEngine()
    engine._broadcast = Mock()
    engine._goal_events = lambda _: planned_events()
    arbiter = Mock()
    arbiter.submit_goal.side_effect = lambda **kw: Mock(goal_id=kw["goal_id"])
    try:
        with patch("modules.nova_goal_arbitrator.get_goal_arbitrator", return_value=arbiter):
            result = list(engine.stream_request("Build coffee website", "agent"))
        assert [e["completed"] for e in result if e["type"] == "task_progress"] == [1, 1, 1, 1, 2]
        assert result[-1]["success"] is True
        assert "2/2" in engine.status_query("task status", "agent")["reply"]
    finally:
        engine._thread_pool.shutdown(wait=True)
