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


def test_workflow_normalizes_coroutines_streams_exceptions_and_typed_objects():
    from dataclasses import dataclass

    @dataclass
    class FakeTyped:
        success: bool
        output: str

    async def fake_coro():
        return {'success': True}

    def fake_stream():
        yield {'type': 'progress', 'text': 'working'}
        yield {'type': 'error', 'error': 'Backend timeout while fetching'}

    def crash_worker(task):
        raise ConnectionError(r'C:\Users\alice\secret token=sk-1234567890abcdef failed')

    coro_res = run_assignment('research_agent', packet('c1'), lambda _p: fake_coro())
    assert not coro_res['success'] and 'unawaited coroutine' in coro_res['error']

    stream_res = run_assignment('research_agent', packet('s1'), lambda _p: fake_stream())
    assert not stream_res['success'] and 'Backend timeout' in stream_res['error']

    typed_ok = run_assignment('research_agent', packet('t1'), lambda _p: FakeTyped(success=True, output='ok'))
    assert typed_ok['success'] is True and typed_ok['output'] == 'ok'

    crash_res = run_assignment('research_agent', packet('e1'), crash_worker)
    assert not crash_res['success']
    assert 'alice' not in crash_res['error'] and 'sk-1234567890abcdef' not in crash_res['error']


def test_multitask_chat_fallthrough_preserves_specific_cause():
    engine = NovaMultitaskEngine()
    engine._broadcast = Mock()
    task = ActiveGoalExecution('g1', 'open broken target', 's1')
    with patch('modules.nova_router.get_nova_router') as router:
        router.return_value.route.return_value = {'intent': 'chat', 'action': 'chat', 'result': None, 'speak': None}
        events = list(engine._goal_events(task))
    done = next(e for e in events if e['type'] == 'done')
    assert done['success'] is False
    assert 'fell back to chat' in done['error']
    assert done['error'] != 'Specialist returned no explicit result'
    engine._thread_pool.shutdown()


def test_orchestrator_cancel_does_not_infinite_loop_subsequent_graph():
    from modules.execution.nova_orchestrator import NovaOrchestrator, TaskGraph, TaskNode, TaskStatus

    orch = NovaOrchestrator()
    orch.MAX_RECOVERY = 0
    orch.cancel()
    assert orch._cancel_flag.is_set()

    graph = TaskGraph(goal="Retry project", task_id="graph-after-cancel")
    node = TaskNode(task_id="step-1", description="Run build", tool="develop_project", critical=True)
    graph.add(node)

    dispatches = 0

    def single_fail(_graph, batch, _completed):
        nonlocal dispatches
        dispatches += 1
        if dispatches > 3:
            raise AssertionError("Orchestrator re-dispatched in an infinite cancel loop")
        n = batch[0]
        yield (n, {"success": False, "task_id": n.task_id, "error": "Build failed", "status": "FAILED"}, True, {})

    orch._attempts = single_fail
    with patch("modules.nova_resume.get_resume_manager"), patch("modules.memory.get_memory_manager"), patch(
        "modules.screen_awareness.get_screen_awareness_engine"
    ), patch("modules.contracts.SessionManager.get_active_session"):
        events = list(orch.execute_graph(graph))

    assert dispatches == 1
    assert node.status == TaskStatus.FAILED
    assert any(e.get("event") == "TASK_FAILED" for e in events if e.get("type") == "event")


def test_model_router_cloud_gateway_recovers_after_10s_cooldown(monkeypatch):
    import time
    from modules.intelligence.model_router import CentralModelRouter, ProviderHealthState

    router = CentralModelRouter()
    gw = router._models["cloud/nova-gateway"]
    groq = router._models["groq/qwen3.8-27b"]
    stale_fail = time.time() - 12.0
    for m in router._models.values():
        m.health = ProviderHealthState.FAILED
        m.last_failure = stale_fail

    monkeypatch.delenv("NOVA_MANAGED_DESKTOP", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    with patch("modules.intelligence.brain.is_cloud_gateway_configured", return_value=True):
        chosen, _fallbacks, _err = router.select_route("developer_agent", task_type="coding")

    assert chosen is not None and chosen.provider == "cloud_gateway"
    assert gw.health == ProviderHealthState.DEGRADED
    assert groq.health == ProviderHealthState.FAILED

