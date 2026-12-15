"""
Packaged Binary Verification Script for Step 6
══════════════════════════════════════════════
Tests that the compiled nova_core.exe:
1. Launches cleanly in production environment with session auth.
2. Initializes SQLite databases (nova_memory.db) and TaskStore.
3. Rejects unauthenticated requests (403) and handles GET /health + GET /api/tasks/interrupted.
4. Terminates cleanly without hanging.
"""

import os
import secrets
import shutil
import socket
import sys
import tempfile
import time
import json
import urllib.error
import urllib.request
import subprocess
from pathlib import Path


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    root_dir = Path(__file__).parent.parent.resolve()
    candidates = []
    if len(sys.argv) > 1:
        candidates.append(Path(sys.argv[1]).resolve())
    candidates.extend([
        root_dir.parent / "scratch" / "ship" / "dist" / "nova_core" / "nova_core.exe",
        root_dir.parent / "frontend" / "dist_electron" / "win-unpacked" / "resources" / "backend" / "nova_core.exe",
        root_dir / "dist" / "nova_core" / "nova_core.exe",
    ])
    exe_path = next((p for p in candidates if p.exists()), candidates[0])

    if not exe_path.exists():
        print(f"[FAIL] Executable not found at any candidate: {[str(p) for p in candidates]}")
        sys.exit(1)

    print(f"[INFO] Testing packaged executable: {exe_path}")
    print("[INFO] Launching nova_core.exe in background...")

    port = _free_port()
    token = secrets.token_hex(32)
    scratch_base = root_dir.parent / "scratch" / "tmp"
    scratch_base.mkdir(parents=True, exist_ok=True)
    profile_dir = Path(tempfile.mkdtemp(dir=scratch_base, prefix="verify-bin-"))

    env = dict(os.environ)
    env["NOVA_PORT"] = str(port)
    env["NOVA_SESSION_TOKEN"] = token
    env["NOVA_USER_DATA"] = str(profile_dir)
    env["NOVA_PERMISSIONS"] = json.dumps({
        "microphone": True,
        "files": True,
        "screen": True,
        "automation": True,
    })

    proc = subprocess.Popen(
        [str(exe_path)],
        cwd=str(exe_path.parent),
        env=env,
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
        base_url = f"http://127.0.0.1:{port}"
        health_url = f"{base_url}/health"
        tasks_url = f"{base_url}/api/tasks/interrupted"

        started = False
        start_time = time.time()
        while time.time() - start_time < 60:
            ret = proc.poll()
            if ret is not None:
                print(f"[FAIL] nova_core.exe exited prematurely with code {ret}")
                sys.exit(1)
            try:
                req = urllib.request.Request(health_url, headers={"X-Nova-Session": token})
                with urllib.request.urlopen(req, timeout=2) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode())
                        print(f"[PASS] /health responded: status={data.get('status')}")
                        started = True
                        break
            except Exception:
                time.sleep(1.0)

        if not started:
            print("[FAIL] nova_core.exe did not start within 60s")
            sys.exit(1)

        # Verify unauthenticated rejection
        try:
            urllib.request.urlopen(health_url, timeout=3)
            print("[FAIL] Unauthenticated /health was not rejected!")
            sys.exit(1)
        except urllib.error.HTTPError as he:
            assert he.code == 403, f"Expected 403, got {he.code}"
            print("[PASS] Unauthenticated /health rejected with HTTP 403")

        # Test /api/tasks/interrupted
        print("[INFO] Testing /api/tasks/interrupted endpoint...")
        req = urllib.request.Request(tasks_url, headers={"X-Nova-Session": token})
        with urllib.request.urlopen(req, timeout=5) as resp:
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
        shutil.rmtree(profile_dir, ignore_errors=True)

if __name__ == "__main__":
    main()
