import requests
import json
import time

url = "http://127.0.0.1:8000/api/chat/stream"
payload = {
    "message": "CD naam ka folder banao, usko VS Code me open karo aur usme calculator banane ka code likho",
    "session_id": f"test_workflow_{int(time.time())}"
}

print(f"=== TESTING LIVE MASTER WORKFLOW DISPATCH ===")
print(f"Payload: {payload['message']}\n")

start_time = time.time()
try:
    with requests.post(url, json=payload, stream=True, timeout=120) as resp:
        print(f"HTTP Status: {resp.status_code}")
        for line in resp.iter_lines():
            if not line:
                continue
            line_str = line.decode("utf-8")
            if line_str.startswith("data: "):
                data_json = line_str[6:]
                try:
                    event = json.loads(data_json)
                    etype = event.get("type")
                    if etype == "sentence":
                        print(f"  [SENTENCE] {event.get('text')}")
                    elif etype == "actions":
                        print(f"  [ACTION] {event.get('actions')}")
                    elif etype == "certificate":
                        print(f"  [CERTIFICATE] {event.get('certificate')}")
                    elif etype == "done":
                        print(f"  [DONE] full_text='{event.get('full_text')}'")
                        break
                    elif etype == "error":
                        print(f"  [ERROR] {event.get('error')}")
                    else:
                        print(f"  [{etype.upper()}] {data_json[:120]}")
                except Exception as parse_err:
                    print(f"  [RAW] {line_str[:120]}")
except Exception as err:
    print(f"Request error: {err}")

elapsed = time.time() - start_time
print(f"\nExecution finished in {elapsed:.2f} seconds.")
