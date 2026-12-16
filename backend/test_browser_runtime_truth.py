from unittest.mock import Mock, patch
import threading

from modules.browser_agent import BrowserAgent
from modules.nova_router import NovaOSController, NovaRouter
from modules.nova_context_engine import get_active_context


def test_youtube_redirect_can_drop_tracking_but_not_change_video_identity():
    agent = BrowserAgent()
    tabs = [{"type": "page", "id": "one", "title": "Observed video",
             "url": "https://www.youtube.com/watch?v=actual"}]
    with patch("modules.browser_agent.get_chrome_tabs_via_cdp", return_value=tabs):
        assert agent.verify_tab("https://www.youtube.com/watch?v=actual&pp=tracking")["verified"]
        assert not agent.verify_tab("https://www.youtube.com/watch?v=different&pp=tracking")["verified"]
        assert not agent.verify_tab("https://www.youtube.com/watch?v=actual&list=required")["verified"]


def test_dispatch_without_observation_is_not_success():
    agent = BrowserAgent()
    agent._open_tab = Mock(return_value={"success": True})
    agent.wait_for_tab = Mock(return_value={"verified": False, "message": "No observed tab"})
    result = agent.open_tab("https://www.youtube.com/")
    assert result["success"] is False
    assert result["failure_class"] == "VERIFICATION_FAILURE"


def test_search_context_has_only_observed_items_and_stays_in_its_session():
    router = NovaRouter()
    session_id = "browser-context-isolation"
    ctx = get_active_context(session_id)
    unrelated = get_active_context("unrelated-browser-session")
    unrelated.current_page = "https://example.org/"
    with patch.object(router._ctrl, "open_website", return_value={"success": True, "items": []}):
        router._handle_search_on_platform("youtube", "Jethalal", "https://www.youtube.com/results?search_query=Jethalal", "Jethalal search karo", session_id)
    assert ctx.current_search_results.get_item(1) is None
    assert unrelated.current_page == "https://example.org/"


def test_pause_requires_observed_media_and_reports_failure_honestly():
    agent = BrowserAgent()
    agent._get_active_context = Mock(return_value=None)
    result = agent.execute_browser_action("pause")
    assert result["success"] is False
    router = NovaRouter()
    with patch("modules.browser_agent.get_browser_agent", return_value=agent):
        response = router._handle_media_control("pause")
    assert "verify nahi hua" in response["speak"]


def test_pause_reads_actual_state_instead_of_toggling_keyboard():
    agent = BrowserAgent()
    page = Mock()
    agent._active_page = page
    agent._get_active_context = Mock(return_value=Mock(pages=[page]))
    page.evaluate.return_value = {"found": True, "paused": True, "expectedPaused": True}
    assert agent.execute_browser_action("pause")["verified"] is True
    page.keyboard.press.assert_not_called()
    page.evaluate.return_value = {"found": False}
    assert agent.execute_browser_action("pause")["success"] is False


def test_router_uses_existing_verified_browser_controller():
    browser = Mock()
    browser.open_tab.return_value = {"success": False, "verified": False}
    with patch("modules.browser_agent.get_browser_agent", return_value=browser):
        result = NovaOSController().open_website("https://www.youtube.com/", query="Jethalal")
    assert result["success"] is False
    browser.extract_search_results.assert_not_called()


def test_close_during_browser_connect_prevents_navigation():
    agent = BrowserAgent()
    stop = threading.Event()
    agent.stop_event = stop
    context = Mock()
    def connect():
        stop.set()
        return context
    agent._get_active_context = connect
    result = agent.open_tab("https://www.youtube.com/")
    assert result["cancelled"] is True
    context.new_page.assert_not_called()


def test_lost_browser_navigation_is_not_replayed_in_another_window():
    agent = BrowserAgent()
    page = Mock(url="https://www.youtube.com/")
    page.goto.side_effect = RuntimeError("Target page closed")
    agent._get_active_context = Mock(return_value=Mock(pages=[page]))
    with patch("subprocess.Popen") as launch:
        result = agent.open_tab("https://www.youtube.com/results?search_query=test")
    assert result["success"] is False
    launch.assert_not_called()


def test_failed_ordinal_navigation_does_not_send_blind_keys():
    router = NovaRouter()
    ctx = get_active_context("ordinal-failure")
    ctx.update_search_results(results_or_query="test", query_or_results=[{
        "index": 1, "title": "Observed video", "url": "https://www.youtube.com/watch?v=observed"
    }], source="youtube")
    with patch.object(router._ctrl, "open_website", return_value={"success": False, "message": "Target closed"}) as navigate, patch("modules.browser_agent.get_browser_agent") as browser:
        fresh = "https://www.youtube.com/watch?v=fresh"
        browser.return_value.extract_search_results.return_value = [{"index": 1, "url": fresh}]
        result = router._handle_ordinal_selection("pehla wala kholo", "pehla", "ordinal-failure")
        browser.return_value.extract_search_results.assert_called_once_with(session_id="ordinal-failure")
        navigate.assert_called_once_with(fresh, allow_new_tab=False)
    assert result["result"]["success"] is False
    assert "verify nahi hua" in result["speak"]
    browser.return_value.execute_browser_action.assert_not_called()
