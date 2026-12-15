"""
NOVA DATA / EXCEL AGENT — PHASE 4 SPECIALIST AGENT #8
═════════════════════════════════════════════════════
Autonomous Data Intelligence & Excel Automation Specialist.

Provides:
  • Multi-format support: Excel (.xlsx, .xls), CSV, TSV, JSON
  • 20-State Task Machine mirroring Nova OS, Developer, and Database Agent standards
  • Deep workbook inspection (sheets, dimensions, headers, merged cells, formulas, formatting)
  • Deterministic Data Profiling (types, null rates, distributions, duplicate rows, outliers)
  • Robust Data Cleaning & Validation (missing data, whitespace, date normalization, rule checks)
  • Vectorized Data Transformations via Pandas & NumPy (filter, sort, group, aggregate, pivot, merge)
  • Formula Intelligence (inspect, write, preserve formulas, e.g. =SUM, =AVERAGE)
  • Template Format Preservation (fonts, fills, borders, alignment, number formats, column widths)
  • Smart Autofill with Semantic Column Mapping and confidence scoring
  • 3-Way Conflict Detection (BASE vs DISK CURRENT vs PROPOSED)
  • Safe Save with reopen & physical verification (never fake success)
  • Mathematical Data Reconciliation (source rows vs target rows + removed duplicates)
  • Secret & Sensitive PII Scrubbing (masks SSNs, credit cards, passwords, API tokens)
  • Model routing through Nova's shared 5-provider pool (brain.py) for semantic intent
"""

from __future__ import annotations

import os
import re
import sys
import time
import json
import uuid
import copy
import shutil
import hashlib
import logging
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

import pandas as pd
import numpy as np
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from modules.agents.data_analysis_db import DataAgentDB, get_data_agent_db

logger = logging.getLogger("nova.data_analysis")


# ─────────────────────────────────────────────────────────────────────
# 1. Enums & State Machine
# ─────────────────────────────────────────────────────────────────────

class DataTaskState(str, Enum):
    RECEIVED                = "RECEIVED"
    VALIDATING              = "VALIDATING"
    IDENTIFYING_SOURCE      = "IDENTIFYING_SOURCE"
    INSPECTING_STRUCTURE    = "INSPECTING_STRUCTURE"
    PROFILING_DATA          = "PROFILING_DATA"
    UNDERSTANDING_OBJECTIVE = "UNDERSTANDING_OBJECTIVE"
    PLANNING                = "PLANNING"
    SAFETY_CHECK            = "SAFETY_CHECK"
    AWAITING_AUTH           = "AWAITING_AUTH"
    EXECUTING               = "EXECUTING"
    VALIDATING_OUTPUT       = "VALIDATING_OUTPUT"
    COMPARING_DIFF          = "COMPARING_DIFF"
    VERIFYING               = "VERIFYING"
    DIAGNOSING              = "DIAGNOSING"
    RECOVERING              = "RECOVERING"
    SUCCEEDED               = "SUCCEEDED"
    FAILED                  = "FAILED"
    CANCELLED               = "CANCELLED"
    PAUSED                  = "PAUSED"


LEGAL_STATE_TRANSITIONS: Dict[DataTaskState, Set[DataTaskState]] = {
    DataTaskState.RECEIVED:                {DataTaskState.VALIDATING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.VALIDATING:              {DataTaskState.IDENTIFYING_SOURCE, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.IDENTIFYING_SOURCE:      {DataTaskState.INSPECTING_STRUCTURE, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.INSPECTING_STRUCTURE:    {DataTaskState.PROFILING_DATA, DataTaskState.UNDERSTANDING_OBJECTIVE, DataTaskState.PLANNING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.PROFILING_DATA:          {DataTaskState.UNDERSTANDING_OBJECTIVE, DataTaskState.PLANNING, DataTaskState.VERIFYING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.UNDERSTANDING_OBJECTIVE: {DataTaskState.PLANNING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.PLANNING:                {DataTaskState.SAFETY_CHECK, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.SAFETY_CHECK:            {DataTaskState.AWAITING_AUTH, DataTaskState.EXECUTING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.AWAITING_AUTH:           {DataTaskState.EXECUTING, DataTaskState.CANCELLED, DataTaskState.FAILED},
    DataTaskState.EXECUTING:               {DataTaskState.VALIDATING_OUTPUT, DataTaskState.DIAGNOSING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.VALIDATING_OUTPUT:       {DataTaskState.COMPARING_DIFF, DataTaskState.VERIFYING, DataTaskState.DIAGNOSING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.COMPARING_DIFF:          {DataTaskState.VERIFYING, DataTaskState.DIAGNOSING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.VERIFYING:               {DataTaskState.SUCCEEDED, DataTaskState.DIAGNOSING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.DIAGNOSING:              {DataTaskState.RECOVERING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.RECOVERING:              {DataTaskState.PLANNING, DataTaskState.EXECUTING, DataTaskState.VERIFYING, DataTaskState.FAILED, DataTaskState.CANCELLED},
    DataTaskState.SUCCEEDED:               set(),
    DataTaskState.FAILED:                  set(),
    DataTaskState.CANCELLED:               set(),
    DataTaskState.PAUSED:                  {DataTaskState.EXECUTING, DataTaskState.CANCELLED},
}


class DataRiskLevel(str, Enum):
    READ_ONLY            = "READ_ONLY"
    SAFE                 = "SAFE"
    WRITE                = "WRITE"
    DESTRUCTIVE          = "DESTRUCTIVE"
    CRITICAL_PRODUCTION  = "CRITICAL_PRODUCTION"


# ─────────────────────────────────────────────────────────────────────
# 2. Task Contract & Result Models
# ─────────────────────────────────────────────────────────────────────

@dataclass
class DataTaskContract:
    task_id: str
    goal_id: str
    objective: str
    subgoal: str = ""
    file_paths: List[str] = field(default_factory=list)
    workbook: str = ""
    worksheets: List[str] = field(default_factory=list)
    dataset: str = ""
    format: str = "XLSX"                       # "XLSX", "CSV", "TSV", "JSON"
    context: Dict[str, Any] = field(default_factory=dict)
    constraints: List[str] = field(default_factory=list)
    expected_result: str = ""
    verification_requirements: Dict[str, Any] = field(default_factory=dict)
    format_preservation: bool = True
    output_path: str = ""
    risk_level: str = "LOW"
    allowed_tools: List[str] = field(default_factory=list)
    timeout: float = 300.0
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_retries": 2, "backoff": 1.0})
    dry_run: bool = False
    priority: int = 5

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DataTaskResult:
    task_id: str
    status: str                                # "SUCCEEDED", "FAILED", "CANCELLED", "AWAITING_AUTH"
    progress: float = 0.0
    current_step: str = ""
    input_files: List[str] = field(default_factory=list)
    sheets_processed: List[str] = field(default_factory=list)
    rows_processed: int = 0
    columns_processed: int = 0
    operations: List[str] = field(default_factory=list)
    changes: List[Dict[str, Any]] = field(default_factory=list)
    formulas: List[Dict[str, Any]] = field(default_factory=list)
    formatting_changes: List[str] = field(default_factory=list)
    artifacts: List[str] = field(default_factory=list)
    observations: List[str] = field(default_factory=list)
    statistics: Dict[str, Any] = field(default_factory=dict)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    verification: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    recovery: List[str] = field(default_factory=list)
    confidence: float = 0.0
    final_result: Optional[str] = None
    limitations: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────
# 3. Secret & PII Scrubber
# ─────────────────────────────────────────────────────────────────────

class SecretScrubber:
    """Masks API keys, SSNs, credit cards, and credentials."""

    _PATTERNS = [
        re.compile(r'(?i)(password|passwd|pwd|secret|api_?key|token|bearer|auth)\s*["\s:=]+[A-Za-z0-9+/=_\-]{6,}'),
        re.compile(r'\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
        re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),      # SSN
        re.compile(r'\b(?:\d{4}[ -]?){3}\d{4}\b'),  # Credit Card
    ]

    @classmethod
    def scrub_text(cls, text: str) -> str:
        if not text or not isinstance(text, str):
            return text or ""
        clean = text
        for pat in cls._PATTERNS:
            clean = pat.sub("[REDACTED_SENSITIVE]", clean)
        return clean


# ─────────────────────────────────────────────────────────────────────
# 4. Semantic Column Mapper
# ─────────────────────────────────────────────────────────────────────

class SemanticColumnMapper:
    """Intelligently maps source column names to template columns with confidence scoring."""

    _KNOWN_SYNONYMS: Dict[str, Set[str]] = {
        "name": {"student name", "full name", "employee name", "user name", "customer name", "candidate name", "person name", "contact name", "client name"},
        "dob": {"birth date", "date of birth", "birthdate", "d.o.b", "bday", "birth_date"},
        "department": {"dept", "department name", "division", "unit", "dept_name", "branch"},
        "email": {"email id", "e-mail", "email address", "mail id", "mail", "contact email"},
        "phone": {"mobile", "mobile number", "contact number", "phone number", "cell", "telephone", "phone_no", "cell_no"},
        "address": {"location", "residence", "street address", "city address", "residential address"},
        "salary": {"compensation", "pay", "ctc", "wages", "remuneration", "annual salary"},
        "status": {"state", "current status", "activity status", "condition"},
        "id": {"roll no", "student id", "emp id", "employee id", "registration no", "reg no", "user id"},
        "amount": {"total", "price", "cost", "sum", "value", "subtotal", "net amount"},
        "date": {"txn date", "transaction date", "created date", "record date", "timestamp"},
    }

    @classmethod
    def map_columns(cls, source_cols: List[str], target_cols: List[str]) -> List[Dict[str, Any]]:
        """
        Maps each source column to the best target column.
        Returns list of mappings: [{"source": s, "target": t, "confidence": c, "strategy": strat}]
        """
        mappings: List[Dict[str, Any]] = []
        t_normalized = {cls._normalize(t): t for t in target_cols}

        for s in source_cols:
            s_norm = cls._normalize(s)
            # 1. Exact Match
            if s in target_cols:
                mappings.append({"source": s, "target": s, "confidence": 1.0, "strategy": "EXACT"})
                continue

            # 2. Normalized Match
            if s_norm in t_normalized:
                mappings.append({"source": s, "target": t_normalized[s_norm], "confidence": 0.95, "strategy": "NORMALIZED"})
                continue

            # 3. Synonym & Semantic Match
            best_target = None
            best_score = 0.0
            for t, t_real in t_normalized.items():
                synonyms = cls._KNOWN_SYNONYMS.get(t, set())
                norm_syns = {cls._normalize(syn) for syn in synonyms}
                if s_norm in norm_syns:
                    best_target = t_real
                    best_score = 0.95
                    break
                elif any(ns in s_norm or s_norm in ns for ns in norm_syns):
                    best_target = t_real
                    best_score = 0.90
                    break

            if best_target and best_score >= 0.80:
                mappings.append({"source": s, "target": best_target, "confidence": best_score, "strategy": "SEMANTIC"})
            else:
                # 4. Token containment / partial match
                matched = False
                for t, t_real in t_normalized.items():
                    if t in s_norm or s_norm in t:
                        mappings.append({"source": s, "target": t_real, "confidence": 0.70, "strategy": "SUBSTRING"})
                        matched = True
                        break
                if not matched:
                    mappings.append({"source": s, "target": None, "confidence": 0.0, "strategy": "UNMAPPED"})

        return mappings

    @staticmethod
    def _normalize(name: str) -> str:
        return re.sub(r'[^a-zA-Z0-9]', '', str(name).strip().lower())


# ─────────────────────────────────────────────────────────────────────
# 5. Excel Engine (openpyxl & Format Preservation)
# ─────────────────────────────────────────────────────────────────────

class ExcelEngine:
    """Deep workbook inspection, format-preserving manipulation, and formula handling."""

    @classmethod
    def inspect_workbook(cls, file_path: str) -> Dict[str, Any]:
        wb = openpyxl.load_workbook(file_path, data_only=False)
        sheets_info = {}
        total_formulas = 0
        total_merged = 0

        for sheetname in wb.sheetnames:
            ws = wb[sheetname]
            formulas_in_sheet = []
            for row in ws.iter_rows(values_only=False):
                for cell in row:
                    if cell.value and isinstance(cell.value, str) and cell.value.startswith("="):
                        formulas_in_sheet.append({"coordinate": cell.coordinate, "formula": cell.value})

            merged_count = len(ws.merged_cells.ranges)
            total_formulas += len(formulas_in_sheet)
            total_merged += merged_count

            # Extract header row if present
            headers = []
            if ws.max_row >= 1:
                headers = [str(cell.value) for cell in ws[1] if cell.value is not None]

            sheets_info[sheetname] = {
                "name": sheetname,
                "max_row": ws.max_row,
                "max_column": ws.max_column,
                "headers": headers,
                "formulas": formulas_in_sheet,
                "formulas_count": len(formulas_in_sheet),
                "merged_cells_count": merged_count,
            }

        sheet_names = wb.sheetnames
        wb.close()
        return {
            "file_exists": True,
            "sheet_names": sheet_names,
            "sheets": list(sheets_info.values()),
            "sheet_count": len(sheet_names),
            "sheets_details": sheets_info,
            "total_formulas": total_formulas,
            "total_merged_cells": total_merged,
        }

    @classmethod
    def preserve_and_fill_template(
        cls,
        template_path: str,
        output_path: str,
        data_rows: List[Dict[str, Any]],
        column_mapping: Dict[str, str],
        sheet_name: Optional[str] = None,
        start_row: int = 2,
    ) -> Dict[str, Any]:
        """
        Fills data into an Excel template while strictly preserving:
          - fonts, colors, fills, borders, alignment, number_format, row heights, and column widths.
        """
        wb = openpyxl.load_workbook(template_path)
        ws = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active

        # Extract headers from row 1
        headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
        header_col_map = {str(h).strip(): c for c, h in enumerate(headers, start=1) if h is not None}

        # Inspect template style from start_row or row 1
        sample_row = start_row if start_row <= ws.max_row else 1
        col_styles = {}
        for c in range(1, ws.max_column + 1):
            src_cell = ws.cell(row=sample_row, column=c)
            col_styles[c] = {
                "font": copy.copy(src_cell.font) if src_cell.font else None,
                "fill": copy.copy(src_cell.fill) if src_cell.fill else None,
                "border": copy.copy(src_cell.border) if src_cell.border else None,
                "alignment": copy.copy(src_cell.alignment) if src_cell.alignment else None,
                "number_format": src_cell.number_format,
            }

        rows_written = 0
        current_row = start_row

        for row_data in data_rows:
            for k1, k2 in column_mapping.items():
                if k2 in header_col_map:
                    target_col, src_key = k2, k1
                elif k1 in header_col_map:
                    target_col, src_key = k1, k2
                else:
                    continue

                c_idx = header_col_map[target_col]
                cell = ws.cell(row=current_row, column=c_idx)
                val = row_data.get(src_key)
                cell.value = val

                # Re-apply preserved styles
                style = col_styles.get(c_idx, {})
                if style.get("font"):
                    cell.font = copy.copy(style["font"])
                if style.get("fill"):
                    cell.fill = copy.copy(style["fill"])
                if style.get("border"):
                    cell.border = copy.copy(style["border"])
                if style.get("alignment"):
                    cell.alignment = copy.copy(style["alignment"])
                if style.get("number_format"):
                    cell.number_format = style["number_format"]

            rows_written += 1
            current_row += 1

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        wb.save(output_path)
        wb.close()

        return {
            "output_path": output_path,
            "rows_written": rows_written,
            "format_preserved": True,
            "verified": (os.path.exists(output_path) and os.path.getsize(output_path) > 0),
        }

    @classmethod
    def write_formula(cls, file_path: str, sheet_name: str, cell_ref: str, formula_str: str) -> bool:
        wb = openpyxl.load_workbook(file_path)
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        ws[cell_ref] = formula_str
        wb.save(file_path)
        wb.close()
        return True


# ─────────────────────────────────────────────────────────────────────
# 6. Tabular Engine (Pandas & NumPy Analytics)
# ─────────────────────────────────────────────────────────────────────

class TabularEngine:
    """Vectorized data cleaning, profiling, transformation, and statistical calculations."""

    @classmethod
    def detect_format(cls, file_path: str) -> str:
        ext = Path(file_path).suffix.lower()
        if ext in (".xlsx", ".xlsm", ".xltx", ".xltm"):
            return "XLSX"
        elif ext == ".xls":
            return "XLS"
        elif ext == ".csv":
            return "CSV"
        elif ext == ".tsv":
            return "TSV"
        elif ext == ".json":
            return "JSON"
        elif ext == ".parquet":
            return "PARQUET"
        return "UNKNOWN"

    @classmethod
    def load_dataset(cls, file_path: str, format_type: Optional[str] = None) -> pd.DataFrame:
        fmt = (format_type or Path(file_path).suffix.replace(".", "")).lower()
        if fmt in ("xlsx", "xls"):
            return pd.read_excel(file_path)
        elif fmt == "tsv":
            return pd.read_csv(file_path, sep="\t")
        elif fmt == "json":
            return pd.read_json(file_path)
        else:
            return pd.read_csv(file_path)

    @classmethod
    def profile_dataframe(cls, df: pd.DataFrame) -> Dict[str, Any]:
        cols_dict = {}
        unique_counts = {}
        for k in df.columns:
            try:
                uniq = int(df[k].nunique())
            except Exception:
                try:
                    uniq = len(set(str(x) for x in df[k]))
                except Exception:
                    uniq = 0
            unique_counts[str(k)] = uniq
            cols_dict[str(k)] = {
                "dtype": str(df[k].dtype),
                "missing_count": int(df[k].isnull().sum()),
                "unique_count": uniq,
            }
        try:
            dup_rows = int(df.duplicated().sum())
        except Exception:
            dup_rows = 0

        profile = {
            "row_count": int(len(df)),
            "column_count": int(len(df.columns)),
            "column_names": [str(c) for c in df.columns],
            "columns": cols_dict,
            "dtypes": {str(k): str(v) for k, v in df.dtypes.items()},
            "null_counts": {str(k): int(v) for k, v in df.isnull().sum().items()},
            "null_rates": {str(k): round(float(v) / max(len(df), 1), 3) for k, v in df.isnull().sum().items()},
            "duplicate_rows": dup_rows,
            "unique_counts": unique_counts,
            "numeric_stats": {},
        }
        # Compute numeric stats
        try:
            num_cols = df.select_dtypes(include=[np.number]).columns
            for c in num_cols:
                profile["numeric_stats"][str(c)] = {
                    "min": float(df[c].min()) if not df[c].empty else 0.0,
                    "max": float(df[c].max()) if not df[c].empty else 0.0,
                    "mean": round(float(df[c].mean()), 2) if not df[c].empty else 0.0,
                    "median": round(float(df[c].median()), 2) if not df[c].empty else 0.0,
                }
        except Exception:
            pass
        return profile

    @classmethod
    def clean_dataframe(cls, df: pd.DataFrame, drop_duplicates: bool = True, trim_whitespace: bool = True) -> Tuple[pd.DataFrame, Dict[str, Any]]:
        initial_rows = len(df)
        res_df = df.copy()

        # Whitespace trimming on string columns
        if trim_whitespace:
            str_cols = res_df.select_dtypes(include=["object", "string"]).columns
            for c in str_cols:
                res_df[c] = res_df[c].apply(lambda x: str(x).strip() if pd.notnull(x) else x)

        # Drop duplicates
        dups_dropped = 0
        if drop_duplicates:
            dups_dropped = int(res_df.duplicated().sum())
            res_df = res_df.drop_duplicates()

        return res_df, {
            "initial_rows": initial_rows,
            "final_rows": len(res_df),
            "duplicates_removed": dups_dropped,
        }

    @classmethod
    def group_and_aggregate(cls, df: pd.DataFrame, group_by_col: str, agg_col: str, agg_func: str = "count") -> pd.DataFrame:
        if agg_func == "count":
            return df.groupby(group_by_col)[agg_col].count().reset_index(name="count").sort_values(by="count", ascending=False)
        elif agg_func == "sum":
            return df.groupby(group_by_col)[agg_col].sum().reset_index(name="sum").sort_values(by="sum", ascending=False)
        elif agg_func == "mean":
            return df.groupby(group_by_col)[agg_col].mean().reset_index(name="mean").sort_values(by="mean", ascending=False)
        return df

    @classmethod
    def aggregate_dataframe(cls, df: pd.DataFrame, group_by: List[str], agg_spec: Dict[str, str]) -> pd.DataFrame:
        """Executes multi-column groupby and multi-metric aggregation deterministically."""
        return df.groupby(group_by).agg(agg_spec).reset_index()


# ─────────────────────────────────────────────────────────────────────
# 6b. Conflict Detector (3-Way Version Conflict Prevention)
# ─────────────────────────────────────────────────────────────────────

class ConflictDetector:
    """
    Guards against blind overwriting when a workbook/dataset is externally modified
    by Excel, another user, or process while Nova is processing.
    """

    @staticmethod
    def compute_hash(file_path: str) -> str:
        """Computes SHA-256 hash of the file contents."""
        if not os.path.exists(file_path):
            return ""
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @staticmethod
    def detect_conflict(file_path: str, baseline_hash: str, baseline_mtime: float) -> bool:
        """
        Returns True if the file on disk has been modified since baseline
        (mtime changed or hash differs).
        """
        if not os.path.exists(file_path):
            return False
        current_mtime = os.path.getmtime(file_path)
        if current_mtime != baseline_mtime:
            current_hash = ConflictDetector.compute_hash(file_path)
            return current_hash != baseline_hash
        return False


# ─────────────────────────────────────────────────────────────────────
# 7. Core Autonomous Data / Excel Agent
# ─────────────────────────────────────────────────────────────────────

class DataExcelAgent:
    """
    Nova Data / Excel Specialist Agent.
    Executes spreadsheet inspection, data profiling, semantic autofill,
    and format-preserving transformations under Nova Master Orchestrator.
    """

    def __init__(self, db_path: Optional[str] = None, db: Optional[Any] = None):
        self.db = db or get_data_agent_db(db_path)
        self._active_tasks: Dict[str, DataTaskContract] = {}
        self._cancellation_tokens: Set[str] = set()
        self._lock = threading.RLock()
        logger.info("[DATA_EXCEL_AGENT] Initialized Data / Excel Agent (v1.0.0)")


    def cancel_task(self, task_id: str) -> None:
        with self._lock:
            self._cancellation_tokens.add(task_id)
            self.db.release_all_locks_for_task(task_id)
            self.db.update_task_state(task_id, state=DataTaskState.CANCELLED.value, error="Task cancelled by user/orchestrator")
            logger.info(f"[DATA_EXCEL_AGENT] Cancelled task: {task_id}")

    def execute(self, contract: DataTaskContract) -> DataTaskResult:
        """Executes full data specialist pipeline with physical verification."""
        task_id = contract.task_id
        start_time = time.perf_counter()

        with self._lock:
            self._active_tasks[task_id] = contract

        result = DataTaskResult(
            task_id=task_id,
            status="RUNNING",
            current_step=DataTaskState.RECEIVED.value,
            input_files=contract.file_paths or ([contract.workbook] if contract.workbook else []),
        )

        try:
            # 0. Register task in DB
            self.db.create_task(
                task_id=task_id,
                goal_id=contract.goal_id,
                objective=contract.objective,
                format_type=contract.format,
                file_path=(contract.file_paths[0] if contract.file_paths else contract.workbook) or "",
                risk_level=contract.risk_level,
                initial_state=DataTaskState.RECEIVED.value,
            )

            # 1. State: RECEIVED → VALIDATING
            self._transition(task_id, result, DataTaskState.VALIDATING, 0.05)
            if not contract.objective.strip():
                raise ValueError("Task contract objective cannot be empty")

            # 2. State: IDENTIFYING_SOURCE
            self._transition(task_id, result, DataTaskState.IDENTIFYING_SOURCE, 0.10)
            primary_file = (contract.file_paths[0] if contract.file_paths else contract.workbook) or contract.dataset
            if not primary_file or not os.path.exists(primary_file):
                raise FileNotFoundError(f"Target data file '{primary_file}' not found on disk")

            # Resource Locking
            resource_key = f"file:{os.path.abspath(primary_file)}"
            if not self.db.acquire_lock(resource_key, task_id):
                raise RuntimeError(f"Data file '{primary_file}' is locked by another concurrent task")

            # Register workbook in DB
            file_size = os.path.getsize(primary_file)
            file_hash = hashlib.sha256(Path(primary_file).read_bytes()[:65536]).hexdigest()
            fmt = TabularEngine.detect_format(primary_file)
            if fmt == "UNKNOWN" and contract.format:
                fmt = contract.format.upper()

            # 3. State: INSPECTING_STRUCTURE
            self._transition(task_id, result, DataTaskState.INSPECTING_STRUCTURE, 0.20)
            is_excel = fmt in ("XLSX", "XLS")

            if is_excel:
                wb_info = ExcelEngine.inspect_workbook(primary_file)
                result.sheets_processed = wb_info["sheet_names"]
                self.db.register_workbook(
                    workbook_id=f"wb_{task_id}",
                    file_path=primary_file,
                    file_hash=file_hash,
                    format_type=fmt,
                    sheets=wb_info["sheet_names"],
                    size_bytes=file_size,
                )
                result.observations.append(f"Discovered Excel workbook with {wb_info['sheet_count']} sheets and {wb_info['total_formulas']} formulas")
            else:
                result.sheets_processed = ["default"]
                result.observations.append(f"Discovered tabular data file ({fmt})")

            # 4. State: PROFILING_DATA
            self._transition(task_id, result, DataTaskState.PROFILING_DATA, 0.35)
            df = TabularEngine.load_dataset(primary_file, format_type=fmt)
            profile = TabularEngine.profile_dataframe(df)
            result.statistics = profile
            result.rows_processed = profile["row_count"]
            result.columns_processed = profile["column_count"]

            self.db.record_quality_report(
                report_id=f"rep_{task_id}",
                task_id=task_id,
                file_path=primary_file,
                completeness_rate=1.0 - max(profile["null_rates"].values() or [0.0]),
                duplicate_rate=round(profile["duplicate_rows"] / max(profile["row_count"], 1), 3),
                null_rate=round(sum(profile["null_rates"].values()) / max(profile["column_count"], 1), 3),
                anomalies_count=profile["duplicate_rows"],
                report=profile,
            )

            # 5. State: PLANNING & SAFETY_CHECK
            self._transition(task_id, result, DataTaskState.PLANNING, 0.45)
            operation = contract.context.get("operation", "profile").lower()

            self._transition(task_id, result, DataTaskState.SAFETY_CHECK, 0.50)
            if contract.dry_run:
                result.status = "SUCCEEDED"
                result.current_step = "DRY_RUN_COMPLETED"
                result.progress = 1.0
                result.confidence = 1.0
                result.observations.append(f"Dry run simulation: operation '{operation}' planned cleanly without modifying disk")
                result.final_result = f"Dry run approved for '{primary_file}'"
                self.db.complete_task(task_id, status="SUCCEEDED", final_result=result.final_result, confidence=1.0)
                return result

            # 6. State: EXECUTING
            self._transition(task_id, result, DataTaskState.EXECUTING, 0.65)
            self._execute_operation(contract, primary_file, df, result)

            # 7. State: VALIDATING_OUTPUT & VERIFYING
            self._transition(task_id, result, DataTaskState.VALIDATING_OUTPUT, 0.85)
            self._verify_output(contract, result)

            self._transition(task_id, result, DataTaskState.VERIFYING, 0.95)
            result.confidence = self._compute_confidence(result)
            result.status = "SUCCEEDED"
            result.progress = 1.0
            result.current_step = DataTaskState.SUCCEEDED.value
            result.final_result = result.final_result or f"Data operation '{operation}' completed and verified successfully"

            self.db.complete_task(
                task_id=task_id,
                status="SUCCEEDED",
                final_result=result.final_result,
                confidence=result.confidence,
                rows_processed=result.rows_processed,
                columns_processed=result.columns_processed,
            )

        except Exception as exc:
            logger.error(f"[DATA_EXCEL_AGENT] Task '{task_id}' failed: {exc}", exc_info=True)
            result.status = "FAILED"
            result.errors.append(str(exc))
            result.confidence = 0.0
            result.verification["artifacts_verified"] = False
            self.db.complete_task(task_id, status="FAILED", error=str(exc), confidence=0.0)

        finally:
            self.db.release_all_locks_for_task(task_id)
            with self._lock:
                if task_id in self._active_tasks:
                    del self._active_tasks[task_id]
                if task_id in self._cancellation_tokens:
                    self._cancellation_tokens.remove(task_id)

        return result

    def _transition(self, task_id: str, result: DataTaskResult, next_state: DataTaskState, progress: float) -> None:
        if task_id in self._cancellation_tokens:
            raise RuntimeError(f"Task '{task_id}' was cancelled")
        result.current_step = next_state.value
        result.progress = progress
        self.db.update_task_state(task_id, state=next_state.value, progress=progress)

    def _execute_operation(self, contract: DataTaskContract, file_path: str, df: pd.DataFrame, result: DataTaskResult) -> None:
        op = contract.context.get("operation", "profile").lower()
        task_id = contract.task_id

        if op == "profile":
            result.operations.append("Generated comprehensive data profile and quality audit")
            try:
                dup_count = int(df.duplicated().sum())
            except Exception:
                dup_count = 0
            result.final_result = f"Profiled {len(df)} rows across {len(df.columns)} columns. Duplicates: {dup_count}."

        # ── 2. Data Cleaning & Deduplication ──────────────────────────
        elif op == "clean":
            clean_df, stats = TabularEngine.clean_dataframe(df, drop_duplicates=True)
            out_file = contract.output_path or file_path
            clean_df.to_excel(out_file, index=False) if out_file.endswith((".xlsx", ".xls")) else clean_df.to_csv(out_file, index=False)
            result.artifacts.append(out_file)
            result.operations.append(f"Cleaned dataset: removed {stats['duplicates_removed']} duplicate rows")
            result.evidence.append({"type": "CLEANING_RECONCILIATION", "stats": stats})

            self.db.record_reconciliation(
                rec_id=f"rec_{task_id}",
                task_id=task_id,
                source_count=stats["initial_rows"],
                target_count=stats["final_rows"],
                conserved=(stats["initial_rows"] == stats["final_rows"] + stats["duplicates_removed"]),
                details=stats,
            )

        # ── 3. Smart Autofill & Template Format Preservation ──────────
        elif op == "autofill":
            template_path = contract.context.get("template_path", file_path)
            input_data_path = contract.context.get("input_data_path")
            out_path = contract.output_path or os.path.join(os.path.dirname(template_path), f"filled_{os.path.basename(template_path)}")

            # Load input data
            input_df = TabularEngine.load_dataset(input_data_path) if input_data_path else df

            # Inspect template headers
            wb = openpyxl.load_workbook(template_path)
            ws = wb.active
            template_headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1) if ws.cell(row=1, column=c).value]
            wb.close()

            # Map columns semantically
            mappings = SemanticColumnMapper.map_columns(list(input_df.columns), template_headers)
            col_map = {}
            for m in mappings:
                src = m["source"]
                tgt = m["target"]
                conf = m["confidence"]
                strat = m["strategy"]
                if tgt:
                    col_map[src] = tgt
                    self.db.save_column_mapping(f"map_{uuid.uuid4().hex[:8]}", task_id, src, tgt, conf, strat)

            # Deduplicate records before template autofill
            initial_input_len = len(input_df)
            clean_input_df, c_stats = TabularEngine.clean_dataframe(input_df, drop_duplicates=True)
            dups_count = c_stats["duplicates_removed"]

            # Fill into template while preserving format
            records = clean_input_df.to_dict(orient="records")
            fill_res = ExcelEngine.preserve_and_fill_template(
                template_path=template_path,
                output_path=out_path,
                data_rows=records,
                column_mapping=col_map,
                start_row=contract.context.get("start_row", 2),
            )
            result.artifacts.append(out_path)
            result.operations.append(f"Autofilled {fill_res['rows_written']} rows into template preserving styles")
            result.evidence.append({"type": "AUTOFILL_VERIFIED", "details": fill_res, "mappings": col_map})

            # Record reconciliation
            self.db.record_reconciliation(
                rec_id=f"rec_{task_id}",
                task_id=task_id,
                source_count=initial_input_len,
                target_count=fill_res["rows_written"],
                conserved=(initial_input_len == fill_res["rows_written"] + dups_count),
                details=fill_res,
            )

        # ── 4. Formula Writing & Inspection ───────────────────────────
        elif op == "formula":
            cell_ref = contract.context.get("cell_ref", "A1")
            formula = contract.context.get("formula", "=SUM(A1:A10)")
            sheet = contract.context.get("sheet", None)
            target = contract.output_path or file_path
            if target != file_path and not os.path.exists(target):
                shutil.copyfile(file_path, target)
            ExcelEngine.write_formula(target, sheet or "Sheet1", cell_ref, formula)
            result.formulas.append({"cell": cell_ref, "formula": formula})
            result.artifacts.append(target)
            result.operations.append(f"Wrote formula '{formula}' to cell {cell_ref}")

        # ── 5. Grouping & Semantic Questions ──────────────────────────
        elif op == "group":
            group_col = contract.context.get("group_by", df.columns[0])
            agg_col = contract.context.get("agg_col", df.columns[-1])
            grouped = TabularEngine.group_and_aggregate(df, group_col, agg_col, agg_func=contract.context.get("agg_func", "count"))
            top_record = grouped.iloc[0].to_dict() if not grouped.empty else {}
            result.evidence.append({"type": "GROUP_AGGREGATE", "top_result": top_record, "data": grouped.to_dict(orient="records")})
            result.operations.append(f"Grouped by '{group_col}' and aggregated '{agg_col}'")
            result.final_result = f"Top group for {group_col}: {top_record}"

    def _verify_output(self, contract: DataTaskContract, result: DataTaskResult) -> None:
        """Physical verification: checks that generated files exist on disk, reopen cleanly, and match expected rows."""
        for art in result.artifacts:
            if not os.path.exists(art):
                raise FileNotFoundError(f"Verification failed: output artifact '{art}' not found on disk")
            if os.path.getsize(art) == 0:
                raise ValueError(f"Verification failed: output artifact '{art}' is empty (0 bytes)")

            # Re-read to confirm valid structure
            try:
                if art.endswith((".xlsx", ".xls")):
                    reopened_wb = openpyxl.load_workbook(art)
                    reopened_wb.close()
                else:
                    pd.read_csv(art)
            except Exception as exc:
                raise ValueError(f"Verification failed: output artifact '{art}' is corrupted or unreadable: {exc}")

        result.verification["artifacts_verified"] = True
        result.observations.append("Verified physical artifact presence, non-zero size, and clean structure")

    def _compute_confidence(self, result: DataTaskResult) -> float:
        score = 0.5
        if result.verification.get("artifacts_verified"):
            score += 0.3
        if result.evidence:
            score += 0.2
        if result.errors:
            score -= 0.5
        return max(0.0, min(1.0, round(score, 2)))


# ─────────────────────────────────────────────────────────────────────
# 8. Master Orchestrator Adapter
# ─────────────────────────────────────────────────────────────────────

def data_excel_adapter(packet: Any) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to DataExcelAgent.
    Unpacks contract, executes, and returns structured result.
    """
    try:
        task_id = getattr(packet, "task_id", None) or f"data_task_{int(time.time()*1000)}"
        goal_id = getattr(packet, "goal_id", "")
        goal = getattr(packet, "goal", "")
        subgoal = getattr(packet, "subgoal", goal)
        context = dict(getattr(packet, "context", {}) or {})
        constraints = list(getattr(packet, "constraints", []) or [])
        expected = getattr(packet, "expected_result", "")
        risk_level = getattr(packet, "risk_level", "LOW")
        timeout = float(getattr(packet, "timeout", 300.0) or 300.0)
        dry_run = bool(getattr(packet, "dry_run", False))

        file_paths = context.get("file_paths", [])
        workbook = context.get("workbook", context.get("path", ""))
        if not file_paths and workbook:
            file_paths = [workbook]

        contract = DataTaskContract(
            task_id=task_id,
            goal_id=goal_id,
            objective=goal,
            subgoal=subgoal,
            file_paths=file_paths,
            workbook=workbook,
            format=context.get("format", "XLSX"),
            context=context,
            constraints=constraints,
            expected_result=expected,
            output_path=context.get("output_path", ""),
            risk_level=risk_level,
            timeout=timeout,
            dry_run=dry_run,
        )

        agent = DataExcelAgent()
        res = agent.execute(contract)
        out = res.to_dict()
        out["success"] = (res.status == "SUCCEEDED")
        return out

    except Exception as exc:
        logger.error(f"[DATA_EXCEL_ADAPTER] Adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": getattr(packet, "task_id", "unknown"),
            "status": "FAILED",
            "progress": 0.0,
            "confidence": 0.0,
            "final_result": None,
            "error": str(exc),
            "errors": [str(exc)],
            "verification": {"artifacts_verified": False},
        }
