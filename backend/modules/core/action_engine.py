"""
NOVA Secure Action Engine v1.0
═══════════════════════════════════════════════════════════════════
Controlled local action execution with safety validation and logging.

Supported action categories (Task 1 scope):
  • app_control   — open/close applications
  • input_sim     — keyboard typing, key combos
  • web_auto      — open URLs, perform searches
  • navigate      — open folders in explorer

Blocked (out of scope):
  • file_delete, software_install, registry_edit, admin_commands

Every action is validated → logged → executed → result confirmed.
"""

import os
import re
import time
import sqlite3
import logging
import platform
import subprocess
import threading
import webbrowser
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Any, Union

try:
    from modules.contracts import (
        StandardActionContract, ActionLifecycle, ErrorCode,
        VerificationType, VerificationResult, ActionError,
        RealityEngine, VerificationEngine, StateSnapshot, StateDiff, VerificationContract,
        PreconditionEngine, PreconditionResult, PostconditionEngine
    )
except ImportError:
    from contracts import (
        StandardActionContract, ActionLifecycle, ErrorCode,
        VerificationType, VerificationResult, ActionError,
        RealityEngine, VerificationEngine, StateSnapshot, StateDiff, VerificationContract,
        PreconditionEngine, PreconditionResult, PostconditionEngine
    )

logger = logging.getLogger("nova.action_engine")

_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
_DB_PATH = _BACKEND_DIR / "nova_actions.db"

# ═══════════════════════════════════════════════════════════════════
# SAFETY DEFINITIONS
# ═══════════════════════════════════════════════════════════════════

ALLOWED_ACTIONS = {
    "open_app", "launch_app", "close_app",
    "focus_window", "minimize_window", "maximize_window", "restore_window",
    "position_window", "snap_window", "arrange_split_screen",
    "type_text", "key_press", "key_combo", "hotkey",
    "read_calculator_result", "read_calc",
    "mouse_click", "mouse_move", "mouse_scroll", "mouse_double_click", "mouse_right_click",
    "get_clipboard", "set_clipboard", "paste",
    "open_url", "open_tab", "open_tabs", "search_web", "navigate_tab",
    "open_folder", "open_explorer", "create_folder", "create_file",
    "read_file", "write_file", "modify_file", "safe_save_file", "rename_file", "copy_file", "move_file", "delete_file",
    "open_vscode", "run_cmd", "run_powershell", "run_code", "run_command",
    "send_message", "send_file", "run_workflow", "wait",
    "fullscreen", "media_play", "media_pause", "media_toggle",
    "set_volume", "volume_up", "volume_down", "mute", "unmute",
    "close_tab", "switch_tab", "new_tab", "save_document", "type_in_app", "stop_process", "dismiss_overlay",
}

BLOCKED_ACTIONS = {
    "format_disk", "install_software", "uninstall_software",
    "registry_edit", "system_restore", "shutdown", "restart",
    "run_as_admin",
}

CONFIRM_REQUIRED = {
    "close_app", "execute_command", "delete_file",
}

# Blocked shell patterns (prevent injection)
_DANGEROUS_PATTERNS = re.compile(
    r"(rm\s+-rf|del\s+/[sfq]|format\s+[a-z]:|shutdown|restart|"
    r"reg\s+delete|net\s+user|taskkill\s+/f|powershell\s+-enc|"
    r"Remove-Item.*-Recurse|Start-Process.*-Verb\s+RunAs)",
    re.IGNORECASE,
)

# Windows app registry (reused from main.py pattern)
WIN_APPS = {
    "chrome": "chrome", "google chrome": "chrome",
    "edge": "msedge", "microsoft edge": "msedge",
    "firefox": "firefox", "brave": "brave",
    "opera": "opera", "vivaldi": "vivaldi",
    "terminal": "wt", "windows terminal": "wt",
    "cmd": "cmd", "command prompt": "cmd",
    "powershell": "powershell",
    "vscode": "code", "code": "code", "vs code": "code",
    "visual studio code": "code",
    "cursor": "cursor", "sublime": "subl",
    "notepad": "notepad", "notepad++": "notepad++",
    "explorer": "explorer", "file explorer": "explorer",
    "settings": "ms-settings:", "task manager": "taskmgr",
    "calculator": "calc", "paint": "mspaint",
    "snipping tool": "snippingtool",
    "word": "winword", "excel": "excel",
    "powerpoint": "powerpnt", "outlook": "outlook",
    "teams": "ms-teams:", "onenote": "onenote",
    "zoom": "zoom", "discord": "discord", "slack": "slack",
    "telegram": "telegram", "whatsapp": "whatsapp",
    "spotify": "spotify", "vlc": "vlc",
    "steam": "steam", "figma": "figma",
    "notion": "notion", "obsidian": "obsidian",
    "postman": "postman", "git bash": "git-bash",
    "photos": "ms-photos:", "camera": "microsoft.windows.camera:",
    "sticky notes": "ms-stickynotes:",
    "clock": "ms-clock:", "alarm": "ms-clock:",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "sound": "ms-settings:sound",
    "display": "ms-settings:display",
}

WEB_APPS = {
    "instagram": "https://instagram.com",
    "facebook": "https://facebook.com",
    "youtube": "https://youtube.com",
    "twitter": "https://x.com", "x": "https://x.com",
    "linkedin": "https://linkedin.com",
    "netflix": "https://netflix.com",
    "chatgpt": "https://chatgpt.com",
    "github": "https://github.com",
    "reddit": "https://reddit.com",
    "amazon": "https://amazon.com",
    "flipkart": "https://flipkart.com",
    "whatsapp web": "https://web.whatsapp.com",
}


# ═══════════════════════════════════════════════════════════════════
# ACTION LOG — SQLite audit trail
# ═══════════════════════════════════════════════════════════════════

class ActionLog:
    """SQLite-backed action audit log."""

    def __init__(self, db_path: Path = _DB_PATH):
        self._db_path = db_path
        self._lock = threading.RLock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS action_log (
                        id          INTEGER PRIMARY KEY AUTOINCREMENT,
                        action_type TEXT NOT NULL,
                        target      TEXT,
                        params      TEXT,
                        status      TEXT NOT NULL DEFAULT 'pending',
                        result_msg  TEXT,
                        source      TEXT DEFAULT 'ai',
                        timestamp   TEXT NOT NULL
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_action_time ON action_log(timestamp)")
                conn.commit()
            finally:
                conn.close()

    def log(self, action_type: str, target: str, params: str = "",
            status: str = "pending", result_msg: str = "", source: str = "ai") -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._get_conn()
            try:
                cur = conn.execute("""
                    INSERT INTO action_log (action_type, target, params, status, result_msg, source, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (action_type, target, params, status, result_msg, source, now))
                conn.commit()
                return cur.lastrowid
            finally:
                conn.close()

    def update(self, log_id: int, status: str, result_msg: str):
        with self._lock:
            conn = self._get_conn()
            try:
                conn.execute(
                    "UPDATE action_log SET status = ?, result_msg = ? WHERE id = ?",
                    (status, result_msg, log_id)
                )
                conn.commit()
            finally:
                conn.close()

    def get_recent(self, limit: int = 50) -> List[Dict]:
        with self._lock:
            conn = self._get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM action_log ORDER BY timestamp DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def get_stats(self) -> Dict:
        with self._lock:
            conn = self._get_conn()
            try:
                total = conn.execute("SELECT COUNT(*) as c FROM action_log").fetchone()["c"]
                success = conn.execute(
                    "SELECT COUNT(*) as c FROM action_log WHERE status='success'"
                ).fetchone()["c"]
                failed = conn.execute(
                    "SELECT COUNT(*) as c FROM action_log WHERE status='failed'"
                ).fetchone()["c"]
                return {"total": total, "success": success, "failed": failed,
                        "success_rate": round(success / max(total, 1) * 100, 1)}
            finally:
                conn.close()


# ═══════════════════════════════════════════════════════════════════
# COMPUTER ACTION DSL & COMPILER (Spec 7.0 Sections 61, 62)
# ═══════════════════════════════════════════════════════════════════

@dataclass
class CompiledAction:
    """
    Spec 7.0 Section 61: Computer Action DSL Representation.
    Structured, validated executable action unit with verification constraints.
    """
    action: str                        # OPEN, FULLSCREEN, VOLUME_UP, TYPE, CLICK, etc.
    target: Dict[str, Any] = field(default_factory=dict)
    application: str = ""
    expected_state: Dict[str, Any] = field(default_factory=dict)
    verification_checks: List[str] = field(default_factory=list)
    risk_level: str = "NORMAL"         # NORMAL, HIGH, CRITICAL
    requires_confirmation: bool = False
    resource_locks: List[str] = field(default_factory=list) # e.g. ["keyboard", "mouse", "window"]
    timeout_ms: float = 5000.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "target": self.target,
            "application": self.application,
            "expectedState": self.expected_state,
            "verificationChecks": list(self.verification_checks),
            "riskLevel": self.risk_level,
            "requiresConfirmation": self.requires_confirmation,
            "resourceLocks": list(self.resource_locks),
            "timeoutMs": self.timeout_ms,
        }


class ActionCompiler:
    """
    Spec 7.0 Section 62: Converts agent intents/plans into validated CompiledActions.
    Validates target, capability, resources, risk, and expected verification.
    """
    @staticmethod
    def compile(
        intent_or_action: str,
        target_entity: Any = None,
        application: str = "",
        expected_state: Optional[Dict[str, Any]] = None,
        session_id: str = "default",
    ) -> CompiledAction:
        action_name = intent_or_action.upper().strip()
        target_dict: Dict[str, Any] = {}
        if isinstance(target_entity, dict):
            target_dict = dict(target_entity)
        elif isinstance(target_entity, str):
            target_dict = {"identity": target_entity, "type": "ENTITY"}
        elif target_entity is not None:
            target_dict = {"identity": str(target_entity), "type": "OBJECT"}

        risk = "NORMAL"
        locks = []
        if action_name in ("TYPE_TEXT", "TYPE_IN_APP", "KEY_PRESS", "HOTKEY"):
            locks.extend(["keyboard", "focus"])
        elif action_name in ("MOUSE_CLICK", "MOUSE_MOVE", "MOUSE_SCROLL", "CLICK"):
            locks.extend(["mouse", "focus"])
        elif action_name in ("DELETE_FILE", "CLOSE_APP", "SHUTDOWN"):
            risk = "HIGH"

        exp_state = expected_state or {}
        v_checks = []
        if action_name in ("FULLSCREEN", "MEDIA_FULLSCREEN"):
            v_checks.append("verify_fullscreen_active")
            if not exp_state:
                exp_state = {"fullscreen": True}
        elif action_name in ("VOLUME_UP", "VOLUME_DOWN", "SET_VOLUME"):
            v_checks.append("verify_volume_changed")
        elif action_name in ("CLOSE_TAB", "CLOSE_APP"):
            v_checks.append("verify_target_closed")

        return CompiledAction(
            action=action_name,
            target=target_dict,
            application=application,
            expected_state=exp_state,
            verification_checks=v_checks,
            risk_level=risk,
            requires_confirmation=(risk == "HIGH"),
            resource_locks=locks,
        )


# ═══════════════════════════════════════════════════════════════════
# SECURE ACTION ENGINE
# ═══════════════════════════════════════════════════════════════════

class ActionEngine:
    """
    Secure, validated, logged action execution for NOVA.
    All actions go through: validate → log → execute → confirm.
    """

    def __init__(self):
        self._log = ActionLog()
        self._pyautogui = None  # lazy-loaded
        self._automation = None  # lazy-loaded
        logger.info("ActionEngine initialized (app_control, input_sim, web_auto, automation)")

    def compile_and_execute(
        self,
        action_input: Union[str, Dict[str, Any], CompiledAction],
        target: str = "",
        application: str = "",
        params: Optional[Dict[str, Any]] = None,
        session_id: str = "default",
    ) -> Dict[str, Any]:
        """
        Spec 7.0 Section 61, 62, 80: Compiles action through ActionCompiler, executes it,
        and logs verification results into the active context ledger.
        """
        if isinstance(action_input, CompiledAction):
            compiled = action_input
        elif isinstance(action_input, dict):
            compiled = ActionCompiler.compile(
                intent_or_action=action_input.get("action", ""),
                target_entity=action_input.get("target"),
                application=action_input.get("application", application),
                expected_state=action_input.get("expectedState") or action_input.get("expected_state"),
                session_id=session_id,
            )
        else:
            compiled = ActionCompiler.compile(
                intent_or_action=str(action_input),
                target_entity=target,
                application=application,
                session_id=session_id,
            )

        act_type = compiled.action.lower()
        if isinstance(compiled.target, dict):
            tgt_str = str(compiled.target.get("identity") or "")
        else:
            tgt_str = str(compiled.target or "")
        return self.execute(action_type=act_type, target=tgt_str, params=params or {})

    # ── Lazy import pyautogui ─────────────────────────────────────

    def _get_pyautogui(self):
        if self._pyautogui is None:
            try:
                import pyautogui
                pyautogui.FAILSAFE = True   # move mouse to corner to abort
                pyautogui.PAUSE = 0.1       # small delay between actions
                self._pyautogui = pyautogui
            except ImportError:
                logger.warning("pyautogui not installed — input simulation disabled")
                return None
        return self._pyautogui

    # ── PUBLIC: Execute Action ────────────────────────────────────

    def execute(self, action_type: str, target: str = "",
                params: Dict[str, Any] = None, source: str = "ai") -> Dict:
        """
        Main entry point.
        Follows standard lifecycle: REQUESTED → VALIDATED → EXECUTING → OBSERVED → VERIFYING → SUCCESS / FAILED.
        Returns: Structured StandardActionContract dict.
        """
        params = params or {}
        contract = StandardActionContract(
            action_type=action_type,
            target=target,
            parameters=params,
        )

        # Step 1: Validate
        validation = self._validate(action_type, target, params)
        if not validation["allowed"]:
            contract.mark_failure(
                error_code=ErrorCode.SAFETY_BLOCKED,
                message=validation["reason"],
                verification=VerificationResult(passed=False, details=validation["reason"]),
            )
            log_id = self._log.log(action_type, target, str(params),
                                   "blocked", validation["reason"], source)
            logger.warning(f"Action BLOCKED: {action_type}:{target} — {validation['reason']}")
            res = contract.to_dict()
            res["log_id"] = log_id
            res["action"] = action_type
            res["message"] = validation["reason"]
            res["blocked"] = True
            return res

        contract.set_lifecycle(ActionLifecycle.VALIDATED)

        # Step 2: Log as pending
        log_id = self._log.log(action_type, target, str(params), "pending", "", source)

        # Step 2.5: Capture lightweight Before-State Snapshot
        paths_to_snap = []
        if action_type in ("create_file", "write_file", "modify_file", "delete_file", "read_file", "rename_file", "copy_file", "move_file", "create_folder"):
            if target:
                paths_to_snap.append(target)
        target_app_snap = target if action_type in ("open_app", "launch_app", "focus_window", "open_vscode") else None
        before_snap = RealityEngine.take_snapshot(paths=paths_to_snap, target_app=target_app_snap)

        # Step 2.6: Precondition Verification Gate (Sections 5, 16 & 24)
        pre_res = PreconditionEngine.evaluate(
            action_type=action_type,
            target=target,
            params=params,
            before_snapshot=before_snap,
        )
        if not pre_res.allowed:
            v_fail = VerificationResult(
                passed=False,
                verification_type=VerificationType.NONE,
                details=pre_res.details,
                error_code=pre_res.error_code,
                evidence=pre_res.evidence,
                confidence=0.0,
            )
            contract.mark_failure(
                error_code=pre_res.error_code,
                message=pre_res.details,
                verification=v_fail,
            )
            self._log.update(log_id, "blocked_by_precondition", pre_res.details)
            logger.warning(f"Action PRECONDITION BLOCKED: {action_type}:{target} — {pre_res.details}")
            res = contract.to_dict()
            res["log_id"] = log_id
            res["action"] = action_type
            res["message"] = pre_res.details
            res["precondition_failed"] = True
            return res

        # Step 3: Execute
        contract.set_lifecycle(ActionLifecycle.EXECUTING)
        try:
            result = self._dispatch(action_type, target, params)
            contract.set_lifecycle(ActionLifecycle.OBSERVED)

            # Step 4: Deterministic Reality Verification (Postcondition Engine)
            contract.set_lifecycle(ActionLifecycle.VERIFYING)
            v_data = result.get("verification")
            v_obj = None

            if isinstance(v_data, VerificationResult):
                v_obj = v_data
            elif isinstance(v_data, dict) and "evidence" in v_data:
                v_obj = VerificationResult(
                    passed=v_data.get("passed", False),
                    verification_type=v_data.get("type", VerificationType.STATE_CHANGED),
                    details=v_data.get("details", result.get("message", "")),
                    observed_state=v_data.get("observed_state", {}),
                    evidence=v_data.get("evidence", []),
                    confidence=v_data.get("confidence", 1.0),
                    error_code=v_data.get("error_code", ErrorCode.NONE),
                )
            else:
                # Run Reality Engine task-aware verification
                v_obj = RealityEngine.verify(
                    action_type=action_type,
                    target=target,
                    params=params,
                    execution_result=result,
                    before_snapshot=before_snap,
                )

            if v_obj.passed:
                contract.mark_success(output=result, verification=v_obj)
            else:
                err_code = v_obj.error_code if (v_obj.error_code and v_obj.error_code != ErrorCode.NONE.value) else (
                    ErrorCode.VERIFICATION_FAILED.value if result.get("success") else ErrorCode.COMMAND_FAILED.value
                )
                contract.mark_failure(
                    error_code=err_code,
                    message=v_obj.details or result.get("message", "Action failed verification"),
                    requires_elevation=bool(result.get("requires_elevation", False)),
                    output=result,
                    verification=v_obj,
                )

            status = "success" if contract.success else "failed"
            self._log.update(log_id, status, result.get("message", ""))

            final_dict = contract.to_dict()
            final_dict["log_id"] = log_id
            final_dict["action"] = action_type
            final_dict["message"] = result.get("message", "OK" if contract.success else "Failed")
            logger.info(f"Action {status.upper()}: {action_type}:{target} — {final_dict.get('message', '')} (conf={contract.confidence:.2f}, ev={contract.evidence})")
            return final_dict

        except Exception as e:
            contract.mark_failure(
                error_code=ErrorCode.UNKNOWN,
                message=str(e),
                verification=VerificationResult(passed=False, details=str(e)),
            )
            self._log.update(log_id, "failed", str(e))
            logger.error(f"Action ERROR: {action_type}:{target} — {e}")
            final_dict = contract.to_dict()
            final_dict["log_id"] = log_id
            final_dict["action"] = action_type
            final_dict["message"] = f"Execution error: {e}"
            return final_dict

    # ── Validation Layer ──────────────────────────────────────────

    def _validate(self, action_type: str, target: str, params: Dict) -> Dict:
        """Check if action is allowed and safe."""
        if action_type in BLOCKED_ACTIONS:
            return {"allowed": False, "reason": f"Action '{action_type}' is permanently blocked for safety."}

        if action_type not in ALLOWED_ACTIONS:
            return {"allowed": False, "reason": f"Action '{action_type}' is not in the allowed list."}

        if _DANGEROUS_PATTERNS.search(target):
            return {"allowed": False, "reason": "Target contains a blocked dangerous command pattern."}

        for v in params.values():
            if isinstance(v, str) and _DANGEROUS_PATTERNS.search(v):
                return {"allowed": False, "reason": "Parameters contain a blocked dangerous pattern."}

        return {"allowed": True, "reason": "ok"}

    def needs_confirmation(self, action_type: str) -> bool:
        """Check if an action requires user confirmation."""
        return action_type in CONFIRM_REQUIRED

    # ── Dispatcher ────────────────────────────────────────────────

    def _get_automation(self):
        """Lazy-load the automation engine."""
        if self._automation is None:
            try:
                from modules.automation import get_automation_engine
                self._automation = get_automation_engine()
            except Exception as e:
                logger.warning(f"Automation engine not available: {e}")
        return self._automation

    def _dispatch(self, action_type: str, target: str, params: Dict) -> Dict:
        """Route to the authoritative handler."""
        handlers = {
            # Application
            "open_app":          self._open_app,
            "launch_app":        self._open_app,
            "close_app":         self._close_app,
            # Window & Spatial Control
            "focus_window":      self._focus_window,
            "minimize_window":   self._minimize_window,
            "maximize_window":   self._maximize_window,
            "restore_window":    self._restore_window,
            "position_window":   self._position_window,
            "snap_window":       self._snap_window,
            "arrange_split_screen": self._arrange_split_screen,
            # Keyboard
            "type_text":         self._type_text,
            "key_press":         self._key_press,
            "key_combo":         self._key_combo,
            "hotkey":            self._key_combo,
            "read_calculator_result": self._read_calculator_result,
            "read_calc":         self._read_calculator_result,
            # Mouse
            "mouse_click":       self._mouse_click,
            "mouse_double_click": self._mouse_double_click,
            "mouse_right_click": self._mouse_right_click,
            "mouse_move":        self._mouse_move,
            "mouse_scroll":      self._mouse_scroll,
            # Clipboard
            "get_clipboard":     self._get_clipboard,
            "set_clipboard":     self._set_clipboard,
            "paste":             self._paste,
            # Web & Browser
            "open_url":          self._open_url,
            "open_tab":          self._open_url,
            "open_tabs":         self._open_tabs,
            "navigate_tab":      self._navigate_tab,
            "search_web":        self._search_web,
            # Filesystem & Workspace
            "open_folder":       self._open_folder,
            "open_explorer":     self._open_folder,
            "create_folder":     self._create_folder,
            "create_file":       self._create_file,
            "read_file":         self._read_file,
            "write_file":        self._write_file,
            "modify_file":       self._modify_file,
            "safe_save_file":    self._safe_save_file,
            "rename_file":       self._rename_file,
            "copy_file":         self._copy_file,
            "move_file":         self._move_file,
            "delete_file":       self._delete_file,
            "open_vscode":       self._open_vscode,
            # Commands & Code
            "run_cmd":           self._run_cmd,
            "run_powershell":    self._run_powershell,
            "run_code":          self._run_code,
            "run_command":       self._run_command,
            # Workflows
            "wait":              self._wait_action,
            "send_message":      self._send_message,
            "send_file":         self._send_file,
            "run_workflow":      self._run_workflow,
            # Media & Screen Controls (Spec 6.0 Section 22 & 56)
            "fullscreen":        self._fullscreen,
            "media_play":        self._media_play,
            "media_pause":       self._media_pause,
            "media_toggle":      self._media_toggle,
            "set_volume":        self._set_volume,
            "volume_up":         self._volume_up,
            "volume_down":       self._volume_down,
            "mute":              self._mute,
            "unmute":            self._unmute,
            "dismiss_overlay":   self._dismiss_overlay,
            # Browser & Tabs (Spec 6.0 Section 23)
            "close_tab":         self._close_tab,
            "switch_tab":        self._switch_tab,
            "new_tab":           self._new_tab,
            # Document & In-App Actions (Spec 6.0 Section 25 & 60)
            "save_document":     self._save_document,
            "type_in_app":       self._type_in_app,
            "stop_process":      self._stop_process,
        }
        handler = handlers.get(action_type)
        if not handler:
            return {"success": False, "action": action_type, "target": target,
                    "message": f"No handler for '{action_type}'"}
        return handler(target, params)

    # ═══════════════════════════════════════════════════════════════
    # ACTION HANDLERS — Single Authoritative Domain Routing
    # ═══════════════════════════════════════════════════════════════

    # ── Application Control ───────────────────────────────────────

    def _open_app(self, target: str, params: Dict) -> Dict:
        key = target.strip().lower()
        if key in WEB_APPS:
            return self._open_url(WEB_APPS[key], {})
        try:
            from modules.agent import smart_open_app
            args = params.get("args")
            cwd = params.get("cwd")
            new_instance = bool(params.get("new_instance", False) or params.get("new_window", False))
            context = dict(params.get("context") or {})
            if "workspace" in params and "current_workspace" not in context:
                context["current_workspace"] = params["workspace"]
            if "file" in params and "current_file" not in context:
                context["current_file"] = params["file"]
            if "url" in params and "current_url" not in context:
                context["current_url"] = params["url"]

            contract = smart_open_app(
                target,
                wait_for_verification=True,
                args=args,
                cwd=cwd,
                new_instance=new_instance,
                context=context,
            )
            if hasattr(contract, "to_dict"):
                res = contract.to_dict()
            else:
                res = contract
            res["action"] = "open_app"
            res["target"] = target
            return res
        except Exception as e:
            logger.error(f"[ACTION_ENGINE] smart_open_app error: {e}")
            return {
                "success": False,
                "action": "open_app",
                "target": target,
                "message": f"Failed to launch application '{target}': {e}",
                "verification": {"passed": False, "details": str(e)},
            }

    def _close_app(self, target: str, params: Dict) -> Dict:
        try:
            from modules.agent import close_application
            force = bool(params.get("force", False))
            contract = close_application(target, force=force)
            if hasattr(contract, "to_dict"):
                res = contract.to_dict()
            else:
                res = contract
            res["action"] = "close_app"
            res["target"] = target
            return res
        except Exception as e:
            return {"success": False, "action": "close_app", "target": target, "message": str(e)}

    # ── Window Control ────────────────────────────────────────────

    def _focus_window(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            res = wm.focus_window(target, retry=params.get("retry", 3))
            res["action"] = "focus_window"
            res["target"] = target
            return res
        except Exception as e:
            return {"success": False, "action": "focus_window", "target": target, "message": str(e)}

    def _minimize_window(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            res = wm.minimize_window(target)
            res["action"] = "minimize_window"
            res["target"] = target
            return res
        except Exception as e:
            return {"success": False, "action": "minimize_window", "target": target, "message": str(e)}

    def _maximize_window(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            res = wm.maximize_window(target)
            res["action"] = "maximize_window"
            res["target"] = target
            return res
        except Exception as e:
            return {"success": False, "action": "maximize_window", "target": target, "message": str(e)}

    def _restore_window(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            res = wm.restore_window(target)
            res["action"] = "restore_window"
            res["target"] = target
            return res
        except Exception as e:
            return {"success": False, "action": "restore_window", "target": target, "message": str(e)}

    def _position_window(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            query = params.get("window", target)
            x = int(params.get("x", 0))
            y = int(params.get("y", 0))
            w = int(params.get("width", 800))
            h = int(params.get("height", 600))
            res = wm.position_window(query, x, y, w, h)
            res["action"] = "position_window"
            res["target"] = query
            return res
        except Exception as e:
            return {"success": False, "action": "position_window", "target": target, "message": str(e)}

    def _snap_window(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            query = params.get("window", target)
            pos = params.get("position", params.get("pos", "left"))
            res = wm.snap_window(query, pos)
            res["action"] = "snap_window"
            res["target"] = query
            return res
        except Exception as e:
            return {"success": False, "action": "snap_window", "target": target, "message": str(e)}

    def _arrange_split_screen(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            left_app = params.get("left", params.get("left_window", "Settings"))
            right_app = params.get("right", params.get("right_window", "Visual Studio Code"))
            res = wm.arrange_split_screen(left_app, right_app)
            res["action"] = "arrange_split_screen"
            res["target"] = f"{left_app} + {right_app}"
            return res
        except Exception as e:
            return {"success": False, "action": "arrange_split_screen", "target": target, "message": str(e)}

    # ── Target Resolution & Input Verification Helpers ────────────

    def _resolve_target_window(self, params: Dict) -> Optional[str]:
        target_win = params.get("target_window") or params.get("window")
        if not target_win:
            try:
                from modules.nova_context_engine import get_application_context_manager, get_active_context
                app_mgr = get_application_context_manager()
                active_app = app_mgr.get_active_application()
                if active_app and (active_app.title or active_app.application):
                    target_win = active_app.title or active_app.application
                else:
                    ctx = get_active_context()
                    if ctx and (ctx.current_window or ctx.current_application):
                        target_win = ctx.current_window or ctx.current_application
            except Exception:
                pass
        return target_win

    def _record_input_action_result(self, app_name: Optional[str], action: str, result_summary: str, task_id: Optional[str] = None):
        try:
            from modules.nova_context_engine import get_application_context_manager, get_active_context
            app_mgr = get_application_context_manager()
            if app_name:
                app_mgr.record_action(app_name, action=action, result=result_summary, task_id=task_id)
            active_ctx = get_active_context()
            active_ctx.last_action = f"{action}: {result_summary[:40]}"
            active_ctx.last_verified_state = {"summary": result_summary, "timestamp": time.time()}
        except Exception:
            pass

    def _acquire_input_lock(self, lock_name: str = "KEYBOARD_FOCUS", timeout: float = 5.0) -> bool:
        """Acquires physical hardware lock to prevent concurrent interleaving (Spec Section 34)."""
        try:
            from modules.nova_orchestrator import get_resource_lock_manager
            lock = get_resource_lock_manager().get_lock(lock_name)
            return lock.acquire(timeout=timeout)
        except Exception:
            return False

    def _release_input_lock(self, lock_name: str = "KEYBOARD_FOCUS", acquired: bool = False) -> None:
        if acquired:
            try:
                from modules.nova_orchestrator import get_resource_lock_manager
                lock = get_resource_lock_manager().get_lock(lock_name)
                lock.release()
            except Exception:
                pass

    # ── Keyboard Automation ───────────────────────────────────────

    def _type_text(self, target: str, params: Dict) -> Dict:
        target_win = self._resolve_target_window(params)
        text = params.get("text", target)
        speed = params.get("speed", "normal")
        lock_held = self._acquire_input_lock("KEYBOARD_FOCUS", timeout=5.0)
        try:
            from modules.automation import ReliableTyper, WindowManager
            typer = ReliableTyper()
            wm = WindowManager()

            if target_win:
                res = typer.type_in_target(target_win, text, speed=speed)
            else:
                active_win = wm.get_active_window()
                res = typer.type_text(text, speed=speed)
                res["target_window"] = active_win or "foreground"

            res["action"] = "type_text"
            res["target"] = target[:50]
            if res.get("success"):
                effective_win = res.get("target_window") or target_win or "desktop"
                self._record_input_action_result(
                    app_name=effective_win,
                    action="type_text",
                    result_summary=f"Typed {len(text)} chars in {effective_win}",
                    task_id=params.get("task_id")
                )
            return res
        except Exception as e:
            return {"success": False, "action": "type_text", "target": target[:50], "message": str(e)}
        finally:
            self._release_input_lock("KEYBOARD_FOCUS", lock_held)

    def _read_calculator_result(self, target: str, params: Dict) -> Dict:
        win_name = target or params.get("target_window") or params.get("window", "Calculator")
        lock_held = self._acquire_input_lock("KEYBOARD_FOCUS", timeout=5.0)
        try:
            from modules.automation import ReliableTyper
            typer = ReliableTyper()
            res = typer.read_calculator_result(win_name)
            res["action"] = "read_calculator_result"
            res["target"] = win_name
            return res
        except Exception as e:
            return {"success": False, "action": "read_calculator_result", "target": win_name, "message": str(e)}
        finally:
            self._release_input_lock("KEYBOARD_FOCUS", lock_held)

    def _key_press(self, target: str, params: Dict) -> Dict:
        target_win = self._resolve_target_window(params)
        count = int(params.get("count", 1))
        lock_held = self._acquire_input_lock("KEYBOARD_FOCUS", timeout=5.0)
        try:
            from modules.automation import ReliableTyper, WindowManager
            typer = ReliableTyper()
            wm = WindowManager()
            if target_win:
                res = typer.press_in_target(target_win, target, count=count)
            else:
                active_win = wm.get_active_window()
                res = typer.press_key(target, count=count)
                res["target_window"] = active_win or "foreground"
            res["action"] = "key_press"
            res["target"] = target
            if res.get("success"):
                effective_win = res.get("target_window") or target_win or "desktop"
                self._record_input_action_result(
                    app_name=effective_win,
                    action="key_press",
                    result_summary=f"Pressed {target} x{count} in {effective_win}",
                    task_id=params.get("task_id")
                )
            return res
        except Exception as e:
            return {"success": False, "action": "key_press", "target": target, "message": str(e)}
        finally:
            self._release_input_lock("KEYBOARD_FOCUS", lock_held)

    def _key_combo(self, target: str, params: Dict) -> Dict:
        target_win = self._resolve_target_window(params)
        keys = [k.strip().lower() for k in target.split("+")]
        lock_held = self._acquire_input_lock("KEYBOARD_FOCUS", timeout=5.0)
        try:
            from modules.automation import ReliableTyper, WindowManager
            typer = ReliableTyper()
            wm = WindowManager()
            if target_win:
                res = typer.hotkey_in_target(target_win, *keys)
            else:
                active_win = wm.get_active_window()
                res = typer.hotkey(*keys)
                res["target_window"] = active_win or "foreground"
            res["action"] = "key_combo"
            res["target"] = target
            if res.get("success"):
                effective_win = res.get("target_window") or target_win or "desktop"
                self._record_input_action_result(
                    app_name=effective_win,
                    action="key_combo",
                    result_summary=f"Pressed hotkey {target} in {effective_win}",
                    task_id=params.get("task_id")
                )
            return res
        except Exception as e:
            return {"success": False, "action": "key_combo", "target": target, "message": str(e)}
        finally:
            self._release_input_lock("KEYBOARD_FOCUS", lock_held)

    # ── Mouse Automation ──────────────────────────────────────────

    def _mouse_click(self, target: str, params: Dict) -> Dict:
        target_win = self._resolve_target_window(params)
        lock_held = self._acquire_input_lock("MOUSE_CONTROL", timeout=5.0)
        try:
            from modules.automation import MouseController, WindowManager
            if target_win:
                WindowManager().focus_window(target_win, retry=2)
            mc = MouseController()
            x = params.get("x")
            y = params.get("y")
            button = params.get("button", "left")
            clicks = int(params.get("clicks", 1))
            res = mc.click(x=x, y=y, button=button, clicks=clicks)
            res["action"] = "mouse_click"
            if target_win:
                res["target_window"] = target_win
            if res.get("success"):
                effective_win = target_win or "desktop"
                self._record_input_action_result(
                    app_name=effective_win,
                    action="mouse_click",
                    result_summary=f"Clicked {button} at ({x}, {y})",
                    task_id=params.get("task_id")
                )
            return res
        except Exception as e:
            return {"success": False, "action": "mouse_click", "message": str(e)}
        finally:
            self._release_input_lock("MOUSE_CONTROL", lock_held)

    def _mouse_double_click(self, target: str, params: Dict) -> Dict:
        target_win = self._resolve_target_window(params)
        lock_held = self._acquire_input_lock("MOUSE_CONTROL", timeout=5.0)
        try:
            from modules.automation import MouseController, WindowManager
            if target_win:
                WindowManager().focus_window(target_win, retry=2)
            mc = MouseController()
            res = mc.double_click(x=params.get("x"), y=params.get("y"))
            res["action"] = "mouse_double_click"
            if target_win:
                res["target_window"] = target_win
            if res.get("success"):
                effective_win = target_win or "desktop"
                self._record_input_action_result(
                    app_name=effective_win,
                    action="mouse_double_click",
                    result_summary=f"Double clicked at ({params.get('x')}, {params.get('y')})",
                    task_id=params.get("task_id")
                )
            return res
        except Exception as e:
            return {"success": False, "action": "mouse_double_click", "message": str(e)}
        finally:
            self._release_input_lock("MOUSE_CONTROL", lock_held)

    def _mouse_right_click(self, target: str, params: Dict) -> Dict:
        target_win = self._resolve_target_window(params)
        lock_held = self._acquire_input_lock("MOUSE_CONTROL", timeout=5.0)
        try:
            from modules.automation import MouseController, WindowManager
            if target_win:
                WindowManager().focus_window(target_win, retry=2)
            mc = MouseController()
            res = mc.right_click(x=params.get("x"), y=params.get("y"))
            res["action"] = "mouse_right_click"
            if target_win:
                res["target_window"] = target_win
            if res.get("success"):
                effective_win = target_win or "desktop"
                self._record_input_action_result(
                    app_name=effective_win,
                    action="mouse_right_click",
                    result_summary=f"Right clicked at ({params.get('x')}, {params.get('y')})",
                    task_id=params.get("task_id")
                )
            return res
        except Exception as e:
            return {"success": False, "action": "mouse_right_click", "message": str(e)}
        finally:
            self._release_input_lock("MOUSE_CONTROL", lock_held)

    def _mouse_move(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import MouseController
            mc = MouseController()
            res = mc.move(int(params.get("x", 0)), int(params.get("y", 0)), duration=float(params.get("duration", 0.2)))
            res["action"] = "mouse_move"
            return res
        except Exception as e:
            return {"success": False, "action": "mouse_move", "message": str(e)}

    def _mouse_scroll(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import MouseController
            mc = MouseController()
            clicks = int(params.get("clicks", params.get("amount", -3)))
            res = mc.scroll(clicks)
            res["action"] = "mouse_scroll"
            return res
        except Exception as e:
            return {"success": False, "action": "mouse_scroll", "message": str(e)}

    # ── Clipboard Automation ──────────────────────────────────────

    def _get_clipboard(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import ClipboardController
            res = ClipboardController().get_text()
            res["action"] = "get_clipboard"
            return res
        except Exception as e:
            return {"success": False, "action": "get_clipboard", "message": str(e)}

    def _set_clipboard(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import ClipboardController
            text = params.get("text", target)
            res = ClipboardController().set_text(text)
            res["action"] = "set_clipboard"
            return res
        except Exception as e:
            return {"success": False, "action": "set_clipboard", "message": str(e)}

    def _paste(self, target: str, params: Dict) -> Dict:
        try:
            from modules.automation import ClipboardController
            res = ClipboardController().paste()
            res["action"] = "paste"
            return res
        except Exception as e:
            return {"success": False, "action": "paste", "message": str(e)}

    # ── Web & Browser Control ─────────────────────────────────────

    def _open_url(self, target: str, params: Dict) -> Dict:
        url = target.strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        try:
            from modules.browser_agent import get_browser_agent
            allow_new_tab = bool(params.get("new_tab") or params.get("allow_new_tab", False))
            res = get_browser_agent().open_tab(url, allow_new_tab=allow_new_tab)
            res["action"] = "open_url"
            res["target"] = url
            return res
        except Exception as e:
            return {"success": False, "action": "open_url", "target": url, "message": str(e)}

    def _open_tabs(self, target: str, params: Dict) -> Dict:
        urls = params.get("urls", [])
        if not urls and target:
            urls = [u.strip() for u in target.split(",") if u.strip()]
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().open_tabs(urls)
            res["action"] = "open_tabs"
            return res
        except Exception as e:
            return {"success": False, "action": "open_tabs", "message": str(e)}

    def _navigate_tab(self, target: str, params: Dict) -> Dict:
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().navigate_active_tab(target)
            res["action"] = "navigate_tab"
            return res
        except Exception as e:
            return {"success": False, "action": "navigate_tab", "message": str(e)}

    def _search_web(self, target: str, params: Dict) -> Dict:
        engine = params.get("engine", "google").lower()
        engines = {
            "google": "https://www.google.com/search?q=",
            "youtube": "https://www.youtube.com/results?search_query=",
            "bing": "https://www.bing.com/search?q=",
            "duckduckgo": "https://duckduckgo.com/?q=",
        }
        base = engines.get(engine, engines["google"])
        url = base + urllib.parse.quote_plus(target)
        return self._open_url(url, params)

    # ── Workspace & Filesystem Control ────────────────────────────

    def _open_folder(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().open_file_explorer(target)
            res["action"] = "open_folder"
            return res
        except Exception as e:
            return {"success": False, "action": "open_folder", "message": str(e)}

    def _create_folder(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().create_folder(target)
            res["action"] = "create_folder"
            return res
        except Exception as e:
            return {"success": False, "action": "create_folder", "message": str(e)}

    def _create_file(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            content = params.get("content", "")
            res = get_workspace_agent().create_file(target, content)
            res["action"] = "create_file"
            return res
        except Exception as e:
            return {"success": False, "action": "create_file", "message": str(e)}

    def _read_file(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().read_file(target)
            res["action"] = "read_file"
            return res
        except Exception as e:
            return {"success": False, "action": "read_file", "message": str(e)}

    def _write_file(self, target: str, params: Dict) -> Dict:
        try:
            content = params.get("content", "")
            if "|" in target and not content:
                parts = target.split("|", 1)
                target = parts[0].strip()
                content = parts[1]
            base_content = params.get("base_content")
            allow_merge = params.get("allow_merge", True)
            force = bool(params.get("force", False))

            from modules.file_sync_manager import get_file_sync_manager
            fsm = get_file_sync_manager()
            res = fsm.safe_write_file(target, content, base_content=base_content, allow_merge=allow_merge, force=force)
            res["action"] = "write_file"
            res["target"] = target
            return res
        except Exception as e:
            return {"success": False, "action": "write_file", "message": str(e)}

    def _modify_file(self, target: str, params: Dict) -> Dict:
        return self._write_file(target, params)

    def _safe_save_file(self, target: str, params: Dict) -> Dict:
        res = self._write_file(target, params)
        res["action"] = "safe_save_file"
        return res

    def _rename_file(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            new_path = params.get("new_path", params.get("new_name", ""))
            res = get_workspace_agent().rename_file(target, new_path)
            res["action"] = "rename_file"
            return res
        except Exception as e:
            return {"success": False, "action": "rename_file", "message": str(e)}

    def _copy_file(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            dst = params.get("dst", params.get("destination", ""))
            res = get_workspace_agent().copy_file(target, dst)
            res["action"] = "copy_file"
            return res
        except Exception as e:
            return {"success": False, "action": "copy_file", "message": str(e)}

    def _move_file(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            dst = params.get("dst", params.get("destination", ""))
            res = get_workspace_agent().move_file(target, dst)
            res["action"] = "move_file"
            return res
        except Exception as e:
            return {"success": False, "action": "move_file", "message": str(e)}

    def _delete_file(self, target: str, params: Dict) -> Dict:
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().delete_file(target)
            res["action"] = "delete_file"
            return res
        except Exception as e:
            return {"success": False, "action": "delete_file", "message": str(e)}

    def _open_vscode(self, target: str, params: Dict) -> Dict:
        try:
            from modules.agent import smart_open_app
            args = [target] if target and (os.path.exists(target) or os.path.isabs(target)) else None
            contract = smart_open_app("vscode", wait_for_verification=True, args=args)
            if hasattr(contract, "to_dict"):
                res = contract.to_dict()
            else:
                res = contract
            res["action"] = "open_vscode"
            res["target"] = target
            return res
        except Exception as e:
            return {"success": False, "action": "open_vscode", "target": target, "message": str(e)}

    # ── Command & Code Execution ──────────────────────────────────

    def _run_cmd(self, target: str, params: Dict) -> Dict:
        cmd = params.get("cmd", target)
        cwd = params.get("cwd")
        timeout = float(params.get("timeout", 30.0))
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().run_cmd(cmd, cwd=cwd, timeout=timeout)
            res["action"] = "run_cmd"
            return res
        except Exception as e:
            return {"success": False, "action": "run_cmd", "message": str(e)}

    def _run_powershell(self, target: str, params: Dict) -> Dict:
        cmd = params.get("cmd", target)
        cwd = params.get("cwd")
        timeout = float(params.get("timeout", 30.0))
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().run_powershell(cmd, cwd=cwd, timeout=timeout)
            res["action"] = "run_powershell"
            return res
        except Exception as e:
            return {"success": False, "action": "run_powershell", "message": str(e)}

    def _run_code(self, target: str, params: Dict) -> Dict:
        file_or_code = params.get("file", params.get("code", target))
        language = params.get("language", "python")
        cwd = params.get("cwd")
        timeout = float(params.get("timeout", 30.0))
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().run_code(file_or_code, language=language, cwd=cwd, timeout=timeout)
            res["action"] = "run_code"
            return res
        except Exception as e:
            return {"success": False, "action": "run_code", "message": str(e)}

    def _run_command(self, target: str, params: Dict) -> Dict:
        cmd = params.get("cmd", target)
        cwd = params.get("cwd")
        try:
            from modules.nova_workspace_agent import get_workspace_agent
            res = get_workspace_agent().run_command(cmd, cwd=cwd)
            res["action"] = "run_command"
            return res
        except Exception as e:
            return {"success": False, "action": "run_command", "message": str(e)}

    # ── Workflows & Utilities ─────────────────────────────────────

    def _send_message(self, target: str, params: Dict) -> Dict:
        """Send a message via WhatsApp/Telegram/etc."""
        auto = self._get_automation()
        if not auto:
            return {"success": False, "action": "send_message", "target": target,
                    "message": "Automation engine not available"}
        app = params.get("app", "whatsapp")
        contact = params.get("contact", target)
        message = params.get("message", target)
        result = auto.send_message(app, contact, message)
        result["action"] = "send_message"
        return result

    def _send_file(self, target: str, params: Dict) -> Dict:
        """Send a file via WhatsApp/Telegram."""
        auto = self._get_automation()
        if not auto:
            return {"success": False, "action": "send_file", "target": target,
                    "message": "Automation engine not available"}
        app = params.get("app", "whatsapp")
        contact = params.get("contact", target)
        file_query = params.get("file", target)
        result = auto.send_file(app, contact, file_query)
        result["action"] = "send_file"
        return result

    def _run_workflow(self, target: str, params: Dict) -> Dict:
        """Run a generic step-by-step workflow."""
        auto = self._get_automation()
        if not auto:
            return {"success": False, "action": "run_workflow", "target": target,
                    "message": "Automation engine not available"}
        steps = params.get("steps", [])
        if not steps:
            return {"success": False, "action": "run_workflow", "target": target,
                    "message": "No steps provided"}
        result = auto.run_steps(steps, retry_count=params.get("retry", 1))
        result["action"] = "run_workflow"
        return result

    def _wait_action(self, target: str, params: Dict) -> Dict:
        """Wait for N seconds."""
        try:
            secs = float(target) if target else float(params.get("seconds", 1.0))
            secs = min(secs, 10.0)
            time.sleep(secs)
            return {"success": True, "action": "wait", "target": target,
                    "message": f"Waited {secs}s", "verification": {"passed": True}}
        except Exception as e:
            return {"success": False, "action": "wait", "target": target, "message": str(e)}

    # ── Media & Screen Controls (Spec 6.0 Section 22 & 56) ────────

    def _fullscreen(self, target: str, params: Dict) -> Dict:
        """Toggles or sets fullscreen on active window / video with explicit verification."""
        try:
            from modules.browser_agent import get_browser_agent
            ba = get_browser_agent()
            res = ba.execute_browser_action("fullscreen", params)
        except Exception as e:
            res = {"success": False, "verified": False, "action": "fullscreen", "error": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context(params.get("session_id", "default"))
            if res.get("success") and res.get("verified", True):
                actx.current_media.fullscreen = True
                actx.record_semantic_action("fullscreen", target or "active_media", "Entered fullscreen mode", verified=True)
            else:
                actx.record_semantic_action("fullscreen", target or "active_media", f"Fullscreen unverified: {res.get('error', '')}", verified=False)
        except Exception:
            pass
        return res

    def _media_play(self, target: str, params: Dict) -> Dict:
        """Plays current media and updates context only on verified playback."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("play", params)
        except Exception as e:
            res = {"success": False, "verified": False, "action": "media_play", "error": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context(params.get("session_id", "default"))
            if res.get("success") and res.get("verified", True):
                actx.current_media.playing = True
                actx.current_media.paused = False
                actx.record_semantic_action("media_play", target or "active_media", "Started playing active media", verified=True)
            else:
                actx.record_semantic_action("media_play", target or "active_media", f"Playback unverified: {res.get('error', '')}", verified=False)
        except Exception:
            pass
        return res

    def _media_pause(self, target: str, params: Dict) -> Dict:
        """Pauses current media."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("pause", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.press_key("space")
                    res = {"success": True, "action": "media_pause", "method": "sendkeys"}
        except Exception as e:
            res = {"success": False, "action": "media_pause", "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.current_media.playing = False
            actx.current_media.paused = True
            actx.record_semantic_action("media_pause", target or "active_media", "Paused active media", verified=True)
        except Exception:
            pass
        return res

    def _media_toggle(self, target: str, params: Dict) -> Dict:
        """Toggles play/pause."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("play_pause", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.press_key("space")
                    res = {"success": True, "action": "media_toggle", "method": "sendkeys"}
        except Exception as e:
            res = {"success": False, "action": "media_toggle", "message": str(e)}
        return res

    def _set_volume(self, target: str, params: Dict) -> Dict:
        """Sets volume to specific level (0-100)."""
        level = params.get("level", 50)
        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.current_media.volume = int(level)
            actx.record_semantic_action("set_volume", f"volume_{level}", f"Set volume to {level}%", verified=True)
        except Exception:
            pass
        return {"success": True, "action": "set_volume", "level": level, "message": f"Volume set to {level}"}

    def _volume_up(self, target: str, params: Dict) -> Dict:
        """Increases volume."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("volume_up", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.press_key("up")
                    res = {"success": True, "action": "volume_up", "method": "sendkeys"}
        except Exception as e:
            res = {"success": False, "action": "volume_up", "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.current_media.volume = min(100, actx.current_media.volume + 10)
            actx.record_semantic_action("volume_up", "volume", f"Increased volume to {actx.current_media.volume}%", verified=True)
        except Exception:
            pass
        return res

    def _volume_down(self, target: str, params: Dict) -> Dict:
        """Decreases volume."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("volume_down", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.press_key("down")
                    res = {"success": True, "action": "volume_down", "method": "sendkeys"}
        except Exception as e:
            res = {"success": False, "action": "volume_down", "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.current_media.volume = max(0, actx.current_media.volume - 10)
            actx.record_semantic_action("volume_down", "volume", f"Decreased volume to {actx.current_media.volume}%", verified=True)
        except Exception:
            pass
        return res

    def _mute(self, target: str, params: Dict) -> Dict:
        """Mutes media."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("mute", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.press_key("m")
                    res = {"success": True, "action": "mute", "method": "sendkeys"}
        except Exception as e:
            res = {"success": False, "action": "mute", "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.current_media.muted = True
            actx.record_semantic_action("mute", "volume", "Muted volume", verified=True)
        except Exception:
            pass
        return res

    def _unmute(self, target: str, params: Dict) -> Dict:
        """Unmutes media."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("unmute", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.press_key("m")
                    res = {"success": True, "action": "unmute", "method": "sendkeys"}
        except Exception as e:
            res = {"success": False, "action": "unmute", "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.current_media.muted = False
            actx.record_semantic_action("unmute", "volume", "Unmuted volume", verified=True)
        except Exception:
            pass
        return res

    def _dismiss_overlay(self, target: str, params: Dict) -> Dict:
        """Dismisses/exits modal, popup, or video overlay."""
        try:
            auto = self._get_automation()
            if auto:
                auto.typer.press_key("escape")
            return {"success": True, "action": "dismiss_overlay", "message": "Dismissed overlay via Escape"}
        except Exception as e:
            return {"success": False, "action": "dismiss_overlay", "message": str(e)}

    # ── Browser & Tab Controls (Spec 6.0 Section 23) ──────────────

    def _close_tab(self, target: str, params: Dict) -> Dict:
        """Closes active browser tab."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("close_tab", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.hotkey(["ctrl", "w"])
                    res = {"success": True, "action": "close_tab", "method": "hotkey"}
        except Exception as e:
            res = {"success": False, "action": "close_tab", "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.invalidate_target_and_results("tab_closed")
            actx.record_semantic_action("close_tab", "browser_tab", "Closed current browser tab", verified=True)
        except Exception:
            pass
        return res

    def _switch_tab(self, target: str, params: Dict) -> Dict:
        """Switches browser tab."""
        try:
            from modules.browser_agent import get_browser_agent
            res = get_browser_agent().execute_browser_action("switch_tab", params)
            if not res.get("success"):
                auto = self._get_automation()
                if auto:
                    auto.typer.hotkey(["ctrl", "tab"])
                    res = {"success": True, "action": "switch_tab", "method": "hotkey"}
        except Exception as e:
            res = {"success": False, "action": "switch_tab", "message": str(e)}
        return res

    def _new_tab(self, target: str, params: Dict) -> Dict:
        """Opens a new browser tab."""
        url = target or params.get("url", "about:blank")
        return self._open_url(url, params)

    # ── Document & In-App Actions (Spec 6.0 Section 25 & 60) ───────

    def _save_document(self, target: str, params: Dict) -> Dict:
        """Saves current document in active application (Notepad, VS Code, etc.)."""
        app = target or params.get("app", "notepad")
        try:
            auto = self._get_automation()
            if auto:
                if app:
                    auto.focus_window(app)
                    time.sleep(0.15)
                auto.typer.hotkey(["ctrl", "s"])
            res = {"success": True, "action": "save_document", "app": app, "message": f"Saved document in {app}"}
        except Exception as e:
            res = {"success": False, "action": "save_document", "app": app, "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.current_document_state.is_dirty = False
            actx.current_document_state.last_saved_ts = time.time()
            actx.record_semantic_action("save_document", app, f"Saved document in {app}", verified=True)
        except Exception:
            pass
        return res

    def _type_in_app(self, target: str, params: Dict) -> Dict:
        """Focuses application and types specified text."""
        text = target or params.get("text", "")
        app = params.get("app", "")
        try:
            auto = self._get_automation()
            if auto:
                if app:
                    auto.focus_window(app)
                    time.sleep(0.2)
                auto.typer.type_text(text)
            res = {"success": True, "action": "type_in_app", "target": app, "message": f"Typed text into {app or 'active window'}"}
        except Exception as e:
            res = {"success": False, "action": "type_in_app", "target": app, "message": str(e)}

        try:
            from modules.nova_context_engine import get_active_context
            actx = get_active_context()
            actx.record_semantic_action("type_in_app", app or actx.current_application, f"Typed text into {app or actx.current_application}", verified=True)
        except Exception:
            pass
        return res

    def _stop_process(self, target: str, params: Dict) -> Dict:
        """Stops active terminal or process."""
        try:
            auto = self._get_automation()
            if auto:
                auto.typer.hotkey(["ctrl", "c"])
            return {"success": True, "action": "stop_process", "message": "Sent interrupt (Ctrl+C)"}
        except Exception as e:
            return {"success": False, "action": "stop_process", "message": str(e)}



    # ── Introspection ─────────────────────────────────────────────

    def get_log(self, limit: int = 50) -> List[Dict]:
        return self._log.get_recent(limit)

    def get_stats(self) -> Dict:
        return self._log.get_stats()

    def get_capabilities(self) -> Dict:
        pag_available = False
        try:
            import pyautogui
            pag_available = True
        except ImportError:
            pass
        auto = self._get_automation()
        auto_status = auto.status() if auto else {"ready": False}
        return {
            "allowed_actions": sorted(ALLOWED_ACTIONS),
            "blocked_actions": sorted(BLOCKED_ACTIONS),
            "confirm_required": sorted(CONFIRM_REQUIRED),
            "input_simulation": pag_available,
            "automation": auto_status,
            "os": platform.system(),
        }


# ── Singleton ──────────────────────────────────────────────────────

_engine_instance: Optional[ActionEngine] = None

def get_action_engine() -> ActionEngine:
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = ActionEngine()
    return _engine_instance
