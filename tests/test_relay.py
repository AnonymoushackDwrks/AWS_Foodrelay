"""Automated unit tests for FoodRelay M1 Core Engine (relay.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import (
    RelayEngine,
    RelayError,
    STATE_ACCEPTED,
    STATE_BILLED,
    STATE_CANCELLED,
    STATE_DELIVERED,
    STATE_DELIVERING,
    STATE_EXPIRED,
    STATE_OPEN,
)


class TestRelayM1(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RelayEngine(seed=42)

    def test_full_happy_path_with_two_times_otp_and_mutual_rating(self) -> None:
        # R1 places request with free-text real destination (no default hostel)
        order = self.engine.create_order(
            receiver_id="ST01",
            food="Pasta",
            location="H3 Gate",
            earliest_delivery="20:05",
            latest_delivery="20:30",
            contact_number="9111111111",
        )
        self.assertEqual(order.status, STATE_OPEN)

        # S4 goes active at canteen
        self.engine.set_source_status(
            student_id="ST04",
            active=True,
            contact_number="9444444444",
            approx_leave_time="20:00",
            destination="H3 Gate",
            walk_minutes=10,
        )

        # Before accept: contacts hidden from opposite side, OTP not issued
        r_view = self.engine.get_receiver_view("ST01")
        self.assertIsNone(r_view["active_sources"][0]["contact_number"])
        self.assertIsNone(r_view["my_orders"][0]["otp"])
        s_view = self.engine.get_source_view("ST04")
        self.assertIsNone(s_view["open_orders"][0]["receiver_contact"])

        # S4 accepts -> identity & contacts remain masked until BILLED, OTP visible only to R, 5-min buffer starts
        self.engine.accept_order("ST04", order.order_id)
        self.assertEqual(order.status, STATE_ACCEPTED)
        self.assertEqual(order.buffer_deadline, 19 * 60 + 55)

        r_view = self.engine.get_receiver_view("ST01")
        s_view = self.engine.get_source_view("ST04")
        otp = r_view["my_orders"][0]["otp"]
        self.assertRegex(otp, r"^\d{4}$")
        self.assertIsNone(s_view["my_carrier_orders"][0]["otp"])
        self.assertTrue(r_view["my_orders"][0]["identity_masked"])
        self.assertTrue(s_view["my_carrier_orders"][0]["identity_masked"])
        self.assertIsNone(r_view["my_orders"][0]["carrier_contact"])
        self.assertIsNone(s_view["my_carrier_orders"][0]["receiver_contact"])

        # Option 1: S4 is currently eating, sets expected_bill_time = 20:10 (satisfies 5-min buffer!)
        self.engine.set_expected_bill_time("ST04", order.order_id, "20:10")
        self.engine.advance_time(10)  # now 20:00 (> 19:55 buffer)
        self.assertEqual(order.status, STATE_ACCEPTED)  # NOT timed out!

        # Option 2: S4 marks billed + expected_delivery_time = 20:20 -> identity & contacts revealed
        self.engine.mark_billed("ST04", order.order_id, "20:20", bill_ref="C-109")
        self.assertEqual(order.status, STATE_BILLED)
        r_view = self.engine.get_receiver_view("ST01")
        s_view = self.engine.get_source_view("ST04")
        self.assertFalse(r_view["my_orders"][0]["identity_masked"])
        self.assertFalse(s_view["my_carrier_orders"][0]["identity_masked"])
        self.assertEqual(r_view["my_orders"][0]["carrier_contact"], "9444444444")
        self.assertEqual(s_view["my_carrier_orders"][0]["receiver_contact"], "9111111111")

        # After billing: NEITHER R nor S can cancel/withdraw!
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", order.order_id)
        with self.assertRaises(RelayError):
            self.engine.withdraw_by_source("ST04", order.order_id)

        # Rating blocked before OTP delivery
        with self.assertRaises(RelayError):
            self.engine.submit_rating("ST01", order.order_id, 5)

        # Mark delivering & test wrong OTP rejected
        self.engine.mark_delivering("ST04", order.order_id)
        self.assertEqual(order.status, STATE_DELIVERING)
        with self.assertRaises(RelayError):
            self.engine.verify_otp_and_complete("ST04", order.order_id, "0000" if otp != "0000" else "9999")
        self.assertEqual(order.status, STATE_DELIVERING)

        # Correct OTP completes delivery & unlocks mutual rating
        self.engine.verify_otp_and_complete("ST04", order.order_id, otp)
        self.assertEqual(order.status, STATE_DELIVERED)

        self.engine.submit_rating("ST01", order.order_id, 5)
        self.engine.submit_rating("ST04", order.order_id, 4)
        self.assertEqual(self.engine.students["ST04"].avg_rating(), 5.0)
        self.assertEqual(self.engine.students["ST01"].avg_rating(), 4.0)

        # Privacy check: public profile exposes NO raw order counts
        profile = self.engine.students["ST04"].public_profile()
        self.assertEqual(set(profile.keys()), {"student_id", "honor_score", "avg_rating", "rank_label"})
        self.assertEqual(self.engine.students["ST02"].avg_rating(), 5.0)
        self.assertEqual(self.engine.students["ST02"].rank_label(), "Newbie")

    def test_two_layer_sorting_time_then_location(self) -> None:
        order = self.engine.create_order(
            receiver_id="ST01",
            food="Sandwich",
            location="Library",
            earliest_delivery="20:05",
            latest_delivery="20:20",
            contact_number="9111111111",
        )
        # ST02: outside time window, exact location -> tier 2 time
        self.engine.set_source_status("ST02", True, "92", approx_leave_time="20:25", destination="Library", walk_minutes=10)
        # ST03: no leave time (flexible), exact location -> tier 1 time
        self.engine.set_source_status("ST03", True, "93", approx_leave_time="", destination="Library")
        # ST04: inside time window (ETA 20:10), different destination -> tier 0 time, tier 3 loc
        self.engine.set_source_status("ST04", True, "94", approx_leave_time="20:00", destination="Gate 2", walk_minutes=10)
        # ST05: inside time window (ETA 20:10), exact location -> tier 0 time, tier 0 loc (BEST!)
        self.engine.set_source_status("ST05", True, "95", approx_leave_time="20:00", destination="library", walk_minutes=10)

        ranked = self.engine.rank_sources_for_order(order.order_id)
        self.assertEqual([s["student_id"] for s in ranked], ["ST05", "ST04", "ST03", "ST02"])

    def test_five_minute_buffer_timeout_releases_and_lowers_s_honor_score(self) -> None:
        order = self.engine.create_order("ST01", "Juice", "AB1", "20:00", "20:30", "91")
        self.engine.set_source_status("ST04", True, "94")
        self.engine.accept_order("ST04", order.order_id)
        self.assertEqual(self.engine.students["ST04"].honor_score(), 100)

        # +4 minutes: still held
        self.engine.advance_time(4)
        self.assertEqual(order.status, STATE_ACCEPTED)

        # +1 more minute (= +5 min exact deadline): auto-released back to OPEN!
        res = self.engine.advance_time(1)
        self.assertEqual(order.status, STATE_OPEN)
        self.assertIsNone(order.carrier_id)
        self.assertLess(self.engine.students["ST04"].honor_score(), 100)
        self.assertEqual(len(res["triggered"]), 1)
        self.assertEqual(res["triggered"][0]["action"], "BUFFER_TIMEOUT")

        # Same source listing cannot re-accept the timed-out order
        with self.assertRaises(RelayError):
            self.engine.accept_order("ST04", order.order_id)

    def test_cancel_before_bill_allowed_and_impacts_r_honor_if_accepted(self) -> None:
        # Cancel while OPEN: allowed, no honor penalty
        o1 = self.engine.create_order("ST01", "Tea", "Block A", "20:00", "20:20", "91")
        self.engine.cancel_order_by_receiver("ST01", o1.order_id)
        self.assertEqual(o1.status, STATE_CANCELLED)
        self.assertEqual(self.engine.students["ST01"].honor_score(), 100)

        # Cancel after S accepted (before billing): allowed, drops R honor score
        o2 = self.engine.create_order("ST01", "Coffee", "Block A", "20:00", "20:20", "91")
        self.engine.set_source_status("ST04", True, "94")
        self.engine.accept_order("ST04", o2.order_id)
        self.engine.cancel_order_by_receiver("ST01", o2.order_id)
        self.assertEqual(o2.status, STATE_CANCELLED)
        self.assertLess(self.engine.students["ST01"].honor_score(), 100)

    def test_source_withdraw_before_bill_reopens_order(self) -> None:
        o = self.engine.create_order("ST01", "Dosa", "H2", "20:00", "20:30", "91")
        self.engine.set_source_status("ST04", True, "94")
        self.engine.set_source_status("ST05", True, "95")
        self.engine.accept_order("ST04", o.order_id)
        self.engine.withdraw_by_source("ST04", o.order_id, reason="left early")

        self.assertEqual(o.status, STATE_OPEN)
        self.assertLess(self.engine.students["ST04"].honor_score(), 100)
        # ST05 can still pick it up
        self.engine.accept_order("ST05", o.order_id)
        self.assertEqual(o.carrier_id, "ST05")

    def test_one_to_one_capacity_and_self_order_block(self) -> None:
        o1 = self.engine.create_order("ST01", "Idli", "H1", "20:00", "20:30", "91")
        o2 = self.engine.create_order("ST02", "Vada", "H1", "20:00", "20:30", "92")
        self.engine.set_source_status("ST01", True, "91")
        self.engine.set_source_status("ST04", True, "94")

        # Cannot accept own order
        with self.assertRaises(RelayError):
            self.engine.accept_order("ST01", o1.order_id)

        # 1R-1S limit on ST04
        self.engine.accept_order("ST04", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.accept_order("ST04", o2.order_id)

    def test_invalid_inputs_and_open_order_expiry(self) -> None:
        with self.assertRaises(RelayError):
            self.engine.create_order("ST01", "Pasta", "", "20:05", "20:20", "91")
        with self.assertRaises(RelayError):
            self.engine.create_order("ST01", "Pasta", "H3", "20:30", "20:10", "91")
        with self.assertRaises(RelayError):
            self.engine.create_order("ST01", "Pasta", "H3", "19:00", "19:40", "91")

        # Open order expires after latest_delivery passes
        o = self.engine.create_order("ST01", "Maggi", "H3", "19:55", "20:00", "91")
        self.engine.advance_time(11)  # 20:01
        self.assertEqual(o.status, STATE_EXPIRED)

    def test_duplicate_rating_blocked_and_reset(self) -> None:
        o = self.engine.create_order("ST01", "Roll", "H4", "20:00", "20:20", "91")
        self.engine.set_source_status("ST04", True, "94")
        self.engine.accept_order("ST04", o.order_id)
        self.engine.mark_billed("ST04", o.order_id, "20:15")
        otp = self.engine.get_receiver_view("ST01")["my_orders"][0]["otp"]
        self.engine.verify_otp_and_complete("ST04", o.order_id, otp)
        self.engine.submit_rating("ST01", o.order_id, 5)
        with self.assertRaises(RelayError):
            self.engine.submit_rating("ST01", o.order_id, 3)

        self.engine.reset()
        self.assertEqual(self.engine.orders, {})
        self.assertEqual(self.engine.sources, {})
        self.assertEqual(self.engine.now, 19 * 60 + 50)


if __name__ == "__main__":
    unittest.main()
