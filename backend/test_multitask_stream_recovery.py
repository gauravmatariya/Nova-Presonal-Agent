import threading
from unittest.mock import Mock, patch
from modules.nova_multitask_engine import NovaMultitaskEngine, ActiveGoalExecution, decompose_multi_goal

def test_multitask_keeps_actual_results_and_session_status():
    from modules.nova_router import NovaRouter
    engine = NovaMultitaskEngine()
    engine._broadcast = Mock()
    router = NovaRouter.__new__(NovaRouter)
    router._ctrl = Mock()
    router._ctrl.open_website.return_value = {'success': True}
    arb = Mock()
    arb.submit_goal.side_effect = lambda **kw: Mock(goal_id=kw['goal_id'])
    try:
        with patch('modules.nova_goal_arbitrator.get_goal_arbitrator', return_value=arb), \
             patch('modules.nova_router.get_nova_router', return_value=router), \
             patch('modules.nova_multitask_engine.get_multitask_engine', return_value=engine), \
             patch('psutil.sensors_battery', return_value=Mock(percent=42, power_plugged=True)):
            output = list(engine.stream_request('YouTube kholo aur battery status', 'live-one'))
            done = output[-1]
            assert done['success'] and len(done['goals']) == 2
            assert done['full_text'].lower().index('youtube') < done['full_text'].index('42 percent')
            assert router.route('sad songs search karo', 'live-one')['search_platform'] == 'youtube'
            report = router.route('tasks ka status kya hai?', 'live-one')
            assert report['action'] == 'multitask_status' and '2 complete' in report['speak']
            assert 'YouTube' not in router.route('tasks ka status batao', 'live-two')['speak']
    finally:
        engine._thread_pool.shutdown(wait=True)

def test_website_and_youtube_overlap_and_stream_results():
    engine = NovaMultitaskEngine()
    engine._broadcast = Mock()
    website_started = threading.Event()
    youtube_finished = threading.Event()
    def events(ex):
        if 'website' in ex.goal_text:
            website_started.set()
            assert youtube_finished.wait(3), 'YouTube blocked behind website'
        else:
            assert website_started.wait(3)
            youtube_finished.set()
        yield {'type': 'actions', 'actions': [{'success': True}]}
        yield {'type': 'done', 'success': True}
    engine._goal_events = events
    arb = Mock()
    arb.submit_goal.side_effect = lambda **kw: Mock(goal_id=kw['goal_id'])
    try:
        with patch('modules.nova_goal_arbitrator.get_goal_arbitrator', return_value=arb):
            result = list(engine.stream_request('Build a website aur YouTube bhi kholo'))
        assert len(result[-1]['goals']) == 2
        assert result[-1]['success'] is True
        assert sum(e['type'] == 'actions' for e in result) == 2
        assert not engine._needs_foreground('Build a website')
    finally:
        engine._thread_pool.shutdown(wait=True)

def test_no_completion_is_failure():
    engine = NovaMultitaskEngine()
    engine._broadcast = Mock()
    engine._goal_events = lambda ex: iter([{'type': 'sentence', 'text': 'Working'}])
    ex = ActiveGoalExecution(goal_id='test', goal_text='test', session_id='test')
    try:
        with patch('modules.nova_goal_arbitrator.get_goal_arbitrator'):
            engine._goal_worker(ex, False)
        assert ex.state == 'FAILED'
    finally:
        engine._thread_pool.shutdown(wait=True)


def test_separate_app_commands_split_but_dependent_steps_stay_together():
    question = 'Chrome mat kholo, semiconductor kya hai?'
    assert decompose_multi_goal(question) == [question]
    assert decompose_multi_goal('Notepad kholo aur YouTube kholo') == ['Notepad kholo', 'YouTube kholo']
    assert decompose_multi_goal('Open Notepad and open YouTube') == ['Open Notepad', 'open YouTube']
    assert decompose_multi_goal('Open Notepad, open Calculator') == ['Open Notepad', 'open Calculator']
    assert decompose_multi_goal('Research India and Gujarat, open Calculator') == ['Research India and Gujarat', 'open Calculator']
    assert len(decompose_multi_goal('Website banao aur isme menu add karo')) == 1
    assert len(decompose_multi_goal('NovaRepairVerified13 naam ka folder banao aur usme coffee shop ki website banao. HTML CSS JavaScript aur menu filter chahiye. Browser mat kholo.')) == 1


def test_spoken_research_locations_and_subjects_remain_one_request():
    for command in (
        'Mere liye research krona semiconductor upcoming projects. Jho India mein ane waale aur Kujrat mein best se liye aeengge',
        'Research semiconductor projects in India and Gujarat',
        'Research semiconductor projects, India, Gujarat',
        'AI jobs search karke summarize karo aur sabse important skills batao',
    ):
        assert decompose_multi_goal(command) == [command]
    assert len(decompose_multi_goal('Research semiconductor projects aur Notepad kholo')) == 2


def test_browser_search_owns_foreground_while_background_research_does_not():
    engine = NovaMultitaskEngine.__new__(NovaMultitaskEngine)
    assert engine._needs_foreground('YouTube par sad songs search karo')
    assert engine._needs_foreground('search sad songs on YouTube')
    assert not engine._needs_foreground('research semiconductor projects')
