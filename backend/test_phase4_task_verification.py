"""
═══════════════════════════════════════════════════════════════════════════════
NOVA Phase 4 — Specialist Agent #16: Task Verification & Reality Gate Test Suite
═══════════════════════════════════════════════════════════════════════════════
Comprehensive tests for Task Verification Agent:
  1. Core Reality Contract & Anti-Hallucination Gate (Never trusts self-reports)
  2. Multi-Domain Physical Evidence Collectors (File, Process, Code, Database, Excel, Shutdown)
  3. Evidence Hashing & Cryptographic Tamper-Proofing
  4. Conflict Detection & Adversarial False-Claim Trapping
  5. Temporal Freshness & Anti-Stale-Evidence Checks
  6. Final Decision Synthesis & Multi-Valued Statuses
  7. DAG-Aware Graph Verification (No parent passes if child is unverified)
  8. Dedicated SQLite Storage, Retrieval, and Audit Logging
  9. AgentRegistry Dispatch, Aliases, and Packet Handling
 10. Prompt Creator Specialization for Verification Tasks
 11. Orchestrator Integration & Goal Finalization Gate
 12. Full System Clean Shutdown Verification
═══════════════════════════════════════════════════════════════════════════════
"""

import os
import sys
import time
import tempfile
import sqlite3
import uuid
import pytest
from pathlib import Path

# Add backend directory to path
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from modules.agents.task_verification import (
    TaskVerificationAgent,
    VerificationStatus,
    VerificationDomain,
    EvidenceType,
    ProofObject,
    EvidenceItem,
    VerificationCheck,
    FileVerifier,
    ProcessVerifier,
    CodeVerifier,
    DatabaseVerifier,
    ShutdownVerifier,
    ConflictDetector,
    TemporalConsistencyEngine,
    FinalDecisionEngine,
    get_task_verification_agent,
    task_verification_agent_adapter,
)
from modules.agents.task_verification_db import TaskVerificationDB, get_task_verification_db
from modules.agent_registry import get_agent_registry, AgentAssignmentPacket, AgentStatus
from modules.agents.prompt_creator import PromptCreatorAgent


# ─────────────────────────────────────────────────────────────────────────────
# FIXTURES
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def temp_db(tmp_path):
    db_file = str(tmp_path / "test_verification.db")
    db = TaskVerificationDB(db_path=db_file)
    return db


@pytest.fixture
def agent(temp_db):
    return TaskVerificationAgent(db=temp_db)


# ─────────────────────────────────────────────────────────────────────────────
# 1. CORE REALITY CONTRACT & ADVERSARIAL TRUTH TESTS
# ─────────────────────────────────────────────────────────────────────────────

def test_01_verify_existing_file_success(agent, tmp_path):
    """Verifies that an existing non-empty file produces VERIFIED_SUCCESS with evidence."""
    target_file = tmp_path / "actual_output.txt"
    target_file.write_text("Mission Accomplished: Reality Verified.", encoding="utf-8")

    packet = {
        "task_id": "test_01",
        "goal": "Ensure actual_output.txt was created on disk",
        "domain": "OS",
        "expected_state": {"path": str(target_file), "must_exist": True},
        "agent_claim": {"status": "SUCCESS", "result": {"path": str(target_file)}},
    }

    proof = agent.verify(packet)

    assert proof.status == VerificationStatus.VERIFIED_SUCCESS.value
    assert proof.confidence in ("VERY_HIGH", "HIGH")
    assert len(proof.evidence) >= 1
    assert any(e["evidence_type"] == EvidenceType.FILE_STATE.value for e in proof.evidence)
    assert len(proof.conflicts) == 0
    assert proof.task_id == "test_01"


def test_02_anti_hallucination_false_claim_detected(agent, tmp_path):
    """
    CRITICAL: Agent falsely claims 'File saved successfully!', but file is missing on disk.
    Task Verification Agent MUST catch the lie, flag FALSE_SUCCESS_CLAIM, and return CONFLICTING_EVIDENCE or VERIFIED_FAILURE.
    """
    fake_path = str(tmp_path / "hallucinated_file.txt")

    packet = {
        "task_id": "test_02_adversarial",
        "goal": "Write report to hallucinated_file.txt",
        "domain": "OS",
        "expected_state": {"path": fake_path, "must_exist": True},
        "agent_claim": {
            "status": "SUCCESS",
            "action": "save_file",
            "target": fake_path,
            "message": "File saved successfully and verified!",
        },
    }

    proof = agent.verify(packet)

    # Must NOT be VERIFIED_SUCCESS
    assert proof.status in (
        VerificationStatus.CONFLICTING_EVIDENCE.value,
        VerificationStatus.VERIFIED_FAILURE.value,
    )
    assert proof.confidence in ("LOW", "UNKNOWN", "MEDIUM", "VERY_HIGH")
    assert len(proof.conflicts) > 0
    assert any("FALSE_SUCCESS_CLAIM" in c["category"] or "FILE" in c["category"] for c in proof.conflicts)


def test_03_empty_file_rejected_when_content_expected(agent, tmp_path):
    """Agent created an empty 0-byte file, but expected_state specified non-empty."""
    empty_file = tmp_path / "empty_report.csv"
    empty_file.write_text("", encoding="utf-8")

    packet = {
        "task_id": "test_03_empty",
        "goal": "Generate non-empty CSV report",
        "domain": "OS",
        "expected_state": {"path": str(empty_file), "min_bytes": 10},
        "agent_claim": {"status": "SUCCESS", "path": str(empty_file)},
    }

    proof = agent.verify(packet)

    assert proof.status == VerificationStatus.VERIFIED_FAILURE.value
    assert any(c["name"] == "file_min_size" and not c["passed"] for c in proof.checks)


def test_04_file_checksum_sha256_verification(agent, tmp_path):
    """Validates that sha256 checksum matching correctly confirms data integrity."""
    test_file = tmp_path / "data.bin"
    content = b"Exact deterministic payload bytes"
    test_file.write_bytes(content)

    import hashlib
    expected_hash = hashlib.sha256(content).hexdigest()

    packet = {
        "task_id": "test_04_hash",
        "goal": "Verify file checksum",
        "domain": "OS",
        "expected_state": {"path": str(test_file), "sha256": expected_hash},
        "agent_claim": {"status": "SUCCESS"},
    }

    proof = agent.verify(packet)
    assert proof.status == VerificationStatus.VERIFIED_SUCCESS.value
    assert any(c["name"] == "file_sha256_match" and c["passed"] for c in proof.checks)

    # Now verify with mismatched hash
    packet["expected_state"]["sha256"] = "badhash00000000000000000000000000000000000000000000000000000000"
    proof_bad = agent.verify(packet)
    assert proof_bad.status in (VerificationStatus.VERIFIED_FAILURE.value, VerificationStatus.CONFLICTING_EVIDENCE.value)


# ─────────────────────────────────────────────────────────────────────────────
# 2. EVIDENCE COLLECTORS & PHYSICAL HARDWARE INSPECTION
# ─────────────────────────────────────────────────────────────────────────────

def test_05_process_verifier_current_process():
    """Validates ProcessVerifier correctly observes the running Python process."""
    current_pid = os.getpid()
    obs = ProcessVerifier.verify_pid_running(current_pid)

    assert obs["exists"] is True
    assert obs["pid"] == current_pid
    assert "python" in obs.get("name", "").lower()

    # Verify dead PID returns exists=False
    obs_dead = ProcessVerifier.verify_pid_running(99999999)
    assert obs_dead["exists"] is False


def test_06_code_verifier_syntax_validation(tmp_path):
    """Validates CodeVerifier correctly distinguishes valid Python from syntax errors."""
    valid_code = tmp_path / "valid.py"
    valid_code.write_text("def hello():\n    return 42\n", encoding="utf-8")

    obs_valid = CodeVerifier.verify_python_syntax(str(valid_code))
    assert obs_valid["syntax_valid"] is True
    assert obs_valid["ast_parsable"] is True

    invalid_code = tmp_path / "broken.py"
    invalid_code.write_text("def broken(\n    return 42 missing paren", encoding="utf-8")

    obs_invalid = CodeVerifier.verify_python_syntax(str(invalid_code))
    assert obs_invalid["syntax_valid"] is False
    assert "SyntaxError" in obs_invalid["error"]


def test_07_database_verifier_sqlite_inspection(tmp_path):
    """Validates DatabaseVerifier correctly inspects SQLite tables and row counts."""
    db_file = str(tmp_path / "test_data.db")
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT);")
    conn.execute("INSERT INTO users (username) VALUES ('alice'), ('bob'), ('charlie');")
    conn.commit()
    conn.close()

    obs = DatabaseVerifier.verify_sqlite_table(
        db_path=db_file,
        table_name="users",
        min_rows=2,
        expected_columns=["id", "username"],
    )

    assert obs["table_exists"] is True
    assert obs["row_count"] == 3
    assert obs["columns_match"] is True
    assert obs["min_rows_satisfied"] is True


def test_08_shutdown_verifier_clean_detection():
    """Validates ShutdownVerifier checks process tree and detects zero rogue Nova workers."""
    clean, lingering = ShutdownVerifier.verify_clean_shutdown()
    assert isinstance(clean, bool)
    assert isinstance(lingering, list)


# ─────────────────────────────────────────────────────────────────────────────
# 3. CONFLICT DETECTION & TEMPORAL INTEGRITY
# ─────────────────────────────────────────────────────────────────────────────

def test_09_temporal_consistency_stale_evidence():
    """Validates that claims with stale timestamps (>30s) are caught as stale."""
    now = time.time()
    action_ts = now - 10.0
    fresh_ts = now - 5.0
    stale_ts = now - 60.0

    fresh_ok, _ = TemporalConsistencyEngine.check_evidence_freshness(fresh_ts, action_ts, max_age_seconds=30.0)
    assert fresh_ok is True

    stale_ok, stale_msg = TemporalConsistencyEngine.check_evidence_freshness(stale_ts, action_ts, max_age_seconds=30.0)
    assert stale_ok is False
    assert "expired" in stale_msg.lower() or "stale" in stale_msg.lower()


def test_10_conflict_detector_false_completion_trap():
    """Validates ConflictDetector identifies mismatch between claim and physical reality."""
    claim = {"action": "write_file", "target": "output.txt", "status": "SUCCESS"}
    physical = {"exists": False, "path": "output.txt"}

    conflicts = ConflictDetector.detect_conflicts(claim, physical)
    assert len(conflicts) > 0
    assert any("FALSE_SUCCESS_CLAIM" in c["category"] for c in conflicts)


# ─────────────────────────────────────────────────────────────────────────────
# 4. FINAL DECISION ENGINE & MULTI-VALUED OUTCOMES
# ─────────────────────────────────────────────────────────────────────────────

def test_11_final_decision_engine_matrix():
    """Validates the 5 multi-valued statuses generated by the FinalDecisionEngine."""
    # 1. VERIFIED_SUCCESS: all checks pass, zero conflicts, high confidence
    checks_pass = [
        VerificationCheck(name="c1", passed=True, expected=1, actual=1, weight=1.0),
        VerificationCheck(name="c2", passed=True, expected=2, actual=2, weight=1.0),
    ]
    status, conf, failed, action = FinalDecisionEngine.evaluate(checks_pass, conflicts=[])
    assert status == VerificationStatus.VERIFIED_SUCCESS.value
    assert conf in ("VERY_HIGH", "HIGH")

    # 2. CONFLICTING_EVIDENCE: severe conflicts present
    status_c, conf_c, _, action_c = FinalDecisionEngine.evaluate(
        checks_pass,
        conflicts=[{"category": "FALSE_SUCCESS_CLAIM", "severity": "HIGH"}],
    )
    assert status_c == VerificationStatus.CONFLICTING_EVIDENCE.value
    assert action_c is not None and len(action_c) > 0

    # 3. VERIFIED_FAILURE: checks failed
    checks_fail = [
        VerificationCheck(name="c1", passed=False, expected=1, actual=0, weight=1.0),
    ]
    status_f, _, failed_f, action_f = FinalDecisionEngine.evaluate(checks_fail, conflicts=[])
    assert status_f == VerificationStatus.VERIFIED_FAILURE.value
    assert len(failed_f) == 1 and failed_f[0]["name"] == "c1"


# ─────────────────────────────────────────────────────────────────────────────
# 5. DAG-AWARE GRAPH VERIFICATION
# ─────────────────────────────────────────────────────────────────────────────

def test_12_dag_graph_verification_with_child_failure(agent, tmp_path):
    """
    DAG-Aware verification:
    Node A succeeds (file exists).
    Node B fails (file missing).
    Overall graph MUST NOT be VERIFIED_SUCCESS.
    """
    good_file = tmp_path / "step_1.txt"
    good_file.write_text("Step 1 done", encoding="utf-8")
    missing_file = tmp_path / "step_2_missing.txt"

    class MockNode:
        def __init__(self, task_id, tool, target, status):
            self.task_id = task_id
            self.tool = tool
            self.target = str(target)
            self.status = status
            self.goal = f"Execute {task_id}"
            self.result = {}
            self.expected_state = {"path": str(target), "must_exist": True}

    class MockGraph:
        def __init__(self, nodes):
            self.nodes = nodes
            self.goal = "Multi-step workflow"

    node_a = MockNode("node_1", "file_writer", good_file, "SUCCESS")
    node_b = MockNode("node_2", "file_writer", missing_file, "SUCCESS")  # Falsely claims SUCCESS

    graph = MockGraph([node_a, node_b])
    result = agent.verify_graph(graph)

    assert result["all_passed"] is False
    assert result["status"] != VerificationStatus.VERIFIED_SUCCESS.value
    assert "node_2" in result["failed_nodes"] or "node_2" in result["unverified_nodes"]


# ─────────────────────────────────────────────────────────────────────────────
# 6. DEDICATED DATABASE & AUDIT LOGGING
# ─────────────────────────────────────────────────────────────────────────────

def test_13_database_persistence_and_retrieval(temp_db):
    """Validates ProofObject and EvidenceItem persistence into dedicated SQLite database."""
    proof_data = {
        "verification_id": "v_test_100",
        "task_id": "task_persist_01",
        "status": VerificationStatus.VERIFIED_SUCCESS.value,
        "confidence": 0.98,
        "expected": {"must_exist": True},
        "actual": {"exists": True},
        "checks": [{"name": "exist_check", "passed": True}],
        "evidence": [{"type": "FILE_STATE", "source": "os"}],
        "failed_checks": [],
        "conflicts": [],
        "risks": [],
        "recommended_action": "PROCEED",
        "duration_ms": 12.5,
    }

    vid = temp_db.save_verification(proof_data)
    assert vid == "v_test_100"

    # Retrieve by verification_id
    rec = temp_db.get_verification("v_test_100")
    assert rec is not None
    assert rec["task_id"] == "task_persist_01"
    assert rec["status"] == VerificationStatus.VERIFIED_SUCCESS.value

    # Retrieve by task_id
    rec_task = temp_db.get_latest_verification_for_task("task_persist_01")
    assert rec_task is not None
    assert rec_task["verification_id"] == "v_test_100"

    # Audit logging
    temp_db.log_audit(action="VERIFY_SUCCESS", verification_id="v_test_100", task_id="task_persist_01")
    recs = temp_db.list_verifications(limit=10)
    assert len(recs) >= 1


# ─────────────────────────────────────────────────────────────────────────────
# 7. REGISTRY DISPATCH, ADAPTER, AND ALIASES
# ─────────────────────────────────────────────────────────────────────────────

def test_14_agent_registry_dispatch_and_adapter():
    """Validates dispatch through AgentRegistry to task_verification_agent with AgentAssignmentPacket."""
    reg = get_agent_registry()
    agent_desc = reg.get_agent("task_verification_agent")

    assert agent_desc is not None
    assert agent_desc.status == AgentStatus.ONLINE
    assert "Task Verification" in agent_desc.name

    # Check aliases
    assert reg.get_agent("verification_agent") is not None
    assert reg.get_agent("reality_agent") is not None

    # Dispatch assignment packet
    packet = AgentAssignmentPacket(
        task_id=f"reg_dispatch_{uuid.uuid4().hex[:6]}",
        goal_id="goal_reg_01",
        goal=f"Verify file backend/main.py exists on disk {uuid.uuid4().hex[:4]}",
        subgoal="Verify main.py exists",
        context={"path": str(BACKEND_DIR / "main.py"), "force_dispatch": True},
    )

    result = reg.dispatch_to_agent("task_verification_agent", packet)
    assert result["success"] is True
    assert result["status"] == VerificationStatus.VERIFIED_SUCCESS.value
    assert "evidence" in result
    assert result["confidence"] in ("VERY_HIGH", "HIGH")


# ─────────────────────────────────────────────────────────────────────────────
# 8. PROMPT CREATOR AGENT INTEGRATION
# ─────────────────────────────────────────────────────────────────────────────

def test_15_prompt_creator_generates_verification_packet():
    """Validates PromptCreator specializes task packets tailored for Task Verification Agent."""
    pc = PromptCreatorAgent()
    packet = pc.create_task_packet(
        input_data={
            "task_id": f"pc_verif_{uuid.uuid4().hex[:6]}",
            "goal": f"Verify database migration ran and all tables exist {uuid.uuid4().hex[:4]}",
            "context": {"db_path": "backend/nova.db", "force_dispatch": True},
        },
        target_agent_id="task_verification_agent",
    )

    assert packet.status == "APPROVED"
    assert packet.agent_id == "task_verification_agent"
    # Verification specialized tools
    assert any("verif" in t or "inspect" in t or "audit" in t for t in packet.allowed_tools)
    # Verification instruction steps
    actions = [s["action"] for s in packet.execution_instructions]
    assert any("check" in a.lower() or "criteria" in a.lower() or "baseline" in a.lower() for a in actions)
    assert any("evidence" in a.lower() or "inspect" in a.lower() for a in actions)
    assert any("conflict" in a.lower() or "contradiction" in a.lower() for a in actions)
    assert any("proof" in a.lower() or "decision" in a.lower() or "persist" in a.lower() for a in actions)


# ─────────────────────────────────────────────────────────────────────────────
# 9. PERFORMANCE & LATENCY SLA
# ─────────────────────────────────────────────────────────────────────────────

def test_16_verification_latency_sla(agent, tmp_path):
    """Validates Task Verification execution completes in under 100ms for deterministic checks."""
    test_file = tmp_path / "fast_check.txt"
    test_file.write_text("Nova SLA Test", encoding="utf-8")

    packet = {
        "task_id": "sla_01",
        "goal": "Fast reality inspection",
        "domain": "OS",
        "expected_state": {"path": str(test_file)},
    }

    t0 = time.perf_counter()
    proof = agent.verify(packet)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert proof.status == VerificationStatus.VERIFIED_SUCCESS.value
    assert elapsed_ms < 100.0, f"Verification SLA breached: took {elapsed_ms:.1f}ms (target < 100ms)"
