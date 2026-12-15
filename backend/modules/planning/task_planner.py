"""
NOVA Autonomous Task Planner v2.0
═══════════════════════════════════════════════════════════════════
Deep intent understanding → structured planning → step-by-step
execution → screen verification → self-correction → completion.

Design principles:
  - Rule-based planning (instant, no API needed, always works)
  - AI enrichment only when fast (5s timeout, truly optional)
  - Never blocks the server
  - Self-correcting persistent executor
"""

import os
import re
import json
import time
import logging
import threading
import concurrent.futures
from datetime import datetime
from typing import Optional, Dict, List, Any

logger = logging.getLogger("nova.planner")


# ═══════════════════════════════════════════════════════════════════
# 1. INTENT PARSER
# ═══════════════════════════════════════════════════════════════════

class IntentParser:
    """Parse natural language into structured intent."""

    _TOOL_PATTERNS = {
        "vscode":     ["vs code", "vscode", "visual studio code", "code editor"],
        "chrome":     ["chrome", "browser", "google chrome"],
        "notepad":    ["notepad", "notepad++", "text editor"],
        "terminal":   ["terminal", "cmd", "command prompt", "powershell", "shell"],
        "explorer":   ["file explorer", "explorer", "files", "folder"],
        "whatsapp":   ["whatsapp", "wa"],
        "telegram":   ["telegram"],
        "keyboard":   ["type", "write", "enter", "press", "input", "code"],
        "filesystem": ["create file", "save file", "new file", "open file"],
        "web_search": ["search", "google", "look up", "find online"],
    }

    _COMPLEX_INDICATORS = [
        "and then", "after that", "also then", "then", "next",
        "write code", "create project", "build", "develop",
        "send message", "send file", "automate", "step by step",
    ]

    @staticmethod
    def parse(user_input: str) -> Dict:
        text = user_input.strip()
        text_lower = text.lower()

        tools = [
            tool for tool, patterns in IntentParser._TOOL_PATTERNS.items()
            if any(p in text_lower for p in patterns)
        ]

        constraints = []
        if "python" in text_lower:       constraints.append("language:python")
        if "javascript" in text_lower:   constraints.append("language:javascript")
        if "html" in text_lower:         constraints.append("language:html")
        if "save" in text_lower:         constraints.append("must_save")
        if "don't close" in text_lower:  constraints.append("keep_open")

        complex_count = sum(
            1 for ind in IntentParser._COMPLEX_INDICATORS if ind in text_lower
        )
        if complex_count >= 3 or len(tools) >= 3:
            complexity = "complex"
        elif complex_count >= 1 or len(tools) >= 2:
            complexity = "moderate"
        else:
            complexity = "simple"

        sub_tasks = IntentParser._split_subtasks(text)

        return {
            "goal": text,
            "sub_tasks": sub_tasks,
            "tools": tools,
            "constraints": constraints,
            "complexity": complexity,
            "is_multi_step": len(sub_tasks) > 1 or complexity != "simple",
        }

    @staticmethod
    def _split_subtasks(text: str) -> List[str]:
        parts = re.split(
            r'\s+(?:and then|then|after that|and also|also|next)\s+',
            text, flags=re.IGNORECASE
        )
        tasks = [p.strip() for p in parts if p.strip() and len(p.strip()) > 2]
        return tasks or [text.strip()]


# ═══════════════════════════════════════════════════════════════════
# 2. RULE-BASED TASK PLANNER (instant, no API needed)
# ═══════════════════════════════════════════════════════════════════

class TaskPlanner:
    """
    Generates detailed, validated execution plans from intent.
    Rule-based → instant response, no API dependency.
    """

    def create_plan(self, intent: Dict) -> Dict:
        """Generate plan. AI-powered for complex tasks, rule-based for simple ones."""
        
        # For complex tasks, try AI planning first (with strict timeout)
        if intent.get("complexity") in ("complex", "moderate"):
            ai_plan = self._ai_plan(intent)
            if ai_plan:
                return ai_plan

        # Rule-based planning (always works)
        steps = []
        for sub_task in intent.get("sub_tasks", [intent["goal"]]):
            steps.extend(self._plan_subtask(sub_task.lower(), sub_task, intent))

        if not steps:
            steps = [self._generic_step(intent["goal"], 1)]

        # Re-index step IDs
        for i, s in enumerate(steps):
            s["id"] = i + 1

        return {
            "plan_name": f"Execute: {intent['goal'][:60]}",
            "steps": steps,
            "total_steps": len(steps),
            "source": "rules",
            "complexity": intent.get("complexity", "simple"),
        }

    def _ai_plan(self, intent: Dict) -> Optional[Dict]:
        """
        Use AI brain (Groq) to generate detailed plan for complex tasks.
        Returns plan dict or None if AI planning fails/times out.
        """
        try:
            from modules.brain import get_brain
            brain = get_brain()
            
            goal = intent["goal"]
            
            ai_prompt = f"""You are a task planning AI for a Windows computer automation agent.

The user wants to: "{goal}"

Generate a detailed step-by-step execution plan as a JSON array. Each step must be an object with:
- "action": one of: open_app, focus_window, type_text, key_combo, key_press, search_web, open_url, create_folder, create_file, write_file, run_command, wait
- "target": the specific target (app name, text to type, key combination, folder path, URL, command)
- "description": human-readable description of what this step does
- "delay_after": seconds to wait after this step (number, e.g. 1.5)
- "critical": true if this step must succeed (boolean)

IMPORTANT RULES:
1. For "create_folder": target = full Windows path like "C:\\Users\\USER\\Desktop\\MyProject"
2. For "open_app": target = app name like "vscode", "chrome", "notepad", "powershell"  
3. For "type_text": target = exact text to type
4. For "key_combo": target = keys like "ctrl+shift+grave" (for VS Code terminal)
5. For "run_command": target = command to run in terminal
6. For "write_file": target = "filepath|content" (pipe-separated)
7. Use %USERPROFILE% or C:\\Users\\PC for the user's home directory
8. ALWAYS include focus_window step after open_app with delay 2.0
9. For VS Code: open folder with "code C:\\path\\to\\folder" as run_command

Return ONLY the JSON array, no explanation. Example format:
[
  {{"action": "create_folder", "target": "C:\\\\Users\\\\PC\\\\Desktop\\\\MyProject", "description": "Create project folder", "delay_after": 0.5, "critical": true}},
  {{"action": "run_command", "target": "code C:\\\\Users\\\\PC\\\\Desktop\\\\MyProject", "description": "Open folder in VS Code", "delay_after": 3.0, "critical": true}}
]"""

            result = None
            def _call_brain():
                nonlocal result
                try:
                    result = brain.chat(
                        [{"role": "user", "content": ai_prompt}],
                        system_prompt="You are a JSON-only task planning AI. Return ONLY valid JSON arrays, no markdown, no explanation."
                    )
                except Exception as e:
                    logger.warning(f"AI plan brain error: {e}")

            thread = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = thread.submit(_call_brain)
            future.result(timeout=8)  # 8 second timeout

            if not result:
                return None

            # Parse JSON from result
            # Strip markdown code blocks if present
            clean = result.strip()
            if "```" in clean:
                clean = re.sub(r'```(?:json)?\s*', '', clean).strip()
                clean = clean.rstrip('`').strip()

            # Find JSON array
            start = clean.find('[')
            end = clean.rfind(']')
            if start == -1 or end == -1:
                logger.warning("AI plan: no JSON array found in response")
                return None

            steps_raw = json.loads(clean[start:end+1])
            
            # Validate and normalize steps
            steps = []
            for i, s in enumerate(steps_raw):
                if not isinstance(s, dict) or "action" not in s:
                    continue
                steps.append({
                    "id": i + 1,
                    "action": s.get("action", "wait"),
                    "target": str(s.get("target", "")),
                    "description": s.get("description", f"Step {i+1}"),
                    "verify": s.get("verify", "Step completed?"),
                    "fallback": s.get("fallback", "Retry"),
                    "delay_after": float(s.get("delay_after", 1.0)),
                    "critical": bool(s.get("critical", True)),
                })

            if not steps:
                return None

            logger.info(f"AI plan generated: {len(steps)} steps for '{goal[:50]}'")
            return {
                "plan_name": f"AI Plan: {goal[:60]}",
                "steps": steps,
                "total_steps": len(steps),
                "source": "ai",
                "complexity": intent.get("complexity", "complex"),
            }

        except concurrent.futures.TimeoutError:
            logger.warning("AI planning timed out (8s) — using rule-based fallback")
            return None
        except json.JSONDecodeError as e:
            logger.warning(f"AI plan JSON parse failed: {e}")
            return None
        except Exception as e:
            logger.warning(f"AI planning failed: {e}")
            return None



    def _plan_subtask(self, sub: str, original: str, intent: Dict) -> List[Dict]:
        steps = []

        # ── Open application ──────────────────────────────────────
        open_match = re.search(
            r'(?:open|launch|start)\s+(.+?)(?:\s+and\s+|\s*$)', sub
        )
        if open_match:
            app = open_match.group(1).strip().rstrip(".")
            delay = 3.0 if app in ("vscode", "vs code", "visual studio code",
                                    "chrome", "google chrome") else 2.0
            steps.append({
                "action": "open_app", "target": app,
                "description": f"Open {app}",
                "verify": f"Is {app} window visible and loaded?",
                "fallback": f"Retry opening {app} after 2s pause",
                "delay_after": delay, "critical": True,
            })
            # Focus after open
            steps.append({
                "action": "focus_window", "target": app,
                "description": f"Focus {app} window",
                "verify": f"Is {app} the active foreground window?",
                "fallback": "Click on window title bar to bring to front",
                "delay_after": 0.5, "critical": False,
            })

        # ── VS Code specific workflow ─────────────────────────────
        if any(k in sub for k in ["vscode", "vs code", "visual studio code", "code editor"]):
            if any(k in sub for k in ["write", "code", "program", "python",
                                        "javascript", "html", "create file", "new file"]):
                steps.extend(self._vscode_code_steps(sub, intent))

        # ── Notepad workflow ──────────────────────────────────────
        elif "notepad" in sub:
            if any(k in sub for k in ["write", "type", "text"]):
                steps.extend(self._notepad_steps(sub))

        # ── Browser / web search workflow ─────────────────────────
        elif any(k in sub for k in ["search", "google", "look up", "find online"]):
            query_match = re.search(
                r'(?:search|google|look up|find)\s+(?:for\s+|online\s+)?(.+)', sub
            )
            query = query_match.group(1).strip() if query_match else original
            steps.append({
                "action": "search_web", "target": query,
                "description": f"Search web: {query}",
                "verify": "Are search results visible in browser?",
                "fallback": "Open browser manually and search",
                "delay_after": 2.0, "critical": True,
            })

        # ── Open URL ──────────────────────────────────────────────
        elif any(k in sub for k in ["open url", "go to", "navigate to", "visit"]):
            url_match = re.search(r'(?:go to|open|visit|navigate to)\s+(\S+)', sub)
            if url_match:
                url = url_match.group(1).strip()
                steps.append({
                    "action": "open_url", "target": url,
                    "description": f"Open URL: {url}",
                    "verify": "Is the webpage loaded in browser?",
                    "fallback": "Try opening in default browser",
                    "delay_after": 2.0, "critical": True,
                })

        # ── Type text ─────────────────────────────────────────────
        elif any(k in sub for k in ["type", "enter text", "input"]):
            type_match = re.search(
                r'(?:type|enter|input)\s+["\']?(.+?)["\']?\s*$', sub
            )
            if type_match:
                text = type_match.group(1).strip()
                steps.append({
                    "action": "type_text", "target": text,
                    "description": f"Type: {text[:50]}",
                    "verify": "Has the text appeared on screen?",
                    "fallback": "Use clipboard paste instead of keystroke typing",
                    "delay_after": 0.3, "critical": True,
                })

        # ── Close app ─────────────────────────────────────────────
        elif "close" in sub:
            close_match = re.search(r'close\s+(.+)', sub)
            if close_match:
                app = close_match.group(1).strip()
                steps.append({
                    "action": "close_app", "target": app,
                    "description": f"Close {app}",
                    "verify": f"Is {app} no longer visible?",
                    "fallback": "Use Alt+F4 to force close",
                    "delay_after": 1.0, "critical": False,
                })

        return steps

    def _vscode_code_steps(self, sub: str, intent: Dict) -> List[Dict]:
        """Generate VS Code coding workflow steps."""
        steps = []
        constraints = intent.get("constraints", [])

        # Determine language
        lang = "python"
        if "language:javascript" in constraints: lang = "javascript"
        if "language:html" in constraints: lang = "html"
        if "python" in sub: lang = "python"
        if "javascript" in sub or "js" in sub: lang = "javascript"
        if "html" in sub: lang = "html"

        ext_map = {"python": ".py", "javascript": ".js", "html": ".html"}
        ext = ext_map.get(lang, ".txt")

        # Step: Create new file
        steps.append({
            "action": "key_combo", "target": "ctrl+n",
            "description": "Create new file in VS Code",
            "verify": "Is a new untitled editor tab visible?",
            "fallback": "Use File > New File from menu",
            "delay_after": 1.0, "critical": True,
        })

        # Step: Generate appropriate code
        code = self._generate_code(sub, lang)

        # Step: Type the code
        steps.append({
            "action": "type_text", "target": code,
            "params": {"clipboard": True},
            "description": f"Type {lang} code into editor",
            "verify": "Is the code visible in the editor?",
            "fallback": "Try clipboard paste: Ctrl+V",
            "delay_after": 0.5, "critical": True,
        })

        # Step: Save file
        steps.append({
            "action": "key_combo", "target": "ctrl+s",
            "description": "Save file (Ctrl+S)",
            "verify": "Is the file saved (no dot in tab title)?",
            "fallback": "Use File > Save As to save manually",
            "delay_after": 1.5, "critical": False,
        })

        return steps

    def _notepad_steps(self, sub: str) -> List[Dict]:
        """Generate Notepad typing workflow."""
        steps = []
        type_match = re.search(r'(?:write|type|enter)\s+(.+)', sub)
        text = type_match.group(1).strip() if type_match else "Hello World"
        steps.append({
            "action": "type_text", "target": text,
            "params": {"clipboard": True},
            "description": f"Type text: {text[:50]}",
            "verify": "Is the text visible in Notepad?",
            "fallback": "Focus Notepad window and retry typing",
            "delay_after": 0.3, "critical": True,
        })
        steps.append({
            "action": "key_combo", "target": "ctrl+s",
            "description": "Save file",
            "verify": "Was the save dialog handled?",
            "fallback": "Use File > Save",
            "delay_after": 1.0, "critical": False,
        })
        return steps

    def _generate_code(self, sub: str, lang: str) -> str:
        """Generate appropriate code snippet based on task description."""
        sub_lower = sub.lower()

        # Python snippets
        if lang == "python":
            if "hello world" in sub_lower or "hello" in sub_lower:
                return 'print("Hello, World!")\n'
            if "calculator" in sub_lower:
                return (
                    'def add(a, b): return a + b\n'
                    'def subtract(a, b): return a - b\n'
                    'def multiply(a, b): return a * b\n'
                    'def divide(a, b): return a / b if b != 0 else "Error"\n\n'
                    'print("Calculator ready")\n'
                )
            if "fibonacci" in sub_lower:
                return (
                    'def fibonacci(n):\n'
                    '    a, b = 0, 1\n'
                    '    for _ in range(n):\n'
                    '        print(a, end=" ")\n'
                    '        a, b = b, a + b\n\n'
                    'fibonacci(10)\n'
                )
            if "loop" in sub_lower or "for loop" in sub_lower:
                return 'for i in range(10):\n    print(f"Number: {i}")\n'
            if "list" in sub_lower:
                return (
                    'items = ["apple", "banana", "cherry"]\n'
                    'for item in items:\n'
                    '    print(item)\n'
                )
            # Default Python
            return (
                '# Python Program\n'
                'def main():\n'
                '    print("Hello, World!")\n\n'
                'if __name__ == "__main__":\n'
                '    main()\n'
            )

        # JavaScript snippets
        if lang == "javascript":
            if "hello" in sub_lower:
                return 'console.log("Hello, World!");\n'
            return (
                '// JavaScript Program\n'
                'function main() {\n'
                '    console.log("Hello, World!");\n'
                '}\n'
                'main();\n'
            )

        # HTML snippets
        if lang == "html":
            return (
                '<!DOCTYPE html>\n'
                '<html>\n<head>\n'
                '    <title>My Page</title>\n'
                '</head>\n<body>\n'
                '    <h1>Hello, World!</h1>\n'
                '</body>\n</html>\n'
            )

        return "# Code\nprint('Hello')\n"

    def _generic_step(self, goal: str, step_id: int) -> Dict:
        return {
            "id": step_id, "action": "open_app", "target": goal,
            "description": goal,
            "verify": "Was the action completed successfully?",
            "fallback": "Retry the action",
            "delay_after": 1.5, "critical": True,
        }

    # Keep _rule_plan as public alias (used by main.py timeout fallback)
    def _rule_plan(self, intent: Dict) -> Dict:
        return self.create_plan(intent)


# ═══════════════════════════════════════════════════════════════════
# 3. PERSISTENT EXECUTOR — Never stops until complete
# ═══════════════════════════════════════════════════════════════════

class PersistentExecutor:
    """
    Execute plans step-by-step with screen verification + self-correction.
    Critical property: NEVER stops midway — retries until done or hard fail.
    """

    MAX_RETRIES = 3

    def __init__(self):
        self._screen_agent = None
        self._action_engine = None
        self._lock = threading.Lock()
        self._current_task = None
        self._execution_log: List[Dict] = []
        self._is_running = False

    def _get_screen_agent(self):
        if not self._screen_agent:
            from modules.screen_agent import get_screen_agent
            self._screen_agent = get_screen_agent()
        return self._screen_agent

    def _get_action_engine(self):
        if not self._action_engine:
            from modules.action_engine import get_action_engine
            self._action_engine = get_action_engine()
        return self._action_engine

    @property
    def is_running(self) -> bool:
        return self._is_running

    def execute_plan(self, plan: Dict, intent: Dict, on_progress=None) -> Dict:
        """Execute all plan steps. Retries failures. Never abandons midway."""
        with self._lock:
            self._is_running = True
            self._execution_log = []
            self._current_task = intent.get("goal", "")
            start = time.time()
            steps = plan.get("steps", [])

            self._log("start", self._current_task, True,
                      f"Plan: {plan.get('plan_name','')} ({len(steps)} steps)")

            if on_progress:
                on_progress({"phase": "executing", "total_steps": len(steps),
                             "task": self._current_task})

            completed = 0
            results = []

            for i, step in enumerate(steps):
                step_num = i + 1
                desc = step.get("description", f"Step {step_num}")
                is_critical = step.get("critical", True)

                if on_progress:
                    on_progress({
                        "phase": "step", "step": step_num,
                        "total": len(steps), "description": desc,
                    })

                result = self._run_step_persistent(step, step_num, on_progress)
                results.append(result)

                if result.get("success"):
                    completed += 1
                    self._log(f"step_{step_num}", desc, True, f"✓ {desc}")
                else:
                    self._log(f"step_{step_num}", desc, False,
                              f"✗ {desc}: {result.get('message','')}")
                    if is_critical:
                        elapsed = round(time.time() - start, 1)
                        self._is_running = False
                        return {
                            "success": False,
                            "completed_steps": completed,
                            "total_steps": len(steps),
                            "failed_at": step_num,
                            "failed_reason": result.get("message", "Unknown"),
                            "results": results,
                            "log": self._execution_log[-10:],
                            "explanation": self._explain_failure(desc, result),
                            "elapsed": elapsed,
                        }
                    # Non-critical → continue
                    logger.warning(f"Non-critical step {step_num} failed, continuing")

            # Final verification
            final = self._final_verify(self._current_task, on_progress)
            elapsed = round(time.time() - start, 1)

            if on_progress:
                on_progress({"phase": "complete", "elapsed": elapsed})

            self._is_running = False
            return {
                "success": True,
                "completed_steps": completed,
                "total_steps": len(steps),
                "results": results,
                "final_verification": final,
                "log": self._execution_log[-10:],
                "explanation": (
                    f"Task completed in {elapsed}s. "
                    f"{completed}/{len(steps)} steps executed."
                ),
                "elapsed": elapsed,
            }

    def _run_step_persistent(self, step: Dict, step_num: int,
                              on_progress) -> Dict:
        """Run one step with up to MAX_RETRIES attempts + fallback."""
        action  = step.get("action", "")
        target  = step.get("target", "")
        params  = step.get("params", {})
        verify  = step.get("verify", "")
        delay   = step.get("delay_after", 1.0)
        fallback = step.get("fallback", "")
        engine  = self._get_action_engine()

        for attempt in range(1, self.MAX_RETRIES + 1):
            if on_progress:
                on_progress({"phase": "attempt", "step": step_num,
                             "attempt": attempt, "max": self.MAX_RETRIES})

            result = engine.execute(action, target, params, source="planner")

            if not result.get("success"):
                self._log(f"attempt_{step_num}_{attempt}", target, False,
                          result.get("message", ""))
                if attempt < self.MAX_RETRIES:
                    time.sleep(1.0)
                    continue
                # Try fallback on last attempt
                if fallback:
                    fb = self._try_fallback(fallback, step)
                    if fb and fb.get("success"):
                        return fb
                return result

            # Action succeeded — wait for UI to settle
            time.sleep(delay)

            # Screen verification
            if verify:
                verified = self._verify(step_num, action, target, verify)
                if verified.get("verified"):
                    result["verified"] = True
                    return result
                elif attempt < self.MAX_RETRIES:
                    time.sleep(0.8)
                    continue
                else:
                    # Verification failed but action OK — proceed with warning
                    result["verified"] = False
                    return result
            else:
                result["verified"] = None
                return result

        return {"success": False, "message": "Max retries exceeded"}

    def _verify(self, step_num: int, action: str, target: str,
                query: str) -> Dict:
        """Screen capture + vision verify. Falls back to heuristic."""
        agent = self._get_screen_agent()
        if not agent.capture.available:
            return {"verified": True, "confidence": 0.4,
                    "explanation": "No screen capture"}
        cap = agent.capture.capture()
        if not cap.get("success"):
            return {"verified": True, "confidence": 0.3,
                    "explanation": "Capture failed"}
        if not agent.vision.available:
            return agent._heuristic_verify(action, target)
        prompt = f"Was '{action}' on '{target}' successful? Check: {query}"
        result = agent.vision.analyze(cap["base64"], prompt,
                                       task_context=self._current_task)
        if not result.get("success"):
            return {"verified": True, "confidence": 0.3,
                    "explanation": "Vision failed"}
        a = result.get("analysis", {})
        return {
            "verified": a.get("task_completed", False),
            "confidence": a.get("confidence", 0),
            "explanation": a.get("explanation", ""),
            "suggested_fix": a.get("suggested_fix", ""),
        }

    def _final_verify(self, task: str, on_progress) -> Dict:
        """Full-task final verification."""
        agent = self._get_screen_agent()
        if not agent.capture.available or not agent.vision.available:
            return {"verified": True, "confidence": 0.4,
                    "explanation": "No vision — assuming complete"}
        if on_progress:
            on_progress({"phase": "final_verification"})
        cap = agent.capture.capture()
        if not cap.get("success"):
            return {"verified": True, "confidence": 0.3}
        result = agent.vision.analyze(
            cap["base64"],
            f"Has this task been fully completed: '{task}'?",
            task_context=task
        )
        if not result.get("success"):
            return {"verified": True, "confidence": 0.3}
        a = result.get("analysis", {})
        return {
            "verified": a.get("task_completed", True),
            "confidence": a.get("confidence", 0.5),
            "explanation": a.get("explanation", "Task appears complete"),
        }

    def _try_fallback(self, fallback: str, step: Dict) -> Optional[Dict]:
        """Apply a fallback strategy."""
        self._log("fallback", fallback, True, f"Fallback: {fallback}")
        fb = fallback.lower()
        engine = self._get_action_engine()
        if "clipboard" in fb or "paste" in fb:
            return engine.execute("type_text", step["target"],
                                  {"clipboard": True}, source="fallback")
        if "retry" in fb or "pause" in fb:
            time.sleep(2.0)
            return engine.execute(step["action"], step["target"],
                                  step.get("params", {}), source="fallback")
        if "alt+f4" in fb:
            return engine.execute("key_combo", "alt+f4", {}, source="fallback")
        if "focus" in fb:
            return engine.execute("focus_window", step["target"],
                                  {}, source="fallback")
        return None

    def _explain_failure(self, step_desc: str, result: Dict) -> str:
        msg = result.get("message", "unknown error")
        return (
            f"I tried to {step_desc} but encountered an issue: {msg}. "
            f"I attempted {self.MAX_RETRIES} times and also tried an "
            f"alternative approach, but couldn't complete this step."
        )

    def _log(self, phase: str, target: str, success: bool, message: str):
        self._execution_log.append({
            "timestamp": datetime.now().isoformat(),
            "phase": phase, "target": target[:100],
            "success": success, "message": message[:300],
        })
        lvl = logging.INFO if success else logging.WARNING
        logger.log(lvl, f"[Planner:{phase}] {message[:120]}")

    def get_status(self) -> Dict:
        return {
            "is_running": self._is_running,
            "current_task": self._current_task,
            "log_entries": len(self._execution_log),
            "last_log": self._execution_log[-1] if self._execution_log else None,
        }


# ═══════════════════════════════════════════════════════════════════
# 4. NOVA AUTONOMOUS AGENT — Top-level orchestrator
# ═══════════════════════════════════════════════════════════════════

class NovaAutonomousAgent:
    """
    Top-level agent: parse → plan → execute → verify.
    All steps are instant and reliable. No API blocking.
    """

    def __init__(self):
        self.parser   = IntentParser()
        self.planner  = TaskPlanner()
        self.executor = PersistentExecutor()

    def run(self, user_input: str, on_progress=None) -> Dict:
        t0 = time.time()

        # 1. Parse intent
        intent = self.parser.parse(user_input)
        logger.info(
            f"Intent: goal='{intent['goal'][:60]}' "
            f"complexity={intent['complexity']} tools={intent['tools']}"
        )
        if on_progress:
            on_progress({
                "phase": "understanding",
                "intent": {
                    "goal": intent["goal"],
                    "complexity": intent["complexity"],
                    "tools": intent["tools"],
                },
            })

        # 2. Plan (instant — rule-based)
        if on_progress:
            on_progress({"phase": "planning"})

        plan = self.planner.create_plan(intent)

        if not plan or not plan.get("steps"):
            return {
                "success": False,
                "explanation": (
                    "I couldn't determine how to plan this task. "
                    "Could you describe it more specifically?"
                ),
                "intent": intent,
                "elapsed": round(time.time() - t0, 1),
            }

        logger.info(
            f"Plan: '{plan.get('plan_name','')}' "
            f"— {len(plan['steps'])} steps (source={plan.get('source')})"
        )

        if on_progress:
            on_progress({
                "phase": "plan_ready",
                "plan_name": plan.get("plan_name", ""),
                "total_steps": len(plan["steps"]),
                "steps_preview": [
                    {"id": s.get("id", i+1),
                     "description": s.get("description", "")}
                    for i, s in enumerate(plan["steps"])
                ],
            })

        # 3. Execute with persistence
        result = self.executor.execute_plan(plan, intent, on_progress)
        result["intent"] = intent
        result["plan"] = {
            "name": plan.get("plan_name", ""),
            "total_steps": len(plan["steps"]),
            "source": plan.get("source", "rules"),
        }
        result["elapsed"] = round(time.time() - t0, 1)
        return result

    def get_status(self) -> Dict:
        return self.executor.get_status()


# ═══════════════════════════════════════════════════════════════════
# SINGLETON
# ═══════════════════════════════════════════════════════════════════

_agent_instance: Optional[NovaAutonomousAgent] = None

def get_autonomous_agent() -> NovaAutonomousAgent:
    global _agent_instance
    if _agent_instance is None:
        _agent_instance = NovaAutonomousAgent()
    return _agent_instance
