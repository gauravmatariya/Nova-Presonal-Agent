import threading
from unittest.mock import Mock, patch
from modules.browser_agent import BrowserAgent
from modules.existing_chrome import ExistingChrome, same_url
from modules.existing_chrome import select_profile_window, preferred_profile


def profile_window(handle, name):
    win=Mock();win.handle=handle
    avatar=Mock();avatar.window_text.return_value=name
    win.descendants.return_value=[avatar]
    return win


def test_preferred_profile_wins_over_foreground_other_profile():
    gaurav=profile_window(1,'Gaurav');radhe=profile_window(2,'Radhe')
    assert select_profile_window([radhe,gaurav],2,'Gaurav') is gaurav
    gaurav.descendants.assert_called_with(control_type='Button',auto_id='view_1018')


def test_missing_profile_falls_back_to_available_normal_chrome():
    radhe=profile_window(2,'Radhe')
    assert select_profile_window([radhe],2,'Gaurav') is radhe
    unknown=Mock();unknown.descendants.side_effect=RuntimeError('Unavailable')
    assert select_profile_window([unknown],0,'Gaurav') is unknown


def test_no_normal_window_allows_legacy_fallback():
    from modules.existing_chrome import NoChromeWindow
    import pytest
    with pytest.raises(NoChromeWindow):
        select_profile_window([],0,'Gaurav')
    agent=BrowserAgent();agent._native=Mock()
    agent._native.return_value.navigate.return_value={'success':False,'no_browser':True}
    def fallback():
        assert agent._use_existing_chrome() is False
        return {'success':True}
    assert agent._native_or_fallback('navigate',fallback,'https://youtube.com')['success']
    assert agent._use_existing_chrome() is True


def test_uncertain_navigation_does_not_replay_in_fallback():
    agent=BrowserAgent();agent._native=Mock();fallback=Mock()
    agent._native.return_value.navigate.return_value={'success':False,'error':'Navigation not verified'}
    assert not agent._native_or_fallback('navigate',fallback,'https://youtube.com')['success']
    fallback.assert_not_called()


def test_closed_interaction_does_not_start_fallback():
    agent=BrowserAgent();agent._native=Mock();fallback=Mock()
    agent.stop_event=threading.Event();agent.stop_event.set()
    agent._native.return_value.action.return_value={'success':False,'no_browser':True}
    assert agent._native_or_fallback('action',fallback,'scroll',{})['cancelled']
    fallback.assert_not_called()


def test_multiple_preferred_windows_require_foreground_selection():
    import pytest
    first=profile_window(1,'Gaurav');second=profile_window(2,'Gaurav')
    assert select_profile_window([first,second],2,'Gaurav') is second
    with pytest.raises(RuntimeError,match='Multiple'):
        select_profile_window([first,second],3,'Gaurav')


def test_profile_preference_is_loaded_from_persisted_config(tmp_path,monkeypatch):
    config=tmp_path/'nova.config.json'
    config.write_text('{"browser":{"chrome_profile_name":"Gaurav"}}',encoding='utf-8')
    monkeypatch.setattr('modules.existing_chrome._CONFIG_PATH',config)
    assert preferred_profile()=='Gaurav'


def test_saved_profile_prevents_legacy_dedicated_browser_override(monkeypatch):
    monkeypatch.setenv('NOVA_BROWSER_MODE','cdp')
    with patch('modules.existing_chrome.preferred_profile',return_value='Gaurav'):
        assert BrowserAgent()._use_existing_chrome() is True


def test_query_identity_and_extra_tracking():
    assert same_url('https://youtube.com/results?search_query=sad+song', 'www.youtube.com/results?search_query=sad%20song&sp=extra')
    assert not same_url('https://youtube.com/results?search_query=sad+song', 'youtube.com/results?search_query=other')
    assert not same_url('https://youtube.com/watch?v=one', 'youtube.com/watch?v=two')
    assert not same_url('https://youtube.com/watch?v=one', 'evil.example/watch?v=one')


def test_default_uses_existing_browser_and_never_launches_dedicated_profile(monkeypatch):
    monkeypatch.delenv('NOVA_BROWSER_MODE', raising=False)
    agent=BrowserAgent()
    agent._native=Mock()
    agent._native.return_value.navigate.return_value={'success':True,'verified':True}
    agent._launcher=Mock()
    assert agent.open_tab('https://youtube.com')['success']
    agent._native.return_value.navigate.assert_called_once_with('https://youtube.com',new_tab=False)
    agent._launcher.launch_chrome_with_cdp.assert_not_called()


def test_close_disconnects_without_closing_user_browser():
    agent=BrowserAgent()
    browser=Mock(); playwright=Mock()
    agent._browser=browser;agent._playwright=playwright
    agent.close()
    browser.close.assert_not_called()
    playwright.stop.assert_called_once()


def test_closed_interaction_does_not_dispatch_native_action():
    agent=BrowserAgent();agent.stop_event=threading.Event();agent.stop_event.set()
    agent._native=Mock()
    assert agent.execute_browser_action('scroll')['cancelled']
    agent._native.assert_not_called()


def test_scroll_uses_no_horizontal_movement_and_reports_boundary():
    native=ExistingChrome();win=Mock();doc=Mock();control=Mock()
    native.window=Mock(return_value=win);native.observe=Mock(return_value={'url':'youtube.com/results?search_query=sad'})
    win.descendants.return_value=[doc];doc.iface_scroll=control
    control.CurrentVerticalScrollPercent=50
    with patch('modules.existing_chrome.time.sleep'):
        result=native.action('scroll',{})
    control.Scroll.assert_called_once_with(2,3)
    assert result['success'] is False


def test_volume_requires_observed_control_and_value():
    native=ExistingChrome();win=Mock();slider=Mock();native.window=Mock(return_value=win)
    native.observe=Mock(return_value={'url':'youtube.com/watch?v=abc'})
    slider.window_text.return_value='Volume'
    slider.iface_range_value.CurrentMaximum=100
    slider.iface_range_value.CurrentValue=25
    win.descendants.return_value=[slider]
    assert native.action('volume_full',{})['success'] is False
    slider.iface_range_value.CurrentValue=100
    assert native.action('volume_full',{})['success'] is True


def test_repeat_refuses_changed_page_or_window_before_scrolling():
    native=ExistingChrome();win=Mock();native.window=Mock(return_value=win)
    target={'url':'https://youtube.com/results?search_query=sad','hwnd':123}
    for observation in [
        {'url':'youtube.com/results?search_query=happy','hwnd':123},
        {'url':target['url'],'hwnd':456},
        {'url':target['url']+'&sp=filtered','hwnd':123},
    ]:
        native.observe=Mock(return_value=observation)
        result=native.action('scroll',{'repeat_target':target})
        assert result['target_changed'] and not result['success']
    win.descendants.assert_not_called()


def test_repeat_accepts_same_observed_target():
    native=ExistingChrome();win=Mock();doc=Mock();control=Mock()
    native.window=Mock(return_value=win)
    target={'url':'https://youtube.com/results?search_query=sad+song','hwnd':123}
    native.observe=Mock(return_value={'url':'www.youtube.com/results?search_query=sad%20song','hwnd':123})
    win.descendants.return_value=[doc];doc.iface_scroll=control
    control.CurrentVerticalScrollPercent=50
    with patch('modules.existing_chrome.time.sleep'):
        result=native.action('scroll',{'repeat_target':target})
    assert not result.get('target_changed')
    control.Scroll.assert_called_once_with(2,3)


def test_refresh_failure_clears_only_its_session_results():
    import pytest
    from modules.nova_context_engine import get_active_context
    old=[{'index':1,'title':'Old video','url':'https://youtube.com/watch?v=old'}]
    context=get_active_context('failed-refresh');context.update_search_results(old)
    other=get_active_context('other-refresh');other.update_search_results(old)
    agent=BrowserAgent();agent._use_existing_chrome=Mock(return_value=True);agent._native=Mock()
    agent._native.return_value.results.side_effect=RuntimeError('Accessibility unavailable')
    with pytest.raises(RuntimeError):
        agent.extract_search_results(session_id='failed-refresh')
    assert context.current_search_results.get_item(1) is None
    assert other.current_search_results.get_item(1).url==old[0]['url']


def test_missing_cdp_page_clears_old_results():
    from modules.nova_context_engine import get_active_context
    context=get_active_context('missing-cdp')
    context.update_search_results([{'index':1,'title':'Old','url':'https://example.org'}])
    agent=BrowserAgent();agent._use_existing_chrome=Mock(return_value=False)
    agent._get_active_context=Mock(return_value=None);agent._active_page=None
    assert agent.extract_search_results(session_id='missing-cdp')==[]
    assert context.current_search_results.get_item(1) is None
