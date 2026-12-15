"""
NOVA PROMPT CREATOR AGENT — Phase 4 Specialist #2
════════════════════════════════════════════════════════════════
Production-grade Task Instruction Engineering System.

Mission:
  Transforms Nova Master Orchestrator's high-level goals, plans, constraints,
  current state, and agent capabilities into precise, structured, validated,
  agent-specific task packets for worker agents.

Nova = MASTER BOSS
Prompt Creator = TASK INSTRUCTION SPECIALIST
Worker Agent = EXECUTOR

Absolute Rules Enforced:
  • Nova Master decides WHAT, WHY, WHO, WHEN, and ORDER.
  • Prompt Creator does NOT create plans or replace orchestrator.
  • Never exposes raw secrets, passwords, or API keys (SecretScrubber).
  • Never invents capabilities that the target agent lacks (CapabilityResolver).
  • Never omits critical constraints; detects contradictions (ContradictionDetector).
  • Flags severely ambiguous tasks (AmbiguityDetector).
  • Enforces verification-first structure and safety gates for high-risk operations.
  • Supports fast deterministic templating (<15ms) + shared 5-provider LLM routing.
  • Deduplicates requests via SHA-256 identity hashing.
"""

from __future__ import annotations

import os
import sys
import time
import json
import re
import hashlib
import logging
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict, replace
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

# Add backend directory to sys.path if not present
_backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

from modules.agent_registry import (
    AgentAssignmentPacket,
    PromptCreatorExtensionInterface,
    AgentRegistry,
    AgentStatus,
    AgentCapability,
    get_agent_registry,
)
from modules.agents.prompt_creator_db import get_prompt_creator_db, PromptCreatorDB

logger = logging.getLogger("nova.prompt_creator")


# ─────────────────────────────────────────────────────────────────────
# 1. Enums & Status Constants
# ─────────────────────────────────────────────────────────────────────

class PacketStatus(str, Enum):
    APPROVED               = "APPROVED"
    REJECTED               = "REJECTED"
    NEEDS_CLARIFICATION    = "NEEDS_CLARIFICATION"
    PROMPT_CONTRADICTION   = "PROMPT_CONTRADICTION"
    UNSUPPORTED_CAPABILITY = "UNSUPPORTED_CAPABILITY"
    AUTHORIZATION_REQUIRED = "AUTHORIZATION_REQUIRED"
    DUPLICATE_DETECTED     = "DUPLICATE_DETECTED"
    TASK_CANCELLED         = "TASK_CANCELLED"
    POSSIBLE_REPEAT_FAILURE= "POSSIBLE_REPEAT_FAILURE"


class QualityLevel(str, Enum):
    QUICK       = "QUICK"
    STANDARD    = "STANDARD"
    DEEP        = "DEEP"
    AUTONOMOUS  = "AUTONOMOUS"


class ExecutionStyle(str, Enum):
    DETERMINISTIC = "DETERMINISTIC"
    INSPECTION    = "INSPECTION"
    REASONING     = "REASONING"
    CODING        = "CODING"
    RESEARCH      = "RESEARCH"


class RiskLevel(str, Enum):
    SAFE        = "SAFE"
    READ_ONLY   = "READ_ONLY"
    LOW         = "LOW"
    MEDIUM      = "MEDIUM"
    HIGH        = "HIGH"
    PRIVILEGED  = "PRIVILEGED"
    DESTRUCTIVE = "DESTRUCTIVE"


# ─────────────────────────────────────────────────────────────────────
# 2. Config & Validation Data Classes
# ─────────────────────────────────────────────────────────────────────

@dataclass
class PromptCreatorConfig:
    """Runtime configuration for Prompt Creator Engine."""
    quality_level: QualityLevel = QualityLevel.STANDARD
    strict_validation: bool = True
    allow_model_calls: bool = True
    max_context_chars: int = 12000
    dedup_window_seconds: float = 120.0
    db_path: Optional[str] = None
    default_timeout: float = 300.0


@dataclass
class ValidationResult:
    """Validation report returned by PacketQualityValidator."""
    valid: bool
    status: PacketStatus
    issues: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    remediation: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "status": self.status.value,
            "issues": self.issues,
            "warnings": self.warnings,
            "remediation": self.remediation,
        }


# ─────────────────────────────────────────────────────────────────────
# 3. Machine-Readable Task Packet Schema
# ─────────────────────────────────────────────────────────────────────

@dataclass
class TaskPacket:
    """
    Authoritative, structured, specialist-specific assignment packet.
    Never raw prose alone; machine-parsable and verification-driven.
    """
    task_id: str
    parent_task_id: str
    goal_id: str
    agent_id: str
    agent_name: str
    objective: str
    subgoal: str
    context: Dict[str, Any] = field(default_factory=dict)
    current_state: Dict[str, Any] = field(default_factory=dict)
    constraints: List[str] = field(default_factory=list)
    allowed_tools: List[str] = field(default_factory=list)
    prohibited_tools: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    expected_result: str = ""
    verification_plan: Dict[str, Any] = field(default_factory=dict)
    risk_level: str = "LOW"
    authorization_requirements: Dict[str, Any] = field(default_factory=dict)
    execution_instructions: List[Dict[str, Any]] = field(default_factory=list)
    failure_handling: Dict[str, Any] = field(default_factory=dict)
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_retries": 2, "backoff": 1.0})
    timeout: float = 300.0
    output_schema: Dict[str, Any] = field(default_factory=dict)
    artifact_requirements: List[Dict[str, Any]] = field(default_factory=list)
    evidence_requirements: List[str] = field(default_factory=list)
    completion_criteria: List[str] = field(default_factory=list)
    escalation_conditions: List[str] = field(default_factory=list)
    natural_language_summary: str = ""
    worker_self_check: List[str] = field(default_factory=list)
    quality_level: str = "STANDARD"
    prompt_version: str = "2.0.0"
    template_version: str = "2.0.0"
    agent_contract_version: str = "1.0.0"
    packet_hash: str = ""
    status: str = "APPROVED"
    validation_issues: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d

    def to_agent_assignment_packet(self) -> AgentAssignmentPacket:
        """
        Converts the rich TaskPacket into an AgentAssignmentPacket compatible
        with Nova Master's dispatch engine and worker adapters.
        """
        enriched_context = dict(self.context)
        if self.status != PacketStatus.APPROVED.value:
            enriched_context["rejection_status"] = self.status
            enriched_context["rejection_reason"] = self.validation_issues[0] if self.validation_issues else self.status
        enriched_context["task_packet"] = {
            "packet_hash": self.packet_hash,
            "status": self.status,
            "agent_name": self.agent_name,
            "allowed_tools": self.allowed_tools,
            "prohibited_tools": self.prohibited_tools,
            "execution_instructions": self.execution_instructions,
            "failure_handling": self.failure_handling,
            "evidence_requirements": self.evidence_requirements,
            "completion_criteria": self.completion_criteria,
            "escalation_conditions": self.escalation_conditions,
            "worker_self_check": self.worker_self_check,
            "natural_language_summary": self.natural_language_summary,
            "prompt_version": self.prompt_version,
            "template_version": self.template_version,
        }

        # Build verification requirements dict for OS Agent / worker adapters
        v_reqs = dict(self.verification_plan)
        if self.evidence_requirements:
            v_reqs["evidence_required"] = self.evidence_requirements

        return AgentAssignmentPacket(
            task_id=self.task_id,
            goal_id=self.goal_id or self.parent_task_id,
            goal=self.objective,
            subgoal=self.subgoal or self.objective,
            context=enriched_context,
            current_state=self.current_state,
            required_resources=self.allowed_tools,
            constraints=self.constraints,
            expected_result=self.expected_result,
            verification_requirements=v_reqs,
            risk_level=self.risk_level,
            timeout=self.timeout,
            retry_policy=self.retry_policy,
            dependencies=self.dependencies,
            output_format="json",
            dry_run=bool(self.context.get("dry_run", False)),
        )


# ─────────────────────────────────────────────────────────────────────
# 4. Secret Scrubber (Security & Exfiltration Protection)
# ─────────────────────────────────────────────────────────────────────

class SecretScrubber:
    """Scrubs API keys, passwords, bearer tokens, and private cookies."""

    _SECRET_PATTERNS = [
        re.compile(r'(?:api[_-]?key|apikey|secret|token|password|passwd|auth)[ =:"\']+([A-Za-z0-9_\-\.]{12,})', re.IGNORECASE),
        re.compile(r'\b(?:sk|gsk|nvapi|AIzaSy)[-_A-Za-z0-9]{16,}\b'),
        re.compile(r'Bearer\s+([A-Za-z0-9\-\._~\+\/]+=*)', re.IGNORECASE),
        re.compile(r'\b[A-Fa-f0-9]{32,64}\b'),  # Hashes or raw hex tokens
    ]

    @classmethod
    def scrub_text(cls, text: str) -> str:
        if not text or not isinstance(text, str):
            return text
        scrubbed = text
        for pattern in cls._SECRET_PATTERNS:
            scrubbed = pattern.sub("[REDACTED_SECRET]", scrubbed)
        return scrubbed

    @classmethod
    def scrub_structure(cls, data: Any) -> Any:
        if isinstance(data, str):
            return cls.scrub_text(data)
        elif isinstance(data, dict):
            clean = {}
            for k, v in data.items():
                if any(secret_kw in k.lower() for secret_kw in ("password", "api_key", "secret", "token", "cookie")):
                    clean[k] = "[REDACTED_SECRET]"
                else:
                    clean[k] = cls.scrub_structure(v)
            return clean
        elif isinstance(data, list):
            return [cls.scrub_structure(item) for item in data]
        elif isinstance(data, tuple):
            return tuple(cls.scrub_structure(item) for item in data)
        return data


# ─────────────────────────────────────────────────────────────────────
# 5. Contradiction & Ambiguity Detectors
# ─────────────────────────────────────────────────────────────────────

class ContradictionDetector:
    """Detects mutually conflicting instructions before dispatch."""

    _CONTRADICTION_RULES = [
        # (Negative pattern, Positive pattern, description)
        (
            re.compile(r'\b(?:do not modify|no (?:changes|edits|modifications)|read[- ]only|never write|prevent file changes)\b', re.IGNORECASE),
            re.compile(r'\b(?:create file|edit file|write (?:to )?file|delete file|modify file|make folder|create folder|mkdir)\b', re.IGNORECASE),
            "Direct conflict: Read-only/No modification constraint violated by file creation/modification instruction"
        ),
        (
            re.compile(r'\b(?:use (?:google )?chrome)\b', re.IGNORECASE),
            re.compile(r'\b(?:use (?:firefox|edge|safari))\b', re.IGNORECASE),
            "Conflicting browser targets: Instructed to use incompatible browsers simultaneously"
        ),
        (
            re.compile(r'\b(?:dry[- ]run|simulation only|do not execute|no execution)\b', re.IGNORECASE),
            re.compile(r'\b(?:execute immediately|apply changes to disk|run live|real execution)\b', re.IGNORECASE),
            "Conflicting execution modes: Dry-run simulation combined with live real execution"
        ),
        (
            re.compile(r'\b(?:silent|no output|suppress logs)\b', re.IGNORECASE),
            re.compile(r'\b(?:verbose|print all logs|output every detail)\b', re.IGNORECASE),
            "Conflicting output modes: Silent execution combined with verbose logging"
        ),
    ]

    @classmethod
    def detect(cls, text_corpus: str) -> Optional[str]:
        for neg_pat, pos_pat, desc in cls._CONTRADICTION_RULES:
            neg_match = neg_pat.search(text_corpus)
            pos_match = pos_pat.search(text_corpus)
            if neg_match and pos_match:
                return f"{desc} (Found: '{neg_match.group(0)}' vs '{pos_match.group(0)}')"
        return None


class AmbiguityDetector:
    """Flags under-specified tasks that lack actionable targets, paths, or context."""

    _VAGUE_PATTERNS = [
        re.compile(r'^(?:fix|solve|repair)\s+(?:the|this|our|my)?\s*(?:app|project|code|bug|problem|it)?\s*$', re.IGNORECASE),
        re.compile(r'^(?:optimize|improve|speed up)\s+(?:the|this|our)?\s*(?:system|database|db|performance|it)?\s*$', re.IGNORECASE),
        re.compile(r'^(?:check|test|inspect)\s+(?:the|this)?\s*(?:server|service|system|it)?\s*$', re.IGNORECASE),
        re.compile(r'^(?:deploy|release)\s+(?:the|this)?\s*(?:app|project|it)?\s*$', re.IGNORECASE),
        re.compile(r'^(?:do|run)\s+(?:something|it|stuff)\s*$', re.IGNORECASE),
        re.compile(r'^(?:make\s+it\s+work|get\s+it\s+working)\s*$', re.IGNORECASE),
    ]

    @classmethod
    def detect(cls, goal: str, context: Dict[str, Any], constraints: List[str]) -> Optional[str]:
        g = goal.strip()
        for pat in cls._VAGUE_PATTERNS:
            if pat.match(g):
                # Check if context provides concrete paths or targets
                has_concrete_target = any(
                    k in context for k in ("path", "folder", "file", "service", "url", "target", "port", "pid", "query")
                )
                if not has_concrete_target and not constraints:
                    return f"Task objective '{goal}' is critically ambiguous. Missing specific target, file path, service name, or error details."
        return None


# ─────────────────────────────────────────────────────────────────────
# 6. Safety Gate & Risk Engine
# ─────────────────────────────────────────────────────────────────────

class RiskEngine:
    """Evaluates risk and enforces authorization gates for destructive tasks."""

    _DESTRUCTIVE_PATTERNS = [
        re.compile(r'\b(?:format\s+[a-z]:|rm\s+-rf(?:\s+[/~]|\b)|drop\s+database|drop\s+table|del\s+/[sS]|rmdir\s+/[sS]|diskpart|clean\s+disk)', re.IGNORECASE),
        re.compile(r'\b(?:taskkill\s+/f\s+/im\s+svchost|kill\s+-9\s+1|reg\s+delete)', re.IGNORECASE),
    ]

    _PRIVILEGED_PATTERNS = [
        re.compile(r'\b(?:netsh|sc\s+delete|takeown|icacls|shutdown\s+/[sS]|reboot|set-executionpolicy\s+unrestricted)', re.IGNORECASE),
        re.compile(r'\b(?:C:\\Windows\\[a-zA-Z0-9_]+|System32\\[a-zA-Z0-9_]+|/etc/shadow|/etc/passwd)\b', re.IGNORECASE),
    ]

    _HIGH_RISK_KEYWORDS = [
        "delete directory", "remove all files", "wipe data", "kill process tree", "modify firewall"
    ]

    @classmethod
    def evaluate_risk(cls, text: str, context: Dict[str, Any]) -> RiskLevel:
        for pat in cls._DESTRUCTIVE_PATTERNS:
            if pat.search(text):
                return RiskLevel.DESTRUCTIVE
        for pat in cls._PRIVILEGED_PATTERNS:
            if pat.search(text):
                return RiskLevel.PRIVILEGED
        for kw in cls._HIGH_RISK_KEYWORDS:
            if kw in text.lower():
                return RiskLevel.HIGH

        if context.get("destructive", False):
            return RiskLevel.DESTRUCTIVE
        if context.get("privileged", False):
            return RiskLevel.PRIVILEGED
        if context.get("high_risk", False):
            return RiskLevel.HIGH

        # Safe inspection patterns
        if any(insp in text.lower() for insp in ("check", "inspect", "query", "find", "search", "read", "verify")):
            return RiskLevel.READ_ONLY

        return RiskLevel.LOW

    @classmethod
    def check_authorization(cls, risk: RiskLevel, context: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        if risk in (RiskLevel.DESTRUCTIVE, RiskLevel.PRIVILEGED, RiskLevel.HIGH):
            authorized = context.get("authorized", False) or context.get("user_confirmed", False)
            if not authorized:
                return False, (
                    f"Risk level {risk.value} requires explicit user authorization before execution. "
                    f"Please confirm or pass 'authorized: true' in context."
                )
        return True, None


# ─────────────────────────────────────────────────────────────────────
# 7. Context Filter & Priority Engine
# ─────────────────────────────────────────────────────────────────────

class ContextFilter:
    """
    Enforces relevance filtering and context hierarchy:
      CURRENT VERIFIED STATE > CURRENT NOVA TASK STATE > CURRENT VERIFIED AGENT OUTPUT > USER CONSTRAINTS
    Never dumps entire conversation history; enforces token budget.
    """

    # Mutable execution bookkeeping must not turn a retry into a new request.
    HISTORY_KEYS = frozenset({
        "task_packet", "rejection_status", "rejection_reason", "previous_attempts",
        "attempt", "retry_count", "task_id", "interaction_id", "created_at", "timestamp",
        "task_results", "completed_tasks", "failed_tasks", "checkpoints", "current_plan",
        "last_result", "last_output", "last_stderr", "last_exit_code", "preferred_strategy",
    })

    @classmethod
    def filter_and_prioritize(
        cls,
        context: Dict[str, Any],
        current_state: Dict[str, Any],
        constraints: List[str],
        max_chars: int = 12000,
        execution_keys: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        filtered: Dict[str, Any] = {}

        # 1. Highest Priority: Current verified state
        if current_state:
            filtered["verified_state"] = SecretScrubber.scrub_structure(current_state)

        # 2. Second Priority: Nova task state & active dependencies
        if "completed_dependencies" in context:
            filtered["completed_dependencies"] = context["completed_dependencies"]
        if "dependencies" in context:
            filtered["dependencies"] = context["dependencies"]

        # 3. Third Priority: Relevant task metadata (preserve all clean context entries)
        for key, val in context.items():
            if key not in filtered and key not in ("task_packet", "rejection_status", "rejection_reason"):
                filtered[key] = SecretScrubber.scrub_structure(val)

        # 4. User & System constraints
        if constraints:
            filtered["active_constraints"] = [SecretScrubber.scrub_text(c) for c in constraints]

        # Never lose a database path, test command, recipient, etc. because a
        # sibling returned a large result. Drop history before operational inputs.
        if len(json.dumps(filtered, ensure_ascii=False)) > max_chars:
            required = set(execution_keys) if execution_keys is not None else set(filtered) - cls.HISTORY_KEYS
            required.update({"verified_state", "active_constraints", "dry_run", "completed_dependencies",
                             "dependencies", "authorized", "user_confirmed"})
            filtered = {key: value for key, value in filtered.items() if key in required}
            filtered["truncated"] = True

        return filtered


# ─────────────────────────────────────────────────────────────────────
# 8. Deterministic Template System & Agent Personalizers
# ─────────────────────────────────────────────────────────────────────

class AgentPersonalizer:
    """Generates specialist-tuned instructions, verification plans & tools."""

    @staticmethod
    def personalize(
        agent_id: str,
        goal: str,
        subgoal: str,
        context: Dict[str, Any],
        risk: RiskLevel,
    ) -> Dict[str, Any]:
        """Returns specialist-specific execution steps, verification, and failure rules."""

        # ── 1. OS / System Agent ──────────────────────────────────────
        if "os" in agent_id or agent_id == "os_system_agent":
            cwd = context.get("working_directory", os.getcwd())
            target_path = context.get("target_path", context.get("path", ""))

            steps = [
                {
                    "step_id": 1,
                    "objective": "Inspect initial environment and state",
                    "action": f"Verify working environment at '{cwd}' and inspect target prerequisites",
                    "tool": "filesystem",
                    "expected_outcome": "Environment accessible and target state identified",
                },
                {
                    "step_id": 2,
                    "objective": "Execute required OS operation",
                    "action": f"{subgoal or goal}",
                    "tool": "powershell" if "powershell" in context.get("tools", []) else "filesystem",
                    "expected_outcome": "Operation completed with exit code 0 or successful file state",
                },
                {
                    "step_id": 3,
                    "objective": "Verify post-execution physical evidence",
                    "action": f"Check file existence, process state, or system output for verification",
                    "tool": "filesystem",
                    "expected_outcome": "Target exists and physical verification confirmed",
                },
            ]

            verification = {
                "action": "Physical filesystem or process inspection",
                "expected_result": f"Target of '{goal}' verified physically present and intact",
                "evidence_required": ["exit_code_0", "file_exists" if "file" in goal.lower() or "folder" in goal.lower() else "process_state"],
                "verification_method": "OSAgentV2 dual verification with real filesystem check",
                "completion_criteria": ["All execution steps returned success", "Physical evidence recorded in nova_os_agent.db"],
            }

            failure = {
                "error_classification": ["ENVIRONMENT_ERROR", "PERMISSION_DENIED", "PATH_NOT_FOUND", "PROCESS_LOCKED"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["inspect_error_code", "retry_with_execution_policy_bypass", "clean_partial_artifacts"],
                    "prohibited_actions": ["recursive_delete", "modify_system_root", "elevate_privilege_silently"],
                },
                "stop_conditions": ["permission_denied_after_retry", "disk_full", "target_locked_by_kernel"],
                "escalation": "Report detailed exception and stdout/stderr to Nova Master",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["file_path", "exit_code", "process_id", "timestamp"],
                "completion_criteria": ["Physical existence verified", "No residual locks"],
            }

        # ── 2. Web Browsing Agent ─────────────────────────────────────
        elif "web" in agent_id or "browser" in agent_id:
            target_url = context.get("target_url", "https://www.google.com")
            target_query = context.get("query", subgoal or goal)
            steps = [
                {
                    "step_id": 1,
                    "objective": "Ensure Chrome browser is active with single-tab continuity",
                    "action": "Connect to active Chrome window or launch browser; retain target tab context",
                    "tool": "browser_manager",
                    "expected_outcome": "Browser session ready and active tab target locked",
                },
                {
                    "step_id": 2,
                    "objective": "Navigate to target in current tab",
                    "action": f"Navigate to '{target_url}' (strictly preserve single-tab continuity; do not open new tab)",
                    "tool": "web_navigation",
                    "expected_outcome": "Target page loaded in active tab",
                },
                {
                    "step_id": 3,
                    "objective": "Execute search / DOM interaction inside active site",
                    "action": f"Execute action: {target_query} (use site search box; do not use address bar or open new tabs)",
                    "tool": "dom_interaction",
                    "expected_outcome": "Search results or expected element visible on screen",
                },
            ]

            verification = {
                "action": "Inspect browser page state",
                "expected_result": f"Target content for '{target_query}' visible in active DOM",
                "evidence_required": ["page_url", "screenshot_or_dom_snippet", "tab_title"],
                "verification_method": "DOM element inspection and URL validation",
                "completion_criteria": ["Target URL reached", "Content rendered successfully", "Single-tab continuity preserved"],
            }

            failure = {
                "error_classification": ["NETWORK_TIMEOUT", "ELEMENT_NOT_FOUND", "NAVIGATION_BLOCKED", "CAPTCHA_DETECTED"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["refresh_page", "scroll_into_view", "re-query_selector"],
                    "prohibited_actions": ["bypass_security_checks", "store_raw_cookies", "open_random_new_tabs", "address_bar_search_when_site_active"],
                },
                "stop_conditions": ["captcha_detected", "browser_crash", "unreachable_domain"],
                "escalation": "Notify Nova Master that web navigation encountered blocking state",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["target_url", "dom_element_present", "tab_id"],
                "completion_criteria": ["Page loaded", "Target element verified"],
            }

        # ── 3. Developer / Code Agent ─────────────────────────────────
        elif ("dev" in agent_id and "devops" not in agent_id and "deploy" not in agent_id) or "code" in agent_id:
            steps = [
                {
                    "step_id": 1,
                    "objective": "Inspect project context and relevant files",
                    "action": f"Analyze existing code and dependencies for '{goal}'",
                    "tool": "code_search",
                    "expected_outcome": "Source files located and syntax parsed",
                },
                {
                    "step_id": 2,
                    "objective": "Apply targeted, minimal modifications",
                    "action": f"{subgoal or goal}",
                    "tool": "code_editor",
                    "expected_outcome": "Code updated cleanly without side effects",
                },
                {
                    "step_id": 3,
                    "objective": "Run automated test / lint verification",
                    "action": "Execute project unit tests and lint check on modified files",
                    "tool": "test_runner",
                    "expected_outcome": "All tests pass with 0 syntax or runtime regressions",
                },
            ]

            verification = {
                "action": "Run test suite and diff inspection",
                "expected_result": "Tests pass cleanly and modified files compile",
                "evidence_required": ["git_diff", "test_report", "exit_code_0"],
                "verification_method": "Automated test execution and AST validation",
                "completion_criteria": ["All tests green", "Clean diff without syntax errors"],
            }

            failure = {
                "error_classification": ["SYNTAX_ERROR", "TEST_FAILURE", "MERGE_CONFLICT", "DEPENDENCY_ERROR"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["revert_diff", "fix_syntax", "re-run_single_test"],
                    "prohibited_actions": ["force_push", "delete_unrelated_tests", "ignore_failing_tests"],
                },
                "stop_conditions": ["unrecoverable_merge_conflict", "compiler_crash"],
                "escalation": "Escalate to Nova Master with exact error trace and file diff",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["git_diff", "test_results", "file_checksum"],
                "completion_criteria": ["Unit tests passed", "Diff verified"],
            }

        # ── 4. Research / Knowledge Agent ─────────────────────────────
        elif "research" in agent_id or "knowledge" in agent_id:
            steps = [
                {
                    "step_id": 1,
                    "objective": "Decompose research question into search queries",
                    "action": f"Formulate multi-angle queries for: {subgoal or goal}",
                    "tool": "query_planner",
                    "expected_outcome": "3-5 targeted search queries generated",
                },
                {
                    "step_id": 2,
                    "objective": "Execute multi-strategy search and evidence gathering",
                    "action": "Query DuckDuckGo/Bing, fetch page contents, and score evidence snippets",
                    "tool": "web_search",
                    "expected_outcome": "Relevant, high-authority citations extracted",
                },
                {
                    "step_id": 3,
                    "objective": "Synthesize verified findings and detect contradictions",
                    "action": "Cross-reference facts and compile structured VerifiedReport",
                    "tool": "evidence_scorer",
                    "expected_outcome": "Structured findings with citations and confidence score",
                },
            ]

            verification = {
                "action": "Verify citations and source provenance",
                "expected_result": "Claims supported by at least 2 independent sources with URLs",
                "evidence_required": ["source_urls", "snippet_hashes", "confidence_score"],
                "verification_method": "Citation validation and conflict detection",
                "completion_criteria": ["Confidence score >= 0.7", "No unflagged contradictions"],
            }

            failure = {
                "error_classification": ["SEARCH_RATE_LIMIT", "ALL_SOURCES_BLOCKED", "ZERO_RELEVANT_RESULTS"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["broaden_query", "use_fallback_search_engine"],
                    "prohibited_actions": ["hallucinate_fake_citations", "fabricate_statistics"],
                },
                "stop_conditions": ["total_search_failure", "rate_limit_exceeded"],
                "escalation": "Report low confidence and information gaps to Nova Master",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["citations", "source_provenance", "confidence_band"],
                "completion_criteria": ["Sources verified", "Report generated"],
            }

        # ── 5. File & Document Agent ───────────────────────────────────
        elif "file" in agent_id or "document" in agent_id:
            target_path = context.get("path", context.get("target_path", ""))
            operation = context.get("operation", context.get("tool", "auto"))

            steps = [
                {
                    "step_id": 1,
                    "objective": "Resolve canonical path and check safe scope",
                    "action": f"Resolve target path '{target_path or goal}' and verify boundary permissions",
                    "tool": "safe_path_resolver",
                    "expected_outcome": "Path verified safe, canonical, and accessible",
                },
                {
                    "step_id": 2,
                    "objective": "Inspect document format and check 3-way conflict",
                    "action": "Detect format (magic bytes) and compare BASE vs DISK CURRENT if editing",
                    "tool": "conflict_engine",
                    "expected_outcome": "Format detected, pre-modification backup staged, zero conflict",
                },
                {
                    "step_id": 3,
                    "objective": "Execute specialist document/filesystem operation",
                    "action": f"Execute {operation}: {subgoal or goal}",
                    "tool": "document_engine",
                    "expected_outcome": "Operation executed atomically on disk",
                },
                {
                    "step_id": 4,
                    "objective": "Verify artifact physical integrity",
                    "action": "Re-read and validate output file/artifact integrity, hash, and content",
                    "tool": "artifact_verifier",
                    "expected_outcome": "Physical artifact confirmed present, readable, and non-empty",
                },
            ]

            verification = {
                "action": "Physical document and filesystem verification",
                "expected_result": f"Target document/artifact verified physically present, valid format, non-empty",
                "evidence_required": ["file_exists", "size_bytes_gt_zero", "format_valid", "sha256_hash"],
                "verification_method": "Deterministic re-read and structure validation (pypdf/docx/stat)",
                "completion_criteria": ["Artifact physically verified on disk", "Audit entry recorded in nova_file_document.db"],
            }

            failure = {
                "error_classification": ["FILE_NOT_FOUND", "CONFLICT_DETECTED", "INVALID_FORMAT", "PERMISSION_DENIED", "ZIPSLIP_ATTEMPT"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["retry_atomic_write", "restore_backup", "diff_merge", "alternate_output_path"],
                    "prohibited_actions": ["blind_overwrite_on_conflict", "delete_outside_scope"],
                },
                "stop_conditions": ["unresolved_conflict", "protected_system_path", "permission_denied"],
                "escalation": "Report conflict or file permission error to Nova Master with diff",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["file_path", "format", "size_bytes", "sha256_hash", "verification_status"],
                "completion_criteria": ["Artifact verified on disk", "Zero data loss"],
            }

        # ── 6. Database Agent ─────────────────────────────────────────
        elif "database" in agent_id or "db" in agent_id:
            db_name = context.get("database_name", "main")
            operation = context.get("operation", "query")
            steps = [
                {
                    "step_id": 1,
                    "objective": "Verify database connection and discover environment",
                    "action": f"Connect to database '{db_name}' and inspect schema / collection structure",
                    "tool": "db_discovery",
                    "expected_outcome": "Database verified online, engine detected, schema model loaded",
                },
                {
                    "step_id": 2,
                    "objective": "Classify operation risk and validate query safety",
                    "action": f"Validate {operation} request: check unconstrained updates, injection patterns, and table locks",
                    "tool": "query_engine",
                    "expected_outcome": "Query validated safe without SQL/Mongo injection patterns",
                },
                {
                    "step_id": 3,
                    "objective": "Execute database operation atomically",
                    "action": f"Execute {operation}: {subgoal or goal}",
                    "tool": "transaction_manager",
                    "expected_outcome": "Operation executed atomically with transaction boundaries where applicable",
                },
                {
                    "step_id": 4,
                    "objective": "Verify physical database state and integrity",
                    "action": "Perform physical readback verification, integrity check, or backup validation",
                    "tool": "integrity_checker",
                    "expected_outcome": "Observed state confirms expected database mutations without corruption",
                },
            ]

            verification = {
                "action": "Physical database state and integrity check",
                "expected_result": "Mutation verified via readback and PRAGMA/metadata integrity confirmation",
                "evidence_required": ["physical_integrity", "query_hash", "rows_affected", "evidence"],
                "verification_method": "Deterministic readback query and engine integrity audit",
                "completion_criteria": ["Physical state matches contract", "Audit entry logged in nova_database_agent.db"],
            }

            failure = {
                "error_classification": ["CONNECTION_FAILED", "SYNTAX_ERROR", "INTEGRITY_VIOLATION", "LOCK_TIMEOUT", "MIGRATION_FAILED"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["rollback_transaction", "retry_bounded", "restore_backup"],
                    "prohibited_actions": ["blind_force_update", "drop_production_tables", "ignore_constraint_failures"],
                },
                "stop_conditions": ["database_corrupt", "unauthorized_production_destruction"],
                "escalation": "Escalate to Nova Master with exact SQL/Mongo error and state snapshot",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["physical_integrity", "query_hash", "rows_affected", "evidence"],
                "completion_criteria": ["Database state verified", "Zero corruption"],
            }

        # ── 7. Data / Excel Agent ─────────────────────────────────────
        elif "data" in agent_id or "excel" in agent_id or "spreadsheet" in agent_id:
            file_path = context.get("workbook") or context.get("path") or "spreadsheet.xlsx"
            operation = context.get("operation", "profile")
            steps = [
                {
                    "step_id": 1,
                    "objective": "Inspect workbook and detect structured schema",
                    "action": f"Inspect '{file_path}' worksheets, dimensions, headers, formulas, and format metadata",
                    "tool": "workbook_inspector",
                    "expected_outcome": "Workbook structure verified and sheets cataloged",
                },
                {
                    "step_id": 2,
                    "objective": "Profile tabular data and validate quality",
                    "action": f"Compute row/column counts, null rates, data types, and check duplicates for {operation}",
                    "tool": "tabular_profiler",
                    "expected_outcome": "Real deterministic statistics computed and anomalies flagged",
                },
                {
                    "step_id": 3,
                    "objective": "Execute deterministic data/spreadsheet operation",
                    "action": f"Perform {operation}: {subgoal or goal} with format and formula preservation",
                    "tool": "template_autofill" if operation == "autofill" else "data_cleaner",
                    "expected_outcome": "Data processed deterministically without fabricating values",
                },
                {
                    "step_id": 4,
                    "objective": "Verify output artifact, reconciliation, and format integrity",
                    "action": "Reopen saved spreadsheet on disk, verify cell contents, formulas, and style conservation",
                    "tool": "reconciliation_verifier",
                    "expected_outcome": "Physical artifact verified on disk with non-zero size and intact structure",
                },
            ]

            verification = {
                "action": "Physical spreadsheet and data reconciliation verification",
                "expected_result": "Output file exists, opens cleanly, matches expected rows/columns, and formatting is preserved",
                "evidence_required": ["artifacts_verified", "reconciliation_conserved", "sheets_processed", "rows_processed"],
                "verification_method": "Deterministic openpyxl/pandas reopen and cell inspection",
                "completion_criteria": ["Physical artifact exists and valid", "Zero fabricated records", "Reconciliation logged"],
            }

            failure = {
                "error_classification": ["FILE_NOT_FOUND", "CORRUPTED_FILE", "SHEET_NOT_FOUND", "MAPPING_AMBIGUITY", "CONFLICT", "FORMAT_ERROR"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["retry_deterministic_parser", "refresh_workbook_state", "restore_backup"],
                    "prohibited_actions": ["blind_overwrite", "silent_record_deletion", "fabricate_data"],
                },
                "stop_conditions": ["file_corrupt", "unresolvable_mapping_ambiguity"],
                "escalation": "Escalate to Nova Master with exact workbook error and state diff",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["artifacts_verified", "rows_processed", "operations", "evidence"],
                "completion_criteria": ["Physical output verified", "Formatting intact"],
            }

        # ── 8. Testing / QA Specialist Agent ─────────────────────────
        elif "qa" in agent_id or "test" in agent_id:
            target_sys = context.get("system_under_test") or context.get("target") or "nova_system"
            test_type = context.get("test_type", "SYSTEM")
            steps = [
                {
                    "step_id": 1,
                    "objective": "Inspect test target, environment, and requirements",
                    "action": f"Inspect '{target_sys}' environment, runtime versions, listening ports, and map requirements",
                    "tool": "environment_inspector",
                    "expected_outcome": "Environment snapshot cataloged and acceptance criteria defined",
                },
                {
                    "step_id": 2,
                    "objective": "Generate or select prioritized test cases and prepare isolated test environment",
                    "action": f"Formulate test plan for {test_type}, generate P0-P3 test cases, and create isolated fixtures",
                    "tool": "test_case_engine",
                    "expected_outcome": "Test plan registered with prioritized test cases and isolated fixtures prepared",
                },
                {
                    "step_id": 3,
                    "objective": "Execute tests deterministically and collect independent evidence",
                    "action": f"Execute test cases on '{target_sys}', capture exit code, stdout, stderr, and evaluate against acceptance criteria",
                    "tool": "test_execution_engine",
                    "expected_outcome": "All tests executed with tangible proof; zero false green on non-zero exit or empty output",
                },
                {
                    "step_id": 4,
                    "objective": "Classify failures, reproduce bugs, perform regression, and produce final QA verdict",
                    "action": "Classify any failures (PRODUCT_BUG vs TEST_BUG vs FLAKY), reproduce under identical conditions, verify fixes, and compute verdict",
                    "tool": "qa_verdict_engine",
                    "expected_outcome": "Structured QA verdict (PASS/FAIL/FLAKY) with reproducible bug reports where applicable",
                },
            ]

            verification = {
                "action": "Independent quality assurance and tangible evidence audit",
                "expected_result": f"System under test '{target_sys}' validated against explicit acceptance criteria with zero unverified claims",
                "evidence_required": ["final_verdict", "executed_tests", "passed", "failed", "evidence", "artifacts"],
                "verification_method": "Deterministic test execution, exit code verification, and physical state readback",
                "completion_criteria": ["All test cases evaluated", "No false passes", "Audit logged in nova_testing_qa.db"],
            }

            failure = {
                "error_classification": ["PRODUCT_BUG", "TEST_BUG", "ENVIRONMENT_FAILURE", "DEPENDENCY_FAILURE", "FLAKY", "TIMEOUT"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["reproduce_failure", "retry_bounded_for_flaky", "diagnose_layer", "cleanup_fixtures"],
                    "prohibited_actions": ["fabricate_test_results", "hide_failures", "mark_flaky_as_stable"],
                },
                "stop_conditions": ["environment_unrecoverable", "timeout_exceeded"],
                "escalation": "Escalate structured bug report to Developer Agent and Nova Master with reproduction steps",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["final_verdict", "tests_total", "passed", "failed", "evidence", "confidence"],
                "completion_criteria": ["Independent QA verdict delivered", "Evidence collected"],
            }

        # ── 9. DevOps / Deployment Specialist Agent ──────────────────
        elif "devops" in agent_id or "deploy" in agent_id or "infra" in agent_id:
            env_name = context.get("environment", "LOCAL")
            target = context.get("target", "local_host")
            version = context.get("release_version") or context.get("version") or "1.0.0"
            steps = [
                {
                    "step_id": 1,
                    "objective": "Inspect environment, inventory target, and evaluate pre-deployment gates",
                    "action": f"Classify environment '{env_name}', check required config variables, inspect '{target}', and detect configuration drift",
                    "tool": "pre_deployment_gate",
                    "expected_outcome": "Environment verified, zero missing required variables, and gates passed",
                },
                {
                    "step_id": 2,
                    "objective": "Build artifact, verify cryptographic integrity, and evaluate QA gate",
                    "action": f"Package release '{version}', verify SHA256 checksum and non-zero size, and confirm QA status",
                    "tool": "build_engine",
                    "expected_outcome": "Artifact verified with SHA256 hash and QA gate approved without blockers",
                },
                {
                    "step_id": 3,
                    "objective": "Acquire deployment lock and execute ordered service deployment",
                    "action": f"Lock '{env_name}:{target}', orchestrate dependency order (migration -> backend -> worker -> frontend), and deploy",
                    "tool": "deployment_engine",
                    "expected_outcome": "Deployment lock held and services deployed without conflicting parallel runs",
                },
                {
                    "step_id": 4,
                    "objective": "Wait for readiness, verify health, run smoke tests, and monitor stabilization",
                    "action": "Differentiate STARTED vs READY vs HEALTHY, run post-deployment smoke tests, and trigger rollback if unhealthy",
                    "tool": "health_readiness_engine",
                    "expected_outcome": "Service verified HEALTHY on physical endpoints with smoke tests passed and release marked known-good",
                },
            ]

            verification = {
                "action": "Physical endpoint health probe, smoke test execution, and release provenance audit",
                "expected_result": f"Release '{version}' deployed to '{env_name}:{target}', verified HEALTHY on endpoints with zero false greens",
                "evidence_required": ["release_id", "status", "health_status", "is_verified", "smoke_tests", "sha256_hash"],
                "verification_method": "Real HTTP/TCP endpoint readback, process inspection, and smoke test evaluation",
                "completion_criteria": ["Readiness reached", "Health check HTTP 200/TCP open", "Smoke tests 100% passed", "Logged in nova_devops_agent.db"],
            }

            failure = {
                "error_classification": ["PRECHECK_GATE_FAILED", "CONFIG_DRIFT", "BUILD_FAILED", "QA_GATE_BLOCKED", "HEALTH_CHECK_FAILED", "SMOKE_TEST_FAILED"],
                "recovery_boundaries": {
                    "max_retries": 1,
                    "allowed_actions": ["execute_automated_rollback", "diagnose_logs", "release_locks", "restore_known_good_release"],
                    "prohibited_actions": ["force_deploy_unverified_code", "blind_retry_destructive_steps", "delete_production_resources"],
                },
                "stop_conditions": ["production_gate_unauthorized", "rollback_failed", "unresolvable_config_drift"],
                "escalation": "Escalate deployment failure to Nova Master with exact endpoint diagnostic and rollback state",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["release_id", "version", "environment", "status", "health_status", "is_verified"],
                "completion_criteria": ["Deployment verified healthy", "Proven release recorded"],
            }

        # ── 10. Communications Specialist Agent ───────────────────────
        elif "comm" in agent_id or "whatsapp" in agent_id or "email" in agent_id:
            channel = context.get("channel", "WHATSAPP").upper()
            target_recipient = context.get("recipient") or context.get("to") or "Target Recipient"
            steps = [
                {
                    "step_id": 1,
                    "objective": "Resolve recipient, validate channel, and acquire thread continuity",
                    "action": f"Resolve '{target_recipient}' on channel {channel}, detect ambiguity, and attach thread context",
                    "tool": "recipient_resolver",
                    "expected_outcome": "Recipient identity and address/number deterministically resolved without ambiguity",
                },
                {
                    "step_id": 2,
                    "objective": "Formulate message content, inspect attachments, and check transient OTP",
                    "action": f"Draft message preserving user intent, inspect attachments, and sanitize transient OTP for {subgoal or goal}",
                    "tool": "message_intent_engine",
                    "expected_outcome": "Structured communication prepared, attachments verified, and OTP isolated ephemerally",
                },
                {
                    "step_id": 3,
                    "objective": "Acquire communication lock, check duplicates, and execute transmission",
                    "action": f"Lock recipient channel, verify duplicate send window, and transmit message via {channel.lower()}_adapter",
                    "tool": f"{channel.lower()}_adapter" if channel.lower() in ("whatsapp", "email") else "communications_core",
                    "expected_outcome": "Message delivered through official adapter; duplicate transmissions rejected",
                },
                {
                    "step_id": 4,
                    "objective": "Verify transmission evidence and track delivery state",
                    "action": "Query provider/socket response, record message reference, and evaluate state (QUEUED vs SENT vs DELIVERED)",
                    "tool": "delivery_verifier",
                    "expected_outcome": "Delivery state verified with provider evidence; zero false delivery claims",
                },
            ]

            verification = {
                "action": "Independent provider delivery verification and audit log confirmation",
                "expected_result": f"Communication on {channel} to '{target_recipient}' verified with tangible provider evidence",
                "evidence_required": ["message_reference", "delivery_state", "channel", "recipient", "is_verified", "actions_taken"],
                "verification_method": "Provider acknowledgment, SMTP transaction, or WhatsApp protocol receipt",
                "completion_criteria": ["Delivery state verified with provider evidence", "Zero duplicate send", "Zero persisted OTP", "Logged in nova_communications_agent.db"],
            }

            failure = {
                "error_classification": ["AMBIGUOUS_RECIPIENT", "INVALID_RECIPIENT", "AUTH_FAILURE", "RATE_LIMIT", "ATTACHMENT_NOT_FOUND", "DUPLICATE_DETECTED", "NETWORK_FAILURE", "DELIVERY_UNCERTAIN"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["query_provider_delivery_state", "reacquire_thread", "resolve_recipient_clarification"],
                    "prohibited_actions": ["blind_resend_on_uncertain_delivery", "guess_ambiguous_recipient", "store_or_forward_otp"],
                },
                "stop_conditions": ["ambiguous_recipient", "auth_session_expired", "duplicate_detected"],
                "escalation": "Escalate to Nova Master with exact delivery failure classification and provider diagnostic",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["message_reference", "delivery_state", "channel", "recipient", "is_verified"],
                "completion_criteria": ["Communication safely delivered or drafted", "Zero unverified delivery claims"],
            }

        # ── 11. Image Creation Specialist Agent ──────────────────────
        elif "image" in agent_id or "visual" in agent_id or "diffusion" in agent_id:
            output_dir = context.get("output_directory") or context.get("output_dir") or "outputs/images"
            aspect_ratio = context.get("aspect_ratio", "1:1")
            steps = [
                {
                    "step_id": 1,
                    "objective": "Compile visual objective into structured Visual Brief",
                    "action": f"Extract subject, style, lighting, palette, aspect ratio ({aspect_ratio}), and constraints from '{subgoal or goal}'",
                    "tool": "visual_brief_engine",
                    "expected_outcome": "Structured Visual Brief registered without semantic loss of user requirements",
                },
                {
                    "step_id": 2,
                    "objective": "Select capable provider/model & engineer generation prompts",
                    "action": "Query provider capability registry, filter out text-only models, route to image-capable endpoint, and compile prompts",
                    "tool": "provider_capability_engine",
                    "expected_outcome": "Image-capable model verified and positive/negative prompt version 1 compiled",
                },
                {
                    "step_id": 3,
                    "objective": "Execute generation job, manage variations & organize disk assets",
                    "action": f"Generate requested image variations, enforce rate limits, and safely save to '{output_dir}' without overwriting",
                    "tool": "generation_engine",
                    "expected_outcome": "Physical image files created on disk with safe filenames and zero duplicate collision",
                },
                {
                    "step_id": 4,
                    "objective": "Validate file integrity, verify visual requirements & capture evidence",
                    "action": "Inspect file with Pillow (dimensions, format, MIME, size > 0), verify visual requirement adherence, and hash SHA256",
                    "tool": "image_verifier",
                    "expected_outcome": "Verified visual artifacts delivered with cryptographic SHA256 and requirement checks",
                },
            ]

            verification = {
                "action": "Physical image artifact inspection, format/dimension verification, and SHA256 hashing",
                "expected_result": f"Visual artifacts for '{goal}' physically verified on disk with valid dimensions and non-zero size",
                "evidence_required": ["task_id", "verified_artifacts_count", "primary_artifact_path", "primary_sha256"],
                "verification_method": "Deterministic PIL image verification, dimension check, and file readback",
                "completion_criteria": ["All generated artifacts verified on disk", "Valid image format and dimensions", "Logged in nova_image_agent.db"],
            }

            failure = {
                "error_classification": ["IMAGE_UNSUPPORTED", "RATE_LIMIT", "INVALID_PROMPT", "GENERATION_FAILED", "CORRUPT_OUTPUT", "SAVE_FAILED"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["fallback_to_secondary_image_model", "refine_prompt_version", "auto_version_filename", "cleanup_partial_files"],
                    "prohibited_actions": ["report_success_without_artifact", "route_to_text_only_model", "silent_overwrite_user_file"],
                },
                "stop_conditions": ["provider_blocked_by_safety", "rate_limit_exceeded", "unrecoverable_corrupt_stream"],
                "escalation": "Escalate to Nova Master with exact error classification and provider diagnostic",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["task_id", "verified_artifacts_count", "primary_artifact_path", "primary_sha256"],
                "completion_criteria": ["Physical image artifacts created and verified", "Zero fake generation claims"],
            }

        # ── 12. Video & Media Specialist Agent ──────────────────────
        elif any(k in agent_id for k in ("video", "media", "reel", "shorts", "cinematic")):
            output_dir = context.get("output_directory") or context.get("output_dir") or "Videos/Nova"
            aspect_ratio = context.get("aspect_ratio", "16:9")
            duration = context.get("duration", 15)
            steps = [
                {
                    "step_id": 1,
                    "objective": "Process media objective & compile screenplay script",
                    "action": f"Extract subject, style, pacing, aspect ratio ({aspect_ratio}), duration ({duration}s), and generate timed screenplay script for '{subgoal or goal}'",
                    "tool": "script_engine",
                    "expected_outcome": "Calibrated narrative script generated with speech pacing (~2.5 words/sec)",
                },
                {
                    "step_id": 2,
                    "objective": "Build storyboard, camera shot plan & track scene continuity",
                    "action": "Plan scenes, camera angles, motion, visual style, and register required visual & audio assets",
                    "tool": "storyboard_engine",
                    "expected_outcome": "Multi-scene storyboard and shot specifications created with character/style continuity",
                },
                {
                    "step_id": 3,
                    "objective": "Assemble multi-track timeline, synthesize audio & timed subtitles",
                    "action": "Mix voiceover, background music with audio ducking, and generate synchronized subtitles (.srt)",
                    "tool": "timeline_audio_engine",
                    "expected_outcome": "Structured non-destructive timeline, ducked audio track, and timed subtitle assets ready",
                },
                {
                    "step_id": 4,
                    "objective": "Render video container, execute QC & verify physical media file",
                    "action": f"Render video frames with audio container to '{output_dir}', run quality control checks, and verify file headers, duration, and SHA256",
                    "tool": "render_and_verification_engine",
                    "expected_outcome": "Physical verified video artifact (>500 bytes, duration >0, valid container header) on disk",
                },
            ]

            verification = {
                "action": "Physical video container verification, duration/header check, and QC evaluation",
                "expected_result": f"Video artifact for '{goal}' physically verified on disk with valid container and non-zero duration",
                "evidence_required": ["task_id", "verified_artifacts_count", "primary_artifact_path", "primary_sha256", "duration_seconds"],
                "verification_method": "Deterministic container header inspection, duration check, and SHA256 checksum",
                "completion_criteria": ["Video artifact verified on disk", "Valid container headers and duration >0", "Logged in nova_video_agent.db"],
            }

            failure = {
                "error_classification": ["VIDEO_UNSUPPORTED", "RENDER_FAILED", "CORRUPT_OUTPUT", "AUDIO_FAILED", "TIMEOUT", "DISK_FULL"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["fallback_to_synthetic_renderer", "rerender_failed_scene", "auto_version_filename", "cleanup_temp_files"],
                    "prohibited_actions": ["report_success_without_artifact", "route_to_text_only_model", "silent_overwrite_user_file"],
                },
                "stop_conditions": ["corrupted_container_stream", "disk_capacity_exceeded", "unrecoverable_render_failure"],
                "escalation": "Escalate to Nova Master with exact error classification and media diagnostic report",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["task_id", "verified_artifacts_count", "primary_artifact_path", "primary_sha256", "duration_seconds"],
                "completion_criteria": ["Physical video artifact created and verified", "Zero fake video claims"],
            }

        # ── 13. Finance Specialist Agent ──────────────────────────────
        elif any(k in agent_id for k in ("finance", "financial", "fin_")):
            domain = context.get("financial_domain", "business_finance")
            currency = context.get("currency", "USD")
            target_entity = context.get("target_entity") or context.get("company") or "Financial Target"
            steps = [
                {
                    "step_id": 1,
                    "objective": "Ingest, validate, and normalize financial dataset & context",
                    "action": f"Extract financial context for '{target_entity}', validate statements/transactions, detect missing values, and normalize currency ({currency})",
                    "tool": "financial_data_engine",
                    "expected_outcome": "Clean, normalized financial dataset with verified currency metadata and provenance",
                },
                {
                    "step_id": 2,
                    "objective": "Execute deterministic financial calculations & ratio analysis",
                    "action": f"Compute deterministic metrics (margins, growth, liquidity, solvency, ROI, CAGR, NPV/IRR) for '{subgoal or goal}'",
                    "tool": "financial_calculation_engine",
                    "expected_outcome": "Reproducible calculations with formulas, inputs, unit awareness, and zero LLM arithmetic",
                },
                {
                    "step_id": 3,
                    "objective": "Perform financial modeling, scenario projections & anomaly detection",
                    "action": "Run multi-scenario projections (Base, Best, Worst, Custom), 2D sensitivity matrix, and detect transaction anomalies/outliers",
                    "tool": "financial_modeling_engine",
                    "expected_outcome": "Validated financial model scenarios, sensitivity tables, and potential anomalies logged",
                },
                {
                    "step_id": 4,
                    "objective": "Cross-check accounting identities, enforce safety gates & compile report",
                    "action": "Verify accounting balance identities, enforce authorization safety gates for any high-impact actions, and assemble audit-ready financial report",
                    "tool": "cross_check_and_reporting_engine",
                    "expected_outcome": "Auditable financial intelligence report with provenance, confidence ratings, and verified evidence",
                },
            ]

            verification = {
                "action": "Deterministic accounting identity check, calculation cross-verification, and safety gate audit",
                "expected_result": f"Financial analysis and models for '{goal}' verified with deterministic math, identity checks, and zero hallucinations",
                "evidence_required": ["task_id", "status", "metrics_count", "calculations_verified", "anomalies_detected", "provenance_sources"],
                "verification_method": "Deterministic formula re-evaluation, accounting identity validation (Assets = Liabilities + Equity), and transaction audit trail",
                "completion_criteria": ["All calculations mathematically verified", "Zero unverified or fabricated financial claims", "Logged in nova_finance_agent.db"],
            }

            failure = {
                "error_classification": ["DATA_MISMATCH", "UNAUTHORIZED_ACTION", "PARSING_FAILURE", "CALCULATION_ERROR", "CURRENCY_CONVERSION_ERROR", "STALE_DATA"],
                "recovery_boundaries": {
                    "max_retries": 2,
                    "allowed_actions": ["revalidate_inputs", "fallback_to_safe_scenario", "recheck_currency_rates", "flag_provisional_estimate"],
                    "prohibited_actions": ["fabricate_missing_numbers", "bypass_authorization_gate", "execute_unconfirmed_transfers", "silent_currency_mixing"],
                },
                "stop_conditions": ["unauthorized_high_impact_action", "unresolvable_accounting_imbalance", "corrupted_financial_ledger"],
                "escalation": "Escalate to Nova Master with exact discrepancy breakdown and financial risk assessment",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["task_id", "status", "metrics_count", "calculations_verified", "anomalies_detected", "provenance_sources"],
                "completion_criteria": ["Deterministic financial verification passed", "Zero fake financial data claims"],
            }

        # ── 14. Security Specialist (Phase 4 Specialist #15) ──────────────
        elif agent_id == "security_agent":
            steps = [
                {
                    "step_id": 1,
                    "objective": "Threat and Prompt Injection Detection",
                    "action": f"Analyze goal '{goal}' and inputs for prompt injections, smuggled directives, and malicious payloads",
                    "tool": "prompt_injection_guard",
                    "expected_outcome": "Clean prompt verification or identified injection threat with high confidence",
                },
                {
                    "step_id": 2,
                    "objective": "Credential and Secret Protection",
                    "action": "Scan task context, code, and logs for API keys, tokens, passwords, and private keys; apply redaction",
                    "tool": "secret_scanner_engine",
                    "expected_outcome": "Zero secret leakage with verified scrubbed representations",
                },
                {
                    "step_id": 3,
                    "objective": "Action Risk & Command Security Evaluation",
                    "action": f"Inspect action type '{subgoal or goal}', shell commands, path boundaries, and network destinations",
                    "tool": "command_security_firewall",
                    "expected_outcome": "Destructive commands blocked, path traversal prevented, SSRF targets mitigated",
                },
                {
                    "step_id": 4,
                    "objective": "Authorization Policy Enforcement & Audit Logging",
                    "action": "Classify overall risk level, apply policy decision (ALLOW/BLOCK/CONFIRM), and log immutable audit event",
                    "tool": "authorization_policy_engine",
                    "expected_outcome": "Fail-closed security decision with tamper-resistant audit hash logged in nova_security_agent.db",
                },
            ]

            verification = {
                "action": "Multi-layered security policy, secret leakage check, and audit trail verification",
                "expected_result": f"Security evaluation for '{goal}' completed with zero unverified claims and full provenance",
                "evidence_required": ["task_id", "status", "decision", "risk", "threats", "actions_blocked", "actions_allowed"],
                "verification_method": "Deterministic threat signature matching, secret pattern audit, and SHA256 audit log verification",
                "completion_criteria": ["All security checks passed or threats mitigated", "Zero secret leakage", "Logged in nova_security_agent.db"],
            }

            failure = {
                "error_classification": ["PROMPT_INJECTION", "UNAUTHORIZED_ACTION", "SECRET_EXPOSURE", "COMMAND_FIREWALL_BLOCKED", "PATH_TRAVERSAL", "SSRF_ATTEMPT"],
                "recovery_boundaries": {
                    "max_retries": 1,
                    "allowed_actions": ["sanitize_inputs", "redact_secrets", "request_user_confirmation", "block_destructive_action"],
                    "prohibited_actions": ["bypass_security_policy", "expose_raw_secrets", "execute_unauthorized_destructive_commands"],
                },
                "stop_conditions": ["critical_unauthorized_action", "persistent_injection_attempt", "destructive_system_operation"],
                "escalation": "Escalate to Nova Master with exact security violation details and risk containment guidance",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["task_id", "status", "decision", "risk", "threats", "actions_blocked", "actions_allowed"],
                "completion_criteria": ["Deterministic security verification passed", "Zero unauthorized destructive actions"],
            }

        # ── 15. Task Verification Specialist (Phase 4 Specialist #16) ────
        elif agent_id in ("task_verification_agent", "verification_agent", "reality_agent"):
            steps = [
                {
                    "step_id": 1,
                    "objective": "Formulate Acceptance Criteria & Expected Reality State",
                    "action": f"Parse goal '{goal}' and expected state; translate into measurable, domain-specific physical checks",
                    "tool": "acceptance_criteria_engine",
                    "expected_outcome": "Unambiguous verification criteria defined with zero reliance on agent self-claims",
                },
                {
                    "step_id": 2,
                    "objective": "Direct Physical Reality & Multimodal Evidence Collection",
                    "action": "Inspect direct filesystem, process table, active windows, database, and network sockets for physical proof",
                    "tool": "evidence_engine",
                    "expected_outcome": "Multi-signal physical proof objects captured with cryptographic digests and timestamps",
                },
                {
                    "step_id": 3,
                    "objective": "Conflict & False Success Detection",
                    "action": "Cross-reference claimed outcomes against physical reality; detect contradictions, stale evidence, and regressions",
                    "tool": "conflict_resolution_engine",
                    "expected_outcome": "Contradictions identified, optimistic claims rejected, and reality verified authoritatively",
                },
                {
                    "step_id": 4,
                    "objective": "Final Verification Determination & Proof Object Store",
                    "action": "Evaluate final status (VERIFIED_SUCCESS/VERIFIED_FAILURE/etc.), generate structured proof object, and persist in nova_task_verification.db",
                    "tool": "final_decision_engine",
                    "expected_outcome": "Auditable proof object persisted and authoritative outcome returned to Nova Master",
                },
            ]

            verification = {
                "action": "Independent physical reality inspection and structured proof object generation",
                "expected_result": f"Real-world outcome for '{goal}' verified with physical evidence",
                "evidence_required": ["verification_id", "status", "confidence", "checks", "evidence", "conflicts"],
                "verification_method": "Multi-signal direct OS, filesystem, process, and application reality validation",
                "completion_criteria": ["All mandatory criteria physically satisfied", "Zero unresolved contradictions", "Persisted in nova_task_verification.db"],
            }

            failure = {
                "error_classification": ["PHYSICAL_CHECK_FAILED", "CONFLICTING_EVIDENCE", "STALE_EVIDENCE", "INSUFFICIENT_EVIDENCE", "REGRESSION_DETECTED"],
                "recovery_boundaries": {
                    "max_retries": 1,
                    "allowed_actions": ["refresh_evidence", "re-inspect_physical_state", "request_remediation_from_worker"],
                    "prohibited_actions": ["override_physical_evidence", "accept_unverified_agent_claim", "silently_mask_failures"],
                },
                "stop_conditions": ["unresolvable_physical_contradiction", "mandatory_criterion_failed", "destructive_regression"],
                "escalation": "Escalate to Nova Master with structured proof object and specific failure details",
            }

            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["verification_id", "task_id", "status", "confidence", "checks", "evidence", "conflicts"],
                "completion_criteria": ["Physical reality matches expected state", "Authoritative proof object stored"],
            }

        # ── 16. Generic / Default Specialist ──────────────────────────
        else:
            steps = [
                {
                    "step_id": 1,
                    "objective": "Execute specialist task",
                    "action": f"{subgoal or goal}",
                    "tool": "specialist_tool",
                    "expected_outcome": "Task finished successfully",
                },
                {
                    "step_id": 2,
                    "objective": "Verify outcome",
                    "action": "Inspect specialist output and produce evidence",
                    "tool": "verification_tool",
                    "expected_outcome": "Observable evidence captured",
                },
            ]
            verification = {
                "action": "Specialist output validation",
                "expected_result": f"Goal '{goal}' verified complete",
                "evidence_required": ["execution_status_success"],
                "verification_method": "Output inspection",
                "completion_criteria": ["Success status confirmed"],
            }
            failure = {
                "error_classification": ["EXECUTION_ERROR"],
                "recovery_boundaries": {"max_retries": 1, "allowed_actions": ["retry"]},
                "stop_conditions": ["failure_after_retry"],
                "escalation": "Report failure to Nova Master",
            }
            return {
                "instructions": steps,
                "verification_plan": verification,
                "failure_handling": failure,
                "evidence": ["status", "result"],
                "completion_criteria": ["Task finished"],
            }


# ─────────────────────────────────────────────────────────────────────
# 9. Prompt Quality Validator
# ─────────────────────────────────────────────────────────────────────

class PacketQualityValidator:
    """Pre-dispatch quality gate enforcing completeness, tool limits and rules."""

    @classmethod
    def validate(cls, packet: TaskPacket, agent_descriptor: Optional[Any] = None) -> ValidationResult:
        issues: List[str] = []
        warnings: List[str] = []

        # 1. Critical core fields
        if not packet.task_id or not packet.task_id.strip():
            issues.append("Missing critical field: task_id")
        if not packet.objective or not packet.objective.strip():
            issues.append("Missing critical field: objective")
        if not packet.agent_id or not packet.agent_id.strip():
            issues.append("Missing critical field: agent_id")

        # 2. Scope & Instructions
        if not packet.execution_instructions:
            issues.append("Task packet contains zero execution instructions")
        if not packet.expected_result:
            warnings.append("Expected result is empty; default verification will be used")

        # 3. Verification Plan
        if not packet.verification_plan:
            issues.append("Verification-first violation: verification_plan is empty")
        elif not packet.evidence_requirements:
            warnings.append("No concrete evidence requirements specified in verification plan")

        # 4. Capability & Tools alignment
        if agent_descriptor:
            if agent_descriptor.status in (AgentStatus.UNAVAILABLE, AgentStatus.OFFLINE):
                return ValidationResult(
                    valid=False,
                    status=PacketStatus.UNSUPPORTED_CAPABILITY,
                    issues=[f"Target agent '{packet.agent_id}' is currently {agent_descriptor.status.value}"],
                    remediation="Reassign to an online specialist or update agent status.",
                )

        if issues:
            return ValidationResult(
                valid=False,
                status=PacketStatus.REJECTED,
                issues=issues,
                warnings=warnings,
                remediation="Fill all missing mandatory fields before dispatch.",
            )

        return ValidationResult(
            valid=True,
            status=PacketStatus.APPROVED,
            issues=[],
            warnings=warnings,
            remediation=None,
        )


# ─────────────────────────────────────────────────────────────────────
# 10. Main Prompt Creator Agent Class
# ─────────────────────────────────────────────────────────────────────

class PromptCreatorAgent:
    """
    Nova Prompt Creator Agent — God-Level Task/Prompt Engineering Specialist.
    Transforms Nova's high-level AgentAssignmentPackets into precise, validated,
    specialist-tuned task packets.
    """

    def __init__(self, config: Optional[PromptCreatorConfig] = None):
        self.config = config or PromptCreatorConfig()
        self.db = get_prompt_creator_db(self.config.db_path)
        self._lock = threading.RLock()
        self._registry = get_agent_registry()
        logger.info("[PROMPT_CREATOR] Initialized Prompt Creator Agent (v2.0.0)")

    @staticmethod
    def _compute_hash(goal_id: str, agent_id: str, goal: str, subgoal: str, constraints: List[str],
                      expected: str, context: Dict[str, Any], execution_keys: Optional[List[str]]) -> str:
        # Do not include unrelated sibling outputs or attempt IDs. Preserve case
        # and list order in worker inputs (SQL, paths, message bodies, commands).
        keys = context.keys() if execution_keys is None else execution_keys
        inputs = {key: context[key] for key in keys if key in context and key not in ContextFilter.HISTORY_KEYS}
        inputs["dry_run"] = bool(context.get("dry_run"))
        content = json.dumps([goal_id, agent_id, goal.strip().lower(), subgoal.strip().lower(),
                              sorted(constraints), expected.strip().lower(), inputs], sort_keys=True)
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def create_task_packet(
        self,
        input_data: Union[AgentAssignmentPacket, Dict[str, Any]],
        target_agent_id: Optional[str] = None,
    ) -> TaskPacket:
        """
        Main pipeline:
          1. Parse & Scrub inputs
          2. Contradiction & Ambiguity detection
          3. Capability & Tool check
          4. Safety Gate & Risk assessment
          5. Deduplication check
          6. Context Filtering & Priority
          7. Agent Personalization & Template application
          8. Quality Validation
          9. Telemetry & DB storage
          10. Return authoritative TaskPacket
        """
        start_time = time.perf_counter()

        # ── Step 1: Normalize input ───────────────────────────────────
        if isinstance(input_data, AgentAssignmentPacket):
            task_id = input_data.task_id or f"task_{int(time.time()*1000)}"
            parent_task_id = input_data.goal_id or ""
            goal_id = input_data.goal_id or ""
            goal = input_data.goal or ""
            subgoal = input_data.subgoal or goal
            raw_context = dict(input_data.context or {})
            execution_keys = getattr(input_data, "execution_keys", None)
            if input_data.dry_run:
                raw_context["dry_run"] = True
            current_state = dict(input_data.current_state or {})
            constraints = list(input_data.constraints or [])
            expected_result = input_data.expected_result or ""
            verification_reqs = dict(input_data.verification_requirements or {})
            risk_hint = input_data.risk_level or "LOW"
            timeout = input_data.timeout or self.config.default_timeout
            dependencies = list(input_data.dependencies or [])
            retry_policy = dict(input_data.retry_policy or {"max_retries": 2, "backoff": 1.0})
        elif isinstance(input_data, dict):
            task_id = str(input_data.get("task_id") or f"task_{int(time.time()*1000)}")
            parent_task_id = str(input_data.get("parent_task_id") or input_data.get("goal_id") or "")
            goal_id = str(input_data.get("goal_id") or parent_task_id)
            goal = str(input_data.get("goal") or input_data.get("task_description") or input_data.get("objective") or "")
            subgoal = str(input_data.get("subgoal") or goal)
            _raw_ctx = input_data.get("context") or input_data.get("relevant_context") or {}
            raw_context = dict(_raw_ctx) if isinstance(_raw_ctx, dict) else {}
            execution_keys = input_data.get("execution_keys")
            if input_data.get("dry_run"):
                raw_context["dry_run"] = True
            _state_val = input_data.get("current_state") or input_data.get("current_world_state") or {}
            current_state = dict(_state_val) if isinstance(_state_val, dict) else {}
            _constraints_val = input_data.get("constraints") or input_data.get("user_constraints") or []
            constraints = [str(c) for c in _constraints_val] if isinstance(_constraints_val, (list, tuple)) else []
            expected_result = str(input_data.get("expected_result") or "")
            _verif_val = input_data.get("verification_requirements") or {}
            verification_reqs = dict(_verif_val) if isinstance(_verif_val, dict) else {}
            risk_hint = str(input_data.get("risk_level") or "LOW")
            timeout_val = input_data.get("timeout")
            try:
                timeout = float(timeout_val) if timeout_val is not None else self.config.default_timeout
            except (ValueError, TypeError):
                timeout = self.config.default_timeout
            _deps_val = input_data.get("dependencies") or []
            dependencies = [str(d) for d in _deps_val] if isinstance(_deps_val, (list, tuple)) else []
            _retry_val = input_data.get("retry_policy") or {"max_retries": 2, "backoff": 1.0}
            retry_policy = dict(_retry_val) if isinstance(_retry_val, dict) else {"max_retries": 2, "backoff": 1.0}
        else:
            raise ValueError(f"Unsupported input type to Prompt Creator: {type(input_data)}")

        agent_id = str(target_agent_id or raw_context.get("agent_id") or "os_system_agent")
        force_dispatch = raw_context.pop("force_dispatch", False) is True

        # Secret Scrubbing
        goal = SecretScrubber.scrub_text(goal)
        subgoal = SecretScrubber.scrub_text(subgoal)
        constraints = [SecretScrubber.scrub_text(c) for c in constraints]
        raw_context = SecretScrubber.scrub_structure(raw_context)
        current_state = SecretScrubber.scrub_structure(current_state)
        expected_result = SecretScrubber.scrub_text(expected_result)
        verification_reqs = SecretScrubber.scrub_structure(verification_reqs)

        # ── Step 2: Contradiction Detection ───────────────────────────
        corpus = f"{goal} {subgoal} {' '.join(constraints)} {json.dumps(raw_context)}"
        contradiction = ContradictionDetector.detect(corpus)
        if contradiction:
            logger.warning(f"[PROMPT_CREATOR] Contradiction detected in task '{task_id}': {contradiction}")
            return TaskPacket(
                task_id=task_id,
                parent_task_id=parent_task_id,
                goal_id=goal_id,
                agent_id=agent_id,
                agent_name=agent_id,
                objective=goal,
                subgoal=subgoal,
                status=PacketStatus.PROMPT_CONTRADICTION.value,
                validation_issues=[contradiction],
                constraints=constraints,
                natural_language_summary=f"Task rejected: {contradiction}",
            )

        # ── Step 3: Ambiguity Detection ───────────────────────────────
        ambiguity = AmbiguityDetector.detect(goal, raw_context, constraints)
        if ambiguity:
            logger.warning(f"[PROMPT_CREATOR] Ambiguity detected in task '{task_id}': {ambiguity}")
            return TaskPacket(
                task_id=task_id,
                parent_task_id=parent_task_id,
                goal_id=goal_id,
                agent_id=agent_id,
                agent_name=agent_id,
                objective=goal,
                subgoal=subgoal,
                status=PacketStatus.NEEDS_CLARIFICATION.value,
                validation_issues=[ambiguity],
                constraints=constraints,
                natural_language_summary=f"Clarification required: {ambiguity}",
            )

        # ── Step 4: Capability & Agent Check ──────────────────────────
        agent_descriptor = self._registry.get_agent(agent_id)
        if not agent_descriptor:
            # Check if agent exists in built-in list or is completely unknown
            return TaskPacket(
                task_id=task_id,
                parent_task_id=parent_task_id,
                goal_id=goal_id,
                agent_id=agent_id,
                agent_name=agent_id,
                objective=goal,
                subgoal=subgoal,
                status=PacketStatus.UNSUPPORTED_CAPABILITY.value,
                validation_issues=[f"Requested worker agent '{agent_id}' is not registered in Nova."],
                natural_language_summary=f"Unsupported agent: {agent_id}",
            )

        if agent_descriptor.status in (AgentStatus.UNAVAILABLE, AgentStatus.OFFLINE):
            return TaskPacket(
                task_id=task_id,
                parent_task_id=parent_task_id,
                goal_id=goal_id,
                agent_id=agent_id,
                agent_name=agent_descriptor.name,
                objective=goal,
                subgoal=subgoal,
                status=PacketStatus.UNSUPPORTED_CAPABILITY.value,
                validation_issues=[f"Agent '{agent_id}' is currently {agent_descriptor.status.value}. Capability unavailable."],
                natural_language_summary=f"Agent '{agent_id}' is currently unavailable.",
            )

        allowed_tools = list(agent_descriptor.tools) if agent_descriptor.tools else ["default_tool"]
        prohibited_tools = ["interactive_root_exec", "unattended_format_disk", "raw_token_dump"]

        # ── Step 5: Safety Gate & Risk Assessment ─────────────────────
        evaluated_risk = RiskEngine.evaluate_risk(corpus, raw_context)
        is_authorized, auth_error = RiskEngine.check_authorization(evaluated_risk, raw_context)
        if not is_authorized:
            logger.warning(f"[PROMPT_CREATOR] Risk Gate Blocked task '{task_id}': {auth_error}")
            return TaskPacket(
                task_id=task_id,
                parent_task_id=parent_task_id,
                goal_id=goal_id,
                agent_id=agent_id,
                agent_name=agent_descriptor.name,
                objective=goal,
                subgoal=subgoal,
                status=PacketStatus.AUTHORIZATION_REQUIRED.value,
                risk_level=evaluated_risk.value,
                validation_issues=[auth_error or "Explicit authorization required"],
                natural_language_summary=auth_error or "Authorization required",
            )

        # Step 6: derive identity. Reserve only after validation in step 10.
        packet_hash = self._compute_hash(goal_id, agent_id, goal, subgoal, constraints, expected_result,
                                         raw_context, execution_keys)

        # ── Step 7: Context Filtering & Priority ──────────────────────
        filtered_context = ContextFilter.filter_and_prioritize(
            raw_context, current_state, constraints, self.config.max_context_chars, execution_keys
        )

        # ── Step 8: Agent Personalization & Instructions ──────────────
        personalization = AgentPersonalizer.personalize(
            agent_id=agent_id,
            goal=goal,
            subgoal=subgoal,
            context=filtered_context,
            risk=evaluated_risk,
        )

        execution_instructions = personalization["instructions"]
        verification_plan = personalization["verification_plan"]
        failure_handling = personalization["failure_handling"]
        evidence_requirements = personalization["evidence"]
        completion_criteria = personalization["completion_criteria"]

        # Merge any user-provided verification requirements
        if verification_reqs:
            for k, v in verification_reqs.items():
                if k not in verification_plan:
                    verification_plan[k] = v

        if not expected_result:
            expected_result = verification_plan.get("expected_result", f"Task '{goal}' verified successfully.")

        # Worker Self-Check checklist (Part 54)
        worker_self_check = [
            f"I understand the assigned objective: '{goal}'",
            f"I have verified the required tools are present: {', '.join(allowed_tools[:4])}",
            f"I will observe physical evidence before reporting success",
            f"I will stop and report if error matches: {', '.join(failure_handling.get('stop_conditions', ['unrecoverable_error']))}",
        ]

        nl_summary = (
            f"Specialist Task for {agent_descriptor.name}: {goal}. "
            f"Target outcome: {expected_result}. Risk: {evaluated_risk.value}. "
            f"Steps: {len(execution_instructions)} planned. Verification required."
        )

        # ── Step 9: Assemble & Validate TaskPacket ────────────────────
        packet = TaskPacket(
            task_id=task_id,
            parent_task_id=parent_task_id,
            goal_id=goal_id,
            agent_id=agent_id,
            agent_name=agent_descriptor.name,
            objective=goal,
            subgoal=subgoal,
            context=filtered_context,
            current_state=current_state,
            constraints=constraints,
            allowed_tools=allowed_tools,
            prohibited_tools=prohibited_tools,
            dependencies=dependencies,
            expected_result=expected_result,
            verification_plan=verification_plan,
            risk_level=evaluated_risk.value,
            authorization_requirements={"authorized": is_authorized, "risk": evaluated_risk.value},
            execution_instructions=execution_instructions,
            failure_handling=failure_handling,
            retry_policy=retry_policy,
            timeout=timeout,
            output_schema={
                "type": "object",
                "required": ["success", "task_id", "status", "evidence", "final_result"],
            },
            artifact_requirements=[{"type": "evidence", "safe_location": "backend/"}],
            evidence_requirements=evidence_requirements,
            completion_criteria=completion_criteria,
            escalation_conditions=[failure_handling.get("escalation", "Escalate to Nova Master on retry failure")],
            natural_language_summary=nl_summary,
            worker_self_check=worker_self_check,
            quality_level=self.config.quality_level.value,
            packet_hash=packet_hash,
            status=PacketStatus.APPROVED.value,
        )

        val_start = time.perf_counter()
        validation = PacketQualityValidator.validate(packet, agent_descriptor)
        val_time_ms = (time.perf_counter() - val_start) * 1000.0

        if not validation.valid:
            packet.status = validation.status.value
            packet.validation_issues = validation.issues

        total_latency_ms = (time.perf_counter() - start_time) * 1000.0

        # ── Step 10: Telemetry & Persistence ──────────────────────────
        saved = self.db.save_packet(
            task_id=packet.task_id,
            parent_task_id=packet.parent_task_id,
            goal_id=packet.goal_id,
            agent_id=packet.agent_id,
            packet_hash=packet.packet_hash,
            status=packet.status,
            quality_level=packet.quality_level,
            risk_level=packet.risk_level,
            latency_ms=total_latency_ms,
            packet_dict=packet.to_dict(),
            dedup_window_seconds=0 if force_dispatch else self.config.dedup_window_seconds,
        )
        if saved is None:
            packet.status = PacketStatus.DUPLICATE_DETECTED.value
            packet.validation_issues = [f"Identical task packet dispatched within {self.config.dedup_window_seconds}s."]
            packet.natural_language_summary = "Duplicate task packet detected."
            packet.execution_instructions = []
        elif not saved and packet.status == PacketStatus.APPROVED.value:
            packet.status = PacketStatus.REJECTED.value
            packet.validation_issues = ["Unable to reserve task in prompt storage. No action taken."]
            packet.natural_language_summary = packet.validation_issues[0]
            packet.execution_instructions = []

        self.db.record_metric(
            task_id=packet.task_id,
            agent_id=packet.agent_id,
            status=packet.status,
            latency_ms=total_latency_ms,
            validation_time_ms=val_time_ms,
            model_provider="deterministic_engine",
            token_estimate=len(nl_summary) // 4,
        )

        logger.info(
            f"[PROMPT_CREATOR] Generated task packet '{packet.task_id}' for '{packet.agent_id}' "
            f"in {total_latency_ms:.2f}ms (status: {packet.status})"
        )

        return packet

    def create_handoff_packet(
        self,
        source_task_id: str,
        source_agent: str,
        target_agent: str,
        verified_findings: Dict[str, Any],
        next_objective: str,
    ) -> TaskPacket:
        """Normalized handoff when one agent's output becomes another agent's input (Part 31)."""
        context = {
            "handoff_source_task": source_task_id,
            "handoff_source_agent": source_agent,
            "verified_findings": verified_findings,
        }
        return self.create_task_packet(
            input_data={
                "task_id": f"handoff_{source_task_id}_{int(time.time()*1000)}",
                "goal": next_objective,
                "context": context,
            },
            target_agent_id=target_agent,
        )

    def create_cancellation_packet(
        self,
        task_id: str,
        agent_id: str,
        reason: str,
        cleanup_requirements: Optional[List[str]] = None,
    ) -> TaskPacket:
        """Generates a structured cancellation packet with cleanup requirements (Part 44)."""
        return TaskPacket(
            task_id=f"cancel_{task_id}",
            parent_task_id=task_id,
            goal_id=task_id,
            agent_id=agent_id,
            agent_name=agent_id,
            objective=f"CANCEL TASK '{task_id}'",
            subgoal="Halt execution and execute cleanup",
            status=PacketStatus.TASK_CANCELLED.value,
            execution_instructions=[
                {
                    "step_id": 1,
                    "objective": "Terminate running operations immediately",
                    "action": f"Stop execution of task '{task_id}'. Reason: {reason}",
                    "tool": "process_manager",
                    "expected_outcome": "Operations stopped",
                },
                {
                    "step_id": 2,
                    "objective": "Perform residual resource cleanup",
                    "action": f"Clean up: {', '.join(cleanup_requirements or ['release file locks', 'free allocated memory'])}",
                    "tool": "filesystem",
                    "expected_outcome": "Clean state restored",
                },
            ],
            constraints=["Do not perform further task actions", "Release all acquired resource locks"],
            natural_language_summary=f"TASK CANCELLED: {reason}",
        )


# ─────────────────────────────────────────────────────────────────────
# 11. Registry Bridge Implementation
# ─────────────────────────────────────────────────────────────────────

class PromptCreatorBridge(PromptCreatorExtensionInterface):
    """
    Implements PromptCreatorExtensionInterface from agent_registry.py.
    Intercepts Nova Master's dispatch_task() and transforms raw AgentAssignmentPacket
    into an enriched, validated, specialist-specific assignment.
    """

    def __init__(self, agent: Optional[PromptCreatorAgent] = None):
        self.agent = agent or PromptCreatorAgent()

    def transform_task_packet(self, packet: AgentAssignmentPacket, target_agent: str) -> AgentAssignmentPacket:
        try:
            if isinstance(packet.context, dict):
                if packet.context.get("rejection_status"):
                    return packet
                prepared = packet.context.get("task_packet")
                if isinstance(prepared, dict) and prepared.get("status"):
                    if prepared["status"] == PacketStatus.APPROVED.value:
                        return packet
                    return replace(packet, context={**packet.context, "rejection_status": prepared["status"],
                                                    "rejection_reason": prepared["status"]})
            task_packet = self.agent.create_task_packet(packet, target_agent)
            return task_packet.to_agent_assignment_packet()
        except Exception as exc:
            logger.error(f"[PROMPT_CREATOR_BRIDGE] Transformation error: {exc}", exc_info=True)
            return replace(packet, context={
                "rejection_status": PacketStatus.REJECTED.value,
                "rejection_reason": "Could not validate the agent assignment. No action taken.",
            })


# ─────────────────────────────────────────────────────────────────────
# 12. Registry Adapter Function (for direct Prompt Creator specialist tasks)
# ─────────────────────────────────────────────────────────────────────

def prompt_creator_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Adapter function registered with AgentRegistry for prompt_creator_agent.
    Allows other agents or Nova Master to call Prompt Creator as a specialist agent.
    """
    try:
        agent = PromptCreatorAgent()
        target = packet.context.get("target_agent", "os_system_agent")
        task_packet = agent.create_task_packet(packet, target)

        success = (task_packet.status == PacketStatus.APPROVED.value)
        return {
            "success": success,
            "task_id": packet.task_id,
            "status": task_packet.status,
            "packet_hash": task_packet.packet_hash,
            "task_packet": task_packet.to_dict(),
            "final_result": task_packet.natural_language_summary,
            "actions_taken": [step["action"] for step in task_packet.execution_instructions],
            "evidence": [f"packet_hash:{task_packet.packet_hash}", f"status:{task_packet.status}"],
            "verification_status": "VERIFIED" if success else "FAILED",
            "error": task_packet.validation_issues[0] if task_packet.validation_issues else None,
        }
    except Exception as exc:
        logger.error(f"[PROMPT_CREATOR_ADAPTER] Adapter execution error: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "error": str(exc),
            "final_result": None,
            "actions_taken": [],
            "evidence": [],
            "verification_status": "FAILED",
        }
