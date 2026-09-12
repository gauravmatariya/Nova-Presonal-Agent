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
    current_target: str = ""        # last resolved file/folder/app
    current_application: str = ""
    current_file: str = ""
    current_folder: str = ""
    current_url: str = ""
    current_artifact: str = ""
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
        if result.get("current_application"):
            self.current_application = result["current_application"]
        self.updated_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "current_goal": self.current_goal,
            "current_target": self.current_target,
            "current_application": self.current_application,
            "current_file": self.current_file,
            "current_folder": self.current_folder,
            "current_url": self.current_url,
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

    def understand(
        self,
        user_message: str,
        session_ctx: Optional[Dict[str, Any]] = None,
        session_id: str = "default",
    ) -> ConversationGoalObject:
        """
        Main entry: converts raw user_message -> ConversationGoalObject.
        Uses session_ctx for pronoun resolution.
        """
        session = self._get_or_create_session(session_id, session_ctx)

        # Step 1: Resolve pronouns / follow-up references
        resolved_msg = self._resolve_references(user_message, session)
        is_followup = resolved_msg != user_message

        # Step 2: Domain classification
        domains = self.classify_domain(resolved_msg)

        # Step 3: Extract intent
        goal_obj = self._extract_intent(resolved_msg, user_message, domains, session)
        goal_obj.is_followup = is_followup
        goal_obj.resolved_from_context = is_followup

        # Step 4: Update session
        session.current_goal = goal_obj.goal
        session.last_domain = domains
        session.add_turn(user_message, goal_obj.to_dict())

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

    def check_ambiguity(self, goal: str, session_ctx: Dict[str, Any] = None) -> Optional[str]:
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

    def get_session_context(self, session_id: str) -> Dict[str, Any]:
        """Returns serializable session context for a given session."""
        with self._lock:
            session = self._sessions.get(session_id)
            return session.to_dict() if session else {}

    # ── Reference Resolution ──────────────────────────────────────

    def _resolve_references(self, text: str, session: ConversationContext) -> str:
        """
        Replaces pronouns/references with concrete values from session context.
        Covers: isko, usko, is file ko, us folder ko, that, this, it, yeh, woh
        """
        resolved = text
        # ── Step 0: Live TargetMemory Resolution (tabs, windows, loop searches, spatial) ──
        try:
            from modules.nova_context_engine import get_target_memory
            tm = get_target_memory()
            tm_resolved, tgt = tm.resolve_reference(text, session.session_id)
            if tm_resolved != text:
                resolved = tm_resolved
        except Exception as te:
            logger.debug("[CONVERSATION_ENGINE] TargetMemory resolution note: %s", te)

        # Hinglish pronoun -> target resolution
        HINGLISH_PATTERNS = [
            (r'\b(isko|is ko|is file ko|is cheez ko)\b', session.current_file or session.current_target),
            (r'\b(usko|us ko|us file ko|us cheez ko)\b', session.current_file or session.current_target),
            (r'\b(is folder ko|us folder ko)\b', session.current_folder or session.current_target),
            (r'\b(yeh|ye|woh)\s+(file|folder)\b', lambda m: f"{session.current_file or session.current_folder} {m.group(2)}"),
        ]
        for pattern, replacement in HINGLISH_PATTERNS:
            if callable(replacement):
                resolved = re.sub(pattern, replacement, resolved, flags=re.IGNORECASE)
            elif replacement:
                resolved = re.sub(pattern, replacement, resolved, flags=re.IGNORECASE)

        # English pronoun -> target
        if session.current_file:
            resolved = re.sub(r'\b(this file|that file|the file)\b', session.current_file, resolved, flags=re.IGNORECASE)
        if session.current_folder:
            resolved = re.sub(r'\b(this folder|that folder|the folder)\b', session.current_folder, resolved, flags=re.IGNORECASE)
        if session.current_application:
            resolved = re.sub(r'\b(this app|that app|the app|this application)\b', session.current_application, resolved, flags=re.IGNORECASE)

        # ── PROJECT-LEVEL RESOLUTION ─────────────────────────────
        # Handles: "isme", "usi mein", "same project", "us project mein",
        #          "wahi project", "same code", "usmein"
        # These resolve to the current project/folder being worked on.
        _PROJECT_REFS = re.compile(
            r'\b(isme|is\s+mein|isme\s+bhi|usi\s+mein|us\s+mein|usme|usmein|'
            r'same\s+project|same\s+code|wahi\s+project|wahi\s+wala|'
            r'usi\s+project|usi\s+file|is\s+project|is\s+app)\b',
            re.IGNORECASE,
        )
        current_project = (
            getattr(session, "current_project", "")
            or session.current_folder
            or session.current_file
            or session.current_target
        )
        if current_project and _PROJECT_REFS.search(resolved):
            # Append context annotation rather than replacing (agent can still use natural language)
            if "[PROJECT_CONTEXT:" not in resolved:
                resolved = resolved + f" [PROJECT_CONTEXT: {current_project}]"
                logger.debug(
                    "[CONVERSATION_ENGINE] Project reference resolved: '%s'",
                    current_project,
                )

        # ── TASK RESUME REFERENCE RESOLUTION ─────────────────────
        # Handles: "woh wala kaam", "kal wala project", "purana wala"
        # These inject the last known task context.
        _TASK_REFS = re.compile(
            r'\b(woh\s+wala\s+kaam|kal\s+wala|purana\s+wala|pehle\s+wala\s+project|'
            r'last\s+task|previous\s+task|wo\s+project)\b',
            re.IGNORECASE,
        )
        if _TASK_REFS.search(resolved):
            last_goal = getattr(session, "last_goal", "") or ""
            if last_goal and "[TASK_CONTEXT:" not in resolved:
                resolved = resolved + f" [TASK_CONTEXT: {last_goal[:80]}]"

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
