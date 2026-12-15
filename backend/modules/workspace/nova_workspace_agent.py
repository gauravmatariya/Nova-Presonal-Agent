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
import time
import shutil
import logging
import subprocess
from pathlib import Path
from typing import Optional, Dict, List, Any, Union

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

    # ── Tool 1: Create Directory / Folder ──────────────────────────
    def create_directory(self, path: str) -> dict:
        return self.create_folder(path)

    def create_folder(self, path: str) -> dict:
        t0 = time.time()
        try:
            target = resolve_path(path)
            os.makedirs(str(target), exist_ok=True)

            # Explicit verification
            if not target.exists() or not target.is_dir():
                return {
                    "success": False, "path": str(target),
                    "message": f"Verification failed: directory '{target}' was not created.",
                    "tool": "create_folder", "verification": {"passed": False}
                }

            logger.info(f"[WORKSPACE] ✅ mkdir: {target}")
            return {
                "success": True, "path": str(target),
                "message": f"Folder created: {target.name}", "tool": "create_folder",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": True, "type": "DIRECTORY_EXISTS"}
            }
        except PermissionError as e:
            return {"success": False, "path": path, "message": f"Permission denied: {e}", "tool": "create_folder", "requires_elevation": True}
        except Exception as e:
            logger.error(f"[WORKSPACE] create_folder error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "create_folder"}

    # ── Tool 2: Create / Write File ────────────────────────────────
    def create_file(self, path: str, content: str = "") -> dict:
        return self.write_file(path, content)

    def write_file(self, path: str, content: str = "") -> dict:
        t0 = time.time()
        try:
            target = resolve_path(path)
            os.makedirs(str(target.parent), exist_ok=True)
            target.write_text(content, encoding="utf-8")

            # Explicit verification
            if not target.exists():
                return {
                    "success": False, "path": str(target),
                    "message": f"Verification failed: file '{target}' does not exist after write.",
                    "tool": "write_file", "verification": {"passed": False}
                }
            read_back = target.read_text(encoding="utf-8")
            if read_back != content:
                return {
                    "success": False, "path": str(target),
                    "message": "Verification failed: file content mismatch.",
                    "tool": "write_file", "verification": {"passed": False}
                }

            logger.info(f"[WORKSPACE] ✅ write: {target} ({len(content)} chars)")
            return {
                "success": True, "path": str(target),
                "message": f"File written: {target.name}", "tool": "write_file",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": True, "type": "FILE_CONTENT_MATCH"}
            }
        except PermissionError as e:
            return {"success": False, "path": path, "message": f"Permission denied: {e}", "tool": "write_file", "requires_elevation": True}
        except Exception as e:
            logger.error(f"[WORKSPACE] write_file error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "write_file"}

    # ── Tool 3: Read File ──────────────────────────────────────────
    def read_file(self, path: str) -> dict:
        t0 = time.time()
        try:
            target = resolve_path(path)
            if not target.exists() or not target.is_file():
                return {
                    "success": False, "path": str(target),
                    "message": f"File '{target}' not found.",
                    "tool": "read_file", "verification": {"passed": False}
                }
            content = target.read_text(encoding="utf-8")
            return {
                "success": True, "path": str(target), "content": content,
                "size_bytes": len(content), "tool": "read_file",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": True, "type": "FILE_EXISTS"}
            }
        except Exception as e:
            return {"success": False, "path": path, "message": str(e), "tool": "read_file"}

    # ── Tool 4: Modify File ────────────────────────────────────────
    def modify_file(self, path: str, content: str = "") -> dict:
        return self.write_file(path, content)

    # ── Tool 5: Rename File / Folder ───────────────────────────────
    def rename_file(self, old_path: str, new_name_or_path: str) -> dict:
        t0 = time.time()
        try:
            src = resolve_path(old_path)
            if not src.exists():
                return {"success": False, "path": str(src), "message": f"Source '{src}' does not exist.", "tool": "rename_file"}

            # If new_name_or_path is just a filename, keep same directory
            if "/" not in new_name_or_path and "\\" not in new_name_or_path:
                dst = src.parent / new_name_or_path
            else:
                dst = resolve_path(new_name_or_path)

            src.rename(dst)

            # Verification: old gone + new exists
            verified = (not src.exists()) and dst.exists()
            return {
                "success": verified, "old_path": str(src), "new_path": str(dst),
                "path": str(dst),
                "message": f"Renamed to {dst.name}" if verified else "Rename verification failed",
                "tool": "rename_file",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": verified, "type": "RENAME_VERIFIED"}
            }
        except Exception as e:
            return {"success": False, "path": old_path, "message": str(e), "tool": "rename_file"}

    # ── Tool 6: Copy File / Folder ─────────────────────────────────
    def copy_file(self, src_path: str, dst_path: str) -> dict:
        t0 = time.time()
        try:
            src = resolve_path(src_path)
            dst = resolve_path(dst_path)
            if not src.exists():
                return {"success": False, "path": str(src), "message": f"Source '{src}' does not exist.", "tool": "copy_file"}

            if src.is_dir():
                shutil.copytree(str(src), str(dst), dirs_exist_ok=True)
            else:
                os.makedirs(str(dst.parent), exist_ok=True)
                shutil.copy2(str(src), str(dst))

            # Verification: both exist
            verified = src.exists() and dst.exists()
            return {
                "success": verified, "src": str(src), "dst": str(dst), "path": str(dst),
                "message": f"Copied to {dst.name}", "tool": "copy_file",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": verified, "type": "COPY_VERIFIED"}
            }
        except Exception as e:
            return {"success": False, "path": src_path, "message": str(e), "tool": "copy_file"}

    # ── Tool 7: Move File / Folder ─────────────────────────────────
    def move_file(self, src_path: str, dst_path: str) -> dict:
        t0 = time.time()
        try:
            src = resolve_path(src_path)
            dst = resolve_path(dst_path)
            if not src.exists():
                return {"success": False, "path": str(src), "message": f"Source '{src}' does not exist.", "tool": "move_file"}

            shutil.move(str(src), str(dst))

            # Verification: old gone + new exists
            verified = (not src.exists()) and dst.exists()
            return {
                "success": verified, "src": str(src), "dst": str(dst), "path": str(dst),
                "message": f"Moved to {dst.name}", "tool": "move_file",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": verified, "type": "MOVE_VERIFIED"}
            }
        except Exception as e:
            return {"success": False, "path": src_path, "message": str(e), "tool": "move_file"}

    # ── Tool 8: Delete File / Folder ───────────────────────────────
    def delete_file(self, path: str) -> dict:
        t0 = time.time()
        try:
            target = resolve_path(path)
            if not target.exists():
                return {"success": True, "path": str(target), "message": "Target already absent.", "tool": "delete_file"}

            if target.is_dir():
                shutil.rmtree(str(target))
            else:
                target.unlink()

            verified = not target.exists()
            return {
                "success": verified, "path": str(target),
                "message": f"Deleted {target.name}", "tool": "delete_file",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": verified}
            }
        except Exception as e:
            return {"success": False, "path": path, "message": str(e), "tool": "delete_file"}

    # ── Tool 9: Open in File Explorer ──────────────────────────────
    def open_file_explorer(self, path: str) -> dict:
        t0 = time.time()
        try:
            target = resolve_path(path)
            if not target.exists():
                os.makedirs(str(target), exist_ok=True)
            os.startfile(str(target))
            time.sleep(0.3)

            # Bring File Explorer to front
            try:
                from modules.automation import WindowManager
                wm = WindowManager()
                wm.focus_window("Explorer")
            except Exception:
                pass

            logger.info(f"[WORKSPACE] ✅ Explorer: {target}")
            return {
                "success": True, "path": str(target),
                "message": f"Opened in Explorer: {target.name}", "tool": "open_file_explorer",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": True, "type": "DIRECTORY_EXISTS"}
            }
        except Exception as e:
            logger.error(f"[WORKSPACE] open_file_explorer error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "open_file_explorer"}

    # ── Tool 10: Open in VS Code ───────────────────────────────────
    def open_in_vscode(self, path: str) -> dict:
        return self.open_vscode(path)

    def open_vscode(self, path: str) -> dict:
        t0 = time.time()
        try:
            target = resolve_path(path)
            target_str = str(target)

            if not target.exists() and not target.suffix:
                os.makedirs(target_str, exist_ok=True)

            from modules.agent import smart_open_app
            contract = smart_open_app("vscode", wait_for_verification=True, args=[target_str])
            duration_ms = round((time.time() - t0) * 1000, 1)

            if contract.is_success:
                logger.info(f"[WORKSPACE] ✅ VS Code opened successfully: {target_str}")
                return {
                    "success": True,
                    "path": target_str,
                    "message": f"Opened in VS Code: {target.name}",
                    "tool": "open_vscode",
                    "duration_ms": duration_ms,
                    "verification": contract.verification,
                }
            else:
                logger.warning(f"[WORKSPACE] ❌ VS Code launch failed: {contract.error_message}")
                return {
                    "success": False,
                    "path": target_str,
                    "message": contract.error_message or f"Failed to open '{target.name}' in VS Code.",
                    "tool": "open_vscode",
                    "duration_ms": duration_ms,
                    "verification": contract.verification,
                }
        except Exception as e:
            logger.error(f"[WORKSPACE] open_vscode error: {e}", exc_info=True)
            return {"success": False, "path": path, "message": str(e), "tool": "open_vscode"}

    # ── Tool 11: Run CMD ───────────────────────────────────────────
    def run_cmd(self, cmd: str, cwd: Optional[str] = None, timeout: float = 30.0) -> dict:
        t0 = time.time()
        work_dir = str(resolve_path(cwd)) if cwd else os.path.expanduser("~")
        try:
            full_cmd = f'cmd.exe /c "{cmd}"'
            res = subprocess.run(full_cmd, cwd=work_dir, capture_output=True, text=True, timeout=timeout, shell=True)
            duration_ms = round((time.time() - t0) * 1000, 1)
            stdout = (res.stdout or "").strip()
            stderr = (res.stderr or "").strip()
            output = stdout if stdout else stderr
            return {
                "success": res.returncode == 0,
                "tool": "run_cmd",
                "command": cmd,
                "cwd": work_dir,
                "exit_code": res.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "output": output,
                "duration_ms": duration_ms,
                "verification": {"passed": res.returncode == 0, "type": "COMMAND_EXIT_SUCCESS"}
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False, "tool": "run_cmd", "command": cmd, "cwd": work_dir,
                "exit_code": -1, "output": f"Timed out after {timeout}s",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": False, "type": "TIMEOUT"}
            }
        except Exception as e:
            return {
                "success": False, "tool": "run_cmd", "command": cmd, "cwd": work_dir,
                "exit_code": -1, "output": str(e), "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": False}
            }

    # ── Tool 12: Run PowerShell ────────────────────────────────────
    def run_powershell(self, cmd: str, cwd: Optional[str] = None, timeout: float = 30.0) -> dict:
        t0 = time.time()
        work_dir = str(resolve_path(cwd)) if cwd else os.path.expanduser("~")
        try:
            full_cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd]
            res = subprocess.run(full_cmd, cwd=work_dir, capture_output=True, text=True, timeout=timeout)
            duration_ms = round((time.time() - t0) * 1000, 1)
            stdout = (res.stdout or "").strip()
            stderr = (res.stderr or "").strip()
            output = stdout if stdout else stderr
            return {
                "success": res.returncode == 0,
                "tool": "run_powershell",
                "command": cmd,
                "cwd": work_dir,
                "exit_code": res.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "output": output,
                "duration_ms": duration_ms,
                "verification": {"passed": res.returncode == 0, "type": "COMMAND_EXIT_SUCCESS"}
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False, "tool": "run_powershell", "command": cmd, "cwd": work_dir,
                "exit_code": -1, "output": f"Timed out after {timeout}s",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": False, "type": "TIMEOUT"}
            }
        except Exception as e:
            return {
                "success": False, "tool": "run_powershell", "command": cmd, "cwd": work_dir,
                "exit_code": -1, "output": str(e), "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": False}
            }

    # ── Tool 13: Run Code ──────────────────────────────────────────
    def run_code(self, file_or_code: str, language: str = "python", cwd: Optional[str] = None, timeout: float = 30.0) -> dict:
        t0 = time.time()
        work_dir = str(resolve_path(cwd)) if cwd else os.path.expanduser("~")

        # Determine if file_or_code is an existing file path
        target_path = resolve_path(file_or_code)
        if target_path.exists() and target_path.is_file():
            run_target = str(target_path)
            work_dir = str(target_path.parent)
        else:
            # It's raw code: write to a temporary file in cwd
            ext = ".py" if language.lower() in ("python", "py") else ".js"
            tmp_file = Path(work_dir) / f"_nova_temp_exec{ext}"
            tmp_file.write_text(file_or_code, encoding="utf-8")
            run_target = str(tmp_file)

        if language.lower() in ("python", "py"):
            import sys
            py_exe = sys.executable
            cmd = [py_exe, run_target]
        elif language.lower() in ("javascript", "node", "js"):
            cmd = ["node", run_target]
        else:
            cmd = [file_or_code]

        try:
            res = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True, timeout=timeout)
            duration_ms = round((time.time() - t0) * 1000, 1)
            stdout = (res.stdout or "").strip()
            stderr = (res.stderr or "").strip()
            return {
                "success": res.returncode == 0,
                "tool": "run_code",
                "language": language,
                "file": run_target,
                "cwd": work_dir,
                "exit_code": res.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "output": stdout if stdout else stderr,
                "duration_ms": duration_ms,
                "verification": {"passed": res.returncode == 0, "type": "COMMAND_EXIT_SUCCESS"}
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False, "tool": "run_code", "exit_code": -1,
                "output": f"Execution timed out after {timeout}s",
                "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": False, "type": "TIMEOUT"}
            }
        except Exception as e:
            return {
                "success": False, "tool": "run_code", "exit_code": -1,
                "output": str(e), "duration_ms": round((time.time() - t0) * 1000, 1),
                "verification": {"passed": False}
            }

    # ── Tool 14: Safe General Shell Command ─────────────────────────
    def run_command(self, cmd: str, cwd: Optional[str] = None) -> dict:
        _BLOCKED = re.compile(
            r"(rm\s+-rf|del\s+/[sfq]|format\s+[a-z]:|shutdown|restart|"
            r"reg\s+delete|net\s+user|taskkill|Remove-Item.*-Recurse)",
            re.IGNORECASE,
        )
        if _BLOCKED.search(cmd):
            logger.warning(f"[WORKSPACE] BLOCKED: {cmd}")
            return {"success": False, "path": cwd or "", "message": "Blocked dangerous command", "tool": "run_command"}
        return self.run_cmd(cmd, cwd=cwd)

    # ── Dispatch a Single Plan Step ────────────────────────────────
    def execute_step(self, step: dict) -> dict:
        action = step.get("action", "").lower().strip()

        if action in ("create_directory", "create_folder", "mkdir"):
            return self.create_folder(step.get("path", ""))

        elif action in ("write_file", "create_file"):
            return self.write_file(
                step.get("path", ""),
                step.get("content", step.get("text", "")),
            )

        elif action in ("read_file", "read"):
            return self.read_file(step.get("path", ""))

        elif action in ("rename_file", "rename"):
            return self.rename_file(step.get("old_path", step.get("path", "")), step.get("new_path", step.get("target", "")))

        elif action in ("copy_file", "copy"):
            return self.copy_file(step.get("src", step.get("path", "")), step.get("dst", step.get("target", "")))

        elif action in ("move_file", "move"):
            return self.move_file(step.get("src", step.get("path", "")), step.get("dst", step.get("target", "")))

        elif action in ("delete_file", "delete", "remove"):
            return self.delete_file(step.get("path", ""))

        elif action in ("open_vscode", "open_in_vscode", "vscode"):
            return self.open_vscode(step.get("path", ""))

        elif action in ("open_explorer", "open_file_explorer", "explorer"):
            return self.open_file_explorer(step.get("path", ""))

        elif action in ("run_powershell", "powershell", "ps"):
            return self.run_powershell(
                step.get("cmd", step.get("command", "")),
                step.get("cwd", step.get("path", None)),
            )

        elif action in ("run_cmd", "cmd"):
            return self.run_cmd(
                step.get("cmd", step.get("command", "")),
                step.get("cwd", step.get("path", None)),
            )

        elif action in ("run_code", "run_python", "run_script"):
            return self.run_code(
                step.get("file", step.get("path", step.get("code", ""))),
                language=step.get("language", "python"),
                cwd=step.get("cwd", None),
            )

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
