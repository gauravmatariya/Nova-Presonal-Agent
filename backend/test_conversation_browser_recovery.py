from unittest.mock import Mock, patch
from modules.nova_router import NovaRouter
from modules.browser_agent import BrowserAgent

def test_live_platform_memory_survives_side_question_and_stays_in_session():
    from modules.nova_context_engine import get_active_context
    router = NovaRouter.__new__(NovaRouter)
    router._ctrl = Mock()
    router._ctrl.open_website.return_value = {'success': True}
    router._handle_background_answer = Mock(return_value={'action': 'background_research'})
    before = get_active_context('default').current_page
    with patch('modules.nova_conversation_engine.get_conversation_engine') as conversation:
        assert router.route('YouTube kholo', 'live-music')['action'] == 'open_website'
        assert get_active_context('default').current_page == before
        with patch('psutil.sensors_battery', return_value=Mock(percent=40, power_plugged=False)):
            assert router.route('battery status', 'live-music')['action'] == 'battery_status'
        for request, query in [('sad song search karo', 'sad song'), ('search for Jethalal', 'jethalal')]:
            result = router.route(request, 'live-music')
            assert result['search_platform'] == 'youtube'
            assert result['search_query'] == query
        conversation.assert_not_called()
        assert router.route('sad song search karo', 'separate-chat')['action'] == 'background_research'
        assert router.route('web search for coffee', 'live-music')['action'] == 'background_research'
        assert router._ctrl.open_website.call_count == 3

def test_research_with_open_youtube_and_explicit_no_chrome():
    from modules.nova_context_engine import get_active_context
    router = NovaRouter.__new__(NovaRouter)
    session = 'no-chrome-research-test'
    ctx = get_active_context(session)
    with patch.object(ctx, 'current_url', 'https://www.youtube.com/', create=True), patch.object(
        router, '_handle_background_answer', return_value={'action':'background_research'}
    ) as research, patch.object(router, '_handle_search_on_platform') as navigate:
        for command in ('Chrome mat kholo, semiconductor kya hai?', 'semiconductor ke bare me batao browser mat kholna'):
            assert router.route(command,session)['action'] == 'background_research'
            research.assert_called_with(command,session)
        navigate.assert_not_called()


def test_research_agent_receives_only_the_requested_topic():
    router = NovaRouter.__new__(NovaRouter)
    with patch('modules.agents.research.NovaResearchAgent') as agent:
        agent.return_value.execute.return_value = {'success': True, 'final_result': 'answer'}
        for command in ('Chrome mat kholo, semiconductor kya hai?',
                        'semiconductor kya hai? browser mat kholna'):
            router.route(command, 'topic-test')
            packet = agent.return_value.execute.call_args.args[0]
            assert packet.goal == packet.subgoal == 'semiconductor kya hai?'

def test_ordinal_before_generic_play():
    router = NovaRouter.__new__(NovaRouter)
    router._handle_ordinal_selection = Mock(return_value={'intent':'browser_action'})
    assert router.route('second video play karo', 'followup')['intent'] == 'browser_action'
    router._handle_ordinal_selection.assert_called_once_with('second video play karo', 'second', 'followup')

def test_scroll_defaults_down_and_does_not_fake_success():
    agent=BrowserAgent()
    agent._use_existing_chrome=Mock(return_value=False)
    page=Mock()
    agent._active_page=page
    agent._get_active_context=Mock(return_value=Mock())
    page.evaluate.side_effect=[0,None,600]
    result=agent.execute_browser_action('scroll')
    assert result['success'] and result['direction']=='down'
    page.evaluate.side_effect=[600,None,600]
    assert agent.execute_browser_action('scroll')['success'] is False

def test_ambiguous_video_requires_selection():
    router=NovaRouter.__new__(NovaRouter)
    result=router.route('play that video','followup')
    assert result['action']=='clarify_video'
    assert result['result']['success'] is False

def test_background_answer_uses_research_without_browser():
    router=NovaRouter.__new__(NovaRouter)
    router._ctrl=Mock()
    with patch('modules.agents.research.NovaResearchAgent') as research:
        research.return_value.execute.return_value={'success':True,'final_result':'Verified answer','sources':[{'url':'https://example.org'}]}
        result=router.route('search karke batao Python kya hai','followup')
        assert result['action']=='background_research'
        assert result['speak']=='Verified answer'
        assert result['sources']
        router._ctrl.open_website.assert_not_called()
        assert research.return_value.execute.call_args.args[0].context['spoken_answer']


def test_scroll_memory_is_per_session_and_repeat_skips_speech():
    router=NovaRouter.__new__(NovaRouter)
    with patch('modules.browser_agent.get_browser_agent') as browser:
        browser.return_value.execute_browser_action.return_value={'success':True,'url':'https://youtube.com/results?search_query=sad','hwnd':123}
        first=router.route('scroll down','remember-scroll')
        again=router.route('aur karo','remember-scroll')
        assert first['skip_tts'] and again['skip_tts']
        assert browser.return_value.execute_browser_action.call_args.args[1]['direction']=='down'
        assert browser.return_value.execute_browser_action.call_args.args[1]['repeat_target']['hwnd']==123
        assert router.route('aur karo','unrelated-scroll')['action']=='clarify_repeat'


def test_failed_repeat_clears_target_and_requires_explicit_direction():
    router=NovaRouter.__new__(NovaRouter)
    with patch('modules.browser_agent.get_browser_agent') as browser:
        execute=browser.return_value.execute_browser_action
        execute.return_value={'success':True,'url':'https://youtube.com/watch?v=one','hwnd':123}
        router.route('scroll down','changed-target')
        execute.return_value={'success':False,'target_changed':True}
        assert router.route('aur karo','changed-target')['result']['target_changed']
        execute.reset_mock()
        assert router.route('aur karo','changed-target')['action']=='clarify_repeat'
        execute.assert_not_called()


def test_unobserved_scroll_target_cannot_be_repeated():
    router=NovaRouter.__new__(NovaRouter)
    with patch('modules.browser_agent.get_browser_agent') as browser:
        browser.return_value.execute_browser_action.return_value={'success':True}
        router.route('scroll down','missing-target')
        browser.return_value.execute_browser_action.reset_mock()
        assert router.route('aur karo','missing-target')['action']=='clarify_repeat'
        browser.return_value.execute_browser_action.assert_not_called()


def test_ordinal_never_falls_back_to_stale_results_on_refresh_failure():
    from modules.nova_context_engine import get_active_context
    router=NovaRouter.__new__(NovaRouter);router._ctrl=Mock()
    get_active_context('stale-ordinal').update_search_results([
        {'index':2,'title':'Old video','url':'https://youtube.com/watch?v=old'}])
    with patch('modules.browser_agent.get_browser_agent') as browser:
        refresh=browser.return_value.extract_search_results
        refresh.side_effect=RuntimeError('Browser unavailable')
        assert not router._handle_ordinal_selection('second video','second','stale-ordinal')['result']['success']
        refresh.side_effect=None;refresh.return_value=[]
        assert not router._handle_ordinal_selection('second video','second','stale-ordinal')['result']['success']
        router._ctrl.open_website.assert_not_called()


def test_ordinal_uses_fresh_results_and_requires_verified_playback():
    router=NovaRouter.__new__(NovaRouter);router._ctrl=Mock()
    router._ctrl.open_website.return_value={'success':True}
    with patch('modules.browser_agent.get_browser_agent') as browser:
        browser.return_value.extract_search_results.return_value=[
            {'index':2,'title':'Fresh video','url':'https://youtube.com/watch?v=fresh'}]
        browser.return_value.execute_browser_action.return_value={'success':False}
        result=router._handle_ordinal_selection('second video play karo','second','fresh-ordinal')
        router._ctrl.open_website.assert_called_once_with('https://youtube.com/watch?v=fresh',allow_new_tab=False)
        assert not result['result']['success']
