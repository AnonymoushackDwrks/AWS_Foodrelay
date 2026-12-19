"""FoodRelay Phase 2 Standalone Benchmark: Greedy vs. Optimal Global Matcher.

Pure Python (zero external/AWS dependencies). Demonstrates the classic H3/H4
greedy trap where first-come-first-served matching strands order B:
    Sources: S1 can serve {H3, H4}, S2 can serve {H3} (cap=1 each)
    Orders : A -> H3, B -> H4
    Greedy : A -> S1, B -> STRANDED  (1/2 = 50.0% fulfilled)
    Optimal: A -> S2, B -> S1        (2/2 = 100.0% fulfilled)

Run directly:
    python3 benchmark_optimal.py
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MatcherOrder:
    order_id: str
    destination: str
    earliest_min: int = 0
    latest_min: int = 23 * 60 + 59


@dataclass(frozen=True)
class MatcherSource:
    source_id: str
    destinations: tuple[str, ...]
    eta_min: int = 0
    capacity: int = 1


def _norm(value: str) -> str:
    return " ".join(value.strip().lower().split())


def is_compatible(order: MatcherOrder, source: MatcherSource) -> bool:
    """Return True iff source can deliver to order's destination within its time window."""
    if not (order.earliest_min <= source.eta_min <= order.latest_min):
        return False
    allowed = {_norm(d) for d in source.destinations}
    return _norm(order.destination) in allowed


def _summarize(
    name: str,
    orders: list[MatcherOrder],
    assignments: dict[str, str],
) -> dict[str, Any]:
    total = len(orders)
    matched_ids = sorted(assignments.keys())
    stranded_ids = [o.order_id for o in orders if o.order_id not in assignments]
    matched_count = len(matched_ids)
    pct = round(100.0 * matched_count / total, 1) if total else 100.0
    return {
        "matcher": name,
        "total_orders": total,
        "matched_orders": matched_count,
        "stranded_orders": stranded_ids,
        "stranded_count": len(stranded_ids),
        "fulfilment_pct": pct,
        "assignments": dict(assignments),
    }


def match_greedy(
    orders: list[MatcherOrder],
    sources: list[MatcherSource],
) -> dict[str, Any]:
    """First-come-first-served greedy assignment (picks first compatible source with free slot)."""
    remaining = {s.source_id: s.capacity for s in sources}
    assignments: dict[str, str] = {}

    for order in orders:
        for source in sources:
            if remaining[source.source_id] > 0 and is_compatible(order, source):
                assignments[order.order_id] = source.source_id
                remaining[source.source_id] -= 1
                break

    return _summarize("Greedy", orders, assignments)


def match_optimal(
    orders: list[MatcherOrder],
    sources: list[MatcherSource],
) -> dict[str, Any]:
    """Maximum-cardinality bipartite matching via Kuhn's augmenting paths."""
    # Expand each source into unit-capacity slots so capacity > 1 works cleanly.
    slots: list[str] = []
    for source in sources:
        for _ in range(max(0, source.capacity)):
            slots.append(source.source_id)

    source_by_id = {s.source_id: s for s in sources}
    adj: dict[str, list[int]] = {}
    for order in orders:
        adj[order.order_id] = [
            idx for idx, sid in enumerate(slots) if is_compatible(order, source_by_id[sid])
        ]

    slot_owner: dict[int, str] = {}

    def _try_augment(order_id: str, visited: set[int]) -> bool:
        for slot_idx in adj[order_id]:
            if slot_idx in visited:
                continue
            visited.add(slot_idx)
            owner = slot_owner.get(slot_idx)
            if owner is None or _try_augment(owner, visited):
                slot_owner[slot_idx] = order_id
                return True
        return False

    for order in orders:
        _try_augment(order.order_id, set())

    assignments = {order_id: slots[slot_idx] for slot_idx, order_id in slot_owner.items()}
    return _summarize("Optimal", orders, assignments)


def build_h3_h4_trap_scenario() -> tuple[list[MatcherOrder], list[MatcherSource]]:
    """Classic H3/H4 greedy trap: S1 serves {H3, H4}, S2 serves {H3}; A->H3, B->H4."""
    orders = [
        MatcherOrder(order_id="A", destination="H3", earliest_min=1200, latest_min=1230),
        MatcherOrder(order_id="B", destination="H4", earliest_min=1200, latest_min=1230),
    ]
    sources = [
        MatcherSource(source_id="S1", destinations=("H3", "H4"), eta_min=1210, capacity=1),
        MatcherSource(source_id="S2", destinations=("H3",), eta_min=1210, capacity=1),
    ]
    return orders, sources


def build_campus_rush_scenario() -> tuple[list[MatcherOrder], list[MatcherSource]]:
    """Larger multi-hostel wave containing multiple greedy-trap pairings."""
    orders = [
        MatcherOrder(order_id="O1", destination="H3", earliest_min=1200, latest_min=1230),
        MatcherOrder(order_id="O2", destination="H4", earliest_min=1200, latest_min=1230),
        MatcherOrder(order_id="O3", destination="AB1", earliest_min=1200, latest_min=1230),
        MatcherOrder(order_id="O4", destination="Library", earliest_min=1200, latest_min=1230),
        MatcherOrder(order_id="O5", destination="H3", earliest_min=1200, latest_min=1230),
        MatcherOrder(order_id="O6", destination="H5", earliest_min=1200, latest_min=1230),
    ]
    sources = [
        MatcherSource(source_id="S1", destinations=("H3", "H4"), eta_min=1210, capacity=1),
        MatcherSource(source_id="S2", destinations=("H3",), eta_min=1210, capacity=1),
        MatcherSource(source_id="S3", destinations=("AB1", "Library"), eta_min=1210, capacity=1),
        MatcherSource(source_id="S4", destinations=("AB1",), eta_min=1210, capacity=1),
        MatcherSource(source_id="S5", destinations=("H3", "H5"), eta_min=1210, capacity=1),
        MatcherSource(source_id="S6", destinations=("H3",), eta_min=1210, capacity=1),
    ]
    return orders, sources


def compare_matchers(
    orders: list[MatcherOrder],
    sources: list[MatcherSource],
    scenario_name: str = "H3/H4 Greedy Trap",
) -> dict[str, Any]:
    greedy = match_greedy(orders, sources)
    optimal = match_optimal(orders, sources)
    return {
        "scenario": scenario_name,
        "greedy": greedy,
        "optimal": optimal,
        "orders_rescued": optimal["matched_orders"] - greedy["matched_orders"],
        "fulfilment_gain_pct": round(optimal["fulfilment_pct"] - greedy["fulfilment_pct"], 1),
    }


def _print_report(report: dict[str, Any]) -> None:
    print(f"\nScenario: {report['scenario']}")
    print("-" * 72)
    print(f"{'Matcher':<10} {'Matched':<10} {'Fulfil%':<10} {'Stranded':<16} {'Assignments'}")
    print("-" * 72)
    for key in ("greedy", "optimal"):
        row = report[key]
        stranded = ", ".join(row["stranded_orders"]) if row["stranded_orders"] else "none"
        assign_str = ", ".join(f"{o}->{s}" for o, s in sorted(row["assignments"].items()))
        print(
            f"{row['matcher']:<10} "
            f"{row['matched_orders']}/{row['total_orders']:<7} "
            f"{row['fulfilment_pct']:<10} "
            f"{stranded:<16} "
            f"{assign_str}"
        )
    print(
        f"Gain: +{report['orders_rescued']} order(s) rescued "
        f"(+{report['fulfilment_gain_pct']}% fulfilment)"
    )


def main() -> None:
    print("FoodRelay Benchmark: Greedy vs. Optimal Global Matcher")
    _print_report(compare_matchers(*build_h3_h4_trap_scenario(), scenario_name="H3/H4 Greedy Trap"))
    _print_report(
        compare_matchers(*build_campus_rush_scenario(), scenario_name="Campus Dinner Rush (6 orders)")
    )


if __name__ == "__main__":
    main()
