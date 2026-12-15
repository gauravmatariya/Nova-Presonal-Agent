"""
NOVA File Synchronization & Save-Conflict Engine (Step 7)
================================================================
Enterprise-grade file state tracking, external modification detection,
three-way merge, save preflight checks, bounded backups, and safe
editor synchronization for Nova Windows Desktop Software (Nova.exe).

Prevents blind overwrites when:
  "Failed to save 'agent.py': The content of the file is newer.
   Please compare your version with the file contents or overwrite
   the content of the file with your changes."

Authoritative Source of Truth: Filesystem Reality
"""

import os
import re
import time
import shutil
import hashlib
import difflib
import logging
import threading
from enum import Enum
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional, Dict, List, Any, Tuple, Union

logger = logging.getLogger("nova.file_sync_manager")

# ═══════════════════════════════════════════════════════════════════
# 1. ENUMS & DATA MODELS
# ═══════════════════════════════════════════════════════════════════

class FileConflictState(str, Enum):
    SYNCED         = "SYNCED"
    EDITOR_DIRTY   = "EDITOR_DIRTY"
    DISK_CHANGED   = "DISK_CHANGED"
    CONFLICT       = "CONFLICT"
    SAVING         = "SAVING"
    SAVED          = "SAVED"
    SAVE_FAILED    = "SAVE_FAILED"
    UNKNOWN        = "UNKNOWN"


class ConflictStrategy(str, Enum):
    REFRESH_FROM_DISK  = "REFRESH_FROM_DISK"
    PRESERVE_EDITOR    = "PRESERVE_EDITOR"
    MERGE_THREE_WAY    = "MERGE_THREE_WAY"
    CREATE_BACKUP_COPY = "CREATE_BACKUP_COPY"
    NEEDS_USER         = "NEEDS_USER"
    RETRY_AFTER_MERGE  = "RETRY_AFTER_MERGE"


@dataclass
class ConflictHunk:
    start_line: int
    base_lines: List[str] = field(default_factory=list)
    editor_lines: List[str] = field(default_factory=list)
    disk_lines: List[str] = field(default_factory=list)


@dataclass
class MergeResult:
    success: bool
    has_conflict: bool
    overlapping: bool
    merged_content: str
    conflict_hunks: List[ConflictHunk] = field(default_factory=list)
    strategy_used: str = "NONE"
    details: str = ""


@dataclass
class FileStateModel:
    file_path: str
    disk_modified_time: float = 0.0
    disk_size: int = 0
    disk_hash: str = ""
    editor_open: bool = False
    editor_buffer_modified: bool = False
    editor_buffer_version: int = 1
    last_read_hash: str = ""
    last_read_content: str = ""
    last_known_disk_hash: str = ""
    last_known_editor_state: str = "SYNCED"
    last_successful_save: float = 0.0
    last_save_attempt: float = 0.0
    external_change_detected: bool = False
    conflict_state: FileConflictState = FileConflictState.UNKNOWN
    editor_window_hwnd: Optional[int] = None
    editor_pid: Optional[int] = None
    watcher_active: bool = False

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["conflict_state"] = self.conflict_state.value
        # Exclude large content dump for telemetry
        d.pop("last_read_content", None)
        return d


# ═══════════════════════════════════════════════════════════════════
# 2. FAST HASHING & REALITY UTILITIES
# ═══════════════════════════════════════════════════════════════════

def compute_content_hash(text: str) -> str:
    """Computes SHA-256 hash of text content with normalized newlines."""
    normalized = text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8", errors="ignore")).hexdigest()


def compute_file_hash(path: Path) -> str:
    """Computes SHA-256 of file on disk with fast return."""
    if not path.exists() or not path.is_file():
        return ""
    try:
        content = path.read_text(encoding="utf-8", errors="ignore")
        return compute_content_hash(content)
    except Exception as e:
        logger.debug(f"[FILE_SYNC] Error reading file {path} for hash: {e}")
        return ""


# ═══════════════════════════════════════════════════════════════════
# 3. THREE-WAY MERGE ENGINE
# ═══════════════════════════════════════════════════════════════════

class ThreeWayMerger:
    """
    Line-based three-way merge across:
      BASE:           Baseline version originally read by Nova / loaded into editor
      EDITOR VERSION: Nova's / editor buffer proposed changes
      DISK VERSION:   External modifications that occurred on the filesystem

    Deterministic merge rules:
      - If DISK == BASE: no external change -> clean save of EDITOR.
      - If EDITOR == BASE: no editor change -> adopt DISK.
      - If EDITOR == DISK: identical changes -> clean save.
      - Non-overlapping changes: both modified different regions -> clean merge (preserves both!).
      - Overlapping changes: both modified the same lines -> mark CONFLICT, block blind overwrite!
    """

    @staticmethod
    def merge(base_content: str, editor_content: str, disk_content: str) -> MergeResult:
        base_norm = base_content.replace("\r\n", "\n")
        editor_norm = editor_content.replace("\r\n", "\n")
        disk_norm = disk_content.replace("\r\n", "\n")

        # Trivial cases
        if disk_norm == base_norm:
            return MergeResult(
                success=True,
                has_conflict=False,
                overlapping=False,
                merged_content=editor_norm,
                strategy_used="CLEAN_EDITOR_SAVE",
                details="No external disk modifications detected.",
            )

        if editor_norm == base_norm:
            return MergeResult(
                success=True,
                has_conflict=False,
                overlapping=False,
                merged_content=disk_norm,
                strategy_used="REFRESH_FROM_DISK",
                details="Editor buffer was unchanged; synchronized to disk.",
            )

        if editor_norm == disk_norm:
            return MergeResult(
                success=True,
                has_conflict=False,
                overlapping=False,
                merged_content=editor_norm,
                strategy_used="IDENTICAL_EDITS",
                details="Editor and disk modifications are identical.",
            )

        # Split into line arrays
        base_lines = base_norm.splitlines(keepends=True)
        editor_lines = editor_norm.splitlines(keepends=True)
        disk_lines = disk_norm.splitlines(keepends=True)

        # Build opcodes against base
        sm_editor = difflib.SequenceMatcher(None, base_lines, editor_lines)
        sm_disk = difflib.SequenceMatcher(None, base_lines, disk_lines)

        editor_ops = sm_editor.get_opcodes()
        disk_ops = sm_disk.get_opcodes()

        # Check for overlapping edit regions in base lines
        editor_edits = [(b1, b2, editor_lines[e1:e2]) for tag, b1, b2, e1, e2 in editor_ops if tag != "equal"]
        disk_edits = [(b1, b2, disk_lines[d1:d2]) for tag, b1, b2, d1, d2 in disk_ops if tag != "equal"]

        conflicts: List[ConflictHunk] = []
        for eb1, eb2, elines in editor_edits:
            for db1, db2, dlines in disk_edits:
                # Overlap condition: ranges [eb1, eb2) and [db1, db2) intersect
                # or insertions at exact same point (eb1 == eb2 == db1 == db2)
                is_overlap = False
                if eb1 == eb2 and db1 == db2:
                    if eb1 == db1:
                        is_overlap = True
                else:
                    is_overlap = max(eb1, db1) < min(eb2, db2)

                if is_overlap:
                    if elines != dlines:
                        conflicts.append(ConflictHunk(
                            start_line=min(eb1, db1) + 1,
                            base_lines=base_lines[min(eb1, db1):max(eb2, db2)],
                            editor_lines=elines,
                            disk_lines=dlines,
                        ))

        if conflicts:
            # Overlapping conflict! DO NOT SILENTLY OVERWRITE
            return MergeResult(
                success=False,
                has_conflict=True,
                overlapping=True,
                merged_content="",
                conflict_hunks=conflicts,
                strategy_used="OVERLAPPING_CONFLICT_DETECTED",
                details=f"Overlapping modifications detected at line(s) {[c.start_line for c in conflicts]}.",
            )

        # Non-overlapping edits: apply both editor and disk edits onto base cleanly
        all_edits = []
        for eb1, eb2, elines in editor_edits:
            all_edits.append((eb1, eb2, elines, "editor"))
        for db1, db2, dlines in disk_edits:
            all_edits.append((db1, db2, dlines, "disk"))

        # Sort descending by base start line to apply replacements from bottom to top
        all_edits.sort(key=lambda x: (x[0], x[1]), reverse=True)

        result_lines = list(base_lines)
        for b1, b2, new_lines, _ in all_edits:
            result_lines[b1:b2] = new_lines

        merged_str = "".join(result_lines)
        return MergeResult(
            success=True,
            has_conflict=False,
            overlapping=False,
            merged_content=merged_str,
            strategy_used="THREE_WAY_CLEAN_MERGE",
            details="Successfully merged non-overlapping editor and disk changes without data loss.",
        )


# ═══════════════════════════════════════════════════════════════════
# 4. BOUNDED BACKUP MANAGER
# ═══════════════════════════════════════════════════════════════════

class BackupManager:
    """
    Creates bounded backups of files before high-risk overwrites.
    Guarantees no unbounded disk clutter by pruning to max_backups.
    """
    MAX_BACKUPS_PER_FILE = 5

    @classmethod
    def create_backup(cls, file_path: Union[str, Path]) -> Optional[str]:
        path = Path(file_path).resolve()
        if not path.exists() or not path.is_file():
            return None

        try:
            backup_dir = path.parent / ".nova_backups"
            backup_dir.mkdir(parents=True, exist_ok=True)

            timestamp = int(time.time() * 1000)
            backup_name = f"{path.name}.{timestamp}.nova-backup"
            backup_path = backup_dir / backup_name

            shutil.copy2(path, backup_path)
            logger.info(f"[BACKUP] Created safe recovery copy: {backup_path}")

            # Prune old backups
            cls._prune_backups(backup_dir, path.name)
            return str(backup_path)
        except Exception as e:
            logger.warning(f"[BACKUP] Could not create backup for {file_path}: {e}")
            return None

    @classmethod
    def _prune_backups(cls, backup_dir: Path, original_filename: str):
        try:
            pattern = f"{original_filename}.*.nova-backup"
            backups = sorted(backup_dir.glob(pattern), key=lambda p: p.stat().st_mtime)
            if len(backups) > cls.MAX_BACKUPS_PER_FILE:
                excess = backups[:-cls.MAX_BACKUPS_PER_FILE]
                for p in excess:
                    p.unlink(missing_ok=True)
                    logger.debug(f"[BACKUP] Pruned old backup: {p.name}")
        except Exception as e:
            logger.debug(f"[BACKUP] Pruning error: {e}")


# ═══════════════════════════════════════════════════════════════════
# 5. VS CODE & EDITOR SYNC HANDLER
# ═══════════════════════════════════════════════════════════════════

class VSCodeSyncHandler:
    """
    Handles VS Code window discovery, dirty buffer detection (●),
    and conflict dialog detection.
    """

    @staticmethod
    def find_vscode_window(file_path: Optional[str] = None, workspace: Optional[str] = None) -> Optional[Dict[str, Any]]:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            windows = wm.list_windows()
            
            # Match VS Code windows
            file_name = Path(file_path).name.lower() if file_path else ""
            workspace_name = Path(workspace).name.lower() if workspace else ""

            best_match = None
            for w in windows:
                title = (w.get("title") or "").lower()
                cls = (w.get("class") or "").lower()
                
                is_vscode = "visual studio code" in title or "code" in cls
                if not is_vscode:
                    continue

                # Prioritize file name in title
                if file_name and file_name in title:
                    return w
                if workspace_name and workspace_name in title:
                    best_match = w
                elif not best_match:
                    best_match = w

            return best_match
        except Exception as e:
            logger.debug(f"[VSCODE_SYNC] Window discovery error: {e}")
            return None

    @staticmethod
    def is_editor_buffer_dirty(window_info: Dict[str, Any], file_name: str) -> bool:
        """Checks if VS Code title contains dirty indicator '●' or '*' for this file."""
        title = window_info.get("title", "")
        # VS Code uses ● (U+25CF) for dirty tabs
        if "●" in title or "*" in title:
            if not file_name or file_name.lower() in title.lower():
                return True
        return False

    @staticmethod
    def detect_save_conflict_dialog() -> Optional[Dict[str, Any]]:
        """
        Detects if a VS Code save-conflict modal/dialog is active:
        'Failed to save ... The content of the file is newer.'
        """
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            for w in wm.list_windows():
                title = w.get("title", "").lower()
                if any(phrase in title for phrase in ("content of the file is newer", "failed to save", "save conflict", "compare your version")):
                    return w
            return None
        except Exception:
            return None


# ═══════════════════════════════════════════════════════════════════
# 6. LIFECYCLE-AWARE FILE WATCHER MANAGER
# ═══════════════════════════════════════════════════════════════════

class FileWatcherManager:
    """
    Lifecycle-aware file monitoring using lightweight stat/polling.
    Activates when file tasks start; shuts down when completed.
    Zero resource leaks.
    """

    def __init__(self, on_change_callback):
        self._callback = on_change_callback
        self._watched: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def watch(self, file_path: str):
        path = str(Path(file_path).resolve())
        with self._lock:
            p = Path(path)
            mtime = p.stat().st_mtime if p.exists() else 0.0
            size = p.stat().st_size if p.exists() else 0
            self._watched[path] = {
                "mtime": mtime,
                "size": size,
                "last_check": time.time(),
            }
            if not self._running:
                self._running = True
                self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="NovaFileWatcher")
                self._thread.start()

    def unwatch(self, file_path: str):
        path = str(Path(file_path).resolve())
        with self._lock:
            self._watched.pop(path, None)
            if not self._watched:
                self._running = False

    def clear(self):
        with self._lock:
            self._watched.clear()
            self._running = False

    def _poll_loop(self):
        while self._running:
            time.sleep(0.5)
            with self._lock:
                if not self._running or not self._watched:
                    break
                items = list(self._watched.items())

            for path_str, prev in items:
                p = Path(path_str)
                if not p.exists():
                    continue
                try:
                    stat = p.stat()
                    # Fast-path: mtime or size changed
                    if stat.st_mtime > prev["mtime"] or stat.st_size != prev["size"]:
                        with self._lock:
                            if path_str in self._watched:
                                self._watched[path_str]["mtime"] = stat.st_mtime
                                self._watched[path_str]["size"] = stat.st_size
                        # Trigger callback outside lock
                        try:
                            self._callback(path_str, stat.st_mtime, stat.st_size)
                        except Exception as cb_err:
                            logger.debug(f"[WATCHER] Callback error: {cb_err}")
                except Exception:
                    pass


# ═══════════════════════════════════════════════════════════════════
# 7. UNIFIED FILE SYNC MANAGER (CENTRAL COORDINATOR)
# ═══════════════════════════════════════════════════════════════════

class FileSyncManager:
    """
    Central Authoritative File Synchronization Controller for Nova.
    Integrates:
      - File state model
      - Preflight save safety check
      - Three-way merge
      - Bounded backups
      - Safe VS Code synchronization
      - Formatter change stabilization window
    """

    def __init__(self):
        self._states: Dict[str, FileStateModel] = {}
        self._lock = threading.RLock()
        self._watcher = FileWatcherManager(self._on_disk_changed)
        # Bounded window to recognize code formatters (1.2s post-save)
        self._recent_saves: Dict[str, float] = {}

    def _on_disk_changed(self, file_path: str, mtime: float, size: int):
        with self._lock:
            state = self._states.get(file_path)
            if not state:
                return

            # Check if this change is an automated post-save formatter adjustment
            last_save = self._recent_saves.get(file_path, 0.0)
            if time.time() - last_save < 1.5:
                logger.info(f"[FILE_SYNC] Post-save formatter modification recognized for {Path(file_path).name}")
                p = Path(file_path)
                state.disk_modified_time = mtime
                state.disk_size = size
                state.disk_hash = compute_file_hash(p)
                state.last_known_disk_hash = state.disk_hash
                state.conflict_state = FileConflictState.SYNCED
                return

            p = Path(file_path)
            curr_hash = compute_file_hash(p)
            if curr_hash != state.last_known_disk_hash:
                logger.warning(f"[FILE_SYNC] External disk modification detected for '{Path(file_path).name}'")
                state.disk_modified_time = mtime
                state.disk_size = size
                state.disk_hash = curr_hash
                state.external_change_detected = True
                state.conflict_state = FileConflictState.DISK_CHANGED

    def register_file(self, file_path: Union[str, Path], initial_content: Optional[str] = None) -> FileStateModel:
        """Registers or refreshes tracking for a file in the active task context."""
        path = Path(file_path).resolve()
        path_str = str(path)

        with self._lock:
            disk_exists = path.exists() and path.is_file()
            disk_mtime = path.stat().st_mtime if disk_exists else 0.0
            disk_size = path.stat().st_size if disk_exists else 0

            if initial_content is not None:
                content = initial_content
                content_hash = compute_content_hash(content)
            elif disk_exists:
                content = path.read_text(encoding="utf-8", errors="ignore")
                content_hash = compute_content_hash(content)
            else:
                content = ""
                content_hash = ""

            model = FileStateModel(
                file_path=path_str,
                disk_modified_time=disk_mtime,
                disk_size=disk_size,
                disk_hash=content_hash,
                last_read_hash=content_hash,
                last_read_content=content,
                last_known_disk_hash=content_hash,
                conflict_state=FileConflictState.SYNCED if disk_exists else FileConflictState.UNKNOWN,
            )

            # Check if VS Code has this file open
            win = VSCodeSyncHandler.find_vscode_window(path_str)
            if win:
                model.editor_open = True
                model.editor_window_hwnd = win.get("hwnd")
                model.editor_pid = win.get("pid")
                model.editor_buffer_modified = VSCodeSyncHandler.is_editor_buffer_dirty(win, path.name)

            self._states[path_str] = model
            self._watcher.watch(path_str)
            return model

    def get_state(self, file_path: Union[str, Path]) -> Optional[FileStateModel]:
        path_str = str(Path(file_path).resolve())
        with self._lock:
            return self._states.get(path_str)

    def preflight_save_check(
        self,
        file_path: Union[str, Path],
        proposed_content: str,
        base_content: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Critical pre-save safety check.
        Compares disk reality with known state before any file write.
        """
        path = Path(file_path).resolve()
        path_str = str(path)

        with self._lock:
            state = self._states.get(path_str)
            if not state:
                state = self.register_file(path)

            if not path.exists():
                return {
                    "safe_to_save": True,
                    "action": "CREATE_NEW",
                    "conflict": False,
                    "message": "File does not exist yet; safe to create.",
                }

            # Check current disk reality
            stat = path.stat()
            curr_disk_content = path.read_text(encoding="utf-8", errors="ignore")
            curr_disk_hash = compute_content_hash(curr_disk_content)

            # Baseline content
            base = base_content if base_content is not None else state.last_read_content
            base_hash = compute_content_hash(base)

            # 1. Has disk changed since baseline?
            disk_changed = (curr_disk_hash != base_hash)

            if not disk_changed:
                return {
                    "safe_to_save": True,
                    "action": "CLEAN_SAVE",
                    "conflict": False,
                    "message": "Disk matches baseline; safe to save.",
                }

            # 2. Disk changed externally! Check if proposed content is already identical to disk
            proposed_hash = compute_content_hash(proposed_content)
            if proposed_hash == curr_disk_hash:
                return {
                    "safe_to_save": True,
                    "action": "ALREADY_PERSISTED",
                    "conflict": False,
                    "message": "Proposed content already matches current disk state.",
                }

            # 3. External modification confirmed: run three-way merge analysis
            merge_res = ThreeWayMerger.merge(base, proposed_content, curr_disk_content)

            state.external_change_detected = True
            if merge_res.has_conflict or merge_res.overlapping:
                state.conflict_state = FileConflictState.CONFLICT
                return {
                    "safe_to_save": False,
                    "action": "CONFLICT_BLOCKED",
                    "conflict": True,
                    "overlapping": True,
                    "conflict_hunks": [asdict(h) for h in merge_res.conflict_hunks],
                    "message": f"Save blocked: external changes on disk conflict with proposed changes at line {[h.start_line for h in merge_res.conflict_hunks]}.",
                    "merge_result": merge_res,
                }
            else:
                state.conflict_state = FileConflictState.DISK_CHANGED
                return {
                    "safe_to_save": True,
                    "action": "SAFE_THREE_WAY_MERGE",
                    "conflict": False,
                    "overlapping": False,
                    "merged_content": merge_res.merged_content,
                    "message": "External changes detected, but non-overlapping. Can merge cleanly.",
                    "merge_result": merge_res,
                }

    def safe_write_file(
        self,
        file_path: Union[str, Path],
        content: str,
        base_content: Optional[str] = None,
        allow_merge: bool = True,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Authoritative safe write method.
        Guarantees NO blind overwrites of newer disk content.
        """
        path = Path(file_path).resolve()
        path_str = str(path)

        with self._lock:
            state = self._states.get(path_str) or self.register_file(path)
            state.last_save_attempt = time.time()
            state.conflict_state = FileConflictState.SAVING

            # Run preflight check
            preflight = self.preflight_save_check(path, content, base_content=base_content)

            final_content = content
            strategy_used = "DIRECT_SAVE"

            if preflight["conflict"] and not force:
                state.conflict_state = FileConflictState.CONFLICT
                logger.error(f"[FILE_SYNC] Save aborted for {path.name}: CONFLICT with external modifications.")
                return {
                    "success": False,
                    "path": path_str,
                    "error_code": "FILE_CONFLICT",
                    "conflict_state": FileConflictState.CONFLICT.value,
                    "blocked_by_conflict": True,
                    "message": preflight["message"],
                    "conflict_hunks": preflight.get("conflict_hunks", []),
                    "preflight": preflight,
                }

            if preflight.get("action") == "SAFE_THREE_WAY_MERGE" and allow_merge:
                # Merge non-overlapping changes cleanly
                final_content = preflight["merged_content"]
                strategy_used = "THREE_WAY_MERGE"
                logger.info(f"[FILE_SYNC] Applied 3-way merge cleanly for {path.name}")

            # Create safe bounded backup before overwrite if disk already existed
            backup_created = None
            if path.exists():
                backup_created = BackupManager.create_backup(path)

            try:
                # Atomically ensure parent directory exists
                path.parent.mkdir(parents=True, exist_ok=True)
                
                # Write UTF-8 to disk
                path.write_text(final_content, encoding="utf-8")

                # Deterministic Reality Verification: Read back from filesystem
                if not path.exists():
                    state.conflict_state = FileConflictState.SAVE_FAILED
                    return {"success": False, "path": path_str, "message": "Verification failed: file missing after write."}

                disk_verify = path.read_text(encoding="utf-8", errors="ignore")
                if disk_verify != final_content:
                    state.conflict_state = FileConflictState.SAVE_FAILED
                    return {"success": False, "path": path_str, "message": "Verification failed: disk content mismatch."}

                # Update state
                stat = path.stat()
                new_hash = compute_content_hash(final_content)
                state.disk_modified_time = stat.st_mtime
                state.disk_size = stat.st_size
                state.disk_hash = new_hash
                state.last_known_disk_hash = new_hash
                state.last_read_hash = new_hash
                state.last_read_content = final_content
                state.last_successful_save = time.time()
                state.external_change_detected = False
                state.conflict_state = FileConflictState.SAVED

                self._recent_saves[path_str] = time.time()

                logger.info(f"[FILE_SYNC] ✅ Safe save verified for {path.name} ({len(final_content)} chars, strategy={strategy_used})")
                return {
                    "success": True,
                    "path": path_str,
                    "message": f"File '{path.name}' saved and verified on disk.",
                    "strategy_used": strategy_used,
                    "backup_path": backup_created,
                    "conflict_state": FileConflictState.SAVED.value,
                    "verification": {"passed": True, "type": "FILE_CONTENT_MATCH"},
                }

            except PermissionError as pe:
                state.conflict_state = FileConflictState.SAVE_FAILED
                return {"success": False, "path": path_str, "message": f"Permission denied: {pe}", "requires_elevation": True}
            except Exception as e:
                state.conflict_state = FileConflictState.SAVE_FAILED
                logger.error(f"[FILE_SYNC] Write error on {path_str}: {e}", exc_info=True)
                return {"success": False, "path": path_str, "message": str(e)}

    def resolve_conflict(
        self,
        file_path: Union[str, Path],
        strategy: ConflictStrategy,
        custom_content: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolves an active conflict using the specified strategy."""
        path = Path(file_path).resolve()
        path_str = str(path)

        with self._lock:
            state = self._states.get(path_str)
            if not state:
                return {"success": False, "message": f"File '{path.name}' is not currently tracked."}

            if strategy == ConflictStrategy.REFRESH_FROM_DISK:
                if not path.exists():
                    return {"success": False, "message": "Disk file no longer exists."}
                disk_content = path.read_text(encoding="utf-8", errors="ignore")
                state.last_read_content = disk_content
                state.last_read_hash = compute_content_hash(disk_content)
                state.conflict_state = FileConflictState.SYNCED
                state.external_change_detected = False
                return {"success": True, "message": "Editor state refreshed from disk.", "content": disk_content}

            elif strategy == ConflictStrategy.PRESERVE_EDITOR:
                # High-risk overwrite: force editor version with backup
                if not custom_content:
                    return {"success": False, "message": "No editor content provided to preserve."}
                return self.safe_write_file(path, custom_content, force=True)

            elif strategy == ConflictStrategy.CREATE_BACKUP_COPY:
                backup = BackupManager.create_backup(path)
                return {"success": True, "backup_path": backup, "message": f"Safe backup created at {backup}"}

            elif strategy == ConflictStrategy.MERGE_THREE_WAY:
                if not custom_content:
                    return {"success": False, "message": "No editor content provided for merge."}
                disk_content = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""
                res = ThreeWayMerger.merge(state.last_read_content, custom_content, disk_content)
                if res.success:
                    return self.safe_write_file(path, res.merged_content, force=False)
                else:
                    return {
                        "success": False,
                        "conflict": True,
                        "conflict_hunks": [asdict(h) for h in res.conflict_hunks],
                        "message": "Three-way merge has overlapping conflicts.",
                    }

            elif strategy == ConflictStrategy.NEEDS_USER:
                state.conflict_state = FileConflictState.CONFLICT
                return {
                    "success": False,
                    "requires_user_decision": True,
                    "conflict_state": FileConflictState.CONFLICT.value,
                    "message": "Conflict requires manual user decision.",
                }

            return {"success": False, "message": f"Unsupported strategy: {strategy}"}

    def unregister_task_files(self, file_paths: Optional[List[str]] = None):
        """Clean up watchers and memory when tasks finish."""
        with self._lock:
            if file_paths:
                for fp in file_paths:
                    p_str = str(Path(fp).resolve())
                    self._watcher.unwatch(p_str)
                    self._states.pop(p_str, None)
            else:
                self._watcher.clear()
                self._states.clear()


# ── Global Singleton ───────────────────────────────────────────────
_global_file_sync_manager: Optional[FileSyncManager] = None
_sync_lock = threading.Lock()

def get_file_sync_manager() -> FileSyncManager:
    global _global_file_sync_manager
    if _global_file_sync_manager is None:
        with _sync_lock:
            if _global_file_sync_manager is None:
                _global_file_sync_manager = FileSyncManager()
    return _global_file_sync_manager
