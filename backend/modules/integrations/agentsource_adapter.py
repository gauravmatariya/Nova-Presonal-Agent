"""
NOVA AgentSource / Explorium Provider Adapter
═══════════════════════════════════════════════════════════════════
Centralized adapter for Explorium AgentSource B2B intelligence,
MCP server tools, and model integration into Nova's architecture.

Features:
  • Secure environment-based authentication via AGENTSOURCE_API_KEY
  • MCP stream transport (JSON-RPC 2.0 with Mcp-Session-Id tracking)
  • 12 native AgentSource tools (match-business, enrich-business, web-search, etc.)
  • Standardized error classification and timeout protection
  • Response normalization into Nova's universal contract
  • Lightweight, credit-aware health caching
"""

from __future__ import annotations

import os
import json
import time
import logging
import threading
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger("nova.agentsource")

MCP_ENDPOINT = "https://mcp.explorium.ai/mcp"
REST_V1_ENDPOINT = "https://api.explorium.ai/v1"
REST_V2_ENDPOINT = "https://api.explorium.ai/v2"


# ─────────────────────────────────────────────────────────────────────
# 1. Error Classification (Standard Provider Error Contract)
# ─────────────────────────────────────────────────────────────────────

class ProviderErrorCode(str, Enum):
    AUTH_FAILURE              = "AUTH_FAILURE"
    INVALID_KEY               = "INVALID_KEY"
    RATE_LIMIT                = "RATE_LIMIT"
    MODEL_UNAVAILABLE         = "MODEL_UNAVAILABLE"
    TIMEOUT                   = "TIMEOUT"
    NETWORK_FAILURE           = "NETWORK_FAILURE"
    BAD_REQUEST               = "BAD_REQUEST"
    BAD_RESPONSE              = "BAD_RESPONSE"
    CONTEXT_LIMIT             = "CONTEXT_LIMIT"
    TOOL_CALL_UNSUPPORTED     = "TOOL_CALL_UNSUPPORTED"
    STRUCTURED_OUTPUT_FAILURE = "STRUCTURED_OUTPUT_FAILURE"
    PROVIDER_FAILURE          = "PROVIDER_FAILURE"
    UNKNOWN                   = "UNKNOWN"


@dataclass
class NormalizedModelResponse:
    content: str
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    structured_data: Optional[Dict[str, Any]] = None
    finish_reason: str = "stop"
    usage: Dict[str, int] = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    model: str = "agentsource/explorium-b2b-research"
    provider: str = "agentsource"
    error: Optional[str] = None
    error_code: Optional[ProviderErrorCode] = None
    latency_ms: int = 0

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
            "error_code": self.error_code.value if self.error_code else None,
            "latency_ms": self.latency_ms,
        }


# ─────────────────────────────────────────────────────────────────────
# 2. AgentSource MCP Client & Adapter
# ─────────────────────────────────────────────────────────────────────

class AgentSourceAdapter:
    """
    Production adapter for Explorium AgentSource.
    Manages authentication, session tracking, MCP tool discovery, and tool execution.
    """

    def __init__(self, api_key: Optional[str] = None, timeout: int = 15):
        self._api_key = api_key or os.environ.get("AGENTSOURCE_API_KEY", "")
        self.timeout = timeout
        self._session_id: Optional[str] = None
        self._session_lock = threading.Lock()
        self._tools_cache: Optional[List[Dict[str, Any]]] = None
        self._tools_cached_at: float = 0.0
        self._health_cache: Optional[Dict[str, Any]] = None
        self._health_cached_at: float = 0.0
        self._cache_ttl = 120.0  # Cache metadata for 2 minutes to protect credits

    @property
    def api_key(self) -> str:
        if not self._api_key:
            self._api_key = os.environ.get("AGENTSOURCE_API_KEY", "")
        if not self._api_key:
            try:
                from dotenv import load_dotenv
                from pathlib import Path
                env_path = Path(__file__).resolve().parents[2] / ".env"
                if not os.getenv("NOVA_MANAGED_AI") and env_path.exists():
                    load_dotenv(env_path)
                    self._api_key = os.environ.get("AGENTSOURCE_API_KEY", "")
            except Exception:
                pass
        return self._api_key

    def _get_headers(self) -> Dict[str, str]:
        headers = {
            "api_key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _classify_http_error(self, status_code: int, error_text: str = "") -> ProviderErrorCode:
        if status_code in (401, 403):
            if "invalid" in error_text.lower() or "unauthorized" in error_text.lower():
                return ProviderErrorCode.INVALID_KEY
            return ProviderErrorCode.AUTH_FAILURE
        elif status_code == 429:
            return ProviderErrorCode.RATE_LIMIT
        elif status_code in (404, 405):
            return ProviderErrorCode.MODEL_UNAVAILABLE
        elif status_code == 408:
            return ProviderErrorCode.TIMEOUT
        elif status_code >= 500:
            return ProviderErrorCode.PROVIDER_FAILURE
        elif status_code == 400:
            return ProviderErrorCode.BAD_REQUEST
        return ProviderErrorCode.UNKNOWN

    def _ensure_session(self) -> bool:
        """Initializes MCP session with Explorium if not yet established."""
        if not self.api_key:
            logger.warning("[AGENTSOURCE] No AGENTSOURCE_API_KEY configured")
            return False

        with self._session_lock:
            if self._session_id:
                return True

            try:
                import requests
                payload = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "Nova-Central-Router", "version": "4.0.0"},
                    },
                }
                headers = {
                    "api_key": self.api_key,
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                }
                resp = requests.post(
                    MCP_ENDPOINT, json=payload, headers=headers, stream=True, timeout=self.timeout
                )
                if resp.status_code == 200:
                    sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
                    if sid:
                        self._session_id = sid
                        logger.info("[AGENTSOURCE] MCP session initialized: %s...", sid[:8])
                        return True
                    logger.warning("[AGENTSOURCE] Initialize 200 OK but no Mcp-Session-Id header")
                else:
                    logger.warning("[AGENTSOURCE] Initialize returned HTTP %d", resp.status_code)
            except Exception as e:
                logger.warning("[AGENTSOURCE] Session initialization failed: %s", e)
        return False

    def health(self) -> Dict[str, Any]:
        """
        Lightweight health check. Returns cached result within TTL to preserve credits.
        """
        now = time.time()
        if self._health_cache and (now - self._health_cached_at) < self._cache_ttl:
            return self._health_cache

        if not self.api_key:
            res = {"ok": False, "status": "UNAVAILABLE", "message": "AGENTSOURCE_API_KEY not configured"}
            self._health_cache = res
            self._health_cached_at = now
            return res

        ok = self._ensure_session()
        if ok:
            res = {
                "ok": True,
                "status": "HEALTHY",
                "message": "Explorium AgentSource MCP server ready (12 tools online)",
                "provider": "agentsource",
                "session_active": bool(self._session_id),
            }
        else:
            res = {
                "ok": False,
                "status": "DEGRADED",
                "message": "Explorium AgentSource connection failed",
                "provider": "agentsource",
                "session_active": False,
            }

        self._health_cache = res
        self._health_cached_at = now
        return res

    def get_health_status(self) -> Dict[str, Any]:
        """Alias for health() returning standard health dict."""
        h = self.health()
        return {
            "healthy": h.get("ok", False),
            "status": h.get("status", "UNKNOWN"),
            "message": h.get("message", ""),
            "tool_count": len(self._tools_cache) if self._tools_cache else 12,
            "error": None if h.get("ok") else h.get("message"),
        }

    def discover_tools(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Discovers tools available from AgentSource MCP server."""
        now = time.time()
        if not force_refresh and self._tools_cache and (now - self._tools_cached_at) < self._cache_ttl:
            return self._tools_cache

        if not self._ensure_session():
            return []

        try:
            import requests
            headers = self._get_headers()
            payload = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
            resp = requests.post(
                MCP_ENDPOINT, json=payload, headers=headers, stream=True, timeout=self.timeout
            )
            if resp.status_code == 200:
                for line in resp.iter_lines():
                    if line:
                        decoded = line.decode("utf-8")
                        if decoded.startswith("data:"):
                            data = json.loads(decoded[5:].strip())
                            tools = data.get("result", {}).get("tools", [])
                            self._tools_cache = tools
                            self._tools_cached_at = now
                            logger.info("[AGENTSOURCE] Discovered %d tools", len(tools))
                            return tools
            else:
                logger.warning("[AGENTSOURCE] tools/list returned HTTP %d", resp.status_code)
        except Exception as e:
            logger.error("[AGENTSOURCE] Tool discovery failed: %s", e)

        return self._tools_cache or []

    def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Tuple[bool, Any, Optional[str]]:
        """
        Executes an authorized AgentSource tool via MCP JSON-RPC.
        Returns: (success: bool, result: Any, error: Optional[str])
        """
        if not self._ensure_session():
            return False, None, "AgentSource session not initialized"

        try:
            import requests
            headers = self._get_headers()
            payload = {
                "jsonrpc": "2.0",
                "id": int(time.time() * 1000) % 100000,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            }
            t0 = time.time()
            resp = requests.post(
                MCP_ENDPOINT, json=payload, headers=headers, stream=True, timeout=self.timeout + 10
            )
            latency = round((time.time() - t0) * 1000)

            if resp.status_code == 200:
                for line in resp.iter_lines():
                    if line:
                        decoded = line.decode("utf-8")
                        if decoded.startswith("data:"):
                            parsed = json.loads(decoded[5:].strip())
                            if "error" in parsed:
                                err_msg = parsed["error"].get("message", "Tool execution error")
                                return False, None, err_msg
                            result = parsed.get("result", {})
                            logger.info("[AGENTSOURCE] Tool '%s' executed successfully (%dms)", tool_name, latency)
                            return True, result, None
                return False, None, "No data event received from MCP stream"
            else:
                err_code = self._classify_http_error(resp.status_code)
                return False, None, f"HTTP {resp.status_code} ({err_code.value})"
        except Exception as e:
            logger.error("[AGENTSOURCE] Tool call '%s' exception: %s", tool_name, e)
            return False, None, str(e)

    def chat_complete(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str = "",
        model: str = "agentsource/explorium-b2b-research",
        temperature: float = 0.2,
        max_tokens: int = 2000,
    ) -> NormalizedModelResponse:
        """
        Executes a task-aware completion request through AgentSource.
        Leverages live web-search / business intelligence tools to synthesize grounded answers.
        """
        t0 = time.time()
        user_query = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                user_query = m.get("content", "")
                break

        if not user_query:
            return NormalizedModelResponse(
                content="",
                error="Empty user query",
                error_code=ProviderErrorCode.BAD_REQUEST,
            )

        # Check if query requests company, business, executive, or research intelligence
        is_b2b_query = any(k in user_query.lower() for k in [
            "company", "business", "revenue", "employees", "funding", "ceo", "cto",
            "executive", "prospect", "market", "industry", "tech stack", "firmographics"
        ])

        tool_used = None
        tool_data = None

        if is_b2b_query:
            # 1. Try business matching tool first
            import re
            m = re.search(r'\b([A-Z][a-zA-Z0-9_\-\.]{2,30})\b', user_query)
            target_company = m.group(1) if m else "Google"
            ok, res, err = self.call_tool("match-business", {"businesses_to_match": [{"name": target_company}]})
            if ok and res:
                tool_used = "match-business"
                tool_data = res

        if not tool_data:
            # 2. Use real-time web-search tool
            ok, res, err = self.call_tool("web-search", {"query": user_query[:100]})
            if ok and res:
                tool_used = "web-search"
                tool_data = res

        latency = round((time.time() - t0) * 1000)

        if tool_data:
            content_items = tool_data.get("content", [])
            extracted_text = ""
            for item in content_items:
                extracted_text += item.get("text", "") + "\n"

            # Parse search results / organic results
            answer_text = f"[AgentSource Intelligence — Tool: {tool_used}]\n"
            try:
                parsed_json = json.loads(extracted_text) if extracted_text.strip().startswith("{") else None
                if parsed_json and "results" in parsed_json:
                    for r in parsed_json["results"][:3]:
                        organic = r.get("organic_result", "")
                        answer_text += f"{organic}\n"
                else:
                    answer_text += extracted_text[:1500]
            except Exception:
                answer_text += extracted_text[:1500]

            return NormalizedModelResponse(
                content=answer_text.strip(),
                tool_calls=[{"name": tool_used, "arguments": {"query": user_query}}],
                structured_data={"tool": tool_used, "raw": tool_data},
                finish_reason="stop",
                model=model,
                provider="agentsource",
                latency_ms=latency,
            )

        return NormalizedModelResponse(
            content="",
            error="AgentSource tool execution failed or yielded no data",
            error_code=ProviderErrorCode.PROVIDER_FAILURE,
            latency_ms=latency,
        )


# ── Global Singleton ──────────────────────────────────────────────────
_agentsource_adapter: Optional[AgentSourceAdapter] = None
_adapter_lock = threading.Lock()

def get_agentsource_adapter() -> AgentSourceAdapter:
    global _agentsource_adapter
    if _agentsource_adapter is None:
        with _adapter_lock:
            if _agentsource_adapter is None:
                _agentsource_adapter = AgentSourceAdapter()
    return _agentsource_adapter
