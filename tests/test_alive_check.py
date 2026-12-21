"""Tests for the 2x -> 3x 'Are You Alive?' post-billing heartbeat and hard-cap expiry."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from lambda_handler import handle_event as lambda_handler
from relay import (
    ALIVE_GHOST_FAULT_WEIGHT,
    ALIVE_MIN_X_MINUTES,
    STATE_BILLED,
    STATE_EXPIRED,
    RelayEngine,
    RelayError,
    format_hhmm,
)
from store import InMemoryStore


def _make_billed_order(eta_minutes: int = 10) -> tuple[RelayEngine, str, str, str]:
    """Create a fresh RelayEngine with one billed order (receiver=ST01, carrier=ST04)."""
    engine = RelayEngine(seed=11)
    engine.set_source_status("ST04", True, destination="Hostel B", approx_leave_time=format_hhmm(engine.now), walk_minutes=10)
    order = engine.create_order(
        receiver_id="ST01",
        food="Masala Dosa",
        location="Hostel B",
        earliest_delivery=format_hhmm(engine.now),
        latest_delivery=format_hhmm(engine.now + 120),
        contact_number="9000000001",
    )
    engine.accept_order("ST04", order.order_id)
    engine.mark_billed(
        "ST04",
        order.order_id,
        expected_delivery_time=format_hhmm(engine.now + eta_minutes),
        bill_ref="B101",
    )
    return engine, order.order_id, "ST01", "ST04"


class TestAliveCheckEngine(unittest.TestCase):
    def test_unlocks_at_2x_and_enforces_min_x_floor(self) -> None:
        # Santa enters x = 1 min; floor clamps x = 5 -> 2x = 10 min, 3x = 15 min
        engine, oid, r_id, _ = _make_billed_order(eta_minutes=1)
        order = engine.orders[oid]
        self.assertEqual(order.alive_x_minutes(), ALIVE_MIN_X_MINUTES)
        self.assertEqual(order.alive_unlock_at(), order.billed_at + 2 * ALIVE_MIN_X_MINUTES)
        self.assertEqual(order.alive_hard_deadline(), order.billed_at + 3 * ALIVE_MIN_X_MINUTES)

        # Too early (at +5 min) -> rejected
        engine.advance_time(5)
        with self.assertRaises(RelayError):
            engine.ping_santa_alive(r_id, oid)

        # At 2x (+10 min) -> allowed
        engine.advance_time(5)
        updated = engine.ping_santa_alive(r_id, oid)
        self.assertEqual(updated.alive_ping_at, engine.now)
        self.assertEqual(updated.alive_ping_by, r_id)

    def test_santa_acks_alive_then_expires_at_3x_with_zero_penalty(self) -> None:
        engine, oid, r_id, s_id = _make_billed_order(eta_minutes=10)
        initial_faults = engine.students[s_id]._faults_as_s

        engine.advance_time(20)  # 2x
        engine.ping_santa_alive(r_id, oid)
        engine.ack_santa_alive(s_id, oid)
        self.assertIsNotNone(engine.orders[oid].alive_ack_at)

        # Still active before 3x
        engine.advance_time(9)
        self.assertEqual(engine.orders[oid].status, STATE_BILLED)

        # At 3x -> expires cleanly with zero honor penalty
        engine.advance_time(1)
        order = engine.orders[oid]
        self.assertEqual(order.status, STATE_EXPIRED)
        self.assertEqual(order.expired_by, "ALIVE_TIMEOUT")
        self.assertIsNone(order.otp)
        self.assertEqual(engine.students[s_id]._faults_as_s, initial_faults)

    def test_santa_ghosts_after_ping_applies_heavy_penalty(self) -> None:
        engine, oid, r_id, s_id = _make_billed_order(eta_minutes=10)
        initial_faults = engine.students[s_id]._faults_as_s

        engine.advance_time(20)  # 2x
        engine.ping_santa_alive(r_id, oid)
        engine.advance_time(10)  # 3x, no ack

        order = engine.orders[oid]
        self.assertEqual(order.status, STATE_EXPIRED)
        self.assertEqual(order.expired_by, "SANTA_GHOSTED")
        self.assertIsNone(order.otp)
        self.assertEqual(engine.students[s_id]._faults_as_s, initial_faults + ALIVE_GHOST_FAULT_WEIGHT)

    def test_hard_cap_auto_expires_even_if_nobody_pings_for_3_days(self) -> None:
        engine, oid, _, s_id = _make_billed_order(eta_minutes=10)
        initial_faults = engine.students[s_id]._faults_as_s

        engine.advance_time(120)  # Past 3x ETA and hard cap with zero user pings
        order = engine.orders[oid]
        self.assertEqual(order.status, STATE_EXPIRED)
        self.assertEqual(order.expired_by, "SANTA_GHOSTED")
        self.assertEqual(engine.students[s_id]._faults_as_s, initial_faults + ALIVE_GHOST_FAULT_WEIGHT)

    def test_cancel_requested_cannot_dodge_3x_expiry(self) -> None:
        engine, oid, r_id, s_id = _make_billed_order(eta_minutes=10)
        engine.request_mutual_cancel(r_id, oid, reason="Need to leave")
        self.assertEqual(engine.orders[oid].status, "CANCEL_REQUESTED")

        engine.advance_time(30)  # 3x
        order = engine.orders[oid]
        self.assertEqual(order.status, STATE_EXPIRED)
        self.assertEqual(order.expired_by, "SANTA_GHOSTED")
        self.assertIsNone(order.otp)

    def test_snapshot_roundtrip_preserves_alive_fields(self) -> None:
        engine, oid, r_id, s_id = _make_billed_order(eta_minutes=10)
        engine.advance_time(20)
        engine.ping_santa_alive(r_id, oid)
        engine.ack_santa_alive(s_id, oid)

        restored = RelayEngine.from_snapshot(engine.to_snapshot())
        o = restored.orders[oid]
        self.assertEqual(o.alive_ping_by, r_id)
        self.assertIsNotNone(o.alive_ping_at)
        self.assertIsNotNone(o.alive_ack_at)


class TestAliveCheckLambdaAndUi(unittest.TestCase):
    def test_lambda_alive_ping_and_ack_routes(self) -> None:
        store = InMemoryStore()
        engine, oid, r_id, s_id = _make_billed_order(eta_minutes=10)
        engine.advance_time(20)
        store.save(engine.to_snapshot(), expected_version=0)

        def _invoke(path: str, payload: dict) -> tuple[int, dict]:
            resp = lambda_handler(
                {
                    "requestContext": {"http": {"method": "POST", "path": path}},
                    "rawPath": path,
                    "headers": {"content-type": "application/json"},
                    "body": json.dumps(payload),
                },
                store=store,
            )
            return resp["statusCode"], json.loads(resp["body"])

        code, body = _invoke("/api/orders/alive-ping", {"receiver_id": r_id, "order_id": oid})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["ok"])
        self.assertIsNotNone(body["alive_ping_at"])

        code2, body2 = _invoke("/api/orders/alive-ack", {"carrier_id": s_id, "order_id": oid})
        self.assertEqual(code2, 200, body2)
        self.assertTrue(body2["ok"])
        self.assertIsNotNone(body2["alive_ack_at"])

    def test_index_html_wires_alive_check_ui(self) -> None:
        root = Path(__file__).resolve().parent.parent
        html = (root / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("data-alive-ping", html)
        self.assertIn("data-alive-ack", html)
        self.assertIn("/api/orders/alive-ping", html)
        self.assertIn("/api/orders/alive-ack", html)


if __name__ == "__main__":
    unittest.main()
