"""
NOVA TESTING / QA AGENT — PERSISTENCE & TELEMETRY ENGINE
═════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_testing_qa.db) with WAL mode.

Tables:
  qa_tasks              – Task lifecycle, state transitions, progress, and final verdict.
  test_plans            – Test plan definitions, strategy, scope, environment profile, case counts.
  test_cases            – Test cases, category, priority (P0–P3), preconditions, inputs, steps, expected vs actual.
  test_executions       – Execution runs, command, exit code, stdout, stderr, duration, status.
  test_evidence         – Tangible evidence items, types, sources, hashes, confidence.
  bug_reports           – Structured defects (bug_id, severity, priority, preconditions, reproduction steps, expected, actual, root cause).
  regression_runs       – Bug verification, baseline status vs post-fix status, regression verdict.
  flaky_tests           – Flaky test signatures, pass/fail flip count, flakiness score, suspected cause.
  fixtures_metadata     – Managed fixtures, types, paths, sanitation flag, cleanup tracking.
  environment_profiles  – System snapshots (OS, runtime, Python, Node, git commit, ports, envs).
  performance_baselines – Latency, duration, throughput baselines and degradation metrics.
  resource_locks        – Fine-grained locking with TTL preventing concurrent conflicting tests.
  qa_memory             – Key-value knowledge store for historical failure patterns and verified strategies.

Security & Safety:
  • Sensitive tokens, credentials, API keys, and personal data are scrubbed before storage.
  • Output strings are bounded to prevent memory bloating.
  • Thread-safe operations via dedicated lock and WAL mode.
"""

from __future__ import annotations

import os
import re
import time
import json
import sqlite3
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.testing_qa_db")

DB_FILE_NAME        = "nova_testing_qa.db"
MAX_TEXT_CHARS      = 16_000   # Store at most 16 KB of scrubbed report/log text

_SECRET_PATTERNS = [
    re.compile(r"""(?i)(password|passwd|pwd|secret|api_?key|token|bearer|auth)\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
    re.compile(r'\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),
    re.compile(r'\b(?:\d{4}[ -]?){3}\d{4}\b'),
]

_SECRET_REPLS = [
    lambda m: f"{m.group(1)}=<REDACTED>",
    lambda m: "sk-<REDACTED>",
    lambda m: "[REDACTED_SSN]",
    lambda m: "[REDACTED_CC]",
]


def _scrub_secrets(text: str) -> str:
    """Redact passwords, sensitive PII, and API tokens from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class TestingQADB:
    """Thread-safe SQLite storage for Nova Testing / QA Agent telemetry, test definitions, and verdicts."""

    __test__ = False  # Prevent pytest from treating this as a test class
    _instance: Optional["TestingQADB"] = None
    _init_lock = threading.Lock()

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._lock = threading.Lock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        self._ensure_dir()
        self._init_db()

    def _ensure_dir(self) -> None:
        if self.db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)

    def _get_conn(self) -> sqlite3.Connection:
        if self.db_path == ":memory:":
            if self._mem_conn is None:
                self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._mem_conn.row_factory = sqlite3.Row
            return self._mem_conn

        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        """Create tables and indexes if they do not exist."""
        with self._lock, self._get_conn() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS qa_tasks (
                task_id TEXT PRIMARY KEY,
                goal_id TEXT NOT NULL,
                objective TEXT NOT NULL,
                test_scope TEXT DEFAULT 'standard',
                system_under_test TEXT DEFAULT 'nova_system',
                test_type TEXT DEFAULT 'SYSTEM',
                test_depth TEXT DEFAULT 'standard',
                status TEXT DEFAULT 'RECEIVED',
                current_step TEXT DEFAULT 'Initializing',
                progress REAL DEFAULT 0.0,
                final_verdict TEXT DEFAULT 'NOT_TESTED',
                confidence REAL DEFAULT 0.0,
                tests_total INTEGER DEFAULT 0,
                tests_passed INTEGER DEFAULT 0,
                tests_failed INTEGER DEFAULT 0,
                tests_skipped INTEGER DEFAULT 0,
                tests_flaky INTEGER DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                duration_ms REAL DEFAULT 0.0
            );

            CREATE TABLE IF NOT EXISTS test_plans (
                plan_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                version TEXT DEFAULT '1.0.0',
                strategy TEXT NOT NULL,
                target TEXT NOT NULL,
                environment_profile TEXT DEFAULT '{}',
                total_cases INTEGER DEFAULT 0,
                p0_count INTEGER DEFAULT 0,
                p1_count INTEGER DEFAULT 0,
                p2_count INTEGER DEFAULT 0,
                p3_count INTEGER DEFAULT 0,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS test_cases (
                test_id TEXT PRIMARY KEY,
                plan_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                title TEXT NOT NULL,
                purpose TEXT DEFAULT '',
                category TEXT DEFAULT 'UNIT',
                priority TEXT DEFAULT 'P1',
                preconditions TEXT DEFAULT '[]',
                inputs TEXT DEFAULT '{}',
                steps TEXT DEFAULT '[]',
                expected_result TEXT DEFAULT '',
                actual_result TEXT DEFAULT '',
                status TEXT DEFAULT 'PENDING',
                duration_ms REAL DEFAULT 0.0,
                is_flaky INTEGER DEFAULT 0,
                retry_count INTEGER DEFAULT 0,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS test_executions (
                execution_id TEXT PRIMARY KEY,
                test_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                run_number INTEGER DEFAULT 1,
                command TEXT DEFAULT '',
                exit_code INTEGER DEFAULT -1,
                stdout TEXT DEFAULT '',
                stderr TEXT DEFAULT '',
                duration_ms REAL DEFAULT 0.0,
                status TEXT DEFAULT 'UNKNOWN',
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS test_evidence (
                evidence_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                test_id TEXT NOT NULL,
                evidence_type TEXT NOT NULL,
                evidence_source TEXT NOT NULL,
                evidence_data TEXT DEFAULT '{}',
                confidence REAL DEFAULT 1.0,
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bug_reports (
                bug_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                test_id TEXT NOT NULL,
                summary TEXT NOT NULL,
                severity TEXT DEFAULT 'HIGH',
                priority TEXT DEFAULT 'P1',
                environment TEXT DEFAULT '',
                preconditions TEXT DEFAULT '',
                steps TEXT DEFAULT '[]',
                expected TEXT DEFAULT '',
                actual TEXT DEFAULT '',
                reproducibility TEXT DEFAULT 'always',
                suspected_layer TEXT DEFAULT 'product',
                suspected_root_cause TEXT DEFAULT '',
                workaround TEXT DEFAULT '',
                status TEXT DEFAULT 'OPEN',
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS regression_runs (
                regression_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                bug_id TEXT NOT NULL,
                original_status TEXT NOT NULL,
                fix_status TEXT NOT NULL,
                tests_rerun INTEGER DEFAULT 0,
                passed INTEGER DEFAULT 0,
                failed INTEGER DEFAULT 0,
                verdict TEXT NOT NULL,
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS flaky_tests (
                test_signature TEXT PRIMARY KEY,
                first_detected REAL NOT NULL,
                last_detected REAL NOT NULL,
                pass_count INTEGER DEFAULT 0,
                fail_count INTEGER DEFAULT 0,
                flakiness_score REAL DEFAULT 0.0,
                suspected_cause TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS fixtures_metadata (
                fixture_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                fixture_type TEXT NOT NULL,
                path TEXT NOT NULL,
                is_sanitized INTEGER DEFAULT 1,
                cleanup_required INTEGER DEFAULT 1,
                is_cleaned INTEGER DEFAULT 0,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS environment_profiles (
                profile_id TEXT PRIMARY KEY,
                os_name TEXT NOT NULL,
                os_version TEXT DEFAULT '',
                python_version TEXT DEFAULT '',
                node_version TEXT DEFAULT '',
                active_services TEXT DEFAULT '[]',
                active_ports TEXT DEFAULT '[]',
                git_commit TEXT DEFAULT '',
                git_branch TEXT DEFAULT '',
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS performance_baselines (
                metric_name TEXT NOT NULL,
                system_under_test TEXT NOT NULL,
                operation TEXT NOT NULL,
                baseline_value REAL NOT NULL,
                current_value REAL NOT NULL,
                unit TEXT DEFAULT 'ms',
                degradation_percent REAL DEFAULT 0.0,
                status TEXT DEFAULT 'STABLE',
                timestamp REAL NOT NULL,
                PRIMARY KEY (metric_name, system_under_test, operation)
            );

            CREATE TABLE IF NOT EXISTS resource_locks (
                lock_id TEXT PRIMARY KEY,
                resource_name TEXT NOT NULL UNIQUE,
                task_id TEXT NOT NULL,
                acquired_at REAL NOT NULL,
                ttl_seconds REAL DEFAULT 60.0,
                is_active INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS qa_memory (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                category TEXT DEFAULT 'general',
                confidence REAL DEFAULT 1.0,
                updated_at REAL NOT NULL
            );

            -- Indexes for fast querying
            CREATE INDEX IF NOT EXISTS idx_qa_tasks_status ON qa_tasks(status);
            CREATE INDEX IF NOT EXISTS idx_test_cases_task ON test_cases(task_id);
            CREATE INDEX IF NOT EXISTS idx_test_cases_plan ON test_cases(plan_id);
            CREATE INDEX IF NOT EXISTS idx_test_exec_task ON test_executions(task_id);
            CREATE INDEX IF NOT EXISTS idx_test_evidence_task ON test_evidence(task_id);
            CREATE INDEX IF NOT EXISTS idx_bug_reports_task ON bug_reports(task_id);
            CREATE INDEX IF NOT EXISTS idx_fixtures_path ON fixtures_metadata(path);
            """)

    # ── 1. QA Tasks ───────────────────────────────────────────────────

    def create_task(
        self,
        task_id: str,
        goal_id: str,
        objective: str,
        test_scope: str = "standard",
        system_under_test: str = "nova_system",
        test_type: str = "SYSTEM",
        test_depth: str = "standard",
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO qa_tasks (
                    task_id, goal_id, objective, test_scope, system_under_test,
                    test_type, test_depth, status, current_step, progress,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'RECEIVED', 'Task registered', 0.0, ?, ?)
            """, (
                task_id, goal_id, _scrub_secrets(objective), test_scope,
                system_under_test, test_type, test_depth, now, now
            ))

    def update_task_state(
        self,
        task_id: str,
        status: str,
        current_step: Optional[str] = None,
        progress: Optional[float] = None,
        final_verdict: Optional[str] = None,
        confidence: Optional[float] = None,
        counts: Optional[Dict[str, int]] = None,
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT created_at FROM qa_tasks WHERE task_id = ?", (task_id,)).fetchone()
            duration = (now - row["created_at"]) * 1000.0 if row else 0.0

            fields = ["status = ?", "updated_at = ?", "duration_ms = ?"]
            params: List[Any] = [status, now, duration]

            if current_step is not None:
                fields.append("current_step = ?")
                params.append(_scrub_secrets(current_step))
            if progress is not None:
                fields.append("progress = ?")
                params.append(round(progress, 3))
            if final_verdict is not None:
                fields.append("final_verdict = ?")
                params.append(final_verdict)
            if confidence is not None:
                fields.append("confidence = ?")
                params.append(round(confidence, 3))
            if counts:
                if "total" in counts:
                    fields.append("tests_total = ?")
                    params.append(counts["total"])
                if "passed" in counts:
                    fields.append("tests_passed = ?")
                    params.append(counts["passed"])
                if "failed" in counts:
                    fields.append("tests_failed = ?")
                    params.append(counts["failed"])
                if "skipped" in counts:
                    fields.append("tests_skipped = ?")
                    params.append(counts["skipped"])
                if "flaky" in counts:
                    fields.append("tests_flaky = ?")
                    params.append(counts["flaky"])

            params.append(task_id)
            query = f"UPDATE qa_tasks SET {', '.join(fields)} WHERE task_id = ?"
            conn.execute(query, params)

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT * FROM qa_tasks WHERE task_id = ?", (task_id,)).fetchone()
            return dict(row) if row else None

    # ── 2. Test Plans ─────────────────────────────────────────────────

    def save_test_plan(
        self,
        plan_id: str,
        task_id: str,
        strategy: str,
        target: str,
        environment_profile: Dict[str, Any],
        counts: Dict[str, int],
        version: str = "1.0.0",
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO test_plans (
                    plan_id, task_id, version, strategy, target,
                    environment_profile, total_cases, p0_count, p1_count,
                    p2_count, p3_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                plan_id, task_id, version, strategy, target,
                json.dumps(environment_profile),
                counts.get("total", 0),
                counts.get("P0", 0),
                counts.get("P1", 0),
                counts.get("P2", 0),
                counts.get("P3", 0),
                now
            ))

    def get_test_plan(self, plan_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT * FROM test_plans WHERE plan_id = ?", (plan_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["environment_profile"] = json.loads(d["environment_profile"])
            return d

    # ── 3. Test Cases ─────────────────────────────────────────────────

    def record_test_case(
        self,
        test_id: str,
        plan_id: str,
        task_id: str,
        title: str,
        purpose: str = "",
        category: str = "UNIT",
        priority: str = "P1",
        preconditions: Optional[List[str]] = None,
        inputs: Optional[Dict[str, Any]] = None,
        steps: Optional[List[str]] = None,
        expected_result: str = "",
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO test_cases (
                    test_id, plan_id, task_id, title, purpose, category,
                    priority, preconditions, inputs, steps, expected_result,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
            """, (
                test_id, plan_id, task_id, title, purpose, category, priority,
                json.dumps(preconditions or []),
                json.dumps(inputs or {}),
                json.dumps(steps or []),
                expected_result,
                now
            ))

    def update_test_case(
        self,
        test_id: str,
        status: str,
        actual_result: str = "",
        duration_ms: float = 0.0,
        is_flaky: bool = False,
        retry_count: int = 0,
    ) -> None:
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                UPDATE test_cases SET
                    status = ?,
                    actual_result = ?,
                    duration_ms = ?,
                    is_flaky = ?,
                    retry_count = ?
                WHERE test_id = ?
            """, (status, _scrub_secrets(actual_result), duration_ms, 1 if is_flaky else 0, retry_count, test_id))

    def get_test_cases(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            rows = conn.execute("SELECT * FROM test_cases WHERE task_id = ? ORDER BY created_at ASC", (task_id,)).fetchall()
            results = []
            for r in rows:
                d = dict(r)
                d["preconditions"] = json.loads(d["preconditions"])
                d["inputs"] = json.loads(d["inputs"])
                d["steps"] = json.loads(d["steps"])
                results.append(d)
            return results

    # ── 4. Test Executions ────────────────────────────────────────────

    def record_test_execution(
        self,
        execution_id: str,
        test_id: str,
        task_id: str,
        run_number: int,
        command: str,
        exit_code: int,
        stdout: str,
        stderr: str,
        duration_ms: float,
        status: str,
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO test_executions (
                    execution_id, test_id, task_id, run_number, command,
                    exit_code, stdout, stderr, duration_ms, status, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                execution_id, test_id, task_id, run_number,
                _scrub_secrets(command),
                exit_code,
                _scrub_secrets(stdout[:MAX_TEXT_CHARS]),
                _scrub_secrets(stderr[:MAX_TEXT_CHARS]),
                duration_ms,
                status,
                now
            ))

    def list_executions_for_test(self, test_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            rows = conn.execute("SELECT * FROM test_executions WHERE test_id = ? ORDER BY run_number ASC", (test_id,)).fetchall()
            return [dict(r) for r in rows]

    # ── 5. Evidence Collection ────────────────────────────────────────

    def record_evidence(
        self,
        evidence_id: str,
        task_id: str,
        test_id: str,
        evidence_type: str,
        evidence_source: str,
        evidence_data: Dict[str, Any],
        confidence: float = 1.0,
    ) -> None:
        now = time.time()
        scrubbed = _scrub_secrets(json.dumps(evidence_data))
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO test_evidence (
                    evidence_id, task_id, test_id, evidence_type,
                    evidence_source, evidence_data, confidence, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                evidence_id, task_id, test_id, evidence_type,
                evidence_source, scrubbed, confidence, now
            ))

    def get_evidence_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            rows = conn.execute("SELECT * FROM test_evidence WHERE task_id = ? ORDER BY timestamp ASC", (task_id,)).fetchall()
            res = []
            for r in rows:
                d = dict(r)
                d["evidence_data"] = json.loads(d["evidence_data"])
                res.append(d)
            return res

    # ── 6. Bug Reporting ──────────────────────────────────────────────

    def record_bug_report(
        self,
        bug_id: str,
        task_id: str,
        test_id: str,
        summary: str,
        severity: str = "HIGH",
        priority: str = "P1",
        environment: str = "",
        preconditions: str = "",
        steps: Optional[List[str]] = None,
        expected: str = "",
        actual: str = "",
        reproducibility: str = "always",
        suspected_layer: str = "product",
        suspected_root_cause: str = "",
        workaround: str = "",
        status: str = "OPEN",
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO bug_reports (
                    bug_id, task_id, test_id, summary, severity, priority,
                    environment, preconditions, steps, expected, actual,
                    reproducibility, suspected_layer, suspected_root_cause,
                    workaround, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                bug_id, task_id, test_id,
                _scrub_secrets(summary),
                severity, priority, environment, preconditions,
                json.dumps(steps or []),
                _scrub_secrets(expected),
                _scrub_secrets(actual),
                reproducibility, suspected_layer,
                _scrub_secrets(suspected_root_cause),
                _scrub_secrets(workaround),
                status, now
            ))

    def get_bug_reports(self, task_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            if task_id:
                rows = conn.execute("SELECT * FROM bug_reports WHERE task_id = ? ORDER BY created_at DESC", (task_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM bug_reports ORDER BY created_at DESC").fetchall()
            res = []
            for r in rows:
                d = dict(r)
                d["steps"] = json.loads(d["steps"])
                res.append(d)
            return res

    # ── 7. Regression Runs ────────────────────────────────────────────

    def record_regression_run(
        self,
        regression_id: str,
        task_id: str,
        bug_id: str,
        original_status: str,
        fix_status: str,
        tests_rerun: int,
        passed: int,
        failed: int,
        verdict: str,
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO regression_runs (
                    regression_id, task_id, bug_id, original_status,
                    fix_status, tests_rerun, passed, failed, verdict, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                regression_id, task_id, bug_id, original_status,
                fix_status, tests_rerun, passed, failed, verdict, now
            ))

    def get_regression_runs(self, bug_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            if bug_id:
                rows = conn.execute("SELECT * FROM regression_runs WHERE bug_id = ? ORDER BY timestamp DESC", (bug_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM regression_runs ORDER BY timestamp DESC").fetchall()
            return [dict(r) for r in rows]

    # ── 8. Flaky Tests ────────────────────────────────────────────────

    def record_flaky_test(
        self,
        test_signature: str,
        passed: bool,
        suspected_cause: str = "",
    ) -> float:
        """Update flaky test stats and return current flakiness score (0.0 to 1.0)."""
        now = time.time()
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT * FROM flaky_tests WHERE test_signature = ?", (test_signature,)).fetchone()
            if not row:
                pass_c = 1 if passed else 0
                fail_c = 0 if passed else 1
                total = pass_c + fail_c
                score = min(pass_c, fail_c) / max(total, 1) * 2.0
                conn.execute("""
                    INSERT INTO flaky_tests (
                        test_signature, first_detected, last_detected,
                        pass_count, fail_count, flakiness_score, suspected_cause
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (test_signature, now, now, pass_c, fail_c, score, suspected_cause))
                return score
            else:
                pass_c = row["pass_count"] + (1 if passed else 0)
                fail_c = row["fail_count"] + (0 if passed else 1)
                total = pass_c + fail_c
                # Score is higher when ratio of pass/fail is closer to 50/50
                score = round((min(pass_c, fail_c) / max(total, 1)) * 2.0, 3)
                cause = suspected_cause or row["suspected_cause"]
                conn.execute("""
                    UPDATE flaky_tests SET
                        last_detected = ?,
                        pass_count = ?,
                        fail_count = ?,
                        flakiness_score = ?,
                        suspected_cause = ?
                    WHERE test_signature = ?
                """, (now, pass_c, fail_c, score, cause, test_signature))
                return score

    def get_flaky_tests(self, min_score: float = 0.2) -> List[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM flaky_tests WHERE flakiness_score >= ? ORDER BY flakiness_score DESC",
                (min_score,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── 9. Fixtures Metadata ──────────────────────────────────────────

    def record_fixture(
        self,
        fixture_id: str,
        name: str,
        fixture_type: str,
        path: str,
        is_sanitized: bool = True,
        cleanup_required: bool = True,
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO fixtures_metadata (
                    fixture_id, name, fixture_type, path,
                    is_sanitized, cleanup_required, is_cleaned, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """, (fixture_id, name, fixture_type, path, 1 if is_sanitized else 0, 1 if cleanup_required else 0, now))

    def mark_fixture_cleaned(self, fixture_id: str) -> None:
        with self._lock, self._get_conn() as conn:
            conn.execute("UPDATE fixtures_metadata SET is_cleaned = 1 WHERE fixture_id = ?", (fixture_id,))

    def get_uncleaned_fixtures(self) -> List[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM fixtures_metadata WHERE cleanup_required = 1 AND is_cleaned = 0"
            ).fetchall()
            return [dict(r) for r in rows]

    # ── 10. Environment Profiles ──────────────────────────────────────

    def save_environment_profile(
        self,
        profile_id: str,
        os_name: str,
        os_version: str = "",
        python_version: str = "",
        node_version: str = "",
        active_services: Optional[List[str]] = None,
        active_ports: Optional[List[int]] = None,
        git_commit: str = "",
        git_branch: str = "",
    ) -> None:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO environment_profiles (
                    profile_id, os_name, os_version, python_version, node_version,
                    active_services, active_ports, git_commit, git_branch, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                profile_id, os_name, os_version, python_version, node_version,
                json.dumps(active_services or []),
                json.dumps(active_ports or []),
                git_commit, git_branch, now
            ))

    def get_latest_environment_profile(self) -> Optional[Dict[str, Any]]:
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT * FROM environment_profiles ORDER BY timestamp DESC LIMIT 1").fetchone()
            if not row:
                return None
            d = dict(row)
            d["active_services"] = json.loads(d["active_services"])
            d["active_ports"] = json.loads(d["active_ports"])
            return d

    # ── 11. Performance Baselines ─────────────────────────────────────

    def record_performance_baseline(
        self,
        metric_name: str,
        system_under_test: str,
        operation: str,
        baseline_value: float,
        current_value: float,
        unit: str = "ms",
    ) -> Dict[str, Any]:
        now = time.time()
        degradation = 0.0
        if baseline_value > 0:
            degradation = round(((current_value - baseline_value) / baseline_value) * 100.0, 2)

        status = "STABLE"
        if degradation > 25.0:
            status = "DEGRADED"
        elif degradation < -10.0:
            status = "IMPROVED"

        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO performance_baselines (
                    metric_name, system_under_test, operation,
                    baseline_value, current_value, unit,
                    degradation_percent, status, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                metric_name, system_under_test, operation,
                baseline_value, current_value, unit,
                degradation, status, now
            ))

        return {
            "metric_name": metric_name,
            "baseline": baseline_value,
            "current": current_value,
            "degradation_percent": degradation,
            "status": status,
        }

    # ── 12. Resource Locks ────────────────────────────────────────────

    def acquire_resource_lock(self, resource_name: str, task_id: str, ttl_seconds: float = 60.0) -> bool:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT * FROM resource_locks WHERE resource_name = ? AND is_active = 1", (resource_name,)).fetchone()
            if row:
                # Check if expired
                if now - row["acquired_at"] > row["ttl_seconds"]:
                    conn.execute("UPDATE resource_locks SET is_active = 0 WHERE resource_name = ?", (resource_name,))
                elif row["task_id"] != task_id:
                    return False

            lock_id = f"lock_{int(now*1000)}"
            conn.execute("""
                INSERT OR REPLACE INTO resource_locks (lock_id, resource_name, task_id, acquired_at, ttl_seconds, is_active)
                VALUES (?, ?, ?, ?, ?, 1)
            """, (lock_id, resource_name, task_id, now, ttl_seconds))
            return True

    def release_resource_lock(self, resource_name: str, task_id: str) -> None:
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                UPDATE resource_locks SET is_active = 0
                WHERE resource_name = ? AND task_id = ?
            """, (resource_name, task_id))

    def is_resource_locked(self, resource_name: str) -> bool:
        now = time.time()
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT * FROM resource_locks WHERE resource_name = ? AND is_active = 1", (resource_name,)).fetchone()
            if not row:
                return False
            if now - row["acquired_at"] > row["ttl_seconds"]:
                conn.execute("UPDATE resource_locks SET is_active = 0 WHERE resource_name = ?", (resource_name,))
                return False
            return True

    # ── 13. QA Memory ─────────────────────────────────────────────────

    def set_memory(self, key: str, value: Any, category: str = "general", confidence: float = 1.0) -> None:
        now = time.time()
        val_str = json.dumps(value) if not isinstance(value, str) else value
        with self._lock, self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO qa_memory (key, value, category, confidence, updated_at)
                VALUES (?, ?, ?, ?, ?)
            """, (key, _scrub_secrets(val_str), category, confidence, now))

    def get_memory(self, key: str) -> Optional[Any]:
        with self._lock, self._get_conn() as conn:
            row = conn.execute("SELECT value FROM qa_memory WHERE key = ?", (key,)).fetchone()
            if not row:
                return None
            val = row["value"]
            try:
                return json.loads(val)
            except Exception:
                return val


def get_testing_qa_db(db_path: Optional[str] = None) -> TestingQADB:
    """Singleton getter for TestingQADB."""
    with TestingQADB._init_lock:
        if TestingQADB._instance is None or (db_path and TestingQADB._instance.db_path != db_path):
            TestingQADB._instance = TestingQADB(db_path=db_path)
        return TestingQADB._instance
