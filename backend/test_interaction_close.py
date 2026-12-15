import threading
from unittest.mock import Mock, patch

from modules.nova_orchestrator import NovaOrchestrator, TaskGraph, TaskNode, TaskStatus


def test_closed_interaction_checkpoints_before_any_tool_or_world_side_effect():
    orchestrator = NovaOrchestrator()
    graph = TaskGraph(goal="Interaction close regression")
    graph.add(TaskNode(task_id="unstarted", description="Must remain pending", tool="open_app"))
    graph._interaction_stop = threading.Event()
    graph._interaction_stop.set()
    graph.save_checkpoint = Mock()
    orchestrator._dispatcher.dispatch = Mock()

    assert list(orchestrator.execute_graph(graph)) == []
    orchestrator._dispatcher.dispatch.assert_not_called()
    graph.save_checkpoint.assert_called_once_with("interaction_closed")
    assert graph.context["status"] == TaskStatus.PAUSED
    assert graph.nodes["unstarted"].status == TaskStatus.PENDING


def test_close_during_developer_planning_prevents_writes_and_build(tmp_path):
    from modules.agents.coding import DeveloperAgent, DevTaskContract, developer_interaction_scope
    stopped = threading.Event()
    with patch('modules.agents.coding.get_coding_db', return_value=Mock()):
        agent = DeveloperAgent()
    agent._discovery.discover = Mock(return_value={})
    agent._repo_insp.inspect = Mock(return_value={})
    agent._map_architecture = Mock(return_value={})
    def delayed_plan(*args):
        stopped.set()  # Close while the model response is in flight.
        return {'changes':[{'file':'late.js','action':'create','new_code':'late'}]}
    agent._plan_implementation = delayed_plan
    agent._execute_edits = Mock()
    agent._build_runner.run_build = Mock()
    with developer_interaction_scope(stopped):
        result = agent.execute_contract(DevTaskContract(task_id='closed-plan', objective='Build fixture', workspace=str(tmp_path), task_type='feature'))
    assert result.status == 'PAUSED'
    assert not result.to_dict()['success']
    agent._execute_edits.assert_not_called()
    agent._build_runner.run_build.assert_not_called()


def test_close_between_edits_preserves_first_file_and_stops_second(tmp_path):
    from pathlib import Path
    from modules.agents.coding import DeveloperAgent, DevTaskContract, developer_interaction_scope
    stopped = threading.Event()
    agent = DeveloperAgent.__new__(DeveloperAgent)
    agent._db, agent._editor = Mock(), Mock()
    agent._editor.read_file.return_value = (None, '')
    def write_then_close(path, code, *args):
        Path(path).write_text(code)
        stopped.set()
        return {'success':True}
    agent._editor.write_file.side_effect = write_then_close
    changes = [{'file':name, 'action':'create', 'new_code':name} for name in ('first.js','second.js')]
    with developer_interaction_scope(stopped):
        result = agent._execute_edits(DevTaskContract(task_id='edits',workspace=str(tmp_path)), {'changes':changes}, {}, 'edits')
    assert (tmp_path/'first.js').read_text() == 'first.js'
    assert not (tmp_path/'second.js').exists()
    assert result['created'] == [str(tmp_path/'first.js')]
    agent._db.release_lock.assert_called_once()


def test_developer_close_scope_is_thread_local_and_cleared():
    from concurrent.futures import ThreadPoolExecutor
    from modules.agents.coding import developer_interaction_scope, _developer_stop_requested
    stopped = threading.Event()
    stopped.set()
    with developer_interaction_scope(stopped):
        assert _developer_stop_requested()
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert not pool.submit(_developer_stop_requested).result()
    assert not _developer_stop_requested()


def test_close_during_dispatch_preserves_partial_result_in_checkpoint():
    orchestrator = NovaOrchestrator()
    graph = TaskGraph(goal='Close during execution')
    graph.add(TaskNode(task_id='in-flight', description='Wait', tool='wait', params={'seconds':0}))
    graph._interaction_stop = threading.Event()
    graph.save_checkpoint = Mock()
    orchestrator._dispatcher.validate_preconditions = Mock(return_value=(True, ''))
    def close_in_worker(node, context):
        assert node._interaction_stop is graph._interaction_stop
        graph._interaction_stop.set()
        return {'success':False, 'status':'PAUSED', 'files_created':['completed.js']}
    orchestrator._dispatcher.dispatch = close_in_worker
    with patch('modules.screen_awareness.get_screen_awareness_engine'), \
         patch('modules.nova_resume.get_resume_manager'), \
         patch('modules.memory.get_memory_manager'):
        events = list(orchestrator.execute_graph(graph))
    assert graph.nodes['in-flight'].status == TaskStatus.PENDING
    assert graph.nodes['in-flight'].result['files_created'] == ['completed.js']
    persisted = graph.nodes['in-flight'].to_dict()
    restored = TaskNode.from_dict(persisted)
    assert restored.result['files_created'] == ['completed.js']
    assert graph.context['status'] == TaskStatus.PAUSED
    assert graph.save_checkpoint.call_args.args == ('interaction_closed',)
    assert not any(e.get('type') == 'done' and e.get('success') for e in events)


def test_paused_checkpoint_is_saved_as_paused_in_task_store():
    graph = TaskGraph(goal='Resume later')
    graph.context['status'] = TaskStatus.PAUSED
    with patch('modules.nova_resume.get_resume_manager') as manager:
        graph.save_checkpoint('interaction_closed')
    assert manager.return_value.task_store.save_task.call_args.args[2] == 'PAUSED'


def test_dispatcher_passes_close_authority_to_developer_only():
    from modules.nova_orchestrator import ToolDispatcher
    from modules.agents.coding import _developer_stop_requested
    stopped = threading.Event()
    stopped.set()
    node = TaskNode(task_id='developer',description='Build',tool='develop_project',agent_id='developer_agent')
    node._interaction_stop = stopped
    registry = Mock()
    registry.get_agent.return_value.status.value = 'ONLINE'
    registry.dispatch_to_agent.side_effect = lambda *args: {'success':False, 'paused':_developer_stop_requested()}
    with patch('modules.agent_registry.get_agent_registry', return_value=registry):
        result = ToolDispatcher().dispatch(node, {})
    assert result['paused']
    assert not _developer_stop_requested()
