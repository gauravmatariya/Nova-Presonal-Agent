"""
NOVA Autonomous Task Orchestrator -- v1.0
Goal-driven multi-step execution engine.
Reuses ALL existing sub-agents -- no rewrites.
"""

import os
import re
import time
import uuid
import logging
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Optional, Callable, List, Dict, Any, Generator
from pathlib import Path

logger = logging.getLogger("nova.orchestrator")


class TaskStatus:
    PENDING    = "PENDING"
    READY      = "READY"
    RUNNING    = "RUNNING"
    SUCCESS    = "SUCCESS"
    FAILED     = "FAILED"
    SKIPPED    = "SKIPPED"
    RETRYING   = "RETRYING"
    RECOVERING = "RECOVERING"
    NEEDS_USER = "NEEDS_USER"


class RecoveryStrategy:
    RETRY        = "retry"
    FIX_PATH     = "fix_path"
    INSTALL_DEP  = "install_dep"
    USE_FALLBACK = "use_fallback"
    SKIP         = "skip"
    ASK_USER     = "ask_user"
    REPLAN       = "replan"


@dataclass
class TaskNode:
    task_id:           str
    description:       str
    tool:              str
    params:            Dict[str, Any]
    dependencies:      List[str]
    status:            str = TaskStatus.PENDING
    result:            Dict = field(default_factory=dict)
    retry_count:       int = 0
    max_retries:       int = 2
    error:             Optional[str] = None
    recovery_strategy: str = RecoveryStrategy.RETRY
    critical:          bool = True
    speak_on_start:    Optional[str] = None
    speak_on_success:  Optional[str] = None
    speak_on_fail:     Optional[str] = None
    created_at:        float = field(default_factory=time.time)
    completed_at:      Optional[float] = None

    def mark_success(self, result: dict):
        self.status = TaskStatus.SUCCESS
        self.result = result
        self.completed_at = time.time()

    def mark_failed(self, error: str):
        self.status = TaskStatus.FAILED
        self.error = error
        self.completed_at = time.time()

    def mark_skipped(self):
        self.status = TaskStatus.SKIPPED
        self.completed_at = time.time()


class TaskGraph:
    def __init__(self, goal: str):
        self.goal     = goal
        self.nodes:   Dict[str, TaskNode] = {}
        self.order:   List[str]           = []
        self.context: Dict[str, Any]      = {}
        self.cancelled = False

    def add(self, node: TaskNode):
        self.nodes[node.task_id] = node
        self.order.append(node.task_id)

    def get_ready_tasks(self) -> List[TaskNode]:
        ready = []
        for tid in self.order:
            node = self.nodes[tid]
            if node.status != TaskStatus.PENDING:
                continue
            deps_ok = all(
                self.nodes[dep].status == TaskStatus.SUCCESS
                for dep in node.dependencies
                if dep in self.nodes
            )
            if deps_ok:
                ready.append(node)
        return ready

    def any_failed_critical(self) -> bool:
        return any(
            n.status == TaskStatus.FAILED and n.critical
            for n in self.nodes.values()
        )

    def all_done(self) -> bool:
        return all(
            n.status in (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.SKIPPED)
            for n in self.nodes.values()
        )

    def summary(self) -> dict:
        counts = {TaskStatus.SUCCESS: 0, TaskStatus.FAILED: 0,
                  TaskStatus.SKIPPED: 0, TaskStatus.PENDING: 0}
        for n in self.nodes.values():
            if n.status in counts:
                counts[n.status] += 1
        return {
            "goal":    self.goal,
            "total":   len(self.nodes),
            "success": counts[TaskStatus.SUCCESS],
            "failed":  counts[TaskStatus.FAILED],
            "skipped": counts[TaskStatus.SKIPPED],
            "pending": counts[TaskStatus.PENDING],
        }


class ToolDispatcher:
    """Routes tool calls to existing Nova sub-agents. Does NOT replace them."""

    def dispatch(self, node: TaskNode, context: Dict[str, Any]) -> dict:
        tool   = node.tool
        params = self._resolve_params(dict(node.params), context)
        logger.info(f"[ORCHESTRATOR] dispatch: {tool} | params={params}")
        try:
            if   tool == "create_directory": return self._create_directory(params, context)
            elif tool == "write_file":        return self._write_file(params, context)
            elif tool == "open_vscode":       return self._open_vscode(params, context)
            elif tool == "open_explorer":     return self._open_explorer(params, context)
            elif tool == "run_command":       return self._run_command(params, context)
            elif tool in ("open_website", "open_tab"): return self._open_website(params, context)
            elif tool == "open_app":          return self._open_app(params, context)
            elif tool == "app_input":         return self._app_input(params, context)
            elif tool == "focus_window":      return self._focus_window(params, context)
            elif tool == "move_files":        return self._move_files(params, context)
            elif tool == "list_files":        return self._list_files(params, context)
            elif tool == "verify_path":       return self._verify_path(params, context)
            elif tool == "verify_process":    return self._verify_process(params, context)
            elif tool == "verify_output":     return self._verify_output(params, context)
            elif tool == "install_package":   return self._install_package(params, context)
            elif tool == "create_venv":       return self._create_venv(params, context)
            elif tool == "wait":              return self._wait(params, context)
            else:
                return {"success": False, "error": f"Unknown tool: {tool}", "tool": tool}
        except Exception as e:
            logger.error(f"[ORCHESTRATOR] dispatch error ({tool}): {e}", exc_info=True)
            return {"success": False, "error": str(e), "tool": tool}

    def _resolve_params(self, params: dict, context: dict) -> dict:
        resolved = {}
        for k, v in params.items():
            if isinstance(v, str):
                for ck, cv in context.items():
                    if isinstance(cv, str):
                        v = v.replace("{{" + ck + "}}", cv)
            resolved[k] = v
        return resolved

    def _create_directory(self, p, ctx):
        from modules.nova_workspace_agent import get_workspace_agent
        r = get_workspace_agent().create_directory(p.get("path", "Desktop/Nova_Project"))
        if r.get("success"):
            ctx["last_folder"] = r["path"]
            ctx["last_folder_name"] = os.path.basename(r["path"])
        return r

    def _write_file(self, p, ctx):
        from modules.nova_workspace_agent import get_workspace_agent
        r = get_workspace_agent().write_file(p.get("path", ""), p.get("content", ""))
        if r.get("success"):
            ctx["last_file"] = r["path"]
            ctx["last_file_name"] = os.path.basename(r["path"])
        return r

    def _open_vscode(self, p, ctx):
        from modules.nova_workspace_agent import get_workspace_agent
        return get_workspace_agent().open_in_vscode(p.get("path", ctx.get("last_folder", "")))

    def _open_explorer(self, p, ctx):
        from modules.nova_workspace_agent import get_workspace_agent
        return get_workspace_agent().open_file_explorer(p.get("path", ctx.get("last_folder", "")))

    def _run_command(self, p, ctx):
        from modules.nova_workspace_agent import get_workspace_agent
        r = get_workspace_agent().run_command(p.get("cmd", ""), p.get("cwd", ctx.get("last_folder", "")))
        ctx["last_output"]    = r.get("stdout", "")
        ctx["last_exit_code"] = r.get("exit_code", -1)
        ctx["last_stderr"]    = r.get("stderr", "")
        return r

    def _open_website(self, p, ctx):
        from modules.nova_router import get_os_controller
        return get_os_controller().open_website(p.get("url", p.get("target", "")))

    def _open_app(self, p, ctx):
        from modules.nova_router import get_os_controller
        app = p.get("app", p.get("name", ""))
        r = get_os_controller().open_app(app)
        if r.get("success"):
            ctx["last_app"] = app
            ctx["last_app_window"] = app  # window search key
        return r

    def _focus_window(self, p, ctx):
        """Focus an already-open application window.
        
        Uses dual-layer detection:
        1. pygetwindow (works for most Win32 apps)
        2. ctypes EnumWindows fallback (for UWP apps like Calculator)
        """
        import time
        window_name = p.get("window", p.get("app", ctx.get("last_app", "")))
        query = window_name.lower().strip()

        # UWP app title aliases — UWP titles may differ from app names
        _UWP_ALIASES = {
            "calculator": ["calculator", "rechner", "calc"],
            "settings": ["settings", "einstellungen"],
            "photos": ["photos", "fotos"],
            "store": ["microsoft store"],
        }
        search_terms = [query]
        for key, aliases in _UWP_ALIASES.items():
            if query in aliases or query == key:
                search_terms = aliases + [key]
                break

        def _find_hwnd():
            """Find window handle using ctypes EnumWindows (catches UWP)."""
            import ctypes
            user32 = ctypes.windll.user32
            found = []

            def callback(hwnd, _):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.lower()
                    for term in search_terms:
                        if term in title:
                            found.append((hwnd, buf.value))
                            return True
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(
                ctypes.c_bool,
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
            )
            user32.EnumWindows(WNDENUMPROC(callback), 0)
            return found

        # Layer 1: pygetwindow
        try:
            import pygetwindow as gw
            wins = [w for w in gw.getAllWindows()
                    if any(t in (w.title or "").lower() for t in search_terms)]
            if wins:
                w = wins[0]
                if w.isMinimized:
                    w.restore()
                time.sleep(0.3)
                try:
                    import ctypes
                    ctypes.windll.user32.SetForegroundWindow(w._hWnd)
                    time.sleep(0.2)
                except Exception:
                    w.activate()
                    time.sleep(0.3)
                ctx["focused_window"] = w.title
                return {"success": True, "tool": "focus_window",
                        "message": f"Focused: {w.title}"}
        except ImportError:
            pass
        except Exception:
            pass

        # Layer 2: ctypes EnumWindows fallback (UWP apps)
        try:
            import ctypes
            found = _find_hwnd()
            if found:
                hwnd, title = found[0]
                SW_RESTORE = 9
                ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
                time.sleep(0.2)
                ctypes.windll.user32.SetForegroundWindow(hwnd)
                time.sleep(0.3)
                ctx["focused_window"] = title
                return {"success": True, "tool": "focus_window",
                        "message": f"Focused (win32): {title}"}
        except Exception:
            pass

        return {"success": False, "tool": "focus_window",
                "message": f"No window found matching '{window_name}' (searched: {search_terms})"}


    def _app_input(self, p, ctx):
        """
        Type text or send keystrokes to a focused application window.

        Params:
          window  - partial window title to focus (e.g. "Calculator")
          text    - text to type (optional)
          keys    - list of key sequences to press (optional, e.g. ["1","2","5","*","2","5","="])
          hotkey  - single hotkey combo (optional, e.g. "ctrl+s")

        Example (Calculator 125*25):
          {"window": "Calculator", "keys": ["1","2","5","*","2","5","="]}
        """
        import time
        window_name = p.get("window", ctx.get("last_app", ""))
        text        = p.get("text", "")
        keys        = p.get("keys", [])    # list of individual keys
        hotkey      = p.get("hotkey", "")  # e.g. "ctrl+s"

        # Step 1: Focus the target window
        if window_name:
            focus_result = self._focus_window({"window": window_name}, ctx)
            if not focus_result.get("success"):
                return {"success": False, "tool": "app_input",
                        "message": f"Cannot focus '{window_name}': {focus_result.get('message')}"}
            time.sleep(0.4)  # let OS update focus

        # Step 2: Send input via pyautogui
        try:
            import pyautogui
            pyautogui.FAILSAFE = False  # disable corner-exit for automation
            pyautogui.PAUSE = 0.05

            results = []

            # Type text string
            if text:
                if not text.isascii() or len(text) > 100:
                    # Use clipboard for reliability
                    import pyperclip
                    pyperclip.copy(text)
                    time.sleep(0.05)
                    pyautogui.hotkey("ctrl", "v")
                    results.append(f"typed(clipboard): {text[:30]}")
                else:
                    pyautogui.typewrite(text, interval=0.05)
                    results.append(f"typed: {text[:30]}")

            # Press individual keys
            for key in keys:
                key = str(key).strip()
                if not key:
                    continue
                # Map common math symbols to pyautogui keys
                key_map = {"+": "add", "-": "subtract", "*": "multiply",
                           "/": "divide", "=": "enter", ".": "period",
                           "x": "multiply", "X": "multiply"}
                pkey = key_map.get(key, key)
                try:
                    pyautogui.press(pkey)
                    results.append(f"key: {pkey}")
                except Exception:
                    # If key not found, try typewrite
                    pyautogui.typewrite(key, interval=0.05)
                    results.append(f"write: {key}")
                time.sleep(0.05)

            # Hotkey combo
            if hotkey:
                parts = [k.strip() for k in hotkey.split("+")]
                pyautogui.hotkey(*parts)
                results.append(f"hotkey: {hotkey}")

            ctx["last_input_result"] = "; ".join(results)
            return {
                "success": True,
                "tool": "app_input",
                "message": f"Input sent to '{window_name}': {'; '.join(results)}",
                "actions": results,
            }

        except ImportError:
            return {"success": False, "tool": "app_input",
                    "message": "pyautogui not installed. Run: pip install pyautogui"}
        except Exception as e:
            return {"success": False, "tool": "app_input", "message": str(e)}

    def _wait(self, p, ctx):
        """Wait for a specified number of seconds."""
        seconds = float(p.get("seconds", p.get("duration", 1.0)))
        time.sleep(min(seconds, 30))  # cap at 30s
        return {"success": True, "tool": "wait",
                "message": f"Waited {seconds}s"}


    def _move_files(self, p, ctx):
        import shutil
        from modules.nova_workspace_agent import resolve_path
        src = resolve_path(p.get("source", "Downloads"))
        dst = resolve_path(p.get("destination", "Desktop/Moved"))
        os.makedirs(str(dst), exist_ok=True)
        pattern = p.get("pattern", "*")
        files = list(src.glob(pattern)) if src.exists() else []
        moved, errors = [], []
        for f in files:
            try:
                shutil.move(str(f), str(dst / f.name))
                moved.append(f.name)
            except Exception as e:
                errors.append(f"{f.name}: {e}")
        ctx["moved_files"] = moved
        ctx["last_folder"] = str(dst)
        return {
            "success": len(moved) > 0 or len(files) == 0,
            "moved": moved, "errors": errors, "count": len(moved),
            "destination": str(dst), "tool": "move_files",
            "message": f"Moved {len(moved)} files to {dst.name}" + (f". {len(errors)} errors." if errors else ""),
        }

    def _list_files(self, p, ctx):
        from modules.nova_workspace_agent import resolve_path
        path = resolve_path(p.get("path", "Downloads"))
        pattern = p.get("pattern", "*")
        files = list(path.glob(pattern)) if path.exists() else []
        ctx["listed_files"] = [str(f) for f in files]
        return {"success": True, "files": [f.name for f in files], "count": len(files),
                "path": str(path), "tool": "list_files",
                "message": f"Found {len(files)} files in {path.name}"}

    def _verify_path(self, p, ctx):
        from modules.nova_workspace_agent import resolve_path
        raw = p.get("path", ctx.get("last_folder", ""))
        if "{{" in raw:
            raw = ctx.get("last_folder", raw)
        path = resolve_path(raw) if not os.path.isabs(raw) else Path(raw)
        exists = path.exists()
        return {"success": exists, "path": str(path), "exists": exists, "tool": "verify_path",
                "message": f"Path {'exists' if exists else 'NOT FOUND'}: {path}"}

    def _verify_process(self, p, ctx):
        import psutil
        name = p.get("process", "")
        found = any(name.lower() in (pr.name() or "").lower() for pr in psutil.process_iter())
        return {"success": found, "process": name, "running": found, "tool": "verify_process",
                "message": f"Process '{name}' is {'running' if found else 'NOT running'}"}

    def _verify_output(self, p, ctx):
        expected  = p.get("expected", "")
        output    = ctx.get("last_output", "")
        exit_code = ctx.get("last_exit_code", -1)
        stderr    = ctx.get("last_stderr", "")
        ok = (exit_code == 0) and (expected.lower() in output.lower() if expected else True)
        error_hint = ""
        if not ok and stderr:
            m = re.search(r"No module named '?([a-zA-Z0-9_\-\.]+)'?", stderr)
            if m:
                ctx["missing_module"] = m.group(1).split(".")[0]
                error_hint = f"missing_module:{ctx['missing_module']}"
            elif "SyntaxError" in stderr:
                error_hint = "syntax_error"
            elif "PermissionError" in stderr:
                error_hint = "permission_error"
        return {"success": ok, "exit_code": exit_code, "output": output[:500], "stderr": stderr[:300],
                "error_hint": error_hint, "tool": "verify_output",
                "message": "Output verified OK" if ok else f"Verification failed (exit={exit_code}){': '+error_hint if error_hint else ''}"}

    def _install_package(self, p, ctx):
        pkg = p.get("package", ctx.get("missing_module", ""))
        if not pkg:
            return {"success": False, "tool": "install_package", "message": "No package specified"}
        pip_exe = "pip"
        lf = ctx.get("last_folder", "")
        if lf:
            venv_pip = os.path.join(lf, ".venv", "Scripts", "pip.exe")
            if os.path.exists(venv_pip):
                pip_exe = venv_pip
        try:
            r = subprocess.run([pip_exe, "install", pkg], capture_output=True, text=True, timeout=120)
            success = r.returncode == 0
            ctx["installed_package"] = pkg
            return {"success": success, "package": pkg, "stdout": r.stdout[-300:], "stderr": r.stderr[-300:],
                    "tool": "install_package",
                    "message": f"{'Installed' if success else 'Failed to install'}: {pkg}"}
        except subprocess.TimeoutExpired:
            return {"success": False, "tool": "install_package", "message": f"pip install {pkg} timed out"}
        except Exception as e:
            return {"success": False, "tool": "install_package", "message": str(e)}

    def _create_venv(self, p, ctx):
        from modules.nova_workspace_agent import resolve_path
        path = p.get("path", ctx.get("last_folder", ""))
        if not path:
            return {"success": False, "tool": "create_venv", "message": "No path for venv"}
        folder = resolve_path(path)
        venv_path = folder / ".venv"
        try:
            r = subprocess.run(["python", "-m", "venv", str(venv_path)],
                               capture_output=True, text=True, timeout=60)
            success = r.returncode == 0 and venv_path.exists()
            ctx["venv_path"] = str(venv_path)
            return {"success": success, "path": str(venv_path), "tool": "create_venv",
                    "message": f"Venv {'created' if success else 'FAILED'} at {venv_path}"}
        except Exception as e:
            return {"success": False, "tool": "create_venv", "message": str(e)}


class RecoveryEngine:
    def diagnose(self, node: TaskNode, context: dict):
        error = (node.error or "").lower()
        result = node.result or {}
        missing_mod = context.get("missing_module")
        if missing_mod or "modulenotfounderror" in error or "no module named" in error:
            pkg = missing_mod or self._extract_module_name(error)
            if pkg:
                recovery = TaskNode(
                    task_id=f"install_{pkg}_{uuid.uuid4().hex[:6]}",
                    description=f"Install missing package: {pkg}",
                    tool="install_package",
                    params={"package": pkg},
                    dependencies=[],
                    max_retries=1,
                    critical=False,
                    recovery_strategy=RecoveryStrategy.SKIP,
                    speak_on_start=f"Boss, {pkg} install kar raha hoon...",
                    speak_on_success=f"{pkg} install ho gaya! Ab dobara run karti hoon.",
                )
                return RecoveryStrategy.INSTALL_DEP, recovery
        if "filenotfounderror" in error or "no such file" in error:
            if node.retry_count < node.max_retries:
                return RecoveryStrategy.RETRY, None
        if "permissionerror" in error or "access is denied" in error:
            return RecoveryStrategy.ASK_USER, None
        if "timeout" in error:
            if node.retry_count < node.max_retries:
                return RecoveryStrategy.RETRY, None
            return RecoveryStrategy.SKIP, None
        if node.tool == "run_command":
            stderr = result.get("stderr", "")
            m = re.search(r"No module named '?([a-zA-Z0-9_\-\.]+)'?", stderr)
            if m:
                pkg = m.group(1).split(".")[0]
                context["missing_module"] = pkg
                recovery = TaskNode(
                    task_id=f"install_{pkg}_{uuid.uuid4().hex[:6]}",
                    description=f"Install missing package: {pkg}",
                    tool="install_package",
                    params={"package": pkg},
                    dependencies=[],
                    max_retries=1, critical=False,
                    recovery_strategy=RecoveryStrategy.SKIP,
                    speak_on_start=f"Boss, {pkg} install kar raha hoon...",
                    speak_on_success=f"{pkg} install ho gaya! Dobara run karti hoon.",
                )
                return RecoveryStrategy.INSTALL_DEP, recovery
        if node.retry_count < node.max_retries:
            return RecoveryStrategy.RETRY, None
        if not node.critical:
            return RecoveryStrategy.SKIP, None
        return RecoveryStrategy.ASK_USER, None

    def _extract_module_name(self, text: str):
        m = re.search(r"no module named '?([a-zA-Z0-9_\-\.]+)'?", text, re.IGNORECASE)
        return m.group(1).split(".")[0] if m else None


class NovaOrchestrator:
    MAX_STEPS    = 40
    MAX_RECOVERY = 8

    def __init__(self):
        self._dispatcher  = ToolDispatcher()
        self._recovery    = RecoveryEngine()
        self._cancel_flag = threading.Event()
        logger.info("[ORCHESTRATOR] NovaOrchestrator initialized")

    def cancel(self):
        self._cancel_flag.set()
        logger.info("[ORCHESTRATOR] Cancellation requested")

    def reset_cancel(self):
        self._cancel_flag.clear()

    def execute_goal(self, goal: str, session_id: str = "default") -> Generator:
        self.reset_cancel()
        logger.info(f"[ORCHESTRATOR] Starting goal: '{goal[:80]}'")
        yield {"type": "sentence", "text": "Boss, main is kaam ko plan kar rahi hoon..."}

        # Build task graph
        try:
            from modules.nova_goal_planner import NovaGoalPlanner
            planner = NovaGoalPlanner()
            graph = planner.plan(goal)
        except Exception as plan_err:
            logger.error(f"[ORCHESTRATOR] Planning failed: {plan_err}", exc_info=True)
            yield {"type": "sentence", "text": f"Boss, plan banana mein problem aayi. Thoda aur detail mein bolo."}
            yield {"type": "done", "summary": {"goal": goal, "success": False}, "success": False}
            return

        if not graph.nodes:
            yield {"type": "sentence", "text": "Boss, is request ko samajh nahi payi. Dobara bolo?"}
            yield {"type": "done", "summary": {"goal": goal, "success": False}, "success": False}
            return

        total = len(graph.nodes)
        logger.info(f"[ORCHESTRATOR] Plan ready: {total} tasks")
        yield {"type": "sentence", "text": f"Theek hai Boss! {total} steps ka plan ready hai. Shuru karti hoon."}

        recovery_cycles = 0
        completed = 0

        while not graph.all_done() and not self._cancel_flag.is_set():
            ready = graph.get_ready_tasks()
            if not ready:
                break

            for node in ready:
                if self._cancel_flag.is_set():
                    break

                node.status = TaskStatus.RUNNING
                if node.speak_on_start:
                    yield {"type": "sentence", "text": node.speak_on_start}

                logger.info(f"[ORCHESTRATOR] [{completed+1}/{total}] {node.description}")
                result  = self._dispatcher.dispatch(node, graph.context)
                success = result.get("success", False)

                yield {
                    "type": "action",
                    "action": {
                        "task_id": node.task_id, "description": node.description,
                        "tool": node.tool, "success": success,
                        "message": result.get("message", ""),
                        "step": completed + 1, "total": total,
                    }
                }

                if success:
                    node.mark_success(result)
                    completed += 1
                    speak = node.speak_on_success or self._default_success_speak(node, result)
                    if speak:
                        yield {"type": "sentence", "text": speak}
                else:
                    node.error  = result.get("error") or result.get("message") or "Unknown error"
                    node.result = result
                    node.status = TaskStatus.FAILED

                    if recovery_cycles >= self.MAX_RECOVERY:
                        node.mark_failed(node.error)
                        speak = node.speak_on_fail or f"Boss, '{node.description}' nahi hua."
                        yield {"type": "sentence", "text": speak}
                        continue

                    strategy, recovery_task = self._recovery.diagnose(node, graph.context)
                    logger.info(f"[ORCHESTRATOR] Recovery: {strategy} for {node.task_id}")

                    if strategy == RecoveryStrategy.RETRY and node.retry_count < node.max_retries:
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        yield {"type": "sentence", "text": f"Boss, '{node.description}' dobara try kar rahi hoon..."}
                        recovery_cycles += 1

                    elif strategy == RecoveryStrategy.INSTALL_DEP and recovery_task:
                        graph.add(recovery_task)
                        total += 1
                        node.retry_count += 1
                        node.status = TaskStatus.PENDING
                        node.dependencies = [recovery_task.task_id] + node.dependencies
                        if recovery_task.speak_on_start:
                            yield {"type": "sentence", "text": recovery_task.speak_on_start}
                        recovery_cycles += 1

                    elif strategy == RecoveryStrategy.SKIP:
                        node.mark_skipped()
                        yield {"type": "sentence", "text": f"Boss, '{node.description}' skip kar rahi hoon — aage badhti hoon."}

                    elif strategy == RecoveryStrategy.ASK_USER:
                        node.mark_failed(node.error)
                        yield {"type": "sentence", "text": f"Boss, '{node.description}' ke liye aapki help chahiye. {(node.error or '')[:100]}"}
                        yield {"type": "needs_user", "task": node.description, "error": node.error}
                    else:
                        node.mark_failed(node.error)
                        speak = node.speak_on_fail or f"Boss, '{node.description}' nahi hua. Baaki kaam continue karti hoon."
                        yield {"type": "sentence", "text": speak}

        if self._cancel_flag.is_set():
            yield {"type": "sentence", "text": "Boss, task cancel kar diya. Jitna hua woh save hai."}

        summary = graph.summary()
        yield {"type": "sentence", "text": self._build_final_speak(summary, graph)}
        yield {
            "type": "done", "summary": summary,
            "success": summary["failed"] == 0 and summary["success"] > 0,
            "context": {k: v for k, v in graph.context.items() if isinstance(v, (str, int, float, bool))},
        }
        logger.info(f"[ORCHESTRATOR] Complete: {summary}")

    def _default_success_speak(self, node, result):
        base = os.path.basename(str(result.get("path") or result.get("message") or ""))
        speaks = {
            "create_directory": f"Boss, folder '{base}' ban gaya!",
            "write_file":       f"Boss, file '{base}' likh di!",
            "open_vscode":      "Boss, VS Code open ho gaya!",
            "open_explorer":    "Boss, folder open ho gaya!",
            "run_command":      "Boss, command run ho gayi!",
            "open_website":     "Boss, website open kar di!",
            "open_app":         "Boss, app open ho gaya!",
            "move_files":       f"Boss, {result.get('count', 0)} files move ho gayi!",
            "install_package":  "Boss, package install ho gaya!",
            "create_venv":      "Boss, virtual environment ready hai!",
            "verify_path": "", "verify_process": "", "verify_output": "",
        }
        return speaks.get(node.tool, f"Boss, '{node.description}' ho gaya!")

    def _build_final_speak(self, summary, graph):
        s, f = summary["success"], summary["failed"]
        if f == 0:
            descs = [n.description for n in graph.nodes.values() if n.status == TaskStatus.SUCCESS]
            steps = ", ".join(descs) if len(descs) <= 3 else f"{s} steps"
            return f"Ho gaya Boss! {steps} -- sab kuch complete ho gaya!"
        elif s > 0:
            failed = [n.description for n in graph.nodes.values() if n.status == TaskStatus.FAILED]
            return f"Boss, {s}/{summary['total']} steps complete hue. Problem: {'; '.join(failed[:2])}."
        return "Boss, task complete nahi ho paya. Dobara try karein?"


_orchestrator: Optional[NovaOrchestrator] = None

def get_orchestrator() -> NovaOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = NovaOrchestrator()
    return _orchestrator
