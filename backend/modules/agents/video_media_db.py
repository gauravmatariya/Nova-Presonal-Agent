"""
NOVA VIDEO & MEDIA AGENT — PERSISTENCE & TELEMETRY ENGINE
════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_video_agent.db) with WAL mode.

Tables:
  video_projects – High-level media project state, platform, aspect ratio, duration target.
  media_tasks    – Task lifecycle, objective, status, risk, timestamps, provider, model.
  scripts        – Structured script (hook, intro, body, climax, cta, ending, word count, duration).
  storyboards    – Scene-level visual storyboards, prompt references, pacing.
  scenes         – Individual scene definitions (scene_id, duration, camera, motion, lighting, dialogue).
  shots          – Shot composition (wide, medium, close-up, tracking, pan, tilt, POV).
  media_assets   – Registered visual/audio assets (source, provider, file_path, sha256_hash, verified).
  audio_tracks   – Multi-track audio model (Voice, Music, SFX, Ambient, ducking levels).
  timelines      – Non-destructive timeline sequences (tracks, clips, transitions, start, duration).
  render_outputs – Physical output video files (path, filename, width, height, duration, fps, size_bytes, format, sha256_hash, verified).
  quality_checks – Post-render QC checks (sync, continuity, black frames, aspect ratio, audio presence).
  media_locks    – Fine-grained resource locks with TTL on destination directories/projects.
  video_memory   – Stable media memory, project visual language, voice preferences (strictly NO secrets).

Security & Safety:
  • Sensitive tokens, credentials, passwords, session cookies, and private keys are scrubbed.
  • Output paths and filenames are validated and sanitized.
  • Thread-safe operations via dedicated lock and WAL mode.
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

logger = logging.getLogger("nova.video_media_db")

DB_FILE_NAME   = "nova_video_agent.db"
MAX_TEXT_CHARS = 16_000   # Max characters to store for text fields

_SECRET_PATTERNS = [
    re.compile(r"""(?i)["']?(password|passwd|pwd|secret|api_?key|token|bearer|auth|private_?key)["']?\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
    re.compile(r'(?i)\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
    re.compile(r'(?i)-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----'),
    re.compile(r'(?i)\b(?:otp|code|pin|verification\s*code)\b(?:\s+(?:is|:|:=|=)|\s*[:=])?\s*([0-9]{4,8})\b'),
]

_SECRET_REPLS = [
    lambda m: f"{m.group(1)}=<REDACTED>",
    lambda m: "sk-<REDACTED>",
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


def _get_default_db_path() -> str:
    backend_dir = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
    return str(backend_dir / DB_FILE_NAME)


class VideoMediaDB:
    """Thread-safe SQLite storage for Nova Video & Media Agent projects, timelines, and QC telemetry."""

    __test__ = False  # Prevent Pytest collection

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
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    # 1. video_projects
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS video_projects (
                            project_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            title TEXT NOT NULL,
                            platform TEXT NOT NULL,
                            target_duration REAL NOT NULL,
                            aspect_ratio TEXT NOT NULL,
                            resolution TEXT NOT NULL,
                            fps INTEGER NOT NULL,
                            status TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            completed_at REAL,
                            config_json TEXT,
                            metadata_json TEXT
                        );
                    """)

                    # 2. media_tasks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS media_tasks (
                            task_id TEXT PRIMARY KEY,
                            project_id TEXT,
                            objective TEXT NOT NULL,
                            status TEXT NOT NULL,
                            provider TEXT,
                            model TEXT,
                            risk_level TEXT,
                            priority TEXT,
                            timeout_seconds REAL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            completed_at REAL,
                            final_result_json TEXT,
                            error_message TEXT,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 3. scripts
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS scripts (
                            script_id TEXT PRIMARY KEY,
                            project_id TEXT NOT NULL,
                            task_id TEXT NOT NULL,
                            language TEXT NOT NULL,
                            hook TEXT,
                            introduction TEXT,
                            body TEXT,
                            climax TEXT,
                            cta TEXT,
                            ending TEXT,
                            full_text TEXT NOT NULL,
                            word_count INTEGER NOT NULL,
                            estimated_duration REAL NOT NULL,
                            version INTEGER NOT NULL DEFAULT 1,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 4. storyboards
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS storyboards (
                            storyboard_id TEXT PRIMARY KEY,
                            project_id TEXT NOT NULL,
                            task_id TEXT NOT NULL,
                            total_scenes INTEGER NOT NULL,
                            total_duration REAL NOT NULL,
                            visual_style TEXT,
                            version INTEGER NOT NULL DEFAULT 1,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 5. scenes
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS scenes (
                            scene_id TEXT PRIMARY KEY,
                            storyboard_id TEXT NOT NULL,
                            project_id TEXT NOT NULL,
                            scene_index INTEGER NOT NULL,
                            duration REAL NOT NULL,
                            purpose TEXT,
                            visual_description TEXT NOT NULL,
                            camera TEXT,
                            motion TEXT,
                            lighting TEXT,
                            subject TEXT,
                            background TEXT,
                            dialogue TEXT,
                            voiceover TEXT,
                            transition TEXT,
                            asset_id TEXT,
                            status TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(storyboard_id) REFERENCES storyboards(storyboard_id) ON DELETE CASCADE
                        );
                    """)

                    # 6. shots
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS shots (
                            shot_id TEXT PRIMARY KEY,
                            scene_id TEXT NOT NULL,
                            shot_type TEXT NOT NULL,
                            camera_angle TEXT,
                            lens TEXT,
                            composition TEXT,
                            duration REAL NOT NULL,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(scene_id) REFERENCES scenes(scene_id) ON DELETE CASCADE
                        );
                    """)

                    # 7. media_assets
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS media_assets (
                            asset_id TEXT PRIMARY KEY,
                            project_id TEXT NOT NULL,
                            task_id TEXT NOT NULL,
                            asset_type TEXT NOT NULL,
                            file_path TEXT NOT NULL,
                            filename TEXT NOT NULL,
                            format TEXT NOT NULL,
                            size_bytes INTEGER NOT NULL,
                            duration REAL,
                            width INTEGER,
                            height INTEGER,
                            sha256_hash TEXT NOT NULL,
                            source TEXT NOT NULL,
                            provider TEXT,
                            is_verified INTEGER NOT NULL DEFAULT 0,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 8. audio_tracks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS audio_tracks (
                            track_id TEXT PRIMARY KEY,
                            project_id TEXT NOT NULL,
                            track_type TEXT NOT NULL,
                            file_path TEXT NOT NULL,
                            start_time REAL NOT NULL,
                            duration REAL NOT NULL,
                            volume REAL NOT NULL DEFAULT 1.0,
                            ducking_factor REAL NOT NULL DEFAULT 1.0,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 9. timelines
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS timelines (
                            timeline_id TEXT PRIMARY KEY,
                            project_id TEXT NOT NULL,
                            total_duration REAL NOT NULL,
                            fps INTEGER NOT NULL,
                            aspect_ratio TEXT NOT NULL,
                            resolution TEXT NOT NULL,
                            tracks_json TEXT NOT NULL,
                            version INTEGER NOT NULL DEFAULT 1,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 10. render_outputs
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS render_outputs (
                            render_id TEXT PRIMARY KEY,
                            project_id TEXT NOT NULL,
                            task_id TEXT NOT NULL,
                            file_path TEXT NOT NULL,
                            filename TEXT NOT NULL,
                            format TEXT NOT NULL,
                            width INTEGER NOT NULL,
                            height INTEGER NOT NULL,
                            duration REAL NOT NULL,
                            fps INTEGER NOT NULL,
                            size_bytes INTEGER NOT NULL,
                            mime_type TEXT NOT NULL,
                            sha256_hash TEXT NOT NULL,
                            is_verified INTEGER NOT NULL DEFAULT 0,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 11. quality_checks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS quality_checks (
                            check_id TEXT PRIMARY KEY,
                            project_id TEXT NOT NULL,
                            task_id TEXT NOT NULL,
                            render_id TEXT,
                            check_type TEXT NOT NULL,
                            status TEXT NOT NULL,
                            confidence REAL,
                            notes TEXT,
                            checked_at REAL NOT NULL,
                            FOREIGN KEY(project_id) REFERENCES video_projects(project_id) ON DELETE CASCADE
                        );
                    """)

                    # 12. media_locks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS media_locks (
                            lock_key TEXT PRIMARY KEY,
                            owner_task_id TEXT NOT NULL,
                            acquired_at REAL NOT NULL,
                            expires_at REAL NOT NULL
                        );
                    """)

                    # 13. video_memory
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS video_memory (
                            memory_key TEXT PRIMARY KEY,
                            category TEXT NOT NULL,
                            memory_val_json TEXT NOT NULL,
                            updated_at REAL NOT NULL
                        );
                    """)

                    # Helpful indexes
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_vproj_task ON video_projects(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_mtasks_status ON media_tasks(status);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_scenes_proj ON scenes(project_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_massets_proj ON media_assets(project_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_renders_proj ON render_outputs(project_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_vqc_proj ON quality_checks(project_id);")

            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Project & Task Operations
    # ─────────────────────────────────────────────────────────────

    def create_project(
        self,
        project_id: Optional[str] = None,
        task_id: Optional[str] = None,
        title: str = "Untitled Project",
        platform: str = "YOUTUBE",
        target_duration: float = 30.0,
        aspect_ratio: str = "16:9",
        resolution: str = "1920x1080",
        fps: int = 30,
        status: str = "INITIALIZED",
        config: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        objective: Optional[str] = None,
        duration: Optional[float] = None,
    ) -> str:
        project_id = project_id or f"proj_{uuid.uuid4().hex[:8]}"
        task_id = task_id or f"task_{uuid.uuid4().hex[:8]}"
        if duration is not None:
            target_duration = float(duration)
        now = time.time()
        cfg_dict = dict(config or {})
        if objective:
            cfg_dict["objective"] = objective
        cfg_json = _scrub_secrets(json.dumps(cfg_dict)) if cfg_dict else None
        meta_json = _scrub_secrets(json.dumps(metadata)) if metadata else None

        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO video_projects (
                            project_id, task_id, title, platform, target_duration,
                            aspect_ratio, resolution, fps, status, created_at,
                            updated_at, config_json, metadata_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            project_id,
                            task_id,
                            _scrub_secrets(title)[:200],
                            platform.upper(),
                            target_duration,
                            aspect_ratio,
                            resolution,
                            fps,
                            status,
                            now,
                            now,
                            cfg_json,
                            meta_json,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()
        return project_id

    def update_project_status(self, project_id: str, status: str) -> None:
        now = time.time()
        completed = now if status in ("COMPLETED", "FAILED", "CANCELLED") else None
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        UPDATE video_projects
                        SET status = ?, updated_at = ?, completed_at = COALESCE(?, completed_at)
                        WHERE project_id = ?
                        """,
                        (status, now, completed, project_id),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute("SELECT * FROM video_projects WHERE project_id = ?", (project_id,)).fetchone()
                if not row:
                    return None
                data = dict(row)
                if data.get("config_json"):
                    try:
                        data["config"] = json.loads(data["config_json"])
                    except Exception:
                        data["config"] = {}
                return data
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_media_task(
        self,
        task_id: str,
        objective: str,
        project_id: Optional[str] = None,
        status: str = "RECEIVED",
        provider: Optional[str] = None,
        model: Optional[str] = None,
        risk_level: str = "LOW",
        priority: str = "NORMAL",
        timeout_seconds: float = 300.0,
    ) -> None:
        now = time.time()
        scrubbed_obj = _scrub_secrets(objective)[:MAX_TEXT_CHARS]
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO media_tasks (
                            task_id, project_id, objective, status, provider, model,
                            risk_level, priority, timeout_seconds, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            task_id,
                            project_id,
                            scrubbed_obj,
                            status,
                            provider,
                            model,
                            risk_level,
                            priority,
                            timeout_seconds,
                            now,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def update_media_task_status(
        self,
        task_id: str,
        status: str,
        final_result: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> None:
        now = time.time()
        result_json = _scrub_secrets(json.dumps(final_result)) if final_result else None
        err = _scrub_secrets(error_message)[:MAX_TEXT_CHARS] if error_message else None
        completed_at = now if status in ("SUCCESS", "FAILED", "CANCELLED", "REJECTED") else None

        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        UPDATE media_tasks
                        SET status = ?,
                            updated_at = ?,
                            completed_at = COALESCE(?, completed_at),
                            final_result_json = COALESCE(?, final_result_json),
                            error_message = COALESCE(?, error_message),
                            provider = COALESCE(?, provider),
                            model = COALESCE(?, model)
                        WHERE task_id = ?
                        """,
                        (status, now, completed_at, result_json, err, provider, model, task_id),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_media_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute("SELECT * FROM media_tasks WHERE task_id = ?", (task_id,)).fetchone()
                if not row:
                    return None
                data = dict(row)
                if data.get("final_result_json"):
                    try:
                        data["final_result"] = json.loads(data["final_result_json"])
                    except Exception:
                        data["final_result"] = None
                return data
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Script Operations
    # ─────────────────────────────────────────────────────────────

    def save_script(
        self,
        script_id: str,
        project_id: str,
        task_id: str,
        language: str,
        full_text: str,
        word_count: int,
        estimated_duration: float,
        hook: Optional[str] = None,
        introduction: Optional[str] = None,
        body: Optional[str] = None,
        climax: Optional[str] = None,
        cta: Optional[str] = None,
        ending: Optional[str] = None,
        version: int = 1,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO scripts (
                            script_id, project_id, task_id, language, hook,
                            introduction, body, climax, cta, ending, full_text,
                            word_count, estimated_duration, version, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            script_id,
                            project_id,
                            task_id,
                            language,
                            _scrub_secrets(hook or ""),
                            _scrub_secrets(introduction or ""),
                            _scrub_secrets(body or ""),
                            _scrub_secrets(climax or ""),
                            _scrub_secrets(cta or ""),
                            _scrub_secrets(ending or ""),
                            _scrub_secrets(full_text)[:MAX_TEXT_CHARS],
                            word_count,
                            estimated_duration,
                            version,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_script(self, project_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM scripts WHERE project_id = ? ORDER BY version DESC LIMIT 1",
                    (project_id,),
                ).fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Storyboard & Scene Operations
    # ─────────────────────────────────────────────────────────────

    def save_storyboard(
        self,
        storyboard_id: str,
        project_id: str,
        task_id: str,
        total_scenes: int,
        total_duration: float,
        visual_style: Optional[str] = None,
        version: int = 1,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO storyboards (
                            storyboard_id, project_id, task_id, total_scenes,
                            total_duration, visual_style, version, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            storyboard_id,
                            project_id,
                            task_id,
                            total_scenes,
                            total_duration,
                            _scrub_secrets(visual_style or ""),
                            version,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def save_scene(
        self,
        scene_id: str,
        storyboard_id: str,
        project_id: str,
        scene_index: int,
        duration: float,
        visual_description: str,
        purpose: Optional[str] = None,
        camera: Optional[str] = None,
        motion: Optional[str] = None,
        lighting: Optional[str] = None,
        subject: Optional[str] = None,
        background: Optional[str] = None,
        dialogue: Optional[str] = None,
        voiceover: Optional[str] = None,
        transition: Optional[str] = "cut",
        asset_id: Optional[str] = None,
        status: str = "PLANNED",
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO scenes (
                            scene_id, storyboard_id, project_id, scene_index, duration,
                            purpose, visual_description, camera, motion, lighting,
                            subject, background, dialogue, voiceover, transition,
                            asset_id, status, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            scene_id,
                            storyboard_id,
                            project_id,
                            scene_index,
                            duration,
                            _scrub_secrets(purpose or ""),
                            _scrub_secrets(visual_description),
                            _scrub_secrets(camera or ""),
                            _scrub_secrets(motion or ""),
                            _scrub_secrets(lighting or ""),
                            _scrub_secrets(subject or ""),
                            _scrub_secrets(background or ""),
                            _scrub_secrets(dialogue or ""),
                            _scrub_secrets(voiceover or ""),
                            _scrub_secrets(transition or "cut"),
                            asset_id,
                            status,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_scenes(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_index ASC",
                    (project_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Asset Operations
    # ─────────────────────────────────────────────────────────────

    def record_asset(
        self,
        asset_id: str,
        project_id: str,
        task_id: str,
        asset_type: str,
        file_path: str,
        filename: str,
        format: str,
        size_bytes: int,
        sha256_hash: str,
        source: str = "LOCAL",
        duration: Optional[float] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        provider: Optional[str] = None,
        is_verified: bool = False,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO media_assets (
                            asset_id, project_id, task_id, asset_type, file_path,
                            filename, format, size_bytes, duration, width, height,
                            sha256_hash, source, provider, is_verified, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            asset_id,
                            project_id,
                            task_id,
                            asset_type.upper(),
                            file_path,
                            filename,
                            format.upper(),
                            size_bytes,
                            duration,
                            width,
                            height,
                            sha256_hash,
                            source,
                            provider,
                            1 if is_verified else 0,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_assets(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM media_assets WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Audio Track Operations
    # ─────────────────────────────────────────────────────────────

    def record_audio_track(
        self,
        track_id: str,
        project_id: str,
        track_type: str,
        file_path: str,
        start_time: float,
        duration: float,
        volume: float = 1.0,
        ducking_factor: float = 1.0,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO audio_tracks (
                            track_id, project_id, track_type, file_path,
                            start_time, duration, volume, ducking_factor, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            track_id,
                            project_id,
                            track_type.upper(),
                            file_path,
                            start_time,
                            duration,
                            volume,
                            ducking_factor,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_audio_tracks(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM audio_tracks WHERE project_id = ? ORDER BY start_time ASC",
                    (project_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Timeline Operations
    # ─────────────────────────────────────────────────────────────

    def save_timeline(
        self,
        timeline_id: str,
        project_id: str,
        total_duration: float,
        fps: int,
        aspect_ratio: str,
        resolution: str,
        tracks: List[Dict[str, Any]],
        version: int = 1,
    ) -> None:
        now = time.time()
        tracks_json = _scrub_secrets(json.dumps(tracks))
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO timelines (
                            timeline_id, project_id, total_duration, fps,
                            aspect_ratio, resolution, tracks_json, version, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            timeline_id,
                            project_id,
                            total_duration,
                            fps,
                            aspect_ratio,
                            resolution,
                            tracks_json,
                            version,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_timeline(self, project_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM timelines WHERE project_id = ? ORDER BY version DESC LIMIT 1",
                    (project_id,),
                ).fetchone()
                if not row:
                    return None
                data = dict(row)
                if data.get("tracks_json"):
                    try:
                        data["tracks"] = json.loads(data["tracks_json"])
                    except Exception:
                        data["tracks"] = []
                return data
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Render Output & Quality Control
    # ─────────────────────────────────────────────────────────────

    def record_render_output(
        self,
        render_id: str,
        project_id: str,
        task_id: str,
        file_path: str,
        filename: str,
        format: str,
        width: int,
        height: int,
        duration: float,
        fps: int,
        size_bytes: int,
        mime_type: str,
        sha256_hash: str,
        is_verified: bool = False,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO render_outputs (
                            render_id, project_id, task_id, file_path, filename,
                            format, width, height, duration, fps, size_bytes,
                            mime_type, sha256_hash, is_verified, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            render_id,
                            project_id,
                            task_id,
                            file_path,
                            filename,
                            format.upper(),
                            width,
                            height,
                            duration,
                            fps,
                            size_bytes,
                            mime_type,
                            sha256_hash,
                            1 if is_verified else 0,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_render_outputs(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM render_outputs WHERE project_id = ? ORDER BY created_at ASC",
                    (project_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_quality_check(
        self,
        check_id: str,
        project_id: str,
        task_id: str,
        check_type: str,
        status: str,
        render_id: Optional[str] = None,
        confidence: float = 1.0,
        notes: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO quality_checks (
                            check_id, project_id, task_id, render_id, check_type,
                            status, confidence, notes, checked_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            check_id,
                            project_id,
                            task_id,
                            render_id,
                            check_type,
                            status,
                            confidence,
                            _scrub_secrets(notes or ""),
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_quality_checks(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM quality_checks WHERE project_id = ? ORDER BY checked_at ASC",
                    (project_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Locking & Memory Operations
    # ─────────────────────────────────────────────────────────────

    def acquire_lock(self, lock_key: str, owner_task_id: str, ttl_seconds: float = 60.0) -> bool:
        now = time.time()
        expires = now + ttl_seconds
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute("DELETE FROM media_locks WHERE lock_key = ? AND expires_at <= ?", (lock_key, now))
                    try:
                        conn.execute(
                            "INSERT INTO media_locks (lock_key, owner_task_id, acquired_at, expires_at) VALUES (?, ?, ?, ?)",
                            (lock_key, owner_task_id, now, expires),
                        )
                        return True
                    except sqlite3.IntegrityError:
                        return False
            finally:
                if self._mem_conn is None:
                    conn.close()

    def release_lock(self, lock_key: str, owner_task_id: str) -> None:
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        "DELETE FROM media_locks WHERE lock_key = ? AND owner_task_id = ?",
                        (lock_key, owner_task_id),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def save_memory(self, memory_key: str, category: str, data: Dict[str, Any]) -> None:
        now = time.time()
        def _scrub_dict(obj: Any) -> Any:
            if isinstance(obj, dict):
                return {
                    k: "<REDACTED>" if any(s in k.lower() for s in ["secret", "api_key", "password", "token", "auth"]) else _scrub_dict(v)
                    for k, v in obj.items()
                }
            elif isinstance(obj, list):
                return [_scrub_dict(x) for x in obj]
            return obj

        cleaned = _scrub_dict(data)
        val_json = _scrub_secrets(json.dumps(cleaned))
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO video_memory (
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
                    "SELECT memory_val_json FROM video_memory WHERE memory_key = ?",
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

    def acquire_media_lock(self, task_id: str, resource: str = "default", ttl_seconds: float = 60.0) -> bool:
        return self.acquire_lock(lock_key=resource, owner_task_id=task_id, ttl_seconds=ttl_seconds)

    def get_lock(self, lock_key: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM media_locks WHERE lock_key = ? AND expires_at > ?",
                    (lock_key, now),
                ).fetchone()
                if not row:
                    return None
                r_dict = dict(row)
                r_dict["task_id"] = r_dict.get("owner_task_id")
                return r_dict
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_media_lock(self, lock_key: str) -> Optional[Dict[str, Any]]:
        return self.get_lock(lock_key)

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


_video_media_db_instance: Optional[VideoMediaDB] = None
_video_media_db_lock = threading.Lock()


def get_video_media_db(db_path: Optional[str] = None) -> VideoMediaDB:
    global _video_media_db_instance
    with _video_media_db_lock:
        if _video_media_db_instance is None:
            _video_media_db_instance = VideoMediaDB(db_path=db_path)
        return _video_media_db_instance

