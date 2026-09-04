"""
NOVA Goal Planner -- v2.0
═══════════════════════════════════════════════════════════════════
Cross-agent task decomposition engine for compound user goals.
Converts high-level goals into dependency-aware TaskGraphs with:
  • Explicit DAG dependencies
  • Resource locking (KEYBOARD_FOCUS, MOUSE_CONTROL, BROWSER)
  • Milestone checkpoints
  • Intermediate and post-action verification tasks
  • Support for 100+ subtask scaling

Uses Groq LLM with structured JSON output, with comprehensive
rule-based fallback when offline or unavailable.
"""

import os
import re
import json
import uuid
import logging
from typing import Optional, List, Dict, Any
from pathlib import Path

logger = logging.getLogger("nova.goal_planner")

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL   = "qwen/qwen3.8-27b"

_SYSTEM_PROMPT = """\
You are an autonomous task planner for Nova, an advanced Windows AI companion.
Your job is to decompose compound user goals into a structured JSON array of dependency-aware tasks.

AVAILABLE TOOLS (use EXACTLY these strings in "tool" field):
  create_directory  - create a folder: {"path": "Desktop/Name"}
  write_file        - create/write a file: {"path": "Desktop/Name/main.py", "content": "print('Hello')"}
  open_vscode       - open folder in VS Code: {"path": "Desktop/Name"}
  open_explorer     - open folder in File Explorer: {"path": "Desktop/Name"}
  run_command       - run a shell command: {"cmd": "python main.py", "cwd": "Desktop/Name"}
  run_code          - run a python script: {"path": "Desktop/Name/main.py", "cwd": "Desktop/Name"}
  open_website      - open URL in browser: {"url": "https://example.com"}
  open_tabs         - open multiple URLs in tabs: {"urls": ["https://google.com", "https://youtube.com"]}
  open_app          - open desktop app: {"app": "calculator" | "notepad" | "chrome" | "code"}
  app_input         - type or keystrokes: {"window": "Calculator", "keys": ["1","2","5","*","2","5","="], "text": "hello"}
  focus_window      - focus window: {"window": "Calculator"}
  wait              - wait N seconds: {"seconds": 2}
  move_files        - move files: {"source": "Downloads", "destination": "Desktop/Folder", "pattern": "*.mp4"}
  list_files        - list files: {"path": "Downloads", "pattern": "*"}
  verify_path       - check if file/folder exists: {"path": "Desktop/Name"}
  verify_process    - check if process running: {"process": "calc.exe"}
  verify_output     - check command stdout: {"expected": "Hello Nova"}
  install_package   - pip install: {"package": "requests"}

TASK NODE FIELDS:
  task_id: unique string ("t1", "t2", etc.)
  description: human readable step title
  tool: one of the tools above
  params: dictionary of tool parameters
  dependencies: array of task_id prerequisites that must succeed before this task
  critical: true if failure blocks subsequent tasks, false if optional
  checkpoint: string name (e.g. "checkpoint_folder_created", "checkpoint_files_written")
  required_locks: ["KEYBOARD_FOCUS"] or ["MOUSE_CONTROL"] for interactive UI apps

RULES:
  1. The first task always has dependencies: []
  2. Sequential tasks must depend on prior task IDs: ["t1"], ["t2"]
  3. Include a verification task (verify_path, verify_output, etc.) after major state changes
  4. Calculator / Notepad inputs MUST have required_locks: ["KEYBOARD_FOCUS"]
  5. Never hardcode full user paths like C:\\Users\\... — use Desktop/FolderName or Downloads
  6. Return ONLY a valid JSON array. No markdown, no commentary.
"""


def _call_groq(message: str, api_key: str) -> str:
    import requests as req_lib
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"Goal: {message}"},
        ],
        "temperature": 0.1,
        "max_tokens": 1500,
        "stream": False,
    }
    resp = req_lib.post(
        GROQ_API_URL, json=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        timeout=20,
    )
    if resp.status_code == 200:
        return resp.json()["choices"][0]["message"]["content"]
    raise ValueError(f"Groq API error {resp.status_code}: {resp.text[:200]}")


def _extract_json(raw: str) -> list:
    text = raw.strip()
    text = re.sub(r"`(?:json)?\s*", "", text).replace("`", "").strip()
    m = re.search(r"\[.*\]", text, re.DOTALL)
    if m:
        try:
            result = json.loads(m.group(0))
            if isinstance(result, list):
                return result
        except Exception:
            pass
    try:
        result = json.loads(text)
        if isinstance(result, list):
            return result
    except Exception:
        pass
    raise ValueError(f"Could not extract JSON array from: {raw[:200]}")


def _extract_name(message: str) -> str:
    # First check explicit folder/project associations
    patterns = [
        r'([A-Za-z0-9_\-]{2,30})\s+(?:folder|project|directory)\b',
        r'(?:folder|project|directory)\s+([A-Za-z0-9_\-]{2,30})\b',
        r'(?:named?|called?|naam\s+(?:ka|ki|ke|se)?)\s+["\']?([A-Za-z0-9_\-\s]{2,30})["\']?',
        r'"([A-Za-z0-9_\-]{2,30})"\s+(?:folder|project|directory)',
        r'(?:folder|project|directory)\s+"([A-Za-z0-9_\-]{2,30})"',
    ]
    for pat in patterns:
        m = re.search(pat, message, re.IGNORECASE)
        if m:
            name = re.sub(r"[^\w\-]", "_", m.group(1).strip()).strip("_")
            if name and len(name) > 1 and name.lower() not in ("main_py", "python", "code"):
                return name

    # Fallback to general quotes if not code print
    if "print(" not in message:
        m_quote = re.search(r'["\']([A-Za-z0-9_\-]{2,30})["\']', message)
        if m_quote:
            return m_quote.group(1).strip()

    return ""


def _extract_filename(message: str) -> str:
    m = re.search(r'(\w+\.(?:py|js|ts|html|css|txt|json|md))', message)
    return m.group(1) if m else ""


def _extract_code(message: str) -> str:
    m = re.search(r'`(?:\w+)?\s*(.*?)`', message, re.DOTALL)
    if m:
        return m.group(1).strip()
    # Check for print(...) pattern in text
    m2 = re.search(r'(print\s*\([^\)]*\))', message)
    if m2:
        return f"{m2.group(1)}\n"
    return ""


def _rule_based_plan(message: str) -> list:
    """
    Deterministic rule-based decomposition engine.
    Handles standard development, browser, file organization, and calculator workflows.
    """
    msg = message.lower()
    tasks = []
    tid_counter = [0]

    def tid():
        tid_counter[0] += 1
        return f"t{tid_counter[0]}"

    # ── Flow 1: Calculator Workflow ───────────────────────────────
    if "calculator" in msg or "calculate" in msg or ("rechner" in msg):
        m_calc = re.search(r'(\d+)\s*([\+\-\*\/xX])\s*(\d+)', message)
        t1 = tid()
        tasks.append({
            "task_id": t1, "description": "Open Calculator",
            "tool": "open_app", "params": {"app": "calculator"},
            "dependencies": [], "critical": True,
            "speak_on_start": "Calculator open kar rahi hoon...",
            "speak_on_success": "Calculator open ho gaya!",
        })
        t2 = tid()
        tasks.append({
            "task_id": t2, "description": "Focus Calculator window",
            "tool": "focus_window", "params": {"window": "Calculator"},
            "dependencies": [t1], "critical": True,
            "required_locks": ["KEYBOARD_FOCUS"],
        })
        if m_calc:
            num1, op, num2 = m_calc.group(1), m_calc.group(2), m_calc.group(3)
            op = "*" if op.lower() == "x" else op
            keys = list(num1) + [op] + list(num2) + ["="]
            t3 = tid()
            tasks.append({
                "task_id": t3, "description": f"Calculate {num1} {op} {num2}",
                "tool": "app_input",
                "params": {"window": "Calculator", "keys": keys},
                "dependencies": [t2], "critical": True,
                "required_locks": ["KEYBOARD_FOCUS"],
                "speak_on_success": f"Calculation complete: {num1} {op} {num2}!",
            })
        return tasks

    # ── Flow 2: Multi-Tab Browser Request ─────────────────────────
    web_keywords = ["youtube", "google", "github", "instagram", "twitter",
                    "facebook", "netflix", "gmail", "linkedin", "stackoverflow",
                    "whatsapp", "reddit", "spotify", "amazon", "flipkart"]
    websites = [kw for kw in web_keywords if kw in msg]

    if len(websites) >= 2 or ("tab" in msg and len(websites) >= 1):
        url_map = {
            "youtube": "https://www.youtube.com", "google": "https://www.google.com",
            "github": "https://github.com", "instagram": "https://www.instagram.com",
            "twitter": "https://twitter.com", "facebook": "https://www.facebook.com",
            "netflix": "https://www.netflix.com", "gmail": "https://mail.google.com",
            "linkedin": "https://www.linkedin.com", "stackoverflow": "https://stackoverflow.com",
            "whatsapp": "https://web.whatsapp.com", "reddit": "https://www.reddit.com",
            "spotify": "https://open.spotify.com", "amazon": "https://www.amazon.in",
            "flipkart": "https://www.flipkart.com",
        }
        urls = [url_map.get(s, f"https://www.{s}.com") for s in websites]
        t1 = tid()
        tasks.append({
            "task_id": t1, "description": "Ensure Chrome is running",
            "tool": "open_app", "params": {"app": "chrome"},
            "dependencies": [], "critical": False,
        })
        t2 = tid()
        tasks.append({
            "task_id": t2, "description": f"Open {len(urls)} websites in separate tabs",
            "tool": "open_tabs", "params": {"urls": urls},
            "dependencies": [t1], "critical": True,
            "required_locks": ["CURRENT_BROWSER_SESSION"],
            "speak_on_start": "Chrome me tabs open kar rahi hoon...",
            "speak_on_success": "Saare requested websites tabs me open ho gaye!",
        })
        t3 = tid()
        tasks.append({
            "task_id": t3, "description": "Focus Chrome window",
            "tool": "focus_window", "params": {"window": "chrome"},
            "dependencies": [t2], "critical": False,
        })
        return tasks

    # ── Flow 3: Move / Organize Files ─────────────────────────────
    wants_move = any(kw in msg for kw in ["move", "shift", "copy", "organize"])
    if wants_move:
        folder_name = _extract_name(message) or "ProjectReels"
        src = "Downloads"
        dst = f"Desktop/{folder_name}"
        pattern = "*.mp4" if "mp4" in msg else "*"
        t1 = tid()
        tasks.append({
            "task_id": t1, "description": f"Discover files in {src}",
            "tool": "list_files", "params": {"path": src, "pattern": pattern},
            "dependencies": [], "critical": False,
        })
        t2 = tid()
        tasks.append({
            "task_id": t2, "description": f"Create destination folder {folder_name}",
            "tool": "create_directory", "params": {"path": dst},
            "dependencies": [t1], "critical": True,
            "checkpoint": "checkpoint_dest_folder_created",
        })
        t3 = tid()
        tasks.append({
            "task_id": t3, "description": f"Move {pattern} files to {folder_name}",
            "tool": "move_files", "params": {"source": src, "destination": dst, "pattern": pattern},
            "dependencies": [t2], "critical": True,
            "checkpoint": "checkpoint_files_moved",
            "speak_on_success": "Files successfully move ho gayi!",
        })
        t4 = tid()
        tasks.append({
            "task_id": t4, "description": f"Verify destination folder",
            "tool": "verify_path", "params": {"path": dst},
            "dependencies": [t3], "critical": True,
        })
        t5 = tid()
        tasks.append({
            "task_id": t5, "description": "Open destination in File Explorer",
            "tool": "open_explorer", "params": {"path": dst},
            "dependencies": [t4], "critical": False,
            "speak_on_success": "Folder open kar diya!",
        })
        return tasks

    # ── Flow 4: Development / Coding Workflow (Main Goal) ─────────
    folder_name = _extract_name(message) or "AutoTestProject"
    wants_folder = any(kw in msg for kw in ["folder", "directory", "project", "banao", "create", "make"])
    wants_vscode = any(kw in msg for kw in ["vscode", "vs code", "code", "editor", "kholo", "open"])
    wants_file   = any(kw in msg for kw in ["file", "main.py", ".py", "script", "code", "likho", "write"])
    wants_run    = any(kw in msg for kw in ["run", "chala", "chalao", "execute"])

    file_name = _extract_filename(message) or "main.py"
    code_content = _extract_code(message)
    if not code_content:
        if "hello nova" in msg:
            code_content = "print('Hello Nova')\n"
        else:
            code_content = f"# {file_name}\nprint('Hello from Nova!')\n"

    prev_id = None

    # T1: Create folder
    t1 = tid()
    tasks.append({
        "task_id": t1,
        "description": f"Create project folder: {folder_name}",
        "tool": "create_directory",
        "params": {"path": f"Desktop/{folder_name}"},
        "dependencies": [],
        "critical": True,
        "checkpoint": "checkpoint_folder_created",
        "speak_on_start": f"Boss, {folder_name} folder bana rahi hoon...",
        "speak_on_success": f"Folder {folder_name} ban gaya!",
    })
    prev_id = t1

    # T2: Verify folder exists
    t2 = tid()
    tasks.append({
        "task_id": t2,
        "description": f"Verify folder exists: {folder_name}",
        "tool": "verify_path",
        "params": {"path": f"Desktop/{folder_name}"},
        "dependencies": [t1],
        "critical": True,
    })
    prev_id = t2

    # T3: Open in VS Code (if requested or standard dev project)
    if wants_vscode or wants_folder:
        t3 = tid()
        tasks.append({
            "task_id": t3,
            "description": f"Open {folder_name} in VS Code",
            "tool": "open_vscode",
            "params": {"path": f"Desktop/{folder_name}"},
            "dependencies": [t2],
            "critical": False,
            "required_locks": ["VS_CODE_SESSION"],
            "checkpoint": "checkpoint_project_opened",
            "speak_on_start": "VS Code me project open kar rahi hoon...",
            "speak_on_success": "VS Code ready hai!",
        })
        prev_id = t3

    # T4: Create file and write code
    if wants_file or wants_run or wants_folder:
        t4 = tid()
        tasks.append({
            "task_id": t4,
            "description": f"Create and write {file_name}",
            "tool": "write_file",
            "params": {"path": f"Desktop/{folder_name}/{file_name}", "content": code_content},
            "dependencies": [t2],
            "critical": True,
            "checkpoint": "checkpoint_file_written",
            "speak_on_success": f"{file_name} file likh di!",
        })

        # T5: Verify file exists
        t5 = tid()
        tasks.append({
            "task_id": t5,
            "description": f"Verify file exists: {file_name}",
            "tool": "verify_path",
            "params": {"path": f"Desktop/{folder_name}/{file_name}"},
            "dependencies": [t4],
            "critical": True,
        })
        prev_id = t5

    # T6: Run code
    if wants_run or ("run" in msg) or ("main.py" in msg and "hello nova" in msg):
        t6 = tid()
        tasks.append({
            "task_id": t6,
            "description": f"Run {file_name}",
            "tool": "run_command",
            "params": {"cmd": f"python {file_name}", "cwd": f"Desktop/{folder_name}"},
            "dependencies": [prev_id],
            "critical": True,
            "checkpoint": "checkpoint_code_run",
            "speak_on_start": f"Boss, {file_name} run kar rahi hoon...",
            "speak_on_success": "Program successfully run ho gaya!",
        })

        # T7: Verify output
        expected = "Hello Nova" if "hello nova" in msg else ""
        t7 = tid()
        tasks.append({
            "task_id": t7,
            "description": f"Verify output of {file_name}",
            "tool": "verify_output",
            "params": {"expected": expected},
            "dependencies": [t6],
            "critical": True,
        })

    return tasks


class NovaGoalPlanner:
    """
    Autonomous goal decomposition planner.
    Converts compound natural language into a TaskGraph.
    """

    def __init__(self):
        self._api_key = os.environ.get("GROQ_API_KEY", "")

    def plan(self, goal: str):
        from modules.nova_orchestrator import TaskGraph, TaskNode, TaskStatus

        graph = TaskGraph(goal)
        raw_tasks = []

        # Attempt LLM first if Groq API key available
        if self._api_key:
            try:
                raw_text = _call_groq(goal, self._api_key)
                raw_tasks = _extract_json(raw_text)
                logger.info(f"[GOAL_PLANNER] LLM decomposition produced {len(raw_tasks)} tasks")
            except Exception as e:
                logger.warning(f"[GOAL_PLANNER] LLM decomposition failed: {e}. Using deterministic fallback.")
                raw_tasks = []

        # Use deterministic rule-based planner
        if not raw_tasks:
            raw_tasks = _rule_based_plan(goal)
            logger.info(f"[GOAL_PLANNER] Rule-based decomposition produced {len(raw_tasks)} tasks")

        # Convert raw tasks into TaskNode models
        for raw in raw_tasks:
            if not isinstance(raw, dict) or not raw.get("tool"):
                continue
            task_id = str(raw.get("task_id", f"t_{uuid.uuid4().hex[:6]}"))
            node = TaskNode(
                task_id=task_id,
                description=str(raw.get("description", raw.get("tool", ""))),
                tool=str(raw.get("tool", "")),
                params=dict(raw.get("params", raw.get("arguments", {}))),
                dependencies=[str(d) for d in raw.get("dependencies", [])],
                critical=bool(raw.get("critical", True)),
                max_retries=int(raw.get("max_retries", 2)),
                checkpoint_name=raw.get("checkpoint"),
                required_locks=raw.get("required_locks", []),
                priority=int(raw.get("priority", 1)),
                speak_on_start=raw.get("speak_on_start"),
                speak_on_success=raw.get("speak_on_success"),
                speak_on_fail=raw.get("speak_on_fail"),
            )
            graph.add(node)

        logger.info(f"[GOAL_PLANNER] Constructed TaskGraph with {len(graph.nodes)} nodes")
        return graph
