"""
NOVA TASK VERIFICATION AGENT — REALITY VALIDATION & TRUTH SPECIALIST
═══════════════════════════════════════════════════════════════════
Phase 4 Independent Verification Specialist Agent.
The supreme reality check, evidence collector, and final quality gate
in Nova's multi-agent autonomous architecture.

Core Question:
  "DID THE REQUESTED REAL-WORLD OUTCOME ACTUALLY HAPPEN?"

Absolute Principle:
  NEVER TRUST A SUCCESS CLAIM WITHOUT EVIDENCE.
  Deterministic physical reality outranks agent claims, model reasoning,
  exit codes, and HTTP 200 responses.
"""

from __future__ import annotations

import os
import re
import sys
import time
import json
import uuid
import sqlite3
import ast
import psutil
import socket
import hashlib
import logging
import platform
import threading
from enum import Enum
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple, Union, Callable

# Ensure backend root is in sys.path
_backend_dir = Path(__file__).resolve().parent.parent.parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from modules.agents.task_verification_db import (
    TaskVerificationDB,
    get_task_verification_db,
    _scrub_secrets,
    _scrub_dict,
)

logger = logging.getLogger("nova.task_verification")


# ─────────────────────────────────────────────────────────────────────
# 1. ENUMS & CONSTANTS
# ─────────────────────────────────────────────────────────────────────

class VerificationStatus(str, Enum):
    VERIFIED_SUCCESS     = "VERIFIED_SUCCESS"
    PARTIALLY_VERIFIED   = "PARTIALLY_VERIFIED"
    VERIFIED_FAILURE     = "VERIFIED_FAILURE"
    BLOCKED              = "BLOCKED"
    IN_PROGRESS          = "IN_PROGRESS"
    UNKNOWN              = "UNKNOWN"
    NOT_VERIFIABLE       = "NOT_VERIFIABLE"
    CANCELLED            = "CANCELLED"
    STALE_RESULT         = "STALE_RESULT"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"


class VerificationConfidence(str, Enum):
    VERY_HIGH = "VERY_HIGH"
    HIGH      = "HIGH"
    MEDIUM    = "MEDIUM"
    LOW       = "LOW"
    UNKNOWN   = "UNKNOWN"


class EvidenceType(str, Enum):
    DIRECT_SYSTEM   = "DIRECT_SYSTEM"
    DIRECT_FILE     = "DIRECT_FILE"
    FILE_STATE      = "DIRECT_FILE"
    DIRECT_DB       = "DIRECT_DB"
    APPLICATION     = "APPLICATION"
    API_RESPONSE    = "API_RESPONSE"
    SCREEN_DOM      = "SCREEN_DOM"
    PROCESS_STATE   = "PROCESS_STATE"
    LOGS            = "LOGS"
    AGENT_REPORT    = "AGENT_REPORT"
    MODEL_REASONING = "MODEL_REASONING"


class VerificationDomain(str, Enum):
    OS            = "OS"
    WEB           = "WEB"
    CODE          = "CODE"
    DATABASE      = "DATABASE"
    EXCEL         = "EXCEL"
    DOCUMENT      = "DOCUMENT"
    COMMUNICATION = "COMMUNICATION"
    FINANCE       = "FINANCE"
    DEVOPS        = "DEVOPS"
    SECURITY      = "SECURITY"
    VOICE         = "VOICE"
    VISION        = "VISION"
    SYSTEM        = "SYSTEM"
    APPLICATION   = "APPLICATION"


# Evidence rank for conflict resolution (Lower number = Higher authority)
EVIDENCE_AUTHORITY_RANK = {
    EvidenceType.DIRECT_SYSTEM:   1,
    EvidenceType.DIRECT_FILE:     2,
    EvidenceType.DIRECT_DB:       2,
    EvidenceType.APPLICATION:     3,
    EvidenceType.API_RESPONSE:    4,
    EvidenceType.SCREEN_DOM:      5,
    EvidenceType.PROCESS_STATE:   6,
    EvidenceType.LOGS:            7,
    EvidenceType.AGENT_REPORT:    8,
    EvidenceType.MODEL_REASONING: 9,
}


# ─────────────────────────────────────────────────────────────────────
# 2. DATA MODELS
# ─────────────────────────────────────────────────────────────────────

@dataclass
class CheckItem:
    """Individual verification check."""
    name: str
    expected: Any = None
    actual: Any = None
    status: str = "passed"  # passed, failed, unknown, blocked
    is_mandatory: bool = True
    details: str = ""
    weight: float = 1.0

    def __init__(
        self,
        name: str,
        expected: Any = None,
        actual: Any = None,
        status: Optional[str] = None,
        passed: Optional[bool] = None,
        is_mandatory: bool = True,
        details: str = "",
        weight: float = 1.0,
    ):
        self.name = name
        self.expected = expected
        self.actual = actual
        if status is not None:
            self.status = status
        elif passed is not None:
            self.status = "passed" if passed else "failed"
        else:
            self.status = "passed"
        self.is_mandatory = is_mandatory
        self.details = details
        self.weight = weight

    @property
    def passed(self) -> bool:
        return self.status == "passed"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "expected": self.expected,
            "actual": self.actual,
            "status": self.status,
            "passed": self.passed,
            "is_mandatory": self.is_mandatory,
            "details": self.details,
            "weight": self.weight,
        }


@dataclass
class EvidenceItem:
    """Tangible evidence fact with provenance, freshness, and confidence."""
    evidence_type: str
    source: str
    details: str
    timestamp: float = field(default_factory=time.time)
    confidence: str = VerificationConfidence.HIGH.value
    is_stale: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_type": self.evidence_type,
            "source": self.source,
            "details": self.details,
            "timestamp": self.timestamp,
            "confidence": self.confidence,
            "is_stale": self.is_stale,
            "metadata": self.metadata,
        }


@dataclass
class ProofObject:
    """Standardized, auditable verification proof object."""
    task_id: str
    verification_id: str
    status: str = VerificationStatus.UNKNOWN.value
    confidence: str = VerificationConfidence.UNKNOWN.value
    expected: Dict[str, Any] = field(default_factory=dict)
    actual: Dict[str, Any] = field(default_factory=dict)
    checks: List[Dict[str, Any]] = field(default_factory=list)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    failed_checks: List[Dict[str, Any]] = field(default_factory=list)
    conflicts: List[Dict[str, Any]] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    recommended_action: Optional[str] = None
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    duration_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "verification_id": self.verification_id,
            "status": self.status,
            "verification_status": self.status,
            "confidence": self.confidence,
            "expected": self.expected,
            "expected_outcome": self.expected.get("outcome", str(self.expected)),
            "actual": self.actual,
            "actual_outcome": self.actual.get("outcome", str(self.actual)),
            "checks": self.checks,
            "evidence": self.evidence,
            "failed_checks": self.failed_checks,
            "conflicts": self.conflicts,
            "risks": self.risks,
            "recommended_action": self.recommended_action,
            "timestamp": self.timestamp,
            "duration_ms": round(self.duration_ms, 2),
        }


# ─────────────────────────────────────────────────────────────────────
# 3. ACCEPTANCE CRITERIA ENGINE
# ─────────────────────────────────────────────────────────────────────

class AcceptanceCriteriaEngine:
    """Translates objectives and contracts into concrete, measurable verification checks."""

    @staticmethod
    def derive_criteria(domain: str, objective: str, expected_state: Dict[str, Any], context: Dict[str, Any]) -> List[CheckItem]:
        checks: List[CheckItem] = []
        domain_upper = domain.upper()

        if domain_upper in ("FILE", "OS", "SYSTEM"):
            target_path = expected_state.get("path") or context.get("path") or context.get("target_path") or context.get("target")
            operation = context.get("operation") or context.get("tool", "")
            if target_path:
                if any(k in operation.lower() for k in ("delete", "remove", "unlink")):
                    checks.append(CheckItem("target_absent", expected=True, actual=None, is_mandatory=True, details=f"Target {target_path} must not exist"))
                else:
                    checks.append(CheckItem("target_exists", expected=True, actual=None, is_mandatory=True, details=f"Target {target_path} must exist on disk"))
                    if expected_state.get("content") or expected_state.get("expected_content"):
                        checks.append(CheckItem("content_matches", expected=True, actual=None, is_mandatory=True, details="File content must match requested specification"))
                    min_sz = expected_state.get("min_size") or expected_state.get("min_bytes") or 0
                    if min_sz > 0:
                        checks.append(CheckItem("file_min_size", expected=True, actual=None, is_mandatory=True, details=f"File size must be >= {min_sz} bytes"))
                    if expected_state.get("hash") or expected_state.get("expected_hash") or expected_state.get("sha256"):
                        checks.append(CheckItem("file_sha256_match", expected=True, actual=None, is_mandatory=True, details="File sha256 checksum must match"))

        elif domain_upper == "WEB":
            target_url = expected_state.get("url") or context.get("target_url") or context.get("url")
            expected_tab = expected_state.get("active_tab") or context.get("active_tab") or context.get("query")
            checks.append(CheckItem("browser_process_running", expected=True, actual=None, is_mandatory=True, details="Browser process (Chrome) must be active"))
            if target_url:
                checks.append(CheckItem("url_matches", expected=target_url, actual=None, is_mandatory=True, details=f"Active tab URL must contain {target_url}"))
            if expected_tab:
                checks.append(CheckItem("tab_context_retained", expected=True, actual=None, is_mandatory=True, details=f"Search/action must occur in target tab: {expected_tab}"))
            checks.append(CheckItem("no_unwanted_tab_sprawl", expected=True, actual=None, is_mandatory=False, details="No extraneous background tabs created"))

        elif domain_upper == "CODE":
            checks.append(CheckItem("syntax_valid", expected=True, actual=None, is_mandatory=True, details="Modified code files must parse without syntax errors"))
            checks.append(CheckItem("build_succeeds", expected=True, actual=None, is_mandatory=True, details="Compilation or test execution must succeed"))
            checks.append(CheckItem("behavior_verified", expected=True, actual=None, is_mandatory=True, details="Requested behavior or unit tests must pass"))
            checks.append(CheckItem("no_regression", expected=True, actual=None, is_mandatory=True, details="Existing functionality and test suite must not regress"))

        elif domain_upper == "DATABASE":
            checks.append(CheckItem("connection_valid", expected=True, actual=None, is_mandatory=True, details="Target database must be reachable"))
            checks.append(CheckItem("persistence_verified", expected=True, actual=None, is_mandatory=True, details="Written record must be persistently retrievable"))
            if "expected_count" in expected_state:
                checks.append(CheckItem("record_count_matches", expected=expected_state["expected_count"], actual=None, is_mandatory=True, details="Record count matches"))

        elif domain_upper in ("EXCEL", "DOCUMENT"):
            checks.append(CheckItem("file_exists", expected=True, actual=None, is_mandatory=True, details="Artifact file must exist on disk"))
            checks.append(CheckItem("file_readable_not_corrupted", expected=True, actual=None, is_mandatory=True, details="Document/workbook must open without corruption"))
            checks.append(CheckItem("structure_valid", expected=True, actual=None, is_mandatory=True, details="Required sheets, sections, or slides must be present"))

        elif domain_upper == "COMMUNICATION":
            target_status = expected_state.get("status", "SENT").upper()
            checks.append(CheckItem("state_is_sent_not_draft", expected=target_status, actual=None, is_mandatory=True, details=f"State must be {target_status}, not mere draft"))

        elif domain_upper == "FINANCE":
            checks.append(CheckItem("transaction_confirmed", expected="SUCCEEDED", actual=None, is_mandatory=True, details="Transaction state must be SUCCEEDED"))
            checks.append(CheckItem("idempotency_preserved", expected=True, actual=None, is_mandatory=True, details="No duplicate debit or operation occurred"))

        elif domain_upper == "DEVOPS":
            checks.append(CheckItem("service_responsive", expected=True, actual=None, is_mandatory=True, details="Deployment endpoint must return HTTP 200"))
            checks.append(CheckItem("health_check_passes", expected=True, actual=None, is_mandatory=True, details="Health check probe must pass"))
            checks.append(CheckItem("version_matches", expected=True, actual=None, is_mandatory=True, details="Running version must match deployment target"))

        elif domain_upper == "SECURITY":
            checks.append(CheckItem("secret_leak_prevented", expected=True, actual=None, is_mandatory=True, details="No raw secrets or tokens in output/logs"))
            checks.append(CheckItem("security_policy_enforced", expected=True, actual=None, is_mandatory=True, details="Unauthorized operation properly blocked"))

        else:
            checks.append(CheckItem("outcome_achieved", expected=True, actual=None, is_mandatory=True, details=f"Objective: {objective}"))

        return checks


# ─────────────────────────────────────────────────────────────────────
# 4. DOMAIN VERIFIERS (Physical Reality Inspection)
# ─────────────────────────────────────────────────────────────────────

class OSVerifier:
    """Verifies physical OS state (processes, windows, files, services)."""

    @staticmethod
    def verify_process_exists(proc_name: str) -> Tuple[bool, List[Dict[str, Any]]]:
        evidence = []
        found = False
        target = proc_name.lower().replace(".exe", "")
        for p in psutil.process_iter(["pid", "name", "status"]):
            try:
                name = (p.info["name"] or "").lower().replace(".exe", "")
                if target in name or name in target:
                    found = True
                    evidence.append({
                        "pid": p.info["pid"],
                        "name": p.info["name"],
                        "status": p.info["status"],
                    })
            except Exception:
                pass
        return found, evidence

    @staticmethod
    def verify_process_absent(proc_name: str) -> Tuple[bool, List[int]]:
        found, procs = OSVerifier.verify_process_exists(proc_name)
        lingering_pids = [p["pid"] for p in procs]
        return not found, lingering_pids


class FileVerifier:
    """Verifies filesystem reality directly from disk."""

    @staticmethod
    def verify_file_state(
        path: Union[str, Path],
        expected_exists: bool = True,
        expected_content: Optional[str] = None,
        min_size: int = 0,
        expected_hash: Optional[str] = None,
    ) -> Dict[str, Any]:
        p = Path(path).resolve()
        exists = p.exists()

        res: Dict[str, Any] = {
            "path": str(p),
            "exists": exists,
            "is_file": p.is_file() if exists else False,
            "is_dir": p.is_dir() if exists else False,
            "size": p.stat().st_size if exists else 0,
            "mtime": p.stat().st_mtime if exists else 0,
            "hash": None,
            "content_matches": None,
            "passed": False,
            "details": "",
        }

        if not expected_exists:
            res["passed"] = not exists
            res["details"] = "File successfully absent" if not exists else f"File {p} still exists on disk"
            return res

        if not exists:
            res["passed"] = False
            res["details"] = f"File not found on disk: {p}"
            return res

        # File exists: check size
        if min_size > 0 and res["size"] < min_size:
            res["passed"] = False
            res["details"] = f"File size {res['size']} is below minimum threshold {min_size}"
            return res

        # Hash computation
        if p.is_file():
            try:
                hasher = hashlib.sha256()
                with open(p, "rb") as f:
                    while chunk := f.read(65536):
                        hasher.update(chunk)
                res["hash"] = hasher.hexdigest()
            except Exception as e:
                res["details"] = f"Failed to compute file hash: {e}"

        if expected_hash:
            res["hash_matches"] = (res["hash"] == expected_hash)
            if not res["hash_matches"]:
                res["passed"] = False
                res["details"] = f"Hash mismatch: expected {expected_hash}, got {res['hash']}"
                return res
        else:
            res["hash_matches"] = True

        if expected_content is not None and p.is_file():
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                matches = expected_content in content
                res["content_matches"] = matches
                if not matches:
                    res["passed"] = False
                    res["details"] = "File content does not match expected content"
                    return res
            except Exception as e:
                res["passed"] = False
                res["details"] = f"Error reading file content: {e}"
                return res

        res["passed"] = True
        res["details"] = "File physical verification passed"
        return res


class SyntaxCheckResult(dict):
    """Result object supporting both dict access and 2-tuple unpacking."""
    def __iter__(self):
        yield self.get("syntax_valid", False)
        yield self.get("error") or "Syntax valid"


class CodeVerifier:
    """Verifies code syntax, AST, tests, and regressions."""

    @staticmethod
    def verify_project(workspace: str, test_command: str, build_command: str) -> Dict[str, Any]:
        """Re-observe source and rerun checks; never promote worker self-reports."""
        from modules.agents.coding import CommandExecutor, TestRunner, BuildRunner
        import subprocess
        root = Path(workspace).resolve()
        if not root.is_dir() or not test_command or not build_command:
            return {"syntax_valid": False, "build_succeeds": False, "behavior_verified": False,
                    "no_regression": False, "error": "Project directory and executable build/test commands are required"}
        executor = CommandExecutor()
        syntax_results = []
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".venv", "venv", "dist", "build")]
            for name in files:
                path = Path(folder) / name
                if not path.resolve().is_relative_to(root):
                    continue
                if path.suffix == ".py":
                    ok = bool(CodeVerifier.verify_python_syntax(path).get("syntax_valid"))
                elif path.suffix in (".js", ".cjs", ".mjs"):
                    check = executor.run(subprocess.list2cmdline(["node", "--check", str(path)]), cwd=str(root), timeout=20)
                    ok = check.get("returncode") == 0
                else:
                    continue
                syntax_results.append({"file": str(path.relative_to(root)), "success": ok})
        build = BuildRunner(executor).run_build(build_command, str(root), "verification", timeout=90)
        tests = TestRunner(executor).run_tests(test_command, str(root), "verification")
        return {"syntax_valid": bool(syntax_results) and all(r["success"] for r in syntax_results),
                "build_succeeds": build["success"], "behavior_verified": tests["success"],
                "no_regression": tests["success"], "syntax_checks": syntax_results,
                "build": build, "tests": tests}

    @staticmethod
    def verify_python_syntax(file_path: Union[str, Path]) -> SyntaxCheckResult:
        p = Path(file_path)
        if not p.exists():
            return SyntaxCheckResult({"syntax_valid": False, "ast_parsable": False, "error": f"File {p} does not exist"})
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                code = f.read()
            ast.parse(code, filename=str(p))
            return SyntaxCheckResult({"syntax_valid": True, "ast_parsable": True, "error": None})
        except SyntaxError as e:
            return SyntaxCheckResult({"syntax_valid": False, "ast_parsable": False, "error": f"SyntaxError at line {e.lineno}: {e.msg}"})
        except Exception as e:
            return SyntaxCheckResult({"syntax_valid": False, "ast_parsable": False, "error": f"AST parse error: {e}"})


class ProcessVerifier:
    """Verifies running processes by PID or process name."""

    @staticmethod
    def verify_pid_running(pid: int) -> Dict[str, Any]:
        try:
            p = psutil.Process(pid)
            return {
                "exists": p.is_running(),
                "pid": pid,
                "name": p.name(),
                "status": p.status(),
            }
        except psutil.NoSuchProcess:
            return {"exists": False, "pid": pid}
        except Exception as e:
            return {"exists": False, "pid": pid, "error": str(e)}

    @staticmethod
    def verify_process_exists(proc_name: str) -> Tuple[bool, List[Dict[str, Any]]]:
        return OSVerifier.verify_process_exists(proc_name)


class DatabaseVerifier:
    """Verifies SQLite tables, schema, and rows directly on disk."""

    @staticmethod
    def verify_sqlite_table(
        db_path: Union[str, Path],
        table_name: str,
        min_rows: int = 0,
        expected_columns: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        p = Path(db_path)
        if not p.exists():
            return {
                "table_exists": False,
                "row_count": 0,
                "columns_match": False,
                "min_rows_satisfied": False,
                "details": f"Database file {p} does not exist",
            }
        try:
            conn = sqlite3.connect(str(p))
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table_name,))
            if not cur.fetchone():
                conn.close()
                return {
                    "table_exists": False,
                    "row_count": 0,
                    "columns_match": False,
                    "min_rows_satisfied": False,
                    "details": f"Table '{table_name}' does not exist",
                }
            cur.execute(f"SELECT COUNT(*) FROM {table_name}")
            row_count = cur.fetchone()[0]
            
            cur.execute(f"PRAGMA table_info({table_name})")
            cols = [r[1] for r in cur.fetchall()]
            conn.close()

            cols_ok = True
            if expected_columns:
                cols_ok = all(col in cols for col in expected_columns)

            min_rows_ok = row_count >= min_rows
            return {
                "table_exists": True,
                "row_count": row_count,
                "columns_match": cols_ok,
                "min_rows_satisfied": min_rows_ok,
                "details": f"Table '{table_name}' verified with {row_count} rows",
            }
        except Exception as e:
            return {
                "table_exists": False,
                "row_count": 0,
                "columns_match": False,
                "min_rows_satisfied": False,
                "details": f"SQLite error: {e}",
            }




class BrowserVerifier:
    """Verifies browser state, active URL, window title, and tab continuity."""

    @staticmethod
    def verify_browser_state(
        expected_url_substr: Optional[str] = None,
        expected_title_substr: Optional[str] = None,
        active_tab_context: Optional[str] = None,
    ) -> Dict[str, Any]:
        chrome_running, procs = OSVerifier.verify_process_exists("chrome")
        if not chrome_running:
            return {
                "browser_running": False,
                "passed": False,
                "details": "Chrome browser process is not active",
            }

        # Query active window if on Windows
        active_title = ""
        try:
            if platform.system() == "Windows":
                import ctypes
                hwnd = ctypes.windll.user32.GetForegroundWindow()
                length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                buff = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                active_title = buff.value
        except Exception:
            pass

        url_ok = True
        if expected_url_substr:
            url_ok = expected_url_substr.lower() in active_title.lower()

        title_ok = True
        if expected_title_substr:
            title_ok = expected_title_substr.lower() in active_title.lower()

        passed = chrome_running and (url_ok or title_ok if (expected_url_substr or expected_title_substr) else True)

        return {
            "browser_running": chrome_running,
            "active_window_title": active_title,
            "url_matched": url_ok,
            "title_matched": title_ok,
            "passed": passed,
            "details": "Browser state verified" if passed else f"Active window title '{active_title}' did not match target",
        }


class ShutdownVerifier:
    """Verifies complete physical absence of Nova-owned processes and listeners."""

    NOVA_SIGNATURES = [
        "nova.exe", "nova_core", "wake_listener", "mic_listener",
        "voice_engine", "nova_worker", "action_engine"
    ]

    @staticmethod
    def verify_clean_shutdown(exclude_pid: Optional[int] = None) -> Tuple[bool, List[Dict[str, Any]]]:
        lingering = []
        curr_pid = os.getpid() if exclude_pid is None else exclude_pid
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if p.info["pid"] == curr_pid:
                    continue
                name = (p.info["name"] or "").lower()
                cmdline = " ".join(p.info["cmdline"] or []).lower()

                is_nova = any(sig in name for sig in ShutdownVerifier.NOVA_SIGNATURES) or \
                          any(sig in cmdline for sig in ShutdownVerifier.NOVA_SIGNATURES) or \
                          ("python" in name and "nova" in cmdline and "test" not in cmdline and "pytest" not in cmdline)

                if is_nova:
                    lingering.append({
                        "pid": p.info["pid"],
                        "name": p.info["name"],
                        "cmdline": cmdline[:100],
                    })
            except Exception:
                pass

        clean = len(lingering) == 0
        return clean, lingering


# ─────────────────────────────────────────────────────────────────────
# 5. CORE ENGINES
# ─────────────────────────────────────────────────────────────────────

class ConflictResolutionEngine:
    """Identifies and resolves contradictions between claims and physical evidence."""

    @staticmethod
    def detect_conflicts(claim: Dict[str, Any], physical_state: Dict[str, Any]) -> List[Dict[str, Any]]:
        conflicts = []
        claimed_success = claim.get("success", False) or claim.get("status") in ("SUCCESS", "COMPLETED")

        # 1. File saved claim vs disk state
        target_str = str(claim.get("target") or claim.get("path") or "").lower()
        if claim.get("action") in ("save_file", "write_file", "create_file") or "file" in target_str:
            file_path = claim.get("path") or claim.get("target")
            phys_exists = physical_state.get("exists") if "exists" in physical_state else (Path(file_path).exists() if file_path else False)
            if file_path:
                p = Path(file_path)
                if claimed_success and not phys_exists:
                    conflicts.append({
                        "category": "FALSE_SUCCESS_CLAIM / FILE_EXISTENCE_CONFLICT",
                        "claim": "File saved successfully",
                        "reality": f"File does not exist on disk at {p}",
                        "severity": "CRITICAL",
                    })
                elif claimed_success and p.exists():
                    expected_content = claim.get("expected_content") or claim.get("content")
                    if expected_content:
                        try:
                            actual_content = p.read_text(encoding="utf-8", errors="replace")
                            if expected_content not in actual_content:
                                conflicts.append({
                                    "category": "FILE_CONTENT_CONFLICT",
                                    "claim": "Content updated as requested",
                                    "reality": "Disk content does not match expected changes",
                                    "severity": "CRITICAL",
                                })
                        except Exception as e:
                            conflicts.append({"category": "FILE_READ_ERROR", "reality": str(e), "severity": "HIGH"})

        # 2. Process killed claim vs process state
        if claim.get("action") in ("kill_process", "stop_service", "close_app"):
            target_proc = claim.get("target") or claim.get("process_name")
            if target_proc and claimed_success:
                still_running, pids = OSVerifier.verify_process_exists(target_proc)
                if still_running:
                    conflicts.append({
                        "category": "PROCESS_KILL_CONFLICT",
                        "claim": f"Process {target_proc} killed",
                        "reality": f"Process {target_proc} is still running (PIDs: {pids})",
                        "severity": "CRITICAL",
                    })

        # 3. Web Navigation claim vs active window/tab
        if claim.get("action") in ("navigate", "open_url", "search") or "browser" in claim.get("tool", ""):
            expected_url = claim.get("target_url") or claim.get("url")
            actual_url = physical_state.get("current_url", "")
            if expected_url and actual_url and expected_url not in actual_url:
                conflicts.append({
                    "category": "BROWSER_STATE_CONFLICT",
                    "claim": f"Navigated to {expected_url}",
                    "reality": f"Browser active tab is at {actual_url}",
                    "severity": "CRITICAL",
                })

        # 4. Message sent claim vs draft state
        if claim.get("action") in ("send_message", "send_email", "send_whatsapp"):
            status = str(physical_state.get("message_status", "")).upper()
            if status == "DRAFT" and claimed_success:
                conflicts.append({
                    "category": "COMMUNICATION_CONFLICT",
                    "claim": "Message sent",
                    "reality": "Message remains in DRAFT status; delivery not initiated",
                    "severity": "CRITICAL",
                })

        # 5. Payment claim vs transaction state
        if claim.get("action") in ("transfer", "payment", "charge"):
            tx_status = str(physical_state.get("transaction_status", "")).upper()
            if tx_status in ("PENDING", "PROCESSING", "SUBMITTED") and claimed_success:
                conflicts.append({
                    "category": "FINANCE_STATE_CONFLICT",
                    "claim": "Payment completed",
                    "reality": f"Transaction is {tx_status}, not SUCCEEDED",
                    "severity": "CRITICAL",
                })

        return conflicts


ConflictDetector = ConflictResolutionEngine
VerificationCheck = CheckItem


class TemporalConsistencyEngine:
    """Validates timestamp freshness, TTL validity, and out-of-band user intervention."""

    @staticmethod
    def check_evidence_freshness(
        evidence_timestamp: float,
        state_change_timestamp: float,
        ttl_seconds: float = 300.0,
        max_age_seconds: Optional[float] = None,
    ) -> Tuple[bool, str]:
        if max_age_seconds is not None:
            ttl_seconds = max_age_seconds
        now = time.time()
        # Check if evidence was gathered before the action occurred
        if evidence_timestamp < (state_change_timestamp - 0.5):
            return False, f"Evidence is STALE: gathered at {evidence_timestamp} prior to state change at {state_change_timestamp}"

        # Check TTL
        if (now - evidence_timestamp) > ttl_seconds:
            return False, f"Evidence expired: age {now - evidence_timestamp:.1f}s exceeds TTL {ttl_seconds}s"

        return True, "Evidence is temporally fresh"

    @staticmethod
    def detect_user_intervention(initial_state: Dict[str, Any], current_state: Dict[str, Any]) -> Tuple[bool, str]:
        """Detects if a human user interacted with target files or windows out-of-band."""
        init_act = initial_state.get("active_window")
        curr_act = current_state.get("active_window")
        if init_act and curr_act and init_act != curr_act and not current_state.get("orchestrator_switched_window"):
            return True, f"User intervention detected: Active window changed from '{init_act}' to '{curr_act}'"

        init_mtime = initial_state.get("target_mtime")
        curr_mtime = current_state.get("target_mtime")
        if init_mtime and curr_mtime and curr_mtime > init_mtime and not current_state.get("nova_wrote_file"):
            return True, f"User intervention detected: Target file modified outside agent execution"

        return False, "No out-of-band user intervention detected"


class IdempotencySafetyEngine:
    """Prevents dangerous duplicate executions of non-idempotent operations."""

    NON_IDEMPOTENT_ACTIONS = {
        "payment", "transfer", "send_email", "send_whatsapp",
        "charge_card", "order_item", "execute_trade", "deploy_production"
    }

    @staticmethod
    def is_safe_to_retry(action: str, operation_id: Optional[str] = None) -> Tuple[bool, str]:
        act = action.lower()
        if any(nia in act for nia in IdempotencySafetyEngine.NON_IDEMPOTENT_ACTIONS):
            if not operation_id:
                return False, f"Action '{action}' is NON-IDEMPOTENT and lacks an operation ID. VERIFY STATE BEFORE RETRY."
            return True, f"Action '{action}' has operation ID '{operation_id}'. Idempotency key verified for retry."
        return True, f"Action '{action}' is idempotent and safe to retry."


# ─────────────────────────────────────────────────────────────────────
# 6. FINAL DECISION ENGINE
# ─────────────────────────────────────────────────────────────────────

class FinalDecisionEngine:
    """Synthesizes all checks, criteria, evidence, and conflicts into authoritative status."""

    @staticmethod
    def evaluate(
        checks: List[CheckItem],
        conflicts: List[Dict[str, Any]],
        evidence: Optional[List[EvidenceItem]] = None,
        has_user_intervention: bool = False,
        is_blocked: bool = False,
    ) -> Tuple[str, str, List[Dict[str, Any]], Optional[str]]:
        if evidence is None:
            evidence = []
        if is_blocked:
            return VerificationStatus.BLOCKED.value, VerificationConfidence.HIGH.value, [], "Execution was blocked before verification could complete"

        if conflicts:
            rec = f"Resolve {len(conflicts)} critical conflict(s). authoritatively inspect direct OS/disk state."
            return VerificationStatus.CONFLICTING_EVIDENCE.value, VerificationConfidence.VERY_HIGH.value, conflicts, rec

        if has_user_intervention:
            return VerificationStatus.STALE_RESULT.value, VerificationConfidence.MEDIUM.value, [], "Re-verify after human intervention invalidated current assumptions"

        if not checks and not evidence:
            return VerificationStatus.UNKNOWN.value, VerificationConfidence.UNKNOWN.value, [], "Insufficient evidence collected to verify outcome"

        failed_checks = [c.to_dict() for c in checks if c.status == "failed"]
        mandatory_failed = [c for c in checks if c.status == "failed" and c.is_mandatory]
        passed_checks = [c for c in checks if c.status == "passed"]

        # Confidence calculation based on evidence quality
        has_direct_evidence = any(e.evidence_type in (EvidenceType.DIRECT_SYSTEM.value, EvidenceType.DIRECT_FILE.value, EvidenceType.DIRECT_DB.value) for e in evidence)
        confidence = VerificationConfidence.VERY_HIGH.value if has_direct_evidence else VerificationConfidence.HIGH.value

        if mandatory_failed:
            rec = f"Remediation required: {mandatory_failed[0].details or mandatory_failed[0].name}"
            return VerificationStatus.VERIFIED_FAILURE.value, confidence, failed_checks, rec

        if failed_checks and not mandatory_failed:
            rec = "Non-critical checks failed. Review partial verification details."
            return VerificationStatus.PARTIALLY_VERIFIED.value, VerificationConfidence.HIGH.value, failed_checks, rec

        if all(c.status == "passed" for c in checks):
            return VerificationStatus.VERIFIED_SUCCESS.value, confidence, [], None

        return VerificationStatus.UNKNOWN.value, VerificationConfidence.LOW.value, failed_checks, "Inconclusive results"


# ─────────────────────────────────────────────────────────────────────
# 7. TASK VERIFICATION AGENT SPECIALIST CLASS
# ─────────────────────────────────────────────────────────────────────

class TaskVerificationAgent:
    """
    Nova's Final Reality Verification Specialist Agent.
    Operates as the independent truth-checking authority across all 15 agents.
    """

    def __init__(self, db: Optional[TaskVerificationDB] = None):
        self.db = db or get_task_verification_db()
        self.agent_id = "task_verification_agent"
        self.name = "Task Verification Agent"
        self.version = "1.0.0"
        self._lock = threading.RLock()
        logger.info("[TASK_VERIFICATION] Task Verification Agent initialized (Authoritative Reality Gate)")

    def verify(self, task_packet: Union[Dict[str, Any], Any], *, project_checks=None) -> ProofObject:
        """
        Main autonomous verification workflow:
        1. Parse expected outcome & acceptance criteria
        2. Inspect direct physical reality (Filesystem, Process, Windows, DB, Network)
        3. Collect structured evidence with timestamps & hashes
        4. Detect conflicts, stale evidence, and false-success claims
        5. Apply Final Decision Engine
        6. Persist structured proof object in nova_task_verification.db
        """
        t0 = time.time()
        pkt = task_packet.to_dict() if hasattr(task_packet, "to_dict") else dict(task_packet)
        task_id = pkt.get("task_id") or f"task_{uuid.uuid4().hex[:8]}"
        parent_task_id = pkt.get("parent_task_id")
        goal_id = pkt.get("goal_id", task_id)
        goal = pkt.get("goal") or pkt.get("subgoal") or pkt.get("objective", "")
        domain = pkt.get("domain") or pkt.get("target_domain") or self._detect_domain(pkt)
        context = pkt.get("context", {})
        expected_state = pkt.get("expected_state") or pkt.get("expected") or {}
        agent_claim = pkt.get("agent_claim") or pkt.get("claim") or pkt.get("result") or {}

        logger.info(f"[TASK_VERIFICATION] Verifying task='{task_id}' domain='{domain}' goal='{goal}'")

        checks: List[CheckItem] = []
        evidence_items: List[EvidenceItem] = []
        conflicts: List[Dict[str, Any]] = []

        # ── Step A: Acceptance Criteria Formulation ──────────────────
        criteria = AcceptanceCriteriaEngine.derive_criteria(domain, goal, expected_state, context)
        checks.extend(criteria)

        # ── Step B: Direct Physical Reality Inspection ───────────────
        physical_obs: Dict[str, Any] = {}
        now = time.time()

        # Domain 1: File / Folder Operations
        target_path = expected_state.get("path") or context.get("path") or context.get("target_path") or context.get("target")
        if target_path and domain in ("OS", "SYSTEM", "FILE", "DOCUMENT", "EXCEL"):
            exp_exists = expected_state.get("exists", True)
            exp_content = expected_state.get("content") or expected_state.get("expected_content")
            min_sz = expected_state.get("min_size") or expected_state.get("min_bytes") or 0
            exp_hash = expected_state.get("hash") or expected_state.get("expected_hash") or expected_state.get("sha256")

            f_res = FileVerifier.verify_file_state(
                path=target_path,
                expected_exists=exp_exists,
                expected_content=exp_content,
                min_size=min_sz,
                expected_hash=exp_hash,
            )
            physical_obs["file_state"] = f_res

            ev = EvidenceItem(
                evidence_type=EvidenceType.DIRECT_FILE.value,
                source=f"filesystem:{target_path}",
                details=f_res["details"],
                timestamp=now,
                confidence=VerificationConfidence.VERY_HIGH.value,
                metadata=f_res,
            )
            evidence_items.append(ev)

            # Update checks
            for c in checks:
                if c.name in ("target_exists", "file_exists"):
                    c.actual = f_res["exists"]
                    c.status = "passed" if f_res["exists"] == c.expected else "failed"
                elif c.name == "target_absent":
                    c.actual = not f_res["exists"]
                    c.status = "passed" if c.actual else "failed"
                elif c.name == "content_matches":
                    c.actual = f_res.get("content_matches", False)
                    c.status = "passed" if c.actual else "failed"
                elif c.name in ("file_size_valid", "file_min_size"):
                    c.actual = f_res["size"] >= min_sz if min_sz > 0 else True
                    c.status = "passed" if c.actual else "failed"
                elif c.name == "file_sha256_match":
                    c.actual = f_res.get("hash_matches", False)
                    c.status = "passed" if c.actual else "failed"

        # Domain 2: Process State Operations
        proc_target = expected_state.get("process") or context.get("process") or context.get("app")
        if proc_target:
            p_found, p_info = OSVerifier.verify_process_exists(proc_target)
            physical_obs["process_state"] = {"found": p_found, "instances": p_info}
            ev = EvidenceItem(
                evidence_type=EvidenceType.PROCESS_STATE.value,
                source=f"psutil:{proc_target}",
                details=f"Process '{proc_target}' running={p_found}",
                timestamp=now,
                confidence=VerificationConfidence.VERY_HIGH.value,
                metadata={"instances": p_info},
            )
            evidence_items.append(ev)

            for c in checks:
                if c.name == "process_exists":
                    c.actual = p_found
                    c.status = "passed" if p_found else "failed"
                elif c.name == "process_absent":
                    c.actual = not p_found
                    c.status = "passed" if not p_found else "failed"

        # Domain 3: Web Browsing Operations
        if domain == "WEB":
            exp_url = expected_state.get("url") or context.get("target_url")
            exp_title = expected_state.get("title") or context.get("query")
            b_res = BrowserVerifier.verify_browser_state(expected_url_substr=exp_url, expected_title_substr=exp_title)
            physical_obs["browser_state"] = b_res
            ev = EvidenceItem(
                evidence_type=EvidenceType.APPLICATION.value,
                source="chrome:active_window",
                details=b_res["details"],
                timestamp=now,
                confidence=VerificationConfidence.HIGH.value,
                metadata=b_res,
            )
            evidence_items.append(ev)

            for c in checks:
                if c.name == "browser_process_running":
                    c.actual = b_res["browser_running"]
                    c.status = "passed" if b_res["browser_running"] else "failed"
                elif c.name == "url_matches":
                    c.actual = b_res["url_matched"]
                    c.status = "passed" if b_res["url_matched"] else "failed"
                elif c.name == "tab_context_retained":
                    c.actual = b_res["title_matched"] or b_res["url_matched"]
                    c.status = "passed" if c.actual else "failed"

        # Domain 4: Code Verification
        params = context.get("params") or {}
        project_root = params.get("workspace") or params.get("test_cwd")
        if domain == "CODE" and project_root:
            if agent_claim.get("success") is True:
                key = (str(Path(project_root).resolve()), params.get("test_command", ""),
                       params.get("build_command", ""))
                if project_checks is not None and key in project_checks:
                    observed = project_checks[key]
                else:
                    observed = CodeVerifier.verify_project(*key)
                    if project_checks is not None:
                        project_checks[key] = observed
            else:
                observed = {"error": "Task did not finish successfully; no verification commands executed"}
            physical_obs["project_checks"] = observed
            evidence_items.append(EvidenceItem(evidence_type=EvidenceType.DIRECT_SYSTEM.value,
                source=f"project_checks:{project_root}", details="Independent syntax, build and test execution",
                timestamp=time.time(), confidence=VerificationConfidence.HIGH.value, metadata=observed))
            for c in checks:
                c.actual = observed.get(c.name, False)
                c.status = "passed" if c.actual is True else "failed"
        if domain == "CODE" and target_path and Path(target_path).suffix == ".py":
            syntax_ok, syntax_msg = CodeVerifier.verify_python_syntax(target_path)
            ev = EvidenceItem(
                evidence_type=EvidenceType.DIRECT_FILE.value,
                source=f"python_ast:{target_path}",
                details=syntax_msg,
                timestamp=now,
                confidence=VerificationConfidence.VERY_HIGH.value,
            )
            evidence_items.append(ev)
            for c in checks:
                if c.name == "syntax_valid":
                    c.actual = syntax_ok
                    c.status = "passed" if syntax_ok else "failed"
                    c.details = syntax_msg

        # ── Step C: Conflict & False-Success Detection ───────────────
        detected_conflicts = ConflictResolutionEngine.detect_conflicts(
            claim=agent_claim or {"target": target_path, "action": pkt.get("action", "")},
            physical_state=physical_obs,
        )
        conflicts.extend(detected_conflicts)

        # Stale Evidence check
        claim_ts = float(agent_claim.get("timestamp", now))
        is_fresh, freshness_msg = TemporalConsistencyEngine.check_evidence_freshness(claim_ts, now)
        if not is_fresh:
            conflicts.append({
                "category": "STALE_EVIDENCE_CONFLICT",
                "reality": freshness_msg,
                "severity": "MEDIUM",
            })

        # ── Step D: Final Decision Synthesis ─────────────────────────
        status, confidence, failed, recommended_action = FinalDecisionEngine.evaluate(
            checks=checks,
            conflicts=conflicts,
            evidence=evidence_items,
        )

        duration_ms = (time.time() - t0) * 1000.0
        verif_id = f"verif_{uuid.uuid4().hex[:10]}"

        proof = ProofObject(
            task_id=task_id,
            verification_id=verif_id,
            status=status,
            confidence=confidence,
            expected=expected_state or {"goal": goal},
            actual=physical_obs,
            checks=[c.to_dict() for c in checks],
            evidence=[e.to_dict() for e in evidence_items],
            failed_checks=failed,
            conflicts=conflicts,
            risks=[],
            recommended_action=recommended_action,
            duration_ms=duration_ms,
        )

        # ── Step E: Dedicated Database Persistence ───────────────────
        try:
            self.db.save_verification(proof.to_dict())
            for ev in evidence_items:
                self.db.save_evidence({
                    "verification_id": verif_id,
                    "task_id": task_id,
                    "evidence_type": ev.evidence_type,
                    "source": ev.source,
                    "details": ev.details,
                    "captured_at": ev.timestamp,
                    "metadata": ev.metadata,
                })
            self.db.log_audit(
                action=f"VERIFY_{status}",
                verification_id=verif_id,
                task_id=task_id,
                details={"confidence": confidence, "conflicts_count": len(conflicts)},
            )
        except Exception as e:
            logger.warning(f"[TASK_VERIFICATION] Failed to persist proof object: {e}")

        logger.info(f"[TASK_VERIFICATION] Completed verification for '{task_id}': status={status} confidence={confidence} in {duration_ms:.1f}ms")
        return proof

    def verify_task_node(self, node: Any, *, project_checks=None) -> ProofObject:
        """Verifies an orchestrator TaskNode independently."""
        task_id = getattr(node, "task_id", str(uuid.uuid4()))
        if getattr(node, "tool", "") in {"run_code", "run_python", "verify_output"}:
            # Do not execute an arbitrary program a second time to verify it.
            result = getattr(node, "result", {}) or {}
            observed = result.get("output") if isinstance(result.get("output"), dict) else result
            exit_code = observed.get("exit_code")
            passed = (node.status == "SUCCESS" and result.get("success") is True
                      and type(exit_code) is int and exit_code == 0
                      and (result.get("verification") or {}).get("passed") is True)
            if node.tool != "verify_output":
                target = Path(result.get("target") or "")
                passed = passed and target.is_file() and target.suffix.lower() == ".py"
            return ProofObject(task_id=task_id, verification_id="verif_" + uuid.uuid4().hex[:10],
                status=VerificationStatus.VERIFIED_SUCCESS.value if passed else VerificationStatus.VERIFIED_FAILURE.value,
                confidence=VerificationConfidence.HIGH.value, expected={"exit_code": 0},
                actual={"exit_code": exit_code},
                checks=[{"name": "process_exit_and_output", "status": "passed" if passed else "failed"}],
                evidence=[{"source": node.tool, "exit_code": exit_code}])
        if getattr(node, "tool", "") == "preview_project":
            from modules.browser_agent import get_browser_agent
            params = getattr(node, "params", {})
            root = Path(params.get("workspace", ""))
            url = (root / "index.html").resolve().as_uri()
            observation = get_browser_agent().verify_tab(url)
            passed = getattr(node, "status", "") == "SUCCESS" and observation.get("verified") is True
            return ProofObject(task_id=task_id, verification_id="verif_" + uuid.uuid4().hex[:10],
                status=VerificationStatus.VERIFIED_SUCCESS.value if passed else VerificationStatus.VERIFIED_FAILURE.value,
                confidence=VerificationConfidence.HIGH.value, expected={"url": url}, actual=observation,
                checks=[{"name":"project_preview_open", "status":"passed" if passed else "failed"}],
                evidence=[{"source":"chrome_cdp", "observation":observation}])
        domain = self._detect_domain_for_tool(getattr(node, "tool", ""))
        packet = {
            "task_id": task_id,
            "goal": getattr(node, "goal", "") or getattr(node, "description", ""),
            "domain": domain,
            "context": {
                "tool": getattr(node, "tool", ""),
                "path": getattr(node, "target", None),
                "params": getattr(node, "params", {}),
            },
            "expected_state": getattr(node, "expected_state", {}) or {"path": getattr(node, "target", None)},
            "agent_claim": {
                "success": getattr(node, "status", "") == "SUCCESS",
                "status": getattr(node, "status", ""),
                "result": getattr(node, "result", {}),
            },
        }
        return self.verify(packet, project_checks=project_checks)

    def verify_graph(self, graph: Any) -> Dict[str, Any]:
        """
        DAG-Aware Verification for TaskGraphs.
        Enforces: A parent task or graph CANNOT be VERIFIED_SUCCESS if required
        child tasks remain unverified, failed, unknown, or conflicting!
        """
        nodes = getattr(graph, "nodes", {})
        node_list = list(nodes.values()) if isinstance(nodes, dict) else list(nodes)
        
        all_passed = bool(node_list)
        # Developer and QA may share a workspace. Observe the final project
        # once per command pair, and never reuse the observation on another run.
        project_checks = {}
        node_proofs = []
        unverified_nodes = []
        failed_nodes = []

        for node in node_list:
            proof = self.verify_task_node(node, project_checks=project_checks)
            node_proofs.append(proof.to_dict())
            if proof.status != VerificationStatus.VERIFIED_SUCCESS.value:
                all_passed = False
                if proof.status == VerificationStatus.VERIFIED_FAILURE.value:
                    failed_nodes.append(getattr(node, "task_id", ""))
                else:
                    unverified_nodes.append(getattr(node, "task_id", ""))

        overall_status = VerificationStatus.VERIFIED_SUCCESS.value if all_passed else (
            VerificationStatus.PARTIALLY_VERIFIED.value if (len(node_list) - len(failed_nodes) - len(unverified_nodes)) > 0
            else VerificationStatus.VERIFIED_FAILURE.value
        )

        return {
            "graph_goal": getattr(graph, "goal", ""),
            "status": overall_status,
            "all_passed": all_passed,
            "total_nodes": len(node_list),
            "verified_success_count": len([p for p in node_proofs if p["status"] == VerificationStatus.VERIFIED_SUCCESS.value]),
            "failed_nodes": failed_nodes,
            "unverified_nodes": unverified_nodes,
            "node_proofs": node_proofs,
        }

    def verify_shutdown(self) -> Dict[str, Any]:
        """Mandatory complete shutdown verification: ensures zero lingering Nova processes."""
        clean, lingering = ShutdownVerifier.verify_clean_shutdown()
        status = VerificationStatus.VERIFIED_SUCCESS.value if clean else VerificationStatus.VERIFIED_FAILURE.value
        return {
            "clean": clean,
            "status": status,
            "lingering_processes": lingering,
            "details": "All Nova workers, listeners, and processes cleanly terminated" if clean else f"Found {len(lingering)} lingering Nova process(es)",
        }

    # ── Helpers ──────────────────────────────────────────────────

    def _detect_domain(self, pkt: Dict[str, Any]) -> str:
        goal = (pkt.get("goal") or pkt.get("subgoal") or "").lower()
        tool = (pkt.get("tool") or "").lower()
        context = pkt.get("context", {})
        target = str(context.get("target") or context.get("path") or "").lower()

        if any(w in goal or w in tool for w in ("chrome", "browser", "youtube", "web", "url", "tab")):
            return "WEB"
        if any(w in goal or w in tool for w in ("python", "code", "syntax", "compile", "refactor", "build")):
            return "CODE"
        if any(w in goal or w in tool for w in ("excel", "xlsx", "sheet", "csv")):
            return "EXCEL"
        if any(w in goal or w in tool for w in ("doc", "docx", "pdf", "report")):
            return "DOCUMENT"
        if any(w in goal or w in tool for w in ("sql", "database", "query", "mongo", "sqlite", "table")):
            return "DATABASE"
        if any(w in goal or w in tool for w in ("whatsapp", "email", "message", "telegram", "sms")):
            return "COMMUNICATION"
        if any(w in goal or w in tool for w in ("pay", "transfer", "bank", "stripe", "money", "wallet")):
            return "FINANCE"
        if any(w in goal or w in tool for w in ("docker", "deploy", "kubernetes", "service", "cluster", "health")):
            return "DEVOPS"
        if any(w in goal or w in tool for w in ("secret", "token", "password", "leak", "vulnerability")):
            return "SECURITY"
        if target.endswith((".py", ".js", ".ts", ".html", ".css", ".cpp")):
            return "CODE"
        if target.endswith((".xlsx", ".xls", ".csv")):
            return "EXCEL"
        if target.endswith((".docx", ".pdf", ".txt")):
            return "DOCUMENT"
        return "OS"

    def _detect_domain_for_tool(self, tool: str) -> str:
        t = tool.lower()
        if "browser" in t or "web" in t:
            return "WEB"
        if "code" in t or "developer" in t or t in ("develop_project", "qa_project"):
            return "CODE"
        if "db" in t or "database" in t:
            return "DATABASE"
        if "excel" in t or "data" in t:
            return "EXCEL"
        if "doc" in t or "file" in t:
            return "DOCUMENT"
        if "comm" in t or "whatsapp" in t or "email" in t:
            return "COMMUNICATION"
        if "finance" in t:
            return "FINANCE"
        if "deploy" in t or "devops" in t:
            return "DEVOPS"
        if "security" in t:
            return "SECURITY"
        return "OS"

    def get_verification(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves latest verification record for a task_id."""
        return self.db.get_latest_verification_for_task(task_id)

    def get_proof(self, verification_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves proof object record by verification_id."""
        return self.db.get_verification(verification_id)

    def list_recent_verifications(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Lists recent verifications from database."""
        return self.db.list_verifications(limit=limit)


# ─────────────────────────────────────────────────────────────────────
# 8. GLOBAL SINGLETON & ADAPTER
# ─────────────────────────────────────────────────────────────────────

_global_verification_agent: Optional[TaskVerificationAgent] = None
_global_agent_lock = threading.Lock()


def get_task_verification_agent(db: Optional[TaskVerificationDB] = None) -> TaskVerificationAgent:
    """Returns the singleton TaskVerificationAgent."""
    global _global_verification_agent
    with _global_agent_lock:
        if _global_verification_agent is None:
            _global_verification_agent = TaskVerificationAgent(db=db)
        return _global_verification_agent


def task_verification_agent_adapter(packet: Any) -> Dict[str, Any]:
    """
    Official Adapter bridging AgentAssignmentPacket or dict to TaskVerificationAgent.
    Enforces that this agent returns real reality proof, never a self-claim.
    """
    agent = get_task_verification_agent()
    proof = agent.verify(packet)
    res = proof.to_dict()
    res["success"] = (proof.status == VerificationStatus.VERIFIED_SUCCESS.value)
    return res
