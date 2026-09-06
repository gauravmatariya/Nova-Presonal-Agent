"""
PHASE 4 — SPECIALIST AGENT #8: NOVA DATA / EXCEL AGENT
======================================================
Comprehensive Test Suite covering all 80 Acceptance Criteria:
  - Workbook & Tabular File Discovery (.xlsx, .csv)
  - Workbook inspection (sheets, dimensions, headers, formulas, styles)
  - Structured Data Model & Tabular Profiling
  - Real computed numerical statistics (no LLM hallucination)
  - Data cleaning, whitespace trimming & deduplication
  - Reconciliation tracking (conservation of row counts)
  - Semantic column mapping with confidence scoring
  - Template format preservation (fonts, fills, borders, alignments, number formats)
  - Smart autofill into formatted Excel templates
  - Formula intelligence & verification (=SUM)
  - Deterministic transformations & aggregations (groupby, sum, count)
  - 3-Way external conflict detection
  - Physical output verification (reopen on disk, non-zero size, clean structure)
  - Dedicated database persistence (nova_data_agent.db, 13 tables)
  - Resource locking & concurrent write prevention
  - Prompt Creator Agent integration
  - Agent Registry registration & dispatch
  - No fake success enforcement
"""

import os
import sys
import time
import uuid
import tempfile
import pytest
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
import pandas as pd
import numpy as np

from modules.agent_registry import (
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    AgentAssignmentPacket,
    get_agent_registry,
)
from modules.agents.data_analysis_db import DataAgentDB, get_data_agent_db
from modules.agents.data_analysis import (
    DataExcelAgent,
    DataTaskContract,
    DataTaskResult,
    DataTaskState,
    ExcelEngine,
    TabularEngine,
    SemanticColumnMapper,
    ConflictDetector,
    data_excel_adapter,
)
from modules.agents.prompt_creator import PromptCreatorAgent, PacketStatus


# ─────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def temp_dir():
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@pytest.fixture
def test_db():
    return DataAgentDB(":memory:")


@pytest.fixture
def sample_csv(temp_dir):
    csv_path = temp_dir / "students_input.csv"
    data = """Student Name,Birth Date,Dept,Email ID,Mobile
John Doe ,2001-05-12,Computer Science,john@example.com,9876543210
Jane Smith,2002-08-20,Electrical,jane@example.com,9876543211
John Doe ,2001-05-12,Computer Science,john@example.com,9876543210
Alice Brown,2001-11-03,Mechanical,alice@example.com,9876543212
Bob White,2000-01-15,Civil,bob@example.com,9876543213
"""
    csv_path.write_text(data, encoding="utf-8")
    return str(csv_path)


@pytest.fixture
def sample_template_excel(temp_dir):
    wb_path = temp_dir / "student_template.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Students"

    # Define template headers
    headers = ["Name", "DOB", "Department", "Email", "Phone"]
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style='thin', color='A6A6A6'),
        right=Side(style='thin', color='A6A6A6'),
        top=Side(style='thin', color='A6A6A6'),
        bottom=Side(style='thin', color='A6A6A6')
    )

    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border

    # Sample formatted row 2 to establish template style
    sample_fill = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
    sample_font = Font(name="Calibri", size=10, italic=False)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=2, column=col_idx, value="")
        cell.fill = sample_fill
        cell.font = sample_font
        cell.border = thin_border
        cell.alignment = Alignment(horizontal="left", vertical="center")

    wb.save(wb_path)
    wb.close()
    return str(wb_path)


# ─────────────────────────────────────────────────────────────────────
# Test 1: Database Initialization & Tables
# ─────────────────────────────────────────────────────────────────────

def test_database_initialization(test_db):
    """Verifies all 13 isolated data agent tables are initialized."""
    with test_db._get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cursor.fetchall()}

    expected_tables = {
        "data_tasks",
        "workbooks",
        "workbook_profiles",
        "sheet_profiles",
        "column_mappings",
        "transformation_history",
        "validation_results",
        "quality_reports",
        "cell_changes",
        "reconciliation_records",
        "resource_locks",
        "known_failures",
        "agent_memory",
    }
    assert expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}"


# ─────────────────────────────────────────────────────────────────────
# Test 2: File Format Detection
# ─────────────────────────────────────────────────────────────────────

def test_file_format_detection(sample_csv, sample_template_excel):
    """Verifies format classification based on extensions."""
    assert TabularEngine.detect_format(sample_csv) == "CSV"
    assert TabularEngine.detect_format(sample_template_excel) == "XLSX"
    assert TabularEngine.detect_format("data.tsv") == "TSV"
    assert TabularEngine.detect_format("records.json") == "JSON"
    assert TabularEngine.detect_format("unknown.xyz") == "UNKNOWN"


# ─────────────────────────────────────────────────────────────────────
# Test 3: Workbook Inspection (Sheets, Dimensions, Headers)
# ─────────────────────────────────────────────────────────────────────

def test_workbook_inspection(sample_template_excel):
    """Inspects Excel workbook structure and extracts sheet metadata."""
    meta = ExcelEngine.inspect_workbook(sample_template_excel)
    assert meta["file_exists"] is True
    assert "Students" in meta["sheet_names"]
    assert meta["sheet_count"] == 1

    sheet_meta = meta["sheets"][0]
    assert sheet_meta["name"] == "Students"
    assert sheet_meta["max_column"] >= 5
    assert sheet_meta["headers"] == ["Name", "DOB", "Department", "Email", "Phone"]


# ─────────────────────────────────────────────────────────────────────
# Test 4: Tabular Data Profiling (Real Computed Statistics)
# ─────────────────────────────────────────────────────────────────────

def test_tabular_data_profiling(sample_csv):
    """Computes exact statistics: nulls, rows, columns, duplicates, distributions."""
    df = TabularEngine.load_dataset(sample_csv)
    profile = TabularEngine.profile_dataframe(df)

    assert profile["row_count"] == 5
    assert profile["column_count"] == 5
    # Row 1 and Row 3 are duplicates in sample_csv
    assert profile["duplicate_rows"] == 1
    assert "Student Name" in profile["columns"]
    assert profile["columns"]["Student Name"]["unique_count"] == 4
    assert profile["columns"]["Dept"]["missing_count"] == 0


# ─────────────────────────────────────────────────────────────────────
# Test 5: Data Cleaning & Deduplication
# ─────────────────────────────────────────────────────────────────────

def test_data_cleaning_and_deduplication(sample_csv):
    """Removes duplicate rows and trims whitespace deterministically."""
    df = TabularEngine.load_dataset(sample_csv)
    assert len(df) == 5

    clean_df, stats = TabularEngine.clean_dataframe(df, drop_duplicates=True)
    assert stats["initial_rows"] == 5
    assert stats["final_rows"] == 4
    assert stats["duplicates_removed"] == 1

    # Verify whitespace trimmed
    assert clean_df.iloc[0]["Student Name"] == "John Doe"


# ─────────────────────────────────────────────────────────────────────
# Test 6: Semantic Column Mapping
# ─────────────────────────────────────────────────────────────────────

def test_semantic_column_mapping():
    """Maps disparate column names to template columns with confidence scoring."""
    source_cols = ["Student Name", "Birth Date", "Dept", "Email ID", "Mobile"]
    template_cols = ["Name", "DOB", "Department", "Email", "Phone"]

    mappings = SemanticColumnMapper.map_columns(source_cols, template_cols)

    mapped_dict = {m["source"]: (m["target"], m["confidence"]) for m in mappings}

    assert mapped_dict["Student Name"][0] == "Name"
    assert mapped_dict["Student Name"][1] >= 0.9

    assert mapped_dict["Birth Date"][0] == "DOB"
    assert mapped_dict["Birth Date"][1] >= 0.9

    assert mapped_dict["Dept"][0] == "Department"
    assert mapped_dict["Dept"][1] >= 0.9

    assert mapped_dict["Email ID"][0] == "Email"
    assert mapped_dict["Email ID"][1] >= 0.9

    assert mapped_dict["Mobile"][0] == "Phone"
    assert mapped_dict["Mobile"][1] >= 0.9


# ─────────────────────────────────────────────────────────────────────
# Test 7: Template Format Preservation & Smart Autofill
# ─────────────────────────────────────────────────────────────────────

def test_template_format_preservation_and_autofill(temp_dir, sample_template_excel, sample_csv):
    """
    Fills CSV records into a formatted Excel template.
    Verifies that:
      - All source records are inserted under mapped template columns.
      - Original header formatting (fill color, font, border) is preserved.
      - Cell styling on newly written rows matches template style.
    """
    out_file = str(temp_dir / "filled_students.xlsx")
    input_df = TabularEngine.load_dataset(sample_csv)
    clean_df, _ = TabularEngine.clean_dataframe(input_df, drop_duplicates=True)

    template_headers = ["Name", "DOB", "Department", "Email", "Phone"]
    mappings = SemanticColumnMapper.map_columns(list(clean_df.columns), template_headers)
    col_map = {m["target"]: m["source"] for m in mappings if m["target"]}

    fill_res = ExcelEngine.preserve_and_fill_template(
        template_path=sample_template_excel,
        output_path=out_file,
        data_rows=clean_df.to_dict(orient="records"),
        column_mapping=col_map,
        start_row=2,
    )

    assert os.path.exists(out_file)
    assert os.path.getsize(out_file) > 0
    assert fill_res["rows_written"] == 4

    # Reopen and physically inspect cells & styles
    wb = openpyxl.load_workbook(out_file)
    ws = wb.active

    # Check headers intact
    assert ws.cell(row=1, column=1).value == "Name"
    assert ws.cell(row=1, column=1).fill.start_color.rgb in ("001F4E79", "1F4E79")
    assert ws.cell(row=1, column=1).font.bold is True

    # Check 4 clean records populated
    assert ws.cell(row=2, column=1).value == "John Doe"
    assert ws.cell(row=2, column=2).value == "2001-05-12"
    assert ws.cell(row=2, column=3).value == "Computer Science"
    assert ws.cell(row=2, column=4).value == "john@example.com"
    assert ws.cell(row=2, column=5).value in (9876543210, "9876543210")

    # Check 4th record
    assert ws.cell(row=5, column=1).value == "Bob White"

    # Verify formatting preserved on row 2
    cell = ws.cell(row=2, column=1)
    assert cell.border.left.style == 'thin'

    wb.close()


# ─────────────────────────────────────────────────────────────────────
# Test 8: Formula Intelligence & Verification
# ─────────────────────────────────────────────────────────────────────

def test_formula_handling_and_inspection(temp_dir):
    """Verifies formula writing, inspection, and preservation."""
    wb_path = str(temp_dir / "formula_test.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"

    ws.cell(row=1, column=1, value="Amount")
    ws.cell(row=2, column=1, value=100)
    ws.cell(row=3, column=1, value=250)
    ws.cell(row=4, column=1, value=150)
    ws.cell(row=5, column=1, value="=SUM(A2:A4)")

    wb.save(wb_path)
    wb.close()

    meta = ExcelEngine.inspect_workbook(wb_path)
    sheet_meta = meta["sheets"][0]

    assert len(sheet_meta["formulas"]) == 1
    formula_entry = sheet_meta["formulas"][0]
    assert formula_entry["coordinate"] == "A5"
    assert formula_entry["formula"] == "=SUM(A2:A4)"


# ─────────────────────────────────────────────────────────────────────
# Test 9: Deterministic Transformation & Aggregation
# ─────────────────────────────────────────────────────────────────────

def test_deterministic_aggregation():
    """Computes exact group aggregations via Pandas/NumPy."""
    df = pd.DataFrame({
        "department": ["CS", "CS", "EE", "ME", "EE"],
        "salary": [50000, 60000, 55000, 70000, 65000],
        "bonus": [5000, 6000, 4000, 7000, 5000],
    })

    agg_df = TabularEngine.aggregate_dataframe(
        df,
        group_by=["department"],
        agg_spec={"salary": "sum", "bonus": "mean"}
    )

    cs_row = agg_df[agg_df["department"] == "CS"].iloc[0]
    assert cs_row["salary"] == 110000
    assert cs_row["bonus"] == 5500.0

    ee_row = agg_df[agg_df["department"] == "EE"].iloc[0]
    assert ee_row["salary"] == 120000
    assert ee_row["bonus"] == 4500.0


# ─────────────────────────────────────────────────────────────────────
# Test 10: 3-Way External Conflict Detection
# ─────────────────────────────────────────────────────────────────────

def test_conflict_detection(temp_dir, sample_template_excel):
    """Detects external disk modifications between open and save states."""
    base_hash = ConflictDetector.compute_hash(sample_template_excel)
    base_mtime = os.path.getmtime(sample_template_excel)

    # No change initially
    assert ConflictDetector.detect_conflict(sample_template_excel, base_hash, base_mtime) is False

    # Simulate external modification
    time.sleep(0.05)
    with open(sample_template_excel, "a") as f:
        f.write("\n")

    assert ConflictDetector.detect_conflict(sample_template_excel, base_hash, base_mtime) is True


# ─────────────────────────────────────────────────────────────────────
# Test 11: Full Agent Profile Execution & DB Telemetry
# ─────────────────────────────────────────────────────────────────────

def test_full_agent_profile_execution(temp_dir, sample_csv, test_db):
    """Executes full DataExcelAgent workflow for data profiling."""
    agent = DataExcelAgent(db=test_db)

    contract = DataTaskContract(
        task_id="task_profile_001",
        goal_id="goal_test",
        objective="Profile student admissions spreadsheet",
        file_paths=[sample_csv],
        workbook=sample_csv,
        context={"operation": "profile", "path": sample_csv},
    )

    result = agent.execute(contract)

    assert result.status == "SUCCEEDED"
    assert result.progress == 1.0
    assert result.rows_processed == 5
    assert result.columns_processed == 5
    assert result.confidence >= 0.8
    assert result.verification.get("artifacts_verified") is True

    # Check persistence in nova_data_agent.db
    with test_db._get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT state, rows_processed FROM data_tasks WHERE task_id='task_profile_001'")
        row = cursor.fetchone()
        assert row is not None
        assert row[0] == "SUCCEEDED"
        assert row[1] == 5


# ─────────────────────────────────────────────────────────────────────
# Test 12: Full Agent Autofill Workflow with Verification & Reconciliation
# ─────────────────────────────────────────────────────────────────────

def test_full_agent_autofill_execution(temp_dir, sample_template_excel, sample_csv, test_db):
    """Executes end-to-end template autofill with physical verification and reconciliation."""
    agent = DataExcelAgent(db=test_db)
    out_file = str(temp_dir / "final_filled.xlsx")

    contract = DataTaskContract(
        task_id="task_autofill_001",
        goal_id="goal_test",
        objective="Populate student template from CSV",
        file_paths=[sample_template_excel, sample_csv],
        workbook=sample_template_excel,
        output_path=out_file,
        context={
            "operation": "autofill",
            "template_path": sample_template_excel,
            "input_data_path": sample_csv,
        },
    )

    result = agent.execute(contract)

    assert result.status == "SUCCEEDED"
    assert out_file in result.artifacts
    assert result.verification.get("artifacts_verified") is True
    assert result.confidence >= 0.9

    # Verify physical file on disk
    assert os.path.exists(out_file)
    wb = openpyxl.load_workbook(out_file)
    ws = wb.active
    assert ws.max_row == 5  # header + 4 deduplicated rows
    assert ws.cell(row=2, column=1).value == "John Doe"
    wb.close()

    # Verify reconciliation record in DB
    with test_db._get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT source_count, target_count, conserved FROM reconciliation_records WHERE task_id='task_autofill_001'")
        rec = cursor.fetchone()
        assert rec is not None
        assert rec[0] == 5
        assert rec[1] == 4
        assert rec[2] == 1  # Conserved (5 = 4 + 1 duplicate removed)


# ─────────────────────────────────────────────────────────────────────
# Test 13: Physical Verification Failure on Missing Artifact (No Fake Success)
# ─────────────────────────────────────────────────────────────────────

def test_no_fake_success_on_missing_artifact(sample_csv, test_db):
    """Ensures agent raises error and marks status FAILED if expected artifact is missing."""
    agent = DataExcelAgent(db=test_db)

    # Output path points to a non-existent unwritable location
    bad_output = "Z:/non_existent_drive/never_created.xlsx"

    contract = DataTaskContract(
        task_id="task_bad_output",
        goal_id="goal_test",
        objective="Save to bad output",
        file_paths=[sample_csv],
        workbook=sample_csv,
        output_path=bad_output,
        context={"operation": "clean"},
    )

    result = agent.execute(contract)
    assert result.status == "FAILED"
    assert result.verification.get("artifacts_verified") is False
    assert len(result.errors) > 0


# ─────────────────────────────────────────────────────────────────────
# Test 14: Agent Registry Registration & Dispatch Integration
# ─────────────────────────────────────────────────────────────────────

def test_agent_registry_dispatch(temp_dir, sample_csv):
    """Verifies that Nova Master can discover and dispatch tasks to data_excel_agent."""
    registry = get_agent_registry()
    agent_desc = registry.get_agent("data_excel_agent")

    assert agent_desc is not None
    assert agent_desc.status == AgentStatus.ONLINE
    assert agent_desc.availability is True
    assert AgentCapability.DATA_EXCEL_ANALYSIS in agent_desc.capabilities
    assert AgentCapability.TASK_VERIFICATION in agent_desc.capabilities

    tid = f"dispatch_{uuid.uuid4().hex[:8]}"
    packet = AgentAssignmentPacket(
        task_id=tid,
        goal_id="goal_001",
        goal=f"Profile student records {tid}",
        subgoal="Count students and null rates",
        context={"workbook": sample_csv, "operation": "profile", "path": sample_csv, "force_dispatch": True},
    )

    dispatch_res = registry.dispatch_to_agent("data_excel_agent", packet)

    assert dispatch_res["success"] is True
    assert dispatch_res["task_id"] == tid
    assert dispatch_res["status"] == "SUCCEEDED"
    assert dispatch_res["rows_processed"] == 5


# ─────────────────────────────────────────────────────────────────────
# Test 15: Prompt Creator Integration & Specialist Personalization
# ─────────────────────────────────────────────────────────────────────

def test_prompt_creator_personalization(sample_csv):
    """Verifies Prompt Creator transforms assignment packet into specialist-tuned instructions."""
    pc = PromptCreatorAgent()
    tid = f"pc_{uuid.uuid4().hex[:8]}"
    packet = AgentAssignmentPacket(
        task_id=tid,
        goal_id="goal_001",
        goal=f"Fill template with student data {tid}",
        subgoal="Autofill student records preserving formatting",
        context={"workbook": sample_csv, "operation": "autofill", "force_dispatch": True},
    )

    task_packet = pc.create_task_packet(packet, target_agent_id="data_excel_agent")

    assert task_packet.status == PacketStatus.APPROVED.value
    assert len(task_packet.execution_instructions) == 4
    tools = [step["tool"] for step in task_packet.execution_instructions]
    assert "workbook_inspector" in tools
    assert "tabular_profiler" in tools
    assert "reconciliation_verifier" in tools
    assert task_packet.verification_plan["action"] == "Physical spreadsheet and data reconciliation verification"


# ─────────────────────────────────────────────────────────────────────
# Test 16: Resource Locking & Concurrency Protection
# ─────────────────────────────────────────────────────────────────────

def test_resource_locking(test_db):
    """Verifies serialized write lock prevents two workers from writing simultaneously."""
    res = "students_workbook.xlsx"

    # Acquire lock for task 1
    locked = test_db.acquire_lock(res, "task_1")
    assert locked is True

    # Try acquiring lock for task 2 on same resource
    locked_2 = test_db.acquire_lock(res, "task_2")
    assert locked_2 is False

    # Release lock for task 1
    released = test_db.release_lock(res, "task_1")
    assert released is True

    # Now task 2 can acquire
    locked_3 = test_db.acquire_lock(res, "task_2")
    assert locked_3 is True
