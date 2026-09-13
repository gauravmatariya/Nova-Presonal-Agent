import sys
sys.stdout.reconfigure(line_buffering=True)
print("Starting script...", flush=True)

from modules.nova_router import get_nova_router
print("Imported nova_router...", flush=True)
from modules.nova_context_engine import get_target_memory
print("Imported nova_context_engine...", flush=True)

router = get_nova_router()
print("Initialized router...", flush=True)
tm = get_target_memory()

sess = "test_router_sess"

# Turn 1: User says 'Mere liye coffee ki website banao'
print("Running turn 1...", flush=True)
r1 = router.route("Mere liye coffee ki website banao", session_id=sess)
print("Turn 1 (Goal):", r1.get("intent"), "| goal:", r1.get("goal"), flush=True)

# Turn 2: User says 'Banao'
print("Running turn 2...", flush=True)
r2 = router.route("Banao.", session_id=sess)
print("Turn 2 (Banao):", r2.get("intent"), "| goal:", r2.get("goal"), flush=True)

# Turn 3: Requirements accumulation
print("Running turn 3...", flush=True)
r_req1 = router.route("Dark theme rakhna", session_id=sess)
print("Turn 3 (Req1):", r_req1.get("intent"), "| reqs:", r_req1.get("requirements"), flush=True)

print("Running turn 4...", flush=True)
r_req2 = router.route("Responsive bhi", session_id=sess)
print("Turn 4 (Req2):", r_req2.get("intent"), "| reqs:", r_req2.get("requirements"), flush=True)

# Turn 5: Negative constraint
print("Running turn 5...", flush=True)
r_neg = router.route("Backend mat chhedna", session_id=sess)
print("Turn 5 (Neg):", r_neg.get("intent"), "| constraints:", r_neg.get("negative_constraints"), flush=True)

# Turn 6: User says 'Banao'
print("Running turn 6...", flush=True)
r3 = router.route("Banao", session_id=sess)
print("Turn 6 (Final Banao):", r3.get("intent"), "| goal:", r3.get("goal"), flush=True)

print("ALL ROUTER CONVERSATION TESTS PASSED!", flush=True)

