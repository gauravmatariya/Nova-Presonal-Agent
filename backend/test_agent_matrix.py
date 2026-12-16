"""
Agent Matrix Test Runner — Final Authoritative Run.
Tests all 16 production specialist agents for:
- Registration in AgentRegistry
- Routability
- Tools initialization
- Adapter execution with real or safe packet
- Result structure and verification
"""

import sys
import os
import time
import uuid
from pathlib import Path

# Fix stdout encoding for Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

backend_dir = Path(__file__).parent
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(backend_dir / ".env", override=True)

from modules.agent_registry import AgentRegistry, AgentAssignmentPacket, AgentStatus
import tempfile
import shutil

registry = AgentRegistry.get_instance()
_audit_tmp = Path(tempfile.mkdtemp(prefix="nova_agent_audit_"))
(_audit_tmp / "repo").mkdir(parents=True, exist_ok=True)
(_audit_tmp / "repo" / "index.html").write_text("<title>Audit</title><meta name='viewport' content='width=device-width'><h1>Ok</h1>", encoding="utf-8")
(_audit_tmp / "repo" / "test_ok.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")

agents_to_test = [
    ("os_system_agent", "Test OS diagnostics and system info", {"command": "Write-Output ok"}),
    ("os_agent", "Alias OS diagnostics check", {"command": "Write-Output ok"}),
    ("research_agent", "Research quick facts about Python", {"query": "Python programming language overview"}),
    ("prompt_creator_agent", f"Create task packet for web browsing {uuid.uuid4().hex[:6]}", {"target_agent": "web_browsing_agent"}),
    ("file_document_agent", "Safe path resolution and format detection", {"path": str(backend_dir / "main.py")}),
    ("web_browsing_agent", "Check browser status and navigation capabilities", {"url": "https://www.google.com", "action": "status"}),
    ("developer_agent", "Inspect project architecture and repo state", {"task_type": "review", "workspace": str(_audit_tmp / "repo")}),
    ("database_agent", "Inspect local SQLite database schema", {"db_path": str(backend_dir / "nova_os_agent.db")}),
    ("data_excel_agent", "Profile tabular data and structure", {"file_paths": [str(backend_dir / "nova_tasks.json")], "operation": "PROFILE"}),
    ("testing_qa_agent", "Execute real fixture test suite", {"system_under_test": str(_audit_tmp / "repo"), "test_cwd": str(_audit_tmp / "repo"), "test_command": f'"{sys.executable}" -m pytest -q'}),
    ("devops_deployment_agent", "Deploy build check", {"artifact_path": str(backend_dir / "nova_tasks.json"), "environment": "LOCAL", "target": "local_host"}),
    ("communications_agent", "Prepare email communication draft", {"channel": "EMAIL", "recipient": "audit@example.com", "subject": "Nova Audit", "body": "Status check"}),
    ("image_agent", "Check visual generation capabilities", {"action": "capability_check"}),
    ("video_media_agent", "Check video media pipeline and tools", {"action": "pipeline_check"}),
    ("finance_agent", "Calculate profit margin for revenue 100 and cost 60", {"action": "ratio_check", "metrics": {"revenue": 100, "cost": 60}}),
    ("security_agent", "Security evaluation of safe task packet", {"action": "evaluate_task"}),
    ("task_verification_agent", "Verify main.py exists on disk", {"tool": "create_file", "path": "main.py"}),
]

matrix = {}

print("=== RUNNING COMPLETE AGENT HEALTH MATRIX AUDIT ===")

for agent_id, goal, context in agents_to_test:
    desc = registry.get_agent(agent_id)
    if not desc:
        matrix[agent_id] = {
            "registered": False,
            "status": "UNREGISTERED",
            "error": "Not found in registry"
        }
        continue
    
    t0 = time.time()
    packet = AgentAssignmentPacket(
        task_id=f"audit_{agent_id}_{int(time.time())}",
        goal_id="audit_goal_001",
        goal=goal,
        subgoal=goal,
        context=context,
        dry_run=True,
        timeout=15.0
    )
    
    execution_success = False
    result_data = None
    err = None
    
    if desc.adapter:
        try:
            result_data = desc.adapter(packet)
            res_status = str(result_data.get("status", "")).upper()
            res_success = result_data.get("success")
            execution_success = bool(
                res_success is True or 
                res_status in ("SUCCESS", "SUCCEEDED", "PASS", "COMPLETED", "VERIFIED_SUCCESS") or
                result_data.get("final_verdict") == "PASS"
            )
        except Exception as e:
            err = str(e)
            execution_success = False
    else:
        err = "No adapter configured"
        
    dur = round((time.time() - t0) * 1000)
    
    tools_count = len(desc.tools)
    status_str = "READY" if execution_success else "DEGRADED" if (desc.status == AgentStatus.ONLINE and not err) else "FAILED"
    
    matrix[agent_id] = {
        "registered": True,
        "name": desc.name,
        "status": status_str,
        "tools_count": tools_count,
        "latency_ms": dur,
        "execution_success": execution_success,
        "error": err or (result_data.get("error") if isinstance(result_data, dict) else None)
    }
    print(f"[{agent_id:24}] -> {status_str:8} | Tools: {tools_count:2} | Executed: {str(execution_success):5} ({dur:5}ms)")

print("\n=== FINAL AGENT MATRIX SUMMARY ===")
all_ready = True
for aid, m in matrix.items():
    print(f"{aid:26} | Status: {m['status']:8} | Tools: {m.get('tools_count',0):2} | Latency: {m.get('latency_ms',0):5}ms | Error: {m.get('error')}")
    if m['status'] != "READY":
        all_ready = False

print(f"\nOVERALL AGENT READINESS: {'ALL 17 AGENTS OPERATIONAL AND READY' if all_ready else 'PARTIAL'}")
shutil.rmtree(_audit_tmp, ignore_errors=True)
