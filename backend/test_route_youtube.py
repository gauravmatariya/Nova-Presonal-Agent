"""
Diagnostic: Test YouTube kholo routing end-to-end
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
os.chdir(os.path.dirname(__file__))

try:
    from dotenv import load_dotenv
    load_dotenv('.env', override=True)
except:
    pass

print("=== DIAGNOSTIC: YouTube kholo routing ===")

# Step 1: Test router
try:
    from modules.nova_router import NovaRouter
    r = NovaRouter()
    result = r.route('YouTube kholo', session_id='test_diag')
    print("ROUTER_RESULT:")
    print("  intent:", result.get("intent"))
    print("  action:", result.get("action"))
    print("  target:", result.get("target"))
    res_data = result.get("result") or {}
    print("  success:", res_data.get("success", "N/A"))
    print("  method:", res_data.get("method", "N/A"))
    print("  url:", res_data.get("url", "N/A"))
    print("  speak:", result.get("speak"))
except Exception as e:
    import traceback
    print("ROUTER ERROR:", e)
    traceback.print_exc()

# Step 2: Test /api/chat endpoint directly  
print("\n=== TESTING /api/chat endpoint directly ===")
try:
    import requests
    response = requests.post(
        "http://127.0.0.1:8000/api/chat",
        json={"message": "YouTube kholo", "session_id": "test_diag_2"},
        timeout=30
    )
    print("STATUS:", response.status_code)
    data = response.json()
    print("reply:", data.get("reply", "")[:200])
    print("provider:", data.get("provider"))
    actions = data.get("actions") or []
    for a in actions:
        print("  action:", a)
except Exception as e:
    print("HTTP ERROR:", e)

# Step 3: Test /api/chat/stream
print("\n=== TESTING /api/chat/stream endpoint ===")
try:
    import requests
    response = requests.post(
        "http://127.0.0.1:8000/api/chat/stream",
        json={"message": "YouTube kholo", "session_id": "test_diag_3"},
        timeout=30,
        stream=True
    )
    print("STATUS:", response.status_code)
    lines_read = 0
    for line in response.iter_lines():
        if line:
            lines_read += 1
            print("SSE:", line.decode('utf-8', errors='replace')[:200])
            if lines_read >= 20:
                print("... (truncated at 20 lines)")
                break
except Exception as e:
    print("STREAM ERROR:", e)
