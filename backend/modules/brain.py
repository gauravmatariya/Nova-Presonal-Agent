"""
NOVA Brain Module — Pluggable AI Provider Interface
═══════════════════════════════════════════════════════

To switch brain providers, change nova.config.json:
  "brain": { "provider": "ollama", "model": "llama3" }

Supported providers:
  local      — rule-based local engine (always works, no key needed)
  ollama     — local LLM via Ollama (llama3, mistral, phi3, etc.)
  openai     — OpenAI GPT-4o, GPT-4-turbo, GPT-3.5-turbo
  anthropic  — Anthropic Claude 3 (haiku, sonnet, opus)
  gemini     — Google Gemini (gemini-pro, gemini-1.5-flash, gemini-2.0-flash)
  hybrid     — Smart router: auto-detects available keys, routes by query type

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
import time
from abc import ABC, abstractmethod
from typing import List, Dict

logger = logging.getLogger("nova.brain")

# ── Load config ───────────────────────────────────────────────────
_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../../nova.config.json")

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
        self.url = os.environ.get("OLLAMA_URL", "http://localhost:11434")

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
            res = requests.get(f"{self.url}/api/tags", timeout=3)
            models = [m["name"] for m in res.json().get("models", [])]
            return {"ok": True, "message": f"Ollama running. Available: {models}"}
        except Exception as e:
            return {"ok": False, "message": f"Ollama not reachable: {e}"}


# ── Provider: OpenAI ─────────────────────────────────────────────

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
                            messages=full[-2:],  # Only last 2 messages to reduce cost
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
        self.model = model or BRAIN_CONFIG.get("model", "gemini-2.0-flash")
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
        self.model = model or "gemini-2.0-flash"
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

        # Build provider instances with model overrides from hybrid config
        self._providers: Dict[str, BrainProvider] = {}
        self._primary = None
        self._primary_name = "none"

        # Detect OpenRouter keys — these ALL route through OpenAI provider
        openai_key = os.environ.get("OPENAI_API_KEY", "")
        anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "")
        gemini_key = os.environ.get("GEMINI_API_KEY", "")
        _is_openrouter = openai_key.startswith("sk-or-")
        _anthropic_is_openrouter = anthropic_key.startswith("sk-or-")
        _gemini_is_openrouter = gemini_key.startswith("sk-or-")
        _gemini_is_native = bool(gemini_key and not _gemini_is_openrouter)

        logger.info(f"HybridBrain init: openai={'openrouter' if _is_openrouter else 'native'}, "
                    f"anthropic={'openrouter' if _anthropic_is_openrouter else 'native'}, "
                    f"gemini={'native' if _gemini_is_native else 'openrouter' if _gemini_is_openrouter else 'none'}")

        # Map friendly names → OpenRouter model IDs (updated June 2026)
        _or_model_map = {
            # Claude models — old names → current OpenRouter IDs
            "claude-3-7-sonnet-20250219": "anthropic/claude-sonnet-4",
            "claude-3-5-sonnet-latest": "anthropic/claude-sonnet-4",
            "claude-3.5-sonnet": "anthropic/claude-sonnet-4",
            "claude-sonnet-4": "anthropic/claude-sonnet-4",
            "claude-sonnet-4.5": "anthropic/claude-sonnet-4.5",
            "claude-opus-4": "anthropic/claude-opus-4",
            "claude-opus-4.5": "anthropic/claude-opus-4.5",
            "claude-opus-4.6": "anthropic/claude-opus-4.6",
            "claude-opus-4.8": "anthropic/claude-opus-4.8",
            "claude-3-haiku": "anthropic/claude-3-haiku",
            "claude-3.5-haiku": "anthropic/claude-3.5-haiku",
            "claude-haiku-4.5": "anthropic/claude-haiku-4.5",
            # GPT models
            "gpt-4o-mini": "openai/gpt-4o-mini",
            "gpt-4o": "openai/gpt-4o",
            # Gemini models — old names → current OpenRouter IDs
            "gemini-1.5-flash": "google/gemini-2.5-flash",
            "gemini-2.0-flash": "google/gemini-2.5-flash",
            "gemini-2.5-flash": "google/gemini-2.5-flash",
            "gemini-1.5-pro": "google/gemini-2.5-pro",
            "gemini-2.5-pro": "google/gemini-2.5-pro",
            # DeepSeek models
            "deepseek-chat": "deepseek/deepseek-chat",
            "deepseek-r1": "deepseek/deepseek-r1",
        }

        # === 1. Native Gemini (FREE TIER — highest priority for reliability) ===
        if _gemini_is_native:
            try:
                gemini_model = hybrid_cfg.get("speed", "gemini-2.0-flash")
                # Try SDK first, fallback to REST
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

        # === 2. Conversation Provider (Prefers Native Anthropic) ===
        try:
            conv_model = hybrid_cfg.get("conversation", "claude-3-7-sonnet-20250219")
            if anthropic_key and not _anthropic_is_openrouter:
                conv_brain = AnthropicBrain(model=conv_model)
                if conv_brain.health().get("ok"):
                    self._providers["conversation"] = conv_brain
                    logger.info(f"  Hybrid: conversation ✓ (Native Anthropic → {conv_model})")
            elif _is_openrouter:
                conv_or_model = _or_model_map.get(conv_model, conv_model)
                conv_brain = OpenAIBrain(model=conv_or_model)
                if conv_brain.health().get("ok"):
                    self._providers["conversation"] = conv_brain
                    logger.info(f"  Hybrid: conversation ✓ (OpenRouter → {conv_or_model})")
        except Exception as e:
            logger.warning(f"  Hybrid: conversation ✗ (Init error: {e})")

        # === 3. Speed Provider (Prefers Native Gemini) ===
        try:
            speed_model = hybrid_cfg.get("speed", "gemini-1.5-flash")
            if gemini_key and not _gemini_is_openrouter:
                speed_brain = GeminiBrain(model=speed_model)
                if speed_brain.health().get("ok"):
                    self._providers["speed"] = speed_brain
                    logger.info(f"  Hybrid: speed ✓ (Native Gemini → {speed_model})")
            elif _is_openrouter:
                speed_or_model = _or_model_map.get(speed_model, speed_model)
                speed_brain = OpenAIBrain(model=speed_or_model)
                if speed_brain.health().get("ok"):
                    self._providers["speed"] = speed_brain
                    logger.info(f"  Hybrid: speed ✓ (OpenRouter → {speed_or_model})")
        except Exception as e:
            logger.warning(f"  Hybrid: speed ✗ (Init error: {e})")

        # === 4. Coding Provider (Prefers Native Anthropic) ===
        try:
            code_model = hybrid_cfg.get("coding", "claude-3-7-sonnet-20250219")
            if anthropic_key and not _anthropic_is_openrouter:
                code_brain = AnthropicBrain(model=code_model)
                if code_brain.health().get("ok"):
                    self._providers["coding"] = code_brain
                    logger.info(f"  Hybrid: coding ✓ (Native Anthropic → {code_model})")
            elif _is_openrouter:
                code_or_model = _or_model_map.get(code_model, code_model)
                code_brain = OpenAIBrain(model=code_or_model)
                if code_brain.health().get("ok"):
                    self._providers["coding"] = code_brain
                    logger.info(f"  Hybrid: coding ✓ (OpenRouter → {code_or_model})")
        except Exception as e:
            logger.warning(f"  Hybrid: coding ✗ (Init error: {e})")

        # Also try Ollama as last resort
        try:
            ollama = OllamaBrain()
            if ollama.health().get("ok"):
                self._providers["ollama"] = ollama
                logger.info(f"  Hybrid: ollama ✓")
        except Exception:
            pass

        # Pick primary: gemini_native > conversation > speed > coding > ollama
        for pref in ["gemini_native", "conversation", "speed", "coding", "ollama"]:
            if pref in self._providers:
                self._primary = self._providers[pref]
                self._primary_name = pref
                break

        available = list(self._providers.keys())
        if available:
            logger.info(f"HybridBrain initialized: {available} (primary: {self._primary_name})")
        else:
            logger.warning("HybridBrain: NO providers available — check your API keys in .env")

        self._route_map = {
            "conversation": "conversation",
            "coding":       "coding",
            "speed":        "speed",
        }

    def _classify(self, text: str) -> str:
        """Classify user query into conversation, coding, or speed."""
        words = set(text.lower().split())
        t = text.lower()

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
            raise ValueError("No AI providers configured — add API keys to backend/.env")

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
            try:
                t0 = time.time()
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
            return {"ok": False, "message": "No API keys configured — add keys to backend/.env"}
        names = list(self._providers.keys())
        return {
            "ok": True,
            "message": f"Hybrid router ({', '.join(names)}). Primary: {self._primary_name}",
            "providers": names,
            "primary": self._primary_name,
        }


# ── Provider Registry ─────────────────────────────────────────────

PROVIDERS: Dict[str, type] = {
    "local":     LocalBrain,
    "ollama":    OllamaBrain,
    "openai":    OpenAIBrain,
    "anthropic": AnthropicBrain,
    "gemini":    GeminiBrain,
    "hybrid":    HybridBrain,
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
