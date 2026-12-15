"""
NOVA PROMPT CREATOR DATABASE & METRICS — Phase 4 Specialist #2
═════════════════════════════════════════════════════════════
Dedicated persistence, telemetry, template storage, failure-pattern tracking,
and worker quality-feedback for the Prompt Creator Agent.

Follows Nova standards:
  • Isolated database (nova_prompt_creator.db) in backend directory.
  • Never stores raw passwords or API keys (scrubbed prior to write).
  • Implements automatic retention (bounded historical growth).
  • Thread-safe operations with SQLite WAL mode.
"""

from __future__ import annotations

import os
import time
import json
import sqlite3
import logging
import threading
from contextlib import closing
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.prompt_creator_db")

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "nova_prompt_creator.db")
if os.environ.get("NOVA_USER_DATA"):
    DEFAULT_DB_PATH = os.path.join(os.environ["NOVA_USER_DATA"], os.path.basename(DEFAULT_DB_PATH))


class PromptCreatorDB:
    """Thread-safe persistence layer for Prompt Creator metrics, templates & patterns."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DEFAULT_DB_PATH
        self._lock = threading.RLock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            try:
                conn = self._get_connection()
                with conn:
                    # 1. Task packets log
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS task_packets (
                            id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            parent_task_id TEXT,
                            goal_id TEXT,
                            agent_id TEXT NOT NULL,
                            packet_hash TEXT NOT NULL,
                            status TEXT NOT NULL,
                            quality_level TEXT NOT NULL,
                            risk_level TEXT NOT NULL,
                            latency_ms REAL NOT NULL,
                            created_at REAL NOT NULL,
                            packet_json TEXT NOT NULL
                        );
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_packets_task_id ON task_packets(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_packets_hash ON task_packets(packet_hash);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_packets_created_at ON task_packets(created_at);")

                    # 2. Templates
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS templates (
                            template_id TEXT PRIMARY KEY,
                            agent_type TEXT NOT NULL,
                            template_version TEXT NOT NULL,
                            template_content TEXT NOT NULL,
                            updated_at REAL NOT NULL
                        );
                    """)

                    # 3. Observability & Metrics
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS metrics (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            task_id TEXT NOT NULL,
                            agent_id TEXT NOT NULL,
                            status TEXT NOT NULL,
                            latency_ms REAL NOT NULL,
                            validation_time_ms REAL NOT NULL,
                            model_provider TEXT NOT NULL,
                            token_estimate INTEGER DEFAULT 0,
                            created_at REAL NOT NULL
                        );
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_metrics_agent ON metrics(agent_id);")

                    # 4. Failure patterns & Repeat-failure detection
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS failure_patterns (
                            pattern_hash TEXT PRIMARY KEY,
                            agent_id TEXT NOT NULL,
                            error_summary TEXT NOT NULL,
                            suggested_fix TEXT,
                            occurrence_count INTEGER DEFAULT 1,
                            last_seen REAL NOT NULL
                        );
                    """)

                    # 5. Worker quality feedback loop
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS quality_feedback (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            task_id TEXT NOT NULL,
                            agent_id TEXT NOT NULL,
                            feedback_code TEXT NOT NULL,
                            notes TEXT,
                            created_at REAL NOT NULL
                        );
                    """)
                conn.close()
                logger.debug(f"[PROMPT_CREATOR_DB] Initialized database at {self.db_path}")
            except Exception as exc:
                logger.error(f"[PROMPT_CREATOR_DB] Initialization error: {exc}", exc_info=True)

    def save_packet(
        self,
        task_id: str,
        parent_task_id: str,
        goal_id: str,
        agent_id: str,
        packet_hash: str,
        status: str,
        quality_level: str,
        risk_level: str,
        latency_ms: float,
        packet_dict: Dict[str, Any],
        dedup_window_seconds: float = 0.0,
    ) -> Optional[bool]:
        """Atomically reserve a packet. None means duplicate, False means storage failure."""
        with self._lock:
            try:
                packet_json = json.dumps(packet_dict)
                with closing(self._get_connection()) as conn, conn:
                    # Take the SQLite writer lock before checking. Other registry instances
                    # (including a second process) must not approve the same operation.
                    conn.execute("BEGIN IMMEDIATE")
                    now = time.time()
                    if status == "APPROVED" and dedup_window_seconds > 0:
                        duplicate = conn.execute("""
                            SELECT 1 FROM task_packets
                            WHERE packet_hash = ? AND status = 'APPROVED' AND created_at >= ?
                            LIMIT 1
                        """, (packet_hash, now - dedup_window_seconds)).fetchone()
                        if duplicate:
                            return None
                    conn.execute("""
                        INSERT OR REPLACE INTO task_packets (
                            id, task_id, parent_task_id, goal_id, agent_id,
                            packet_hash, status, quality_level, risk_level,
                            latency_ms, created_at, packet_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        f"{task_id}_{packet_hash}_{status}",
                        task_id,
                        parent_task_id,
                        goal_id,
                        agent_id,
                        packet_hash,
                        status,
                        quality_level,
                        risk_level,
                        float(latency_ms),
                        now,
                        packet_json,
                    ))
                return True
            except Exception as exc:
                logger.error(f"[PROMPT_CREATOR_DB] Error saving packet {task_id}: {exc}")
                return False

    def check_duplicate_packet(self, packet_hash: str, window_seconds: float = 120.0) -> bool:
        """Returns True if an identical packet hash was created within window_seconds."""
        with self._lock:
            try:
                conn = self._get_connection()
                cutoff = time.time() - window_seconds
                cur = conn.cursor()
                cur.execute("""
                    SELECT COUNT(*) as cnt FROM task_packets
                    WHERE packet_hash = ? AND status = 'APPROVED' AND created_at >= ?
                """, (packet_hash, cutoff))
                row = cur.fetchone()
                count = row["cnt"] if row else 0
                conn.close()
                return count > 0
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Duplicate check error: {exc}")
                return False

    def get_packet(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            try:
                conn = self._get_connection()
                cur = conn.cursor()
                cur.execute("SELECT packet_json FROM task_packets WHERE task_id = ? ORDER BY created_at DESC LIMIT 1", (task_id,))
                row = cur.fetchone()
                conn.close()
                if row and row["packet_json"]:
                    return json.loads(row["packet_json"])
                return None
            except Exception as exc:
                logger.error(f"[PROMPT_CREATOR_DB] Error getting packet {task_id}: {exc}")
                return None

    def record_metric(
        self,
        task_id: str,
        agent_id: str,
        status: str,
        latency_ms: float,
        validation_time_ms: float,
        model_provider: str,
        token_estimate: int = 0,
    ) -> None:
        with self._lock:
            try:
                conn = self._get_connection()
                now = time.time()
                with conn:
                    conn.execute("""
                        INSERT INTO metrics (
                            task_id, agent_id, status, latency_ms,
                            validation_time_ms, model_provider, token_estimate, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        task_id, agent_id, status, float(latency_ms),
                        float(validation_time_ms), model_provider, int(token_estimate), now
                    ))
                conn.close()
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Error recording metric: {exc}")

    def record_failure_pattern(self, agent_id: str, pattern_hash: str, error_summary: str, suggested_fix: Optional[str] = None) -> None:
        with self._lock:
            try:
                conn = self._get_connection()
                now = time.time()
                with conn:
                    conn.execute("""
                        INSERT INTO failure_patterns (pattern_hash, agent_id, error_summary, suggested_fix, occurrence_count, last_seen)
                        VALUES (?, ?, ?, ?, 1, ?)
                        ON CONFLICT(pattern_hash) DO UPDATE SET
                            occurrence_count = occurrence_count + 1,
                            last_seen = ?,
                            suggested_fix = COALESCE(?, suggested_fix)
                    """, (pattern_hash, agent_id, error_summary, suggested_fix, now, now, suggested_fix))
                conn.close()
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Error recording failure pattern: {exc}")

    def get_known_failure_pattern(self, pattern_hash: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            try:
                conn = self._get_connection()
                cur = conn.cursor()
                cur.execute("SELECT * FROM failure_patterns WHERE pattern_hash = ?", (pattern_hash,))
                row = cur.fetchone()
                conn.close()
                if row:
                    return dict(row)
                return None
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Error finding failure pattern: {exc}")
                return None

    def record_feedback(self, task_id: str, agent_id: str, feedback_code: str, notes: Optional[str] = None) -> None:
        with self._lock:
            try:
                conn = self._get_connection()
                now = time.time()
                with conn:
                    conn.execute("""
                        INSERT INTO quality_feedback (task_id, agent_id, feedback_code, notes, created_at)
                        VALUES (?, ?, ?, ?, ?)
                    """, (task_id, agent_id, feedback_code, notes, now))
                conn.close()
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Error recording feedback: {exc}")

    def get_feedback_summary(self, agent_id: Optional[str] = None) -> Dict[str, int]:
        with self._lock:
            try:
                conn = self._get_connection()
                cur = conn.cursor()
                if agent_id:
                    cur.execute("SELECT feedback_code, COUNT(*) as cnt FROM quality_feedback WHERE agent_id = ? GROUP BY feedback_code", (agent_id,))
                else:
                    cur.execute("SELECT feedback_code, COUNT(*) as cnt FROM quality_feedback GROUP BY feedback_code")
                rows = cur.fetchall()
                conn.close()
                return {row["feedback_code"]: row["cnt"] for row in rows}
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Error getting feedback summary: {exc}")
                return {}

    def get_metrics_summary(self) -> Dict[str, Any]:
        with self._lock:
            try:
                conn = self._get_connection()
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) as total, AVG(latency_ms) as avg_latency, AVG(validation_time_ms) as avg_val FROM metrics")
                r1 = cur.fetchone()
                cur.execute("SELECT status, COUNT(*) as cnt FROM metrics GROUP BY status")
                status_counts = {r["status"]: r["cnt"] for r in cur.fetchall()}
                conn.close()
                return {
                    "total_packets": r1["total"] if r1 else 0,
                    "avg_latency_ms": round(r1["avg_latency"] or 0.0, 2) if r1 else 0.0,
                    "avg_val_time_ms": round(r1["avg_val"] or 0.0, 2) if r1 else 0.0,
                    "statuses": status_counts,
                }
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Error getting metrics summary: {exc}")
                return {}

    def enforce_retention(self, max_records: int = 1000, retention_days: int = 30) -> int:
        """Deletes older records beyond retention limit or age."""
        with self._lock:
            try:
                conn = self._get_connection()
                cutoff = time.time() - (retention_days * 86400)
                with conn:
                    # Age retention
                    conn.execute("DELETE FROM task_packets WHERE created_at < ?", (cutoff,))
                    conn.execute("DELETE FROM metrics WHERE created_at < ?", (cutoff,))
                    # Count retention
                    conn.execute("""
                        DELETE FROM task_packets WHERE id NOT IN (
                            SELECT id FROM task_packets ORDER BY created_at DESC LIMIT ?
                        )
                    """, (max_records,))
                    conn.execute("""
                        DELETE FROM metrics WHERE id NOT IN (
                            SELECT id FROM metrics ORDER BY created_at DESC LIMIT ?
                        )
                    """, (max_records,))
                conn.close()
                return 1
            except Exception as exc:
                logger.warning(f"[PROMPT_CREATOR_DB] Retention cleanup error: {exc}")
                return 0


# Global singleton
_db_instance: Optional[PromptCreatorDB] = None
_db_lock = threading.RLock()


def get_prompt_creator_db(db_path: Optional[str] = None) -> PromptCreatorDB:
    global _db_instance
    with _db_lock:
        if _db_instance is None or (db_path and _db_instance.db_path != db_path):
            _db_instance = PromptCreatorDB(db_path=db_path)
        return _db_instance
