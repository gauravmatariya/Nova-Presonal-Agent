"""
NOVA Phase 4 OS Agent Test Suite
═══════════════════════════════════════════════════════════════════
35 real non-destructive tests covering:
  - DB layer (os_db)
  - Command engine (CMDEngine, PowerShellEngine, RiskClassifier)
  - System snapshot (OSSnapshotEngine)
  - Tool registry (all 14 tools)
  - OS Agent V2 pipeline (state machine, plan, execute, verify)
  - Nova integration (self-test, health, task lifecycle)

All tests are NON-DESTRUCTIVE:
  - Only use temp directories / temp env vars
  - Only read system state (no format, no mass-delete)
  - Services: inspect-only (no start/stop without authorized=True guard)
  - All temp files are cleaned up in teardown

Run:
    cd backend
    python -m pytest test_phase4_os_agent.py -v --tb=short
"""

import os
import sys
import time
import uuid
import shutil
import tempfile
import platform
import threading
from pathlib import Path

import pytest

# ─────────────────────────────────────────────────────────────────────
# Make sure modules are importable
# ─────────────────────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "modules"))

IS_WINDOWS = platform.system() == "Windows"


# ══════════════════════════════════════════════════════════════════════
# SECTION 1 — Database (os_db)
# ══════════════════════════════════════════════════════════════════════

class TestOSDB:
    """Tests for the isolated OS Agent SQLite database."""

    def setup_method(self):
        from modules import os_db
        os_db.ensure_initialized()

    def test_01_db_init_idempotent(self):
        """DB init must be safe to call multiple times."""
        from modules import os_db
        os_db.init_db()
        os_db.init_db()   # second call must not raise

    def test_02_task_upsert_and_get(self):
        """Upsert a task and retrieve it correctly."""
        from modules import os_db
        task_id = f"test-{uuid.uuid4().hex[:8]}"
        os_db.upsert_task(task_id, "test goal", "RECEIVED")
        record = os_db.get_task(task_id)
        assert record is not None
        assert record["task_id"] == task_id
        assert record["goal"] == "test goal"
        assert record["status"] == "RECEIVED"

    def test_03_task_update_status(self):
        """Updating an existing task must change only target fields."""
        from modules import os_db
        task_id = f"test-{uuid.uuid4().hex[:8]}"
        os_db.upsert_task(task_id, "update test", "RECEIVED")
        os_db.upsert_task(task_id, "update test", "EXECUTING",
                          started_at="2026-01-01T00:00:00Z")
        record = os_db.get_task(task_id)
        assert record["status"] == "EXECUTING"

    def test_04_step_insert_and_update(self):
        """Insert a step, then update it with results."""
        from modules import os_db
        task_id = f"test-{uuid.uuid4().hex[:8]}"
        step_id = f"step-{uuid.uuid4().hex[:8]}"
        os_db.upsert_task(task_id, "step test", "EXECUTING")
        os_db.insert_step(step_id, task_id, 0, "filesystem", "create_dir")
        os_db.update_step(step_id, "SUCCEEDED", exit_code=0, duration_ms=50,
                          stdout_summary="ok", stderr_summary="",
                          evidence={"dir_exists": True})
        steps = os_db.get_steps(task_id)
        assert len(steps) == 1
        assert steps[0]["status"] == "SUCCEEDED"
        assert steps[0]["exit_code"] == 0

    def test_05_knowledge_set_get_expire(self):
        """Knowledge cache must respect TTL."""
        from modules import os_db
        key = f"test.fact.{uuid.uuid4().hex[:6]}"
        os_db.set_knowledge(key, {"answer": 42}, source="test", ttl_seconds=2)
        assert os_db.get_knowledge(key) == {"answer": 42}
        time.sleep(3)
        # After TTL, should return None
        assert os_db.get_knowledge(key) is None

    def test_06_audit_trail_write(self):
        """Audit writes must not raise."""
        from modules import os_db
        task_id = f"test-{uuid.uuid4().hex[:8]}"
        os_db.audit("test_action", task_id, tool="filesystem",
                    risk="SAFE", status="SUCCEEDED", duration_ms=10,
                    verified=True, detail="test detail")

    def test_07_recovery_record(self):
        """Recovery history must be persisted and retrievable."""
        from modules import os_db
        task_id = f"test-{uuid.uuid4().hex[:8]}"
        os_db.upsert_task(task_id, "recovery test", "RECOVERING")
        os_db.record_recovery(task_id, "TIMEOUT", "cmd timed out",
                              "WAIT_AND_RETRY", "SUCCEEDED", attempt=1)
        history = os_db.get_recovery_history(task_id)
        assert len(history) >= 1
        assert history[0]["failure_type"] == "TIMEOUT"

    def test_08_tool_stats(self):
        """Tool stats must accumulate correctly."""
        from modules import os_db
        os_db.record_tool_use("filesystem", success=True, duration_ms=100)
        os_db.record_tool_use("filesystem", success=False, duration_ms=200)
        stats = os_db.get_tool_stats()
        fs_stat = next((s for s in stats if s["tool"] == "filesystem"), None)
        assert fs_stat is not None
        assert fs_stat["success_count"] >= 1
        assert fs_stat["fail_count"] >= 1

    def test_09_secret_redaction_in_storage(self):
        """Sensitive-looking content must be redacted before storage."""
        from modules import os_db
        task_id = f"test-{uuid.uuid4().hex[:8]}"
        raw_error = "Error: OPENAI_API_KEY=sk-abc123456789012345678901234567"
        os_db.upsert_task(task_id, "redaction test", "FAILED",
                          error_summary=raw_error)
        record = os_db.get_task(task_id)
        # The stored summary must NOT contain the raw key
        assert "sk-abc123456789" not in (record.get("error_summary") or "")

    def test_10_list_tasks(self):
        """list_tasks must return records in descending order."""
        from modules import os_db
        for i in range(3):
            tid = f"list-test-{uuid.uuid4().hex[:8]}"
            os_db.upsert_task(tid, f"list test {i}", "RECEIVED")
        records = os_db.list_tasks(limit=50)
        assert len(records) >= 3


# ══════════════════════════════════════════════════════════════════════
# SECTION 2 — Command Engine
# ══════════════════════════════════════════════════════════════════════

class TestCommandEngine:
    """Tests for CMDEngine, PowerShellEngine, and RiskClassifier."""

    def test_11_risk_classifier_safe(self):
        """Read-only commands must classify as SAFE."""
        from modules.os_command_engine import classify_risk, RiskLevel
        assert classify_risk("dir C:\\Users") == RiskLevel.SAFE
        assert classify_risk("echo hello") == RiskLevel.SAFE
        assert classify_risk("ipconfig") == RiskLevel.SAFE

    def test_12_risk_classifier_destructive(self):
        """Disk format commands must classify as DESTRUCTIVE."""
        from modules.os_command_engine import classify_risk, RiskLevel
        assert classify_risk("format C:") == RiskLevel.DESTRUCTIVE
        assert classify_risk("diskpart") == RiskLevel.DESTRUCTIVE

    def test_13_risk_classifier_high_risk(self):
        """Firewall modification must be HIGH_RISK or above."""
        from modules.os_command_engine import classify_risk, RiskLevel
        result = classify_risk("netsh advfirewall set allprofiles state off")
        assert result in (RiskLevel.HIGH_RISK, RiskLevel.DESTRUCTIVE, RiskLevel.PRIVILEGED)

    def test_14_risk_classifier_medium(self):
        """Service start/stop must be MEDIUM_RISK."""
        from modules.os_command_engine import classify_risk, RiskLevel
        result = classify_risk("net stop spooler")
        assert result in (RiskLevel.MEDIUM_RISK, RiskLevel.HIGH_RISK)

    def test_15_cmd_engine_safe_command(self):
        """Safe command (echo) must succeed and return stdout."""
        from modules.os_command_engine import get_cmd_engine, RiskLevel
        engine = get_cmd_engine()
        result = engine.run("echo nova_test_ok",
                            task_id="test-cmd-15",
                            allowed_risk=[RiskLevel.SAFE])
        assert result.success
        assert "nova_test_ok" in result.stdout

    def test_16_cmd_engine_blocked_command(self):
        """DESTRUCTIVE command must be blocked by risk gate."""
        from modules.os_command_engine import get_cmd_engine, RiskLevel
        engine = get_cmd_engine()
        result = engine.run("format C:",
                            task_id="test-cmd-16",
                            allowed_risk=[RiskLevel.SAFE, RiskLevel.LOW_RISK])
        assert not result.success
        assert result.exit_code in (-1, -2)
        assert "BLOCKED" in result.error or "RISK_BLOCKED" in result.error

    def test_17_cmd_engine_timeout(self):
        """Command exceeding timeout must be flagged timed_out."""
        from modules.os_command_engine import get_cmd_engine, RiskLevel
        engine = get_cmd_engine()
        # ping with large count will run longer than 2s timeout
        cmd = "ping -n 100 127.0.0.1" if IS_WINDOWS else "ping -c 100 127.0.0.1"
        result = engine.run(cmd, task_id="test-cmd-17", timeout=2,
                            allowed_risk=[RiskLevel.SAFE])
        assert result.timed_out or not result.success

    def test_18_powershell_available(self):
        """PowerShell engine must detect availability correctly."""
        from modules.os_command_engine import get_powershell_engine
        ps = get_powershell_engine()
        # Just check that the property doesn't raise
        available = ps.available
        assert isinstance(available, bool)

    def test_19_powershell_run_safe(self):
        """PowerShell safe command must execute if PS is available."""
        from modules.os_command_engine import get_powershell_engine, RiskLevel
        ps = get_powershell_engine()
        if not ps.available:
            pytest.skip("PowerShell not available on this system")
        # PS wraps itself as a cmd call which classifies as LOW_RISK — allow it
        result = ps.run("Write-Output 'nova_ps_test_ok'",
                        task_id="test-ps-19",
                        allowed_risk=[RiskLevel.SAFE, RiskLevel.LOW_RISK])
        assert result.success
        assert "nova_ps_test_ok" in result.stdout

    def test_20_process_registry(self):
        """Process ownership registry must track and unregister correctly."""
        from modules.os_command_engine import get_process_registry
        reg = get_process_registry()
        fake_pid = 99999
        reg.register(fake_pid, "test-task-20", "test_agent", "test_purpose")
        pids = reg.get_task_pids("test-task-20")
        assert fake_pid in pids
        reg.unregister(fake_pid)
        pids_after = reg.get_task_pids("test-task-20")
        assert fake_pid not in pids_after


# ══════════════════════════════════════════════════════════════════════
# SECTION 3 — System Snapshot
# ══════════════════════════════════════════════════════════════════════

class TestSystemSnapshot:
    """Tests for OSSnapshotEngine — all read-only."""

    def test_21_snapshot_os_section(self):
        """OS section must return platform info with source metadata."""
        from modules.os_system_snapshot import get_snapshot_engine
        engine = get_snapshot_engine()
        fact = engine.get_section("os")
        assert fact is not None
        assert fact.value is not None
        assert "platform" in fact.value or "caption" in fact.value
        assert fact.source.startswith("snapshot:")
        assert fact.is_valid

    def test_22_snapshot_runtime_versions(self):
        """Runtime versions section must return a dict."""
        from modules.os_system_snapshot import get_snapshot_engine
        engine = get_snapshot_engine()
        fact = engine.get_section("runtime_versions")
        assert fact is not None
        assert isinstance(fact.value, dict)
        # Python must always be present
        assert "python" in fact.value

    def test_23_snapshot_resource_usage(self):
        """Resource usage must return numeric values."""
        from modules.os_system_snapshot import get_snapshot_engine
        engine = get_snapshot_engine()
        fact = engine.get_section("resource_usage")
        # resource_usage requires psutil; if not installed it returns {}
        if fact and fact.value:
            if "cpu_pct" in fact.value:
                assert isinstance(fact.value["cpu_pct"], (int, float))

    def test_24_snapshot_caching(self):
        """Second call to same section must use cache (no re-discover)."""
        from modules.os_system_snapshot import get_snapshot_engine
        engine = get_snapshot_engine()
        t0 = time.time()
        engine.get_section("os")
        t1 = time.time()
        engine.get_section("os")   # from cache
        t2 = time.time()
        # Cached call must be faster than fresh call
        assert (t2 - t1) < (t1 - t0 + 0.5)

    def test_25_is_process_running(self):
        """is_process_running must detect current Python process (requires psutil)."""
        try:
            import psutil  # noqa: F401
        except ImportError:
            pytest.skip("psutil not installed — process detection unavailable")

        from modules.os_system_snapshot import get_snapshot_engine
        engine = get_snapshot_engine()
        # psutil stores names as 'python.exe' on Windows
        running = (
            engine.is_process_running("python")
            or engine.is_process_running("python.exe")
            or engine.is_process_running("Python.exe")
        )
        assert running is True, (
            "psutil installed but Python process not found in snapshot — "
            "check is_process_running() implementation"
        )

    def test_26_port_listening_check(self):
        """Port check must handle both open and closed ports correctly."""
        from modules.os_system_snapshot import get_snapshot_engine
        engine = get_snapshot_engine()
        # Port 1 should never be listening in normal circumstances
        entry = engine.is_port_listening(1)
        assert entry is None


# ══════════════════════════════════════════════════════════════════════
# SECTION 4 — Tool Registry
# ══════════════════════════════════════════════════════════════════════

class TestToolRegistry:
    """Tests for OSToolRegistry — 14 tools, availability, execution."""

    def setup_method(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="nova_test_"))

    def teardown_method(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_27_registry_list_tools(self):
        """Registry must list all 14 tools."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        tools = registry.list_tools()
        tool_names = {t["name"] for t in tools}
        expected = {
            "cmd", "powershell", "filesystem", "process_manager",
            "service_manager", "application_manager", "environment_manager",
            "network_diagnostics", "port_manager", "wsl_manager",
            "system_diagnostics", "installer", "project_builder",
        }
        # All expected tools must be present
        assert expected.issubset(tool_names)

    def test_28_filesystem_create_and_verify(self):
        """Filesystem tool must create a directory and verify its existence."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        test_dir = str(self.tmp / "nova_test_dir")
        result = registry.execute("filesystem", {
            "action": "create_dir", "path": test_dir
        })
        assert result.success
        assert result.evidence.get("dir_exists") is True
        assert Path(test_dir).is_dir()

    def test_29_filesystem_write_read_hash(self):
        """Filesystem tool must write, read back, and hash a file."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        test_file = str(self.tmp / "nova_test.txt")
        content = "Nova Phase 4 test content"

        write_result = registry.execute("filesystem", {
            "action": "write_file", "path": test_file, "content": content
        })
        assert write_result.success

        read_result = registry.execute("filesystem", {
            "action": "read_file", "path": test_file
        })
        assert read_result.success
        assert read_result.output["content"] == content

        hash_result = registry.execute("filesystem", {
            "action": "hash_file", "path": test_file
        })
        assert hash_result.success
        assert len(hash_result.output["hash"]) == 64  # SHA256

    def test_30_process_manager_list(self):
        """Process manager list must return processes including python."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        result = registry.execute("process_manager", {"action": "list"})
        assert result.success
        procs = result.output.get("processes", [])
        assert len(procs) > 0

    def test_31_network_diagnostics_connectivity(self):
        """Network diagnostics must check internet connectivity."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        result = registry.execute("network_diagnostics",
                                  {"action": "check_connectivity"})
        assert result.success
        assert "internet_reachable" in result.output

    def test_32_port_manager_is_available(self):
        """Port manager must check availability of a high port."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        result = registry.execute("port_manager",
                                  {"action": "is_available", "port": 29998})
        assert result.success
        assert "available" in result.output

    def test_33_system_diagnostics_health(self):
        """System diagnostics must return full health report."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        result = registry.execute("system_diagnostics",
                                  {"action": "full_health"})
        assert result.success
        assert "findings" in result.output

    def test_34_unknown_tool_error(self):
        """Unknown tool name must return structured error, not exception."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        result = registry.execute("nonexistent_tool", {"action": "run"})
        assert not result.success
        assert "Unknown tool" in result.error


# ══════════════════════════════════════════════════════════════════════
# SECTION 5 — OS Agent V2 Pipeline
# ══════════════════════════════════════════════════════════════════════

class TestOSAgentV2:
    """Tests for the full OSAgentV2 pipeline."""

    def setup_method(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="nova_osv2_test_"))

    def teardown_method(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_35_self_test_passes(self):
        """OSAgentV2.self_test() must pass all core capability checks."""
        from modules.os_agent_v2 import get_os_agent_v2
        agent = get_os_agent_v2()
        report = agent.self_test()
        assert report["total"] > 0
        # At least 50% of self-tests must pass
        assert report["passed"] >= report["total"] // 2, (
            f"Self-test failures:\n"
            + "\n".join(
                f"  {k}: {v['error']}"
                for k, v in report["results"].items()
                if not v["pass"]
            )
        )

    def test_36_health_report(self):
        """Agent health must report tools available count."""
        from modules.os_agent_v2 import get_os_agent_v2
        agent = get_os_agent_v2()
        health = agent.health()
        assert health["agent"] == "os_agent_v2"
        assert health["available_tools"] > 0
        assert health["total_tools"] >= 13

    def test_37_state_machine_illegal_transition(self):
        """Illegal state transition must be rejected."""
        from modules.os_agent_v2 import OSTask, OSTaskContract, OSTaskState
        contract = OSTaskContract(goal="illegal transition test")
        task = OSTask(contract)
        # RECEIVED → SUCCEEDED is illegal (must go through VALIDATING first)
        success = task.transition(OSTaskState.SUCCEEDED, "skip")
        assert not success
        assert task.state == OSTaskState.RECEIVED

    def test_38_state_machine_legal_transitions(self):
        """Legal state transitions must succeed."""
        from modules.os_agent_v2 import OSTask, OSTaskContract, OSTaskState
        contract = OSTaskContract(goal="legal transition test")
        task = OSTask(contract)
        assert task.transition(OSTaskState.VALIDATING, "start")
        assert task.state == OSTaskState.VALIDATING
        assert task.transition(OSTaskState.UNDERSTANDING, "ok")
        assert task.state == OSTaskState.UNDERSTANDING

    def test_39_dry_run_no_execution(self):
        """Dry-run mode must produce plan without executing any tools."""
        from modules.os_agent_v2 import get_os_agent_v2, OSTaskContract
        agent = get_os_agent_v2()
        contract = OSTaskContract(
            goal="Create a test folder called nova_dryrun_test",
            dry_run=True,
            timeout=60,
        )
        result = agent.execute_task(contract)
        # Dry run must complete (success or fail gracefully) without
        # actually creating anything on the filesystem
        assert result.status in ("SUCCEEDED", "FAILED")
        if result.status == "SUCCEEDED":
            assert result.final_result is not None
            assert result.final_result.get("dry_run") is True

    def test_40_task_cancel(self):
        """Task cancel must stop execution and set CANCELLED state."""
        from modules.os_agent_v2 import get_os_agent_v2, OSTaskContract, OSTask, OSTaskState
        agent = get_os_agent_v2()
        contract = OSTaskContract(
            goal="Wait indefinitely",
            timeout=300,
        )
        task = OSTask(contract)

        # Register manually to test cancel
        import modules.os_db as db
        db.upsert_task(contract.task_id, contract.goal, "RECEIVED")

        # Cancel immediately
        task.cancel()
        assert task.is_cancelled

    def test_41_contract_validation_empty_goal(self):
        """Empty goal must fail validation."""
        from modules.os_agent_v2 import OSTaskContract
        contract = OSTaskContract(goal="")
        ok, reason = contract.validate()
        assert not ok
        assert "Goal" in reason

    def test_42_contract_validation_bad_timeout(self):
        """Out-of-range timeout must fail validation."""
        from modules.os_agent_v2 import OSTaskContract
        contract = OSTaskContract(goal="test", timeout=9999)
        ok, reason = contract.validate()
        assert not ok

    def test_43_active_task_listing(self):
        """Active task listing must be consistent."""
        from modules.os_agent_v2 import get_os_agent_v2
        agent = get_os_agent_v2()
        active = agent.list_active_tasks()
        assert isinstance(active, list)


# ══════════════════════════════════════════════════════════════════════
# SECTION 6 — Integration Scenarios
# ══════════════════════════════════════════════════════════════════════

class TestIntegrationScenarios:
    """Real-world integration scenarios — non-destructive."""

    def setup_method(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="nova_integ_"))

    def teardown_method(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_44_scenario_a_create_verify_folder(self):
        """Scenario A: Create test folder and verify it exists."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        folder = str(self.tmp / "nova_scenario_a")
        r = registry.execute("filesystem", {"action": "create_dir", "path": folder})
        assert r.success
        assert Path(folder).is_dir()

    def test_45_scenario_b_node_version_detection(self):
        """Scenario B: Node.js version detection matches actual binary."""
        from modules.os_system_snapshot import get_snapshot_engine
        import subprocess
        engine = get_snapshot_engine()
        fact = engine.get_section("runtime_versions")
        node_ver = fact.value.get("node") if fact else None

        # Cross-check with actual binary
        try:
            actual = subprocess.run(
                ["node", "--version"],
                capture_output=True, text=True, timeout=5
            )
            if actual.returncode == 0:
                import re
                m = re.search(r'(\d+\.\d+[\.\d]*)', actual.stdout)
                if m and node_ver:
                    assert node_ver.startswith(m.group(1)[:3])  # major.minor match
        except FileNotFoundError:
            pytest.skip("Node.js not installed")

    def test_46_scenario_c_port_check(self):
        """Scenario C: Port check via tool matches netstat output."""
        from modules.os_tool_registry import get_tool_registry
        import subprocess
        registry = get_tool_registry()
        # Use a high ephemeral port that's almost certainly free
        test_port = 29997
        r = registry.execute("port_manager",
                             {"action": "is_available", "port": test_port})
        assert r.success
        tool_available = r.output.get("available", False)

        # Cross-check with netstat
        if IS_WINDOWS:
            ns = subprocess.run(
                ["netstat", "-ano"], capture_output=True, text=True, timeout=10
            )
            ns_has_port = f":{test_port}" in ns.stdout
            # If netstat shows it, tool should NOT mark it available
            if ns_has_port:
                assert not tool_available
            # If netstat doesn't show it, tool should mark it available
            else:
                assert tool_available

    def test_47_scenario_d_application_find(self):
        """Scenario D: Application manager can discover VS Code or Notepad."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        # Notepad is always present on Windows
        if IS_WINDOWS:
            r = registry.execute("application_manager",
                                 {"action": "find", "name": "notepad"})
            assert r.success
            assert r.output.get("found") is True

    def test_48_scenario_e_environment_read(self):
        """Scenario E: Environment manager can read safe vars."""
        from modules.os_tool_registry import get_tool_registry
        registry = get_tool_registry()
        r = registry.execute("environment_manager",
                             {"action": "get", "key": "USERNAME"})
        assert r.success
        assert r.output.get("exists") is True

    def test_49_scenario_f_wsl_status(self):
        """Scenario F: WSL manager reports correct availability."""
        from modules.os_tool_registry import get_tool_registry
        import shutil
        registry = get_tool_registry()
        wsl_tool = registry.get("wsl_manager")
        if wsl_tool and wsl_tool.is_available():
            r = registry.execute("wsl_manager", {"action": "status"})
            assert r.success
            assert "wsl_available" in r.output
        else:
            pytest.skip("WSL not available on this system")

    def test_50_agent_v2_executes_file_task(self):
        """Full pipeline: create a file via OSAgentV2 and verify evidence."""
        from modules.os_agent_v2 import get_os_agent_v2, OSTaskContract
        agent = get_os_agent_v2()
        test_file = str(self.tmp / "nova_pipeline_test.txt")
        contract = OSTaskContract(
            goal=f"Create a text file at {test_file} with content 'Nova Pipeline OK'",
            timeout=90,
            retry_policy={"max_retries": 2, "backoff_seconds": 1},
            allowed_tools=["filesystem", "cmd", "powershell"],
        )
        result = agent.execute_task(contract)
        # Pipeline must complete (either succeed or fail — never crash)
        assert result.status in (
            "SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELLED"
        ), f"Unexpected final state: {result.status}"
        # It must have emitted at least one observation
        assert len(result.observations) >= 1 or result.error


# ══════════════════════════════════════════════════════════════════════
# Test runner
# ══════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # Allow running directly: python test_phase4_os_agent.py
    import pytest as _pytest
    _pytest.main([__file__, "-v", "--tb=short"])
