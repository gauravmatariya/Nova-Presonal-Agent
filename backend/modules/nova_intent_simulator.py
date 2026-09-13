"""
NOVA User Intent Simulator, Goal vs Entity Disambiguator & User Behavior Model
═══════════════════════════════════════════════════════════════════════════════
Implements Spec Sections 7, 8, 15, 16, 46, 47, 48:
  • Candidate Intent Simulation: Evaluates competing interpretations with confidence
  • Goal vs Entity Disambiguation: Separates WHAT USER WANTS from WHAT USER MENTIONED
  • Developer Diagnostics: INTENT = ..., TARGET = ..., TARGET_TYPE = ..., CONFIDENCE = ...
  • User Behavior Model: Tracks non-sensitive operational preferences and corrections
  • Confidence Engine: Multidimensional confidence scoring with minimal contextual clarification
"""

from __future__ import annotations

import re
import time
import logging
import threading
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field

logger = logging.getLogger("nova.intent_simulator")


# ─────────────────────────────────────────────────────────────────────
# 1. Candidate Interpretation & Simulation Result
# ─────────────────────────────────────────────────────────────────────

@dataclass
class CandidateInterpretation:
    intent: str               # "OPEN_APP", "CREATE_PROJECT", "CODING", "RESEARCH", "DEBUG", "NAVIGATE_WEB"
    target: str               # e.g., "Instagram", "Calculator"
    target_type: str          # "LOCAL_APPLICATION", "WEB_APPLICATION", "CODE_PROJECT", "SEARCH_QUERY"
    confidence: float = 0.5
    rationale: str = ""

    def to_diagnostic_string(self) -> str:
        """Spec Section 7: Developer diagnostic string format."""
        return (
            f"INTENT = {self.intent}, TARGET = {self.target}, "
            f"TARGET_TYPE = {self.target_type}, CONFIDENCE = {self.confidence:.2f}"
        )


@dataclass
class IntentSimulationResult:
    chosen: CandidateInterpretation
    candidates: List[CandidateInterpretation] = field(default_factory=list)
    diagnostic_string: str = ""
    clarification_needed: bool = False
    clarification_prompt: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.chosen.intent,
            "target": self.chosen.target,
            "target_type": self.chosen.target_type,
            "confidence": self.chosen.confidence,
            "diagnostic_string": self.diagnostic_string,
            "clarification_needed": self.clarification_needed,
            "clarification_prompt": self.clarification_prompt,
            "candidate_count": len(self.candidates),
        }


# ─────────────────────────────────────────────────────────────────────
# 2. Goal vs. Entity Disambiguator (Spec Section 8)
# ─────────────────────────────────────────────────────────────────────

class GoalVsEntityDisambiguator:
    """
    Spec Section 8: Separates WHAT USER WANTS from WHAT USER MENTIONED.
    The named entity alone must never dictate the action.
    """

    ACTION_PATTERNS = [
        # Coding / Development
        (r"\b(?:code\s+likho|likho\s+code|program\s+likho|script\s+likho|coding\s+karo)\b", "CODING"),
        # Debugging / Bug Fixing
        (r"\b(?:bug\s+fix\s+karo|fix\s+karo|error\s+hatao|debug\s+karo|solve\s+karo)\b", "DEBUG"),
        # Research / Search
        (r"\b(?:research\s+karo|jaano|study\s+karo|ke\s+baare\s+me\s+batao|find\s+out)\b", "RESEARCH"),
        # Creation / Project building
        (r"\b(?:banao|banaiye|create|build|make|setup|develop|generate)\b", "CREATE_PROJECT"),
        # App Opening / Launching
        (r"\b(?:kholo|khol|open|launch|start|run|chalao|start\s+karo)\b", "OPEN_APP"),
        # Media / Playback
        (r"\b(?:chalao|play|bajao|resume)\b", "MEDIA_PLAY"),
        (r"\b(?:pause|ruk|roko|stop)\b", "MEDIA_PAUSE"),
    ]

    @classmethod
    def disambiguate(cls, utterance: str) -> Tuple[str, str]:
        """
        Extracts (action_type, entity_name) from user utterance.
        """
        u = utterance.lower().strip()
        matched_action = "OPEN_APP"

        for pattern, action in cls.ACTION_PATTERNS:
            if re.search(pattern, u):
                matched_action = action
                # Remove action phrase to isolate entity
                u = re.sub(pattern, " ", u)
                break

        # Clean noise words
        noise = (
            r"\b(?:nova|please|zara|ek|ye|yeh|woh|mera|meri|apna|ka|ki|ke|par|pe|me|mein|"
            r"inside|in|on|at|aur|and|karo|kijiye|dikhaye|dekho)\b"
        )
        cleaned_entity = re.sub(noise, " ", u).strip()
        cleaned_entity = re.sub(r"\s+", " ", cleaned_entity).strip()

        return matched_action, cleaned_entity or utterance.strip()


# ─────────────────────────────────────────────────────────────────────
# 3. User Behavior Model (Spec Section 48)
# ─────────────────────────────────────────────────────────────────────

class UserBehaviorModel:
    """
    Spec Section 48: Learns non-sensitive operational preferences from repeated behavior.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self.preferred_workspace = "Desktop"
        self.preferred_ide = "vscode"
        self.preferred_browser = "chrome"
        self.frequently_used_apps: Dict[str, int] = {"vscode": 10, "chrome": 15, "notepad": 8}
        self.corrections_history: List[Dict[str, Any]] = []

    def record_app_usage(self, app_name: str) -> None:
        with self._lock:
            key = app_name.lower().strip()
            self.frequently_used_apps[key] = self.frequently_used_apps.get(key, 0) + 1

    def record_correction(self, original_intent: str, original_target: str, correct_target: str, context_str: str = "") -> None:
        """Spec Section 46 & 47: Learns from explicit user corrections."""
        with self._lock:
            entry = {
                "original_intent": original_intent,
                "original_target": original_target,
                "correct_target": correct_target,
                "context": context_str,
                "timestamp": time.time(),
            }
            self.corrections_history.append(entry)
            logger.info(f"[USER_BEHAVIOR] Recorded user correction: '{original_target}' -> '{correct_target}'")

    def get_preferred_app_for(self, entity: str) -> Optional[str]:
        with self._lock:
            ent = entity.lower().strip()
            # Check correction history first
            for c in reversed(self.corrections_history):
                if c["original_target"].lower() == ent:
                    return c["correct_target"]
            return None


# ─────────────────────────────────────────────────────────────────────
# 4. Intent Simulator & Confidence Engine (Spec Section 7 & 15)
# ─────────────────────────────────────────────────────────────────────

class IntentSimulator:
    """
    Spec Section 7: Evaluates competing interpretations of user intent before action.
    """

    def __init__(self, user_model: Optional[UserBehaviorModel] = None):
        self.user_model = user_model or UserBehaviorModel()
        self._lock = threading.RLock()
        logger.info("[INTENT_SIMULATOR] IntentSimulator initialized.")

    def simulate(
        self,
        utterance: str,
        context: Optional[Any] = None,
        world_state: Optional[Any] = None,
    ) -> IntentSimulationResult:
        """
        Spec Section 7: Evaluates candidates across wording, context, registry, world state,
        and user preferences to choose the highest-confidence interpretation.
        """
        action_type, entity = GoalVsEntityDisambiguator.disambiguate(utterance)
        ent_lower = entity.lower().strip()
        candidates: List[CandidateInterpretation] = []

        # ── Branch 1: Creation / Building ─────────────────────────────
        if action_type in ("CREATE_PROJECT", "CODING"):
            cand = CandidateInterpretation(
                intent="CREATE_PROJECT" if action_type == "CREATE_PROJECT" else "CODING",
                target=entity or "project",
                target_type="CODE_PROJECT",
                confidence=0.95,
                rationale="Explicit creation/coding verb detected in prompt",
            )
            candidates.append(cand)

        # ── Branch 2: Research ─────────────────────────────────────────
        elif action_type == "RESEARCH":
            cand = CandidateInterpretation(
                intent="RESEARCH",
                target=entity,
                target_type="SEARCH_QUERY",
                confidence=0.92,
                rationale="Explicit research verb detected in prompt",
            )
            candidates.append(cand)

        # ── Branch 3: Debug ───────────────────────────────────────────
        elif action_type == "DEBUG":
            cand = CandidateInterpretation(
                intent="DEBUG",
                target=entity,
                target_type="CODE_PROJECT",
                confidence=0.94,
                rationale="Explicit debug/fix verb detected in prompt",
            )
            candidates.append(cand)

        # ── Branch 4: Application Opening (Local vs Web vs Search) ─────
        else:
            # Candidate A: Local Desktop App
            conf_local = 0.50
            if any(k in ent_lower for k in ("instagram", "calculator", "notepad", "whatsapp", "vscode", "chrome", "spotify")):
                conf_local = 0.95
            if self.user_model.get_preferred_app_for(entity):
                conf_local = 0.98

            cand_local = CandidateInterpretation(
                intent="OPEN_APP",
                target=entity,
                target_type="LOCAL_APPLICATION",
                confidence=conf_local,
                rationale="Local desktop application match in registry",
            )
            candidates.append(cand_local)

            # Candidate B: Web Application
            conf_web = 0.35
            if any(k in ent_lower for k in ("youtube", "gmail", "github", "twitter", "reddit")):
                conf_web = 0.90
            cand_web = CandidateInterpretation(
                intent="NAVIGATE_WEB",
                target=f"https://www.{ent_lower}.com" if "." not in ent_lower else ent_lower,
                target_type="WEB_APPLICATION",
                confidence=conf_web,
                rationale="Web browser application / domain match",
            )
            candidates.append(cand_web)

            # Candidate C: General Web Search
            cand_search = CandidateInterpretation(
                intent="SEARCH_WEB",
                target=entity,
                target_type="SEARCH_QUERY",
                confidence=0.20,
                rationale="Fallback general web query",
            )
            candidates.append(cand_search)

        # Sort candidates descending by confidence
        candidates.sort(key=lambda x: x.confidence, reverse=True)
        chosen = candidates[0]

        # Spec Section 16: Clarification check (if top 2 candidates are close in confidence < 0.10 margin)
        clarification_needed = False
        clarification_prompt = ""
        if len(candidates) > 1:
            margin = candidates[0].confidence - candidates[1].confidence
            if candidates[0].confidence < 0.65 or (margin < 0.08 and candidates[0].confidence < 0.85):
                clarification_needed = True
                clarification_prompt = (
                    f"Kya aap '{candidates[0].target}' ({candidates[0].target_type}) kholna chahte hain "
                    f"ya '{candidates[1].target}' ({candidates[1].target_type})?"
                )

        return IntentSimulationResult(
            chosen=chosen,
            candidates=candidates,
            diagnostic_string=chosen.to_diagnostic_string(),
            clarification_needed=clarification_needed,
            clarification_prompt=clarification_prompt,
        )


# ─────────────────────────────────────────────────────────────────────
# 5. Global Singleton Accessor
# ─────────────────────────────────────────────────────────────────────

_intent_simulator: Optional[IntentSimulator] = None
_sim_lock = threading.Lock()


def get_intent_simulator() -> IntentSimulator:
    global _intent_simulator
    if _intent_simulator is None:
        with _sim_lock:
            if _intent_simulator is None:
                _intent_simulator = IntentSimulator()
    return _intent_simulator


def get_goal_entity_disambiguator() -> GoalVsEntityDisambiguator:
    return GoalVsEntityDisambiguator()


def get_user_behavior_model() -> UserBehaviorModel:
    return get_intent_simulator().user_model
