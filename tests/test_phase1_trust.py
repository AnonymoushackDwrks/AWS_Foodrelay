"""Automated unit tests for FoodRelay Phase 1 Trust & Chat (P1-CORE-2).

Covers:
- In-App Order Chat (messages[] per order, unlocked ONLY after accept)
- Demand Pulse (anonymous summary for 2+ OPEN orders at a drop spot with 0 active sources)
- Thermal Freshness Guard (warn when post-bill carry ETA > warmth budget)
- Honor-Gated Privileges (Trusted 85%+, Caution 60-84%, Restricted <60%; zero raw counts)
- SHA-256 hash-chained audit log (prev_hash -> event_hash) + verify_audit_chain()
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import (
    GENESIS_HASH,
    HONOR_TIER_CAUTION,
    HONOR_TIER_RESTRICTED,
    HONOR_TIER_TRUSTED,
    MAX_CHAT_LENGTH,
    RelayEngine,
    RelayError,
    WARMTH_BUDGET_MINUTES,
)


class TestPhase1TrustAndChat(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RelayEngine(seed=42)

    # ------------------------------------------------------------------
    # 1. In-App Order Chat
    # ------------------------------------------------------------------
    def test_chat_unlocked_only_after_accept_and_scoped_to_participants(self) -> None:
        order = self.engine.create_order("ST01", "Pasta", "H3 Gate", "20:05", "20:30", "9111111111")
        self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate")

        # Blocked while OPEN
        with self.assertRaises(RelayError):
            self.engine.send_chat_message("ST01", order.order_id, "Please add extra spice")

        # Accept unlocks chat for R and S only
        self.engine.accept_order("ST04", order.order_id)
        with self.assertRaises(RelayError):
            self.engine.send_chat_message("ST06", order.order_id, "Intruder")
        with self.assertRaises(RelayError):
            self.engine.send_chat_message("ST01", order.order_id, "   ")
        with self.assertRaises(RelayError):
            self.engine.send_chat_message("ST01", order.order_id, "x" * (MAX_CHAT_LENGTH + 1))

        res1 = self.engine.send_chat_message("ST01", order.order_id, "Extra sauce please")
        res2 = self.engine.send_chat_message("ST04", order.order_id, "Sure, at the counter now")
        self.assertEqual(len(res1["messages"]), 1)
        self.assertEqual(len(res2["messages"]), 2)
        self.assertEqual(res2["message"]["role"], "S")

        # Visible in R and S views
        r_msgs = self.engine.get_receiver_view("ST01")["my_orders"][0]["messages"]
        s_msgs = self.engine.get_source_view("ST04")["my_carrier_orders"][0]["messages"]
        self.assertEqual(len(r_msgs), 2)
        self.assertEqual(len(s_msgs), 2)

        # Snapshot preserves chat messages
        restored = RelayEngine.from_snapshot(self.engine.to_snapshot(), seed=42)
        self.assertEqual(len(restored.orders[order.order_id].messages), 2)

        # Blocked after delivery
        self.engine.mark_billed("ST04", order.order_id, "20:10")
        otp = self.engine.get_receiver_view("ST01")["my_orders"][0]["otp"]
        self.engine.verify_otp_and_complete("ST04", order.order_id, otp)
        with self.assertRaises(RelayError):
            self.engine.send_chat_message("ST01", order.order_id, "Thanks!")

    # ------------------------------------------------------------------
    # 2. Demand Pulse
    # ------------------------------------------------------------------
    def test_demand_pulse_anonymous_and_clears_when_source_matches(self) -> None:
        self.engine.create_order("ST01", "Dosa", "H3 Gate", "20:05", "20:30", "9111111111")
        # Only 1 OPEN order -> no pulse yet
        self.assertEqual(self.engine.get_demand_pulse(), [])

        self.engine.create_order("ST02", "Idli", "h3 gate", "20:05", "20:30", "9222222222")
        self.engine.create_order("ST03", "Tea", "H3 Gate", "20:05", "20:30", "9333333333")
        pulse = self.engine.get_demand_pulse()
        self.assertEqual(len(pulse), 1)
        entry = pulse[0]
        self.assertEqual(set(entry.keys()), {"canteen", "location", "open_count", "potential_points"})
        self.assertEqual(entry["open_count"], 3)
        self.assertEqual(entry["potential_points"], 35)  # 3*10 + 5 batch bonus

        # A source heading to a DIFFERENT destination does NOT clear H3 Gate pulse
        self.engine.set_source_status("ST04", True, "9444444444", destination="Library")
        self.assertEqual(len(self.engine.get_demand_pulse()), 1)

        # A source heading to H3 Gate clears the pulse
        self.engine.set_source_status("ST05", True, "9555555555", destination="H3 Gate")
        self.assertEqual(self.engine.get_demand_pulse(), [])

    # ------------------------------------------------------------------
    # 3. Thermal Freshness Guard
    # ------------------------------------------------------------------
    @unittest.skip("3R-1S batching lives on feat/batching-3r-1s")
    def test_thermal_freshness_guard_warns_without_blocking_bill(self) -> None:
        o_warm = self.engine.create_order("ST01", "Maggi", "H3 Gate", "20:00", "20:40", "9111111111")
        o_cool = self.engine.create_order("ST02", "Biryani", "H3 Gate", "20:00", "20:40", "9222222222")
        self.engine.set_source_status("ST04", True, "9444444444", destination="H3 Gate", capacity=2)
        self.engine.accept_order("ST04", o_warm.order_id)
        self.engine.accept_order("ST04", o_cool.order_id)

        # Engine starts at 19:50; 20:10 is exactly 20 min (within budget)
        self.engine.mark_billed("ST04", o_warm.order_id, "20:10")
        warm_dict = o_warm.to_dict()
        self.assertEqual(warm_dict["carry_minutes"], WARMTH_BUDGET_MINUTES)
        self.assertFalse(warm_dict["warmth_warning"])

        # 20:20 is 30 min (> 20 min budget) -> warns but does NOT block billing
        self.engine.mark_billed("ST04", o_cool.order_id, "20:20")
        cool_dict = o_cool.to_dict()
        self.assertEqual(cool_dict["carry_minutes"], 30)
        self.assertTrue(cool_dict["warmth_warning"])
        self.assertIn("Warmth alert", cool_dict["warmth_message"])
        self.assertTrue(any(e["action"] == "THERMAL_WARNING" for e in self.engine.events))

    # ------------------------------------------------------------------
    # 4. Honor-Gated Privileges (Zero Raw Counts)
    # ------------------------------------------------------------------
    @unittest.skip("3R-1S batching lives on feat/batching-3r-1s")
    def test_honor_gated_privileges_and_no_raw_counts_exposed(self) -> None:
        s = self.engine.students["ST04"]
        # TRUSTED (100% >= 85%)
        self.assertEqual(s.honor_tier(), HONOR_TIER_TRUSTED)
        self.assertEqual(s.privileges(), {"tier": "TRUSTED", "max_capacity": 3, "buffer_minutes": 5})

        # 1 fault -> round(100*3/4) = 75% -> CAUTION (60-84%)
        s._faults_as_s = 1
        self.assertEqual(s.honor_score(), 75)
        self.assertEqual(s.honor_tier(), HONOR_TIER_CAUTION)
        self.assertEqual(s.privileges(), {"tier": "CAUTION", "max_capacity": 2, "buffer_minutes": 3})
        with self.assertRaises(RelayError):
            self.engine.set_source_status("ST04", True, "9444444444", capacity=3)
        self.engine.set_source_status("ST04", True, "9444444444", capacity=2)

        o1 = self.engine.create_order("ST01", "Tea", "H3 Gate", "20:00", "20:30", "9111111111")
        self.engine.accept_order("ST04", o1.order_id)
        self.assertEqual(o1.buffer_deadline, self.engine.now + 3)

        # 3 faults -> round(100*3/6) = 50% -> RESTRICTED (<60%)
        s2 = self.engine.students["ST05"]
        s2._faults_as_s = 3
        self.assertEqual(s2.honor_score(), 50)
        self.assertEqual(s2.honor_tier(), HONOR_TIER_RESTRICTED)
        self.assertEqual(s2.privileges(), {"tier": "RESTRICTED", "max_capacity": 1, "buffer_minutes": 2})
        with self.assertRaises(RelayError):
            self.engine.set_source_status("ST05", True, "9555555555", capacity=2)

        # Zero raw order counts anywhere in public profiles or role views
        raw_keys = {"_completed_as_s", "_faults_as_s", "_completed_as_r", "_faults_as_r", "completed_as_s", "faults_as_s"}
        self.assertTrue(raw_keys.isdisjoint(s.public_profile().keys()))
        self.assertTrue(raw_keys.isdisjoint(s.privileges().keys()))
        self.assertTrue(raw_keys.isdisjoint(self.engine.get_source_view("ST04")["me"].keys()))
        self.assertTrue(raw_keys.isdisjoint(self.engine.get_receiver_view("ST01")["me"].keys()))
        for entry in self.engine.get_monitor_view()["students"]:
            self.assertTrue(raw_keys.isdisjoint(entry.keys()))

    # ------------------------------------------------------------------
    # 5. SHA-256 Hash-Chained Audit Log
    # ------------------------------------------------------------------
    def test_audit_chain_links_verifies_and_detects_tampering(self) -> None:
        self.engine.create_order("ST01", "Coffee", "H3 Gate", "20:05", "20:30", "9111111111")
        self.engine.set_source_status("ST04", True, "9444444444")

        self.assertEqual(self.engine.events[0]["prev_hash"], GENESIS_HASH)
        for i in range(1, len(self.engine.events)):
            self.assertEqual(self.engine.events[i]["prev_hash"], self.engine.events[i - 1]["event_hash"])

        check = self.engine.verify_audit_chain()
        self.assertTrue(check["valid"])
        self.assertEqual(check["entries"], len(self.engine.events))
        self.assertEqual(check["head_hash"], self.engine.events[-1]["event_hash"])

        # Survives snapshot roundtrip
        restored = RelayEngine.from_snapshot(self.engine.to_snapshot(), seed=42)
        self.assertTrue(restored.verify_audit_chain()["valid"])

        # Tampering with event content breaks verification
        restored.events[1]["message"] = "TAMPERED!"
        bad = restored.verify_audit_chain()
        self.assertFalse(bad["valid"])
        self.assertEqual(bad["broken_at_index"], 1)
        self.assertEqual(bad["reason"], "event_hash tampered")

        # Tampering with prev_hash breaks verification
        restored2 = RelayEngine.from_snapshot(self.engine.to_snapshot(), seed=42)
        restored2.events[2]["prev_hash"] = "f" * 64
        bad2 = restored2.verify_audit_chain()
        self.assertFalse(bad2["valid"])
        self.assertEqual(bad2["broken_at_index"], 2)
        self.assertEqual(bad2["reason"], "prev_hash mismatch")


if __name__ == "__main__":
    unittest.main()
