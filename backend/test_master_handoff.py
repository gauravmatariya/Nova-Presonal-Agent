"""Coverage for master planning, session isolation and specialist handoff."""
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from modules.nova_master_planner import GoalObject, NovaMasterPlanner
from modules.nova_orchestrator import TaskGraph, TaskNode


def test_notes_workflow_only_delegates_research():
    master = NovaMasterPlanner()
    goal = GoalObject(goal="Semiconductor research karo aur notes likho", domain_class=["RESEARCH"])
    graph = master._decompose_goal(goal)
    master._assign_agents(graph, goal)
    assert [(n.tool, n.agent_id) for n in graph.nodes.values()] == [
        ("research_report", "research_agent"), ("write_file", "action_engine"),
        ("open_note", "action_engine"),
    ]


def test_mixed_goal_uses_registered_tool_owners():
    from modules.agent_registry import get_agent_registry
    goal = GoalObject(goal="Run project QA and prepare a chart", domain_class=["CODE"])
    graph = TaskGraph(goal.goal)
    for tool in ("qa_project", "create_chart", "focus_window", "type_text", "list_files"):
        graph.add(TaskNode(task_id=tool, tool=tool, description=tool, agent_id="developer_agent"))
    master = NovaMasterPlanner()
    master._assign_agents(graph, goal)
    assert [n.agent_id for n in graph.nodes.values()] == [
        "testing_qa_agent", "data_excel_agent", "action_engine", "action_engine", "action_engine",
    ]
    for candidates in master._capability_router.DOMAIN_AGENT_MAP.values():
        assert all(get_agent_registry().get_agent(agent) for agent in candidates)


def test_bad_dependencies_replan_before_execution(tmp_path):
    goal = GoalObject(goal="Coffee website banao", domain_class=["CODE"])
    broken = TaskGraph(goal.goal)
    broken.add(TaskNode(task_id="qa", description="QA", tool="qa_project", dependencies=["missing"]))
    master = NovaMasterPlanner()
    with patch("modules.nova_goal_planner.NovaGoalPlanner.plan", return_value=broken):
        graph = master._decompose_goal(goal, str(tmp_path))
    assert graph is not broken and master._valid_graph(graph)
    nodes = {n.tool: n for n in graph.nodes.values()}
    assert nodes["develop_project"].params["workspace"] == str(tmp_path)
    assert nodes["qa_project"].dependencies == [nodes["develop_project"].task_id]


@pytest.mark.parametrize("request_text", ["Create a comparison chart", "check battery status"])
def test_unknown_plan_never_invents_a_project_or_opens_notepad(request_text):
    master = NovaMasterPlanner()
    goal = GoalObject(goal=request_text, domain_class=["SYSTEM"])
    with patch("modules.nova_goal_planner.NovaGoalPlanner.plan", side_effect=ValueError):
        assert master._decompose_goal(goal) is None


def test_prompt_handoff_preserves_graph_scope_and_requirements(tmp_path):
    from modules.agents import prompt_creator as pc
    master = NovaMasterPlanner()
    goal = GoalObject(goal="Coffee website banao", domain_class=["CODE"], constraints=["No deployment"])
    graph = master._decompose_goal(goal, str(tmp_path))
    master._assign_agents(graph, goal)
    nodes = {n.tool: n for n in graph.nodes.values()}
    expected = list(nodes["develop_project"].params["requirements"])
    stale = SimpleNamespace(current_goal="Different task", current_project="other-project",
                            requirements=["unrelated"], negative_constraints=["unrelated"])
    with patch.object(pc, "get_prompt_creator_db", return_value=pc.PromptCreatorDB(str(tmp_path / "packets.db"))), \
         patch("modules.nova_context_engine.get_target_memory") as memory, \
         patch("modules.memory.get_memory_manager") as manager:
        memory.return_value.get_active_context.return_value = stale
        manager.return_value.get_preferred_agent_strategy.return_value = None
        master._enhance_packets_via_prompt_creator(graph, "website-session")
    for node in (nodes["develop_project"], nodes["qa_project"]):
        assert node.params["task_packet"]["status"] == "APPROVED"
        assert node.params["tool"] == node.tool
        assert node.params["dependencies"] == node.dependencies
        assert node.params["session_id"] == "website-session"
        assert node.params["overall_goal"] == goal.goal
        assert node.params["project_path"] == str(tmp_path)
        assert node.params["active_constraints"] == ["No deployment"]
    assert nodes["develop_project"].params["requirements"] == expected


def test_understanding_preserves_session_id():
    master = NovaMasterPlanner()
    with patch("modules.nova_conversation_engine.get_conversation_engine") as get_engine:
        master._understand("usme color change karo", "project-B")
    assert get_engine.return_value.understand.call_args.kwargs["session_id"] == "project-B"


@pytest.fixture
def planned_master(tmp_path):
    from modules.nova_resume import TaskStore
    master = NovaMasterPlanner()
    master._check_resume_intent = Mock(return_value=None)
    master._understand = Mock(side_effect=lambda msg, sid: GoalObject(goal=msg, domain_class=["CODE"]))
    master._resolve_existing_project = Mock(return_value=(None, None))
    master._enhance_packets_via_prompt_creator = Mock()
    master._get_orchestrator = Mock()
    master._multitasking = Mock()
    master._multitasking.evaluate_interruption.return_value = (None, None)
    master._update_session_context = Mock()
    store = TaskStore(tmp_path / "tasks.db", tmp_path / "tasks.json")
    with patch("modules.nova_conversation_engine.get_conversation_engine") as ce, \
         patch("modules.nova_context_engine.get_target_memory"), \
         patch("modules.nova_resume.get_resume_manager", return_value=SimpleNamespace(task_store=store)), \
         patch("modules.memory.get_memory_manager"), \
         patch("modules.nova_task_scheduler.get_task_scheduler"), \
         patch("modules.nova_context_assembler.get_context_assembler") as assembler:
        ce.return_value.recall_project_context.return_value = None
        assembler.return_value.quality_gate.evaluate.return_value = (1.0, True, "")
        yield master


def test_edit_uses_normal_checkpoint_and_verification_flow(planned_master, tmp_path):
    master = planned_master
    master._resolve_existing_project.return_value = (None, str(tmp_path))
    master._decompose_goal = Mock(side_effect=AssertionError("must not re-plan"))
    worker = master._get_orchestrator.return_value
    def execute(graph):
        node, = graph.nodes.values()
        assert node.agent_id == "developer_agent" and node.tool == "develop_project"
        assert node.params["workspace"] == str(tmp_path)
        node.mark_success({"success": True})
        yield {"type": "event", "event": "PLAN_CREATED"}
        yield {"type": "done", "success": True}
    worker.execute_graph.side_effect = execute
    worker.finalize_goal.return_value = {"passed": True, "graph_verification": {"status": "VERIFIED_SUCCESS"}}
    events = list(master.run("isme color change karo blue", "edit-session"))
    plans = [e for e in events if e.get("event") == "PLAN_CREATED"]
    assert len(plans) == 1 and plans[0]["graph_id"] == events[-1]["certificate"]["final_state"]["graph_id"]
    assert events[-1]["success"] and events[-1]["certificate"]["completed_subtasks"] == [plans[0]["graph_id"] + "_edit"]
    worker.execute_graph.assert_called_once()
    master._update_session_context.assert_called_once()
    second = list(master.run("isme color change karo green", "edit-session"))
    assert second[-1]["success"]
    assert second[-1]["certificate"]["completed_subtasks"] != events[-1]["certificate"]["completed_subtasks"]


@pytest.mark.parametrize("message, name", [
    ("build a website named BakerySite", "BakerySite"),
    ("Aaj BakerySite naam ki website banao", "BakerySite"),
    ('Build a website in folder named "Bakery Site"', "Bakery Site"),
])
def test_explicit_name_wins_over_active_and_fuzzy_memory(tmp_path, message, name):
    from modules.nova_goal_planner import _extract_name
    from modules.nova_project_memory import _extract_project_name
    master = NovaMasterPlanner()
    active, stale, exact = [SimpleNamespace(name=n, workspace_path=str(tmp_path / n), project_type="website")
                            for n in ("CoffeeSite", name + "Old", name)]
    for project in (active, stale, exact):
        (tmp_path / project.name).mkdir()
    goal = GoalObject(goal=message, domain_class=["CODE"])
    assert _extract_name(message) == name
    assert _extract_project_name(message) == name
    assert master._extract_scope_constraints(message)["folder_name"] == name
    with patch("modules.nova_project_memory.get_project_memory_store") as store, \
         patch("os.path.expanduser", return_value=str(tmp_path)):
        store.return_value.get_active_for_session.return_value = active
        store.return_value.find_by_name.return_value = [stale]
        assert master._resolve_existing_project(goal, "session") == (None, None)
        store.return_value.find_by_name.return_value = [stale, exact]
        assert master._resolve_existing_project(goal, "session") == (exact, exact.workspace_path)


def test_named_site_rejects_unrelated_temporal_recall(planned_master, tmp_path):
    from modules.nova_conversation_engine import get_conversation_engine
    get_conversation_engine().recall_project_context.return_value = {
        "project_name": "CoffeeSite", "workspace_path": str(tmp_path), "source": "yesterday"}
    planned_master._decompose_goal = Mock(return_value=None)
    events = list(planned_master.run("Aaj BakerySite naam ki website banao", "named-session"))
    assert not any(event.get("event") == "PROJECT_RECALLED" for event in events)
    assert len(planned_master._decompose_goal.call_args.args) == 1


@pytest.mark.parametrize("scenario", ["build", "test", "crash", "rejected", "verified"])
def test_master_persists_verified_status_and_safe_failure_message(planned_master, tmp_path, scenario):
    from modules.nova_resume import TaskStore
    master = planned_master
    graph = TaskGraph("Build the project")
    node = TaskNode(task_id="code", description="Build project", tool="develop_project")
    graph.add(node)
    master._decompose_goal = Mock(return_value=graph)
    worker = master._get_orchestrator.return_value
    def execute(graph):
        node.mark_running()
        if scenario == "crash":
            raise RuntimeError("provider private details")
        if scenario in ("build", "test"):
            node.mark_failed("private details", result={f"{scenario}s_run": [{"success": False}]})
        else:
            node.mark_success({"success": True})
        yield {"type": "done", "success": node.status == "SUCCESS"}
    worker.execute_graph.side_effect = execute
    worker.finalize_goal.return_value = {"passed": scenario != "rejected"}
    events = list(master.run(graph.goal, "ctx"))
    final = events[-1]
    assert final["success"] is (scenario == "verified")
    if scenario in ("build", "test"):
        assert scenario in final["error"]
    assert "private details" not in str(final)
    persisted = TaskStore(tmp_path / "tasks.db", tmp_path / "tasks.json").get_task(graph.task_id)
    assert persisted["status"] == final["status"] == ("COMPLETED" if final["success"] else "INCOMPLETE")
    if scenario == "crash":
        assert persisted["graph"]["nodes"]["code"]["status"] == "NEEDS_USER"
    worker.execute_graph.assert_called_once()


def test_new_project_cannot_reuse_stale_recall(planned_master, tmp_path):
    master = planned_master
    master._session_contexts["live"] = {"recalled_project": {"workspace_path": str(tmp_path)}}
    master._decompose_goal = Mock(return_value=None)
    events = list(master.run("nayi website banao", "live"))
    master._resolve_existing_project.assert_not_called()
    assert len(master._decompose_goal.call_args.args) == 1
    assert events[-1]["success"] is False
    master._multitasking.register_goal.assert_not_called()


def test_stopped_plan_is_checked_before_checkpoint(planned_master):
    master = planned_master
    stopped = threading.Event()
    stopped.set()
    graph = TaskGraph("Test request")
    graph.add(TaskNode(task_id="a", tool="open_note", description="Show file", risk="HIGH"))
    graph.save_checkpoint = Mock()
    master._decompose_goal = Mock(return_value=graph)
    with patch("modules.agents.security.get_security_agent") as security:
        check = security.return_value.evaluate_task_packet
        check.return_value = {"decision": "REQUIRE_CONFIRMATION"}
        assert list(master.run(graph.goal, stop_event=stopped))[-1]["type"] == "security_blocked"
        graph.save_checkpoint.assert_not_called()
        check.return_value = {"decision": "ALLOW"}
        event = list(master.run(graph.goal, stop_event=stopped))[-1]
        assert event["event"] == "TASK_PAUSED" and event["task_id"] == graph.task_id
        graph.save_checkpoint.assert_called_once()
    master._get_orchestrator.assert_not_called()


def test_incomplete_memory_includes_pending_and_failed_steps():
    master = NovaMasterPlanner()
    graph = TaskGraph("Project")
    graph.context["completed_tasks"] = ["qa", "qa"]
    for tid, status in (("build", "SUCCESS"), ("qa", "FAILED"), ("preview", "PENDING")):
        graph.add(TaskNode(task_id=tid, tool=tid, description=tid, status=status))
    goal = GoalObject(goal=graph.goal)
    cert = master._issue_completion_certificate(goal, graph, {"passed": True})
    assert not cert.is_success and cert.completed_subtasks == ["build"]
    with patch("modules.nova_task_resume_engine.save_task_episode") as save, \
         patch("modules.nova_project_memory.writeback_task_memory"), \
         patch("modules.nova_context_engine.get_target_memory"):
        master._update_session_context("session", goal, cert)
    assert save.call_args.kwargs["unfinished_steps"] == ["qa", "preview"]
    ctx = master.get_session_context("session")
    assert ctx["last_graph_id"] == graph.task_id
    assert [step["task_id"] for step in ctx["last_unfinished"]] == ["qa", "preview"]
