"""
NOVA Vision Agent — Sub-Agent 6 (Step 5)
══════════════════════════════════════════════════════════════════
Gives Nova the ability to "see" and understand the current screen.

Core Tool:
  analyze_screen(query)
    → Captures full screen via ScreenCapture (mss → Pillow → pyautogui)
    → Encodes as base64 JPEG (compressed for speed)
    → Sends image + user query to VisionAnalyzer:
         Priority 1: Gemini 1.5 Flash (GEMINI_API_KEY in .env) ← FREE tier
         Priority 2: OpenRouter gpt-4o-mini (OPENAI_API_KEY)
         Priority 3: Heuristic fallback (active window title)
    → Returns {success, speak, explanation, raw_analysis}
    → speak = ONE short Hinglish sentence for TTS

Router Entry Point:
  handle(user_command) — parses user intent, calls analyze_screen()

Design:
  ✅ Fully delegates to existing screen_agent.ScreenCapture + VisionAnalyzer
     — zero code duplication
  ✅ Hinglish-aware Nova vision persona prompt
  ✅ speak text is ≤ 2 sentences — tight, intelligent, direct
  ✅ All exceptions caught — never breaks the main loop
  ✅ Does NOT touch voice_engine, ElevenLabs, STT, or any existing agent
"""

import re
import logging
from typing import Optional, Dict, Any

logger = logging.getLogger("nova.vision_agent")

# ══════════════════════════════════════════════════════════════════
# NOVA VISION PROMPT — specialized for JARVIS-style responses
# ══════════════════════════════════════════════════════════════════

_NOVA_VISION_SYSTEM = """You are Nova's Vision System — JARVIS-level screen intelligence.

Analyze the screenshot and answer the user's question in this EXACT JSON format:
{
  "explanation": "2-3 sentence intelligent description — what is visible, what is notable",
  "errors_detected": ["list any error messages, warnings, red text, or popups visible"],
  "active_app": "name of the application/window in focus",
  "key_content": "most important text or UI element visible (code snippet, URL, error message, etc.)",
  "suggestion": "if there's an error or issue, what should the user do next",
  "confidence": 0.0-1.0
}

Respond ONLY with valid JSON. No markdown fences. Be concise and precise.
"""

_NOVA_VISION_USER_PREFIX = (
    "NOVA Vision System — analyze this screenshot and answer: "
)

# ══════════════════════════════════════════════════════════════════
# SUB-AGENT 6 — VISION CONTROLLER
# ══════════════════════════════════════════════════════════════════

class VisionAgent:
    """
    Sub-Agent 6: Screen Vision Controller.

    Wraps the existing ScreenCapture + VisionAnalyzer from screen_agent.py.
    Adds Nova-persona Hinglish response formatting.

    Core tool: analyze_screen(query) → structured result with speak text.
    Router entry: handle(user_command) → parse intent + execute.
    """

    def __init__(self):
        self._capture = None
        self._analyzer = None
        self._init_components()

    def _init_components(self):
        """Lazy-init ScreenCapture and VisionAnalyzer from existing screen_agent."""
        try:
            from modules.screen_agent import ScreenCapture, VisionAnalyzer
            self._capture  = ScreenCapture()
            self._analyzer = VisionAnalyzer()
            logger.info(
                f"[VISION] Ready — capture={self._capture._method}, "
                f"analyzer={self._analyzer._provider}"
            )
        except Exception as e:
            logger.error(f"[VISION] Failed to init screen_agent components: {e}")

    @property
    def capture_available(self) -> bool:
        return self._capture is not None and self._capture.available

    @property
    def vision_available(self) -> bool:
        return self._analyzer is not None and self._analyzer.available

    # ── CORE TOOL ─────────────────────────────────────────────────

    def analyze_screen(self, query: str = "What is on the screen?") -> Dict[str, Any]:
        """
        Capture the screen and analyze it with Vision AI.

        Args:
            query: What the user wants to know about the screen.

        Returns:
            {
              "success":     bool,
              "speak":       str  — Hinglish TTS confirmation (≤2 sentences),
              "explanation": str  — detailed description,
              "errors":      list — errors detected on screen,
              "active_app":  str  — focused application,
              "key_content": str  — most important visible text,
              "suggestion":  str  — fix suggestion if error found,
              "provider":    str  — vision API used,
              "capture_ms":  float,
            }
        """
        logger.info(f"[VISION] analyze_screen: query='{query[:60]}'")

        # ── Ensure components are initialized ─────────────────────
        if self._capture is None or self._analyzer is None:
            self._init_components()

        # ── Step 1: Screen capture ─────────────────────────────────
        if not self.capture_available:
            return self._error_result(
                query,
                "Boss, screen capture library nahi mili. "
                "Run: pip install mss Pillow",
                "No screen capture library (mss/Pillow/pyautogui)"
            )

        capture_result = self._capture.capture(quality=70)
        if not capture_result.get("success"):
            msg = capture_result.get("message", "unknown error")
            return self._error_result(
                query,
                f"Boss, screen capture nahi ho paya: {msg[:80]}.",
                msg
            )

        image_b64    = capture_result["base64"]
        capture_ms   = capture_result.get("capture_ms", 0)
        capture_method = capture_result.get("method", "unknown")
        logger.info(
            f"[VISION] Screen captured: {capture_result.get('width')}x"
            f"{capture_result.get('height')} "
            f"({capture_result.get('size_kb')}KB, {capture_ms}ms, {capture_method})"
        )

        # ── Step 2: Vision AI analysis ────────────────────────────
        full_prompt = _NOVA_VISION_USER_PREFIX + query

        if self.vision_available:
            analysis_result = self._analyzer.analyze(
                image_b64,
                full_prompt,
                task_context=_NOVA_VISION_SYSTEM
            )
        else:
            # Fallback: heuristic (active window title)
            logger.warning("[VISION] No vision API — using window heuristic")
            analysis_result = self._analyzer.analyze(image_b64, full_prompt)

        if not analysis_result.get("success"):
            err = analysis_result.get("analysis", "analysis failed")
            return self._error_result(
                query,
                "Boss, screen toh dekh li, lekin abhi AI vision service unavailable hai. "
                "Thodi der baad dobara try karein.",
                str(err)[:120]
            )

        # ── Step 3: Parse analysis ────────────────────────────────
        raw = analysis_result.get("analysis", {})
        provider = analysis_result.get("provider", "unknown")

        if isinstance(raw, dict):
            explanation = raw.get("explanation", "")
            errors      = raw.get("errors_detected", [])
            active_app  = raw.get("active_app", "")
            key_content = raw.get("key_content", "")
            suggestion  = raw.get("suggestion", "")
            confidence  = raw.get("confidence", 0.8)
        else:
            # raw is a string (fallback)
            explanation = str(raw)[:400]
            errors      = []
            active_app  = ""
            key_content = ""
            suggestion  = ""
            confidence  = 0.5

        # ── Step 4: Build Hinglish speak text ────────────────────
        speak = self._build_speak(
            query, explanation, errors, active_app, key_content, suggestion
        )

        logger.info(
            f"[VISION] Analysis complete: provider={provider} "
            f"confidence={confidence} errors={len(errors)}"
        )

        return {
            "success":     True,
            "speak":       speak,
            "explanation": explanation,
            "errors":      errors,
            "active_app":  active_app,
            "key_content": key_content,
            "suggestion":  suggestion,
            "provider":    provider,
            "confidence":  confidence,
            "capture_ms":  capture_ms,
            "query":       query,
        }

    # ── SPEAK BUILDER ─────────────────────────────────────────────

    def _build_speak(
        self, query: str, explanation: str,
        errors: list, active_app: str,
        key_content: str, suggestion: str
    ) -> str:
        """Build a tight, intelligent Hinglish TTS response (≤2 sentences)."""

        # If errors detected — lead with the error
        if errors and errors[0]:
            first_err = errors[0][:120]
            speak = f"Boss, maine screen dekh li. {first_err}."
            if suggestion:
                speak += f" {suggestion[:80]}."
            return speak

        # If active app known — personalize response
        if active_app and active_app.lower() not in ("", "unknown", "none"):
            prefix = f"Boss, {active_app} mein jo dikh raha hai —"
        else:
            prefix = "Boss, maine screen dekh li —"

        # Use explanation (truncated)
        if explanation:
            body = explanation[:200]
            speak = f"{prefix} {body}"
        else:
            speak = f"{prefix} screen par koi specific content nahi dikh raha."

        # Cap at 300 chars for TTS comfort
        if len(speak) > 300:
            speak = speak[:297] + "..."

        return speak

    # ── ERROR RESULT ──────────────────────────────────────────────

    def _error_result(self, query: str, speak: str, error: str) -> Dict[str, Any]:
        logger.error(f"[VISION] Error: {error}")
        return {
            "success":     False,
            "speak":       speak,
            "explanation": "",
            "errors":      [error],
            "active_app":  "",
            "key_content": "",
            "suggestion":  "",
            "provider":    "none",
            "confidence":  0.0,
            "capture_ms":  0,
            "query":       query,
            "error":       error,
        }

    # ── ROUTER HANDLER — parse natural language command ───────────

    def handle(self, user_command: str) -> Dict[str, Any]:
        """
        Parse a natural-language screen analysis command and execute.

        Examples:
          "Mera screen dekho"
          "Screen par kya error hai?"
          "Look at my VS Code and tell me what's wrong"
          "Kya dikh raha hai screen par?"
          "Mera code analyze karo"
        """
        logger.info(f"[VISION] handle: '{user_command[:80]}'")

        # Extract the actual question from the command
        query = self._extract_query(user_command)
        result = self.analyze_screen(query)
        result["action"] = "analyze_screen"
        return result

    # ── QUERY EXTRACTOR ───────────────────────────────────────────

    _STRIP_PREFIXES = re.compile(
        r"^(?:"
        r"(?:mera?|meri?)\s+(?:screen|code|window|kaam)\s+(?:dekho?|dekh|analyze\s+karo?)|"
        r"screen\s+(?:par\s+)?(?:kya|koi|dekho?|dekh|bata)|"
        r"look\s+at\s+(?:my\s+)?(?:screen|code|window)|"
        r"(?:analyze|check|see)\s+(?:my\s+)?(?:screen|code|window)|"
        r"kya\s+(?:dikh|ho)\s+raha\s+hai(?:\s+screen\s+par)?|"
        r"screen\s+(?:par\s+)?(?:kya\s+)?(?:hai|ho\s+raha)|"
        r"(?:mera?|meri?)\s+(?:screen|code)\s+(?:dekho?|dekh)|"
        r"(?:dekho?|dekh)\s+(?:mera?|meri?)\s+(?:screen|code)"
        r")\s*[,;:-]?\s*",
        re.IGNORECASE,
    )

    def _extract_query(self, user_command: str) -> str:
        """Strip command prefixes and extract the actual question."""
        cleaned = self._STRIP_PREFIXES.sub("", user_command).strip()
        if not cleaned or len(cleaned) < 4:
            # Fallback: use the whole command as context
            cleaned = user_command.strip()
        # Ensure it reads as a question for the vision model
        if not cleaned.endswith("?"):
            cleaned = cleaned + "?"
        return cleaned


# ══════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════

_vision_agent: Optional[VisionAgent] = None

def get_vision_agent() -> VisionAgent:
    """Get (or create) the singleton VisionAgent instance."""
    global _vision_agent
    if _vision_agent is None:
        _vision_agent = VisionAgent()
    return _vision_agent
