"""
JARVIS Brain Module — Pluggable AI Provider Interface
═══════════════════════════════════════════════════════

To switch brain providers, change jarvis.config.json:
  "brain": { "provider": "ollama", "model": "llama3" }

Supported providers:
  local      — rule-based local engine (always works, no key needed)
  ollama     — local LLM via Ollama (llama3, mistral, phi3, etc.)
  openai     — OpenAI GPT-4o, GPT-4-turbo, GPT-3.5-turbo
  anthropic  — Anthropic Claude 3 (haiku, sonnet, opus)
  gemini     — Google Gemini (gemini-pro, gemini-1.5-flash)

Adding a new provider:
  1. Add a class below that inherits BrainProvider
  2. Implement the `chat(messages, system_prompt) -> str` method
  3. Register it in PROVIDERS dict at the bottom
  4. Update jarvis.config.json
"""

import os
import json
import logging
from abc import ABC, abstractmethod
from typing import List, Dict

logger = logging.getLogger("jarvis.brain")

# ── Load config ───────────────────────────────────────────────────
_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../../jarvis.config.json")

def _load_config() -> dict:
    try:
        with open(_CONFIG_PATH) as f:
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

    def __init__(self):
        self.model = BRAIN_CONFIG.get("model", "llama3")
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
    """

    def __init__(self):
        self.model = BRAIN_CONFIG.get("model", "gpt-4o-mini")
        self.api_key = os.environ.get("OPENAI_API_KEY")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY environment variable not set")
        try:
            import openai
            client = openai.OpenAI(api_key=self.api_key)
            full = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + messages
            res = client.chat.completions.create(
                model=self.model,
                messages=full,
                temperature=BRAIN_CONFIG.get("temperature", 0.7),
                max_tokens=500,
            )
            return res.choices[0].message.content
        except Exception as e:
            logger.error(f"OpenAI error: {e}")
            raise

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "OPENAI_API_KEY not set"}
        return {"ok": True, "message": f"OpenAI ready (model: {self.model})"}


# ── Provider: Anthropic ───────────────────────────────────────────

class AnthropicBrain(BrainProvider):
    """
    Anthropic Claude. Requires ANTHROPIC_API_KEY environment variable.
    Models: claude-3-haiku-20240307, claude-3-sonnet-20240229, claude-3-opus-20240229
    """

    def __init__(self):
        self.model = BRAIN_CONFIG.get("model", "claude-3-haiku-20240307")
        self.api_key = os.environ.get("ANTHROPIC_API_KEY")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=self.api_key)
            res = client.messages.create(
                model=self.model,
                max_tokens=500,
                system=system_prompt or "",
                messages=messages,
            )
            return res.content[0].text
        except Exception as e:
            logger.error(f"Anthropic error: {e}")
            raise

    def health(self) -> dict:
        if not self.api_key:
            return {"ok": False, "message": "ANTHROPIC_API_KEY not set"}
        return {"ok": True, "message": f"Anthropic ready (model: {self.model})"}


# ── Provider: Gemini ──────────────────────────────────────────────

class GeminiBrain(BrainProvider):
    """
    Google Gemini. Requires GEMINI_API_KEY environment variable.
    Models: gemini-1.5-flash, gemini-1.5-pro, gemini-pro
    """

    def __init__(self):
        self.model = BRAIN_CONFIG.get("model", "gemini-1.5-flash")
        self.api_key = os.environ.get("GEMINI_API_KEY")

    def chat(self, messages: List[Dict], system_prompt: str = "") -> str:
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY environment variable not set")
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
        return {"ok": True, "message": f"Gemini ready (model: {self.model})"}


# ── Provider Registry ─────────────────────────────────────────────

PROVIDERS: Dict[str, type] = {
    "local":     LocalBrain,
    "ollama":    OllamaBrain,
    "openai":    OpenAIBrain,
    "anthropic": AnthropicBrain,
    "gemini":    GeminiBrain,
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
