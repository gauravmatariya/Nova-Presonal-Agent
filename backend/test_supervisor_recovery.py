"""Exercise the coordinator with local files and failure injection only."""
import json
import threading
from collections import Counter
from unittest.mock import Mock, patch

import pytest

from modules.nova_orchestrator import NovaOrchestrator, ResourceLockManager, TaskGraph, TaskNode
from modules.nova_resume import ResumeManager, TaskStore


@pytest.fixture
def worker(tmp_path):
    worker = NovaOrchestrator()
    worker._lock_manager = ResourceLockManager()
    worker._dispatcher._get_engine = Mock()
    with patch("modules.screen_awareness.get_screen_awareness_engine"), \
         patch("modules.memory.get_memory_manager"), patch("modules.nova_resume.get_resume_manager") as rm:
        worker.store = TaskStore(tmp_path / "store.db", tmp_path / "store.json")
        rm.return_value.task_store = worker.store
        yield worker
    assert not worker._lock_manager._lock_owners


def add(graph, key, tool, deps=(), **kwargs):
    node = TaskNode(key, key, tool, dependencies=list(deps), **kwargs)
    graph.add(node)
    return node


def test_failed_parallel_sibling_retries_alone_and_unblocks_child(worker):
    for _ in range(2):
        graph = TaskGraph("same request in two separate sessions")
        add(graph, "good", "wait", agent_id="action_engine", checkpoint_name="good")
        add(graph, "flaky", "wait", agent_id="action_engine")
        add(graph, "last", "wait", ["flaky", "good"])
        calls = Counter()
        barrier = threading.Barrier(2)

        def dispatch(node, context):
            calls[node.task_id] += 1
            if node.task_id != "last" and calls[node.task_id] == 1:
                barrier.wait(3)
                if node.task_id == "flaky":
                    raise TimeoutError("timeout")
            if node.task_id == "last":
                assert set(context["task_results"]) == {"good", "flaky"}
            return {"success": True, "verification": {"passed": True}}

        worker._dispatcher.dispatch = dispatch
        events = list(worker.execute_graph(graph))
        assert events[-1]["success"], graph.summary()
        assert calls == {"good": 1, "flaky": 2, "last": 1}
        assert any(e.get("event") == "RETRY" for e in events)
        saved = TaskGraph.from_dict(worker.store.get_task(graph.task_id)["graph"])
        assert saved.nodes["flaky"].error is None
        assert len(saved.nodes["flaky"].recovery_history) == 1
        assert saved.context["failed_tasks"] == []
        assert saved.checkpoints["good"]["completed_nodes"] == ["good"]
        assert set(saved.context["completed_tasks"]) == set(graph.nodes)


@pytest.mark.parametrize("status", ["BLOCKED_BY_SECURITY", "AUTHORIZATION_REQUIRED", "DUPLICATE_DETECTED", "PAUSED"])
def test_refused_assignment_never_replayed_or_promoted(worker, status):
    graph = TaskGraph("approval")
    add(graph, "one", "read_file", agent_id="file_document_agent")
    add(graph, "two", "wait", ["one"])
    worker._dispatcher.dispatch = Mock(return_value={"success": False, "status": status, "error": "timeout"})
    events = list(worker.execute_graph(graph))
    worker._dispatcher.dispatch.assert_called_once()
    assert not events[-1]["success"]
    assert graph.nodes["one"].result["requires_user"]
    assert graph.nodes["two"].status == "BLOCKED"


def test_contradictory_result_cannot_repeat_external_action(worker):
    graph = TaskGraph("draft")
    node = add(graph, "send", "send_email", agent_id="communications_agent")
    worker._dispatcher.dispatch = Mock(return_value={"success": True, "verification": {"passed": False}})
    events = list(worker.execute_graph(graph))
    worker._dispatcher.dispatch.assert_called_once()
    assert events[-1]["success"] is False
    assert node.result["requires_user"]


def test_failure_budget_stops_and_new_graph_has_independent_attempts(worker):
    for _ in range(2):
        graph = TaskGraph("same")
        add(graph, "read", "read_file", max_retries=2)
        worker._dispatcher.dispatch = Mock(return_value={"success": False, "error": "fixture"})
        events = list(worker.execute_graph(graph))
        assert not events[-1]["success"]
        assert worker._dispatcher.dispatch.call_count == 3


@pytest.mark.parametrize("parallel", [True, False])
def test_close_saves_verified_completion_even_while_draining(worker, parallel):
    graph = TaskGraph("interrupted")
    graph._interaction_stop = threading.Event()
    add(graph, "first", "wait")
    if parallel:
        add(graph, "second", "wait")
    add(graph, "later", "wait", list(graph.nodes))
    barrier = threading.Barrier(len(graph.nodes)-1)

    def dispatch(node, context):
        barrier.wait(3)
        graph._interaction_stop.set()
        return {"success": True, "verification": {"passed": True}}

    worker._dispatcher.dispatch = dispatch
    list(worker.execute_graph(graph))
    saved = worker.store.get_task(graph.task_id)
    assert saved["status"] == "PAUSED"
    restored = TaskGraph.from_dict(saved["graph"])
    assert restored.nodes["later"].status == "PENDING"
    assert all(n.status == "SUCCESS" for k, n in restored.nodes.items() if k != "later")


def test_failed_agent_direct_fallback_reads_real_file(worker, tmp_path):
    path = tmp_path / "note.txt"
    path.write_text("project A")
    graph = TaskGraph("read")
    node = add(graph, "read", "read_file", agent_id="file_document_agent", params={"path": str(path)})
    with patch("modules.agent_registry.get_agent_registry") as registry:
        registry.return_value.get_agent.return_value = None
        events = list(worker.execute_graph(graph))
    assert node.result["content"] == "project A"
    assert events[-1]["success"]
    assert any(e.get("agent") == "nova" for e in events)


def test_lock_contention_before_fallback_preserves_original_assignment(worker, tmp_path):
    path = tmp_path / "note.txt"
    path.write_text("same project")
    graph = TaskGraph("read")
    node = add(graph, "read", "read_file", agent_id="file_document_agent", params={"path": str(path)})
    run = worker._run_step
    attempts = []

    def contend(step, plan, context):
        attempts.append(step.pending_fallback)
        if attempts == [False, True]:
            return {"success": False, "error_code": "AGENT_BUSY", "not_started": True}
        return run(step, plan, context)

    with patch("modules.agent_registry.get_agent_registry") as registry, \
         patch.object(worker, "_run_step", side_effect=contend):
        registry.return_value.get_agent.return_value = None
        events = list(worker.execute_graph(graph))
    assert attempts == [False, True, True]
    assert events[-1]["success"] and node.result["content"] == "same project"
    registry.return_value.get_agent.assert_called_once()


def test_busy_then_available_specialist_stays_on_same_assignment(worker):
    graph = TaskGraph("queue")
    node = add(graph, "job", "analyze_data", agent_id="data_excel_agent", max_retries=0)
    with patch("modules.agent_registry.get_agent_registry") as registry:
        reg = registry.return_value
        reg.get_agent.return_value.status.value = "ONLINE"
        reg.dispatch_to_agent.side_effect = [
            {"success": False, "error_code": "AGENT_BUSY", "status": "BLOCKED_BY_CAPABILITY", "not_started": True},
            {"success": True, "task_id": node.task_id},
        ]
        events = list(worker.execute_graph(graph))
    assert events[-1]["success"]
    packets = [c.args[1] for c in reg.dispatch_to_agent.call_args_list]
    assert [p.context["force_dispatch"] for p in packets] == [False, True]
    assert all(p.goal_id == graph.task_id for p in packets)


def make_site(root):
    root.mkdir()
    (root / "package.json").write_text(json.dumps({"scripts": {
        "build": "node --check app.js", "test": "node --test app.test.cjs"}}))
    (root / "app.js").write_text("module.exports = () => 42;")
    (root / "index.html").write_text("<main>Fixture</main>")
    (root / "app.test.cjs").write_text(
        "require('node:test')('app result', () => require('node:assert').equal(require('./app')(), 42))")


@pytest.mark.parametrize("broken", [False, True])
def test_offline_qa_uses_real_same_workspace_checks(worker, tmp_path, broken):
    root = tmp_path / "Coffee project"
    make_site(root)
    if broken:
        (root / "app.js").write_text("module.exports = () => 0;")
    before = (root / "app.js").read_bytes()
    graph = TaskGraph("check project")
    dev = add(graph, "dev", "develop_project", params={"workspace": str(root)})
    dev.mark_success({"success": True})
    qa = add(graph, "qa", "qa_project", ["dev"], agent_id="testing_qa_agent",
             params={"test_cwd": str(root), "test_command": "npm test", "build_command": "npm run build"})
    with patch("modules.agent_registry.get_agent_registry") as registry:
        registry.return_value.get_agent.return_value = None
        events = list(worker.execute_graph(graph))
    assert events[-1]["success"] is (not broken), qa.error
    assert qa.recovery_history[0]["strategy"] == "use_fallback"
    assert (root / "app.js").read_bytes() == before
    assert (qa.status == "SUCCESS") is (not broken)
    if not broken:
        assert qa.result["tests_run"][0]["passed"] == 1



def test_memory_cannot_replace_literal_paths_commands_or_note_content(worker):
    context = {"current_file": "old.py", "current_browser": "chrome", "current_folder": "folder A",
               "task_id": "graph-A", "task_results": {"research": {"output": "Keep it open in the browser."}}}
    args = {"content": "{{research.output}}", "path": "browser/app.js", "cmd": "echo it", "folder": "usi folder"}
    resolved = worker._dispatcher._resolve_params(args, context)
    assert resolved == {**args, "folder": "folder A", "content": "Keep it open in the browser."}


def test_full_website_assignment_and_acceptance(worker, tmp_path):
    """Real planner, LangGraph, local npm, QA, recovery, SQLite and final verification."""
    from modules.nova_master_planner import NovaMasterPlanner, GoalObject
    from modules.agents import coding, prompt_creator, task_verification, testing_qa
    from modules.agents.coding_db import CodingDB
    from modules.agents.testing_qa_db import TestingQADB
    from modules.agents.task_verification_db import TaskVerificationDB
    master = NovaMasterPlanner()
    workspace = tmp_path / "My coffee site"
    make_site(workspace)
    goal = GoalObject(goal="Run existing website named CoffeeProject", domain_class=["CODE"])
    graph = master._decompose_goal(goal, str(workspace))
    master._decompose_goal = Mock(return_value=graph)
    master._understand = Mock(return_value=goal)
    master._check_resume_intent = Mock(return_value=None)
    master._resolve_existing_project = Mock(return_value=(None, str(workspace)))
    master._get_orchestrator = Mock(return_value=worker)
    master._multitasking = Mock()
    master._multitasking.evaluate_interruption.return_value = (None, None)
    master._update_session_context = Mock()
    verifier = task_verification.TaskVerificationAgent(TaskVerificationDB(str(tmp_path/"verify.db")))
    with patch.object(prompt_creator, "get_prompt_creator_db", return_value=prompt_creator.PromptCreatorDB(str(tmp_path/"packets.db"))), \
         patch.object(coding, "get_coding_db", return_value=CodingDB(str(tmp_path/"dev.db"))), \
         patch.object(coding, "get_developer_agent", return_value=coding.DeveloperAgent()), \
         patch.object(coding.DevModelRouter, "complete", return_value=None) as model, \
         patch.object(testing_qa, "get_testing_qa_db", return_value=TestingQADB(str(tmp_path/"qa.db"))), \
         patch.object(task_verification, "get_task_verification_agent", return_value=verifier), \
         patch("modules.nova_conversation_engine.get_conversation_engine") as ce, \
         patch("modules.nova_context_engine.get_target_memory"), \
         patch("modules.nova_context_assembler.get_context_assembler") as assembler:
        ce.return_value.recall_project_context.return_value = None
        assembler.return_value.quality_gate.evaluate.return_value = (1.0, True, "")
        from modules.memory import get_memory_manager
        get_memory_manager().get_preferred_agent_strategy.return_value = None
        events = list(master.run(goal.goal, "website-e2e"))
    assert events[-1].get("success"), [(n.tool, n.status, n.error) for n in graph.nodes.values()]
    assert events[-1]["certificate"]["is_success"]
    assert worker.store.get_task(graph.task_id)["status"] == "COMPLETED"
    assert len(graph.nodes) == len(graph.context["completed_tasks"]) == 4
    assert next(n for n in graph.nodes.values() if n.tool == "qa_project").result["passed"] > 0
    model.assert_not_called()


def test_plan_api_preserves_graph_and_controls_do_not_cross_goals(worker):
    from modules.nova_goal_planner import NovaGoalPlanner
    a, b = TaskGraph("first"), TaskGraph("second")
    add(a, "a", "wait", params={"seconds": 0})
    add(b, "b", "wait", params={"seconds": 0})
    goal = worker.create_goal("first")
    with patch.object(NovaGoalPlanner, "plan", return_value=a):
        assert worker.create_task_graph(worker.create_plan(goal)) is a
    worker._register_graph(b)
    assert worker.get_graph(goal.goal_id) is a
    assert worker.get_task_status("unknown")["found"] is False
    assert not worker.cancel_task("unknown")
    assert worker.pause_task(goal.goal_id)
    assert not a._runnable.is_set() and b._runnable.is_set()
    assert worker.resume_task(goal.goal_id)
    assert worker.cancel_task(goal.goal_id)
    assert a.cancelled and not b.cancelled
    assert list(worker.execute_graph(b))[-1]["success"]


def test_cancel_does_not_poison_next_run(worker):
    graph = TaskGraph("cancel")
    add(graph, "one", "wait")
    worker._register_graph(graph)
    worker.cancel()
    assert graph.cancelled
    new = TaskGraph("next")
    add(new, "two", "wait", params={"seconds": 0})
    assert list(worker.execute_graph(new))[-1]["success"]


def test_cancel_during_recovery_stops_retries(worker):
    graph = TaskGraph("read")
    add(graph, "retry", "wait")
    worker._dispatcher.dispatch = Mock(return_value={"success": False, "error": "timeout"})
    for event in worker.execute_graph(graph):
        if event.get("event") == "RETRY":
            worker.cancel_task(graph.task_id)
    worker._dispatcher.dispatch.assert_called_once()
    assert worker.store.get_task(graph.task_id)["status"] == "CANCELLED"


@pytest.mark.parametrize("close_at", [None, "RECOVERY_STARTED", "TASK_STARTED"])
def test_confirmed_developer_failure_uses_nova_without_regenerating_site(worker, tmp_path, close_at):
    from modules.agents import coding
    root = tmp_path / "Coffee project"
    make_site(root)
    original = (root / "index.html").read_bytes()
    graph = TaskGraph("repair")
    node = add(graph, "dev", "develop_project", agent_id="developer_agent",
               params={"workspace": str(root), "task_type": "feature",
                       "test_command": "npm test", "build_command": "npm run build"})
    (root / "app.js").write_text("module.exports = () => 41;")
    with patch("modules.agent_registry.get_agent_registry") as reg, \
         patch.object(coding, "get_coding_db", return_value=Mock()), \
         patch.object(coding, "get_developer_agent", return_value=coding.DeveloperAgent()) as dev:
        reg.return_value.get_agent.return_value.status.value = "ONLINE"
        reg.return_value.dispatch_to_agent.return_value = {
            "success": False, "status": "FAILED", "files_created": [str(root / "app.js")],
            "tests_run": [{"success": False, "returncode": 1, "command": "npm test",
                           "stderr": "AssertionError: 41 != 42"}]}
        dev.return_value._llm.complete = Mock(return_value=json.dumps({
            "fix": {"file": "app.js", "new_code": "module.exports = () => 42;"}, "confidence": 0.9}))
        if close_at:
            graph._interaction_stop = threading.Event()
            manager = ResumeManager(worker.store)
            with patch("modules.nova_resume.get_resume_manager", return_value=manager), \
                 patch("modules.nova_orchestrator.get_orchestrator", return_value=worker):
                for event in worker.execute_graph(graph):
                    if event.get("event") == close_at and node.pending_fallback:
                        graph._interaction_stop.set()
                assert graph._interaction_stop.is_set()
                dev.return_value._llm.complete.assert_not_called()
                assert worker.store.get_task(graph.task_id)["status"] == "PAUSED"
                assert manager.load_task(graph.task_id).nodes["dev"].pending_fallback
                events = list(manager.resume_task(graph.task_id))
                node = manager.load_task(graph.task_id).nodes["dev"]
                assert not node.pending_fallback
                assert any(e.get("agent") == "nova" for e in events)
        else:
            events = list(worker.execute_graph(graph))
    assert events[-1]["success"], node.error
    assert node.result["tests_run"][0]["passed"] == 1
    assert (root / "index.html").read_bytes() == original
    reg.return_value.dispatch_to_agent.assert_called_once()
    dev.return_value._llm.complete.assert_called_once()
    assert node.recovery_history[0]["strategy"] == "use_fallback"


@pytest.mark.parametrize("change", ["path", "history", "marker", "task", "review"])
def test_changed_fallback_checkpoint_cannot_replay_assignment(worker, tmp_path, change):
    graph = TaskGraph("read")
    graph._interaction_stop = threading.Event()
    node = add(graph, "read", "read_file", agent_id="file_document_agent",
               params={"path": str(tmp_path / "note.txt")})
    worker._dispatcher.dispatch = Mock(return_value={"success": False, "error_code": "AGENT_NOT_FOUND"})
    for event in worker.execute_graph(graph):
        if event.get("event") == "RECOVERY_STARTED":
            graph._interaction_stop.set()
    saved = worker.store.get_task(graph.task_id)["graph"]
    data = saved["nodes"][node.task_id]
    assert data["pendingFallback"]
    if change == "path":
        data["arguments"]["path"] = str(tmp_path / "other.txt")
    elif change == "history":
        data["recoveryHistory"] = []
    elif change == "marker":
        del data["pendingFallback"]
    elif change == "task":
        data["recoveryHistory"][-1]["taskId"] = "other"
    else:
        data["actualResult"]["requires_user"] = True
    worker.store.save_task(graph.task_id, graph.goal, "PAUSED", saved)
    with patch("modules.nova_orchestrator.get_orchestrator", return_value=worker), \
         patch.object(worker, "_nova_fallback") as repair:
        events = list(ResumeManager(worker.store).resume_task(graph.task_id))
    assert not events[-1]["success"]
    repair.assert_not_called()
    worker._dispatcher.dispatch.assert_called_once()


def test_busy_result_after_side_effect_is_not_retried(worker):
    graph = TaskGraph("external")
    add(graph, "side_effect", "send_email", agent_id="communications_agent")
    worker._dispatcher.dispatch = Mock(return_value={"success": False, "error_code": "AGENT_BUSY",
                                                        "actions_taken": ["submitted"]})
    assert not list(worker.execute_graph(graph))[-1]["success"]
    worker._dispatcher.dispatch.assert_called_once()
