import threading
from unittest.mock import Mock, patch

import pytest

from modules.nova_resume import ResumeManager, TaskStore
from modules.nova_orchestrator import TaskGraph, TaskNode, TaskStatus


def saved_task(tmp_path):
    store = TaskStore(tmp_path/'tasks.db', tmp_path/'tasks.json')
    manager = ResumeManager(store)
    graph = TaskGraph(goal='Resume test website')
    first = TaskNode(task_id='done', description='Already done', tool='write_file')
    first.mark_success({'success':True})
    graph.add(first)
    graph.add(TaskNode(task_id='remaining', description='Remaining', tool='write_file',
                       dependencies=['done'], status=TaskStatus.RUNNING))
    store.save_task(graph.task_id, graph.goal, 'PAUSED', graph.to_dict())
    store.save_checkpoint(graph.task_id, 'closed', {'context':{}, 'completed_nodes':['done']})
    manager.restore_context = Mock()
    return manager, graph.task_id


def test_paused_task_is_discoverable_after_store_reload(tmp_path):
    manager, task_id = saved_task(tmp_path)
    reopened = TaskStore(tmp_path/'tasks.db', tmp_path/'tasks.json')
    assert task_id in [t['task_id'] for t in reopened.get_interrupted_tasks()]


@pytest.mark.parametrize('verified', [True, False])
def test_resume_reenters_pending_and_persists_truth_before_done(tmp_path, verified):
    manager, task_id = saved_task(tmp_path)
    def execute(graph):
        assert graph.nodes['done'].status == TaskStatus.SUCCESS
        assert [n.task_id for n in graph.get_ready_tasks()] == ['remaining']
        graph.nodes['remaining'].mark_success({'success':True})
        yield {'type':'done', 'success':verified}
    with patch('modules.nova_orchestrator.get_orchestrator') as orch:
        orch.return_value.execute_graph.side_effect = execute
        stream = manager.resume_task(task_id)
        for event in stream:
            if event.get('type') == 'done':
                assert event['success'] is verified
                saved = manager.task_store.get_task(task_id)
                assert saved['status'] == ('COMPLETED' if verified else 'INCOMPLETE')
                assert saved['graph']['nodes']['remaining']['status'] == TaskStatus.SUCCESS
                break
        stream.close()


def test_pending_work_cannot_be_reported_completed(tmp_path):
    manager, task_id = saved_task(tmp_path)
    with patch('modules.nova_orchestrator.get_orchestrator') as orch:
        orch.return_value.execute_graph.return_value = iter([{'type':'done','success':True}])
        events = list(manager.resume_task(task_id))
    assert events[-1]['success'] is False
    assert manager.task_store.get_task(task_id)['status'] == 'INCOMPLETE'


def test_second_close_preserves_paused_state(tmp_path):
    manager, task_id = saved_task(tmp_path)
    stopped = threading.Event()
    def execute(graph):
        assert graph._interaction_stop is stopped
        stopped.set()
        return iter([])
    with patch('modules.nova_orchestrator.get_orchestrator') as orch, \
         patch('modules.nova_resume.get_resume_manager', return_value=manager):
        orch.return_value.execute_graph.side_effect = execute
        events = list(manager.resume_task(task_id, stop_event=stopped))
    assert not any(e.get('type') == 'done' for e in events)
    assert manager.task_store.get_task(task_id)['status'] == 'PAUSED'


def test_duplicate_resume_is_rejected_and_guard_released(tmp_path):
    manager, task_id = saved_task(tmp_path)
    stream = manager.resume_task(task_id)
    assert next(stream)['type'] == 'sentence'
    duplicate = list(manager.resume_task(task_id))
    assert duplicate[-1]['status'] == 'ALREADY_RUNNING'
    stream.close()
    assert task_id not in manager._resuming


def test_named_resume_selects_saved_dag_without_replanning(tmp_path):
    from modules.nova_router import NovaRouter
    from modules.nova_context_engine import get_active_context
    manager, task_id = saved_task(tmp_path)
    data = manager.task_store.get_task(task_id)
    data['graph']['nodes']['remaining'].update(tool='develop_project', arguments={'workspace':str(tmp_path/'ShopFixture')})
    manager.task_store.save_task(task_id, data['goal'], 'PAUSED', data['graph'])
    session = 'resume-specific-project-test'
    get_active_context(session).current_project = ''
    with patch('modules.nova_resume.get_resume_manager', return_value=manager), \
         patch('modules.nova_conversation_engine.get_conversation_engine') as conversation:
        result = NovaRouter.__new__(NovaRouter)._route('ShopFixture wala continue karo', session)
    assert result['resume_task_id'] == task_id
    conversation.assert_not_called()


def test_explicit_retry_resumes_cancelled_or_requires_user_dev_node(tmp_path):
    store = TaskStore(tmp_path / 'tasks.db', tmp_path / 'tasks.json')
    manager = ResumeManager(store)
    manager.restore_context = Mock()
    graph = TaskGraph(goal='Build Next.js e-commerce storefront')
    t1 = TaskNode(task_id='t1', description='Create folder', tool='create_directory')
    t1.mark_success({'success': True})
    t2 = TaskNode(task_id='t2', description='Develop project', tool='develop_project', dependencies=['t1'], status=TaskStatus.CANCELLED)
    t2.actual_result = {'success': False, 'requires_user': True, 'status': 'PENDING_CONFIRMATION'}
    graph.add(t1)
    graph.add(t2)
    store.save_task(graph.task_id, graph.goal, 'CANCELLED', graph.to_dict())

    assert [t['task_id'] for t in store.get_interrupted_tasks()] == []
    assert [t['task_id'] for t in store.get_interrupted_tasks(include_cancelled=True)] == [graph.task_id]
    assert manager.determine_resume_point(graph.task_id, explicit_retry=False)['safe_to_resume'] is False
    assert manager.determine_resume_point(graph.task_id, explicit_retry=True)['safe_to_resume'] is True

    def execute(resumed_graph):
        assert resumed_graph.nodes['t1'].status == TaskStatus.SUCCESS
        assert resumed_graph.nodes['t2'].status == TaskStatus.PENDING
        resumed_graph.nodes['t2'].mark_success({'success': True})
        yield {'type': 'done', 'success': True}

    with patch('modules.nova_orchestrator.get_orchestrator') as orch:
        orch.return_value.execute_graph.side_effect = execute
        events = list(manager.resume_task(graph.task_id, explicit_retry=True))
    assert events[-1]['success'] is True
    assert manager.task_store.get_task(graph.task_id)['status'] == 'COMPLETED'
