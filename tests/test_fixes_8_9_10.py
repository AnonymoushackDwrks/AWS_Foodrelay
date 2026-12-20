"""Tests for FIX-8 (chat notifier), FIX-9 (cancel revert + penalty rating), and FIX-10 (fuzzy location matcher)."""

from pathlib import Path
import json
import threading
import unittest
import urllib.request

from relay import (
    RelayEngine,
    RelayError,
    STATE_BILLED,
    STATE_CANCELLED,
    STATE_CANCELLED_MUTUAL,
    STATE_CANCEL_REQUESTED,
    STATE_DELIVERING,
    compute_location_similarity,
    locations_match,
)
from server import create_server


class TestLocationSimilarityMatcher(unittest.TestCase):
    def test_exact_and_punctuation_variants(self):
        self.assertEqual(compute_location_similarity("Hostel B Block", "hostel-b, block")["percent"], 100)
        self.assertEqual(compute_location_similarity("Hostel B Block", "hostel b block")["match_type"], "exact")
        self.assertTrue(locations_match("Main Library", "main  library"))

    def test_abbreviation_typo_and_reorder_matches(self):
        abbr = compute_location_similarity("Hostel B Blk", "Hostel B Block")
        self.assertTrue(abbr["matched"], f"Expected abbr match, got {abbr}")
        self.assertEqual(abbr["percent"], 100)

        typo = compute_location_similarity("Hostle B", "Hostel B")
        self.assertTrue(typo["matched"], f"Expected typo match, got {typo}")
        self.assertGreaterEqual(typo["percent"], 65)

        reorder = compute_location_similarity("B Block Hostel", "Hostel B Block")
        self.assertTrue(reorder["matched"], f"Expected reorder match, got {reorder}")
        self.assertGreaterEqual(reorder["percent"], 85)

        partial = compute_location_similarity("Hostel B", "Hostel B Lobby")
        self.assertTrue(partial["matched"], f"Expected partial match, got {partial}")

    def test_distinct_building_identifiers_do_not_match(self):
        self.assertFalse(locations_match("Hostel A", "Hostel B"))
        self.assertFalse(locations_match("Block 1", "Block 2"))
        self.assertFalse(locations_match("Hostel C", "Academic Block"))
        self.assertEqual(compute_location_similarity("Hostel A", "Hostel B")["match_type"], "different")

    def test_ranking_prefers_fuzzy_match_over_different_location(self):
        engine = RelayEngine(seed=1)
        engine.set_source_status("ST04", True, destination="Hostel B Block", approx_leave_time="20:00", walk_minutes=10)
        engine.set_source_status("ST05", True, destination="Hostel A Block", approx_leave_time="20:00", walk_minutes=10)
        order = engine.create_order(
            receiver_id="ST01",
            food="Dosa",
            location="Hstl B Blk",
            earliest_delivery="20:00",
            latest_delivery="20:30",
            contact_number="9000000001",
        )
        ranked = engine.rank_sources_for_order(order.order_id)
        self.assertEqual(ranked[0]["student_id"], "ST04")
        self.assertEqual(ranked[0]["loc_tier"], 0)
        self.assertEqual(ranked[0]["loc_score"], 100)
        self.assertEqual(ranked[1]["student_id"], "ST05")
        self.assertEqual(ranked[1]["loc_tier"], 3)


class TestCancelRevertAndPenaltyRating(unittest.TestCase):
    def _create_billed_order(self, engine: RelayEngine):
        engine.set_source_status("ST04", True, destination="Hostel B", approx_leave_time="20:00", walk_minutes=10)
        order = engine.create_order(
            receiver_id="ST01",
            food="Biryani",
            location="Hostel B",
            earliest_delivery="20:00",
            latest_delivery="20:30",
            contact_number="9000000001",
        )
        engine.accept_order("ST04", order.order_id)
        engine.mark_billed("ST04", order.order_id, expected_delivery_time="20:20", bill_ref="BILL-99")
        return order

    def test_revert_cancel_request_restores_billed_and_delivering_and_keeps_otp(self):
        engine = RelayEngine(seed=2)
        order = self._create_billed_order(engine)
        original_otp = order.otp
        self.assertIsNotNone(original_otp)

        engine.request_mutual_cancel("ST01", order.order_id, reason="Ordered wrong item")
        self.assertEqual(order.status, STATE_CANCEL_REQUESTED)
        # OTP must remain visible to receiver in CANCEL_REQUESTED view
        r_view = engine.get_receiver_view("ST01")
        self.assertEqual(r_view["my_orders"][0]["otp"], original_otp)

        engine.revert_cancel_request("ST01", order.order_id, note="Changed mind, please deliver")
        self.assertEqual(order.status, STATE_BILLED)
        self.assertIsNone(order.cancel_requested_by)
        self.assertEqual(order.cancel_reason, "")
        self.assertEqual(order.otp, original_otp)

        # Also test reverting from DELIVERING state by carrier
        engine.mark_delivering("ST04", order.order_id)
        engine.request_mutual_cancel("ST04", order.order_id, reason="Spill scare")
        self.assertEqual(order.status, STATE_CANCEL_REQUESTED)
        engine.revert_cancel_request("ST04", order.order_id, note="False alarm")
        self.assertEqual(order.status, STATE_DELIVERING)

    def test_cancel_penalty_rating_deducts_points_for_both_sides(self):
        engine = RelayEngine(seed=3)
        order = self._create_billed_order(engine)
        engine.request_mutual_cancel("ST01", order.order_id, reason="Prank order test")
        engine.respond_to_cancel_request("ST04", order.order_id, approve=True, note="Agreed to cancel")
        self.assertEqual(order.status, STATE_CANCELLED_MUTUAL)

        # Opposite party (S) rates R's cancellation reason: -5 pts
        engine.submit_cancel_penalty_rating("ST04", order.order_id, 5, note="Not a valid reason")
        self.assertEqual(engine.get_points_balance("ST01"), -5)
        self.assertEqual(order.s_cancel_penalty_on_r, 5)

        # Opposite party (R) rates S's cancellation validity: 0 pts (no deduction)
        engine.submit_cancel_penalty_rating("ST01", order.order_id, 0, note="S responded politely")
        self.assertEqual(engine.get_points_balance("ST04"), 0)
        self.assertEqual(order.r_cancel_penalty_on_s, 0)

        # Duplicate rating and out-of-range penalty are rejected
        with self.assertRaises(RelayError):
            engine.submit_cancel_penalty_rating("ST04", order.order_id, 3)
        with self.assertRaises(RelayError):
            engine.submit_cancel_penalty_rating("ST01", order.order_id, 15)

    def test_pre_bill_cancel_preserves_reason_and_allows_penalty_rating(self):
        engine = RelayEngine(seed=4)
        engine.set_source_status("ST04", True, destination="Hostel B", approx_leave_time="20:00", walk_minutes=10)
        order = engine.create_order(
            receiver_id="ST01",
            food="Tea",
            location="Hostel B",
            earliest_delivery="20:00",
            latest_delivery="20:30",
            contact_number="9000000001",
        )
        engine.accept_order("ST04", order.order_id)
        engine.cancel_order_by_receiver("ST01", order.order_id, reason="Had to leave campus")
        self.assertEqual(order.status, STATE_CANCELLED)
        self.assertEqual(order.cancel_reason, "Had to leave campus")
        engine.submit_cancel_penalty_rating("ST04", order.order_id, 2, note="Short notice")
        self.assertEqual(engine.get_points_balance("ST01"), -2)


class TestServerRoutesForCancelFixes(unittest.TestCase):
    def test_cancel_revert_and_cancel_rate_http_routes(self):
        engine = RelayEngine(seed=5)
        server = create_server(host="127.0.0.1", port=0, engine=engine)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def post(path: str, payload: dict):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            post("/api/source/status", {
                "student_id": "ST04", "active": True, "destination": "Hostel B", "approx_leave_time": "20:00", "walk_minutes": 10
            })
            created = post("/api/orders", {
                "receiver_id": "ST01", "food": "Maggi", "location": "Hostel B",
                "earliest_delivery": "20:00", "latest_delivery": "20:30",
            })
            oid = created["order_id"]
            post("/api/orders/accept", {"student_id": "ST04", "order_id": oid})
            post("/api/orders/bill", {"student_id": "ST04", "order_id": oid, "expected_delivery_time": "20:20"})
            post("/api/orders/cancel-request", {"actor_id": "ST01", "order_id": oid, "reason": "Test cancel"})

            reverted = post("/api/orders/cancel-revert", {"actor_id": "ST01", "order_id": oid, "note": "Keep it"})
            self.assertTrue(reverted["ok"])
            self.assertEqual(reverted["status"], STATE_BILLED)

            post("/api/orders/cancel-request", {"actor_id": "ST01", "order_id": oid, "reason": "Final cancel"})
            post("/api/orders/cancel-respond", {"actor_id": "ST04", "order_id": oid, "approve": True})
            rated = post("/api/orders/cancel-rate", {"rater_id": "ST04", "order_id": oid, "penalty_points": 4, "note": "Late cancel"})
            self.assertTrue(rated["ok"])
            self.assertEqual(engine.get_points_balance("ST01"), -4)
        finally:
            server.shutdown()
            server.server_close()


class TestUiWiringForFixes(unittest.TestCase):
    def test_chat_notifier_and_cancel_visibility_wiring(self):
        root = Path(__file__).resolve().parent.parent
        app_js = (root / "web" / "app.js").read_text(encoding="utf-8")
        receiver_html = (root / "web" / "receiver.html").read_text(encoding="utf-8")
        source_html = (root / "web" / "source.html").read_text(encoding="utf-8")
        styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")

        self.assertIn("seenPeerCounts", app_js)
        self.assertIn("Open Chat (${unread})", app_js)
        self.assertIn("New message from", app_js)
        self.assertIn("Revert Cancellation", app_js)
        self.assertIn("cancelPenaltyControls", app_js)
        self.assertIn("chat-has-unread", styles_css)

        self.assertIn('o.status === "CANCEL_REQUESTED"', receiver_html)
        self.assertIn('o.status === "CANCEL_REQUESTED"', source_html)
        self.assertIn("/api/orders/cancel-rate", receiver_html)
        self.assertIn("/api/orders/cancel-rate", source_html)
        self.assertIn("window.prompt(`Why are you cancelling", receiver_html)
        self.assertIn("window.prompt(`Why are you withdrawing", source_html)

    def test_urgent_cancel_overlay_click_and_minimize_wiring(self):
        root = Path(__file__).resolve().parent.parent
        app_js = (root / "web" / "app.js").read_text(encoding="utf-8")
        index_html = (root / "web" / "index.html").read_text(encoding="utf-8")

        self.assertIn('document.getElementById("cancelRequestOverlay")', app_js)
        self.assertIn("onCancellationClick", app_js)
        self.assertIn('id="cancelOverlayMinimizeBtn"', index_html)
        self.assertIn("__srDismissedCancelKey", index_html)
        self.assertIn("checklistDrafts", index_html)


if __name__ == "__main__":
    unittest.main()
