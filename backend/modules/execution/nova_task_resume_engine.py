"""
NOVA Task Resume Engine
═══════════════════════════════════════════════════════════════════
Detects "continue previous task" intent and retrieves episodic
task context to allow seamless resumption of previous work.

Examples handled:
  "Calculator wala continue karo" → find calculator task → resume
  "Python project continue karo"  → find python project → resume
  "Woh wala kaam continue karo"   → find most recent task → resume
  "Kal wala project open karo"    → find yesterday's task → resume

Architecture:
  TaskResumeEngine
    ├── detect_resume_intent(message) → bool
    ├── find_task_to_resume(message, session_ctx) → Optional[TaskEpisode]
    └── build_resume_context(episode) → Dict

  EpisodicTaskStore (SQLite-backed, inside nova_memory.db)
    ├── save_episode(...)
    ├── find_by_entity(name)
    ├── find_by_hint(hint)
    └── get_recent(limit)
"""

from __future__ import annotations

import re
import os
import json
import time
import sqlite3
import logging
import threading
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nova.task_resume")


# ═══════════════════════════════════════════════════════════════════
# TASK EPISODE MODEL
# ═══════════════════════════════════════════════════════════════════

@dataclass
class TaskEpisode:
    """
    Persistent record of a completed or paused task.
    Stores everything needed to resume work without starting from scratch.
    """
    episode_id: str
    goal: str                          # Original user goal text
    normalized_goal: str               # Cleaned/normalized goal
    status: str                        # COMPLETED | PARTIAL | FAILED | PAUSED
    task_name: str                     # Human-readable: "Python Calculator"
    domain: str                        # CODE | WEB | FILE | SYSTEM | etc.
    project_path: str = ""             # File system path (for code tasks)
    project_language: str = ""         # python, javascript, etc.
    files_created: List[str] = field(default_factory=list)
    files_modified: List[str] = field(default_factory=list)
    agents_used: List[str] = field(default_factory=list)
    actions_summary: List[str] = field(default_factory=list)
    artifacts: List[str] = field(default_factory=list)
    result_summary: str = ""
    known_issues: List[str] = field(default_factory=list)
    unfinished_steps: List[str] = field(default_factory=list)
    verification_status: str = "UNVERIFIED"
    session_id: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    tags: List[str] = field(default_factory=list)   # searchable tags

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_resume_context(self) -> Dict[str, Any]:
        """Returns context dict for injecting into agent prompts."""
        return {
            "task_name": self.task_name,
            "original_goal": self.goal,
            "status": self.status,
            "project_path": self.project_path,
            "project_language": self.project_language,
            "files": self.files_created + self.files_modified,
            "result_summary": self.result_summary,
            "known_issues": self.known_issues,
            "unfinished_steps": self.unfinished_steps,
            "agents_used": self.agents_used,
            "verification_status": self.verification_status,
            "last_updated": self.updated_at,
        }

    @property
    def age_hours(self) -> float:
        return (time.time() - self.created_at) / 3600


# ═══════════════════════════════════════════════════════════════════
# EPISODIC TASK STORE
# SQLite-backed persistence for task episodes
# ═══════════════════════════════════════════════════════════════════

class EpisodicTaskStore:
    """
    SQLite-backed store for TaskEpisodes.
    Uses nova_memory.db (existing DB in backend/).
    Table: nova_task_episodes
    Retention: 30 days by default.
    """

    _RETENTION_DAYS = 30

    def __init__(self, db_path: Optional[str] = None):
        use_default = db_path is None
        module_dir = os.path.dirname(os.path.abspath(__file__))
        if db_path is None:
            # Use same directory as nova_memory.db
            module_dir = os.path.dirname(os.path.abspath(__file__))
            backend_dir = os.environ.get("NOVA_USER_DATA", os.path.join(module_dir, "..", ".."))
            db_path = os.path.join(backend_dir, "nova_memory.db")
        self._db_path = os.path.abspath(db_path)
        self._lock = threading.Lock()
        self._init_table()
        if use_default:
            from modules.memory import migrate_memory_table
            migrate_memory_table(self._db_path, os.path.join(module_dir, "..", "nova_memory.db"), "nova_task_episodes")
        logger.info("[EPISODIC_STORE] Initialized at %s", self._db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self):
        """Create the episodes table if it doesn't exist."""
        with self._lock:
            try:
                conn = self._connect()
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS nova_task_episodes (
                        episode_id          TEXT PRIMARY KEY,
                        task_name           TEXT NOT NULL,
                        goal                TEXT NOT NULL,
                        normalized_goal     TEXT NOT NULL,
                        status              TEXT NOT NULL DEFAULT 'COMPLETED',
                        domain              TEXT NOT NULL DEFAULT 'UNKNOWN',
                        project_path        TEXT DEFAULT '',
                        project_language    TEXT DEFAULT '',
                        files_created       TEXT DEFAULT '[]',
                        files_modified      TEXT DEFAULT '[]',
                        agents_used         TEXT DEFAULT '[]',
                        actions_summary     TEXT DEFAULT '[]',
                        artifacts           TEXT DEFAULT '[]',
                        result_summary      TEXT DEFAULT '',
                        known_issues        TEXT DEFAULT '[]',
                        unfinished_steps    TEXT DEFAULT '[]',
                        verification_status TEXT DEFAULT 'UNVERIFIED',
                        session_id          TEXT DEFAULT '',
                        tags                TEXT DEFAULT '[]',
                        created_at          REAL NOT NULL,
                        updated_at          REAL NOT NULL
                    )
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_episodes_task_name
                    ON nova_task_episodes(task_name)
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_episodes_updated
                    ON nova_task_episodes(updated_at DESC)
                """)
                conn.commit()
                conn.close()
            except Exception as e:
                logger.warning("[EPISODIC_STORE] Table init error: %s", e)

    def save_episode(self, episode: TaskEpisode) -> bool:
        """Save or update a TaskEpisode. Returns True on success."""
        with self._lock:
            try:
                conn = self._connect()
                conn.execute("""
                    INSERT OR REPLACE INTO nova_task_episodes
                    (episode_id, task_name, goal, normalized_goal, status, domain,
                     project_path, project_language, files_created, files_modified,
                     agents_used, actions_summary, artifacts, result_summary,
                     known_issues, unfinished_steps, verification_status,
                     session_id, tags, created_at, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    episode.episode_id,
                    episode.task_name,
                    episode.goal,
                    episode.normalized_goal,
                    episode.status,
                    episode.domain,
                    episode.project_path,
                    episode.project_language,
                    json.dumps(episode.files_created),
                    json.dumps(episode.files_modified),
                    json.dumps(episode.agents_used),
                    json.dumps(episode.actions_summary),
                    json.dumps(episode.artifacts),
                    episode.result_summary,
                    json.dumps(episode.known_issues),
                    json.dumps(episode.unfinished_steps),
                    episode.verification_status,
                    episode.session_id,
                    json.dumps(episode.tags),
                    episode.created_at,
                    episode.updated_at,
                ))
                conn.commit()
                conn.close()
                logger.info("[EPISODIC_STORE] Saved episode: %s (%s)", episode.task_name, episode.status)
                return True
            except Exception as e:
                logger.error("[EPISODIC_STORE] Save error: %s", e)
                return False

    def find_by_entity(self, entity_name: str, limit: int = 3) -> List[TaskEpisode]:
        """Find episodes related to an entity/project name."""
        entity_lower = entity_name.lower().strip()
        with self._lock:
            try:
                conn = self._connect()
                rows = conn.execute("""
                    SELECT * FROM nova_task_episodes
                    WHERE lower(task_name) LIKE ?
                       OR lower(goal) LIKE ?
                       OR lower(normalized_goal) LIKE ?
                       OR lower(project_path) LIKE ?
                       OR lower(tags) LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                """, (
                    f"%{entity_lower}%",
                    f"%{entity_lower}%",
                    f"%{entity_lower}%",
                    f"%{entity_lower}%",
                    f"%{entity_lower}%",
                    limit,
                )).fetchall()
                conn.close()
                return [self._row_to_episode(r) for r in rows]
            except Exception as e:
                logger.error("[EPISODIC_STORE] find_by_entity error: %s", e)
                return []

    def find_by_domain(self, domain: str, limit: int = 5) -> List[TaskEpisode]:
        """Find recent episodes in a given domain (CODE, WEB, etc.)."""
        with self._lock:
            try:
                conn = self._connect()
                rows = conn.execute("""
                    SELECT * FROM nova_task_episodes
                    WHERE domain = ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                """, (domain.upper(), limit)).fetchall()
                conn.close()
                return [self._row_to_episode(r) for r in rows]
            except Exception as e:
                logger.error("[EPISODIC_STORE] find_by_domain error: %s", e)
                return []

    def get_recent(self, limit: int = 10) -> List[TaskEpisode]:
        """Get the most recent task episodes."""
        with self._lock:
            try:
                conn = self._connect()
                rows = conn.execute("""
                    SELECT * FROM nova_task_episodes
                    ORDER BY updated_at DESC
                    LIMIT ?
                """, (limit,)).fetchall()
                conn.close()
                return [self._row_to_episode(r) for r in rows]
            except Exception as e:
                logger.error("[EPISODIC_STORE] get_recent error: %s", e)
                return []

    def get_by_id(self, episode_id: str) -> Optional[TaskEpisode]:
        """Get a specific episode by ID."""
        with self._lock:
            try:
                conn = self._connect()
                row = conn.execute(
                    "SELECT * FROM nova_task_episodes WHERE episode_id = ?",
                    (episode_id,)
                ).fetchone()
                conn.close()
                return self._row_to_episode(row) if row else None
            except Exception as e:
                logger.error("[EPISODIC_STORE] get_by_id error: %s", e)
                return None

    def purge_old_episodes(self) -> int:
        """Delete episodes older than retention period. Returns count deleted."""
        cutoff = time.time() - (self._RETENTION_DAYS * 86400)
        with self._lock:
            try:
                conn = self._connect()
                cur = conn.execute(
                    "DELETE FROM nova_task_episodes WHERE created_at < ?",
                    (cutoff,)
                )
                count = cur.rowcount
                conn.commit()
                conn.close()
                if count:
                    logger.info("[EPISODIC_STORE] Purged %d old episodes", count)
                return count
            except Exception as e:
                logger.error("[EPISODIC_STORE] Purge error: %s", e)
                return 0

    @staticmethod
    def _row_to_episode(row: sqlite3.Row) -> TaskEpisode:
        """Convert a DB row to a TaskEpisode."""
        def _loads(s, default):
            try:
                return json.loads(s) if s else default
            except Exception:
                return default

        return TaskEpisode(
            episode_id=row["episode_id"],
            task_name=row["task_name"],
            goal=row["goal"],
            normalized_goal=row["normalized_goal"],
            status=row["status"],
            domain=row["domain"],
            project_path=row["project_path"] or "",
            project_language=row["project_language"] or "",
            files_created=_loads(row["files_created"], []),
            files_modified=_loads(row["files_modified"], []),
            agents_used=_loads(row["agents_used"], []),
            actions_summary=_loads(row["actions_summary"], []),
            artifacts=_loads(row["artifacts"], []),
            result_summary=row["result_summary"] or "",
            known_issues=_loads(row["known_issues"], []),
            unfinished_steps=_loads(row["unfinished_steps"], []),
            verification_status=row["verification_status"] or "UNVERIFIED",
            session_id=row["session_id"] or "",
            tags=_loads(row["tags"], []),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


# ═══════════════════════════════════════════════════════════════════
# RESUME INTENT DETECTOR
# ═══════════════════════════════════════════════════════════════════

# Resume trigger keywords
_RESUME_PATTERNS = re.compile(
    r'\b(continue|resume|retry|try\s+again|jari\s+rakh|jari\s+rakho|aage\s+badh|aage\s+barhao|'
    r'wahi\s+wala|woh\s+wala|kal\s+wala|pehle\s+wala|purana\s+wala|'
    r'dobara\s+shuru|phir\s+se\s+shuru|phir\s+se\s+try|fir\s+se\s+try|dobara\s+try|wapas\s+karo|back\s+to|'
    r'continue\s+karo|resume\s+karo|retry\s+karo|jari\s+karo|aage\s+karo|'
    r'continue\s+kar|wahi\s+project|usi\s+project|same\s+project|'
    r'finish\s+karo|poora\s+karo|complete\s+karo|baki\s+kaam)\b',
    re.IGNORECASE,
)

# Keywords that suggest which task to resume
_TASK_REFERENCE_PATTERNS = [
    r'\b(calculator|calc|hisaab)\b',
    r'\b(python|py)\b',
    r'\b(javascript|js)\b',
    r'\b(project|app|application|tool|script|program)\b',
    r'\b(web\s*app|website|site)\b',
    r'\b(excel|spreadsheet|csv)\b',
    r'\b(email|whatsapp)\b',
    r'\b(database|db|sql)\b',
]


def detect_resume_intent(message: str) -> bool:
    """Returns True if the message contains a resume/continue intent."""
    return bool(_RESUME_PATTERNS.search(message))


def extract_resume_hint(message: str) -> str:
    """
    Extract what the user wants to resume.
    Returns a search hint string (e.g., "calculator", "python project").
    """
    msg_lower = message.lower()

    # Remove resume verbs to get the task hint
    hint = _RESUME_PATTERNS.sub("", msg_lower).strip()

    # Clean up common filler words
    hint = re.sub(r'\b(karo|kar|do|lo|na|hai|boss|mujhe|maine|mera|meri)\b', '', hint).strip()
    hint = re.sub(r'\s+', ' ', hint).strip()

    if len(hint) < 2:
        # Fallback: scan for task reference patterns
        for pat in _TASK_REFERENCE_PATTERNS:
            m = re.search(pat, msg_lower, re.IGNORECASE)
            if m:
                return m.group(0).strip()

    return hint if hint else ""


# ═══════════════════════════════════════════════════════════════════
# TASK RESUME ENGINE
# ═══════════════════════════════════════════════════════════════════

class TaskResumeEngine:
    """
    Detects "continue previous task" intent and loads the full task
    context for seamless resumption.
    
    Usage:
        engine = get_resume_engine()
        if engine.detect_resume(message):
            episode = engine.find_episode(message, session_ctx)
            if episode:
                ctx = engine.build_context(episode)
                # inject ctx into agent prompt
    """

    def __init__(self):
        self._store = EpisodicTaskStore()
        logger.info("[TASK_RESUME] TaskResumeEngine initialized")

    @property
    def store(self) -> EpisodicTaskStore:
        return self._store

    def detect_resume(self, message: str) -> bool:
        """Check if message contains resume intent."""
        return detect_resume_intent(message)

    def find_episode(
        self,
        message: str,
        session_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[TaskEpisode]:
        """
        Find the most relevant episode to resume given the message.
        
        Strategy:
        1. Extract search hint from message
        2. Search episodic store by hint
        3. If session has a current task ID, prefer that
        4. Fall back to most recent episode if hint is vague
        """
        session_context = session_context or {}

        # If session has explicit task reference
        current_goal_id = session_context.get("last_goal_id")
        if current_goal_id:
            ep = self._store.get_by_id(current_goal_id)
            if ep:
                return ep

        # Extract search hint
        hint = extract_resume_hint(message)
        logger.debug("[TASK_RESUME] Resume hint: %r", hint)

        if hint and len(hint) >= 2:
            episodes = self._store.find_by_entity(hint, limit=3)
            if episodes:
                return episodes[0]  # Most recent match

        # If no hint found, return most recent task
        recent = self._store.get_recent(limit=1)
        if recent:
            logger.debug("[TASK_RESUME] Using most recent episode: %s", recent[0].task_name)
            return recent[0]

        return None

    def build_context(self, episode: TaskEpisode) -> Dict[str, Any]:
        """
        Build a rich context dict for resuming a task.
        Validates that paths still exist on disk before including them.
        """
        ctx = episode.to_resume_context()

        # Validate project path still exists
        if ctx.get("project_path") and not os.path.exists(ctx["project_path"]):
            ctx["project_path_missing"] = True
            logger.warning(
                "[TASK_RESUME] Project path no longer exists: %s",
                ctx["project_path"],
            )

        # Validate files still exist
        valid_files = []
        for f in ctx.get("files", []):
            if f and os.path.exists(f):
                valid_files.append(f)
            else:
                ctx.setdefault("missing_files", []).append(f)
        ctx["files"] = valid_files

        # Add staleness info
        age_hours = episode.age_hours
        ctx["age_hours"] = round(age_hours, 1)
        ctx["is_stale"] = age_hours > 24

        if age_hours > 24:
            logger.info(
                "[TASK_RESUME] Episode is %.1f hours old — flagged as stale",
                age_hours,
            )

        return ctx

    def save_completed_task(
        self,
        goal: str,
        task_name: str,
        status: str,
        domain: str = "UNKNOWN",
        project_path: str = "",
        project_language: str = "",
        files_created: Optional[List[str]] = None,
        files_modified: Optional[List[str]] = None,
        agents_used: Optional[List[str]] = None,
        result_summary: str = "",
        known_issues: Optional[List[str]] = None,
        unfinished_steps: Optional[List[str]] = None,
        verification_status: str = "UNVERIFIED",
        session_id: str = "",
        episode_id: Optional[str] = None,
        tags: Optional[List[str]] = None,
    ) -> Optional[TaskEpisode]:
        """
        Save a completed/partial task episode to the episodic store.
        Called by NovaMasterPlanner at task completion.
        """
        import uuid
        if episode_id is None:
            episode_id = f"ep_{uuid.uuid4().hex[:12]}"

        # Auto-generate tags from goal + language
        auto_tags = []
        if project_language:
            auto_tags.append(project_language.lower())
        for pat in _TASK_REFERENCE_PATTERNS:
            m = re.search(pat, goal, re.IGNORECASE)
            if m:
                auto_tags.append(m.group(0).lower().strip())

        episode = TaskEpisode(
            episode_id=episode_id,
            goal=goal,
            normalized_goal=goal.lower().strip(),
            task_name=task_name,
            status=status,
            domain=domain,
            project_path=project_path,
            project_language=project_language,
            files_created=files_created or [],
            files_modified=files_modified or [],
            agents_used=agents_used or [],
            result_summary=result_summary,
            known_issues=known_issues or [],
            unfinished_steps=unfinished_steps or [],
            verification_status=verification_status,
            session_id=session_id,
            tags=list(set((tags or []) + auto_tags)),
        )

        success = self._store.save_episode(episode)
        return episode if success else None


# ═══════════════════════════════════════════════════════════════════
# SINGLETON ACCESS
# ═══════════════════════════════════════════════════════════════════

_resume_engine: Optional[TaskResumeEngine] = None
_re_lock = threading.Lock()


def get_resume_engine() -> TaskResumeEngine:
    """Returns canonical TaskResumeEngine singleton. Thread-safe."""
    global _resume_engine
    if _resume_engine is None:
        with _re_lock:
            if _resume_engine is None:
                _resume_engine = TaskResumeEngine()
    return _resume_engine


def save_task_episode(
    goal: str,
    task_name: str,
    status: str = "COMPLETED",
    **kwargs,
) -> Optional[TaskEpisode]:
    """Convenience function to save a task episode."""
    return get_resume_engine().save_completed_task(
        goal=goal, task_name=task_name, status=status, **kwargs
    )
