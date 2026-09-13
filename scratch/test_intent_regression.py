"""
test_intent_regression.py — Verifies User Intent Routing
Ensures:
  1. "Instagram kholo" resolves to Instagram (not Calculator).
  2. "Python me calculator ka code banao" routes to Developer/Code execution (not Calculator app launch).
  3. "Calculator kholo" opens Calculator app.
"""

import sys
import os

# Add backend directory to sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'backend'))
sys.path.insert(0, backend_dir)

from modules.nova_target_resolver import resolve_target, TargetType
from modules.nova_router import _is_creation_or_goal_intent, classify_intent, IntentClass

def test_intent_resolution():
    print("════════════════════════════════════════════════════════════════")
    print(" USER INTENT & TARGET RESOLUTION REGRESSION TEST")
    print("════════════════════════════════════════════════════════════════\n")

    # TEST 1: "Instagram kholo"
    print("[TEST 1] Testing 'Instagram kholo' target resolution...")
    res1 = resolve_target("Instagram kholo")
    print(f"  Entity: {res1.entity}")
    print(f"  Canonical: {res1.canonical_name}")
    print(f"  Resolved Target: {res1.resolved_target}")
    print(f"  Type: {res1.type}")
    assert "instagram" in res1.canonical_name.lower() or "instagram" in res1.resolved_target.lower(), \
        f"Expected Instagram target, got {res1.canonical_name} ({res1.resolved_target})"
    assert "calculator" not in res1.canonical_name.lower(), "REGRESSION: 'Instagram kholo' matched Calculator!"
    print("  ✅ TEST 1 PASSED: 'Instagram kholo' correctly resolves to Instagram (NOT Calculator)\n")

    # TEST 2: "Python me calculator ka code banao"
    print("[TEST 2] Testing 'Python me calculator ka code banao' creation intent...")
    is_creation = _is_creation_or_goal_intent("Python me calculator ka code banao")
    print(f"  is_creation_or_goal_intent: {is_creation}")
    assert is_creation is True, "Expected True: 'Python me calculator ka code banao' is a creation intent!"

    intent = classify_intent("Python me calculator ka code banao")
    print(f"  Classified Intent: {intent}")
    assert intent in (IntentClass.WRITE_CODE, IntentClass.CREATE), \
        f"Expected WRITE_CODE or CREATE, got {intent}"
    assert intent != IntentClass.OPEN_LAUNCH, "REGRESSION: 'Python me calculator ka code banao' was classified as OPEN_LAUNCH!"
    print("  ✅ TEST 2 PASSED: 'Python me calculator ka code banao' recognized as Developer/Code workflow (NOT Calculator app)\n")

    # TEST 3: "calculator kholo" (pure open)
    print("[TEST 3] Testing 'calculator kholo' (pure open)...")
    res3 = resolve_target("calculator kholo")
    print(f"  Canonical: {res3.canonical_name}")
    assert "calculator" in res3.canonical_name.lower() or "calc" in res3.resolved_target.lower(), \
        f"Expected Calculator for 'calculator kholo', got {res3.canonical_name}"
    intent3 = classify_intent("calculator kholo")
    print(f"  Classified Intent: {intent3}")
    assert intent3 == IntentClass.OPEN_LAUNCH, f"Expected OPEN_LAUNCH for 'calculator kholo', got {intent3}"
    print("  ✅ TEST 3 PASSED: 'calculator kholo' opens Calculator\n")

    print("════════════════════════════════════════════════════════════════")
    print(" ALL INTENT REGRESSION TESTS PASSED! (100%)")
    print("════════════════════════════════════════════════════════════════\n")

if __name__ == "__main__":
    test_intent_resolution()
