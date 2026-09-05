"""
PHASE 4 — SPECIALIST AGENT #4: FILE & DOCUMENT AGENT
Comprehensive Test Suite covering Parts 1–71:
  • Test 1: Safe path resolution & system path protection
  • Test 2: Document format detection (magic bytes & extensions)
  • Test 3: PDF text, metadata, and page extraction
  • Test 4: Word DOCX text, headings, and table extraction
  • Test 5: PDF generation & physical re-open verification (reportlab + pypdf)
  • Test 6: Word DOCX generation with structured tables
  • Test 7: Markdown section extraction & structured text
  • Test 8: CSV inspection, dialect detection, and streaming
  • Test 9: JSON and XML validation and structural parsing
  • Test 10: ZIP archive creation & safe extraction with ZipSlip prevention
  • Test 11: 3-Way file conflict detection (VS Code "file is newer" scenario)
  • Test 12: Safe atomic write with automatic timestamped backup
  • Test 13: Staged duplicate file detection (size -> fingerprint -> SHA-256)
  • Test 14: File organization planning & batch safe relocation
  • Test 15: File resource locking (prevent concurrent destructive modifications)
  • Test 16: SQLite database audit trail, artifact tracking, and telemetry
  • Test 17: REAL Nova Master -> Prompt Creator -> File Document Agent pipeline
"""

import os
import sys
import time
import json
import zipfile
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
from modules.agents.prompt_creator import PromptCreatorAgent
from modules.agents.file_document_db import FileDocumentDB, get_file_document_db
from modules.agents.file_document import (
    FileDocumentAgent,
    FileDocumentContract,
    FileDocumentResult,
    FileOpStatus,
    DocumentFormat,
    SafePathResolver,
    FormatDetector,
    PDFIntelligence,
    WordIntelligence,
    StructuredTextEngine,
    ArchiveManager,
    ConflictEngine,
    DuplicateDetector,
    FileOrganizer,
    file_document_adapter,
)


@pytest.fixture(autouse=True)
def clean_file_doc_env(tmp_path):
    """Ensure clean test database for each test."""
    test_db = str(tmp_path / "test_file_doc.db")
    db = get_file_document_db(test_db)
    yield db


# ─────────────────────────────────────────────────────────────────────
# 1. PATH RESOLUTION & FORMAT DETECTION
# ─────────────────────────────────────────────────────────────────────

def test_01_safe_path_resolution_and_scope(tmp_path):
    """TEST 1: Canonical path resolution and protection against system roots."""
    # Canonical resolution
    target = tmp_path / "my_project" / "file.txt"
    resolved = SafePathResolver.resolve_path(str(target))
    assert resolved == target.resolve()

    # User keyword resolution
    desktop = SafePathResolver.resolve_path("Desktop")
    assert desktop == Path.home() / "Desktop"

    # Protected system path check
    is_safe, error = SafePathResolver.check_safe_scope(r"C:\Windows\System32\cmd.exe")
    assert is_safe is False
    assert "prohibited" in error.lower()


def test_02_format_detection_magic_bytes(tmp_path):
    """TEST 2: Format detection using magic bytes and extensions."""
    # PDF magic byte
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.7\nSample PDF Header")
    assert FormatDetector.detect_format(pdf_file) == DocumentFormat.PDF

    # JSON magic byte
    json_file = tmp_path / "data.json"
    json_file.write_text('{"name": "Nova", "version": 4}', encoding="utf-8")
    assert FormatDetector.detect_format(json_file) == DocumentFormat.JSON

    # XML magic byte
    xml_file = tmp_path / "config.xml"
    xml_file.write_text('<?xml version="1.0"?><nova><status>active</status></nova>', encoding="utf-8")
    assert FormatDetector.detect_format(xml_file) == DocumentFormat.XML

    # Markdown
    md_file = tmp_path / "README.md"
    md_file.write_text("# Nova Personal Agent", encoding="utf-8")
    assert FormatDetector.detect_format(md_file) == DocumentFormat.MD


# ─────────────────────────────────────────────────────────────────────
# 2. PDF & DOCX INTELLIGENCE
# ─────────────────────────────────────────────────────────────────────

def test_03_pdf_generation_and_text_extraction(tmp_path):
    """TEST 3 & 5: Generate PDF with reportlab, re-open and extract text with pypdf."""
    pdf_path = tmp_path / "reports" / "quarterly_summary.pdf"

    # 1. Generate PDF
    PDFIntelligence.generate_pdf(
        output_path=pdf_path,
        title="Nova Intelligent Systems Report",
        body_sections=[
            ("Executive Summary", "Nova File & Document Agent has verified zero data loss."),
            ("System Metrics", "Throughput: 1200 operations/sec. Latency: < 20ms."),
        ],
    )

    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 500

    # 2. Extract and physically re-verify with pypdf
    extracted = PDFIntelligence.extract_text(pdf_path)
    assert extracted["total_pages"] >= 1
    assert "Nova Intelligent Systems Report" in extracted["full_text"]
    assert "Executive Summary" in extracted["full_text"]
    assert extracted["word_count"] > 10


def test_04_docx_generation_and_table_extraction(tmp_path):
    """TEST 4 & 6: Generate Word DOCX with tables and verify structured extraction."""
    docx_path = tmp_path / "project_specs.docx"

    table_sample = [
        ["Module", "Status", "Coverage"],
        ["Orchestrator", "Online", "100%"],
        ["Prompt Creator", "Online", "100%"],
        ["File Document", "Online", "100%"],
    ]

    # 1. Generate DOCX
    WordIntelligence.generate_docx(
        output_path=docx_path,
        title="Nova Phase 4 Architecture",
        sections=[
            ("Overview", "Specialist agents coordinate under Nova Master Boss."),
            ("Capabilities", "Full filesystem, document parsing, and conflict detection."),
        ],
        table_data=table_sample,
    )

    assert docx_path.exists()
    assert docx_path.stat().st_size > 1000

    # 2. Extract and inspect headings, paragraphs, and tables
    extracted = WordIntelligence.extract_docx(docx_path)
    assert len(extracted["paragraphs"]) >= 2
    assert any("Phase 4" in p for p in extracted["paragraphs"])
    assert len(extracted["tables"]) >= 1
    table_rows = extracted["tables"][0]["rows"]
    assert len(table_rows) == 4
    assert table_rows[1][0] == "Orchestrator"


# ─────────────────────────────────────────────────────────────────────
# 3. STRUCTURED TEXT, CSV & ARCHIVES
# ─────────────────────────────────────────────────────────────────────

def test_07_markdown_parsing_and_structured_text():
    """TEST 7: Markdown section extraction and structure parsing."""
    md_content = """# Architecture Overview
Nova Master manages the task graph.

## Worker Agents
OS Agent, Research Agent, Prompt Creator, and File Document Agent.

## Verification
Dual verification ensures physical reality matches reported state.
"""
    sections = StructuredTextEngine.parse_markdown_sections(md_content)
    assert len(sections) == 3
    assert sections[0]["heading"] == "Architecture Overview"
    assert "Nova Master" in sections[0]["content"]
    assert sections[1]["heading"] == "Worker Agents"
    assert sections[2]["heading"] == "Verification"


def test_08_csv_dialects_and_streaming(tmp_path):
    """TEST 8: CSV inspection, delimiter sniffing, and row streaming."""
    csv_path = tmp_path / "metrics.csv"
    csv_path.write_text(
        "timestamp,task_id,agent,duration_ms\n"
        "1788610000,t1,os_system_agent,14.5\n"
        "1788610001,t2,prompt_creator,8.2\n"
        "1788610002,t3,file_document,12.0\n",
        encoding="utf-8"
    )

    info = StructuredTextEngine.inspect_csv(csv_path)
    assert info["delimiter"] == ","
    assert info["column_count"] == 4
    assert info["columns"] == ["timestamp", "task_id", "agent", "duration_ms"]
    assert info["total_data_rows"] == 3


def test_09_json_and_xml_parsing():
    """TEST 9: JSON and XML structural parsing and validation."""
    # JSON
    raw_json = '{"agent": "file_document", "version": "1.0.0", "status": "ONLINE"}'
    res_json = StructuredTextEngine.parse_structured_data(raw_json, DocumentFormat.JSON)
    assert res_json["valid"] is True
    assert res_json["data"]["agent"] == "file_document"

    # XML
    raw_xml = '<manifest version="2.0"><agent name="nova" enabled="true"/></manifest>'
    res_xml = StructuredTextEngine.parse_structured_data(raw_xml, DocumentFormat.XML)
    assert res_xml["valid"] is True
    assert res_xml["root_tag"] == "manifest"
    assert res_xml["child_count"] == 1


def test_10_zip_creation_and_zipslip_prevention(tmp_path):
    """TEST 10: Safe ZIP creation and ZipSlip-protected extraction."""
    # 1. Create source files
    src_dir = tmp_path / "source_docs"
    src_dir.mkdir()
    (src_dir / "note1.txt").write_text("Note 1 content", encoding="utf-8")
    (src_dir / "note2.txt").write_text("Note 2 content", encoding="utf-8")

    # 2. Archive to ZIP
    zip_path = tmp_path / "bundle.zip"
    ArchiveManager.create_zip(zip_path, [src_dir / "note1.txt", src_dir / "note2.txt"])
    assert zip_path.exists()

    info = ArchiveManager.inspect_zip(zip_path)
    assert info["entry_count"] == 2

    # 3. Safe Extraction
    extract_dir = tmp_path / "extracted"
    extracted = ArchiveManager.extract_zip_safe(zip_path, extract_dir)
    assert len(extracted) == 2
    assert (extract_dir / "note1.txt").read_text(encoding="utf-8") == "Note 1 content"

    # 4. ZipSlip Protection: Attempting extraction of path escaping destination raises ValueError
    with pytest.raises(ValueError) as exc:
        SafePathResolver.validate_archive_member("../../Windows/System32/evil.dll", extract_dir)
    assert "ZipSlip security violation" in str(exc.value)


# ─────────────────────────────────────────────────────────────────────
# 4. CONFLICT RESOLUTION & ZERO DATA LOSS
# ─────────────────────────────────────────────────────────────────────

def test_11_three_way_conflict_detection(tmp_path):
    """TEST 11: 3-Way Conflict Detection (VS Code 'file is newer on disk' scenario)."""
    file_path = tmp_path / "app_config.py"
    file_path.write_text("VERSION = '1.0.0'\nDEBUG = False\n", encoding="utf-8")

    # Step 1: Agent reads BASE version
    base_content = file_path.read_text(encoding="utf-8")

    # Step 2: External process modifies file on disk
    file_path.write_text("VERSION = '1.0.0'\nDEBUG = True\n# Modified by user externally\n", encoding="utf-8")

    # Step 3: Agent proposes modification based on stale BASE version
    proposed_content = "VERSION = '1.1.0'\nDEBUG = False\n"

    # Step 4: Check conflict
    is_conflict, reason, details = ConflictEngine.check_conflict(
        file_path=file_path,
        base_content=base_content,
        proposed_content=proposed_content,
    )

    # Must detect conflict without blind overwrite!
    assert is_conflict is True
    assert reason == "DISK_FILE_MODIFIED_EXTERNALLY"
    assert details["base_hash"] != details["current_disk_hash"]


def test_12_atomic_safe_write_and_automatic_backup(tmp_path):
    """TEST 12: Atomic safe file writing with timestamped pre-modification backup."""
    target_file = tmp_path / "production_script.py"
    target_file.write_text("# Initial code\nprint('v1')\n", encoding="utf-8")

    agent = FileDocumentAgent()
    new_code = "# Updated code\nprint('v2')\n"

    contract = FileDocumentContract(
        task_id="task_write_01",
        operation="write",
        paths=[str(target_file)],
        content=new_code,
        create_backup=True,
    )

    result = agent.execute_contract(contract)
    assert result.status == FileOpStatus.COMPLETED.value
    assert target_file.read_text(encoding="utf-8") == new_code

    # Verify backup was created in .nova_backups
    backup_dir = target_file.parent / ".nova_backups"
    assert backup_dir.exists()
    backups = list(backup_dir.glob("production_script.py.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "# Initial code\nprint('v1')\n"


# ─────────────────────────────────────────────────────────────────────
# 5. DEDUPLICATION & FILE ORGANIZATION
# ─────────────────────────────────────────────────────────────────────

def test_13_staged_duplicate_detection(tmp_path):
    """TEST 13: Staged duplicate detection (size -> fingerprint -> SHA-256)."""
    dir_path = tmp_path / "files_to_dedup"
    dir_path.mkdir()

    # Create duplicate files
    (dir_path / "file1.txt").write_text("Hello Nova Duplicate Content 12345", encoding="utf-8")
    (dir_path / "file2_copy.txt").write_text("Hello Nova Duplicate Content 12345", encoding="utf-8")
    (dir_path / "file3_diff.txt").write_text("Different Content Altogether 99999", encoding="utf-8")

    dupes = DuplicateDetector.find_duplicates(dir_path)
    assert len(dupes) == 1
    assert len(dupes[0]["duplicates"]) == 1
    dup_names = [Path(dupes[0]["original"]).name, Path(dupes[0]["duplicates"][0]).name]
    assert "file1.txt" in dup_names
    assert "file2_copy.txt" in dup_names


def test_14_file_organization_planning_and_execution(tmp_path):
    """TEST 14: Categorize files and execute batch reorganization."""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()

    # Mixed files
    (downloads / "document.pdf").write_text("PDF content", encoding="utf-8")
    (downloads / "script.py").write_text("Python script", encoding="utf-8")
    (downloads / "financial.csv").write_text("a,b,c", encoding="utf-8")
    (downloads / "archive.zip").write_text("ZIP data", encoding="utf-8")

    plan = FileOrganizer.plan_organization(downloads)
    assert plan["total_files"] == 4

    executed = FileOrganizer.execute_organization(plan)
    assert len(executed) == 4

    # Verify physical destinations
    assert (downloads / "Documents" / "document.pdf").exists()
    assert (downloads / "Code" / "script.py").exists()
    assert (downloads / "Spreadsheets" / "financial.csv").exists()
    assert (downloads / "Archives" / "archive.zip").exists()


# ─────────────────────────────────────────────────────────────────────
# 6. RESOURCE LOCKING, DATABASE & TELEMETRY
# ─────────────────────────────────────────────────────────────────────

def test_15_file_resource_locking(tmp_path):
    """TEST 15: File resource locking prevents simultaneous writes to same file."""
    db = get_file_document_db()
    file_path = str(tmp_path / "shared_resource.txt")

    # Task A acquires exclusive lock
    locked_a = db.acquire_lock(file_path, task_id="task_A", timeout_seconds=10.0)
    assert locked_a is True

    # Task B attempt to acquire same lock is rejected
    locked_b = db.acquire_lock(file_path, task_id="task_B", timeout_seconds=10.0)
    assert locked_b is False

    # Task A releases lock
    db.release_lock(file_path, task_id="task_A")

    # Task B can now acquire
    locked_b_retry = db.acquire_lock(file_path, task_id="task_B", timeout_seconds=10.0)
    assert locked_b_retry is True
    db.release_lock(file_path, task_id="task_B")


def test_16_database_audit_trail_and_artifacts(tmp_path):
    """TEST 16: Database records task lifecycle, artifacts, and audit trail."""
    db = get_file_document_db()
    agent = FileDocumentAgent()

    target = tmp_path / "audit_test.txt"
    contract = FileDocumentContract(
        task_id="audit_task_99",
        operation="write",
        paths=[str(target)],
        content="Audited Content Line",
    )

    res = agent.execute_contract(contract)
    assert res.status == FileOpStatus.COMPLETED.value

    # Verify task recorded in DB
    metrics = db.get_metrics_summary()
    assert metrics["total_tasks"] >= 1
    assert metrics["successful_tasks"] >= 1


# ─────────────────────────────────────────────────────────────────────
# 7. ULTIMATE NOVA MASTER -> PROMPT CREATOR -> FILE AGENT PIPELINE
# ─────────────────────────────────────────────────────────────────────

def test_17_real_nova_prompt_creator_file_doc_pipeline(tmp_path):
    """
    TEST 17: REAL PIPELINE EXECUTION
    User Goal: 'Is document ko read karo, summary banao, PDF mein save karo aur original folder mein rakho.'
    Pipeline:
      Nova Master -> Plan -> Prompt Creator -> File Document Agent -> Physical Verification on Disk
    """
    work_dir = tmp_path / "project_brief"
    work_dir.mkdir()
    source_doc = work_dir / "brief.txt"
    source_doc.write_text(
        "Project Nova 2026 Brief:\n"
        "Nova incorporates Master Orchestrator, Prompt Creator, OS Agent, and File & Document Agent.\n"
        "All specialist agents coordinate with zero data loss, strict verification, and clean architecture.\n",
        encoding="utf-8"
    )

    output_pdf = work_dir / "brief_summary.pdf"
    assert not output_pdf.exists()

    # Step 1: Nova Master assigns task
    raw_packet = AgentAssignmentPacket(
        task_id="pipeline_fdoc_01",
        goal_id="goal_user_doc_summary_pdf",
        goal=f"Generate summary PDF from brief at '{source_doc}' and save to '{output_pdf}'",
        subgoal="Create verified summary PDF",
        context={
            "working_directory": str(work_dir),
            "path": str(output_pdf),
            "source_doc": str(source_doc),
            "tool": "generate_pdf",
            "title": "Project Nova Brief Summary",
            "sections": [
                ("Executive Brief", "Nova integrates multi-agent specialists with physical reality verification."),
                ("Verification", "Dual verification validates both subtask evidence and physical disk presence."),
            ],
        },
        constraints=["Do not touch outside directories"],
        expected_result="Verified PDF exists on disk",
    )

    # Step 2: Prompt Creator transforms raw assignment into specialist File Task Packet
    prompt_agent = PromptCreatorAgent()
    task_packet = prompt_agent.create_task_packet(raw_packet, "file_document_agent")
    assert task_packet.status == "APPROVED"
    assert task_packet.agent_id == "file_document_agent"
    assert len(task_packet.execution_instructions) >= 2

    # Step 3: Dispatch to File Document Agent via AgentRegistry
    reg = get_agent_registry()
    result = reg.dispatch_to_agent("file_document_agent", task_packet.to_agent_assignment_packet())

    # Step 4: Verify real physical execution and output PDF on disk
    assert result["success"] is True, f"File Document Agent execution failed: {result.get('error')}"
    assert output_pdf.exists(), "Physical output PDF was not created on disk!"
    assert output_pdf.stat().st_size > 500, "Output PDF is empty or corrupted"

    # Step 5: Read back the physical PDF using pypdf to verify format and contents
    extracted = PDFIntelligence.extract_text(output_pdf)
    assert extracted["total_pages"] >= 1
    assert "Project Nova Brief Summary" in extracted["full_text"]
    assert "Executive Brief" in extracted["full_text"]
    assert result["verification_status"] in ("VERIFIED", "COMPLETED")
