"""FoodRelay M2 Synthetic Benchmark: 1R-1S Baseline vs. 3R-1S Batching.

Produces repeatable evening dinner-rush metrics for the hackathon README & demo video.
Run directly:
    python benchmark.py
"""

from __future__ import annotations

from typing import Any

from relay import RelayEngine, RelayError


def run_workload(capacity: int) -> dict[str, Any]:
    engine = RelayEngine(seed=100)

    # 9 dinner requests across 3 campus destinations (3 each to H3 Gate, Library, AB1)
    sample_orders = [
        ("ST01", "Pasta", "H3 Gate", "20:05", "20:25"),
        ("ST02", "Juice", "H3 Gate", "20:05", "20:25"),
        ("ST03", "Sandwich", "H3 Gate", "20:05", "20:25"),
        ("ST01", "Dosa", "Library", "20:05", "20:25"),
        ("ST02", "Tea", "Library", "20:05", "20:25"),
        ("ST03", "Maggi", "Library", "20:05", "20:25"),
        ("ST01", "Roll", "AB1", "20:05", "20:25"),
        ("ST02", "Idli", "AB1", "20:05", "20:25"),
        ("ST03", "Coffee", "AB1", "20:05", "20:25"),
    ]
    orders = [
        engine.create_order(r, food, dest, early, late, "9000000001")
        for r, food, dest, early, late in sample_orders
    ]

    # 3 carriers walking to those 3 destinations
    carriers = [
        ("ST04", "H3 Gate"),
        ("ST05", "Library"),
        ("ST06", "AB1"),
    ]
    for sid, dest in carriers:
        engine.set_source_status(
            sid,
            True,
            "9000000004",
            approx_leave_time="20:00",
            destination=dest,
            walk_minutes=10,
            capacity=capacity,
        )

    # Each carrier greedily accepts the top-ranked compatible open orders up to capacity
    trips_used: set[str] = set()
    accepted: list[str] = []
    for sid, _ in carriers:
        src = engine._find_student_active_source(sid)
        assert src is not None
        while src.remaining_capacity > 0:
            ranked = engine.rank_open_orders_for_source(src.source_id)
            picked = False
            for cand in ranked:
                if not cand["batch_compatible"]:
                    continue
                try:
                    engine.accept_order(sid, cand["order_id"])
                    trips_used.add(src.source_id)
                    accepted.append(cand["order_id"])
                    picked = True
                    break
                except RelayError:
                    continue
            if not picked:
                break

    # Bill & OTP-complete every accepted order
    for oid in accepted:
        order = engine.orders[oid]
        assert order.carrier_id is not None
        engine.mark_billed(order.carrier_id, oid, "20:10", bill_ref=f"BM-{oid}")
        otp = order.otp
        assert otp is not None
        engine.verify_otp_and_complete(order.carrier_id, oid, otp)

    completed = len(accepted)
    total = len(orders)
    trips = len(trips_used)
    total_points = sum(e["points"] for e in engine.rewards_ledger)
    # 10 min walk per trip vs 10 min per individual order
    walk_mins_saved = (completed - trips) * 10

    return {
        "mode": f"{capacity}R-1S",
        "total_orders": total,
        "completed_orders": completed,
        "fulfilment_pct": round(100 * completed / total, 1),
        "trips_used": trips,
        "orders_per_trip": round(completed / trips, 2) if trips else 0.0,
        "total_points": total_points,
        "walk_mins_saved": walk_mins_saved,
    }


def main() -> None:
    single = run_workload(capacity=1)
    batched = run_workload(capacity=3)
    print("FoodRelay Synthetic Evening Benchmark (9 orders, 3 carriers)")
    print("-" * 72)
    print(f"{'Mode':<10} {'Done':<10} {'Fulfil%':<10} {'Trips':<8} {'Ord/Trip':<10} {'Pts':<8} {'Walk Saved'}")
    print("-" * 72)
    for row in (single, batched):
        print(
            f"{row['mode']:<10} "
            f"{row['completed_orders']}/{row['total_orders']:<7} "
            f"{row['fulfilment_pct']:<10} "
            f"{row['trips_used']:<8} "
            f"{row['orders_per_trip']:<10} "
            f"{row['total_points']:<8} "
            f"{row['walk_mins_saved']} min"
        )


if __name__ == "__main__":
    main()
