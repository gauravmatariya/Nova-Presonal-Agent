"""OS worker acceptance with a temporary database, no desktop or provider calls."""
import threading
import time
from unittest.mock import Mock

import pytest
from modules.system import os_agent_v2 as os_worker, os_db
from modules.system.os_tool_registry import ToolResult


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setattr(os_db, "_local", threading.local())
    monkeypatch.setattr(os_db, "_DB_PATH", tmp_path / "worker.db")
    os_db.init_db()
    worker = os_worker.OSAgentV2()
    worker._registry = Mock()
    worker._snap_engine = Mock()
    monkeypatch.setattr(os_worker, "_generate_plan", Mock(side_effect=AssertionError("unexpected LLM")))
    yield worker
    os_db._get_conn().close()


def contract(folder, **kwargs):
    return os_worker.OSTaskContract(goal="Make a directory",
        context={"tool": "create_directory", "path": str(folder)}, **kwargs)


def result(success=True, error=""):
    return ToolResult("filesystem", "create_dir", success, {}, {}, error=error)


def test_direct_folder_retry_persists_real_outcome(agent, tmp_path):
    folder = tmp_path / "demo site"
    def attempt(*args):
        if agent.registry.execute.call_count == 1:
            return result(False, "Timed out")
        folder.mkdir()
        return result()
    agent.registry.execute.side_effect = attempt
    task = contract(folder, retry_policy={"max_retries": 1, "backoff_seconds": 0})
    report = agent.execute_task(task)
    agent.snap.take_snapshot.assert_not_called()
    os_worker._generate_plan.assert_not_called()
    assert report.status == "SUCCEEDED" and report.verification_status == "VERIFIED"
    assert [action["success"] for action in report.actions_taken] == [False, True]
    assert os_db.get_steps(task.task_id)[0]["status"] == "SUCCEEDED"
    assert os_db.get_task(task.task_id)["status"] == "SUCCEEDED"


def test_permission_denied_is_not_success_even_if_target_exists(agent, tmp_path):
    agent.registry.execute.return_value = result(False, "Access denied")
    report = agent.execute_task(contract(tmp_path))
    assert report.status == "BLOCKED"
    agent.registry.execute.assert_called_once()
    assert not report.completed_steps


def test_directory_must_be_a_directory(agent, tmp_path):
    file = tmp_path / "existing"
    file.write_text("unchanged")
    agent.registry.execute.return_value = result()
    report = agent.execute_task(contract(file))
    assert report.status == "FAILED" and report.verification_status != "VERIFIED"
    assert file.read_text() == "unchanged"


def test_timeout_during_inspection_is_terminal(agent):
    task = os_worker.OSTaskContract(goal="Check environment", timeout=5)
    def expire(*args):
        task.request_timestamp = time.time() - 10
        return Mock()
    agent.snap.take_snapshot.side_effect = expire
    agent._summarize_snapshot = Mock(return_value="")
    report = agent.execute_task(task)
    assert report.status == "TIMED_OUT"
    assert os_db.get_task(task.task_id)["status"] == "TIMED_OUT"
    agent.registry.execute.assert_not_called()


def test_partial_plan_keeps_remaining_actions_pending(agent, monkeypatch):
    agent._summarize_snapshot = Mock(return_value="")
    plan = os_worker.OSPlan(steps=[
        os_worker.OSTaskStep(description=desc, tool="filesystem", params={"action": "append_file"})
        for desc in ("first", "second", "third", "fourth")])
    monkeypatch.setattr(os_worker, "_generate_plan", Mock(return_value=plan))
    agent.registry.execute.side_effect = [result(), result(), result(False, "timeout")]
    report = agent.execute_task(os_worker.OSTaskContract(goal="Process this sequence"))
    assert report.status == "FAILED" and report.verification_status == "PARTIAL"
    assert report.pending_steps == ["third", "fourth"] and report.confidence == 0.5
    assert agent.registry.execute.call_count == 3


def test_approval_cannot_be_inferred_from_running_state(agent, tmp_path):
    report = agent.execute_task(contract(tmp_path / "guarded", risk_level="HIGH"))
    assert report.status == "WAITING_AUTHORIZATION"
    agent.registry.execute.assert_not_called()


def test_worker_exception_releases_folder_lock(agent, tmp_path):
    task = contract(tmp_path / "lock")
    agent.registry.execute.side_effect = OSError("disk unavailable")
    assert agent.execute_task(task).status == "FAILED"
    assert task.task_id not in os_worker.get_resource_lock()._owners.values()


def test_unrelated_diagnostic_does_not_substitute_for_an_unknown_task():
    plan = os_worker._fallback_plan("Unrecognized request", {"tool": "unknown"})
    assert not plan.steps
