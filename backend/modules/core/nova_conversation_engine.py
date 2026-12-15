"""
NOVA Conversation Engine -- Goal Understanding & Context Resolution Layer
=========================================================================
Sits BEFORE NovaGoalPlanner in the pipeline.
Converts raw user utterances into structured GoalObjects.

Capabilities (Spec Section 5-12):
  - Intent parsing & domain classification
  - Follow-up & pronoun resolution (usko/isko/yeh/that -> actual targets)
  - Ambiguity detection (only when 5+ equally plausible interpretations)
  - GoalObject construction
  - Session context persistence (last 10 turns)
  - Groq LLM-powered understanding with comprehensive rule-based fallback

Nova is FEMALE. This engine understands Hinglish + English commands.
"""

from __future__ import annotations

import os
import re
import json
import time
import uuid
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nova.conversation_engine")

# Domain keywords (used by both LLM fallback and direct classification)
_DOMAIN_RULES = {
    "WEB":           ["search", "internet", "web", "google", "bing", "dhoondo", "dhundho", "online", "website", "browse"],
    "CODE":          ["code", "program", "script", "debug", "fix bug", "likhna", "develop", "python", "javascript"],
    "DATA":          ["excel", "spreadsheet", "csv", "chart", "graph", "dashboard", "data", "analyze", "analysis"],
    "FILE":          ["file", "folder", "document", "pdf", "report", "banao", "create", "save", "likhna"],
    "COMMUNICATION": ["email", "send", "whatsapp", "message", "gmail", "bhejo", "communicate"],
    "SYSTEM":        ["open", "launch", "close", "screenshot", "calculator", "notepad", "kholo", "band karo"],
    "DATABASE":      ["database", "sql", "query", "db", "table"],
    "DEPLOYMENT":    ["deploy", "build", "docker", "server", "cloud", "ci", "cd"],
    "IMAGE":         ["image", "picture", "photo", "generate image", "tasveer"],
    "VIDEO":         ["video", "mp4", "record", "caption", "edit video"],
    "FINANCE":       ["finance", "stock", "money", "investment", "portfolio", "rupee", "paisa"],
    "RESEARCH":      ["research", "find out", "information", "tell me", "explain", "batao", "samjhao"],
}


# ══════════════════════════════════════════════════════════════════
# Conversation Context (Session State)
# ══════════════════════════════════════════════════════════════════

@dataclass
class ConversationContext:
    """
    Per-session sliding context window.
    Used to resolve follow-up pronouns and references.
    """
    session_id: str
    current_goal: str = ""
    current_project: str = ""
    current_target: str = ""        # last resolved file/folder/app
    current_application: str = ""
    current_file: str = ""
    current_folder: str = ""
    current_url: str = ""
    current_artifact: str = ""
    requirements: List[str] = field(default_factory=list)
    negative_constraints: List[str] = field(default_factory=list)
    last_domain: List[str] = field(default_factory=list)
    history: List[Dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    _MAX_HISTORY = 10

    def add_turn(self, user_msg: str, goal_obj_dict: Dict[str, Any]) -> None:
        entry = {"user": user_msg, "goal": goal_obj_dict, "ts": time.time()}
        self.history.append(entry)
        if len(self.history) > self._MAX_HISTORY:
            self.history = self.history[-self._MAX_HISTORY:]
        self.updated_at = time.time()

    def update_from_result(self, result: Dict[str, Any]) -> None:
        """Updates context with verified task result."""
        if result.get("current_folder"):
            self.current_folder = result["current_folder"]
            self.current_target = result["current_folder"]
        if result.get("current_file"):
            self.current_file = result["current_file"]
            self.current_target = result["current_file"]
        if result.get("current_project"):
            self.current_project = result["current_project"]
        if result.get("current_application"):
            self.current_application = result["current_application"]
        self.updated_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "current_goal": self.current_goal,
            "current_project": self.current_project,
            "current_target": self.current_target,
            "current_application": self.current_application,
            "current_file": self.current_file,
            "current_folder": self.current_folder,
            "current_url": self.current_url,
            "requirements": list(self.requirements),
            "negative_constraints": list(self.negative_constraints),
            "last_domain": self.last_domain,
            "history_count": len(self.history),
            "updated_at": self.updated_at,
        }


# ══════════════════════════════════════════════════════════════════
# Goal Object
# ══════════════════════════════════════════════════════════════════

@dataclass
class ConversationGoalObject:
    """
    Structured user intent ready for the NovaGoalPlanner.
    Spec Section 5 format.
    """
    goal: str
    goal_id: str = field(default_factory=lambda: f"goal_{uuid.uuid4().hex[:8]}")
    user_input: str = ""
    environment: str = ""
    domain_class: List[str] = field(default_factory=list)
    target_site: str = ""
    search_query: str = ""
    output: str = ""
    verification_required: bool = True
    constraints: List[str] = field(default_factory=list)
    target_application: Optional[str] = None
    target_files: List[str] = field(default_factory=list)
    risk_level: str = "LOW"
    is_followup: bool = False
    resolved_from_context: bool = False
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal": self.goal,
            "goal_id": self.goal_id,
            "user_input": self.user_input,
            "environment": self.environment,
            "domain_class": self.domain_class,
            "target_site": self.target_site,
            "search_query": self.search_query,
            "output": self.output,
            "verification_required": self.verification_required,
            "constraints": self.constraints,
            "target_application": self.target_application,
            "target_files": self.target_files,
            "risk_level": self.risk_level,
            "is_followup": self.is_followup,
            "resolved_from_context": self.resolved_from_context,
            "created_at": self.created_at,
        }


# ══════════════════════════════════════════════════════════════════
# Resolved Utterance & Conversational Resolution Patterns
# ══════════════════════════════════════════════════════════════════

@dataclass
class ResolvedUtterance:
    """
    Result of resolving a conversational utterance against ActiveContext.
    Enables short follow-ups ('banao', 'run karo', 'usko kholo') to execute
    without asking 'Kya banao?'.
    """
    original_text: str
    resolved_text: str
    is_continuation: bool = False
    is_interruption: bool = False
    is_correction: bool = False
    reference_resolved: bool = False
    active_goal: str = ""
    target_entity: str = ""
    accumulated_requirements: List[str] = field(default_factory=list)
    negative_constraints: List[str] = field(default_factory=list)
    confidence: str = "HIGH"  # HIGH | MEDIUM | LOW
    intent_type: str = "general"  # continue_task | action_on_target | requirement_update | correction | interruption | chat | new_task
    explanation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "original_text": self.original_text,
            "resolved_text": self.resolved_text,
            "is_continuation": self.is_continuation,
            "is_interruption": self.is_interruption,
            "is_correction": self.is_correction,
            "reference_resolved": self.reference_resolved,
            "active_goal": self.active_goal,
            "target_entity": self.target_entity,
            "accumulated_requirements": list(self.accumulated_requirements),
            "negative_constraints": list(self.negative_constraints),
            "confidence": self.confidence,
            "intent_type": self.intent_type,
            "explanation": self.explanation,
        }


# Pure continuation commands: single words or short affirmative phrases meaning "execute/proceed with active goal"
_PURE_CONTINUATION_PATTERNS = re.compile(
    r"^(?:haan\s+|ok\s+|okay\s+|theek\s+hai\s+|ha\s+|ji\s+)?"
    r"(banao|banado|bana\s+do|bana\s+dijiye|bana|karo|kardo|kar\s+do|chalao|chalado|chala\s+do|"
    r"continue|carry\s+on|aage\s+badho|aage\s+karo|start\s+karo|start|execute|execute\s+karo|"
    r"poora\s+karo|khatam\s+karo|proceed|next|ab\s+ye\s+karo|iske\s+baad|wahi\s+karo|same\s+karo|"
    r"chalu\s+karo|shuru\s+karo|kar\s+dijiye|ab\s+banao|ab\s+karo)[.!?]?$",
    re.IGNORECASE,
)

# Action commands on active project/target (e.g. "Ab run karo", "Error fix karo", "Ab test karo", "Deploy karo")
_ACTION_CONTINUATION_PATTERNS = [
    # Run/execute
    (re.compile(r"^(?:ab\s+)?(?:isko\s+|usko\s+)?(?:ek\s+baar\s+)?(?:run|chalao|execute)(?:\s+karo|\s+kar\s+do)?[.!?]?$", re.IGNORECASE), "run"),
    # Test/verify
    (re.compile(r"^(?:ab\s+)?(?:isko\s+|usko\s+)?(?:test|verify|check)(?:\s+karo|\s+kar\s+do)?[.!?]?$", re.IGNORECASE), "test"),
    # Fix error / debug
    (re.compile(r"^(?:error\s+(?:aa\s+raha\s+hai\s+)?(?:fix|theek)\s+karo|fix\s+(?:it|karo|kar\s+do)|theek\s+karo|bug\s+fix\s+karo)[.!?]?$", re.IGNORECASE), "fix"),
    # Deploy
    (re.compile(r"^(?:phir\s+|ab\s+)?(?:isko\s+|usko\s+)?deploy(?:\s+karo|\s+kar\s+do)?[.!?]?$", re.IGNORECASE), "deploy"),
    # Git / GitHub push
    (re.compile(r"^(?:github|git)\s+(?:par|pe)?\s*push(?:\s+karo|\s+kar\s+do)?[.!?]?$", re.IGNORECASE), "push"),
]

# Negative constraint patterns ("backend mat chhedna", "existing UI mat todna", "sirf frontend change karna")
_NEGATIVE_CONSTRAINT_PATTERNS = re.compile(
    r"\b(?:"
    r"(?:backend|database|db|server|existing\s+ui|ui|design|code)\s+(?:mat|don'?t|never|nahi)\s+(?:chhedna|todna|badalna|change|touch|delete|modify)|"
    r"(?:mat|don'?t|never|nahi)\s+(?:chhedna|todna|badalna|change\s+karna|touch|delete)\s+(?:backend|database|db|server|existing\s+ui|ui|design|code)?|"
    r"sirf\s+(?:frontend|ui|client|page)\s+(?:change\s+karna|rakhna|bana)"
    r")\b",
    re.IGNORECASE,
)

# Correction patterns ("nahi blue hatao, black rakho", "blue nahi black karo", "nahi black karo", "replace X with Y")
_CORRECTION_PATTERNS = re.compile(
    r"^(?:"
    r"(?P<old0>\w+)\s+nahi[,\s]+(?P<new0>.+?)(?:\s+karo|\s+rakho)?|"
    r"(?:nahi|nhi|no)[,\s]+(?P<old1>\w+)\s+(?:hatao|delete\s+karo|remove\s+karo)[,\s]+(?P<new1>.+?)\s+(?:rakho|karo|daalo|use\s+karo)|"
    r"(?:nahi|nhi|no)[,\s]+(?P<old2>\w+)\s+nahi\s+(?P<new2>.+?)(?:\s+karo|\s+rakho)?|"
    r"(?:nahi|nhi|no)[,\s]+(?P<new3>.+?)\s+(?:rakho|karo|daalo|use\s+karo)|"
    r"(?:nahi|nhi|no)[,\s]+(?P<new4>.+)"
    r")[.!?]?$",
    re.IGNORECASE,
)

# Requirement addition hints when an active task is running
_REQUIREMENT_HINTS = re.compile(
    r"\b("
    r"dark\s+theme|light\s+theme|dark\s+mode|light\s+mode|responsive|mobile\s+friendly|"
    r"animation|navbar|nav\s+bar|menu|header|footer|hero\s+section|sidebar|"
    r"clean\s+ui|modern\s+ui|minimalist|minimal|"
    r"python\s+me|python\s+mein|javascript\s+me|react\s+me|html\s+css\s+me|"
    r"black\s+color|white\s+color|blue\s+color|red\s+color|"
    r"login\s+page|signup\s+page|contact\s+form|about\s+us"
    r")\b",
    re.IGNORECASE,
)

_REQUIREMENT_STRUCTURE = re.compile(
    r"^(?:is(?:me|mein)?\s+|aur\s+)?"
    r"(?P<req>.+?)\s+"
    r"(?:rakhna|rakho|hona\s+chahiye|bhi\s+hona\s+chahiye|bhi\s+add\s+karo|bhi|daal\s+do|daalo|add\s+karo|use\s+karna)[.!?]?$",
    re.IGNORECASE,
)

# Interruption queries that ask about system status or casual questions
_INTERRUPTION_QUERIES = re.compile(
    r"^(?:waise\s+|by\s+the\s+way\s+|accha\s+)?"
    r"(?:kya\s+)?(?:bluetooth|wifi|internet|battery|sound|volume|time|weather|mausam)\s+"
    r"(?:on\s+hai|off\s+hai|kaisa\s+hai|kitna\s+hai|chal\s+raha\s+hai|check\s+karo)[?.]?$",
    re.IGNORECASE,
)

# Resume task specific queries ("coffee wala continue karo", "Notepad wale task pe wapas chalo", "wapas coffee website pe aao")
_RESUME_SPECIFIC_TASK = re.compile(
    r"^(?:ab\s+|wapas\s+)?(?P<hint>.+?)\s+(?:wale|wala|wali)?\s*(?:task\s+)?(?:pe|par)?\s*(?:continue|resume|wapas\s+shuru|wapas\s+chalo|wapas\s+jao|wapas\s+aao|chalo|jao|aage\s+badhao)(?:\s+karo)?$",
    re.IGNORECASE,
)


# ══════════════════════════════════════════════════════════════════
# Nova Conversation Engine
# ══════════════════════════════════════════════════════════════════

class NovaConversationEngine:
    """
    Goal Understanding & Context Resolution Engine.

    Pipeline per request:
      1. Pronoun/reference resolution using session context
      2. Domain classification (multi-domain aware)
      3. Intent extraction (LLM if available, rule-based fallback)
      4. Ambiguity check (threshold: >= 5 equally plausible targets)
      5. GoalObject construction
      6. Session context update
    """

    def __init__(self):
        self._sessions: Dict[str, ConversationContext] = {}
        self._lock = threading.Lock()
        self._groq_client = None
        logger.info("[CONVERSATION_ENGINE] NovaConversationEngine initialized.")

    # ── Public API ────────────────────────────────────────────────

    def resolve_conversational_utterance(
        self,
        text: str,
        session_id: str = "default",
    ) -> ResolvedUtterance:
        """
        Main Conversational Reference & Continuity Resolver.
        Translates short user utterances ('banao', 'run karo', 'usko kholo')
        into fully-qualified, context-aware command strings.

        Spec Sections 3, 4, 5, 10, 11, 13, 14, 19, 20, 21:
          - "Banao" -> Continues active goal (e.g. coffee website creation)
          - "Dark theme rakhna" -> Adds requirement to active goal
          - "Nahi black karo" -> Corrects requirement
          - "Backend mat chhedna" -> Adds negative constraint
          - "Usko VS Code me kholo" -> Resolves 'usko' to active folder/target
          - "Usme calculator ka code likho" -> Resolves 'usme' to active project
          - "Waise Bluetooth on hai?" -> Pauses active task, allows interruption
          - "Coffee wala continue karo" -> Resumes paused coffee task
        """
        raw = text.strip()
        session = self._get_or_create_session(session_id)

        # Pull active context from TargetMemory
        active_ctx = None
        try:
            from modules.nova_context_engine import get_target_memory
            active_ctx = get_target_memory().get_active_context(session_id)
        except Exception as te:
            logger.debug("[CONVERSATION_ENGINE] ActiveContext lookup note: %s", te)

        # Sync active_ctx fields onto session
        current_goal = getattr(active_ctx, "current_goal", "") or session.current_goal
        current_project = getattr(active_ctx, "current_project", "") or session.current_project
        current_folder = getattr(active_ctx, "current_folder", "") or session.current_folder
        current_file = getattr(active_ctx, "current_file", "") or session.current_file
        current_target = getattr(active_ctx, "current_target", "") or session.current_target
        requirements = list(getattr(active_ctx, "requirements", [])) or list(session.requirements)
        negative_constraints = list(getattr(active_ctx, "negative_constraints", [])) or list(session.negative_constraints)

        # ── 1. Check Specific Task Resumption ("Coffee wala continue karo", "wapas ... pe aao") ──
        m_resume = _RESUME_SPECIFIC_TASK.match(raw)
        if m_resume:
            hint = m_resume.group("hint").strip()
            resumed_goal = ""
            if active_ctx:
                resumed_goal = active_ctx.resume_task(hint)
            if not resumed_goal:
                # Try episodic store via TaskResumeEngine
                try:
                    from modules.nova_task_resume_engine import get_resume_engine
                    ep = get_resume_engine().find_episode(raw, session.to_dict())
                    if ep:
                        resumed_goal = ep.goal
                        if active_ctx:
                            active_ctx.current_goal = ep.goal
                            if ep.project_path:
                                active_ctx.current_project = ep.task_name
                                active_ctx.current_folder = ep.project_path
                                active_ctx.current_target = ep.project_path
                except Exception as re_err:
                    logger.debug("[CONVERSATION_ENGINE] Task resume lookup note: %s", re_err)

            if resumed_goal:
                resolved_text = f"Continue task: {resumed_goal}"
                logger.info("[CONVERSATION_ENGINE] Resumed task '%s' -> %s", hint, resolved_text)
                return ResolvedUtterance(
                    original_text=raw,
                    resolved_text=resolved_text,
                    is_continuation=True,
                    active_goal=resumed_goal,
                    accumulated_requirements=requirements,
                    negative_constraints=negative_constraints,
                    confidence="HIGH",
                    intent_type="continue_task",
                    explanation=f"Resumed previous task matching '{hint}'",
                )

        # ── 2. Check Negative Constraints ("Backend mat chhedna", "existing UI mat todna") ──
        m_neg = _NEGATIVE_CONSTRAINT_PATTERNS.search(raw)
        if m_neg:
            constraint_text = m_neg.group(0).strip()
            if active_ctx:
                active_ctx.add_negative_constraint(constraint_text)
            if constraint_text not in session.negative_constraints:
                session.negative_constraints.append(constraint_text)
            logger.info("[CONVERSATION_ENGINE] Negative constraint added: '%s'", constraint_text)
            return ResolvedUtterance(
                original_text=raw,
                resolved_text=f"Constraint noted: {constraint_text}",
                is_continuation=True,
                active_goal=current_goal,
                accumulated_requirements=requirements,
                negative_constraints=session.negative_constraints,
                confidence="HIGH",
                intent_type="constraint_update",
                explanation=f"Recorded negative constraint: '{constraint_text}'",
            )

        # ── 3. Check Corrections ("Nahi blue hatao, black rakho", "blue nahi black karo", "nahi black karo") ──
        m_corr = _CORRECTION_PATTERNS.match(raw)
        if m_corr and current_goal:
            old_item = (m_corr.group("old0") or m_corr.group("old1") or m_corr.group("old2") or "").strip()
            new_item = (m_corr.group("new0") or m_corr.group("new1") or m_corr.group("new2") or m_corr.group("new3") or m_corr.group("new4") or "").strip()
            if new_item:
                if active_ctx:
                    active_ctx.correct_requirement(old_item, new_item)
                    requirements = list(active_ctx.requirements)
                    session.requirements = list(requirements)
                else:
                    if old_item:
                        session.requirements = [r for r in session.requirements if old_item.lower() not in r.lower()]
                    session.requirements.append(new_item)
                    requirements = list(session.requirements)
                logger.info("[CONVERSATION_ENGINE] Correction applied: replaced '%s' with '%s'", old_item, new_item)
                return ResolvedUtterance(
                    original_text=raw,
                    resolved_text=f"Updated requirement for {current_goal}: {new_item}" + (f" (removed {old_item})" if old_item else ""),
                    is_continuation=True,
                    is_correction=True,
                    active_goal=current_goal,
                    accumulated_requirements=requirements,
                    negative_constraints=negative_constraints,
                    confidence="HIGH",
                    intent_type="correction",
                    explanation=f"Applied user correction replacing '{old_item}' with '{new_item}'",
                )

        # ── 4. Check Pure Continuation Commands ("Banao", "Karo", "Continue", "Aage badho") ──
        # If user says "Banao." while an active goal exists (e.g. coffee website), resolve to the goal!
        if _PURE_CONTINUATION_PATTERNS.match(raw):
            if current_goal:
                full_goal = current_goal
                req_parts = []
                if requirements:
                    req_parts.append(f"Requirements: {', '.join(requirements)}")
                if negative_constraints:
                    req_parts.append(f"Constraints: {', '.join(negative_constraints)}")
                if req_parts:
                    full_goal += f" ({'; '.join(req_parts)})"

                logger.info(
                    "[CONVERSATION_ENGINE] Pure continuation '%s' resolved to active goal: '%s'",
                    raw, full_goal
                )
                return ResolvedUtterance(
                    original_text=raw,
                    resolved_text=full_goal,
                    is_continuation=True,
                    active_goal=current_goal,
                    target_entity=current_project or current_target,
                    accumulated_requirements=requirements,
                    negative_constraints=negative_constraints,
                    confidence="HIGH",
                    intent_type="continue_task",
                    explanation=f"Resolved short command '{raw}' against active goal '{current_goal}'",
                )

        # ── 5. Check Action Continuations on Active Project/Target ("Ab run karo", "Error fix karo", "Ab test karo") ──
        for action_pat, action_name in _ACTION_CONTINUATION_PATTERNS:
            if action_pat.match(raw):
                target = current_file or current_project or current_folder or current_target or current_goal
                if target:
                    if action_name == "run":
                        resolved_text = f"Run and execute active target: {target}"
                    elif action_name == "test":
                        resolved_text = f"Test and verify active target: {target}"
                    elif action_name == "fix":
                        resolved_text = f"Fix error in active target: {target}"
                    elif action_name == "deploy":
                        resolved_text = f"Deploy active target: {target}"
                    elif action_name == "push":
                        resolved_text = f"Push active target {target} to GitHub"
                    else:
                        resolved_text = f"{action_name.title()} active target: {target}"

                    logger.info(
                        "[CONVERSATION_ENGINE] Action '%s' on active target: '%s'",
                        action_name, target
                    )
                    return ResolvedUtterance(
                        original_text=raw,
                        resolved_text=resolved_text,
                        is_continuation=True,
                        active_goal=current_goal,
                        target_entity=target,
                        accumulated_requirements=requirements,
                        negative_constraints=negative_constraints,
                        confidence="HIGH",
                        intent_type="action_on_target",
                        explanation=f"Resolved action '{action_name}' on active target '{target}'",
                    )

        # ── 6. Check Requirement Additions When an Active Task Exists ──
        # e.g., "Dark theme rakhna", "Responsive bhi", "Homepage me menu rakhna", "Python me"
        if current_goal:
            m_struct = _REQUIREMENT_STRUCTURE.match(raw)
            m_hints = _REQUIREMENT_HINTS.search(raw)
            words = raw.split()
            is_naming = bool(re.search(r"\b(?:naam|name)\b", raw, re.IGNORECASE))
            # If matches requirement hint or structure, and is a concise attribute (<= 7 words)
            if not is_naming and (m_hints or m_struct) and len(words) <= 7:
                req_text = m_struct.group("req").strip() if m_struct else raw
                if active_ctx:
                    active_ctx.add_requirement(req_text)
                    requirements = list(active_ctx.requirements)
                if req_text not in session.requirements:
                    session.requirements.append(req_text)
                    requirements = list(session.requirements)

                logger.info(
                    "[CONVERSATION_ENGINE] Added requirement to goal '%s': '%s'",
                    current_goal, req_text
                )
                return ResolvedUtterance(
                    original_text=raw,
                    resolved_text=f"Requirement added for {current_goal}: {req_text}",
                    is_continuation=True,
                    active_goal=current_goal,
                    accumulated_requirements=requirements,
                    negative_constraints=negative_constraints,
                    confidence="HIGH",
                    intent_type="requirement_update",
                    explanation=f"Added requirement '{req_text}' to active goal '{current_goal}'",
                )

        # ── 7. Check Task Interruption ("Waise Bluetooth on hai?", "Aaj weather kaisa hai?") ──
        if current_goal and _INTERRUPTION_QUERIES.match(raw):
            if active_ctx:
                active_ctx.pause_task(current_goal)
            logger.info("[CONVERSATION_ENGINE] Task interruption detected: '%s' (paused active task '%s')", raw, current_goal)
            return ResolvedUtterance(
                original_text=raw,
                resolved_text=raw,
                is_interruption=True,
                active_goal=current_goal,
                accumulated_requirements=requirements,
                negative_constraints=negative_constraints,
                confidence="HIGH",
                intent_type="interruption",
                explanation="Topic interruption: active task paused for system check / question",
            )

        # ── 8. Pronoun & Reference Resolution ("Usko VS Code me kholo", "Usme calculator code likho") ──
        resolved_pronouns = self._resolve_references(raw, session)
        if resolved_pronouns != raw:
            logger.info("[CONVERSATION_ENGINE] Pronoun resolved: '%s' -> '%s'", raw, resolved_pronouns)
            return ResolvedUtterance(
                original_text=raw,
                resolved_text=resolved_pronouns,
                reference_resolved=True,
                active_goal=current_goal,
                target_entity=current_project or current_folder or current_file or current_target,
                accumulated_requirements=requirements,
                negative_constraints=negative_constraints,
                confidence="HIGH",
                intent_type="general",
                explanation=f"Resolved pronouns/references to active context: {current_target or current_project}",
            )

        # ── 9. Fallback: Standalone Utterance ──
        return ResolvedUtterance(
            original_text=raw,
            resolved_text=raw,
            active_goal=current_goal,
            target_entity=current_target,
            accumulated_requirements=requirements,
            negative_constraints=negative_constraints,
            confidence="MEDIUM",
            intent_type="new_task" if len(raw.split()) > 3 else "general",
            explanation="Unmodified utterance",
        )


    # ── Cross-Session Memory: Temporal Reference Resolution ──────────

    def _resolve_temporal_reference(self, message: str):
        """
        Detect temporal references in user message and resolve to project(s).
        Handles: "kal", "yesterday", "pichle", "last time", "pehle wala", "abhi wala" etc.
        Returns: (ProjectRecord, resolved_description) or (None, None)
        """
        import re
        import time
        msg = message.lower()

        # Temporal patterns with time window mapping
        temporal_patterns = [
            # Hindi temporal references
            (r'\b(?:kal|kal\s+wala|kal\s+wali|kal\s+ka|kal\s+ki)\b', 'yesterday', 86400),
            (r'\b(?:parso|parson)\b', 'day_before', 172800),
            (r'\b(?:pichle|pichli|pichhle|pichhli|pehle\s+wala|pehle\s+wali|last\s+time)\b', 'recent', 604800),
            (r'\b(?:abhi\s+wala|abhi\s+wali|current|latest)\b', 'current', 3600),
            # English temporal references
            (r'\b(?:yesterday|yesterday\'s)\b', 'yesterday', 86400),
            (r'\b(?:last\s+week|pichhle\s+hafte|pichle\s+hafte)\b', 'last_week', 604800),
            (r'\b(?:today|aaj|aaj\s+ka|aaj\s+ki|aaj\s+wala)\b', 'today', 86400),
            (r'\b(?:earlier|pehle)\b', 'recent', 259200),
        ]

        matched_window = None
        matched_label = None
        for pattern, label, window_secs in temporal_patterns:
            if re.search(pattern, msg, re.I):
                matched_window = window_secs
                matched_label = label
                break

        if matched_window is None:
            return None, None

        # Query ProjectMemoryStore for projects within time window
        try:
            from modules.nova_project_memory import get_project_memory_store
            store = get_project_memory_store()
            recent_projects = store.get_recent(limit=10)

            from datetime import datetime, timedelta
            now = time.time()
            today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            cutoff = now - matched_window
            if matched_label == 'yesterday':
                yesterday_start = today_start - 86400
                candidates = [
                    p for p in recent_projects
                    if p.updated_at >= yesterday_start and p.updated_at < today_start
                ]
                if not candidates:
                    cutoff_upper = now - 43200
                    candidates = [p for p in recent_projects if cutoff <= p.updated_at <= cutoff_upper]
            elif matched_label == 'today' or matched_label == 'current':
                candidates = [
                    p for p in recent_projects
                    if p.updated_at >= today_start
                ]
            else:
                candidates = [
                    p for p in recent_projects
                    if p.updated_at >= cutoff
                ]

            if not candidates:
                candidates = recent_projects[:3]

            keywords = re.sub(
                r'\b(?:kal|parso|pichle|pichli|pehle|abhi|yesterday|last|today|aaj|wala|wali|ka|ki|ke|website|site|project|folder|css|edit|rewrite|update|banao)\b',
                '', msg, flags=re.I
            ).strip().split()
            keywords = [w for w in keywords if len(w) > 2]

            best_match = None
            best_score = 0
            for proj in candidates:
                score = 0
                proj_text = f"{proj.name} {proj.project_type} {proj.technology} {proj.framework}".lower()
                for kw in keywords:
                    if kw in proj_text:
                        score += 2
                if score > best_score:
                    best_score = score
                    best_match = proj
                elif score == best_score and score == 0 and not keywords and not best_match:
                    best_match = proj

            if not best_match and not keywords and candidates:
                best_match = candidates[0]

            if best_match:
                logger.info(
                    "[TEMPORAL_RESOLVE] '%s' resolved to project '%s' (path=%s, age=%.1fh)",
                    matched_label, best_match.name, best_match.workspace_path, best_match.age_hours
                )
                return best_match, f"project:{best_match.name}"

        except Exception as e:
            logger.debug("[TEMPORAL_RESOLVE] Error: %s", e)

        return None, None

    def recall_project_context(self, message: str, session_id: str = "default"):
        """
        Public API: Check if user message references a previous project via temporal
        or name-based references. Returns enriched context dict or None.
        Used by MasterPlanner._understand() for cross-session recall.
        """
        # 1. Try temporal resolution
        proj, desc = self._resolve_temporal_reference(message)
        if proj:
            return {
                "recalled_project": proj,
                "workspace_path": proj.workspace_path,
                "project_name": proj.name,
                "project_type": proj.project_type,
                "technology": proj.technology,
                "framework": proj.framework,
                "artifacts": proj.artifacts,
                "source": "temporal_reference",
            }

        # 2. Try name-based search
        try:
            import re
            from modules.nova_project_memory import get_project_memory_store
            store = get_project_memory_store()

            # "coffee website", "portfolio project", etc.
            name_patterns = [
                r'(?:wala|wali|ka|ki|ke)\s+(\w[\w\s]{2,20})(?:\s+(?:project|website|app|site|page))?',
                r'(\w[\w\s]{2,20})\s+(?:wala|wali|ka|ki|ke)\s+(?:project|website|app|site|page|kaam)',
                r'(\w[\w\s]{2,20})\s+(?:project|website|app|site)\s+(?:ko|ka|ki|mein|me|pe)',
            ]
            for pat in name_patterns:
                m = re.search(pat, message, re.I)
                if m:
                    search_term = m.group(1).strip()
                    if len(search_term) > 2:
                        matches = store.search(search_term, limit=3)
                        if matches:
                            best = matches[0]
                            logger.info("[RECALL] Name-based recall: '%s' -> '%s'", search_term, best.name)
                            return {
                                "recalled_project": best,
                                "workspace_path": best.workspace_path,
                                "project_name": best.name,
                                "project_type": best.project_type,
                                "technology": best.technology,
                                "framework": best.framework,
                                "artifacts": best.artifacts,
                                "source": "name_reference",
                            }
        except Exception as e:
            logger.debug("[RECALL] Name-based recall error: %s", e)

        return None

    def understand(
        self,
        user_message: str,
        session_ctx: Optional[Dict[str, Any]] = None,
        session_id: str = "default",
    ) -> ConversationGoalObject:
        """
        Main entry: converts raw user_message -> ConversationGoalObject.
        Uses session_ctx and ActiveContext for conversational and pronoun resolution.
        """
        session = self._get_or_create_session(session_id, session_ctx)

        # Step 0: Conversational Utterance Resolution (handles 'banao', requirements, corrections)
        resolved_utt = self.resolve_conversational_utterance(user_message, session_id=session_id)

        # Step 1: Use resolved text
        resolved_msg = resolved_utt.resolved_text
        is_followup = resolved_utt.is_continuation or resolved_utt.reference_resolved or (resolved_msg != user_message)

        # Step 2: Domain classification
        domains = self.classify_domain(resolved_msg)

        # Step 3: Extract intent
        goal_obj = self._extract_intent(resolved_msg, user_message, domains, session)
        goal_obj.is_followup = is_followup
        goal_obj.resolved_from_context = is_followup

        # Attach accumulated requirements & negative constraints
        if resolved_utt.accumulated_requirements:
            for req in resolved_utt.accumulated_requirements:
                if req not in goal_obj.constraints:
                    goal_obj.constraints.append(req)
        if resolved_utt.negative_constraints:
            for neg in resolved_utt.negative_constraints:
                if neg not in goal_obj.constraints:
                    goal_obj.constraints.append(f"DO NOT: {neg}")

        # Step 4: Update session
        session.current_goal = goal_obj.goal
        session.last_domain = domains
        session.add_turn(user_message, goal_obj.to_dict())

        # Also writeback to TargetMemory ActiveContext
        try:
            from modules.nova_context_engine import get_target_memory
            tm = get_target_memory()
            tm.update_context(
                session_id=session_id,
                current_goal=goal_obj.goal,
                current_target=goal_obj.target_application or session.current_target,
            )
        except Exception as te:
            logger.debug("[CONVERSATION_ENGINE] TargetMemory writeback note: %s", te)

        return goal_obj

    def classify_domain(self, goal: str) -> List[str]:
        """
        Classifies a goal into one or more domain labels.
        Returns list from: INFORMATION, WEB, CODE, DATA, FILE, COMMUNICATION,
                            SYSTEM, DATABASE, DEPLOYMENT, IMAGE, VIDEO, FINANCE,
                            RESEARCH, MULTI-DOMAIN
        """
        t = goal.lower()
        domains = []
        for domain, keywords in _DOMAIN_RULES.items():
            if any(k in t for k in keywords):
                domains.append(domain)

        # INFORMATION is the fallback
        if not domains:
            domains.append("INFORMATION")

        # Label as MULTI-DOMAIN when > 1 primary domain detected
        if len(domains) > 1:
            domains.append("MULTI-DOMAIN")

        return domains

    def resolve_context(
        self,
        goal_text: str,
        session_ctx: Dict[str, Any],
    ) -> str:
        """
        Resolves pronouns and references to concrete targets.
        Examples:
          'isko open karo'    -> 'C:/Users/me/Desktop/MyProject open karo'
          'usse delete karo'  -> '<last_file> delete karo'
          'that folder'       -> '<current_folder>'
        """
        session = ConversationContext(session_id="_temp")
        for k, v in session_ctx.items():
            if hasattr(session, k):
                setattr(session, k, v)
        return self._resolve_references(goal_text, session)

    def check_ambiguity(self, goal: str, session_ctx: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """
        Returns a clarification question ONLY when the request is genuinely ambiguous.
        Rule: do NOT ask if session context provides enough info.
        Rule: ask only when >= 5 equally plausible interpretations exist.
        Spec Section 8: Minimal clarification philosophy.
        """
        t = goal.strip().lower()
        # Vague single-word references with no session context
        vague = {"it", "that", "this", "isko", "usko", "ye", "woh", "yeh"}
        if t in vague and not (session_ctx or {}).get("current_target"):
            return f"Sir, '{goal}' se kya matlab hai? Kaunsi cheez ke baare mein baat kar rahe hain?"
        # Completely empty
        if len(t) < 2:
            return "Sir, kya karna chahte hain? Thoda bataiye."
        return None  # No clarification needed

    def update_context(self, session_id: str, result: Dict[str, Any]) -> None:
        """Updates session context after a verified task result."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session:
                session.update_from_result(result)
        # Also sync to TargetMemory ActiveContext
        try:
            from modules.nova_context_engine import get_target_memory
            tm = get_target_memory()
            tm.update_context(session_id=session_id, **result)
        except Exception:
            pass

    def get_session_context(self, session_id: str) -> Dict[str, Any]:
        """Returns serializable session context for a given session."""
        with self._lock:
            session = self._sessions.get(session_id)
            return session.to_dict() if session else {}

    # ── Reference Resolution ──────────────────────────────────────

    def _resolve_references(self, text: str, session: ConversationContext) -> str:
        """
        Replaces pronouns/references with concrete values from session context & TargetMemory.
        Covers: isko, usko, isme, usme, yeh, woh, wahi, same, same wala, upar wala, pehle wala,
        jo abhi banaya, jo kal kiya tha, that project, this file, this folder.
        """
        resolved = text

        # ── Step 0: Pull latest state from TargetMemory ActiveContext ──
        active_target = session.current_target
        active_folder = session.current_folder
        active_file = session.current_file
        active_project = getattr(session, "current_project", "")
        active_app = session.current_application
        act = None

        try:
            from modules.nova_context_engine import get_target_memory
            tm = get_target_memory()
            act = tm.get_active_context(session.session_id)
            if act:
                active_target = act.current_target or active_target
                active_folder = act.current_folder or active_folder
                active_file = act.current_file or active_file
                active_project = act.current_project or active_project
                active_app = act.current_application or active_app
            tm_resolved, _ = tm.resolve_reference(text, session.session_id)
            if tm_resolved != text:
                resolved = tm_resolved
        except Exception as te:
            logger.debug("[CONVERSATION_ENGINE] TargetMemory resolution note: %s", te)

        _STOP_WORDS = {"ek", "naya", "nayi", "new", "this", "that", "par", "pe", "ka", "ki", "ke", "koi", "ye", "woh"}
        intra_m = re.search(r'([a-zA-Z0-9_\-\.]+)\s+(?:naam\s+ka\s+)?folder\s+(?:banao|bana|create|make)', text, flags=re.IGNORECASE)
        if not intra_m:
            intra_m = re.search(r'(?:create|make|banao)\s+(?:ek\s+)?(?:a\s+)?folder\s+(?:named\s+|called\s+)?([a-zA-Z0-9_\-\.]+)', text, flags=re.IGNORECASE)
        if intra_m and intra_m.group(1).strip().lower() not in _STOP_WORDS:
            active_folder = f"{intra_m.group(1).strip()} folder"

        intra_file_m = re.search(r'([a-zA-Z0-9_\-\.]+)\s+(?:naam\s+ki\s+)?file\s+(?:banao|bana|create|make)', text, flags=re.IGNORECASE)
        if not intra_file_m:
            intra_file_m = re.search(r'(?:create|make|banao)\s+(?:ek\s+)?(?:a\s+)?file\s+(?:named\s+|called\s+)?([a-zA-Z0-9_\-\.]+)', text, flags=re.IGNORECASE)
        if intra_file_m and intra_file_m.group(1).strip().lower() not in _STOP_WORDS:
            active_file = intra_file_m.group(1).strip()

        primary_target = active_file or active_folder or active_project or active_target

        # ── Step 1: Pronoun substitution (usko, isko, ye, woh) ──
        # "usko VS Code me kholo" -> "CD folder ko VS Code me kholo"
        if active_folder:
            resolved = re.sub(r'\b(us\s+folder\s+ko|is\s+folder\s+ko)\b', lambda m: f"{active_folder} ko", resolved, flags=re.IGNORECASE)
            resolved = re.sub(r'\b(usko|us\s+ko)\b', lambda m: f"{active_folder} ko", resolved, flags=re.IGNORECASE)
        elif primary_target:
            resolved = re.sub(r'\b(usko|us\s+ko|isko|is\s+ko)\b', lambda m: f"{primary_target} ko", resolved, flags=re.IGNORECASE)

        if active_file:
            resolved = re.sub(r'\b(is\s+file\s+ko|us\s+file\s+ko)\b', lambda m: f"{active_file} ko", resolved, flags=re.IGNORECASE)
            resolved = re.sub(r'\b(isko|is\s+ko)\b', lambda m: f"{active_file} ko", resolved, flags=re.IGNORECASE)

        # ── Step 2: In-container / Project resolution (isme, usme, usi mein, usmein) ──
        # "usme calculator ka code likho" -> "CD mein calculator ka code likho"
        container_target = active_project or active_folder or active_file or active_target
        if container_target:
            _IN_CONTAINER_REFS = re.compile(
                r'\b(isme|is\s+mein|isme\s+bhi|usi\s+mein|us\s+mein|usme|usmein|'
                r'is\s+project\s+me(?:in)?|us\s+project\s+me(?:in)?|is\s+folder\s+me(?:in)?|us\s+folder\s+me(?:in)?)\b',
                re.IGNORECASE,
            )
            resolved = _IN_CONTAINER_REFS.sub(lambda m: f"{container_target} mein", resolved)

        # ── Step 3: English pronouns ──
        if active_file:
            resolved = re.sub(r'\b(this\s+file|that\s+file|the\s+file)\b', lambda m: active_file, resolved, flags=re.IGNORECASE)
        if active_folder:
            resolved = re.sub(r'\b(this\s+folder|that\s+folder|the\s+folder)\b', lambda m: active_folder, resolved, flags=re.IGNORECASE)
        if active_app:
            resolved = re.sub(r'\b(this\s+app|that\s+app|the\s+app|this\s+application)\b', lambda m: active_app, resolved, flags=re.IGNORECASE)

        # ── Step 4: Identity references (wahi, wahi wala, same, same wala, pehle wala, jo abhi banaya) ──
        _SAME_REFS = re.compile(
            r'\b(wahi\s+wala|same\s+wala|wahi\s+project|same\s+project|same\s+code|'
            r'pehle\s+wala|previous\s+one|that\s+project|jo\s+abhi\s+banaya)\b',
            re.IGNORECASE,
        )
        if primary_target and _SAME_REFS.search(resolved):
            resolved = _SAME_REFS.sub(lambda m: primary_target, resolved)

        # ── Step 5: Temporal & Episodic references (Spec Section 18: kal wala, kal jo website, yesterday, parson) ──
        _TEMPORAL_REFS = re.compile(
            r'\b(woh\s+wala\s+kaam|kal\s+wala(?:\s+project|\s+task)?|purana\s+wala|pehle\s+wala\s+project|'
            r'last\s+task|previous\s+task|wo\s+project|yesterday(?:\'s)?\s+(?:task|project|website)?|'
            r'kal\s+(?:jo\s+)?(?:website|project|kaam|code|app)?\s*(?:banay[ia]|banayi|banaya)\s*(?:th[ia]|thi|tha)?)\b',
            re.IGNORECASE,
        )
        if _TEMPORAL_REFS.search(resolved):
            try:
                from modules.nova_task_resume_engine import get_resume_engine
                now = time.time()
                # Determine temporal range
                text_lower = text.lower()
                time_range = None
                if "kal" in text_lower or "yesterday" in text_lower:
                    time_range = (now - 172800, now)
                elif "parson" in text_lower:
                    time_range = (now - 259200, now - 86400)
                elif "aaj" in text_lower or "today" in text_lower:
                    time_range = (now - 43200, now + 3600)

                ep = get_resume_engine().find_episode(text, session.to_dict())
                if ep:
                    ep_target = ep.project_path or ep.task_name or ep.goal
                    resolved = _TEMPORAL_REFS.sub(lambda m: ep_target, resolved)
                    logger.info("[CONVERSATION_ENGINE] Historical reference resolved to episode: '%s'", ep_target)
            except Exception as ep_err:
                logger.debug("[CONVERSATION_ENGINE] Historical episode lookup note: %s", ep_err)

        # ── Step 6: Candidate Scoring Fallback via ReferentResolutionEngine (Spec Section 6) ──
        vague_patterns = [r'\b(isko|usko|isme|usme|this|that|it|same|wahi)\b']
        if any(re.search(pat, resolved, flags=re.IGNORECASE) for pat in vague_patterns):
            try:
                from modules.nova_referent_resolver import get_referent_resolver
                resolver = get_referent_resolver()
                ctx_to_use = act if 'act' in locals() and act else session
                res_result = resolver.resolve(text, ctx_to_use)
                if not res_result.clarification_needed and res_result.resolved_target:
                    resolved = re.sub(r'\b(isko|usko|isse|usse|it|that|this)\b', lambda m: f"{res_result.resolved_target} ko", resolved, flags=re.IGNORECASE)
                    resolved = re.sub(r'\b(isme|usme|in this|in that)\b', lambda m: f"{res_result.resolved_target} mein", resolved, flags=re.IGNORECASE)
                    logger.info("[CONVERSATION_ENGINE] ReferentResolutionEngine resolved '%s' -> '%s'", text, res_result.resolved_target)
            except Exception as _res_e:
                logger.debug("[CONVERSATION_ENGINE] Referent resolver fallback note: %s", _res_e)

        return resolved


    # ── Intent Extraction ─────────────────────────────────────────

    def _extract_intent(
        self,
        resolved_msg: str,
        original_msg: str,
        domains: List[str],
        session: ConversationContext,
    ) -> ConversationGoalObject:
        """
        Extracts structured intent. Tries Groq LLM first, falls back to rules.
        """
        # Try LLM extraction
        llm_result = self._try_llm_extraction(resolved_msg, domains)
        if llm_result:
            return llm_result

        # Rule-based extraction (always available offline)
        return self._rule_based_extraction(resolved_msg, original_msg, domains, session)

    def _try_llm_extraction(self, msg: str, domains: List[str]) -> Optional[ConversationGoalObject]:
        """
        Attempts Groq LLM-based goal extraction with JSON output.
        Returns None if Groq unavailable or output invalid.
        """
        try:
            groq_key = os.environ.get("GROQ_API_KEY", "")
            if not groq_key:
                return None
            from groq import Groq
            client = Groq(api_key=groq_key)
            prompt = f"""You are Nova's goal understanding layer. Extract intent from this user command.
Return JSON only:
{{
  "goal": "precise task description",
  "domain_class": {json.dumps(domains)},
  "environment": "app/website name if any",
  "target_site": "URL if web task",
  "search_query": "search query if any",
  "output": "expected output",
  "target_application": "app name or null",
  "target_files": [],
  "risk_level": "LOW|MEDIUM|HIGH|CRITICAL",
  "constraints": []
}}
Command: {msg}"""
            resp = client.chat.completions.create(
                model="meta-llama/llama-4-scout-17b-16e-instruct",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=400,
                response_format={"type": "json_object"},
            )
            raw = resp.choices[0].message.content or "{}"
            data = json.loads(raw)
            return ConversationGoalObject(
                goal=data.get("goal", msg),
                user_input=msg,
                environment=data.get("environment", ""),
                domain_class=domains,
                target_site=data.get("target_site", ""),
                search_query=data.get("search_query", ""),
                output=data.get("output", ""),
                target_application=data.get("target_application"),
                target_files=data.get("target_files", []),
                risk_level=data.get("risk_level", "LOW"),
                constraints=data.get("constraints", []),
            )
        except Exception as e:
            logger.debug("[CONVERSATION_ENGINE] LLM extraction note: %s", e)
            return None

    def _rule_based_extraction(
        self,
        msg: str,
        original: str,
        domains: List[str],
        session: ConversationContext,
    ) -> ConversationGoalObject:
        """
        Comprehensive rule-based extraction for offline / LLM-unavailable scenarios.
        Covers common patterns from the Nova spec golden test cases.
        """
        t = msg.lower()

        # Search query extraction
        search_query = ""
        for pattern in [r'search(?:ing)? (?:for )?["\']?(.+?)["\']?(?:$|on|in)', r'find (?:out )?(?:about )?(.+)', r'dhoondo (.+)', r'dhundho (.+)']:
            m = re.search(pattern, t, re.IGNORECASE)
            if m:
                search_query = m.group(1).strip()
                break

        # URL extraction
        url_match = re.search(r'https?://\S+|www\.\S+', msg)
        target_site = url_match.group(0) if url_match else ""

        # App name extraction
        app = None
        APP_PATTERNS = {
            "vscode": "code", "vs code": "code", "visual studio code": "code",
            "chrome": "chrome", "edge": "msedge", "firefox": "firefox",
            "notepad": "notepad", "calculator": "calc", "excel": "excel",
            "word": "winword", "powerpoint": "powerpnt", "powershell": "powershell",
            "cmd": "cmd", "terminal": "cmd", "explorer": "explorer",
        }
        for kw, app_id in APP_PATTERNS.items():
            if kw in t:
                app = app_id
                break

        # File extraction
        files = re.findall(r'[\w\-]+\.(?:py|js|ts|html|css|txt|json|md|xlsx|csv|pdf|docx)', msg)

        # Risk assessment
        risk = "LOW"
        if any(k in t for k in ("delete", "remove", "format", "install", "uninstall", "deploy", "drop table", "rm -rf")):
            risk = "HIGH"
        elif any(k in t for k in ("move", "rename", "overwrite", "kill", "terminate")):
            risk = "MEDIUM"

        return ConversationGoalObject(
            goal=msg,
            user_input=original,
            environment=session.current_application or app or "",
            domain_class=domains,
            target_site=target_site,
            search_query=search_query,
            output="",
            target_application=app,
            target_files=files,
            risk_level=risk,
            constraints=[],
            verification_required=True,
        )

    # ── Session Management ────────────────────────────────────────

    def _get_or_create_session(
        self,
        session_id: str,
        seed_ctx: Optional[Dict[str, Any]] = None,
    ) -> ConversationContext:
        with self._lock:
            if session_id not in self._sessions:
                session = ConversationContext(session_id=session_id)
                if seed_ctx:
                    for k, v in seed_ctx.items():
                        if hasattr(session, k) and v:
                            setattr(session, k, v)
                self._sessions[session_id] = session
            else:
                # Merge incoming seed_ctx onto existing session (for context bridging)
                session = self._sessions[session_id]
                if seed_ctx:
                    for k in ("current_folder", "current_file", "current_application", "current_target"):
                        if seed_ctx.get(k):
                            setattr(session, k, seed_ctx[k])
            return self._sessions[session_id]

    def clear_session(self, session_id: str) -> None:
        """Clears session history and context."""
        with self._lock:
            self._sessions.pop(session_id, None)


# ══════════════════════════════════════════════════════════════════
# Singleton Access
# ══════════════════════════════════════════════════════════════════

_conversation_engine: Optional[NovaConversationEngine] = None
_ce_lock = threading.Lock()


def get_conversation_engine() -> NovaConversationEngine:
    """Returns the canonical NovaConversationEngine singleton. Thread-safe."""
    global _conversation_engine
    if _conversation_engine is None:
        with _ce_lock:
            if _conversation_engine is None:
                _conversation_engine = NovaConversationEngine()
    return _conversation_engine
