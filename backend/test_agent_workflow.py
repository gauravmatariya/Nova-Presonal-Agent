import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import Mock, patch

import pytest

from modules.agent_registry import AgentAssignmentPacket, AgentDescriptor, AgentRegistry, AgentStatus
from modules.execution.agent_workflow import run_assignment
from modules.nova_multitask_engine import ActiveGoalExecution, NovaMultitaskEngine


def packet(key):
    return AgentAssignmentPacket(key, 'goal', 'Inspect project', 'Check files', dry_run=True)


def test_graph_preserves_dry_run_and_stops_at_preparation_boundary():
    stop = threading.Event()
    worker = Mock(return_value={'success': True, 'evidence': ['ok']})

    def transform(task, agent_id):
        return replace(task, dry_run=False, context={'agent': agent_id})

    result = run_assignment('developer_agent', packet('one'), worker, prepare_packet=transform)
    assert result['evidence'] == ['ok']
    prepared = worker.call_args.args[0]
    assert prepared.dry_run and prepared.context['agent'] == 'developer_agent'

    def interrupt(task, agent_id):
        stop.set()
        return task

    paused = run_assignment('developer_agent', packet('two'), worker, prepare_packet=interrupt, stop=stop)
    assert paused['status'] == 'PAUSED' and not paused['success']
    worker.assert_called_once()


@pytest.mark.parametrize('response', [None, {'success': 'false'}, {'success': True, 'task_id': 'other'},
                                      {'success': True, 'status': 'FAILED'},
                                      {'success': True, 'status': 'RUNNING'},
                                      {'success': True, 'status': 'TIMED_OUT'},
                                      {'success': True, 'verification_status': 'VERIFIED_FAILURE'}])
def test_graph_rejects_invalid_result_without_replaying_tool(response):
    worker = Mock(return_value=response)
    assert not run_assignment('research_agent', packet('one'), worker)['success']
    worker.assert_called_once()


def test_concurrent_preparation_respects_agent_capacity():
    registry = AgentRegistry.__new__(AgentRegistry)
    prepared = threading.Barrier(2)
    rejected = threading.Event()

    def work(task):
        assert rejected.wait(5)
        return {'success': True, 'task_id': task.task_id}

    agent = AgentDescriptor('fixture', 'Fixture', '1', AgentStatus.ONLINE, set(),
                            max_concurrency=1, adapter=Mock(side_effect=work))
    registry._agents = {'fixture': agent}

    def prepare(task, agent_id):
        prepared.wait(5)
        return task

    def run(key):
        result = registry.dispatch_to_agent('fixture', packet(key))
        if result.get('status') == 'BLOCKED_BY_CAPABILITY':
            rejected.set()
        return result

    with patch('modules.agent_registry.get_prompt_creator_bridge') as bridge, ThreadPoolExecutor(2) as pool:
        bridge.return_value.transform_task_packet.side_effect = prepare
        results = list(pool.map(run, ['one', 'two']))
    assert sum(result['success'] for result in results) == 1
    assert [result['task_id'] for result in results] == ['one', 'two']
    agent.adapter.assert_called_once()
    assert agent.current_tasks == 0 and agent.status == AgentStatus.ONLINE


@pytest.mark.parametrize('waiting', [False, True])
def test_cancelled_goal_never_starts_desktop_work(waiting):
    engine = NovaMultitaskEngine()
    execution = ActiveGoalExecution('id', 'open fixture', 'session')
    engine._executions['id'] = execution
    engine._goal_events = Mock()
    engine._broadcast = Mock()
    if waiting:
        def cancel_on_wait(name, data):
            if name == 'GOAL_WAITING_FOREGROUND':
                assert engine.cancel_goal('id')
        engine._broadcast.side_effect = cancel_on_wait
    else:
        assert engine.cancel_goal('id')
    with patch('modules.nova_goal_arbitrator.get_goal_arbitrator'):
        engine._goal_worker(execution, True)
    engine._goal_events.assert_not_called()
    assert execution.state == 'CANCELLED'
    assert engine._foreground_semaphore.acquire(blocking=False)
    engine._foreground_semaphore.release()
    engine._thread_pool.shutdown()


@pytest.mark.parametrize('terminal', [None, {'type': 'done', 'success': False},
                                      {'type': 'done', 'success': True, 'status': 'QUEUED'}])
def test_certificate_alone_cannot_turn_a_failed_or_incomplete_worker_into_success(terminal):
    engine = NovaMultitaskEngine()
    engine._broadcast = Mock()
    task = ActiveGoalExecution('id', 'inspect fixture', 'session')
    events = [{'type': 'event', 'event': 'COMPLETION_CERTIFICATE', 'certificate': {'is_success': True}}]
    if terminal:
        events.append(terminal)
    engine._goal_events = lambda execution: iter(events)
    with patch('modules.nova_goal_arbitrator.get_goal_arbitrator'):
        engine._goal_worker(task, False)
    assert task.state == 'FAILED'
    engine._thread_pool.shutdown()
