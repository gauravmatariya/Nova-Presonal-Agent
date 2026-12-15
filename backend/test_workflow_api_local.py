"""Local ASGI smoke test. No server, microphone, provider calls or desktop changes."""
import json
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient


def test_master_executes_exactly_one_folder_and_verifies_it(tmp_path):
    import main
    from modules.nova_master_planner import NovaMasterPlanner
    from modules.nova_orchestrator import NovaOrchestrator
    from modules.nova_resume import TaskStore
    from modules.agents.task_verification import TaskVerificationAgent
    from modules.agents.task_verification_db import TaskVerificationDB

    client = TestClient(main.app)
    planner, worker = NovaMasterPlanner(), NovaOrchestrator()
    worker._dispatcher._get_engine = Mock()
    target = tmp_path / "Test Folder"
    verifier = TaskVerificationAgent(TaskVerificationDB(str(tmp_path / "verification.db")))
    try:
        with patch("modules.nova_master_planner.get_master_planner", return_value=planner), \
             patch("modules.nova_orchestrator.get_orchestrator", return_value=worker), \
             patch("modules.nova_workspace_agent.resolve_path", return_value=target) as resolve, \
             patch("modules.agents.task_verification.get_task_verification_agent", return_value=verifier), \
             patch("modules.nova_resume.get_resume_manager") as resume, \
             patch("modules.nova_context_assembler.get_context_assembler") as context, \
             patch("modules.nova_conversation_engine.get_conversation_engine") as conversation, \
             patch("modules.screen_awareness.get_screen_awareness_engine"), \
             patch("modules.nova_project_memory.get_project_memory_store"), \
             patch("modules.nova_task_scheduler.get_task_scheduler"), \
             patch("modules.nova_context_engine.get_target_memory"), \
             patch("modules.memory.get_memory_manager"), \
             patch.object(planner, "_update_session_context"):
            conversation.return_value.understand.side_effect = ValueError("offline")
            conversation.return_value.recall_project_context.return_value = None
            context.return_value.quality_gate.evaluate.return_value = (1.0, True, "")
            resume.return_value.task_store = TaskStore(tmp_path / "tasks.db", tmp_path / "tasks.json")
            response = client.post("/api/master/goal", json={
                "goal": 'Create one folder named "Test Folder"', "execute": True,
                "session_id": "local-folder", "constraints": ["No other files"]})
            result = response.json()
            assert response.status_code == 200 and result["success"], result.get("message")
            assert result["status"] == "COMPLETED" and result["final_verification"]["passed"]
            assert target.is_dir() and not list(target.iterdir())
            resolve.assert_any_call("Desktop/Test Folder")
            status = client.get("/api/master/goal/" + result["goal_id"] + "/status").json()
            assert status["found"] and status["success"] == 2
    finally:
        client.close()


def test_master_dry_plan_and_live_stream(tmp_path):
    import main
    from modules.nova_multitask_engine import NovaMultitaskEngine
    from modules.nova_orchestrator import NovaOrchestrator
    from modules.nova_master_planner import NovaMasterPlanner

    client = TestClient(main.app)
    engine = NovaMultitaskEngine()
    planner = NovaMasterPlanner()
    worker = NovaOrchestrator()
    try:
        with patch("modules.nova_master_planner.get_master_planner", return_value=planner), \
             patch("modules.nova_orchestrator.get_orchestrator", return_value=worker), \
             patch("modules.nova_multitask_engine.get_multitask_engine", return_value=engine), \
             patch("modules.nova_goal_planner._call_groq", side_effect=AssertionError("unexpected provider")), \
             patch("main.get_memory"), patch("main._record_memory_and_turn"):
            resp = client.post("/api/master/goal", json={
                "goal": "Build a coffee website named NovaPlanCheck in one folder. Browser mat kholo.",
                "execute": False, "session_id": "api-plan-local"})
            assert resp.status_code == 200, resp.status_code
            plan = resp.json()
            assert plan["success"] and plan["node_count"] == 4, plan.get("status")
            assert [n["tool"] for n in plan["plan"]["nodes"].values()] == [
                "create_directory", "develop_project", "qa_project", "verify_path"]
            assert client.get("/api/master/goal/" + plan["goal_id"] + "/status").json()["pending"] == 4
            assert client.get("/api/master/goal/unknown/status").json()["found"] is False
            health = client.get("/api/master/agents").json()
            assert set(health["workflow"]["nodes"]) >= {"prepare", "execute", "verify"}
            assert len(health["agents"]) >= 17
            stream = client.post("/api/chat/stream", json={
                "message": "Battery status aur WiFi status batao", "session_id": "api-local",
                "interaction_id": "api-local"})
            events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
            assert events[-1]["success"] is True, [e.get("type") for e in events]
            assert len(events[-1]["goals"]) == 2
            assert all(g["state"] == "COMPLETED" for g in events[-1]["goals"])
    finally:
        engine._thread_pool.shutdown()
        client.close()
