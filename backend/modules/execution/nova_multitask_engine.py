"""
NOVA Multitask Execution Engine — True Concurrent Multi-Goal Coordinator
═══════════════════════════════════════════════════════════════════════════
CONNECTION LAYER that wires existing components for real multitasking:

  GoalArbitrator  ← goal stack, priority, preemption
  MasterPlanner   ← 30-step loop, DAG, agent dispatch
  TaskScheduler   ← status tracking, checkpointing
  Orchestrator    ← execute_graph, parallelism, recovery
  ResourceLockMgr ← mutex locks, deadlock detection
  WebSocket       ← real-time progress broadcast

This module does NOT rewrite any existing component.
It COORDINATES them for concurrent multi-goal execution.

Architecture:
  USER REQUEST
    → decompose_multi_goal() → detect independent goals
    → GoalArbitrator.submit_goal() per goal
    → _goal_worker_thread() per goal (bounded ThreadPool)
    → MasterPlanner.run() inside each worker
    → WebSocket broadcasts progress in real-time
    → Resource locks prevent foreground conflicts
    → Goal completion triggers auto-resume of paused goals

Nova is FEMALE. All user-facing text uses female identity.
"""

from __future__ import annotations

import os
import re
import time
import uuid
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, Future
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Generator, List, Optional, Tuple, Set
from enum import Enum

logger = logging.getLogger("nova.multitask_engine")


# ═══════════════════════════════════════════════════════════════════
# 1. Multi-Goal Decomposition
# ═══════════════════════════════════════════════════════════════════

# Hinglish/English conjunctions that separate independent goals
_GOAL_SEPARATORS = [
    r'\baur\b(?:\s+saath\s+me)?',     # "aur", "aur saath me"
    r'\bsaath\s+me\b',                 # "saath me"
    r'\bplus\b',                        # "plus"
    r'\balso\b',                        # "also"
    r'\band\b',
    r'\band\s+also\b',                 # "and also"
    r'\beke\s+saath\b',               # "eke saath"
]

# Patterns indicating a SINGLE compound goal (do NOT split)
_COMPOUND_SINGLE_PATTERNS = [
    r'\b(?:and|aur)\s+(?:in it|to it|inside it|its|there|ismein|usmein|usi mein|iski|iske)\b',
    r'\band\s+(?:save|write|edit|update|open|run|deploy|test|show|preview|send)\s+(?:it|that|the result|the same)\b',
    r'aur\s+(isme|usme|uski|uske|usko|isko|woh|ye|usse)\b',    # Follow-up inside the same deliverable.
    r'aur\s+phir\b',                           # "aur phir" = sequential in same goal
    r'aur\s+baad\s+me\b',                      # "aur baad me" = sequential
    r'then\b',                                  # "then" = sequential
    r'after\s+that\b',                          # "after that" = sequential
    r'uske\s+baad\b',                          # "uske baad" = sequential
]

_COMPOUND_TYPOS = (
    (re.compile(r"\bopne\b", re.I), "open"),
    (re.compile(r"\bserch\b", re.I), "search"),
    (re.compile(r"\breserch\b", re.I), "research"),
    (re.compile(r"\bbaano\b", re.I), "banao"),
    (re.compile(r"\bbanaoo\b", re.I), "banao"),
    (re.compile(r"\bcomarce\b|\be-comarce\b|\becomarce\b", re.I), "ecommerce"),
    (re.compile(r"\bkardo\b", re.I), "kar do"),
    (re.compile(r"\bkholdo\b", re.I), "khol do"),
    (re.compile(r"\bfull\s+screen\b", re.I), "fullscreen"),
    (re.compile(r"\bdundo\b|\bdhundo\b", re.I), "dhoondo"),
)


def _normalize_multitask_text(text: str) -> str:
    t = str(text or "")
    for pat, repl in _COMPOUND_TYPOS:
        t = pat.sub(repl, t)
    return t


# Keywords indicating independent tasks when followed by different domains
_DOMAIN_KEYWORDS = {
    "website":    "CODE",    "web":        "CODE",    "app":       "CODE",
    "project":    "CODE",    "code":       "CODE",    "develop":   "CODE",
    "banao":      "CODE",    "build":      "CODE",    "create":    "CODE",
    "excel":      "DATA",    "spreadsheet":"DATA",    "csv":       "DATA",
    "data":       "DATA",    "clean":      "DATA",    "analyze":   "DATA",
    "research":   "RESEARCH","search":     "RESEARCH","find":      "RESEARCH",
    "reserch":    "RESEARCH","summarize":  "RESEARCH","batao":     "RESEARCH",
    "episodes":   "RESEARCH","information":"RESEARCH","jaankari":  "RESEARCH",
    "folder":     "FILE",    "file":       "FILE",    "notes":     "FILE",
    "directory":  "FILE",    "document":   "FILE",
    "bluetooth":  "SYSTEM",  "wifi":       "SYSTEM",  "volume":    "SYSTEM",
    "screenshot": "SYSTEM",  "battery":    "SYSTEM",
    "notepad":    "APP",     "calculator": "APP",     "chrome":    "APP",
    "youtube":    "APP",     "browser":    "APP",     "spotify":   "APP",
    "amazon":     "APP",     "flipkart":   "APP",     "netflix":   "APP",
    "video":      "APP",     "song":       "APP",     "music":     "APP",
    "fullscreen": "APP",     "playlist":   "APP",
    "email":      "COMM",    "whatsapp":   "COMM",    "message":   "COMM",
    "image":      "IMAGE",   "photo":      "IMAGE",   "picture":   "IMAGE",
}


def _detect_domain(text: str) -> str:
    """Detects the primary domain of a text snippet."""
    t = _normalize_multitask_text(text).lower().strip()
    for keyword, domain in _DOMAIN_KEYWORDS.items():
        if re.search(r"\b" + re.escape(keyword) + r"s?\b", t):
            return domain
    # Only classify unknown complete commands. The prediction never supplies
    # a verb, target, or executable action to the downstream router.
    if _has_task_action(t):
        from modules.intelligence.task_domain import infer_domain
        return infer_domain(t)
    return "GENERAL"


def _is_browser_or_media_chain(text: str) -> bool:
    """Keep single-platform browser/media step chains together as one sequential workflow."""
    t = _normalize_multitask_text(text).lower().strip()
    has_platform = bool(re.search(
        r"\b(youtube|spotify|netflix|amazon|flipkart|google|chrome|browser|video|song|music)\b",
        t,
    ))
    if not has_platform:
        return False
    # Never merge across genuinely separate desktop/system/coding domains.
    if re.search(
        r"\b(battery|wifi|bluetooth|volume|brightness|calculator|notepad|excel|word|folder|"
        r"website|webapp|web\s+app|email|whatsapp|message|weather|news|screenshot|photo)\b",
        t,
    ):
        return False
    verbs = re.findall(
        r"\b(open|kholo|khol|launch|search|dhundho|dhoondo|find|scroll|play|chalao|"
        r"pause|resume|fullscreen|first|second|third|fourth|fifth|1st|2nd|3rd|pehla|pehli|"
        r"dusra|dusri|doosra|doosri|teesra|teesri)\b",
        t,
    )
    return len(set(verbs)) >= 2


def _is_compound_single(text: str) -> bool:
    """Returns True if the text contains patterns indicating a single compound goal."""
    t = _normalize_multitask_text(text).lower().strip()
    if _is_browser_or_media_chain(t):
        return True
    for pattern in _COMPOUND_SINGLE_PATTERNS:
        if re.search(pattern, t):
            return True
    return False


def _has_task_action(text: str) -> bool:
    """A topic or location after a conjunction is not an independent command."""
    from modules.desktop_plugins import research_topic
    text = research_topic(_normalize_multitask_text(text))
    return _local_status(text) or bool(re.search(
        r"\b(?:open|launch|play|pause|scroll|build|create|develop|research|search|"
        r"find|analyze|clean|write|save|send|delete|rename|move|copy|read|close|"
        r"kholo|khol|chalao|banao|karo|krona|karna|likho|bhejo|dhoondo|batao)\b"
        r"|\b(?:volume|brightness)\s+(?:\d+|up|down|full|kam|badhao)\b",
        text, re.I))


def _local_status(text):
    from modules.desktop_plugins import battery_status_request
    from modules.system.radio_commands import parse_radio
    radio = parse_radio(text)
    return battery_status_request(text) or (radio is not None and radio[1] is None)


def decompose_multi_goal(user_message: str) -> List[str]:
    """
    Splits a user message into independent goals.

    Rules:
      1. If message is a single simple request → return [message]
      2. If message contains multiple DIFFERENT-DOMAIN tasks joined by
         "aur", "and also", "plus", "saath me", "bhi" → split into separate goals
      3. If tasks are same-domain sequential ("aur phir", "then") → keep as one goal
      4. Never split below meaningful task boundary

    Examples:
      "E-commerce website banao" → ["E-commerce website banao"]
      "Website banao aur Excel clean karo" → ["Website banao", "Excel clean karo"]
      "Website banao, competitors research karo, aur Desktop par folder banao"
        → ["Website banao", "competitors research karo", "Desktop par folder banao"]
      "Website banao aur isme dark theme add karo" → ["Website banao aur isme dark theme add karo"]
    """
    msg = user_message.strip()
    if not msg:
        return [msg]
    # A delimiter inside a restriction or quoted request must never turn its
    # contents into separately executable goals.
    if re.search(r"(?:\b(?:mat|nahi|nahin|never|without)\b|\b(?:do not|don't)\b|[\"“”])", msg, re.I):
        return [msg]
    # An instruction to keep the browser closed belongs to the question.
    # Splitting it at the comma would turn a negated action into its own job.
    from modules.desktop_plugins import research_question, research_topic
    if research_topic(msg) != msg.strip(" ,.") and research_question(msg):
        return [msg]

    # A folder, its site and its source files are one deliverable. Domain
    # changes between FILE and CODE do not make those steps independent.
    clauses = re.split(r'\s+(?:aur|and|plus)\s+|,\s*', msg, flags=re.I)
    if (re.search(r'\b(?:website|site|project)\b', msg, re.I)
            and re.search(r'\b(?:css|stylesheet)\b', clauses[0], re.I)
            and re.search(r'\b(?:edit|update|rewrite|badlo|change)\b', clauses[0], re.I)
            and not any(re.search(r'\b(?:open|kholo|search|launch|research|send|bhejo|create|banao|play|chalao|delete|save|volume)\b', part, re.I)
                        for part in clauses[1:])):
        return [msg]
    if (len(clauses) > 1 and re.search(r'\b(?:website|site)\b', clauses[0], re.I)
            and all(re.match(r'(?:with\b|(?:responsive\s+)?styling\b|content\b|javascript\b|tests?\b)', part.strip(), re.I)
                    and not re.search(r'\b(?:open|launch|kholo|research|search|send|bhejo)\b', part, re.I)
                    for part in clauses[1:])):
        return [msg]
    if (len(clauses) > 1 and re.search(r'\b(?:website|webapp|web app|site)\b', msg, re.I)
            and all(re.search(r'\b(?:folder|directory|website|webapp|web app|site|html|css|javascript|isme|usme|uski|iski)\b', part, re.I)
                    for part in clauses if part.strip())):
        return [msg]

    # Check if this is a compound single goal (sequential steps in one domain)
    if _is_compound_single(msg):
        return [msg]

    # A comma and a spoken "aur" use the same action-boundary rules. "Bhi"
    # belongs to its verb phrase, as in "YouTube bhi kholo".
    # Prefer complete comma-delimited clauses so a conjunction within a
    # research topic ("India and Gujarat, open Calculator") stays attached.
    comma_clauses = [part.strip() for part in msg.split(',') if part.strip()]
    if len(comma_clauses) > 1:
        segments = [re.sub(r'^(?:aur|and|plus|also|saath\s+me)\s+', '', part, flags=re.I)
                    for part in comma_clauses]
    else:
        separator_pattern = '|'.join(_GOAL_SEPARATORS)
        segments = [part.strip() for part in re.split(separator_pattern, msg, flags=re.I) if part.strip()]

    # Validate: only keep as separate goals if domains differ
    if len(segments) >= 2:
        if all(_local_status(segment) for segment in segments):
            return segments
        domains = [_detect_domain(s) for s in segments]
        unique = set(domains)
        separate_app_actions = all(
            domain == "APP" and re.search(r"\b(open|launch|kholo|khol|chalao|start)\b", segment, re.I)
            for domain, segment in zip(domains, segments)
        )
        if (len(unique) >= 2 or separate_app_actions) and all(_has_task_action(part) for part in segments):
            return segments

    # Default: return as single goal
    return [msg]


# ═══════════════════════════════════════════════════════════════════
# 2. Goal Execution Worker
# ═══════════════════════════════════════════════════════════════════

class GoalExecutionState(str, Enum):
    QUEUED     = "QUEUED"
    PLANNING   = "PLANNING"
    RUNNING    = "RUNNING"
    PAUSED     = "PAUSED"
    COMPLETED  = "COMPLETED"
    FAILED     = "FAILED"
    CANCELLED  = "CANCELLED"
    NEEDS_USER = "NEEDS_USER"


@dataclass
class ActiveGoalExecution:
    """Tracks a running goal execution in the multitask engine."""
    goal_id: str
    goal_text: str
    session_id: str
    state: str = GoalExecutionState.QUEUED.value
    priority: str = "NORMAL"
    goal_type: str = "MAIN_GOAL"
    thread: Optional[threading.Thread] = field(default=None, repr=False)
    future: Optional[Future] = field(default=None, repr=False)
    stop_event: threading.Event = field(default_factory=threading.Event, repr=False)
    progress: float = 0.0
    current_step: str = ""
    agent: str = ""
    events: List[Dict[str, Any]] = field(default_factory=list)
    certificate: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    graph_id: Optional[str] = None
    steps: Dict[str, str] = field(default_factory=dict)
    dispatch_started: bool = False

    def observe_step(self, event):
        """One source of step counts for the live display and later status queries."""
        name, task = event.get("event"), event.get("task_id")
        if name == "PLAN_CREATED":
            self.graph_id = event.get("graph_id") or self.graph_id
            self.steps = {node["task_id"]: node.get("status", "PENDING")
                          for node in event.get("tasks", []) if node.get("task_id")}
            label = "Plan ready hai."
        elif name == "TASK_PAUSED":
            self.graph_id = self.graph_id or task
            label = "Task pause ho gaya."
        elif name in ("TASK_STARTED", "TASK_DISPATCHED"):
            self.agent = event.get("agent") or ""
            if task:
                self.steps[task] = "RUNNING"
            label = "Step execute kar rahi hoon."
            if self.agent == "nova":
                label = "Nova step ko dobara check kar rahi hai."
        elif name == "TASK_RESULT" and task:
            passed = event.get("success") is True
            self.steps[task] = "SUCCESS" if passed else "FAILED"
            label = "Step complete hua." if passed else "Step fail hua. Recovery check kar rahi hoon."
        elif name == "GOAL_COMPLETED":
            label = "Final result check kar rahi hoon."
        elif name == "COMPLETION_CERTIFICATE":
            self.certificate = event.get("certificate")
            return
        else:
            return
        self.current_step = label
        done = sum(state == "SUCCESS" for state in self.steps.values())
        if self.steps:
            self.progress = min(0.95, done / len(self.steps))
        if name != "TASK_DISPATCHED":
            return {"type": "task_progress", "text": label, "goal_id": self.goal_id,
                    "completed": done, "total": len(self.steps)}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "goal_id": self.goal_id,
            "goal": self.goal_text,
            "session_id": self.session_id,
            "state": self.state,
            "priority": self.priority,
            "goal_type": self.goal_type,
            "progress": self.progress,
            "current_step": self.current_step,
            "agent": self.agent,
            "certificate": self.certificate,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "graph_id": self.graph_id,
            "steps": dict(self.steps),
        }


# ═══════════════════════════════════════════════════════════════════
# 3. Nova Multitask Execution Engine
# ═══════════════════════════════════════════════════════════════════

class NovaMultitaskEngine:
    """
    True concurrent multi-goal execution engine.

    Coordinates:
      - GoalArbitrator: goal stack, priority, preemption
      - NovaMasterPlanner: 30-step execution loop per goal
      - NovaTaskScheduler: status tracking, checkpointing
      - ResourceLockManager: foreground resource coordination
      - WebSocket: real-time progress broadcasting

    Does NOT replace MasterPlanner or Orchestrator.
    WRAPS them with concurrent goal management.
    """

    # Bounded concurrency: max simultaneous goal execution threads
    MAX_CONCURRENT_GOALS = 3
    # Maximum foreground-interactive goals (keyboard/mouse)
    MAX_FOREGROUND_GOALS = 1

    def __init__(self):
        self._executions: Dict[str, ActiveGoalExecution] = {}
        # Direct voice plans own their own pause/resume protocol. Observe them
        # here without making the pool eligible to restart those workers.
        self._observed: Dict[str, ActiveGoalExecution] = {}
        self._thread_pool = ThreadPoolExecutor(
            max_workers=self.MAX_CONCURRENT_GOALS,
            thread_name_prefix="nova_goal_worker",
        )
        self._lock = threading.RLock()
        self._foreground_semaphore = threading.Semaphore(self.MAX_FOREGROUND_GOALS)
        logger.info("[MULTITASK_ENGINE] NovaMultitaskEngine initialized (max_concurrent=%d)", self.MAX_CONCURRENT_GOALS)

    # ── Public API ───────────────────────────────────────────────

    def submit_request(
        self,
        user_message: str,
        session_id: str = "default",
    ) -> Dict[str, Any]:
        """
        Main entry point for ALL user requests.

        1. Decomposes message into independent goals
        2. Submits each to GoalArbitrator
        3. Launches background execution for each
        4. Returns immediately with goal_ids and initial response

        Returns dict with:
          - reply: immediate Hinglish acknowledgment
          - goal_ids: list of launched goal IDs
          - goals: list of goal descriptions
          - is_multitask: bool
          - provider: "nova_multitask_engine"
        """
        # Step 1: Check for status queries
        status_response = self.status_query(user_message, session_id)
        if status_response:
            return status_response

        # Step 2: Check for task control commands (pause, cancel, resume, switch)
        goals = decompose_multi_goal(user_message)
        control_response = self._check_control_command(user_message, session_id) if len(goals) == 1 else None
        if control_response:
            return control_response

        # Step 3: Decompose into independent goals
        logger.info(
            "[MULTITASK_ENGINE] Decomposed '%s' into %d goal(s): %s",
            user_message[:60], len(goals), [g[:40] for g in goals],
        )

        # Step 4: Submit each goal via GoalArbitrator
        launched_goals = []
        for goal_text in goals:
            goal_id = self._submit_goal(goal_text, session_id)
            if goal_id:
                launched_goals.append({
                    "goal_id": goal_id,
                    "goal": goal_text,
                })

        # Step 5: Build immediate response
        is_multi = len(launched_goals) > 1
        if is_multi:
            goal_list = ", ".join(f"'{g['goal'][:30]}'" for g in launched_goals)
            reply = (
                f"Samajh gayi Sir! {len(launched_goals)} independent tasks detect kiye — "
                f"{goal_list}. Sab parallel coordinate kar rahi hoon."
            )
        elif launched_goals:
            reply = f"Theek hai Sir! '{launched_goals[0]['goal'][:50]}' shuru kar rahi hoon..."
        else:
            reply = "Boss, is request ko samajh nahi payi. Thoda aur detail mein bolo?"

        # Broadcast to frontend
        self._broadcast("MULTITASK_SUBMITTED", {
            "goals": [g for g in launched_goals],
            "is_multitask": is_multi,
            "session_id": session_id,
        })

        return {
            "reply": reply,
            "goal_ids": [g["goal_id"] for g in launched_goals],
            "goals": launched_goals,
            "is_multitask": is_multi,
            "provider": "nova_multitask_engine",
            "session": session_id,
        }

    def stream_request(self, user_message, session_id="default", stop_event=None):
        """Expose the existing concurrent workers to the voice SSE route."""
        if stop_event and stop_event.is_set():
            return
        submitted = self.submit_request(user_message, session_id)
        ids = submitted.get("goal_ids", [])
        if not ids:
            yield {"type": "done", "success": submitted.get("success", "goal_ids" not in submitted), "full_text": submitted["reply"],
                   "provider": "nova_multitask_engine", "goals": []}
            return
        offsets = {gid: 0 for gid in ids}
        terminal = {"COMPLETED", "FAILED", "CANCELLED", "PAUSED", "NEEDS_USER"}
        # Pin each attempt. A rapid "continue" must not redirect a closing
        # voice stream to the new worker or stop it in the finally block.
        with self._lock:
            workers = {gid: self._executions[gid] for gid in ids}
        finished = False
        try:
            yield {"type": "status", "status": "EXECUTING", "message": submitted["reply"], "goal_ids": ids}
            while ids:
                if stop_event and stop_event.is_set():
                    return
                states = []
                for gid in ids:
                    with self._lock:
                        execution = workers[gid]
                        pending = execution.events[offsets[gid]:]
                        offsets[gid] += len(pending)
                        states.append(execution.state)
                    for event in pending:
                        # A child asking for input or issuing a certificate
                        # must not terminate or certify its sibling goals.
                        if event.get("type") in ("clarification_needed", "security_blocked", "needs_user", "error"):
                            continue
                        if event.get("event") == "COMPLETION_CERTIFICATE":
                            yield {**event, "event": "GOAL_CERTIFICATE", "goal_id": gid}
                        elif event.get("type") != "done":
                            yield {**event, "goal_id": gid}
                if all(state in terminal for state in states):
                    finished = True
                    success = all(state == "COMPLETED" for state in states)
                    summary = [{"goal_id": gid, "state": ex.state, "goal": ex.goal_text,
                                "graph_id": ex.graph_id, "steps": dict(ex.steps),
                                "error": ex.error} for gid, ex in workers.items()]
                    replies = []
                    for item in summary:
                        if item['state'] == "COMPLETED":
                            events = workers[item['goal_id']].events
                            final = next((e for e in reversed(events) if e.get('type') == 'done'), {})
                            answer = final.get('full_text') or final.get('text')
                            replies.append(answer or f"{item['goal'][:80]} complete ho gaya.")
                        else:
                            if item['state'] == 'NEEDS_USER':
                                yield {"type": "needs_user", "goal_id": item['goal_id'],
                                       "task": item['goal'], "error": item['error']}
                            replies.append(f"{item['goal'][:80]} adhura raha. {item['error'] or item['state']}")
                    text = "\n".join(replies)
                    yield {"type": "done", "success": success, "full_text": text,
                           "status": "COMPLETED" if success else "NEEDS_USER" if "NEEDS_USER" in states else "INCOMPLETE",
                           "provider": "nova_multitask_engine", "goals": summary}
                    return
                yield {"type": "progress", "status": "RUNNING", "goal_ids": ids}
                if stop_event:
                    stop_event.wait(0.25)
                else:
                    time.sleep(0.25)
        finally:
            if not finished:
                with self._lock:
                    for gid, execution in workers.items():
                        if self._executions.get(gid) is execution and execution.state not in terminal:
                            self.pause_goal(gid)

    def _goal_events(self, execution):
        if execution.graph_id:
            from modules.nova_master_planner import get_master_planner
            yield from get_master_planner().resume(execution.graph_id, session_id=execution.session_id,
                                                   stop_event=execution.stop_event)
            return
        from modules.nova_router import get_nova_router
        result = get_nova_router().route(execution.goal_text, session_id=execution.session_id,
                                         stop_event=execution.stop_event)
        if result.get("intent") != "multi_step":
            raw_actual = result.get("plan_result") if result.get("plan_result") is not None else result.get("result")
            if isinstance(raw_actual, dict) and (
                raw_actual.get("requires_confirmation")
                or raw_actual.get("needs_user")
                or raw_actual.get("requires_user")
                or raw_actual.get("status") in ("NEEDS_USER", "PENDING_CONFIRMATION", "AMBIGUOUS_TASK")
            ):
                yield {"type": "needs_user", "error": result.get("speak") or raw_actual.get("message") or raw_actual.get("error")}
                return
            if raw_actual is None and result.get("intent") == "chat":
                speak_val = result.get("speak")
                from modules.execution.task_result import failure
                actual = (
                    {"success": True, "task_id": execution.goal_id, "status": "COMPLETED", "message": speak_val}
                    if speak_val
                    else failure(
                        execution.goal_id,
                        "FAILED",
                        result.get("error")
                        or f"No specialist matched routed goal '{execution.goal_text[:80]}' (fell back to chat without output)",
                    )
                )
            else:
                from modules.execution.task_result import normalize_specialist_result
                target_id = raw_actual.get("task_id", execution.goal_id) if isinstance(raw_actual, dict) else execution.goal_id
                actual = normalize_specialist_result(
                    target_id,
                    raw_actual,
                    source=f"router:{result.get('intent')}:{result.get('action')}",
                )
            success = actual["success"]
            if execution.stop_event.is_set() and not success:
                return
            yield {"type": "actions", "actions": [{"type": result.get("action", "task"),
                   "target": result.get("target", ""), "success": success}]}
            yield {"type": "sentence", "text": result.get("speak") or actual.get("message", "Task not executed")}
            items = actual.get("items") or result.get("sources")
            if items:
                yield {"type": "result_card", "items": items[:5]}
            yield {"type": "done", "success": success, "full_text": result.get("speak") or actual.get("message"),
                   "error": "" if success else actual.get("error") or result.get("speak") or actual.get("message", "Task not executed")}
            return
        from modules.nova_master_planner import get_master_planner
        if result.get("resume_task_id"):
            execution.graph_id = result["resume_task_id"]
            yield from get_master_planner().resume(execution.graph_id, session_id=execution.session_id,
                                                   stop_event=execution.stop_event)
            return
        if execution.stop_event.is_set():
            # The router only built an intent. No plan has started yet.
            execution.dispatch_started = False
            return
        yield from get_master_planner().run(result.get("goal") or execution.goal_text, session_id=execution.session_id,
                                            stream=True, stop_event=execution.stop_event)

    def observe_plan(self, events, goal, session_id, stop_event=None):
        """Mirror a directly streamed plan without re-routing or re-running it."""
        ex = ActiveGoalExecution(f"direct_{uuid.uuid4().hex[:12]}", goal, session_id, state="RUNNING")
        with self._lock:
            self._observed[ex.goal_id] = ex
        try:
            for event in events:
                kind = event.get("type")
                with self._lock:
                    update = ex.observe_step(event) if kind == "event" else None
                    if kind in ("needs_user", "clarification_needed", "security_blocked"):
                        ex.state = "NEEDS_USER"
                        ex.error = event.get("question") or event.get("message") or event.get("error")
                    elif kind == "done":
                        status = event.get("status")
                        if status in ("CANCELLED", "PAUSED", "NEEDS_USER"):
                            ex.state = status
                        elif ex.state != "NEEDS_USER":
                            verified = self._verified_terminal({**event, "certificate": event.get("certificate") or ex.certificate})
                            ex.state = "COMPLETED" if verified else "FAILED"
                        if ex.state == "COMPLETED":
                            ex.progress = 1.0
                        else:
                            ex.error = ex.error or event.get("error")
                        if event.get("success") and ex.state == "FAILED":
                            event = {**event, "status": "INCOMPLETE", "full_text": "Task ka final result verify nahi hua."}
                        event = {**event, "success": ex.state == "COMPLETED"}
                if update:
                    yield update
                yield event
        finally:
            with self._lock:
                if ex.state == "RUNNING":
                    ex.state = "PAUSED" if stop_event and stop_event.is_set() else "FAILED"
                ex.completed_at = time.time()
                finished = [key for key, item in self._observed.items() if item.completed_at]
                for key in finished[:-100]:
                    self._observed.pop(key)

    def get_all_goals_status(self, session_id=None) -> Dict[str, Any]:
        """Returns current state of all tracked goal executions."""
        with self._lock:
            goals = [e.to_dict() for e in (*self._executions.values(), *self._observed.values())
                     if session_id is None or e.session_id == session_id]
            goals.sort(key=lambda g: g["created_at"])
            counts = {state.value.lower(): sum(g["state"] == state.value for g in goals)
                      for state in GoalExecutionState}
            return {"total": len(goals), "goals": goals, **counts}

    def get_goal_status(self, goal_id: str) -> Optional[Dict[str, Any]]:
        """Returns status of a specific goal execution."""
        with self._lock:
            ex = self._executions.get(goal_id)
            return ex.to_dict() if ex else None

    def pause_goal(self, goal_id: str) -> bool:
        """Pauses a running goal execution."""
        with self._lock:
            ex = self._executions.get(goal_id)
            if ex and ex.state in ("RUNNING", "QUEUED", "PLANNING"):
                ex.stop_event.set()
                ex.state = GoalExecutionState.PAUSED.value
                self._broadcast("GOAL_PAUSED", {"goal_id": goal_id, "goal": ex.goal_text})
                logger.info("[MULTITASK_ENGINE] Paused goal %s", goal_id)
                return True
        return False

    def cancel_goal(self, goal_id: str) -> bool:
        """Cancels a goal execution."""
        with self._lock:
            ex = self._executions.get(goal_id)
            if ex and ex.state in (GoalExecutionState.RUNNING.value, GoalExecutionState.QUEUED.value,
                                    GoalExecutionState.PLANNING.value, GoalExecutionState.PAUSED.value):
                ex.stop_event.set()
                ex.state = GoalExecutionState.CANCELLED.value
                ex.completed_at = time.time()
                if ex.future and ex.future.done():
                    self._finish_goal(ex)
                self._broadcast("GOAL_CANCELLED", {"goal_id": goal_id, "goal": ex.goal_text})
                logger.info("[MULTITASK_ENGINE] Cancelled goal %s", goal_id)
                return True
        return False

    def get_active_for_session(self, session_id: str) -> List[Dict[str, Any]]:
        """Returns all active goals for a session."""
        with self._lock:
            return [
                e.to_dict() for e in self._executions.values()
                if e.session_id == session_id and e.state in (
                    GoalExecutionState.RUNNING.value,
                    GoalExecutionState.QUEUED.value,
                    GoalExecutionState.PLANNING.value,
                    GoalExecutionState.PAUSED.value,
                )
            ]

    # ── Internal: Goal Submission & Execution ─────────────────────

    def _submit_goal(self, goal_text: str, session_id: str) -> Optional[str]:
        """Submits a single goal for execution."""
        goal_id = f"goal_{uuid.uuid4().hex[:8]}"

        # Register in GoalArbitrator
        try:
            from modules.nova_goal_arbitrator import get_goal_arbitrator
            arb = get_goal_arbitrator()
            arb_goal = arb.submit_goal(
                goal_text=goal_text,
                goal_id=goal_id,
            )
            goal_id = arb_goal.goal_id
        except Exception as e:
            logger.debug("[MULTITASK_ENGINE] GoalArbitrator note: %s", e)

        # Determine if foreground-interactive
        is_foreground = self._needs_foreground(goal_text)

        # Create execution tracker
        execution = ActiveGoalExecution(
            goal_id=goal_id,
            goal_text=goal_text,
            session_id=session_id,
            goal_type="MAIN_GOAL",
            priority="NORMAL",
        )

        with self._lock:
            self._executions[goal_id] = execution

        # Launch in thread pool
        future = self._thread_pool.submit(
            self._goal_worker,
            execution,
            is_foreground,
        )
        execution.future = future

        logger.info(
            "[MULTITASK_ENGINE] Submitted goal '%s' (id=%s, foreground=%s)",
            goal_text[:50], goal_id, is_foreground,
        )
        return goal_id

    def _goal_worker(self, execution: ActiveGoalExecution, is_foreground: bool) -> None:
        """
        Worker thread that runs a single goal through the Master Planner.

        If foreground-interactive: acquires foreground semaphore first.
        All progress events are broadcast via WebSocket.
        """
        goal_id = execution.goal_id
        foreground_acquired = False
        try:
            with self._lock:
                if execution.stop_event.is_set():
                    return
                execution.state = GoalExecutionState.PLANNING.value
                execution.started_at = time.time()
                execution.events.clear()
                execution.certificate = None
                execution.error = None
            self._broadcast("GOAL_STARTED", {
                "goal_id": goal_id, "goal": execution.goal_text, "is_foreground": is_foreground,
            })
            if is_foreground:
                self._broadcast("GOAL_WAITING_FOREGROUND", {"goal_id": goal_id})
                while not execution.stop_event.is_set():
                    if self._foreground_semaphore.acquire(timeout=0.2):
                        foreground_acquired = True
                        break
            with self._lock:
                if execution.stop_event.is_set():
                    return
                execution.state = GoalExecutionState.RUNNING.value
                execution.dispatch_started = True

            # Drain the planner until it exits. It may still need to persist
            # the last result and checkpoint after stop_event is set.
            needs_user = None
            worker_error = None
            for event in self._goal_events(execution):
                etype = event.get("type")

                # Track progress
                if etype == "event":
                    with self._lock:
                        update = execution.observe_step(event)
                        if update:
                            execution.events.append(update)
                elif etype == "sentence":
                    execution.current_step = event.get("text", "")[:80]

                elif etype in ("needs_user", "clarification_needed", "security_blocked"):
                    needs_user = (event.get("question") or event.get("message") or event.get("error")
                                  or "Is step ke liye aapki confirmation chahiye.")
                elif etype == "error":
                    worker_error = event.get("error")
                elif etype == "done":
                    execution.certificate = event.get("certificate") or execution.certificate
                    if event.get("status") == "NEEDS_USER":
                        needs_user = needs_user or event.get("full_text") or "Confirmation chahiye."

                # Store event
                execution.events.append(event)
                if execution.stop_event.is_set():
                    continue

                # Broadcast real-time progress
                self._broadcast("GOAL_PROGRESS", {
                    "goal_id": goal_id,
                    "event": event,
                    "progress": execution.progress,
                    "state": execution.state,
                })

            terminal = next((event for event in reversed(execution.events)
                             if event.get("type") == "done"), None)
            cert = execution.certificate
            verified = cert is None or (isinstance(cert, dict) and
                not cert.get("failed_subtasks") and cert.get("final_verification_status", "VERIFIED_SUCCESS") == "VERIFIED_SUCCESS" and
                cert.get("is_success", cert.get("final_verification_status") == "VERIFIED_SUCCESS") is True)
            with self._lock:
                if execution.state == "CANCELLED":
                    return
                if needs_user:
                    execution.state = "NEEDS_USER"
                    execution.error = needs_user
                elif terminal and self._verified_terminal(terminal) and verified:
                    execution.state = GoalExecutionState.COMPLETED.value
                    execution.progress = 1.0
                elif execution.stop_event.is_set():
                    return
                else:
                    execution.error = (terminal or {}).get("error") or worker_error or (
                        "Verification did not pass" if not verified else "No verified successful completion event")
                    execution.state = GoalExecutionState.FAILED.value

        except Exception as e:
            logger.exception("[MULTITASK_ENGINE] Goal %s worker error", goal_id)
            with self._lock:
                if not execution.stop_event.is_set():
                    execution.error = str(e)
                    execution.state = GoalExecutionState.FAILED.value

        finally:
            with self._lock:
                if execution.stop_event.is_set() and execution.state in ("PLANNING", "RUNNING", "QUEUED"):
                    execution.state = GoalExecutionState.PAUSED.value
                execution.completed_at = None if execution.state == "PAUSED" else time.time()

            # Release foreground semaphore
            if foreground_acquired:
                self._foreground_semaphore.release()
                logger.info("[MULTITASK_ENGINE] Goal %s released foreground access", goal_id)

            # A paused worker is not a failed goal. Keep its identity for
            # the next attempt, which resumes the same persisted task DAG.
            if execution.state != "PAUSED":
                self._finish_goal(execution)

            logger.info(
                "[MULTITASK_ENGINE] Goal %s finished: state=%s progress=%.0f%%",
                goal_id, execution.state, execution.progress * 100,
            )

    def _finish_goal(self, execution):
        if execution.state == "CANCELLED" and execution.graph_id:
            try:
                from modules.nova_resume import get_resume_manager
                store = get_resume_manager().task_store
                saved = store.get_task(execution.graph_id)
                if saved and saved.get("status") == "PAUSED":
                    store.update_status(execution.graph_id, "CANCELLED")
            except Exception:
                logger.warning("Could not cancel saved graph %s", execution.graph_id, exc_info=True)
        try:
            from modules.nova_goal_arbitrator import get_goal_arbitrator
            get_goal_arbitrator().complete_goal(execution.goal_id, success=execution.state == "COMPLETED")
        except Exception as e:
            logger.debug("[MULTITASK_ENGINE] GoalArbitrator completion note: %s", e)
        self._broadcast("GOAL_COMPLETED", execution.to_dict())

    # ── Internal: Status & Control Queries ─────────────────────────

    def status_query(self, message: str, session_id: str) -> Optional[Dict[str, Any]]:
        """Handles status query messages ('kya kar rahi ho?', 'all tasks status')."""
        m = " ".join(message.lower().strip(" !?.").split())
        m = re.sub(r"^(?:hey )?(?:nova|noah)[, ]+", "", m)
        if re.fullmatch(
                r"(?:(?:mera|mere|last|previous|pichle|pichhle|pichla|pichhla|us|is|current|my last) )?"
                r"(?:task|kaam|काम|टास्क|project|website|coding task)(?: ka| ki| का)? "
                r"(?:status|स्टेटस|progress|kya hua|kitna hua|kaha[n]? tak (?:aaya|hua|pahuncha)|ho gaya|complete hua)"
                r"(?: kya hai| batao| बताओ| hai)?|kitna (?:kaam )?hua|kaha[n]? tak (?:hua|pahunche)|"
                r"how (?:far along are you|much is done)|(?:what(?:'s| is) the )?status of (?:my )?(?:last )?task|"
                r"(?:is (?:the |my )?task done|काम कितना हुआ|कितना काम हुआ)", m):
            goals = self.get_all_goals_status(session_id)["goals"]
            if not goals and m == "kitna hua":
                return None  # Existing research follow-up
            if "website" in m:
                goals = [g for g in goals if re.search(r"\b(?:website|site|web ?app)\b", g["goal"], re.I)]
            reply = "Is conversation mein aisa koi task record nahi hai."
            if goals:
                goal = goals[-1]
                reply = f"{goal['goal'][:90]} — {goal['state'].lower()}"
                steps = goal["steps"]
                if steps:
                    reply += f" ({sum(s == 'SUCCESS' for s in steps.values())}/{len(steps)} steps)"
                if goal["state"] in ("FAILED", "NEEDS_USER") and goal["error"]:
                    reply += " — " + str(goal["error"])[:160]
                elif goal["state"] == "RUNNING":
                    reply += " " + goal["current_step"][:80]
            return {"reply": reply, "provider": "nova_multitask_engine", "session": session_id}


        # Current task status
        current_queries = (
            "kya kar rahi ho", "kya kar rahi h", "kya chal raha hai",
            "what are you doing", "current task kya hai", "status kya hai",
            "kya ho raha hai", "kaunse tasks chal rahe hain", "kya kya chal raha hai",
        )
        if m in current_queries:
            active = [goal for goal in self.get_all_goals_status(session_id)["goals"]
                      if goal["state"] in ("RUNNING", "PLANNING", "QUEUED", "PAUSED")]
            if not active:
                return {
                    "reply": "Abhi koi active task execute nahi ho raha hai Boss. Aap agla command de sakte hain.",
                    "provider": "nova_multitask_engine",
                    "session": session_id,
                }
            lines = []
            for g in active:
                state = g.get("state", "UNKNOWN")
                step = g.get("current_step", "")
                progress = int(g.get("progress", 0) * 100)
                lines.append(f"• '{g['goal'][:40]}' — {state} ({progress}%) {step[:30]}")
            reply = f"Boss, abhi {len(active)} task(s) active hain:\n" + "\n".join(lines)
            return {
                "reply": reply,
                "provider": "nova_multitask_engine",
                "session": session_id,
                "active_goals": active,
            }

        # All tasks overview
        all_queries = (
            "sab tasks ka kya status hai", "all tasks status", "all tasks",
            "multi task status", "tasks ka status", "sab tasks ka status", "tasks ka status batao",
            "pichhle tasks ka status", "tasks ka status kya hai", "mere tasks ka status",
        )
        if m in all_queries:
            status = self.get_all_goals_status(session_id)
            reply = (
                f"Boss, total {status['total']} task(s) hain — "
                f"{status['running'] + status['planning'] + status['queued']} chal rahe hain, {status['completed']} complete, "
                f"{status['failed']} fail, {status['paused']} paused, {status['cancelled']} cancel, "
                f"{status['needs_user']} aapke jawab ka wait kar rahe hain."
            )
            for goal in status['goals'][-5:]:
                reply += f"\n{goal['goal'][:80]} — {goal['state'].lower()}"
                if goal['steps']:
                    completed = sum(s == "SUCCESS" for s in goal["steps"].values())
                    reply += f" ({completed}/{len(goal['steps'])} steps)"
                if goal['state'] == "NEEDS_USER" and goal['error']:
                    reply += f" — {str(goal['error'])[:160]}"
            return {
                "reply": reply,
                "provider": "nova_multitask_engine",
                "session": session_id,
                "status": status,
            }

        return None

    @staticmethod
    def _verified_terminal(event):
        from modules.execution.task_result import checked_result
        cert = event.get("certificate")
        if cert is not None and (not isinstance(cert, dict) or cert.get("failed_subtasks")
                or cert.get("is_success") is False
                or cert.get("final_verification_status", "VERIFIED_SUCCESS") != "VERIFIED_SUCCESS"):
            return False
        return checked_result(event.get("task_id", ""), event)["success"]

    @staticmethod
    def _control_action(message: str) -> Optional[str]:
        # Never treat "stop video", "WiFi band karo", "coffee wala continue"
        # or "don't cancel" as a command for every task in the session.
        m = " ".join(message.lower().strip(" !?.").split())
        for action, pattern in (
            ("pause", r"ruk|ruk jao|ruko|pause|wait"),
            ("cancel", r"cancel|stop|band karo"),
            ("resume", r"continue|resume|chalu karo|aage badho"),
        ):
            if re.fullmatch(r"(?:(?:ab|please) )?(?:(?:sab |all )?tasks? )?(?:" + pattern
                            + r")(?: (?:all )?tasks?)?(?: karo| kar do)?", m):
                return action
        return None

    def has_control_request(self, message: str, session_id: str) -> bool:
        action = self._control_action(message)
        if not action:
            return False
        # An immediate second "continue" while a worker is already running
        # must not fall through to the conversation router and replan it.
        return bool(self.get_active_for_session(session_id))

    def _check_control_command(self, message: str, session_id: str) -> Optional[Dict[str, Any]]:
        action = self._control_action(message)
        if not action:
            return None
        active = self.get_active_for_session(session_id)
        response = {"provider": "nova_multitask_engine", "session": session_id}
        if not active:
            return {**response, "reply": "Abhi koi active task nahi hai.", "success": False}
        if action != "resume":
            fn = self.pause_goal if action == "pause" else self.cancel_goal
            count = sum(fn(g["goal_id"]) for g in active)
            return {**response, "reply": f"{count} task(s) {action} kar diye.", "success": bool(count)}
        if not any(goal["state"] == "PAUSED" for goal in active):
            return {**response, "success": True, "reply": "Kaam pehle se chal raha hai."}

        resumed = []
        with self._lock:
            for goal in active:
                previous = self._executions[goal["goal_id"]]
                if previous.state != "PAUSED" or (previous.future and not previous.future.done()):
                    continue
                # A direct OS/browser action may already have had an effect.
                # Only restart a worker that never dispatched, or continue its
                # saved graph through the planner's checked resume path.
                if previous.dispatch_started and not previous.graph_id:
                    previous.state = "NEEDS_USER"
                    previous.error = "Pichhle action ka result verify nahi hua. Dobara karne se pehle check karo."
                    self._finish_goal(previous)
                    continue
                ex = replace(previous, state="QUEUED", stop_event=threading.Event(), future=None,
                             events=[], steps=dict(previous.steps), completed_at=None, started_at=None)
                self._executions[ex.goal_id] = ex
                ex.future = self._thread_pool.submit(self._goal_worker, ex, self._needs_foreground(ex.goal_text))
                resumed.append({"goal_id": ex.goal_id, "goal": ex.goal_text})
        if not resumed:
            return {**response, "success": False,
                    "reply": "Abhi resume karne ke liye verified checkpoint nahi mila. Tasks ka status check karo."}
        return {**response, "reply": f"{len(resumed)} paused task(s) ka baaki kaam resume kar rahi hoon.",
                "goal_ids": [g["goal_id"] for g in resumed], "goals": resumed, "is_multitask": len(resumed) > 1}

    # ── Internal: Utilities ───────────────────────────────────────

    def _needs_foreground(self, goal_text: str) -> bool:
        """
        Determines if a goal needs foreground (keyboard/mouse) access.
        Background-safe: research, data processing, code generation without UI.
        Foreground-required: browser actions, app control, typing.
        """
        t = goal_text.lower()
        # Code generation can run while YouTube uses the foreground. Individual
        # preview/editor actions still acquire orchestrator resource locks.
        if any(k in t for k in ("website", "web app", "project")) and any(k in t for k in ("build", "banao", "create", "develop")):
            return False
        # Searching within a visible tab takes keyboard/focus ownership.
        # Explicit platform searches must be checked before generic web research.
        if re.search(r'\b(?:youtube|chrome|browser|google|amazon|spotify)\s+(?:par|pe|mein|me)\b|\bon (?:youtube|google|amazon|spotify)\b', t):
            return True
        # Background-safe patterns
        bg_safe = ("research", "find", "search", "analyze", "data", "clean",
                   "calculate", "convert", "generate", "summarize", "list",
                   "folder bana", "file bana", "notes bana")
        if any(p in t for p in bg_safe):
            return False
        # Foreground-required patterns
        fg_req = ("open", "khol", "type", "click", "browser", "notepad",
                  "youtube", "chrome", "website", "app", "window")
        if any(p in t for p in fg_req):
            return True
        # Default: foreground (safe default)
        return True

    def _broadcast(self, event_type: str, data: Dict[str, Any]) -> None:
        """Broadcasts event via WebSocket to frontend."""
        try:
            from modules.realtime_sync import nova_broadcast
            nova_broadcast(event_type, data)
        except Exception:
            pass

    def shutdown(self) -> None:
        """Gracefully shuts down the multitask engine."""
        logger.info("[MULTITASK_ENGINE] Shutting down...")
        with self._lock:
            for ex in self._executions.values():
                if ex.state in ("RUNNING", "QUEUED", "PLANNING"):
                    ex.stop_event.set()
        self._thread_pool.shutdown(wait=False)


# ═══════════════════════════════════════════════════════════════════
# 4. Singleton Access
# ═══════════════════════════════════════════════════════════════════

_multitask_engine: Optional[NovaMultitaskEngine] = None
_mte_lock = threading.Lock()


def get_multitask_engine() -> NovaMultitaskEngine:
    """Returns the canonical NovaMultitaskEngine singleton. Thread-safe."""
    global _multitask_engine
    if _multitask_engine is None:
        with _mte_lock:
            if _multitask_engine is None:
                _multitask_engine = NovaMultitaskEngine()
    return _multitask_engine
