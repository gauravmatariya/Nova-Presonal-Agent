import os
import sys
import requests
from dotenv import load_dotenv

load_dotenv(override=True)
api_key = os.environ.get("OPENAI_API_KEY")
print("API KEY:", api_key)

headers = {
    "Authorization": f"Bearer {api_key}",
    "Content-Type": "application/json"
}
payload = {
    "model": "openrouter/auto",
    "messages": [{"role": "user", "content": "hello"}]
}
res = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload)
print(res.status_code)
print(res.text)
