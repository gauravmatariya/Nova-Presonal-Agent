import threading
from unittest.mock import Mock, patch

from modules.nova_orchestrator import NovaOrchestrator, ResourceLockManager, TaskGraph, TaskNode, TaskStatus


def test_parallel_workers_hold_inferred_locks_and_isolate_nested_context(tmp_path):
    worker = NovaOrchestrator()
    worker._lock_manager = ResourceLockManager()
    graph = TaskGraph(goal='Write two independent files')
    graph.context['nested'] = {'owner': 'original'}
    for name in ('first', 'second'):
        graph.add(TaskNode(task_id=name, description=name, tool='write_file',
                           params={'path': str(tmp_path / (name + '.txt'))}))
    barrier = threading.Barrier(2)
    worker._dispatcher.validate_preconditions = Mock(return_value=(True, ''))
    worker._verify_goal = Mock(return_value={'passed': True})

    def dispatch(node, context):
        assert node.status == TaskStatus.RUNNING
        for resource in worker._task_resources(node):
            assert worker._lock_manager.is_locked(resource)
        context['nested']['owner'] = node.task_id
        assert graph.context['nested']['owner'] == 'original'
        barrier.wait(timeout=3)
        assert context['nested']['owner'] == node.task_id
        return {'success': True, 'artifacts': {node.task_id: node.params['path']}}

    worker._dispatcher.dispatch = dispatch
    with patch('modules.screen_awareness.get_screen_awareness_engine'), \
         patch('modules.nova_resume.get_resume_manager'), patch('modules.memory.get_memory_manager'):
        events = list(worker.execute_graph(graph))
    assert all(n.status == TaskStatus.SUCCESS for n in graph.nodes.values())
    assert set(graph.context['artifacts']) >= {'first', 'second'}
    assert graph.context['task_contexts']['first']['nested']['owner'] == 'first'
    assert graph.context['task_contexts']['second']['nested']['owner'] == 'second'
    assert not worker._lock_manager._lock_owners
    started = [i for i, e in enumerate(events) if e.get('event') == 'TASK_STARTED']
    results = [i for i, e in enumerate(events) if e.get('event') == 'TASK_RESULT']
    assert max(started) < min(results)


def test_shared_desktop_and_project_work_require_common_resource(tmp_path):
    resource = NovaOrchestrator._task_resources
    keyboard = TaskNode(task_id='a', description='type', tool='type_text', required_locks=['KEYBOARD_FOCUS'])
    mouse = TaskNode(task_id='b', description='click', tool='click', required_locks=['MOUSE_CONTROL'])
    assert set(resource(keyboard)) & set(resource(mouse)) == {'DESKTOP_INTERACTION'}
    dev = TaskNode(task_id='c', description='develop', tool='develop_project', params={'workspace': str(tmp_path)})
    qa = TaskNode(task_id='d', description='test', tool='qa_project', params={'workspace': str(tmp_path)})
    assert set(resource(dev)) & set(resource(qa))
