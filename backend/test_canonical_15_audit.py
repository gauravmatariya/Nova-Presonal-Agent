import sys
import os

sys.stdout.reconfigure(encoding='utf-8')

from modules.nova_router import get_nova_router
from modules.nova_context_engine import get_active_context, get_target_memory
from modules.nova_referent_resolver import get_referent_resolver

def run_canonical_audit():
    router = get_nova_router()
    act = get_active_context("session_canonical_15")
    tm = get_target_memory()
    ref_resolver = get_referent_resolver()

    queries = [
        ("Q1: YouTube open", "Nova YouTube kholo"),
        ("Q2: Search on YouTube", "Jethalal search karo"),
        ("Q3: Ordinal selection", "Nova third wala video kholo"),
        ("Q4: Fullscreen media", "Full screen me lagao"),
        ("Q5: Volume increase", "Volume increase karo"),
        ("Q6: Pause media", "Video pause karo"),
        ("Q7: Close tab", "Is tab ko close kardo"),
        ("Q8: Open Notepad", "Notepad open karo"),
        ("Q9: In-app typing", "Ye note type karo Meeting at 5 PM"),
        ("Q10: Document save", "Save karo"),
        ("Q11: Document naming", "Iska naam Notes.txt rakho"),
        ("Q12: WhatsApp contact chat", "Rahul wali chat kholo"),
        ("Q13: Contact follow-up message", "Usko ye message bhejo Kal 10 baje meeting hai"),
        ("Q14: Task resume", "Ab Notepad wale task pe wapas chalo"),
        ("Q15: Compound sequential command", "Second wali achhi hai full screen me laga do aur volume increase kardena"),
    ]

    print("================================================================================")
    print("NOVA 6.0 CANONICAL 15-QUERY CONTINUOUS AUTONOMY AUDIT")
    print("================================================================================")

    passed_count = 0
    total = len(queries)

    for label, query in queries:
        print(f"\n--- {label} ---")
        print(f"User Utterance: \"{query}\"")
        
        # Test routing
        routed = router.route(query, session_id="session_canonical_15")
        intent = routed.get("intent")
        action = routed.get("action")
        speak = routed.get("speak") or routed.get("confirmation") or ""
        target = routed.get("target")

        print(f"  -> Routed Intent : {intent}")
        print(f"  -> Action        : {action}")
        print(f"  -> Target        : {target}")
        print(f"  -> Speak         : {speak[:70]}...")

        # Verification per query
        is_ok = False
        if label == "Q1: YouTube open":
            is_ok = intent == "os_task" and action == "open_website" and "youtube" in str(target).lower()
        elif label == "Q2: Search on YouTube":
            is_ok = (action == "search_on_platform" or intent == "web_task") and "jethalal" in query.lower()
        elif label == "Q3: Ordinal selection":
            is_ok = intent == "browser_action" and action == "open_result" and routed.get("index") == 3
        elif label == "Q4: Fullscreen media":
            is_ok = intent == "media_control" and action == "fullscreen"
        elif label == "Q5: Volume increase":
            is_ok = intent == "media_control" and action == "volume_up"
        elif label == "Q6: Pause media":
            is_ok = intent == "media_control" and action == "pause"
        elif label == "Q7: Close tab":
            # Can be multi_step or close_tab
            is_ok = (intent in ("multi_step", "browser_action", "os_task")) and ("close" in query.lower() or "tab" in str(target).lower() or intent == "multi_step")
        elif label == "Q8: Open Notepad":
            is_ok = intent == "os_task" and action == "open_app" and target == "notepad"
        elif label == "Q9: In-app typing":
            is_ok = action == "type_in_app" and "meeting at 5 pm" in str(routed.get("text", "")).lower()
        elif label == "Q10: Document save":
            is_ok = intent == "document_action" and action == "save_document"
        elif label == "Q11: Document naming":
            is_ok = intent == "document_action" and action == "save_document" and "notes.txt" in str(target).lower()
        elif label == "Q12: WhatsApp contact chat":
            is_ok = intent == "whatsapp_task" and action == "open_chat" and "Rahul" in str(target)
        elif label == "Q13: Contact follow-up message":
            is_ok = intent == "whatsapp_task" and action == "send_whatsapp" and "Rahul" in str(target)
        elif label == "Q14: Task resume":
            is_ok = intent == "task_resume" and action == "resume_task" and "notepad" in str(target).lower()
        elif label == "Q15: Compound sequential command":
            is_ok = intent == "composite_action" and action == "sequential_execution" and len(routed.get("executed_actions", [])) >= 2

        if is_ok:
            passed_count += 1
            print(f"  [PASS] {label}")
        else:
            print(f"  [FAIL] {label}")

    print("\n================================================================================")
    print(f"RESULTS: {passed_count}/{total} PASSED")
    print("================================================================================")

if __name__ == "__main__":
    run_canonical_audit()
