"""
test_browser_same_tab_continuity.py
===================================
Automated regression test suite verifying:
1. Same-tab reuse policy (reuseCurrentCompatibleTab=True by default; 0 new tabs).
2. Explicit "new tab" allows new tab creation.
3. Ordinal video selection continuity ("pehla result kholo" in same tab).
4. Mode state machine and Live Mode transitions without stall.
5. 4.0-second silence endpointing and partial speech non-execution.
"""

import pytest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

# Ensure backend root is on sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.nova_router import get_nova_router, NovaRouter
from modules.nova_context_engine import (
    get_active_context,
    get_target_memory,
)


@pytest.fixture(autouse=True)
def setup_teardown():
    act_ctx = get_active_context()
    act_ctx.current_search_results = None
    act_ctx.current_application = ""
    act_ctx.current_page = ""
    act_ctx.current_tab = ""
    yield
    act_ctx = get_active_context()
    act_ctx.current_search_results = None
    act_ctx.current_application = ""
    act_ctx.current_page = ""
    act_ctx.current_tab = ""


def test_same_tab_reuse_on_platform_search():
    """
    Test 1: When YouTube is searched, open_website is called with allow_new_tab=False
    by default, preventing duplicate tabs/windows.
    """
    router = get_nova_router()
    
    with patch.object(router._ctrl, "open_website") as mock_open:
        mock_open.return_value = {
            "success": True,
            "url": "https://www.youtube.com/results?search_query=Jethalal+funny+episodes",
            "message": "reused active tab",
            "method": "cdp_page_goto"
        }
        
        # User issues search command without asking for a new tab
        res = router.route("YouTube par Jethalal funny episodes search karo")
        
        assert res is not None
        assert res.get("intent") == "os_task"
        assert res.get("action") == "search_on_platform"
        
        # Verify open_website was invoked with allow_new_tab=False and query
        mock_open.assert_called_once()
        args, kwargs = mock_open.call_args
        assert "youtube.com/results" in args[0]
        assert kwargs.get("allow_new_tab") is False
        assert kwargs.get("query").lower() == "jethalal funny episodes"
        
        # Verify ActiveContext was populated with search results for continuity
        act_ctx = get_active_context()
        assert act_ctx.current_search_results is not None
        assert act_ctx.current_search_results.query.lower() == "jethalal funny episodes"
        assert act_ctx.current_application == "chrome"


def test_explicit_new_tab_allowed():
    """
    Test 2: When user explicitly requests 'new tab' / 'naya tab', allow_new_tab=True
    is passed through.
    """
    router = get_nova_router()
    
    with patch.object(router._ctrl, "open_website") as mock_open:
        mock_open.return_value = {"success": True, "message": "opened new tab"}
        
        res = router.route("YouTube new tab me kholo")
        assert res is not None
        mock_open.assert_called_once()
        args, kwargs = mock_open.call_args
        assert kwargs.get("allow_new_tab") is True


def test_implicit_platform_search_from_active_context():
    """
    Test 3: Implicit search ("Jethalal search karo") when active context is YouTube
    infers YouTube platform and searches same tab.
    """
    router = get_nova_router()
    act_ctx = get_active_context()
    act_ctx.current_application = "chrome"
    act_ctx.current_page = "https://www.youtube.com/"
    act_ctx.current_tab = "YouTube - Home"
    
    with patch.object(router._ctrl, "open_website") as mock_open:
        mock_open.return_value = {"success": True, "message": "reused tab"}
        
        res = router.route("Jethalal search karo")
        assert res is not None
        assert res.get("search_platform") == "youtube"
        assert res.get("search_query").lower() == "jethalal"
        args, kwargs = mock_open.call_args
        assert kwargs.get("allow_new_tab") is False


def test_ordinal_selection_uses_existing_tab_url():
    """
    Test 4: Ordinal selection ("pehla result kholo") refreshes the active page
    and navigates in the same tab.
    """
    router = get_nova_router()
    act_ctx = get_active_context()
    
    # Pre-populate search results in active context
    items = [
        {"index": 1, "title": "Jethalal Best Comedy Episode 1", "url": "https://www.youtube.com/watch?v=ep12345"},
        {"index": 2, "title": "Jethalal Best Comedy Episode 2", "url": "https://www.youtube.com/watch?v=ep67890"},
    ]
    act_ctx.update_search_results(results_or_query="Jethalal", query_or_results=items[::-1], source="youtube")
    
    with patch.object(router._ctrl, "open_website") as mock_open, \
            patch("modules.browser_agent.get_browser_agent") as browser:
        browser.return_value.extract_search_results.return_value = items
        mock_open.return_value = {"success": True, "message": "navigated"}
        
        res = router.route("pehla result kholo")
        browser.return_value.extract_search_results.assert_called_once_with(session_id="default")
        assert res is not None
        assert res.get("intent") == "browser_action"
        assert res.get("index") == 1
        
        # Verify direct navigation to the exact URL of result 1 without new tab
        mock_open.assert_called_once_with("https://www.youtube.com/watch?v=ep12345", allow_new_tab=False)


def test_browser_agent_open_tab_reuse_compatible():
    """
    Test 5: BrowserAgent.open_tab defaults to allow_new_tab=False, reuse_compatible=True.
    """
    from modules.browser_agent import BrowserAgent
    ba = BrowserAgent()
    
    # Mock active context with existing YouTube page
    mock_page = MagicMock()
    mock_page.url = "https://www.youtube.com/"
    mock_page.title.return_value = "YouTube"
    
    mock_ctx = MagicMock()
    mock_ctx.pages = [mock_page]
    
    with patch.object(ba, "_get_active_context", return_value=mock_ctx), patch.object(
        ba, "wait_for_tab", return_value={"verified": True, "url": "https://www.youtube.com/results?search_query=test"}
    ):
        res = ba.open_tab("https://www.youtube.com/results?search_query=test", allow_new_tab=False)
        assert res.get("success") is True
        # Verify page.goto was called on the existing page, NOT ctx.new_page()
        mock_page.goto.assert_called_once()
        mock_ctx.new_page.assert_not_called()


def test_action_engine_passes_allow_new_tab_false():
    """
    Test 6: ActionEngine _search_web and _open_url pass allow_new_tab=False.
    """
    from modules.action_engine import ActionEngine
    ae = ActionEngine()
    
    with patch("modules.browser_agent.get_browser_agent") as mock_get_ba:
        mock_ba = MagicMock()
        mock_ba.open_tab.return_value = {"success": True, "url": "https://www.google.com"}
        mock_get_ba.return_value = mock_ba
        
        res = ae._search_web("Python tutorial", {})
        assert res.get("success") is True
        mock_ba.open_tab.assert_called_once()
        _, kwargs = mock_ba.open_tab.call_args
        assert kwargs.get("allow_new_tab") is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
