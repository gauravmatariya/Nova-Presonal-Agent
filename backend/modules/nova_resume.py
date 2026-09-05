"""
NOVA Task Resume Engine & Persistent State Store
═══════════════════════════════════════════════════════════════════════
Step 6: Persistent context and reality-authoritative crash recovery.

Maintains persistent task DAGs, checkpoints, and execution states across
restarts or crashes. Never blindly trusts old memory:
  Checkpoints are cross-referenced with the real Windows environment
  (filesystem, processes, windows) before resuming execution.
"""

import os
import json
import time
import uuid
import psutil
import sqlite3
import logging
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple, Generator

logger = logging.getLogger("nova.resume")

_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).parent.parent))
_DB_PATH = _BACKEND_DIR / "nova_memory.db"
_JSON_TASKS_PATH = _BACKEND_DIR / "nova_tasks.json"


# ═══════════════════════════════════════════════════════════════════
# 1. PERSISTENT TASK STORE (SQLITE + ATOMIC JSON BACKUP)
# ═══════════════════════════════════════════════════════════════════

class TaskStore:
    """
    SQLite-backed store for TaskGraphs, execution states, and checkpoints.
    Mirrors to nova_tasks.json for human readability and portable backup.
    """

    def __init__(self, db_path: Path = _DB_PATH, json_path: Path = _JSON_TASKS_PATH):
        self._db_path = db_path
        self._json_path = json_path
        self._lock = threading.RLock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS persistent_tasks (
                        task_id      TEXT PRIMARY KEY,
                        goal         TEXT NOT NULL,
                        status       TEXT NOT NULL,
                        graph_json   TEXT NOT NULL,
                        created_at   REAL NOT NULL,
                        updated_at   REAL NOT NULL,
                        completed_at REAL
                    );

                    CREATE TABLE IF NOT EXISTS task_checkpoints (
                        checkpoint_id   TEXT PRIMARY KEY,
                        task_id         TEXT NOT NULL,
                        name            TEXT NOT NULL,
                        snapshot_json   TEXT NOT NULL,
                        created_at      REAL NOT NULL,
                        FOREIGN KEY (task_id) REFERENCES persistent_tasks(task_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_tasks_status ON persistent_tasks(status);
                    CREATE INDEX IF NOT EXISTS idx_tasks_updated ON persistent_tasks(updated_at);
                    CREATE INDEX IF NOT EXISTS idx_checkpoints_task ON task_checkpoints(task_id);
                """)
                conn.commit()
            finally:
                conn.close()

    def save_task(self, task_id: str, goal: str, status: str, graph_dict: Dict[str, Any]):
        now = time.time()
        with self._lock:
            conn = self._get_conn()
            try:
                graph_json = json.dumps(graph_dict)
                conn.execute("""
                    INSERT INTO persistent_tasks (task_id, goal, status, graph_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        goal = excluded.goal,
                        status = excluded.status,
                        graph_json = excluded.graph_json,
                        updated_at = excluded.updated_at
                """, (task_id, goal, status, graph_json, now, now))
                conn.commit()
                self._sync_to_json(conn)
            finally:
                conn.close()

    def update_status(self, task_id: str, status: str):
        now = time.time()
        completed_at = now if status in ("COMPLETED", "SUCCESS", "FAILED", "CANCELLED") else None
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                    UPDATE persistent_tasks
                    SET status = ?, updated_at = ?, completed_at = COALESCE(?, completed_at)
                    WHERE task_id = ?
                """, (status, now, completed_at, task_id))
                conn.commit()
                self._sync_to_json(conn)
            finally:
                conn.close()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            try:
                conn = self._get_conn()
                try:
                    row = conn.execute("SELECT * FROM persistent_tasks WHERE task_id = ?", (task_id,)).fetchone()
                    if not row:
                        return None
                    return {
                        "task_id":      row["task_id"],
                        "goal":         row["goal"],
                        "status":       row["status"],
                        "graph":        json.loads(row["graph_json"]),
                        "created_at":   row["created_at"],
                        "updated_at":   row["updated_at"],
                        "completed_at": row["completed_at"],
                    }
                finally:
                    conn.close()
            except Exception as e:
                logger.error(f"[MEMORY_PERSISTENCE_ERROR] Failed to query task {task_id} from SQLite: {e}")
                return self._get_task_from_json(task_id)

    def _get_task_from_json(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Fallback to read task from JSON backup if SQLite is corrupted or unavailable."""
        try:
            if self._json_path.exists():
                with open(self._json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for t in data.get("tasks", []):
                        if t.get("task_id") == task_id:
                            return {
                                "task_id": t["task_id"],
                                "goal": t.get("goal", ""),
                                "status": t.get("status", "INTERRUPTED"),
                                "graph": t.get("graph", {"nodes": {}, "order": []}),
                                "created_at": t.get("created_at", time.time()),
                                "updated_at": t.get("updated_at", time.time()),
                                "completed_at": t.get("completed_at"),
                            }
        except Exception as err:
            logger.error(f"[MEMORY_PERSISTENCE_ERROR] JSON fallback read failed for {task_id}: {err}")
        return None

    def get_active_tasks(self) -> List[Dict[str, Any]]:
        with self._lock:
            try:
                conn = self._get_conn()
                try:
                    rows = conn.execute("SELECT * FROM persistent_tasks WHERE status = 'ACTIVE' ORDER BY updated_at DESC").fetchall()
                    return [{
                        "task_id": r["task_id"], "goal": r["goal"], "status": r["status"],
                        "graph": json.loads(r["graph_json"]), "updated_at": r["updated_at"]
                    } for r in rows]
                finally:
                    conn.close()
            except Exception as e:
                logger.error(f"[MEMORY_PERSISTENCE_ERROR] Failed to get active tasks from SQLite: {e}")
                return self._get_tasks_from_json(status_filter=["ACTIVE"])

    def get_interrupted_tasks(self) -> List[Dict[str, Any]]:
        """Returns tasks that were left running or marked INTERRUPTED."""
        with self._lock:
            try:
                conn = self._get_conn()
                try:
                    rows = conn.execute(
                        "SELECT * FROM persistent_tasks WHERE status IN ('ACTIVE', 'INTERRUPTED', 'RUNNING') ORDER BY updated_at DESC"
                    ).fetchall()
                    return [{
                        "task_id": r["task_id"], "goal": r["goal"], "status": r["status"],
                        "graph": json.loads(r["graph_json"]), "updated_at": r["updated_at"]
                    } for r in rows]
                finally:
                    conn.close()
            except Exception as e:
                logger.error(f"[MEMORY_PERSISTENCE_ERROR] Failed to get interrupted tasks from SQLite: {e}")
                return self._get_tasks_from_json(status_filter=["ACTIVE", "INTERRUPTED", "RUNNING"])

    def _get_tasks_from_json(self, status_filter: List[str]) -> List[Dict[str, Any]]:
        try:
            if self._json_path.exists():
                with open(self._json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return [
                        {
                            "task_id": t["task_id"], "goal": t.get("goal", ""),
                            "status": t.get("status", "INTERRUPTED"),
                            "graph": t.get("graph", {"nodes": {}, "order": []}),
                            "updated_at": t.get("updated_at", time.time())
                        }
                        for t in data.get("tasks", [])
                        if t.get("status") in status_filter
                    ]
        except Exception as err:
            logger.error(f"[MEMORY_PERSISTENCE_ERROR] Failed to read tasks from JSON backup: {err}")
        return []

    def save_checkpoint(self, task_id: str, name: str, snapshot_dict: Dict[str, Any]) -> str:
        now = time.time()
        checkpoint_id = f"cp_{task_id}_{name}_{int(now)}"
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                    INSERT INTO task_checkpoints (checkpoint_id, task_id, name, snapshot_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(checkpoint_id) DO UPDATE SET
                        snapshot_json = excluded.snapshot_json,
                        created_at = excluded.created_at
                """, (checkpoint_id, task_id, name, json.dumps(snapshot_dict), now))
                conn.commit()
                self._sync_to_json(conn)
                return checkpoint_id
            finally:
                conn.close()

    def get_checkpoints(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM task_checkpoints WHERE task_id = ? ORDER BY created_at DESC",
                    (task_id,)
                ).fetchall()
                return [{
                    "checkpoint_id": r["checkpoint_id"],
                    "task_id":       r["task_id"],
                    "name":          r["name"],
                    "snapshot":      json.loads(r["snapshot_json"]),
                    "created_at":    r["created_at"],
                } for r in rows]
            finally:
                conn.close()

    def get_latest_checkpoint(self, task_id: str) -> Optional[Dict[str, Any]]:
        cps = self.get_checkpoints(task_id)
        return cps[0] if cps else None

    def _sync_to_json(self, conn: sqlite3.Connection):
        """Atomic dump of persistent tasks and checkpoints to JSON backup."""
        try:
            tasks_rows = conn.execute("SELECT * FROM persistent_tasks ORDER BY updated_at DESC LIMIT 50").fetchall()
            data = []
            for tr in tasks_rows:
                tid = tr["task_id"]
                cp_rows = conn.execute("SELECT * FROM task_checkpoints WHERE task_id = ? ORDER BY created_at ASC", (tid,)).fetchall()
                data.append({
                    "task_id":      tid,
                    "goal":         tr["goal"],
                    "status":       tr["status"],
                    "created_at":   tr["created_at"],
                    "updated_at":   tr["updated_at"],
                    "completed_at": tr["completed_at"],
                    "checkpoints": [
                        {"name": c["name"], "created_at": c["created_at"]}
                        for c in cp_rows
                    ]
                })
            # Atomic write
            tmp = self._json_path.with_suffix(f".tmp_{int(time.time() * 1000)}")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": "2.0", "tasks": data}, f, indent=2)
            try:
                tmp.replace(self._json_path)
            except (PermissionError, OSError):
                import shutil
                try:
                    shutil.copyfile(str(tmp), str(self._json_path))
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
        except Exception as e:
            logger.warning(f"[RESUME] Failed to sync tasks to JSON: {e}")


# ═══════════════════════════════════════════════════════════════════
# 2. RESUME MANAGER (REALITY-AUTHORITATIVE CHECKPOINT VALIDATION)
# ═══════════════════════════════════════════════════════════════════

class ResumeManager:
    """
    Authoritative recovery and checkpoint validation engine.
    Ensures that tasks resuming after crash or restart are tested against
    real OS state before executing.
    """

    def __init__(self, task_store: Optional[TaskStore] = None):
        self.task_store = task_store or TaskStore()
        self._lock = threading.RLock()
        logger.info("[RESUME] ResumeManager initialized")

    def save_checkpoint(self, task_id: str, checkpoint_name: str, state: Dict[str, Any]) -> str:
        """Saves a checkpoint snapshot for a task."""
        return self.task_store.save_checkpoint(task_id, checkpoint_name, state)

    def load_task(self, task_id: str):
        """Loads a TaskGraph from the persistent store."""
        task_data = self.task_store.get_task(task_id)
        if not task_data:
            return None
        from modules.nova_orchestrator import TaskGraph
        return TaskGraph.from_dict(task_data["graph"])

    def validate_checkpoint(self, checkpoint: Dict[str, Any], reality_check: bool = True) -> Dict[str, Any]:
        """
        Deeply validates whether a saved checkpoint snapshot remains physically true on Windows.
        Checks:
          • Filesystem: do directories and files in the snapshot still exist?
          • Processes: if an app/process was verified running, is it still running?
          • Stale State: if reality diverges from stored state, marks checkpoint stale.
        """
        if not checkpoint:
            return {"is_valid": False, "is_stale": True, "reason": "Empty checkpoint", "discrepancies": ["No snapshot"]}

        snapshot = checkpoint.get("snapshot") if "snapshot" in checkpoint else checkpoint
        ctx = snapshot.get("context", {})
        discrepancies = []

        if reality_check:
            # 1. Check folders
            folder = ctx.get("current_folder") or ctx.get("last_folder")
            if folder:
                folder_p = Path(folder)
                if not folder_p.exists() or not folder_p.is_dir():
                    discrepancies.append(f"Folder '{folder}' does not exist on filesystem")

            # 2. Check files
            file_path = ctx.get("current_file") or ctx.get("last_file")
            if file_path:
                file_p = Path(file_path)
                if not file_p.exists() or not file_p.is_file():
                    discrepancies.append(f"File '{file_path}' does not exist on filesystem")
                else:
                    rec_size = snapshot.get("file_size") or ctx.get("file_size")
                    if rec_size is not None:
                        actual_size = file_p.stat().st_size
                        if actual_size != rec_size:
                            discrepancies.append(f"File '{file_path}' size altered (expected {rec_size}, found {actual_size})")

            # 3. Check processes if active application or PID was recorded
            current_pid = ctx.get("current_pid") or snapshot.get("current_pid")
            if current_pid:
                try:
                    if not psutil.pid_exists(int(current_pid)):
                        discrepancies.append(f"Process PID {current_pid} recorded active but is no longer running")
                except Exception:
                    pass

            proc_name = ctx.get("current_process")
            if proc_name and not current_pid:
                running_procs = {p.name().lower() for p in psutil.process_iter(['name'])}
                if proc_name.lower() not in running_procs and not any(proc_name.lower() in p for p in running_procs):
                    discrepancies.append(f"Process '{proc_name}' was recorded active but is no longer running")

        is_stale = len(discrepancies) > 0
        return {
            "is_valid": not is_stale,
            "is_stale": is_stale,
            "discrepancies": discrepancies,
            "context": ctx,
            "completed_nodes": snapshot.get("completed_nodes", []),
            "checkpoint_name": snapshot.get("checkpoint_name") or checkpoint.get("name", "unnamed"),
            "timestamp": snapshot.get("timestamp") or checkpoint.get("created_at", time.time())
        }

    def determine_resume_point(self, task_id: str) -> Dict[str, Any]:
        """
        Calculates safe resume point by cross-referencing task DAG nodes against reality.
        Returns:
          • resume_node_id: first node needing execution
          • verified_completed: list of node IDs confirmed done
          • needs_user: True if state is corrupted or ambiguous
          • safe_to_resume: True if verified
        """
        task_data = self.task_store.get_task(task_id)
        if not task_data:
            return {"safe_to_resume": False, "reason": "Task not found in store"}

        graph_dict = task_data["graph"]
        nodes_dict = graph_dict.get("nodes", {})
        order = graph_dict.get("order", list(nodes_dict.keys()))

        latest_cp = self.task_store.get_latest_checkpoint(task_id)
        val = self.validate_checkpoint(latest_cp) if latest_cp else {"is_valid": True, "completed_nodes": []}

        if latest_cp and val["is_stale"]:
            logger.warning(f"[RESUME] Checkpoint for task {task_id} is stale: {val['discrepancies']}")
            return {
                "safe_to_resume": False,
                "needs_user": True,
                "reason": "Checkpoint is stale: physical OS reality changed",
                "discrepancies": val["discrepancies"],
                "latest_checkpoint": val
            }

        verified_completed = set(val.get("completed_nodes", []))
        resume_node_id = None
        pending_nodes = []

        for nid in order:
            node = nodes_dict.get(nid, {})
            node_status = node.get("status")
            if nid in verified_completed or node_status == "SUCCESS":
                verified_completed.add(nid)
            else:
                if not resume_node_id:
                    resume_node_id = nid
                pending_nodes.append(nid)

        return {
            "safe_to_resume": True,
            "task_id": task_id,
            "goal": task_data["goal"],
            "resume_node_id": resume_node_id,
            "verified_completed": list(verified_completed),
            "pending_nodes": pending_nodes,
            "checkpoint_validation": val
        }

    def restore_context(self, task_id: str) -> Dict[str, Any]:
        """Restores working memory from the latest valid checkpoint of the task."""
        from modules.memory import get_memory_manager
        latest_cp = self.task_store.get_latest_checkpoint(task_id)
        if not latest_cp:
            return {}

        snapshot = latest_cp.get("snapshot", {})
        ctx = snapshot.get("context", {})
        if ctx:
            mm = get_memory_manager()
            mm.update_working_context(ctx, task_id=task_id)
            logger.info(f"[RESUME] Restored working context for task '{task_id}' from checkpoint '{latest_cp.get('name')}'")
        return ctx

    def resume_task(self, task_id: str) -> Generator[Dict[str, Any], None, None]:
        """
        Resumes execution of an interrupted task.
        Performs reality validation, restores context, and continues the DAG.
        """
        analysis = self.determine_resume_point(task_id)
        if not analysis.get("safe_to_resume"):
            yield {
                "type": "error",
                "error": f"Task cannot be safely resumed: {analysis.get('reason')}",
                "analysis": analysis
            }
            yield {"type": "sentence", "text": "Boss, task resume karne se pehle system state change ho chuka hai. Manually check karna hoga."}
            return

        # Restore working context
        self.restore_context(task_id)

        # Load graph
        graph = self.load_task(task_id)
        if not graph:
            yield {"type": "error", "error": f"Failed to load task graph for {task_id}"}
            return

        # Mark completed nodes and reset interrupted/paused nodes
        completed_set = set(analysis.get("verified_completed", []))
        for nid, node in graph.nodes.items():
            if nid in completed_set:
                node.status = "SUCCESS"
            elif node.status in ("RUNNING", "PAUSED", "WAITING"):
                node.status = "READY" if not node.dependencies or all(d in completed_set for d in node.dependencies) else "PENDING"

        yield {
            "type": "sentence",
            "text": f"Boss, interrupted task '{task_id}' ko resume kar rahi hoon..."
        }

        from modules.nova_orchestrator import get_orchestrator
        orch = get_orchestrator()
        self.task_store.update_status(task_id, "ACTIVE")
        yield from orch.execute_graph(graph)

        # Update final status
        final_summary = graph.summary()
        final_status = "COMPLETED" if final_summary["failed"] == 0 and final_summary["blocked"] == 0 else "FAILED"
        self.task_store.update_status(task_id, final_status)

    def abandon_task(self, task_id: str):
        """Marks a task as abandoned/cancelled."""
        self.task_store.update_status(task_id, "CANCELLED")
        from modules.memory import get_memory_manager
        get_memory_manager().working_memory.remove_task(task_id)
        logger.info(f"[RESUME] Abandoned task '{task_id}'")

    def detect_interrupted_tasks_on_startup(self) -> List[Dict[str, Any]]:
        """Scans on startup for tasks that were interrupted by crash or restart."""
        interrupted = self.task_store.get_interrupted_tasks()
        if interrupted:
            logger.info(f"[RESUME] Found {len(interrupted)} interrupted tasks on startup")
        return interrupted


    def classify_resume_safety(self, task_id: str) -> Dict[str, Any]:
        """
        Section 50 Startup Resume Policy:
        Distinguishes SAFE TO RESUME tasks from tasks that REQUIRE USER confirmation.
        Safe: file analysis, code test, read-only operations, queries.
        Requires User: sending emails/messages, deletion, purchasing, mass filesystem mutations.
        """
        task_data = self.task_store.get_task(task_id)
        if not task_data:
            return {"task_id": task_id, "is_safe": False, "policy": "REQUIRES_USER", "reason": "Task data not found"}

        goal = task_data.get("goal", "").lower()
        graph = task_data.get("graph", {})
        nodes = graph.get("nodes", {})

        high_impact_keywords = ["delete", "remove", "wipe", "format", "erase", "send", "submit", "pay", "buy", "purchase", "transfer", "destroy"]

        if any(hk in goal for hk in high_impact_keywords):
            return {
                "task_id": task_id,
                "is_safe": False,
                "policy": "REQUIRES_USER",
                "reason": f"Goal contains high-impact operation: '{goal}'"
            }

        for nid, node in nodes.items():
            tool = (node.get("tool") or "").lower()
            desc = (node.get("description") or "").lower()
            params = json.dumps(node.get("params") or node.get("arguments") or {}).lower()
            status = node.get("status")

            if status not in ("SUCCESS", "COMPLETED", "SKIPPED"):
                if any(hk in tool or hk in desc or hk in params for hk in high_impact_keywords):
                    return {
                        "task_id": task_id,
                        "is_safe": False,
                        "policy": "REQUIRES_USER",
                        "reason": f"Pending node '{nid}' involves high-impact action ({tool or desc})"
                    }

        return {
            "task_id": task_id,
            "is_safe": True,
            "policy": "SAFE_TO_RESUME",
            "reason": "Task contains only safe, idempotent or read-only operations"
        }

    # Canonical aliases
    saveCheckpoint = save_checkpoint
    loadTask = load_task
    restoreContext = restore_context
    validateCheckpoint = validate_checkpoint
    determineResumePoint = determine_resume_point
    findResumePoint = determine_resume_point
    resumeTask = resume_task
    abandonTask = abandon_task


# ── Global Singleton Access ────────────────────────────────────────

_resume_manager_instance: Optional[ResumeManager] = None

def get_resume_manager() -> ResumeManager:
    global _resume_manager_instance
    if _resume_manager_instance is None:
        _resume_manager_instance = ResumeManager()
    return _resume_manager_instance
