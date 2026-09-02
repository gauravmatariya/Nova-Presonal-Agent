"""
NOVA Goal Planner -- v1.0
Cross-agent task decomposition engine.

Converts a compound user goal into a TaskGraph covering ALL tool types:
  file ops, browser, app launch, code run, verification, etc.

Uses Groq LLM with structured JSON output.
Falls back to rule-based decomposition if LLM unavailable.
"""

import os
import re
import json
import uuid
import logging
import traceback
from typing import Optional

logger = logging.getLogger("nova.goal_planner")

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL   = "qwen/qwen3.8-27b"

_SYSTEM_PROMPT = """\
You are a task planner for Nova, an AI assistant. Your job is to decompose the user's goal
into a JSON array of task steps.

AVAILABLE TOOLS (use EXACTLY these strings in "tool" field):
  create_directory  - create a folder
  write_file        - create/write a file
  open_vscode       - open folder in VS Code
  open_explorer     - open folder in File Explorer
  run_command       - run a shell/terminal command
  open_website      - open a URL in Chrome new tab
  open_app          - open a desktop application
  app_input         - type text or keystrokes into an application window
  focus_window      - bring an application window to foreground
  wait              - wait N seconds before next step
  move_files        - move files from one folder to another
  list_files        - list files in a folder
  verify_path       - check if a file/folder exists
  install_package   - pip install a Python package
  create_venv       - create Python virtual environment

PARAMS per tool:
  create_directory: {"path": "Desktop/FolderName"}
  write_file:       {"path": "Desktop/Folder/file.py", "content": "# code here"}
  open_vscode:      {"path": "Desktop/FolderName"}
  open_explorer:    {"path": "Desktop/FolderName"}
  run_command:      {"cmd": "python main.py", "cwd": "Desktop/FolderName"}
  open_website:     {"url": "https://example.com"}
  open_app:         {"app": "calculator"}
  app_input:        {"window": "Calculator", "keys": ["1","2","5","*","2","5","="]}
  app_input (text): {"window": "Notepad", "text": "Hello World"}
  app_input (hotkey): {"window": "Notepad", "hotkey": "ctrl+s"}
  focus_window:     {"window": "Calculator"}
  wait:             {"seconds": 2}
  move_files:       {"source": "Downloads", "destination": "Desktop/Folder", "pattern": "*.mp4"}
  list_files:       {"path": "Downloads", "pattern": "*.mp4"}
  verify_path:      {"path": "Desktop/FolderName"}
  install_package:  {"package": "requests"}
  create_venv:      {"path": "Desktop/FolderName"}

KEYS for app_input (common):
  Numbers: "0"-"9"
  Math: "*" (multiply), "+" (add), "-" (subtract), "/" (divide), "=" (equals/enter)
  Letters: "a"-"z"
  Special: "enter", "backspace", "tab", "escape", "delete"

CALCULATOR EXAMPLE - "125 multiply 25":
  keys: ["1","2","5","*","2","5","="]

NOTEPAD EXAMPLE - type and save:
  First step: app_input with text, Second step: app_input with hotkey "ctrl+s"


DEPENDENCY RULES:
  - "dependencies" is an array of task_ids that must succeed first
  - Use [] for tasks with no dependencies
  - The first task always has []

PATH RULES:
  - Use "Desktop/Name" for Desktop (NEVER hardcode C:\\Users)
  - Use "Documents/Name" for Documents
  - Use forward slashes

OUTPUT FORMAT: Return ONLY a raw JSON array. NO explanation. NO markdown fences.

EXAMPLE for "create folder MyApp, open in VS Code, create main.py":
[
  {"task_id":"t1","description":"Create MyApp folder","tool":"create_directory","params":{"path":"Desktop/MyApp"},"dependencies":[],"speak_on_start":"Boss, folder bana rahi hoon...","speak_on_success":"Folder ban gaya!","critical":true},
  {"task_id":"t2","description":"Open MyApp in VS Code","tool":"open_vscode","params":{"path":"Desktop/MyApp"},"dependencies":["t1"],"speak_on_start":"VS Code open kar rahi hoon...","speak_on_success":"VS Code ready!","critical":false},
  {"task_id":"t3","description":"Create main.py","tool":"write_file","params":{"path":"Desktop/MyApp/main.py","content":"# main.py\\nprint('Hello from Nova!')\\n"},"dependencies":["t1"],"critical":true}
]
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
        "max_tokens": 1200,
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


def _rule_based_plan(message: str) -> list:
    """Rule-based fallback decomposition when LLM unavailable."""
    msg = message.lower()
    tasks = []

    # Extract folder/project name
    folder_name = _extract_name(message) or f"Nova_Project"

    # -- Detect: folder creation
    wants_folder = any(kw in msg for kw in [
        "folder", "directory", "banao", "create", "make", "project", "bana"
    ])
    # -- Detect: VS Code
    wants_vscode = any(kw in msg for kw in [
        "vscode", "vs code", "code", "editor", "kholo", "open"
    ])
    # -- Detect: file creation
    wants_file = any(kw in msg for kw in [
        "file", "main.py", ".py", "script", "banao", "create file"
    ])
    # -- Detect: run
    wants_run = any(kw in msg for kw in [
        "run", "chala", "chalao", "execute", "python", "npm", "node"
    ])
    # -- Detect: websites (multiple tabs)
    web_keywords = ["youtube", "google", "github", "instagram", "twitter",
                    "facebook", "netflix", "gmail", "linkedin", "stackoverflow",
                    "whatsapp", "reddit", "spotify", "amazon", "flipkart"]
    websites = [kw for kw in web_keywords if kw in msg]
    # -- Detect: move files
    wants_move = any(kw in msg for kw in ["move", "shift", "copy"])

    tid_counter = [0]
    def tid():
        tid_counter[0] += 1
        return f"t{tid_counter[0]}"

    prev_id = None

    if websites:
        # Multi-tab browser request
        for site in websites:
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
            tid_val = tid()
            tasks.append({
                "task_id": tid_val,
                "description": f"Open {site.title()} in Chrome",
                "tool": "open_website",
                "params": {"url": url_map.get(site, f"https://www.{site}.com")},
                "dependencies": [],
                "critical": False,
                "speak_on_success": f"Boss, {site.title()} open kar diya!",
            })
        return tasks

    if wants_move:
        src = "Downloads"
        dst = f"Desktop/{folder_name}"
        pattern = "*.mp4" if "mp4" in msg else "*"
        t1 = tid()
        tasks.append({
            "task_id": t1, "description": f"List files in {src}",
            "tool": "list_files", "params": {"path": src, "pattern": pattern},
            "dependencies": [], "critical": False,
        })
        t2 = tid()
        tasks.append({
            "task_id": t2, "description": f"Move files to {dst}",
            "tool": "move_files", "params": {"source": src, "destination": dst, "pattern": pattern},
            "dependencies": [t1], "critical": True,
            "speak_on_success": f"Boss, files move ho gayi!",
        })
        t3 = tid()
        tasks.append({
            "task_id": t3, "description": "Open destination folder",
            "tool": "open_explorer", "params": {"path": dst},
            "dependencies": [t2], "critical": False,
            "speak_on_success": "Boss, folder open ho gaya!",
        })
        return tasks

    # -- Workspace / coding flow
    if wants_folder:
        t1 = tid()
        tasks.append({
            "task_id": t1, "description": f"Create folder {folder_name}",
            "tool": "create_directory", "params": {"path": f"Desktop/{folder_name}"},
            "dependencies": [], "critical": True,
            "speak_on_start": f"Boss, {folder_name} folder bana rahi hoon...",
            "speak_on_success": f"Folder {folder_name} ban gaya!",
        })
        prev_id = t1

        if wants_vscode:
            t2 = tid()
            tasks.append({
                "task_id": t2, "description": "Open in VS Code",
                "tool": "open_vscode", "params": {"path": f"Desktop/{folder_name}"},
                "dependencies": [t1], "critical": False,
                "speak_on_start": "VS Code open kar rahi hoon...",
                "speak_on_success": "VS Code ready hai!",
            })
            prev_id = t2

    file_name = _extract_filename(message) or "main.py"
    file_content = _extract_code(message) or f"# {file_name}\nprint('Nova ka code!')\n"

    if wants_file and prev_id:
        t_file = tid()
        tasks.append({
            "task_id": t_file, "description": f"Create {file_name}",
            "tool": "write_file",
            "params": {"path": f"Desktop/{folder_name}/{file_name}", "content": file_content},
            "dependencies": [prev_id.split("t")[1] and prev_id or "t1"],
            "critical": True,
            "speak_on_success": f"{file_name} likh di!",
        })
        prev_id = t_file

    if wants_run and prev_id:
        cmd = f"python {file_name}" if ".py" in file_name else f"node {file_name}"
        t_run = tid()
        tasks.append({
            "task_id": t_run, "description": f"Run {file_name}",
            "tool": "run_command",
            "params": {"cmd": cmd, "cwd": f"Desktop/{folder_name}"},
            "dependencies": [prev_id],
            "critical": True,
            "speak_on_start": f"Boss, {file_name} run kar rahi hoon...",
            "speak_on_success": "Program run ho gaya!",
        })

    if not tasks:
        # Bare minimum fallback
        tasks.append({
            "task_id": "t1", "description": f"Create folder {folder_name}",
            "tool": "create_directory", "params": {"path": f"Desktop/{folder_name}"},
            "dependencies": [], "critical": True,
        })

    return tasks


def _extract_name(message: str) -> str:
    patterns = [
        r'(?:named?|called?|naam\s+(?:ka|ki|ke)?)\s+["\']?([A-Za-z0-9_\-\s]{2,30})["\']?',
        r'"([A-Za-z0-9_\-\s]{2,30})"',
        r"'([A-Za-z0-9_\-\s]{2,30})'",
        r'(?:folder|project|directory)\s+([A-Za-z0-9_\-]{2,30})(?:\s|$)',
    ]
    for pat in patterns:
        m = re.search(pat, message, re.IGNORECASE)
        if m:
            name = re.sub(r"[^\w\-]", "_", m.group(1).strip()).strip("_")
            if name and len(name) > 1:
                return name
    return ""


def _extract_filename(message: str) -> str:
    m = re.search(r'(\w+\.(?:py|js|ts|html|css|txt|json|md))', message)
    return m.group(1) if m else ""


def _extract_code(message: str) -> str:
    m = re.search(r'`(?:\w+)?\s*(.*?)`', message, re.DOTALL)
    return m.group(1).strip() if m else ""


class NovaGoalPlanner:
    """
    Cross-agent task decomposer.
    Converts a compound user goal into a TaskGraph.
    """

    def __init__(self):
        self._api_key = os.environ.get("GROQ_API_KEY", "")

    def plan(self, goal: str):
        from modules.nova_orchestrator import TaskGraph, TaskNode, TaskStatus

        graph = TaskGraph(goal)
        raw_tasks = []

        # Try LLM first
        if self._api_key:
            try:
                raw = _call_groq(goal, self._api_key)
                raw_tasks = _extract_json(raw)
                logger.info(f"[GOAL_PLANNER] LLM plan: {len(raw_tasks)} tasks")
            except Exception as e:
                logger.warning(f"[GOAL_PLANNER] LLM failed: {e}, using rule-based fallback")
                raw_tasks = []

        if not raw_tasks:
            raw_tasks = _rule_based_plan(goal)
            logger.info(f"[GOAL_PLANNER] Rule-based plan: {len(raw_tasks)} tasks")

        # Convert raw dicts to TaskNode objects
        for raw in raw_tasks:
            if not isinstance(raw, dict) or not raw.get("tool"):
                continue
            task_id = str(raw.get("task_id", uuid.uuid4().hex[:8]))
            node = TaskNode(
                task_id=task_id,
                description=str(raw.get("description", raw.get("tool", ""))),
                tool=str(raw.get("tool", "")),
                params=dict(raw.get("params", {})),
                dependencies=[str(d) for d in raw.get("dependencies", [])],
                critical=bool(raw.get("critical", True)),
                max_retries=int(raw.get("max_retries", 2)),
                speak_on_start=raw.get("speak_on_start"),
                speak_on_success=raw.get("speak_on_success"),
                speak_on_fail=raw.get("speak_on_fail"),
            )
            graph.add(node)

        logger.info(f"[GOAL_PLANNER] Graph: {len(graph.nodes)} nodes")
        return graph
