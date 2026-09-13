"""
NOVA Conversational Memory & Context Continuity Verification Suite
Tests 1 through 8 according to Section 37 of Specification.
"""

import sys
import os
import time

# Ensure backend root is in sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from modules.nova_context_engine import get_target_memory, ActiveContext
from modules.nova_conversation_engine import get_conversation_engine
from modules.nova_router import get_nova_router
from modules.nova_task_resume_engine import save_task_episode, get_resume_engine


def test_1_continuation_banao():
    print("\n" + "="*60)
    print("TEST 1: 'Coffee website bana.' -> 'Banao.'")
    print("="*60)
    router = get_nova_router()
    tm = get_target_memory()
    sess = "test1_sess"

    # Turn 1: User requests coffee website
    r1 = router.route("Coffee website bana", session_id=sess)
    print(f"Turn 1 routed -> intent: {r1.get('intent')}, goal: {r1.get('goal')}")
    assert r1.get("intent") == "multi_step", f"Expected multi_step, got {r1.get('intent')}"
    assert "coffee" in (r1.get("goal") or "").lower(), f"Goal should mention coffee: {r1.get('goal')}"

    # Turn 2: User says short follow-up "Banao."
    r2 = router.route("Banao.", session_id=sess)
    print(f"Turn 2 routed -> intent: {r2.get('intent')}, goal: {r2.get('goal')}")
    assert r2.get("intent") == "multi_step", f"Expected multi_step, got {r2.get('intent')}"
    assert "coffee" in (r2.get("goal") or "").lower(), f"Follow-up 'Banao' must resolve to coffee website: {r2.get('goal')}"
    print(">>> TEST 1 PASSED: 'Banao' cleanly resolved to active coffee goal without asking 'Kya banao?'.")


def test_2_requirement_accumulation():
    print("\n" + "="*60)
    print("TEST 2: Requirement Accumulation (Coffee -> Dark theme -> Responsive -> Banao)")
    print("="*60)
    router = get_nova_router()
    tm = get_target_memory()
    sess = "test2_sess"

    # 1. Goal
    r1 = router.route("Coffee website bana", session_id=sess)
    print(f"Turn 1 -> {r1.get('intent')}: {r1.get('goal')}")

    # 2. Add requirement 1
    r2 = router.route("Dark theme rakhna", session_id=sess)
    print(f"Turn 2 -> {r2.get('intent')}: {r2.get('speak')}")
    assert r2.get("intent") in ("chat", "workspace_task"), f"Expected conversational acknowledgment, got {r2.get('intent')}"

    # 3. Add requirement 2
    r3 = router.route("Responsive bhi hona chahiye", session_id=sess)
    print(f"Turn 3 -> {r3.get('intent')}: {r3.get('speak')}")
    assert r3.get("intent") in ("chat", "workspace_task"), f"Expected conversational acknowledgment, got {r3.get('intent')}"

    # Verify requirements inside ActiveContext
    actx = tm.get_active_context(sess)
    print(f"ActiveContext requirements: {actx.requirements}")
    assert any("dark theme" in req.lower() for req in actx.requirements), "Missing dark theme in requirements"
    assert any("responsive" in req.lower() for req in actx.requirements), "Missing responsive in requirements"

    # 4. Trigger continuation "Banao"
    r4 = router.route("Banao.", session_id=sess)
    print(f"Turn 4 -> {r4.get('intent')}: {r4.get('goal')}")
    assert r4.get("intent") == "multi_step"
    goal_str = r4.get("goal", "").lower()
    assert "coffee" in goal_str, f"Goal must retain coffee: {goal_str}"
    assert "dark theme" in goal_str, f"Goal must retain dark theme: {goal_str}"
    assert "responsive" in goal_str, f"Goal must retain responsive: {goal_str}"
    print(">>> TEST 2 PASSED: All requirements (dark theme + responsive) retained in active goal.")


def test_3_multi_turn_cd_folder():
    print("\n" + "="*60)
    print("TEST 3: Multi-turn 'CD folder banao' -> 'Usko VS Code me kholo' -> 'Usme calculator ka code likho'")
    print("="*60)
    router = get_nova_router()
    tm = get_target_memory()
    sess = "test3_sess"

    # Turn 1: CD folder banao
    r1 = router.route("Desktop par CD folder banao", session_id=sess)
    print(f"Turn 1 -> {r1.get('intent')}: {r1.get('goal')}")
    assert r1.get("intent") == "multi_step"

    # Simulate registered folder target in TargetMemory as would happen during execution
    actx = tm.get_active_context(sess)
    actx.current_folder = "C:\\Users\\gaura\\Desktop\\CD"
    actx.current_target = "C:\\Users\\gaura\\Desktop\\CD"
    actx.current_project = "CD"
    tm.register_target("folder", "Explorer", resource_path="C:\\Users\\gaura\\Desktop\\CD", ownership=sess)

    # Turn 2: Usko VS Code me kholo
    r2 = router.route("Usko VS Code me kholo", session_id=sess)
    print(f"Turn 2 -> {r2.get('intent')}: target={r2.get('target')}")
    assert r2.get("intent") in ("os_task", "multi_step")
    target_str = str(r2.get("target", ""))
    assert "CD" in target_str or "Desktop" in target_str, f"'Usko' should resolve to CD folder: {target_str}"

    # Turn 3: Usme calculator ka code likho
    r3 = router.route("Usme calculator ka code likho", session_id=sess)
    print(f"Turn 3 -> {r3.get('intent')}: goal/target={r3.get('goal') or r3.get('target')}")
    assert r3.get("intent") in ("multi_step", "workspace_task")
    res_str = str(r3.get("goal") or r3.get("target") or "")
    assert "CD" in res_str and "calculator" in res_str, f"'Usme' should resolve to CD folder with calculator: {res_str}"
    print(">>> TEST 3 PASSED: Chain maintained across folder creation, VS Code opening, and code generation.")


def test_4_action_chain_run_fix_test():
    print("\n" + "="*60)
    print("TEST 4: Action Chain ('Python calculator banao' -> 'Run karo' -> 'Error fix karo' -> 'Ab test karo')")
    print("="*60)
    router = get_nova_router()
    tm = get_target_memory()
    sess = "test4_sess"

    # 1. Goal
    r1 = router.route("Python calculator banao", session_id=sess)
    print(f"Turn 1 -> {r1.get('intent')}: {r1.get('goal')}")
    assert r1.get("intent") == "multi_step"

    # Simulate active project
    actx = tm.get_active_context(sess)
    actx.current_project = "calculator.py"
    actx.current_file = "calculator.py"

    # 2. Run karo
    r2 = router.route("Run karo", session_id=sess)
    print(f"Turn 2 -> {r2.get('intent')}: {r2.get('goal') or r2.get('target')}")
    assert r2.get("intent") == "multi_step"
    assert "calculator.py" in str(r2.get("goal") or r2.get("target")), f"Should target calculator.py: {r2}"

    # 3. Error fix karo
    r3 = router.route("Error fix karo", session_id=sess)
    print(f"Turn 3 -> {r3.get('intent')}: {r3.get('goal') or r3.get('target')}")
    assert r3.get("intent") == "multi_step"
    assert "calculator.py" in str(r3.get("goal") or r3.get("target")), f"Should fix error in calculator.py: {r3}"

    # 4. Ab test karo
    r4 = router.route("Ab test karo", session_id=sess)
    print(f"Turn 4 -> {r4.get('intent')}: {r4.get('goal') or r4.get('target')}")
    assert r4.get("intent") == "multi_step"
    assert "calculator.py" in str(r4.get("goal") or r4.get("target")), f"Should test calculator.py: {r4}"
    print(">>> TEST 4 PASSED: Action chain maintained for run, fix, and test on same active target.")


def test_5_task_interruption_and_resumption():
    print("\n" + "="*60)
    print("TEST 5: Task Interruption & Resumption (Task A -> Bluetooth interruption -> 'Coffee wala continue karo')")
    print("="*60)
    router = get_nova_router()
    tm = get_target_memory()
    sess = "test5_sess"

    # 1. Start Coffee Website
    r1 = router.route("Coffee website banao", session_id=sess)
    print(f"Task A started -> {r1.get('intent')}: {r1.get('goal')}")

    # 2. Interruption: user asks about Bluetooth
    r2 = router.route("Waise Bluetooth on hai?", session_id=sess)
    print(f"Interruption -> intent: {r2.get('intent')}, speak: {r2.get('speak')}")
    assert r2.get("intent") == "system_control_task", f"Expected system_control_task, got {r2.get('intent')}"

    # Check that coffee task is paused in ActiveContext
    actx = tm.get_active_context(sess)
    print(f"Paused tasks: {list(actx.paused_tasks.keys())}")
    assert any("coffee" in k.lower() for k in actx.paused_tasks), "Coffee task should be paused safely"

    # 3. Resume: user says "Coffee wala continue karo"
    r3 = router.route("Coffee wala continue karo", session_id=sess)
    print(f"Resumption -> intent: {r3.get('intent')}, goal: {r3.get('goal')}")
    assert r3.get("intent") == "multi_step"
    assert "coffee" in (r3.get("goal") or "").lower(), f"Expected resumed coffee task, got {r3.get('goal')}"
    print(">>> TEST 5 PASSED: Interruption handled cleanly without losing Task A, resumed accurately.")


def test_6_restart_continuation():
    print("\n" + "="*60)
    print("TEST 6: Nova Restart / Episodic Resume ('Continue')")
    print("="*60)
    # Simulate an incomplete episode saved before restart
    episode_id = f"ep_{int(time.time())}"
    save_task_episode(
        goal="Personal finance dashboard website",
        task_name="Finance Dashboard",
        status="PARTIAL",
        domain="CODE",
        project_path="C:\\Users\\gaura\\Projects\\FinanceApp",
        files_created=["index.html", "app.js"],
        result_summary="PARTIAL",
        known_issues=[],
        unfinished_steps=["Add charts and export"],
        verification_status="PARTIAL",
        session_id="prev_session",
        episode_id=episode_id,
    )

    # In fresh session, user says "Continue"
    router = get_nova_router()
    sess = f"fresh_sess_{int(time.time())}"
    
    # Check episodic resume
    resume_engine = get_resume_engine()
    ep = resume_engine.find_episode("Continue", {})
    assert ep is not None, "Failed to find previous incomplete episode"
    print(f"Found saved episode from store: task='{ep.task_name}', goal='{ep.goal}', status={ep.status}")

    r = router.route(f"{ep.task_name} continue karo", session_id=sess)
    print(f"Fresh session resume -> intent: {r.get('intent')}, goal: {r.get('goal')}")
    assert r.get("intent") == "multi_step"
    assert "finance" in (r.get("goal") or "").lower() or "dashboard" in (r.get("goal") or "").lower()
    print(">>> TEST 6 PASSED: Incomplete task persisted across sessions and resumed with high confidence.")


def test_7_historical_session_reference():
    print("\n" + "="*60)
    print("TEST 7: Historical Session Reference ('Kal jo coffee website banayi thi...')")
    print("="*60)
    # Save a past task
    save_task_episode(
        goal="Organic Coffee Roasters ecommerce landing page",
        task_name="Coffee Roasters Landing",
        status="SUCCESS",
        domain="CODE",
        project_path="C:\\Users\\gaura\\Desktop\\CoffeeWeb",
        files_created=["index.html", "style.css"],
        result_summary="SUCCESS",
        known_issues=[],
        unfinished_steps=[],
        verification_status="VERIFIED_SUCCESS",
        session_id="past_session_yesterday",
        episode_id="ep_coffee_yesterday",
    )

    # In new session: "Kal coffee website banayi thi, uska hero section change karo"
    router = get_nova_router()
    sess = "sess_day_after"
    r = router.route("Kal coffee website banayi thi uska hero section change karo", session_id=sess)
    print(f"Historical query -> intent: {r.get('intent')}, goal: {r.get('goal')}")
    assert r.get("intent") == "multi_step"
    assert "coffee" in (r.get("goal") or "").lower()
    print(">>> TEST 7 PASSED: Historical task referenced and resolved into new modification goal.")


def test_8_requirement_correction():
    print("\n" + "="*60)
    print("TEST 8: Requirement Correction ('Blue theme rakho' -> 'Nahi black karo' -> 'Continue')")
    print("="*60)
    router = get_nova_router()
    tm = get_target_memory()
    sess = "test8_sess"

    # 1. Goal
    router.route("Portfolio website banao", session_id=sess)

    # 2. User says "Blue theme rakho"
    router.route("Blue theme rakho", session_id=sess)
    actx = tm.get_active_context(sess)
    print(f"Requirements before correction: {actx.requirements}")
    assert any("blue" in r.lower() for r in actx.requirements)

    # 3. User corrects: "Nahi black karo"
    r_corr = router.route("Nahi black karo", session_id=sess)
    print(f"Correction turn -> {r_corr.get('intent')}: {r_corr.get('speak')}")
    actx = tm.get_active_context(sess)
    print(f"Requirements after correction: {actx.requirements}")
    assert any("black" in r.lower() for r in actx.requirements), "Black must be in requirements"
    assert not any("blue" in r.lower() for r in actx.requirements), "Blue must be removed from requirements"

    # 4. Continue
    r_cont = router.route("Banao", session_id=sess)
    print(f"Final continue -> {r_cont.get('intent')}: {r_cont.get('goal')}")
    assert "black" in r_cont.get("goal", "").lower()
    assert "blue" not in r_cont.get("goal", "").lower()
    print(">>> TEST 8 PASSED: Correction successfully replaced old requirement with new one.")


if __name__ == "__main__":
    print("\n" + "#"*60)
    print("STARTING NOVA CONVERSATIONAL MEMORY & CONTINUITY TEST SUITE")
    print("#"*60)

    test_1_continuation_banao()
    test_2_requirement_accumulation()
    test_3_multi_turn_cd_folder()
    test_4_action_chain_run_fix_test()
    test_5_task_interruption_and_resumption()
    test_6_restart_continuation()
    test_7_historical_session_reference()
    test_8_requirement_correction()

    print("\n" + "#"*60)
    print("ALL 8 RUNTIME TESTS PASSED WITH 100% SUCCESS!")
    print("#"*60 + "\n")
