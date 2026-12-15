"""
Provider Failure & Compatible Fallback Simulation Test
"""
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from modules.model_router import get_model_router, ProviderHealthState

def test_fallback():
    router = get_model_router()
    router.sync_provider_availability()

    primary_id = "agentsource/explorium-b2b-research"

    # Step 1: Baseline health
    report = router.get_health_report()
    print(f"Initial health of {primary_id}: {report[primary_id]['health']}")

    # Step 2: Record 1 failure -> DEGRADED
    router.record_outcome(primary_id, success=False, error="Simulated 503 Provider Timeout")
    report = router.get_health_report()
    assert report[primary_id]["health"] == ProviderHealthState.DEGRADED.value
    print("Health after 1 failure: DEGRADED [OK]")

    # Step 3: Record 3 failures -> FAILED
    router.record_outcome(primary_id, success=False, error="Simulated 503 Provider Timeout")
    router.record_outcome(primary_id, success=False, error="Simulated 503 Provider Timeout")
    report = router.get_health_report()
    assert report[primary_id]["health"] == ProviderHealthState.FAILED.value
    print("Health after 3 failures: FAILED [OK]")

    # Step 4: Route selection now bypasses FAILED model and selects compatible healthy fallback
    chosen, fallbacks, err = router.select_route("research_agent", task_type="research")
    assert chosen is not None
    assert f"{chosen.provider}/{chosen.model_id}" != primary_id, "Router should not pick FAILED model as chosen"
    print(f"Fallback model selected: {chosen.provider}/{chosen.model_id} [OK]")

    # Step 5: Restore health upon success
    router.record_outcome(primary_id, success=True, latency_ms=150)
    report = router.get_health_report()
    assert report[primary_id]["health"] == ProviderHealthState.HEALTHY.value
    print("Health after recovery: HEALTHY [OK]")

    print("\nALL FALLBACK SIMULATION CHECKS PASSED [OK]")

if __name__ == "__main__":
    test_fallback()
