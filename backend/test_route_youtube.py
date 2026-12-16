"""
YouTube routing regression tests plus optional live diagnostic CLI.
"""
import os
import sys
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(__file__))


def test_single_command_youtube_search_play_second_fullscreen_mocked():
    from modules.nova_router import NovaRouter
    from modules.nova_multitask_engine import decompose_multi_goal

    cmd = "mere liye youtube opne karo sad song serch karo and full screen me play kardo second video"
    assert decompose_multi_goal(cmd) == [cmd]

    router = NovaRouter.__new__(NovaRouter)
    router._ctrl = Mock()
    router._ctrl.open_website.return_value = {"success": True, "url": "https://www.youtube.com/results?search_query=sad+song"}
    with patch("modules.browser_agent.get_browser_agent") as browser:
        ba = browser.return_value
        ba.extract_search_results.return_value = [
            {"index": 1, "title": "First Sad Song", "url": "https://www.youtube.com/watch?v=vid111", "video_id": "vid111"},
            {"index": 2, "title": "Second Sad Song", "url": "https://www.youtube.com/watch?v=vid222", "video_id": "vid222"},
        ]
        ba.execute_browser_action.side_effect = [
            {"success": True, "verified": True, "action": "play"},
            {"success": True, "verified": True, "fullscreen": True, "action": "fullscreen"},
        ]
        res = router.route(cmd, session_id="yt-single-cmd")

    assert res["intent"] == "browser_action"
    assert res["action"] == "composite_sequential"
    assert res["result"]["success"] is True
    assert res["result"]["verified"] is True
    assert router._ctrl.open_website.call_count == 2
    first_url = router._ctrl.open_website.call_args_list[0].args[0]
    assert "search_query=sad+song" in first_url
    assert "full" not in first_url and "second" not in first_url
    assert router._ctrl.open_website.call_args_list[1].args[0] == "https://www.youtube.com/watch?v=vid222"
    assert ba.execute_browser_action.call_args_list[0].args == ("play", {"session_id": "yt-single-cmd", "expected_video_id": "vid222"})
    assert ba.execute_browser_action.call_args_list[1].args == ("fullscreen", {"session_id": "yt-single-cmd"})


def test_single_command_youtube_blocks_fullscreen_if_playback_fails():
    from modules.nova_router import NovaRouter

    cmd = "mere liye youtube opne karo sad song serch karo and full screen me play kardo second video"
    router = NovaRouter.__new__(NovaRouter)
    router._ctrl = Mock()
    router._ctrl.open_website.return_value = {"success": True}
    with patch("modules.browser_agent.get_browser_agent") as browser:
        ba = browser.return_value
        ba.extract_search_results.return_value = [
            {"index": 1, "title": "Only Video", "url": "https://www.youtube.com/watch?v=vid111", "video_id": "vid111"},
        ]
        res = router.route(cmd, session_id="yt-too-few")

    assert res["result"]["success"] is False
    assert "Only 1 eligible regular video" in res["result"]["error"]
    ba.execute_browser_action.assert_not_called()


def test_multiturn_youtube_with_aur_neeche_and_fullscreen():
    from modules.nova_router import NovaRouter

    router = NovaRouter.__new__(NovaRouter)
    router._ctrl = Mock()
    router._ctrl.open_website.return_value = {"success": True}
    sess = "yt-multiturn-60s"
    assert router.route("YouTube kholo", sess)["action"] == "open_website"
    assert router.route("sad song search karo", sess)["search_query"] == "sad song"
    with patch("modules.browser_agent.get_browser_agent") as browser:
        ba = browser.return_value
        ba.execute_browser_action.return_value = {"success": True, "url": "https://www.youtube.com/results?search_query=sad+song", "hwnd": 77}
        assert router.route("scroll down", sess)["result"]["success"] is True
        assert router.route("aur neeche", sess)["result"]["success"] is True
        assert ba.execute_browser_action.call_args_list[-1].args == ("scroll", {"direction": "down", "session_id": sess})
        ba.extract_search_results.return_value = [
            {"index": 1, "title": "V1", "url": "https://www.youtube.com/watch?v=a1", "video_id": "a1"},
            {"index": 2, "title": "V2", "url": "https://www.youtube.com/watch?v=b2", "video_id": "b2"},
        ]
        ba.execute_browser_action.side_effect = [
            {"success": True, "verified": True, "action": "play"},
            {"success": True, "verified": True, "fullscreen": True, "action": "fullscreen"},
        ]
        play_res = router.route("second video play karo", sess)
        assert play_res["result"]["success"] is True
        fs_res = router.route("full screen karo", sess)
        assert fs_res["result"]["success"] is True


def test_browser_followup_requires_user_gesture_never_fakes_fullscreen():
    from modules.nova_router import NovaRouter

    router = NovaRouter.__new__(NovaRouter)
    with patch("modules.browser_agent.get_browser_agent") as browser, patch(
        "modules.action_engine.get_action_engine"
    ) as action_engine:
        browser.return_value.execute_browser_action.return_value = {
            "success": False,
            "verified": False,
            "requires_user": True,
            "status": "NEEDS_USER",
            "error": "Fullscreen requires a direct browser gesture",
        }
        res = router.route("full screen karo", "fs-gesture-session")
    assert res["result"]["success"] is False
    assert res["result"]["requires_user"] is True
    action_engine.assert_not_called()


def test_browser_fullscreen_updates_session_without_verified_kwarg_error():
    from modules.browser.browser_agent import BrowserAgent
    from modules.core.contracts import TaskSession

    ba = BrowserAgent.__new__(BrowserAgent)
    ba._use_existing_chrome = Mock(return_value=False)
    ba.interaction_closed = Mock(return_value=False)
    ba._get_active_context = Mock(return_value=None)
    page = Mock()
    page.is_closed.return_value = False
    page.url = "https://www.youtube.com/watch?v=vid222"
    page.evaluate.side_effect = [False, True]
    page.locator.return_value.first.count.return_value = 1
    ba._active_page = page

    session = TaskSession(session_id="fs-session")
    with patch("modules.contracts.SessionManager.get_active_session", return_value=session):
        res = ba.execute_browser_action("fullscreen", {"session_id": "fs-session"})

    assert res["success"] is True
    assert res["verified"] is True
    assert res["fullscreen"] is True
    assert session.last_action == "fullscreen"
    session.update_context(action="fullscreen", verified=True)


if __name__ == "__main__":
    os.chdir(os.path.dirname(__file__))
    try:
        from dotenv import load_dotenv
        load_dotenv(".env", override=True)
    except Exception:
        pass

    print("=== DIAGNOSTIC: YouTube kholo routing ===")
    try:
        from modules.nova_router import NovaRouter
        r = NovaRouter()
        result = r.route("YouTube kholo", session_id="test_diag")
        print("ROUTER_RESULT:")
        print("  intent:", result.get("intent"))
        print("  action:", result.get("action"))
        print("  target:", result.get("target"))
        res_data = result.get("result") or {}
        print("  success:", res_data.get("success", "N/A"))
        print("  method:", res_data.get("method", "N/A"))
        print("  url:", res_data.get("url", "N/A"))
        print("  speak:", result.get("speak"))
    except Exception as e:
        import traceback
        print("ROUTER ERROR:", e)
        traceback.print_exc()

    print("\n=== TESTING /api/chat endpoint directly ===")
    try:
        import requests
        response = requests.post(
            "http://127.0.0.1:8000/api/chat",
            json={"message": "YouTube kholo", "session_id": "test_diag_2"},
            timeout=30,
        )
        print("STATUS:", response.status_code)
        data = response.json()
        print("reply:", data.get("reply", "")[:200])
        print("provider:", data.get("provider"))
        for a in (data.get("actions") or []):
            print("  action:", a)
    except Exception as e:
        print("HTTP ERROR:", e)

    print("\n=== TESTING /api/chat/stream endpoint ===")
    try:
        import requests
        response = requests.post(
            "http://127.0.0.1:8000/api/chat/stream",
            json={"message": "YouTube kholo", "session_id": "test_diag_3"},
            timeout=30,
            stream=True,
        )
        print("STATUS:", response.status_code)
        lines_read = 0
        for line in response.iter_lines():
            if line:
                lines_read += 1
                print("SSE:", line.decode("utf-8", errors="replace")[:200])
                if lines_read >= 20:
                    print("... (truncated at 20 lines)")
                    break
    except Exception as e:
        print("STREAM ERROR:", e)
