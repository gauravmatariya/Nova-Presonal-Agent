"""
NOVA TESTING / QA AGENT — PRODUCTION SPECIALIST ENGINE
═══════════════════════════════════════════════════════
Phase 4 Specialist Agent #9: Independent Quality Assurance Specialist.

Key Capabilities:
  • Test Strategy & Requirement-to-Test Mapping
  • Multi-Tier Test Generation (P0–P3, Happy/Negative/Boundary/Timeout/Recovery)
  • Isolated Fixture Management & Guaranteed Cleanup
  • Deterministic Test Execution & Independent Evidence Collection
  • Failure Classification (PRODUCT_BUG vs TEST_BUG vs ENVIRONMENT_FAILURE vs FLAKY)
  • Bounded Failure Reproduction & Structured Bug Reporting
  • Regression Testing & Bug-Fix Verification
  • Flaky Test Detection & Metric Scoring
  • Performance Baselines & Recovery Lifecycle Testing
  • Cross-Agent Verification via Official Agent Contracts
  • Zero Secret Leakage & No False Green / No False Red Enforcement
"""

from __future__ import annotations

import os
import re
import sys
import time
import uuid
import json
import shutil
import socket
import tempfile
import logging
import platform
import subprocess
import threading
from enum import Enum
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple, Callable

from modules.agents.testing_qa_db import TestingQADB, get_testing_qa_db, _scrub_secrets

logger = logging.getLogger("nova.testing_qa")


# ─────────────────────────────────────────────────────────────────────
# 1. Enums & Status Models
# ─────────────────────────────────────────────────────────────────────

class TestType(str, Enum):
    __test__ = False
    UNIT            = "UNIT"
    INTEGRATION     = "INTEGRATION"
    COMPONENT       = "COMPONENT"
    API             = "API"
    DATABASE        = "DATABASE"
    UI              = "UI"
    BROWSER         = "BROWSER"
    END_TO_END      = "END_TO_END"
    SYSTEM          = "SYSTEM"
    PERFORMANCE     = "PERFORMANCE"
    LOAD            = "LOAD"
    STRESS          = "STRESS"
    SECURITY_SMOKE  = "SECURITY_SMOKE"
    REGRESSION      = "REGRESSION"
    SMOKE           = "SMOKE"
    SANITY          = "SANITY"
    COMPATIBILITY   = "COMPATIBILITY"
    RECOVERY        = "RECOVERY"
    FAILOVER        = "FAILOVER"
    DATA_QUALITY    = "DATA_QUALITY"
    FILE_DOCUMENT   = "FILE_DOCUMENT"
    VOICE           = "VOICE"
    AGENT           = "AGENT"
    MULTI_AGENT     = "MULTI_AGENT"
    LIFECYCLE       = "LIFECYCLE"


class TestVerdict(str, Enum):
    __test__ = False
    PASS                = "PASS"
    PASS_WITH_WARNINGS  = "PASS_WITH_WARNINGS"
    FAIL                = "FAIL"
    BLOCKED             = "BLOCKED"
    INCONCLUSIVE        = "INCONCLUSIVE"
    FLAKY               = "FLAKY"
    NOT_TESTED          = "NOT_TESTED"


class FailureClassification(str, Enum):
    PRODUCT_BUG          = "PRODUCT_BUG"
    TEST_BUG             = "TEST_BUG"
    ENVIRONMENT_FAILURE  = "ENVIRONMENT_FAILURE"
    DEPENDENCY_FAILURE   = "DEPENDENCY_FAILURE"
    NETWORK_FAILURE      = "NETWORK_FAILURE"
    CONFIGURATION_FAILURE= "CONFIGURATION_FAILURE"
    DATA_FAILURE         = "DATA_FAILURE"
    FLAKY                = "FLAKY"
    TIMEOUT              = "TIMEOUT"
    RESOURCE_FAILURE     = "RESOURCE_FAILURE"
    UNKNOWN              = "UNKNOWN"


class BugSeverity(str, Enum):
    BLOCKER  = "BLOCKER"
    CRITICAL = "CRITICAL"
    HIGH     = "HIGH"
    MEDIUM   = "MEDIUM"
    LOW      = "LOW"
    INFO     = "INFO"


class QATaskState(str, Enum):
    RECEIVED             = "RECEIVED"
    VALIDATING_TARGET    = "VALIDATING_TARGET"
    UNDERSTANDING_REQ    = "UNDERSTANDING_REQ"
    IDENTIFYING_SUT      = "IDENTIFYING_SUT"
    INSPECTING_ENV       = "INSPECTING_ENV"
    DETERMINING_STRATEGY = "DETERMINING_STRATEGY"
    GENERATING_CASES     = "GENERATING_CASES"
    PREPARING_FIXTURES   = "PREPARING_FIXTURES"
    EXECUTING            = "EXECUTING"
    OBSERVING            = "OBSERVING"
    COLLECTING_EVIDENCE  = "COLLECTING_EVIDENCE"
    COMPARING_EXPECTED   = "COMPARING_EXPECTED"
    CLASSIFYING_RESULT   = "CLASSIFYING_RESULT"
    REPRODUCING_FAILURE  = "REPRODUCING_FAILURE"
    DIAGNOSING           = "DIAGNOSING"
    RUNNING_REGRESSION   = "RUNNING_REGRESSION"
    EVALUATING_VERDICT   = "EVALUATING_VERDICT"
    CLEANING_RESOURCES   = "CLEANING_RESOURCES"
    SUCCEEDED            = "SUCCEEDED"
    FAILED               = "FAILED"
    CANCELLED            = "CANCELLED"
    PAUSED               = "PAUSED"


# ─────────────────────────────────────────────────────────────────────
# 2. Data Contracts
# ─────────────────────────────────────────────────────────────────────

@dataclass
class TestCaseModel:
    test_id: str
    title: str
    purpose: str = ""
    category: str = "UNIT"
    priority: str = "P1"  # P0, P1, P2, P3
    preconditions: List[str] = field(default_factory=list)
    inputs: Dict[str, Any] = field(default_factory=dict)
    steps: List[str] = field(default_factory=list)
    expected_result: str = ""
    actual_result: str = ""
    status: str = "PENDING"  # PENDING, PASS, FAIL, BLOCKED, SKIPPED, FLAKY
    duration_ms: float = 0.0
    is_flaky: bool = False
    retry_count: int = 0
    failure_classification: Optional[str] = None
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BugReportModel:
    bug_id: str
    summary: str
    severity: str = "HIGH"
    priority: str = "P1"
    environment: str = ""
    preconditions: str = ""
    steps: List[str] = field(default_factory=list)
    expected: str = ""
    actual: str = ""
    reproducibility: str = "always"  # always, intermittent, not_reproducible
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    suspected_layer: str = "product"
    suspected_root_cause: str = ""
    workaround: str = ""
    affected_component: str = ""
    task_id: str = ""
    test_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QATaskContract:
    task_id: str
    goal_id: str
    objective: str
    test_scope: str = "standard"
    system_under_test: str = "nova_system"
    version: str = "1.0.0"
    environment: str = "test"
    build_reference: str = ""
    requirements: List[str] = field(default_factory=list)
    acceptance_criteria: List[str] = field(default_factory=list)
    test_type: str = "SYSTEM"
    test_depth: str = "standard"  # shallow, standard, deep
    fixtures: List[Dict[str, Any]] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    allowed_tools: List[str] = field(default_factory=list)
    prohibited_tools: List[str] = field(default_factory=list)
    risk_level: str = "LOW"
    timeout: float = 60.0
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_retries": 2, "flaky_threshold": 0.3})
    priority: str = "P1"
    test_command: str = ""
    test_cwd: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "QATaskContract":
        return cls(
            task_id=data.get("task_id", f"qa_{uuid.uuid4().hex[:8]}"),
            goal_id=data.get("goal_id", "goal_qa"),
            objective=data.get("objective") or data.get("goal", "Run QA verification"),
            test_scope=data.get("test_scope", "standard"),
            system_under_test=data.get("system_under_test", "nova_system"),
            version=data.get("version", "1.0.0"),
            environment=data.get("environment", "test"),
            build_reference=data.get("build_reference", ""),
            requirements=data.get("requirements") or [],
            acceptance_criteria=data.get("acceptance_criteria") or [],
            test_type=data.get("test_type", "SYSTEM"),
            test_depth=data.get("test_depth", "standard"),
            fixtures=data.get("fixtures") or [],
            constraints=data.get("constraints") or [],
            allowed_tools=data.get("allowed_tools") or [],
            prohibited_tools=data.get("prohibited_tools") or [],
            risk_level=data.get("risk_level", "LOW"),
            timeout=float(data.get("timeout", 60.0)),
            retry_policy=data.get("retry_policy") or {"max_retries": 2, "flaky_threshold": 0.3},
            priority=data.get("priority", "P1"),
        )


@dataclass
class QATaskResult:
    task_id: str
    status: str = "SUCCEEDED"
    current_step: str = "Completed"
    progress: float = 1.0
    test_plan: Dict[str, Any] = field(default_factory=dict)
    test_cases: List[Dict[str, Any]] = field(default_factory=list)
    executed_tests: int = 0
    passed: int = 0
    failed: int = 0
    blocked: int = 0
    skipped: int = 0
    flaky: int = 0
    coverage_summary: Dict[str, Any] = field(default_factory=dict)
    failures: List[Dict[str, Any]] = field(default_factory=list)
    root_causes: List[str] = field(default_factory=list)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    artifacts: List[str] = field(default_factory=list)
    regressions: List[Dict[str, Any]] = field(default_factory=list)
    verification: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    final_verdict: str = "PASS"
    limitations: List[str] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────
# 3. Environment Inspector
# ─────────────────────────────────────────────────────────────────────

class EnvironmentInspector:
    """Inspects the local operating environment while strictly scrubbing sensitive variables."""

    @classmethod
    def inspect(cls) -> Dict[str, Any]:
        os_name = platform.system()
        os_ver  = platform.version()
        py_ver  = platform.python_version()

        node_ver = "unavailable"
        try:
            res = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=2.0)
            if res.returncode == 0:
                node_ver = res.stdout.strip()
        except Exception:
            pass

        # Check a few common test ports without hanging
        active_ports = []
        for port in [3000, 5000, 8000, 8080]:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.1)
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    active_ports.append(port)

        git_commit = ""
        git_branch = ""
        try:
            res_c = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2.0)
            if res_c.returncode == 0:
                git_commit = res_c.stdout.strip()
            res_b = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=2.0)
            if res_b.returncode == 0:
                git_branch = res_b.stdout.strip()
        except Exception:
            pass

        # Scrub environment variables
        safe_env_keys = [k for k in os.environ.keys() if not any(s in k.lower() for s in ["key", "secret", "token", "pass", "pwd", "auth"])]

        return {
            "os_name": os_name,
            "os_version": os_ver,
            "python_version": py_ver,
            "node_version": node_ver,
            "active_ports": active_ports,
            "git_commit": git_commit,
            "git_branch": git_branch,
            "safe_env_var_count": len(safe_env_keys),
            "timestamp": time.time(),
        }


# ─────────────────────────────────────────────────────────────────────
# 4. Test Strategy Engine & Requirement Mapper
# ─────────────────────────────────────────────────────────────────────

class TestStrategyEngine:
    """Determines optimal test types, priorities, and depth based on scope, risk, and target."""

    @classmethod
    def formulate_strategy(
        cls,
        scope: str,
        target: str,
        requirements: List[str],
        risk_level: str = "LOW",
        requested_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        risk_level = risk_level.upper()
        selected_types = []

        if requested_type:
            selected_types.append(requested_type)
        else:
            if "browser" in target.lower() or "web" in target.lower() or "youtube" in target.lower():
                selected_types.extend([TestType.SMOKE.value, TestType.BROWSER.value, TestType.UI.value])
            elif "db" in target.lower() or "database" in target.lower() or "mongo" in target.lower() or "sql" in target.lower():
                selected_types.extend([TestType.SMOKE.value, TestType.DATABASE.value, TestType.DATA_QUALITY.value])
            elif "file" in target.lower() or "excel" in target.lower() or "csv" in target.lower():
                selected_types.extend([TestType.FILE_DOCUMENT.value, TestType.DATA_QUALITY.value])
            elif "agent" in target.lower():
                selected_types.extend([TestType.AGENT.value, TestType.INTEGRATION.value])
            else:
                selected_types.extend([TestType.SMOKE.value, TestType.SYSTEM.value])

        if risk_level in ("HIGH", "CRITICAL"):
            selected_types.extend([TestType.REGRESSION.value, TestType.RECOVERY.value])

        selected_types = list(dict.fromkeys(selected_types))  # deduplicate preserving order

        depth = "standard"
        if risk_level in ("HIGH", "CRITICAL") or scope in ("deep", "full"):
            depth = "deep"
        elif scope in ("smoke", "shallow", "quick"):
            depth = "shallow"

        return {
            "selected_types": selected_types,
            "depth": depth,
            "risk_level": risk_level,
            "rationale": f"Scope '{scope}' with target '{target}' and risk '{risk_level}' requires types {selected_types}",
            "priorities": ["P0", "P1"] if depth == "shallow" else ["P0", "P1", "P2", "P3"],
        }


class RequirementMapper:
    """Translates user/product requirements into concrete, measurable acceptance criteria."""

    @classmethod
    def map_requirements(cls, requirements: List[str]) -> List[Dict[str, Any]]:
        mappings = []
        for i, req in enumerate(requirements):
            req_clean = req.strip()
            if not req_clean:
                continue

            acceptance = []
            if "youtube" in req_clean.lower() or "browser" in req_clean.lower():
                acceptance.append("Single-tab constraint: No secondary browser tabs opened")
                acceptance.append("Target URL or video context matches search target")
                acceptance.append("Search element interacted cleanly without browser crash")
            elif "file" in req_clean.lower() or "folder" in req_clean.lower():
                acceptance.append("Physical path exists on disk with expected size > 0")
                acceptance.append("File content exactly matches expected payload")
                acceptance.append("Cleanup removes test file leaving directory intact")
            elif "database" in req_clean.lower() or "table" in req_clean.lower():
                acceptance.append("Physical readback confirms row existence")
                acceptance.append("Constraint violation rejected without data corruption")
            elif "excel" in req_clean.lower() or "spreadsheet" in req_clean.lower() or "csv" in req_clean.lower():
                acceptance.append("Headers and column mappings validated with >= 0.85 confidence")
                acceptance.append("Formulas preserved without substitution to static values")
            else:
                acceptance.append("Command exits with return code 0")
                acceptance.append("Output payload contains non-empty expected tokens")

            mappings.append({
                "requirement_id": f"req_{i+1}",
                "requirement_text": req_clean,
                "acceptance_criteria": acceptance,
            })
        return mappings


# ─────────────────────────────────────────────────────────────────────
# 5. Test Case Engine & Test Generator
# ─────────────────────────────────────────────────────────────────────

class TestCaseEngine:
    """Generates and manages structured, prioritized test cases."""

    @classmethod
    def generate_test_cases(
        cls,
        task_id: str,
        plan_id: str,
        target: str,
        strategy: Dict[str, Any],
        mapped_reqs: List[Dict[str, Any]],
    ) -> List[TestCaseModel]:
        cases = []
        c_idx = 1

        # 1. P0 Happy Path from mapped requirements
        for req in mapped_reqs:
            t_id = f"tc_{task_id[:6]}_{c_idx:02d}"
            criteria_str = "; ".join(req["acceptance_criteria"])
            cases.append(TestCaseModel(
                test_id=t_id,
                title=f"Validate requirement: {req['requirement_text'][:60]}",
                purpose=f"Ensure system satisfies '{req['requirement_text']}'",
                category=strategy["selected_types"][0] if strategy["selected_types"] else "SYSTEM",
                priority="P0",
                preconditions=["Target system is reachable", "Test environment initialized"],
                steps=[f"Execute action for {req['requirement_text']}", "Inspect system state"],
                expected_result=criteria_str,
            ))
            c_idx += 1

        # 2. P1 Negative / Boundary Path
        t_id = f"tc_{task_id[:6]}_{c_idx:02d}"
        cases.append(TestCaseModel(
            test_id=t_id,
            title=f"Boundary & Invalid Input verification for {target}",
            purpose="Ensure system rejects invalid inputs and missing parameters cleanly",
            category="SANITY",
            priority="P1",
            preconditions=["System is running in safe mode"],
            steps=["Provide empty / malformed input payload", "Check that system does not crash"],
            expected_result="System returns handled error or rejection, zero crash",
        ))
        c_idx += 1

        # 3. P2 Timeout & Concurrency / Recovery if deep
        if strategy.get("depth") in ("standard", "deep"):
            t_id = f"tc_{task_id[:6]}_{c_idx:02d}"
            cases.append(TestCaseModel(
                test_id=t_id,
                title=f"Timeout & Resource Cleanup verification for {target}",
                purpose="Ensure test runs finish within bounded timeout and release resources",
                category="RECOVERY",
                priority="P2",
                preconditions=["Resource lock is active"],
                steps=["Simulate bounded operation", "Release resource locks"],
                expected_result="Operation completes within timeout; locks released cleanly",
            ))
            c_idx += 1

        return cases


# ─────────────────────────────────────────────────────────────────────
# 6. Fixture Manager
# ─────────────────────────────────────────────────────────────────────

class FixtureManager:
    """Manages isolated test environments, temp folders, and synthetic datasets with guaranteed cleanup."""

    def __init__(self, db: Optional[TestingQADB] = None):
        self.db = db
        self._active_fixtures: List[Dict[str, Any]] = []

    def create_temp_dir(self, prefix: str = "nova_qa_") -> Path:
        p = Path(tempfile.mkdtemp(prefix=prefix))
        fix_id = f"fix_{uuid.uuid4().hex[:8]}"
        info = {
            "fixture_id": fix_id,
            "name": p.name,
            "fixture_type": "directory",
            "path": str(p),
            "is_sanitized": True,
            "cleanup_required": True,
        }
        self._active_fixtures.append(info)
        if self.db:
            self.db.record_fixture(fix_id, p.name, "directory", str(p))
        return p

    def create_test_file(self, directory: Path, filename: str, content: str = "") -> Path:
        file_path = directory / filename
        file_path.write_text(_scrub_secrets(content), encoding="utf-8")
        fix_id = f"fix_{uuid.uuid4().hex[:8]}"
        info = {
            "fixture_id": fix_id,
            "name": filename,
            "fixture_type": "file",
            "path": str(file_path),
            "is_sanitized": True,
            "cleanup_required": True,
        }
        self._active_fixtures.append(info)
        if self.db:
            self.db.record_fixture(fix_id, filename, "file", str(file_path))
        return file_path

    def cleanup_all(self) -> None:
        """Remove all tracked fixtures safely."""
        for fix in self._active_fixtures:
            path = Path(fix["path"])
            try:
                if path.is_file() or path.is_symlink():
                    path.unlink(missing_ok=True)
                elif path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                if self.db:
                    self.db.mark_fixture_cleaned(fix["fixture_id"])
            except Exception as e:
                logger.warning(f"[FIXTURE_CLEANUP] Could not remove {path}: {e}")
        self._active_fixtures.clear()


# ─────────────────────────────────────────────────────────────────────
# 7. Test Execution Engine & Output Verification
# ─────────────────────────────────────────────────────────────────────

class TestExecutionEngine:
    """Executes real test commands deterministically, bounds timeouts, and captures full logs."""

    @classmethod
    def execute_command(
        cls,
        command: str,
        cwd: Optional[str] = None,
        timeout: float = 30.0,
    ) -> Dict[str, Any]:
        start = time.time()
        try:
            # Use shell=True on Windows for builtins/bat/ps1, shell=False otherwise
            res = subprocess.run(
                command,
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                shell=(platform.system() == "Windows"),
            )
            duration = (time.time() - start) * 1000.0
            return {
                "exit_code": res.returncode,
                "stdout": _scrub_secrets(res.stdout),
                "stderr": _scrub_secrets(res.stderr),
                "duration_ms": duration,
                "timed_out": False,
                "error": None,
            }
        except subprocess.TimeoutExpired:
            duration = (time.time() - start) * 1000.0
            return {
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Command timed out after {timeout} seconds",
                "duration_ms": duration,
                "timed_out": True,
                "error": "TIMEOUT",
            }
        except Exception as e:
            duration = (time.time() - start) * 1000.0
            return {
                "exit_code": -1,
                "stdout": "",
                "stderr": _scrub_secrets(str(e)),
                "duration_ms": duration,
                "timed_out": False,
                "error": str(e),
            }


# ─────────────────────────────────────────────────────────────────────
# 8. Evidence Collector & Failure Classifier
# ─────────────────────────────────────────────────────────────────────

class EvidenceCollector:
    """Gathers tangible, verifiable proof for every test assertion without trusting self-claims."""

    @classmethod
    def evaluate_acceptance(
        cls,
        expected: str,
        actual: str,
        exit_code: int,
        evidence_dict: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, float, List[str]]:
        reasons = []
        confidence = 1.0

        # No False Green Rule: exit code 0 is required but not sufficient
        if exit_code != 0:
            reasons.append(f"Process exit code was non-zero ({exit_code})")
            return False, 0.0, reasons

        # Inspect tangible evidence if provided
        if evidence_dict:
            # Physical file check
            if "file_path" in evidence_dict:
                p = Path(evidence_dict["file_path"])
                if not p.exists():
                    reasons.append(f"Claimed output file does not physically exist: {p}")
                    return False, 0.0, reasons
                if "min_size" in evidence_dict and p.stat().st_size < evidence_dict["min_size"]:
                    reasons.append(f"Claimed output file is smaller than expected size: {p.stat().st_size} bytes")
                    return False, 0.0, reasons

            # Browser tab constraint check
            if "tab_count" in evidence_dict:
                if evidence_dict["tab_count"] > evidence_dict.get("expected_tab_count", 1):
                    reasons.append(f"Tab violation: expected {evidence_dict.get('expected_tab_count', 1)} tab(s), observed {evidence_dict['tab_count']}")
                    return False, 0.0, reasons

            # Database verification
            if "rows_affected" in evidence_dict and evidence_dict["rows_affected"] == 0 and evidence_dict.get("expect_mutation", True):
                reasons.append("Database reported 0 rows affected on expected mutation")
                return False, 0.0, reasons

        # If actual text is completely empty but expected result requires content
        if expected and not actual.strip() and not evidence_dict:
            reasons.append("Actual execution output is empty")
            return False, 0.5, reasons

        return True, confidence, reasons


class FailureClassifier:
    """Classifies root cause layer: PRODUCT_BUG vs TEST_BUG vs ENVIRONMENT_FAILURE vs FLAKY."""

    @classmethod
    def classify(
        cls,
        exit_code: int,
        stderr: str,
        stdout: str,
        is_flaky: bool = False,
        timed_out: bool = False,
    ) -> FailureClassification:
        if timed_out:
            return FailureClassification.TIMEOUT
        if is_flaky:
            return FailureClassification.FLAKY

        err_text = (stderr + " " + stdout).lower()

        # Environment issues
        if any(e in err_text for e in ["connection refused", "econnrefused", "no such device", "out of memory", "disk full", "enospc"]):
            return FailureClassification.ENVIRONMENT_FAILURE

        # Dependency issues
        if any(e in err_text for e in ["modulenotfounderror", "importerror", "cannot find module", "command not found", "is not recognized as an internal"]):
            return FailureClassification.DEPENDENCY_FAILURE

        # Test script syntax / assertion in test itself
        if any(e in err_text for e in ["fixture '", "pytest: error", "invalid test case", "syntaxerror:"]):
            return FailureClassification.TEST_BUG

        # Real product failure
        if any(e in err_text for e in ["assertionerror", "indexerror", "keyerror", "valueerror", "typeerror", "nullpointerexception", "zerodivisionerror"]):
            return FailureClassification.PRODUCT_BUG

        if exit_code != 0:
            return FailureClassification.PRODUCT_BUG

        return FailureClassification.UNKNOWN


# ─────────────────────────────────────────────────────────────────────
# 9. Failure Reproducer, Bug Reporter & Regression Runner
# ─────────────────────────────────────────────────────────────────────

class FailureReproducer:
    """Attempts bounded reruns of failing tests to measure reproduction stability."""

    @classmethod
    def reproduce(
        cls,
        runner_fn: Callable[[], Dict[str, Any]],
        max_attempts: int = 3,
    ) -> Dict[str, Any]:
        results = []
        for i in range(max_attempts):
            res = runner_fn()
            results.append(res)
            # Brief pause between reproduction attempts
            time.sleep(0.05)

        fail_count = sum(1 for r in results if not r.get("success", False))
        reproducibility = "not_reproducible"
        if fail_count == max_attempts:
            reproducibility = "always"
        elif fail_count > 0:
            reproducibility = "intermittent"

        return {
            "attempts": max_attempts,
            "fail_count": fail_count,
            "reproducibility": reproducibility,
            "is_flaky": (reproducibility == "intermittent"),
            "runs": results,
        }


class BugReporter:
    """Produces structured, actionable defect reports for handoff to Developer Agent."""

    @classmethod
    def create_report(
        cls,
        task_id: str,
        test_case: TestCaseModel,
        classification: FailureClassification,
        repro_info: Dict[str, Any],
        evidence: List[Dict[str, Any]],
    ) -> BugReportModel:
        bug_id = f"bug_{uuid.uuid4().hex[:8]}"

        severity = BugSeverity.HIGH.value
        if classification in (FailureClassification.ENVIRONMENT_FAILURE, FailureClassification.DEPENDENCY_FAILURE):
            severity = BugSeverity.MEDIUM.value
        elif test_case.priority == "P0":
            severity = BugSeverity.CRITICAL.value

        summary = f"[{classification.value}] {test_case.title}"
        actual = test_case.actual_result or test_case.error_message or "Expected behavior did not occur"

        return BugReportModel(
            bug_id=bug_id,
            summary=summary,
            severity=severity,
            priority=test_case.priority,
            environment=platform.platform(),
            preconditions="; ".join(test_case.preconditions),
            steps=test_case.steps,
            expected=test_case.expected_result,
            actual=actual,
            reproducibility=repro_info.get("reproducibility", "always"),
            evidence=evidence,
            suspected_layer=classification.value.lower(),
            suspected_root_cause=f"Classification: {classification.value}. Fail rate: {repro_info.get('fail_count', 1)}/{repro_info.get('attempts', 1)}",
            workaround="Investigate dependencies or consult Developer Agent for patch",
            affected_component=test_case.category,
            task_id=task_id,
            test_id=test_case.test_id,
        )


class RegressionRunner:
    """Re-executes specific targeted tests and broader regression suites after a fix."""

    @classmethod
    def verify_bug_fix(
        cls,
        bug_id: str,
        test_fn: Callable[[], Dict[str, Any]],
        broader_tests: Optional[List[Callable[[], Dict[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        # 1. Rerun direct test
        direct_result = test_fn()
        direct_pass = direct_result.get("success", False)

        broader_passed = 0
        broader_failed = 0
        if broader_tests and direct_pass:
            for fn in broader_tests:
                res = fn()
                if res.get("success", False):
                    broader_passed += 1
                else:
                    broader_failed += 1

        verdict = "REGRESSION_PASSED" if (direct_pass and broader_failed == 0) else "REGRESSION_FAILED"
        return {
            "bug_id": bug_id,
            "direct_passed": direct_pass,
            "broader_passed": broader_passed,
            "broader_failed": broader_failed,
            "verdict": verdict,
        }


# ─────────────────────────────────────────────────────────────────────
# 10. Core Testing / QA Agent Implementation
# ─────────────────────────────────────────────────────────────────────

class TestingQAAgent:
    """
    Nova Testing / QA Specialist Agent.
    Executes the 20-state Quality Assurance lifecycle autonomously.
    """
    __test__ = False

    def __init__(self, db: Optional[TestingQADB] = None):
        self.db = db or get_testing_qa_db()
        self.fixture_mgr = FixtureManager(db=self.db)
        self._cancelled_tasks: set[str] = set()
        self._lock = threading.Lock()

    def cancel_task(self, task_id: str) -> None:
        with self._lock:
            self._cancelled_tasks.add(task_id)

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._cancelled_tasks

    def execute_contract(self, contract: QATaskContract) -> QATaskResult:
        """Main autonomous entrypoint for executing a QA Task Contract."""
        task_id = contract.task_id
        start_time = time.time()
        result = QATaskResult(task_id=task_id)

        # 1. RECEIVED & DB Register
        self.db.create_task(
            task_id=task_id,
            goal_id=contract.goal_id,
            objective=contract.objective,
            test_scope=contract.test_scope,
            system_under_test=contract.system_under_test,
            test_type=contract.test_type,
            test_depth=contract.test_depth,
        )

        try:
            # 2. VALIDATING_TARGET
            self._transition(task_id, QATaskState.VALIDATING_TARGET, "Validating test target and parameters", 0.05)
            if not contract.system_under_test or not contract.objective:
                return self._fail_task(task_id, result, "Contract missing system_under_test or objective", start_time)

            if self.is_cancelled(task_id):
                return self._cancel_task(task_id, result, start_time)

            # 3. INSPECTING_ENV
            self._transition(task_id, QATaskState.INSPECTING_ENV, "Inspecting host and test environment", 0.10)
            env_profile = EnvironmentInspector.inspect()
            prof_id = f"prof_{uuid.uuid4().hex[:8]}"
            self.db.save_environment_profile(
                profile_id=prof_id,
                os_name=env_profile["os_name"],
                os_version=env_profile["os_version"],
                python_version=env_profile["python_version"],
                node_version=env_profile["node_version"],
                active_ports=env_profile["active_ports"],
                git_commit=env_profile["git_commit"],
                git_branch=env_profile["git_branch"],
            )

            # 4. DETERMINING_STRATEGY & MAPPING REQUIREMENTS
            self._transition(task_id, QATaskState.DETERMINING_STRATEGY, "Determining test strategy and mapping requirements", 0.20)
            reqs = contract.requirements if contract.requirements else [contract.objective]
            strategy = TestStrategyEngine.formulate_strategy(
                scope=contract.test_scope,
                target=contract.system_under_test,
                requirements=reqs,
                risk_level=contract.risk_level,
                requested_type=contract.test_type,
            )
            mapped_reqs = RequirementMapper.map_requirements(reqs)

            # 5. GENERATING_CASES
            self._transition(task_id, QATaskState.GENERATING_CASES, "Generating and prioritizing test cases", 0.30)
            plan_id = f"plan_{uuid.uuid4().hex[:8]}"
            test_cases = TestCaseEngine.generate_test_cases(
                task_id=task_id,
                plan_id=plan_id,
                target=contract.system_under_test,
                strategy=strategy,
                mapped_reqs=mapped_reqs,
            )
            if contract.test_command:
                # Report one actually executed suite, not fabricated per-feature
                # case results from repeatedly printing a success message.
                test_cases = [TestCaseModel(
                    test_id=f"tc_{task_id}_suite", title="Project test suite",
                    category="INTEGRATION", priority="P0",
                    inputs={"command": contract.test_command, "cwd": contract.test_cwd},
                    expected_result="A real test suite passes with non-empty execution evidence",
                )]
            if not test_cases or any(not case.inputs.get("command") for case in test_cases):
                return self._fail_task(task_id, result,
                    "No executable tests supplied; requirements alone are not test evidence", start_time)

            counts = {
                "total": len(test_cases),
                "P0": sum(1 for c in test_cases if c.priority == "P0"),
                "P1": sum(1 for c in test_cases if c.priority == "P1"),
                "P2": sum(1 for c in test_cases if c.priority == "P2"),
                "P3": sum(1 for c in test_cases if c.priority == "P3"),
            }
            self.db.save_test_plan(plan_id, task_id, strategy["rationale"], contract.system_under_test, env_profile, counts)
            for c in test_cases:
                self.db.record_test_case(
                    c.test_id, plan_id, task_id, c.title, c.purpose, c.category, c.priority,
                    c.preconditions, c.inputs, c.steps, c.expected_result
                )

            result.test_plan = {
                "plan_id": plan_id,
                "strategy": strategy,
                "total_cases": len(test_cases),
                "environment": env_profile,
            }

            if self.is_cancelled(task_id):
                return self._cancel_task(task_id, result, start_time)

            # 6. EXECUTING TESTS & OBSERVING
            self._transition(task_id, QATaskState.EXECUTING, "Executing test cases and collecting real evidence", 0.40)
            executed_count = 0
            passed_count = 0
            failed_count = 0
            flaky_count = 0

            # Acquire lock on test resource
            lock_key = f"qa_res_{contract.system_under_test}"
            self.db.acquire_resource_lock(lock_key, task_id, ttl_seconds=contract.timeout + 10.0)

            for i, tc in enumerate(test_cases):
                if self.is_cancelled(task_id):
                    self.db.release_resource_lock(lock_key, task_id)
                    return self._cancel_task(task_id, result, start_time)

                tc_start = time.time()
                # Run deterministic simulation / command for the test
                # If inputs specify a command, run it; otherwise execute target check
                cmd = tc.inputs["command"]
                exec_res = TestExecutionEngine.execute_command(cmd, cwd=tc.inputs.get("cwd") or None, timeout=contract.timeout)
                tc.duration_ms = exec_res["duration_ms"]

                # Record execution in DB
                exec_id = f"exec_{uuid.uuid4().hex[:8]}"
                self.db.record_test_execution(
                    execution_id=exec_id,
                    test_id=tc.test_id,
                    task_id=task_id,
                    run_number=1,
                    command=cmd,
                    exit_code=exec_res["exit_code"],
                    stdout=exec_res["stdout"],
                    stderr=exec_res["stderr"],
                    duration_ms=exec_res["duration_ms"],
                    status="COMPLETED",
                )

                # Check evidence
                is_pass, conf, reasons = EvidenceCollector.evaluate_acceptance(
                    expected=tc.expected_result,
                    actual=exec_res["stdout"],
                    exit_code=exec_res["exit_code"],
                    evidence_dict=tc.inputs.get("evidence"),
                )
                if contract.test_command:
                    # A successful shell command with zero tests is not QA.
                    counts = re.findall(r"(?:#|ℹ) pass (\d+)|(\d+)\s+passed", exec_res["stdout"])
                    if not any(int(a or b) > 0 for a, b in counts):
                        is_pass, conf = False, 0.0
                        reasons.append("No passing tests observed in test-runner output")

                # Check flakiness
                sig = f"{tc.category}:{tc.title}"
                flakiness_score = self.db.record_flaky_test(sig, passed=is_pass)
                if flakiness_score >= contract.retry_policy.get("flaky_threshold", 0.3):
                    tc.is_flaky = True
                    flaky_count += 1

                if is_pass:
                    tc.status = "PASS"
                    tc.actual_result = exec_res["stdout"] or "Execution passed criteria"
                    passed_count += 1
                else:
                    tc.status = "FAIL"
                    tc.error_message = "; ".join(reasons)
                    failed_count += 1

                    # Classify failure
                    classification = FailureClassifier.classify(
                        exit_code=exec_res["exit_code"],
                        stderr=exec_res["stderr"],
                        stdout=exec_res["stdout"],
                        is_flaky=tc.is_flaky,
                        timed_out=exec_res.get("timed_out", False),
                    )
                    tc.failure_classification = classification.value

                    # Reproduce failure
                    repro = FailureReproducer.reproduce(lambda: TestExecutionEngine.execute_command(cmd, cwd=tc.inputs.get("cwd") or None, timeout=10.0), max_attempts=2)
                    bug_report = BugReporter.create_report(
                        task_id=task_id,
                        test_case=tc,
                        classification=classification,
                        repro_info=repro,
                        evidence=[{"type": "stderr", "data": exec_res["stderr"]}],
                    )
                    result.failures.append(bug_report.to_dict())
                    result.root_causes.append(f"{tc.test_id}: {classification.value} - {tc.error_message}")

                    self.db.record_bug_report(
                        bug_id=bug_report.bug_id,
                        task_id=task_id,
                        test_id=tc.test_id,
                        summary=bug_report.summary,
                        severity=bug_report.severity,
                        priority=bug_report.priority,
                        steps=bug_report.steps,
                        expected=bug_report.expected,
                        actual=bug_report.actual,
                        reproducibility=bug_report.reproducibility,
                        suspected_layer=bug_report.suspected_layer,
                        suspected_root_cause=bug_report.suspected_root_cause,
                    )

                # Record tangible evidence
                ev_id = f"ev_{uuid.uuid4().hex[:8]}"
                ev_data = {
                    "exit_code": exec_res["exit_code"],
                    "stdout": exec_res["stdout"][:200],
                    "status": tc.status,
                    "reasons": reasons,
                }
                self.db.record_evidence(ev_id, task_id, tc.test_id, "command_output", "TestExecutionEngine", ev_data, confidence=conf)
                result.evidence.append({"evidence_id": ev_id, "test_id": tc.test_id, "data": ev_data})

                self.db.update_test_case(tc.test_id, tc.status, tc.actual_result, tc.duration_ms, tc.is_flaky, tc.retry_count)
                executed_count += 1
                progress = 0.40 + (0.40 * (executed_count / len(test_cases)))
                self._transition(task_id, QATaskState.EXECUTING, f"Completed {executed_count}/{len(test_cases)} tests", progress)

            # Release lock
            self.db.release_resource_lock(lock_key, task_id)

            # 7. CLEANING_RESOURCES
            self._transition(task_id, QATaskState.CLEANING_RESOURCES, "Cleaning up temporary fixtures and test resources", 0.90)
            self.fixture_mgr.cleanup_all()

            # 8. EVALUATING_VERDICT
            total = len(test_cases)
            if failed_count == 0:
                final_verdict = TestVerdict.PASS.value if flaky_count == 0 else TestVerdict.PASS_WITH_WARNINGS.value
                confidence = 1.0 if flaky_count == 0 else 0.85
            else:
                final_verdict = TestVerdict.FAIL.value
                confidence = 0.95

            duration_ms = (time.time() - start_time) * 1000.0

            result.executed_tests = executed_count
            result.passed = passed_count
            result.failed = failed_count
            result.flaky = flaky_count
            result.final_verdict = final_verdict
            result.confidence = confidence
            result.duration_ms = duration_ms
            result.test_cases = [c.to_dict() for c in test_cases]
            result.coverage_summary = {
                "total_cases": total,
                "pass_rate": round((passed_count / max(total, 1)) * 100.0, 1),
                "categories": list(set(c.category for c in test_cases)),
            }
            result.verification = {
                "verified": (final_verdict in (TestVerdict.PASS.value, TestVerdict.PASS_WITH_WARNINGS.value)),
                "verdict": final_verdict,
                "evidence_count": len(result.evidence),
                "independent_oracle": "EvidenceCollector + Physical Inspection",
            }

            self.db.update_task_state(
                task_id=task_id,
                status=QATaskState.SUCCEEDED.value if failed_count == 0 else QATaskState.FAILED.value,
                current_step="QA evaluation complete",
                progress=1.0,
                final_verdict=final_verdict,
                confidence=confidence,
                counts={"total": total, "passed": passed_count, "failed": failed_count, "skipped": 0, "flaky": flaky_count},
            )

            result.status = "SUCCEEDED" if failed_count == 0 else "FAILED"
            result.current_step = "Completed"
            return result

        except Exception as e:
            logger.exception(f"[QA_AGENT] Unexpected failure during task {task_id}: {e}")
            self.fixture_mgr.cleanup_all()
            return self._fail_task(task_id, result, str(e), start_time)

    def _transition(self, task_id: str, state: QATaskState, step: str, progress: float) -> None:
        self.db.update_task_state(task_id, state.value, current_step=step, progress=progress)

    def _fail_task(self, task_id: str, result: QATaskResult, reason: str, start_time: float) -> QATaskResult:
        duration_ms = (time.time() - start_time) * 1000.0
        result.status = "FAILED"
        result.final_verdict = TestVerdict.FAIL.value
        result.confidence = 0.0
        result.failures.append({"error": reason})
        result.duration_ms = duration_ms
        self.db.update_task_state(
            task_id, QATaskState.FAILED.value,
            current_step=f"Failed: {reason}",
            progress=1.0,
            final_verdict=TestVerdict.FAIL.value,
            confidence=0.0
        )
        return result

    def _cancel_task(self, task_id: str, result: QATaskResult, start_time: float) -> QATaskResult:
        duration_ms = (time.time() - start_time) * 1000.0
        self.fixture_mgr.cleanup_all()
        result.status = "CANCELLED"
        result.final_verdict = TestVerdict.BLOCKED.value
        result.duration_ms = duration_ms
        self.db.update_task_state(
            task_id, QATaskState.CANCELLED.value,
            current_step="Task cancelled",
            progress=1.0,
            final_verdict=TestVerdict.BLOCKED.value
        )
        return result


# ─────────────────────────────────────────────────────────────────────
# 11. Registry Adapter Bridge
# ─────────────────────────────────────────────────────────────────────

def testing_qa_adapter(packet: Any) -> Dict[str, Any]:
    """
    Standard Nova AgentRegistry adapter bridge for testing_qa_agent.
    Consumes AgentAssignmentPacket or dict and returns standard dictionary result.
    """
    agent = TestingQAAgent()
    def field(name, default):
        value = packet.get(name) if isinstance(packet, dict) else getattr(packet, name, None)
        return default if value is None else value

    task_id = field("task_id", f"qa_{uuid.uuid4().hex[:8]}")
    goal_id = field("goal_id", "goal_qa")
    goal    = field("goal", "Run QA evaluation")
    subgoal = field("subgoal", "")
    context = field("context", {})

    contract = QATaskContract(
        task_id=task_id,
        goal_id=goal_id,
        objective=subgoal or goal or "QA Verification",
        test_scope=context.get("test_scope", "standard"),
        system_under_test=context.get("system_under_test") or context.get("target") or "nova_system",
        test_type=context.get("test_type", "SYSTEM"),
        test_depth=context.get("test_depth", "standard"),
        requirements=context.get("requirements") or [goal],
        acceptance_criteria=context.get("acceptance_criteria") or [],
        test_command=context.get("test_command", ""),
        test_cwd=context.get("test_cwd", ""),
        risk_level=field("risk_level", "LOW"),
        timeout=float(field("timeout", 60.0)),
    )

    result = agent.execute_contract(contract)

    return {
        "success": (result.final_verdict in (TestVerdict.PASS.value, TestVerdict.PASS_WITH_WARNINGS.value)),
        "task_id": result.task_id,
        "status": result.status,
        "final_verdict": result.final_verdict,
        "confidence": result.confidence,
        "tests_total": result.executed_tests,
        "passed": result.passed,
        "failed": result.failed,
        "flaky": result.flaky,
        "failures": result.failures,
        "evidence": result.evidence,
        "verification_status": "VERIFIED" if result.final_verdict in (TestVerdict.PASS.value, TestVerdict.PASS_WITH_WARNINGS.value) else "UNVERIFIED",
        "duration_ms": result.duration_ms,
        "artifacts": result.artifacts,
    }
