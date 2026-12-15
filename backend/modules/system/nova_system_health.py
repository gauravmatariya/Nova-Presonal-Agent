"""
NOVA System Health Graph & Proactive Diagnostics — Cognitive OS 5.0
═══════════════════════════════════════════════════════════════════
Implements:
  1. 15-Subsystem Health Tracking (Spec Section 52):
     NBR, VOICE, STT, TTS, MASTER, PLANNER, MEMORY, WORLD_MODEL,
     AGENT_ROUTER, AGENTS, TOOLS, IPC, DATABASE, BROWSER, OS_CONTROL.
  2. Subsystem Health States:
     HEALTHY, DEGRADED, FAILED.
  3. Proactive Diagnostics & Strategy Switching (Spec Section 51, 53):
     Detects recurring subsystem anomalies (e.g. 5 consecutive Web search failures)
     and automatically signals strategy fallback (e.g. to OS browser or API).
  4. Forensic Diagnostic Reporting:
     Provides detailed diagnostic snapshot without exposing internal reasoning.
"""

import time
import logging
from typing import Optional, Dict, List, Any, Tuple
from dataclasses import dataclass, field, asdict
from enum import Enum

logger = logging.getLogger("nova.system_health")


class Subsystem(str, Enum):
    NBR = "NBR"
    VOICE = "VOICE"
    STT = "STT"
    TTS = "TTS"
    MASTER = "MASTER"
    PLANNER = "PLANNER"
    MEMORY = "MEMORY"
    WORLD_MODEL = "WORLD_MODEL"
    AGENT_ROUTER = "AGENT_ROUTER"
    AGENTS = "AGENTS"
    TOOLS = "TOOLS"
    IPC = "IPC"
    DATABASE = "DATABASE"
    BROWSER = "BROWSER"
    OS_CONTROL = "OS_CONTROL"


class HealthState(str, Enum):
    UNKNOWN = "UNKNOWN"
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"


@dataclass
class SubsystemHealth:
    name: Subsystem
    state: HealthState = HealthState.UNKNOWN
    latency_ms: float = 0.0
    consecutive_failures: int = 0
    total_calls: int = 0
    total_failures: int = 0
    last_check: float = 0.0
    recent_errors: List[str] = field(default_factory=list)
    active_incident: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name.value,
            "state": self.state.value,
            "latency_ms": round(self.latency_ms, 2),
            "consecutive_failures": self.consecutive_failures,
            "total_calls": self.total_calls,
            "total_failures": self.total_failures,
            "last_check": self.last_check,
            "recent_errors": self.recent_errors[-5:],
            "active_incident": self.active_incident,
        }


class SystemHealthGraph:
    """
    Maintains continuous operational health across all 15 core subsystems.
    """

    def __init__(self, failure_threshold_degraded: int = 2, failure_threshold_failed: int = 5):
        self.degraded_threshold = failure_threshold_degraded
        self.failed_threshold = failure_threshold_failed
        self._subsystems: Dict[Subsystem, SubsystemHealth] = {}
        self._init_subsystems()

    def _init_subsystems(self):
        for sub in Subsystem:
            self._subsystems[sub] = SubsystemHealth(name=sub)

    def record_success(self, subsystem: Subsystem, latency_ms: float = 0.0) -> None:
        """Records a successful operation in the specified subsystem."""
        if subsystem not in self._subsystems:
            self._subsystems[subsystem] = SubsystemHealth(name=subsystem)

        sh = self._subsystems[subsystem]
        sh.total_calls += 1
        sh.latency_ms = latency_ms
        sh.consecutive_failures = 0
        sh.state = HealthState.HEALTHY
        sh.active_incident = None
        sh.last_check = time.time()

    def record_failure(self, subsystem: Subsystem, error_message: str, latency_ms: float = 0.0) -> None:
        """Records a failure in the specified subsystem and updates its state."""
        if subsystem not in self._subsystems:
            self._subsystems[subsystem] = SubsystemHealth(name=subsystem)

        sh = self._subsystems[subsystem]
        sh.total_calls += 1
        sh.total_failures += 1
        sh.consecutive_failures += 1
        sh.latency_ms = latency_ms
        sh.last_check = time.time()
        sh.recent_errors.append(error_message[:150])
        if len(sh.recent_errors) > 20:
            sh.recent_errors.pop(0)

        if sh.consecutive_failures >= self.failed_threshold:
            sh.state = HealthState.FAILED
            sh.active_incident = f"Failed ({sh.consecutive_failures} consecutive errors): {error_message[:80]}"
            logger.error(f"[HEALTH] Subsystem {subsystem.value} marked FAILED: {error_message[:80]}")
        elif sh.consecutive_failures >= self.degraded_threshold:
            sh.state = HealthState.DEGRADED
            sh.active_incident = f"Degraded ({sh.consecutive_failures} consecutive errors): {error_message[:80]}"
            logger.warning(f"[HEALTH] Subsystem {subsystem.value} marked DEGRADED: {error_message[:80]}")

    def get_health(self, subsystem: Subsystem) -> SubsystemHealth:
        return self._subsystems.get(subsystem, SubsystemHealth(name=subsystem))

    def diagnose_system(self) -> Dict[str, Any]:
        """
        Produces a forensic diagnostic snapshot of all 15 subsystems.
        """
        healthy_count = sum(1 for s in self._subsystems.values() if s.state == HealthState.HEALTHY)
        degraded = [s.to_dict() for s in self._subsystems.values() if s.state == HealthState.DEGRADED]
        failed = [s.to_dict() for s in self._subsystems.values() if s.state == HealthState.FAILED]
        unknown = [s.to_dict() for s in self._subsystems.values() if s.state == HealthState.UNKNOWN]

        overall = "HEALTHY"
        if failed:
            overall = "FAILED"
        elif degraded:
            overall = "DEGRADED"
        elif unknown:
            overall = "UNKNOWN"

        # Generate proactive recommendations
        recommendations = []
        for d in degraded:
            sub_name = d["name"]
            recommendations.append(f"Subsystem {sub_name} is DEGRADED. Consider alternative tools or fallback providers.")
        for f in failed:
            sub_name = f["name"]
            recommendations.append(f"Subsystem {sub_name} is FAILED. Halt direct execution and route via backup strategy.")

        return {
            "overall_status": overall,
            "total_subsystems": len(self._subsystems),
            "healthy_count": healthy_count,
            "degraded_subsystems": degraded,
            "failed_subsystems": failed,
            "unknown_subsystems": unknown,
            "recommendations": recommendations,
            "all_subsystems": {k.value: v.to_dict() for k, v in self._subsystems.items()},
            "timestamp": time.time(),
        }

    def get_suggested_fallback(self, subsystem: Subsystem) -> Optional[Dict[str, Any]]:
        """
        Returns strategy fallback when a subsystem is degraded or failed (Spec Section 53).
        """
        sh = self.get_health(subsystem)
        if sh.state == HealthState.HEALTHY:
            return None

        if subsystem == Subsystem.BROWSER:
            return {
                "fallback_type": "USE_OS_SHELL_OR_SYSTEM_BROWSER",
                "reason": f"Browser subsystem is {sh.state.value}",
                "alternative_tool": "os_agent.open_url",
            }
        elif subsystem == Subsystem.TOOLS:
            return {
                "fallback_type": "USE_CLI_OR_POWERSHELL_DIRECT",
                "reason": f"Tools subsystem is {sh.state.value}",
                "alternative_tool": "powershell_runner",
            }
        elif subsystem == Subsystem.VOICE:
            return {
                "fallback_type": "TEXT_ONLY_MODE",
                "reason": f"Voice subsystem is {sh.state.value}",
                "alternative_tool": "chat_interface",
            }
        elif subsystem == Subsystem.PLANNER:
            return {
                "fallback_type": "RULE_BASED_PLANNING",
                "reason": f"Planner subsystem is {sh.state.value}",
                "alternative_tool": "rule_decomposer",
            }
        return {
            "fallback_type": "GENERIC_SAFE_FALLBACK",
            "reason": f"{subsystem.value} is {sh.state.value}",
        }


# Global singleton instance
_system_health_graph = SystemHealthGraph()

def get_system_health_graph() -> SystemHealthGraph:
    return _system_health_graph
