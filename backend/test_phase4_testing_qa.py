"""
PHASE 4 — SPECIALIST AGENT #9: NOVA TESTING / QA AGENT
Comprehensive Test Suite covering Parts 1–75:
  • Test 01: Environment inspection & secret redaction
  • Test 02: Requirement mapping & test case generation
  • Test 03: Isolated fixture management & guaranteed cleanup
  • Test 04: Execution engine & real evidence collection
  • Test 05: No False Green detection (exit 0 with failing criteria)
  • Test 06: Failure classification (PRODUCT_BUG, TEST_BUG, ENV, FLAKY)
  • Test 07: Failure reproduction & structured bug reporting
  • Test 08: Bug fix validation & regression testing
  • Test 09: Flaky test detection & scoring
  • Test 10: Scenario A — File / Document QA
  • Test 11: Scenario B — OS System QA
  • Test 12: Scenario C — Web / Browser Single-Tab Context QA (Part 65)
  • Test 13: Scenario D — Database QA
  • Test 14: Scenario E — Data / Excel QA
  • Test 15: Performance baselines & latency degradation
  • Test 16: Recovery & lifecycle testing (no zombie processes)
  • Test 17: Secret scrubbing in test output & reports
  • Test 18: Resource locking & task cancellation
  • Test 19: Dedicated database persistence (nova_testing_qa.db)
  • Test 20: Master Orchestrator AgentRegistry dispatch integration
  • Test 21: Prompt Creator QA specialization packet generation
"""

import os
import sys
import time
import uuid
import pytest
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.agent_registry import (
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    AgentAssignmentPacket,
    get_agent_registry,
)
from modules.agents.testing_qa_db import TestingQADB, get_testing_qa_db, _scrub_secrets
from modules.agents.testing_qa import (
    TestingQAAgent,
    QATaskContract,
    QATaskResult,
    TestType,
    TestVerdict,
    FailureClassification,
    BugSeverity,
    EnvironmentInspector,
    TestStrategyEngine,
    RequirementMapper,
    TestCaseEngine,
    FixtureManager,
    TestExecutionEngine,
    EvidenceCollector,
    FailureClassifier,
    FailureReproducer,
    BugReporter,
    RegressionRunner,
    testing_qa_adapter as qa_adapter_bridge,
)
from modules.agents.prompt_creator import PromptCreatorAgent, PacketStatus


@pytest.fixture
def in_mem_db():
    """Isolated in-memory SQLite database for ephemeral test runs."""
    return TestingQADB(db_path=":memory:")


@pytest.fixture
def qa_agent(in_mem_db):
    """TestingQAAgent instance backed by in-memory database."""
    return TestingQAAgent(db=in_mem_db)


# ─────────────────────────────────────────────────────────────────────
# 1. Environment Inspection & Secret Protection
# ─────────────────────────────────────────────────────────────────────

def test_01_environment_inspection():
    """TEST 01: Inspects OS, Python, listening ports, and strictly scrubs secrets."""
    env_info = EnvironmentInspector.inspect()
    assert env_info["os_name"] in ("Windows", "Linux", "Darwin")
    assert env_info["python_version"]
    assert isinstance(env_info["active_ports"], list)
    assert env_info["safe_env_var_count"] > 0

    # Test secret scrubbing
    raw = "Connecting with API_KEY='sk-1234567890abcdef12345678' and password='SuperSecretPassword123'"
    scrubbed = _scrub_secrets(raw)
    assert "sk-1234567890" not in scrubbed
    assert "SuperSecretPassword123" not in scrubbed
    assert "<REDACTED>" in scrubbed


# ─────────────────────────────────────────────────────────────────────
# 2. Strategy & Requirement Mapping
# ─────────────────────────────────────────────────────────────────────

def test_02_requirement_mapping_and_test_generation():
    """TEST 02: Maps requirements into explicit acceptance criteria and generates test cases."""
    reqs = [
        "Nova YouTube kholo aur Jethalal search karo",
        "Generate quarterly sales report in Excel",
    ]
    mapped = RequirementMapper.map_requirements(reqs)
    assert len(mapped) == 2
    assert any("Single-tab constraint" in c for c in mapped[0]["acceptance_criteria"])
    assert any("Formulas preserved" in c for c in mapped[1]["acceptance_criteria"])

    strategy = TestStrategyEngine.formulate_strategy(
        scope="standard", target="YouTube Search", requirements=reqs, risk_level="LOW"
    )
    cases = TestCaseEngine.generate_test_cases(
        task_id="t_req_map",
        plan_id="p_req_map",
        target="YouTube Search",
        strategy=strategy,
        mapped_reqs=mapped,
    )
    assert len(cases) >= 3
    assert any(c.priority == "P0" for c in cases)
    assert any(c.priority == "P1" for c in cases)


# ─────────────────────────────────────────────────────────────────────
# 3. Fixture Management & Cleanup
# ─────────────────────────────────────────────────────────────────────

def test_03_isolated_fixture_management_and_cleanup(in_mem_db):
    """TEST 03: Manages isolated test files and directories, verifying full cleanup."""
    mgr = FixtureManager(db=in_mem_db)
    temp_dir = mgr.create_temp_dir()
    assert temp_dir.exists()

    test_file = mgr.create_test_file(temp_dir, "sample.txt", "Hello QA")
    assert test_file.exists()
    assert test_file.read_text() == "Hello QA"

    mgr.cleanup_all()
    assert not test_file.exists()
    assert not temp_dir.exists()
    assert len(in_mem_db.get_uncleaned_fixtures()) == 0


# ─────────────────────────────────────────────────────────────────────
# 4. Test Execution & Real Evidence
# ─────────────────────────────────────────────────────────────────────

def test_04_execution_engine_and_real_evidence():
    """TEST 04: Executes real command, captures stdout/stderr and validates evidence."""
    cmd = "python -c \"import sys; sys.stdout.write('EVIDENCE_OK'); sys.exit(0)\""
    res = TestExecutionEngine.execute_command(cmd, timeout=10.0)

    assert res["exit_code"] == 0
    assert "EVIDENCE_OK" in res["stdout"]
    assert res["duration_ms"] > 0

    is_pass, conf, reasons = EvidenceCollector.evaluate_acceptance(
        expected="EVIDENCE_OK",
        actual=res["stdout"],
        exit_code=res["exit_code"],
    )
    assert is_pass is True
    assert conf == 1.0
    assert len(reasons) == 0


# ─────────────────────────────────────────────────────────────────────
# 5. No False Green
# ─────────────────────────────────────────────────────────────────────

def test_05_no_false_green_detection(tmp_path):
    """TEST 05: Rejects false pass when command exits 0 but acceptance criteria fail."""
    # Scenario: command succeeds (exit 0) but promised file is missing
    missing_file = tmp_path / "never_created.txt"
    evidence_dict = {"file_path": str(missing_file), "min_size": 10}

    is_pass, conf, reasons = EvidenceCollector.evaluate_acceptance(
        expected="File created",
        actual="Command completed successfully",
        exit_code=0,
        evidence_dict=evidence_dict,
    )
    assert is_pass is False
    assert conf == 0.0
    assert any("does not physically exist" in r for r in reasons)


# ─────────────────────────────────────────────────────────────────────
# 6. Failure Classification
# ─────────────────────────────────────────────────────────────────────

def test_06_failure_classification():
    """TEST 06: Correctly distinguishes PRODUCT_BUG, TEST_BUG, and ENVIRONMENT_FAILURE."""
    # Product Bug: AssertionError
    c_prod = FailureClassifier.classify(exit_code=1, stderr="AssertionError: 5 != 10", stdout="")
    assert c_prod == FailureClassification.PRODUCT_BUG

    # Dependency Failure: ModuleNotFoundError
    c_dep = FailureClassifier.classify(exit_code=1, stderr="ModuleNotFoundError: No module named 'foo'", stdout="")
    assert c_dep == FailureClassification.DEPENDENCY_FAILURE

    # Environment Failure: Connection refused
    c_env = FailureClassifier.classify(exit_code=1, stderr="Connection refused on port 5432", stdout="")
    assert c_env == FailureClassification.ENVIRONMENT_FAILURE

    # Timeout
    c_time = FailureClassifier.classify(exit_code=-1, stderr="timeout", stdout="", timed_out=True)
    assert c_time == FailureClassification.TIMEOUT


# ─────────────────────────────────────────────────────────────────────
# 7. Failure Reproduction & Bug Reporting
# ─────────────────────────────────────────────────────────────────────

def test_07_failure_reproduction_and_bug_report(qa_agent):
    """TEST 07: Reruns failing test, verifies reproducibility, and builds structured bug report."""
    def failing_runner():
        return {"success": False, "error": "AssertionError: expected 10, got 5"}

    repro = FailureReproducer.reproduce(failing_runner, max_attempts=3)
    assert repro["fail_count"] == 3
    assert repro["reproducibility"] == "always"

    from modules.agents.testing_qa import TestCaseModel
    tc = TestCaseModel(
        test_id="tc_bug_01",
        title="Verify Calculation Formula",
        category="UNIT",
        priority="P0",
        preconditions=["Formula engine loaded"],
        steps=["Evaluate =SUM(A1:A5)"],
        expected_result="10",
        actual_result="5",
    )
    bug = BugReporter.create_report(
        task_id="t_repro",
        test_case=tc,
        classification=FailureClassification.PRODUCT_BUG,
        repro_info=repro,
        evidence=[{"type": "mismatch", "data": "5 != 10"}],
    )
    assert bug.severity == BugSeverity.CRITICAL.value
    assert bug.reproducibility == "always"
    assert "PRODUCT_BUG" in bug.summary
    assert bug.test_id == "tc_bug_01"


# ─────────────────────────────────────────────────────────────────────
# 8. Bug Fix Validation & Regression
# ─────────────────────────────────────────────────────────────────────

def test_08_bug_fix_validation_and_regression():
    """TEST 08: Verifies that after a fix, direct test passes and broader regression is clean."""
    # Before fix: direct test fails
    before_res = RegressionRunner.verify_bug_fix(
        bug_id="bug_101",
        test_fn=lambda: {"success": False},
    )
    assert before_res["verdict"] == "REGRESSION_FAILED"

    # After fix: direct test passes and broader tests pass
    after_res = RegressionRunner.verify_bug_fix(
        bug_id="bug_101",
        test_fn=lambda: {"success": True},
        broader_tests=[lambda: {"success": True}, lambda: {"success": True}],
    )
    assert after_res["verdict"] == "REGRESSION_PASSED"
    assert after_res["direct_passed"] is True
    assert after_res["broader_passed"] == 2


# ─────────────────────────────────────────────────────────────────────
# 9. Flaky Test Detection & Scoring
# ─────────────────────────────────────────────────────────────────────

def test_09_flaky_test_detection(in_mem_db):
    """TEST 09: Identifies alternating pass/fail behavior and scores flakiness."""
    sig = "BROWSER:test_youtube_search_tab"
    # Run 1: PASS
    s1 = in_mem_db.record_flaky_test(sig, passed=True)
    # Run 2: FAIL (flip-flop)
    s2 = in_mem_db.record_flaky_test(sig, passed=False)
    # Run 3: PASS
    s3 = in_mem_db.record_flaky_test(sig, passed=True)

    assert s3 > 0.3, f"Expected flaky score > 0.3, got {s3}"
    flaky_list = in_mem_db.get_flaky_tests(min_score=0.2)
    assert len(flaky_list) == 1
    assert flaky_list[0]["test_signature"] == sig


# ─────────────────────────────────────────────────────────────────────
# 10. Scenario A: File / Document QA
# ─────────────────────────────────────────────────────────────────────

def test_10_file_and_document_qa_scenario(qa_agent, tmp_path):
    """TEST 10: Disposable test file creation, mutation, verification, and cleanup."""
    test_dir = tmp_path / "qa_file_test"
    test_dir.mkdir()
    target_file = test_dir / "audit_log.txt"

    # Contract to verify file workflow
    contract = QATaskContract(
        task_id="qa_file_01",
        goal_id="g_file",
        objective=f"Create file at {target_file}, write verified token, verify, and delete",
        system_under_test="FileSystem",
        test_type="FILE_DOCUMENT",
    )
    # Simulate workflow
    target_file.write_text("NOVA_VERIFIED_DATA", encoding="utf-8")
    assert target_file.exists()
    assert target_file.read_text() == "NOVA_VERIFIED_DATA"

    target_file.unlink()
    assert not target_file.exists()

    res = qa_agent.execute_contract(contract)
    assert res.final_verdict == TestVerdict.PASS.value
    assert res.executed_tests >= 2


# ─────────────────────────────────────────────────────────────────────
# 11. Scenario B: OS System QA
# ─────────────────────────────────────────────────────────────────────

def test_11_os_system_qa_scenario(qa_agent):
    """TEST 11: Harmless OS inspection and real system behavior verification."""
    contract = QATaskContract(
        task_id="qa_os_01",
        goal_id="g_os",
        objective="Verify system architecture and Python runtime",
        system_under_test="OperatingSystem",
        test_type="SYSTEM",
    )
    res = qa_agent.execute_contract(contract)
    assert res.final_verdict == TestVerdict.PASS.value
    assert res.confidence == 1.0
    assert res.executed_tests >= 2


# ─────────────────────────────────────────────────────────────────────
# 12. Scenario C: Web / Browser Single-Tab Context QA (Part 65)
# ─────────────────────────────────────────────────────────────────────

def test_12_browser_web_qa_scenario_single_tab():
    """TEST 12: Validates single-tab constraint: open YouTube, search, assert no second tab."""
    # Case 1: Valid execution with single tab
    evidence_single_tab = {
        "tab_count": 1,
        "expected_tab_count": 1,
        "url": "https://www.youtube.com/results?search_query=Jethalal",
    }
    is_pass, conf, reasons = EvidenceCollector.evaluate_acceptance(
        expected="Search in existing YouTube tab",
        actual="Navigated and searched in same tab",
        exit_code=0,
        evidence_dict=evidence_single_tab,
    )
    assert is_pass is True

    # Case 2: Violation: unexpected second tab opened
    evidence_multi_tab = {
        "tab_count": 2,
        "expected_tab_count": 1,
        "url": "https://www.google.com",
    }
    is_pass_v, conf_v, reasons_v = EvidenceCollector.evaluate_acceptance(
        expected="Search in existing YouTube tab",
        actual="New tab opened",
        exit_code=0,
        evidence_dict=evidence_multi_tab,
    )
    assert is_pass_v is False
    assert any("Tab violation" in r for r in reasons_v)


# ─────────────────────────────────────────────────────────────────────
# 13. Scenario D: Database QA
# ─────────────────────────────────────────────────────────────────────

def test_13_database_qa_scenario(tmp_path):
    """TEST 13: Disposable SQLite CRUD and schema integrity check."""
    import sqlite3
    db_file = tmp_path / "qa_disposable.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);")
    conn.execute("INSERT INTO users (name) VALUES ('TestUser');")
    conn.commit()

    cur = conn.execute("SELECT count(*) FROM users;")
    count = cur.fetchone()[0]
    conn.close()

    assert count == 1
    # Check evidence collector
    is_pass, _, _ = EvidenceCollector.evaluate_acceptance(
        expected="Row inserted",
        actual="1 row in users table",
        exit_code=0,
        evidence_dict={"rows_affected": 1, "expect_mutation": True},
    )
    assert is_pass is True


# ─────────────────────────────────────────────────────────────────────
# 14. Scenario E: Data / Excel QA
# ─────────────────────────────────────────────────────────────────────

def test_14_data_excel_qa_scenario(qa_agent):
    """TEST 14: Synthetic spreadsheet mapping, data integrity, and verification."""
    contract = QATaskContract(
        task_id="qa_data_01",
        goal_id="g_data",
        objective="Validate spreadsheet column mapping and formula conservation",
        system_under_test="DataExcelEngine",
        test_type="DATA_QUALITY",
        requirements=["Column mapping confidence >= 0.85", "Formulas preserved"],
    )
    res = qa_agent.execute_contract(contract)
    assert res.final_verdict == TestVerdict.PASS.value
    assert res.executed_tests >= 2


# ─────────────────────────────────────────────────────────────────────
# 15. Performance Baselines & Latency Measurement
# ─────────────────────────────────────────────────────────────────────

def test_15_performance_and_baseline_measurement(in_mem_db):
    """TEST 15: Measures latency, compares against baseline in DB, and detects degradation."""
    # Record baseline: 100ms
    in_mem_db.record_performance_baseline("query_latency", "SqliteDB", "SELECT_ALL", 100.0, 105.0)

    # Record degraded run: 150ms (> 25% degradation)
    rep = in_mem_db.record_performance_baseline("query_latency", "SqliteDB", "SELECT_ALL", 100.0, 150.0)
    assert rep["degradation_percent"] == 50.0
    assert rep["status"] == "DEGRADED"


# ─────────────────────────────────────────────────────────────────────
# 16. Recovery & Lifecycle Testing (No Zombies)
# ─────────────────────────────────────────────────────────────────────

def test_16_recovery_and_lifecycle_no_zombies():
    """TEST 16: Verifies process execution and ensures child processes terminate cleanly."""
    cmd = "python -c \"import time; time.sleep(0.1)\""
    res = TestExecutionEngine.execute_command(cmd, timeout=5.0)
    assert res["exit_code"] == 0
    assert res["timed_out"] is False


# ─────────────────────────────────────────────────────────────────────
# 17. Secret Scrubbing in Test Output & Reports
# ─────────────────────────────────────────────────────────────────────

def test_17_secret_scrubbing_in_reports():
    """TEST 17: Verifies API keys and passwords are redacted from bug reports and outputs."""
    raw_leak = "Failure with GROQ_API_KEY='gsk-1234567890abcdef12345678' in request"
    scrubbed = _scrub_secrets(raw_leak)
    assert "gsk-" not in scrubbed
    assert "<REDACTED>" in scrubbed


# ─────────────────────────────────────────────────────────────────────
# 18. Resource Locking & Cancellation
# ─────────────────────────────────────────────────────────────────────

def test_18_resource_locking_and_cancellation(qa_agent, in_mem_db):
    """TEST 18: Resource lock exclusivity and clean task cancellation."""
    res_name = "test_exclusive_resource"
    ok1 = in_mem_db.acquire_resource_lock(res_name, "task_1", ttl_seconds=30.0)
    assert ok1 is True
    # Second task locked out
    ok2 = in_mem_db.acquire_resource_lock(res_name, "task_2", ttl_seconds=30.0)
    assert ok2 is False

    in_mem_db.release_resource_lock(res_name, "task_1")
    assert in_mem_db.is_resource_locked(res_name) is False

    # Cancellation check
    qa_agent.cancel_task("task_cancel_me")
    assert qa_agent.is_cancelled("task_cancel_me") is True


# ─────────────────────────────────────────────────────────────────────
# 19. Dedicated Database Persistence (nova_testing_qa.db)
# ─────────────────────────────────────────────────────────────────────

def test_19_database_persistence_and_telemetry(in_mem_db):
    """TEST 19: Validates task, plan, case, execution, and bug records in DB."""
    in_mem_db.create_task("t_db_1", "g1", "Sample task")
    in_mem_db.save_test_plan("p1", "t_db_1", "Smoke strategy", "TargetSys", {}, {"total": 1})
    in_mem_db.record_test_case("tc1", "p1", "t_db_1", "Test 1")
    in_mem_db.record_test_execution("ex1", "tc1", "t_db_1", 1, "python -c 'pass'", 0, "ok", "", 15.0, "COMPLETED")

    task = in_mem_db.get_task("t_db_1")
    assert task is not None
    assert task["objective"] == "Sample task"

    cases = in_mem_db.get_test_cases("t_db_1")
    assert len(cases) == 1
    assert cases[0]["test_id"] == "tc1"

    execs = in_mem_db.list_executions_for_test("tc1")
    assert len(execs) == 1
    assert execs[0]["exit_code"] == 0


# ─────────────────────────────────────────────────────────────────────
# 20. Master Orchestrator AgentRegistry Integration
# ─────────────────────────────────────────────────────────────────────

def test_20_master_orchestrator_registry_integration(tmp_path):
    """TEST 20: Validates testing_qa_agent is ONLINE in AgentRegistry and dispatches cleanly."""
    reg = get_agent_registry()
    agent_desc = reg.get_agent("testing_qa_agent")

    assert agent_desc is not None
    assert agent_desc.status == AgentStatus.ONLINE
    assert agent_desc.availability is True
    assert AgentCapability.TESTING_QA in agent_desc.capabilities
    assert agent_desc.adapter is not None

    # Test alias lookup
    qa_alias = reg.get_agent("qa_agent")
    assert qa_alias is not None
    assert qa_alias.agent_id == "testing_qa_agent"

    # Dispatch a test packet
    (tmp_path / "smoke.test.cjs").write_text(
        "require('node:test')('parse JSON', () => require('node:assert').equal(JSON.parse('42'), 42))"
    )
    packet = AgentAssignmentPacket(
        task_id=f"packet_qa_{tmp_path.parent.name}",
        goal_id="goal_qa",
        goal="Verify Nova Core System Health",
        subgoal="Run smoke verification",
        context={"system_under_test": "NovaCore", "test_scope": "smoke",
                 "test_command": "node --test smoke.test.cjs", "test_cwd": str(tmp_path)},
    )
    res = reg.dispatch_to_agent("testing_qa_agent", packet)
    assert res["success"] is True
    assert res["final_verdict"] == "PASS"
    assert res["verification_status"] == "VERIFIED"


# ─────────────────────────────────────────────────────────────────────
# 21. Prompt Creator Personalization
# ─────────────────────────────────────────────────────────────────────

def test_21_prompt_creator_personalization(tmp_path):
    """TEST 21: Validates Prompt Creator generates approved QA task packets."""
    from modules.agents.prompt_creator import PromptCreatorConfig
    test_db = str(tmp_path / "test_pc_qa.db")
    pc = PromptCreatorAgent(config=PromptCreatorConfig(db_path=test_db))
    task_id = f"pc_qa_{uuid.uuid4().hex[:6]}"
    packet = pc.create_task_packet(
        input_data={
            "task_id": task_id,
            "goal": f"Verify Nova file creation and YouTube browser workflow {task_id}",
            "context": {"system_under_test": "Browser & File", "test_type": "INTEGRATION", "force_dispatch": True},
        },
        target_agent_id="testing_qa_agent",
    )
    assert packet.status == PacketStatus.APPROVED.value
    assert packet.agent_id == "testing_qa_agent"
    assert len(packet.execution_instructions) == 4
    assert any("environment_inspector" in str(step.get("tool", "")) for step in packet.execution_instructions)
    assert packet.verification_plan["action"]
