"""In-process turn changes with an isolated saved graph and no desktop actions."""
import threading
from unittest.mock import Mock, patch

import pytest

from modules.nova_multitask_engine import NovaMultitaskEngine
from modules.nova_orchestrator import TaskGraph, TaskNode
from modules.nova_resume import ResumeManager, TaskStore


@pytest.fixture
def workers():
    engine = NovaMultitaskEngine()
    engine._broadcast = Mock()
    with patch("modules.nova_goal_arbitrator.get_goal_arbitrator") as arb, \
         patch("modules.nova_router.get_nova_router") as router, \
         patch("modules.nova_master_planner.get_master_planner") as planner:
        arb.return_value.submit_goal.side_effect = lambda **kw: Mock(goal_id=kw["goal_id"])
        try:
            yield engine, router.return_value, planner.return_value
        finally:
            engine.shutdown()
            engine._thread_pool.shutdown(wait=True)


def test_pause_drains_checkpoint_and_resume_executes_only_remaining_step(workers, tmp_path):
    engine, router, planner = workers
    manager = ResumeManager(TaskStore(tmp_path / "tasks.db", tmp_path / "tasks.json"))
    manager.restore_context = Mock()
    graph = TaskGraph(goal="Build coffee website")
    graph.add(TaskNode(task_id="first", description="Write", tool="write_file"))
    graph.add(TaskNode(task_id="second", description="Verify", tool="read_file", dependencies=["first"]))
    started = threading.Event()
    router.route.return_value = {"intent": "multi_step", "goal": graph.goal}
    calls = []

    def run(goal, session_id, stream, stop_event):
        assert goal == graph.goal and session_id == "mine"
        yield {"type": "event", "event": "PLAN_CREATED", "graph_id": graph.task_id,
               "tasks": [node.to_dict() for node in graph.nodes.values()]}
        calls.append("first")
        graph.nodes["first"].mark_success({"success": True})
        started.set()
        assert stop_event.wait(3)
        # Breaking the generator on stop here used to skip checkpoint persistence.
        yield {"type": "event", "event": "TASK_RESULT", "task_id": "first", "success": True}
        graph.context["status"] = "PAUSED"
        graph.save_checkpoint("interaction_closed")

    def execute(saved):
        assert [node.task_id for node in saved.get_ready_tasks()] == ["second"]
        calls.append("second")
        saved.nodes["second"].mark_success({"success": True})
        yield {"type": "event", "event": "TASK_RESULT", "task_id": "second", "success": True}
        yield {"type": "done", "success": True}

    planner.run.side_effect = run
    planner.resume.side_effect = lambda task_id, session_id, stop_event: manager.resume_task(task_id, stop_event)
    with patch("modules.nova_resume.get_resume_manager", return_value=manager), \
         patch("modules.nova_orchestrator.get_orchestrator") as orch:
        orch.return_value.execute_graph.side_effect = execute
        old_stream = engine.stream_request("Build a website", "mine")
        gid = next(old_stream)["goal_ids"][0]
        assert started.wait(3)
        assert engine.has_control_request("pause tasks", "mine")
        assert engine.submit_request("pause tasks", "mine")["success"]
        engine._executions[gid].future.result(timeout=4)
        assert engine.get_goal_status(gid)["steps"] == {"first": "SUCCESS", "second": "PENDING"}
        assert "1/2 steps" in engine.status_query("tasks ka status", "mine")["reply"]
        assert engine.has_control_request("continue karo", "mine")
        assert not engine.has_control_request("continue karo", "other")
        resumed = engine.stream_request("continue karo", "mine")
        assert next(resumed)["goal_ids"] == [gid]
        old_stream.close()
        done = list(resumed)[-1]
        assert done["success"] and done["goals"][0]["steps"] == {"first": "SUCCESS", "second": "SUCCESS"}
        assert manager.task_store.get_task(graph.task_id)["status"] == "COMPLETED"
        assert calls == ["first", "second"]
        planner.run.assert_called_once()
        planner.resume.assert_called_once()
        router.route.assert_called_once()


def test_named_resume_uses_router_checkpoint_instead_of_replanning(workers):
    engine, router, planner = workers
    router.route.return_value = {"intent": "multi_step", "goal": "Create website", "resume_task_id": "saved"}
    planner.resume.return_value = iter([{"type": "done", "success": True}])
    done = list(engine.stream_request("coffee wala continue karo", "here"))[-1]
    assert done["success"] and done["goals"][0]["graph_id"] == "saved"
    assert planner.resume.call_args.args == ("saved",)
    planner.run.assert_not_called()


def test_child_question_does_not_hide_sibling_or_certify_whole_batch(workers):
    engine, router, planner = workers
    router.route.return_value = {"intent": "multi_step"}

    def run(goal, **kwargs):
        if "website" in goal:
            yield {"type": "clarification_needed", "question": "Which project?"}
        else:
            yield {"type": "event", "event": "COMPLETION_CERTIFICATE", "certificate": {"is_success": True}}
            yield {"type": "done", "success": True, "full_text": "Battery 42 percent"}

    planner.run.side_effect = run
    events = list(engine.stream_request("Build website aur battery status", "here"))
    assert not any(e.get("type") == "clarification_needed" or e.get("event") == "COMPLETION_CERTIFICATE" for e in events)
    assert any(e["type"] == "needs_user" and e["error"] == "Which project?" for e in events)
    assert events[-1]["status"] == "NEEDS_USER" and not events[-1]["success"]
    assert "Which project?" in events[-1]["full_text"] and "Battery 42 percent" in events[-1]["full_text"]
    assert not engine.has_control_request("continue", "here")


@pytest.mark.parametrize("success", [True, False])
def test_stopping_during_direct_action_never_replays_unknown_effect(workers, success):
    engine, router, planner = workers

    def route(goal, session_id, stop_event):
        stop_event.set()
        return {"intent": "os_task", "result": {"success": success}}

    router.route.side_effect = route
    goal = engine.submit_request("open Notepad", "a")["goal_ids"][0]
    engine._executions[goal].future.result(timeout=3)
    if not success:
        for command in ("stop video", "wifi band karo", "don't cancel", "coffee wala continue karo"):
            assert not engine.has_control_request(command, "a")
        assert not engine.submit_request("continue", "a")["success"]
    assert engine.get_goal_status(goal)["state"] == ("COMPLETED" if success else "NEEDS_USER")
    router.route.assert_called_once()
    planner.run.assert_not_called()


def test_closed_stream_never_submits(workers):
    engine, router, _ = workers
    stop = threading.Event()
    stop.set()
    assert list(engine.stream_request("Open Notepad aur battery status", "mine", stop)) == []
    assert engine.get_all_goals_status()["total"] == 0
    router.route.assert_not_called()


def test_continue_while_still_running_never_creates_second_worker(workers):
    engine, router, _ = workers
    started = threading.Event()
    release = threading.Event()

    def route(goal, session_id, stop_event):
        started.set()
        assert release.wait(2)
        return {"intent": "os_task", "result": {"success": True}}

    router.route.side_effect = route
    gid = engine.submit_request("Open calculator", "mine")["goal_ids"][0]
    try:
        assert started.wait(2)
        assert engine.has_control_request("continue karo", "mine")
        assert not engine.has_control_request("continue karo", "other")
        assert "goal_ids" not in engine.submit_request("continue karo", "mine")
    finally:
        release.set()
    engine._executions[gid].future.result(timeout=3)
    router.route.assert_called_once()


def _stored(tmp_path, status="PAUSED", tool="read_file", result=None):
    manager = ResumeManager(TaskStore(tmp_path / "saved.db", tmp_path / "saved.json"))
    graph = TaskGraph(goal="Check information about paymentless service")
    graph.add(TaskNode(task_id="todo", description="Inspect", tool=tool, actual_result=result))
    manager.task_store.save_task(graph.task_id, graph.goal, status, graph.to_dict())
    return manager, graph.task_id


@pytest.mark.parametrize("status", ["ACTIVE", "RUNNING", "CANCELLED", "COMPLETED", "SUCCESS"])
def test_live_and_closed_tasks_do_not_accept_resume(tmp_path, status):
    manager, key = _stored(tmp_path, status=status)
    with patch("modules.nova_orchestrator.get_orchestrator") as orch:
        events = list(manager.resume_task(key))
    orch.assert_not_called()
    assert events[-1]["status"] == "NOT_RESUMABLE"
    assert manager.task_store.get_task(key)["status"] == status


@pytest.mark.parametrize("tool,result", [
    ("read_file", {"requires_user": True}),
    ("read_file", {"status": "PENDING_CONFIRMATION"}),
    ("write_file", {"success": True}),
    ("send_email", None),
    ("delete_files", None),
])
def test_ambiguous_and_confirmation_steps_never_replay(tmp_path, tool, result):
    manager, key = _stored(tmp_path, status="INCOMPLETE", tool=tool, result=result)
    with patch("modules.nova_orchestrator.get_orchestrator") as orch:
        events = list(manager.resume_task(key))
    orch.assert_not_called()
    assert events[-1]["status"] == "NEEDS_USER"
    assert manager.task_store.get_task(key)["status"] == "INCOMPLETE"


def test_startup_marks_abandoned_work_once_status_checks_do_not(tmp_path):
    manager, key = _stored(tmp_path, status="ACTIVE")
    assert manager.detect_interrupted_tasks_on_startup()[0]["status"] == "ACTIVE"
    assert manager.detect_interrupted_tasks_on_startup(mark_interrupted=True)[0]["status"] == "INTERRUPTED"
    assert manager.determine_resume_point(key)["safe_to_resume"]


def test_cancel_after_resume_analysis_wins_before_dispatch(tmp_path):
    manager, key = _stored(tmp_path)
    with patch("modules.nova_orchestrator.get_orchestrator") as orch:
        stream = manager.resume_task(key)
        assert next(stream)["type"] == "sentence"
        manager.task_store.update_status(key, "CANCELLED")
        assert list(stream)[-1]["status"] == "STALE_RESUME"
        orch.return_value.execute_graph.assert_not_called()
    assert manager.task_store.get_task(key)["status"] == "CANCELLED"


def test_two_managers_cannot_resume_same_snapshot(tmp_path):
    manager, key = _stored(tmp_path)
    other = ResumeManager(TaskStore(tmp_path / "saved.db", tmp_path / "saved.json"))
    first = manager.resume_task(key)
    second = other.resume_task(key)
    assert next(first)["type"] == next(second)["type"] == "sentence"

    def execute(graph):
        graph.nodes["todo"].mark_success({"success": True})
        yield {"type": "done", "success": True}

    with patch("modules.nova_orchestrator.get_orchestrator") as orch:
        orch.return_value.execute_graph.side_effect = execute
        assert list(first)[-1]["success"]
        assert list(second)[-1]["status"] == "STALE_RESUME"
        orch.return_value.execute_graph.assert_called_once()
    assert manager.task_store.get_task(key)["status"] == "COMPLETED"


def test_website_prompt_metadata_does_not_block_safe_checkpoint(tmp_path):
    manager, key = _stored(tmp_path, tool="develop_project")
    saved = manager.task_store.get_task(key)
    saved["graph"]["nodes"]["todo"]["arguments"] = {
        "task_packet": {"instructions": "No deployment. Do not deploy or send anything."},
        "workspace": "safe-demo",
    }
    manager.task_store.save_task(key, saved["goal"], "PAUSED", saved["graph"])
    assert manager.determine_resume_point(key)["safe_to_resume"]


def test_crash_mid_resume_keeps_unknown_step_out_of_future_dispatch(tmp_path):
    manager, key = _stored(tmp_path)

    def execute(graph):
        graph.nodes["todo"].mark_running()
        raise RuntimeError("stopped during dispatch")

    with patch("modules.nova_orchestrator.get_orchestrator") as orch:
        orch.return_value.execute_graph.side_effect = execute
        with pytest.raises(RuntimeError, match="stopped during dispatch"):
            list(manager.resume_task(key))
        assert manager.task_store.get_task(key)["status"] == "INCOMPLETE"
        assert list(manager.resume_task(key))[-1]["status"] == "NEEDS_USER"
        orch.return_value.execute_graph.assert_called_once()


def test_explicit_retry_resumes_failed_coding_graph_and_preserves_manual_edits(tmp_path):
    from modules.nova_router import NovaRouter
    manager = ResumeManager(TaskStore(tmp_path / "retry.db", tmp_path / "retry.json"))
    ws = tmp_path / "NextStore"
    ws.mkdir()
    manual = ws / "manual_edit.txt"
    manual.write_text("keep my manual edit", encoding="utf-8")

    graph = TaskGraph(goal="Build Next.js storefront")
    graph.context["session_id"] = "retry-sess"
    node = TaskNode(
        task_id="dev1",
        description="Implement Next.js storefront",
        tool="develop_project",
        agent_id="developer_agent",
        params={"workspace": str(ws), "preferred_stack": "nextjs", "test_command": "npm test", "build_command": "npm run build"},
    )
    node.status = "FAILED"
    node.recovery_strategy = "ASK_USER"
    node.actual_result = {"success": False, "error": "Dependency setup failed"}
    graph.add(node)
    manager.task_store.save_task(graph.task_id, graph.goal, "FAILED", graph.to_dict())

    with patch("modules.nova_resume.get_resume_manager", return_value=manager):
        router = NovaRouter.__new__(NovaRouter)
        routed = router.route("phir se try karo", session_id="retry-sess")
    assert routed["action"] == "resume_checkpoint"
    assert routed["resume_task_id"] == graph.task_id

    def finish(g):
        n = g.nodes["dev1"]
        assert n.params["workspace"] == str(ws)
        assert n.params["preferred_stack"] == "nextjs"
        n.mark_success({"success": True})
        yield {"type": "done", "success": True}

    with patch("modules.nova_orchestrator.get_orchestrator") as orch:
        orch.return_value.execute_graph.side_effect = finish
        events = list(manager.resume_task(graph.task_id, explicit_retry=True))
    assert events[-1]["success"] is True
    assert manual.read_text(encoding="utf-8") == "keep my manual edit"
