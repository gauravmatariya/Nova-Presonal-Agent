"""
NOVA Project Memory — Persistent Structured Project Context
═══════════════════════════════════════════════════════════════
Stores and retrieves project-level memory in nova_memory.db.

This module does NOT duplicate existing memory layers. It ADDS:
  1. nova_projects table: project-level structured memory
  2. Artifact tracking: file → project relationships
  3. Decision persistence: framework, styling, theme choices
  4. Requirement accumulation: evolving goal requirements across turns

Integrates with EXISTING:
  - EpisodicTaskStore (nova_task_resume_engine.py) — task episodes
  - ActiveContext (nova_context_engine.py) — live operational state
  - EntityGraph (nova_entity_graph.py) — entity relationships
  - TargetMemory (nova_context_engine.py) — target lifecycle
  - MemoryManager (memory.py) — unified memory facade
  - ReferentResolver (nova_referent_resolver.py) — reference resolution

Nova is FEMALE.
"""

from __future__ import annotations

import os
import json
import time
import uuid
import sqlite3
import logging
import threading
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Set, Tuple
from pathlib import Path

logger = logging.getLogger("nova.project_memory")

# Use same DB as EpisodicTaskStore — nova_memory.db
_MODULE_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", _MODULE_DIR.parents[1]))
_DEFAULT_DB = _BACKEND_DIR / "nova_memory.db"


# ═══════════════════════════════════════════════════════════════════
# 1. Project Record Dataclass
# ═══════════════════════════════════════════════════════════════════

@dataclass
class ProjectRecord:
    """
    Persistent structured memory for a Nova-managed project.
    Fields map directly to user requirements (Spec Section 6).
    """
    project_id: str = field(default_factory=lambda: f"proj_{uuid.uuid4().hex[:8]}")
    name: str = ""                           # Human-readable: "E-commerce Website"
    project_type: str = ""                   # "website", "script", "data_pipeline", etc.
    workspace_path: str = ""                 # D:\Projects\EcommerceWebsite
    root_goal_id: str = ""                   # Goal ID that created this project
    created_by_task_id: str = ""             # First task that created this project

    # Technology
    technology: str = ""                     # "javascript", "python", etc.
    framework: str = ""                      # "react", "flask", "nextjs", etc.

    # Files & Structure
    important_files: List[str] = field(default_factory=list)   # src/App.tsx, main.css, etc.
    important_folders: List[str] = field(default_factory=list)  # src/, components/, etc.
    entry_points: List[str] = field(default_factory=list)       # index.html, main.py, etc.

    # Run/Build
    running_commands: List[str] = field(default_factory=list)   # npm run dev, python main.py, etc.

    # State
    current_state: str = "CREATED"           # CREATED, IN_PROGRESS, RUNNABLE, COMPLETED, FAILED
    verification_status: str = "UNVERIFIED"  # UNVERIFIED, VERIFIED_SUCCESS, VERIFIED_FAILURE

    # Decisions & Requirements
    requirements: List[str] = field(default_factory=list)       # Accumulated requirements
    decisions: List[Dict[str, Any]] = field(default_factory=list)   # {key, value, reason, ts}
    negative_constraints: List[str] = field(default_factory=list)   # "CSS alag file me chahiye"

    # Artifacts & Tasks
    artifacts: List[str] = field(default_factory=list)          # All created/modified files
    completed_tasks: List[str] = field(default_factory=list)    # Task IDs completed
    pending_tasks: List[str] = field(default_factory=list)      # Task IDs pending
    known_failures: List[str] = field(default_factory=list)     # Known issues
    verified_results: List[str] = field(default_factory=list)   # What passed verification

    # Application/Environment
    last_opened_application: str = ""        # "vscode", "chrome", etc.

    # Session & user isolation
    session_id: str = ""
    owner_id: str = ""
    last_brief: str = ""
    acceptance_criteria: List[str] = field(default_factory=list)
    file_fingerprints: Dict[str, str] = field(default_factory=dict)

    # Timestamps
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def age_hours(self) -> float:
        return (time.time() - self.created_at) / 3600

    def add_requirement(self, req: str) -> None:
        """Adds a requirement if not already present."""
        if req and req not in self.requirements:
            self.requirements.append(req)
            self.updated_at = time.time()

    def add_decision(self, key: str, value: str, reason: str = "") -> None:
        """Adds or updates a project decision."""
        # Remove old decision with same key
        self.decisions = [d for d in self.decisions if d.get("key") != key]
        self.decisions.append({
            "key": key,
            "value": value,
            "reason": reason,
            "ts": time.time(),
        })
        self.updated_at = time.time()

    def add_artifact(self, filepath: str) -> None:
        """Adds a file to artifacts if not already tracked."""
        if filepath and filepath not in self.artifacts:
            self.artifacts.append(filepath)
            self.updated_at = time.time()

    def add_file(self, filepath: str) -> None:
        """Adds a file to important_files if not already tracked."""
        if filepath and filepath not in self.important_files:
            self.important_files.append(filepath)
            self.updated_at = time.time()

    def get_decision(self, key: str) -> Optional[str]:
        """Returns the value of a decision by key."""
        for d in self.decisions:
            if d.get("key") == key:
                return d.get("value")
        return None


# ═══════════════════════════════════════════════════════════════════
# 2. Project Memory Store (SQLite, nova_memory.db)
# ═══════════════════════════════════════════════════════════════════

class ProjectMemoryStore:
    """
    SQLite-backed persistent store for ProjectRecords.
    Uses existing nova_memory.db (same as EpisodicTaskStore).
    Table: nova_projects
    """

    _RETENTION_DAYS = 90  # Keep projects for 90 days

    def __init__(self, db_path: Optional[str] = None):
        use_default = db_path is None
        if db_path is None:
            db_path = str(_DEFAULT_DB)
        self._db_path = os.path.abspath(db_path)
        self._lock = threading.Lock()
        self._init_table()
        if use_default:
            from modules.memory import migrate_memory_table
            migrate_memory_table(self._db_path, _MODULE_DIR.parents[1] / "nova_memory.db", "nova_projects")
        logger.info("[PROJECT_MEMORY] ProjectMemoryStore initialized at %s", self._db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self):
        """Creates the nova_projects table if it doesn't exist."""
        with self._lock:
            try:
                conn = self._connect()
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS nova_projects (
                        project_id          TEXT PRIMARY KEY,
                        name                TEXT NOT NULL,
                        project_type        TEXT DEFAULT '',
                        workspace_path      TEXT DEFAULT '',
                        root_goal_id        TEXT DEFAULT '',
                        created_by_task_id  TEXT DEFAULT '',
                        technology          TEXT DEFAULT '',
                        framework           TEXT DEFAULT '',
                        important_files     TEXT DEFAULT '[]',
                        important_folders   TEXT DEFAULT '[]',
                        entry_points        TEXT DEFAULT '[]',
                        running_commands    TEXT DEFAULT '[]',
                        current_state       TEXT DEFAULT 'CREATED',
                        verification_status TEXT DEFAULT 'UNVERIFIED',
                        requirements        TEXT DEFAULT '[]',
                        decisions           TEXT DEFAULT '[]',
                        negative_constraints TEXT DEFAULT '[]',
                        artifacts           TEXT DEFAULT '[]',
                        completed_tasks     TEXT DEFAULT '[]',
                        pending_tasks       TEXT DEFAULT '[]',
                        known_failures      TEXT DEFAULT '[]',
                        verified_results    TEXT DEFAULT '[]',
                        last_opened_application TEXT DEFAULT '',
                        session_id          TEXT DEFAULT '',
                        owner_id            TEXT DEFAULT '',
                        last_brief          TEXT DEFAULT '',
                        acceptance_criteria TEXT DEFAULT '[]',
                        file_fingerprints   TEXT DEFAULT '{}',
                        created_at          REAL NOT NULL,
                        updated_at          REAL NOT NULL
                    )
                """)
                existing_cols = {
                    row[1] for row in conn.execute("PRAGMA table_info(nova_projects)").fetchall()
                }
                for col, ddl in (
                    ("owner_id", "TEXT DEFAULT ''"),
                    ("last_brief", "TEXT DEFAULT ''"),
                    ("acceptance_criteria", "TEXT DEFAULT '[]'"),
                    ("file_fingerprints", "TEXT DEFAULT '{}'"),
                ):
                    if col not in existing_cols:
                        conn.execute(f"ALTER TABLE nova_projects ADD COLUMN {col} {ddl}")
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_projects_name
                    ON nova_projects(name)
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_projects_workspace
                    ON nova_projects(workspace_path)
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_projects_updated
                    ON nova_projects(updated_at DESC)
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_projects_session
                    ON nova_projects(session_id)
                """)
                conn.execute("""CREATE TABLE IF NOT EXISTS session_projects (
                    session_id TEXT PRIMARY KEY, project_id TEXT NOT NULL)""")
                conn.commit()
                conn.close()
            except Exception as e:
                logger.warning("[PROJECT_MEMORY] Table init error: %s", e)

    def save(self, project: ProjectRecord, active_session: Optional[str] = None) -> bool:
        """Saves or updates a project record."""
        with self._lock:
            try:
                conn = self._connect()
                conn.execute("""
                    INSERT INTO nova_projects (
                        project_id, name, project_type, workspace_path,
                        root_goal_id, created_by_task_id,
                        technology, framework,
                        important_files, important_folders, entry_points,
                        running_commands, current_state, verification_status,
                        requirements, decisions, negative_constraints,
                        artifacts, completed_tasks, pending_tasks,
                        known_failures, verified_results,
                        last_opened_application, session_id,
                        owner_id, last_brief, acceptance_criteria, file_fingerprints,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(project_id) DO UPDATE SET
                        name = excluded.name,
                        project_type = excluded.project_type,
                        workspace_path = excluded.workspace_path,
                        root_goal_id = excluded.root_goal_id,
                        technology = excluded.technology,
                        framework = excluded.framework,
                        important_files = excluded.important_files,
                        important_folders = excluded.important_folders,
                        entry_points = excluded.entry_points,
                        running_commands = excluded.running_commands,
                        current_state = excluded.current_state,
                        verification_status = excluded.verification_status,
                        requirements = excluded.requirements,
                        decisions = excluded.decisions,
                        negative_constraints = excluded.negative_constraints,
                        artifacts = excluded.artifacts,
                        completed_tasks = excluded.completed_tasks,
                        pending_tasks = excluded.pending_tasks,
                        known_failures = excluded.known_failures,
                        verified_results = excluded.verified_results,
                        last_opened_application = excluded.last_opened_application,
                        session_id = excluded.session_id,
                        owner_id = CASE WHEN excluded.owner_id != '' THEN excluded.owner_id ELSE nova_projects.owner_id END,
                        last_brief = CASE WHEN excluded.last_brief != '' THEN excluded.last_brief ELSE nova_projects.last_brief END,
                        acceptance_criteria = CASE WHEN excluded.acceptance_criteria != '[]' THEN excluded.acceptance_criteria ELSE nova_projects.acceptance_criteria END,
                        file_fingerprints = CASE WHEN excluded.file_fingerprints != '{}' THEN excluded.file_fingerprints ELSE nova_projects.file_fingerprints END,
                        updated_at = excluded.updated_at
                """, (
                    project.project_id, project.name, project.project_type,
                    project.workspace_path, project.root_goal_id, project.created_by_task_id,
                    project.technology, project.framework,
                    json.dumps(project.important_files),
                    json.dumps(project.important_folders),
                    json.dumps(project.entry_points),
                    json.dumps(project.running_commands),
                    project.current_state, project.verification_status,
                    json.dumps(project.requirements),
                    json.dumps(project.decisions),
                    json.dumps(project.negative_constraints),
                    json.dumps(project.artifacts),
                    json.dumps(project.completed_tasks),
                    json.dumps(project.pending_tasks),
                    json.dumps(project.known_failures),
                    json.dumps(project.verified_results),
                    project.last_opened_application, project.session_id,
                    project.owner_id or os.environ.get("NOVA_USER_ID", ""),
                    project.last_brief,
                    json.dumps(project.acceptance_criteria),
                    json.dumps(project.file_fingerprints),
                    project.created_at, project.updated_at,
                ))
                selected_session = project.session_id if active_session is None else active_session
                if selected_session:
                    conn.execute("INSERT OR REPLACE INTO session_projects VALUES (?,?)",
                                 (selected_session, project.project_id))
                conn.commit()
                conn.close()
                logger.info("[PROJECT_MEMORY] Saved project '%s' (id=%s)", project.name, project.project_id)
                return True
            except Exception as e:
                logger.error("[PROJECT_MEMORY] Save error: %s", e, exc_info=True)
                return False

    def find_by_name(self, name: str, limit: int = 3) -> List[ProjectRecord]:
        """Finds projects by name (fuzzy match)."""
        with self._lock:
            try:
                conn = self._connect()
                rows = conn.execute(
                    "SELECT * FROM nova_projects WHERE name LIKE ? ORDER BY updated_at DESC LIMIT ?",
                    (f"%{name}%", limit),
                ).fetchall()
                conn.close()
                return [self._row_to_project(row) for row in rows]
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] find_by_name error: %s", e)
                return []

    def find_by_workspace(self, workspace_path: str) -> Optional[ProjectRecord]:
        """Finds a project by its workspace path."""
        with self._lock:
            try:
                conn = self._connect()
                row = conn.execute(
                    "SELECT * FROM nova_projects WHERE workspace_path = ? ORDER BY updated_at DESC LIMIT 1",
                    (workspace_path,),
                ).fetchone()
                conn.close()
                return self._row_to_project(row) if row else None
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] find_by_workspace error: %s", e)
                return None

    def find_by_goal(self, goal_id: str) -> Optional[ProjectRecord]:
        """Finds a project by its root goal ID."""
        with self._lock:
            try:
                conn = self._connect()
                row = conn.execute(
                    "SELECT * FROM nova_projects WHERE root_goal_id = ? LIMIT 1",
                    (goal_id,),
                ).fetchone()
                conn.close()
                return self._row_to_project(row) if row else None
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] find_by_goal error: %s", e)
                return None

    def get_recent(self, limit: int = 5, owner_id: Optional[str] = None) -> List[ProjectRecord]:
        """Returns most recently updated projects scoped by owner_id when set."""
        active_owner = os.environ.get("NOVA_USER_ID", "") if owner_id is None else owner_id
        with self._lock:
            try:
                conn = self._connect()
                if active_owner:
                    rows = conn.execute(
                        "SELECT * FROM nova_projects WHERE (owner_id = '' OR owner_id = ?) ORDER BY updated_at DESC LIMIT ?",
                        (active_owner, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM nova_projects ORDER BY updated_at DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                conn.close()
                return [self._row_to_project(row) for row in rows]
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] get_recent error: %s", e)
                return []

    def get_by_id(self, project_id: str) -> Optional[ProjectRecord]:
        """Returns a project by its ID."""
        with self._lock:
            try:
                conn = self._connect()
                row = conn.execute(
                    "SELECT * FROM nova_projects WHERE project_id = ?",
                    (project_id,),
                ).fetchone()
                conn.close()
                return self._row_to_project(row) if row else None
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] get_by_id error: %s", e)
                return None

    def get_active_for_session(self, session_id: str) -> Optional[ProjectRecord]:
        """Returns the most recently updated project for a session."""
        with self._lock:
            try:
                conn = self._connect()
                row = conn.execute(
                    """SELECT p.* FROM nova_projects p LEFT JOIN session_projects s
                       ON s.project_id=p.project_id AND s.session_id=?
                       WHERE (p.session_id=? OR s.project_id IS NOT NULL)
                       AND p.current_state NOT IN ('ARCHIVED', 'DELETED')
                       ORDER BY (s.project_id IS NOT NULL) DESC, p.updated_at DESC LIMIT 1""",
                    (session_id, session_id),
                ).fetchone()
                conn.close()
                return self._row_to_project(row) if row else None
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] get_active_for_session error: %s", e)
                return None

    def remember_selection(self, session_id: str, project_id: str) -> None:
        from contextlib import closing
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("""INSERT OR REPLACE INTO session_projects(session_id,project_id)
                            SELECT ?, project_id FROM nova_projects WHERE project_id=?""", (session_id, project_id))

    def find_by_artifact(self, filepath: str) -> Optional[ProjectRecord]:
        """Finds the project that contains a specific file artifact."""
        with self._lock:
            try:
                conn = self._connect()
                # Search in artifacts JSON array
                rows = conn.execute(
                    "SELECT * FROM nova_projects WHERE artifacts LIKE ? OR important_files LIKE ? ORDER BY updated_at DESC LIMIT 1",
                    (f"%{filepath}%", f"%{filepath}%"),
                ).fetchall()
                conn.close()
                if rows:
                    return self._row_to_project(rows[0])
                return None
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] find_by_artifact error: %s", e)
                return None

    def search(self, query: str, limit: int = 5) -> List[ProjectRecord]:
        """Full-text search across project name, type, technology, workspace."""
        with self._lock:
            try:
                conn = self._connect()
                q = f"%{query}%"
                rows = conn.execute(
                    """SELECT * FROM nova_projects 
                       WHERE name LIKE ? OR project_type LIKE ? OR technology LIKE ? 
                             OR framework LIKE ? OR workspace_path LIKE ?
                       ORDER BY updated_at DESC LIMIT ?""",
                    (q, q, q, q, q, limit),
                ).fetchall()
                conn.close()
                return [self._row_to_project(row) for row in rows]
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] search error: %s", e)
                return []

    def purge_old(self) -> int:
        """Removes projects older than retention period."""
        cutoff = time.time() - (self._RETENTION_DAYS * 86400)
        with self._lock:
            try:
                conn = self._connect()
                cur = conn.execute(
                    "DELETE FROM nova_projects WHERE updated_at < ? AND current_state IN ('COMPLETED', 'FAILED', 'ARCHIVED')",
                    (cutoff,),
                )
                count = cur.rowcount
                conn.commit()
                conn.close()
                if count > 0:
                    logger.info("[PROJECT_MEMORY] Purged %d old projects", count)
                return count
            except Exception as e:
                logger.debug("[PROJECT_MEMORY] purge error: %s", e)
                return 0

    @staticmethod
    def _row_to_project(row: sqlite3.Row) -> ProjectRecord:
        """Converts a SQLite row to a ProjectRecord."""
        def _loads(s, default):
            if not s:
                return default
            try:
                return json.loads(s)
            except Exception:
                return default

        return ProjectRecord(
            project_id=row["project_id"],
            name=row["name"],
            project_type=row["project_type"] or "",
            workspace_path=row["workspace_path"] or "",
            root_goal_id=row["root_goal_id"] or "",
            created_by_task_id=row["created_by_task_id"] or "",
            technology=row["technology"] or "",
            framework=row["framework"] or "",
            important_files=_loads(row["important_files"], []),
            important_folders=_loads(row["important_folders"], []),
            entry_points=_loads(row["entry_points"], []),
            running_commands=_loads(row["running_commands"], []),
            current_state=row["current_state"] or "CREATED",
            verification_status=row["verification_status"] or "UNVERIFIED",
            requirements=_loads(row["requirements"], []),
            decisions=_loads(row["decisions"], []),
            negative_constraints=_loads(row["negative_constraints"], []),
            artifacts=_loads(row["artifacts"], []),
            completed_tasks=_loads(row["completed_tasks"], []),
            pending_tasks=_loads(row["pending_tasks"], []),
            known_failures=_loads(row["known_failures"], []),
            verified_results=_loads(row["verified_results"], []),
            last_opened_application=row["last_opened_application"] or "",
            session_id=row["session_id"] or "",
            owner_id=row["owner_id"] if "owner_id" in row.keys() and row["owner_id"] else "",
            last_brief=row["last_brief"] if "last_brief" in row.keys() and row["last_brief"] else "",
            acceptance_criteria=_loads(row["acceptance_criteria"], []) if "acceptance_criteria" in row.keys() else [],
            file_fingerprints=_loads(row["file_fingerprints"], {}) if "file_fingerprints" in row.keys() else {},
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


# ═══════════════════════════════════════════════════════════════════
# 3. Memory Writeback Pipeline
# ═══════════════════════════════════════════════════════════════════

def writeback_task_memory(
    goal_text: str,
    goal_id: str,
    session_id: str,
    certificate: Optional[Dict[str, Any]] = None,
    graph: Optional[Any] = None,
    goal_obj: Optional[Any] = None,
) -> Optional[str]:
    """
    Called after verified task completion by MasterPlanner.
    Writes structured memory to:
      1. ProjectMemoryStore (nova_projects table)
      2. EntityGraph (project/file/task entities + relations)
      3. WorkingMemory (current project context)

    Returns project_id if a project was created/updated, None otherwise.
    """
    try:
        store = get_project_memory_store()
    except Exception as e:
        logger.debug("[MEMORY_WRITEBACK] ProjectMemoryStore init: %s", e)
        return None

    # Extract data from certificate and graph
    cert = certificate or {}
    final_state = cert.get("final_state", {}).get("context", {}) if isinstance(cert.get("final_state"), dict) else {}
    is_success = cert.get("is_success", False) or cert.get("final_verification_status", "") == "VERIFIED_SUCCESS"

    project_path = final_state.get("project_path", "") or final_state.get("current_folder", "")
    project_files = []
    for key in ("files_created", "files_modified"):
        paths = final_state.get(key, [])
        if isinstance(paths, str):
            paths = [paths]
        if isinstance(paths, list):
            project_files.extend(path for path in paths if isinstance(path, str) and path)
    project_files = list(dict.fromkeys(project_files))
    language = final_state.get("language", "") or final_state.get("project_language", "")
    framework = final_state.get("framework", "")

    # Determine project name from goal
    goal_lower = goal_text.lower()
    project_name = _extract_project_name(goal_text)

    # Determine project type
    project_type = _detect_project_type(goal_text)

    # Only create/update project memory for substantial tasks with workspace
    if not project_path and not project_files:
        logger.debug("[MEMORY_WRITEBACK] No project path or files — skipping project memory")
        return None

    # Check if project already exists
    existing = None
    if project_path:
        existing = store.find_by_workspace(project_path)
    if not existing and goal_id:
        existing = store.find_by_goal(goal_id)

    if existing:
        # Update existing project
        project = existing
        project.updated_at = time.time()
        if is_success:
            project.current_state = "RUNNABLE"
            project.verification_status = cert.get("final_verification_status", "UNVERIFIED")
        for f in project_files:
            project.add_artifact(f)
            project.add_file(f)
        if language and not project.technology:
            project.technology = language
        if framework and not project.framework:
            project.framework = framework
        project.add_requirement(goal_text)
        if is_success and goal_id not in project.completed_tasks:
            project.completed_tasks.append(goal_id)
        if is_success and goal_id in project.pending_tasks:
            project.pending_tasks.remove(goal_id)
        elif not is_success and goal_id not in project.pending_tasks:
            project.pending_tasks.append(goal_id)
        if cert.get("failed_subtasks"):
            project.known_failures.extend(cert["failed_subtasks"])
        if is_success:
            project.verified_results.append(f"Goal '{goal_text[:50]}' verified at {time.time()}")
    else:
        # Create new project
        project = ProjectRecord(
            name=project_name,
            project_type=project_type,
            workspace_path=project_path,
            root_goal_id=goal_id,
            created_by_task_id=goal_id,
            technology=language,
            framework=framework,
            important_files=project_files,
            artifacts=list(project_files),
            current_state="RUNNABLE" if is_success else "IN_PROGRESS",
            verification_status=cert.get("final_verification_status", "UNVERIFIED"),
            completed_tasks=[goal_id] if is_success else [],
            pending_tasks=[] if is_success else [goal_id],
            known_failures=cert.get("failed_subtasks", []) or [],
            session_id=session_id,
            requirements=[goal_text],
        )

    # Extract decisions from goal_obj if available
    if goal_obj:
        domain_class = getattr(goal_obj, "domain_class", []) or []
        if domain_class and not project.project_type:
            project.project_type = domain_class[0].lower()

    # Determine entry points
    if not project.entry_points and project.important_files:
        for f in project.important_files:
            fname = os.path.basename(f).lower()
            if fname in ("index.html", "index.tsx", "index.jsx", "main.py", "app.py", "main.js", "app.tsx", "app.jsx"):
                if f not in project.entry_points:
                    project.entry_points.append(f)

    # Save to persistent store
    store.save(project, active_session=session_id)

    # Register in EntityGraph
    _register_project_entities(project, goal_id, project_files)

    # Update WorkingMemory
    _update_working_memory_project(project, session_id)

    logger.info(
        "[MEMORY_WRITEBACK] Project '%s' saved (id=%s, files=%d, state=%s)",
        project.name, project.project_id, len(project.artifacts), project.current_state,
    )
    return project.project_id


def _extract_project_name(goal_text: str) -> str:
    """Extracts a human-readable project name from goal text."""
    from modules.nova_goal_planner import explicit_project_name
    explicit = explicit_project_name(goal_text)
    if explicit:
        return explicit
    # Common patterns: "X banao", "build X", "create X"
    import re
    t = goal_text.strip()

    # Hindi/Hinglish: "E-commerce website banao" → "E-commerce website"
    m = re.match(r'^(.+?)\s+(?:banao|bana\s+do|create\s+karo|bana)', t, re.IGNORECASE)
    if m:
        return m.group(1).strip().title()

    # English: "Build an e-commerce website" → "E-commerce website"
    m = re.match(r'^(?:build|create|make|develop|setup|start)\s+(?:a|an|the)?\s*(.+)', t, re.IGNORECASE)
    if m:
        return m.group(1).strip().title()

    # Fallback: first 5 words
    words = t.split()[:5]
    return " ".join(words).title()


def _detect_project_type(goal_text: str) -> str:
    """Detects project type from goal text."""
    t = goal_text.lower()
    if any(k in t for k in ("website", "web app", "webapp", "frontend", "landing page")):
        return "website"
    if any(k in t for k in ("api", "backend", "server", "flask", "fastapi", "express")):
        return "backend"
    if any(k in t for k in ("app", "application", "desktop")):
        return "application"
    if any(k in t for k in ("script", "automation", "scraper", "bot")):
        return "script"
    if any(k in t for k in ("data", "analysis", "excel", "csv", "dashboard")):
        return "data"
    if any(k in t for k in ("report", "document", "pdf", "presentation")):
        return "document"
    return "project"


def _register_project_entities(project: ProjectRecord, goal_id: str, files_created: List[str]) -> None:
    """Registers project, file, and task entities in EntityGraph with relationships."""
    try:
        from modules.nova_entity_graph import get_entity_graph, EntityType, RelationType
        eg = get_entity_graph()

        # Register PROJECT entity
        proj_node = eg.add_entity(
            entity_id=project.project_id,
            entity_type=EntityType.PROJECT,
            name=project.name,
            attributes={
                "workspace_path": project.workspace_path,
                "technology": project.technology,
                "framework": project.framework,
                "project_type": project.project_type,
                "current_state": project.current_state,
            },
        )

        # Register WORKSPACE entity and link
        if project.workspace_path:
            ws_node = eg.add_entity(
                entity_type=EntityType.WORKSPACE,
                name=project.workspace_path,
                attributes={"path": project.workspace_path},
            )
            eg.add_relation(proj_node.entity_id, RelationType.CONTAINS, ws_node.entity_id)

        # Register FILE entities and CONTAINS relations
        for filepath in files_created:
            file_node = eg.add_entity(
                entity_type=EntityType.FILE,
                name=os.path.basename(filepath),
                attributes={"path": filepath, "project_id": project.project_id},
            )
            eg.add_relation(proj_node.entity_id, RelationType.CONTAINS, file_node.entity_id)

        # Register GOAL → TARGETS → PROJECT relation
        if goal_id:
            goal_node = eg.add_entity(
                entity_id=goal_id,
                entity_type=EntityType.GOAL,
                name=project.name,
                attributes={"project_id": project.project_id},
            )
            eg.add_relation(goal_node.entity_id, RelationType.TARGETS, proj_node.entity_id)

        logger.debug("[MEMORY_WRITEBACK] Registered %d entities in EntityGraph for project '%s'",
                     len(files_created) + 2, project.name)
    except Exception as e:
        logger.debug("[MEMORY_WRITEBACK] EntityGraph registration note: %s", e)


def _update_working_memory_project(project: ProjectRecord, session_id: str) -> None:
    """Updates WorkingMemory and ActiveContext with current project context."""
    try:
        from modules.memory import get_memory_manager
        mm = get_memory_manager()
        mm.update_working_context({
            "current_goal": project.requirements[-1] if project.requirements else "",
            "current_folder": project.workspace_path,
            "current_workspace": project.workspace_path,
            "current_file": project.important_files[-1] if project.important_files else "",
            "current_project": project.name,
            "current_project_path": project.workspace_path,
        })
    except Exception as e:
        logger.debug("[MEMORY_WRITEBACK] WorkingMemory update note: %s", e)

    try:
        from modules.nova_context_engine import get_target_memory
        tm = get_target_memory()
        actx = tm.get_active_context(session_id)
        actx.current_project = project.name
        actx.current_project_path = project.workspace_path
        actx.current_folder = project.workspace_path
        if project.important_files:
            actx.current_file = project.important_files[-1]
        if project.requirements:
            actx.requirements = list(project.requirements)
        if project.decisions:
            for d in project.decisions:
                actx.recent_decisions.append(d)
        actx.recent_artifacts = list(project.artifacts[-10:])
        actx.updated_at = time.time()
        tm.update_context(session_id=session_id)
    except Exception as e:
        logger.debug("[MEMORY_WRITEBACK] ActiveContext update note: %s", e)


# ═══════════════════════════════════════════════════════════════════
# 4. Singleton Access
# ═══════════════════════════════════════════════════════════════════

_project_memory_store: Optional[ProjectMemoryStore] = None
_pm_lock = threading.Lock()


def get_project_memory_store() -> ProjectMemoryStore:
    """Returns the canonical ProjectMemoryStore singleton. Thread-safe."""
    global _project_memory_store
    if _project_memory_store is None:
        with _pm_lock:
            if _project_memory_store is None:
                _project_memory_store = ProjectMemoryStore()
    return _project_memory_store
