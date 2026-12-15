"""
Audit script for Nova's Centralized Model / Provider Router.
Tests each configured provider for basic chat, latency, and status.
NEVER prints secret API keys.
"""

import sys
import os
import time
from pathlib import Path

# Fix stdout encoding for Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

backend_dir = Path(__file__).parent
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(backend_dir / ".env", override=True)

from modules.brain import (
    GroqBrain,
    DeepSeekBrain,
    OpenAIBrain,
    GeminiRESTBrain,
    NvidiaBrain,
    HybridBrain,
    get_brain,
)

results = {}

def test_provider(name, provider_cls, **kwargs):
    t0 = time.time()
    try:
        instance = provider_cls(**kwargs)
        h = instance.health()
        if not h.get("ok"):
            results[name] = {"status": "UNAVAILABLE", "message": h.get("message"), "latency_ms": 0}
            return
        
        # Test basic request
        reply = instance.chat([{"role": "user", "content": "Reply with one word: READY"}], system_prompt="Keep reply to 1 word.")
        dur = round((time.time() - t0) * 1000)
        if reply and len(reply.strip()) > 0:
            results[name] = {"status": "HEALTHY", "model": getattr(instance, 'model', 'default'), "latency_ms": dur, "sample": reply.strip()[:20]}
        else:
            results[name] = {"status": "DEGRADED", "model": getattr(instance, 'model', 'default'), "latency_ms": dur, "message": "Empty reply"}
    except Exception as e:
        dur = round((time.time() - t0) * 1000)
        err_str = str(e)
        # Avoid leaking key
        if "sk-" in err_str or "gsk_" in err_str or "AIza" in err_str:
            err_str = "Auth / API error (credentials redacted)"
        results[name] = {"status": "FAILED", "latency_ms": dur, "error": err_str}

print("=== AUDITING PROVIDERS ===")

# Test Groq
test_provider("Groq", GroqBrain)

# Test DeepSeek
test_provider("DeepSeek", DeepSeekBrain)

# Test OpenAI
test_provider("OpenAI", OpenAIBrain)

# Test Gemini
test_provider("Gemini", GeminiRESTBrain)

# Test NVIDIA
test_provider("NVIDIA", NvidiaBrain)

# Test Hybrid Brain
t0 = time.time()
try:
    hb = HybridBrain()
    h = hb.health()
    reply = hb.chat([{"role": "user", "content": "Ping"}], system_prompt="Say pong")
    dur = round((time.time() - t0) * 1000)
    results["Hybrid"] = {"status": "HEALTHY", "providers": h.get("providers"), "primary": h.get("primary"), "latency_ms": dur}
except Exception as e:
    dur = round((time.time() - t0) * 1000)
    results["Hybrid"] = {"status": "FAILED", "latency_ms": dur, "error": str(e)}

print("\n=== PROVIDER AUDIT RESULTS ===")
for p, data in results.items():
    print(f"[{p}] -> {data['status']} | Latency: {data.get('latency_ms', 0)}ms | Details: {data}")
