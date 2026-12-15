"""
Test routing and execution of required core commands:
1. YouTube kholo
2. Jethalal funny episodes search karo
3. Pehla wala kholo
4. Pause
5. Notepad kholo aur Meeting 5 PM type karo
6. Desktop par CD folder banao, usko VS Code me kholo aur Python calculator banao, run karo aur test karo.
"""

import sys
import os
import json
from pathlib import Path

# Fix stdout encoding for Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

backend_dir = Path(__file__).parent
os.chdir(backend_dir)

from dotenv import load_dotenv
load_dotenv(backend_dir / ".env", override=True)

from modules.nova_router import get_nova_router

router = get_nova_router()
session_id = "test_audit_session"

commands = [
    "YouTube kholo",
    "Jethalal funny episodes search karo",
    "Pehla wala kholo",
    "Pause",
    "Notepad kholo aur Meeting 5 PM type karo",
    "Desktop par CD folder banao, usko VS Code me kholo aur Python calculator banao, run karo aur test karo.",
]

print("=== TESTING CORE USER COMMAND ROUTING ===")

for cmd in commands:
    res = router.route(cmd, session_id=session_id)
    intent = res.get("intent")
    action = res.get("action")
    target = res.get("target")
    speak = res.get("speak")
    print(f"\n[CMD] '{cmd}'")
    print(f"      intent: {intent} | action: {action} | target: {target}")
    print(f"      speak: {speak}")
    if res.get("result"):
        r = res["result"]
        print(f"      result success: {r.get('success') if isinstance(r, dict) else r}")
