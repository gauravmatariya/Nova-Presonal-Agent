"""
NOVA Referent Resolution Engine — Cognitive Intelligence 2.0
============================================================
Spec Section 6 & 16: Multi-Dimensional Candidate Scoring Algorithm for
resolving pronouns, natural language pointers, and demonstratives:
  - English: it, this, that, this one, that one, same, previous, current one, the app, the project, the file...
  - Hinglish: isko, usko, isme, usme, wahi, same wala, upar wala, jo abhi banaya, kal wala...

Scores candidates on 11 dimensions:
  1. Grammatical compatibility
  2. Semantic compatibility
  3. Recency & decay
  4. Active goal alignment
  5. Active task alignment
  6. Current project / workspace match
  7. Current application / window match
  8. Current world state verification
  9. Relationship graph connectivity
  10. User correction history
  11. Task ownership
"""

from __future__ import annotations

import re
import time
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nova.referent_resolver")


# ══════════════════════════════════════════════════════════════════
# Candidate & Resolution Result Models
# ══════════════════════════════════════════════════════════════════

@dataclass
class ReferentCandidate:
    candidate_id: str
    name: str
    entity_type: str              # "file", "folder", "project", "application", "tab", "task", "goal"
    value: str                    # Concrete value/path to substitute
    source: str                   # "active_context", "world_state", "entity_graph", "task_stack"
    scores: Dict[str, float] = field(default_factory=dict)
    total_score: float = 0.0
    recency_ts: float = field(default_factory=time.time)

    def compute_total(self, weights: Optional[Dict[str, float]] = None) -> float:
        default_weights = {
            "grammatical": 0.10,
            "semantic": 0.15,
            "recency": 0.15,
            "active_goal": 0.10,
            "active_task": 0.10,
            "project_match": 0.10,
            "app_match": 0.10,
            "world_state": 0.10,
            "graph_distance": 0.05,
            "correction_history": 0.05,
        }
        w = weights or default_weights
        total = sum(self.scores.get(dim, 0.0) * weight for dim, weight in w.items())
        self.total_score = round(min(1.0, max(0.0, total)), 3)
        return self.total_score

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "name": self.name,
            "entity_type": self.entity_type,
            "value": self.value,
            "source": self.source,
            "scores": self.scores,
            "total_score": self.total_score,
            "recency_ts": self.recency_ts,
        }


@dataclass
class ReferentResolutionResult:
    original_phrase: str
    resolved_target: str
    target_type: str
    confidence: float
    candidates: List[ReferentCandidate] = field(default_factory=list)
    clarification_needed: bool = False
    clarification_prompt: str = ""
    explanation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "original_phrase": self.original_phrase,
            "resolved_target": self.resolved_target,
            "target_type": self.target_type,
            "confidence": self.confidence,
            "clarification_needed": self.clarification_needed,
            "clarification_prompt": self.clarification_prompt,
            "explanation": self.explanation,
            "candidate_count": len(self.candidates),
        }


# ══════════════════════════════════════════════════════════════════
# Referent Resolution Engine
# ══════════════════════════════════════════════════════════════════

class ReferentResolutionEngine:
    """
    Dedicated Referent Resolver with Candidate Scoring.
    Evaluates ambiguous pronouns and phrases against live context, entity graph, and world state.
    """

    # Categorized referring expressions
    LOCATION_PRONOUNS = {
        "isme", "is mein", "ismein", "usme", "us mein", "usmein", "in this",
        "in that", "inside it", "inside this", "inside that", "here", "there",
        "yaha", "waha", "same project", "wahi project", "usi project",
    }
    OBJECT_PRONOUNS = {
        "isko", "is ko", "usko", "us ko", "ye", "yeh", "woh", "isse", "usse",
        "it", "this", "that", "this one", "that one", "wahi wala", "same wala",
        "same one", "the current one", "wahi", "same",
    }
    FILE_PRONOUNS = {
        "this file", "that file", "the file", "same file", "us file", "is file", "wahi file"
    }
    FOLDER_PRONOUNS = {
        "this folder", "that folder", "the folder", "same folder", "us folder", "is folder", "wahi folder"
    }
    APP_PRONOUNS = {
        "this app", "that app", "the app", "us app", "is app", "wahi app", "installed app"
    }
    TAB_PRONOUNS = {
        "this tab", "that tab", "the tab", "current tab", "us tab", "is tab", "wahi tab", "same tab"
    }
    TASK_PRONOUNS = {
        "previous task", "last task", "current task", "wahi task", "jo pehle tha",
        "jo abhi banaya", "jo pehle kiya", "kal wala task", "kal wala"
    }

    def __init__(self):
        self._lock = threading.RLock()
        logger.info("[REFERENT_RESOLVER] ReferentResolutionEngine initialized.")

    def resolve(
        self,
        phrase: str,
        context: Any,
        world_state: Optional[Dict[str, Any]] = None,
        action_hint: str = "",
    ) -> ReferentResolutionResult:
        """
        Resolves referring phrase into high-confidence target.
        If ambiguity cannot be resolved (confidence < 0.60), flags clarification_needed.
        """
        p_clean = phrase.strip().lower()

        # Step 1: Determine target category from phrase syntax
        expected_types = self._infer_expected_types(p_clean, action_hint)

        # Step 2: Gather candidate entities from all memory sources
        candidates = self._gather_candidates(context, world_state, expected_types)

        if not candidates:
            return ReferentResolutionResult(
                original_phrase=phrase,
                resolved_target=phrase,
                target_type="unknown",
                confidence=0.1,
                clarification_needed=True,
                clarification_prompt="Sir, kis target ke baare mein baat kar rahe hain?",
                explanation="No candidates found in active memory or world state",
            )

        # Step 3: Score candidates across 11 dimensions
        for c in candidates:
            self._score_candidate(c, p_clean, expected_types, context, world_state, action_hint)
            c.compute_total()

        # Step 4: Sort candidates by score
        candidates.sort(key=lambda x: x.total_score, reverse=True)
        best = candidates[0]
        second = candidates[1] if len(candidates) > 1 else None

        # Step 5: Candidate Arbitration (Spec Section 6 & 16)
        margin = (best.total_score - second.total_score) if second else 1.0

        # High Confidence: auto-resolve
        if best.total_score >= 0.80 or (best.total_score >= 0.70 and margin >= 0.03):
            return ReferentResolutionResult(
                original_phrase=phrase,
                resolved_target=best.value,
                target_type=best.entity_type,
                confidence=best.total_score,
                candidates=candidates,
                clarification_needed=False,
                explanation=f"Resolved automatically to {best.name} (score: {best.total_score:.2f})",
            )

        # Medium Confidence: reasonable inferred context
        if best.total_score >= 0.60 and margin >= 0.10:
            return ReferentResolutionResult(
                original_phrase=phrase,
                resolved_target=best.value,
                target_type=best.entity_type,
                confidence=best.total_score,
                candidates=candidates,
                clarification_needed=False,
                explanation=f"Inferred context {best.name} (score: {best.total_score:.2f}, margin: {margin:.2f})",
            )

        # Low Confidence: minimal focused clarification (NEVER generic "Kya karna hai?")
        clarification_prompt = f"Kya aap '{best.name}' ki baat kar rahe hain?"
        return ReferentResolutionResult(
            original_phrase=phrase,
            resolved_target=best.value,
            target_type=best.entity_type,
            confidence=best.total_score,
            candidates=candidates,
            clarification_needed=True,
            clarification_prompt=clarification_prompt,
            explanation=f"Ambiguous candidates (best: {best.name} @ {best.total_score:.2f}, runner-up: {second.name if second else 'none'} @ {second.total_score if second else 0:.2f})",
        )

    def _infer_expected_types(self, phrase: str, action_hint: str) -> List[str]:
        """Infers grammatical/semantic target type expected by phrase and action."""
        # Location/Project
        if phrase in self.LOCATION_PRONOUNS or any(k in phrase for k in ("in this", "in that", "isme", "usme")):
            return ["project", "folder", "file"]

        # File
        if phrase in self.FILE_PRONOUNS or any(k in action_hint for k in ("edit", "read", "code", "run")):
            return ["file", "code_file", "project"]

        # Folder
        if phrase in self.FOLDER_PRONOUNS:
            return ["folder", "project"]

        # App / Window
        if phrase in self.APP_PRONOUNS or any(k in action_hint for k in ("launch", "open", "close", "minimize")):
            return ["application", "window"]

        # Browser Tab
        if phrase in self.TAB_PRONOUNS or any(k in action_hint for k in ("search", "browse", "navigate")):
            return ["tab", "website", "application"]

        # Task / Goal
        if phrase in self.TASK_PRONOUNS or any(k in action_hint for k in ("continue", "resume", "retry", "repeat")):
            return ["task", "goal", "project"]

        # Generic default: check files, projects, apps, folders
        return ["file", "folder", "project", "application", "tab", "task"]

    def _gather_candidates(
        self,
        ctx: Any,
        world_state: Optional[Dict[str, Any]],
        expected_types: List[str],
    ) -> List[ReferentCandidate]:
        """Gathers candidates from ActiveContext, WorldState, and EntityGraph."""
        candidates: List[ReferentCandidate] = []
        seen_values = set()

        def add_c(name: str, etype: str, val: str, source: str, ts: float = 0.0):
            if not val or val in seen_values:
                return
            seen_values.add(val)
            cid = f"cand_{len(candidates)+1}"
            candidates.append(ReferentCandidate(
                candidate_id=cid,
                name=name or val,
                entity_type=etype,
                value=val,
                source=source,
                recency_ts=ts or time.time(),
            ))

        # 1. From ActiveContext
        if getattr(ctx, "current_file", ""):
            add_c(name=getattr(ctx, "current_file", ""), etype="file", val=getattr(ctx, "current_file", ""), source="active_context")
        if getattr(ctx, "current_folder", ""):
            add_c(name=getattr(ctx, "current_folder", ""), etype="folder", val=getattr(ctx, "current_folder", ""), source="active_context")
        if getattr(ctx, "current_project", ""):
            add_c(name=getattr(ctx, "current_project", ""), etype="project", val=getattr(ctx, "current_project_path", "") or getattr(ctx, "current_project", ""), source="active_context")
        if getattr(ctx, "current_application", ""):
            add_c(name=getattr(ctx, "current_application", ""), etype="application", val=getattr(ctx, "current_application", ""), source="active_context")
        if getattr(ctx, "current_tab", ""):
            add_c(name=getattr(ctx, "current_tab", ""), etype="tab", val=getattr(ctx, "current_page", "") or getattr(ctx, "current_tab", ""), source="active_context")
        if getattr(ctx, "current_goal", ""):
            add_c(name=getattr(ctx, "current_goal", ""), etype="goal", val=getattr(ctx, "current_goal", ""), source="active_context")

        # From Paused Tasks in ActiveContext
        paused = getattr(ctx, "paused_tasks", {})
        if isinstance(paused, dict):
            for tname, pinfo in paused.items():
                pgoal = pinfo.get("goal") or tname
                add_c(name=tname, etype="task", val=pgoal, source="task_stack", ts=pinfo.get("ts", 0.0))

        # 2. From WorldState
        if world_state:
            fg_app = world_state.get("foreground_app")
            if fg_app:
                add_c(name=fg_app, etype="application", val=fg_app, source="world_state")
            for w in world_state.get("active_windows", [])[:4]:
                w_title = w.get("title", "")
                if w_title:
                    add_c(name=w_title, etype="window", val=w_title, source="world_state")

        # 3. From EntityGraph
        try:
            from modules.nova_entity_graph import get_entity_graph
            eg = get_entity_graph()
            for node, score in eg.query_candidates("", limit=5):
                add_c(name=node.name, etype=node.entity_type.lower(), val=node.attributes.get("resource_path") or node.name, source="entity_graph", ts=node.updated_at)
        except Exception as eg_err:
            logger.debug("[REFERENT_RESOLVER] EntityGraph candidate note: %s", eg_err)

        return candidates

    def _score_candidate(
        self,
        c: ReferentCandidate,
        phrase: str,
        expected_types: List[str],
        ctx: Any,
        world_state: Optional[Dict[str, Any]],
        action_hint: str,
    ) -> None:
        """Scores candidate across the 11 defined dimensions."""
        scores = c.scores

        # 1. Grammatical compatibility
        if c.entity_type in expected_types:
            idx = expected_types.index(c.entity_type)
            scores["grammatical"] = max(0.85, 1.0 - idx * 0.08)
        elif any(t in c.entity_type for t in expected_types):
            scores["grammatical"] = 0.7
        else:
            scores["grammatical"] = 0.2

        # 2. Semantic compatibility with action
        act = action_hint.lower()
        if any(k in act for k in ("run", "test", "fix", "debug", "compile")):
            if c.entity_type in ("file", "code_file"):
                scores["semantic"] = 1.0
            elif c.entity_type == "project":
                scores["semantic"] = 0.85
            else:
                scores["semantic"] = 0.2
        elif any(k in act for k in ("launch", "open", "close", "minimize")):
            scores["semantic"] = 1.0 if c.entity_type in ("application", "window", "folder") else 0.3
        elif any(k in act for k in ("search", "browse", "navigate")):
            scores["semantic"] = 1.0 if c.entity_type in ("tab", "website", "application") else 0.2
        else:
            scores["semantic"] = 0.8

        # 3. Recency & decay
        now = time.time()
        age = now - c.recency_ts
        if age < 60:
            scores["recency"] = 1.0
        elif age < 300:
            scores["recency"] = 0.85
        elif age < 3600:
            scores["recency"] = 0.65
        else:
            scores["recency"] = 0.40

        # 4. Active goal alignment
        cur_goal = getattr(ctx, "current_goal", "").lower()
        if cur_goal and (c.name.lower() in cur_goal or any(w in cur_goal for w in c.name.lower().split() if len(w) > 3)):
            scores["active_goal"] = 1.0
        elif c.entity_type in ("goal", "task"):
            scores["active_goal"] = 0.8
        else:
            scores["active_goal"] = 0.4

        # 5. Active task alignment
        cur_task = getattr(ctx, "current_task_id", "")
        if c.source == "active_context":
            scores["active_task"] = 0.95
        elif c.source == "task_stack":
            scores["active_task"] = 0.85
        else:
            scores["active_task"] = 0.50

        # 6. Project / workspace match
        cur_proj = getattr(ctx, "current_project", "").lower()
        if cur_proj and cur_proj in c.value.lower():
            scores["project_match"] = 1.0
        else:
            scores["project_match"] = 0.3

        # 7. Current application / window match
        cur_app = getattr(ctx, "current_application", "").lower()
        if cur_app and cur_app in c.name.lower():
            scores["app_match"] = 1.0
        else:
            scores["app_match"] = 0.3

        # 8. World state verification
        if world_state:
            fg = (world_state.get("foreground_app") or "").lower()
            if fg and fg in c.name.lower():
                scores["world_state"] = 1.0
            elif any(c.name.lower() in str(w).lower() for w in world_state.get("active_windows", [])):
                scores["world_state"] = 0.85
            else:
                scores["world_state"] = 0.4
        else:
            scores["world_state"] = 0.5

        # 9. Graph distance
        scores["graph_distance"] = 0.9 if c.source == "entity_graph" else 0.5

        # 10. Correction history
        corrections = getattr(ctx, "corrections", {})
        if any(c.name.lower() in str(v).lower() for v in corrections.values()):
            scores["correction_history"] = 1.0
        else:
            scores["correction_history"] = 0.5


# ── Global Singleton ──────────────────────────────────────────────

_referent_resolver: Optional[ReferentResolutionEngine] = None
_rr_lock = threading.Lock()


def get_referent_resolver() -> ReferentResolutionEngine:
    """Returns the canonical ReferentResolutionEngine singleton."""
    global _referent_resolver
    if _referent_resolver is None:
        with _rr_lock:
            if _referent_resolver is None:
                _referent_resolver = ReferentResolutionEngine()
    return _referent_resolver
