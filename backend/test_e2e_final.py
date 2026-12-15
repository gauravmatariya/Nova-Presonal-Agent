"""
Final E2E verification: test YouTube kholo via /api/chat/stream
"""
import sys, os
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

try:
    import requests
    print("=== E2E TEST: YouTube kholo via /api/chat/stream ===")
    response = requests.post(
        "http://127.0.0.1:8000/api/chat/stream",
        json={"message": "YouTube kholo", "session_id": "e2e_final"},
        timeout=30,
        stream=True
    )
    print(f"STATUS: {response.status_code}")
    lines_read = 0
    for line in response.iter_lines():
        if line:
            decoded = line.decode('utf-8', errors='replace')
            lines_read += 1
            print(f"SSE[{lines_read}]: {decoded[:250]}")
            if lines_read >= 15:
                print("... (truncated)")
                break
    print("\n=== TEST 2: pause ===")
    response2 = requests.post(
        "http://127.0.0.1:8000/api/chat/stream",
        json={"message": "pause", "session_id": "e2e_final"},
        timeout=15,
        stream=True
    )
    print(f"STATUS: {response2.status_code}")
    for line in response2.iter_lines():
        if line:
            decoded = line.decode('utf-8', errors='replace')
            print(f"SSE: {decoded[:200]}")
    print("\n=== DONE ===")
except Exception as e:
    print(f"ERROR: {e}")
    import traceback
    traceback.print_exc()
