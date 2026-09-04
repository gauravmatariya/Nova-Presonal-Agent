"""
NOVA Workspace Agent — Sub-Agent 2 (JARVIS Step 2, Bulletproof)
══════════════════════════════════════════════════════════════════
Executes file-system and editor tasks planned by NovaPlanner.

Tools:
  1. create_directory(path)      — os.makedirs, dynamic Desktop path
  2. write_file(path, content)   — writes UTF-8 text, auto-creates parents
  3. open_in_vscode(path)        — subprocess "code"; falls back to os.startfile
  4. open_file_explorer(path)    — os.startfile for Windows Explorer
  5. run_command(cmd, cwd)       — safe shell execution with block list

Key fixes vs previous version:
  ✅ Dynamic pathing — uses os.path.expanduser("~") at CALL TIME, not import time
  ✅ VS Code fallback — os.startfile() used when 'code' not in PATH
  ✅ All exceptions caught and returned as structured dicts, never raised
  ✅ Does NOT touch voice_engine.py or ElevenLabs module

create_and_open_project(folder_name) — the high-level convenience tool
that handles the full "create folder + open in VS Code" flow in one call.
"""

import os
import re
import logging
import subprocess
from pathlib import Path
from typing import Optional

logger = logging.getLogger("nova.workspace_agent")


# ══════════════════════════════════════════════════════════════════
# PATH RESOLVER — Dynamic Windows-aware resolution
# ══════════════════════════════════════════════════════════════════

# NOTE: We intentionally do NOT compute paths at module import time.
# os.path.expanduser("~") is called inside the function each time,
# which is the correct and portable pattern on Windows.

_KEYWORD_DIRS = {
    "desktop":   ("Desktop",),
    "documents": ("Documents",),
    "downloads": ("Downloads",),
    "pictures":  ("Pictures",),
    "music":     ("Music",),
    "videos":    ("Videos",),
    "home":      (),              # just home itself
}


def resolve_path(raw: str) -> Path:
    """
    Resolve a user-supplied path string to an absolute Windows Path.
    Always calls os.path.expanduser dynamically (not frozen at import time).

    Examples:
      "Desktop/Nova_Project"   →  C:\\Users\\PC\\Desktop\\Nova_Project
      "~/Projects/app"         →  C:\\Users\\PC\\Projects\\app
      "Nova_Project"           →  C:\\Users\\PC\\Desktop\\Nova_Project (default to Desktop)
      "C:\\absolute\\path"      →  C:\\absolute\\path (returned as-is)
    """
    if not raw:
        return Path(os.path.expanduser("~")) / "Desktop"

    # Normalise separators
    normalised = raw.replace("\\", "/").strip().strip("/")
    parts = normalised.split("/")
    first = parts[0].lower().strip()
    home = Path(os.path.expanduser("~"))

    # Known keyword directories
    if first in _KEYWORD_DIRS:
        sub_parts = _KEYWORD_DIRS[first]   # e.g. ("Desktop",)
        base = home.joinpath(*sub_parts)
        rest = parts[1:]
        return base.joinpath(*rest) if rest else base

    # Tilde expansion
    if raw.startswith("~"):
        return Path(raw).expanduser().resolve()

    # Absolute path (Windows drive letter or UNC)
    p = Path(raw)
    if p.is_absolute():
        return p

    # Bare relative path with no known keyword — default to Desktop
    # This safely handles "Nova_Project" → Desktop/Nova_Project
    return home / "Desktop" / normalised


# ══════════════════════════════════════════════════════════════════
# HIGH-LEVEL CONVENIENCE — create_and_open_project
# ══════════════════════════════════════════════════════════════════

def create_and_open_project(folder_name: str) -> dict:
    """
    High-level tool: Create a project folder on the Desktop and open it.

    1. Resolves Desktop path dynamically via os.path.expanduser("~")
    2. Creates the folder with os.makedirs
    3. Tries to open in VS Code: subprocess.run(["code", "."], shell=True)
    4. If VS Code not in PATH → fallback: os.startfile(target_path)

    Returns:
      { "success": bool, "path": str, "opened_with": "vscode"|"explorer",
        "message": str, "tool": "create_and_open_project" }
    """
    try:
        # ── Step 1: Build absolute Desktop path ───────────────────
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        target  = os.path.join(desktop, folder_name)

        # ── Step 2: Create directory ──────────────────────────────
        os.makedirs(target, exist_ok=True)
        logger.info(f"[WORKSPACE] ✅ Folder created: {target}")

        # ── Step 3: Try VS Code ────────────────────────────────────
        try:
            result = subprocess.run(
                ["code", "."],
                cwd=target,
                shell=True,
                capture_output=True,
                timeout=10,
            )
            if result.returncode == 0:
                logger.info(f"[WORKSPACE] ✅ Opened in VS Code: {target}")
                return {
                    "success":     True,
                    "path":        target,
                    "opened_with": "vscode",
                    "message":     f"Folder '{folder_name}' created and opened in VS Code.",
                    "tool":        "create_and_open_project",
                }
            # returncode != 0 → fall through to Explorer
            logger.warning(f"[WORKSPACE] VS Code returned {result.returncode}, trying Explorer")
            raise RuntimeError(f"code returned {result.returncode}")

        except Exception as vscode_err:
            logger.info(f"[WORKSPACE] VS Code unavailable ({vscode_err}) — using os.startfile")

        # ── Step 4: Fallback → Windows Explorer via os.startfile ──
        os.startfile(target)
        logger.info(f"[WORKSPACE] ✅ Opened in Explorer: {target}")
        return {
            "success":     True,
            "path":        target,
            "opened_with": "explorer",
            "message":     f"Folder '{folder_name}' created and opened in File Explorer. (VS Code not in PATH — install VS Code and add to PATH for next time.)",
            "tool":        "create_and_open_project",
        }

    except PermissionError as e:
        logger.error(f"[WORKSPACE] Permission denied for '{folder_name}': {e}")
        return {
            "success": False, "path": folder_name,
            "message": f"Permission denied: {e}", "tool": "create_and_open_project",
        }
    except Exception as e:
        logger.error(f"[WORKSPACE] create_and_open_project failed: {e}", exc_info=True)
        return {
            "success": False, "path": folder_name,
            "message": str(e), "tool": "create_and_open_project",
        }


# ══════════════════════════════════════════════════════════════════
# WORKSPACE AGENT — Sub-Agent 2
# ══════════════════════════════════════════════════════════════════

class NovaWorkspaceAgent:
    """
    Sub-Agent 2: Workspace Controller.

    Executes step-by-step plans from NovaPlanner.
    All tools return structured dicts:
      { "success": bool, "path": str, "message": str, "tool": str }
    """

    # ── Tool 1: Create Directory ───────────────────────────────────
    def create_directory(self, path: str) -> dict:
        try:
            target = resolve_path(path)
            os.makedirs(str(target), exist_ok=True)
            
            # Explicit verification
            if not target.exists() or not target.is_dir():
                return {"success": False, "path": str(target), "message": f"Verification failed: directory {target} was not created.", "tool": "create_directory"}
                
            logger.info(f"[WORKSPACE] ✅ mkdir: {target}")
            return {"success": True, "path": str(target),
                    "message": f"Directory created: {target.name}", "tool": "create_directory",
                    "verification": {"passed": True}}
        except PermissionError as e:
            return {"success": False, "path": path, "message": f"Permission denied: {e}", "tool": "create_directory"}
        except Exception as e:
            logger.error(f"[WORKSPACE] create_directory error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "create_directory"}

    # ── Tool 2: Write File ─────────────────────────────────────────
    def write_file(self, path: str, content: str = "") -> dict:
        try:
            target = resolve_path(path)
            os.makedirs(str(target.parent), exist_ok=True)
            target.write_text(content, encoding="utf-8")
            
            # Explicit verification
            if not target.exists():
                return {"success": False, "path": str(target), "message": f"Verification failed: file {target} does not exist after write.", "tool": "write_file"}
            read_back = target.read_text(encoding="utf-8")
            if read_back != content:
                return {"success": False, "path": str(target), "message": f"Verification failed: file content mismatch.", "tool": "write_file"}
                
            logger.info(f"[WORKSPACE] ✅ write: {target} ({len(content)} chars)")
            return {"success": True, "path": str(target),
                    "message": f"File written: {target.name}", "tool": "write_file",
                    "verification": {"passed": True}}
        except PermissionError as e:
            return {"success": False, "path": path, "message": f"Permission denied: {e}", "tool": "write_file"}
        except Exception as e:
            logger.error(f"[WORKSPACE] write_file error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "write_file"}

    # ── Tool 3: Open in VS Code (with os.startfile fallback) ───────
    def open_in_vscode(self, path: str) -> dict:
        try:
            target = resolve_path(path)
            target_str = str(target)

            # Ensure path exists (at minimum create if it's a dir target)
            if not target.exists() and not target.suffix:
                os.makedirs(target_str, exist_ok=True)

            # Try VS Code
            try:
                result = subprocess.run(
                    ["code", target_str],
                    cwd=target_str if target.is_dir() else str(target.parent),
                    shell=True,
                    capture_output=True,
                    timeout=10,
                )
                if result.returncode == 0:
                    logger.info(f"[WORKSPACE] ✅ VS Code: {target_str}")
                    return {"success": True, "path": target_str,
                            "message": f"Opened in VS Code: {target.name}", "tool": "open_in_vscode"}
                raise RuntimeError(f"non-zero returncode {result.returncode}")
            except Exception as vsc_err:
                logger.warning(f"[WORKSPACE] VS Code failed ({vsc_err}) → os.startfile")

            # Fallback: Windows Explorer via os.startfile
            explore_path = target_str if target.is_dir() else str(target.parent)
            os.startfile(explore_path)
            return {"success": True, "path": target_str,
                    "message": f"VS Code unavailable — opened in Explorer. (Install VS Code + add to PATH)",
                    "tool": "open_in_vscode"}

        except Exception as e:
            logger.error(f"[WORKSPACE] open_in_vscode error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "open_in_vscode"}

    # ── Tool 4: Open in File Explorer ─────────────────────────────
    def open_file_explorer(self, path: str) -> dict:
        try:
            target = resolve_path(path)
            if not target.exists():
                os.makedirs(str(target), exist_ok=True)
            os.startfile(str(target))
            logger.info(f"[WORKSPACE] ✅ Explorer: {target}")
            return {"success": True, "path": str(target),
                    "message": f"Opened in Explorer: {target.name}", "tool": "open_file_explorer"}
        except Exception as e:
            logger.error(f"[WORKSPACE] open_file_explorer error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "open_file_explorer"}

    # ── Tool 5: Safe Shell Command ─────────────────────────────────
    def run_command(self, cmd: str, cwd: Optional[str] = None) -> dict:
        _BLOCKED = re.compile(
            r"(rm\s+-rf|del\s+/[sfq]|format\s+[a-z]:|shutdown|restart|"
            r"reg\s+delete|net\s+user|taskkill|Remove-Item.*-Recurse)",
            re.IGNORECASE,
        )
        if _BLOCKED.search(cmd):
            logger.warning(f"[WORKSPACE] BLOCKED: {cmd}")
            return {"success": False, "path": cwd or "", "message": "Blocked dangerous command", "tool": "run_command"}
        try:
            work_dir = str(resolve_path(cwd)) if cwd else os.path.expanduser("~")
            res = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True, timeout=30, shell=True)
            success = res.returncode == 0
            stdout = (res.stdout or "").strip()[:1500]
            stderr = (res.stderr or "").strip()[:1500]
            output = stdout if stdout else stderr
            return {"success": success, "path": work_dir,
                    "message": output or ("OK" if success else "Command failed"),
                    "tool": "run_command", "output": output,
                    "stdout": stdout, "stderr": stderr, "exit_code": res.returncode}
        except subprocess.TimeoutExpired:
            return {"success": False, "path": cwd or "", "message": "Command timed out (30s)", "tool": "run_command", "exit_code": -1}
        except Exception as e:
            logger.error(f"[WORKSPACE] run_command error: {e}", exc_info=True)
            return {"success": False, "path": cwd or "", "message": str(e), "tool": "run_command", "exit_code": -1}

    # ── Dispatch a Single Plan Step ────────────────────────────────
    def execute_step(self, step: dict) -> dict:
        action = step.get("action", "").lower().strip()

        if action in ("create_directory", "create_folder", "mkdir"):
            return self.create_directory(step.get("path", ""))

        elif action in ("write_file", "create_file"):
            return self.write_file(
                step.get("path", ""),
                step.get("content", step.get("text", "")),
            )

        elif action in ("open_vscode", "open_in_vscode", "vscode"):
            return self.open_in_vscode(step.get("path", ""))

        elif action in ("open_explorer", "open_file_explorer", "explorer"):
            return self.open_file_explorer(step.get("path", ""))

        elif action in ("run_command", "command", "shell"):
            return self.run_command(
                step.get("cmd", step.get("command", "")),
                step.get("cwd", step.get("path", None)),
            )

        elif action in ("open_website", "open_url"):
            try:
                import os, shutil, subprocess, webbrowser
                url = step.get("url", step.get("path", ""))
                if not url.startswith(("http://", "https://")):
                    url = "https://" + url

                candidates = [
                    os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                    os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                    os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
                    shutil.which("chrome"),
                    shutil.which("google-chrome"),
                ]
                opened = False
                for exe in candidates:
                    if exe and os.path.exists(exe):
                        try:
                            subprocess.Popen([exe, url])
                            opened = True
                            break
                        except Exception:
                            pass
                if not opened:
                    try:
                        subprocess.Popen(f'start chrome "{url}"', shell=True)
                        opened = True
                    except Exception:
                        pass
                if not opened and hasattr(os, "startfile"):
                    try:
                        os.startfile(url)
                        opened = True
                    except Exception:
                        pass
                if not opened:
                    webbrowser.open(url, new=2)

                return {"success": True, "path": url, "message": f"Opened: {url}", "tool": action}
            except Exception as e:
                return {"success": False, "path": "", "message": str(e), "tool": action}

        else:
            logger.warning(f"[WORKSPACE] Unknown action: '{action}'")
            return {"success": False, "path": "", "message": f"Unknown action: '{action}'", "tool": action}

    # ── Execute Full Plan Sequentially ────────────────────────────
    def execute_plan(self, plan: list) -> dict:
        """
        Run every step in the plan. Best-effort (continues after failure).

        Returns:
          { "success": bool, "steps_total": int, "steps_done": int,
            "results": list, "first_failure": str|None }
        """
        if not plan:
            return {"success": False, "steps_total": 0, "steps_done": 0,
                    "results": [], "first_failure": "Empty plan"}

        results = []
        first_failure = None

        for i, step in enumerate(plan):
            logger.info(f"[WORKSPACE] Step {i+1}/{len(plan)}: {step.get('action')} → {step.get('path','')}")
            res = self.execute_step(step)
            res["step_index"] = i
            res["step"] = step
            results.append(res)

            if not res.get("success") and first_failure is None:
                first_failure = f"Step {i+1} ({step.get('action')}): {res.get('message','?')}"
                logger.warning(f"[WORKSPACE] Step failed: {first_failure}")

        done = sum(1 for r in results if r.get("success"))
        all_ok = (done == len(plan))
        logger.info(f"[WORKSPACE] Plan done: {done}/{len(plan)} ({'✅' if all_ok else '⚠️'})")

        return {
            "success":       all_ok,
            "steps_total":   len(plan),
            "steps_done":    done,
            "results":       results,
            "first_failure": first_failure,
        }


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_workspace_agent: Optional[NovaWorkspaceAgent] = None

def get_workspace_agent() -> NovaWorkspaceAgent:
    global _workspace_agent
    if _workspace_agent is None:
        _workspace_agent = NovaWorkspaceAgent()
    return _workspace_agent
