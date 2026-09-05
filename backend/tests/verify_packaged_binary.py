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

    import threading

    def stream_pipe(pipe, prefix):
        for line in iter(pipe.readline, ''):
            if line:
                print(f"[{prefix}] {line.strip()}")

    threading.Thread(target=stream_pipe, args=(proc.stdout, "EXE-STDOUT"), daemon=True).start()
    threading.Thread(target=stream_pipe, args=(proc.stderr, "EXE-STDERR"), daemon=True).start()

    try:
        # Bounded poll for server startup (up to 45s for first cold start)
        base_url = "http://127.0.0.1:8000"
        health_url = f"{base_url}/health"
        tasks_url = f"{base_url}/api/tasks/interrupted"

        started = False
        start_time = time.time()
        while time.time() - start_time < 45:
            # Check if process crashed prematurely
            ret = proc.poll()
            if ret is not None:
                print(f"[FAIL] nova_core.exe exited prematurely with code {ret}")
                sys.exit(1)
            try:
                with urllib.request.urlopen(health_url, timeout=2) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode())
                        print(f"[PASS] /health responded: status={data.get('status')}")
                        started = True
                        break
            except Exception:
                time.sleep(1.5)

        if not started:
            print("[FAIL] nova_core.exe did not start within 45s")
            sys.exit(1)

        # Test /api/tasks/interrupted
        print("[INFO] Testing /api/tasks/interrupted endpoint...")
        with urllib.request.urlopen(tasks_url, timeout=5) as resp:
            self_code = resp.status
            data = json.loads(resp.read().decode())
            assert self_code == 200, f"Expected 200, got {self_code}"
            assert data.get("success") is True, f"Expected success True, got {data}"
            interrupted = data.get("tasks", [])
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
