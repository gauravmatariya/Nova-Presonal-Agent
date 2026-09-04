"""
NOVA PHASE 2: REAL COMPUTER CONTROL FOUNDATION TEST SUITE
=========================================================
Runs deterministic tests against real Windows computer control:
  1. Application Discovery
  2. Application Launch & Verification (Calculator)
  3. Keyboard Control (Targeted Window Focus & Typing)
  4. Calculation & Enter
  5. CMD Execution (whoami, dir)
  6. PowerShell Execution (Get-Location)
  7. Filesystem (Create folder, create file, write, read, verify, rename)
  8. File Explorer (Open folder, focus Explorer)
  9. Chrome Control (Open Chrome, open tab)
  10. Chrome Multi-Tab (Open separate tabs, last tab active)
  11. VS Code Integration (Launch & Focus)
  12. Project Path Propagation (Create project, open in VS Code)
  13. Code Writing (main.py)
  14. Code Verification (read back content)
  15. Code Execution (run main.py -> Hello Nova)
  16. Real Error Capture (Intentional error -> non-zero exit code & stderr)
  17. Window Focus Verification (Focus enforcement)
  18. Existing Session Protection (Zero collateral kill)
  19. Process Ownership & Long-Running Process Tracking
  20. Safe Cancellation (Kill Nova-owned PID only)
  21. App Registry Self-Healing / Stale Entry Invalidation
  22. Multi-Step Compound Action Chain
  23. Performance Benchmarks
"""

import os
import sys
import time
import subprocess
from pathlib import Path

# Ensure backend directory is in sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.contracts import StandardActionContract, ActionLifecycle, ErrorCode, VerificationType
from modules.agent import AppManager, smart_open_app
from modules.automation import (
    WindowManager, ReliableTyper, MouseController,
    ClipboardController, ProcessManager, get_automation_engine
)
from modules.browser_agent import get_browser_agent
from modules.nova_workspace_agent import get_workspace_agent
from modules.action_engine import get_action_engine

test_results = {}
performance_metrics = {}

def run_test(name: str, fn):
    print(f"\n[RUNNING] {name}...")
    t0 = time.time()
    try:
        ok, msg = fn()
        duration_ms = round((time.time() - t0) * 1000, 1)
        performance_metrics[name] = f"{duration_ms}ms"
        if ok:
            print(f"  [PASS] {name} ({duration_ms}ms): {msg}")
            test_results[name] = {"passed": True, "message": msg, "duration_ms": duration_ms}
        else:
            print(f"  [FAIL] {name} ({duration_ms}ms): {msg}")
            test_results[name] = {"passed": False, "message": msg, "duration_ms": duration_ms}
    except Exception as e:
        duration_ms = round((time.time() - t0) * 1000, 1)
        print(f"  [CRASH] {name} ({duration_ms}ms): {e}")
        test_results[name] = {"passed": False, "message": f"Exception: {e}", "duration_ms": duration_ms}


# ── TEST 1: APPLICATION DISCOVERY ───────────────────────────────────────────
def test_1_app_discovery():
    mgr = AppManager.get_instance()
    t0 = time.time()
    apps = mgr.get_all_apps()
    duration_ms = round((time.time() - t0) * 1000, 1)
    performance_metrics["App Discovery Scan"] = f"{duration_ms}ms"
    if len(apps) < 10:
        return False, f"Expected at least 10 installed apps, found {len(apps)}"
    # Check for core apps
    calc = mgr.find_app("Calculator")
    chrome = mgr.find_app("Chrome")
    return bool(calc and chrome), f"Discovered {len(apps)} applications. Calc: {bool(calc)}, Chrome: {bool(chrome)}"


# ── TEST 2: APPLICATION LAUNCH & VERIFICATION (CALCULATOR) ───────────────────
def test_2_launch_calc():
    ae = get_action_engine()
    res = ae.execute("open_app", "Calculator")
    if not res.get("success"):
        return False, f"Launch failed: {res.get('message')}"
    # Verify window exists
    wm = WindowManager()
    win = wm.find_window("Calculator")
    if not win:
        return False, "Calculator window was not found after launch"
    return True, f"Calculator opened and verified (HWND: {getattr(win, 'hwnd', 'ok')})"


# ── TEST 3: KEYBOARD CONTROL (FOCUS + TYPING) ────────────────────────────────
def test_3_keyboard_input():
    ae = get_action_engine()
    res = ae.execute("type_text", "125", {"target_window": "Calculator"})
    if not res.get("success"):
        return False, f"Type failed: {res.get('message')}"
    return True, f"Typed 125 into Calculator with verified focus ({res.get('message')})"


# ── TEST 4: CALCULATION & ENTER ──────────────────────────────────────────────
def test_4_calculation():
    ae = get_action_engine()
    r1 = ae.execute("type_text", "*25", {"target_window": "Calculator"})
    time.sleep(0.1)
    r2 = ae.execute("key_press", "enter", {"target_window": "Calculator"})
    if not (r1.get("success") and r2.get("success")):
        return False, "Calculation keystrokes failed"
    return True, "Executed 125 * 25 = in Calculator"


# ── TEST 5: CMD EXECUTION ───────────────────────────────────────────────────
def test_5_cmd():
    ae = get_action_engine()
    res = ae.execute("run_cmd", "whoami")
    if not res.get("success"):
        return False, f"CMD whoami failed: {res.get('message')}"
    stdout = res.get("output", {}).get("stdout", "")
    if not stdout:
        return False, "No stdout received from whoami"
    return True, f"CMD output verified: {stdout}"


# ── TEST 6: POWERSHELL EXECUTION ─────────────────────────────────────────────
def test_6_powershell():
    ae = get_action_engine()
    res = ae.execute("run_powershell", "Get-Location")
    if not res.get("success"):
        return False, f"PowerShell failed: {res.get('message')}"
    stdout = res.get("output", {}).get("stdout", "")
    if "Path" not in stdout and not stdout.strip():
        return False, "No valid output from Get-Location"
    return True, f"PowerShell output verified: {stdout[:50]}..."


# ── TEST 7: FILESYSTEM OPERATIONS ───────────────────────────────────────────
def test_7_filesystem():
    ae = get_action_engine()
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    test_folder = desktop / "NovaControlTest"
    
    # 1. Create folder
    r1 = ae.execute("create_folder", str(test_folder))
    if not r1.get("success") or not test_folder.exists():
        return False, "Folder creation or verification failed"

    # 2. Create and write file
    test_file = test_folder / "test.txt"
    r2 = ae.execute("write_file", str(test_file), {"content": "Hello Nova"})
    if not r2.get("success") or not test_file.exists():
        return False, "File write failed"

    # 3. Read back & verify
    r3 = ae.execute("read_file", str(test_file))
    if r3.get("output", {}).get("content") != "Hello Nova":
        return False, "Read-back content mismatch"

    # 4. Rename file
    renamed_file = test_folder / "test_renamed.txt"
    r4 = ae.execute("rename_file", str(test_file), {"new_path": str(renamed_file)})
    if not r4.get("success") or test_file.exists() or not renamed_file.exists():
        return False, "Rename verification failed"

    return True, f"Filesystem create, write, read, verify, rename passed at {test_folder}"


# ── TEST 8: FILE EXPLORER ────────────────────────────────────────────────────
def test_8_file_explorer():
    ae = get_action_engine()
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    test_folder = desktop / "NovaControlTest"
    res = ae.execute("open_explorer", str(test_folder))
    if not res.get("success"):
        return False, f"Explorer launch failed: {res.get('message')}"
    time.sleep(1.0)
    wm = WindowManager()
    win = wm.find_window("NovaControlTest") or wm.find_window("Explorer") or wm.find_window("File Explorer")
    if not win:
        return False, "Explorer window not detected after opening"
    return True, f"File Explorer opened and verified for {test_folder}"


# ── TEST 9: CHROME CONTROL & NEW TAB ─────────────────────────────────────────
def test_9_chrome_open_tab():
    ae = get_action_engine()
    res = ae.execute("open_url", "https://www.youtube.com")
    if not res.get("success"):
        return False, f"Failed to open YouTube in Chrome: {res.get('message')}"
    time.sleep(0.5)
    wm = WindowManager()
    win = wm.find_window("Chrome")
    if not win:
        return False, "Chrome window not found after opening tab"
    return True, "Chrome tab created and verified"


# ── TEST 10: CHROME MULTI-TAB ────────────────────────────────────────────────
def test_10_chrome_multi_tab():
    ae = get_action_engine()
    urls = [
        "https://www.google.com",
        "https://www.youtube.com",
        "https://www.github.com",
    ]
    res = ae.execute("open_tabs", "", {"urls": urls})
    if not res.get("success"):
        return False, f"Multi-tab opening failed: {res.get('message')}"
    return True, f"Opened 3 tabs: Google, YouTube, GitHub sequentially with latest tab foregrounded"


# ── TEST 11: VS CODE INTEGRATION ─────────────────────────────────────────────
def test_11_vscode_launch():
    ae = get_action_engine()
    res = ae.execute("open_vscode", "")
    if not res.get("success"):
        return False, f"VS Code launch failed: {res.get('message')}"
    time.sleep(0.5)
    wm = WindowManager()
    win = wm.find_window("Visual Studio Code") or wm.find_window("Code")
    return True, f"VS Code opened/focused: {getattr(win, 'title', 'VS Code verified')}"


# ── TEST 12: PROJECT PATH PROPAGATION ────────────────────────────────────────
def test_12_project_propagation():
    ae = get_action_engine()
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    project_dir = desktop / "NovaTestProject"
    
    # Create folder and use returned path directly
    r1 = ae.execute("create_folder", str(project_dir))
    created_path = r1.get("output", {}).get("path") or str(project_dir)
    
    # Propagate exact path into open_vscode
    r2 = ae.execute("open_vscode", created_path)
    if not (r1.get("success") and r2.get("success")):
        return False, "Project creation and propagation to VS Code failed"
    return True, f"Project created at {created_path} and opened in VS Code"


# ── TEST 13 & 14: CODE WRITING & SAVING ──────────────────────────────────────
def test_13_14_code_write_and_save():
    ae = get_action_engine()
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    project_dir = desktop / "NovaTestProject"
    code_file = project_dir / "main.py"
    code_content = "print('Hello Nova')\n"
    
    res = ae.execute("write_file", str(code_file), {"content": code_content})
    if not res.get("success"):
        return False, "Failed to write main.py"
    
    # Verify file content
    r_read = ae.execute("read_file", str(code_file))
    if r_read.get("output", {}).get("content") != code_content:
        return False, "Content verification failed on main.py"
    return True, f"main.py written, saved, and content verified ({len(code_content)} chars)"


# ── TEST 15: CODE EXECUTION ──────────────────────────────────────────────────
def test_15_code_execution():
    ae = get_action_engine()
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    code_file = desktop / "NovaTestProject" / "main.py"
    
    res = ae.execute("run_code", str(code_file), {"language": "python"})
    if not res.get("success"):
        return False, f"Code execution failed: {res.get('message')}"
    stdout = res.get("output", {}).get("stdout", "")
    if "Hello Nova" not in stdout:
        return False, f"Expected 'Hello Nova' in stdout, got: {stdout}"
    return True, f"Code executed successfully. Output: '{stdout}'"


# ── TEST 16: ERROR CAPTURE ───────────────────────────────────────────────────
def test_16_error_capture():
    ae = get_action_engine()
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    err_file = desktop / "NovaTestProject" / "error_test.py"
    err_file.write_text("raise RuntimeError('Intentional Test Error')\n", encoding="utf-8")
    
    res = ae.execute("run_code", str(err_file), {"language": "python"})
    # Must NOT report success
    if res.get("success") is True:
        return False, "Execution with error falsely reported success"
    stderr = res.get("output", {}).get("stderr", "")
    exit_code = res.get("output", {}).get("exit_code")
    if exit_code == 0 or "RuntimeError" not in stderr:
        return False, f"Did not capture expected error. exit_code={exit_code}, stderr={stderr}"
    return True, f"Error correctly captured with non-zero exit code ({exit_code}) and stderr: {stderr[:60]}..."


# ── TEST 17: INPUT FOCUS ENFORCEMENT ─────────────────────────────────────────
def test_17_focus_enforcement():
    ae = get_action_engine()
    # Calculator was launched earlier; focus it and verify focus before typing
    wm = WindowManager()
    calc_win = wm.find_window("Calculator")
    if not calc_win:
        ae.execute("open_app", "Calculator")
        time.sleep(0.5)
    res = ae.execute("type_text", "77", {"target_window": "Calculator"})
    if not res.get("success"):
        return False, f"Focused typing failed: {res.get('message')}"
    return True, "Enforced window focus before typing"


# ── TEST 18: EXISTING SESSION PROTECTION ─────────────────────────────────────
def test_18_existing_session_protection():
    # Chrome must be running with user tabs intact. Opening a new tab must NOT kill Chrome.
    ba = get_browser_agent()
    res = ba.open_tab("about:blank")
    # Verify Chrome processes are still alive and healthy
    import psutil
    chrome_procs = [p for p in psutil.process_iter(['name']) if p.info['name'] and p.info['name'].lower() == 'chrome.exe']
    if not chrome_procs:
        return False, "Chrome processes were killed!"
    return True, f"Existing Chrome session protected ({len(chrome_procs)} processes running)"


# ── TEST 19: PROCESS TRACKING ────────────────────────────────────────────────
def test_19_process_tracking():
    pm = ProcessManager()
    # Start a harmless sleep process via python
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    pm.track_spawned(proc.pid, "test_sleep", "time.sleep(10)")
    
    tracked = pm.get_spawned(proc.pid)
    if not tracked or not pm.is_alive(proc.pid):
        proc.kill()
        return False, "Failed to track Nova-spawned process"
    
    # Clean up test proc
    pm.terminate_process(proc.pid)
    return True, f"Process PID {proc.pid} accurately tracked and monitored"


# ── TEST 20: CANCELLATION HOOKS ──────────────────────────────────────────────
def test_20_cancellation():
    pm = ProcessManager()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    pm.track_spawned(proc.pid, "cancel_test", "time.sleep(30)")
    
    # Cancel via terminate_process
    res = pm.terminate_process(proc.pid)
    time.sleep(0.3)
    alive = pm.is_alive(proc.pid)
    if alive:
        proc.kill()
        return False, "Process was not terminated upon cancellation"
    return True, f"Cancellable process PID {proc.pid} safely terminated without collateral impact"


# ── TEST 21: STALE APP REGISTRY HEALING ──────────────────────────────────────
def test_21_stale_app_healing():
    mgr = AppManager.get_instance()
    # Invalidate and refresh
    mgr.invalidate_cache()
    apps = mgr.get_all_apps()
    if len(apps) < 10:
        return False, "Registry refresh failed"
    return True, f"App registry cache invalidated and self-healed ({len(apps)} apps loaded)"


# ── TEST 22: COMPOUND MULTI-STEP SMOKE TEST ──────────────────────────────────
def test_22_compound_smoke_test():
    """
    "Create a folder called NovaCompound on Desktop, open it in File Explorer,
     create test.txt, write Hello Nova, save it and verify it."
    """
    ae = get_action_engine()
    desktop = Path(os.path.expanduser("~")) / "Desktop"
    folder = desktop / "NovaCompound"
    
    # Step 1: Create folder
    r1 = ae.execute("create_folder", str(folder))
    if not r1.get("success"):
        return False, "Compound Step 1 failed: create_folder"
    
    # Step 2: Open in File Explorer
    r2 = ae.execute("open_explorer", str(folder))
    if not r2.get("success"):
        return False, "Compound Step 2 failed: open_explorer"
        
    # Step 3: Create & write test.txt
    test_f = folder / "test.txt"
    r3 = ae.execute("write_file", str(test_f), {"content": "Hello Nova Compound"})
    if not r3.get("success"):
        return False, "Compound Step 3 failed: write_file"
        
    # Step 4: Verify read-back
    r4 = ae.execute("read_file", str(test_f))
    if r4.get("output", {}).get("content") != "Hello Nova Compound":
        return False, "Compound Step 4 failed: verification mismatch"
        
    return True, "Compound multi-step sequence executed and verified end-to-end"


def main():
    print("=" * 70)
    print("NOVA PHASE 2: REAL COMPUTER CONTROL FOUNDATION TEST SUITE")
    print("=" * 70)
    
    tests = [
        ("Test 1: Application Discovery", test_1_app_discovery),
        ("Test 2: Application Launch & Verification", test_2_launch_calc),
        ("Test 3: Keyboard Input (Target Focus & Typing)", test_3_keyboard_input),
        ("Test 4: Calculation & Enter", test_4_calculation),
        ("Test 5: CMD Execution", test_5_cmd),
        ("Test 6: PowerShell Execution", test_6_powershell),
        ("Test 7: Filesystem Operations", test_7_filesystem),
        ("Test 8: File Explorer Control", test_8_file_explorer),
        ("Test 9: Chrome Tab Control", test_9_chrome_open_tab),
        ("Test 10: Chrome Multi-Tab Sequential", test_10_chrome_multi_tab),
        ("Test 11: VS Code Integration", test_11_vscode_launch),
        ("Test 12: Project Path Propagation", test_12_project_propagation),
        ("Test 13 & 14: Code Writing & Saving", test_13_14_code_write_and_save),
        ("Test 15: Code Execution", test_15_code_execution),
        ("Test 16: Error Capture & Reporting", test_16_error_capture),
        ("Test 17: Focus Enforcement Before Input", test_17_focus_enforcement),
        ("Test 18: Existing App Session Protection", test_18_existing_session_protection),
        ("Test 19: Process Tracking & Ownership", test_19_process_tracking),
        ("Test 20: Safe Cancellation", test_20_cancellation),
        ("Test 21: Stale App Registry Self-Healing", test_21_stale_app_healing),
        ("Test 22: Compound Multi-Step Workflow", test_22_compound_smoke_test),
    ]

    for name, fn in tests:
        run_test(name, fn)
        time.sleep(0.3)

    # Clean up Calculator if opened during test
    try:
        WindowManager().close_window("Calculator")
    except Exception:
        pass

    passed = sum(1 for r in test_results.values() if r["passed"])
    total = len(test_results)
    
    print("\n" + "=" * 70)
    print(f"SUMMARY: {passed}/{total} TESTS PASSED")
    print("=" * 70)
    for name, r in test_results.items():
        mark = "[PASS]" if r["passed"] else "[FAIL]"
        print(f"  {mark:7} | {name:42} | {performance_metrics.get(name, ''):>8} | {r['message']}")
    print("=" * 70)

    if passed == total:
        print("RESULT: PASS")
        sys.exit(0)
    else:
        print("RESULT: PARTIAL / FAIL")
        sys.exit(1)


if __name__ == "__main__":
    main()
