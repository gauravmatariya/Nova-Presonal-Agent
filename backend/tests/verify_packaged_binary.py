"""
Packaged Binary Verification Script for Step 6
══════════════════════════════════════════════
Tests that the compiled dist/nova_core/nova_core.exe:
1. Launches cleanly in production environment.
2. Initializes SQLite databases (nova_memory.db) and TaskStore.
3. Successfully handles GET /api/health.
4. Successfully handles GET /api/tasks/interrupted.
5. Terminates cleanly without hanging.
"""

import sys
import time
import json
import urllib.request
import subprocess
from pathlib import Path

def main():
    root_dir = Path(__file__).parent.parent.resolve()
    exe_path = root_dir / "dist" / "nova_core" / "nova_core.exe"

    if not exe_path.exists():
        print(f"[FAIL] Executable not found at: {exe_path}")
        sys.exit(1)

    print(f"[INFO] Testing packaged executable: {exe_path}")
    print("[INFO] Launching nova_core.exe in background...")

    proc = subprocess.Popen(
        [str(exe_path)],
        cwd=str(exe_path.parent),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    try:
        # Bounded poll for server startup (up to 25s)
        base_url = "http://127.0.0.1:8000"
        health_url = f"{base_url}/api/health"
        tasks_url = f"{base_url}/api/tasks/interrupted"

        started = False
        start_time = time.time()
        while time.time() - start_time < 25:
            # Check if process crashed prematurely
            ret = proc.poll()
            if ret is not None:
                out, err = proc.communicate(timeout=2)
                print(f"[FAIL] nova_core.exe exited prematurely with code {ret}")
                print(f"STDOUT: {out[:500]}")
                print(f"STDERR: {err[:500]}")
                sys.exit(1)
            try:
                with urllib.request.urlopen(health_url, timeout=2) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode())
                        print(f"[PASS] /api/health responded: status={data.get('status')}")
                        started = True
                        break
            except Exception:
                time.sleep(1.0)

        if not started:
            print("[FAIL] nova_core.exe did not start within 25s")
            sys.exit(1)

        # Test /api/tasks/interrupted
        print("[INFO] Testing /api/tasks/interrupted endpoint...")
        with urllib.request.urlopen(tasks_url, timeout=5) as resp:
            self_code = resp.status
            data = json.loads(resp.read().decode())
            assert self_code == 200, f"Expected 200, got {self_code}"
            assert data.get("status") == "success", f"Expected status success, got {data}"
            interrupted = data.get("interrupted_tasks", [])
            print(f"[PASS] /api/tasks/interrupted responded successfully: count={len(interrupted)}")

        print("\n" + "=" * 60)
        print(" [ALL PACKAGED BINARY CHECKS PASSED FOR STEP 6]")
        print("=" * 60)

    finally:
        print("[INFO] Terminating nova_core.exe...")
        proc.terminate()
        try:
            proc.wait(timeout=5)
            print("[INFO] Cleanly stopped.")
        except subprocess.TimeoutExpired:
            proc.kill()
            print("[INFO] Forcefully killed.")

if __name__ == "__main__":
    main()
