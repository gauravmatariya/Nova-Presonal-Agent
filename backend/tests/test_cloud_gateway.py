"""Unit tests for hosted Cloud AI Gateway fallback and provider priority."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def test_voice_endpoint_keeps_wake_local_and_falls_back_on_service_failure(tmp_path, monkeypatch):
    import base64
    import io
    import wave
    import requests
    import main
    from unittest.mock import Mock

    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    monkeypatch.setenv("NOVA_MANAGED_AI", "1")
    monkeypatch.setenv("NOVA_CLOUD_AI_URL", brain_mod.DEFAULT_CLOUD_GATEWAY_URL)
    monkeypatch.setenv("NOVA_PERMISSIONS", '{"microphone":true,"cloudSpeech":true}')
    monkeypatch.setattr(main, "_VOICE_ENGINE_AVAILABLE", False)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(3200))
    req = main.VoiceSTTRequest(audio_base64=base64.b64encode(buf.getvalue()).decode(),
                               filename="wake.wav", preferLocal=True, language="hi")
    with patch("modules.wake_engine.get_wake_engine"), \
            patch("modules.voice.command_recognition.CommandRecognizer") as local, \
            patch.object(requests, "post") as network:
        local.return_value.finish.return_value = "Hey Nova"
        assert main.voice_stt(req)["provider"] == "vosk"
        network.assert_not_called()
        req.preferLocal = False
        network.return_value = Mock(status_code=200)
        network.return_value.json.return_value = {"text": "coffee website banao"}
        assert main.voice_stt(req)["clean_text"] == "coffee website banao"
        assert "X-Nova-Proof" in network.call_args.kwargs["headers"]
        network.side_effect = requests.Timeout()
        assert main.voice_stt(req)["provider"] == "vosk"
        network.reset_mock()
        monkeypatch.setenv("NOVA_PERMISSIONS", '{"microphone":true,"cloudSpeech":false}')
        assert main.voice_stt(req)["provider"] == "vosk"
        network.assert_not_called()

from modules.intelligence import brain as brain_mod
from modules.intelligence.model_router import CentralModelRouter


class _MockGatewayHandler(BaseHTTPRequestHandler):
    last_headers = {}
    last_body = {}
    status_code = 200
    reply_text = "Namaste Boss! Cloud gateway se reply aa gaya."

    def log_message(self, format, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        type(self).last_headers = {k.lower(): v for k, v in self.headers.items()}
        type(self).last_body = json.loads(raw)
        self.send_response(type(self).status_code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if type(self).status_code == 200:
            payload = {"ok": True, "reply": type(self).reply_text, "provider": "groq", "model": "llama-3.3-70b-versatile"}
        else:
            payload = {"ok": False, "error": "Gateway unavailable"}
        self.wfile.write(json.dumps(payload).encode("utf-8"))


@pytest.fixture()
def mock_gateway_url(monkeypatch):
    monkeypatch.setattr(brain_mod, "get_cloud_gateway_url", lambda: "https://mock.local/api/ai/chat")
    return "https://mock.local/api/ai/chat"


def test_cloud_gateway_disable_env(monkeypatch):
    monkeypatch.setenv("NOVA_CLOUD_AI_URL", "off")
    assert brain_mod.get_cloud_gateway_url() == ""
    assert brain_mod.is_cloud_gateway_configured() is False


def test_hybrid_uses_cloud_gateway_when_no_local_keys(monkeypatch):
    for key in ("OPENROUTER_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    for key in ("GROQ_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY", "AGENTSOURCE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NOVA_CLOUD_AI_URL", "https://example.invalid/api/ai/chat")
    monkeypatch.setattr(brain_mod.OllamaBrain, "health", lambda self: {"ok": False, "message": "off"})

    hb = brain_mod.HybridBrain()
    assert hb._primary_name == "cloud"
    assert isinstance(hb._primary, brain_mod.CloudGatewayBrain)

    with patch("modules.intelligence.brain.call_cloud_gateway", return_value="Cloud reply ok!") as mock_gw:
        out = hb.chat([{"role": "user", "content": "Hello Nova"}], system_prompt="Be concise")
    assert out == "Cloud reply ok!"
    mock_gw.assert_called_once()


def test_hybrid_prefers_local_groq_over_cloud_gateway(monkeypatch):
    monkeypatch.delenv("NOVA_MANAGED_AI", raising=False)
    for key in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY", "AGENTSOURCE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_local_test_dummy")
    monkeypatch.setenv("NOVA_CLOUD_AI_URL", "https://example.invalid/api/ai/chat")
    monkeypatch.setattr(brain_mod.OllamaBrain, "health", lambda self: {"ok": False, "message": "off"})

    hb = brain_mod.HybridBrain()
    assert hb._primary_name == "groq"
    assert "cloud" in hb._providers


def test_call_cloud_gateway_roundtrip_over_http(monkeypatch):
    monkeypatch.delenv("NOVA_MANAGED_AI", raising=False)
    server = HTTPServer(("127.0.0.1", 0), _MockGatewayHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        # Exercise real request serialization via monkeypatched gateway URL check allowing local http for test
        _MockGatewayHandler.status_code = 200
        _MockGatewayHandler.reply_text = "Real HTTP gateway reply!"
        monkeypatch.setattr(brain_mod, "get_cloud_gateway_url", lambda: f"http://127.0.0.1:{port}/api/ai/chat")
        monkeypatch.setenv("NOVA_CLOUD_AI_TOKEN", "shared-test-token")

        # call_cloud_gateway requires https:// by default; test https enforcement first
        assert brain_mod.call_cloud_gateway([{"role": "user", "content": "hi"}]) is None

        # Now verify real JSON transport by allowing https-validated URL via patched post target
        import requests
        real_post = requests.post

        def _redirect_post(url, **kwargs):
            return real_post(f"http://127.0.0.1:{port}/api/ai/chat", **kwargs)

        monkeypatch.setattr(brain_mod, "get_cloud_gateway_url", lambda: "https://nova-ai-blond-pi.vercel.app/api/ai/chat")
        with patch.object(requests, "post", side_effect=_redirect_post):
            reply = brain_mod.call_cloud_gateway(
                [{"role": "user", "content": "Kya haal hai?"}],
                system_prompt="You are Nova",
                task_type="chat",
            )
        assert reply == "Real HTTP gateway reply!"
        assert _MockGatewayHandler.last_headers.get("x-nova-client-token") == "shared-test-token"
        assert len(_MockGatewayHandler.last_headers.get("x-nova-client-id", "")) == 24
        assert _MockGatewayHandler.last_body["messages"] == [{"role": "user", "content": "Kya haal hai?"}]
    finally:
        server.shutdown()
        server.server_close()


def test_model_router_routes_to_cloud_gateway_without_local_keys(monkeypatch):
    for key in ("GROQ_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY", "AGENTSOURCE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NOVA_CLOUD_AI_URL", "https://nova-ai-blond-pi.vercel.app/api/ai/chat")

    router = CentralModelRouter()
    monkeypatch.setattr(router, "sync_provider_availability", lambda: _force_only_cloud(router))
    with patch("modules.intelligence.brain.call_cloud_gateway", return_value='{"steps": ["ok"]}') as mock_gw:
        resp = router.execute_agent_request(
            agent_id="developer_agent",
            messages=[{"role": "user", "content": "Write hello world"}],
            task_type="coding",
        )
    assert resp.provider == "cloud_gateway"
    assert resp.content == '{"steps": ["ok"]}'
    mock_gw.assert_called_once()


def _force_only_cloud(router: CentralModelRouter):
    for m in router._models.values():
        m.availability = m.provider in ("cloud_gateway", "local")


def test_nova_engine_uses_cloud_gateway_fallback(monkeypatch):
    from modules.core import nova_engine
    monkeypatch.setattr(nova_engine, "GEMINI_API_KEY", "")
    monkeypatch.setattr(nova_engine, "GROQ_API_KEY", "")
    with patch("modules.intelligence.brain.call_cloud_gateway", return_value='{"text":"Haan Boss, sab set hai!","emotion":"smile","action":"none"}'):
        res = nova_engine._call_llm([{"role": "user", "content": "Hello Nova"}])
    assert res["text"] == "Haan Boss, sab set hai!"
    assert res["emotion"] == "smile"


def test_device_identity_persistence_isolation_corruption_and_node_verify(tmp_path, monkeypatch):
    import hashlib
    import shutil
    import subprocess
    from modules.intelligence import device_identity as di

    p1 = tmp_path / "prof1"
    p2 = tmp_path / "prof2"
    p1.mkdir()
    p2.mkdir()
    monkeypatch.setenv("NOVA_MANAGED_AI", "1")
    monkeypatch.setenv("NOVA_USER_DATA", str(p1))
    di.clear_cache()

    id1 = di.device_id()
    assert id1 and len(id1) == 32
    body = b'{"prompt":"cross language test"}'
    hdrs = di.signed_headers(body)
    assert set(hdrs.keys()) == {"X-Nova-Device", "X-Nova-Time", "X-Nova-Nonce", "X-Nova-Proof"}

    # Restart simulation (cache cleared -> same DPAPI key restored)
    di.clear_cache()
    assert di.device_id() == id1

    # Cross-language Ed25519 verify using Node crypto + exact gateway SPKI prefix
    node_script = (
        "const c=require('crypto');"
        "const h=JSON.parse(process.argv[1]);const b=Buffer.from(process.argv[2],'base64');"
        "const raw=Buffer.from(h['X-Nova-Device'],'base64url');"
        "const id=c.createHash('sha256').update(raw).digest('hex').slice(0,32);"
        "const dig=c.createHash('sha256').update(b).digest('hex');"
        "const msg=Buffer.from(['nova-ai-v1',h['X-Nova-Time'],h['X-Nova-Nonce'],dig].join('\\n'));"
        "const key=Buffer.concat([Buffer.from('302a300506032b6570032100','hex'),raw]);"
        "const ok=c.verify(null,msg,{key,type:'spki',format:'der'},Buffer.from(h['X-Nova-Proof'],'base64url'));"
        "console.log(JSON.stringify({id,ok}));"
    )
    import base64 as _b64
    res = subprocess.run(
        ["node", "-e", node_script, json.dumps(hdrs), _b64.b64encode(body).decode()],
        capture_output=True, text=True, check=True,
    )
    parsed = json.loads(res.stdout)
    assert parsed["ok"] is True and parsed["id"] == id1

    # Account switch -> distinct profile gets distinct identity
    monkeypatch.setenv("NOVA_USER_DATA", str(p2))
    assert di.device_id() != id1

    # Corrupted DPAPI file must NOT crash or silently overwrite the file
    corrupt_bytes = b"not-valid-dpapi-data"
    (p2 / "gateway-identity.dpapi").write_bytes(corrupt_bytes)
    di.clear_cache()
    assert di.device_id() is None
    assert di.signed_headers(body) == {}
    assert (p2 / "gateway-identity.dpapi").read_bytes() == corrupt_bytes

    # Account deletion + fresh recreate at same profile path generates fresh identity
    shutil.rmtree(p2)
    p2.mkdir()
    di.clear_cache()
    assert di.device_id() is not None and di.device_id() != id1


def test_managed_transcribe_gating_untrusted_url_and_hybrid_no_key_leak(tmp_path, monkeypatch):
    import requests
    monkeypatch.setenv("NOVA_MANAGED_AI", "1")
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_should_be_ignored")

    # Untrusted URL must fail when NOVA_MANAGED_AI=1
    with pytest.raises(ValueError, match="Untrusted gateway"):
        brain_mod._post_gateway("https://evil.invalid/api", {"prompt": "hi"}, 5)

    # A failed DPAPI read must not silently switch the managed client to legacy auth.
    with patch("modules.intelligence.device_identity.signed_headers", return_value={}), \
            patch.object(requests, "post") as post:
        with pytest.raises(ValueError, match="device identity"):
            brain_mod._post_gateway(brain_mod.DEFAULT_CLOUD_GATEWAY_URL, {"prompt": "hi"}, 5)
        post.assert_not_called()

    # HybridBrain in managed mode never initializes raw GROQ_API_KEY
    monkeypatch.setattr(brain_mod.OllamaBrain, "health", lambda self: {"ok": False, "message": "off"})
    hb = brain_mod.HybridBrain()
    assert hb._primary_name == "cloud"
    assert "groq" not in hb._providers
    assert hb._route_map == {}

    # cloudSpeech=False must deny cloud transcription even with microphone=True
    monkeypatch.setenv("NOVA_PERMISSIONS", json.dumps({"microphone": True, "cloudSpeech": False}))
    assert brain_mod.transcribe_command(b"RIFF" + b"\x00" * 50, "audio/wav", "hi") is None

    # cloudSpeech=True + microphone=True respects size caps and posts signed payload
    monkeypatch.setenv("NOVA_PERMISSIONS", json.dumps({"microphone": True, "cloudSpeech": True}))
    assert brain_mod.transcribe_command(b"short", "audio/wav", "hi") is None
    assert brain_mod.transcribe_command(b"x" * 3_100_000, "audio/wav", "hi") is None

    mock_resp = type("Resp", (), {"status_code": 200, "json": staticmethod(lambda: {"ok": True, "text": "Nova status"})})()
    with patch.object(requests, "post", return_value=mock_resp) as post:
        out = brain_mod.transcribe_command(b"RIFF" + b"\x00" * 60, "audio/wav", "hi")
    assert out == "Nova status"
    assert "X-Nova-Proof" in post.call_args.kwargs["headers"]

    # Timeout/exception falls back cleanly to None
    with patch.object(requests, "post", side_effect=requests.Timeout("slow")):
        assert brain_mod.transcribe_command(b"RIFF" + b"\x00" * 60, "audio/wav", "hi") is None

    # VisionAgent never prompts user about API keys
    from modules.perception.vision_agent import VisionAgent
    va = VisionAgent()
    va._capture = type("C", (), {"available": True, "capture": staticmethod(lambda **k: {"success": True, "base64": "dGVzdA==", "width": 100, "height": 100, "size_kb": 1.0, "capture_ms": 1.0, "method": "mock"})})()
    va._analyzer = type("A", (), {"available": True, "analyze": staticmethod(lambda *a, **k: {"success": False, "analysis": "offline"})})()
    err_res = va.analyze_screen("kya dikh raha hai")
    assert "api key" not in err_res["speak"].lower()


def test_managed_mode_skips_ollama_and_classifies_provider_errors_with_fallback(monkeypatch, tmp_path):
    import requests
    monkeypatch.setenv("NOVA_MANAGED_AI", "1")
    monkeypatch.setenv("NOVA_USER_DATA", str(tmp_path))
    monkeypatch.setenv("NOVA_CLOUD_AI_URL", brain_mod.DEFAULT_CLOUD_GATEWAY_URL)
    ollama_probe = pytest.MonkeyPatch()
    called = []
    monkeypatch.setattr(brain_mod.OllamaBrain, "health", lambda self: (called.append(True), {"ok": True})[1])
    hb = brain_mod.HybridBrain()
    assert "ollama" not in hb._providers
    assert not called

    # Empty HTTP 200 reply or 401/403/429/timeout never counts as success
    for status, expected_code in [(401, "AUTH_FAILURE"), (403, "AUTH_FAILURE"), (429, "RATE_LIMIT"), (503, "PROVIDER_FAILURE")]:
        resp = type("R", (), {"status_code": status, "text": "err", "json": staticmethod(lambda: {})})()
        with patch.object(requests, "post", return_value=resp):
            out = brain_mod.call_cloud_gateway([{"role": "user", "content": "hi"}])
        assert out is None
        assert brain_mod.get_last_cloud_gateway_error()["error_code"] == expected_code

    empty_ok = type("R", (), {"status_code": 200, "json": staticmethod(lambda: {"ok": True, "reply": "   "})})()
    with patch.object(requests, "post", return_value=empty_ok):
        assert brain_mod.call_cloud_gateway([{"role": "user", "content": "hi"}]) is None
        assert brain_mod.get_last_cloud_gateway_error()["error_code"] == "BAD_RESPONSE"

    # Primary failure -> working fallback in CentralModelRouter
    monkeypatch.delenv("NOVA_MANAGED_AI", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_primary_fail")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("AGENTSOURCE_API_KEY", "")
    monkeypatch.setenv("NOVA_CLOUD_AI_URL", brain_mod.DEFAULT_CLOUD_GATEWAY_URL)
    router = CentralModelRouter()
    router.sync_provider_availability()
    with patch("modules.intelligence.model_router.CentralModelRouter._invoke_provider") as inv:
        from modules.intelligence.model_router import NormalizedModelResponse
        inv.side_effect = [
            NormalizedModelResponse(content="", provider="groq", model="qwen/qwen3.8-27b", error="429", error_code="RATE_LIMIT"),
            NormalizedModelResponse(content="Fallback OK", provider="cloud_gateway", model="nova-cloud-gateway"),
        ]
        res = router.execute_agent_request("developer_agent", [{"role": "user", "content": "test"}])
    assert res.content == "Fallback OK" and res.provider == "cloud_gateway"


def test_registry_all_17_agents_and_recovery_normalization(tmp_path):
    from modules.agent_registry import AgentRegistry, AgentAssignmentPacket
    reg = AgentRegistry.get_instance()
    assert len(reg._agents) >= 17
    # Ensure developer_agent and os_agent alias work safely under dispatch_to_agent
    ws = tmp_path / "safe_repo"
    ws.mkdir()
    (ws / "main.py").write_text("print('ok')\n", encoding="utf-8")
    pkt = AgentAssignmentPacket("t_dev", "g_dev", "Review repo", "Inspect", dry_run=True, context={"workspace": str(ws), "task_type": "review"})
    dev_res = reg.dispatch_to_agent("developer_agent", pkt)
    assert dev_res["success"] is True

    # Crashing or malformed adapter output is normalized safely via dispatch_to_agent without losing error reason
    import uuid
    os_desc = reg.get_agent("os_system_agent")
    orig_adapter = os_desc.adapter
    try:
        os_desc.adapter = lambda _p: None
        uid = uuid.uuid4().hex[:8]
        bad = reg.dispatch_to_agent("os_system_agent", AgentAssignmentPacket(f"t_bad_{uid}", f"g_bad_{uid}", f"Ping {uid}", f"Ping {uid}", dry_run=True))
        assert bad["success"] is False and "returned None" in bad["error"]
    finally:
        os_desc.adapter = orig_adapter


def test_call_cloud_gateway_retries_429_once_for_coding_with_retry_after():
    import requests
    from modules.intelligence import brain as brain_mod

    r429 = type("R", (), {"status_code": 429, "headers": {"Retry-After": "4"}, "text": "rate", "json": staticmethod(lambda: {})})()
    r200 = type("R", (), {"status_code": 200, "headers": {}, "json": staticmethod(lambda: {"ok": True, "reply": '{"changes":[]}'})})()
    with patch.object(requests, "post", side_effect=[r429, r200]) as mock_post, patch.object(brain_mod.time, "sleep") as mock_sleep:
        out = brain_mod.call_cloud_gateway([{"role": "user", "content": "build"}], task_type="coding")
    assert out == '{"changes":[]}'
    assert mock_post.call_count == 2
    mock_sleep.assert_called_once_with(4.0)


