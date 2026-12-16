"""
NOVA Agent Registry & Selection Engine — Phase 4
═════════════════════════════════════════════════
Central registry of all specialist worker agents for Nova Master Orchestrator.

Enforces:
  • Nova Master is the supreme controller. Workers are bounded specialists.
  • Centralized metadata: capabilities, schemas, DB references, health, workload.
  • Isolated worker databases (e.g. nova_os_agent.db).
  • Formal registration of OS System Agent (v2.0).
  • Stubs & clean extension points for 15 future specialist agents.
  • Prompt Creator Agent extension boundary.
  • Dynamic agent selection engine based on capabilities, workload, and risk.
"""

from __future__ import annotations

import os
import re
import time
import uuid
import logging
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("nova.agent_registry")


# ─────────────────────────────────────────────────────────────────────
# 1. Enums & Statuses
# ─────────────────────────────────────────────────────────────────────

class AgentStatus(str, Enum):
    ONLINE      = "ONLINE"
    BUSY        = "BUSY"
    OFFLINE     = "OFFLINE"
    UNAVAILABLE = "UNAVAILABLE"
    DEGRADED    = "DEGRADED"
    FAILED      = "FAILED"


class AgentCapability(str, Enum):
    # Core OS & System
    SYSTEM_MANAGEMENT    = "SYSTEM_MANAGEMENT"
    FILE_SYSTEM          = "FILE_SYSTEM"
    PROCESS_MANAGEMENT   = "PROCESS_MANAGEMENT"
    NETWORK_DIAGNOSTICS  = "NETWORK_DIAGNOSTICS"
    PORT_MANAGEMENT      = "PORT_MANAGEMENT"
    SYSTEM_DIAGNOSTICS   = "SYSTEM_DIAGNOSTICS"

    # Future Specialist Capabilities
    PROMPT_CREATION      = "PROMPT_CREATION"
    RESEARCH             = "RESEARCH"
    DOCUMENT_PROCESSING  = "DOCUMENT_PROCESSING"
    WEB_BROWSING         = "WEB_BROWSING"
    CODE_DEVELOPMENT     = "CODE_DEVELOPMENT"
    DATABASE_OPERATIONS  = "DATABASE_OPERATIONS"
    DATA_EXCEL_ANALYSIS  = "DATA_EXCEL_ANALYSIS"
    TESTING_QA           = "TESTING_QA"
    DEVOPS_DEPLOYMENT    = "DEVOPS_DEPLOYMENT"
    COMMUNICATIONS       = "COMMUNICATIONS"
    IMAGE_GENERATION     = "IMAGE_GENERATION"
    VIDEO_MEDIA          = "VIDEO_MEDIA"
    FINANCIAL_ANALYSIS   = "FINANCIAL_ANALYSIS"
    SECURITY_AUDIT       = "SECURITY_AUDIT"
    TASK_VERIFICATION    = "TASK_VERIFICATION"


# ─────────────────────────────────────────────────────────────────────
# 2. Agent Assignment Packet (Nova Master → Worker)
# ─────────────────────────────────────────────────────────────────────

@dataclass
class AgentAssignmentPacket:
    """
    Standardized task contract passed from Nova Master to specialist workers.
    Contains only relevant context — never dumps entire conversation histories.
    """
    task_id: str
    goal_id: str
    goal: str
    subgoal: str
    context: Dict[str, Any] = field(default_factory=dict)
    current_state: Dict[str, Any] = field(default_factory=dict)
    required_resources: List[str] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    expected_result: Optional[str] = None
    verification_requirements: Dict[str, Any] = field(default_factory=dict)
    risk_level: str = "LOW"
    timeout: float = 300.0
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_retries": 2, "backoff": 1.0})
    dependencies: List[str] = field(default_factory=list)
    output_format: str = "json"
    dry_run: bool = False
    execution_keys: Optional[List[str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ─────────────────────────────────────────────────────────────────────
# 3. Prompt Creator Agent Extension Boundary
# ─────────────────────────────────────────────────────────────────────

class PromptCreatorExtensionInterface(ABC):
    """
    Service boundary for future Prompt Creator Agent.
    Transforms raw task packets into specialist-optimized instruction packets.
    """
    @abstractmethod
    def transform_task_packet(self, packet: AgentAssignmentPacket, target_agent: str) -> AgentAssignmentPacket:
        pass


class DefaultPromptCreatorBridge(PromptCreatorExtensionInterface):
    """Pass-through bridge used when Prompt Creator Agent is not loaded."""
    def transform_task_packet(self, packet: AgentAssignmentPacket, target_agent: str) -> AgentAssignmentPacket:
        return packet


_prompt_creator_bridge: PromptCreatorExtensionInterface = DefaultPromptCreatorBridge()
_bridge_initialized: bool = False


def set_prompt_creator_bridge(bridge: PromptCreatorExtensionInterface) -> None:
    global _prompt_creator_bridge, _bridge_initialized
    _prompt_creator_bridge = bridge
    _bridge_initialized = True
    logger.info(f"[AGENT_REGISTRY] Prompt Creator bridge updated: {type(bridge).__name__}")


def get_prompt_creator_bridge() -> PromptCreatorExtensionInterface:
    global _prompt_creator_bridge, _bridge_initialized
    if not _bridge_initialized and isinstance(_prompt_creator_bridge, DefaultPromptCreatorBridge):
        try:
            from modules.agents.prompt_creator import PromptCreatorBridge
            _prompt_creator_bridge = PromptCreatorBridge()
            _bridge_initialized = True
        except Exception:
            pass
    return _prompt_creator_bridge


# ─────────────────────────────────────────────────────────────────────
# 4. Agent Descriptor
# ─────────────────────────────────────────────────────────────────────

@dataclass
class AgentDescriptor:
    agent_id: str
    name: str
    version: str
    status: AgentStatus
    capabilities: Set[AgentCapability]
    tools: List[str] = field(default_factory=list)
    database_reference: Optional[str] = None
    memory_reference: Optional[str] = None
    risk_classes: Set[str] = field(default_factory=lambda: {"LOW", "MEDIUM"})
    supported_task_types: List[str] = field(default_factory=list)
    required_context: List[str] = field(default_factory=list)
    input_schema: Dict[str, Any] = field(default_factory=dict)
    output_schema: Dict[str, Any] = field(default_factory=dict)
    health: Dict[str, Any] = field(default_factory=lambda: {"healthy": True, "latency_ms": 0.0})
    availability: bool = True
    current_tasks: int = 0
    max_concurrency: int = 4
    adapter: Optional[Callable[[AgentAssignmentPacket], Dict[str, Any]]] = None

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, str):
            return self.agent_id == other or self.name == other
        if isinstance(other, AgentDescriptor):
            return self.agent_id == other.agent_id
        return False

    def __hash__(self) -> int:
        return hash(self.agent_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id":             self.agent_id,
            "name":                 self.name,
            "version":              self.version,
            "status":               self.status.value if isinstance(self.status, AgentStatus) else str(self.status),
            "capabilities":         [c.value if isinstance(c, AgentCapability) else str(c) for c in self.capabilities],
            "tools":                self.tools,
            "database_reference":   self.database_reference,
            "memory_reference":     self.memory_reference,
            "risk_classes":         list(self.risk_classes),
            "supported_task_types": self.supported_task_types,
            "required_context":     self.required_context,
            "health":               self.health,
            "availability":         self.availability,
            "current_tasks":        self.current_tasks,
            "max_concurrency":      self.max_concurrency,
        }


# ─────────────────────────────────────────────────────────────────────
# 5. OS Agent v2 Adapter
# ─────────────────────────────────────────────────────────────────────

def _os_agent_v2_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to OSAgentV2.
    Converts packet to OSTaskContract, executes, and returns structured result.
    """
    try:
        from modules.os_agent_v2 import get_os_agent_v2, OSTaskContract, OSTaskState
        agent = get_os_agent_v2()
        contract = OSTaskContract(
            task_id=packet.task_id,
            parent_task_id=packet.goal_id,
            goal=packet.goal,
            subgoal=packet.subgoal or packet.goal,
            priority=1,
            context=packet.context or {},
            constraints=packet.constraints or [],
            expected_result=packet.expected_result or "",
            verification_requirements=(
                list(packet.verification_requirements.keys())
                if isinstance(packet.verification_requirements, dict)
                else (packet.verification_requirements or [])
            ),
            timeout=int(packet.timeout or 300),
            risk_level=packet.risk_level,
            retry_policy=dict(packet.retry_policy or {}),
            allowed_tools=list((packet.context or {}).get("allowed_tools") or []),
            prohibited_tools=list((packet.context or {}).get("prohibited_tools") or []),
            dry_run=packet.dry_run,
        )

        res = agent.execute_task(contract)
        success = (res.status == OSTaskState.SUCCEEDED)
        report = res.to_nova_report()
        return {
            "success":             success,
            "task_id":             res.task_id,
            "status":              res.status,
            "requires_confirmation": res.status == OSTaskState.WAITING_AUTHORIZATION,
            "progress":            res.progress,
            "actions_taken":       res.actions_taken,
            "evidence":            res.evidence,
            "verification_status": res.verification_status,
            "error":               res.error,
            "final_result":        res.final_result,
            "nova_report":         report,
            "confidence":          res.confidence,
        }
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] OS Agent v2 execution failure: {exc}", exc_info=True)
        return {
            "success":             False,
            "task_id":             packet.task_id,
            "status":              "FAILED",
            "progress":            0.0,
            "actions_taken":       [],
            "evidence":            [],
            "verification_status": "FAILED",
            "error":               str(exc),
            "final_result":        None,
            "confidence":          0.0,
        }



# ─────────────────────────────────────────────────────────────────────
# 5b. Research Agent Adapter
# ─────────────────────────────────────────────────────────────────────

def _research_agent_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to NovaResearchAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.research import research_agent_adapter
        return research_agent_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Research Agent adapter failure: {exc}", exc_info=True)
        return {
            "success":   False,
            "task_id":   packet.task_id,
            "status":    "FAILED",
            "progress":  0.0,
            "confidence": 0.0,
            "final_result": "",
            "nova_report": f"Research agent failed to load: {exc}",
            "error":     str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5c. Prompt Creator Agent Adapter
# ─────────────────────────────────────────────────────────────────────

def _prompt_creator_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to PromptCreatorAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.prompt_creator import prompt_creator_adapter
        return prompt_creator_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Prompt Creator adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "progress": 0.0,
            "confidence": 0.0,
            "final_result": None,
            "actions_taken": [],
            "evidence": [],
            "verification_status": "FAILED",
            "error": str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5d. File & Document Agent Adapter
# ─────────────────────────────────────────────────────────────────────

def _file_document_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to FileDocumentAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.file_document import file_document_adapter
        return file_document_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] File & Document Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "progress": 0.0,
            "confidence": 0.0,
            "final_result": None,
            "actions_taken": [],
            "evidence": {},
            "verification_status": "FAILED",
            "error": str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5e. Web Browsing Agent Adapter
# ─────────────────────────────────────────────────────────────────────

def _web_browsing_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to WebBrowsingAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.web_browsing import web_browsing_adapter
        return web_browsing_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Web Browsing Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "progress": 0.0,
            "confidence": 0.0,
            "final_result": None,
            "actions_taken": [],
            "evidence": {},
            "verification_status": "FAILED",
            "error": str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5f. Developer / Code Agent Adapter (Phase 4 Specialist #6)
# ─────────────────────────────────────────────────────────────────────

def _developer_agent_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to DeveloperAgent.
    Lazy-imports to avoid circular imports at module startup.

    The Developer Agent is a full software-engineering specialist:
      - Project discovery (language, framework, package manager)
      - Repository inspection (git branch, status, dirty files)
      - Architecture mapping
      - Code search + safe file editing (3-way conflict detection)
      - Test execution with real exit-code verification
      - Autonomous debug loop
      - Git workflow (policy-gated commit/push)
      - No fake success — SUCCEEDED only on real evidence
    """
    try:
        from modules.agents.coding import developer_agent_adapter
        return developer_agent_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Developer Agent adapter failure: {exc}", exc_info=True)
        return {
            "success":             False,
            "task_id":             packet.task_id,
            "status":              "FAILED",
            "progress":            0.0,
            "confidence":          0.0,
            "final_result":        None,
            "files_inspected":     [],
            "files_modified":      [],
            "files_created":       [],
            "files_deleted":       [],
            "commands_run":        [],
            "tests_run":           [],
            "builds_run":          [],
            "evidence":            [],
            "verification":        {"status": "FAILED"},
            "failures":            [str(exc)],
            "error":               str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5g. Database Agent Adapter (Phase 4 Specialist #7)
# ─────────────────────────────────────────────────────────────────────

def _database_agent_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to DatabaseAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.database import database_agent_adapter
        return database_agent_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Database Agent adapter failure: {exc}", exc_info=True)
        return {
            "success":             False,
            "task_id":             packet.task_id,
            "status":              "FAILED",
            "progress":            0.0,
            "confidence":          0.0,
            "final_result":        None,
            "objects_inspected":   [],
            "operations_performed":[],
            "queries_executed":    [],
            "migrations":          [],
            "backup_artifacts":    [],
            "restore_artifacts":   [],
            "observations":        [],
            "evidence":            [],
            "verification":        {"passed": False},
            "errors":              [str(exc)],
            "error":               str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5h. Data / Excel Specialist Agent Adapter (Phase 4 Specialist #8)
# ─────────────────────────────────────────────────────────────────────

def _data_excel_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to DataExcelAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.data_analysis import data_excel_adapter
        return data_excel_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Data / Excel Agent adapter failure: {exc}", exc_info=True)
        return {
            "success":             False,
            "task_id":             packet.task_id,
            "status":              "FAILED",
            "progress":            0.0,
            "confidence":          0.0,
            "final_result":        None,
            "input_files":         [],
            "sheets_processed":    0,
            "rows_processed":      0,
            "columns_processed":   0,
            "operations":          [],
            "changes":             [],
            "formulas":            [],
            "formatting_changes":  [],
            "artifacts":           [],
            "observations":        [],
            "statistics":          {},
            "evidence":            [],
            "verification":        {"artifacts_verified": False},
            "errors":              [str(exc)],
            "error":               str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5i. Testing / QA Specialist Agent Adapter (Phase 4 Specialist #9)
# ─────────────────────────────────────────────────────────────────────

def _testing_qa_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to TestingQAAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.testing_qa import testing_qa_adapter
        return testing_qa_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Testing / QA Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "final_verdict": "FAIL",
            "confidence": 0.0,
            "tests_total": 0,
            "passed": 0,
            "failed": 1,
            "flaky": 0,
            "failures": [{"error": str(exc)}],
            "evidence": [],
            "verification_status": "UNVERIFIED",
            "error": str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5j. DevOps / Deployment Specialist Agent Adapter (Phase 4 Specialist #10)
# ─────────────────────────────────────────────────────────────────────

def _devops_deployment_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to DevOpsAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.devops import devops_deployment_adapter
        return devops_deployment_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] DevOps / Deployment Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "environment": "UNKNOWN",
            "target": "UNKNOWN",
            "is_verified": False,
            "health_status": "UNKNOWN",
            "confidence": 0.0,
            "error": str(exc),
        }


# ─────────────────────────────────────────────────────────────────────
# 5k. Communications Specialist Agent Adapter (Phase 4 Specialist #11)
# ─────────────────────────────────────────────────────────────────────

def _communications_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to CommunicationsAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.communications import communications_adapter
        return communications_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Communications Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "channel": "UNKNOWN",
            "recipient": "UNKNOWN",
            "thread": None,
            "message_reference": None,
            "attachment_references": [],
            "delivery_state": "FAILED",
            "confidence": 0.0,
            "error": str(exc),
            "errors": [str(exc)],
            "verification": {"passed": False, "verified": False},
        }


# ─────────────────────────────────────────────────────────────────────
# 5l. Image Creation Specialist Agent Adapter (Phase 4 Specialist #12)
# ─────────────────────────────────────────────────────────────────────

def _image_agent_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to ImageCreationAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.image_creation import image_agent_adapter
        return image_agent_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Image Creation Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "provider": "UNKNOWN",
            "model": "UNKNOWN",
            "prompt_version": 0,
            "artifacts": [],
            "visual_validation": {"overall": "FAILED", "checks": []},
            "requirement_checks": [],
            "evidence": {"task_id": packet.task_id, "verified_artifacts_count": 0},
            "confidence": 0.0,
            "error": str(exc),
            "errors": [str(exc)],
        }


# ─────────────────────────────────────────────────────────────────────
# 5m. Video & Media Specialist Agent Adapter (Phase 4 Specialist #13)
# ─────────────────────────────────────────────────────────────────────

def _video_media_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to VideoMediaAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.video_media import video_media_adapter
        return video_media_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Video & Media Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "status": "FAILED",
            "provider": "UNKNOWN",
            "model": "UNKNOWN",
            "script": {},
            "storyboard": {},
            "timeline": {},
            "artifacts": [],
            "quality_checks": [],
            "evidence": {"task_id": packet.task_id, "verified": False},
            "confidence": 0.0,
            "errors": [str(exc)],
        }


# ─────────────────────────────────────────────────────────────────────
# 5n. Finance Specialist Agent Adapter (Phase 4 Specialist #14)
# ─────────────────────────────────────────────────────────────────────

def _finance_agent_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to FinanceAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.finance import finance_adapter
        return finance_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Finance Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "agent": "finance_agent",
            "status": "FAILED",
            "summary": f"Finance worker crashed: {exc}",
            "findings": [],
            "metrics": [],
            "calculations": [],
            "models": [],
            "scenarios": [],
            "anomalies": [],
            "reports": [],
            "confidence": "LOW",
            "verification": {"status": "FAILED", "evidence": []},
            "execution": {"status": "FAILED"},
            "error": str(exc),
            "errors": [str(exc)],
        }


def _security_agent_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to SecurityAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.security import security_adapter
        return security_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Security Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "agent": "security_agent",
            "status": "FAILED",
            "decision": "BLOCK",
            "risk": "HIGH",
            "summary": f"Security worker crashed: {exc}",
            "findings": [],
            "threats": [],
            "violations": [str(exc)],
            "actions_blocked": [packet.goal],
            "actions_allowed": [],
            "confidence": "LOW",
            "verification": {"status": "FAILED", "evidence": []},
            "error": str(exc),
            "errors": [str(exc)],
        }


def _task_verification_agent_adapter(packet: AgentAssignmentPacket) -> Dict[str, Any]:
    """
    Bridges Nova Master AgentAssignmentPacket to TaskVerificationAgent.
    Lazy-imports to avoid circular imports at module startup.
    """
    try:
        from modules.agents.task_verification import task_verification_agent_adapter
        return task_verification_agent_adapter(packet)
    except Exception as exc:
        logger.error(f"[AGENT_REGISTRY] Task Verification Agent adapter failure: {exc}", exc_info=True)
        return {
            "success": False,
            "task_id": packet.task_id,
            "verification_id": f"err_{packet.task_id}",
            "status": "VERIFIED_FAILURE",
            "verification_status": "VERIFIED_FAILURE",
            "confidence": "LOW",
            "expected": {},
            "actual": {},
            "checks": [],
            "evidence": [],
            "failed_checks": [{"name": "adapter_execution", "status": "failed", "details": str(exc)}],
            "conflicts": [],
            "risks": [str(exc)],
            "recommended_action": "Inspect Task Verification Agent initialization failure",
            "error": str(exc),
            "errors": [str(exc)],
        }


# ─────────────────────────────────────────────────────────────────────
# 6. Central Agent Registry
# ─────────────────────────────────────────────────────────────────────

class AgentRegistry:
    """
    Thread-safe central registry for all Nova specialist agents.
    Maintains descriptors, status, and routes assignments.
    """
    _instance: Optional[AgentRegistry] = None
    _lock = threading.RLock()

    def __init__(self):
        self._agents: Dict[str, AgentDescriptor] = {}
        self._init_builtins()

    @classmethod
    def get_instance(cls) -> AgentRegistry:
        with cls._lock:
            if cls._instance is None:
                cls._instance = AgentRegistry()
            return cls._instance

    def _init_builtins(self):
        """Initializes existing OS Agent and registers future agent stubs."""
        # 1. OS / System Agent (ACTIVE & ONLINE)
        self.register_agent(AgentDescriptor(
            agent_id="os_system_agent",
            name="Nova OS System Specialist Agent",
            version="2.0.0",
            status=AgentStatus.ONLINE,
            capabilities={
                AgentCapability.SYSTEM_MANAGEMENT,
                AgentCapability.FILE_SYSTEM,
                AgentCapability.PROCESS_MANAGEMENT,
                AgentCapability.NETWORK_DIAGNOSTICS,
                AgentCapability.PORT_MANAGEMENT,
                AgentCapability.SYSTEM_DIAGNOSTICS,
            },
            tools=[
                "filesystem",
                "process_manager",
                "port_manager",
                "network_diagnostics",
                "system_diagnostics",
                "project_builder",
                "powershell",
                "cmd",
            ],
            database_reference="nova_os_agent.db",
            memory_reference="os_knowledge",
            risk_classes={"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH", "PRIVILEGED", "DESTRUCTIVE"},
            supported_task_types=["os_task", "file_task", "system_task", "process_task", "port_task"],
            availability=True,
            adapter=_os_agent_v2_adapter,
            max_concurrency=4,
        ))

        # 1b. OS Agent alias ('os_agent')
        self.register_agent(AgentDescriptor(
            agent_id="os_agent",
            name="Nova OS Specialist Agent (Alias)",
            version="2.0.0",
            status=AgentStatus.ONLINE,
            capabilities={
                AgentCapability.SYSTEM_MANAGEMENT,
                AgentCapability.FILE_SYSTEM,
                AgentCapability.PROCESS_MANAGEMENT,
                AgentCapability.SYSTEM_DIAGNOSTICS,
            },
            tools=[
                "filesystem",
                "process_manager",
                "port_manager",
                "network_diagnostics",
                "system_diagnostics",
                "project_builder",
                "powershell",
                "cmd",
            ],
            database_reference="nova_os_agent.db",
            memory_reference="os_knowledge",
            risk_classes={"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH"},
            supported_task_types=["os_task", "file_task", "system_task"],
            availability=True,
            adapter=_os_agent_v2_adapter,
            max_concurrency=4,
        ))

        # 2a. Register Research Agent (ONLINE — Phase 4 Specialist #3)
        self.register_agent(AgentDescriptor(
            agent_id    = "research_agent",
            name        = "Deep Web & Literature Research Agent",
            version     = "1.0.0",
            status      = AgentStatus.ONLINE,
            capabilities= {AgentCapability.RESEARCH},
            tools       = ["web_search", "page_extractor", "evidence_scorer", "conflict_detector", "llm_synthesizer"],
            memory_reference  = "research_knowledge",
            risk_classes      = {"SAFE", "READ_ONLY"},
            supported_task_types = ["research_task", "knowledge_task", "web_search_task", "fact_check_task"],
            availability = True,
            adapter      = _research_agent_adapter,
            max_concurrency = 3,
        ))

        # 2b. Register Prompt Creator Agent (ONLINE — Phase 4 Specialist #2)
        self.register_agent(AgentDescriptor(
            agent_id    = "prompt_creator_agent",
            name        = "Nova Prompt Creator Specialist Agent",
            version     = "2.0.0",
            status      = AgentStatus.ONLINE,
            capabilities= {AgentCapability.PROMPT_CREATION},
            tools       = ["context_filter", "capability_resolver", "risk_engine", "verification_generator", "template_engine"],
            database_reference = "nova_prompt_creator.db",
            memory_reference   = "prompt_knowledge",
            risk_classes       = {"SAFE", "READ_ONLY"},
            supported_task_types = ["prompt_task", "task_packet_task", "instruction_task"],
            availability = True,
            adapter      = _prompt_creator_adapter,
            max_concurrency = 5,
        ))

        # 2c. Register File & Document Agent (ONLINE — Phase 4 Specialist #4)
        self.register_agent(AgentDescriptor(
            agent_id    = "file_document_agent",
            name        = "Nova File & Document Specialist Agent",
            version     = "1.0.0",
            status      = AgentStatus.ONLINE,
            capabilities= {AgentCapability.DOCUMENT_PROCESSING, AgentCapability.FILE_SYSTEM, AgentCapability.TASK_VERIFICATION},
            tools       = ["safe_path_resolver", "format_detector", "pdf_engine", "word_engine", "conflict_engine", "archive_manager", "file_organizer"],
            database_reference = "nova_file_document.db",
            memory_reference   = "document_knowledge",
            risk_classes       = {"SAFE", "READ_ONLY", "LOW"},
            supported_task_types = ["document_task", "file_task", "pdf_task", "archive_task", "organization_task"],
            availability = True,
            adapter      = _file_document_adapter,
            max_concurrency = 4,
        ))

        # 2d. Register Web Browsing Agent (ONLINE — Phase 4 Specialist #5)
        self.register_agent(AgentDescriptor(
            agent_id    = "web_browsing_agent",
            name        = "Nova Web & Browsing Specialist Agent",
            version     = "1.0.0",
            status      = AgentStatus.ONLINE,
            capabilities= {AgentCapability.WEB_BROWSING, AgentCapability.TASK_VERIFICATION},
            tools       = ["web_navigation", "dom_search", "element_interaction", "scroll_engine", "media_control", "tab_manager"],
            database_reference = "nova_web_agent.db",
            memory_reference   = "web_knowledge",
            risk_classes       = {"SAFE", "READ_ONLY", "LOW"},
            supported_task_types = ["web_task", "browser_task", "search_task", "navigation_task", "tab_task"],
            availability = True,
            adapter      = _web_browsing_adapter,
            max_concurrency = 4,
        ))

        # 2e. Register Developer / Code Agent (ONLINE — Phase 4 Specialist #6)
        self.register_agent(AgentDescriptor(
            agent_id    = "developer_agent",
            name        = "Nova Developer / Code Agent",
            version     = "1.0.0",
            status      = AgentStatus.ONLINE,
            capabilities= {
                AgentCapability.CODE_DEVELOPMENT,
                AgentCapability.TESTING_QA,
                AgentCapability.DEVOPS_DEPLOYMENT,
                AgentCapability.FILE_SYSTEM,
                AgentCapability.TASK_VERIFICATION,
            },
            tools       = [
                "project_discovery",
                "repo_inspector",
                "arch_mapper",
                "code_search",
                "safe_file_editor",
                "conflict_detector",
                "impact_analyzer",
                "test_runner",
                "build_runner",
                "runtime_verifier",
                "debug_loop",
                "git_manager",
                "model_router",
                "resource_lock",
            ],
            database_reference   = "nova_developer_agent.db",
            memory_reference     = "developer_knowledge",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH"},
            supported_task_types = [
                "code_task", "fix_task", "feature_task", "refactor_task",
                "review_task", "test_task", "build_task", "git_task",
                "debug_task", "migration_task",
            ],
            availability    = True,
            adapter         = _developer_agent_adapter,
            max_concurrency = 3,
        ))

        # 2f. Register Database Agent (ONLINE — Phase 4 Specialist #7)
        self.register_agent(AgentDescriptor(
            agent_id    = "database_agent",
            name        = "Nova Database Engineering & Intelligence Specialist Agent",
            version     = "1.0.0",
            status      = AgentStatus.ONLINE,
            capabilities= {
                AgentCapability.DATABASE_OPERATIONS,
                AgentCapability.TASK_VERIFICATION,
                AgentCapability.SYSTEM_DIAGNOSTICS,
            },
            tools       = [
                "db_discovery",
                "schema_inspector",
                "query_engine",
                "transaction_manager",
                "index_manager",
                "migration_engine",
                "backup_engine",
                "restore_engine",
                "integrity_checker",
                "performance_analyzer",
                "data_profiler",
                "resource_lock",
            ],
            database_reference   = "nova_database_agent.db",
            memory_reference     = "database_knowledge",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH", "DESTRUCTIVE"},
            supported_task_types = [
                "db_task", "query_task", "schema_task", "migration_task",
                "backup_task", "restore_task", "integrity_task",
                "performance_task", "optimization_task", "security_task", "profile_task",
            ],
            availability    = True,
            adapter         = _database_agent_adapter,
            max_concurrency = 4,
        ))

        # 2g. Register Data / Excel Agent (ONLINE — Phase 4 Specialist #8)
        self.register_agent(AgentDescriptor(
            agent_id    = "data_excel_agent",
            name        = "Nova Data & Excel Automation Specialist Agent",
            version     = "1.0.0",
            status      = AgentStatus.ONLINE,
            capabilities= {
                AgentCapability.DATA_EXCEL_ANALYSIS,
                AgentCapability.TASK_VERIFICATION,
                AgentCapability.FILE_SYSTEM,
            },
            tools       = [
                "workbook_inspector",
                "tabular_profiler",
                "data_cleaner",
                "semantic_mapper",
                "template_autofill",
                "formula_engine",
                "format_preserver",
                "reconciliation_verifier",
                "conflict_detector",
                "resource_lock",
            ],
            database_reference   = "nova_data_agent.db",
            memory_reference     = "data_knowledge",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH"},
            supported_task_types = [
                "excel_task", "data_task", "spreadsheet_task", "csv_task",
                "profile_task", "clean_task", "autofill_task", "formula_task",
                "transform_task", "reconciliation_task",
            ],
            availability    = True,
            adapter         = _data_excel_adapter,
            max_concurrency = 4,
        ))

        # 2h. Register Testing / QA Agent (ONLINE — Phase 4 Specialist #9)
        self.register_agent(AgentDescriptor(
            agent_id     = "testing_qa_agent",
            name         = "Nova Testing & QA Specialist Agent",
            version      = "1.0.0",
            status       = AgentStatus.ONLINE,
            capabilities = {AgentCapability.TESTING_QA, AgentCapability.TASK_VERIFICATION},
            tools        = [
                "environment_inspector",
                "test_strategy_engine",
                "requirement_mapper",
                "test_case_engine",
                "fixture_manager",
                "test_execution_engine",
                "evidence_collector",
                "failure_classifier",
                "failure_reproducer",
                "bug_reporter",
                "regression_runner",
                "flaky_detector",
                "performance_tester",
                "recovery_tester",
                "resource_lock",
            ],
            database_reference   = "nova_testing_qa.db",
            memory_reference     = "qa_knowledge",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH"},
            supported_task_types = [
                "qa_task", "test_task", "regression_task", "bug_verification_task",
                "flaky_check_task", "performance_test_task", "system_test_task",
                "integration_test_task",
            ],
            availability    = True,
            adapter         = _testing_qa_adapter,
            max_concurrency = 4,
        ))

        # 2i. Register DevOps / Deployment Agent (ONLINE — Phase 4 Specialist #10)
        self.register_agent(AgentDescriptor(
            agent_id     = "devops_deployment_agent",
            name         = "Nova DevOps & Deployment Specialist Agent",
            version      = "1.0.0",
            status       = AgentStatus.ONLINE,
            capabilities = {
                AgentCapability.DEVOPS_DEPLOYMENT,
                AgentCapability.SYSTEM_MANAGEMENT,
                AgentCapability.TASK_VERIFICATION,
            },
            tools        = [
                "environment_manager",
                "infrastructure_inventory",
                "release_manager",
                "artifact_engine",
                "build_engine",
                "pre_deployment_gate",
                "qa_gate",
                "deployment_engine",
                "health_readiness_engine",
                "smoke_test_engine",
                "rollback_engine",
                "incident_manager",
                "resource_lock",
            ],
            database_reference   = "nova_devops_agent.db",
            memory_reference     = "devops_knowledge",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH", "PRIVILEGED"},
            supported_task_types = [
                "deploy_task", "release_task", "build_task", "rollback_task",
                "infrastructure_task", "health_check_task", "smoke_test_task",
                "drift_check_task", "incident_task",
            ],
            availability    = True,
            adapter         = _devops_deployment_adapter,
            max_concurrency = 3,
        ))

        # 2k. Register Communications Specialist Agent (ONLINE — Phase 4 Specialist #11)
        self.register_agent(AgentDescriptor(
            agent_id     = "communications_agent",
            name         = "Nova Communications Specialist Agent",
            version      = "1.0.0",
            status       = AgentStatus.ONLINE,
            capabilities = {
                AgentCapability.COMMUNICATIONS,
                AgentCapability.TASK_VERIFICATION,
            },
            tools        = [
                "recipient_resolver",
                "message_intent_engine",
                "attachment_validator",
                "transient_otp_handler",
                "duplicate_detector",
                "whatsapp_adapter",
                "email_adapter",
                "thread_context_manager",
                "delivery_verifier",
                "inbox_monitor",
                "resource_lock",
            ],
            database_reference   = "nova_communications_agent.db",
            memory_reference     = "comm_knowledge",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH", "PRIVILEGED"},
            supported_task_types = [
                "communication_task", "whatsapp_task", "email_task", "message_task",
                "send_message", "read_inbox", "search_messages", "monitor_inbox",
                "verify_delivery", "resolve_contact",
            ],
            availability    = True,
            adapter         = _communications_adapter,
            max_concurrency = 4,
        ))

        # 2l. Register Image Creation Specialist Agent (ONLINE — Phase 4 Specialist #12)
        self.register_agent(AgentDescriptor(
            agent_id     = "image_agent",
            name         = "Nova Image Creation Specialist Agent",
            version      = "1.0.0",
            status       = AgentStatus.ONLINE,
            capabilities = {
                AgentCapability.IMAGE_GENERATION,
                AgentCapability.TASK_VERIFICATION,
            },
            tools        = [
                "visual_intent_engine",
                "visual_brief_engine",
                "prompt_engine",
                "provider_capability_registry",
                "model_router",
                "generation_engine",
                "file_validator",
                "image_quality_verifier",
                "asset_manager",
                "duplicate_detector",
                "rate_limiter",
                "resource_lock",
            ],
            database_reference   = "nova_image_agent.db",
            memory_reference     = "image_memory",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH"},
            supported_task_types = [
                "image_task", "text_to_image", "image_generation", "visual_task",
                "variation_task", "image_edit", "visual_brief", "generate_image",
                "create_image", "render_image",
            ],
            availability    = True,
            adapter         = _image_agent_adapter,
            max_concurrency = 4,
        ))

        # 2m. Register Video & Media Specialist Agent (ONLINE — Phase 4 Specialist #13)
        self.register_agent(AgentDescriptor(
            agent_id     = "video_media_agent",
            name         = "Nova Video & Media Specialist Agent",
            version      = "1.0.0",
            status       = AgentStatus.ONLINE,
            capabilities = {
                AgentCapability.VIDEO_MEDIA,
                AgentCapability.TASK_VERIFICATION,
            },
            tools        = [
                "media_intent_engine",
                "script_engine",
                "storyboard_engine",
                "shot_planner",
                "provider_capability_registry",
                "model_router",
                "timeline_engine",
                "audio_engine",
                "subtitle_engine",
                "render_engine",
                "media_validator",
                "quality_control_engine",
                "asset_manager",
                "media_locks",
            ],
            database_reference   = "nova_video_agent.db",
            memory_reference     = "video_memory",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH"},
            supported_task_types = [
                "video_task", "media_task", "render_video", "create_video",
                "youtube_video", "youtube_short", "instagram_reel", "reels_task",
                "cinematic_video", "generate_video", "storyboard_task",
            ],
            availability    = True,
            adapter         = _video_media_adapter,
            max_concurrency = 3,
        ))

        # 2n. Register Finance Specialist Agent (ONLINE — Phase 4 Specialist #14)
        self.register_agent(AgentDescriptor(
            agent_id     = "finance_agent",
            name         = "Nova Financial Intelligence & Analysis Specialist Agent",
            version      = "1.0.0",
            status       = AgentStatus.ONLINE,
            capabilities = {
                AgentCapability.FINANCIAL_ANALYSIS,
                AgentCapability.TASK_VERIFICATION,
            },
            tools        = [
                "financial_calculation_engine",
                "financial_modeling_engine",
                "financial_statement_analyzer",
                "multi_currency_engine",
                "financial_anomaly_detector",
                "financial_document_analyzer",
                "high_impact_safety_gate",
                "financial_report_generator",
            ],
            database_reference   = "nova_finance_agent.db",
            memory_reference     = "finance_memory",
            risk_classes         = {"SAFE", "READ_ONLY", "LOW", "MEDIUM", "HIGH", "PRIVILEGED"},
            supported_task_types = [
                "finance_task", "financial_analysis", "ratio_analysis", "profitability_analysis",
                "budget_task", "scenario_analysis", "valuation_task", "invoice_task",
                "statement_analysis", "cash_flow_task", "anomaly_detection",
            ],
            availability    = True,
            adapter         = _finance_agent_adapter,
            max_concurrency = 4,
        ))

        # 2p. Nova Cybersecurity & Security Specialist Agent
        self.register_agent(AgentDescriptor(
            agent_id        = "security_agent",
            name            = "Nova Cybersecurity & Autonomous Protection Specialist Agent",
            version         = "1.0.0",
            status          = AgentStatus.ONLINE,
            capabilities    = {AgentCapability.SECURITY_AUDIT, AgentCapability.TASK_VERIFICATION},
            tools           = [
                "threat_detection_engine",
                "authorization_policy_engine",
                "secret_scanner_engine",
                "prompt_injection_guard",
                "command_security_firewall",
                "file_path_sanitizer",
                "process_integrity_monitor",
                "security_audit_logger",
            ],
            database_reference = "nova_security_agent.db",
            memory_reference   = "security_memory",
            risk_classes    = {"LOW", "MEDIUM", "HIGH", "CRITICAL", "SAFE", "READ_ONLY", "PRIVILEGED"},
            supported_task_types = [
                "security_task", "security_audit", "threat_detection", "secret_scan",
                "authorization_check", "prompt_injection_check", "command_firewall",
                "vulnerability_scan", "compliance_audit", "incident_response",
            ],
            availability    = True,
            adapter         = _security_agent_adapter,
            max_concurrency = 4,
        ))

        # 2q. Task Verification Agent (Phase 4 Specialist #16 — Supreme Reality Gate)
        self.register_agent(AgentDescriptor(
            agent_id        = "task_verification_agent",
            name            = "Task Verification & Reality Agent",
            version         = "1.0.0",
            status          = AgentStatus.ONLINE,
            capabilities    = {
                AgentCapability.TASK_VERIFICATION,
                AgentCapability.SYSTEM_DIAGNOSTICS,
                AgentCapability.SECURITY_AUDIT,
            },
            tools           = [
                "physical_file_verifier",
                "process_state_verifier",
                "browser_dom_verifier",
                "syntax_ast_verifier",
                "database_record_verifier",
                "temporal_freshness_engine",
                "conflict_resolution_engine",
                "shutdown_integrity_verifier",
                "proof_object_generator",
            ],
            database_reference = "nova_task_verification.db",
            memory_reference   = "verification_memory",
            risk_classes    = {"LOW", "MEDIUM", "HIGH", "CRITICAL", "SAFE", "READ_ONLY"},
            supported_task_types = [
                "task_verification", "reality_check", "outcome_verification",
                "evidence_collection", "conflict_detection", "stale_check",
                "shutdown_verification", "graph_verification",
            ],
            availability    = True,
            adapter         = _task_verification_agent_adapter,
            max_concurrency = 4,
        ))

        # 2r. Pre-register Future Specialists (None currently pending)
        future_agents: List[Tuple[str, str, Set[AgentCapability]]] = []

        for aid, aname, caps in future_agents:
            self.register_agent(AgentDescriptor(
                agent_id=aid,
                name=aname,
                version="0.1.0-stub",
                status=AgentStatus.UNAVAILABLE,
                capabilities=caps,
                tools=[],
                availability=False,
                adapter=None,
            ))

    def register_agent(self, descriptor: AgentDescriptor) -> None:
        with self._lock:
            self._agents[descriptor.agent_id] = descriptor
            logger.info(f"[AGENT_REGISTRY] Registered agent '{descriptor.agent_id}' (status={descriptor.status.value})")

    def get_agent(self, agent_id: str) -> Optional[AgentDescriptor]:
        with self._lock:
            key = agent_id.lower()
            if key in ("qa_agent", "testing_agent"):
                key = "testing_qa_agent"
            elif key in ("devops_agent", "deployment_agent", "infra_agent"):
                key = "devops_deployment_agent"
            elif key in ("whatsapp_agent", "email_agent", "comm_agent", "communication_agent", "comms_agent"):
                key = "communications_agent"
            elif key in ("image_creation_agent", "diffusion_agent", "visual_agent", "image_creator", "nova_image_agent"):
                key = "image_agent"
            elif key in ("video_agent", "media_agent", "reels_agent", "shorts_agent", "media_production_agent", "nova_video_agent"):
                key = "video_media_agent"
            elif key in ("financial_agent", "fin_agent", "finance_analyst_agent", "finance_intelligence_agent", "nova_finance_agent"):
                key = "finance_agent"
            elif key in ("sec_agent", "cybersecurity_agent", "nova_security_agent", "security_analyst_agent"):
                key = "security_agent"
            elif key in ("data_analysis_agent", "data_agent", "excel_agent", "spreadsheet_agent"):
                key = "data_excel_agent"
            elif key in ("verification_agent", "task_verifier", "reality_agent", "truth_agent", "task_verification"):
                key = "task_verification_agent"
            return self._agents.get(key) or self._agents.get(agent_id)

    def resolve_agent_name(self, agent_name: str) -> Optional[str]:
        """Resolves an agent name or alias to its primary registered agent_id."""
        agent = self.get_agent(agent_name)
        return agent.agent_id if agent else None

    def list_agents(self) -> List[AgentDescriptor]:
        with self._lock:
            return list(self._agents.values())

    def list_all_agents(self) -> List[AgentDescriptor]:
        """Spec Section 29, 70: Returns all registered specialist agents."""
        return self.list_agents()

    def list_available_agents(self) -> List[AgentDescriptor]:
        with self._lock:
            return [a for a in self._agents.values() if a.availability and a.status == AgentStatus.ONLINE]

    def update_agent_status(self, agent_id: str, status: AgentStatus, health: Optional[Dict] = None) -> bool:
        with self._lock:
            agent = self.get_agent(agent_id)
            if not agent:
                return False
            agent.status = status
            agent.availability = (status in (AgentStatus.ONLINE, AgentStatus.BUSY))
            if health:
                agent.health.update(health)
            return True

    def dispatch_to_agent(self, agent_id: str, packet: AgentAssignmentPacket, *, stop=None) -> Dict[str, Any]:
        """
        Dispatches an assignment packet to a specialist agent through its adapter.
        Includes Prompt Creator transformation boundary and complete failure containment.
        """
        with self._lock:
            agent = self.get_agent(agent_id)

            if not agent:
                return {
                    "success": False,
                    "task_id": packet.task_id,
                    "error": f"Agent '{agent_id}' not found in registry.",
                    "status": "FAILED",
                }
            if not agent.availability or agent.status != AgentStatus.ONLINE:
                return {
                    "success": False,
                    "task_id": packet.task_id,
                    "error": f"Agent '{agent_id}' is currently {agent.status.value} (unavailable).",
                    "error_code": "AGENT_BUSY" if agent.status == AgentStatus.BUSY else "AGENT_UNAVAILABLE",
                    "not_started": True,
                    "status": "BLOCKED_BY_CAPABILITY",
                }
            if not agent.adapter:
                return {
                    "success": False,
                    "task_id": packet.task_id,
                    "error": f"Agent '{agent_id}' has no execution adapter implemented.",
                    "status": "UNIMPLEMENTED",
                }

        try:
            from modules.execution.agent_workflow import run_assignment
            return run_assignment(
                agent_id, packet, lambda prepared: self._execute_reserved(agent, prepared),
                prepare_packet=get_prompt_creator_bridge().transform_task_packet, stop=stop,
            )
        except Exception as exc:
            logger.exception("Agent workflow failed for %s", packet.task_id)
            return {"success": False, "status": "FAILED", "task_id": packet.task_id,
                    "error": f"Agent workflow failed: {exc}", "actions_taken": [], "evidence": []}

    def _execute_reserved(self, agent: AgentDescriptor, packet: AgentAssignmentPacket) -> dict:
        # Preparation may overlap another request. Reserve capacity atomically.
        with self._lock:
            if not agent.availability or agent.status != AgentStatus.ONLINE or agent.current_tasks >= agent.max_concurrency:
                return {"success": False, "task_id": packet.task_id, "status": "BLOCKED_BY_CAPABILITY",
                        "error_code": "AGENT_BUSY" if agent.status == AgentStatus.BUSY or agent.current_tasks >= agent.max_concurrency else "AGENT_UNAVAILABLE",
                        "not_started": True,
                        "error": f"Agent '{agent.agent_id}' is unavailable or busy."}
            agent.current_tasks += 1
            if agent.current_tasks >= agent.max_concurrency:
                agent.status = AgentStatus.BUSY

        try:
            start_t = time.perf_counter()
            from modules.execution.task_result import build_handoff_metadata, normalize_specialist_result
            raw = agent.adapter(packet)
            ctx = packet.context if isinstance(getattr(packet, "context", None), dict) else {}
            handoff = build_handoff_metadata(
                packet.task_id,
                original_request=ctx.get("original_request") or getattr(packet, "goal", ""),
                parent_step=ctx.get("parent_step") or getattr(packet, "goal_id", ""),
                session_id=ctx.get("session_id", ""),
                project_id=ctx.get("project_id", ""),
                browser_handle=ctx.get("browser_handle"),
                dependencies=getattr(packet, "dependencies", None),
            )
            result = normalize_specialist_result(
                packet.task_id,
                raw,
                agent_id=agent.agent_id,
                source=f"agent_registry:{agent.agent_id}",
                handoff=handoff,
            )
            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            with self._lock:
                agent.health["latency_ms"] = round(elapsed_ms, 2)
                agent.health["total_tasks"] = agent.health.get("total_tasks", 0) + 1
                success = bool(result.get("success", False))
                if success:
                    agent.health["successful_tasks"] = agent.health.get("successful_tasks", 0) + 1
                    agent.health["last_success"] = time.time()
                else:
                    agent.health["failed_tasks"] = agent.health.get("failed_tasks", 0) + 1
                    agent.health["last_failure"] = time.time()
                agent.health["failure_rate"] = round(agent.health.get("failed_tasks", 0) / max(1, agent.health["total_tasks"]), 3)
            return result
        except Exception as exc:
            logger.error(f"[AGENT_REGISTRY] Worker '{agent.agent_id}' crashed during task '{packet.task_id}': {exc}", exc_info=True)
            with self._lock:
                agent.health["total_tasks"] = agent.health.get("total_tasks", 0) + 1
                agent.health["failed_tasks"] = agent.health.get("failed_tasks", 0) + 1
                agent.health["last_failure"] = time.time()
                agent.health["failure_rate"] = round(agent.health.get("failed_tasks", 0) / max(1, agent.health.get("total_tasks", 1)), 3)
            return {
                "success": False,
                "task_id": packet.task_id,
                "status": "FAILED",
                "error": f"Worker crashed: {exc}",
                "actions_taken": [],
                "evidence": [],
            }
        finally:
            with self._lock:
                agent.current_tasks = max(0, agent.current_tasks - 1)
                if agent.status == AgentStatus.BUSY and agent.current_tasks < agent.max_concurrency:
                    agent.status = AgentStatus.ONLINE

    def find_capable_agent(self, required_capabilities: Set[AgentCapability], task_type: str = "") -> Optional[AgentDescriptor]:
        """
        Finds an online agent satisfying all required capabilities (Spec Section 21 & 91).
        Returns None if missing capability.
        """
        with self._lock:
            for agent in self._agents.values():
                if not agent.availability or agent.status != AgentStatus.ONLINE:
                    continue
                if required_capabilities.issubset(agent.capabilities):
                    if not task_type or task_type in agent.supported_task_types:
                        return agent
            return None

    def form_agent_team(self, domains: List[str]) -> List[AgentDescriptor]:
        """
        Forms a specialized multi-agent team based on goal domains (Spec Section 20 & 83).
        """
        team: List[AgentDescriptor] = []
        domain_map = {
            "INFORMATION": "research_agent",
            "RESEARCH": "research_agent",
            "WEB": "web_browsing_agent",
            "CODE": "developer_agent",
            "FILE": "file_document_agent",
            "DATA": "data_excel_agent",
            "DATABASE": "database_agent",
            "TESTING": "testing_qa_agent",
            "DEVOPS": "devops_deployment_agent",
            "COMMUNICATION": "communications_agent",
            "IMAGE": "image_agent",
            "VIDEO": "video_media_agent",
            "FINANCE": "finance_agent",
            "SECURITY": "security_agent",
            "VERIFICATION": "task_verification_agent",
        }
        with self._lock:
            seen = set()
            for d in domains:
                aid = domain_map.get(d.upper())
                if aid and aid not in seen:
                    agent = self.get_agent(aid)
                    if agent and agent.availability:
                        team.append(agent)
                        seen.add(aid)
            # Default to OS agent if no domain matched
            if not team:
                os_agent = self.get_agent("os_system_agent")
                if os_agent:
                    team.append(os_agent)
            return team

    def record_agent_handoff(
        self,
        source_agent: str,
        target_agent: str,
        task_id: str,
        goal: str,
        data: Dict[str, Any],
        artifacts: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Records a structured multi-agent handoff contract (Spec Section 26 & 58).
        """
        handoff = {
            "handoff_id": f"hnd_{uuid.uuid4().hex[:8]}",
            "source_agent": source_agent,
            "target_agent": target_agent,
            "task_id": task_id,
            "goal": goal,
            "data": data,
            "artifacts": artifacts or [],
            "timestamp": time.time(),
        }
        logger.info("[AGENT_REGISTRY] Structured Handoff: %s -> %s (task=%s)", source_agent, target_agent, task_id)
        return handoff

    def get_health_summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                aid: {
                    "status": a.status.value if isinstance(a.status, AgentStatus) else str(a.status),
                    "version": a.version,
                    "available": a.availability,
                    "current_tasks": a.current_tasks,
                    "health": a.health,
                }
                for aid, a in self._agents.items()
            }


# ─────────────────────────────────────────────────────────────────────
# 7. Agent Selection Engine
# ─────────────────────────────────────────────────────────────────────

class AgentSelectionEngine:
    """
    Selects the optimal specialist worker agent for a given task node or capability.
    Considers capabilities, tools, availability, workload, and risk level.
    """
    def __init__(self, registry: Optional[AgentRegistry] = None):
        self._registry = registry or AgentRegistry.get_instance()

    def select_agent_for_task(
        self,
        goal: str,
        required_capabilities: Optional[List[AgentCapability]] = None,
        required_tools: Optional[List[str]] = None,
        risk_level: str = "LOW",
    ) -> Tuple[Optional[AgentDescriptor], Optional[str]]:
        """
        Evaluates task requirements and selects the best matching agent.
        Returns (descriptor, None) on success, or (None, rejection_reason).
        """
        all_agents = self._registry.list_agents()
        req_caps = set(required_capabilities or [])
        req_tools = set(required_tools or [])

        # Infer OS requirements from goal if not specified
        goal_lower = goal.lower()
        if not req_caps and not req_tools:
            if any(k in goal_lower for k in [
                "security", "vulnerability", "threat", "secret", "leakage",
                "penetration", "malware", "injection", "authorization", "permission",
                "firewall", "quarantine", "credential", "sanitiz", "attack", "policy",
                "incident", "cve", "compromise", "privilege"
            ]):
                req_caps.add(AgentCapability.SECURITY_AUDIT)
            elif any(k in goal_lower for k in [
                "finance", "financial", "budget", "revenue", "profit", "cash flow",
                "cagr", "roi", "npv", "irr", "balance sheet", "income statement",
                "ebitda", "gross margin", "net margin", "operating margin", "break even",
                "invoice", "tax", "expense", "valuation", "portfolio", "debt to equity"
            ]):
                req_caps.add(AgentCapability.FINANCIAL_ANALYSIS)
            elif any(k in goal_lower for k in ["video", "reel", "reels", "shorts", "short", "clip", "cinematic", "movie", "footage", "tiktok", "storyboard"]):
                req_caps.add(AgentCapability.VIDEO_MEDIA)
            elif any(k in goal_lower for k in ["image", "picture", "photo", "draw", "render", "illustration", "wallpaper", "poster", "visual", "banao", "artwork"]):
                req_caps.add(AgentCapability.IMAGE_GENERATION)
            elif any(k in goal_lower for k in ["email", "mail", "whatsapp", "message", "send text", "inbox", "sms", "chat"]):
                req_caps.add(AgentCapability.COMMUNICATIONS)
            elif any(k in goal_lower for k in ["code", "develop", "implement function", "refactor"]):
                req_caps.add(AgentCapability.CODE_DEVELOPMENT)
            elif any(k in goal_lower for k in ["research", "find articles", "study", "academic paper"]) or re.search(r"\bpaper\b", goal_lower):
                req_caps.add(AgentCapability.RESEARCH)
            elif any(k in goal_lower for k in ["folder", "file", "directory", "process", "port", "disk", "node", "python", "service", "cmd", "powershell", "system"]):
                req_caps.add(AgentCapability.SYSTEM_MANAGEMENT)

        candidates: List[Tuple[AgentDescriptor, float]] = []

        for agent in all_agents:
            score = 0.0
            # Check capability match
            matching_caps = agent.capabilities.intersection(req_caps)
            if req_caps and not matching_caps:
                continue
            score += len(matching_caps) * 10.0

            # Check tool match
            matching_tools = set(agent.tools).intersection(req_tools)
            score += len(matching_tools) * 5.0

            # Check risk level capability
            if risk_level not in agent.risk_classes and risk_level != "LOW":
                continue

            # Check availability
            if not agent.availability or agent.status != AgentStatus.ONLINE:
                score -= 100.0  # severely penalized

            # Workload penalty
            score -= (agent.current_tasks * 2.0)

            candidates.append((agent, score))

        if not candidates:
            return None, "No registered agent matches the required capabilities or risk profile."

        # Sort candidates descending by score
        candidates.sort(key=lambda x: x[1], reverse=True)
        best_agent, best_score = candidates[0]

        if best_score < 0:
            return None, f"Specialist '{best_agent.name}' is registered but currently {best_agent.status.value}."

        return best_agent, None

    def select_agent(
        self,
        goal: str,
        required_capabilities: Optional[List[AgentCapability]] = None,
        required_tools: Optional[List[str]] = None,
        risk_level: str = "LOW",
    ) -> Optional[AgentDescriptor]:
        """Convenience method returning the selected AgentDescriptor directly, or None."""
        desc, _ = self.select_agent_for_task(goal, required_capabilities, required_tools, risk_level)
        return desc


def get_agent_registry() -> AgentRegistry:
    return AgentRegistry.get_instance()


def get_agent_selection_engine() -> AgentSelectionEngine:
    return AgentSelectionEngine(get_agent_registry())
