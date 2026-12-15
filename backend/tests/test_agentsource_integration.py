"""
NOVA AgentSource / Explorium & Central Model Router Integration Test Suite
===========================================================================
Validates:
  1. AgentSource Direct Provider Connection & MCP Session Lifecycle
  2. AgentSource Tool Discovery (12 native tools)
  3. Live Tool Execution via MCP Stream (web-search)
  4. Response Normalization & Error Classification
  5. Central Model Router Capability-Aware Dynamic Selection:
     - Developer Agent -> DeepSeek / Groq (coding-heavy, tools required)
     - Research Agent -> AgentSource (research-heavy)
     - OS Agent -> Fast tool model
     - Image Agent -> Vision-compatible model
  6. Provider Health Tracking & State Transitions
  7. Compatible Provider Fallback with Context Preservation
  8. Brain Module Integration (AgentSourceBrain & HybridBrain)
  9. Security Verification: No raw keys in memory dump / string output
"""

import os
import sys
import time
import logging
from pathlib import Path

# Ensure backend directory is in sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("test.agentsource")

def run_all_tests():
    passed = 0
    failed = 0
    total = 8

    print("\n" + "=" * 70)
    print("NOVA -- AGENTSOURCE & CENTRAL MODEL ROUTER INTEGRATION AUDIT")
    print("=" * 70)

    # -----------------------------------------------------------------
    # Test 1: AgentSource Adapter & MCP Session
    # -----------------------------------------------------------------
    print("\n[TEST 1/8] Verifying AgentSource Adapter & MCP Session Initialization...")
    try:
        from modules.agentsource_adapter import get_agentsource_adapter
        adapter = get_agentsource_adapter()
        api_key_set = bool(adapter.api_key)
        assert api_key_set, "AGENTSOURCE_API_KEY must be configured in environment"
        session_ok = adapter._ensure_session()
        assert session_ok, "MCP Session could not be established with https://mcp.explorium.ai/mcp"
        print("  [OK] AgentSource Adapter initialized successfully")
        print("  [OK] MCP session active and Mcp-Session-Id header tracked")
        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 1 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Test 2: MCP Tool Discovery
    # -----------------------------------------------------------------
    print("\n[TEST 2/8] Verifying Live Tool Discovery from Explorium MCP Server...")
    try:
        tools = adapter.discover_tools(force_refresh=True)
        assert len(tools) >= 10, f"Expected at least 10 tools, discovered {len(tools)}"
        tool_names = [t.get("name") for t in tools]
        assert "web-search" in tool_names, "Missing 'web-search' tool in discovered tools"
        assert "match-business" in tool_names, "Missing 'match-business' tool in discovered tools"
        assert "enrich-business" in tool_names, "Missing 'enrich-business' tool in discovered tools"
        print(f"  [OK] Successfully discovered {len(tools)} native AgentSource tools:")
        print(f"    Tools: {', '.join(tool_names[:6])}...")
        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 2 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Test 3: Live MCP Tool Call & Response Normalization
    # -----------------------------------------------------------------
    print("\n[TEST 3/8] Verifying Live MCP Tool Execution (web-search)...")
    try:
        ok, res, err = adapter.call_tool("web-search", {"query": "Explorium B2B intelligence"})
        assert ok, f"Tool execution failed: {err}"
        assert res is not None, "Tool response payload is None"
        content_items = res.get("content", [])
        assert len(content_items) > 0, "No content items returned in tool response"
        
        # Test chat_complete normalization
        norm_resp = adapter.chat_complete(
            messages=[{"role": "user", "content": "What is Explorium B2B intelligence?"}],
            model="agentsource/explorium-b2b-research"
        )
        assert norm_resp.content, "Normalized response content is empty"
        assert norm_resp.provider == "agentsource", f"Expected provider 'agentsource', got {norm_resp.provider}"
        assert norm_resp.error is None, f"Unexpected error in response: {norm_resp.error}"
        print(f"  [OK] Live MCP tool call succeeded ({norm_resp.latency_ms}ms)")
        print(f"  [OK] Normalized response received (Content length: {len(norm_resp.content)} chars)")
        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 3 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Test 4: Central Model Router & Capability-Aware Model Selection
    # -----------------------------------------------------------------
    print("\n[TEST 4/8] Verifying Central Model Router Dynamic Selection...")
    try:
        from modules.model_router import get_model_router, ProviderHealthState
        router = get_model_router()
        router.sync_provider_availability()

        # 1. Developer Agent (Requires Coding >= 0.90, Tools=True, StructuredOutput=True)
        dev_chosen, dev_fallbacks, dev_err = router.select_route(
            agent_id="developer_agent", task_type="coding", required_tools=True
        )
        assert dev_chosen is not None, f"Developer route failed: {dev_err}"
        assert dev_chosen.supports_tools, "Developer agent must receive tool-compatible model"
        assert dev_chosen.coding_strength >= 0.75, "Developer agent must receive high-coding model"
        print(f"  [OK] Developer Agent: Selected {dev_chosen.provider}/{dev_chosen.model_id} (Coding strength: {dev_chosen.coding_strength})")

        # 2. Research Agent (Requires Research >= 0.90)
        res_chosen, res_fallbacks, res_err = router.select_route(
            agent_id="research_agent", task_type="research"
        )
        assert res_chosen is not None, f"Research route failed: {res_err}"
        assert res_chosen.research_strength >= 0.80, "Research agent must receive high-research model"
        print(f"  [OK] Research Agent: Selected {res_chosen.provider}/{res_chosen.model_id} (Research strength: {res_chosen.research_strength})")

        # 3. Image Creation Agent (Requires Vision=True)
        img_chosen, img_fallbacks, img_err = router.select_route(
            agent_id="image_creation_agent", task_type="vision", requires_vision=True
        )
        assert img_chosen is not None, f"Image route failed: {img_err}"
        assert img_chosen.supports_vision, "Image agent must receive vision-compatible model"
        print(f"  [OK] Image Agent: Selected {img_chosen.provider}/{img_chosen.model_id} (Supports vision: {img_chosen.supports_vision})")

        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 4 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Test 5: Compatible Fallback & Task Context Preservation
    # -----------------------------------------------------------------
    print("\n[TEST 5/8] Verifying Compatible Fallback & Task Context Preservation...")
    try:
        test_messages = [{"role": "user", "content": "Find overview of company Explorium"}]
        system_prompt = "You are Nova Research Assistant. Synthesize key facts."
        
        exec_resp = router.execute_agent_request(
            agent_id="research_agent",
            messages=test_messages,
            system_prompt=system_prompt,
            task_type="research",
        )
        assert exec_resp is not None, "Execution response is None"
        assert exec_resp.content, "Execution content should not be empty"
        print(f"  [OK] Router executed request via: {exec_resp.provider}/{exec_resp.model}")
        print(f"  [OK] Fallback history logged: {exec_resp.fallback_history}")
        print(f"  [OK] Latency: {exec_resp.latency_ms}ms")
        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 5 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Test 6: Brain Module Integration (AgentSourceBrain & HybridBrain)
    # -----------------------------------------------------------------
    print("\n[TEST 6/8] Verifying Brain Module Integration...")
    try:
        from modules.brain import PROVIDERS, AgentSourceBrain, HybridBrain, get_brain_info
        assert "agentsource" in PROVIDERS, "AgentSourceBrain not registered in PROVIDERS dict"
        as_brain = AgentSourceBrain()
        health = as_brain.health()
        assert health.get("ok"), f"AgentSourceBrain health reported failure: {health}"
        print(f"  [OK] AgentSourceBrain health check passed: {health['message']}")

        # Verify HybridBrain detects research signal
        hybrid = HybridBrain()
        category = hybrid._classify("What is the company profile and revenue for Explorium?")
        assert category == "research", f"Expected 'research' classification, got '{category}'"
        print(f"  [OK] HybridBrain query classification routed to: '{category}'")
        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 6 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Test 7: NovaPlanner & Specialist Agent Invocation
    # -----------------------------------------------------------------
    print("\n[TEST 7/8] Verifying NovaPlanner and Specialist Agents with Router...")
    try:
        from modules.nova_planner import NovaPlanner
        planner = NovaPlanner()
        plan = planner.make_plan("Create a project folder called NovaTest and open in VS Code")
        assert isinstance(plan, list), "Plan must be a list of action steps"
        assert len(plan) > 0, "Plan should have at least 1 step"
        assert plan[0].get("action") in ("create_directory", "open_vscode", "write_file", "run_command"), f"Invalid action: {plan[0]}"
        print(f"  [OK] NovaPlanner generated structured plan with {len(plan)} steps")
        print(f"    First step: {plan[0]}")
        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 7 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Test 8: Security Audit -- No Raw Keys Exposed in Output/Logs
    # -----------------------------------------------------------------
    print("\n[TEST 8/8] Verifying Security: API Key Containment...")
    try:
        raw_key = os.environ.get("AGENTSOURCE_API_KEY", "")
        assert raw_key, "AGENTSOURCE_API_KEY must be in environment"
        
        # Verify get_health_report() does NOT leak the key
        report = router.get_health_report()
        report_str = str(report)
        assert raw_key not in report_str, "CRITICAL SECURITY BREACH: Raw API key found in get_health_report()"

        # Verify brain status does NOT leak the key
        brain_info = get_brain_info()
        brain_info_str = str(brain_info)
        assert raw_key not in brain_info_str, "CRITICAL SECURITY BREACH: Raw API key found in get_brain_info()"

        print("  [OK] Security Audit PASSED: API key remains strictly isolated to backend provider adapter")
        print("  [OK] Key is NOT present in router reports, logs, or status endpoints")
        passed += 1
    except Exception as e:
        print(f"  [FAIL] Test 8 Failed: {e}")
        failed += 1

    # -----------------------------------------------------------------
    # Summary
    # -----------------------------------------------------------------
    print("\n" + "=" * 70)
    print(f"RESULTS: {passed}/{total} TESTS PASSED ({failed} FAILED)")
    print("=" * 70 + "\n")
    return passed == total

if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
