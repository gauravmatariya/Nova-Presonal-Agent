"""
Phase 2 Step 10 — Advanced Performance & Ultra-Low-Latency Engineering Verification
=================================================================================
Automated verification suite testing:
1. WindowSnapshotCache performance, speedup, and invalidation
2. ProcessSnapshotCache targeted lookup, latency, and invalidation
3. TaskGraph 100-node creation, ready-resolution, bounded memory retention
4. Orchestrator bounded concurrency and graph eviction (MAX_CONCURRENT_TASKS, MAX_RETAINED_GRAPHS)
5. Telemetry & Performance Report endpoints (zero data leakage, audit pass)
"""

import sys
import os
import time
import psutil

# Ensure backend directory is in sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.automation import get_automation_engine
from modules.contracts import ProcessSnapshotCache, RealityEngine
from modules.nova_orchestrator import (
    get_orchestrator,
    TaskGraph,
    TaskNode,
    TaskStatus,
)

passed_checks = 0
failed_checks = 0

def check(name: str, condition: bool, details: str = ""):
    global passed_checks, failed_checks
    if condition:
        passed_checks += 1
        print(f"  [PASS] {name} {details}")
    else:
        failed_checks += 1
        print(f"  [FAIL] {name} {details}")


def test_window_snapshot_cache():
    print("\n--- 1. Testing WindowSnapshotCache Performance & Invalidation ---")
    engine = get_automation_engine()
    wm = engine.windows

    # Invalidate first to guarantee cold start
    wm.invalidate_cache()

    t0 = time.perf_counter()
    cold_windows = wm.list_windows(force_refresh=True)
    t_cold = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    warm_windows = wm.list_windows(force_refresh=False)
    t_warm = (time.perf_counter() - t0) * 1000

    check("Cold window snapshot completed", isinstance(cold_windows, list), f"({len(cold_windows)} windows in {t_cold:.2f}ms)")
    check("Warm window snapshot ultra-fast", t_warm < 5.0, f"({t_warm:.3f}ms)")
    check("Cached count matches cold count", len(warm_windows) == len(cold_windows))

    stats = wm.get_cache_stats()
    check("Window cache stats valid", stats.get("is_warm") is True and stats.get("cached_windows") == len(cold_windows), str(stats))

    # Test invalidation
    wm.invalidate_cache()
    stats_after_inv = wm.get_cache_stats()
    check("Window cache invalidation successful", stats_after_inv.get("is_warm") is False and stats_after_inv.get("cached_windows") == 0)


def test_process_snapshot_cache():
    print("\n--- 2. Testing ProcessSnapshotCache Targeted Lookups & Latency ---")
    ProcessSnapshotCache.invalidate()

    t0 = time.perf_counter()
    cold_procs = ProcessSnapshotCache.get_processes(force_refresh=True)
    t_cold = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    warm_procs = ProcessSnapshotCache.get_processes(force_refresh=False)
    t_warm = (time.perf_counter() - t0) * 1000

    check("Cold process snapshot completed", len(cold_procs) > 0, f"({len(cold_procs)} processes in {t_cold:.2f}ms)")
    check("Warm process snapshot ultra-fast", t_warm < 2.0, f"({t_warm:.3f}ms)")
    check("Warm procs count matches cold", len(warm_procs) == len(cold_procs))

    # Targeted lookup test
    t0 = time.perf_counter()
    targeted = ProcessSnapshotCache.get_processes(target_app="python")
    t_targeted = (time.perf_counter() - t0) * 1000
    check("Targeted lookup fast", t_targeted < 10.0, f"({len(targeted)} matches in {t_targeted:.3f}ms)")

    stats = ProcessSnapshotCache.get_stats()
    check("Process cache stats reporting warm", stats.get("is_warm") is True and stats.get("cached_processes") > 0, str(stats))

    # Invalidation test
    ProcessSnapshotCache.invalidate()
    stats_inv = ProcessSnapshotCache.get_stats()
    check("Process cache invalidation resets cache", stats_inv.get("is_warm") is False and stats_inv.get("cached_processes") == 0)


def test_task_graph_100_node_performance():
    print("\n--- 3. Testing TaskGraph 100-Node Performance & Concurrency ---")
    graph = TaskGraph(task_id="perf-100-test", goal="Execute 100 subtasks")

    t0 = time.perf_counter()
    prev_node_id = None
    for i in range(100):
        node_id = f"step_{i+1}"
        # Chain dependencies every 5 tasks, creating 20 parallel batches of 5
        deps = [prev_node_id] if (i % 5 != 0 and prev_node_id) else []
        node = TaskNode(
            task_id=node_id,
            description=f"Subtask {i+1}",
            tool="echo",
            params={"val": i+1},
            dependencies=deps,
        )
        graph.add(node)
        prev_node_id = node_id
    t_build = (time.perf_counter() - t0) * 1000

    check("100-node graph built under 20ms", t_build < 20.0, f"({t_build:.2f}ms)")

    t0 = time.perf_counter()
    ready = graph.get_ready_tasks()
    t_ready = (time.perf_counter() - t0) * 1000

    check("100-node ready task resolution under 5ms", t_ready < 5.0, f"({len(ready)} ready tasks in {t_ready:.3f}ms)")
    check("Initial batch contains expected root tasks", len(ready) == 20)


def test_orchestrator_bounded_memory_retention():
    print("\n--- 4. Testing Orchestrator Bounded Concurrency & Memory Retention ---")
    orch = get_orchestrator()

    check("MAX_CONCURRENT_TASKS is 4", getattr(orch, "MAX_CONCURRENT_TASKS", None) == 4)
    check("MAX_RETAINED_GRAPHS is 25", getattr(orch, "MAX_RETAINED_GRAPHS", None) == 25)

    # Register 35 graphs to test LRU eviction
    for i in range(35):
        g = TaskGraph(task_id=f"graph-retention-{i}", goal=f"Goal {i}")
        node = TaskNode(task_id="n1", description="dummy", tool="test", params={})
        node.status = TaskStatus.SUCCESS
        g.add(node)
        orch._register_graph(g)

    retained_count = len(orch._active_graphs)
    check("Orchestrator enforces MAX_RETAINED_GRAPHS bound", retained_count <= 25, f"(Currently {retained_count} graphs)")

    stats = orch.get_stats()
    check("Orchestrator stats valid", stats.get("retained_graphs_count") <= 25 and stats.get("max_concurrent_tasks") == 4, str(stats))


def test_performance_telemetry_and_report():
    print("\n--- 5. Testing Performance Telemetry & Diagnostic Report ---")
    from main import get_performance_telemetry, get_performance_report

    telemetry = get_performance_telemetry()
    check("Telemetry returns success", telemetry.get("success") is True)
    check("Telemetry contains CPU/RAM metrics", "system" in telemetry and "cpu_percent" in telemetry["system"])
    check("Telemetry contains process metrics", "process" in telemetry and "rss_mb" in telemetry["process"])
    check("Telemetry contains cache diagnostics", "caches" in telemetry and "process_snapshot" in telemetry["caches"])
    check("Telemetry zero-leak: no private keys/transcripts", "transcript" not in str(telemetry).lower() and "api_key" not in str(telemetry).lower())

    report = get_performance_report()
    check("Report returns success", report.get("success") is True)
    check("Report contains audit entries", "audits" in report and len(report["audits"]) >= 5)
    all_pass = all(audit.get("status") == "PASS" for audit in report["audits"].values())
    check("All performance budget audits PASS", all_pass, f"({list(report['audits'].keys())})")


if __name__ == "__main__":
    print("=================================================================")
    print("NOVA PHASE 2 STEP 10 — PERFORMANCE HARDENING TEST SUITE")
    print("=================================================================")

    test_window_snapshot_cache()
    test_process_snapshot_cache()
    test_task_graph_100_node_performance()
    test_orchestrator_bounded_memory_retention()
    test_performance_telemetry_and_report()

    print("\n=================================================================")
    print(f"TOTAL CHECKS: {passed_checks + failed_checks} | PASSED: {passed_checks} | FAILED: {failed_checks}")
    print("=================================================================")

    if failed_checks > 0:
        sys.exit(1)
    else:
        print("[SUCCESS] All Phase 2 Step 10 performance checks PASSED!")
        sys.exit(0)
