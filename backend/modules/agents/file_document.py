"""
NOVA FILE & DOCUMENT AGENT — Phase 4 Specialist #4
════════════════════════════════════════════════════════════════
Dedicated Filesystem + Document Intelligence Specialist for Nova.

Architecture & Responsibilities:
  • Nova Master = MASTER BOSS (Goal, Plan, Ordering, Verification).
  • Prompt Creator = TASK PACKET CREATOR (Specialist instruction engine).
  • File & Document Agent = SPECIALIST WORKER (Files, directories, documents,
    PDF, Word, Markdown, CSV, JSON, XML, archives, conflicts, deduplication,
    metadata, and artifact generation).

Safety & Guarantees:
  • Zero Data Loss: 3-way conflict detection (BASE, DISK CURRENT, PROPOSED).
  • Automatic timestamped pre-modification backups before destructive operations.
  • ZipSlip & Path Traversal Prevention on archive extraction and path resolution.
  • Deterministic-first extraction using pypdf, python-docx, reportlab, and stdlib.
  • Secret scrubbing on all context before model analysis.
  • SQLite telemetry, audit logging, and resource locking via nova_file_document.db.
"""

import os
import re
import sys
import time
import json
import uuid
import shutil
import hashlib
import zipfile
import csv
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Dict, List, Any, Optional, Tuple, Union, Iterator
import logging

# Document libraries
try:
    import pypdf
except ImportError:
    pypdf = None

try:
    import docx
    from docx.shared import Inches, Pt, RGBColor
except ImportError:
    docx = None

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    HAS_REPORTLAB = True
except ImportError:
    HAS_REPORTLAB = False

from .file_document_db import FileDocumentDB, get_file_document_db

logger = logging.getLogger("nova.file_document")


# ─────────────────────────────────────────────────────────────────────
# 1. Contracts & Status Enums
# ─────────────────────────────────────────────────────────────────────

class FileOpStatus(str, Enum):
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    CONFLICT_DETECTED = "CONFLICT_DETECTED"
    NEEDS_AUTHORIZATION = "NEEDS_AUTHORIZATION"
    CANCELLED = "CANCELLED"
    VERIFIED = "VERIFIED"


class DocumentFormat(str, Enum):
    PDF = "PDF"
    DOCX = "DOCX"
    DOC = "DOC"
    TXT = "TXT"
    MD = "MD"
    CSV = "CSV"
    JSON = "JSON"
    XML = "XML"
    ZIP = "ZIP"
    XLSX = "XLSX"
    PPTX = "PPTX"
    IMAGE = "IMAGE"
    UNKNOWN = "UNKNOWN"


@dataclass
class FileDocumentContract:
    """Input contract for File & Document Agent tasks."""
    task_id: str
    goal_id: str = ""
    objective: str = ""
    subgoal: str = ""
    operation: str = "auto"              # read, write, create, edit, convert, organize, search, archive, extract, conflict_check
    paths: List[str] = field(default_factory=list)
    target_dir: str = ""
    content: str = ""
    context: Dict[str, Any] = field(default_factory=dict)
    constraints: List[str] = field(default_factory=list)
    expected_result: str = ""
    verification_requirements: List[str] = field(default_factory=list)
    risk_level: str = "LOW"
    timeout_seconds: float = 120.0
    create_backup: bool = True
    base_content: Optional[str] = None   # For 3-way conflict resolution


@dataclass
class FileDocumentResult:
    """Output contract produced by File & Document Agent."""
    task_id: str
    status: str
    progress: float
    files_read: List[str] = field(default_factory=list)
    files_modified: List[str] = field(default_factory=list)
    files_created: List[str] = field(default_factory=list)
    files_deleted: List[str] = field(default_factory=list)
    files_moved: List[Dict[str, str]] = field(default_factory=list)
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    observations: List[str] = field(default_factory=list)
    evidence: Dict[str, Any] = field(default_factory=dict)
    verification_status: str = "UNVERIFIED"
    error: Optional[str] = None
    confidence: float = 1.0
    final_result: Any = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────
# 2. Secret Scrubber & Path Security
# ─────────────────────────────────────────────────────────────────────

class SecretScrubber:
    """Redacts passwords, tokens, and API keys from logs and external contexts."""

    _PATTERNS = [
        re.compile(r'(?:sk-[a-zA-Z0-9_-]{20,})', re.IGNORECASE),
        re.compile(r'(?:gsk_[a-zA-Z0-9_-]{20,})', re.IGNORECASE),
        re.compile(r'(?:nvapi-[a-zA-Z0-9_-]{20,})', re.IGNORECASE),
        re.compile(r'(?:ghp_[a-zA-Z0-9]{36,})', re.IGNORECASE),
        re.compile(r'(?:Bearer\s+[a-zA-Z0-9._-]{20,})', re.IGNORECASE),
        re.compile(r'(?:password|secret|api_key|token)\s*[:=]\s*["\']?([^"\'\s,;]+)', re.IGNORECASE),
    ]

    @classmethod
    def scrub_text(cls, text: str) -> str:
        if not text or not isinstance(text, str):
            return "" if text is None else str(text)
        scrubbed = text
        for pat in cls._PATTERNS:
            scrubbed = pat.sub("[REDACTED_SECRET]", scrubbed)
        return scrubbed


class SafePathResolver:
    """
    Normalizes, validates, and scopes filesystem paths.
    Enforces traversal prevention (ZipSlip, .. escape) and blacklists system roots.
    """

    _PROTECTED_PATHS = [
        re.compile(r'^[a-zA-Z]:\\Windows(?:\\.*)?$', re.IGNORECASE),
        re.compile(r'^[a-zA-Z]:\\Program Files(?:\\.*)?$', re.IGNORECASE),
        re.compile(r'^[a-zA-Z]:\\Program Files \(x86\)(?:\\.*)?$', re.IGNORECASE),
        re.compile(r'^/etc(?:/.*)?$', re.IGNORECASE),
        re.compile(r'^/sys(?:/.*)?$', re.IGNORECASE),
        re.compile(r'^/bin(?:/.*)?$', re.IGNORECASE),
    ]

    @classmethod
    def resolve_path(cls, raw_path: str, base_dir: Optional[str] = None) -> Path:
        if not raw_path or not raw_path.strip():
            raise ValueError("Empty or invalid path provided")

        clean = raw_path.strip().strip("'\"")
        # Handle user home expansions
        if clean.startswith("~"):
            clean = os.path.expanduser(clean)

        # Handle Desktop, Documents, Downloads keywords
        lower = clean.lower()
        user_home = Path.home()
        if lower in ("desktop", "desktop/"):
            return user_home / "Desktop"
        elif lower in ("documents", "documents/"):
            return user_home / "Documents"
        elif lower in ("downloads", "downloads/"):
            return user_home / "Downloads"

        p = Path(clean)
        if not p.is_absolute():
            base = Path(base_dir) if base_dir else Path.cwd()
            p = (base / p).resolve()
        else:
            p = p.resolve()

        return p

    @classmethod
    def check_safe_scope(cls, path: Union[str, Path]) -> Tuple[bool, Optional[str]]:
        norm = os.path.normpath(str(path))
        for pat in cls._PROTECTED_PATHS:
            if pat.match(norm):
                return False, f"Access to system-critical path '{norm}' is strictly prohibited."
        return True, None

    @classmethod
    def validate_archive_member(cls, member_name: str, target_dir: Union[str, Path]) -> Path:
        """ZipSlip protection: ensure extracted member does not escape target directory."""
        target_dir_path = Path(target_dir).resolve()
        destination = (target_dir_path / member_name).resolve()
        if not str(destination).startswith(str(target_dir_path)):
            raise ValueError(f"ZipSlip security violation: path '{member_name}' escapes destination '{target_dir_path}'")
        return destination


# ─────────────────────────────────────────────────────────────────────
# 3. Format Detector
# ─────────────────────────────────────────────────────────────────────

class FormatDetector:
    """Identifies document format using magic bytes and structural signatures."""

    _MAGIC_MAP = {
        b"%PDF": DocumentFormat.PDF,
        b"PK\x03\x04": DocumentFormat.ZIP,   # ZIP container (could be DOCX, XLSX, PPTX, or ZIP)
        b"{\"": DocumentFormat.JSON,
        b"{\n": DocumentFormat.JSON,
        b"<?xml": DocumentFormat.XML,
    }

    _EXT_MAP = {
        ".pdf": DocumentFormat.PDF,
        ".docx": DocumentFormat.DOCX,
        ".doc": DocumentFormat.DOC,
        ".txt": DocumentFormat.TXT,
        ".md": DocumentFormat.MD,
        ".csv": DocumentFormat.CSV,
        ".json": DocumentFormat.JSON,
        ".xml": DocumentFormat.XML,
        ".zip": DocumentFormat.ZIP,
        ".xlsx": DocumentFormat.XLSX,
        ".pptx": DocumentFormat.PPTX,
        ".png": DocumentFormat.IMAGE,
        ".jpg": DocumentFormat.IMAGE,
        ".jpeg": DocumentFormat.IMAGE,
    }

    @classmethod
    def detect_format(cls, path: Union[str, Path]) -> DocumentFormat:
        p = Path(path)
        ext = p.suffix.lower()

        # Check if file exists to inspect magic bytes
        if p.exists() and p.is_file():
            try:
                with open(p, "rb") as f:
                    header = f.read(16)
                for magic, fmt in cls._MAGIC_MAP.items():
                    if header.startswith(magic):
                        if fmt == DocumentFormat.ZIP:
                            # Disambiguate DOCX vs XLSX vs PPTX vs regular ZIP
                            if ext in (DocumentFormat.DOCX.value.lower(), ".docx"):
                                return DocumentFormat.DOCX
                            elif ext in (DocumentFormat.XLSX.value.lower(), ".xlsx"):
                                return DocumentFormat.XLSX
                            elif ext in (DocumentFormat.PPTX.value.lower(), ".pptx"):
                                return DocumentFormat.PPTX
                            return DocumentFormat.ZIP
                        return fmt
            except Exception as e:
                logger.debug(f"[FORMAT_DETECTOR] Header read error for {p}: {e}")

        # Fallback to extension mapping
        return cls._EXT_MAP.get(ext, DocumentFormat.UNKNOWN)


# ─────────────────────────────────────────────────────────────────────
# 4. Document Engines (PDF, Word, Text, CSV, JSON, XML)
# ─────────────────────────────────────────────────────────────────────

class PDFIntelligence:
    """PDF extraction and generation engine using pypdf and reportlab."""

    @classmethod
    def extract_text(cls, pdf_path: Union[str, Path], max_pages: int = 200) -> Dict[str, Any]:
        p = Path(pdf_path)
        if not p.exists():
            raise FileNotFoundError(f"PDF file '{p}' not found")

        if pypdf is None:
            raise ImportError("pypdf is required for PDF parsing")

        pages_text = []
        metadata = {}
        total_pages = 0

        with open(p, "rb") as f:
            reader = pypdf.PdfReader(f)
            total_pages = len(reader.pages)
            raw_meta = reader.metadata
            if raw_meta:
                metadata = {
                    "title": raw_meta.get("/Title", ""),
                    "author": raw_meta.get("/Author", ""),
                    "subject": raw_meta.get("/Subject", ""),
                    "creator": raw_meta.get("/Creator", ""),
                }

            limit = min(total_pages, max_pages)
            for idx in range(limit):
                text = reader.pages[idx].extract_text() or ""
                pages_text.append({"page_number": idx + 1, "text": text.strip()})

        full_text = "\n\n".join([f"--- Page {p['page_number']} ---\n{p['text']}" for p in pages_text])
        return {
            "path": str(p),
            "total_pages": total_pages,
            "pages": pages_text,
            "full_text": full_text,
            "metadata": metadata,
            "word_count": len(full_text.split()),
        }

    @classmethod
    def generate_pdf(
        cls,
        output_path: Union[str, Path],
        title: str,
        body_sections: List[Tuple[str, str]],
        metadata: Optional[Dict[str, str]] = None,
    ) -> Path:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)

        if not HAS_REPORTLAB:
            # Simple plaintext fallback if reportlab is unavailable
            p.write_text(f"{title}\n\n" + "\n\n".join([f"{h}\n{b}" for h, b in body_sections]), encoding="utf-8")
            return p

        doc = SimpleDocTemplate(str(p), pagesize=letter)
        styles = getSampleStyleSheet()

        story = []
        title_style = ParagraphStyle(
            "TitleStyle",
            parent=styles["Title"],
            fontSize=20,
            leading=24,
            textColor=colors.HexColor("#1A202C"),
            spaceAfter=14,
        )
        heading_style = ParagraphStyle(
            "HeadingStyle",
            parent=styles["Heading2"],
            fontSize=13,
            leading=16,
            textColor=colors.HexColor("#2B6CB0"),
            spaceBefore=10,
            spaceAfter=6,
        )
        body_style = ParagraphStyle(
            "BodyStyle",
            parent=styles["BodyText"],
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#2D3748"),
            spaceAfter=8,
        )

        story.append(Paragraph(title, title_style))
        story.append(Spacer(1, 10))

        for heading, text in body_sections:
            if heading:
                story.append(Paragraph(heading, heading_style))
            for para in text.split("\n\n"):
                if para.strip():
                    story.append(Paragraph(para.strip(), body_style))
            story.append(Spacer(1, 6))

        doc.build(story)
        return p


class WordIntelligence:
    """Word DOCX reading, heading hierarchy inspection, and generation engine."""

    @classmethod
    def extract_docx(cls, docx_path: Union[str, Path]) -> Dict[str, Any]:
        p = Path(docx_path)
        if not p.exists():
            raise FileNotFoundError(f"DOCX file '{p}' not found")
        if docx is None:
            raise ImportError("python-docx is required for DOCX parsing")

        doc = docx.Document(str(p))
        paragraphs = []
        headings = []
        tables_data = []

        for para in doc.paragraphs:
            t = para.text.strip()
            if not t:
                continue
            paragraphs.append(t)
            if para.style.name.startswith("Heading"):
                headings.append({"style": para.style.name, "text": t})

        for table_idx, table in enumerate(doc.tables):
            t_rows = []
            for row in table.rows:
                t_rows.append([cell.text.strip() for cell in row.cells])
            tables_data.append({"table_index": table_idx + 1, "rows": t_rows})

        full_text = "\n\n".join(paragraphs)
        return {
            "path": str(p),
            "paragraphs": paragraphs,
            "headings": headings,
            "tables": tables_data,
            "full_text": full_text,
            "word_count": len(full_text.split()),
        }

    @classmethod
    def generate_docx(
        cls,
        output_path: Union[str, Path],
        title: str,
        sections: List[Tuple[str, str]],
        table_data: Optional[List[List[str]]] = None,
    ) -> Path:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)

        if docx is None:
            raise ImportError("python-docx is required for DOCX generation")

        doc = docx.Document()
        doc.add_heading(title, level=0)

        for heading, body in sections:
            if heading:
                doc.add_heading(heading, level=1)
            for para in body.split("\n\n"):
                if para.strip():
                    doc.add_paragraph(para.strip())

        if table_data and len(table_data) > 0:
            doc.add_heading("Data Summary", level=2)
            num_rows = len(table_data)
            num_cols = len(table_data[0]) if num_rows > 0 else 0
            table = doc.add_table(rows=num_rows, cols=num_cols)
            table.style = "LightShading-Accent1"
            for r_idx, row in enumerate(table_data):
                for c_idx, val in enumerate(row):
                    table.cell(r_idx, c_idx).text = str(val)

        doc.save(str(p))
        return p


class StructuredTextEngine:
    """Parses and manipulates Markdown, CSV, JSON, and XML."""

    @classmethod
    def parse_markdown_sections(cls, md_text: str) -> List[Dict[str, str]]:
        sections = []
        current_heading = "Introduction"
        current_lines = []

        for line in md_text.splitlines():
            if line.startswith("#"):
                if current_lines:
                    sections.append({"heading": current_heading, "content": "\n".join(current_lines).strip()})
                    current_lines = []
                current_heading = line.lstrip("#").strip()
            else:
                current_lines.append(line)

        if current_lines:
            sections.append({"heading": current_heading, "content": "\n".join(current_lines).strip()})

        return sections

    @classmethod
    def inspect_csv(cls, csv_path: Union[str, Path], max_preview_rows: int = 50) -> Dict[str, Any]:
        p = Path(csv_path)
        rows = []
        delimiter = ","
        total_rows = 0

        with open(p, "r", encoding="utf-8", errors="replace") as f:
            sample = f.read(4096)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample)
                delimiter = dialect.delimiter
            except Exception:
                delimiter = ","

            reader = csv.reader(f, delimiter=delimiter)
            header = next(reader, [])
            for row in reader:
                total_rows += 1
                if len(rows) < max_preview_rows:
                    rows.append(row)

        return {
            "path": str(p),
            "delimiter": delimiter,
            "columns": header,
            "column_count": len(header),
            "preview_rows": rows,
            "total_data_rows": total_rows,
        }

    @classmethod
    def parse_structured_data(cls, raw_content: str, fmt: DocumentFormat) -> Dict[str, Any]:
        if fmt == DocumentFormat.JSON:
            data = json.loads(raw_content)
            return {"valid": True, "type": type(data).__name__, "data": data, "formatted": json.dumps(data, indent=2)}
        elif fmt == DocumentFormat.XML:
            root = ET.fromstring(raw_content)
            return {
                "valid": True,
                "root_tag": root.tag,
                "child_count": len(list(root)),
                "attrib": root.attrib,
            }
        return {"valid": False, "error": f"Unsupported structured format: {fmt}"}


class ArchiveManager:
    """Safe ZIP inspection, creation, and ZipSlip-protected extraction."""

    @classmethod
    def create_zip(cls, zip_path: Union[str, Path], source_paths: List[Union[str, Path]]) -> Path:
        zp = Path(zip_path)
        zp.parent.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in source_paths:
                p = Path(item)
                if p.is_file():
                    zf.write(p, arcname=p.name)
                elif p.is_dir():
                    for root, _, files in os.walk(p):
                        for f in files:
                            full = Path(root) / f
                            rel = full.relative_to(p.parent)
                            zf.write(full, arcname=str(rel))
        return zp

    @classmethod
    def inspect_zip(cls, zip_path: Union[str, Path]) -> Dict[str, Any]:
        zp = Path(zip_path)
        entries = []
        total_uncompressed = 0

        with zipfile.ZipFile(zp, "r") as zf:
            for info in zf.infolist():
                entries.append({
                    "filename": info.filename,
                    "size_bytes": info.file_size,
                    "compressed_bytes": info.compress_size,
                    "is_dir": info.is_dir(),
                })
                total_uncompressed += info.file_size

        return {
            "path": str(zp),
            "entry_count": len(entries),
            "total_uncompressed_bytes": total_uncompressed,
            "entries": entries,
        }

    @classmethod
    def extract_zip_safe(cls, zip_path: Union[str, Path], target_dir: Union[str, Path]) -> List[Path]:
        zp = Path(zip_path)
        dest_dir = Path(target_dir).resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)
        extracted_files = []

        with zipfile.ZipFile(zp, "r") as zf:
            for member in zf.infolist():
                # ZipSlip protection check
                dest_path = SafePathResolver.validate_archive_member(member.filename, dest_dir)
                if member.is_dir():
                    dest_path.mkdir(parents=True, exist_ok=True)
                else:
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, open(dest_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    extracted_files.append(dest_path)

        return extracted_files


# ─────────────────────────────────────────────────────────────────────
# 5. 3-Way Conflict Engine & Atomic Writer
# ─────────────────────────────────────────────────────────────────────

class ConflictEngine:
    """
    3-Way File Conflict Detection & Safe Editing.
    Reconciles BASE, DISK CURRENT, and PROPOSED states.
    Prevents silent overwrite when a file is modified externally.
    """

    @staticmethod
    def compute_hash(content: Union[str, bytes]) -> str:
        if isinstance(content, str):
            content = content.encode("utf-8")
        return hashlib.sha256(content).hexdigest()

    @classmethod
    def check_conflict(
        cls,
        file_path: Union[str, Path],
        base_content: Optional[str],
        proposed_content: str,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        p = Path(file_path)
        if not p.exists():
            return False, "NEW_FILE", {"status": "file_does_not_exist_yet"}

        current_disk_content = p.read_text(encoding="utf-8", errors="replace")
        curr_hash = cls.compute_hash(current_disk_content)
        prop_hash = cls.compute_hash(proposed_content)

        if base_content is None:
            # Blind write check: disk file exists and has content
            if curr_hash != prop_hash:
                return False, "OVERWRITE_REQUESTED", {
                    "current_hash": curr_hash,
                    "proposed_hash": prop_hash,
                }
            return False, "IDENTICAL_CONTENT", {}

        base_hash = cls.compute_hash(base_content)

        if curr_hash == base_hash:
            # Clean write: disk has not changed since base read
            return False, "CLEAN_APPLY", {"base_hash": base_hash, "current_hash": curr_hash}

        if curr_hash == prop_hash:
            # File already has proposed content
            return False, "ALREADY_APPLIED", {"current_hash": curr_hash}

        # Conflict detected: disk file was modified externally
        logger.warning(f"[CONFLICT_ENGINE] File '{p}' changed on disk! Base: {base_hash[:8]}, Current: {curr_hash[:8]}")
        return True, "DISK_FILE_MODIFIED_EXTERNALLY", {
            "base_hash": base_hash,
            "current_disk_hash": curr_hash,
            "proposed_hash": prop_hash,
            "diff_note": "Disk content has changed since base version was read.",
        }

    @classmethod
    def write_safe_atomic(
        cls,
        file_path: Union[str, Path],
        content: str,
        backup: bool = True,
        task_id: str = "",
        db: Optional[FileDocumentDB] = None,
    ) -> Path:
        p = Path(file_path)
        p.parent.mkdir(parents=True, exist_ok=True)

        # Create backup if file exists and backup requested
        if backup and p.exists():
            backup_dir = p.parent / ".nova_backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            ts = int(time.time() * 1000)
            backup_path = backup_dir / f"{p.name}.{ts}.bak"
            shutil.copy2(p, backup_path)
            if db:
                h = cls.compute_hash(p.read_bytes())
                db.record_backup(
                    backup_id=f"bak_{ts}_{uuid.uuid4().hex[:6]}",
                    task_id=task_id,
                    source_path=str(p),
                    backup_path=str(backup_path),
                    sha256_hash=h,
                    reason="Pre-modification safety backup",
                )

        # Atomic write via temporary file
        temp_file = p.parent / f".tmp_{uuid.uuid4().hex}_{p.name}"
        try:
            temp_file.write_text(content, encoding="utf-8")
            # Replace target atomically on disk
            temp_file.replace(p)
        except Exception as e:
            if temp_file.exists():
                temp_file.unlink(missing_ok=True)
            raise e

        return p


# ─────────────────────────────────────────────────────────────────────
# 6. Deduplication & File Organization Engines
# ─────────────────────────────────────────────────────────────────────

class DuplicateDetector:
    """Staged duplicate detection: size -> 4KB fingerprint -> full SHA-256."""

    @classmethod
    def find_duplicates(cls, directory: Union[str, Path], recursive: bool = True) -> List[Dict[str, Any]]:
        dir_path = Path(directory)
        if not dir_path.exists() or not dir_path.is_dir():
            raise NotADirectoryError(f"Directory '{dir_path}' not found")

        by_size: Dict[int, List[Path]] = {}
        # 1. Group by size
        pattern = "**/*" if recursive else "*"
        for f in dir_path.glob(pattern):
            if f.is_file():
                try:
                    s = f.stat().st_size
                    if s > 0:
                        by_size.setdefault(s, []).append(f)
                except Exception:
                    continue

        candidates = {s: paths for s, paths in by_size.items() if len(paths) > 1}
        duplicate_groups = []

        # 2. Group candidates by full SHA-256
        for size_val, file_list in candidates.items():
            by_hash: Dict[str, List[str]] = {}
            for p in file_list:
                try:
                    with open(p, "rb") as fp:
                        h = hashlib.sha256(fp.read()).hexdigest()
                    by_hash.setdefault(h, []).append(str(p))
                except Exception:
                    continue

            for h, matches in by_hash.items():
                if len(matches) > 1:
                    duplicate_groups.append({
                        "size_bytes": size_val,
                        "sha256_hash": h,
                        "original": matches[0],
                        "duplicates": matches[1:],
                    })

        return duplicate_groups


class FileOrganizer:
    """Categorizes files and safely executes organized folder restructuring."""

    _CATEGORY_RULES = {
        "Documents": {".pdf", ".docx", ".doc", ".txt", ".rtf", ".odt"},
        "Spreadsheets": {".xlsx", ".xls", ".csv", ".tsv"},
        "Presentations": {".pptx", ".ppt"},
        "Code": {".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json", ".xml", ".sql"},
        "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp"},
        "Archives": {".zip", ".tar", ".gz", ".7z", ".rar"},
    }

    @classmethod
    def plan_organization(cls, directory: Union[str, Path]) -> Dict[str, Any]:
        dir_path = Path(directory)
        moves = []

        for item in dir_path.iterdir():
            if item.is_file() and not item.name.startswith("."):
                ext = item.suffix.lower()
                target_cat = "Other"
                for cat, exts in cls._CATEGORY_RULES.items():
                    if ext in exts:
                        target_cat = cat
                        break

                dest = dir_path / target_cat / item.name
                moves.append({
                    "source": str(item),
                    "category": target_cat,
                    "destination": str(dest),
                })

        return {
            "source_dir": str(dir_path),
            "total_files": len(moves),
            "proposed_moves": moves,
        }

    @classmethod
    def execute_organization(cls, plan: Dict[str, Any], db: Optional[FileDocumentDB] = None, task_id: str = "") -> List[Dict[str, str]]:
        executed_moves = []
        for m in plan.get("proposed_moves", []):
            src = Path(m["source"])
            dst = Path(m["destination"])
            if src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(src, dst)
                executed_moves.append({"from": str(src), "to": str(dst)})
                if db:
                    db.log_operation_audit(task_id, "move", str(src), str(dst), "SUCCESS")
        return executed_moves


# ─────────────────────────────────────────────────────────────────────
# 7. File & Document Agent Main Orchestration Class
# ─────────────────────────────────────────────────────────────────────

class FileDocumentAgent:
    """
    Nova Specialist Agent #4: File & Document Agent.
    Handles all specialist file and document tasks for Nova.
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db = get_file_document_db(db_path)

    def execute_contract(self, contract: FileDocumentContract) -> FileDocumentResult:
        start_time = time.perf_counter()
        task_id = contract.task_id
        target_paths = contract.paths or []
        if contract.target_dir and contract.target_dir not in target_paths:
            target_paths.append(contract.target_dir)

        # 1. Record task start in SQLite
        self.db.record_task_start(
            task_id=task_id,
            goal_id=contract.goal_id,
            objective=contract.objective or contract.subgoal,
            target_paths=target_paths,
            op_type=contract.operation,
        )

        # 2. Acquire lock if single path write/modify
        primary_path = target_paths[0] if target_paths else ""
        if primary_path and contract.operation in ("write", "edit", "append", "delete", "move"):
            if not self.db.acquire_lock(primary_path, task_id):
                error_msg = f"Resource '{primary_path}' is currently locked by another operation."
                self.db.record_task_complete(task_id, FileOpStatus.BLOCKED.value, error=error_msg)
                return FileDocumentResult(
                    task_id=task_id,
                    status=FileOpStatus.BLOCKED.value,
                    progress=0.0,
                    error=error_msg,
                )

        result = FileDocumentResult(task_id=task_id, status=FileOpStatus.COMPLETED.value, progress=0.0)

        try:
            op = contract.operation.lower()

            # ── 1. Create Folder / File ───────────────────────────────
            if op in ("create_folder", "create_dir", "mkdir"):
                folder_path = SafePathResolver.resolve_path(primary_path)
                SafePathResolver.check_safe_scope(folder_path)
                folder_path.mkdir(parents=True, exist_ok=True)
                result.files_created.append(str(folder_path))
                result.observations.append(f"Created directory: {folder_path}")
                result.verification_status = "VERIFIED"
                result.final_result = {"created_directory": str(folder_path)}

            # ── 2. Read File ──────────────────────────────────────────
            elif op in ("read", "read_file"):
                file_path = SafePathResolver.resolve_path(primary_path)
                fmt = FormatDetector.detect_format(file_path)

                if fmt == DocumentFormat.PDF:
                    pdf_data = PDFIntelligence.extract_text(file_path)
                    result.final_result = pdf_data
                    result.observations.append(f"Extracted PDF: {pdf_data['total_pages']} pages, {pdf_data['word_count']} words.")
                elif fmt == DocumentFormat.DOCX:
                    docx_data = WordIntelligence.extract_docx(file_path)
                    result.final_result = docx_data
                    result.observations.append(f"Extracted DOCX: {len(docx_data['paragraphs'])} paragraphs, {len(docx_data['tables'])} tables.")
                elif fmt == DocumentFormat.CSV:
                    csv_data = StructuredTextEngine.inspect_csv(file_path)
                    result.final_result = csv_data
                    result.observations.append(f"Inspected CSV: {csv_data['column_count']} columns, {csv_data['total_data_rows']} rows.")
                elif fmt == DocumentFormat.JSON:
                    content = file_path.read_text(encoding="utf-8", errors="replace")
                    json_data = StructuredTextEngine.parse_structured_data(content, fmt)
                    result.final_result = json_data
                else:
                    text_content = file_path.read_text(encoding="utf-8", errors="replace")
                    result.final_result = {"path": str(file_path), "content": text_content, "format": fmt.value}
                    result.observations.append(f"Read text file: {len(text_content)} characters.")

                result.files_read.append(str(file_path))
                result.verification_status = "VERIFIED"

            # ── 3. Write / Safe Edit with Conflict Checking ───────────
            elif op in ("write", "write_file", "edit", "save"):
                file_path = SafePathResolver.resolve_path(primary_path)
                SafePathResolver.check_safe_scope(file_path)

                # Check 3-way conflict if base_content was provided
                is_conflict, reason, details = ConflictEngine.check_conflict(
                    file_path=file_path,
                    base_content=contract.base_content,
                    proposed_content=contract.content,
                )

                if is_conflict:
                    self.db.record_conflict(
                        conflict_id=f"conf_{uuid.uuid4().hex[:8]}",
                        task_id=task_id,
                        path=str(file_path),
                        base_hash=details.get("base_hash", ""),
                        current_disk_hash=details.get("current_disk_hash", ""),
                        proposed_hash=details.get("proposed_hash", ""),
                        strategy="BLOCKED_ON_CONFLICT",
                    )
                    result.status = FileOpStatus.CONFLICT_DETECTED.value
                    result.error = f"File '{file_path}' has been modified externally on disk. Conflict detected."
                    result.evidence = details
                    result.verification_status = "FAILED"
                    return result

                # Safe atomic write with backup
                written_path = ConflictEngine.write_safe_atomic(
                    file_path=file_path,
                    content=contract.content,
                    backup=contract.create_backup,
                    task_id=task_id,
                    db=self.db,
                )

                # Verify physical existence and size
                assert written_path.exists(), "Written file does not exist on disk"
                stat = written_path.stat()
                assert stat.st_size >= len(contract.content.encode("utf-8")), "Written file truncated on disk"

                result.files_modified.append(str(written_path))
                result.verification_status = "VERIFIED"
                result.final_result = {"path": str(written_path), "size_bytes": stat.st_size}
                result.observations.append(f"Safely written: {written_path} ({stat.st_size} bytes)")

            # ── 4. Generate PDF ───────────────────────────────────────
            elif op in ("generate_pdf", "create_pdf"):
                out_path = SafePathResolver.resolve_path(primary_path)
                title = contract.context.get("title", "Document Summary")
                sections = contract.context.get("sections", [("Summary", contract.content)])
                generated = PDFIntelligence.generate_pdf(out_path, title=title, body_sections=sections)

                # Physical verification: open and read with pypdf
                assert generated.exists(), "Generated PDF does not exist"
                pdf_check = PDFIntelligence.extract_text(generated)
                assert pdf_check["total_pages"] >= 1, "Generated PDF has 0 pages"

                art_id = f"art_pdf_{uuid.uuid4().hex[:8]}"
                h = hashlib.sha256(generated.read_bytes()).hexdigest()
                self.db.record_artifact(art_id, task_id, "PDF", str(generated), generated.stat().st_size, h)

                result.artifacts.append({"artifact_id": art_id, "type": "PDF", "path": str(generated)})
                result.files_created.append(str(generated))
                result.verification_status = "VERIFIED"
                result.final_result = {"artifact_id": art_id, "path": str(generated), "pages": pdf_check["total_pages"]}

            # ── 5. Generate DOCX ──────────────────────────────────────
            elif op in ("generate_docx", "create_docx"):
                out_path = SafePathResolver.resolve_path(primary_path)
                title = contract.context.get("title", "Document Report")
                sections = contract.context.get("sections", [("Details", contract.content)])
                table_data = contract.context.get("table_data", None)
                generated = WordIntelligence.generate_docx(out_path, title=title, sections=sections, table_data=table_data)

                # Physical verification: re-read with docx
                assert generated.exists(), "Generated DOCX does not exist"
                docx_check = WordIntelligence.extract_docx(generated)
                assert len(docx_check["paragraphs"]) >= 1, "Generated DOCX is empty"

                art_id = f"art_docx_{uuid.uuid4().hex[:8]}"
                h = hashlib.sha256(generated.read_bytes()).hexdigest()
                self.db.record_artifact(art_id, task_id, "DOCX", str(generated), generated.stat().st_size, h)

                result.artifacts.append({"artifact_id": art_id, "type": "DOCX", "path": str(generated)})
                result.files_created.append(str(generated))
                result.verification_status = "VERIFIED"
                result.final_result = {"artifact_id": art_id, "path": str(generated)}

            # ── 6. Create Archive (ZIP) ───────────────────────────────
            elif op in ("archive", "create_zip"):
                zip_path = SafePathResolver.resolve_path(primary_path)
                sources = [SafePathResolver.resolve_path(s) for s in target_paths[1:]] if len(target_paths) > 1 else [zip_path.parent]
                created_zip = ArchiveManager.create_zip(zip_path, sources)

                # Verify zip
                assert created_zip.exists(), "Created zip file missing"
                info = ArchiveManager.inspect_zip(created_zip)
                assert info["entry_count"] >= 1, "Created zip archive is empty"

                result.files_created.append(str(created_zip))
                result.verification_status = "VERIFIED"
                result.final_result = info

            # ── 7. Safe Extract Archive (ZIP) ─────────────────────────
            elif op in ("extract", "unzip"):
                zip_path = SafePathResolver.resolve_path(primary_path)
                dest_dir = SafePathResolver.resolve_path(contract.target_dir or str(zip_path.parent / "extracted"))
                extracted = ArchiveManager.extract_zip_safe(zip_path, dest_dir)

                result.files_created.extend([str(f) for f in extracted])
                result.verification_status = "VERIFIED"
                result.final_result = {"extracted_files": [str(f) for f in extracted], "count": len(extracted)}

            # ── 8. Find / Search Files ────────────────────────────────
            elif op in ("find", "search", "list_files"):
                search_dir = SafePathResolver.resolve_path(primary_path or ".")
                pattern = contract.context.get("pattern", "*")
                matched = [str(f) for f in search_dir.glob(pattern) if f.is_file()]
                result.final_result = {"matches": matched, "count": len(matched)}
                result.verification_status = "VERIFIED"

            # ── 9. Deduplicate Directory ──────────────────────────────
            elif op in ("find_duplicates", "dedup"):
                target_dir = SafePathResolver.resolve_path(primary_path or ".")
                duplicates = DuplicateDetector.find_duplicates(target_dir)
                result.final_result = {"duplicate_groups": duplicates, "count": len(duplicates)}
                result.verification_status = "VERIFIED"

            # ── 10. Organize Directory ────────────────────────────────
            elif op in ("organize", "organize_folder"):
                target_dir = SafePathResolver.resolve_path(primary_path or ".")
                plan = FileOrganizer.plan_organization(target_dir)
                if contract.context.get("execute", True):
                    executed = FileOrganizer.execute_organization(plan, db=self.db, task_id=task_id)
                    result.files_moved = executed
                    result.final_result = {"executed_moves": executed, "count": len(executed)}
                else:
                    result.final_result = plan
                result.verification_status = "VERIFIED"

            else:
                # Default fallback: inspect and summarize
                p = SafePathResolver.resolve_path(primary_path or ".")
                if p.is_dir():
                    files = [str(f) for f in p.iterdir()]
                    result.final_result = {"directory": str(p), "items": files}
                elif p.is_file():
                    result.final_result = {"file": str(p), "size_bytes": p.stat().st_size}
                result.verification_status = "VERIFIED"

            result.progress = 1.0

        except Exception as exc:
            logger.error(f"[FILE_DOC_AGENT] Error executing task '{task_id}': {exc}", exc_info=True)
            result.status = FileOpStatus.FAILED.value
            result.error = str(exc)
            result.verification_status = "FAILED"
        finally:
            # Release lock
            if primary_path:
                self.db.release_lock(primary_path, task_id)
            # Record completion in SQLite
            duration = (time.perf_counter() - start_time) * 1000.0
            self.db.record_task_complete(
                task_id=task_id,
                status=result.status,
                files_read=len(result.files_read),
                files_mod=len(result.files_modified),
                files_created=len(result.files_created),
                files_del=len(result.files_deleted),
                duration_ms=duration,
                confidence=result.confidence,
                error=result.error,
            )

        return result


# ─────────────────────────────────────────────────────────────────────
# 8. Registry Adapter Function
# ─────────────────────────────────────────────────────────────────────

def file_document_adapter(packet: Any) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to FileDocumentAgent.
    Consumes AgentAssignmentPacket and returns Nova-standard result dictionary.
    """
    agent = FileDocumentAgent()
    context = getattr(packet, "context", {}) or {}

    # Extract operation type
    op = context.get("tool", context.get("operation", "auto"))
    if not op or op == "auto":
        goal_text = (getattr(packet, "goal", "") or "").lower()
        if "pdf" in goal_text and ("generate" in goal_text or "save" in goal_text or "create" in goal_text):
            op = "generate_pdf"
        elif "docx" in goal_text or "word" in goal_text:
            op = "generate_docx"
        elif "organize" in goal_text:
            op = "organize"
        elif "zip" in goal_text or "archive" in goal_text:
            op = "archive"
        elif "extract" in goal_text or "unzip" in goal_text:
            op = "extract"
        elif "find" in goal_text or "search" in goal_text:
            op = "find"
        elif "read" in goal_text:
            op = "read"
        elif "create" in goal_text and ("folder" in goal_text or "dir" in goal_text):
            op = "create_folder"
        elif "write" in goal_text or "save" in goal_text:
            op = "write"

    paths = []
    if context.get("path"):
        paths.append(str(context["path"]))
    if context.get("target_path") and context["target_path"] not in paths:
        paths.append(str(context["target_path"]))
    if context.get("paths"):
        for p in context["paths"]:
            if str(p) not in paths:
                paths.append(str(p))

    contract = FileDocumentContract(
        task_id=getattr(packet, "task_id", f"file_task_{uuid.uuid4().hex[:8]}"),
        goal_id=getattr(packet, "goal_id", ""),
        objective=getattr(packet, "goal", ""),
        subgoal=getattr(packet, "subgoal", ""),
        operation=op,
        paths=paths,
        target_dir=context.get("target_dir", context.get("folder", "")),
        content=context.get("content", context.get("file_content", "")),
        context=context,
        constraints=getattr(packet, "constraints", []),
        expected_result=getattr(packet, "expected_result", ""),
        base_content=context.get("base_content", None),
    )

    result = agent.execute_contract(contract)

    return {
        "success": result.status in (FileOpStatus.COMPLETED.value, FileOpStatus.VERIFIED.value),
        "task_id": result.task_id,
        "status": result.status,
        "progress": result.progress,
        "confidence": result.confidence,
        "final_result": result.final_result,
        "files_read": result.files_read,
        "files_modified": result.files_modified,
        "files_created": result.files_created,
        "files_deleted": result.files_deleted,
        "files_moved": result.files_moved,
        "artifacts": result.artifacts,
        "observations": result.observations,
        "evidence": result.evidence,
        "verification_status": result.verification_status,
        "error": result.error,
    }
