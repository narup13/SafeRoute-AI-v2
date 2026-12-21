"""Benchmark >= 30 origin-destination pairs on the cached pilot graph (Core Doc 01 §5 & Doc 02 §10).

Usage:
    cd backend && python -m tests.benchmark_od
"""

from __future__ import annotations

import itertools
import statistics
import time

from app.config import settings
from app.data.loader import load_snapshot
from app.schemas.contracts import Coordinate, RouteCompareRequest
from app.services.compare_service import CompareError, compare_routes


def main() -> None:
    snapshot = load_snapshot(settings.snapshot_path)
    nodes = list(snapshot.graph.nodes(data=True))
    pairs = list(itertools.combinations(nodes, 2))[:36]

    latencies_ms: list[float] = []
    exposure_changes: list[float] = []
    recommended_count = 0
    no_alt_count = 0
    errors = 0

    for (u_id, u_data), (v_id, v_data) in pairs:
        req = RouteCompareRequest(
            origin=Coordinate(lat=float(u_data["lat"]), lon=float(u_data["lon"])),
            destination=Coordinate(lat=float(v_data["lat"]), lon=float(v_data["lon"])),
            mode="drive",
            detour_cap=0.25,
        )
        t0 = time.perf_counter()
        try:
            resp = compare_routes(req, snapshot, settings)
        except CompareError:
            errors += 1
            continue
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)

        if resp.comparison.lower_risk_recommended:
            recommended_count += 1
            exposure_changes.append(resp.comparison.exposure_delta_pct)
        else:
            no_alt_count += 1

    latencies_sorted = sorted(latencies_ms)
    p95_ms = latencies_sorted[int(0.95 * (len(latencies_sorted) - 1))] if latencies_sorted else 0.0
    median_exp = statistics.median(exposure_changes) if exposure_changes else 0.0

    print(f"OD pairs tested:        {len(pairs)} (valid={len(latencies_ms)}, errors={errors})")
    print(f"Lower-risk recommended: {recommended_count} ({recommended_count / max(1, len(latencies_ms)) * 100:.1f}%)")
    print(f"No eligible alt:        {no_alt_count}")
    print(f"Median exposure change: {median_exp:.1f}% (on eligible recommended pairs, synthetic demo)")
    print(f"Latency p50 / p95:      {statistics.median(latencies_ms):.2f} ms / {p95_ms:.2f} ms (warm cached graph)")


if __name__ == "__main__":
    main()
