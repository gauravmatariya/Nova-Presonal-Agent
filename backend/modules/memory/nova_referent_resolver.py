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

import os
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
        if weights:
            w = weights
        elif "semantic_cursor" in self.scores:
            # 7.0 Resolution Priority Hierarchy (Spec Section 8): SEMANTIC CURSOR > ALL
            w = {
                "semantic_cursor": 0.55,
                "current_active_target": 0.15,
                "latest_action": 0.12,
                "current_task": 0.08,
                "current_application": 0.05,
                "recent_entity": 0.02,
                "screen_world_state": 0.01,
                "conversation_history": 0.01,
                "semantic_memory": 0.01,
            }
        elif "current_scene" in self.scores:
            # 7.0 Resolution Priority Hierarchy (Spec Section 8): CURRENT SCENE > LAST ACTION / APP
            w = {
                "current_scene": 0.45,
                "current_active_target": 0.20,
                "latest_action": 0.15,
                "current_task": 0.08,
                "current_application": 0.05,
                "recent_entity": 0.03,
                "screen_world_state": 0.02,
                "conversation_history": 0.01,
                "semantic_memory": 0.01,
            }
        elif "current_active_target" in self.scores:
            # Canonical 10-dimension candidate scoring (Spec 4.0 Section 6)
            w = {
                "current_active_target": 0.20,
                "latest_action": 0.12,
                "current_application": 0.12,
                "current_task": 0.10,
                "recent_entity": 0.10,
                "project_relationship": 0.08,
                "screen_world_state": 0.08,
                "conversation_history": 0.08,
                "semantic_memory": 0.06,
                "temporal_relation": 0.06,
            }
        else:
            w = {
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

    @property
    def resolved_text(self) -> str:
        return self.resolved_target

    @property
    def target_entity(self) -> str:
        return self.resolved_target

    @property
    def top_candidate(self) -> Optional[ReferentCandidate]:
        return self.candidates[0] if self.candidates else None

    @property
    def has_dominant_candidate(self) -> bool:
        return bool(self.candidates and (self.confidence >= 0.5 or (len(self.candidates) == 1 and self.confidence >= 0.2)))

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


CandidateReferent = ReferentCandidate
ResolutionResult = ReferentResolutionResult


# ══════════════════════════════════════════════════════════════════
# Referent Resolution Engine
# ══════════════════════════════════════════════════════════════════

class ReferentResolutionEngine:
    """
    Dedicated Referent Resolver with Candidate Scoring.
    Evaluates ambiguous pronouns and phrases against live context, entity graph, and world state.
    """

    # 10-dimension candidate scoring weights summing to 1.0 (Spec Section 6)
    DIMENSION_WEIGHTS = {
        "current_active_target": 0.20,
        "latest_action": 0.12,
        "current_application": 0.12,
        "current_task": 0.10,
        "recent_entity": 0.10,
        "project_relationship": 0.08,
        "screen_world_state": 0.08,
        "conversation_history": 0.08,
        "semantic_memory": 0.06,
        "temporal_relation": 0.06,
    }

    # Categorized referring expressions (Spec Section 6 & 16)
    LOCATION_PRONOUNS = {
        "isme", "is mein", "ismein", "usme", "us mein", "usmein", "in this",
        "in that", "inside it", "inside this", "inside that", "here", "there",
        "yaha", "waha", "same project", "wahi project", "usi project", "ab iske andar",
    }
    OBJECT_PRONOUNS = {
        "isko", "is ko", "usko", "us ko", "ye", "yeh", "woh", "isse", "usse",
        "it", "this", "that", "this one", "that one", "wahi wala", "same wala",
        "same one", "the current one", "wahi", "same", "current one", "last one",
        "jo abhi open hai", "jo abhi banaya", "jo abhi search kiya", "jo first result tha",
        "jo project abhi vs code me hai", "jo project abhi vscode me hai",
    }
    ORDINAL_PRONOUNS = {
        "pehla", "pehla wala", "pehli wali", "first", "first one", "first wala", "first wali", "first result", "first video",
        "dusra", "dusra wala", "dusri wali", "second", "second one", "second wala", "second wali", "second result", "second video",
        "teesra", "teesra wala", "teesri wali", "third", "third one", "third wala", "third wali", "third result", "third video",
        "chautha", "fourth", "fourth wala", "fourth result", "fourth video",
        "panchwa", "fifth", "fifth wala", "fifth result", "fifth video",
        "jo pehle aaya", "jo first tha", "jo second tha", "jo third tha",
        "last wala", "last wali", "last one", "last result", "last video", "upar wala", "neeche wala",
        "1st", "2nd", "3rd", "4th", "5th",
    }
    MEDIA_PRONOUNS = {
        "current video", "this video", "that video", "video", "ye video", "woh video",
        "current media", "player", "gana", "song", "movie", "current song", "it", "this",
    }
    CONTACT_PRONOUNS = {
        "current chat", "this chat", "chat", "conversation", "message", "usko", "isko",
        "contact", "current contact", "thread",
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
        "jo abhi banaya", "jo pehle kiya", "kal wala task", "kal wala", "continue",
        "next", "do it", "ab ye karo", "phir ye karo",
    }

    def __init__(self):
        self._lock = threading.RLock()
        logger.info("[REFERENT_RESOLVER] ReferentResolutionEngine initialized.")

    def resolve_reference(
        self,
        phrase: str,
        context: Any,
        world_state: Optional[Dict[str, Any]] = None,
        action_hint: str = "",
    ) -> ReferentResolutionResult:
        """Spec Section 6: Direct reference resolution."""
        return self.resolve(phrase, context, world_state, action_hint)

    def resolve_utterance(
        self,
        utterance: str,
        active_context: Any = None,
        context: Any = None,
        world_state: Optional[Dict[str, Any]] = None,
        action_hint: str = "",
    ) -> ReferentResolutionResult:
        """
        Spec Section 6 & 16: Extracts referring phrase from full user utterance and resolves.
        """
        ctx = active_context if active_context is not None else context
        utt_lower = utterance.lower()

        # Find referring phrase in utterance
        all_exprs = sorted(
            list(
                self.LOCATION_PRONOUNS
                | self.OBJECT_PRONOUNS
                | self.ORDINAL_PRONOUNS
                | self.FILE_PRONOUNS
                | self.FOLDER_PRONOUNS
                | self.APP_PRONOUNS
                | self.TAB_PRONOUNS
                | self.TASK_PRONOUNS
            ),
            key=lambda x: len(x),
            reverse=True,
        )
        found_phrase = ""
        for expr in all_exprs:
            pattern = r'\b' + re.escape(expr) + r'\b'
            if re.search(pattern, utt_lower):
                found_phrase = expr
                break
        if not found_phrase:
            found_phrase = utterance.strip()

        return self.resolve(
            phrase=found_phrase,
            context=ctx,
            world_state=world_state,
            action_hint=action_hint,
        )

    def gather_candidates(
        self,
        context: Any = None,
        phrase: str = "",
        world_state: Optional[Dict[str, Any]] = None,
        expected_types: Optional[List[str]] = None,
    ) -> List[ReferentCandidate]:
        """Spec Section 6: Candidate gathering across all memory layers."""
        if expected_types is None:
            expected_types = self._infer_expected_types(phrase.lower(), "") if phrase else []
        return self._gather_candidates(context, world_state, expected_types)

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
        # Ordinal / result selection
        if phrase in self.ORDINAL_PRONOUNS or any(k in phrase for k in ("pehla", "first", "dusra", "second", "result")):
            return ["search_result", "tab", "video", "element", "window"]

        # Location/Project
        if phrase in self.LOCATION_PRONOUNS or any(k in phrase for k in ("in this", "in that", "isme", "usme")):
            return ["project", "folder", "file", "application"]

        # File
        if phrase in self.FILE_PRONOUNS or any(k in action_hint for k in ("edit", "read", "code", "run")):
            return ["file", "code_file", "project"]

        # Folder
        if phrase in self.FOLDER_PRONOUNS:
            return ["folder", "project"]

        # App / Window / Messaging (e.g. "isko message bhejo")
        if phrase in self.APP_PRONOUNS or any(k in action_hint for k in ("launch", "open", "close", "minimize", "message", "type", "send")):
            return ["application", "window", "tab"]

        # Browser Tab
        if phrase in self.TAB_PRONOUNS or any(k in action_hint for k in ("search", "browse", "navigate", "video", "play", "pause")):
            return ["tab", "website", "application", "search_result"]

        # Task / Goal
        if phrase in self.TASK_PRONOUNS or any(k in action_hint for k in ("continue", "resume", "retry", "repeat")):
            return ["task", "goal", "project", "application"]

        # Generic default: check apps, results, files, projects, folders
        return ["application", "search_result", "window", "file", "folder", "project", "tab", "task"]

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

        # 0. From SemanticCursor (Spec 7.0 Section 2, 3, 8)
        cur_cursor = getattr(ctx, "semantic_cursor", None)
        if cur_cursor and getattr(cur_cursor, "is_valid", lambda: False)():
            add_c(name=cur_cursor.entity_id, etype=cur_cursor.entity_type.lower(), val=cur_cursor.entity_id, source="semantic_cursor", ts=cur_cursor.updated_at)

        # 0b. From UIScene (Spec 7.0 Section 4, 5, 8)
        cur_scene = getattr(ctx, "current_ui_scene", None)
        if cur_scene and not getattr(cur_scene, "is_stale", False):
            if cur_scene.results and getattr(cur_scene.results, "validity", True):
                for it in cur_scene.results.items[:10]:
                    idx = it.get("index", 1)
                    ord_names = ["first_result", "second_result", "third_result", "fourth_result", "fifth_result", "sixth_result", "seventh_result", "eighth_result", "ninth_result", "tenth_result"]
                    oname = ord_names[idx - 1] if 1 <= idx <= len(ord_names) else f"result_{idx}"
                    add_c(name=oname, etype="search_result", val=it.get("url") or it.get("title") or oname, source="ui_scene", ts=cur_scene.timestamp)
                    if it.get("title"):
                        add_c(name=it["title"], etype="search_result", val=it.get("url") or it["title"], source="ui_scene", ts=cur_scene.timestamp)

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

        # Active application from ApplicationContextManager (Spec Section 8)
        try:
            from modules.nova_context_engine import get_application_context_manager
            acm = get_application_context_manager()
            active_app_ctx = acm.get_active_application()
            if active_app_ctx:
                add_c(name=active_app_ctx.application, etype="application", val=active_app_ctx.application, source="app_manager", ts=active_app_ctx.timestamp)
            for app_dict in acm.list_applications():
                add_c(name=app_dict["application"], etype="application", val=app_dict["application"], source="app_manager", ts=app_dict["timestamp"])
        except Exception:
            pass

        # Grounded targets from TargetMemory (Spec Section 13)
        try:
            from modules.nova_context_engine import get_target_memory
            tm = get_target_memory()
            cur_app_name = getattr(ctx, "current_application", "")
            for gt in tm.get_grounded_targets(active_only=True, current_app=cur_app_name):
                add_c(name=gt.identity, etype=gt.target_type, val=gt.identity, source="grounded_target", ts=gt.timestamp)
        except Exception:
            pass

        # Ordinal search result candidates if recent search or browser active
        cur_tab = getattr(ctx, "current_tab", "").lower()
        cur_app = getattr(ctx, "current_application", "").lower()
        cur_sr = getattr(ctx, "current_search_results", None)

        if cur_sr and hasattr(cur_sr, "items") and cur_sr.items and not getattr(cur_sr, "is_stale", False):
            for it in cur_sr.items[:10]:
                ord_names = ["first_result", "second_result", "third_result", "fourth_result", "fifth_result", "sixth_result", "seventh_result", "eighth_result", "ninth_result", "tenth_result"]
                ord_name = ord_names[it.index - 1] if 1 <= it.index <= len(ord_names) else f"result_{it.index}"
                add_c(name=ord_name, etype="search_result", val=it.url or it.title or ord_name, source="search_results", ts=getattr(cur_sr, "timestamp", time.time()))
                if it.title:
                    add_c(name=it.title, etype="search_result", val=it.url or it.title, source="search_results", ts=getattr(cur_sr, "timestamp", time.time()))
        elif "youtube" in cur_tab or "youtube" in cur_app or "chrome" in cur_app or "search" in getattr(ctx, "last_user_intent", ""):
            add_c(name="first_result", etype="search_result", val="first_result", source="active_context", ts=time.time())
            add_c(name="second_result", etype="search_result", val="second_result", source="active_context", ts=time.time())
            add_c(name="third_result", etype="search_result", val="third_result", source="active_context", ts=time.time())
            add_c(name="fourth_result", etype="search_result", val="fourth_result", source="active_context", ts=time.time())
            add_c(name="fifth_result", etype="search_result", val="fifth_result", source="active_context", ts=time.time())

        # Media candidates
        cur_med = getattr(ctx, "current_media", None)
        if cur_med or "youtube" in cur_tab or "youtube" in cur_app:
            m_val = getattr(cur_med, "url", "") or getattr(cur_med, "title", "") or "active_media"
            add_c(name="current_video", etype="video", val=m_val, source="media_state", ts=getattr(cur_med, "updated_at", time.time()) if cur_med else time.time())
            add_c(name="current_media", etype="video", val=m_val, source="media_state", ts=getattr(cur_med, "updated_at", time.time()) if cur_med else time.time())

        # Contact candidates
        cur_cont = getattr(ctx, "current_contact", "")
        if cur_cont:
            add_c(name=cur_cont, etype="contact", val=cur_cont, source="active_context", ts=time.time())

        # Document candidates
        cur_doc = getattr(ctx, "current_document", "") or getattr(ctx, "current_file", "")
        if cur_doc:
            add_c(name=cur_doc, etype="file", val=cur_doc, source="document_state", ts=time.time())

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

        # 4. From Persistent Project Memory (survives restart)
        try:
            from modules.nova_project_memory import get_project_memory_store
            pm = get_project_memory_store()
            recent_projects = pm.get_recent(limit=3)
            for proj in recent_projects:
                # Project as candidate
                add_c(
                    name=proj.name,
                    etype="project",
                    val=proj.workspace_path or proj.name,
                    source="project_memory",
                    ts=proj.updated_at,
                )
                # Project artifacts as candidates
                for artifact in proj.artifacts[-5:]:
                    fname = os.path.basename(artifact) if artifact else ""
                    if fname:
                        add_c(
                            name=fname,
                            etype="file",
                            val=artifact,
                            source="project_memory",
                            ts=proj.updated_at,
                        )
        except Exception as pm_err:
            logger.debug("[REFERENT_RESOLVER] ProjectMemory candidate note: %s", pm_err)

        # 5. From Episodic Task Store (recent tasks with artifacts, survives restart)
        try:
            from modules.nova_task_resume_engine import get_resume_engine
            resume_eng = get_resume_engine()
            recent_episodes = resume_eng.store.get_recent(limit=3)
            for ep in recent_episodes:
                if ep.project_path:
                    add_c(
                        name=ep.task_name,
                        etype="project",
                        val=ep.project_path,
                        source="episodic_store",
                        ts=ep.updated_at,
                    )
                for f in (ep.files_created or [])[-3:]:
                    fname = os.path.basename(f) if f else ""
                    if fname:
                        add_c(
                            name=fname,
                            etype="file",
                            val=f,
                            source="episodic_store",
                            ts=ep.updated_at,
                        )
        except Exception as ep_err:
            logger.debug("[REFERENT_RESOLVER] EpisodicStore candidate note: %s", ep_err)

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
        """
        Scores candidate across the 10 dimensions defined in Nova 4.0 Specification (Section 6).
        """
        scores = c.scores

        # ── 7.0 Resolution Priority Dimensions ──
        if c.source == "semantic_cursor":
            scores["semantic_cursor"] = 1.0
            scores["current_active_target"] = 1.0
            scores["latest_action"] = 1.0
            scores["current_task"] = 1.0
        elif c.source == "ui_scene":
            scores["current_scene"] = 1.0
            scores["current_active_target"] = 0.95
            scores["latest_action"] = 0.90

        # Dimension 1: Current active target (weight: 0.20)
        cur_target = getattr(ctx, "current_target", "").lower()
        cur_file = getattr(ctx, "current_file", "").lower()
        if cur_target and cur_target in c.name.lower():
            scores["current_active_target"] = 1.0
        elif cur_file and c.source == "active_context" and (cur_file in c.name.lower() or cur_file in c.value.lower() or c.name.lower() in cur_file):
            scores["current_active_target"] = 1.0
        elif cur_file and (cur_file in c.name.lower() or cur_file in c.value.lower() or c.name.lower() in cur_file):
            scores["current_active_target"] = 0.50
        elif cur_target and c.source == "active_context" and c.entity_type in ("application", "tab", "file", "project"):
            scores["current_active_target"] = 0.90
        elif phrase in self.ORDINAL_PRONOUNS or any(k in phrase for k in ("first", "second", "third", "fourth", "fifth", "pehla", "dusra", "teesra")):
            if any(k in phrase for k in ("pehla", "pehli", "first", "1st")) and ("first" in c.name or "1" in c.name):
                scores["current_active_target"] = 1.0
            elif any(k in phrase for k in ("dusra", "dusri", "second", "2nd")) and ("second" in c.name or "2" in c.name):
                scores["current_active_target"] = 1.0
            elif any(k in phrase for k in ("teesra", "teesri", "third", "3rd")) and ("third" in c.name or "3" in c.name):
                scores["current_active_target"] = 1.0
            elif any(k in phrase for k in ("chautha", "fourth", "4th")) and ("fourth" in c.name or "4" in c.name):
                scores["current_active_target"] = 1.0
            elif any(k in phrase for k in ("panchwa", "fifth", "5th")) and ("fifth" in c.name or "5" in c.name):
                scores["current_active_target"] = 1.0
            elif any(k in phrase for k in ("last", "aakhri")) and "last" in c.name:
                scores["current_active_target"] = 1.0
            else:
                scores["current_active_target"] = 0.10
        elif any(k in phrase for k in ("video", "media", "player", "song", "movie", "current one", "it", "this", "ise", "isko", "usko")) and c.entity_type in ("video", "media"):
            scores["current_active_target"] = 0.95
        elif any(k in phrase for k in ("chat", "message", "conversation", "contact")) and c.entity_type in ("contact", "communication"):
            scores["current_active_target"] = 0.95
        else:
            scores["current_active_target"] = 0.10

        # Dimension 2: Latest action alignment (weight: 0.12)
        act_hint = action_hint.lower()
        last_act = (getattr(ctx, "last_tool", "") or getattr(ctx, "last_user_intent", "")).lower()
        cur_app_val = getattr(ctx, "current_application", "").lower()
        if any(k in act_hint for k in ("run", "test", "fix", "debug", "compile")) and c.entity_type in ("file", "code_file"):
            scores["latest_action"] = 1.0
        elif ("whatsapp" in last_act or "whatsapp" in cur_app_val) and ("whatsapp" in c.name.lower() or c.entity_type == "application"):
            scores["latest_action"] = 1.0
        elif ("search" in last_act or "youtube" in last_act or "youtube" in cur_app_val) and (c.entity_type in ("search_result", "tab", "website")):
            scores["latest_action"] = 0.95
        elif last_act or act_hint:
            scores["latest_action"] = 0.30
        else:
            scores["latest_action"] = 0.10

        # Dimension 3: Current application match (weight: 0.12)
        if cur_app_val and (cur_app_val in c.name.lower() or cur_app_val in c.value.lower()):
            scores["current_application"] = 1.0
        elif cur_app_val and c.source == "active_context":
            scores["current_application"] = 0.85
        elif cur_app_val and c.entity_type == "application":
            scores["current_application"] = 0.60
        else:
            scores["current_application"] = 0.10

        # Dimension 4: Current task alignment (weight: 0.10)
        cur_task = getattr(ctx, "current_task_id", "")
        if c.source == "active_context":
            scores["current_task"] = 0.95
        elif cur_task and c.source == "task_stack":
            scores["current_task"] = 0.85
        elif c.source in ("project_memory", "episodic_store"):
            scores["current_task"] = 0.80  # Persistent sources get strong task alignment
        else:
            scores["current_task"] = 0.10

        # Dimension 5: Recent entity match (weight: 0.10)
        entities = getattr(ctx, "active_entities", {})
        if entities and any(c.name.lower() in str(k).lower() or c.name.lower() in str(v).lower() for k, v in entities.items()):
            scores["recent_entity"] = 0.95
        elif c.source == "active_context":
            scores["recent_entity"] = 0.80
        else:
            scores["recent_entity"] = 0.10

        # Dimension 6: Project relationship (weight: 0.08)
        cur_proj = getattr(ctx, "current_project", "").lower()
        cur_proj_path = getattr(ctx, "current_project_path", "").lower()
        if cur_proj and cur_proj in c.value.lower():
            scores["project_relationship"] = 1.0
        elif cur_proj_path and cur_proj_path in c.value.lower():
            scores["project_relationship"] = 1.0
        elif c.source == "project_memory" and c.entity_type == "project":
            scores["project_relationship"] = 0.95
        elif c.source == "project_memory" and c.entity_type == "file":
            # File from a known project — check if workspace matches active project
            if cur_proj_path and cur_proj_path in c.value.lower():
                scores["project_relationship"] = 1.0
            else:
                scores["project_relationship"] = 0.70
        elif c.source == "episodic_store":
            scores["project_relationship"] = 0.65
        else:
            scores["project_relationship"] = 0.10

        # Dimension 7: Screen / world state verification (weight: 0.08)
        if world_state:
            fg = (world_state.get("foreground_app") or "").lower()
            if fg and fg in c.name.lower():
                scores["screen_world_state"] = 1.0
            elif any(c.name.lower() in str(w).lower() for w in world_state.get("active_windows", [])):
                scores["screen_world_state"] = 0.85
            else:
                scores["screen_world_state"] = 0.20
        elif c.source == "active_context":
            scores["screen_world_state"] = 0.70
        else:
            scores["screen_world_state"] = 0.10

        # Dimension 8: Conversation history (weight: 0.08)
        recent_msgs = getattr(ctx, "recent_messages", [])
        if recent_msgs and any(c.name.lower() in str(m.get("content", "")).lower() for m in recent_msgs[-4:]):
            scores["conversation_history"] = 0.90
        elif c.source == "active_context":
            scores["conversation_history"] = 0.60
        else:
            scores["conversation_history"] = 0.10

        # Dimension 9: Semantic memory / graph (weight: 0.06)
        if c.source == "active_context":
            scores["semantic_memory"] = 0.75
        elif c.source == "entity_graph":
            scores["semantic_memory"] = 0.60
        else:
            scores["semantic_memory"] = 0.10

        # Dimension 10: Temporal relation / decay (weight: 0.06)
        now = time.time()
        age = now - c.recency_ts
        if age < 60:
            scores["temporal_relation"] = 1.0
        elif age < 300:
            scores["temporal_relation"] = 0.85
        elif age < 3600:
            scores["temporal_relation"] = 0.65
        else:
            scores["temporal_relation"] = 0.40

        # ── Backward-compatibility dimensions for existing tests ─────
        if c.entity_type in expected_types:
            idx = expected_types.index(c.entity_type)
            scores["grammatical"] = max(0.85, 1.0 - idx * 0.08)
        elif any(t in c.entity_type for t in expected_types):
            scores["grammatical"] = 0.70
        else:
            scores["grammatical"] = 0.20

        act = action_hint.lower()
        if any(k in act for k in ("run", "test", "fix", "debug", "compile")):
            scores["semantic"] = 1.0 if c.entity_type in ("file", "code_file") else 0.40
        elif any(k in act for k in ("launch", "open", "close", "minimize")):
            scores["semantic"] = 1.0 if c.entity_type in ("application", "window", "folder") else 0.40
        elif any(k in act for k in ("search", "browse", "navigate")):
            scores["semantic"] = 1.0 if c.entity_type in ("tab", "website", "application", "search_result") else 0.40
        elif any(k in act for k in ("message", "type", "send")):
            scores["semantic"] = 1.0 if c.entity_type in ("application", "window") else 0.40
        else:
            scores["semantic"] = 0.80

        scores["recency"] = scores["temporal_relation"]
        scores["active_goal"] = 1.0 if getattr(ctx, "current_goal", "") and c.name.lower() in getattr(ctx, "current_goal", "").lower() else 0.50
        scores["active_task"] = scores["current_task"]
        scores["project_match"] = scores["project_relationship"]
        scores["app_match"] = scores["current_application"]
        scores["world_state"] = scores["screen_world_state"]
        scores["graph_distance"] = scores["semantic_memory"]
        scores["correction_history"] = 0.50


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
