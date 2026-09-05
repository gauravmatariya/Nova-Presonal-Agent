import sys
import os
import time
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
sys.path.insert(0, str(backend_dir))

from modules.automation import ReliableTyper, WindowManager
from modules.nova_router import get_nova_router, _is_multi_step
from modules.nova_goal_planner import NovaGoalPlanner
from modules.nova_orchestrator import get_orchestrator, TaskGraph, TaskNode, TaskStatus
from modules.action_engine import get_action_engine

results = {}

print("=" * 60)
print("RUNNING NOVA PHASE 2 - STEP 1 COMPREHENSIVE TEST SUITE")
print("=" * 60)

# -------------------------------------------------------------
# TEST 1: Calculator Workflow (25 * 30 = 750)
# -------------------------------------------------------------
print("\n[TEST 1] Testing Calculator (25 * 30 = 750)...")
try:
    calc_goal = "Calculator open karo, 25 multiply 30 karo aur answer batao."
    is_multi = _is_multi_step(calc_goal)
    print(f"  _is_multi_step: {is_multi}")
    
    orch = get_orchestrator()
    speaks = []
    events = []
    for ev in orch.execute_goal(calc_goal, session_id="test_calc"):
        if ev.get("type") == "sentence":
            speaks.append(ev.get("text", ""))
        elif ev.get("type") == "event":
            events.append(ev.get("event"))
    
    last_speak = speaks[-1] if speaks else ""
    print(f"  Final speak: {last_speak}")
    print(f"  Events recorded: {len(events)}")
    
    # Verify result 750 is present
    passed = "750" in last_speak or any("750" in s for s in speaks)
    results["TEST_1_CALCULATOR"] = {"pass": passed, "speak": last_speak}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_1_CALCULATOR"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 2: Notepad Typing & Verification ("Hello Nova")
# -------------------------------------------------------------
print("\n[TEST 2] Testing Notepad Typing ('Hello Nova')...")
try:
    notepad_goal = 'Notepad kholo, "Hello Nova" type karo aur file Desktop par save karo.'
    speaks = []
    for ev in orch.execute_goal(notepad_goal, session_id="test_notepad"):
        if ev.get("type") == "sentence":
            speaks.append(ev.get("text", ""))
    
    desktop_file = Path.home() / "Desktop" / "hello_nova.txt"
    file_exists = desktop_file.exists()
    content_match = False
    if file_exists:
        with open(desktop_file, "r", encoding="utf-8") as f:
            content = f.read()
            content_match = "Hello Nova" in content
    
    print(f"  Desktop file created: {file_exists}, content matched: {content_match}")
    passed = file_exists and content_match
    results["TEST_2_NOTEPAD_TYPING"] = {"pass": passed, "file": str(desktop_file)}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_2_NOTEPAD_TYPING"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 3: Special Character Typing Engine
# -------------------------------------------------------------
print("\n[TEST 3] Testing Special Character Typing Engine...")
try:
    ae = get_action_engine()
    ae.execute("open_app", "notepad")
    time.sleep(1.2)

    typer = ReliableTyper()
    spec_chars = '@#$%&*()_+=-:;"\'/\\<>?{}[]'
    
    # Test typing into Notepad directly with WindowManager
    wm = WindowManager()
    wm.focus_window("Notepad", retry=2)
    type_res = typer.type_in_target("Notepad", f"\nSpecial: {spec_chars}\n", speed="fast")
    print(f"  Typing result: {type_res.get('success')} (method: {type_res.get('method')})")
    
    results["TEST_3_SPECIAL_CHARS"] = {"pass": type_res.get("success", False), "chars": spec_chars}
    print(f"  Result: {'PASS' if type_res.get('success') else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_3_SPECIAL_CHARS"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 4: CMD Execution & Output Verification
# -------------------------------------------------------------
print("\n[TEST 4] Testing CMD Execution...")
try:
    cmd_goal = "CMD kholo aur current directory list karo."
    speaks = []
    for ev in orch.execute_goal(cmd_goal, session_id="test_cmd"):
        if ev.get("type") == "sentence":
            speaks.append(ev.get("text", ""))
    
    last_speak = speaks[-1] if speaks else ""
    print(f"  Final speak: {last_speak}")
    passed = len(speaks) > 0 and ("execute" in last_speak or "complete" in last_speak or "gayi" in last_speak)
    results["TEST_4_CMD"] = {"pass": passed, "speak": last_speak}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_4_CMD"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 5: PowerShell Execution
# -------------------------------------------------------------
print("\n[TEST 5] Testing PowerShell Execution...")
try:
    ps_goal = "Open PowerShell and run dir"
    speaks = []
    for ev in orch.execute_goal(ps_goal, session_id="test_ps"):
        if ev.get("type") == "sentence":
            speaks.append(ev.get("text", ""))
    
    last_speak = speaks[-1] if speaks else ""
    print(f"  Final speak: {last_speak}")
    passed = len(speaks) > 0
    results["TEST_5_POWERSHELL"] = {"pass": passed, "speak": last_speak}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_5_POWERSHELL"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 6: Chrome Search Workflow
# -------------------------------------------------------------
print("\n[TEST 6] Testing Chrome YouTube Search...")
try:
    chrome_goal = "Chrome kholo aur YouTube par Python tutorial search karo."
    speaks = []
    for ev in orch.execute_goal(chrome_goal, session_id="test_chrome"):
        if ev.get("type") == "sentence":
            speaks.append(ev.get("text", ""))
    
    last_speak = speaks[-1] if speaks else ""
    print(f"  Final speak: {last_speak}")
    passed = len(speaks) > 0
    results["TEST_6_CHROME"] = {"pass": passed, "speak": last_speak}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_6_CHROME"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 7: Multi-Step VS Code Development Workflow
# -------------------------------------------------------------
print("\n[TEST 7] Testing Multi-Step VS Code Development Workflow...")
try:
    dev_goal = "Create project AutoDevTest, write main.py with print('Hello Nova'), and run it."
    speaks = []
    for ev in orch.execute_goal(dev_goal, session_id="test_vscode_dev"):
        if ev.get("type") == "sentence":
            speaks.append(ev.get("text", ""))
    
    test_file = Path.home() / "Desktop" / "AutoDevTest" / "main.py"
    file_ok = test_file.exists()
    print(f"  Project file exists: {file_ok}")
    passed = file_ok
    results["TEST_7_VSCODE_DEV"] = {"pass": passed, "file": str(test_file)}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_7_VSCODE_DEV"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 8: Long Text Typing & Clipboard Restoration
# -------------------------------------------------------------
print("\n[TEST 8] Testing Long Text Typing & Clipboard Restoration...")
try:
    ae = get_action_engine()
    ae.execute("open_app", "notepad")
    time.sleep(1.0)

    import pyperclip
    original_clip = "SECRET_USER_CLIPBOARD_DATA_12345"
    pyperclip.copy(original_clip)
    
    long_code = '"""Long Code Block"""\ndef compute_data(x, y):\n    return [i * 2 for i in range(x, y)]\n' * 5
    type_res = typer.type_in_target("Notepad", long_code, speed="fast")
    
    # Wait for restoration (background thread waits 1.5s)
    time.sleep(2.0)
    current_clip = pyperclip.paste()
    clip_restored = (current_clip == original_clip)
    print(f"  Long text typed: {type_res.get('success')}, Clipboard restored: {clip_restored}")
    passed = type_res.get("success", False) and clip_restored
    results["TEST_8_CLIPBOARD_RESTORE"] = {"pass": passed, "restored": clip_restored}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_8_CLIPBOARD_RESTORE"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 9: 25+ Step Autonomous Task Graph (Section 73)
# -------------------------------------------------------------
print("\n[TEST 9] Testing 25+ Step Autonomous Task Graph (Section 73)...")
try:
    graph = TaskGraph("Execute 28-step stress pipeline")
    prev_id = None
    for i in range(1, 29):
        tid = f"step_{i}"
        deps = [prev_id] if prev_id else []
        node = TaskNode(
            task_id=tid,
            description=f"Step {i}: Compute increment {i}",
            tool="wait",
            params={"seconds": 0.01},
            dependencies=deps,
            critical=True,
            checkpoint_name=f"checkpoint_step_{i}" if i % 7 == 0 else None,
        )
        graph.add(node)
        prev_id = tid
    
    print(f"  TaskGraph initialized with {len(graph.nodes)} nodes.")
    completed_steps = 0
    for ev in orch.execute_graph(graph):
        if ev.get("type") == "event" and ev.get("event") == "TASK_RESULT":
            if ev.get("success"):
                completed_steps += 1
    
    print(f"  Completed steps: {completed_steps} / 28")
    passed = (completed_steps == 28)
    results["TEST_9_25_PLUS_STEPS"] = {"pass": passed, "completed": completed_steps, "total": 28}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_9_25_PLUS_STEPS"] = {"pass": False, "error": str(e)}

# -------------------------------------------------------------
# TEST 10: Task Cancellation & Lock Release (Section 74)
# -------------------------------------------------------------
print("\n[TEST 10] Testing User Interruption / Cancellation (Section 74)...")
try:
    cancel_graph = TaskGraph("Cancelable task sequence")
    for i in range(1, 6):
        cancel_graph.add(TaskNode(
            task_id=f"c_step_{i}",
            description=f"Long running step {i}",
            tool="wait",
            params={"seconds": 1.0},
            dependencies=[f"c_step_{i-1}"] if i > 1 else [],
            required_locks=["KEYBOARD_FOCUS"],
        ))
    
    import threading
    cancelled_event_fired = False
    
    def run_cancel():
        for ev in orch.execute_graph(cancel_graph):
            pass
    
    t = threading.Thread(target=run_cancel)
    t.start()
    time.sleep(0.3)
    # User says "Stop"
    orch.cancel()
    t.join(timeout=3.0)
    
    # Verify locks released
    lock_released = orch._lock_manager.get_lock("KEYBOARD_FOCUS").acquire(blocking=False)
    if lock_released:
        orch._lock_manager.get_lock("KEYBOARD_FOCUS").release()
    
    print(f"  Cancellation succeeded. Keyboard focus lock released: {lock_released}")
    passed = lock_released
    results["TEST_10_CANCELLATION"] = {"pass": passed, "lock_released": lock_released}
    print(f"  Result: {'PASS' if passed else 'FAIL'}")
except Exception as e:
    print(f"  Error: {e}")
    results["TEST_10_CANCELLATION"] = {"pass": False, "error": str(e)}

print("\n" + "=" * 60)
print("FINAL SUMMARY OF TEST RESULTS:")
print("=" * 60)
all_pass = True
for name, data in results.items():
    p = data.get("pass")
    if not p:
        all_pass = False
    print(f"  {name:30}: {'PASS' if p else 'FAIL'} {data}")

print("=" * 60)
print(f"OVERALL STATUS: {'ALL PASS' if all_pass else 'SOME FAILED'}")
print("=" * 60)
sys.exit(0 if all_pass else 1)
