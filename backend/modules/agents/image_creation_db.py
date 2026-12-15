"""
NOVA IMAGE CREATION AGENT — PERSISTENCE & TELEMETRY ENGINE
═════════════════════════════════════════════════════════
Thread-safe SQLite database (nova_image_agent.db) with WAL mode.

Tables:
  image_tasks           – Task lifecycle, objective, status, risk, timestamps, provider, model.
  visual_briefs         – Structured visual specifications (subject, style, composition, lighting, palette, materials, camera, aspect_ratio, resolution).
  prompt_versions       – Engineered positive/negative prompt versions, guidance scale, version numbering.
  generation_jobs       – Individual generation requests (provider, model, mode, seed, duration, status, parameters).
  image_artifacts       – Physical generated files on disk (path, filename, width, height, size_bytes, format, sha256_hash, verified).
  provider_capabilities – Registry of known providers/models and supported image capabilities (T2I, I2I, edit, variation, upscale).
  generation_attempts   – Iterative generation cycles, deficiency notes, prompt adjustments.
  quality_checks        – Post-generation requirement evaluations (MATCHED, PARTIALLY_MATCHED, NOT_VERIFIED, FAILED).
  image_variations      – Multi-candidate variation tracking (variation index, seed, prompt, rank, candidate artifact).
  rate_limit_records    – Sliding window rate-limiting records per provider/window.
  image_locks           – Fine-grained destination directory or generation locks with TTL.
  incident_records      – Generation errors, classifications, and recovery steps.
  image_memory          – Project visual conventions, successful prompt patterns, and style memory (strictly NO secrets).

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
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.image_creation_db")

DB_FILE_NAME        = "nova_image_agent.db"
MAX_TEXT_CHARS      = 16_000   # Store at most 16 KB of scrubbed prompt/text

_SECRET_PATTERNS = [
    re.compile(r"""(?i)(password|passwd|pwd|secret|api_?key|token|bearer|auth|private_?key)\s*[:=]\s*['"]?([^\s'"]{4,})['"]?"""),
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


class ImageCreationDB:
    """Thread-safe SQLite storage for Nova Image Creation Agent telemetry, artifacts, and visual memory."""

    __test__ = False  # Avoid Pytest collecting this class as a test case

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
                    # 1. image_tasks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS image_tasks (
                            task_id TEXT PRIMARY KEY,
                            goal_id TEXT,
                            objective TEXT NOT NULL,
                            status TEXT NOT NULL,
                            provider TEXT,
                            model TEXT,
                            generation_mode TEXT,
                            risk_level TEXT,
                            priority TEXT,
                            timeout_seconds REAL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            completed_at REAL,
                            final_result_json TEXT,
                            error_message TEXT
                        );
                    """)

                    # 2. visual_briefs
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS visual_briefs (
                            brief_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            subject TEXT,
                            style TEXT,
                            environment TEXT,
                            composition TEXT,
                            camera TEXT,
                            lighting TEXT,
                            color_palette TEXT,
                            materials TEXT,
                            geometry TEXT,
                            mood TEXT,
                            aspect_ratio TEXT,
                            resolution TEXT,
                            output_format TEXT,
                            negative_requirements TEXT,
                            quality_target TEXT,
                            detail_level TEXT,
                            raw_brief_json TEXT,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 3. prompt_versions
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS prompt_versions (
                            prompt_version_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            version_number INTEGER NOT NULL,
                            positive_prompt TEXT NOT NULL,
                            negative_prompt TEXT,
                            style_guidance TEXT,
                            composition_guidance TEXT,
                            technical_specs TEXT,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 4. generation_jobs
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS generation_jobs (
                            job_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            provider TEXT NOT NULL,
                            model TEXT NOT NULL,
                            mode TEXT NOT NULL,
                            seed INTEGER,
                            status TEXT NOT NULL,
                            duration_ms REAL,
                            request_params_json TEXT,
                            response_metadata_json TEXT,
                            error_text TEXT,
                            created_at REAL NOT NULL,
                            completed_at REAL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 5. image_artifacts
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS image_artifacts (
                            artifact_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            job_id TEXT,
                            file_path TEXT NOT NULL,
                            filename TEXT NOT NULL,
                            format TEXT NOT NULL,
                            width INTEGER NOT NULL,
                            height INTEGER NOT NULL,
                            size_bytes INTEGER NOT NULL,
                            mime_type TEXT NOT NULL,
                            sha256_hash TEXT NOT NULL,
                            is_verified INTEGER NOT NULL DEFAULT 0,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 6. provider_capabilities
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS provider_capabilities (
                            provider TEXT NOT NULL,
                            model TEXT NOT NULL,
                            supports_t2i INTEGER NOT NULL DEFAULT 0,
                            supports_i2i INTEGER NOT NULL DEFAULT 0,
                            supports_edit INTEGER NOT NULL DEFAULT 0,
                            supports_variation INTEGER NOT NULL DEFAULT 0,
                            supports_upscale INTEGER NOT NULL DEFAULT 0,
                            supported_aspect_ratios TEXT,
                            supported_formats TEXT,
                            max_resolution TEXT,
                            is_active INTEGER NOT NULL DEFAULT 1,
                            updated_at REAL NOT NULL,
                            PRIMARY KEY (provider, model)
                        );
                    """)

                    # 7. generation_attempts
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS generation_attempts (
                            attempt_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            attempt_number INTEGER NOT NULL,
                            deficiencies TEXT,
                            prompt_adjustments TEXT,
                            status TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 8. quality_checks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS quality_checks (
                            check_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            artifact_id TEXT,
                            requirement_name TEXT NOT NULL,
                            status TEXT NOT NULL,
                            confidence REAL,
                            notes TEXT,
                            checked_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 9. image_variations
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS image_variations (
                            variation_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            parent_job_id TEXT,
                            variation_index INTEGER NOT NULL,
                            artifact_id TEXT,
                            seed INTEGER,
                            prompt TEXT,
                            rank INTEGER,
                            quality_score REAL,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 10. rate_limit_records
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS rate_limit_records (
                            record_id TEXT PRIMARY KEY,
                            provider TEXT NOT NULL,
                            timestamp REAL NOT NULL,
                            count INTEGER NOT NULL DEFAULT 1,
                            limit_max INTEGER NOT NULL,
                            window_seconds REAL NOT NULL
                        );
                    """)

                    # 11. image_locks
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS image_locks (
                            lock_key TEXT PRIMARY KEY,
                            owner_task_id TEXT NOT NULL,
                            acquired_at REAL NOT NULL,
                            expires_at REAL NOT NULL
                        );
                    """)

                    # 12. incident_records
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS incident_records (
                            incident_id TEXT PRIMARY KEY,
                            task_id TEXT NOT NULL,
                            error_code TEXT NOT NULL,
                            error_message TEXT NOT NULL,
                            recovery_action TEXT,
                            resolved INTEGER NOT NULL DEFAULT 0,
                            created_at REAL NOT NULL,
                            FOREIGN KEY(task_id) REFERENCES image_tasks(task_id) ON DELETE CASCADE
                        );
                    """)

                    # 13. image_memory
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS image_memory (
                            memory_key TEXT PRIMARY KEY,
                            category TEXT NOT NULL,
                            memory_val_json TEXT NOT NULL,
                            updated_at REAL NOT NULL
                        );
                    """)

                    # Helpful indexes
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON image_tasks(status);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_artifacts_task ON image_artifacts(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_artifacts_hash ON image_artifacts(sha256_hash);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_task ON generation_jobs(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_quality_task ON quality_checks(task_id);")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_rate_provider ON rate_limit_records(provider, timestamp);")

            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Task Operations
    # ─────────────────────────────────────────────────────────────

    def record_task(
        self,
        task_id: str,
        objective: str,
        goal_id: Optional[str] = None,
        status: str = "RECEIVED",
        provider: Optional[str] = None,
        model: Optional[str] = None,
        generation_mode: str = "TEXT_TO_IMAGE",
        risk_level: str = "LOW",
        priority: str = "NORMAL",
        timeout_seconds: float = 120.0,
    ) -> None:
        now = time.time()
        scrubbed_obj = _scrub_secrets(objective)[:MAX_TEXT_CHARS]
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO image_tasks (
                            task_id, goal_id, objective, status, provider, model,
                            generation_mode, risk_level, priority, timeout_seconds,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            task_id,
                            goal_id,
                            scrubbed_obj,
                            status,
                            provider,
                            model,
                            generation_mode,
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

    def update_task_status(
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
                        UPDATE image_tasks
                        SET status = ?,
                            updated_at = ?,
                            completed_at = COALESCE(?, completed_at),
                            final_result_json = COALESCE(?, final_result_json),
                            error_message = COALESCE(?, error_message),
                            provider = COALESCE(?, provider),
                            model = COALESCE(?, model)
                        WHERE task_id = ?
                        """,
                        (
                            status,
                            now,
                            completed_at,
                            result_json,
                            err,
                            provider,
                            model,
                            task_id,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM image_tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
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
    # Visual Brief Operations
    # ─────────────────────────────────────────────────────────────

    def save_visual_brief(
        self,
        brief_id: str,
        task_id: str,
        subject: Optional[str] = None,
        style: Optional[str] = None,
        environment: Optional[str] = None,
        composition: Optional[str] = None,
        camera: Optional[str] = None,
        lighting: Optional[str] = None,
        color_palette: Optional[str] = None,
        materials: Optional[str] = None,
        geometry: Optional[str] = None,
        mood: Optional[str] = None,
        aspect_ratio: str = "1:1",
        resolution: str = "1024x1024",
        output_format: str = "PNG",
        negative_requirements: Optional[str] = None,
        quality_target: str = "STANDARD",
        detail_level: Optional[str] = None,
        raw_brief: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        raw_json = _scrub_secrets(json.dumps(raw_brief)) if raw_brief else None
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO visual_briefs (
                            brief_id, task_id, subject, style, environment, composition,
                            camera, lighting, color_palette, materials, geometry, mood,
                            aspect_ratio, resolution, output_format, negative_requirements,
                            quality_target, detail_level, raw_brief_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            brief_id,
                            task_id,
                            _scrub_secrets(subject or ""),
                            _scrub_secrets(style or ""),
                            _scrub_secrets(environment or ""),
                            _scrub_secrets(composition or ""),
                            _scrub_secrets(camera or ""),
                            _scrub_secrets(lighting or ""),
                            _scrub_secrets(color_palette or ""),
                            _scrub_secrets(materials or ""),
                            _scrub_secrets(geometry or ""),
                            _scrub_secrets(mood or ""),
                            aspect_ratio,
                            resolution,
                            output_format,
                            _scrub_secrets(negative_requirements or ""),
                            quality_target,
                            detail_level,
                            raw_json,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_visual_brief(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM visual_briefs WHERE task_id = ? ORDER BY created_at DESC LIMIT 1",
                    (task_id,),
                ).fetchone()
                if not row:
                    return None
                data = dict(row)
                if data.get("raw_brief_json"):
                    try:
                        data["raw_brief"] = json.loads(data["raw_brief_json"])
                    except Exception:
                        data["raw_brief"] = None
                return data
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Prompt Version Operations
    # ─────────────────────────────────────────────────────────────

    def save_prompt_version(
        self,
        prompt_version_id: str,
        task_id: str,
        version_number: int,
        positive_prompt: str,
        negative_prompt: Optional[str] = None,
        style_guidance: Optional[str] = None,
        composition_guidance: Optional[str] = None,
        technical_specs: Optional[str] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO prompt_versions (
                            prompt_version_id, task_id, version_number, positive_prompt,
                            negative_prompt, style_guidance, composition_guidance,
                            technical_specs, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            prompt_version_id,
                            task_id,
                            version_number,
                            _scrub_secrets(positive_prompt)[:MAX_TEXT_CHARS],
                            _scrub_secrets(negative_prompt or "")[:MAX_TEXT_CHARS],
                            _scrub_secrets(style_guidance or ""),
                            _scrub_secrets(composition_guidance or ""),
                            _scrub_secrets(technical_specs or ""),
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_prompt_versions(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM prompt_versions WHERE task_id = ? ORDER BY version_number ASC",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Generation Job Operations
    # ─────────────────────────────────────────────────────────────

    def record_generation_job(
        self,
        job_id: str,
        task_id: str,
        provider: str,
        model: str,
        mode: str = "TEXT_TO_IMAGE",
        seed: Optional[int] = None,
        status: str = "RUNNING",
        request_params: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        params_json = _scrub_secrets(json.dumps(request_params)) if request_params else None
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO generation_jobs (
                            job_id, task_id, provider, model, mode, seed, status,
                            request_params_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            job_id,
                            task_id,
                            provider,
                            model,
                            mode,
                            seed,
                            status,
                            params_json,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def update_generation_job(
        self,
        job_id: str,
        status: str,
        duration_ms: Optional[float] = None,
        response_metadata: Optional[Dict[str, Any]] = None,
        error_text: Optional[str] = None,
    ) -> None:
        now = time.time()
        meta_json = _scrub_secrets(json.dumps(response_metadata)) if response_metadata else None
        err = _scrub_secrets(error_text)[:MAX_TEXT_CHARS] if error_text else None
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        UPDATE generation_jobs
                        SET status = ?,
                            duration_ms = COALESCE(?, duration_ms),
                            response_metadata_json = COALESCE(?, response_metadata_json),
                            error_text = COALESCE(?, error_text),
                            completed_at = ?
                        WHERE job_id = ?
                        """,
                        (
                            status,
                            duration_ms,
                            meta_json,
                            err,
                            now,
                            job_id,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Artifact Operations
    # ─────────────────────────────────────────────────────────────

    def record_artifact(
        self,
        artifact_id: str,
        task_id: str,
        file_path: str,
        filename: str,
        format: str,
        width: int,
        height: int,
        size_bytes: int,
        mime_type: str,
        sha256_hash: str,
        job_id: Optional[str] = None,
        is_verified: bool = False,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO image_artifacts (
                            artifact_id, task_id, job_id, file_path, filename,
                            format, width, height, size_bytes, mime_type,
                            sha256_hash, is_verified, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            artifact_id,
                            task_id,
                            job_id,
                            file_path,
                            filename,
                            format.upper(),
                            width,
                            height,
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

    def get_artifacts_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM image_artifacts WHERE task_id = ? ORDER BY created_at ASC",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_artifact_by_hash(self, sha256_hash: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM image_artifacts WHERE sha256_hash = ? LIMIT 1",
                    (sha256_hash,),
                ).fetchone()
                return dict(row) if row else None
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Provider Capability Registry Operations
    # ─────────────────────────────────────────────────────────────

    def register_provider_capability(
        self,
        provider: str,
        model: str,
        supports_t2i: bool = True,
        supports_i2i: bool = False,
        supports_edit: bool = False,
        supports_variation: bool = False,
        supports_upscale: bool = False,
        supported_aspect_ratios: Optional[List[str]] = None,
        supported_formats: Optional[List[str]] = None,
        max_resolution: str = "2048x2048",
        is_active: bool = True,
    ) -> None:
        now = time.time()
        ratios_str = ",".join(supported_aspect_ratios) if supported_aspect_ratios else "1:1,16:9,9:16,4:3,3:4"
        formats_str = ",".join(supported_formats) if supported_formats else "PNG,JPEG,WEBP"

        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO provider_capabilities (
                            provider, model, supports_t2i, supports_i2i, supports_edit,
                            supports_variation, supports_upscale, supported_aspect_ratios,
                            supported_formats, max_resolution, is_active, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            provider.lower(),
                            model.lower(),
                            1 if supports_t2i else 0,
                            1 if supports_i2i else 0,
                            1 if supports_edit else 0,
                            1 if supports_variation else 0,
                            1 if supports_upscale else 0,
                            ratios_str,
                            formats_str,
                            max_resolution,
                            1 if is_active else 0,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_provider_capabilities(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                if provider and model:
                    rows = conn.execute(
                        "SELECT * FROM provider_capabilities WHERE provider = ? AND model = ?",
                        (provider.lower(), model.lower()),
                    ).fetchall()
                elif provider:
                    rows = conn.execute(
                        "SELECT * FROM provider_capabilities WHERE provider = ?",
                        (provider.lower(),),
                    ).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM provider_capabilities WHERE is_active = 1").fetchall()

                out = []
                for r in rows:
                    d = dict(r)
                    d["supported_aspect_ratios"] = d["supported_aspect_ratios"].split(",") if d.get("supported_aspect_ratios") else []
                    d["supported_formats"] = d["supported_formats"].split(",") if d.get("supported_formats") else []
                    out.append(d)
                return out
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Quality Check & Iteration Operations
    # ─────────────────────────────────────────────────────────────

    def record_quality_check(
        self,
        check_id: str,
        task_id: str,
        requirement_name: str,
        status: str,
        artifact_id: Optional[str] = None,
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
                            check_id, task_id, artifact_id, requirement_name,
                            status, confidence, notes, checked_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            check_id,
                            task_id,
                            artifact_id,
                            requirement_name,
                            status,
                            confidence,
                            _scrub_secrets(notes or ""),
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_quality_checks(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM quality_checks WHERE task_id = ? ORDER BY checked_at ASC",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_attempt(
        self,
        attempt_id: str,
        task_id: str,
        attempt_number: int,
        deficiencies: Optional[str] = None,
        prompt_adjustments: Optional[str] = None,
        status: str = "COMPLETED",
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO generation_attempts (
                            attempt_id, task_id, attempt_number, deficiencies,
                            prompt_adjustments, status, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            attempt_id,
                            task_id,
                            attempt_number,
                            _scrub_secrets(deficiencies or ""),
                            _scrub_secrets(prompt_adjustments or ""),
                            status,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_attempts(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM generation_attempts WHERE task_id = ? ORDER BY attempt_number ASC",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Variation Operations
    # ─────────────────────────────────────────────────────────────

    def record_variation(
        self,
        variation_id: str,
        task_id: str,
        variation_index: int,
        artifact_id: Optional[str] = None,
        parent_job_id: Optional[str] = None,
        seed: Optional[int] = None,
        prompt: Optional[str] = None,
        rank: Optional[int] = None,
        quality_score: Optional[float] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO image_variations (
                            variation_id, task_id, parent_job_id, variation_index,
                            artifact_id, seed, prompt, rank, quality_score, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            variation_id,
                            task_id,
                            parent_job_id,
                            variation_index,
                            artifact_id,
                            seed,
                            _scrub_secrets(prompt or ""),
                            rank,
                            quality_score,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    def get_variations(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM image_variations WHERE task_id = ? ORDER BY variation_index ASC",
                    (task_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Rate Limiting Operations
    # ─────────────────────────────────────────────────────────────

    def check_rate_limit(
        self,
        provider: str,
        limit_max: int = 10,
        window_seconds: float = 60.0,
    ) -> Tuple[bool, int]:
        """Returns (is_allowed, current_count)."""
        now = time.time()
        cutoff = now - window_seconds
        with self._lock:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    """
                    SELECT COUNT(*) as cnt
                    FROM rate_limit_records
                    WHERE provider = ? AND timestamp >= ?
                    """,
                    (provider.lower(), cutoff),
                ).fetchone()
                cnt = row["cnt"] if row else 0
                return cnt < limit_max, cnt
            finally:
                if self._mem_conn is None:
                    conn.close()

    def record_generation_event(
        self,
        provider: str,
        limit_max: int = 10,
        window_seconds: float = 60.0,
    ) -> None:
        now = time.time()
        rec_id = f"rl_{provider}_{int(now*1000)}_{os.urandom(3).hex()}"
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO rate_limit_records (
                            record_id, provider, timestamp, count, limit_max, window_seconds
                        ) VALUES (?, ?, ?, 1, ?, ?)
                        """,
                        (rec_id, provider.lower(), now, limit_max, window_seconds),
                    )
                    # Clean up old records older than 1 hour
                    conn.execute(
                        "DELETE FROM rate_limit_records WHERE timestamp < ?",
                        (now - 3600.0,),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Locking Operations (TTL based)
    # ─────────────────────────────────────────────────────────────

    def acquire_lock(self, lock_key: str, owner_task_id: str, ttl_seconds: float = 60.0) -> bool:
        now = time.time()
        expires = now + ttl_seconds
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    # Clear expired
                    conn.execute("DELETE FROM image_locks WHERE lock_key = ? AND expires_at <= ?", (lock_key, now))
                    try:
                        conn.execute(
                            "INSERT INTO image_locks (lock_key, owner_task_id, acquired_at, expires_at) VALUES (?, ?, ?, ?)",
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
                        "DELETE FROM image_locks WHERE lock_key = ? AND owner_task_id = ?",
                        (lock_key, owner_task_id),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Incident Operations
    # ─────────────────────────────────────────────────────────────

    def record_incident(
        self,
        incident_id: str,
        task_id: str,
        error_code: str,
        error_message: str,
        recovery_action: Optional[str] = None,
        resolved: bool = False,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO incident_records (
                            incident_id, task_id, error_code, error_message,
                            recovery_action, resolved, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            incident_id,
                            task_id,
                            error_code,
                            _scrub_secrets(error_message)[:MAX_TEXT_CHARS],
                            _scrub_secrets(recovery_action or ""),
                            1 if resolved else 0,
                            now,
                        ),
                    )
            finally:
                if self._mem_conn is None:
                    conn.close()

    # ─────────────────────────────────────────────────────────────
    # Image Memory Operations (Strictly NO Secrets)
    # ─────────────────────────────────────────────────────────────

    def save_memory(self, memory_key: str, category: str, data: Dict[str, Any]) -> None:
        now = time.time()
        val_json = _scrub_secrets(json.dumps(data))
        with self._lock:
            conn = self._get_conn()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO image_memory (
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
                    "SELECT memory_val_json FROM image_memory WHERE memory_key = ?",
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

    def list_memories(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                if category:
                    rows = conn.execute(
                        "SELECT * FROM image_memory WHERE category = ?", (category,)
                    ).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM image_memory").fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    try:
                        d["data"] = json.loads(d["memory_val_json"])
                    except Exception:
                        d["data"] = {}
                    out.append(d)
                return out
            finally:
                if self._mem_conn is None:
                    conn.close()
