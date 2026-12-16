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
import time
import logging
from typing import Optional, List, Dict, Any
from pathlib import Path
from dataclasses import dataclass, field, asdict

logger = logging.getLogger("nova.goal_planner")

@dataclass
class GoalModel:
    """Structured extraction of user intent, constraints, and orchestration metadata."""
    goal: str
    goal_id: str = field(default_factory=lambda: f"goal_{uuid.uuid4().hex[:8]}")
    user_input: str = ""
    normalized_goal: str = ""
    intent: str = "multi_step"
    priority: int = 1
    constraints: List[str] = field(default_factory=list)
    requested_outcome: str = ""
    target_application: Optional[str] = None
    target_files: List[str] = field(default_factory=list)
    target_workspace: Optional[str] = None
    conditions: List[str] = field(default_factory=list)
    preferences: Dict[str, Any] = field(default_factory=dict)
    deadline: Optional[str] = None
    expected_result: Optional[str] = None
    verification_requirement: bool = True
    risk_level: str = "LOW"
    required_capabilities: List[str] = field(default_factory=list)
    status: str = "RECEIVED"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def extract_goal_model(message: str) -> GoalModel:
    """
    Extracts structured goal metadata from natural language request:
    target application, target files, target workspace, conditions, constraints,
    preferences, expected result, verification requirement, and risk level.
    """
    msg = message.lower()

    # 1. Target Application
    app = None
    if any(k in msg for k in ["vscode", "vs code", "visual studio code"]):
        app = "code"
    elif "chrome" in msg or "browser" in msg:
        app = "chrome"
    elif "notepad" in msg:
        app = "notepad"
    elif "calculator" in msg or "calc" in msg:
        app = "calculator"
    elif "powershell" in msg:
        app = "powershell"
    elif "cmd" in msg or "command prompt" in msg:
        app = "cmd"
    elif "explorer" in msg:
        app = "explorer"

    # 2. Target Workspace
    workspace = None
    folder_name = _extract_name(message)
    if folder_name:
        workspace = f"Desktop/{folder_name}"

    # 3. Target Files
    target_files = []
    fname = _extract_filename(message)
    if fname:
        target_files.append(fname)
    for m in re.finditer(r'[\w\-]+\.(?:py|js|ts|html|css|txt|json|md)', message):
        f = m.group(0)
        if f not in target_files:
            target_files.append(f)

    # 4. Conditions
    conditions = []
    cond_patterns = [
        r'(if\s+(?:there\s+is\s+)?(?:an\s+)?error[^\,\.]*)',
        r'(if\s+(?:it\s+)?fails?[^\,\.]*)',
        r'(agar\s+error\s+aaye[^\,\.]*)',
        r'(agar\s+fail\s+ho[^\,\.]*)',
        r'(if\s+not\s+found[^\,\.]*)',
    ]
    for cp in cond_patterns:
        m = re.search(cp, msg)
        if m:
            conditions.append(m.group(1).strip())

    # 5. Constraints
    constraints = []
    if "don't close" in msg or "do not close" in msg or "band mat karna" in msg:
        constraints.append("keep_window_open")
    if "headless" in msg or "background" in msg:
        constraints.append("run_in_background")

    # 6. Expected Result
    expected_result = None
    if "hello nova" in msg:
        expected_result = "Hello Nova"
    elif "hello world" in msg:
        expected_result = "hello world"

    # 7. Risk Level
    risk_level = "LOW"
    if any(k in msg for k in ["delete", "remove", "format", "erase", "overwrite", "kill"]):
        risk_level = "HIGH"
    elif any(k in msg for k in ["write", "save", "modify", "install", "move", "run", "execute"]):
        risk_level = "MEDIUM"

    return GoalModel(
        goal=message.strip(),
        constraints=constraints,
        requested_outcome=f"Execute workflow for: {message[:80]}",
        target_application=app,
        target_files=target_files,
        target_workspace=workspace,
        conditions=conditions,
        expected_result=expected_result,
        verification_requirement=True,
        risk_level=risk_level,
    )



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
RULES:
  1. The first task always has dependencies: []
  2. Sequential tasks must depend on prior task IDs: ["t1"], ["t2"]
  3. Include a verification task (verify_path, verify_output, etc.) after major state changes
  4. Calculator / Notepad inputs MUST have required_locks: ["KEYBOARD_FOCUS"]
  5. Never hardcode full user paths like C:\\Users\\... — use Desktop/FolderName or Downloads
  6. Return ONLY a valid JSON array. No markdown, no commentary.
  7. The user speaks Hinglish (Hindi+English). Parse goals like "website banao", "app banao", "folder banao", "code likho" correctly.
  8. For website/webapp goals ("e-commerce website banao", "portfolio site banao"), always create:
     - A project folder on Desktop
     - index.html with complete real starter code (not just print/hello)
     - style.css with basic styles
     - Open VS Code on the project folder
  9. For Python app goals ("Python me app banao", "calculator banao"), create:
     - A project folder on Desktop
     - main.py with complete working Python code
     - Run the code to verify it works
  10. Never produce minimal "Hello World" stubs when a real app is requested.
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
    text = re.sub(r"<think>[\s\S]*?</think>", "", raw, flags=re.I).strip()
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


def explicit_project_name(message: str) -> str:
    """An explicit user-supplied project or folder name, without topic guesses."""
    token = r"""(?:"([\w -]{1,80})"|'([\w -]{1,80})'|([\w-]{1,80})(?![\w-]))"""
    for kind in (r"folder|directory", r"project|website|webapp|web app|site|app"):
        for pattern in (
            rf"\b(?:{kind})\s+(?:named|called|name|ka naam)\s+{token}",
            rf"""(?:^|\s){token}\s+naam\s+(?:ka|ki|ke|se)\s+(?:{kind})\b""",
            rf"""\b(?:{kind})\s+["']([\w -]{{1,80}})["']""",
        ):
            match = re.search(pattern, message, re.I)
            if match:
                return next(value.strip() for value in match.groups() if value)
    return ""


def _normalize_planner_text(message: str) -> str:
    t = str(message or "")
    for pat, repl in (
        (r"\bbaano\b|\bbanaoo\b", "banao"),
        (r"\bcomarce\b|\be-comarce\b|\becomarce\b", "ecommerce"),
        (r"\bkardo\b", "kar do"),
    ):
        t = re.sub(pat, repl, t, flags=re.I)
    return t


def _detect_requested_stack(message: str) -> str:
    msg = _normalize_planner_text(message).lower()
    if re.search(r"\bnext\.?js\b", msg):
        return "nextjs"
    if re.search(r"\bvite\b|\breact\b", msg):
        return "react"
    if re.search(r"\bvue\b", msg):
        return "vue"
    if re.search(r"\bflask\b|\bdjango\b|\bfastapi\b", msg):
        return "python_web"
    return "static_html"


def _extract_name(message: str) -> str:
    explicit = explicit_project_name(message)
    if explicit:
        return explicit
    norm_msg = _normalize_planner_text(message)
    patterns = [
        r'([A-Za-z0-9_\-]{1,30})\s+naam\s+(?:ka|ki|ke|se)\b',
        r'(?:named?|called?)\s+["\']?([A-Za-z0-9_\-]{1,30})["\']?',
        r'(?:folder|project|directory|website|site|app|webapp)\s+["\']?([A-Za-z0-9_\-]{2,30})["\']?',
        r'([A-Za-z0-9_\-]{2,30})\s+(?:folder|project|directory|website|site|app|webapp|application)\b',
        r'([A-Za-z0-9_\-]{2,30})\s+(?:ka|ki|ke)\s+(?:website|site|app|project)\b',
        r'([A-Za-z0-9_\-]{2,30})\s+wali\s+(?:website|site|app)\b',
    ]
    action_verbs = {
        "create", "make", "open", "new", "build", "banao", "kholo", "mera", "ek", "the", "a",
        "this", "that", "bana", "banake", "banaao", "baano", "aur", "isme", "usme", "ki", "ka",
        "ke", "wali", "wala", "called", "named", "main_py", "python", "code", "zara", "please",
        "ready", "complete", "working", "responsive", "modern", "professional", "using", "with",
        "for", "and", "from", "into", "to", "in", "on", "at", "of", "me", "mein", "par", "pe",
        "se", "ko", "backend", "frontend", "integration", "setup", "storefront", "shop", "ecomarce",
    }
    for pat in patterns:
        m = re.search(pat, norm_msg, re.IGNORECASE)
        if m:
            name = re.sub(r"[^\w\-]", "_", m.group(1).strip()).strip("_")
            if name and len(name) >= 1 and name.lower() not in action_verbs | {"liye", "mere", "mujhe"}:
                return name

    # Keyword checks for common domains if no name extracted
    msg_low = norm_msg.lower()
    for kw, nm in [("e-commerce", "ECommerceApp"), ("ecommerce", "ECommerceApp"), ("storefront", "ECommerceApp"),
                   ("portfolio", "PortfolioSite"), ("calculator", "CalculatorApp"),
                   ("weather", "WeatherApp"), ("todo", "TodoApp"),
                   ("blog", "BlogSite"), ("chat", "ChatApp"), ("quiz", "QuizApp")]:
        if kw in msg_low:
            return nm

    # Fallback to general quotes if not code print
    if "print(" not in norm_msg:
        m_quote = re.search(r'["\']([A-Za-z0-9_\-]{2,30})["\']', norm_msg)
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


def _is_research_notes(message: str) -> bool:
    return bool(re.search(r'\b(?:research|reserch|investigate|analyse|analyze)\b', message, re.I) and
                re.search(r'\b(?:notes?|notepad|report|write|likh|likho|document)\b', message, re.I))


def is_website_build(message: str) -> bool:
    norm = _normalize_planner_text(message)
    site = r'(?:website|web\s*site|web\s*app|storefront|landing\s+page|वेबसाइट|वेब\s*साइट)'
    if re.search(r"\b(?:kaise|how)\b|कैसे|(?:banao|banana|बनाना)\s+(?:mat|nahi)|(?:mat|नहीं|मत)\s+(?:bana|बना)|(?:do not|don't|never)\s+(?:build|create|make|design)", norm, re.I):
        return False
    return bool(re.search(site + r'\s+(?:ko\s+)?(?:banao|banaao|bana\s+(?:do|de|dena)|banado|banake\s+do|बनाओ|बना\s+दो|बनाकर\s+दो)', norm, re.I)
                or re.search(r'\b(?:build|create|make|design)\s+(?:[\w,.-]+\s+){0,6}' + site + r'(?!\w)', norm, re.I))


def _is_conditional_run(message: str) -> bool:
    return bool(re.search(r"\b(?:if (?:there is an |it )?(?:error|fails?)|agar (?:error|fail))\b", message, re.I)
                and re.search(r"\b(?:run|chala\w*|execute|test)\b", message, re.I))


def _folder_only(message: str) -> str:
    """Recognize only an unambiguous single folder request."""
    text = message.strip(" .!")
    if not re.search(r"\b(?:create|make|banao|bana do)\b", text, re.I):
        return ""
    name = r'(?:"([\w -]{1,80})"|([\w-]{1,80}))'
    match = re.fullmatch(
        r"(?:(?:please|ek|a|one|single|desktop par|create|make|banao|ab)\s+)*"
        rf"(?:{name}\s+(?:naam\s+(?:ka|ki)\s+)?(?:folder|directory)|"
        rf"(?:folder|directory)\s+(?:(?:named|called)\s+)?{name})"
        r"(?:\s+(?:banao|bana do|karo|on desktop))*", text, re.I)
    if not match:
        return ""
    target = next(part.strip() for part in match.groups() if part)
    if target.casefold() in {"a", "ek", "one", "create", "single", "make", "banao", "new"} or Path(target).is_reserved():
        return ""
    return target


def _bind_plan_ids(tasks, graph_id):
    """Scope model IDs to this request and preserve dependency references."""
    mapping = {}
    for task in tasks:
        if not isinstance(task, dict) or not task.get("tool"):
            raise ValueError("Missing planner step or tool")
        key = task.get("task_id")
        if not isinstance(key, str) or not re.fullmatch(r"[\w-]{1,80}", key) or key in mapping:
            raise ValueError("Missing, malformed or duplicate step ID")
        mapping[key] = f"{graph_id}_{key}"
    for task in tasks:
        task["task_id"] = mapping[task["task_id"]]
        deps = task.get("dependencies", [])
        if not isinstance(deps, list):
            raise ValueError("Invalid step dependencies")
        task["dependencies"] = [mapping[dep] for dep in deps]
        condition = task.get("conditions") or {}
        if "task_id" in condition:
            condition["task_id"] = mapping[condition["task_id"]]
        params = task.get("params", task.get("arguments", {}))
        for key, value in params.items():
            if isinstance(value, str):
                params[key] = re.sub(r"\{\{\s*([\w-]+)\.",
                    lambda match: "{{" + mapping[match[1]] + "." if match[1] in mapping else match[0], value)
    return tasks


def _rule_based_plan(message: str, workspace_override=None) -> list:
    """
    Deterministic rule-based decomposition engine.
    Handles standard development, browser, file organization, and calculator workflows.
    """
    msg = message.lower()
    tasks = []
    tid_counter = [0]
    task_prefix = uuid.uuid4().hex[:10]

    def tid():
        tid_counter[0] += 1
        return f"t_{task_prefix}_{tid_counter[0]}"

    if _is_research_notes(message):
        note = os.path.join(os.path.expanduser('~'), 'Desktop', 'Nova Research',
                            'Research-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6] + '.txt')
        research, save, show = tid(), tid(), tid()
        return [
            {'task_id': research, 'tool': 'research_report', 'agent_id': 'research_agent',
             'description': message, 'params': {'detailed_report': True}, 'dependencies': [], 'critical': True},
            {'task_id': save, 'tool': 'write_file', 'description': 'Save sourced research notes',
             'params': {'path': note, 'content': '{{' + research + '.output}}'}, 'dependencies': [research], 'critical': True},
            {'task_id': show, 'tool': 'open_note', 'description': 'Open the saved research in Notepad',
             'params': {'path': note}, 'dependencies': [save], 'critical': True,
             'required_locks': ['KEYBOARD_FOCUS']},
        ]

    # ── Flow -1: Website / Web-App Creation (Hinglish + English) ──
    # Triggers: "e-commerce website banao", "portfolio site banao", "web app banao"
    norm_msg = _normalize_planner_text(message).lower()
    _WEBSITE_TRIGGERS = [
        "website", "web app", "webapp", "web-app", "storefront", "site", "portal",
        "landing page", "homepage", "portfolio", "e-commerce", "ecommerce",
        "html page", "webpage", "frontend project"
    ]
    _CREATION_TRIGGERS_WEB = [
        "banao", "bana", "banana", "bana do", "baano", "create", "build", "make",
        "develop", "design", "generate", "likho"
    ]
    is_website_goal = (
        any(kw in norm_msg for kw in _WEBSITE_TRIGGERS)
        and (any(kw in norm_msg for kw in _CREATION_TRIGGERS_WEB) or "run existing" in norm_msg or "verify existing" in norm_msg)
    )
    if (is_website_goal or is_website_build(message)) and not _is_conditional_run(message):
        # Extract project name
        proj_name = _extract_name(message)
        if proj_name and (not re.fullmatch(r'[\w -]{1,80}', proj_name) or Path(proj_name).is_reserved()):
            raise ValueError("Invalid project folder name")
        if not proj_name:
            for kw, nm in [("e-commerce", "ECommerceSite"), ("ecommerce", "ECommerceSite"), ("storefront", "ECommerceSite"),
                           ("portfolio", "PortfolioSite"), ("blog", "BlogSite"),
                           ("shop", "ShopSite"), ("todo", "TodoApp"), ("quiz", "QuizApp"),
                           ("dashboard", "Dashboard"), ("landing", "LandingPage")]:
                if kw in norm_msg:
                    proj_name = nm
                    break
        if not proj_name:
            proj_name = "NovaWebProject"
        project_dir = f"Desktop/{proj_name}"

        from modules.nova_workspace_agent import resolve_path
        workspace = str(workspace_override or resolve_path(project_dir))
        requested_stack = _detect_requested_stack(message)
        stack_note = (
            "Honor requested stack lock: nextjs. Build with Next.js, TypeScript, Tailwind CSS, local realistic demo data, working search/filters/details/cart/demo checkout and zero dead links."
            if requested_stack == "nextjs"
            else f"Honor requested stack lock: {requested_stack}. Use existing dependencies; for an empty static web project prefer dependency-free semantic HTML/CSS/JS and node:test."
        )
        verify_target = (
            workspace + "/package.json" if requested_stack == "nextjs" else workspace + "/index.html"
        )
        # Delegate implementation to the existing developer worker. The
        # planner describes outcomes; it must not substitute a starter page.
        requirements = [
            message,
            stack_note,
            "For browser projects tested with node:test, isolate DOM startup from importable logic. Verify Node can import every module used by the tests.",
            "The assigned workspace already is the project root. Place the website here. Do not scaffold another copy or top-level project inside it.",
            "Inspect the existing project and preserve its stack and user work.",
            "Implement all requested behavior, with complete executable file contents.",
            "Provide package.json scripts: build (real asset/syntax validation), test (real assertions), and start (local preview).",
            "Tests must exercise requested behavior and failure/boundary cases. Never use echo-only tests.",
            "Do not deploy or connect real payment services.",
        ]
        tasks.extend([
            {"task_id": "t1", "tool": "create_directory",
             "description": "Resolve and prepare the requested project workspace",
             "params": {"path": workspace}, "dependencies": [], "critical": True},
            {"task_id": "t2", "tool": "develop_project", "agent_id": "developer_agent",
             "description": message,
             "params": {"workspace": workspace, "preferred_stack": requested_stack,
                        "task_type": "build" if ("run existing" in norm_msg or "verify existing" in norm_msg) else "feature",
                        "requirements": requirements,
                        "single_site_root": True,
                        "test_command": "npm test", "build_command": "npm run build"},
             "dependencies": ["t1"], "critical": True, "max_retries": 0,
             "required_locks": ["PROJECT:" + workspace], "checkpoint": "implementation_verified"},
            {"task_id": "t3", "tool": "qa_project", "agent_id": "testing_qa_agent",
             "description": "Independently execute the project functionality test suite",
             "params": {"system_under_test": workspace, "test_cwd": workspace,
                        "test_command": "npm test", "build_command": "npm run build", "requirements": [message]},
             "dependencies": ["t2"], "critical": True, "max_retries": 0,
             "required_locks": ["PROJECT:" + workspace], "checkpoint": "qa_verified"},
            {"task_id": "t4", "tool": "preview_project", "agent_id": "action_engine",
             "description": "Open and observe the built website in the real browser",
             "params": {"workspace": workspace, "preferred_stack": requested_stack}, "dependencies": ["t3"], "critical": True,
             "required_locks": ["BROWSER"], "max_retries": 0},
            {"task_id": "t5", "tool": "verify_path",
             "description": "Verify the produced entry point after build and QA",
             "params": {"path": verify_target}, "dependencies": ["t4"], "critical": True},
        ])
        preview_requested = re.search(
            r'\b(?:preview\s+(?:it|the site|the website|dikhao|kholo|karo)|(?:open|show|launch)\s+(?:(?:me|a|the|this|my|finished)\s+)*(?:preview|site|website|page|it|browser)|'
            r'(?:website|site|page|browser|bana\s+ke)\s+(?:kholo|dikhao))\b|(?:वेबसाइट|साइट)\s+(?:खोलो|दिखाओ)', msg, re.I)
        preview_denied = re.search(r"(?:mat|nahi|मत)\s+(?:khol|dikha|खोल|दिखा)|(?:do not|don't|without)\s+(?:open|show|launch|preview)|no preview", msg, re.I)
        if not preview_requested or preview_denied:
            tasks = [task for task in tasks if task["tool"] != "preview_project"]
            tasks[-1]["dependencies"] = ["t3"]
        task_prefix = "project_" + uuid.uuid4().hex[:10] + "_"
        for task in tasks:
            task["task_id"] = task_prefix + task["task_id"]
            task["dependencies"] = [task_prefix + dep for dep in task.get("dependencies", [])]
        return tasks

    if _is_conditional_run(message):
        # A failed program must never be replaced with a canned success message.
        # Run the existing project's tests through DeveloperAgent's debug loop.
        from modules.agents.coding import ProjectDiscovery
        from modules.nova_workspace_agent import resolve_path
        named = explicit_project_name(message)
        root = Path(workspace_override) if workspace_override else (resolve_path(named) if named else None)
        if not root or not root.is_absolute() or not root.is_dir():
            return []
        project = ProjectDiscovery().discover(str(root))
        filename = _extract_filename(message)
        if filename and (not filename.endswith(".py") or not (root / filename).is_file()
                         or not (root / filename).resolve().is_relative_to(root.resolve())):
            return []
        test = project.get("test_command")
        if not test and (any(root.glob("test_*.py")) or any(root.glob("*_test.py"))):
            test = "python -m pytest -q"
        build = project.get("build_command")
        if test and not build and (filename or (root / "main.py").is_file()):
            build = "python -m py_compile " + (filename or "main.py")
        if test and build:
            tasks.append({"task_id": tid(), "tool": "develop_project", "agent_id": "developer_agent",
                          "description": message, "critical": True, "max_retries": 0,
                          "params": {"task_type": "build", "workspace": str(root),
                                     "test_command": test, "build_command": build,
                                     "requirements": [message, "Repair failing checks only. Preserve existing behavior."]},
                          "required_locks": ["PROJECT:" + str(root)]})
        if filename and re.search(r"\b(?:run|chala\w*|execute)\b", msg):
            run_id = tid()
            tasks.append({"task_id": run_id, "description": f"Run existing {filename}", "tool": "run_code",
                          "params": {"path": str(root / filename), "cwd": str(root)},
                          "dependencies": [t["task_id"] for t in tasks], "max_retries": 0})
            tasks.append({"task_id": tid(), "description": "Check process exit code", "tool": "verify_output",
                          "params": {}, "dependencies": [run_id], "max_retries": 0})
        return tasks

    # ── Flow: Autonomous Python Calculator Project Synthesis (Rules 1, 2, 4, 6, 67) ──
    # User says: "Python use karke calculator bana", "Python calculator bana", "create python calculator"
    is_python_calc = (
        ("calculator" in msg or "calc" in msg)
        and any(k in msg for k in ["python", "bana", "banao", "create", "build", "make", "develop", "code"])
        and not any(k in msg for k in ["hisaab", "calculate 1", "calculate 2", "calculate 3", "calculate 4", "calculate 5", "calculate 6", "calculate 7", "calculate 8", "calculate 9"])
    )
    if is_python_calc:
        extracted = _extract_name(msg)
        folder_name = extracted if (extracted and extracted.lower() not in ("calculator", "calc", "code", "python")) else "PythonCalculator"
        project_dir = f"Desktop/{folder_name}"
        calc_code = (
            "# Calculator Module by Nova Master Planner\n"
            "class Calculator:\n"
            "    @staticmethod\n"
            "    def add(a, b):\n"
            "        return a + b\n"
            "    @staticmethod\n"
            "    def subtract(a, b):\n"
            "        return a - b\n"
            "    @staticmethod\n"
            "    def multiply(a, b):\n"
            "        return a * b\n"
            "    @staticmethod\n"
            "    def divide(a, b):\n"
            "        if b == 0:\n"
            "            raise ValueError('Cannot divide by zero')\n"
            "        return a / b\n"
            "    @staticmethod\n"
            "    def power(a, b):\n"
            "        return a ** b\n\n"
            "if __name__ == '__main__':\n"
            "    calc = Calculator()\n"
            "    print('Nova Python Calculator Ready.')\n"
            "    print('10 + 5 =', calc.add(10, 5))\n"
            "    print('10 - 5 =', calc.subtract(10, 5))\n"
            "    print('10 * 5 =', calc.multiply(10, 5))\n"
            "    print('10 / 5 =', calc.divide(10, 5))\n"
        )
        test_code = (
            "# Automated Unit Tests for Nova Python Calculator\n"
            "from calculator import Calculator\n"
            "import sys\n\n"
            "def test_calculator():\n"
            "    calc = Calculator()\n"
            "    assert calc.add(10, 5) == 15, 'Addition failed'\n"
            "    assert calc.subtract(10, 5) == 5, 'Subtraction failed'\n"
            "    assert calc.multiply(10, 5) == 50, 'Multiplication failed'\n"
            "    assert calc.divide(10, 5) == 2.0, 'Division failed'\n"
            "    try:\n"
            "        calc.divide(10, 0)\n"
            "        assert False, 'Zero division check failed'\n"
            "    except ValueError:\n"
            "        pass\n"
            "    print('ALL TESTS PASSED: Calculator functionality verified!')\n\n"
            "if __name__ == '__main__':\n"
            "    test_calculator()\n"
        )

        t1 = tid()
        tasks.append({
            "task_id": t1,
            "description": f"Determine workspace and create project folder: {folder_name}",
            "tool": "create_directory",
            "params": {"path": project_dir},
            "dependencies": [],
            "critical": True,
            "speak_on_start": f"Samajh gaya Sir. {folder_name} project setup kar rahi hoon...",
            "speak_on_success": "Project directory ready hai.",
        })
        t2 = tid()
        tasks.append({
            "task_id": t2,
            "description": f"Verify project directory: {project_dir}",
            "tool": "verify_path",
            "params": {"path": project_dir},
            "dependencies": [t1],
            "critical": True,
        })

        has_vscode = any(k in msg for k in ["vs code", "vscode", "visual studio code", "code editor"])
        code_dep = [t2]
        if has_vscode:
            t_vsc = tid()
            tasks.append({
                "task_id": t_vsc,
                "description": f"Open project in VS Code: {project_dir}",
                "tool": "open_vscode",
                "params": {"path": project_dir},
                "dependencies": [t2],
                "critical": False,
                "speak_on_start": "VS Code me project open kar rahi hoon...",
                "speak_on_success": "VS Code khul gaya.",
            })
            code_dep = [t2, t_vsc]

        t3 = tid()
        tasks.append({
            "task_id": t3,
            "description": "Generate calculator.py implementation with full arithmetic operations",
            "tool": "write_file",
            "params": {"path": f"{project_dir}/calculator.py", "content": calc_code},
            "dependencies": code_dep,
            "critical": True,
            "speak_on_start": "Calculator implementation code generate ho raha hai...",
            "speak_on_success": "calculator.py successfully create ho gayi!",
        })
        t4 = tid()
        tasks.append({
            "task_id": t4,
            "description": "Verify calculator.py exists",
            "tool": "verify_path",
            "params": {"path": f"{project_dir}/calculator.py"},
            "dependencies": [t3],
            "critical": True,
        })
        t5 = tid()
        tasks.append({
            "task_id": t5,
            "description": "Generate automated unit test suite test_calculator.py",
            "tool": "write_file",
            "params": {"path": f"{project_dir}/test_calculator.py", "content": test_code},
            "dependencies": [t4],
            "critical": True,
        })
        t6 = tid()
        tasks.append({
            "task_id": t6,
            "description": "Execute calculator tests via Python",
            "tool": "run_command",
            "params": {"cmd": "python test_calculator.py", "cwd": project_dir},
            "dependencies": [t5],
            "critical": True,
            "speak_on_start": "Calculator operations aur edge cases test kar rahi hoon...",
            "speak_on_success": "Saare arithmetic tests pass ho gaye!",
        })
        t7 = tid()
        tasks.append({
            "task_id": t7,
            "description": "Verify test suite output and arithmetic correctness",
            "tool": "verify_output",
            "params": {"expected": "ALL TESTS PASSED"},
            "dependencies": [t6],
            "critical": True,
        })
        t8 = tid()
        tasks.append({
            "task_id": t8,
            "description": "Final Task Verification of calculator artifact",
            "tool": "verify_path",
            "params": {"path": f"{project_dir}/calculator.py"},
            "dependencies": [t7],
            "critical": True,
            "speak_on_success": "Final verification complete. Calculator working hai!",
        })
        return tasks

    # ── Flow: Spatial Multi-Window Screen Layout (Rules 19, 20, 56, 69) ──
    # User says: "Settings left aur VS Code right", "Left side Settings kholo aur right me VS Code"
    is_spatial = any(w in msg for w in ["left", "right", "side by side", "split screen", "aamne saamne"]) and any(
        w in msg for w in ["settings", "vscode", "vs code", "code", "notepad", "chrome", "kholo", "rakho", "open", "aur", "and"]
    )
    if is_spatial:
        left_app = "settings" if "settings" in msg and any(kw in msg for kw in ["left", "left side", "left me"]) else "notepad"
        right_app = "code" if any(kw in msg for kw in ["vscode", "vs code", "code"]) else "chrome"
        if "settings" in msg and left_app != "settings":
            left_app = "settings"

        t1 = tid()
        tasks.append({
            "task_id": t1,
            "description": f"Open left application: {left_app}",
            "tool": "open_app",
            "params": {"app": left_app},
            "dependencies": [],
            "critical": True,
            "speak_on_start": f"Left side ke liye {left_app} open kar rahi hoon...",
            "speak_on_success": f"{left_app} open ho gaya!",
        })
        t2 = tid()
        tasks.append({
            "task_id": t2,
            "description": f"Open right application: {right_app}",
            "tool": "open_app",
            "params": {"app": right_app},
            "dependencies": [t1],
            "critical": True,
            "speak_on_start": f"Right side ke liye {right_app} open kar rahi hoon...",
            "speak_on_success": f"{right_app} open ho gaya!",
        })
        t3 = tid()
        tasks.append({
            "task_id": t3,
            "description": f"Calculate screen geometry and arrange split screen: {left_app} (left) + {right_app} (right)",
            "tool": "arrange_split_screen",
            "params": {"left": left_app, "right": right_app},
            "dependencies": [t2],
            "critical": True,
            "speak_on_start": "Screen geometry calculate karke dono windows arrange kar rahi hoon...",
            "speak_on_success": "Windows split-screen layout mein set ho gayi!",
        })
        t4 = tid()
        tasks.append({
            "task_id": t4,
            "description": "Verify split screen arrangement and focus",
            "tool": "focus_window",
            "params": {"window": left_app},
            "dependencies": [t3],
            "critical": False,
        })
        return tasks

    # ── Flow: Browser Tab Close / Target Invalidation (Rules 15, 17, 68) ──
    # User says: "Close that tab", "Nova close that tab", "ye tab close karo", "us tab ko close karo"
    if any(k in msg for k in ["close that tab", "close this tab", "close current tab", "ye tab close karo", "us tab ko close karo", "tab close karo", "close youtube"]):
        t1 = tid()
        tasks.append({
            "task_id": t1,
            "description": "Close target tab in browser",
            "tool": "hotkey",
            "params": {"keys": ["ctrl", "w"]},
            "dependencies": [],
            "critical": True,
            "speak_on_start": "Target tab close kar rahi hoon...",
            "speak_on_success": "Tab close ho gaya!",
        })
        t2 = tid()
        tasks.append({
            "task_id": t2,
            "description": "Verify and focus active browser window",
            "tool": "focus_window",
            "params": {"window": "chrome"},
            "dependencies": [t1],
            "critical": False,
        })
        return tasks

    # ── Flow 1: Calculator Workflow ───────────────────────────────
    if "calculator" in msg or "calculate" in msg or "rechner" in msg or "hisaab" in msg:
        m_calc = re.search(r'(\d+(?:\.\d+)?)\s*(?:[\+\-\*\/xX]|multiply|guna|into|times|plus|divide|minus|bhag)\s*(\d+(?:\.\d+)?)', message, re.IGNORECASE)
        if not m_calc:
            m_calc = re.search(r'(\d+)\s+(\d+)', message)
        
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
            num1, num2 = m_calc.group(1), m_calc.group(2)
            op = "*"
            if any(w in msg for w in ["+", "plus", "jod"]):
                op = "+"
            elif any(w in msg for w in ["-", "minus", "ghatao"]):
                op = "-"
            elif any(w in msg for w in ["/", "divide", "bhag"]):
                op = "/"
            elif any(w in msg for w in ["*", "x", "multiply", "guna", "into", "times"]):
                op = "*"
            
            keys = list(num1) + [op] + list(num2) + ["="]
            t3 = tid()
            tasks.append({
                "task_id": t3, "description": f"Calculate {num1} {op} {num2}",
                "tool": "app_input",
                "params": {"window": "Calculator", "keys": keys},
                "dependencies": [t2], "critical": True,
                "required_locks": ["KEYBOARD_FOCUS"],
                "speak_on_success": f"Calculation entered: {num1} {op} {num2}!",
            })
            t4 = tid()
            tasks.append({
                "task_id": t4, "description": "Read Calculator result",
                "tool": "read_calculator_result",
                "params": {"window": "Calculator"},
                "dependencies": [t3], "critical": True,
                "required_locks": ["KEYBOARD_FOCUS"],
            })
            # Calculate expected numeric result
            try:
                n1, n2 = float(num1), float(num2)
                exp_res = n1 * n2 if op == '*' else (n1 + n2 if op == '+' else (n1 - n2 if op == '-' else n1 / n2))
                exp_str = str(int(exp_res)) if exp_res.is_integer() else str(exp_res)
            except Exception:
                exp_str = ""
            if exp_str:
                t5 = tid()
                tasks.append({
                    "task_id": t5, "description": f"Verify calculation result {exp_str}",
                    "tool": "verify_output",
                    "params": {"expected": exp_str},
                    "dependencies": [t4], "critical": True,
                })
        return tasks

    # ── Flow 2: Notepad Typing & Saving ───────────────────────────
    if "notepad" in msg:
        text_to_type = "Hello Nova"
        m_quote = re.search(r'["\']([^"\']+)["\']', message)
        if m_quote:
            text_to_type = m_quote.group(1).strip()
        elif "hello world" in msg:
            text_to_type = "hello world"
        else:
            m_type = re.search(r'(?:type|likho|likh|write)\s+([a-zA-Z0-9_\-\s@#\$%\^&\*\(\)\+=\<\>\?\{\}\[\]/\\:;\"\',.]+?)(?:\s+(?:aur|and|karo|kar|karke|file|save|desktop)|$)', message, re.IGNORECASE)
            if m_type and len(m_type.group(1).strip()) > 1:
                text_to_type = m_type.group(1).strip()
        
        wants_save = any(kw in msg for kw in ["save", "file", "desktop"])
        save_path = "Desktop/hello_nova.txt"
        if "desktop" in msg:
            m_file = re.search(r'([A-Za-z0-9_\-]+\.(?:txt|py|md|json))', message)
            if m_file:
                save_path = f"Desktop/{m_file.group(1)}"
            elif "hello nova" in msg or "hello_nova" in msg:
                save_path = "Desktop/hello_nova.txt"
            elif "hello world" in msg:
                save_path = "Desktop/hello_world.txt"
            else:
                save_path = "Desktop/notepad_output.txt"

        t1 = tid()
        tasks.append({
            "task_id": t1, "description": "Open Notepad",
            "tool": "open_app", "params": {"app": "notepad"},
            "dependencies": [], "critical": False,
            "speak_on_start": "Notepad open kar rahi hoon...",
            "speak_on_success": "Notepad open ho gaya!",
        })
        t2 = tid()
        tasks.append({
            "task_id": t2, "description": "Focus Notepad window",
            "tool": "focus_window", "params": {"window": "Notepad"},
            "dependencies": [t1], "critical": False,
            "required_locks": ["KEYBOARD_FOCUS"],
        })
        t3 = tid()
        tasks.append({
            "task_id": t3, "description": f"Type text into Notepad: {text_to_type[:30]}",
            "tool": "type_text", "params": {"window": "Notepad", "text": text_to_type, "verify": True},
            "dependencies": [t2], "critical": False,
            "required_locks": ["KEYBOARD_FOCUS"],
            "speak_on_success": f"Notepad mein '{text_to_type[:20]}' type kar diya!",
        })
        if wants_save:
            t4 = tid()
            tasks.append({
                "task_id": t4, "description": f"Save file to {save_path}",
                "tool": "write_file", "params": {"path": save_path, "content": text_to_type},
                "dependencies": [t3], "critical": True,
                "checkpoint": "checkpoint_notepad_file_saved",
                "speak_on_success": f"File {save_path} pe save ho gayi!",
            })
            t5 = tid()
            tasks.append({
                "task_id": t5, "description": f"Verify saved file exists: {save_path}",
                "tool": "verify_path", "params": {"path": save_path},
                "dependencies": [t4], "critical": True,
            })
        return tasks

    # ── Flow 3: Shell Execution (CMD / PowerShell) ────────────────
    if any(k in msg for k in ["cmd", "command prompt", "powershell", "terminal"]):
        is_ps = "powershell" in msg
        app = "powershell" if is_ps else "cmd"
        win_title = "Windows PowerShell" if is_ps else "Command Prompt"
        
        cmd = "dir"
        if "ipconfig" in msg:
            cmd = "ipconfig"
        elif "whoami" in msg:
            cmd = "whoami"
        elif "systeminfo" in msg:
            cmd = "systeminfo"
        elif "directory list" in msg or "list karo" in msg or "dir" in msg:
            cmd = "dir"
        else:
            m_cmd = re.search(r'(?:run|execute|type)\s+([a-zA-Z0-9_\-\.\s\/]+?)(?:\s+(?:aur|and|karo|kar|karke)|$)', message, re.IGNORECASE)
            if m_cmd and len(m_cmd.group(1).strip()) > 1:
                cmd = m_cmd.group(1).strip()
        
        t1 = tid()
        tasks.append({
            "task_id": t1, "description": f"Open {win_title}",
            "tool": "open_app", "params": {"app": app},
            "dependencies": [], "critical": False,
            "speak_on_start": f"{win_title} open kar rahi hoon...",
            "speak_on_success": f"{win_title} open ho gaya!",
        })
        t2 = tid()
        tasks.append({
            "task_id": t2, "description": f"Focus {win_title} window",
            "tool": "focus_window", "params": {"window": win_title},
            "dependencies": [t1], "critical": False,
            "required_locks": ["KEYBOARD_FOCUS"],
        })
        t3 = tid()
        tasks.append({
            "task_id": t3, "description": f"Execute '{cmd}'",
            "tool": "run_command" if not is_ps else "run_powershell",
            "params": {"cmd": cmd, "cwd": str(Path.home() / "Desktop")},
            "dependencies": [t1], "critical": True,
            "speak_on_success": f"Command '{cmd}' execute ho gayi!",
        })
        t4 = tid()
        tasks.append({
            "task_id": t4, "description": "Verify command output",
            "tool": "verify_output", "params": {"expected": ""},
            "dependencies": [t3], "critical": True,
        })
        return tasks

    # ── Flow 4: Chrome Search / YouTube ───────────────────────────
    if ("chrome" in msg or "browser" in msg or "youtube" in msg) and any(kw in msg for kw in ["search", "dhundh", "khojo", "tutorial", "video"]):
        import urllib.parse
        is_yt = "youtube" in msg or "video" in msg
        query = "Python tutorial"
        m_q = re.search(r'["\']([^"\']+)["\']', message)
        if m_q:
            query = m_q.group(1).strip()
        else:
            m_search = re.search(r'(?:search|dhundh|khojo)\s+([a-zA-Z0-9_\-\s]+?)(?:\s+(?:karo|kar|karke)|$)', message, re.IGNORECASE)
            if not m_search:
                m_search = re.search(r'([a-zA-Z0-9_\-\s]+?)\s+(?:search|dhundh|khojo)', message, re.IGNORECASE)
            if m_search and len(m_search.group(1).strip()) > 1:
                raw_q = m_search.group(1).strip()
                cleaned_q = re.sub(r'\b(chrome|youtube|par|pe|kholo|aur|in|on)\b', '', raw_q, flags=re.IGNORECASE).strip()
                if cleaned_q:
                    query = cleaned_q

        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}" if is_yt else f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
        platform_name = "YouTube" if is_yt else "Google"
        t1 = tid()
        tasks.append({
            "task_id": t1, "description": "Ensure Chrome is running",
            "tool": "open_app", "params": {"app": "chrome"},
            "dependencies": [], "critical": False,
        })
        t2 = tid()
        tasks.append({
            "task_id": t2, "description": f"Search {platform_name} for '{query}'",
            "tool": "open_website", "params": {"url": url},
            "dependencies": [t1], "critical": True,
            "required_locks": ["CURRENT_BROWSER_SESSION"],
            "speak_on_start": f"Chrome me {platform_name} par '{query}' search kar rahi hoon...",
            "speak_on_success": f"{platform_name} par search result open ho gaya!",
        })
        t3 = tid()
        tasks.append({
            "task_id": t3, "description": "Focus Chrome window",
            "tool": "focus_window", "params": {"window": "chrome"},
            "dependencies": [t2], "critical": False,
        })
        return tasks

    # ── Flow 5: Multi-Tab Browser Request ─────────────────────────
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
    wants_move = (re.search(r"\b(?:move|shift|organize)\b", msg)
                  and "downloads" in msg and "mp4" in msg and _extract_name(message))
    if not wants_move and re.search(r"\b(?:move|shift|copy|organize)\b", msg):
        return []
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
    if not any(word in msg for word in ('folder', 'directory', 'python', '.py', 'script', 'code', 'program')):
        return []  # Never replace an unknown goal with an unrelated demo project.
    folder_name = _extract_name(message)
    wants_folder = any(kw in msg for kw in ["banao", "create", "make", "bana do", "build"])
    wants_vscode = any(kw in msg for kw in ["vscode", "vs code", "code editor", "visual studio code"])
    wants_file   = any(kw in msg for kw in ["file", ".py", "script", "likho", "write"])
    wants_run    = any(kw in msg for kw in ["run", "chala", "chalao", "execute"])

    file_name = _extract_filename(message) or "main.py"
    code_content = _extract_code(message) if wants_file else ""
    if wants_file and not code_content:
        if "hello nova" in msg:
            code_content = "print('Hello Nova')\n"
        elif any(k in msg for k in ["calculator", "calculate", "hisab"]):
            code_content = (
                f"# {file_name} - Autonomous Calculator Utility\n"
                "import sys\n\n"
                "def calculate(num1, op, num2):\n"
                "    if op == '+': return num1 + num2\n"
                "    elif op == '-': return num1 - num2\n"
                "    elif op in ('*', 'x'): return num1 * num2\n"
                "    elif op == '/': return num1 / num2 if num2 != 0 else 'Error: Division by zero'\n"
                "    return 'Invalid operator'\n\n"
                "def main():\n"
                "    print('=== Nova Autonomous Calculator ===')\n"
                "    print('Test: 45 * 5 =', calculate(45, '*', 5))\n"
                "    print('Status: Ready for interactive usage')\n\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
            )
        elif any(k in msg for k in ["todo", "task", "list"]):
            code_content = (
                f"# {file_name} - Task Manager Utility\n"
                "import json, os\n\n"
                "TASKS_FILE = 'tasks.json'\n\n"
                "def load_tasks():\n"
                "    return json.load(open(TASKS_FILE)) if os.path.exists(TASKS_FILE) else []\n\n"
                "def add_task(title):\n"
                "    tasks = load_tasks()\n"
                "    tasks.append({'id': len(tasks) + 1, 'title': title, 'done': False})\n"
                "    with open(TASKS_FILE, 'w') as f: json.dump(tasks, f, indent=2)\n"
                "    print(f'Added task: {title}')\n\n"
                "def main():\n"
                "    print('=== Nova Task Engine ===')\n"
                "    add_task('Initial workspace setup')\n"
                "    print('Current tasks:', load_tasks())\n\n"
                "if __name__ == '__main__':\n"
                "    main()\n"
            )
        elif not wants_run:
            # Insufficient information to write source code.
            return []

    if not wants_folder and not code_content:
        if not wants_run or not workspace_override or not _extract_filename(message):
            return []
        root = Path(workspace_override)
        if (not file_name.endswith(".py") or not root.is_absolute() or not (root / file_name).is_file()
                or not (root / file_name).resolve().is_relative_to(root.resolve())):
            return []
        return [{"task_id": tid(), "description": f"Run existing {file_name}", "tool": "run_code",
                 "params": {"path": str(root / file_name), "cwd": str(root)}, "max_retries": 0}]

    if not folder_name or (wants_run and not code_content) or (not code_content and not wants_vscode and not _folder_only(message)):
        return []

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

    # T3: Open in VS Code when requested
    if wants_vscode:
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
    if code_content:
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
    if wants_run:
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

    def plan(self, goal: str, workspace_override=None):
        from modules.nova_orchestrator import TaskGraph, TaskNode, TaskStatus

        graph = TaskGraph(goal)
        raw_tasks = []

        # Extract structured GoalModel
        goal_model = extract_goal_model(goal)
        graph.goal_model = goal_model.to_dict()
        name = _folder_only(goal)
        if name:
            from modules.nova_workspace_agent import resolve_path
            path = str(resolve_path(f"Desktop/{name}"))
            create_id = graph.task_id + "_folder"
            graph.add(TaskNode(create_id, "Create requested folder", "create_directory", {"path": path}, target=path))
            graph.add(TaskNode(graph.task_id + "_verify", "Verify folder", "verify_path",
                               {"path": path}, dependencies=[create_id], target=path))
            return graph

        # Website code belongs to DeveloperAgent, not a token-limited planner response.
        if _is_conditional_run(goal) or is_website_build(goal) or _is_research_notes(goal) or (any(k in goal.lower() for k in ("website", "web app", "webapp", "e-commerce", "ecommerce")) and any(k in goal.lower() for k in ("build", "create", "banao", "make", "develop", "design", "run existing", "verify existing"))):
            raw_tasks = _rule_based_plan(goal, workspace_override)

        # Attempt LLM decomposition for goals not already delegated.
        if not raw_tasks and not _is_conditional_run(goal):
            if self._api_key:
                try:
                    raw_text = _call_groq(goal, self._api_key)
                    raw_tasks = _bind_plan_ids(_extract_json(raw_text), graph.task_id)
                    logger.info(f"[GOAL_PLANNER] LLM decomposition produced {len(raw_tasks)} tasks")
                except Exception as e:
                    logger.warning(f"[GOAL_PLANNER] LLM decomposition failed: {e}. Trying cloud gateway.")
                    raw_tasks = []
            if not raw_tasks:
                try:
                    from modules.intelligence.brain import call_cloud_gateway, is_cloud_gateway_configured
                    if is_cloud_gateway_configured():
                        raw_text = call_cloud_gateway(
                            messages=[{"role": "user", "content": f"Goal: {goal}"}],
                            system_prompt=_SYSTEM_PROMPT,
                            task_type="planning",
                            max_tokens=1500,
                            temperature=0.1,
                            timeout=20,
                        )
                        if raw_text:
                            raw_tasks = _bind_plan_ids(_extract_json(raw_text), graph.task_id)
                            logger.info(f"[GOAL_PLANNER] Cloud gateway decomposition produced {len(raw_tasks)} tasks")
                except Exception as e:
                    logger.warning(f"[GOAL_PLANNER] Cloud gateway decomposition failed: {e}. Using deterministic fallback.")
                    raw_tasks = []

        # Use deterministic rule-based planner
        if not raw_tasks and not _is_conditional_run(goal):
            raw_tasks = _rule_based_plan(goal, workspace_override)
            logger.info(f"[GOAL_PLANNER] Rule-based decomposition produced {len(raw_tasks)} tasks")

        # Convert raw tasks into TaskNode models
        for raw in raw_tasks:
            if not isinstance(raw, dict) or not raw.get("tool"):
                continue
            task_id = str(raw.get("task_id", f"t_{uuid.uuid4().hex[:6]}"))
            node = TaskNode(
                task_id=task_id,
                goal=goal,
                target=str(raw.get("target", "") or raw.get("params", {}).get("path", "") or raw.get("params", {}).get("window", "")),
                description=str(raw.get("description", raw.get("tool", ""))),
                tool=str(raw.get("tool", "")),
                params=dict(raw.get("params", raw.get("arguments", {}))),
                agent_id=raw.get("agent_id"),
                risk=str(raw.get("risk") or raw.get("risk_level") or "LOW").upper(),
                dependencies=[str(d) for d in raw.get("dependencies", [])],
                conditions=raw.get("conditions"),
                preconditions=list(raw.get("preconditions") or []),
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

        # Validate DAG for cycles or circular dependencies
        if graph.detect_deadlock():
            raise ValueError("Planner returned a cyclic dependency chain")

        logger.info(f"[GOAL_PLANNER] Constructed TaskGraph with {len(graph.nodes)} nodes (Goal: {goal_model.requested_outcome[:40]})")
        return graph


