"""Edge-case regression tests for FoodRelay (Block B / Phase 2 QA Smoke).

Covers:
- Invalid HH:MM formats
- Past delivery / leave / billing windows
- Duplicate OTP completion and idempotent reward credit
- Capacity overflow and invalid capacity values
- Unilateral cancel / withdraw / source-OFF blocked after billing
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import (
    RelayEngine,
    RelayError,
    STATE_BILLED,
    STATE_CANCEL_REQUESTED,
    STATE_DELIVERED,
    STATE_DELIVERING,
    STATE_MANUAL_REVIEW,
    parse_hhmm,
)


class TestQAEdgeCases(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RelayEngine(seed=123)  # Starts at 19:50

    def test_invalid_hhmm_formats_rejected(self) -> None:
        bad_values = ["25:00", "24:00", "12:60", "9pm", "", "ab:cd", "-01:00", "19:50:00", 1234]
        for bad in bad_values:
            with self.subTest(value=bad):
                with self.assertRaises(RelayError):
                    parse_hhmm(bad)  # type: ignore[arg-type]

        # Also rejected end-to-end through create_order
        with self.assertRaises(RelayError):
            self.engine.create_order("ST01", "Tea", "H3 Gate", "25:10", "25:30", "9111111111")

    def test_past_windows_rejected(self) -> None:
        # Past delivery window (now is 19:50)
        with self.assertRaises(RelayError):
            self.engine.create_order("ST01", "Dosa", "H3 Gate", "19:00", "19:49", "9111111111")

        # Earliest after latest
        with self.assertRaises(RelayError):
            self.engine.create_order("ST01", "Dosa", "H3 Gate", "20:30", "20:10", "9111111111")

        # Past approx_leave_time on source
        with self.assertRaises(RelayError):
            self.engine.set_source_status("ST04", True, "9444444444", approx_leave_time="19:40")

        # Past expected_bill_time and expected_delivery_time
        order = self.engine.create_order("ST01", "Pasta", "H3 Gate", "20:00", "20:30", "9111111111")
        self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate")
        self.engine.accept_order("ST04", order.order_id)
        with self.assertRaises(RelayError):
            self.engine.set_expected_bill_time("ST04", order.order_id, "19:45")
        with self.assertRaises(RelayError):
            self.engine.mark_billed("ST04", order.order_id, "19:45")

    def test_duplicate_otp_and_wrong_otp_rejected_idempotently(self) -> None:
        order = self.engine.create_order("ST01", "Roll", "H3 Gate", "20:00", "20:30", "9111111111")
        self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate")
        self.engine.accept_order("ST04", order.order_id)
        self.engine.mark_billed("ST04", order.order_id, "20:10")
        otp = order.otp
        assert otp is not None

        # Wrong OTP leaves state BILLED with 0 points
        wrong = "0000" if otp != "0000" else "9999"
        with self.assertRaises(RelayError):
            self.engine.verify_otp_and_complete("ST04", order.order_id, wrong)
        self.assertEqual(order.status, STATE_BILLED)
        self.assertEqual(self.engine.get_points_balance("ST04"), 0)

        # Correct OTP completes delivery and credits +10 pts once
        self.engine.verify_otp_and_complete("ST04", order.order_id, otp)
        self.assertEqual(order.status, STATE_DELIVERED)
        self.assertEqual(self.engine.get_points_balance("ST04"), 10)

        # Duplicate OTP submission is blocked and does not double-credit points
        with self.assertRaises(RelayError):
            self.engine.verify_otp_and_complete("ST04", order.order_id, otp)
        self.assertEqual(self.engine.get_points_balance("ST04"), 10)

    @unittest.skip("3R-1S batching lives on feat/batching-3r-1s")
    def test_capacity_overflow_and_invalid_values_blocked(self) -> None:
        for bad_cap in (0, -1, 4, "abc"):
            with self.subTest(capacity=bad_cap):
                with self.assertRaises(RelayError):
                    self.engine.set_source_status("ST04", True, "9444444444", capacity=bad_cap)

        # Fill capacity=3 completely, then verify 4th order overflows and fails
        self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate", capacity=3)
        orders = [
            self.engine.create_order("ST01", f"Item {i}", "H3 Gate", "20:00", "20:30", "9111111111")
            for i in range(4)
        ]
        for order in orders[:3]:
            self.engine.accept_order("ST04", order.order_id)

        with self.assertRaises(RelayError):
            self.engine.accept_order("ST04", orders[3].order_id)

        # Cannot shrink capacity below current active order count
        with self.assertRaises(RelayError):
            self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate", capacity=2)

    def test_unilateral_cancel_and_source_off_blocked_after_billing(self) -> None:
        o1 = self.engine.create_order("ST01", "Biryani", "H3 Gate", "20:00", "20:30", "9111111111")
        self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate")
        self.engine.accept_order("ST04", o1.order_id)
        self.engine.mark_billed("ST04", o1.order_id, "20:10")
        self.assertEqual(o1.status, STATE_BILLED)

        # Blocked in BILLED
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.withdraw_by_source("ST04", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.set_source_status("ST04", False)

        # Blocked in DELIVERING
        self.engine.mark_delivering("ST04", o1.order_id)
        self.assertEqual(o1.status, STATE_DELIVERING)
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.withdraw_by_source("ST04", o1.order_id)

        # Blocked in CANCEL_REQUESTED (must go through mutual respond)
        self.engine.request_mutual_cancel("ST01", o1.order_id, reason="leaving campus")
        self.assertEqual(o1.status, STATE_CANCEL_REQUESTED)
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.withdraw_by_source("ST04", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.set_source_status("ST04", False)

        # Reject -> MANUAL_REVIEW: still blocked from unilateral cancel/withdraw
        self.engine.respond_to_cancel_request("ST04", o1.order_id, approve=False, note="food ready")
        self.assertEqual(o1.status, STATE_MANUAL_REVIEW)
        with self.assertRaises(RelayError):
            self.engine.cancel_order_by_receiver("ST01", o1.order_id)
        with self.assertRaises(RelayError):
            self.engine.withdraw_by_source("ST04", o1.order_id)


if __name__ == "__main__":
    unittest.main()
