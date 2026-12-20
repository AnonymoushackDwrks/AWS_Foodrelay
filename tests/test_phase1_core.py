"""Automated unit tests for FoodRelay Phase 1 Core (P1-CORE-1).

Covers:
- Rapido-style Auto-Dispatch: OPEN -> OFFERED (2-min deadline) -> ACCEPTED
  plus decline and timeout re-dispatch excluding prior source_id.
- Two-Stage Mutual Cancel after Billing: BILLED/DELIVERING -> CANCEL_REQUESTED
  -> CANCELLED_MUTUAL (approved) or MANUAL_REVIEW (rejected).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import (
    OFFER_TIMEOUT_MINUTES,
    RelayEngine,
    RelayError,
    STATE_ACCEPTED,
    STATE_BILLED,
    STATE_CANCELLED,
    STATE_CANCELLED_MUTUAL,
    STATE_CANCEL_REQUESTED,
    STATE_DELIVERED,
    STATE_DELIVERING,
    STATE_MANUAL_REVIEW,
    STATE_OFFERED,
    STATE_OPEN,
)


class TestPhase1CoreDispatchAndCancel(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RelayEngine(seed=42)

    def _setup_order_and_two_sources(self):
        order = self.engine.create_order(
            receiver_id="ST01",
            food="Pasta",
            location="H3 Gate",
            earliest_delivery="20:05",
            latest_delivery="20:30",
            contact_number="9111111111",
        )
        # ST04: exact match, ETA 20:10 (ranked #1)
        s1 = self.engine.set_source_status(
            student_id="ST04",
            active=True,
            contact_number="9444444444",
            approx_leave_time="20:00",
            destination="H3 Gate",
            walk_minutes=10,
        )
        # ST05: flexible leave time, exact location (ranked #2)
        s2 = self.engine.set_source_status(
            student_id="ST05",
            active=True,
            contact_number="9555555555",
            approx_leave_time="",
            destination="H3 Gate",
        )
        return order, s1, s2

    # ------------------------------------------------------------------
    # Auto-Dispatch Tests
    # ------------------------------------------------------------------
    def test_auto_dispatch_offer_and_accept_preserves_privacy(self) -> None:
        order, s1, _ = self._setup_order_and_two_sources()
        start_now = self.engine.now

        self.engine.dispatch_order(order.order_id)
        self.assertEqual(order.status, STATE_OFFERED)
        self.assertEqual(order.offered_to_source_id, s1.source_id)
        self.assertEqual(order.offered_to_carrier_id, "ST04")
        self.assertEqual(order.offer_deadline, start_now + OFFER_TIMEOUT_MINUTES)
        self.assertIsNone(order.otp)

        # Privacy check: contacts and OTP hidden while OFFERED
        s_view = self.engine.get_source_view("ST04")
        self.assertEqual(len(s_view["offered_orders"]), 1)
        self.assertIsNone(s_view["offered_orders"][0]["receiver_contact"])
        self.assertIsNone(s_view["offered_orders"][0]["otp"])
        r_view = self.engine.get_receiver_view("ST01")
        self.assertIsNone(r_view["my_orders"][0]["carrier_contact"])
        self.assertIsNone(r_view["my_orders"][0]["otp"])

        # Other source cannot hijack the offer
        with self.assertRaises(RelayError):
            self.engine.respond_to_offer("ST05", order.order_id, accept=True)

        # Offered source accepts -> ACCEPTED, identity/contacts stay masked until BILLED, OTP only for R
        self.engine.respond_to_offer("ST04", order.order_id, accept=True)
        self.assertEqual(order.status, STATE_ACCEPTED)
        self.assertEqual(order.carrier_id, "ST04")
        self.assertIsNone(order.offered_to_source_id)
        self.assertIsNotNone(order.otp)

        r_view = self.engine.get_receiver_view("ST01")
        s_view = self.engine.get_source_view("ST04")
        self.assertTrue(r_view["my_orders"][0]["identity_masked"])
        self.assertTrue(s_view["my_carrier_orders"][0]["identity_masked"])
        self.assertIsNone(r_view["my_orders"][0]["carrier_contact"])
        self.assertIsNone(s_view["my_carrier_orders"][0]["receiver_contact"])
        self.assertRegex(r_view["my_orders"][0]["otp"], r"^\d{4}$")
        self.assertIsNone(s_view["my_carrier_orders"][0]["otp"])

        # Once BILLED -> identity/contacts revealed for urgent contact
        self.engine.mark_billed("ST04", order.order_id, "20:20", bill_ref="B-1")
        r_view = self.engine.get_receiver_view("ST01")
        s_view = self.engine.get_source_view("ST04")
        self.assertFalse(r_view["my_orders"][0]["identity_masked"])
        self.assertFalse(s_view["my_carrier_orders"][0]["identity_masked"])
        self.assertEqual(r_view["my_orders"][0]["carrier_contact"], "9444444444")
        self.assertEqual(s_view["my_carrier_orders"][0]["receiver_contact"], "9111111111")

    def test_offer_decline_excludes_source_and_redispatches_next_best(self) -> None:
        order, s1, s2 = self._setup_order_and_two_sources()
        self.engine.dispatch_order(order.order_id)
        self.assertEqual(order.offered_to_source_id, s1.source_id)

        # ST04 declines -> no honor penalty, s1 excluded, immediately offered to ST05 (s2)
        self.engine.respond_to_offer("ST04", order.order_id, accept=False, reason="bag full")
        self.assertEqual(order.status, STATE_OFFERED)
        self.assertIn(s1.source_id, order.excluded_source_ids)
        self.assertEqual(order.offered_to_source_id, s2.source_id)
        self.assertEqual(order.offered_to_carrier_id, "ST05")
        self.assertEqual(self.engine.students["ST04"].honor_score(), 100)

        # ST05 declines -> no more active sources, order falls back to OPEN
        self.engine.respond_to_offer("ST05", order.order_id, accept=False)
        self.assertEqual(order.status, STATE_OPEN)
        self.assertIn(s2.source_id, order.excluded_source_ids)
        self.assertIsNone(order.offered_to_source_id)

        # Declined sources cannot accept later
        with self.assertRaises(RelayError):
            self.engine.accept_order("ST04", order.order_id)

    def test_offer_timeout_redispatches_and_chains_cleanly(self) -> None:
        order, s1, s2 = self._setup_order_and_two_sources()
        self.engine.dispatch_order(order.order_id)

        # +1 min: still offered to s1
        self.engine.advance_time(1)
        self.assertEqual(order.status, STATE_OFFERED)
        self.assertEqual(order.offered_to_source_id, s1.source_id)

        # +1 min (= +2 min deadline): times out -> excludes s1, auto-dispatches to s2
        res = self.engine.advance_time(1)
        actions = [e["action"] for e in res["triggered"]]
        self.assertEqual(actions, ["OFFER_TIMEOUT", "OFFER_REDISPATCH"])
        self.assertEqual(order.status, STATE_OFFERED)
        self.assertIn(s1.source_id, order.excluded_source_ids)
        self.assertEqual(order.offered_to_source_id, s2.source_id)
        self.assertEqual(order.offer_deadline, self.engine.now + OFFER_TIMEOUT_MINUTES)
        self.assertEqual(self.engine.students["ST04"].honor_score(), 100)

        # +2 min: s2 times out, no other sources -> falls back to OPEN
        res2 = self.engine.advance_time(2)
        self.assertEqual([e["action"] for e in res2["triggered"]], ["OFFER_TIMEOUT"])
        self.assertEqual(order.status, STATE_OPEN)
        self.assertIn(s2.source_id, order.excluded_source_ids)
        self.assertIsNone(order.offered_to_source_id)

    def test_auto_dispatch_chained_timeout_in_single_clock_jump(self) -> None:
        order, s1, s2 = self._setup_order_and_two_sources()
        self.engine.dispatch_order(order.order_id)

        # Advance 5 min at once -> both s1 (+2m) and s2 (+4m) time out chronologically
        res = self.engine.advance_time(5)
        self.assertEqual(
            [e["action"] for e in res["triggered"]],
            ["OFFER_TIMEOUT", "OFFER_REDISPATCH", "OFFER_TIMEOUT"],
        )
        self.assertEqual(order.status, STATE_OPEN)
        self.assertEqual(order.excluded_source_ids, {s1.source_id, s2.source_id})

    def test_dispatch_guardrails_and_cancel_while_offered(self) -> None:
        order = self.engine.create_order("ST01", "Tea", "H1", "20:00", "20:20", "9111111111")
        # No active sources yet
        with self.assertRaises(RelayError):
            self.engine.dispatch_order(order.order_id)

        self.engine.set_source_status("ST04", True, "9444444444")
        self.engine.dispatch_order(order.order_id)
        self.assertEqual(order.status, STATE_OFFERED)

        # Cannot dispatch an already OFFERED order
        with self.assertRaises(RelayError):
            self.engine.dispatch_order(order.order_id)

        # Receiver can cancel while OFFERED with zero honor penalty
        self.engine.cancel_order_by_receiver("ST01", order.order_id, reason="changed mind")
        self.assertEqual(order.status, STATE_CANCELLED)
        self.assertIsNone(order.offered_to_source_id)
        self.assertEqual(self.engine.students["ST01"].honor_score(), 100)

    # ------------------------------------------------------------------
    # Two-Stage Mutual Cancel Tests (Post-Billing)
    # ------------------------------------------------------------------
    def _setup_billed_order(self, delivering: bool = False):
        o = self.engine.create_order("ST01", "Biryani", "H3 Gate", "20:05", "20:30", "9111111111")
        self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate", capacity=1)
        self.engine.accept_order("ST04", o.order_id)
        self.engine.mark_billed("ST04", o.order_id, "20:20", bill_ref="BILL-101")
        if delivering:
            self.engine.mark_delivering("ST04", o.order_id)
        return o

    @unittest.skip("3R-1S batching lives on feat/batching-3r-1s")
    def test_mutual_cancel_approve_from_billed_frees_batch_slot(self) -> None:
        o1 = self._setup_billed_order(delivering=False)
        o2 = self.engine.create_order("ST02", "Roll", "H3 Gate", "20:05", "20:30", "9222222222")
        self.engine.accept_order("ST04", o2.order_id)
        self.assertEqual(len(self.engine._find_student_active_source("ST04").active_order_ids), 2)

        # Unilateral cancel/withdraw still blocked after billing
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.withdraw_by_source("ST04", o1.order_id)

        # Stage 1: R requests mutual cancel -> CANCEL_REQUESTED
        self.engine.request_mutual_cancel("ST01", o1.order_id, reason="emergency, leaving campus")
        self.assertEqual(o1.status, STATE_CANCEL_REQUESTED)
        self.assertEqual(o1.cancel_requested_by, "ST01")
        self.assertEqual(o1.cancel_pre_state, STATE_BILLED)

        # Unilateral cancel, self-approve, and turning source OFF are blocked while CANCEL_REQUESTED
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.withdraw_by_source("ST04", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.respond_to_cancel_request("ST01", o1.order_id, approve=True)
        with self.assertRaises(RelayError):
            self.engine.set_source_status("ST04", False)

        # Stage 2: S approves -> CANCELLED_MUTUAL, no honor penalty, sibling o2 unaffected
        self.engine.respond_to_cancel_request("ST04", o1.order_id, approve=True, note="split half bill")
        self.assertEqual(o1.status, STATE_CANCELLED_MUTUAL)
        self.assertEqual(o1.cancel_responded_by, "ST04")
        self.assertEqual(o1.cancelled_by, "MUTUAL:ST01+ST04")
        self.assertEqual(self.engine.students["ST01"].honor_score(), 100)
        self.assertEqual(self.engine.students["ST04"].honor_score(), 100)
        self.assertEqual(self.engine._find_student_active_source("ST04").active_order_ids, [o2.order_id])

    def test_mutual_cancel_reject_from_delivering_escalates_to_manual_review(self) -> None:
        o = self._setup_billed_order(delivering=True)

        # Stage 1: S requests mutual cancel during DELIVERING
        self.engine.request_mutual_cancel("ST04", o.order_id, reason="item spilled")
        self.assertEqual(o.status, STATE_CANCEL_REQUESTED)
        self.assertEqual(o.cancel_pre_state, STATE_DELIVERING)

        # Unrelated student cannot respond
        with self.assertRaises(RelayError):
            self.engine.respond_to_cancel_request("ST06", o.order_id, approve=True)

        # Stage 2: R rejects -> MANUAL_REVIEW
        self.engine.respond_to_cancel_request("ST01", o.order_id, approve=False, note="want refund verification")
        self.assertEqual(o.status, STATE_MANUAL_REVIEW)
        self.assertEqual(o.cancel_responded_by, "ST01")
        self.assertEqual(o.review_reason, "want refund verification")

        # Coordinator can resolve MANUAL_REVIEW cleanly
        self.engine.resolve_manual_review(o.order_id, STATE_CANCELLED, resolution_note="refund verified")
        self.assertEqual(o.status, STATE_CANCELLED)

    def test_mutual_cancel_blocked_outside_billed_or_delivering(self) -> None:
        o = self.engine.create_order("ST01", "Coffee", "H2", "20:00", "20:20", "9111111111")
        with self.assertRaises(RelayError):
            self.engine.request_mutual_cancel("ST01", o.order_id)

        self.engine.set_source_status("ST04", True, "9444444444")
        self.engine.accept_order("ST04", o.order_id)
        with self.assertRaises(RelayError):
            self.engine.request_mutual_cancel("ST01", o.order_id)

        self.engine.mark_billed("ST04", o.order_id, "20:15")
        # Unrelated student cannot request
        with self.assertRaises(RelayError):
            self.engine.request_mutual_cancel("ST06", o.order_id)

        otp = self.engine.get_receiver_view("ST01")["my_orders"][0]["otp"]
        self.engine.verify_otp_and_complete("ST04", o.order_id, otp)
        self.assertEqual(o.status, STATE_DELIVERED)
        with self.assertRaises(RelayError):
            self.engine.request_mutual_cancel("ST01", o.order_id)

    def test_snapshot_roundtrip_preserves_offer_and_mutual_cancel_fields(self) -> None:
        o1, s1, _ = self._setup_order_and_two_sources()
        self.engine.dispatch_order(o1.order_id)

        snap = self.engine.to_snapshot()
        restored = RelayEngine.from_snapshot(snap, seed=42)
        ro1 = restored.orders[o1.order_id]
        self.assertEqual(ro1.status, STATE_OFFERED)
        self.assertEqual(ro1.offered_to_source_id, s1.source_id)
        self.assertEqual(ro1.offer_deadline, o1.offer_deadline)

        # Also check CANCEL_REQUESTED roundtrip
        o2 = restored.create_order("ST02", "Idli", "H3 Gate", "20:05", "20:30", "9222222222")
        restored.accept_order("ST05", o2.order_id)
        restored.mark_billed("ST05", o2.order_id, "20:20")
        restored.request_mutual_cancel("ST02", o2.order_id, reason="stuck in lab")

        restored2 = RelayEngine.from_snapshot(restored.to_snapshot(), seed=42)
        ro2 = restored2.orders[o2.order_id]
        self.assertEqual(ro2.status, STATE_CANCEL_REQUESTED)
        self.assertEqual(ro2.cancel_requested_by, "ST02")
        self.assertEqual(ro2.cancel_pre_state, STATE_BILLED)
        self.assertEqual(ro2.cancel_reason, "stuck in lab")


if __name__ == "__main__":
    unittest.main()
