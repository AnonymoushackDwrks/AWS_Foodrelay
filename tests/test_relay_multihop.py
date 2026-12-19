"""Unit tests for standalone 2-leg relay POC (relay_multihop.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay_multihop import (
    LEG1_REWARD_POINTS,
    LEG2_REWARD_POINTS,
    MultiHopError,
    MultiHopRelayEngine,
    RELAY_BONUS_POINTS,
    STATE_AT_HUB,
    STATE_DELIVERED,
    STATE_LEG1_ASSIGNED,
    STATE_LEG2_ASSIGNED,
    calculate_split_rewards,
)


class TestMultiHopRelayPOC(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = MultiHopRelayEngine(seed=7)

    def test_full_two_leg_relay_happy_path_and_split_rewards(self) -> None:
        order = self.engine.create_order(
            receiver_id="ST01",
            food="Paneer Roll",
            canteen="Main Canteen",
            hub="Library Hub",
            destination="H8 Far Hostel",
        )
        # Assign Leg 1 (S1: Main Canteen -> Library Hub)
        self.engine.assign_leg1(order.order_id, "ST04")
        self.assertEqual(order.status, STATE_LEG1_ASSIGNED)
        hop1_otp = order.leg1.otp
        self.assertRegex(hop1_otp, r"^\d{4}$")

        # Wrong Hop-1 OTP rejected
        with self.assertRaises(MultiHopError):
            self.engine.complete_leg1_handoff(order.order_id, "ST04", "0000" if hop1_otp != "0000" else "9999")

        # Correct Hop-1 OTP -> AT_HUB, +6 pts to ST04
        self.engine.complete_leg1_handoff(order.order_id, "ST04", hop1_otp)
        self.assertEqual(order.status, STATE_AT_HUB)
        self.assertEqual(self.engine.get_points_balance("ST04"), LEG1_REWARD_POINTS)

        # Assign Leg 2 (S2: Library Hub -> H8 Far Hostel)
        self.engine.assign_leg2(order.order_id, "ST05")
        self.assertEqual(order.status, STATE_LEG2_ASSIGNED)
        hop2_otp = order.leg2.otp
        self.assertRegex(hop2_otp, r"^\d{4}$")
        self.assertNotEqual(hop1_otp, hop2_otp)

        # Receiver can see Hop-2 OTP, carrier S2 cannot
        self.assertEqual(order.to_dict(viewer_id="ST01")["leg2"]["otp"], hop2_otp)
        self.assertIsNone(order.to_dict(viewer_id="ST05")["leg2"]["otp"])

        # Correct Hop-2 OTP -> DELIVERED, +6 pts ST05 + 3 pt relay bonus = 15 total
        self.engine.complete_leg2_delivery(order.order_id, "ST05", hop2_otp)
        self.assertEqual(order.status, STATE_DELIVERED)
        self.assertEqual(self.engine.get_points_balance("ST04"), 6)
        self.assertEqual(self.engine.get_points_balance("ST05"), 6)
        self.assertEqual(self.engine.get_points_balance("RELAY_BONUS"), 3)
        self.assertEqual(self.engine.get_total_rewards_awarded(), 15)

        split = calculate_split_rewards()
        self.assertEqual(split, {"leg1_points": 6, "leg2_points": 6, "relay_bonus": 3, "total_points": 15})
        self.assertEqual(split["leg1_points"] + split["leg2_points"] + split["relay_bonus"], LEG1_REWARD_POINTS + LEG2_REWARD_POINTS + RELAY_BONUS_POINTS)

    def test_guardrails_prevent_skipping_legs_or_same_carrier(self) -> None:
        order = self.engine.create_order("ST01", "Dosa", "Main Canteen", "Central Hub", "H9")

        # Cannot assign Leg 2 before Leg 1 reaches hub
        with self.assertRaises(MultiHopError):
            self.engine.assign_leg2(order.order_id, "ST05")

        # Receiver cannot carry own order
        with self.assertRaises(MultiHopError):
            self.engine.assign_leg1(order.order_id, "ST01")

        # Same hub and destination rejected
        with self.assertRaises(MultiHopError):
            self.engine.create_order("ST01", "Tea", "Main Canteen", "H9", "h9")

        self.engine.assign_leg1(order.order_id, "ST04")
        self.engine.complete_leg1_handoff(order.order_id, "ST04", order.leg1.otp)

        # S1 cannot also carry Leg 2
        with self.assertRaises(MultiHopError):
            self.engine.assign_leg2(order.order_id, "ST04")

        # Wrong carrier cannot complete Leg 2
        self.engine.assign_leg2(order.order_id, "ST05")
        with self.assertRaises(MultiHopError):
            self.engine.complete_leg2_delivery(order.order_id, "ST06", order.leg2.otp)


if __name__ == "__main__":
    unittest.main()
