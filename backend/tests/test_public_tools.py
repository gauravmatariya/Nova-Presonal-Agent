from unittest.mock import patch, Mock
import pytest
from modules.integrations import public_data as data
from modules.intelligence import model_router as mr, text_endpoints as endpoints
from modules.intelligence.brain import HybridBrain
from modules.core.nova_router import NovaRouter


@pytest.mark.parametrize("msg,payload,label", [
    ("npm react ka latest version kya hai", {"version":"19"}, "19"),
    ("latest npm version of @scope/package", {"version":"1.0"}, "1.0"),
    ("pypi requests latest version", {"info":{"version":"2.1"}}, "2.1"),
    ("github microsoft/vscode stars", {"stargazers_count":100,"language":"TypeScript"}, "100 stars"),
    ("2 USD to INR", {"date":"2026-11-05","rate":83}, "166.00"),
    ("world bank GDP india", [None,[{"value":5,"date":"2024","country":{"value":"India"}}]], "5 USD"),
    ("research papers on semiconductors", {"message":{"items":[{"DOI":"10.1/test","title":["Example"]}]}}, "Example"),
    ("books on physics", {"docs":[{"key":"/works/OL1W","title":"Mechanics"}]}, "Mechanics"),
    ("NASA photos of moon", {"collection":{"items":[{"data":[{"title":"Moon","nasa_id":"123"}]}]}}, "Moon"),
])
def test_real_router_uses_source_and_remembers_it(msg, payload, label):
    router = NovaRouter.__new__(NovaRouter)
    with patch.object(data, "_get", return_value=payload) as http:
        reply = router.route(msg, "tools")
        http.assert_called_once()
    assert reply["result"]["success"] and label in reply["speak"]
    assert router.route("sources dikhao", "tools")["sources"] == reply["sources"]
    assert not router.route("sources dikhao", "other-tools")["sources"]


def test_no_arbitrary_urls_or_other_actions():
    with patch.object(data, "_get") as get:
        for msg in ("github ../../bad", "pypi @scope/a version", "papers on my password",
                    "npm react install", "website banao npm react latest version", "books on https://bad.test"):
            assert data.lookup(msg) is None
        get.assert_not_called()
        get.side_effect = ValueError("not verified")
        assert data.lookup("npm react latest version")["result"]["success"] is False


def test_coding_intent_is_explicit_even_without_keyword_in_prompt():
    router = mr.CentralModelRouter()
    with patch("modules.intelligence.brain.call_cloud_gateway",return_value='{"changes":[]}') as cloud:
        router._invoke_provider(router._models["cloud/nova-gateway"],[{"role":"user","content":"edit"}],
                                "Return JSON",max_tokens=8192,task_type="fix")
        assert cloud.call_args.kwargs["task_type"] == "coding"
        assert cloud.call_args.kwargs["max_tokens"] == 8192


def test_profile_routing_keys_and_cooldown(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY","test-router")
    monkeypatch.setenv("OPENAI_API_KEY","unrelated")
    monkeypatch.setenv("GEMINI_API_KEY","test-gemini")
    monkeypatch.setenv("CLOUDFLARE_API_KEY","test-workers")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID","../invalid")
    assert endpoints.credentials("cloudflare") == ("","")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID","a"*32)
    router = mr.CentralModelRouter()
    for name, key in (("cloudflare","test-workers"), ("gemini","test-gemini"), ("openrouter","test-router")):
        model = next(m for m in router._models.values() if m.provider == name)
        assert model.availability
        response = Mock(status_code=200)
        response.json.return_value = {"choices":[{"message":{"content":"verified"}}]}
        with patch("requests.post", return_value=response) as post:
            assert router._invoke_provider(model, [{"role":"user","content":"hello"}]).content == "verified"
            assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer " + key
        model.health = mr.ProviderHealthState.FAILED
        model.last_failure = mr.time.time() - 70
        router.select_route("developer_agent", task_type="coding")
        assert model.health == mr.ProviderHealthState.DEGRADED
    monkeypatch.delenv("OPENROUTER_API_KEY")
    router.sync_provider_availability()
    assert not model.availability
    assert endpoints.credentials("openrouter")[1] == ""
