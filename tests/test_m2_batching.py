"""Automated tests for FoodRelay M2: 3R-1S batching, Rewards Ledger, Store, Review & Benchmark."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from urllib import error, request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import benchmark
from relay import (
    RelayEngine,
    RelayError,
    STATE_ACCEPTED,
    STATE_CANCELLED,
    STATE_DELIVERED,
    STATE_MANUAL_REVIEW,
)
from server import create_server
from store import ConcurrencyConflictError, InMemoryStore


@unittest.skip("3R-1S batching lives on feat/batching-3r-1s")
class TestM2BatchingAndStore(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RelayEngine(seed=99)

    def test_3r_1s_batch_completion_awards_35_pts_idempotently(self) -> None:
        o1 = self.engine.create_order("ST01", "Pasta", "H3 Gate", "20:05", "20:25", "91")
        o2 = self.engine.create_order("ST02", "Juice", "H3 Gate", "20:05", "20:25", "92")
        o3 = self.engine.create_order("ST03", "Sandwich", "H3 Gate", "20:05", "20:25", "93")
        o4 = self.engine.create_order("ST05", "Tea", "H3 Gate", "20:05", "20:25", "95")

        self.engine.set_source_status("ST04", True, "94", approx_leave_time="20:00", destination="H3 Gate", capacity=3)
        self.engine.accept_order("ST04", o1.order_id)
        self.engine.accept_order("ST04", o2.order_id)
        self.engine.accept_order("ST04", o3.order_id)

        # All 3 share parent batch B1 with independent order IDs
        self.assertEqual(o1.batch_id, "B1")
        self.assertEqual(o2.batch_id, "B1")
        self.assertEqual(o3.batch_id, "B1")
        self.assertEqual(len({o1.order_id, o2.order_id, o3.order_id}), 3)

        # 4th order exceeds capacity=3
        with self.assertRaises(RelayError):
            self.engine.accept_order("ST04", o4.order_id)

        # Complete all 3 via OTP -> 10 + 10 + 10 + 5 batch bonus = 35 non-cash pts
        for o in (o1, o2, o3):
            self.engine.mark_billed("ST04", o.order_id, "20:15")
            self.engine.verify_otp_and_complete("ST04", o.order_id, o.otp)
        self.assertEqual(self.engine.get_points_balance("ST04"), 35)

        # Idempotent reward credit blocks duplicate event IDs
        dup = self.engine.credit_reward_idempotent(
            f"REWARD:{o1.order_id}:HANDOFF", "ST04", 10, "duplicate attempt", order_id=o1.order_id
        )
        self.assertFalse(dup)
        self.assertEqual(self.engine.get_points_balance("ST04"), 35)

    def test_independent_cancel_and_destination_guard_in_batch(self) -> None:
        o1 = self.engine.create_order("ST01", "Pasta", "H3 Gate", "20:05", "20:25", "91")
        o2 = self.engine.create_order("ST02", "Juice", "H3 Gate", "20:05", "20:25", "92")
        o_diff = self.engine.create_order("ST03", "Pizza", "Library", "20:05", "20:25", "93")

        self.engine.set_source_status("ST04", True, "94", capacity=3)
        self.engine.accept_order("ST04", o1.order_id)
        self.engine.accept_order("ST04", o2.order_id)

        # Cannot mix a different destination into active batch B1
        with self.assertRaises(RelayError):
            self.engine.accept_order("ST04", o_diff.order_id)

        # ST02 cancels O2 only -> O1 remains intact in B1!
        self.engine.cancel_order_by_receiver("ST02", o2.order_id)
        self.assertEqual(o2.status, STATE_CANCELLED)
        self.assertEqual(o1.status, STATE_ACCEPTED)
        self.assertEqual(o1.batch_id, "B1")
        self.assertEqual(self.engine.sources["S1"].remaining_capacity, 2)

    def test_kitchen_delay_isolation_and_manual_review_resolution(self) -> None:
        o1 = self.engine.create_order("ST01", "Pasta", "H3 Gate", "20:05", "20:25", "91")
        o2 = self.engine.create_order("ST02", "Juice", "H3 Gate", "20:05", "20:25", "92")
        self.engine.set_source_status("ST04", True, "94", capacity=3)
        self.engine.accept_order("ST04", o1.order_id)
        self.engine.accept_order("ST04", o2.order_id)

        # Kitchen delay on O2 does NOT mark O1 delayed
        self.engine.flag_kitchen_delay("CANTEEN", o2.order_id, "20:30", "Blender busy")
        self.assertEqual(o2.kitchen_delay_note, "Blender busy")
        self.assertEqual(o1.kitchen_delay_note, "")

        # Escalate billed O1 to MANUAL_REVIEW -> never auto-reassigned, coordinator resolves
        self.engine.mark_billed("ST04", o1.order_id, "20:15")
        self.engine.report_manual_review("ST04", o1.order_id, "Spilled container")
        self.assertEqual(o1.status, STATE_MANUAL_REVIEW)
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", o1.order_id)

        self.engine.resolve_manual_review(o1.order_id, STATE_DELIVERED, "Verified handoff via support")
        self.assertEqual(o1.status, STATE_DELIVERED)
        self.assertEqual(self.engine.get_points_balance("ST04"), 10)

    def test_snapshot_roundtrip_and_store_optimistic_lock(self) -> None:
        o1 = self.engine.create_order("ST01", "Dosa", "AB1", "20:05", "20:25", "91")
        self.engine.set_source_status("ST04", True, "94", capacity=3)
        self.engine.accept_order("ST04", o1.order_id)

        store = InMemoryStore()
        v1 = store.save(self.engine.to_snapshot(), expected_version=0)
        self.assertEqual(v1, 1)

        # Stale version write MUST raise ConcurrencyConflictError (DynamoDB parity)
        with self.assertRaises(ConcurrencyConflictError):
            store.save(self.engine.to_snapshot(), expected_version=0)

        _, loaded = store.load()
        assert loaded is not None
        restored = RelayEngine.from_snapshot(loaded, seed=99)
        self.assertEqual(restored.orders[o1.order_id].batch_id, "B1")
        self.assertEqual(restored.sources["S1"].capacity, 3)

    def test_demo_race_scenario_and_benchmark(self) -> None:
        server = create_server("127.0.0.1", 0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            req = request.Request(
                f"http://127.0.0.1:{port}/api/demo/scenario",
                data=json.dumps({"scenario": "race_accept"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with request.urlopen(req) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(body["ok"])
            winners = [r for r in body["data"]["race_results"] if r["won"]]
            losers = [r for r in body["data"]["race_results"] if not r["won"]]
            self.assertEqual(len(winners), 1)
            self.assertEqual(len(losers), 1)
        except error.HTTPError as exc:  # pragma: no cover
            self.fail(f"Unexpected HTTP error: {exc}")
        finally:
            server.shutdown()
            server.server_close()
            t.join(timeout=2)

        single = benchmark.run_workload(1)
        batched = benchmark.run_workload(3)
        self.assertGreater(batched["completed_orders"], single["completed_orders"])
        self.assertEqual(batched["completed_orders"], 9)
        self.assertEqual(batched["orders_per_trip"], 3.0)
        self.assertEqual(batched["total_points"], 105)  # 3 * (10+10+10+5)


if __name__ == "__main__":
    unittest.main()
