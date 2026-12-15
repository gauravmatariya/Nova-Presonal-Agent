"""
NOVA Planner Engine — JARVIS Step 2
══════════════════════════════════════════════════════════════════
Converts a complex natural-language OS/workspace request into a
step-by-step JSON action plan that the WorkspaceAgent executes.

Flow:
  User message
    → NovaPlanner.make_plan(message)
        → try: ask Groq for JSON plan
            → _extract_json() strips ```json fences, parses safely
            → returns list of step dicts
        → except LLM fail: _rule_based_fallback(message)
            → regex heuristic plan, no LLM needed

Output plan format:
  [
    { "action": "create_directory", "path": "Desktop/Nova_Project" },
    { "action": "write_file",
      "path": "Desktop/Nova_Project/README.md",
      "content": "# Nova Project" },
    { "action": "open_vscode", "path": "Desktop/Nova_Project" }
  ]

Design:
  ✅ Robust JSON extraction — strips markdown fences before parse
  ✅ Automatic retry with shorter prompt on first parse failure
  ✅ Rule-based fallback when LLM unavailable / all retries fail
  ✅ Does NOT touch voice_engine.py or ElevenLabs
  ✅ Uses groq/compound-mini (fast, free) — only 200 max_tokens
"""

import os
import re
import json
import logging
import traceback
from pathlib import Path
from typing import Optional

logger = logging.getLogger("nova.planner")

# ══════════════════════════════════════════════════════════════════
# GROQ PLANNER CALL — Ultra-minimal (200 tokens, no SDK needed)
# ══════════════════════════════════════════════════════════════════

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
# groq/compound-mini — fast, structured output, good for JSON plans. Available on free tier.
GROQ_PLANNER_MODEL = "groq/compound-mini"

_SYSTEM_PROMPT = """\
You are a task planner for an AI assistant. Convert the user's request into a JSON array of action steps.

ALLOWED ACTIONS (use EXACTLY these strings):
  create_directory  — {"action":"create_directory","path":"<relative or Desktop/name>"}
  write_file        — {"action":"write_file","path":"<file path>","content":"<text content>"}
  open_vscode       — {"action":"open_vscode","path":"<directory path>"}
  open_explorer     — {"action":"open_explorer","path":"<directory path>"}
  run_command       — {"action":"run_command","cmd":"<shell cmd>","cwd":"<path>"}
  open_website      — {"action":"open_website","url":"<full url>"}

PATH RULES:
  - Use "Desktop/<name>" for Desktop folders (never hardcode C:\\Users)
  - Use "Documents/<name>" for Documents folders
  - Use forward slashes

OUTPUT: Return ONLY the raw JSON array. NO explanation. NO markdown. NO ```json fences.
Example: [{"action":"create_directory","path":"Desktop/MyProject"},{"action":"open_vscode","path":"Desktop/MyProject"}]
"""

def _call_groq_planner(message: str, api_key: str, retry: bool = False) -> str:
    """
    Call Groq's compound-mini model for a JSON plan.
    Returns the raw LLM text response.
    """
    import requests

    user_content = (
        f"Task: {message}"
        if not retry
        else f"Task: {message}\nIMPORTANT: Output ONLY the JSON array, nothing else."
    )

    payload = {
        "model": GROQ_PLANNER_MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",   "content": user_content},
        ],
        "temperature": 0.1,       # Very low — we want deterministic structured output
        "max_tokens":  400,         # Enough headroom for multi-step plans
        "stream":      False,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type":  "application/json",
    }

    resp = requests.post(GROQ_API_URL, json=payload, headers=headers, timeout=15)
    if resp.status_code == 200:
        return resp.json()["choices"][0]["message"]["content"]
    else:
        err = resp.json().get("error", {}).get("message", resp.text[:200])
        raise ValueError(f"Groq planner API error {resp.status_code}: {err}")


# ══════════════════════════════════════════════════════════════════
# BULLETPROOF JSON EXTRACTOR
# ══════════════════════════════════════════════════════════════════

def _extract_json(raw_text: str) -> list:
    """
    Robustly extract a JSON array from an LLM response.

    Handles all common LLM formatting mistakes:
      • ```json ... ```  (markdown fences)
      • ``` ... ```      (bare fences)
      • Prefixed explanation text before the array
      • Trailing text after the array
      • Single quotes instead of double quotes

    Returns: list of step dicts.
    Raises:  ValueError if no valid JSON array can be found.
    """
    if not raw_text:
        raise ValueError("Empty response from LLM")

    text = raw_text.strip()

    # 1. Strip markdown code fences (```json ... ``` or ``` ... ```)
    text = re.sub(r"```(?:json)?\s*", "", text)
    text = text.replace("```", "").strip()

    # 2. Try to find a JSON array directly
    #    Regex: match first '[' to matching ']' (greedy from start of array)
    array_match = re.search(r"\[.*\]", text, re.DOTALL)
    if array_match:
        candidate = array_match.group(0).strip()
        try:
            result = json.loads(candidate)
            if isinstance(result, list):
                logger.debug(f"[PLANNER] JSON extracted: {len(result)} steps")
                return result
        except json.JSONDecodeError:
            pass  # Fall through to more aggressive cleaning

    # 3. Single quotes → double quotes fix
    try:
        fixed = text.replace("'", '"')
        result = json.loads(fixed)
        if isinstance(result, list):
            return result
    except Exception:
        pass

    # 4. Try parsing the whole cleaned text as JSON
    try:
        result = json.loads(text)
        if isinstance(result, list):
            return result
        if isinstance(result, dict):
            return [result]   # Single step wrapped in object
    except json.JSONDecodeError as e:
        pass

    # 5. Last resort — print FULL raw LLM output to console for debugging, then raise
    print(f"\n[PLANNER] \u274c JSON extraction FAILED. Full raw LLM output below:")
    print("─" * 60)
    print(raw_text)
    print("─" * 60)
    traceback.print_exc()
    logger.error(f"[PLANNER] JSON extraction failed. Raw LLM output:\n{raw_text[:500]}")
    raise ValueError(f"Could not extract valid JSON array from LLM response: {raw_text[:200]}")


# ══════════════════════════════════════════════════════════════════
# RULE-BASED FALLBACK PLANNER (no LLM needed)
# ══════════════════════════════════════════════════════════════════

# Patterns for folder/project name extraction
_FOLDER_NAME_PATTERNS = [
    r'(?:named?|called?|naam\s+(?:ka|ki|ke)?|project\s+named?)\s+["\']?([A-Za-z0-9_\-\s]{2,40})["\']?',
    r'"([A-Za-z0-9_\-\s]{2,40})"',
    r"'([A-Za-z0-9_\-\s]{2,40})'",
    r'folder\s+([A-Za-z0-9_\-\s]{2,30})(?:\s|$)',
    r'project\s+([A-Za-z0-9_\-\s]{2,30})(?:\s|$)',
]

def _extract_folder_name(message: str) -> str:
    """Extract a folder/project name from a natural language message."""
    for pattern in _FOLDER_NAME_PATTERNS:
        m = re.search(pattern, message, re.IGNORECASE)
        if m:
            name = m.group(1).strip()
            # Sanitise: replace spaces with underscores, remove bad chars
            name = re.sub(r"[^\w\-]", "_", name).strip("_")
            if name:
                return name

    # Generic fallback — use timestamp-based name
    from datetime import datetime
    return f"Nova_Project_{datetime.now().strftime('%H%M')}"


def _rule_based_fallback(message: str) -> list:
    """
    Generate a plan using pure regex — no LLM required.
    Handles the most common workspace commands.
    """
    msg = message.lower()

    # ── Case 1: Create project / folder ────────────────────────────
    if any(kw in msg for kw in [
        "project", "folder", "directory", "bana", "banao", "create", "make",
        "setup", "initialize", "init"
    ]):
        folder_name = _extract_folder_name(message)
        path = f"Desktop/{folder_name}"

        # ── Scope Enforcement: check if directory already exists ──
        import os as _os
        from pathlib import Path as _Path
        _full_path = _Path(_os.path.expanduser("~")) / path
        if _full_path.exists() and _full_path.is_dir():
            # Directory exists — skip creation, just use it
            plan = []  # No create needed
        else:
            plan = [{"action": "create_directory", "path": path}]


        # Add README if "project" mentioned
        if any(kw in msg for kw in ["project", "repo"]):
            plan.append({
                "action": "write_file",
                "path":    f"{path}/README.md",
                "content": f"# {folder_name.replace('_', ' ')}\n\nProject created by Nova.\n",
            })

        # Open in VS Code if mentioned
        if any(kw in msg for kw in ["vscode", "vs code", "code", "editor", "open"]):
            plan.append({"action": "open_vscode", "path": path})
        else:
            # Default: open in explorer
            plan.append({"action": "open_explorer", "path": path})

        return plan

    # ── Case 2: Write / create a file ─────────────────────────────
    if any(kw in msg for kw in ["file", "write", "create file", "likhna"]):
        folder_name = _extract_folder_name(message)
        path = f"Desktop/{folder_name}"
        return [
            {"action": "create_directory", "path": path},
            {"action": "write_file", "path": f"{path}/main.py", "content": "# Nova generated file\n"},
            {"action": "open_vscode", "path": path},
        ]

    # ── Case 3: Generic — just create a folder and open ──────────
    folder_name = _extract_folder_name(message)
    return [
        {"action": "create_directory", "path": f"Desktop/{folder_name}"},
        {"action": "open_explorer", "path": f"Desktop/{folder_name}"},
    ]


# ══════════════════════════════════════════════════════════════════
# NOVA PLANNER — Public API
# ══════════════════════════════════════════════════════════════════

class NovaPlanner:
    """
    Master Planner for Nova's Agentic System (Step 2).

    Converts complex workspace requests into executable JSON plans.
    Uses Groq LLM when available, falls back to rule-based parsing.

    Usage:
      planner = get_planner()
      plan = planner.make_plan("Create a project folder called Nova_Test on Desktop and open in VS Code")
      # Returns: [{"action": "create_directory", "path": "Desktop/Nova_Test"}, ...]
    """

    def __init__(self):
        self._api_key = os.environ.get("GROQ_API_KEY", "")
        self._use_llm = bool(self._api_key)
        if self._use_llm:
            logger.info("[PLANNER] Groq planner ready (groq/compound-mini)")
        else:
            logger.warning("[PLANNER] GROQ_API_KEY not set — will use rule-based fallback only")

    def make_plan(self, message: str) -> list:
        """
        Convert a natural-language workspace request to a JSON plan.

        Strategy:
          0. Try Nova Central Model Router (task-aware, capability-checked, fallback-protected)
          1. Try direct Groq LLM → extract JSON → validate
          2. On first parse failure: retry with stricter prompt
          3. On second failure or LLM unavailable: rule-based fallback
        """
        logger.info(f"[PLANNER] Planning: '{message[:80]}'")

        # ── Attempt 0: Central Model Router (Task-aware planning route) ──
        try:
            from modules.model_router import get_model_router
            router = get_model_router()
            resp = router.execute_agent_request(
                agent_id="nova_master",
                messages=[{"role": "user", "content": f"Task: {message}"}],
                system_prompt=_SYSTEM_PROMPT,
                task_type="planning",
                require_structured_output=True,
            )
            if resp and resp.content:
                plan = _extract_json(resp.content)
                if plan:
                    logger.info(f"[PLANNER] Central model router plan OK ({len(plan)} steps via {resp.provider}/{resp.model})")
                    return self._validate_plan(plan)
        except Exception as router_err:
            logger.warning(f"[PLANNER] Central model router planning note: {router_err}")

        if self._use_llm:
            # ── Attempt 1: normal LLM call ────────────────────────
            try:
                raw = _call_groq_planner(message, self._api_key, retry=False)
                plan = _extract_json(raw)
                if plan:
                    logger.info(f"[PLANNER] LLM plan OK ({len(plan)} steps): {plan}")
                    return self._validate_plan(plan)
            except ValueError as parse_err:
                logger.warning(f"[PLANNER] Attempt 1 parse failed: {parse_err} — retrying")

            # ── Attempt 2: retry with stricter prompt ─────────
            try:
                raw = _call_groq_planner(message, self._api_key, retry=True)
                plan = _extract_json(raw)
                if plan:
                    logger.info(f"[PLANNER] LLM retry plan OK ({len(plan)} steps)")
                    return self._validate_plan(plan)
            except Exception as retry_err:
                print(f"\n[PLANNER] \u274c Both LLM attempts failed. Final error:")
                traceback.print_exc()
                print(f"[PLANNER] Falling back to rule-based plan for: '{message[:80]}'\n")
                logger.warning(f"[PLANNER] Attempt 2 failed: {retry_err} — using rule-based fallback")

        # ── Fallback: rule-based ───────────────────────────────────
        plan = _rule_based_fallback(message)
        logger.info(f"[PLANNER] Rule-based plan ({len(plan)} steps): {plan}")
        return plan

    def _validate_plan(self, plan: list) -> list:
        """
        Validate and sanitise plan steps.
        Removes steps with empty/missing required fields.
        Ensures every step has at least an 'action' key.
        """
        clean = []
        for step in plan:
            if not isinstance(step, dict):
                continue
            if not step.get("action"):
                continue
            # Normalise action strings
            step["action"] = step["action"].strip().lower()
            clean.append(step)
        if not clean:
            logger.warning("[PLANNER] Validated plan is empty — running fallback")
            return _rule_based_fallback("")
        return clean


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_planner: Optional[NovaPlanner] = None

def get_planner() -> NovaPlanner:
    """Get (or create) the singleton NovaPlanner instance."""
    global _planner
    if _planner is None:
        _planner = NovaPlanner()
    return _planner
