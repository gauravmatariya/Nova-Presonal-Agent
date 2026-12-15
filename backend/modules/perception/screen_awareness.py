"""
NOVA Omniscient Screen Awareness Engine — Phase 3
═══════════════════════════════════════════════════════════════════
Provides continuous, layered, progressive screen awareness:
  Layer 1: Direct Win32 / Process State (0.01ms - 2ms)
  Layer 2: Window Hierarchy & Active Window State (2ms - 5ms)
  Layer 3: Visual Frame Perceptual Hash & Diff Trigger (10ms - 20ms)
  Layer 4: Deep Vision AI Analysis (triggered only when change/verification occurs)

Ensures zero waste: Does NOT blindly run heavy multimodal LLMs every frame.
Connects with WorldStateModel and TaskSession for continuous task awareness.
"""

import os
import io
import time
import hashlib
import logging
from typing import Optional, Dict, List, Any, Tuple
from dataclasses import dataclass, field

from modules.contracts import WorldStateModel, StateConfidence, SessionManager
from modules.screen_agent import ScreenCapture, VisionAnalyzer

logger = logging.getLogger("nova.screen_awareness")


@dataclass
class ScreenObservation:
    timestamp: float = field(default_factory=time.time)
    active_window: str = ""
    visible_windows: List[str] = field(default_factory=list)
    visual_hash: str = ""
    has_popup: bool = False
    popup_title: Optional[str] = None
    has_error: bool = False
    error_message: Optional[str] = None
    confidence: StateConfidence = StateConfidence.HIGH
    screenshot_path: Optional[str] = None
    change_detected: bool = False
    diff_summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "active_window": self.active_window,
            "visible_windows_count": len(self.visible_windows),
            "visible_windows": self.visible_windows[:10],
            "visual_hash": self.visual_hash,
            "has_popup": self.has_popup,
            "popup_title": self.popup_title,
            "has_error": self.has_error,
            "error_message": self.error_message,
            "confidence": self.confidence.value,
            "change_detected": self.change_detected,
            "diff_summary": self.diff_summary,
            "screenshot_path": self.screenshot_path,
        }


class ScreenAwarenessEngine:
    """
    Authoritative layered screen observation subsystem.
    Balances ultra-low latency with deep visual understanding.
    """

    def __init__(self):
        self.capture = ScreenCapture()
        self.vision = VisionAnalyzer()
        self._last_observation: Optional[ScreenObservation] = None
        self._last_frame_hash: str = ""
        self._task_monitoring_active: bool = False
        self._popup_keywords = [
            "save as", "confirm", "warning", "error", "alert", "security",
            "permission", "conflict", "failed to save", "replace", "overwrite",
            "user account control", "not responding", "crash"
        ]
        logger.info("[SCREEN_AWARENESS] Omniscient Screen Awareness Engine initialized")

    def observe(self, force_capture: bool = False, force_ai: bool = False,
                context_prompt: str = "") -> ScreenObservation:
        """
        Progressive observation:
        1. Query active and visible windows (direct OS layer).
        2. Detect modal popups or error dialogs.
        3. If task active or forced, capture screen and compute perceptual hash.
        4. If visual diff detected or force_ai requested, invoke VisionAnalyzer.
        """
        t0 = time.time()
        obs = ScreenObservation(timestamp=t0)

        # ── Layer 1 & 2: Direct OS Window & Title State ──
        try:
            from modules.automation import get_automation_engine
            wm = get_automation_engine().windows
            active_win = wm.get_active_window() or ""
            windows = wm.list_windows()
            win_titles = [w.get("title", "") for w in windows if w.get("title")]

            obs.active_window = active_win
            obs.visible_windows = win_titles

            # Check for popups/dialogs in visible titles
            for t in win_titles:
                t_low = t.lower()
                for kw in self._popup_keywords:
                    if kw in t_low:
                        obs.has_popup = True
                        obs.popup_title = t
                        if "error" in kw or "failed" in kw or "crash" in kw or "conflict" in kw:
                            obs.has_error = True
                            obs.error_message = t
                        break
                if obs.has_popup:
                    break
        except Exception as e:
            logger.debug(f"Direct window query error: {e}")

        # ── Layer 3: Visual Frame & Perceptual Diff ──
        should_capture = force_capture or force_ai or self._task_monitoring_active or obs.has_popup
        if should_capture and self.capture.available:
            try:
                cap_res = self.capture.capture(quality=50)
                if cap_res.get("success"):
                    obs.screenshot_path = cap_res.get("path")
                    b64 = cap_res.get("base64", "")
                    frame_hash = hashlib.md5(b64[:2048].encode("utf-8")).hexdigest()
                    obs.visual_hash = frame_hash

                    if self._last_frame_hash and self._last_frame_hash != frame_hash:
                        obs.change_detected = True
                        obs.diff_summary = "Visual screen contents altered"
                    elif self._last_observation and self._last_observation.active_window != obs.active_window:
                        obs.change_detected = True
                        obs.diff_summary = f"Foreground window changed from '{self._last_observation.active_window}' to '{obs.active_window}'"
                    else:
                        obs.change_detected = False

                    self._last_frame_hash = frame_hash

                    # ── Layer 4: Deep Vision AI (only when change detected or explicitly forced) ──
                    if (force_ai or (obs.change_detected and obs.has_error)) and self.vision.available:
                        prompt = context_prompt or "Analyze visible dialogs, errors, or application state."
                        v_res = self.vision.analyze(b64, prompt=prompt)
                        if v_res.get("success"):
                            analysis = v_res.get("analysis", {})
                            errors = analysis.get("errors_detected", [])
                            if errors:
                                obs.has_error = True
                                obs.error_message = "; ".join(errors)
                            obs.diff_summary += f" | AI Vision: {analysis.get('screen_state', '')}"
            except Exception as e:
                logger.debug(f"Visual capture layer error: {e}")

        self._last_observation = obs
        return obs

    def start_task_observation(self):
        """Activates continuous task observation mode during autonomous multi-step execution."""
        self._task_monitoring_active = True
        logger.info("[SCREEN_AWARENESS] Task-awareness mode activated")

    def stop_task_observation(self):
        """Returns to lightweight idle observation mode."""
        self._task_monitoring_active = False
        logger.info("[SCREEN_AWARENESS] Task-awareness mode deactivated")

    def detect_user_intervention(self, expected_window: Optional[str] = None) -> Tuple[bool, str]:
        """
        Determines if the user manually interacted with the computer
        (e.g., switched active window or closed expected application).
        """
        obs = self.observe(force_capture=False)
        if expected_window and obs.active_window:
            exp_low = expected_window.lower()
            act_low = obs.active_window.lower()
            if exp_low not in act_low and act_low not in exp_low:
                return True, f"User switched active window to '{obs.active_window}' (expected '{expected_window}')"

        if obs.has_popup and ("save" in (obs.popup_title or "").lower() or "confirm" in (obs.popup_title or "").lower()):
            return True, f"Modal dialog appeared: '{obs.popup_title}'"

        return False, ""


# Singleton
_screen_awareness_instance: Optional[ScreenAwarenessEngine] = None

def get_screen_awareness_engine() -> ScreenAwarenessEngine:
    global _screen_awareness_instance
    if _screen_awareness_instance is None:
        _screen_awareness_instance = ScreenAwarenessEngine()
    return _screen_awareness_instance
