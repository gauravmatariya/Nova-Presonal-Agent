"""
NOVA Screen-Aware Autonomous Agent v1.0
═══════════════════════════════════════════════════════════════════
Captures screen, analyzes via vision AI, verifies task results,
detects errors, and self-corrects until success.

Loop: Execute → Capture → Analyze → Verify → (Retry if needed)
"""

import os
import io
import re
import time
import json
import base64
import logging
import platform
import threading
from datetime import datetime
from typing import Optional, Dict, List, Any
from pathlib import Path

logger = logging.getLogger("nova.screen_agent")

import os
_BACKEND_DIR = Path(os.environ.get("NOVA_USER_DATA", Path(__file__).resolve().parents[2]))
_SCREENSHOTS_DIR = _BACKEND_DIR / "screenshots"
_SCREENSHOTS_DIR.mkdir(exist_ok=True)

# Safety: max retries per step
MAX_RETRIES = 3
CAPTURE_DELAY = 1.0  # seconds after action before capture
ANALYSIS_TIMEOUT = 30


# ═══════════════════════════════════════════════════════════════════
# SCREEN CAPTURE — Fast, cross-platform screenshot
# ═══════════════════════════════════════════════════════════════════

class ScreenCapture:
    """Fast screen capture using mss (preferred) or pillow fallback."""

    def __init__(self):
        self._mss = None
        self._pil = None
        self._method = "none"
        # Try mss first (fastest)
        try:
            import mss
            self._mss = mss
            self._method = "mss"
            logger.info("ScreenCapture: using mss (fast)")
        except ImportError:
            pass
        # Fallback: pillow
        if not self._mss:
            try:
                from PIL import ImageGrab
                self._pil = ImageGrab
                self._method = "pillow"
                logger.info("ScreenCapture: using Pillow ImageGrab")
            except ImportError:
                logger.warning("ScreenCapture: no capture library! Install mss or Pillow")

    def capture(self, save_path: str = None, quality: int = 70) -> Dict:
        """Capture full screen. Returns {success, path, base64, width, height, ms}."""
        t0 = time.time()
        try:
            if self._method == "mss":
                return self._capture_mss(save_path, quality, t0)
            elif self._method == "pillow":
                return self._capture_pil(save_path, quality, t0)
            else:
                return {"success": False, "message": "No capture library installed. pip install mss"}
        except Exception as e:
            logger.error(f"Screen capture failed: {e}")
            return {"success": False, "message": str(e)}

    def _capture_mss(self, save_path, quality, t0):
        import mss
        from PIL import Image
        capture = mss.MSS if hasattr(mss, "MSS") else mss.mss
        with capture() as sct:
            monitor = sct.monitors[0]  # full virtual screen
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        if not save_path:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            save_path = str(_SCREENSHOTS_DIR / f"screen_{ts}.jpg")

        img.save(save_path, "JPEG", quality=quality)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        b64 = base64.b64encode(buf.getvalue()).decode()
        ms = (time.time() - t0) * 1000
        return {
            "success": True, "path": save_path,
            "base64": b64, "width": img.width, "height": img.height,
            "size_kb": round(len(buf.getvalue()) / 1024, 1),
            "capture_ms": round(ms, 1), "method": "mss",
        }

    def _capture_pil(self, save_path, quality, t0):
        from PIL import ImageGrab
        img = ImageGrab.grab()
        if not save_path:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            save_path = str(_SCREENSHOTS_DIR / f"screen_{ts}.jpg")
        img.save(save_path, "JPEG", quality=quality)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        b64 = base64.b64encode(buf.getvalue()).decode()
        ms = (time.time() - t0) * 1000
        return {
            "success": True, "path": save_path,
            "base64": b64, "width": img.width, "height": img.height,
            "size_kb": round(len(buf.getvalue()) / 1024, 1),
            "capture_ms": round(ms, 1), "method": "pillow",
        }

    @property
    def available(self):
        return self._method != "none"


# ═══════════════════════════════════════════════════════════════════
# VISION ANALYZER — AI-powered screen understanding
# ═══════════════════════════════════════════════════════════════════

class VisionAnalyzer:
    """Analyze screenshots using vision-capable LLMs (GPT-4o / Gemini)."""

    def __init__(self):
        managed = os.environ.get("NOVA_MANAGED_AI") == "1"
        self._openai_key = "" if managed else os.environ.get("OPENAI_API_KEY", "")
        self._gemini_key = "" if managed else os.environ.get("GEMINI_API_KEY", "")
        self._is_openrouter = self._openai_key.startswith("sk-or-")
        self._provider = "none"
        if self._openai_key:
            self._provider = "openrouter" if self._is_openrouter else "openai"
        elif self._gemini_key:
            self._provider = "gemini"
        logger.info(f"VisionAnalyzer: provider={self._provider}")

    def analyze(self, image_b64: str, prompt: str,
                task_context: str = "") -> Dict:
        """Send screenshot + prompt to vision AI. Returns {success, analysis, provider}."""
        full_prompt = self._build_prompt(prompt, task_context)
        try:
            if self._provider in ("openai", "openrouter"):
                return self._analyze_openai(image_b64, full_prompt)
            elif self._provider == "gemini":
                return self._analyze_gemini(image_b64, full_prompt)
            else:
                return self._analyze_fallback(prompt)
        except Exception as e:
            logger.error(f"Vision analysis failed: {e}")
            return {"success": False, "analysis": str(e), "provider": self._provider}

    def _build_prompt(self, prompt: str, task_context: str) -> str:
        base = (
            "You are NOVA's Vision System — an expert at analyzing screenshots.\n"
            "Analyze the screenshot and respond ONLY with valid JSON.\n"
            "JSON schema:\n"
            "{\n"
            '  "screen_state": "description of what is visible on screen",\n'
            '  "task_completed": true/false,\n'
            '  "confidence": 0.0-1.0,\n'
            '  "errors_detected": ["list of any errors/popups/issues visible"],\n'
            '  "ui_elements": ["key UI elements visible"],\n'
            '  "suggested_fix": "if task failed, suggest what to do next",\n'
            '  "explanation": "human-friendly explanation of what you see"\n'
            "}\n"
        )
        if task_context:
            base += f"\nTASK CONTEXT: {task_context}\n"
        base += f"\nQUESTION: {prompt}\n"
        return base

    def _analyze_openai(self, image_b64: str, prompt: str) -> Dict:
        import openai
        kwargs = {"api_key": self._openai_key}
        model = "openai/gpt-4o-mini"
        if self._is_openrouter:
            kwargs["base_url"] = "https://openrouter.ai/api/v1"
        else:
            model = "gpt-4o-mini"
        client = openai.OpenAI(**kwargs)
        resp = client.chat.completions.create(
            model=model,
            max_tokens=800,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/jpeg;base64,{image_b64}",
                        "detail": "low",
                    }},
                ],
            }],
        )
        raw = resp.choices[0].message.content
        parsed = self._parse_json(raw)
        return {"success": True, "analysis": parsed, "raw": raw, "provider": self._provider}

    def _analyze_gemini(self, image_b64: str, prompt: str) -> Dict:
        import google.generativeai as genai
        genai.configure(api_key=self._gemini_key)
        model = genai.GenerativeModel("gemini-1.5-flash")
        import PIL.Image
        img_bytes = base64.b64decode(image_b64)
        img = PIL.Image.open(io.BytesIO(img_bytes))
        resp = model.generate_content([prompt, img])
        raw = resp.text
        parsed = self._parse_json(raw)
        return {"success": True, "analysis": parsed, "raw": raw, "provider": "gemini"}

    def _analyze_fallback(self, prompt: str) -> Dict:
        """No vision API — use heuristic window-title check."""
        logger.warning("No vision API — using window-title heuristic")
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            active = wm.get_active_window()
            windows = [w["title"] for w in wm.list_windows() if w.get("visible")]
            return {
                "success": True,
                "analysis": {
                    "screen_state": f"Active window: {active}",
                    "task_completed": False,
                    "confidence": 0.3,
                    "errors_detected": [],
                    "ui_elements": windows[:10],
                    "suggested_fix": "Using local screen context without cloud vision service",
                    "explanation": f"Currently showing: {active}",
                },
                "provider": "heuristic",
            }
        except Exception:
            return {
                "success": False,
                "analysis": {"task_completed": False, "confidence": 0},
                "provider": "none",
            }

    def _parse_json(self, raw: str) -> Dict:
        """Extract JSON from LLM response (handles markdown fences)."""
        # Strip markdown code fences
        clean = re.sub(r"```(?:json)?\s*", "", raw).strip().rstrip("`")
        try:
            return json.loads(clean)
        except json.JSONDecodeError:
            # Try to find JSON object in the text
            match = re.search(r"\{.*\}", clean, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group())
                except json.JSONDecodeError:
                    pass
            return {
                "screen_state": clean[:200],
                "task_completed": False,
                "confidence": 0.2,
                "errors_detected": [],
                "explanation": clean[:300],
            }

    @property
    def available(self):
        return self._provider != "none"


# ═══════════════════════════════════════════════════════════════════
# AUTONOMOUS EXECUTOR — The self-correcting execution loop
# ═══════════════════════════════════════════════════════════════════

class AutonomousExecutor:
    """
    Execute → Capture → Analyze → Verify → Retry loop.
    The core of NOVA's screen-aware autonomous intelligence.
    """

    def __init__(self):
        self.capture = ScreenCapture()
        self.vision = VisionAnalyzer()
        self._action_engine = None
        self._brain = None
        self._lock = threading.Lock()
        self._execution_log: List[Dict] = []

    def _get_engine(self):
        if not self._action_engine:
            from modules.action_engine import get_action_engine
            self._action_engine = get_action_engine()
        return self._action_engine

    def _get_brain(self):
        if not self._brain:
            from modules.brain import get_brain
            self._brain = get_brain()
        return self._brain

    def execute_task(self, task: str, steps: List[Dict] = None,
                     max_retries: int = MAX_RETRIES,
                     on_progress=None) -> Dict:
        """
        Execute a full task with screen verification and self-correction.

        Args:
            task: Natural language description ("open Chrome")
            steps: Optional pre-built step list. If None, AI plans them.
            max_retries: Max retries per step
            on_progress: Callback(step_info) for live updates

        Returns: {success, steps_completed, total_steps, log, explanation}
        """
        with self._lock:
            self._execution_log = []
            start_time = time.time()

            self._log_step("start", task, True, f"Starting task: {task}")
            if on_progress:
                on_progress({"phase": "planning", "task": task})

            # Step 1: Plan steps (if not provided)
            if not steps:
                steps = self._plan_steps(task)
                if not steps:
                    return self._fail("Could not plan steps for this task", task)
                self._log_step("plan", task, True,
                               f"Planned {len(steps)} steps")

            if on_progress:
                on_progress({"phase": "executing", "total_steps": len(steps)})

            # Step 2: Execute each step with verify-retry loop
            results = []
            for i, step in enumerate(steps):
                step_result = self._execute_step_with_verification(
                    step, i + 1, len(steps), task, max_retries, on_progress
                )
                results.append(step_result)

                if not step_result.get("success"):
                    elapsed = round(time.time() - start_time, 1)
                    explanation = self._build_explanation(task, results, False)
                    return {
                        "success": False,
                        "steps_completed": i,
                        "total_steps": len(steps),
                        "failed_step": i + 1,
                        "results": results,
                        "log": self._execution_log,
                        "explanation": explanation,
                        "elapsed_seconds": elapsed,
                    }

            # Step 3: Final verification
            final = self._final_verify(task, on_progress)
            elapsed = round(time.time() - start_time, 1)
            explanation = self._build_explanation(task, results, final.get("verified", True))

            return {
                "success": True,
                "steps_completed": len(steps),
                "total_steps": len(steps),
                "results": results,
                "final_verification": final,
                "log": self._execution_log,
                "explanation": explanation,
                "elapsed_seconds": elapsed,
            }

    def _execute_step_with_verification(self, step: Dict, step_num: int,
                                         total: int, task: str,
                                         max_retries: int, on_progress) -> Dict:
        """Execute one step, verify via screen, retry if failed."""
        action = step.get("action", "")
        target = step.get("target", "")
        params = step.get("params", {})
        verify_query = step.get("verify", "")
        delay = step.get("delay_after", CAPTURE_DELAY)

        for attempt in range(1, max_retries + 1):
            if on_progress:
                on_progress({
                    "phase": "executing_step",
                    "step": step_num, "total": total,
                    "action": action, "target": target,
                    "attempt": attempt,
                })

            # Execute the action
            t0 = time.time()
            engine = self._get_engine()
            result = engine.execute(action, target, params, source="autonomous")
            exec_ms = round((time.time() - t0) * 1000, 1)

            self._log_step(
                f"step_{step_num}_attempt_{attempt}", f"{action}:{target}",
                result.get("success", False),
                result.get("message", ""),
                exec_ms=exec_ms,
            )

            if not result.get("success"):
                if attempt < max_retries:
                    self._log_step(f"retry_{step_num}", target, False,
                                   f"Action failed, retrying ({attempt}/{max_retries})...")
                    time.sleep(0.5)
                    continue
                return {**result, "step": step_num, "attempts": attempt, "verified": False}

            # Wait for UI to settle
            time.sleep(delay)

            # Screen verification (if vision is available and verify query exists)
            if self.capture.available and verify_query:
                verified = self._verify_step(
                    step_num, action, target, verify_query, task, on_progress
                )
                if verified["verified"]:
                    self._log_step(f"verify_{step_num}", target, True,
                                   f"Verified: {verified.get('explanation', 'OK')}")
                    return {**result, "step": step_num, "attempts": attempt,
                            "verified": True, "verification": verified}
                else:
                    # Verification failed — check if we should retry
                    fix = verified.get("suggested_fix", "")
                    self._log_step(f"verify_fail_{step_num}", target, False,
                                   f"Verify failed: {verified.get('explanation', '')}. Fix: {fix}")
                    if attempt < max_retries:
                        # Try the suggested fix if available
                        if fix and self._try_fix(fix, step_num, on_progress):
                            continue
                        time.sleep(0.5)
                        continue
                    return {**result, "step": step_num, "attempts": attempt,
                            "verified": False, "verification": verified}
            else:
                # No vision — trust the action result
                return {**result, "step": step_num, "attempts": attempt,
                        "verified": None}

        return {"success": False, "step": step_num, "attempts": max_retries,
                "message": "Max retries exceeded", "verified": False}

    def _verify_step(self, step_num, action, target, verify_query,
                     task, on_progress) -> Dict:
        """Capture screen and verify step completion via vision AI."""
        if on_progress:
            on_progress({"phase": "verifying", "step": step_num})

        cap = self.capture.capture()
        if not cap.get("success"):
            return {"verified": False, "explanation": "Screen capture failed"}

        if not self.vision.available:
            # Heuristic: check window titles
            return self._heuristic_verify(action, target)

        prompt = (
            f"Was this action successful: '{action}' on '{target}'?\n"
            f"Verification check: {verify_query}"
        )
        result = self.vision.analyze(
            cap["base64"], prompt, task_context=task
        )
        if not result.get("success"):
            # Vision API failed — fall back to heuristic
            logger.warning("Vision API failed, falling back to heuristic verify")
            return self._heuristic_verify(action, target)

        analysis = result.get("analysis", {})
        return {
            "verified": analysis.get("task_completed", False),
            "confidence": analysis.get("confidence", 0),
            "explanation": analysis.get("explanation", ""),
            "errors": analysis.get("errors_detected", []),
            "suggested_fix": analysis.get("suggested_fix", ""),
            "screen_state": analysis.get("screen_state", ""),
        }

    def _heuristic_verify(self, action, target) -> Dict:
        """Simple window-title based verification (no vision API)."""
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            if action == "open_app":
                if wm.is_window_open(target):
                    return {"verified": True, "confidence": 0.8,
                            "explanation": f"Window '{target}' is visible"}
                return {"verified": False, "confidence": 0.6,
                        "explanation": f"Window '{target}' not found",
                        "suggested_fix": f"retry opening {target}"}
            elif action == "focus_window":
                active = wm.get_active_window() or ""
                if target.lower() in active.lower():
                    return {"verified": True, "confidence": 0.8,
                            "explanation": f"'{target}' is focused"}
                return {"verified": False, "confidence": 0.5,
                        "explanation": f"Active window is '{active}', not '{target}'"}
            return {"verified": True, "confidence": 0.4,
                    "explanation": "No specific verification available"}
        except Exception:
            return {"verified": True, "confidence": 0.3,
                    "explanation": "Heuristic check unavailable"}

    def _try_fix(self, fix_suggestion: str, step_num: int, on_progress) -> bool:
        """Attempt to apply a suggested fix from vision analysis."""
        self._log_step(f"fix_{step_num}", fix_suggestion, True,
                       f"Attempting fix: {fix_suggestion}")
        # Parse simple fix suggestions
        fix_lower = fix_suggestion.lower()
        engine = self._get_engine()
        if "retry" in fix_lower and "open" in fix_lower:
            # Extract app name and retry open
            return True  # Signal caller to retry the same step
        elif "focus" in fix_lower or "refocus" in fix_lower:
            engine.execute("focus_window", fix_suggestion.split(":")[-1].strip()
                           if ":" in fix_suggestion else "", source="autonomous")
            time.sleep(0.5)
            return True
        elif "click" in fix_lower:
            return True  # Retry
        return False  # Can't parse fix

    def _final_verify(self, task: str, on_progress) -> Dict:
        """Final screen capture and verification after all steps complete."""
        if on_progress:
            on_progress({"phase": "final_verification"})

        if not self.capture.available:
            return {"verified": True, "confidence": 0.5,
                    "explanation": "No screen capture — assuming success"}

        cap = self.capture.capture()
        if not cap.get("success"):
            return {"verified": True, "confidence": 0.4,
                    "explanation": "Final capture failed — assuming success"}

        if not self.vision.available:
            return self._heuristic_final_verify(task)

        prompt = f"Has this task been fully completed: '{task}'? Check the screen carefully."
        result = self.vision.analyze(cap["base64"], prompt, task_context=task)
        if not result.get("success"):
            return self._heuristic_final_verify(task)

        analysis = result.get("analysis", {})
        return {
            "verified": analysis.get("task_completed", True),
            "confidence": analysis.get("confidence", 0.5),
            "explanation": analysis.get("explanation", "Task appears complete"),
            "errors": analysis.get("errors_detected", []),
        }

    def _heuristic_final_verify(self, task: str) -> Dict:
        """Final verify without vision — use window manager and active system state."""
        try:
            from modules.automation import WindowManager
            wm = WindowManager()
            active = wm.get_active_window()
            if active:
                return {
                    "verified": True,
                    "confidence": 0.7,
                    "explanation": f"Active window confirmed: {active}"
                }
            return {
                "verified": False,
                "confidence": 0.0,
                "explanation": "No active application window detected on screen."
            }
        except Exception as e:
            return {
                "verified": False,
                "confidence": 0.0,
                "explanation": f"Window state verification failed: {e}"
            }

    def _plan_steps(self, task: str) -> List[Dict]:
        """Use AI brain to decompose task into executable steps."""
        prompt = (
            "You are NOVA's Task Planner. Convert this task into a JSON array of steps.\n"
            "Each step: {\"action\": str, \"target\": str, \"params\": {}, "
            "\"verify\": str, \"delay_after\": float}\n"
            "Available actions: open_app, close_app, type_text, key_press, "
            "key_combo, open_url, search_web, open_folder, focus_window, "
            "mouse_click\n"
            "The 'verify' field describes what to check on screen after this step.\n"
            "Respond ONLY with the JSON array, no other text.\n"
            f"\nTASK: {task}"
        )
        try:
            brain = self._get_brain()
            raw = brain.chat(
                [{"role": "user", "content": prompt}],
                system_prompt="You are a task planning engine. Output only valid JSON arrays."
            )
            if not raw:
                return self._fallback_plan(task)
            clean = re.sub(r"```(?:json)?\s*", "", raw).strip().rstrip("`")
            match = re.search(r"\[.*\]", clean, re.DOTALL)
            if match:
                steps = json.loads(match.group())
                if isinstance(steps, list) and len(steps) > 0:
                    logger.info(f"AI planned {len(steps)} steps for: {task}")
                    return steps
            return self._fallback_plan(task)
        except Exception as e:
            logger.warning(f"AI planning failed: {e}")
            return self._fallback_plan(task)

    def _fallback_plan(self, task: str) -> List[Dict]:
        """Rule-based step planning when AI planning fails."""
        t = task.lower().strip()
        # Common patterns
        if any(k in t for k in ["open ", "launch ", "start "]):
            app = t.replace("open ", "").replace("launch ", "").replace("start ", "").strip()
            return [
                {"action": "open_app", "target": app,
                 "verify": f"Is {app} window visible?", "delay_after": 2.0},
            ]
        if "close " in t:
            app = t.replace("close ", "").strip()
            return [
                {"action": "close_app", "target": app,
                 "verify": f"Is {app} window gone?", "delay_after": 1.0},
            ]
        if "search " in t or "google " in t:
            query = t.replace("search ", "").replace("google ", "").replace("for ", "").strip()
            return [
                {"action": "search_web", "target": query,
                 "verify": "Are search results visible?", "delay_after": 2.0},
            ]
        if "type " in t or "write " in t:
            text = t.replace("type ", "").replace("write ", "").strip()
            return [
                {"action": "type_text", "target": text,
                 "verify": "Was the text typed?", "delay_after": 0.5},
            ]
        return []

    def _build_explanation(self, task: str, results: List, success: bool) -> str:
        """Build human-friendly explanation of what happened."""
        if success:
            steps_desc = ", ".join(
                f"{r.get('action', '?')} {r.get('target', '')}"
                for r in results if r.get("success")
            )
            return f"Task completed successfully. Steps: {steps_desc}"
        else:
            failed = [r for r in results if not r.get("success")]
            if failed:
                last = failed[-1]
                msg = last.get("message", "unknown error")
                action = last.get("action", "?")
                target = last.get("target", "?")
                return (f"I tried to {action} '{target}' but it failed: {msg}. "
                        f"I attempted {last.get('attempts', 1)} times.")
            return f"Task '{task}' could not be completed."

    def _log_step(self, phase: str, target: str, success: bool,
                  message: str, exec_ms: float = 0):
        entry = {
            "timestamp": datetime.now().isoformat(),
            "phase": phase, "target": target[:100],
            "success": success, "message": message[:300],
            "exec_ms": exec_ms,
        }
        self._execution_log.append(entry)
        level = logging.INFO if success else logging.WARNING
        logger.log(level, f"[{phase}] {target[:50]} → {'✓' if success else '✗'} {message[:80]}")

    def _fail(self, message: str, task: str) -> Dict:
        self._log_step("fail", task, False, message)
        return {
            "success": False, "steps_completed": 0, "total_steps": 0,
            "log": self._execution_log,
            "explanation": message,
        }

    # ── Quick-access methods ──────────────────────────────────────

    def capture_screen(self) -> Dict:
        """Just capture a screenshot (no analysis)."""
        return self.capture.capture()

    def analyze_screen(self, prompt: str = "What is on the screen?") -> Dict:
        """Capture + analyze the current screen."""
        cap = self.capture.capture()
        if not cap.get("success"):
            return {"success": False, "message": "Capture failed"}
        result = self.vision.analyze(cap["base64"], prompt)
        result["screenshot"] = {"path": cap.get("path"), "size_kb": cap.get("size_kb")}
        return result

    def get_log(self) -> List[Dict]:
        return list(self._execution_log)

    def status(self) -> Dict:
        return {
            "screen_capture": self.capture.available,
            "capture_method": self.capture._method,
            "vision_api": self.vision.available,
            "vision_provider": self.vision._provider,
            "ready": self.capture.available,
        }


# ── Singleton ──────────────────────────────────────────────────────

_instance: Optional[AutonomousExecutor] = None

def get_screen_agent() -> AutonomousExecutor:
    global _instance
    if _instance is None:
        _instance = AutonomousExecutor()
    return _instance
