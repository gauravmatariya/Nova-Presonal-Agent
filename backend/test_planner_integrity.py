"""Ensure local repair and model handoff preserve the original intent and files."""
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from modules.nova_goal_planner import NovaGoalPlanner, _rule_based_plan
from modules.nova_master_planner import NovaMasterPlanner, GoalObject
from modules.nova_orchestrator import TaskGraph, TaskNode, ToolDispatcher
from modules.agents.task_verification import TaskVerificationAgent, CodeVerifier
from modules.agents.task_verification_db import TaskVerificationDB


def test_llm_id_references_scoped_per_plan():
    planner = NovaGoalPlanner()
    planner._api_key = "offline"
    plan = [{"tool": "read_file", "task_id": "t1", "risk": "high"},
            {"tool": "verify_output", "task_id": "t2", "dependencies": ["t1"],
             "conditions": {"type": "on_success", "task_id": "t1"}, "params": {"expected": "{{t1.output}}"}}]
    with patch("modules.nova_goal_planner._call_groq", return_value=json.dumps(plan)):
        a, b = [planner.plan("Check output") for _ in range(2)]
    assert set(a.nodes).isdisjoint(b.nodes)
    first, second = a.nodes.values()
    assert first.risk == "HIGH"
    assert second.dependencies == [first.task_id] == [second.conditions["task_id"]]
    assert second.params["expected"] == "{{" + first.task_id + ".output}}"


def test_duplicate_model_ids_cannot_overwrite_steps():
    planner = NovaGoalPlanner()
    planner._api_key = "offline"
    response = [{"tool": "wait", "task_id": "t"}, {"tool": "open_app", "task_id": "t"}]
    with patch("modules.nova_goal_planner._call_groq", return_value=json.dumps(response)):
        assert not planner.plan("Check output").nodes


@pytest.mark.parametrize("message,folder", [("Ek Reports naam ka folder banao", "Reports"),
    ('Create a folder named "Coffee Shop"', "Coffee Shop"), ("Desktop par Demo folder banao", "Demo")])
def test_folder_request_only_prepares_one_folder(tmp_path, message, folder):
    with patch("os.path.expanduser", return_value=str(tmp_path)), \
         patch("modules.nova_goal_planner._call_groq") as model:
        graph = NovaGoalPlanner().plan(message)
        model.assert_not_called()
    assert [n.tool for n in graph.nodes.values()] == ["create_directory", "verify_path"]
    assert all(Path(n.target) == tmp_path / "Desktop" / folder for n in graph.nodes.values())


@pytest.mark.parametrize("message", ["run main.py", "run main.py and if it fails fix it",
                                     "copy a file to my folder", "remove old project folder"])
def test_unknown_workspace_cannot_create_sample_files_or_move_downloads(message):
    assert not _rule_based_plan(message)


@pytest.mark.parametrize("code", [0, 1])
def test_run_original_file_and_observe_exit_code_without_replacing_it(tmp_path, code):
    from modules.core.action_engine import ActionEngine
    script = tmp_path / "main.py"
    original = f"raise SystemExit({code})"
    script.write_text(original)
    request = "Run main.py and if it fails fix it"
    graph = NovaGoalPlanner().plan(request, str(tmp_path))
    NovaMasterPlanner()._assign_agents(graph, GoalObject(goal=request, domain_class=["CODE"]))
    run, verify = graph.nodes.values()
    assert run.agent_id == "action_engine" and run.tool == "run_code"
    assert verify.tool == "verify_output" and verify.dependencies == [run.task_id]
    dispatcher = ToolDispatcher()
    with patch("modules.core.action_engine.ActionLog"):
        engine = dispatcher._action_engine = ActionEngine()
    engine.execute = Mock(wraps=engine.execute)
    context = {}
    for node in (run, verify):
        result = dispatcher.dispatch(node, context)
        assert result["success"] == (code == 0), result.get("error")
        if result["success"]:
            node.mark_success(result)
        else:
            node.mark_failed("exit", result=result)
    verifier = TaskVerificationAgent(TaskVerificationDB(str(tmp_path/"verify.db")))
    assert verifier.verify_graph(graph)["all_passed"] == (code == 0)
    engine.execute.assert_called_once()
    assert script.read_text() == original


def test_folder_request_verifies_against_real_directory(tmp_path):
    with patch("os.path.expanduser", return_value=str(tmp_path)):
        graph = NovaGoalPlanner().plan("Ek Demo folder banao")
    dispatcher = ToolDispatcher()
    dispatcher._action_engine = Mock()
    for node in graph.nodes.values():
        result = dispatcher.dispatch(node, graph.context)
        assert result["success"]
        node.mark_success(result)
    verifier = TaskVerificationAgent(TaskVerificationDB(str(tmp_path/"verify.db")))
    assert verifier.verify_graph(graph)["all_passed"]
    assert not list((tmp_path/"Desktop"/"Demo").iterdir())


def test_repair_targets_existing_checks(tmp_path):
    (tmp_path / "main.py").write_text("def f(): return 4")
    (tmp_path / "test_project.py").write_text("from main import f")
    graph = NovaGoalPlanner().plan("Run main.py and if it fails fix it", str(tmp_path))
    dev, run, verify = graph.nodes.values()
    assert dev.agent_id == "developer_agent" and dev.params["task_type"] == "build"
    assert dev.params["workspace"] == str(tmp_path)
    assert "pytest" in dev.params["test_command"] and "py_compile" in dev.params["build_command"]
    assert run.dependencies == [dev.task_id] and verify.dependencies == [run.task_id]


def test_final_checks_shared_only_within_one_graph_verification(tmp_path):
    verifier = TaskVerificationAgent(TaskVerificationDB(str(tmp_path/"verify.db")))
    graph = TaskGraph("Verify this website")
    assert not verifier.verify_graph(graph)["all_passed"]
    for key in ("develop_project", "qa_project"):
        node = TaskNode(key, "Verify project", key, params={
            "workspace": str(tmp_path), "test_command": "npm test", "build_command": "npm run build"})
        node.mark_success({"success": True})
        graph.add(node)
    good = dict(syntax_valid=True, build_succeeds=True, behavior_verified=True, no_regression=True)
    with patch.object(CodeVerifier, "verify_project", side_effect=[good, {"error": "regression"}]) as checks:
        assert verifier.verify_graph(graph)["all_passed"]
        checks.assert_called_once()
        assert not verifier.verify_graph(graph)["all_passed"]
        assert checks.call_count == 2
