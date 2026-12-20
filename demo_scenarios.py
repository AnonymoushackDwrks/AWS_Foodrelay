"""Shared demo scenario runner and Demand Pulse fallback for local server & AWS Lambda."""

from __future__ import annotations

import threading
from typing import Any

from relay import RelayEngine, RelayError


def run_demo_scenario(
    engine: RelayEngine,
    name: str,
    lock: threading.Lock | None = None,
) -> dict[str, Any]:
    """One-click repeatable scenario runner for instant testing & demo playback."""
    ctx = lock if lock is not None else threading.Lock()

    if name == "batch_3r_1s":
        with ctx:
            engine.reset()
            o1 = engine.create_order("ST01", "Pasta", "H3 Gate", "20:05", "20:25", "9000000001")
            o2 = engine.create_order("ST02", "Juice", "H3 Gate", "20:05", "20:25", "9000000002")
            o3 = engine.create_order("ST03", "Sandwich", "H3 Gate", "20:05", "20:25", "9000000003")
            engine.set_source_status(
                "ST04",
                True,
                "9000000004",
                approx_leave_time="20:00",
                destination="H3 Gate",
                walk_minutes=10,
                capacity=1,
            )
            engine.accept_order("ST04", o1.order_id)
            return {
                "message": (
                    f"1R-1S mode on main: ST04 accepted {o1.order_id} "
                    f"({o2.order_id}, {o3.order_id} stay OPEN). "
                    "Full 3R-1S batching is on feat/batching-3r-1s."
                )
            }

    if name == "buffer_timeout":
        with ctx:
            engine.reset()
            o1 = engine.create_order("ST01", "Dosa", "Library", "20:05", "20:30", "9000000001")
            engine.set_source_status(
                "ST04",
                True,
                "9000000004",
                approx_leave_time="20:00",
                destination="Library",
                capacity=1,
            )
            engine.accept_order("ST04", o1.order_id)
            engine.advance_time(5)
            return {
                "message": (
                    f"5-min buffer expired: {o1.order_id} reopened and ST04 honor score "
                    f"dropped to {engine.students['ST04'].honor_score()}%."
                )
            }

    if name == "billing_lock":
        with ctx:
            engine.reset()
            o1 = engine.create_order("ST01", "Maggi", "AB1", "20:05", "20:25", "9000000001")
            engine.set_source_status(
                "ST04",
                True,
                "9000000004",
                approx_leave_time="20:00",
                destination="AB1",
                capacity=1,
            )
            engine.accept_order("ST04", o1.order_id)
            engine.mark_billed("ST04", o1.order_id, "20:15", bill_ref="DEMO-101")
            blocked = []
            try:
                engine.cancel_order_by_receiver("ST01", o1.order_id)
            except RelayError:
                blocked.append("R")
            try:
                engine.withdraw_by_source("ST04", o1.order_id)
            except RelayError:
                blocked.append("S")
            return {"message": f"{o1.order_id} billed! Cancel blocked for: {', '.join(blocked)}."}

    if name == "race_accept":
        with ctx:
            engine.reset()
            o1 = engine.create_order("ST01", "Roll", "H4", "20:05", "20:25", "9000000001")
            engine.set_source_status(
                "ST04",
                True,
                "9000000004",
                approx_leave_time="20:00",
                destination="H4",
                capacity=1,
            )
            engine.set_source_status(
                "ST05",
                True,
                "9000000005",
                approx_leave_time="20:00",
                destination="H4",
                capacity=1,
            )
            oid = o1.order_id

        barrier = threading.Barrier(2)
        results: list[dict[str, Any]] = []
        res_lock = threading.Lock()

        def try_accept(sid: str) -> None:
            barrier.wait()
            with ctx:
                try:
                    engine.accept_order(sid, oid)
                    outcome = {"student_id": sid, "won": True, "detail": f"{sid} won atomic accept"}
                except RelayError as exc:
                    outcome = {"student_id": sid, "won": False, "detail": str(exc)}
            with res_lock:
                results.append(outcome)

        t1 = threading.Thread(target=try_accept, args=("ST04",))
        t2 = threading.Thread(target=try_accept, args=("ST05",))
        t1.start()
        t2.start()
        t1.join(timeout=2)
        t2.join(timeout=2)

        winners = [r["student_id"] for r in results if r["won"]]
        return {
            "message": (
                f"Simultaneous accept race on {oid}: {len(winners)} winner "
                f"({winners[0] if winners else 'none'}), 1 safely blocked."
            ),
            "race_results": results,
        }

    raise RelayError(f"Unknown demo scenario '{name}'.")


def compute_demand_pulse_fallback(engine: RelayEngine) -> list[dict[str, Any]]:
    """Read-only anonymous Demand Pulse fallback."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for order in engine.orders.values():
        if order.status != "OPEN":
            continue
        key = (order.canteen.strip().lower(), order.location.strip().lower())
        entry = groups.setdefault(
            key,
            {"canteen": order.canteen, "location": order.location, "open_count": 0},
        )
        entry["open_count"] += 1

    active_canteens = {s.canteen.strip().lower() for s in engine.sources.values() if s.active}
    pulse: list[dict[str, Any]] = []
    for (canteen_key, _), entry in groups.items():
        if entry["open_count"] >= 2 and canteen_key not in active_canteens:
            count = entry["open_count"]
            pulse.append(
                {
                    "canteen": entry["canteen"],
                    "location": entry["location"],
                    "open_count": count,
                    "potential_points": count * 10 + (count // 3) * 5,
                }
            )
    pulse.sort(key=lambda item: (-item["open_count"], item["canteen"], item["location"]))
    return pulse
