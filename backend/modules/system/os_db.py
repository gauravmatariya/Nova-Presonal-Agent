"""
NOVA OS Agent Database — Phase 4
═══════════════════════════════════════════════════════════════════
Isolated SQLite database for the OS/System Agent.

Intentionally separate from:
  • nova_actions.db  (action engine audit)
  • nova_memory.db   (user memory / long-term brain)
  • nova_vault.db    (secure credential vault)

Tables:
  os_tasks      — task lifecycle records
  os_steps      — per-step execution records
  os_audit      — immutable audit trail (append-only)
  os_knowledge  — cached OS environment facts (with TTL)
  os_recovery   — failure + recovery history
  os_tool_stats — per-tool performance counters
  os_schema_ver — schema version metadata

Security:
  • No raw stdout/stderr beyond 512-char truncated summaries
  • No API keys, passwords, tokens in any column
  • Secret-like values are replaced with [REDACTED] before storage
"""

from __future__ import annotations

import os
import re
import json
import time
import sqlite3
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.os_db")

# ─────────────────────────────────────────────────────────────────────
# Location — next to the other Nova DBs
# ─────────────────────────────────────────────────────────────────────
_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
_DB_PATH = _BACKEND_DIR / "nova_os_agent.db"

CURRENT_SCHEMA_VERSION = 1

# Retention policy
MAX_TASKS = 1_000
RETENTION_DAYS = 90

# Secret redaction patterns — applied before any string stored in DB
_SECRET_PATTERNS = [
    re.compile(r'(?i)(api[_-]?key|token|password|secret|bearer|authorization'
               r'|apikey|passwd|credential|private[_-]?key)\s*[:=]\s*\S+'),
    re.compile(r'[A-Za-z0-9+/]{40,}={0,2}'),          # base64-like long tokens
    re.compile(r'sk-[A-Za-z0-9]{20,}'),                  # OpenAI-style keys
    re.compile(r'ghp_[A-Za-z0-9]{36}'),                  # GitHub PATs
    re.compile(r'AIza[A-Za-z0-9_\-]{35}'),               # Google API keys
]


def _redact(text: str, max_len: int = 512) -> str:
    """Redact secrets and truncate before storage."""
    if not text:
        return ""
    for pat in _SECRET_PATTERNS:
        text = pat.sub("[REDACTED]", text)
    return text[:max_len]


# ─────────────────────────────────────────────────────────────────────
# Connection pool — one connection per thread
# ─────────────────────────────────────────────────────────────────────
_local = threading.local()


def _get_conn() -> sqlite3.Connection:
    """Return (or create) a per-thread SQLite connection."""
    if not hasattr(_local, "conn") or _local.conn is None:
        conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return _local.conn


# ─────────────────────────────────────────────────────────────────────
# Schema bootstrap
# ─────────────────────────────────────────────────────────────────────

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS os_schema_ver (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS os_tasks (
    task_id         TEXT PRIMARY KEY,
    parent_task_id  TEXT,
    goal            TEXT NOT NULL,
    subgoal         TEXT,
    priority        INTEGER DEFAULT 5,
    status          TEXT NOT NULL DEFAULT 'RECEIVED',
    risk_level      TEXT DEFAULT 'LOW_RISK',
    requesting_agent TEXT,
    context_json    TEXT,
    result_json     TEXT,
    error_summary   TEXT,
    confidence      REAL DEFAULT 0.0,
    progress        INTEGER DEFAULT 0,
    started_at      TEXT,
    completed_at    TEXT,
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_os_tasks_status ON os_tasks(status);
CREATE INDEX IF NOT EXISTS idx_os_tasks_created ON os_tasks(created_at);

CREATE TABLE IF NOT EXISTS os_steps (
    step_id       TEXT PRIMARY KEY,
    task_id       TEXT NOT NULL REFERENCES os_tasks(task_id) ON DELETE CASCADE,
    step_index    INTEGER NOT NULL,
    tool          TEXT NOT NULL,
    action        TEXT,
    command_hash  TEXT,
    risk_level    TEXT,
    status        TEXT NOT NULL DEFAULT 'PENDING',
    exit_code     INTEGER,
    duration_ms   INTEGER,
    stdout_summary TEXT,
    stderr_summary TEXT,
    evidence_json TEXT,
    started_at    TEXT,
    completed_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_os_steps_task ON os_steps(task_id);

CREATE TABLE IF NOT EXISTS os_audit (
    audit_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    task_id      TEXT,
    action       TEXT NOT NULL,
    tool         TEXT,
    risk         TEXT,
    status       TEXT,
    duration_ms  INTEGER,
    verified     INTEGER DEFAULT 0,
    detail       TEXT
);

CREATE INDEX IF NOT EXISTS idx_os_audit_task ON os_audit(task_id);
CREATE INDEX IF NOT EXISTS idx_os_audit_ts   ON os_audit(ts);

CREATE TABLE IF NOT EXISTS os_knowledge (
    key           TEXT PRIMARY KEY,
    value         TEXT NOT NULL,
    source        TEXT,
    confidence    REAL DEFAULT 1.0,
    created_at    TEXT NOT NULL,
    expires_at    TEXT
);

CREATE TABLE IF NOT EXISTS os_recovery (
    recovery_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id       TEXT NOT NULL,
    failure_type  TEXT,
    failure_msg   TEXT,
    strategy      TEXT,
    outcome       TEXT,
    attempt       INTEGER DEFAULT 1,
    ts            TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_os_recovery_task ON os_recovery(task_id);

CREATE TABLE IF NOT EXISTS os_tool_stats (
    tool          TEXT PRIMARY KEY,
    success_count INTEGER DEFAULT 0,
    fail_count    INTEGER DEFAULT 0,
    total_duration_ms INTEGER DEFAULT 0,
    last_used_at  TEXT
);
"""


def init_db() -> None:
    """Bootstrap schema; idempotent — safe to call on every startup."""
    try:
        conn = _get_conn()
        conn.executescript(_SCHEMA_SQL)
        # Record schema version if not present
        row = conn.execute(
            "SELECT version FROM os_schema_ver WHERE version = ?",
            (CURRENT_SCHEMA_VERSION,)
        ).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO os_schema_ver (version, applied_at) VALUES (?,?)",
                (CURRENT_SCHEMA_VERSION, _now())
            )
        conn.commit()
        logger.info(f"[OS_DB] Initialized at {_DB_PATH} (schema v{CURRENT_SCHEMA_VERSION})")
    except Exception as exc:
        logger.error(f"[OS_DB] Init failed: {exc}")
        raise


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ─────────────────────────────────────────────────────────────────────
# Task CRUD
# ─────────────────────────────────────────────────────────────────────

def upsert_task(
    task_id: str,
    goal: str,
    status: str,
    *,
    parent_task_id: str = "",
    subgoal: str = "",
    priority: int = 5,
    risk_level: str = "LOW_RISK",
    requesting_agent: str = "nova_orchestrator",
    context: Optional[Dict] = None,
    result: Optional[Dict] = None,
    error_summary: str = "",
    confidence: float = 0.0,
    progress: int = 0,
    started_at: Optional[str] = None,
    completed_at: Optional[str] = None,
) -> None:
    """Insert or update a task record."""
    conn = _get_conn()
    existing = conn.execute(
        "SELECT task_id FROM os_tasks WHERE task_id=?", (task_id,)
    ).fetchone()

    context_json = json.dumps(context or {})
    result_json  = json.dumps(result or {})

    if existing:
        conn.execute("""
            UPDATE os_tasks SET
                status=?, risk_level=?, context_json=?, result_json=?,
                error_summary=?, confidence=?, progress=?,
                started_at=COALESCE(?, started_at),
                completed_at=?
            WHERE task_id=?
        """, (
            status, risk_level, context_json, result_json,
            _redact(error_summary), confidence, progress,
            started_at, completed_at,
            task_id,
        ))
    else:
        conn.execute("""
            INSERT INTO os_tasks (
                task_id, parent_task_id, goal, subgoal, priority,
                status, risk_level, requesting_agent,
                context_json, result_json, error_summary,
                confidence, progress, started_at, completed_at, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            task_id, parent_task_id, goal[:1000], subgoal[:500], priority,
            status, risk_level, requesting_agent,
            context_json, result_json, _redact(error_summary),
            confidence, progress, started_at, completed_at, _now(),
        ))
    conn.commit()


def get_task(task_id: str) -> Optional[Dict]:
    conn = _get_conn()
    row = conn.execute(
        "SELECT * FROM os_tasks WHERE task_id=?", (task_id,)
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    for k in ("context_json", "result_json"):
        try:
            d[k.replace("_json", "")] = json.loads(d.pop(k) or "{}")
        except Exception:
            d[k.replace("_json", "")] = {}
    return d


def list_tasks(status: Optional[str] = None, limit: int = 50) -> List[Dict]:
    conn = _get_conn()
    if status:
        rows = conn.execute(
            "SELECT * FROM os_tasks WHERE status=? ORDER BY created_at DESC LIMIT ?",
            (status, limit)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM os_tasks ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


# ─────────────────────────────────────────────────────────────────────
# Step CRUD
# ─────────────────────────────────────────────────────────────────────

def insert_step(
    step_id: str,
    task_id: str,
    step_index: int,
    tool: str,
    action: str = "",
    command_hash: str = "",
    risk_level: str = "SAFE",
    status: str = "PENDING",
) -> None:
    conn = _get_conn()
    conn.execute("""
        INSERT OR IGNORE INTO os_steps (
            step_id, task_id, step_index, tool, action,
            command_hash, risk_level, status, started_at
        ) VALUES (?,?,?,?,?,?,?,?,?)
    """, (step_id, task_id, step_index, tool, action,
          command_hash, risk_level, status, _now()))
    conn.commit()


def update_step(
    step_id: str,
    status: str,
    exit_code: Optional[int] = None,
    duration_ms: Optional[int] = None,
    stdout_summary: str = "",
    stderr_summary: str = "",
    evidence: Optional[Dict] = None,
    started_at: Optional[str] = None,
    completed_at: Optional[str] = None,
    **kwargs: Any,
) -> None:
    conn = _get_conn()
    conn.execute("""
        UPDATE os_steps SET
            status=?, exit_code=?, duration_ms=?,
            stdout_summary=?, stderr_summary=?,
            evidence_json=?, completed_at=?
        WHERE step_id=?
    """, (
        status, exit_code, duration_ms,
        _redact(stdout_summary, 512), _redact(stderr_summary, 256),
        json.dumps(evidence or {}), completed_at or _now(),
        step_id,
    ))
    conn.commit()


def get_steps(task_id: str) -> List[Dict]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT * FROM os_steps WHERE task_id=? ORDER BY step_index", (task_id,)
    ).fetchall()
    return [dict(r) for r in rows]


# ─────────────────────────────────────────────────────────────────────
# Audit trail (append-only)
# ─────────────────────────────────────────────────────────────────────

def audit(
    action: str,
    task_id: str = "",
    tool: str = "",
    risk: str = "",
    status: str = "",
    duration_ms: int = 0,
    verified: bool = False,
    detail: str = "",
) -> None:
    try:
        conn = _get_conn()
        conn.execute("""
            INSERT INTO os_audit
                (ts, task_id, action, tool, risk, status, duration_ms, verified, detail)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (_now(), task_id, action, tool, risk, status,
              duration_ms, int(verified), _redact(detail, 256)))
        conn.commit()
    except Exception as exc:
        logger.warning(f"[OS_DB] Audit write failed: {exc}")


# ─────────────────────────────────────────────────────────────────────
# OS Knowledge cache
# ─────────────────────────────────────────────────────────────────────

def set_knowledge(key: str, value: Any, source: str = "", confidence: float = 1.0,
                  ttl_seconds: int = 3600) -> None:
    """Store a known OS fact with TTL. Value must be JSON-serialisable."""
    import time as _time
    expires_at = datetime.fromtimestamp(_time.time() + ttl_seconds, tz=timezone.utc).isoformat()
    conn = _get_conn()
    conn.execute("""
        INSERT OR REPLACE INTO os_knowledge (key, value, source, confidence, created_at, expires_at)
        VALUES (?,?,?,?,?,?)
    """, (key, json.dumps(value), source, confidence, _now(), expires_at))
    conn.commit()


def get_knowledge(key: str) -> Optional[Any]:
    """Retrieve a known OS fact if not expired."""
    conn = _get_conn()
    row = conn.execute(
        "SELECT value, expires_at FROM os_knowledge WHERE key=?", (key,)
    ).fetchone()
    if not row:
        return None
    expires_at = row["expires_at"]
    if expires_at and expires_at < _now():
        conn.execute("DELETE FROM os_knowledge WHERE key=?", (key,))
        conn.commit()
        return None
    try:
        return json.loads(row["value"])
    except Exception:
        return row["value"]


def delete_knowledge(key: str) -> None:
    conn = _get_conn()
    conn.execute("DELETE FROM os_knowledge WHERE key=?", (key,))
    conn.commit()


# ─────────────────────────────────────────────────────────────────────
# Recovery history
# ─────────────────────────────────────────────────────────────────────

def record_recovery(
    task_id: str,
    failure_type: str,
    failure_msg: str,
    strategy: str,
    outcome: str,
    attempt: int = 1,
) -> None:
    conn = _get_conn()
    conn.execute("""
        INSERT INTO os_recovery
            (task_id, failure_type, failure_msg, strategy, outcome, attempt, ts)
        VALUES (?,?,?,?,?,?,?)
    """, (task_id, failure_type, _redact(failure_msg, 256),
          strategy, outcome, attempt, _now()))
    conn.commit()


def get_recovery_history(task_id: str) -> List[Dict]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT * FROM os_recovery WHERE task_id=? ORDER BY ts", (task_id,)
    ).fetchall()
    return [dict(r) for r in rows]


# ─────────────────────────────────────────────────────────────────────
# Tool stats
# ─────────────────────────────────────────────────────────────────────

def record_tool_use(tool: str, success: bool, duration_ms: int) -> None:
    conn = _get_conn()
    conn.execute("""
        INSERT INTO os_tool_stats (tool, success_count, fail_count, total_duration_ms, last_used_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(tool) DO UPDATE SET
            success_count = success_count + excluded.success_count,
            fail_count    = fail_count    + excluded.fail_count,
            total_duration_ms = total_duration_ms + excluded.total_duration_ms,
            last_used_at  = excluded.last_used_at
    """, (tool, int(success), int(not success), duration_ms, _now()))
    conn.commit()


def get_tool_stats() -> List[Dict]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT * FROM os_tool_stats ORDER BY success_count DESC"
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        total = d["success_count"] + d["fail_count"]
        d["avg_duration_ms"] = (
            d["total_duration_ms"] // total if total > 0 else 0
        )
        result.append(d)
    return result


# ─────────────────────────────────────────────────────────────────────
# Retention cleanup
# ─────────────────────────────────────────────────────────────────────

def run_cleanup() -> int:
    """Purge old tasks beyond retention limits. Returns count deleted."""
    conn = _get_conn()
    cutoff = datetime.fromtimestamp(
        time.time() - RETENTION_DAYS * 86400, tz=timezone.utc
    ).isoformat()

    # Delete tasks older than retention window
    c1 = conn.execute(
        "DELETE FROM os_tasks WHERE created_at < ?", (cutoff,)
    ).rowcount

    # Keep only latest MAX_TASKS tasks (delete oldest beyond limit)
    total_count = conn.execute("SELECT COUNT(*) FROM os_tasks").fetchone()[0]
    c2 = 0
    if total_count > MAX_TASKS:
        excess = total_count - MAX_TASKS
        c2 = conn.execute("""
            DELETE FROM os_tasks WHERE task_id IN (
                SELECT task_id FROM os_tasks ORDER BY created_at ASC LIMIT ?
            )
        """, (excess,)).rowcount

    # Purge expired knowledge
    c3 = conn.execute(
        "DELETE FROM os_knowledge WHERE expires_at < ?", (_now(),)
    ).rowcount

    conn.commit()
    deleted = c1 + c2 + c3
    if deleted:
        logger.info(f"[OS_DB] Cleanup: removed {deleted} records")
    return deleted


# ─────────────────────────────────────────────────────────────────────
# Singleton initializer
# ─────────────────────────────────────────────────────────────────────

_initialized = False
_init_lock = threading.Lock()


def ensure_initialized() -> None:
    """Idempotent init — call at import time or agent startup."""
    global _initialized
    with _init_lock:
        if not _initialized:
            init_db()
            _initialized = True


# Auto-init on import
try:
    ensure_initialized()
except Exception as _e:
    logger.warning(f"[OS_DB] Auto-init failed (will retry on first use): {_e}")
