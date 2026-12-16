"""
NOVA Centralized Model Router & Agent Capability Mapping
═══════════════════════════════════════════════════════════════════════════════
Implements the Centralized Model & Provider Router for Nova Master and all
16 specialist worker agents.

Architecture:
  SPECIALIST AGENT
      ↓
  CENTRAL MODEL ROUTER (ModelRouter)
      ↓
  CAPABILITY REQUIREMENTS (AgentCapabilityProfile)
      ↓
  PROVIDER HEALTH (ProviderHealthTracker)
      ↓
  MODEL SELECTION (Score & Filter)
      ↓
  AGENTSOURCE OR OTHER EXISTING PROVIDER (Groq, DeepSeek, Gemini, NVIDIA, etc.)
      ↓
  MODEL EXECUTION & AUTOMATIC COMPATIBLE FALLBACK
      ↓
  NORMALIZED RESULT

Guarantees:
  • ZERO hardcoded API keys. All keys loaded via environment / .env.
  • No per-agent secret system. All agents route through the central router.
  • Task-aware selection: Coding → DeepSeek/Groq; B2B Research → AgentSource;
    Reasoning → Gemini/Groq; Fast OS Tools → Groq/Local; Vision → Gemini/NVIDIA.
  • Fallback preservation: Preserves original task context across provider hops.
  • Standardized error classification: AUTH_FAILURE, RATE_LIMIT, TIMEOUT, etc.
"""

from __future__ import annotations

import os
from modules.intelligence import text_endpoints
import re
import time
import json
import logging
import threading
from pathlib import Path
from enum import Enum
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

logger = logging.getLogger("nova.model_router")


# ─────────────────────────────────────────────────────────────────────
# 1. Enums: Health States & Error Classifications
# ─────────────────────────────────────────────────────────────────────

class ProviderHealthState(str, Enum):
    HEALTHY     = "HEALTHY"
    DEGRADED    = "DEGRADED"
    FAILED      = "FAILED"
    UNAVAILABLE = "UNAVAILABLE"


class RouterErrorCode(str, Enum):
    NONE                       = "NONE"
    AUTH_FAILURE               = "AUTH_FAILURE"
    INVALID_KEY                = "INVALID_KEY"
    RATE_LIMIT                 = "RATE_LIMIT"
    MODEL_UNAVAILABLE          = "MODEL_UNAVAILABLE"
    TIMEOUT                    = "TIMEOUT"
    NETWORK_FAILURE            = "NETWORK_FAILURE"
    BAD_REQUEST                = "BAD_REQUEST"
    BAD_RESPONSE               = "BAD_RESPONSE"
    CONTEXT_LIMIT              = "CONTEXT_LIMIT"
    TOOL_CALL_UNSUPPORTED      = "TOOL_CALL_UNSUPPORTED"
    STRUCTURED_OUTPUT_FAILURE  = "STRUCTURED_OUTPUT_FAILURE"
    PROVIDER_FAILURE           = "PROVIDER_FAILURE"
    NO_COMPATIBLE_MODEL        = "NO_COMPATIBLE_MODEL"
    UNKNOWN                    = "UNKNOWN"


# ─────────────────────────────────────────────────────────────────────
# 2. Model Metadata & Registry
# ─────────────────────────────────────────────────────────────────────

@dataclass
class ModelDescriptor:
    provider: str
    model_id: str
    display_name: str
    availability: bool = True
    context_window: int = 8192
    supports_tools: bool = False
    supports_structured_output: bool = True
    supports_vision: bool = False
    supports_streaming: bool = True
    reasoning_strength: float = 0.7   # 0.0 to 1.0
    coding_strength: float = 0.5      # 0.0 to 1.0
    research_strength: float = 0.5    # 0.0 to 1.0
    latency_class: str = "fast"       # "ultra-fast", "fast", "standard"
    cost_class: str = "free"          # "free", "low", "medium", "credits"
    health: ProviderHealthState = ProviderHealthState.HEALTHY
    consecutive_failures: int = 0
    last_success: float = 0.0
    last_failure: float = 0.0
    failure_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model_id": self.model_id,
            "display_name": self.display_name,
            "availability": self.availability,
            "context_window": self.context_window,
            "supports_tools": self.supports_tools,
            "supports_structured_output": self.supports_structured_output,
            "supports_vision": self.supports_vision,
            "supports_streaming": self.supports_streaming,
            "reasoning_strength": self.reasoning_strength,
            "coding_strength": self.coding_strength,
            "research_strength": self.research_strength,
            "latency_class": self.latency_class,
            "cost_class": self.cost_class,
            "health": self.health.value,
        }


@dataclass
class NormalizedModelResponse:
    content: str
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    structured_data: Optional[Dict[str, Any]] = None
    finish_reason: str = "stop"
    usage: Dict[str, int] = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    model: str = ""
    provider: str = ""
    error: Optional[str] = None
    error_code: Optional[str] = None
    latency_ms: int = 0
    fallback_history: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "tool_calls": self.tool_calls,
            "structured_data": self.structured_data,
            "finish_reason": self.finish_reason,
            "usage": self.usage,
            "model": self.model,
            "provider": self.provider,
            "error": self.error,
            "error_code": self.error_code,
            "latency_ms": self.latency_ms,
            "fallback_history": self.fallback_history,
        }


# ─────────────────────────────────────────────────────────────────────
# 3. Agent Capability Requirements Profile
# ─────────────────────────────────────────────────────────────────────

@dataclass
class AgentCapabilityProfile:
    agent_id: str
    min_reasoning: float = 0.5
    min_coding: float = 0.0
    min_research: float = 0.0
    require_tools: bool = False
    require_structured_output: bool = False
    require_vision: bool = False
    min_context: int = 4096
    latency_sensitive: bool = False
    preferred_providers: List[str] = field(default_factory=list)


# Authoritative Agent Profiles for all 16 Specialist Agents in Nova
AGENT_CAPABILITY_PROFILES: Dict[str, AgentCapabilityProfile] = {
    # 1. Nova Master Orchestrator
    "nova_master": AgentCapabilityProfile(
        agent_id="nova_master",
        min_reasoning=0.85,
        min_context=16384,
        require_structured_output=True,
        preferred_providers=["groq", "gemini", "deepseek", "agentsource"],
    ),
    # 2. Developer / Code Agent
    "developer_agent": AgentCapabilityProfile(
        agent_id="developer_agent",
        min_reasoning=0.85,
        min_coding=0.90,
        require_tools=True,
        require_structured_output=True,
        min_context=16384,
        preferred_providers=["deepseek", "groq", "openai"],
    ),
    # 3. Research & Knowledge Agent (AgentSource is premier choice)
    "research_agent": AgentCapabilityProfile(
        agent_id="research_agent",
        min_reasoning=0.80,
        min_research=0.90,
        require_tools=True,
        require_structured_output=True,
        min_context=16384,
        preferred_providers=["agentsource", "groq", "gemini"],
    ),
    # 4. OS System Agent
    "os_system_agent": AgentCapabilityProfile(
        agent_id="os_system_agent",
        min_reasoning=0.65,
        require_tools=True,
        latency_sensitive=True,
        preferred_providers=["groq", "local", "deepseek"],
    ),
    "os_agent": AgentCapabilityProfile(
        agent_id="os_agent",
        min_reasoning=0.65,
        require_tools=True,
        latency_sensitive=True,
        preferred_providers=["groq", "local", "deepseek"],
    ),
    # 5. Task Verification Agent
    "task_verification_agent": AgentCapabilityProfile(
        agent_id="task_verification_agent",
        min_reasoning=0.90,
        require_structured_output=True,
        preferred_providers=["groq", "deepseek", "gemini"],
    ),
    # 6. Prompt Creator Agent
    "prompt_creator_agent": AgentCapabilityProfile(
        agent_id="prompt_creator_agent",
        min_reasoning=0.85,
        min_context=16384,
        require_structured_output=True,
        preferred_providers=["groq", "gemini", "deepseek"],
    ),
    # 7. Database Agent
    "database_agent": AgentCapabilityProfile(
        agent_id="database_agent",
        min_reasoning=0.80,
        min_coding=0.80,
        require_tools=True,
        preferred_providers=["deepseek", "groq"],
    ),
    # 8. Finance Agent (AgentSource premier choice for business data)
    "finance_agent": AgentCapabilityProfile(
        agent_id="finance_agent",
        min_reasoning=0.85,
        min_research=0.85,
        require_structured_output=True,
        preferred_providers=["agentsource", "groq", "gemini"],
    ),
    # 9. Web Browsing Agent
    "web_browsing_agent": AgentCapabilityProfile(
        agent_id="web_browsing_agent",
        min_reasoning=0.70,
        min_research=0.80,
        require_tools=True,
        preferred_providers=["agentsource", "groq"],
    ),
    # 10. File & Document Agent
    "file_document_agent": AgentCapabilityProfile(
        agent_id="file_document_agent",
        min_reasoning=0.75,
        require_tools=True,
        require_structured_output=True,
        preferred_providers=["groq", "deepseek"],
    ),
    # 11. Data & Excel Analysis Agent
    "data_excel_agent": AgentCapabilityProfile(
        agent_id="data_excel_agent",
        min_reasoning=0.85,
        min_coding=0.80,
        require_tools=True,
        preferred_providers=["deepseek", "groq"],
    ),
    "data_analysis_agent": AgentCapabilityProfile(
        agent_id="data_analysis_agent",
        min_reasoning=0.85,
        min_coding=0.80,
        require_tools=True,
        preferred_providers=["deepseek", "groq"],
    ),
    # 12. Testing & QA Agent
    "testing_qa_agent": AgentCapabilityProfile(
        agent_id="testing_qa_agent",
        min_reasoning=0.85,
        min_coding=0.85,
        require_tools=True,
        preferred_providers=["deepseek", "groq"],
    ),
    # 13. DevOps & Deployment Agent
    "devops_deployment_agent": AgentCapabilityProfile(
        agent_id="devops_deployment_agent",
        min_reasoning=0.80,
        min_coding=0.80,
        require_tools=True,
        preferred_providers=["deepseek", "groq"],
    ),
    "devops_agent": AgentCapabilityProfile(
        agent_id="devops_agent",
        min_reasoning=0.80,
        min_coding=0.80,
        require_tools=True,
        preferred_providers=["deepseek", "groq"],
    ),
    # 14. Communications Agent
    "communications_agent": AgentCapabilityProfile(
        agent_id="communications_agent",
        min_reasoning=0.70,
        require_tools=True,
        preferred_providers=["groq", "agentsource"],
    ),
    # 15. Security Agent
    "security_agent": AgentCapabilityProfile(
        agent_id="security_agent",
        min_reasoning=0.90,
        require_structured_output=True,
        preferred_providers=["deepseek", "groq"],
    ),
    # 16. Image Creation Agent
    "image_agent": AgentCapabilityProfile(
        agent_id="image_agent",
        require_vision=True,
        preferred_providers=["gemini", "openai", "local"],
    ),
    "image_creation_agent": AgentCapabilityProfile(
        agent_id="image_creation_agent",
        require_vision=True,
        preferred_providers=["gemini", "openai", "local"],
    ),
    # 17. Video Media Agent
    "video_media_agent": AgentCapabilityProfile(
        agent_id="video_media_agent",
        require_vision=True,
        preferred_providers=["gemini", "openai", "local"],
    ),
}


# ─────────────────────────────────────────────────────────────────────
# 4. Central Model Router Implementation
# ─────────────────────────────────────────────────────────────────────

class CentralModelRouter:
    """
    Centralized Model & Provider Router for Nova.
    Routes all specialist agents to their highest-scoring, healthy model provider.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._models: Dict[str, ModelDescriptor] = {}
        self._init_models()

    def _init_models(self):
        """Initializes all models across all available providers in Nova."""
        # ── Groq Models ──
        self._models["groq/qwen3.8-27b"] = ModelDescriptor(
            provider="groq", model_id="qwen/qwen3.8-27b", display_name="Groq Qwen 3.8 27B",
            context_window=32768, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.85, coding_strength=0.80, research_strength=0.80,
            latency_class="ultra-fast", cost_class="free",
        )
        self._models["groq/compound-mini"] = ModelDescriptor(
            provider="groq", model_id="groq/compound-mini", display_name="Groq Compound Mini",
            context_window=16384, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.75, coding_strength=0.70, research_strength=0.70,
            latency_class="ultra-fast", cost_class="free",
        )

        # ── DeepSeek Models ──
        self._models["deepseek/deepseek-chat"] = ModelDescriptor(
            provider="deepseek", model_id="deepseek-chat", display_name="DeepSeek V3 Chat",
            context_window=65536, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.92, coding_strength=0.95, research_strength=0.85,
            latency_class="fast", cost_class="low",
        )
        self._models["deepseek/deepseek-coder"] = ModelDescriptor(
            provider="deepseek", model_id="deepseek-coder", display_name="DeepSeek Coder",
            context_window=65536, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.90, coding_strength=0.98, research_strength=0.75,
            latency_class="fast", cost_class="low",
        )

        # ── AgentSource / Explorium Models & Capabilities ──
        self._models["agentsource/explorium-b2b-research"] = ModelDescriptor(
            provider="agentsource", model_id="agentsource/explorium-b2b-research",
            display_name="Explorium AgentSource B2B Intelligence",
            context_window=32768, supports_tools=True, supports_structured_output=True,
            supports_vision=False, supports_streaming=True,
            reasoning_strength=0.88, coding_strength=0.40, research_strength=0.98,
            latency_class="fast", cost_class="credits",
        )
        self._models["agentsource/web-search"] = ModelDescriptor(
            provider="agentsource", model_id="agentsource/web-search",
            display_name="Explorium AgentSource Web Search Engine",
            context_window=16384, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.80, coding_strength=0.30, research_strength=0.95,
            latency_class="fast", cost_class="credits",
        )

        # ── Gemini Models ──
        for provider, label in (("gemini", "Gemini Flash"), ("openrouter", "OpenRouter"),
                                ("cloudflare", "Cloudflare Workers AI")):
            model = text_endpoints.model_name(provider)
            self._models[provider + "/" + model] = ModelDescriptor(
                provider=provider, model_id=model, display_name=label,
                context_window=8192 if provider == "cloudflare" else 32768,
                supports_tools=False, supports_structured_output=True, supports_vision=(provider == "gemini"),
                reasoning_strength=0.80, coding_strength=0.85 if provider == "gemini" else 0.75,
                research_strength=0.85, latency_class="standard", cost_class="low")

        # ── NVIDIA NIM Models ──
        self._models["nvidia/qwen4-35b-a3b"] = ModelDescriptor(
            provider="nvidia", model_id="qwen/qwen4-35b-a3b", display_name="NVIDIA Qwen4 35B A3B",
            context_window=32768, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.88, coding_strength=0.86, research_strength=0.84,
            latency_class="fast", cost_class="low",
        )
        self._models["nvidia/nemotron-3.5-super-vl"] = ModelDescriptor(
            provider="nvidia", model_id="nvidia/nemotron-3.5-super-vl-120b-a12b", display_name="NVIDIA Nemotron 3.5 Super VL",
            context_window=32768, supports_tools=True, supports_structured_output=True,
            supports_vision=True, reasoning_strength=0.88, coding_strength=0.80, research_strength=0.82,
            latency_class="standard", cost_class="low",
        )

        self._models["local/synthetic-pattern-engine"] = ModelDescriptor(
            provider="local", model_id="synthetic-pattern-engine", display_name="Nova Local Engine",
            context_window=4096, supports_tools=True, supports_structured_output=True,
            supports_vision=True, reasoning_strength=0.50, coding_strength=0.50, research_strength=0.50,
            latency_class="ultra-fast", cost_class="free",
        )
        # ── Hosted Cloud Gateway (fallback when client has no local keys) ──
        self._models["cloud/nova-gateway"] = ModelDescriptor(
            provider="cloud_gateway", model_id="nova-cloud-gateway", display_name="Nova Cloud AI Gateway",
            context_window=32768, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.72, coding_strength=0.72, research_strength=0.72,
            latency_class="fast", cost_class="free",
        )

        self._models["groq/gpt-oss-120b"] = ModelDescriptor(
            provider="groq", model_id="openai/gpt-oss-120b", display_name="Groq GPT OSS 120B",
            context_window=128000, supports_tools=True, supports_structured_output=True,
            reasoning_strength=0.90, coding_strength=0.95, research_strength=0.88,
            latency_class="fast", cost_class="low",
        )
        self._models["openai/gpt-4.1-mini"] = ModelDescriptor(
            provider="openai", model_id=os.environ.get("OPENAI_MODEL", "gpt-4.1-mini"),
            display_name="OpenAI configured model", context_window=128000,
            supports_tools=True, supports_structured_output=True, supports_vision=True,
            reasoning_strength=0.88, coding_strength=0.90, research_strength=0.85,
            latency_class="fast", cost_class="low",
        )
        # Sync availability with environment API keys
        self.sync_provider_availability()

    def sync_provider_availability(self):
        """Checks environment variables and sets initial availability."""
        managed = os.environ.get("NOVA_MANAGED_AI") == "1"
        # Auto-load backend/.env only for explicit local unmanaged dev runs
        try:
            env_path = Path(__file__).resolve().parents[2] / ".env"
            if (
                not managed
                and not os.environ.get("NOVA_USER_DATA")
                and not os.environ.get("NOVA_SESSION_TOKEN")
                and not os.environ.get("PYTEST_CURRENT_TEST")
                and env_path.exists()
            ):
                if load_dotenv:
                    load_dotenv(env_path)
                else:
                    with open(env_path, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if line and not line.startswith("#") and "=" in line:
                                k, v = line.split("=", 1)
                                if k.strip() not in os.environ:
                                    os.environ[k.strip()] = v.strip().strip("'\"")
        except Exception as exc:
            logger.debug("[MODEL_ROUTER] Env loading note: %s", exc)

        has_groq = False if managed else bool(os.environ.get("GROQ_API_KEY"))
        has_deepseek = False if managed else bool(os.environ.get("DEEPSEEK_API_KEY"))
        has_agentsource = False if managed else bool(os.environ.get("AGENTSOURCE_API_KEY"))
        has_gemini = False if managed else bool(os.environ.get("GEMINI_API_KEY"))
        has_nvidia = False if managed else bool(os.environ.get("NVIDIA_API_KEY"))
        has_openai = False if managed else (bool(os.environ.get("OPENAI_API_KEY")) and not os.environ.get("OPENAI_API_KEY", "").startswith("sk-or-"))
        try:
            from modules.intelligence.brain import is_cloud_gateway_configured
            has_cloud_gateway = is_cloud_gateway_configured()
        except Exception:
            has_cloud_gateway = False

        with self._lock:
            for key, desc in self._models.items():
                if desc.provider == "groq":
                    desc.availability = has_groq
                elif desc.provider == "deepseek":
                    desc.availability = has_deepseek
                elif desc.provider == "agentsource":
                    desc.availability = has_agentsource
                elif desc.provider in ("openrouter", "cloudflare"):
                    desc.availability = False if managed else bool(text_endpoints.credentials(desc.provider)[1])
                elif desc.provider == "gemini":
                    desc.availability = has_gemini
                elif desc.provider == "nvidia":
                    desc.availability = has_nvidia
                elif desc.provider == "openai":
                    desc.availability = has_openai
                elif desc.provider == "cloud_gateway":
                    desc.availability = has_cloud_gateway
                elif desc.provider == "local":
                    desc.availability = True

    def get_agent_profile(self, agent_id: str) -> AgentCapabilityProfile:
        return AGENT_CAPABILITY_PROFILES.get(
            agent_id,
            AgentCapabilityProfile(agent_id=agent_id, min_reasoning=0.6, require_tools=False)
        )

    def select_route(
        self,
        agent_id: str,
        task_type: str = "general",
        required_tools: bool = False,
        requires_vision: bool = False,
        min_context: int = 4096,
        excluded_models: Optional[Set[str]] = None,
    ) -> Tuple[Optional[ModelDescriptor], List[ModelDescriptor], RouterErrorCode]:
        """
        Dynamically selects the highest-scoring compatible healthy model for an agent task.
        Returns: (chosen_model, fallback_candidates, error_code)
        """
        self.sync_provider_availability()
        profile = self.get_agent_profile(agent_id)
        excluded = excluded_models or set()

        with self._lock:
            candidates: List[Tuple[float, ModelDescriptor]] = []

            for mid, m in self._models.items():
                if mid in excluded:
                    continue

                # 1. Hard filters
                if (agent_id == "developer_agent" or task_type in ("coding", "fix", "generate", "code", "dev", "research_synthesis")) and m.provider in ("agentsource", "local"):
                    continue  # Research tools and the unimplemented local adapter cannot generate code.
                cooldown_s = 10 if m.provider == "cloud_gateway" else 60
                if m.health == ProviderHealthState.FAILED and time.time() - m.last_failure >= cooldown_s:
                    m.health = ProviderHealthState.DEGRADED
                if not m.availability or m.health in (ProviderHealthState.FAILED, ProviderHealthState.UNAVAILABLE):
                    continue
                if (required_tools or (profile.require_tools and task_type not in ("coding", "fix", "generate", "research_synthesis"))) and not m.supports_tools:
                    continue
                if (requires_vision or profile.require_vision) and not m.supports_vision:
                    continue
                if m.context_window < min_context:
                    continue

                # 2. Dynamic scoring
                score = 0.0

                # Provider preference bonus
                if m.provider in profile.preferred_providers:
                    rank_idx = profile.preferred_providers.index(m.provider)
                    score += max(0.0, 30.0 - (rank_idx * 5.0))

                # Task-type bonuses
                if task_type in ("coding", "fix", "code", "dev"):
                    score += m.coding_strength * 40.0
                elif task_type in ("research", "b2b", "search", "investigate", "finance"):
                    score += m.research_strength * 45.0
                elif task_type in ("verification", "qa", "security", "planning"):
                    score += m.reasoning_strength * 35.0
                else:
                    score += m.reasoning_strength * 25.0

                # Health penalty
                if m.health == ProviderHealthState.DEGRADED:
                    score -= 15.0

                # Latency bonus
                if profile.latency_sensitive and m.latency_class == "ultra-fast":
                    score += 15.0

                # Cost preference bonus
                if m.cost_class == "free":
                    score += 5.0

                candidates.append((score, m))

            if not candidates:
                gw = self._models.get("cloud/nova-gateway")
                if gw and gw.availability and gw.health == ProviderHealthState.FAILED and "AUTH" not in gw.failure_reason.upper():
                    gw.health = ProviderHealthState.DEGRADED
                    candidates.append((1.0, gw))
            if not candidates:
                logger.warning("[MODEL_ROUTER] No compatible model found for agent=%s (task=%s)", agent_id, task_type)
                return None, [], RouterErrorCode.NO_COMPATIBLE_MODEL

            # Sort descending by score
            candidates.sort(key=lambda x: x[0], reverse=True)
            chosen = candidates[0][1]
            fallbacks = [c[1] for c in candidates[1:]]

            logger.info(
                "[MODEL_ROUTER] Agent '%s' routed to %s/%s (Score=%.1f, Fallbacks=%d)",
                agent_id, chosen.provider, chosen.model_id, candidates[0][0], len(fallbacks)
            )
            return chosen, fallbacks, RouterErrorCode.NONE

    def record_outcome(self, model_id: str, success: bool, latency_ms: int = 0, error: str = ""):
        """Records provider execution outcome and updates health state."""
        with self._lock:
            desc = self._models.get(model_id)
            if not desc:
                for k, m in self._models.items():
                    if k == model_id or m.model_id == model_id or f"{m.provider}/{m.model_id}" == model_id:
                        desc = m
                        break
            if not desc:
                return

            now = time.time()
            if success:
                desc.health = ProviderHealthState.HEALTHY
                desc.consecutive_failures = 0
                desc.last_success = now
                desc.failure_reason = ""
            else:
                desc.consecutive_failures += 1
                desc.last_failure = now
                desc.failure_reason = error[:120]
                if any(code in error for code in ("HTTP 401", "HTTP 402", "HTTP 403")):
                    for model in self._models.values():
                        if model.provider == desc.provider:
                            model.health = ProviderHealthState.UNAVAILABLE
                            model.failure_reason = error[:120]
                elif any(code in error for code in ("HTTP 404", "HTTP 410", "adapter not implemented")):
                    desc.health = ProviderHealthState.UNAVAILABLE
                elif desc.consecutive_failures >= 3:
                    desc.health = ProviderHealthState.FAILED
                    logger.warning("[MODEL_ROUTER] Model %s marked FAILED (%d consecutive failures)", model_id, desc.consecutive_failures)
                else:
                    desc.health = ProviderHealthState.DEGRADED
                    logger.warning("[MODEL_ROUTER] Model %s marked DEGRADED (%s)", model_id, error[:60])

    def get_health_report(self) -> Dict[str, Any]:
        """Provides an audit report of all provider and model health states."""
        with self._lock:
            return {
                mid: {
                    "provider": m.provider,
                    "display_name": m.display_name,
                    "health": m.health.value,
                    "available": m.availability,
                    "consecutive_failures": m.consecutive_failures,
                    "last_success": m.last_success,
                    "last_failure": m.last_failure,
                    "failure_reason": m.failure_reason,
                }
                for mid, m in self._models.items()
            }

    @staticmethod
    def _classify_http_status(status_code: int) -> str:
        if status_code in (401, 403):
            return RouterErrorCode.AUTH_FAILURE.value
        if status_code in (402, 429):
            return RouterErrorCode.RATE_LIMIT.value
        if status_code in (400, 413, 422):
            return RouterErrorCode.CONTEXT_LIMIT.value if status_code == 413 else RouterErrorCode.BAD_REQUEST.value
        return RouterErrorCode.PROVIDER_FAILURE.value

    def _invoke_provider(
        self,
        desc: ModelDescriptor,
        messages: List[Dict[str, str]],
        system_prompt: str = "",
        timeout: int = 30,
        max_tokens: int = 4096,
        task_type: str = "general",
    ) -> NormalizedModelResponse:
        """Invokes the selected provider and model, returning a NormalizedModelResponse."""
        if desc.provider == "agentsource":
            from modules.agentsource_adapter import get_agentsource_adapter
            adapter = get_agentsource_adapter()
            resp = adapter.chat_complete(
                messages=messages,
                system_prompt=system_prompt,
                model=desc.model_id,
            )
            return NormalizedModelResponse(
                content=resp.content,
                tool_calls=resp.tool_calls,
                structured_data=resp.structured_data,
                finish_reason=resp.finish_reason,
                usage=resp.usage,
                model=desc.model_id,
                provider="agentsource",
                error=resp.error,
                error_code=resp.error_code.value if resp.error_code else None,
                latency_ms=resp.latency_ms,
            )

        elif desc.provider == "groq":
            import requests
            api_key = os.environ.get("GROQ_API_KEY", "")
            if not api_key:
                return NormalizedModelResponse(
                    content="",
                    model=desc.model_id,
                    provider="groq",
                    error="GROQ_API_KEY not configured",
                    error_code=RouterErrorCode.INVALID_KEY.value,
                )
            full_msgs = []
            if system_prompt:
                full_msgs.append({"role": "system", "content": system_prompt})
            full_msgs.extend(messages)
            t0 = time.time()
            res = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                json={
                    "model": desc.model_id,
                    "messages": full_msgs,
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                    "stream": False,
                },
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                timeout=timeout,
            )
            if res.status_code == 429:
                # Preserve the request and honor one bounded provider cooldown
                # instead of immediately sending it through every broken fallback.
                try:
                    retry_after = float(res.headers.get('retry-after', '60'))
                except (TypeError, ValueError):
                    retry_after = 60.0
                if 0 <= retry_after <= 60 and 'Request too large' not in res.text:
                    logger.info('[MODEL_ROUTER] Groq cooldown %.1fs before one retry', retry_after)
                    time.sleep(retry_after)
                    res = requests.post(
                        'https://api.groq.com/openai/v1/chat/completions',
                        json={'model': desc.model_id, 'messages': full_msgs, 'temperature': 0.2,
                              'max_tokens': max_tokens, 'stream': False},
                        headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
                        timeout=timeout,
                    )
            latency = round((time.time() - t0) * 1000)
            if res.status_code == 200:
                data = res.json()
                raw_content = data["choices"][0]["message"]["content"] or ""
                content = re.sub(r"<think>[\s\S]*?</think>", "", raw_content, flags=re.I).strip() or raw_content
                return NormalizedModelResponse(
                    content=content,
                    model=desc.model_id,
                    provider="groq",
                    latency_ms=latency,
                )
            else:
                err_text = res.text[:200]
                return NormalizedModelResponse(
                    content="",
                    model=desc.model_id,
                    provider="groq",
                    error=f"Groq error HTTP {res.status_code}: {err_text}",
                    error_code=self._classify_http_status(res.status_code),
                    latency_ms=latency,
                )

        elif desc.provider == "deepseek":
            import requests
            api_key = os.environ.get("DEEPSEEK_API_KEY", "")
            if not api_key:
                return NormalizedModelResponse(
                    content="",
                    model=desc.model_id,
                    provider="deepseek",
                    error="DEEPSEEK_API_KEY not configured",
                    error_code=RouterErrorCode.INVALID_KEY.value,
                )
            full_msgs = []
            if system_prompt:
                full_msgs.append({"role": "system", "content": system_prompt})
            full_msgs.extend(messages)
            t0 = time.time()
            res = requests.post(
                "https://api.deepseek.com/v1/chat/completions",
                json={
                    "model": desc.model_id,
                    "messages": full_msgs,
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                    "stream": False,
                },
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                timeout=timeout,
            )
            latency = round((time.time() - t0) * 1000)
            if res.status_code == 200:
                data = res.json()
                raw_content = data["choices"][0]["message"]["content"] or ""
                content = re.sub(r"<think>[\s\S]*?</think>", "", raw_content, flags=re.I).strip() or raw_content
                return NormalizedModelResponse(
                    content=content,
                    model=desc.model_id,
                    provider="deepseek",
                    latency_ms=latency,
                )
            else:
                err_text = res.text[:200]
                return NormalizedModelResponse(
                    content="",
                    model=desc.model_id,
                    provider="deepseek",
                    error=f"DeepSeek error HTTP {res.status_code}: {err_text}",
                    error_code=self._classify_http_status(res.status_code),
                    latency_ms=latency,
                )

        elif desc.provider == "nvidia":
            import requests
            api_key = os.environ.get("NVIDIA_API_KEY", "")
            if not api_key:
                return NormalizedModelResponse(
                    content="",
                    model=desc.model_id,
                    provider="nvidia",
                    error="NVIDIA_API_KEY not configured",
                    error_code=RouterErrorCode.INVALID_KEY.value,
                )
            full_msgs = []
            if system_prompt:
                full_msgs.append({"role": "system", "content": system_prompt})
            full_msgs.extend(messages)
            t0 = time.time()
            res = requests.post(
                "https://integrate.api.nvidia.com/v1/chat/completions",
                json={
                    "model": desc.model_id,
                    "messages": full_msgs,
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                    "stream": False,
                },
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                timeout=timeout,
            )
            latency = round((time.time() - t0) * 1000)
            if res.status_code == 200:
                data = res.json()
                raw_content = data["choices"][0]["message"]["content"] or ""
                content = re.sub(r"<think>[\s\S]*?</think>", "", raw_content, flags=re.I).strip() or raw_content
                return NormalizedModelResponse(
                    content=content,
                    model=desc.model_id,
                    provider="nvidia",
                    latency_ms=latency,
                )
            else:
                err_text = res.text[:200]
                return NormalizedModelResponse(
                    content="",
                    model=desc.model_id,
                    provider="nvidia",
                    error=f"NVIDIA error HTTP {res.status_code}: {err_text}",
                    error_code=self._classify_http_status(res.status_code),
                    latency_ms=latency,
                )

        elif desc.provider == "openai":
            import requests
            api_key = os.environ.get("OPENAI_API_KEY", "").strip()
            if not api_key or api_key.startswith("sk-or-"):
                return NormalizedModelResponse(
                    content="",
                    model=desc.model_id,
                    provider=desc.provider,
                    error="OPENAI_API_KEY not configured",
                    error_code=RouterErrorCode.INVALID_KEY.value,
                )
            started = time.time()
            full_msgs = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + messages
            res = requests.post("https://api.openai.com/v1/chat/completions",
                json={"model": desc.model_id, "messages": full_msgs,
                      "max_tokens": max_tokens, "temperature": 0.2},
                headers={"Authorization": "Bearer " + api_key},
                timeout=timeout)
            if res.status_code != 200:
                return NormalizedModelResponse(content="", provider=desc.provider, model=desc.model_id,
                    error=f"OpenAI error HTTP {res.status_code}", error_code=self._classify_http_status(res.status_code))
            content = str(res.json()["choices"][0]["message"]["content"] or "").strip()
            if not content:
                return NormalizedModelResponse(content="", provider=desc.provider, model=desc.model_id,
                    error="OpenAI returned empty content", error_code=RouterErrorCode.BAD_RESPONSE.value)
            return NormalizedModelResponse(content=content,
                provider=desc.provider, model=desc.model_id, latency_ms=round((time.time()-started)*1000))

        elif desc.provider in ("openrouter", "gemini", "cloudflare"):
            started = time.time()
            content = text_endpoints.complete(desc.provider, desc.model_id, messages, system_prompt, max_tokens, timeout)
            if not content or not str(content).strip():
                return NormalizedModelResponse(content="", provider=desc.provider, model=desc.model_id,
                    error=f"{desc.provider} returned empty content", error_code=RouterErrorCode.BAD_RESPONSE.value)
            return NormalizedModelResponse(content=content, provider=desc.provider,
                model=desc.model_id, latency_ms=round((time.time()-started)*1000))

        elif desc.provider == "cloud_gateway":
            from modules.intelligence.brain import call_cloud_gateway, get_last_cloud_gateway_error
            started = time.time()
            gw_task_type = "coding" if task_type in ("coding", "dev", "fix", "code", "generate") else "chat"
            gw_timeout = max(int(timeout or 30), 60) if gw_task_type == "coding" else int(timeout or 30)
            reply = call_cloud_gateway(
                messages=messages,
                system_prompt=system_prompt,
                task_type=gw_task_type,
                max_tokens=max_tokens,
                timeout=gw_timeout,
            )
            if reply and str(reply).strip():
                return NormalizedModelResponse(
                    content=reply,
                    model=desc.model_id,
                    provider="cloud_gateway",
                    latency_ms=round((time.time() - started) * 1000),
                )
            gw_err = get_last_cloud_gateway_error()
            return NormalizedModelResponse(
                content="",
                model=desc.model_id,
                provider="cloud_gateway",
                error=gw_err.get("error") or "Cloud AI Gateway unavailable or not configured on server",
                error_code=gw_err.get("error_code") or RouterErrorCode.PROVIDER_FAILURE.value,
                latency_ms=round((time.time() - started) * 1000),
            )

        elif desc.provider == "local":
            return NormalizedModelResponse(
                content="",
                model=desc.model_id,
                provider="local",
                error="Local model execution adapter not implemented",
                error_code=RouterErrorCode.PROVIDER_FAILURE.value,
                latency_ms=1,
            )

        else:
            return NormalizedModelResponse(
                content="",
                model=desc.model_id,
                provider=desc.provider,
                error=f"Provider {desc.provider} execution adapter not implemented",
                error_code=RouterErrorCode.PROVIDER_FAILURE.value,
            )

    def execute_agent_request(
        self,
        agent_id: str,
        messages: List[Dict[str, str]],
        system_prompt: str = "",
        task_type: str = "general",
        require_tools: bool = False,
        require_structured_output: bool = False,
        requires_vision: bool = False,
        min_context: int = 4096,
        timeout: int = 30,
        max_tokens: int = 4096,
        response_validator=None,
    ) -> NormalizedModelResponse:
        """
        Centrally executes an agent's request.
        1. Queries select_route to get the highest-scoring candidate and compatible fallbacks.
        2. Attempts candidate execution.
        3. On candidate failure: records health degradation and executes compatible fallback
           with full task context preservation.
        4. Returns NormalizedModelResponse with complete audit metadata.
        """
        chosen, fallbacks, err_code = self.select_route(
            agent_id=agent_id,
            task_type=task_type,
            required_tools=require_tools,
            requires_vision=requires_vision,
            min_context=min_context,
        )

        if not chosen:
            return NormalizedModelResponse(
                content="",
                error=f"No compatible healthy model found for agent '{agent_id}' (task={task_type})",
                error_code=err_code.value,
            )

        candidates = [chosen] + fallbacks
        fallback_history: List[str] = []

        for candidate in candidates:
            if candidate.health in (ProviderHealthState.FAILED, ProviderHealthState.UNAVAILABLE):
                continue
            cand_key = f"{candidate.provider}/{candidate.model_id}"
            try:
                logger.info(
                    "[MODEL_ROUTER] Dispatching agent '%s' -> %s (task=%s)",
                    agent_id, cand_key, task_type
                )
                resp = self._invoke_provider(candidate, messages, system_prompt, timeout, max_tokens=max_tokens,
                                             task_type="coding" if agent_id == "developer_agent" else task_type)
                if resp and not resp.error:
                    if not resp.content or not resp.content.strip():
                        raise ValueError("Provider returned empty content")
                    if require_structured_output:
                        raw = resp.content.strip()
                        if raw.startswith('```'):
                            raw = '\n'.join(raw.splitlines()[1:]).removesuffix('```').strip()
                        parsed = json.loads(raw)
                        if agent_id == 'developer_agent' and not isinstance(parsed, dict):
                            raise ValueError("Developer response must be a JSON object matching the requested schema")
                        if not isinstance(parsed, (dict, list)):
                            raise ValueError("Structured output must be a JSON object or array")
                        resp.content = raw
                    if response_validator is not None:
                        response_validator(resp.content)
                    self.record_outcome(cand_key, success=True, latency_ms=resp.latency_ms)
                    resp.fallback_history = fallback_history
                    return resp
                else:
                    err_msg = (resp.error if resp and resp.error else "Empty response")
                    self.record_outcome(cand_key, success=False, error=str(err_msg))
                    fallback_history.append(f"{cand_key} ({err_msg})")
                    logger.warning(
                        "[MODEL_ROUTER] %s failed (%s), attempting compatible fallback...",
                        cand_key, err_msg
                    )
            except Exception as exc:
                err_msg = str(exc)
                self.record_outcome(cand_key, success=False, error=err_msg)
                fallback_history.append(f"{cand_key} ({err_msg})")
                logger.warning(
                    "[MODEL_ROUTER] %s raised exception (%s), attempting compatible fallback...",
                    cand_key, err_msg
                )

        logger.error("[MODEL_ROUTER] All compatible model candidates exhausted for agent '%s'", agent_id)
        return NormalizedModelResponse(
            content="",
            error=f"All compatible models failed for agent '{agent_id}'",
            error_code=RouterErrorCode.PROVIDER_FAILURE.value,
            fallback_history=fallback_history,
        )


# ── Global Singleton ──────────────────────────────────────────────────
_model_router: Optional[CentralModelRouter] = None
_router_lock = threading.Lock()

def get_model_router() -> CentralModelRouter:
    global _model_router
    if _model_router is None:
        with _router_lock:
            if _model_router is None:
                _model_router = CentralModelRouter()
    return _model_router
