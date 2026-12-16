"""
NOVA Brain Module — Pluggable AI Provider Interface
═══════════════════════════════════════════════════════

To switch brain providers, change nova.config.json:
  "brain": { "provider": "groq", "model": "llama-3.3-70b-versatile" }

Supported providers:
  local      — rule-based local engine (always works, no key needed)
  ollama     — local LLM via Ollama (llama3, mistral, phi3, etc.)
  openai     — OpenAI GPT-4o, GPT-4-turbo, GPT-3.5-turbo
  anthropic  — Anthropic Claude 3 (haiku, sonnet, opus)
  gemini     — Google Gemini (gemini-pro, gemini-1.5-flash, gemini-2.0-flash)
  groq       — Groq API — Llama 3.3 70B, super fast, FREE tier
  deepseek   — DeepSeek API — best for coding tasks
  nvidia     — NVIDIA NIM — Llama 3.1 70B via NVIDIA cloud
  hybrid     — Smart router: Groq (primary) → DeepSeek (coding) → Gemini → OpenRouter

Adding a new provider:
  1. Add a class below that inherits BrainProvider
  2. Implement the `chat(messages, system_prompt) -> str` method
  3. Register it in PROVIDERS dict at the bottom
  4. Update nova.config.json
"""

import os
import json
import logging
import re
import threading
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

logger = logging.getLogger("nova.brain")

# ── Load config ───────────────────────────────────────────────────
_CONFIG_PATH = os.environ.get("NOVA_CONFIG_PATH", os.path.join(os.path.dirname(__file__), "../../../nova.config.json"))

def _load_config() -> dict:
    try:
        with open(_CONFIG_PATH, encoding='utf-8-sig') as f:
            return json.load(f)
    except Exception:
        return {}

CONFIG = _load_config()
BRAIN_CONFIG = CONFIG.get("brain", {})


# ── Base Interface ────────────────────────────────────────────────

class BrainProvider(ABC):
    """All AI brain providers implement this interface."""

    @abstractmethod
    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        """
        Generate a reply given conversation history.

        Args:
            messages: List of {"role": "user"|"assistant", "content": str}
            system_prompt: System instructions for the model

        Returns:
            str: The assistant's reply
        """
        ...

    def health(self) -> dict:
        """Returns { "ok": bool, "message": str }"""
        return {"ok": True, "message": "Provider is ready"}


# ── Provider: Local (rule-based, always available) ────────────────

class LocalBrain(BrainProvider):
    """
    Simple rule-based brain. No API needed.
    The frontend also has a local reply engine — this backend version
    is here for completeness and will be replaced once a real LLM is configured.
    """

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        # Return None to signal frontend should use its own local engine
        return None

    def health(self) -> dict:
        return {"ok": True, "message": "Local engine active (no LLM connected)"}


# ── Provider: Ollama (local LLM) ──────────────────────────────────

class OllamaBrain(BrainProvider):
    """
    Uses Ollama running locally. Free, private, no API key needed.
    Install: https://ollama.ai
    Run: ollama pull llama3 && ollama serve
    """

    def __init__(self, model: str = None):
        self.model = model or BRAIN_CONFIG.get("model", "llama3")
        self.url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        try:
            import requests
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": system_prompt}] + messages
                            if system_prompt else messages,
                "stream": False,
                "options": {"temperature": BRAIN_CONFIG.get("temperature", 0.7)}
            }
            res = requests.post(f"{self.url}/api/chat", json=payload, timeout=30)
            res.raise_for_status()
            return res.json()["message"]["content"]
        except Exception as e:
            logger.error(f"Ollama error: {e}")
            raise

    def health(self) -> dict:
        try:
            import requests
            res = requests.get(f"{self.url}/api/tags", timeout=3 if os.environ.get("OLLAMA_URL") else 0.35)
            models = [m["name"] for m in res.json().get("models", [])]
            return {"ok": True, "message": f"Ollama running. Available: {models}"}
        except Exception as e:
            return {"ok": False, "message": f"Ollama not reachable: {e}"}


# ── Provider: OpenAI ─────────────────────────────────────────────

class ProfileTextBrain(BrainProvider):
    def __init__(self, provider):
        from modules.intelligence.text_endpoints import model_name
        self.provider = provider
        self.model = model_name(provider)

    def chat(self, messages, system_prompt=""):
        from modules.intelligence.text_endpoints import complete
        return complete(self.provider, self.model, messages, system_prompt, 2048, 20)

    def health(self):
        from modules.intelligence.text_endpoints import credentials
        return {"ok": bool(credentials(self.provider)[1])}


class OpenAIBrain(BrainProvider):
    """
    OpenAI GPT. Requires OPENAI_API_KEY environment variable.
    Models: gpt-4o, gpt-4-turbo, gpt-3.5-turbo

    Also supports OpenRouter keys (sk-or-v1-*) — auto-detected and routed
    through https://openrouter.ai/api/v1 with the openai/ model prefix.
    """

    # OpenRouter model name mapping (add openai/ prefix for clarity)
    _OPENROUTER_MODEL_MAP = {
        "gpt-4o":           "openai/gpt-4o",
        "gpt-4o-mini":      "openai/gpt-4o-mini",
        "gpt-4-turbo":      "openai/gpt-4-turbo",
        "gpt-3.5-turbo":    "openai/gpt-3.5-turbo",
    }

    def __init__(self, model: str = None):
        self.model = model or BRAIN_CONFIG.get("model", "gpt-4o-mini")
        self.api_key = os.environ.get("OPENAI_API_KEY")
        self._is_openrouter = bool(self.api_key and self.api_key.startswith("sk-or-"))
        if self._is_openrouter:
            self._base_url = "https://openrouter.ai/api/v1"
            # Map model name to OpenRouter format if needed
            self._effective_model = self._OPENROUTER_MODEL_MAP.get(self.model, self.model)
            logger.info(f"OpenAI brain using OpenRouter → model: {self._effective_model}")
        else:
            self._base_url = None  # use default OpenAI URL
            self._effective_model = self.model

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY environment variable not set")
        try:
            import openai
            client_kwargs = {"api_key": self.api_key, "timeout": 20.0}
            if self._base_url:
                client_kwargs["base_url"] = self._base_url
            client = openai.OpenAI(**client_kwargs)
            full = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + messages
            
            # Use config max_tokens (default 512 for good responses)
            max_tok = int(BRAIN_CONFIG.get("max_tokens", 512))
            
            try:
                res = client.chat.completions.create(
                    model=self._effective_model,
                    messages=full,
                    temperature=BRAIN_CONFIG.get("temperature", 0.7),
                    max_tokens=max_tok,
                )
                return res.choices[0].message.content
            except openai.APIStatusError as e:
                # Handle 402 (payment required / insufficient credits)
                if e.status_code == 402:
                    logger.warning(f"OpenAI/OpenRouter 402: insufficient credits. Trying with fewer tokens...")
                    # Retry with minimal tokens
                    try:
                        res = client.chat.completions.create(
                            model=self._effective_model,
                            messages=([full[0]] if system_prompt else []) + messages[-1:],
                            temperature=BRAIN_CONFIG.get("temperature", 0.7),
                            max_tokens=100,
                        )
                        return res.choices[0].message.content
                    except Exception:
                        raise ValueError(f"OpenRouter credits exhausted. Please add credits at https://openrouter.ai/settings/credits")
                elif e.status_code == 401:
                    raise ValueError(f"API key invalid or expired")
                elif e.status_code == 429:
                    raise ValueError(f"Rate limited — too many requests")
                else:
                    raise
        except ValueError:
            raise  # Re-raise our clear error messages
        except Exception as e:
            logger.error(f"OpenAI error: {e}")
            raise

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "OPENAI_API_KEY not set"}
        via = " (via OpenRouter)" if self._is_openrouter else ""
        return {"ok": True, "message": f"OpenAI ready{via} (model: {self._effective_model})"}


# ── Provider: Anthropic ───────────────────────────────────────────

class AnthropicBrain(BrainProvider):
    """
    Anthropic Claude. Requires ANTHROPIC_API_KEY environment variable.
    Models: claude-3-haiku-20240307, claude-3-sonnet-20240229, claude-3-opus-20240229
    Hardened with: timeout, retry on transient errors, error classification.
    """

    _TRANSIENT_CODES = {429, 500, 502, 503, 529}  # retryable HTTP status codes
    _MAX_RETRIES = 2
    _TIMEOUT_SECONDS = 25  # generous for thinking mode

    def __init__(self, model: str = None):
        # Default to Claude 3.7 Sonnet as the latest powerful model
        self.model = model or BRAIN_CONFIG.get("model", "claude-3-7-sonnet-20250219")
        self.api_key = os.environ.get("ANTHROPIC_API_KEY")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")
        import anthropic
        client = anthropic.Anthropic(
            api_key=self.api_key,
            timeout=self._TIMEOUT_SECONDS,
        )
        # Anthropic requires only user/assistant roles — filter out any system msgs
        clean_msgs = [m for m in messages if m.get("role") in ("user", "assistant")]
        # Use config max_tokens (default 512)
        max_tok = int(BRAIN_CONFIG.get("max_tokens", 512))

        last_error = None
        for attempt in range(1, self._MAX_RETRIES + 1):
            try:
                res = client.messages.create(
                    model=self.model,
                    max_tokens=max_tok,
                    system=system_prompt or "",
                    messages=clean_msgs,
                )
                return res.content[0].text
            except anthropic.APIStatusError as e:
                last_error = e
                status = getattr(e, 'status_code', 0)
                if status == 401:
                    raise ValueError("Anthropic API key invalid or expired")
                if status == 402:
                    raise ValueError("Anthropic credits exhausted")
                if status in self._TRANSIENT_CODES and attempt < self._MAX_RETRIES:
                    wait = 1.0 * attempt
                    logger.warning(f"Anthropic {status} (attempt {attempt}), retrying in {wait}s...")
                    time.sleep(wait)
                    continue
                logger.error(f"Anthropic API error {status}: {e}")
                raise
            except anthropic.APITimeoutError as e:
                last_error = e
                if attempt < self._MAX_RETRIES:
                    logger.warning(f"Anthropic timeout (attempt {attempt}), retrying...")
                    time.sleep(1.0)
                    continue
                raise ValueError(f"Anthropic request timed out after {self._TIMEOUT_SECONDS}s")
            except anthropic.APIConnectionError as e:
                last_error = e
                if attempt < self._MAX_RETRIES:
                    logger.warning(f"Anthropic connection error (attempt {attempt}), retrying...")
                    time.sleep(1.5)
                    continue
                raise ValueError(f"Cannot connect to Anthropic API: {e}")
            except Exception as e:
                logger.error(f"Anthropic unexpected error: {e}")
                raise
        # Should not reach here, but safety net
        raise last_error or ValueError("Anthropic request failed after retries")

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "ANTHROPIC_API_KEY not set"}
        return {"ok": True, "message": f"Anthropic ready (model: {self.model})"}


# ── Provider: Gemini ──────────────────────────────────────────────

class GeminiBrain(BrainProvider):
    """
    Google Gemini. Requires GEMINI_API_KEY environment variable.
    Models: gemini-1.5-flash, gemini-1.5-pro, gemini-pro, gemini-2.0-flash
    
    IMPORTANT: The API key must be a native Google AI Studio key 
    (starts with 'AIza'), NOT an OpenRouter key.
    Get a free key at: https://aistudio.google.com/apikey
    """

    def __init__(self, model: str = None):
        self.model = model or BRAIN_CONFIG.get("model", "gemini-3.1-flash-lite")
        self.api_key = os.environ.get("GEMINI_API_KEY")
        # Check if this is actually an OpenRouter key (won't work with native Gemini)
        self._is_openrouter = bool(self.api_key and self.api_key.startswith("sk-or-"))

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY environment variable not set")
        if self._is_openrouter:
            raise ValueError("GEMINI_API_KEY is an OpenRouter key — Gemini needs a native Google AI Studio key (starts with 'AIza'). Get free: https://aistudio.google.com/apikey")
        try:
            import google.generativeai as genai
            genai.configure(api_key=self.api_key)
            model = genai.GenerativeModel(
                model_name=self.model,
                system_instruction=system_prompt or None,
            )
            # Convert messages to Gemini format
            history = []
            last_user = ""
            for m in messages[:-1]:
                role = "user" if m["role"] == "user" else "model"
                history.append({"role": role, "parts": [m["content"]]})
            if messages:
                last_user = messages[-1]["content"]

            chat = model.start_chat(history=history)
            res = chat.send_message(last_user)
            return res.text
        except Exception as e:
            logger.error(f"Gemini error: {e}")
            raise

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "GEMINI_API_KEY not set"}
        if self._is_openrouter:
            return {"ok": False, "message": "GEMINI_API_KEY is an OpenRouter key — needs native Google AI Studio key"}
        return {"ok": True, "message": f"Gemini ready (model: {self.model})"}


# ── Provider: Gemini via REST (no SDK required) ───────────────────

class GeminiRESTBrain(BrainProvider):
    """
    Google Gemini via direct REST API. No SDK needed.
    Uses the free Gemini API — 15 RPM, 1M tokens/day free tier.
    Get a free key at: https://aistudio.google.com/apikey
    """

    def __init__(self, model: str = None):
        self.model = model or "gemini-3.1-flash-lite"
        self.api_key = os.environ.get("GEMINI_API_KEY")
        self._is_openrouter = bool(self.api_key and self.api_key.startswith("sk-or-"))

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key or self._is_openrouter:
            raise ValueError("Need native GEMINI_API_KEY")
        
        import requests

        # Build contents array in Gemini format
        contents = []
        for m in messages:
            role = "user" if m["role"] == "user" else "model"
            contents.append({"role": role, "parts": [{"text": m["content"]}]})

        payload = {"contents": contents}
        if system_prompt:
            payload["system_instruction"] = {"parts": [{"text": system_prompt}]}

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
        
        try:
            res = requests.post(url, json=payload, timeout=15)
            if res.status_code == 200:
                data = res.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            else:
                error_msg = res.json().get("error", {}).get("message", res.text[:200])
                raise ValueError(f"Gemini API error {res.status_code}: {error_msg}")
        except ValueError:
            raise
        except Exception as e:
            raise ValueError(f"Gemini REST error: {e}")

    def health(self) -> dict:
        if not self.api_key or self._is_openrouter:
            return {"ok": False, "message": "Need native GEMINI_API_KEY (not OpenRouter)"}
        return {"ok": True, "message": f"Gemini REST ready (model: {self.model})"}


DEFAULT_CLOUD_GATEWAY_URL = "https://nova-ai-blond-pi.vercel.app/api/ai/chat"


def get_cloud_gateway_url() -> str:
    """Resolve optional Nova Cloud AI Gateway URL from env or config."""
    raw = os.environ.get("NOVA_CLOUD_AI_URL", "").strip()
    if raw:
        return "" if raw.lower() in ("off", "none", "disabled", "false", "0") else raw
    cfg_url = str(BRAIN_CONFIG.get("cloud_gateway_url", DEFAULT_CLOUD_GATEWAY_URL) or "").strip()
    if cfg_url.lower() in ("off", "none", "disabled", "false", "0"):
        return ""
    return cfg_url or DEFAULT_CLOUD_GATEWAY_URL


def is_cloud_gateway_configured() -> bool:
    url = get_cloud_gateway_url()
    return url.startswith("https://")


def _gateway_client_id() -> str:
    import hashlib
    if os.getenv("NOVA_MANAGED_AI") == "1":
        from modules.intelligence.device_identity import device_id
        identifier = device_id()
        if identifier:
            return identifier[:24]
    seed = os.environ.get("NOVA_USER_DATA") or os.environ.get("COMPUTERNAME") or "nova-desktop"
    return hashlib.sha256(seed.encode("utf-8", errors="ignore")).hexdigest()[:24]


def _post_gateway(url, payload, timeout):
    import requests
    from modules.intelligence.device_identity import signed_headers
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json", "X-Nova-Client-Id": _gateway_client_id()}
    if os.getenv("NOVA_MANAGED_AI") == "1":
        if url != DEFAULT_CLOUD_GATEWAY_URL:
            raise ValueError("Untrusted gateway")
        proof = signed_headers(body)
        if not proof:
            raise ValueError("Managed device identity unavailable")
        headers.update(proof)
    elif token := os.environ.get("NOVA_CLOUD_AI_TOKEN", "").strip():
        headers["X-Nova-Client-Token"] = token
    return requests.post(url, data=body, headers=headers, timeout=timeout, allow_redirects=False)


def transcribe_command(audio_bytes, mime, language):
    """Only send explicitly opted-in command recordings, never the wake stream."""
    import base64
    from modules.release_guard import permissions
    perms = permissions()
    if (os.getenv("NOVA_MANAGED_AI") != "1" or perms.get("cloudSpeech") is not True
            or perms.get("microphone") is not True or not 44 <= len(audio_bytes) <= 3_000_000):
        return None
    try:
        res = _post_gateway(get_cloud_gateway_url(), {
            "task_type": "transcription", "audio": base64.b64encode(audio_bytes).decode("ascii"),
            "mime": mime, "language": (language or "")[:2].lower(),
        }, 7)
        if res.status_code == 200:
            return str(res.json().get("text") or "").strip()
    except Exception:
        logger.warning("Managed transcription unavailable. Using local speech.")
    return None


_gateway_last_error = threading.local()


def get_last_cloud_gateway_error() -> Dict[str, Any]:
    return {
        "status_code": getattr(_gateway_last_error, "status_code", None),
        "error": getattr(_gateway_last_error, "error", ""),
        "error_code": getattr(_gateway_last_error, "error_code", ""),
    }


def _set_last_cloud_gateway_error(status_code: Optional[int], error: str, error_code: str) -> None:
    _gateway_last_error.status_code = status_code
    _gateway_last_error.error = error
    _gateway_last_error.error_code = error_code


def call_cloud_gateway(
    messages: List[Dict],
    system_prompt: str = "",
    task_type: str = "chat",
    max_tokens: int = 800,
    temperature: float = 0.7,
    timeout: int = 25,
) -> str | None:
    """Call Nova's hosted Vercel AI proxy without storing provider secrets in Electron."""
    _set_last_cloud_gateway_error(None, "", "")
    url = get_cloud_gateway_url()
    if not url.startswith("https://"):
        _set_last_cloud_gateway_error(None, "Cloud gateway URL missing or non-HTTPS", "INVALID_KEY")
        return None
    effective_timeout = max(int(timeout or 25), 60) if str(task_type) in ("coding", "fix", "generate") else int(timeout or 25)
    try:
        payload = {
            "messages": [
                {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
                for m in (messages or [])
                if isinstance(m, dict) and str(m.get("content", "")).strip()
            ],
            "system_prompt": str(system_prompt or ""),
            "task_type": str(task_type or "chat"),
            "max_tokens": int(max_tokens or 800),
            "temperature": float(temperature if temperature is not None else 0.7),
        }
        if not payload["messages"]:
            return None
        max_attempts = 2 if str(task_type) in ("coding", "fix", "generate") else 1
        for attempt in range(max_attempts):
            res = _post_gateway(url, payload, effective_timeout)
            if res.status_code == 200:
                data = res.json()
                reply = (data.get("reply") or "").strip() if isinstance(data, dict) else ""
                if reply:
                    return reply
                _set_last_cloud_gateway_error(200, "Gateway returned HTTP 200 with empty reply", "BAD_RESPONSE")
                break
            elif res.status_code in (401, 403):
                logger.warning(f"Cloud gateway auth/protection blocked request (HTTP {res.status_code})")
                _set_last_cloud_gateway_error(res.status_code, f"Cloud gateway HTTP {res.status_code}", "AUTH_FAILURE")
                break
            elif res.status_code == 429:
                logger.warning("Cloud gateway rate-limited request (HTTP 429)")
                _set_last_cloud_gateway_error(429, "Cloud gateway rate limited (HTTP 429)", "RATE_LIMIT")
                if attempt + 1 < max_attempts:
                    hdrs = getattr(res, "headers", None) or {}
                    raw_ra = hdrs.get("Retry-After") if hasattr(hdrs, "get") else None
                    try:
                        ra = float(raw_ra) if isinstance(raw_ra, (int, float, str)) else 4.0
                    except (TypeError, ValueError):
                        ra = 4.0
                    time.sleep(min(max(ra, 3.5), 10.0))
                    continue
                break
            elif res.status_code == 503:
                logger.warning("Cloud gateway returned HTTP 503 (server-side AI keys not configured yet)")
                _set_last_cloud_gateway_error(503, "Cloud gateway HTTP 503 (keys unavailable)", "PROVIDER_FAILURE")
                break
            else:
                logger.warning(f"Cloud gateway HTTP {res.status_code}")
                _set_last_cloud_gateway_error(res.status_code, f"Cloud gateway HTTP {res.status_code}", "PROVIDER_FAILURE")
                if res.status_code in (502, 504) and attempt + 1 < max_attempts:
                    time.sleep(2.5)
                    continue
                break
    except Exception as exc:
        ename = type(exc).__name__
        code = "TIMEOUT" if "Timeout" in ename else ("NETWORK_FAILURE" if "Connection" in ename or "Request" in ename else "PROVIDER_FAILURE")
        _set_last_cloud_gateway_error(None, f"Cloud gateway {ename}", code)
        logger.warning("Cloud gateway call failed (%s)", ename)
    return None


# ── Provider: Cloud Gateway (Vercel Server-Side Proxy) ────────────

class CloudGatewayBrain(BrainProvider):
    """
    Routes AI completions through Nova's hosted Vercel AI Gateway so new
    installations can run without distributing raw owner API keys in the client.
    """

    def __init__(self, gateway_url: str = None):
        self.gateway_url = (gateway_url or get_cloud_gateway_url()).strip()

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.gateway_url.startswith("https://"):
            raise ValueError("NOVA_CLOUD_AI_URL is not configured")
        reply = call_cloud_gateway(
            messages,
            system_prompt=system_prompt,
            task_type="chat",
            max_tokens=int(BRAIN_CONFIG.get("max_tokens", 800)),
            temperature=float(BRAIN_CONFIG.get("temperature", 0.7)),
        )
        if not reply:
            raise ValueError(
                "Cloud AI Gateway unreachable or server keys/deployment access not enabled yet."
            )
        return reply

    def health(self) -> dict:
        if not self.gateway_url.startswith("https://"):
            return {"ok": False, "message": "Cloud AI Gateway URL disabled"}
        return {"ok": True, "message": f"Cloud Gateway configured ({self.gateway_url})"}


# ── Provider: Hybrid — Smart Multi-Provider Router ────────────────

class HybridBrain(BrainProvider):
    """
    Intelligent router that auto-detects which API keys are available
    and routes queries to the best provider by category:

      conversation → OpenAI GPT-4o     (warm, natural)
      coding       → Anthropic Claude   (precise, technical)
      speed        → Google Gemini      (fast, factual)

    Falls back gracefully: if a provider isn't available, uses the next
    one in the chain. Works perfectly with just 1 API key.
    """

    # Keyword signals for query classification
    _CODE_SIGNALS = {
        "code", "function", "debug", "error", "implement", "class", "api",
        "python", "javascript", "typescript", "react", "sql", "html", "css",
        "git", "algorithm", "data structure", "refactor", "bug", "compile",
        "regex", "import", "export", "async", "await", "promise", "syntax",
        "framework", "library", "package", "npm", "pip", "docker", "deploy",
        "variable", "loop", "array", "object", "string", "integer", "float",
        "server", "database", "mongodb", "postgres", "redis", "fastapi",
    }

    _SPEED_SIGNALS = {
        "time", "date", "weather", "calculate", "convert", "translate",
        "define", "meaning", "capital of", "population", "how many",
        "what is", "who is", "when was", "where is", "how far",
        "quick", "fast", "briefly", "short answer", "yes or no",
    }

    def __init__(self):
        hybrid_cfg = BRAIN_CONFIG.get("hybrid_models", {})

        # Build provider instances
        self._providers: Dict[str, BrainProvider] = {}
        self._primary = None
        self._primary_name = "none"
        managed = os.getenv("NOVA_MANAGED_AI") == "1"

        # Check all keys (disabled in managed desktop mode)
        groq_key     = "" if managed else os.environ.get("GROQ_API_KEY", "")
        deepseek_key = "" if managed else os.environ.get("DEEPSEEK_API_KEY", "")
        openai_key   = "" if managed else os.environ.get("OPENAI_API_KEY", "")
        anthropic_key= "" if managed else os.environ.get("ANTHROPIC_API_KEY", "")
        gemini_key   = "" if managed else os.environ.get("GEMINI_API_KEY", "")
        nvidia_key   = "" if managed else os.environ.get("NVIDIA_API_KEY", "")

        _is_openrouter = openai_key.startswith("sk-or-")
        _anthropic_is_openrouter = anthropic_key.startswith("sk-or-")
        _gemini_is_native = bool(gemini_key and gemini_key.startswith("AIza"))

        logger.info(
            f"HybridBrain init: groq={'✓' if groq_key else '✗'}, "
            f"deepseek={'✓' if deepseek_key else '✗'}, "
            f"gemini={'native' if _gemini_is_native else '✗'}, "
            f"openai={'openrouter' if _is_openrouter else 'native' if openai_key else '✗'}"
        )

        # === 1. GROQ — Primary (fastest, free Llama 70B) ===
        if groq_key:
            try:
                groq_model = hybrid_cfg.get("conversation", "qwen/qwen3.8-27b")
                groq_brain = GroqBrain(model=groq_model)
                if groq_brain.health().get("ok"):
                    self._providers["groq"] = groq_brain
                    logger.info(f"  Hybrid: groq ✓ (model: {groq_model})")
            except Exception as e:
                logger.warning(f"  Hybrid: groq ✗ ({e})")

        # === 2. DeepSeek — Coding tasks ===
        if deepseek_key:
            try:
                ds_model = hybrid_cfg.get("coding", "deepseek-chat")
                ds_brain = DeepSeekBrain(model=ds_model)
                if ds_brain.health().get("ok"):
                    self._providers["deepseek"] = ds_brain
                    logger.info(f"  Hybrid: deepseek ✓ (model: {ds_model})")
            except Exception as e:
                logger.warning(f"  Hybrid: deepseek ✗ ({e})")

        # === 2.5 AgentSource / Explorium — B2B Research & Web Intelligence ===
        agentsource_key = "" if managed else os.environ.get("AGENTSOURCE_API_KEY", "")
        if agentsource_key:
            try:
                as_brain = AgentSourceBrain()
                if as_brain.health().get("ok"):
                    self._providers["agentsource"] = as_brain
                    logger.info("  Hybrid: agentsource ✓ (Explorium MCP Intelligence)")
            except Exception as e:
                logger.warning(f"  Hybrid: agentsource ✗ ({e})")

        # === 3. NVIDIA NIM — optional fallback ===
        if nvidia_key:
            try:
                nv_brain = NvidiaBrain()
                if nv_brain.health().get("ok"):
                    self._providers["nvidia"] = nv_brain
                    logger.info(f"  Hybrid: nvidia ✓")
            except Exception as e:
                logger.warning(f"  Hybrid: nvidia ✗ ({e})")

        # === 4. Native Gemini ===
        if _gemini_is_native:
            try:
                gemini_model = hybrid_cfg.get("speed", "gemini-2.0-flash")
                try:
                    gemini_brain = GeminiBrain(model=gemini_model)
                    if gemini_brain.health().get("ok"):
                        self._providers["gemini_native"] = gemini_brain
                        logger.info(f"  Hybrid: gemini_native ✓ (SDK → {gemini_model})")
                except ImportError:
                    gemini_brain = GeminiRESTBrain(model=gemini_model)
                    if gemini_brain.health().get("ok"):
                        self._providers["gemini_native"] = gemini_brain
                        logger.info(f"  Hybrid: gemini_native ✓ (REST → {gemini_model})")
            except Exception as e:
                logger.warning(f"  Hybrid: gemini_native ✗ ({e})")

        # === 5. Conversation Provider (Native Anthropic) ===
        if anthropic_key and not _anthropic_is_openrouter:
            try:
                conv_model = hybrid_cfg.get("conversation", "claude-3-7-sonnet-20250219")
                conv_brain = AnthropicBrain(model=conv_model)
                if conv_brain.health().get("ok"):
                    self._providers["conversation"] = conv_brain
                    logger.info(f"  Hybrid: conversation ✓ (Native Anthropic → {conv_model})")
            except Exception as e:
                logger.warning(f"  Hybrid: conversation ✗ ({e})")

        if not managed:
            for name in ("openrouter", "cloudflare"):
                endpoint = ProfileTextBrain(name)
                if endpoint.health()["ok"]:
                    self._providers[name] = endpoint

        # === 7. Ollama (local fallback, skipped in managed desktop mode) ===
        if not managed:
            try:
                ollama = OllamaBrain()
                if ollama.health().get("ok"):
                    self._providers["ollama"] = ollama
                    logger.info(f"  Hybrid: ollama ✓")
            except Exception:
                pass

        # === 8. Nova Cloud Gateway (hosted proxy fallback for key-free clients) ===
        if is_cloud_gateway_configured():
            try:
                cloud = CloudGatewayBrain()
                if cloud.health().get("ok"):
                    self._providers["cloud"] = cloud
                    logger.info(f"  Hybrid: cloud ✓ ({cloud.gateway_url})")
            except Exception:
                pass

        # Pick primary: local keys first, then ollama, then hosted cloud gateway
        priority = ["groq", "deepseek", "agentsource", "gemini_native", "conversation", "nvidia", "openrouter", "cloudflare", "ollama", "cloud"]
        if managed:
            priority = ["cloud"]
        for pref in priority:
            if pref in self._providers:
                self._primary = self._providers[pref]
                self._primary_name = pref
                break

        available = list(self._providers.keys())
        if available:
            logger.info(f"HybridBrain initialized: {available} (primary: {self._primary_name})")
        elif managed:
            logger.warning("HybridBrain: managed cloud AI service unavailable")
        else:
            logger.warning("HybridBrain: NO local or gateway AI service available")

        self._route_map = {} if managed else {
            "conversation": "groq",        # Groq for casual chat (fastest)
            "coding":       "deepseek",    # DeepSeek for code
            "speed":        "groq",        # Groq for quick answers
            "research":     "agentsource", # AgentSource for B2B/market research
        }

    _RESEARCH_SIGNALS = {
        "company", "business", "prospect", "prospects", "leads",
        "market research", "competitor", "competitors", "revenue",
        "firmographics", "explorium", "agentsource", "headcount",
        "b2b", "industry analysis", "enrich", "investigate company"
    }

    def _classify(self, text: str) -> str:
        """Classify user query into conversation, coding, research, or speed."""
        words = set(text.lower().split())
        t = text.lower()

        # Check research / B2B signals
        if any(s in t for s in self._RESEARCH_SIGNALS):
            return "research"

        # Check code signals
        if words & self._CODE_SIGNALS or any(s in t for s in self._CODE_SIGNALS if ' ' in s):
            return "coding"

        # Check speed signals
        if any(s in t for s in self._SPEED_SIGNALS):
            return "speed"

        return "conversation"

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self._primary:
            logger.error("Hybrid chat called but NO primary provider")
            raise ValueError("Nova AI is offline. Check your connection and try again.")

        # Classify the query for smart routing
        user_msg = messages[-1]["content"] if messages else ""
        category = self._classify(user_msg)
        
        # Build ordered provider list: preferred for category → primary → all others
        preferred_name = self._route_map.get(category)
        ordered = []
        
        # 1. Category-specific provider first
        if preferred_name and preferred_name in self._providers:
            ordered.append((preferred_name, self._providers[preferred_name]))
        
        # 2. Primary provider (if different)
        if self._primary_name not in [n for n, _ in ordered]:
            ordered.append((self._primary_name, self._primary))
        
        # 3. All remaining providers
        for name, p in self._providers.items():
            if name not in [n for n, _ in ordered]:
                ordered.append((name, p))

        # Try each provider in order
        last_error = None
        for name, provider in ordered:
            t0 = time.time()
            try:
                result = provider.chat(messages, system_prompt)
                elapsed = round((time.time() - t0) * 1000)
                if result is not None:
                    logger.info(f"Hybrid: {name} succeeded ({category} query, {elapsed}ms)")
                    return result
                logger.warning(f"Hybrid: {name} returned None, trying next...")
            except Exception as e:
                elapsed = round((time.time() - t0) * 1000)
                last_error = e
                logger.warning(f"Hybrid: {name} failed ({elapsed}ms): {e}")
                continue

        # ALL providers failed — raise error so main.py error handler catches it
        error_msg = f"All AI providers failed. Last error: {last_error}" if last_error else "All AI providers returned None"
        logger.error(f"Hybrid: {error_msg}")
        raise ValueError(error_msg)

    def health(self) -> dict:
        if not self._providers:
            return {"ok": False, "message": "Nova AI is offline. Check your connection and try again."}
        names = list(self._providers.keys())
        return {
            "ok": True,
            "message": f"Hybrid router ({', '.join(names)}). Primary: {self._primary_name}",
            "providers": names,
            "primary": self._primary_name,
        }



# ── Provider: Groq (Super Fast FREE Llama 3.3 70B) ───────────────

class GroqBrain(BrainProvider):
    """
    Groq API — Ultra-fast inference.
    FREE tier: 14,400 requests/day, 500,000 tokens/min.
    Get key: https://console.groq.com
    Current free models: qwen/qwen3.8-27b, groq/compound-mini, groq/compound
    NOTE: llama-3.3-70b-versatile was deprecated on Groq free tier (August 2026)
    """

    GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, model: str = None):
        # Default: qwen/qwen3.8-27b — fast, multilingual, available on free tier
        self.model = model or BRAIN_CONFIG.get("model", "qwen/qwen3.8-27b")
        self.api_key = os.environ.get("GROQ_API_KEY")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("GROQ_API_KEY not set in .env")
        try:
            import requests
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            full_messages = []
            if system_prompt:
                full_messages.append({"role": "system", "content": system_prompt})
            full_messages.extend(messages)

            payload = {
                "model": self.model,
                "messages": full_messages,
                "temperature": BRAIN_CONFIG.get("temperature", 0.85),
                "max_tokens": int(BRAIN_CONFIG.get("max_tokens", 800)),
                "stream": False,
            }
            res = requests.post(
                self.GROQ_API_URL, json=payload, headers=headers, timeout=20
            )
            if res.status_code == 200:
                content = res.json()["choices"][0]["message"]["content"]
                return re.sub(r"<think>[\s\S]*?</think>", "", content or "", flags=re.I).strip() or content
            elif res.status_code == 429:
                raise ValueError("Groq rate limited — thodi der baad try karo")
            elif res.status_code == 401:
                raise ValueError("Groq API key invalid")
            else:
                err = res.json().get("error", {}).get("message", res.text[:200])
                raise ValueError(f"Groq API error {res.status_code}: {err}")
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Groq error: {e}")
            raise

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "GROQ_API_KEY not set"}
        return {"ok": True, "message": f"Groq ready (model: {self.model})"}


# ── Provider: DeepSeek (Coding + Reasoning) ──────────────────────

class DeepSeekBrain(BrainProvider):
    """
    DeepSeek API — Best for coding tasks, very smart and cheap.
    OpenAI-compatible API. Requires DEEPSEEK_API_KEY.
    Models: deepseek-chat (V3), deepseek-coder, deepseek-reasoner (R1)
    """

    DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"

    def __init__(self, model: str = None):
        self.model = model or "deepseek-chat"
        self.api_key = os.environ.get("DEEPSEEK_API_KEY")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("DEEPSEEK_API_KEY not set in .env")
        try:
            import requests
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            full_messages = []
            if system_prompt:
                full_messages.append({"role": "system", "content": system_prompt})
            full_messages.extend(messages)

            payload = {
                "model": self.model,
                "messages": full_messages,
                "temperature": BRAIN_CONFIG.get("temperature", 0.7),
                "max_tokens": int(BRAIN_CONFIG.get("max_tokens", 800)),
                "stream": False,
            }
            res = requests.post(
                self.DEEPSEEK_API_URL, json=payload, headers=headers, timeout=25
            )
            if res.status_code == 200:
                content = res.json()["choices"][0]["message"]["content"]
                return re.sub(r"<think>[\s\S]*?</think>", "", content or "", flags=re.I).strip() or content
            elif res.status_code == 429:
                raise ValueError("DeepSeek rate limited")
            elif res.status_code == 401:
                raise ValueError("DeepSeek API key invalid")
            else:
                err = res.json().get("error", {}).get("message", res.text[:200])
                raise ValueError(f"DeepSeek API error {res.status_code}: {err}")
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"DeepSeek error: {e}")
            raise

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "DEEPSEEK_API_KEY not set"}
        return {"ok": True, "message": f"DeepSeek ready (model: {self.model})"}


# ── Provider: NVIDIA NIM (Optional — Llama 3.1 70B) ──────────────

class NvidiaBrain(BrainProvider):
    """
    NVIDIA NIM API — Runs Llama 3.1 70B Instruct on NVIDIA's cloud.
    OpenAI-compatible API. Requires NVIDIA_API_KEY.
    """

    NVIDIA_API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

    def __init__(self, model: str = None):
        self.model = model or "qwen/qwen4-35b-a3b"
        self.api_key = os.environ.get("NVIDIA_API_KEY")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("NVIDIA_API_KEY not set in .env")
        try:
            import requests
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            full_messages = []
            if system_prompt:
                full_messages.append({"role": "system", "content": system_prompt})
            full_messages.extend(messages)

            payload = {
                "model": self.model,
                "messages": full_messages,
                "temperature": BRAIN_CONFIG.get("temperature", 0.7),
                "max_tokens": int(BRAIN_CONFIG.get("max_tokens", 800)),
                "stream": False,
            }
            res = requests.post(
                self.NVIDIA_API_URL, json=payload, headers=headers, timeout=25
            )
            if res.status_code == 200:
                content = res.json()["choices"][0]["message"]["content"]
                return re.sub(r"<think>[\s\S]*?</think>", "", content or "", flags=re.I).strip() or content
            else:
                err = res.json().get("error", {}).get("message", res.text[:200])
                raise ValueError(f"NVIDIA NIM error {res.status_code}: {err}")
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"NVIDIA error: {e}")
            raise

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "NVIDIA_API_KEY not set"}
        return {"ok": True, "message": f"NVIDIA NIM ready (model: {self.model})"}


# ── Provider: AgentSource / Explorium (B2B Intelligence & Web Search) ─────

class AgentSourceBrain(BrainProvider):
    """
    Explorium AgentSource Brain Provider.
    Integrates 12 native B2B intelligence tools, market discovery,
    and real-time web search via MCP stream protocol.
    """

    def __init__(self, model: str = None):
        self.model = model or BRAIN_CONFIG.get("model", "agentsource/explorium-b2b-research")
        self._adapter = None

    def _get_adapter(self):
        if self._adapter is None:
            from modules.agentsource_adapter import get_agentsource_adapter
            self._adapter = get_agentsource_adapter()
        return self._adapter

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        adapter = self._get_adapter()
        resp = adapter.chat_complete(
            messages=messages,
            system_prompt=system_prompt,
            model=self.model,
        )
        if resp.error:
            raise ValueError(f"AgentSource error: {resp.error}")
        return resp.content

    def health(self) -> dict:
        adapter = self._get_adapter()
        status = adapter.get_health_status()
        if status.get("healthy"):
            return {
                "ok": True,
                "message": f"AgentSource ready ({status.get('tool_count', 0)} MCP tools active)",
            }
        return {
            "ok": False,
            "message": f"AgentSource unavailable: {status.get('error', 'unknown')}",
        }


# ── Provider Registry ─────────────────────────────────────────────

PROVIDERS: Dict[str, type] = {
    "local":       LocalBrain,
    "ollama":      OllamaBrain,
    "openai":      OpenAIBrain,
    "anthropic":   AnthropicBrain,
    "gemini":      GeminiBrain,
    "groq":        GroqBrain,
    "deepseek":    DeepSeekBrain,
    "nvidia":      NvidiaBrain,
    "agentsource": AgentSourceBrain,
    "cloud":       CloudGatewayBrain,
    "hybrid":      HybridBrain,
}

# ── Singleton instance ─────────────────────────────────────────────

_brain_instance: BrainProvider = None

def get_brain() -> BrainProvider:
    """Get the configured brain instance (singleton)."""
    global _brain_instance
    if _brain_instance is None:
        provider_name = BRAIN_CONFIG.get("provider", "local")
        provider_class = PROVIDERS.get(provider_name, LocalBrain)
        _brain_instance = provider_class()
        logger.info(f"Brain initialized: {provider_name} ({provider_class.__name__})")
    return _brain_instance


def get_brain_info() -> dict:
    """Returns current brain status for the /api/status endpoint."""
    brain = get_brain()
    provider = BRAIN_CONFIG.get("provider", "local")
    model = BRAIN_CONFIG.get("model", "local")
    health = brain.health()
    return {
        "provider": provider,
        "model": model,
        "healthy": health["ok"],
        "message": health["message"],
    }


