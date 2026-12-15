"""Regression tests for ReleaseGuard granular auth, confirmation gates, memory controls, vault isolation, workflow states, and router fixes."""
import json
import os
import secrets
from pathlib import Path
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient


@pytest.fixture()
def isolated_profile(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setenv("NOVA_USER_DATA", str(profile))
    monkeypatch.setenv("MEMORY_ENCRYPTION_KEY", "test-secret-key-0123456789abcdef")
    return profile


def test_release_guard_blocks_fusion_and_enforces_granular_permissions(monkeypatch):
    import modules.release_guard as rg

    token = secrets.token_hex(32)
    monkeypatch.setenv("NOVA_SESSION_TOKEN", token)
    monkeypatch.setenv("NOVA_PERMISSIONS", json.dumps({
        "microphone": True,
        "files": False,
        "screen": False,
        "automation": False,
    }))
    rg._SESSION_TOKEN_BYTES = None

    import main as backend_main
    with TestClient(rg.protect(backend_main.app)) as client:
        # Unauthenticated must fail
        assert client.get("/health").status_code == 403

        hdr = {"X-Nova-Session": token}
        # Public / health works when authenticated
        assert client.get("/health", headers=hdr).status_code == 200
        # Camera & multimodal fusion are always denied unless camera=True
        assert client.post("/api/multimodal/fusion", json={"query": "test"}, headers=hdr).status_code == 403
        assert client.get("/api/camera/capture", headers=hdr).status_code == 403
        # Memory & resource mode work without files/screen/automation
        assert client.get("/api/system/resource-mode", headers=hdr).status_code == 200
        # Search folders requires files=True
        assert client.get("/api/plugins/search-folders", headers=hdr).status_code == 403

        # Grant only files=True -> search folders allowed while /api/execute still denied (automation=False)
        monkeypatch.setenv("NOVA_PERMISSIONS", json.dumps({
            "microphone": True,
            "files": True,
            "screen": False,
            "automation": False,
        }))
        assert client.get("/api/plugins/search-folders", headers=hdr).status_code == 200
        assert client.post("/api/execute", json={"action": "open_app", "target": "notepad"}, headers=hdr).status_code == 403


def test_execute_endpoint_requires_confirmation_for_destructive_actions(isolated_profile, monkeypatch):
    import modules.release_guard as rg
    rg._SESSION_TOKEN_BYTES = None
    monkeypatch.delenv("NOVA_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("NOVA_PERMISSIONS", raising=False)

    import main as backend_main
    with TestClient(backend_main.app) as client:
        res = client.post("/api/execute", json={"action": "delete_file", "target": str(isolated_profile / "x.txt")})
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is False
        assert data["status"] == "CONFIRMATION_REQUIRED"
        assert data["needs_confirmation"] is True


def test_memory_manage_search_folders_and_resource_mode(isolated_profile, monkeypatch):
    import modules.release_guard as rg
    rg._SESSION_TOKEN_BYTES = None
    monkeypatch.delenv("NOVA_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("NOVA_PERMISSIONS", raising=False)

    docs = isolated_profile / "Documents"
    docs.mkdir()

    import main as backend_main
    with TestClient(backend_main.app) as client:
        # Memory CRUD + Settings + Export
        put_res = client.put("/api/memory/fact", json={"key": "city", "value": "Surat", "data_type": "profile"})
        assert put_res.status_code == 200 and put_res.json()["status"] == "success"

        overview = client.get("/api/memory/manage").json()
        assert any(f["key"] == "city" and f["value"] == "Surat" for f in overview["facts"])

        settings = client.post("/api/memory/settings", json={"memory_enabled": False, "temporary_mode": True}).json()
        assert settings["memory_enabled"] is False and settings["temporary_mode"] is True

        exported = client.get("/api/memory/export").json()
        assert exported["status"] == "success" and exported["settings"]["temporary_mode"] is True

        del_res = client.delete("/api/memory/fact/city").json()
        assert del_res["status"] == "success"

        # Search folders allowlist
        sf_set = client.post("/api/plugins/search-folders", json={"folders": [str(docs), r"\\server\share"]}).json()
        assert sf_set["folders"] == [str(docs.resolve())]
        assert (isolated_profile / "search-folders.txt").is_file()

        # Hardware resource mode
        rm_set = client.post("/api/system/resource-mode", json={"mode": "eco"}).json()
        assert rm_set["mode"] == "eco" and rm_set["warm_models"] is False
        rm_get = client.get("/api/system/resource-mode").json()
        assert rm_get["mode"] == "eco" and "memory_mb" in rm_get["process"]


def test_vault_per_profile_salt_and_no_md5_pseudo_embedding(isolated_profile):
    from modules.security.secure_vault import AES256Vault, SemanticMemoryStore

    v = AES256Vault()
    assert (isolated_profile / ".vault_salt").is_file()
    v.store("api_demo", "secret_val")
    assert v.retrieve("api_demo") == "secret_val"

    sem = SemanticMemoryStore.__new__(SemanticMemoryStore)
    sem._embedder = None
    with patch.dict("sys.modules", {"modules.intelligence.local_text_encoder": None, "sentence_transformers": None}):
        with pytest.raises(RuntimeError):
            sem._get_embedding("test query")


def test_agent_workflow_lifecycle_states_and_bounded_retry():
    from modules.agent_registry import AgentAssignmentPacket
    from modules.execution.agent_workflow import TaskLifecycleState, run_assignment

    calls = {"n": 0}

    def flaky(pkt):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"success": False, "task_id": pkt.task_id, "status": "FAILED", "error": "transient"}
        return {"success": True, "task_id": pkt.task_id, "status": "SUCCEEDED"}

    pkt = AgentAssignmentPacket("t1", "g1", "Run check", "Check file", dry_run=True)
    res = run_assignment("developer_agent", pkt, flaky, max_retries=1)
    assert calls["n"] == 2
    assert res["success"] is True
    assert res["lifecycle_state"] == TaskLifecycleState.COMPLETED.value
    assert TaskLifecycleState.RETRYING.value in res["state_history"]
    assert TaskLifecycleState.RECOVERING.value in res["state_history"]


def test_orchestrator_per_graph_cancel_does_not_affect_sibling():
    from modules.execution.nova_orchestrator import NovaOrchestrator, TaskGraph

    orch = NovaOrchestrator()
    g1 = TaskGraph(goal="first", task_id="task_one")
    g2 = TaskGraph(goal="second", task_id="task_two")
    orch._register_graph(g1)
    orch._register_graph(g2)

    orch.cancel(task_id="task_one")
    assert orch._is_graph_cancelled(g1) is True
    assert orch._is_graph_cancelled(g2) is False


def test_router_os_regex_and_honest_whatsapp_handling():
    from modules.core.nova_router import NovaRouter, _OS_AGENT_V2_PATTERNS

    assert _OS_AGENT_V2_PATTERNS.search("port 8000 pe kya chal raha hai") is not None
    assert _OS_AGENT_V2_PATTERNS.search("check port 8000") is not None

    router = NovaRouter.__new__(NovaRouter)
    res = router._handle_whatsapp_contact_or_followup("Usko ye message bhejo hello", session_id="s_test")
    assert res is not None
    assert res["result"]["success"] is False
    assert res.get("target") != "Rahul"
