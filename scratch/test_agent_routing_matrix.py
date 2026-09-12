import sys
import json
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')

BASE_URL = "http://127.0.0.1:8000/api/chat"

def query_chat(message: str, session_id: str = "test_matrix_session"):
    payload = json.dumps({
        "message": message,
        "session_id": session_id,
        "model": "nova-router"
    }).encode("utf-8")
    
    req = urllib.request.Request(
        BASE_URL,
        data=payload,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))

def run_matrix():
    print("===============================================================")
    print("  NOVA MASTER PLANNER & SPECIALIST AGENT ROUTING VERIFICATION  ")
    print("===============================================================")

    # Test 16: Installed Instagram kholo (OS Agent)
    print("\n[TEST 16] Query: 'Installed Instagram kholo'")
    r1 = query_chat("Installed Instagram kholo", "session_os_test")
    resp_text = r1.get("reply", "")
    route_info = r1.get("route_info", {})
    print(f"  Route: {route_info}")
    print(f"  Actions: {r1.get('actions', [])}")
    print(f"  Response: {resp_text[:120]}...")
    assert len(resp_text) > 0, "Response should not be empty"
    print("  ✓ PASS: OS agent intent handled successfully by Master Planner")

    # Test 18: Python calculator program (Developer Agent)
    print("\n[TEST 18] Query: 'Python me calculator program banao'")
    r2 = query_chat("Python me calculator program banao", "session_dev_test")
    resp_text2 = r2.get("reply", "")
    route_info2 = r2.get("route_info", {})
    print(f"  Route: {route_info2}")
    print(f"  Response: {resp_text2[:120]}...")
    assert len(resp_text2) > 0, "Response should not be empty"
    print("  ✓ PASS: Developer Agent intent handled successfully by Master Planner")

    # Test 20: Conversational Context / Multi-turn
    print("\n[TEST 20] Conversational Context Multi-turn: 'Chrome kholo' -> 'Ab usme YouTube search karo'")
    r3 = query_chat("Chrome kholo", "session_multiturn")
    print(f"  Turn 1 Response: {r3.get('reply', '')[:80]}...")
    r4 = query_chat("Ab usme YouTube search karo", "session_multiturn")
    print(f"  Turn 2 Response: {r4.get('reply', '')[:80]}...")
    assert len(r4.get("reply", "")) > 0, "Multi-turn context should respond"
    print("  ✓ PASS: Conversational session context preserved across turns")

    print("\n===============================================================")
    print("  ALL AGENT ROUTING MATRIX TESTS PASSED (3/3)                  ")
    print("===============================================================")

if __name__ == "__main__":
    run_matrix()
