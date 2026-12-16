"""Explicit profile credentials only. Never send a key to a user-supplied host."""
import os
import re


def credentials(provider):
    if provider == "openrouter":
        key = os.getenv("OPENROUTER_API_KEY", "").strip()
        legacy = os.getenv("OPENAI_API_KEY", "").strip()
        return ("https://openrouter.ai/api/v1", key or (legacy if legacy.startswith("sk-or-") else ""))
    if provider == "gemini":
        return ("https://generativelanguage.googleapis.com/v1beta/openai", os.getenv("GEMINI_API_KEY", "").strip())
    if provider == "cloudflare":
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
        if re.fullmatch(r"[a-fA-F0-9]{32}", account):
            return (f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1",
                    os.getenv("CLOUDFLARE_API_KEY", "").strip())
    return "", ""


def model_name(provider):
    return {
        "openrouter": os.getenv("OPENROUTER_MODEL") or "openrouter/free",
        "gemini": os.getenv("NOVA_GEMINI_MODEL") or "gemini-3.1-flash-lite",
        "cloudflare": "@cf/meta/llama-3.1-8b-instruct",
    }[provider]


def complete(provider, model, messages, system, max_tokens, timeout):
    import requests
    url, key = credentials(provider)
    if not key:
        raise ValueError(f"{provider} credentials missing")
    full = ([{"role": "system", "content": system}] if system else []) + messages
    try:
        response = requests.post(url + "/chat/completions", headers={"Authorization": "Bearer " + key},
            json={"model": model, "messages": full, "temperature": 0.2, "max_tokens": max_tokens,
                  "stream": False}, allow_redirects=False, timeout=timeout)
    except requests.RequestException:
        raise ValueError(f"{provider} connection failed") from None
    if response.status_code != 200:
        raise ValueError(f"{provider} HTTP {response.status_code}")
    choice = response.json()["choices"][0]
    if choice.get("finish_reason") == "length":
        raise ValueError(f"{provider} incomplete response")
    return re.sub(r"<think>.*?</think>", "", choice["message"]["content"] or "", flags=re.I | re.S).strip()
