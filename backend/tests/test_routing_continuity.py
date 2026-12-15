"""Routing, radio safety, permission isolation, Qwen <think>, Live continuity, and REST/SSE contract tests."""
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

import main as app_main
from modules.integrations.desktop_plugins import battery_status_request
from modules.memory.nova_context_engine import TargetMemory
from modules.nova_router import NovaRouter
from modules.planning.nova_goal_planner import _extract_json
from modules.release_guard import _authorize_request
from modules.system.radio_commands import parse_radio, radio_command


def test_short_chat_is_not_a_browser_launch():
    router = NovaRouter.__new__(NovaRouter)
    for text in ["Reply with exactly NOVA_OK", "explain context", "text please"]:
        assert router._detect_site(text) is None
    assert router._detect_site("X kholo") == "x"
    assert router._bare_site("YouTube please", "youtube")
    assert not router._bare_site("I like YouTube", "youtube")


def test_profile_questions_precede_public_research():
    from modules.memory_agent import MemoryAgent
    from modules.desktop_plugins import research_question
    agent = MemoryAgent.__new__(MemoryAgent)
    agent._mem = Mock()
    agent._mem.save.return_value = True
    saved = agent.handle("mera favourite colour purple hai yaad rakhna")
    assert saved["key"] == "favorite_color" and saved["value"] == "purple"
    agent._mem.get.return_value = "purple"
    with patch("modules.memory_agent.get_memory_agent", return_value=agent):
        for question in ["mera favourite colour kya hai?", "what is my favorite color?"]:
            assert not research_question(question)
            answer = NovaRouter.__new__(NovaRouter)._route(question)
            assert answer["action"] == "recall" and "purple" in answer["speak"]
    agent._mem.save.assert_called_once()
    agent._mem.get.return_value = None
    assert not agent.handle("mera naam kya hai?")["success"]
    agent._mem.save.assert_called_once()


def test_separate_read_only_device_requests():
    from modules.nova_multitask_engine import decompose_multi_goal
    assert decompose_multi_goal("battery status aur Bluetooth status") == ["battery status", "Bluetooth status"]
    assert decompose_multi_goal("Wi-Fi status and Bluetooth status") == ["Wi-Fi status", "Bluetooth status"]
    for msg in ["battery status aur Bluetooth off mat karo", "Bluetooth on aur Bluetooth off"]:
        assert decompose_multi_goal(msg) == [msg]


def test_clean_profile_chat_success_and_permission_block():
    memory = Mock()
    memory.get_context_messages.return_value = []
    with patch.object(app_main, 'restricted', return_value=True), \
         patch.object(app_main, 'get_memory', return_value=memory), \
         patch.object(app_main, 'get_brain') as brain:
        brain.return_value.chat.return_value = "Hello"
        client = TestClient(app_main.app)
        for message, success in [('hello kaise ho', True), ('notepad kholo', False)]:
            r = client.post('/api/chat/stream', json={'message':message})
            assert r.status_code == 200
            done = json.loads(r.text.strip().split('data: ')[-1])
            assert done["success"] is success
        assert brain.return_value.chat.call_count == 1
        assert client.post('/api/chat',json={'message':'battery status'}).json()['actions'][0]['type'] == 'battery_status'


def test_radio_hinglish_aliases_negation_and_multi_adapter_denial():
    assert parse_radio("वाईफ़ाई चालू करो") == ("wifi", "On")
    assert parse_radio("toggle bluetooth") == ("bluetooth", "Toggle")
    assert parse_radio("Bluetooth on na karo") is None
    assert parse_radio("वाईफ़ाई बंद मत करो") is None

    router = NovaRouter.__new__(NovaRouter)
    with patch("modules.nova_router._windows_radio_state") as radio:
        res_neg = router.route("Bluetooth on mat karo", "live")
        assert res_neg["intent"] == "cancelled"
        assert res_neg["result"]["cancelled"] is True
        assert res_neg["result"]["success"] is False
        radio.assert_not_called()

        res_sleep_neg = router.route("sleep mode mat lagao", "live")
        assert res_sleep_neg["intent"] == "cancelled"
        assert res_sleep_neg["result"]["success"] is False

        radio.return_value = {
            "verified": False,
            "radios": [{"state": "Off"}],
            "access": "Allowed",
            "accesses": ["Allowed", "DeniedBySystem"],
            "denied": True,
        }
        denied = radio_command("bluetooth on karo")
        assert not denied["result"]["success"]
        assert "permission" in denied["speak"].lower()

        radio.return_value = {"verified": False, "radios": [{"state": "Disabled"}], "access": "Allowed"}
        disabled = radio_command("bluetooth on karo")
        assert not disabled["result"]["success"]
        assert "disabled" in disabled["speak"].lower() or "airplane" in disabled["speak"].lower()

        radio.return_value = {"verified": False, "error": "Radio operation timed out"}
        err = radio_command("wifi status batao")
        assert not err["result"]["success"]
        assert "timed out" in err["speak"]


def test_release_guard_blocks_unpermitted_nova_chat_and_system_mutations(monkeypatch):
    monkeypatch.setenv("NOVA_PERMISSIONS", json.dumps({"files": False, "screen": False, "automation": False, "microphone": True}))
    assert _authorize_request({"path": "/api/nova/health", "method": "GET", "headers": []}, b"") is True
    assert _authorize_request({"path": "/api/system/resource-mode", "method": "GET", "headers": []}, b"") is True
    assert _authorize_request({"path": "/api/nova/chat", "method": "POST", "headers": []}, b"") is False
    assert _authorize_request({"path": "/api/system/resource-mode", "method": "POST", "headers": []}, b"") is False
    assert _authorize_request({"path": "/api/voice/stt", "method": "POST", "headers": []}, b"") is True

    monkeypatch.setenv("NOVA_PERMISSIONS", json.dumps({"files": False, "screen": False, "automation": True, "microphone": True}))
    assert _authorize_request({"path": "/api/nova/chat", "method": "POST", "headers": []}, b"") is True
    assert _authorize_request({"path": "/api/system/resource-mode", "method": "POST", "headers": []}, b"") is True


def test_battery_hinglish_fast_phrases_and_question_exclusions():
    assert battery_status_request("battery kitne percent hai") is True
    assert battery_status_request("charger laga hai kya") is True
    assert battery_status_request("battery power kitni bachi hai") is True
    assert battery_status_request("battery kya hai") is False
    assert battery_status_request("why is battery draining") is False


def test_ordinal_precedence_and_volume_fallback():
    router = NovaRouter.__new__(NovaRouter)
    router._handle_ordinal_selection = Mock(return_value={"intent": "browser_action", "action": "open_result", "result": {"success": True}, "speak": "4th opened"})
    out = router.route("chauthi wali chalao", "live")
    assert out["action"] == "open_result"
    router._handle_ordinal_selection.assert_called_once()

    router2 = NovaRouter.__new__(NovaRouter)
    with patch("modules.browser_agent.get_browser_agent") as ba, \
         patch("modules.windows_voice_controls.volume_command", return_value={"intent": "system_control_task", "action": "volume_up", "result": {"success": True}, "speak": "Volume badha diya."}) as vol:
        ba.return_value.execute_browser_action.return_value = {"success": False, "unsupported": True, "error": "not yet supported"}
        res = router2.route("volume badhao", "live")
        assert res["result"]["success"] is True
        vol.assert_called_once()


def test_qwen_think_block_stripping_before_json():
    raw = '<think>Let me analyze this step by step\n[not json]\n</think>\n[{"task_id":"t1","tool":"create_directory"}]'
    parsed = _extract_json(raw)
    assert isinstance(parsed, list) and parsed[0]["task_id"] == "t1"


def test_target_memory_sqlite_persistence_across_restarts(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    tm1 = TargetMemory()
    tm1.update_context(session_id="live_123", current_application="chrome", current_page="https://www.youtube.com/results?search_query=sad+song")

    tm2 = TargetMemory()
    ctx = tm2.get_context("live_123")
    assert ctx.current_application == "chrome"
    assert ctx.current_page == "https://www.youtube.com/results?search_query=sad+song"


def test_cancelled_and_restricted_chat_contracts(monkeypatch):
    monkeypatch.delenv("NOVA_PERMISSIONS", raising=False)
    monkeypatch.setenv("NOVA_WARM_VOICE", "0")
    monkeypatch.setenv("NOVA_WARM_MODELS", "0")
    client = TestClient(app_main.app)

    fake_router = Mock()
    fake_router.route.return_value = {"intent": "cancelled", "speak": "Theek hai Boss, cancel kar diya.", "result": {"success": False, "cancelled": True}}
    with patch.object(app_main, "get_nova_router", return_value=fake_router), \
         patch.object(app_main, "get_brain", side_effect=AssertionError("LLM must not run for cancelled command")), \
         patch.object(app_main, "restricted", return_value=False):
        r = client.post("/api/chat", json={"message": "Bluetooth on mat karo", "session_id": "t1"})
        assert r.status_code == 200
        data = r.json()
        assert data["cancelled"] is True
        assert data["success"] is False

        with client.stream("POST", "/api/chat/stream", json={"message": "Bluetooth on mat karo", "session_id": "t1"}) as s:
            body = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in s.iter_raw())
            assert '"cancelled": true' in body.lower()
            assert '"success": false' in body.lower()

    with patch.object(app_main, "restricted", return_value=True), \
         patch.object(app_main, "limited_chat", return_value={"reply": "Permissions allow karo", "actions": [], "provider": "chat-only", "session": "t1"}):
        with client.stream("POST", "/api/chat/stream", json={"message": "notepad kholo", "session_id": "t1"}) as s:
            body = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in s.iter_raw())
            assert '"success": false' in body.lower()
