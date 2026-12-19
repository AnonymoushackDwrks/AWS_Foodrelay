"""Unit tests for FoodRelay Phase 2 Greedy vs. Optimal Global Matcher."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from benchmark_optimal import (
    MatcherOrder,
    MatcherSource,
    build_campus_rush_scenario,
    build_h3_h4_trap_scenario,
    compare_matchers,
    match_greedy,
    match_optimal,
)


class TestBenchmarkOptimalMatcher(unittest.TestCase):
    def test_h3_h4_greedy_trap_rescued_by_optimal(self) -> None:
        orders, sources = build_h3_h4_trap_scenario()
        report = compare_matchers(orders, sources)

        greedy = report["greedy"]
        optimal = report["optimal"]

        # Greedy falls into the trap: A -> S1, leaving B stranded (50%)
        self.assertEqual(greedy["matched_orders"], 1)
        self.assertEqual(greedy["stranded_orders"], ["B"])
        self.assertEqual(greedy["fulfilment_pct"], 50.0)
        self.assertEqual(greedy["assignments"], {"A": "S1"})

        # Optimal globally reassigns: A -> S2, B -> S1 (100%)
        self.assertEqual(optimal["matched_orders"], 2)
        self.assertEqual(optimal["stranded_orders"], [])
        self.assertEqual(optimal["fulfilment_pct"], 100.0)
        self.assertEqual(optimal["assignments"], {"A": "S2", "B": "S1"})

        self.assertEqual(report["orders_rescued"], 1)
        self.assertEqual(report["fulfilment_gain_pct"], 50.0)

    def test_campus_rush_optimal_beats_greedy(self) -> None:
        orders, sources = build_campus_rush_scenario()
        report = compare_matchers(orders, sources, scenario_name="Campus Dinner Rush")

        self.assertEqual(report["greedy"]["matched_orders"], 4)
        self.assertEqual(report["greedy"]["stranded_orders"], ["O2", "O4"])
        self.assertEqual(report["greedy"]["fulfilment_pct"], 66.7)
        self.assertEqual(report["optimal"]["matched_orders"], 6)
        self.assertEqual(report["optimal"]["fulfilment_pct"], 100.0)
        self.assertEqual(report["orders_rescued"], 2)
        self.assertGreater(report["optimal"]["matched_orders"], report["greedy"]["matched_orders"])

    def test_time_window_and_capacity_constraints_respected(self) -> None:
        orders = [
            MatcherOrder("A", "H3", earliest_min=1200, latest_min=1210),
            MatcherOrder("B", "H4", earliest_min=1200, latest_min=1210),
            MatcherOrder("C", "H3", earliest_min=1220, latest_min=1230),
        ]
        sources = [
            MatcherSource("S1", ("H3", "H4"), eta_min=1205, capacity=2),
            MatcherSource("S2", ("H3",), eta_min=1225, capacity=1),
        ]
        greedy = match_greedy(orders, sources)
        optimal = match_optimal(orders, sources)

        self.assertEqual(greedy["matched_orders"], 3)
        self.assertEqual(optimal["matched_orders"], 3)
        self.assertEqual(optimal["assignments"]["C"], "S2")

    def test_empty_inputs_and_unreachable_destination(self) -> None:
        self.assertEqual(match_greedy([], [])["fulfilment_pct"], 100.0)
        self.assertEqual(match_optimal([], [])["fulfilment_pct"], 100.0)

        orders = [MatcherOrder("X", "Library")]
        sources = [MatcherSource("S1", ("H3",))]
        self.assertEqual(match_optimal(orders, sources)["stranded_orders"], ["X"])


if __name__ == "__main__":
    unittest.main()
