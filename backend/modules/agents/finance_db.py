"""
NOVA FINANCE AGENT — PERSISTENCE & AUDIT ENGINE
═══════════════════════════════════════════════
Thread-safe SQLite database (nova_finance_agent.db) with WAL mode.

Tables:
  1. finance_tasks            – Task lifecycle, objective, domain, status, priority, risk, currencies.
  2. finance_contexts         – Active financial context (entities, companies, fiscal periods, base currency).
  3. finance_sources          – Provenance of financial data (source, URL/file, date, confidence).
  4. financial_metrics        – Calculated metrics with formula, inputs, result, unit, confidence, validation.
  5. financial_models         – Reusable financial models (DCF, forecasts, sensitivity, scenarios).
  6. financial_reports        – Generated executive reports, summaries, tables.
  7. financial_transactions   – Ingested and analyzed transaction records with currency normalization.
  8. financial_assumptions    – Explicit model assumptions and sensitivity variables.
  9. financial_scenarios      – Scenario configurations (Base, Best, Worst, Custom).
 10. financial_anomalies      – Detected anomalies (duplicate, unusual spike, mismatch) with evidence.
 11. finance_checkpoints      – Serialized task state for pause, resume, and recovery.
 12. finance_execution_history – Auditable log of high-impact action previews, authorizations, and executions.
 13. finance_memory           – Stable financial knowledge, user preferences, company profiles (strictly NO secrets).

Security & Safety:
  • Sensitive tokens, credentials, passwords, session cookies, and private keys are scrubbed.
  • Idempotency keys prevent duplicate payments/orders/transfers.
  • Thread-safe operations via dedicated RLock and WAL mode.
"""

from __future__ import annotations

import os
import re
import time
import json
import sqlite3
import logging
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.finance_db")

DB_FILE_NAME   = "nova_finance_agent.db"
MAX_TEXT_CHARS = 16_000   # Max characters to store for text fields

_SECRET_PATTERNS = [
    re.compile(r"""(?i)["']?(password|passwd|pwd|secret|api_?key|token|bearer|auth|private_?key)["']?\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
    re.compile(r'(?i)\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'(?i)-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----'),
    re.compile(r'(?i)\b(?:otp|code|pin|verification\s*code)\b(?:\s+(?:is|:|:=|=)|\s*[:=])?\s*([0-9]{4,8})\b'),
]

_SECRET_REPLS = [
    lambda m: f"{m.group(1)}=[REDACTED_API_KEY]" if ("api" in m.group(1).lower() or "key" in m.group(1).lower()) else f"{m.group(1)}=<REDACTED>",
    lambda m: "[REDACTED_API_KEY]",
    lambda m: "[REDACTED_PRIVATE_KEY]",
    lambda m: "OTP:<REDACTED>",
]


def _scrub_secrets(text: str) -> str:
    """Redact passwords, sensitive PII, API tokens, and private keys from text."""
    if not text or not isinstance(text, str):
        return text or ""
    for pat, repl in zip(_SECRET_PATTERNS, _SECRET_REPLS):
        text = pat.sub(repl, text)
    return text


def _scrub_dict(obj: Any) -> Any:
    """Recursively scrub sensitive keys from dictionaries."""
    if isinstance(obj, dict):
        return {
            k: "<REDACTED>" if any(s in k.lower() for s in ["secret", "api_key", "password", "token", "auth", "private_key"]) else _scrub_dict(v)
            for k, v in obj.items()
        }
    elif isinstance(obj, list):
        return [_scrub_dict(x) for x in obj]
    return obj


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class FinanceDB:
    """Thread-safe SQLite storage for Nova Finance Agent telemetry, models, calculations, and memory."""
    __test__ = False

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _get_default_db_path()
        self._lock = threading.RLock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        if self.db_path == ":memory:":
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._mem_conn.row_factory = sqlite3.Row
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=15000;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    # 1. finance_tasks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS finance_tasks (
                            task_id TEXT PRIMARY KEY,
                            parent_task_id TEXT,
                            objective TEXT NOT NULL,
                            domain TEXT NOT NULL,
                            status TEXT NOT NULL,
                            priority TEXT,
                            risk_level TEXT,
                            base_currency TEXT NOT NULL DEFAULT 'USD',
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            completed_at REAL,
                            final_result_json TEXT,
                            error_message TEXT
                        );
                    """)

                    # 2. finance_contexts
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS finance_contexts (
                            context_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            entity_name TEXT,
                            fiscal_period TEXT,
                            base_currency TEXT NOT NULL DEFAULT 'USD',
                            created_at REAL NOT NULL,
                            metadata_json TEXT,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 3. finance_sources
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS finance_sources (
                            source_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            title TEXT NOT NULL,
                            location_ref TEXT,
                            retrieval_timestamp REAL NOT NULL,
                            confidence REAL DEFAULT 1.0,
                            notes TEXT,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 4. financial_metrics
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS financial_metrics (
                            metric_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            metric_name TEXT NOT NULL,
                            formula TEXT,
                            inputs_json TEXT,
                            result REAL NOT NULL,
                            unit TEXT NOT NULL,
                            confidence REAL NOT NULL,
                            validation_status TEXT NOT NULL,
                            calculated_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 5. financial_models
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS financial_models (
                            model_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            model_type TEXT NOT NULL,
                            inputs_json TEXT NOT NULL,
                            assumptions_json TEXT NOT NULL,
                            outputs_json TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 6. financial_reports
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS financial_reports (
                            report_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            title TEXT NOT NULL,
                            report_type TEXT NOT NULL,
                            summary TEXT NOT NULL,
                            content_markdown TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 7. financial_transactions
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS financial_transactions (
                            tx_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            tx_date TEXT NOT NULL,
                            description TEXT NOT NULL,
                            amount REAL NOT NULL,
                            currency TEXT NOT NULL,
                            original_amount REAL,
                            original_currency TEXT,
                            conversion_rate REAL DEFAULT 1.0,
                            category TEXT,
                            vendor TEXT,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 8. financial_assumptions
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS financial_assumptions (
                            assumption_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            name TEXT NOT NULL,
                            value REAL NOT NULL,
                            unit TEXT,
                            description TEXT,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 9. financial_scenarios
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS financial_scenarios (
                            scenario_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            scenario_name TEXT NOT NULL,
                            variables_json TEXT NOT NULL,
                            results_json TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 10. financial_anomalies
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS financial_anomalies (
                            anomaly_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            anomaly_type TEXT NOT NULL,
                            severity TEXT NOT NULL,
                            description TEXT NOT NULL,
                            evidence_json TEXT NOT NULL,
                            detected_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 11. finance_checkpoints
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS finance_checkpoints (
                            checkpoint_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            phase TEXT NOT NULL,
                            state_json TEXT NOT NULL,
                            saved_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 12. finance_execution_history
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS finance_execution_history (
                            action_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            action_type TEXT NOT NULL,
                            target TEXT NOT NULL,
                            amount REAL,
                            currency TEXT,
                            idempotency_key TEXT UNIQUE,
                            authorized INTEGER NOT NULL DEFAULT 0,
                            status TEXT NOT NULL,
                            evidence_json TEXT,
                            executed_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES finance_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 13. finance_memory
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS finance_memory (
                            memory_key TEXT PRIMARY KEY,
                            category TEXT NOT NULL,
                            memory_val_json TEXT NOT NULL,
                            updated_at REAL NOT NULL
                        );
                    """)

                    # Indices for performance
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_finance_tasks_status ON finance_tasks(status);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_finance_metrics_task ON financial_metrics(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_finance_tx_task ON financial_transactions(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_finance_anom_task ON financial_anomalies(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_finance_exec_idemp ON finance_execution_history(idempotency_key);")

            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Task Operations
    # ─────────────────────────────────────────────────────────────

    def list_tables(self) -> List[str]:
        """Returns list of all table names in the finance agent database."""
        return self.get_all_table_names()

    def record_task(
        self,
        task_id: str,
        objective: str,
        domain: str = "GENERAL",
        parent_task_id: Optional[str] = None,
        status: str = "RECEIVED",
        priority: str = "NORMAL",
        risk_level: str = "LOW",
        base_currency: str = "USD",
    ) -> None:
        now = time.time()
        scrubbed_obj = _scrub_secrets(objective)[:MAX_TEXT_CHARS]
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO finance_tasks (
                            task_id, parent_task_id, objective, domain, status,
                            priority, risk_level, base_currency, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            task_id,
                            parent_task_id,
                            scrubbed_obj,
                            domain.upper(),
                            status,
                            priority,
                            risk_level,
                            base_currency.upper(),
                            now,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def save_task(
        self,
        task_id: str,
        user_goal: Optional[str] = None,
        objective: Optional[str] = None,
        domain: str = "GENERAL",
        parent_task_id: Optional[str] = None,
        status: str = "RECEIVED",
        priority: str = "NORMAL",
        risk_level: str = "LOW",
        currency: Optional[str] = None,
        base_currency: Optional[str] = None,
    ) -> None:
        """Alias supporting user_goal and currency parameter naming."""
        obj = user_goal or objective or "Financial Task"
        cur = currency or base_currency or "USD"
        return self.record_task(
            task_id=task_id,
            objective=obj,
            domain=domain,
            parent_task_id=parent_task_id,
            status=status,
            priority=priority,
            risk_level=risk_level,
            base_currency=cur,
        )

    def update_task_status(
        self,
        task_id: str,
        status: str,
        final_result: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
    ) -> None:
        now = time.time()
        completed = now if status in ("COMPLETED", "SUCCESS", "FAILED", "CANCELLED") else None
        res_json = _scrub_secrets(json.dumps(final_result)) if final_result else None
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        UPDATE finance_tasks
                        SET status = ?, updated_at = ?, completed_at = COALESCE(?, completed_at),
                            final_result_json = COALESCE(?, final_result_json),
                            error_message = COALESCE(?, error_message)
                        WHERE task_id = ?
                        """,
                        (status, now, completed, res_json, error_message, task_id),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute("SELECT * FROM finance_tasks WHERE task_id = ?", (task_id,)).fetchone()
                if not row:
                    return None
                data = dict(row)
                if "objective" in data:
                    data["user_goal"] = data["objective"]
                if data.get("final_result_json"):
                    try:
                        data["final_result"] = json.loads(data["final_result_json"])
                    except Exception:
                        data["final_result"] = {}
                return data
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Sources Operations
    # ─────────────────────────────────────────────────────────────

    def record_source(
        self,
        task_id: str,
        title: str,
        source_type: Optional[str] = "GENERAL",
        location: Optional[str] = None,
        location_ref: Optional[str] = None,
        publication_date: Optional[str] = None,
        confidence: float = 1.0,
        notes: Optional[str] = None,
        source_id: Optional[str] = None,
    ) -> int:
        loc = location or location_ref or ""
        sid = source_id or f"src_{uuid.uuid4().hex[:8]}"
        now = time.time()
        combined_notes = f"type={source_type}; pub={publication_date or ''}; {notes or ''}"
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO finance_sources (
                            source_id, task_id, title, location_ref, retrieval_timestamp, confidence, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            sid,
                            task_id,
                            _scrub_secrets(title),
                            loc,
                            now,
                            float(confidence),
                            combined_notes,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return 1

    def get_sources(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute("SELECT * FROM finance_sources WHERE task_id = ?", (task_id,)).fetchall()
                res = []
                for r in rows:
                    d = dict(r)
                    notes_str = d.get("notes") or ""
                    st = "GENERAL"
                    if "type=" in notes_str:
                        st = notes_str.split("type=")[1].split(";")[0].strip()
                    d["source_type"] = st
                    res.append(d)
                return res
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Metrics Operations
    # ─────────────────────────────────────────────────────────────

    def record_metric(
        self,
        task_id: str,
        metric_name: str,
        result: float,
        unit: str = "ratio",
        formula: Optional[str] = None,
        inputs: Optional[Dict[str, Any]] = None,
        confidence: float = 1.0,
        validation_status: str = "PASSED",
        metric_id: Optional[str] = None,
    ) -> str:
        metric_id = metric_id or f"met_{uuid.uuid4().hex[:8]}"
        now = time.time()
        inputs_json = _scrub_secrets(json.dumps(inputs)) if inputs else None
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO financial_metrics (
                            metric_id, task_id, metric_name, formula, inputs_json,
                            result, unit, confidence, validation_status, calculated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            metric_id,
                            task_id,
                            metric_name,
                            formula,
                            inputs_json,
                            float(result),
                            unit,
                            float(confidence),
                            validation_status,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return metric_id

    def get_metrics_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute("SELECT * FROM financial_metrics WHERE task_id = ?", (task_id,)).fetchall()
                res = []
                for r in rows:
                    d = dict(r)
                    if d.get("inputs_json"):
                        try:
                            d["inputs"] = json.loads(d["inputs_json"])
                        except Exception:
                            d["inputs"] = {}
                    res.append(d)
                return res
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Models & Scenarios Operations
    # ─────────────────────────────────────────────────────────────

    def record_model(
        self,
        task_id: str,
        model_type: str,
        inputs: Dict[str, Any],
        assumptions: Dict[str, Any],
        outputs: Dict[str, Any],
        model_id: Optional[str] = None,
    ) -> str:
        model_id = model_id or f"mod_{uuid.uuid4().hex[:8]}"
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO financial_models (
                            model_id, task_id, model_type, inputs_json, assumptions_json, outputs_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            model_id,
                            task_id,
                            model_type,
                            _scrub_secrets(json.dumps(inputs)),
                            _scrub_secrets(json.dumps(assumptions)),
                            _scrub_secrets(json.dumps(outputs)),
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return model_id

    def record_scenario(
        self,
        task_id: str,
        scenario_name: str,
        variables: Dict[str, Any],
        results: Dict[str, Any],
        scenario_id: Optional[str] = None,
    ) -> str:
        scenario_id = scenario_id or f"scen_{uuid.uuid4().hex[:8]}"
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO financial_scenarios (
                            scenario_id, task_id, scenario_name, variables_json, results_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            scenario_id,
                            task_id,
                            scenario_name,
                            _scrub_secrets(json.dumps(variables)),
                            _scrub_secrets(json.dumps(results)),
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return scenario_id

    # ─────────────────────────────────────────────────────────────
    # Transaction Ingestion Operations
    # ─────────────────────────────────────────────────────────────

    def record_transaction(
        self,
        task_id: str,
        tx_date: str,
        description: str,
        amount: float,
        currency: str,
        original_amount: Optional[float] = None,
        original_currency: Optional[str] = None,
        conversion_rate: float = 1.0,
        category: Optional[str] = None,
        vendor: Optional[str] = None,
        tx_id: Optional[str] = None,
    ) -> str:
        tx_id = tx_id or f"tx_{uuid.uuid4().hex[:8]}"
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO financial_transactions (
                            tx_id, task_id, tx_date, description, amount, currency,
                            original_amount, original_currency, conversion_rate, category, vendor, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tx_id,
                            task_id,
                            tx_date,
                            _scrub_secrets(description)[:200],
                            float(amount),
                            currency.upper(),
                            float(original_amount) if original_amount is not None else float(amount),
                            (original_currency or currency).upper(),
                            float(conversion_rate),
                            category,
                            vendor,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return tx_id

    def get_transactions_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute("SELECT * FROM financial_transactions WHERE task_id = ?", (task_id,)).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Anomaly Operations
    # ─────────────────────────────────────────────────────────────

    def record_anomaly(
        self,
        task_id: str,
        anomaly_type: str,
        severity: str,
        description: str,
        evidence: Dict[str, Any],
        anomaly_id: Optional[str] = None,
    ) -> str:
        anomaly_id = anomaly_id or f"anom_{uuid.uuid4().hex[:8]}"
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO financial_anomalies (
                            anomaly_id, task_id, anomaly_type, severity, description, evidence_json, detected_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            anomaly_id,
                            task_id,
                            anomaly_type,
                            severity.upper(),
                            _scrub_secrets(description)[:500],
                            _scrub_secrets(json.dumps(evidence)),
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return anomaly_id

    def get_anomalies_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute("SELECT * FROM financial_anomalies WHERE task_id = ?", (task_id,)).fetchall()
                res = []
                for r in rows:
                    d = dict(r)
                    if d.get("evidence_json"):
                        try:
                            d["evidence"] = json.loads(d["evidence_json"])
                        except Exception:
                            d["evidence"] = {}
                    res.append(d)
                return res
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Checkpoints & Execution History
    # ─────────────────────────────────────────────────────────────

    def save_checkpoint(
        self,
        task_id: str,
        phase: Optional[str] = None,
        state: Optional[Dict[str, Any]] = None,
        checkpoint_id: Optional[str] = None,
        step_name: Optional[str] = None,
        completed_steps: Optional[List[str]] = None,
        current_state: Optional[Dict[str, Any]] = None,
        remaining_steps: Optional[List[str]] = None,
    ) -> str:
        checkpoint_id = checkpoint_id or f"chk_{uuid.uuid4().hex[:8]}"
        effective_phase = phase or step_name or "checkpoint"
        effective_state = dict(state or {})
        if step_name is not None:
            effective_state["step_name"] = step_name
        if completed_steps is not None:
            effective_state["completed_steps"] = completed_steps
        if current_state is not None:
            effective_state["current_state"] = current_state
        if remaining_steps is not None:
            effective_state["remaining_steps"] = remaining_steps

        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO finance_checkpoints (
                            checkpoint_id, task_id, phase, state_json, saved_at
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (checkpoint_id, task_id, effective_phase, _scrub_secrets(json.dumps(effective_state)), now),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return checkpoint_id

    def get_checkpoint(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Alias for get_latest_checkpoint with unpacked state attributes."""
        return self.get_latest_checkpoint(task_id)

    def get_latest_checkpoint(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM finance_checkpoints WHERE task_id = ? ORDER BY saved_at DESC LIMIT 1",
                    (task_id,),
                ).fetchone()
                if not row:
                    return None
                d = dict(row)
                if d.get("state_json"):
                    try:
                        st = json.loads(d["state_json"])
                        d["state"] = st
                        if isinstance(st, dict):
                            for k, v in st.items():
                                if k not in d:
                                    d[k] = v
                    except Exception:
                        d["state"] = {}
                return d
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_execution_action(
        self,
        task_id: str,
        action_type: str,
        target: str,
        amount: Optional[float] = None,
        currency: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        authorized: bool = False,
        status: str = "PREPARED",
        evidence: Optional[Dict[str, Any]] = None,
        action_id: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """
        Records financial execution attempt. Enforces idempotency via idempotency_key.
        Returns (success, action_id_or_err).
        """
        action_id = action_id or f"act_{uuid.uuid4().hex[:8]}"
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    try:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO finance_tasks (
                                task_id, objective, domain, status, priority, risk_level, base_currency, created_at, updated_at
                            ) VALUES (?, ?, 'BUSINESS', 'ACTIVE', 'NORMAL', 'LOW', ?, ?, ?)
                            """,
                            (task_id, f"Execution action {action_type}", (currency or "USD").upper(), now, now),
                        )
                        conn.execute(
                            """
                            INSERT INTO finance_execution_history (
                                action_id, task_id, action_type, target, amount, currency,
                                idempotency_key, authorized, status, evidence_json, executed_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                action_id,
                                task_id,
                                action_type,
                                target,
                                float(amount) if amount is not None else None,
                                currency.upper() if currency else None,
                                idempotency_key,
                                1 if authorized else 0,
                                status,
                                _scrub_secrets(json.dumps(evidence)) if evidence else None,
                                now,
                            ),
                        )
                        return True, action_id
                    except sqlite3.IntegrityError as e:
                        if "UNIQUE constraint failed: finance_execution_history.idempotency_key" in str(e):
                            return False, f"DUPLICATE_ACTION_PREVENTED: Idempotency key '{idempotency_key}' already processed."
                        return False, str(e)
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Reports & Memory
    # ─────────────────────────────────────────────────────────────

    def save_report(
        self,
        task_id: str,
        title: str,
        report_type: str,
        summary: str,
        content_markdown: str,
        report_id: Optional[str] = None,
    ) -> str:
        report_id = report_id or f"rep_{uuid.uuid4().hex[:8]}"
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO financial_reports (
                            report_id, task_id, title, report_type, summary, content_markdown, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (report_id, task_id, title, report_type, summary, content_markdown, now),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return report_id

    def save_memory(self, memory_key: str, category: str, data: Dict[str, Any]) -> None:
        now = time.time()
        cleaned = _scrub_dict(data)
        val_json = _scrub_secrets(json.dumps(cleaned))
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO finance_memory (
                            memory_key, category, memory_val_json, updated_at
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (memory_key, category, val_json, now),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_memory(self, memory_key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT memory_val_json FROM finance_memory WHERE memory_key = ?",
                    (memory_key,),
                ).fetchone()
                if not row:
                    return None
                return json.loads(row["memory_val_json"])
            except Exception:
                return None
            finally:
                if self._mem_conn is None:
                    conn.close()

    def set_memory(self, memory_key: str, data: Dict[str, Any], category: str = "general") -> None:
        self.save_memory(memory_key=memory_key, category=category, data=data)

    def get_all_table_names(self) -> List[str]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                return [r["name"] for r in rows if not r["name"].startswith("sqlite_")]
            finally:
                if self._mem_conn is None:
                    conn.close()

    def close(self) -> None:
        with self._lock:
            if self._mem_conn is not None:
                try:
                    self._mem_conn.close()
                except Exception:
                    pass
                self._mem_conn = None


_finance_db_instance: Optional[FinanceDB] = None
_finance_db_lock = threading.Lock()


def get_finance_db(db_path: Optional[str] = None) -> FinanceDB:
    global _finance_db_instance
    with _finance_db_lock:
        if _finance_db_instance is None:
            _finance_db_instance = FinanceDB(db_path=db_path)
        return _finance_db_instance
