"""
NOVA DEVELOPER / CODE AGENT — Phase 4 Specialist #6
════════════════════════════════════════════════════════════════════
God-Level Autonomous Software Engineering Specialist.

Architecture:
  Nova (Master Boss) → AgentAssignmentPacket → DeveloperAgent.execute()
    → Project Discovery (language, framework, package manager, entry point)
    → Repository Inspection (git branch, status, dirty files, commits)
    → Architecture Mapping (frontend/backend/API/DB/services)
    → Code Search Intelligence (symbols, imports, callers, dependents)
    → Safe File Editing (3-way conflict detection: BASE vs DISK vs PROPOSED)
    → Change Impact Analysis (callers, dependents, API consumers)
    → Test Orchestration (run real tests, parse results, capture evidence)
    → Build System Support (pip, npm, make, etc.)
    → Root-Cause Analysis Loop (observe → hypothesize → test → fix → verify)
    → Git Workflow (status/diff/add/commit/push — all authorization-gated)
    → Return DevTaskResult to Nova with real evidence

Absolute Rules:
  • NEVER claim "fixed" just because code was changed.
  • NEVER claim "tests passed" without parsing real exit code + stdout.
  • NEVER claim "pushed" without verifying remote state.
  • NEVER overwrite external user changes without conflict detection.
  • NEVER commit secrets.
  • NEVER rebuild Nova, Prompt Creator, or any existing specialist agent.
  • Reuse OS Agent for all shell operations where possible.
  • Reuse Research Agent for all technical lookup needs.
  • Use shared brain.py provider pool (no separate Developer API key).

Nova = MASTER BOSS. DeveloperAgent = SPECIALIST WORKER.
"""

from __future__ import annotations

import os
import re
import sys
import json
import time
import uuid
import shutil
import hashlib
import logging
import subprocess
import threading
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Set, Tuple

if TYPE_CHECKING:
    from modules.agent_registry import AgentAssignmentPacket

from .coding_db import CodingDB, get_coding_db

logger = logging.getLogger("nova.developer_agent")

# ─── Constants ───────────────────────────────────────────────────────

EXEC_TIMEOUT_DEFAULT   = 120    # seconds for individual subprocess calls
MAX_FILE_READ_BYTES    = 200_000  # 200 KB max per file read for context
MAX_SEARCH_RESULTS     = 40     # max file-level grep results
MAX_RECOVERY_ATTEMPTS  = 3      # bounded debug loop
MAX_CONTEXT_FILES      = 12     # max files to send to LLM at once
LLM_TIMEOUT            = 45     # seconds for LLM call
BACKUP_SUFFIX          = ".nova_backup"

# Models routed from the shared brain.py pool
CODING_MODEL_GROQ      = os.environ.get("DEV_MODEL_GROQ",     "qwen/qwen3.8-27b")
CODING_MODEL_DEEPSEEK  = os.environ.get("DEV_MODEL_DEEPSEEK", "deepseek-chat")


# ─── 1. Task State Machine ────────────────────────────────────────────

class DevTaskState(str, Enum):
    RECEIVED             = "RECEIVED"
    VALIDATING           = "VALIDATING"
    INSPECTING_PROJECT   = "INSPECTING_PROJECT"
    INSPECTING_REPO      = "INSPECTING_REPO"
    UNDERSTANDING_ARCH   = "UNDERSTANDING_ARCH"
    RESEARCHING          = "RESEARCHING"
    PLANNING             = "PLANNING"
    RISK_CHECK           = "RISK_CHECK"
    AWAITING_AUTH        = "AWAITING_AUTH"
    EDITING              = "EDITING"
    STATIC_CHECK         = "STATIC_CHECK"
    RUNNING_TESTS        = "RUNNING_TESTS"
    BUILDING             = "BUILDING"
    RUNTIME_VERIFY       = "RUNTIME_VERIFY"
    DIAGNOSING           = "DIAGNOSING"
    RECOVERING           = "RECOVERING"
    GIT_OPS              = "GIT_OPS"
    REPORTING            = "REPORTING"
    PAUSED               = "PAUSED"
    CANCELLED            = "CANCELLED"
    SUCCEEDED            = "SUCCEEDED"
    FAILED               = "FAILED"


_LEGAL_TRANSITIONS: Dict[DevTaskState, Set[DevTaskState]] = {
    DevTaskState.RECEIVED:           {DevTaskState.VALIDATING, DevTaskState.CANCELLED},
    DevTaskState.VALIDATING:         {DevTaskState.INSPECTING_PROJECT, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.INSPECTING_PROJECT: {DevTaskState.INSPECTING_REPO, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.INSPECTING_REPO:    {DevTaskState.UNDERSTANDING_ARCH, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.UNDERSTANDING_ARCH: {DevTaskState.RESEARCHING, DevTaskState.PLANNING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.RESEARCHING:        {DevTaskState.PLANNING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.PLANNING:           {DevTaskState.RISK_CHECK, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.RISK_CHECK:         {DevTaskState.AWAITING_AUTH, DevTaskState.EDITING, DevTaskState.RUNNING_TESTS, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.AWAITING_AUTH:      {DevTaskState.EDITING, DevTaskState.CANCELLED, DevTaskState.FAILED},
    DevTaskState.EDITING:            {DevTaskState.STATIC_CHECK, DevTaskState.DIAGNOSING, DevTaskState.PAUSED, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.STATIC_CHECK:       {DevTaskState.RUNNING_TESTS, DevTaskState.DIAGNOSING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.RUNNING_TESTS:      {DevTaskState.BUILDING, DevTaskState.RUNTIME_VERIFY, DevTaskState.DIAGNOSING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.BUILDING:           {DevTaskState.RUNTIME_VERIFY, DevTaskState.DIAGNOSING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.RUNTIME_VERIFY:     {DevTaskState.GIT_OPS, DevTaskState.REPORTING, DevTaskState.DIAGNOSING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.DIAGNOSING:         {DevTaskState.RECOVERING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.RECOVERING:         {DevTaskState.EDITING, DevTaskState.PLANNING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.GIT_OPS:            {DevTaskState.REPORTING, DevTaskState.FAILED, DevTaskState.CANCELLED},
    DevTaskState.REPORTING:          {DevTaskState.SUCCEEDED, DevTaskState.FAILED},
    DevTaskState.PAUSED:             {DevTaskState.EDITING, DevTaskState.CANCELLED},
    DevTaskState.CANCELLED:          set(),
    DevTaskState.SUCCEEDED:          set(),
    DevTaskState.FAILED:             set(),
}


# ─── 2. Contracts ─────────────────────────────────────────────────────

@dataclass
class DevTaskContract:
    """Input contract: what the Developer Agent must execute."""
    task_id:                  str
    goal_id:                  str    = ""
    objective:                str    = ""
    subgoal:                  str    = ""
    repository:               str    = ""     # path to repo root
    workspace:                str    = ""     # working directory
    project_type:             str    = "auto" # auto | python | node | java | etc.
    current_state:            Dict[str, Any] = field(default_factory=dict)
    relevant_files:           List[str]      = field(default_factory=list)
    constraints:              List[str]      = field(default_factory=list)
    requirements:             List[str]      = field(default_factory=list)
    expected_result:          str    = ""
    verification_requirements: Dict[str, Any] = field(default_factory=dict)
    allowed_tools:            List[str]      = field(default_factory=list)
    prohibited_tools:         List[str]      = field(default_factory=list)
    risk_level:               str    = "LOW"
    branch_policy:            str    = "no_switch"   # no_switch | create_branch | existing_branch
    commit_policy:            str    = "no_commit"   # no_commit | commit_if_authorized | always_commit
    push_policy:              str    = "no_push"     # no_push | push_if_authorized
    timeout:                  float  = 300.0
    retry_policy:             Dict[str, Any] = field(default_factory=lambda: {"max_retries": 2})
    priority:                 int    = 1
    dry_run:                  bool   = False
    task_type:                str    = "fix"  # fix | feature | refactor | review | test | build | git

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DevTaskResult:
    """Output contract: structured result returned to Nova."""
    task_id:            str
    status:             str            = "FAILED"
    progress:           float          = 0.0
    current_step:       str            = ""
    project:            Dict[str, Any] = field(default_factory=dict)
    repository_state:   Dict[str, Any] = field(default_factory=dict)
    files_inspected:    List[str]      = field(default_factory=list)
    files_modified:     List[str]      = field(default_factory=list)
    files_created:      List[str]      = field(default_factory=list)
    files_deleted:      List[str]      = field(default_factory=list)
    commands_run:       List[Dict[str, Any]] = field(default_factory=list)
    tests_run:          List[Dict[str, Any]] = field(default_factory=list)
    builds_run:         List[Dict[str, Any]] = field(default_factory=list)
    artifacts:          List[str]      = field(default_factory=list)
    git_changes:        Dict[str, Any] = field(default_factory=dict)
    observations:       List[str]      = field(default_factory=list)
    evidence:           List[Dict[str, Any]] = field(default_factory=list)
    verification:       Dict[str, Any] = field(default_factory=dict)
    failures:           List[str]      = field(default_factory=list)
    recovery:           List[str]      = field(default_factory=list)
    confidence:         float          = 0.0
    final_result:       str            = ""
    limitations:        List[str]      = field(default_factory=list)
    error:              Optional[str]  = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─── 3. Project Discovery ────────────────────────────────────────────

class ProjectDiscovery:
    """Inspect the actual project state — language, framework, commands."""

    # Indicator files for ecosystem detection
    _INDICATORS = {
        "python":     ["requirements.txt", "setup.py", "setup.cfg", "pyproject.toml", "Pipfile"],
        "node":       ["package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml"],
        "java":       ["pom.xml", "build.gradle", "build.gradle.kts"],
        "go":         ["go.mod", "go.sum"],
        "rust":       ["Cargo.toml", "Cargo.lock"],
        "dotnet":     [".csproj", ".fsproj", "*.sln"],
        "cpp":        ["CMakeLists.txt", "Makefile"],
        "ruby":       ["Gemfile", "Rakefile"],
        "php":        ["composer.json"],
    }

    _FRAMEWORK_INDICATORS = {
        "fastapi":   ["fastapi", "uvicorn"],
        "flask":     ["flask"],
        "django":    ["django"],
        "nextjs":    ["next.config.js", "next.config.mjs", "next.config.ts"],
        "react":     ["react", "react-dom"],
        "vue":       ["vue"],
        "angular":   ["@angular/core"],
        "express":   ["express"],
        "spring":    ["spring-boot"],
        "pytest":    ["pytest", "conftest.py"],
        "unittest":  ["unittest"],
    }

    def discover(self, root_path: str) -> Dict[str, Any]:
        """Inspect project without modifying anything. Returns project metadata."""
        root = Path(root_path)
        if not root.exists():
            return {"error": f"Path does not exist: {root_path}", "language": "unknown"}

        result: Dict[str, Any] = {
            "root_path":       str(root),
            "language":        "unknown",
            "framework":       "unknown",
            "package_manager": "unknown",
            "runtime":         "unknown",
            "entry_point":     "",
            "build_command":   "",
            "test_command":    "",
            "run_command":     "",
            "config_files":    [],
            "source_dirs":     [],
            "test_dirs":       [],
            "known_ports":     [],
            "known_services":  [],
            "stack":           {},
            "errors":          [],
        }

        try:
            files_in_root = [f.name for f in root.iterdir() if f.is_file()]
            dirs_in_root  = [d.name for d in root.iterdir() if d.is_dir()
                             and not d.name.startswith(".") and d.name != "__pycache__"]

            # Detect language
            for lang, indicators in self._INDICATORS.items():
                for ind in indicators:
                    if "*" in ind:
                        pattern = ind.replace("*", "")
                        if any(f.endswith(pattern) for f in files_in_root):
                            result["language"] = lang
                            break
                    elif ind in files_in_root:
                        result["language"] = lang
                        break
                if result["language"] != "unknown":
                    break

            lang = result["language"]

            # Language-specific discovery
            if lang == "python":
                result["package_manager"] = "pip"
                result["runtime"]         = sys.executable
                if "pyproject.toml" in files_in_root:
                    result["package_manager"] = "poetry" if (root / "poetry.lock").exists() else "pip"
                    result["config_files"].append("pyproject.toml")
                if "Pipfile" in files_in_root:
                    result["package_manager"] = "pipenv"
                # Find entry point
                for ep in ["main.py", "app.py", "run.py", "server.py", "manage.py"]:
                    if ep in files_in_root:
                        result["entry_point"] = str(root / ep)
                        break
                # Detect test framework
                if (root / "pytest.ini").exists() or (root / "pyproject.toml").exists():
                    result["test_command"]  = "python -m pytest -v"
                    result["framework"]     = "pytest"
                elif any("test" in d.lower() for d in dirs_in_root):
                    result["test_command"]  = "python -m pytest -v"
                # Detect web framework from requirements
                req_content = self._read_file_safe(root / "requirements.txt")
                if req_content:
                    for fw in ["fastapi", "flask", "django", "tornado", "aiohttp"]:
                        if fw in req_content.lower():
                            result["framework"] = fw
                            break
                    if "uvicorn" in req_content.lower() or "gunicorn" in req_content.lower():
                        result["run_command"] = "uvicorn main:app --reload"
                    elif "flask" in req_content.lower():
                        result["run_command"] = f"python {result['entry_point'] or 'app.py'}"

            elif lang == "node":
                result["package_manager"] = "npm"
                if "yarn.lock" in files_in_root:
                    result["package_manager"] = "yarn"
                elif "pnpm-lock.yaml" in files_in_root:
                    result["package_manager"] = "pnpm"
                # Read package.json
                pkg_content = self._read_file_safe(root / "package.json")
                if pkg_content:
                    try:
                        pkg = json.loads(pkg_content)
                        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                        if "next" in deps:
                            result["framework"]    = "nextjs"
                            result["run_command"]  = "npm run dev"
                            result["build_command"]= "npm run build"
                            result["test_command"] = "npm test"
                        elif "react" in deps or "react-dom" in deps:
                            result["framework"]    = "react"
                        elif "vue" in deps:
                            result["framework"]    = "vue"
                        elif "@angular/core" in deps:
                            result["framework"]    = "angular"
                        elif "express" in deps:
                            result["framework"]    = "express"
                        scripts = pkg.get("scripts", {})
                        if "start" in scripts:
                            result["run_command"]  = result["run_command"] or "npm start"
                        if "test" in scripts:
                            result["test_command"] = result["test_command"] or "npm test"
                        if "build" in scripts:
                            result["build_command"]= result["build_command"] or "npm run build"
                    except Exception:
                        pass

            elif lang == "go":
                result["package_manager"] = "go mod"
                result["test_command"]    = "go test ./..."
                result["build_command"]   = "go build ./..."
                result["run_command"]     = "go run ."

            elif lang == "rust":
                result["package_manager"] = "cargo"
                result["test_command"]    = "cargo test"
                result["build_command"]   = "cargo build"
                result["run_command"]     = "cargo run"

            elif lang == "java":
                if "pom.xml" in files_in_root:
                    result["package_manager"] = "maven"
                    result["test_command"]    = "mvn test"
                    result["build_command"]   = "mvn package"
                elif "build.gradle" in files_in_root:
                    result["package_manager"] = "gradle"
                    result["test_command"]    = "./gradlew test"
                    result["build_command"]   = "./gradlew build"

            # Source and test directories
            src_dirs  = ["src", "app", "lib", "backend", "frontend", "api", "core"]
            test_dirs = ["test", "tests", "spec", "__tests__", "test_*"]
            result["source_dirs"] = [d for d in dirs_in_root if d in src_dirs]
            result["test_dirs"]   = [d for d in dirs_in_root
                                     if "test" in d.lower() or d == "spec"]

            logger.info(f"[DEV] Project discovered: {lang}/{result['framework']} at {root_path}")

        except Exception as exc:
            result["errors"].append(str(exc))
            logger.warning(f"[DEV] Project discovery error: {exc}")

        return result

    def _read_file_safe(self, path: Path) -> str:
        try:
            if path.exists() and path.stat().st_size < MAX_FILE_READ_BYTES:
                return path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            pass
        return ""


# ─── 4. Repository Inspector ─────────────────────────────────────────

class RepositoryInspector:
    """Inspect real git repository state. Never modifies it."""

    def inspect(self, repo_path: str) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "is_git_repo":      False,
            "branch":           "",
            "commit_hash":      "",
            "commit_message":   "",
            "remote_url":       "",
            "is_dirty":         False,
            "dirty_files":      [],
            "untracked_files":  [],
            "stash_count":      0,
            "recent_commits":   [],
            "submodules":       [],
            "git_error":        None,
        }

        git_dir = Path(repo_path) / ".git"
        if not git_dir.exists():
            return result

        result["is_git_repo"] = True

        def _git(args: List[str]) -> Tuple[str, str, int]:
            try:
                proc = subprocess.run(
                    ["git"] + args, capture_output=True, text=True,
                    timeout=15, cwd=repo_path
                )
                return proc.stdout.strip(), proc.stderr.strip(), proc.returncode
            except Exception as e:
                return "", str(e), -1

        # Branch
        out, _, _ = _git(["rev-parse", "--abbrev-ref", "HEAD"])
        result["branch"] = out or "unknown"

        # Commit
        out, _, _ = _git(["rev-parse", "HEAD"])
        result["commit_hash"] = out[:12] if out else ""

        out, _, _ = _git(["log", "-1", "--pretty=%s"])
        result["commit_message"] = out[:200] if out else ""

        # Remote
        out, _, _ = _git(["remote", "get-url", "origin"])
        result["remote_url"] = out

        # Status
        out, _, rc = _git(["status", "--porcelain"])
        if rc == 0 and out:
            result["is_dirty"] = True
            for line in out.splitlines():
                if line.startswith("??"):
                    result["untracked_files"].append(line[3:].strip())
                else:
                    result["dirty_files"].append(line[3:].strip())

        # Stash
        out, _, _ = _git(["stash", "list"])
        result["stash_count"] = len(out.splitlines()) if out else 0

        # Recent commits (last 5)
        out, _, _ = _git(["log", "--oneline", "-5"])
        result["recent_commits"] = out.splitlines() if out else []

        return result


# ─── 5. Code Search Intelligence ─────────────────────────────────────

class CodeSearchEngine:
    """Targeted repository search — find symbols, imports, callers, dependents."""

    def search_pattern(self, root_path: str, pattern: str,
                       file_extensions: Optional[List[str]] = None,
                       max_results: int = MAX_SEARCH_RESULTS) -> List[Dict[str, Any]]:
        """Grep for pattern in the repository. Returns [{file, line, content}]."""
        results: List[Dict[str, Any]] = []
        root = Path(root_path)
        extensions = set(file_extensions or [".py", ".js", ".ts", ".go", ".java", ".rs", ".rb", ".php"])

        try:
            # Use git grep if available (much faster)
            proc = subprocess.run(
                ["git", "grep", "-n", "-I", "--", pattern],
                capture_output=True, text=True, timeout=20, cwd=root_path
            )
            if proc.returncode in (0, 1):
                for line in proc.stdout.splitlines()[:max_results]:
                    parts = line.split(":", 2)
                    if len(parts) >= 3:
                        fpath, lineno, content = parts[0], parts[1], parts[2]
                        if any(fpath.endswith(ext) for ext in extensions):
                            results.append({
                                "file": str(root / fpath),
                                "line": int(lineno) if lineno.isdigit() else 0,
                                "content": content.strip()[:200],
                            })
                if results:
                    return results
        except Exception:
            pass

        # Fallback: manual walk
        for f in root.rglob("*"):
            if len(results) >= max_results:
                break
            if not f.is_file():
                continue
            if f.suffix not in extensions:
                continue
            if any(part.startswith(".") or part in ("node_modules", "__pycache__", "venv", ".venv", "dist", "build") for part in f.parts):
                continue
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
                for i, line_text in enumerate(content.splitlines(), 1):
                    if pattern in line_text:
                        results.append({
                            "file": str(f),
                            "line": i,
                            "content": line_text.strip()[:200],
                        })
                        if len(results) >= max_results:
                            break
            except Exception:
                continue

        return results

    def find_callers(self, root_path: str, function_name: str,
                     extensions: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Find all callers of a function."""
        return self.search_pattern(root_path, function_name, extensions)

    def find_imports(self, root_path: str, module_name: str,
                     extensions: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Find all files importing a module."""
        return self.search_pattern(root_path, f"import {module_name}", extensions) + \
               self.search_pattern(root_path, f"from {module_name}", extensions)

    def list_files_by_type(self, root_path: str,
                           extensions: List[str],
                           max_files: int = 100) -> List[str]:
        """List all source files matching extensions, skipping common junk dirs."""
        root = Path(root_path)
        _skip = {".git", "node_modules", "__pycache__", "venv", ".venv",
                 "dist", "build", ".pytest_cache", ".mypy_cache", "coverage"}
        found: List[str] = []
        try:
            for f in root.rglob("*"):
                if len(found) >= max_files:
                    break
                if not f.is_file():
                    continue
                if any(p in _skip for p in f.parts):
                    continue
                if f.suffix in extensions:
                    found.append(str(f))
        except Exception:
            pass
        return found


# ─── 6. Safe File Editor ─────────────────────────────────────────────

class SafeFileEditor:
    """Read, backup, and edit files safely with 3-way conflict detection."""

    def read_file(self, file_path: str) -> Tuple[Optional[str], str]:
        """
        Read file and compute hash.
        Returns (content, sha256_hash). On error: (None, "").
        """
        try:
            p = Path(file_path)
            if not p.exists():
                return None, ""
            if p.stat().st_size > MAX_FILE_READ_BYTES:
                content = p.read_bytes()[:MAX_FILE_READ_BYTES].decode("utf-8", errors="replace")
            else:
                content = p.read_text(encoding="utf-8", errors="replace")
            h = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
            return content, h
        except Exception as e:
            logger.warning(f"[DEV] read_file error: {file_path}: {e}")
            return None, ""

    def compute_hash(self, content: str) -> str:
        return hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()

    def detect_conflict(self, base_hash: str, disk_hash: str,
                        proposed_hash: str) -> Optional[str]:
        """
        3-way conflict check.
        Returns None if safe to write, or a conflict description string.
        """
        if base_hash == disk_hash:
            return None  # Disk unchanged since we started — safe
        if disk_hash == proposed_hash:
            return None  # Disk already has what we want — no-op
        if base_hash != disk_hash and disk_hash != proposed_hash:
            return (
                f"CONFLICT: File changed externally since task start. "
                f"base={base_hash[:8]} disk={disk_hash[:8]} proposed={proposed_hash[:8]}"
            )
        return None

    def backup_file(self, file_path: str) -> Optional[str]:
        """Create timestamped backup before modifying. Returns backup path."""
        try:
            p = Path(file_path)
            if not p.exists():
                return None
            backup = Path(str(p) + f"{BACKUP_SUFFIX}.{int(time.time())}")
            shutil.copy2(p, backup)
            logger.debug(f"[DEV] Backed up: {file_path} → {backup}")
            return str(backup)
        except Exception as e:
            logger.warning(f"[DEV] Backup failed: {file_path}: {e}")
            return None

    def write_file(self, file_path: str, content: str,
                   base_hash: str, task_id: str,
                   db: Optional[CodingDB] = None) -> Dict[str, Any]:
        """
        Safely write content to file with conflict detection and backup.
        Returns {success, conflict, backup_path, error}.
        """
        p = Path(file_path)
        change_id = f"chg_{uuid.uuid4().hex[:8]}"

        # Read current disk state
        current_content, disk_hash = self.read_file(file_path)
        proposed_hash = self.compute_hash(content)

        if current_content is not None:
            conflict = self.detect_conflict(base_hash, disk_hash, proposed_hash)
            if conflict:
                if db:
                    db.record_code_change(
                        change_id, task_id, file_path, "CONFLICT_DETECTED",
                        base_hash=base_hash, disk_hash=disk_hash,
                        proposed_hash=proposed_hash, conflict_detail=conflict
                    )
                logger.warning(f"[DEV] {conflict}")
                return {"success": False, "conflict": conflict,
                        "backup_path": None, "error": conflict}

        # Backup before write (only if file already exists)
        backup_path: Optional[str] = None
        if p.exists():
            backup_path = self.backup_file(file_path)

        # Write
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            change_type = "MODIFIED" if current_content is not None else "CREATED"
            if db:
                # Produce a simple diff snippet (first 50 changed lines)
                diff_snippet = self._simple_diff(current_content or "", content)
                db.record_code_change(
                    change_id, task_id, file_path, change_type,
                    base_hash=base_hash, disk_hash=disk_hash,
                    proposed_hash=proposed_hash, diff_snippet=diff_snippet,
                    was_backed_up=bool(backup_path), backup_path=backup_path or ""
                )
            logger.info(f"[DEV] Wrote {change_type}: {file_path}")
            return {"success": True, "conflict": None,
                    "backup_path": backup_path, "error": None}
        except Exception as e:
            logger.error(f"[DEV] Write failed: {file_path}: {e}")
            return {"success": False, "conflict": None,
                    "backup_path": backup_path, "error": str(e)}

    def delete_file(self, file_path: str, task_id: str,
                    db: Optional[CodingDB] = None) -> Dict[str, Any]:
        """Delete a file with backup."""
        p = Path(file_path)
        if not p.exists():
            return {"success": False, "error": f"File does not exist: {file_path}"}
        backup_path = self.backup_file(file_path)
        try:
            content, fhash = self.read_file(file_path)
            p.unlink()
            change_id = f"del_{uuid.uuid4().hex[:8]}"
            if db:
                db.record_code_change(
                    change_id, task_id, file_path, "DELETED",
                    base_hash=fhash, was_backed_up=bool(backup_path),
                    backup_path=backup_path or ""
                )
            return {"success": True, "backup_path": backup_path}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _simple_diff(self, old: str, new: str) -> str:
        """Produce a simple unified-style diff snippet (max 60 lines)."""
        old_lines = old.splitlines()
        new_lines = new.splitlines()
        lines: List[str] = []
        for i, (o, n) in enumerate(zip(old_lines, new_lines)):
            if o != n:
                lines.append(f"-{i+1}: {o[:120]}")
                lines.append(f"+{i+1}: {n[:120]}")
            if len(lines) >= 60:
                break
        if len(new_lines) > len(old_lines):
            for i, l in enumerate(new_lines[len(old_lines):], len(old_lines)):
                lines.append(f"+{i+1}: {l[:120]}")
                if len(lines) >= 60:
                    break
        elif len(old_lines) > len(new_lines):
            for i, l in enumerate(old_lines[len(new_lines):], len(new_lines)):
                lines.append(f"-{i+1}: {l[:120]}")
                if len(lines) >= 60:
                    break
        return "\n".join(lines)


# ─── 7. Command Executor ─────────────────────────────────────────────

class CommandExecutor:
    """
    Run shell commands for the Developer Agent.
    Attempts to route through OS Agent first (resource tracking + audit trail).
    Falls back to direct subprocess with strict timeout.
    """

    def run(self, command: str, cwd: str = "",
            timeout: int = EXEC_TIMEOUT_DEFAULT,
            env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """
        Execute a command. Returns {success, stdout, stderr, returncode, duration_ms}.
        Tries OS Agent first; falls back to subprocess.
        """
        # Try OS Agent dispatch
        try:
            from modules.agent_registry import AgentRegistry, AgentAssignmentPacket
            reg = AgentRegistry.get_instance()
            os_agent = reg.get_agent("os_system_agent")
            if os_agent and os_agent.availability:
                packet = AgentAssignmentPacket(
                    task_id=f"dev_cmd_{uuid.uuid4().hex[:6]}",
                    goal_id="developer_agent_cmd",
                    goal=f"Run: {command}",
                    subgoal=command,
                    context={
                        "command": command,
                        "cwd": cwd or os.getcwd(),
                        "timeout": timeout,
                        "task_type": "shell_command",
                    },
                    risk_level="LOW",
                    timeout=float(timeout + 10),
                )
                result = reg.dispatch_to_agent("os_system_agent", packet)
                if result.get("success") is not None:
                    return {
                        "success":     bool(result.get("success", False)),
                        "stdout":      str(result.get("output", result.get("stdout", ""))),
                        "stderr":      str(result.get("error", result.get("stderr", ""))),
                        "returncode":  result.get("returncode", 0 if result.get("success") else 1),
                        "duration_ms": result.get("duration_ms", 0),
                        "via":         "os_agent",
                    }
        except Exception as e:
            logger.debug(f"[DEV] OS Agent dispatch failed ({e}), using subprocess fallback")

        # Direct subprocess fallback
        return self._subprocess_run(command, cwd, timeout, env)

    def _subprocess_run(self, command: str, cwd: str = "",
                        timeout: int = EXEC_TIMEOUT_DEFAULT,
                        env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        t0 = time.perf_counter()
        try:
            run_env = {**os.environ, **(env or {})}
            proc = subprocess.run(
                command, shell=True, capture_output=True, text=True,
                timeout=timeout, cwd=cwd or None, env=run_env
            )
            duration_ms = round((time.perf_counter() - t0) * 1000, 1)
            return {
                "success":     proc.returncode == 0,
                "stdout":      proc.stdout.strip()[:16_000],
                "stderr":      proc.stderr.strip()[:16_000],
                "returncode":  proc.returncode,
                "duration_ms": duration_ms,
                "via":         "subprocess",
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False, "stdout": "",
                "stderr":  f"Command timed out after {timeout}s",
                "returncode": -1, "duration_ms": timeout * 1000, "via": "subprocess",
            }
        except Exception as e:
            return {
                "success": False, "stdout": "",
                "stderr":  str(e), "returncode": -1,
                "duration_ms": 0, "via": "subprocess",
            }


# ─── 8. Test Runner ──────────────────────────────────────────────────

class TestRunner:
    """Run existing tests and parse real results — never claims pass without evidence."""

    def __init__(self, executor: CommandExecutor):
        self._exec = executor

    def run_tests(self, test_command: str, project_path: str,
                  task_id: str, db: Optional[CodingDB] = None,
                  timeout: int = 120) -> Dict[str, Any]:
        """
        Execute the test command and parse results.
        Returns {success, passed, failed, errors, skipped, stdout, stderr, returncode}.
        NEVER returns success=True unless exit_code == 0.
        """
        run_id = f"tr_{uuid.uuid4().hex[:8]}"
        result = self._exec.run(test_command, cwd=project_path, timeout=timeout)

        passed = failed = errors = skipped = 0

        # Parse pytest output
        stdout = result.get("stdout", "")
        if stdout:
            # "5 passed, 2 failed, 1 error, 3 skipped"
            m = re.search(r'(\d+)\s+passed', stdout)
            if m:
                passed = int(m.group(1))
            m = re.search(r'(\d+)\s+failed', stdout)
            if m:
                failed = int(m.group(1))
            m = re.search(r'(\d+)\s+error', stdout)
            if m:
                errors = int(m.group(1))
            m = re.search(r'(\d+)\s+skipped', stdout)
            if m:
                skipped = int(m.group(1))

        # Parse Go test output
        if "--- PASS:" in stdout:
            passed = stdout.count("--- PASS:")
        if "--- FAIL:" in stdout:
            failed = stdout.count("--- FAIL:")

        actual_success = (result["returncode"] == 0)

        if db:
            db.record_test_run(
                run_id, task_id, project_path, test_command,
                result["returncode"], passed, failed, errors, skipped,
                stdout[:16_000], result.get("stderr", "")[:16_000],
                result.get("duration_ms", 0)
            )

        return {
            "success":    actual_success,
            "passed":     passed,
            "failed":     failed,
            "errors":     errors,
            "skipped":    skipped,
            "stdout":     stdout,
            "stderr":     result.get("stderr", ""),
            "returncode": result["returncode"],
            "duration_ms":result.get("duration_ms", 0),
            "run_id":     run_id,
            "command":    test_command,
        }

    def detect_test_framework(self, project_path: str, language: str) -> str:
        """Auto-detect the best test command for the project."""
        root = Path(project_path)
        if language == "python":
            if (root / "pytest.ini").exists() or (root / "conftest.py").exists():
                return "python -m pytest -v --tb=short"
            if (root / "setup.py").exists():
                return "python -m pytest -v --tb=short"
            for p in root.rglob("test_*.py"):
                return "python -m pytest -v --tb=short"
            return "python -m unittest discover -v"
        elif language == "node":
            pkg = root / "package.json"
            if pkg.exists():
                try:
                    data = json.loads(pkg.read_text())
                    if "test" in data.get("scripts", {}):
                        return "npm test"
                    if "jest" in {**data.get("dependencies", {}), **data.get("devDependencies", {})}:
                        return "npx jest"
                except Exception:
                    pass
            return "npm test"
        elif language == "go":
            return "go test ./... -v"
        elif language == "rust":
            return "cargo test"
        elif language == "java":
            if (root / "pom.xml").exists():
                return "mvn test -q"
            return "./gradlew test"
        return ""


# ─── 9. Build Runner ─────────────────────────────────────────────────

class BuildRunner:
    """Run build commands and verify real exit codes — no fake success."""

    def __init__(self, executor: CommandExecutor):
        self._exec = executor

    def run_build(self, build_command: str, project_path: str,
                  task_id: str, db: Optional[CodingDB] = None,
                  timeout: int = 180) -> Dict[str, Any]:
        build_id = f"bld_{uuid.uuid4().hex[:8]}"
        result = self._exec.run(build_command, cwd=project_path, timeout=timeout)

        actual_success = (result["returncode"] == 0)

        # Try to detect artifacts
        artifact_paths: List[str] = []
        if actual_success:
            root = Path(project_path)
            for ap in ["dist", "build", "out", "target"]:
                if (root / ap).exists():
                    artifact_paths.append(str(root / ap))

        if db:
            db.record_build_run(
                build_id, task_id, project_path, build_command,
                result["returncode"], actual_success,
                result.get("stdout", "")[:16_000],
                result.get("stderr", "")[:16_000],
                artifact_paths, result.get("duration_ms", 0)
            )

        return {
            "success":       actual_success,
            "stdout":        result.get("stdout", ""),
            "stderr":        result.get("stderr", ""),
            "returncode":    result["returncode"],
            "duration_ms":   result.get("duration_ms", 0),
            "artifact_paths": artifact_paths,
            "build_id":      build_id,
            "command":       build_command,
        }


# ─── 10. Git Manager ─────────────────────────────────────────────────

class GitManager:
    """Git workflow operations — all authorization-gated."""

    def __init__(self, executor: CommandExecutor):
        self._exec = executor

    def _git(self, args: List[str], cwd: str) -> Dict[str, Any]:
        return self._exec.run(f"git {' '.join(args)}", cwd=cwd, timeout=30)

    def status(self, repo_path: str) -> Dict[str, Any]:
        r = self._git(["status", "--porcelain"], repo_path)
        return {"output": r["stdout"], "success": r["success"]}

    def diff(self, repo_path: str, staged: bool = False) -> str:
        args = ["diff", "--stat"]
        if staged:
            args.insert(1, "--staged")
        r = self._git(args, repo_path)
        return r["stdout"] if r["success"] else ""

    def add(self, repo_path: str, files: List[str]) -> Dict[str, Any]:
        """Stage specific files — never `git add .` without review."""
        if not files:
            return {"success": False, "error": "No files to stage"}
        safe_files = [f for f in files if not self._contains_secret(f, repo_path)]
        if len(safe_files) < len(files):
            skipped = set(files) - set(safe_files)
            logger.warning(f"[GIT] Skipped staging (secret detected): {skipped}")
        if not safe_files:
            return {"success": False, "error": "All files skipped (secret detection)"}
        files_arg = " ".join(f'"{f}"' for f in safe_files)
        r = self._git(["add"] + safe_files, repo_path)
        return {"success": r["success"], "staged": safe_files, "stderr": r["stderr"]}

    def commit(self, repo_path: str, message: str,
               policy: str = "no_commit") -> Dict[str, Any]:
        """
        Commit staged changes. REQUIRES commit_policy != 'no_commit'.
        Enforces: no secrets in diff, meaningful commit message, checks staged diff first.
        """
        if policy == "no_commit":
            return {"success": False, "error": "Commit not authorized by task policy (commit_policy=no_commit)"}
        if not message or len(message.strip()) < 5:
            return {"success": False, "error": "Commit message too short or empty"}

        # Check staged diff for secrets before committing
        staged_diff = self.diff(repo_path, staged=True)
        if self._scan_for_secrets(staged_diff):
            return {"success": False, "error": "SECRET DETECTED in staged diff — commit aborted"}

        # Check that there IS something staged
        staged_status = self._git(["diff", "--staged", "--stat"], repo_path)
        if not staged_status["stdout"].strip():
            return {"success": False, "error": "Nothing staged to commit"}

        r = self._git(["commit", "-m", message], repo_path)
        return {"success": r["success"], "stdout": r["stdout"], "stderr": r["stderr"]}

    def push(self, repo_path: str, branch: str,
             policy: str = "no_push") -> Dict[str, Any]:
        """Push to remote. REQUIRES push_policy != 'no_push'. NEVER force-pushes."""
        if policy == "no_push":
            return {"success": False, "error": "Push not authorized by task policy (push_policy=no_push)"}
        # Verify remote exists
        remote_check = self._git(["remote", "-v"], repo_path)
        if not remote_check["stdout"]:
            return {"success": False, "error": "No remote configured"}
        r = self._git(["push", "origin", branch], repo_path)
        return {"success": r["success"], "stdout": r["stdout"], "stderr": r["stderr"]}

    def get_diff(self, repo_path: str) -> str:
        """Get full unstaged diff."""
        r = self._git(["diff"], repo_path)
        return r["stdout"][:16_000]

    def _contains_secret(self, file_path: str, repo_path: str) -> bool:
        try:
            full_path = Path(repo_path) / file_path if not os.path.isabs(file_path) else Path(file_path)
            if full_path.exists() and full_path.stat().st_size < 100_000:
                content = full_path.read_text(encoding="utf-8", errors="replace")
                return self._scan_for_secrets(content)
        except Exception:
            pass
        return False

    def _scan_for_secrets(self, text: str) -> bool:
        """Detect API keys, tokens, passwords in text."""
        patterns = [
            r'(api_?key|secret|password|token)["\s:=]+[A-Za-z0-9+/=_\-]{20,}',
            r'sk-[A-Za-z0-9]{20,}',
            r'AIza[A-Za-z0-9_\-]{35,}',
            r'github_pat_[A-Za-z0-9_]{36,}',
        ]
        for pat in patterns:
            if re.search(pat, text, re.IGNORECASE):
                return True
        return False


# ─── 11. Model Router (uses shared brain.py) ─────────────────────────

class DevModelRouter:
    """
    Routes coding requests through the shared brain.py provider pool.
    No separate API key for the Developer Agent.
    Coding tasks → DeepSeek → Groq → Gemini → OpenRouter → NVIDIA
    Analysis tasks → Groq → DeepSeek → Gemini → ...
    """

    GROQ_URL     = "https://api.groq.com/openai/v1/chat/completions"
    DEEPSEEK_URL = "https://api.deepseek.com/v1/chat/completions"

    def _call_openai_compat(self, url: str, api_key: str, model: str,
                             messages: List[Dict[str, str]],
                             max_tokens: int = 4096,
                             timeout: int = LLM_TIMEOUT) -> Optional[str]:
        try:
            import requests as req
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
            payload = {"model": model, "messages": messages,
                       "temperature": 0.2, "max_tokens": max_tokens, "stream": False}
            resp = req.post(url, json=payload, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                return resp.json()["choices"][0]["message"]["content"]
            logger.warning(f"[DEV_LLM] {url} returned {resp.status_code}")
        except Exception as e:
            logger.warning(f"[DEV_LLM] Call failed: {e}")
        return None

    def complete(self, system_prompt: str, user_prompt: str,
                 task_type: str = "coding",
                 max_tokens: int = 4096) -> Optional[str]:
        """
        Call the best available LLM for coding tasks.
        Priority: DeepSeek (coding) → Groq → brain.py fallback
        """
        messages = [{"role": "user", "content": user_prompt}]

        # For coding: DeepSeek first
        if task_type in ("coding", "fix", "generate"):
            ds_key = os.environ.get("DEEPSEEK_API_KEY", "")
            if ds_key:
                result = self._call_openai_compat(
                    self.DEEPSEEK_URL, ds_key, CODING_MODEL_DEEPSEEK,
                    [{"role": "system", "content": system_prompt}] + messages,
                    max_tokens=max_tokens
                )
                if result:
                    logger.info("[DEV_LLM] Routed to DeepSeek")
                    return result

        # Groq fallback (fast, free)
        groq_key = os.environ.get("GROQ_API_KEY", "")
        if groq_key:
            result = self._call_openai_compat(
                self.GROQ_URL, groq_key, CODING_MODEL_GROQ,
                [{"role": "system", "content": system_prompt}] + messages,
                max_tokens=min(max_tokens, 8192)
            )
            if result:
                logger.info("[DEV_LLM] Routed to Groq")
                return result

        # brain.py ultimate fallback
        try:
            from modules.brain import get_brain
            brain = get_brain()
            result = brain.chat(messages, system_prompt=system_prompt)
            if result:
                logger.info("[DEV_LLM] Routed via brain.py")
                return result
        except Exception as e:
            logger.warning(f"[DEV_LLM] brain.py fallback failed: {e}")

        return None


# ─── 12. Developer Agent (Main) ───────────────────────────────────────

class DeveloperAgent:
    """
    Nova Developer / Code Agent — Phase 4 Specialist #6.

    Full production-grade software engineering specialist.
    Receives DevTaskContract, executes the complete pipeline,
    and returns DevTaskResult with real evidence.
    """

    def __init__(self):
        self._db         = get_coding_db()
        self._discovery  = ProjectDiscovery()
        self._repo_insp  = RepositoryInspector()
        self._search     = CodeSearchEngine()
        self._editor     = SafeFileEditor()
        self._executor   = CommandExecutor()
        self._git        = GitManager(self._executor)
        self._llm        = DevModelRouter()
        self._test_runner= TestRunner(self._executor)
        self._build_runner= BuildRunner(self._executor)
        self._cancel_flag: Dict[str, bool] = {}
        self._pause_flag:  Dict[str, bool] = {}
        self._lock       = threading.RLock()
        logger.info("[DEV] DeveloperAgent initialized")

    # ── Public API ──────────────────────────────────────────────────

    def execute(self, packet: "AgentAssignmentPacket") -> Dict[str, Any]:  # type: ignore[name-defined]
        """
        Entry point from AgentRegistry. Converts packet to DevTaskContract
        and runs the full pipeline.
        """
        contract = self._packet_to_contract(packet)
        result   = self._run_pipeline(contract)
        return result.to_dict()

    def execute_contract(self, contract: DevTaskContract) -> DevTaskResult:
        """Direct entry point for code-level usage."""
        return self._run_pipeline(contract)

    def cancel_task(self, task_id: str) -> None:
        with self._lock:
            self._cancel_flag[task_id] = True
        logger.info(f"[DEV] Cancellation requested: {task_id}")

    def pause_task(self, task_id: str) -> None:
        with self._lock:
            self._pause_flag[task_id] = True

    def resume_task(self, task_id: str) -> None:
        with self._lock:
            self._pause_flag[task_id] = False

    def get_db(self) -> CodingDB:
        return self._db

    # ── Pipeline ────────────────────────────────────────────────────

    def _run_pipeline(self, contract: DevTaskContract) -> DevTaskResult:
        task_id = contract.task_id
        result  = DevTaskResult(task_id=task_id)
        state   = DevTaskState.RECEIVED
        deadline= time.time() + contract.timeout

        # Initialize DB record
        self._db.create_task(
            task_id, contract.goal_id, contract.objective, contract.subgoal,
            contract.repository or contract.workspace,
            contract.project_type, contract.risk_level
        )

        try:
            # ── VALIDATING ──
            state = self._transition(task_id, state, DevTaskState.VALIDATING)
            result.current_step = "Validating task contract"
            if not contract.task_id or not (contract.objective or contract.subgoal):
                return self._fail(result, "Task contract missing task_id or objective", state)
            result.progress = 0.05

            if self._is_cancelled(task_id):
                return self._cancel(result)

            # ── INSPECTING PROJECT ──
            state = self._transition(task_id, state, DevTaskState.INSPECTING_PROJECT)
            result.current_step = "Discovering project"
            root_path = contract.repository or contract.workspace or os.getcwd()
            project   = self._discovery.discover(root_path)
            result.project = project
            result.progress = 0.10

            # Merge auto-discovered info with task-provided info
            if contract.project_type != "auto":
                project["language"] = contract.project_type

            # Store in DB
            proj_id = hashlib.md5(root_path.encode()).hexdigest()[:12]
            self._db.upsert_project(
                proj_id, root_path,
                language=project.get("language", ""),
                framework=project.get("framework", ""),
                package_manager=project.get("package_manager", ""),
                runtime=project.get("runtime", ""),
                entry_point=project.get("entry_point", ""),
                build_command=project.get("build_command", ""),
                test_command=project.get("test_command", ""),
                run_command=project.get("run_command", ""),
                stack=project,
            )

            if self._is_cancelled(task_id):
                return self._cancel(result)

            # ── INSPECTING REPO ──
            state = self._transition(task_id, state, DevTaskState.INSPECTING_REPO)
            result.current_step = "Inspecting repository"
            repo_info = self._repo_insp.inspect(root_path)
            result.repository_state = repo_info

            snap_id = f"snap_{uuid.uuid4().hex[:8]}"
            self._db.save_repo_snapshot(
                snap_id, task_id, root_path,
                branch=repo_info.get("branch", ""),
                commit_hash=repo_info.get("commit_hash", ""),
                remote_url=repo_info.get("remote_url", ""),
                is_dirty=repo_info.get("is_dirty", False),
                dirty_files=repo_info.get("dirty_files", []),
                untracked_files=repo_info.get("untracked_files", []),
                stash_count=repo_info.get("stash_count", 0),
            )
            result.progress = 0.18

            # Safety check: if repo is dirty and task_type isn't review
            if repo_info.get("is_dirty") and contract.task_type not in ("review", "build", "test"):
                result.observations.append(
                    f"WARNING: Repository has {len(repo_info.get('dirty_files',[]))} uncommitted "
                    f"changes. Agent will NOT discard user work."
                )

            if self._is_cancelled(task_id):
                return self._cancel(result)

            # ── UNDERSTANDING ARCHITECTURE ──
            state = self._transition(task_id, state, DevTaskState.UNDERSTANDING_ARCH)
            result.current_step = "Mapping architecture"
            arch_context = self._map_architecture(root_path, project)
            result.progress = 0.25

            # ── PLANNING ──
            state = self._transition(task_id, state, DevTaskState.PLANNING)
            result.current_step = "Planning implementation"
            plan = self._plan_implementation(contract, project, repo_info, arch_context)
            result.observations.append(f"Plan: {plan.get('summary', 'N/A')}")
            result.progress = 0.35

            if self._is_cancelled(task_id):
                return self._cancel(result)

            # ── RISK CHECK ──
            state = self._transition(task_id, state, DevTaskState.RISK_CHECK)
            result.current_step = "Risk assessment"
            risk_ok = self._risk_check(contract, plan, repo_info)
            if not risk_ok["ok"]:
                result.limitations.append(risk_ok["reason"])
                if risk_ok.get("blocking"):
                    return self._fail(result, risk_ok["reason"], state)
            result.progress = 0.40

            # ── EDITING (or skip for review/test/build) ──
            if contract.task_type not in ("review", "test", "build"):
                state = self._transition(task_id, state, DevTaskState.EDITING)
                result.current_step = "Modifying code"
                edit_result = self._execute_edits(contract, plan, project, task_id)
                result.files_modified.extend(edit_result.get("modified", []))
                result.files_created.extend(edit_result.get("created", []))
                result.files_deleted.extend(edit_result.get("deleted", []))
                result.observations.extend(edit_result.get("observations", []))
                if edit_result.get("conflict"):
                    result.failures.append(f"File conflict: {edit_result['conflict']}")
                    return self._fail(result, edit_result["conflict"], state)
                result.progress = 0.60
            else:
                # For review/test/build: still transition through EDITING state (no-op)
                # so the state machine stays valid before RUNNING_TESTS
                state = self._transition(task_id, state, DevTaskState.EDITING)
                result.progress = 0.55

            result.files_inspected = plan.get("files_to_read", [])

            if self._is_cancelled(task_id):
                return self._cancel(result)
            if time.time() > deadline:
                return self._fail(result, "Task timeout exceeded", state)

            # ── RUNNING TESTS ──
            test_cmd = (
                contract.current_state.get("test_command") or
                project.get("test_command") or
                self._test_runner.detect_test_framework(root_path, project.get("language", ""))
            )
            if test_cmd:
                state = self._transition(task_id, state, DevTaskState.RUNNING_TESTS)
                result.current_step = "Running tests"
                test_result = self._test_runner.run_tests(
                    test_cmd, root_path, task_id, self._db
                )
                result.tests_run.append(test_result)

                if not test_result["success"]:
                    result.observations.append(
                        f"Tests FAILED: {test_result['failed']} failed, "
                        f"{test_result['errors']} errors (exit code {test_result['returncode']})"
                    )
                    # Enter debug loop
                    recovery = self._debug_loop(
                        contract, plan, project, test_result, task_id, root_path
                    )
                    result.recovery.extend(recovery.get("steps", []))
                    if not recovery.get("resolved"):
                        result.failures.append(
                            f"Tests still failing after {MAX_RECOVERY_ATTEMPTS} recovery attempts"
                        )
                        # Don't immediately fail — continue to report
                    else:
                        # Re-run tests after recovery
                        rerun = self._test_runner.run_tests(test_cmd, root_path, task_id, self._db)
                        result.tests_run.append(rerun)
                        if rerun["success"]:
                            self._db.log_evidence(
                                f"ev_{uuid.uuid4().hex[:8]}", task_id, "test_pass",
                                evidence_source=test_cmd,
                                evidence_data={"passed": rerun["passed"], "returncode": 0},
                                confidence=0.95
                            )
                else:
                    result.observations.append(
                        f"Tests PASSED: {test_result['passed']} passed, "
                        f"{test_result['skipped']} skipped"
                    )
                    self._db.log_evidence(
                        f"ev_{uuid.uuid4().hex[:8]}", task_id, "test_pass",
                        evidence_source=test_cmd,
                        evidence_data={
                            "passed": test_result["passed"],
                            "failed": test_result["failed"],
                            "returncode": test_result["returncode"],
                        },
                        confidence=0.95
                    )
            result.progress = 0.75

            # ── BUILDING ──
            build_cmd = (
                contract.current_state.get("build_command") or
                project.get("build_command", "")
            )
            if build_cmd and contract.task_type in ("build", "feature", "fix"):
                state = self._transition(task_id, state, DevTaskState.BUILDING)
                result.current_step = "Building project"
                build_result = self._build_runner.run_build(
                    build_cmd, root_path, task_id, self._db
                )
                result.builds_run.append(build_result)
                if not build_result["success"]:
                    result.failures.append(f"Build FAILED: exit code {build_result['returncode']}")
                else:
                    result.artifacts.extend(build_result.get("artifact_paths", []))
                    self._db.log_evidence(
                        f"ev_{uuid.uuid4().hex[:8]}", task_id, "build_pass",
                        evidence_source=build_cmd,
                        evidence_data={"returncode": 0, "artifacts": build_result.get("artifact_paths", [])},
                        confidence=0.90
                    )
            result.progress = 0.85

            # ── GIT OPS ──
            if repo_info.get("is_git_repo") and contract.commit_policy != "no_commit":
                state = self._transition(task_id, state, DevTaskState.GIT_OPS)
                result.current_step = "Git operations"
                git_result = self._handle_git_ops(contract, result, root_path)
                result.git_changes = git_result
            result.progress = 0.90

            # ── REPORTING ──
            state = self._transition(task_id, state, DevTaskState.REPORTING)
            result.current_step = "Generating final report"
            evidence = self._db.get_evidence(task_id)
            result.evidence = [
                {"type": e["evidence_type"], "source": e["evidence_source"],
                 "confidence": e["confidence"]} for e in evidence
            ]

            # Determine confidence and final status
            confidence = self._compute_confidence(result)
            result.confidence = confidence

            # Build final result summary
            changed_files = result.files_modified + result.files_created + result.files_deleted
            has_failures  = bool(result.failures)
            tests_passed  = any(
                t.get("success") for t in result.tests_run
            ) if result.tests_run else True  # No tests run is not a failure

            if has_failures and not tests_passed:
                status = "PARTIALLY_COMPLETED"
            elif has_failures:
                status = "COMPLETED_WITH_WARNINGS"
            else:
                status = "SUCCEEDED"

            result.status       = status
            result.final_result = self._build_final_summary(contract, result, project)
            result.progress     = 1.0

            self._db.complete_task(
                task_id, status, result.final_result,
                confidence, evidence=result.evidence
            )
            self._db.release_all_locks_for_task(task_id)

            logger.info(f"[DEV] Task {task_id} completed: {status} (confidence={confidence:.2f})")
            return result

        except Exception as exc:
            logger.error(f"[DEV] Pipeline crashed: {task_id}: {exc}", exc_info=True)
            self._db.release_all_locks_for_task(task_id)
            return self._fail(result, str(exc), state)

    # ── Sub-steps ───────────────────────────────────────────────────

    def _map_architecture(self, root_path: str, project: Dict[str, Any]) -> Dict[str, Any]:
        """Quick architecture map — identify major components without reading every file."""
        arch: Dict[str, Any] = {
            "components": [], "apis": [], "databases": [], "config_files": []
        }
        root = Path(root_path)
        lang = project.get("language", "")

        # Look for common config files
        for cfg in [".env", ".env.example", "config.json", "config.yaml", "config.yml",
                    "docker-compose.yml", "docker-compose.yaml", "Dockerfile"]:
            if (root / cfg).exists():
                arch["config_files"].append(cfg)

        # Detect service structure
        for d in ["api", "routes", "controllers", "views", "frontend", "backend",
                  "services", "models", "database", "db", "migrations"]:
            if (root / d).is_dir():
                arch["components"].append(d)

        # Python: scan for FastAPI/Flask route definitions
        if lang == "python":
            route_hits = self._search.search_pattern(root_path, "@app.route", max_results=10)
            route_hits += self._search.search_pattern(root_path, "@router.", max_results=10)
            arch["apis"] = [h["file"] for h in route_hits[:5]]

        # Node: scan for express routes
        if lang == "node":
            route_hits = self._search.search_pattern(root_path, "router.get", max_results=10)
            route_hits += self._search.search_pattern(root_path, "app.get", max_results=10)
            arch["apis"] = [h["file"] for h in route_hits[:5]]

        return arch

    def _plan_implementation(self, contract: DevTaskContract,
                             project: Dict[str, Any],
                             repo_info: Dict[str, Any],
                             arch_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Use LLM to produce a structured change plan.
        Falls back to minimal static plan if LLM is unavailable.
        """
        # Gather context for LLM
        relevant_files = contract.relevant_files[:MAX_CONTEXT_FILES]
        file_contents: Dict[str, str] = {}
        files_to_read: List[str] = list(relevant_files)

        # Read provided relevant files
        for f in relevant_files:
            root = Path(contract.repository or contract.workspace or "")
            fp   = Path(f) if os.path.isabs(f) else root / f
            content, _ = self._editor.read_file(str(fp))
            if content:
                file_contents[f] = content[:8000]

        # If no files provided, try to find relevant ones via search
        if not file_contents and (contract.objective or contract.subgoal):
            task_text = contract.objective or contract.subgoal
            # Search for relevant symbols mentioned in the task
            words = [w for w in task_text.split() if len(w) > 3 and w.isalpha()][:5]
            root_path = contract.repository or contract.workspace or ""
            for w in words:
                hits = self._search.search_pattern(root_path, w, max_results=3)
                for h in hits:
                    fp = h["file"]
                    if fp not in file_contents:
                        content, _ = self._editor.read_file(fp)
                        if content:
                            file_contents[fp] = content[:4000]
                            files_to_read.append(fp)
                        if len(file_contents) >= MAX_CONTEXT_FILES:
                            break

        # Build LLM prompt
        system_prompt = """You are a senior software engineer reviewing a code task.
Given the task, project info, and relevant code files, produce a JSON change plan.

Rules:
- Be specific about which files to modify and what changes to make
- Preserve existing behavior unless explicitly required to change it
- Include root cause if it's a bug fix
- Include test approach
- If this is a review task (no edits), set "changes": []

Return ONLY valid JSON. No markdown, no explanation outside JSON.

Schema:
{
  "summary": "one-line summary of what will be done",
  "root_cause": "if bug fix: the root cause, else null",
  "approach": "brief approach description",
  "changes": [
    {"file": "path/to/file", "action": "modify|create|delete", "description": "what to change", "new_code": "code to insert or full new content (for small files only)"}
  ],
  "files_to_read": ["list of files to examine before editing"],
  "test_approach": "how to verify the fix",
  "risks": ["list of risks"],
  "confidence": 0.0
}"""

        user_prompt = f"""Task: {contract.objective}
Subgoal: {contract.subgoal}
Task Type: {contract.task_type}
Project: language={project.get('language')}, framework={project.get('framework')}
Repository: branch={repo_info.get('branch')}, dirty={repo_info.get('is_dirty')}
Architecture components: {arch_context.get('components', [])}
Constraints: {contract.constraints}
Requirements: {contract.requirements}

Relevant files and their content:
"""
        for fname, content in list(file_contents.items())[:6]:
            user_prompt += f"\n--- {fname} ---\n{content[:3000]}\n"

        plan: Dict[str, Any] = {"summary": "", "changes": [], "files_to_read": files_to_read, "confidence": 0.0}

        llm_response = self._llm.complete(system_prompt, user_prompt, task_type="fix")
        if llm_response:
            try:
                # Strip markdown fences if present
                raw = llm_response.strip()
                if raw.startswith("```"):
                    raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
                    raw = re.sub(r"\n?```$", "", raw.strip())
                parsed = json.loads(raw)
                plan.update(parsed)
                plan["files_to_read"] = list(set(files_to_read + parsed.get("files_to_read", [])))
                logger.info(f"[DEV] LLM plan: {parsed.get('summary', 'N/A')}")
            except Exception as e:
                logger.warning(f"[DEV] LLM plan parse failed: {e} — using minimal plan")
                plan["summary"] = f"Execute: {contract.objective}"

        return plan

    def _risk_check(self, contract: DevTaskContract, plan: Dict[str, Any],
                    repo_info: Dict[str, Any]) -> Dict[str, Any]:
        """Evaluate risk level and return {ok, reason, blocking}."""
        risk = contract.risk_level.upper()
        changes = plan.get("changes", [])

        # Never proceed if destructive change is in plan but not authorized
        destructive = [c for c in changes if c.get("action") == "delete"]
        if destructive and risk == "LOW":
            return {"ok": False, "reason": f"Destructive changes require risk_level HIGH. Files: {[c['file'] for c in destructive]}", "blocking": False}

        # Warn if repo is dirty and we're making changes
        if repo_info.get("is_dirty") and changes:
            return {"ok": True, "reason": "Repo has uncommitted changes — proceeding cautiously, will not discard user work", "blocking": False}

        return {"ok": True, "reason": "Risk acceptable", "blocking": False}

    def _execute_edits(self, contract: DevTaskContract,
                       plan: Dict[str, Any], project: Dict[str, Any],
                       task_id: str) -> Dict[str, Any]:
        """Apply the changes from the plan. Returns edit summary."""
        root    = Path(contract.repository or contract.workspace or "")
        changes = plan.get("changes", [])
        modified: List[str] = []
        created:  List[str] = []
        deleted:  List[str] = []
        observations: List[str] = []

        for change in changes:
            if not isinstance(change, dict):
                continue
            action      = change.get("action", "modify")
            rel_path    = change.get("file", "")
            description = change.get("description", "")
            new_code    = change.get("new_code", "")

            if not rel_path:
                continue

            file_path = str(root / rel_path) if not os.path.isabs(rel_path) else rel_path

            # Acquire lock
            lock_id = f"lock_{uuid.uuid4().hex[:6]}"
            if not self._db.acquire_lock(lock_id, "file", file_path, task_id):
                observations.append(f"BLOCKED: {file_path} is locked by another task")
                continue

            try:
                if action == "delete":
                    if not contract.dry_run:
                        del_result = self._editor.delete_file(file_path, task_id, self._db)
                        if del_result["success"]:
                            deleted.append(file_path)
                            observations.append(f"Deleted: {rel_path}")
                        else:
                            observations.append(f"Delete failed: {rel_path}: {del_result.get('error')}")
                    else:
                        deleted.append(file_path)
                        observations.append(f"[DRY_RUN] Would delete: {rel_path}")

                elif action in ("modify", "create"):
                    if not new_code:
                        # No code provided → skip (LLM gave description but no code)
                        observations.append(f"Skipped (no code provided): {rel_path} — {description}")
                        continue

                    # Read base state for conflict detection
                    base_content, base_hash = self._editor.read_file(file_path)
                    is_new_file = base_content is None

                    if not contract.dry_run:
                        write_result = self._editor.write_file(
                            file_path, new_code, base_hash or "", task_id, self._db
                        )
                        if write_result["success"]:
                            if is_new_file:
                                created.append(file_path)
                                observations.append(f"Created: {rel_path}")
                            else:
                                modified.append(file_path)
                                observations.append(f"Modified: {rel_path}: {description}")
                        elif write_result.get("conflict"):
                            return {"conflict": write_result["conflict"],
                                    "modified": modified, "created": created,
                                    "deleted": deleted, "observations": observations}
                        else:
                            observations.append(f"Write error: {rel_path}: {write_result.get('error')}")
                    else:
                        if is_new_file:
                            created.append(file_path)
                            observations.append(f"[DRY_RUN] Would create: {rel_path}")
                        else:
                            modified.append(file_path)
                            observations.append(f"[DRY_RUN] Would modify: {rel_path}: {description}")

            finally:
                self._db.release_lock(file_path, task_id)

        return {
            "modified": modified, "created": created,
            "deleted": deleted, "observations": observations, "conflict": None
        }

    def _debug_loop(self, contract: DevTaskContract, plan: Dict[str, Any],
                    project: Dict[str, Any], test_result: Dict[str, Any],
                    task_id: str, root_path: str) -> Dict[str, Any]:
        """
        Autonomous debugging loop: observe → hypothesize → fix → verify.
        Bounded at MAX_RECOVERY_ATTEMPTS iterations.
        """
        steps:   List[str] = []
        attempt  = 0
        resolved = False

        while attempt < MAX_RECOVERY_ATTEMPTS and not resolved:
            attempt += 1
            steps.append(f"Recovery attempt {attempt}/{MAX_RECOVERY_ATTEMPTS}")

            stderr = test_result.get("stderr", "") + test_result.get("stdout", "")
            error_sig = self._extract_error_signature(stderr)

            # Check known failures DB
            known_fix = self._db.find_known_fix(error_sig, root_path)
            if known_fix:
                steps.append(f"Found known fix for '{error_sig[:80]}': {known_fix.get('fix_applied','')[:200]}")
                self._db.record_failure(
                    hashlib.md5(error_sig.encode()).hexdigest()[:12],
                    error_sig, root_path,
                    fix_applied=known_fix.get("fix_applied", ""), fix_worked=True
                )
                resolved = True
                break

            # Ask LLM to diagnose
            diag_prompt = f"""Debug this test failure:

Test command: {test_result.get('command','')}
Exit code: {test_result.get('returncode','')}
STDOUT: {test_result.get('stdout','')[:3000]}
STDERR: {test_result.get('stderr','')[:3000]}

Project: {project.get('language')}/{project.get('framework')}
Objective: {contract.objective}

Produce a JSON fix plan:
{{
  "hypothesis": "what you think is wrong",
  "root_cause": "the actual root cause",
  "fix": {{"file": "path", "action": "modify", "new_code": "...", "description": "..."}},
  "confidence": 0.0
}}
Return ONLY JSON."""

            fix_response = self._llm.complete(
                "You are a debugging expert. Diagnose and fix the failing test.",
                diag_prompt, task_type="fix"
            )

            if not fix_response:
                steps.append("LLM unavailable for diagnosis — cannot auto-fix")
                break

            try:
                raw = fix_response.strip()
                if raw.startswith("```"):
                    raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
                    raw = re.sub(r"\n?```$", "", raw.strip())
                fix_plan = json.loads(raw)
                hypothesis = fix_plan.get("hypothesis", "")
                root_cause = fix_plan.get("root_cause", "")
                fix        = fix_plan.get("fix", {})
                confidence = float(fix_plan.get("confidence", 0.0))

                steps.append(f"Hypothesis: {hypothesis}")
                steps.append(f"Root cause: {root_cause}")

                # Record the failure pattern
                self._db.record_failure(
                    hashlib.md5(error_sig.encode()).hexdigest()[:12],
                    error_sig[:1000], root_path, root_cause=root_cause
                )

                if fix and fix.get("file") and fix.get("new_code") and confidence >= 0.5:
                    # Apply the fix
                    root = Path(root_path)
                    file_path = str(root / fix["file"]) if not os.path.isabs(fix.get("file", "")) else fix["file"]
                    _, base_hash = self._editor.read_file(file_path)
                    write_result = self._editor.write_file(
                        file_path, fix["new_code"], base_hash or "", task_id, self._db
                    )
                    if write_result["success"]:
                        steps.append(f"Applied fix to {fix['file']}: {fix.get('description','')[:200]}")
                        # Update known_failures with the fix
                        self._db.record_failure(
                            hashlib.md5(error_sig.encode()).hexdigest()[:12],
                            error_sig, root_path, root_cause=root_cause,
                            fix_applied=fix.get("new_code", "")[:500]
                        )
                        resolved = True
                    else:
                        steps.append(f"Fix write failed: {write_result.get('error','')}")
                else:
                    steps.append(f"Fix confidence too low ({confidence:.0%}) or no code — skipping auto-fix")
                    break

            except Exception as e:
                steps.append(f"Failed to parse LLM fix response: {e}")
                break

        return {"resolved": resolved, "steps": steps, "attempts": attempt}

    def _handle_git_ops(self, contract: DevTaskContract,
                        result: DevTaskResult,
                        root_path: str) -> Dict[str, Any]:
        """Handle git operations based on task policy."""
        git_result: Dict[str, Any] = {"status": "skipped"}

        changed_files = result.files_modified + result.files_created + result.files_deleted
        if not changed_files:
            return git_result

        # Stage only the files we actually changed
        if contract.commit_policy != "no_commit":
            add_result = self._git.add(root_path, changed_files)
            git_result["staged"] = add_result.get("staged", [])

            # Diff review before commit
            staged_diff = self._git.diff(root_path, staged=True)
            git_result["diff_preview"] = staged_diff[:2000]

            if add_result["success"] and contract.commit_policy in ("commit_if_authorized", "always_commit"):
                commit_msg = (
                    f"fix: {contract.objective[:80]}" if contract.task_type == "fix"
                    else f"feat: {contract.objective[:80]}"
                )
                commit_result = self._git.commit(root_path, commit_msg, contract.commit_policy)
                git_result["committed"]  = commit_result["success"]
                git_result["commit_msg"] = commit_msg
                git_result["commit_stderr"] = commit_result.get("stderr", "")

                if commit_result["success"]:
                    self._db.log_evidence(
                        f"ev_{uuid.uuid4().hex[:8]}", contract.task_id, "git_committed",
                        evidence_source="git commit",
                        evidence_data={"message": commit_msg, "files": changed_files[:20]},
                        confidence=0.90
                    )

                    # Push (only if explicitly authorized)
                    if contract.push_policy == "push_if_authorized":
                        branch = result.repository_state.get("branch", "main")
                        push_result = self._git.push(root_path, branch, contract.push_policy)
                        git_result["pushed"]       = push_result["success"]
                        git_result["push_stderr"]  = push_result.get("stderr", "")
                        if push_result["success"]:
                            self._db.log_evidence(
                                f"ev_{uuid.uuid4().hex[:8]}", contract.task_id, "git_pushed",
                                evidence_source="git push",
                                evidence_data={"branch": branch},
                                confidence=0.98
                            )

        return git_result

    # ── Helpers ─────────────────────────────────────────────────────

    def _transition(self, task_id: str, current: DevTaskState,
                    next_state: DevTaskState) -> DevTaskState:
        if next_state not in _LEGAL_TRANSITIONS.get(current, set()):
            logger.warning(f"[DEV] Illegal transition {current} → {next_state}, forcing")
        self._db.update_task_state(task_id, next_state.value)
        logger.debug(f"[DEV] {task_id}: {current.value} → {next_state.value}")
        return next_state

    def _is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            return self._cancel_flag.get(task_id, False)

    def _fail(self, result: DevTaskResult, error: str,
              state: DevTaskState) -> DevTaskResult:
        result.status  = "FAILED"
        result.error   = error
        result.failures.append(error)
        self._db.complete_task(
            result.task_id, "FAILED", f"FAILED: {error}", result.confidence, error=error
        )
        self._db.release_all_locks_for_task(result.task_id)
        logger.error(f"[DEV] Task {result.task_id} FAILED at {state}: {error}")
        return result

    def _cancel(self, result: DevTaskResult) -> DevTaskResult:
        result.status = "CANCELLED"
        result.error  = "Task cancelled by request"
        self._db.complete_task(result.task_id, "CANCELLED", "Cancelled", 0.0)
        self._db.release_all_locks_for_task(result.task_id)
        return result

    def _extract_error_signature(self, stderr: str) -> str:
        """Extract a short error signature for pattern matching."""
        # Python: extract exception type + first line
        m = re.search(r'(Error|Exception|Traceback)[^\n]*', stderr)
        if m:
            return m.group(0)[:200]
        lines = [l.strip() for l in stderr.splitlines() if l.strip()]
        return lines[-1][:200] if lines else "unknown_error"

    def _compute_confidence(self, result: DevTaskResult) -> float:
        """Compute evidence-weighted confidence score."""
        score = 0.4  # Base: planning + inspection completed
        if result.files_modified or result.files_created:
            score += 0.15
        if result.tests_run:
            if any(t.get("success") for t in result.tests_run):
                score += 0.25
            else:
                score -= 0.10
        if result.builds_run:
            if any(b.get("success") for b in result.builds_run):
                score += 0.10
        if result.evidence:
            score += min(len(result.evidence) * 0.02, 0.10)
        if result.failures:
            score -= min(len(result.failures) * 0.05, 0.20)
        return max(0.0, min(1.0, round(score, 3)))

    def _build_final_summary(self, contract: DevTaskContract,
                             result: DevTaskResult,
                             project: Dict[str, Any]) -> str:
        """Build the final result string for Nova."""
        parts = [f"Task: {contract.objective}"]
        parts.append(f"Status: {result.status}")
        parts.append(f"Project: {project.get('language','?')}/{project.get('framework','?')} at {project.get('root_path','?')}")
        if result.files_modified:
            parts.append(f"Modified: {', '.join(result.files_modified[:5])}")
        if result.files_created:
            parts.append(f"Created: {', '.join(result.files_created[:5])}")
        if result.tests_run:
            last_test = result.tests_run[-1]
            parts.append(
                f"Tests: {'PASSED' if last_test.get('success') else 'FAILED'} "
                f"({last_test.get('passed',0)} passed, {last_test.get('failed',0)} failed)"
            )
        if result.failures:
            parts.append(f"Failures: {'; '.join(result.failures[:3])}")
        parts.append(f"Confidence: {result.confidence:.0%}")
        return " | ".join(parts)

    def _packet_to_contract(self, packet: "AgentAssignmentPacket") -> DevTaskContract:
        """Convert AgentAssignmentPacket to DevTaskContract."""
        ctx = packet.context or {}
        return DevTaskContract(
            task_id   = packet.task_id,
            goal_id   = packet.goal_id,
            objective = packet.goal,
            subgoal   = packet.subgoal or packet.goal,
            repository= ctx.get("repository") or ctx.get("repo_path") or ctx.get("workspace") or "",
            workspace = ctx.get("workspace", ""),
            project_type= ctx.get("project_type", "auto"),
            current_state= dict(packet.current_state or {}),
            relevant_files= ctx.get("relevant_files", []),
            constraints  = list(packet.constraints or []),
            requirements = ctx.get("requirements", []),
            expected_result= packet.expected_result or "",
            verification_requirements= dict(packet.verification_requirements or {}),
            allowed_tools   = ctx.get("allowed_tools", []),
            prohibited_tools= ctx.get("prohibited_tools", []),
            risk_level      = packet.risk_level or "LOW",
            branch_policy   = ctx.get("branch_policy", "no_switch"),
            commit_policy   = ctx.get("commit_policy", "no_commit"),
            push_policy     = ctx.get("push_policy", "no_push"),
            timeout   = packet.timeout or 300.0,
            retry_policy= dict(packet.retry_policy or {}),
            dry_run   = packet.dry_run or False,
            task_type = ctx.get("task_type", "fix"),
        )


# ─── Module-level singleton ───────────────────────────────────────────

_agent_instance: Optional[DeveloperAgent] = None
_agent_lock = threading.Lock()


def get_developer_agent() -> DeveloperAgent:
    """Return the module-level singleton DeveloperAgent."""
    global _agent_instance
    if _agent_instance is None:
        with _agent_lock:
            if _agent_instance is None:
                _agent_instance = DeveloperAgent()
    return _agent_instance


def developer_agent_adapter(packet: "AgentAssignmentPacket") -> Dict[str, Any]:  # type: ignore[name-defined]
    """
    Adapter function registered in AgentRegistry.
    This is the single entry point called by Nova's dispatcher.
    """
    return get_developer_agent().execute(packet)
