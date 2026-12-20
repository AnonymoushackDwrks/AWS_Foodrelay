"""Unit, privacy, HTTP API, AWS DynamoDB Lambda, JS smoke, and browser tests for GPS Radar."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from urllib import error, request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import lambda_handler
from aws_store import DynamoDBStore
from gps_radar import (
    DynamoDBGpsStore,
    InMemoryGpsStore,
    STALE_AFTER_SECONDS,
    bearing_degrees,
    compass_label,
    format_age_label,
    get_gps_status_for_student,
    haversine_meters,
    round_accuracy_band,
    round_distance_bucket,
    stop_gps_sharing,
    update_gps_location,
)
from relay import Order, RelayEngine, RelayError, STATE_DELIVERING
from server import create_server

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - optional browser suite in minimal CI
    sync_playwright = None  # type: ignore[assignment]

FORBIDDEN_COORD_KEYS = {
    "lat",
    "lng",
    "carrier_lat",
    "carrier_lng",
    "receiver_lat",
    "receiver_lng",
    "start_lat",
    "start_lng",
}


def _collect_keys(obj: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k))
            keys.update(_collect_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_collect_keys(item))
    return keys


class MockGpsDynamoClient:
    def __init__(self) -> None:
        self.tables: dict[str, dict[str, dict[str, Any]]] = {}

    def _table(self, name: str) -> dict[str, dict[str, Any]]:
        return self.tables.setdefault(name, {})

    def get_item(self, TableName: str, Key: dict[str, Any], ConsistentRead: bool = False) -> dict[str, Any]:
        item = self._table(TableName).get(Key["pk"]["S"])
        return {"Item": copy.deepcopy(item)} if item is not None else {}

    def put_item(
        self,
        TableName: str,
        Item: dict[str, Any],
        ConditionExpression: str | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._table(TableName)[Item["pk"]["S"]] = copy.deepcopy(Item)
        return {}

    def delete_item(self, TableName: str, Key: dict[str, Any]) -> dict[str, Any]:
        self._table(TableName).pop(Key["pk"]["S"], None)
        return {}


def _apigw_event(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    query: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "version": "2.0",
        "rawPath": path,
        "queryStringParameters": query or {},
        "headers": {},
        "requestContext": {"http": {"method": method, "path": path}},
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
    }


def _setup_delivering_order(
    engine: RelayEngine,
    *,
    receiver_id: str = "ST01",
    carrier_id: str = "ST04",
    food: str = "Pasta",
    location: str = "H3 Gate",
) -> tuple[str, str]:
    order = engine.create_order(
        receiver_id=receiver_id,
        food=food,
        location=location,
        earliest_delivery="20:05",
        latest_delivery="20:25",
        contact_number="9000000001",
    )
    engine.set_source_status(
        student_id=carrier_id,
        active=True,
        contact_number="9000000004",
        approx_leave_time="20:00",
        destination=location,
    )
    engine.accept_order(student_id=carrier_id, order_id=order.order_id)
    engine.mark_billed(
        student_id=carrier_id,
        order_id=order.order_id,
        expected_delivery_time="20:15",
        bill_ref="B100",
    )
    engine.mark_delivering(student_id=carrier_id, order_id=order.order_id)
    otp = next(o["otp"] for o in engine.get_receiver_view(receiver_id)["my_orders"] if o["order_id"] == order.order_id)
    return order.order_id, otp


class TestGpsMathAndFormatting(unittest.TestCase):
    def test_haversine_known_distances(self) -> None:
        self.assertAlmostEqual(haversine_meters(10.9027, 76.9006, 10.9027, 76.9006), 0.0, places=3)
        north_step = haversine_meters(10.9027, 76.9006, 10.9037, 76.9006)
        self.assertTrue(108.0 <= north_step <= 114.0, f"Unexpected 0.001 deg lat distance: {north_step}")

    def test_bearing_and_compass_labels(self) -> None:
        b_north = bearing_degrees(10.90, 76.90, 10.91, 76.90)
        self.assertEqual(b_north, 0)
        self.assertEqual(compass_label(b_north), "N")

        b_east = bearing_degrees(10.90, 76.90, 10.90, 76.91)
        self.assertEqual(b_east, 90)
        self.assertEqual(compass_label(b_east), "E")

        b_south = bearing_degrees(10.91, 76.90, 10.90, 76.90)
        self.assertEqual(b_south, 180)
        self.assertEqual(compass_label(b_south), "S")

    def test_rounded_distance_buckets_no_fake_precision(self) -> None:
        self.assertEqual(round_distance_bucket(12.3), (40, "Arriving now", "ARRIVING"))
        self.assertEqual(round_distance_bucket(72.8), (75, "Almost here (~75 m)", "NEAR"))
        self.assertEqual(round_distance_bucket(142.7), (150, "~150 m away", "APPROACHING"))
        self.assertEqual(round_distance_bucket(648.9), (650, "~650 m away", "EN_ROUTE"))
        self.assertEqual(round_distance_bucket(2134.5), (2100, "~2.1 km away", "FAR"))

    def test_accuracy_bands_and_age_labels(self) -> None:
        self.assertEqual(round_accuracy_band(12.2), (10, "Good (±10 m)"))
        self.assertEqual(round_accuracy_band(28.0), (30, "Fair (±30 m)"))
        self.assertEqual(round_accuracy_band(61.0), (60, "Rough (±60 m)"))
        self.assertEqual(round_accuracy_band(180.0), (180, "Low (±180 m)"))
        self.assertEqual(round_accuracy_band(12000.0), (12000, "Low (±12 km Wi-Fi/IP)"))
        self.assertEqual(format_age_label(2), "Updated just now")
        self.assertEqual(format_age_label(40), "Last seen 40s ago")
        self.assertEqual(format_age_label(75), "Last seen 1m 15s ago")


class TestGpsPrivacyAndLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RelayEngine(seed=11)
        self.gps_store = InMemoryGpsStore()

    def test_privacy_staleness_progress_and_stop(self) -> None:
        oid, _ = _setup_delivering_order(self.engine)
        t0 = 1_700_000_000

        r_pin = update_gps_location(
            self.engine,
            self.gps_store,
            student_id="ST01",
            order_id=oid,
            role="receiver",
            lat=10.9027,
            lng=76.9006,
            accuracy_m=15,
            now_epoch=t0,
        )
        self.assertFalse(_collect_keys(r_pin) & FORBIDDEN_COORD_KEYS)
        self.assertEqual(r_pin["proximity_stage"], "WAITING_CARRIER")

        s_start = update_gps_location(
            self.engine,
            self.gps_store,
            student_id="ST04",
            order_id=oid,
            role="source",
            lat=10.9062,
            lng=76.8990,
            accuracy_m=22,
            now_epoch=t0,
        )
        self.assertFalse(_collect_keys(s_start) & FORBIDDEN_COORD_KEYS)
        self.assertIn(s_start["proximity_stage"], {"APPROACHING", "EN_ROUTE"})
        self.assertGreaterEqual(s_start["eta_min"], 1)
        self.assertEqual(s_start["progress_pct"], 5)

        s_mid = update_gps_location(
            self.engine,
            self.gps_store,
            student_id="ST04",
            order_id=oid,
            role="source",
            lat=10.9041,
            lng=76.9000,
            accuracy_m=18,
            now_epoch=t0 + 10,
        )
        self.assertGreater(s_mid["progress_pct"], s_start["progress_pct"])

        r_view = get_gps_status_for_student(
            self.engine, self.gps_store, student_id="ST01", role="receiver", now_epoch=t0 + 12
        )
        self.assertFalse(_collect_keys(r_view) & FORBIDDEN_COORD_KEYS)
        self.assertEqual(len(r_view["orders"]), 1)
        self.assertFalse(r_view["orders"][0]["stale"])
        self.assertIsNotNone(r_view["orders"][0]["bearing_deg"])
        self.assertEqual(r_view["orders"][0]["bearing_deg"] % 15, 0)

        # Exact accuracy test mode (opt-in for isolated local testing only)
        exact_view = update_gps_location(
            self.engine,
            self.gps_store,
            student_id="ST04",
            order_id=oid,
            role="source",
            lat=10.9041,
            lng=76.9000,
            accuracy_m=4.2,
            now_epoch=t0 + 10,
            real_gps_enabled=True,
            exact_mode=True,
        )
        self.assertTrue(exact_view["exact_mode"])
        self.assertIsInstance(exact_view["distance_m"], float)
        self.assertIn("Exact (±4.2 m)", exact_view["accuracy_label"])
        self.assertIn("exact_debug", exact_view)
        self.assertAlmostEqual(exact_view["exact_debug"]["carrier"]["lat"], 10.9041)

        # When real_gps_enabled=False, exact_mode is strictly forced off
        blocked_exact = get_gps_status_for_student(
            self.engine,
            self.gps_store,
            student_id="ST01",
            role="receiver",
            now_epoch=t0 + 12,
            real_gps_enabled=False,
            exact_mode=True,
        )
        self.assertFalse(blocked_exact["exact_mode"])
        self.assertFalse(_collect_keys(blocked_exact) & FORBIDDEN_COORD_KEYS)

        stale_view = get_gps_status_for_student(
            self.engine,
            self.gps_store,
            student_id="ST01",
            role="receiver",
            now_epoch=t0 + 10 + STALE_AFTER_SECONDS + 15,
        )
        order_stale = stale_view["orders"][0]
        self.assertTrue(order_stale["stale"])
        self.assertEqual(order_stale["age_label"], f"Last seen {STALE_AFTER_SECONDS + 15}s ago")
        self.assertIn("screen locks", order_stale["notice"].lower())

        s_end = update_gps_location(
            self.engine,
            self.gps_store,
            student_id="ST04",
            order_id=oid,
            role="source",
            lat=10.9028,
            lng=76.9006,
            accuracy_m=10,
            now_epoch=t0 + 60,
        )
        self.assertEqual(s_end["proximity_stage"], "ARRIVING")
        self.assertEqual(s_end["progress_pct"], 100)
        self.assertEqual(s_end["eta_min"], 0)

        stopped_s = stop_gps_sharing(
            self.engine, self.gps_store, student_id="ST04", order_id=oid, role="source", now_epoch=t0 + 65
        )
        self.assertFalse(stopped_s["carrier_sharing"])
        self.assertTrue(stopped_s["receiver_pin_set"])

        stop_gps_sharing(
            self.engine, self.gps_store, student_id="ST01", order_id=oid, role="receiver", now_epoch=t0 + 66
        )
        self.assertIsNone(self.gps_store.get(oid))

    def test_auth_state_guards_and_real_gps_flag(self) -> None:
        order = self.engine.create_order(
            receiver_id="ST01",
            food="Roll",
            location="Library",
            earliest_delivery="20:05",
            latest_delivery="20:25",
            contact_number="9000000001",
        )
        self.engine.set_source_status(
            student_id="ST04",
            active=True,
            contact_number="9000000004",
            approx_leave_time="20:00",
            destination="Library",
        )
        self.engine.accept_order(student_id="ST04", order_id=order.order_id)

        # Carrier blocked before DELIVERING
        with self.assertRaises(RelayError):
            update_gps_location(
                self.engine, self.gps_store, student_id="ST04", order_id=order.order_id, role="source", lat=10.9, lng=76.9
            )

        # Receiver allowed while ACCEPTED
        res = update_gps_location(
            self.engine, self.gps_store, student_id="ST01", order_id=order.order_id, role="receiver", lat=10.9, lng=76.9
        )
        self.assertTrue(res["receiver_pin_set"])

        # Unrelated students blocked
        with self.assertRaises(RelayError):
            get_gps_status_for_student(
                self.engine, self.gps_store, student_id="ST02", role="receiver", order_id=order.order_id
            )
        with self.assertRaises(RelayError):
            update_gps_location(
                self.engine, self.gps_store, student_id="ST05", order_id=order.order_id, role="source", lat=10.9, lng=76.9
            )

        # Outside isolated testing (real_gps_enabled=False), real GPS updates are blocked while simulated demo works
        self.engine.mark_billed(
            student_id="ST04", order_id=order.order_id, expected_delivery_time="20:15", bill_ref="B1"
        )
        self.engine.mark_delivering(student_id="ST04", order_id=order.order_id)
        with self.assertRaises(RelayError):
            update_gps_location(
                self.engine,
                self.gps_store,
                student_id="ST04",
                order_id=order.order_id,
                role="source",
                lat=10.9,
                lng=76.9,
                simulated=False,
                real_gps_enabled=False,
            )
        demo_ok = update_gps_location(
            self.engine,
            self.gps_store,
            student_id="ST04",
            order_id=order.order_id,
            role="source",
            lat=10.9035,
            lng=76.9002,
            simulated=True,
            real_gps_enabled=False,
        )
        self.assertTrue(demo_ok["simulated"])
        self.assertFalse(demo_ok["real_gps_enabled"])

        # Invalid coords / accuracy rejected
        for bad_lat, bad_lng, bad_acc in [(95, 76, 10), (10, 190, 10), (float("nan"), 76, 10), (10, 76, -5)]:
            with self.assertRaises(RelayError):
                update_gps_location(
                    self.engine,
                    self.gps_store,
                    student_id="ST04",
                    order_id=order.order_id,
                    role="source",
                    lat=bad_lat,
                    lng=bad_lng,
                    accuracy_m=bad_acc,
                )

    def test_multiple_simultaneous_receivers_and_multi_order_carrier_isolation(self) -> None:
        # Scenario 10: Multiple simultaneous receiver orders
        oid1, _ = _setup_delivering_order(self.engine, receiver_id="ST01", carrier_id="ST04", food="Pasta", location="H3 Gate")
        oid2, _ = _setup_delivering_order(self.engine, receiver_id="ST02", carrier_id="ST05", food="Coffee", location="Library")

        t0 = 1_700_000_100
        update_gps_location(self.engine, self.gps_store, student_id="ST01", order_id=oid1, role="receiver", lat=10.9027, lng=76.9006, now_epoch=t0)
        update_gps_location(self.engine, self.gps_store, student_id="ST04", order_id=oid1, role="source", lat=10.9062, lng=76.8990, now_epoch=t0)
        update_gps_location(self.engine, self.gps_store, student_id="ST02", order_id=oid2, role="receiver", lat=10.9010, lng=76.9020, now_epoch=t0)
        update_gps_location(self.engine, self.gps_store, student_id="ST05", order_id=oid2, role="source", lat=10.9011, lng=76.9020, now_epoch=t0)

        v1 = get_gps_status_for_student(self.engine, self.gps_store, student_id="ST01", role="receiver", now_epoch=t0 + 1)
        v2 = get_gps_status_for_student(self.engine, self.gps_store, student_id="ST02", role="receiver", now_epoch=t0 + 1)
        self.assertEqual([o["order_id"] for o in v1["orders"]], [oid1])
        self.assertEqual([o["order_id"] for o in v2["orders"]], [oid2])
        self.assertGreater(v1["orders"][0]["distance_m"], 200)
        self.assertEqual(v2["orders"][0]["proximity_stage"], "ARRIVING")

        # Scenario 11: One Santa delivering multiple orders simultaneously (isolated per-order GPS state)
        o_extra = Order(
            order_id="O99",
            receiver_id="ST03",
            food="Tea",
            canteen="Main Canteen",
            location="AB1",
            earliest_delivery=1205,
            latest_delivery=1225,
            contact_number="9000000003",
            created_at=1190,
            status=STATE_DELIVERING,
            source_id="SRC_MULTI",
            carrier_id="ST04",
        )
        self.engine.orders["O99"] = o_extra
        update_gps_location(self.engine, self.gps_store, student_id="ST03", order_id="O99", role="receiver", lat=10.9061, lng=76.8990, now_epoch=t0)
        update_gps_location(self.engine, self.gps_store, student_id="ST04", order_id="O99", role="source", lat=10.9062, lng=76.8990, now_epoch=t0)

        carrier_view = get_gps_status_for_student(self.engine, self.gps_store, student_id="ST04", role="source", now_epoch=t0 + 1)
        by_id = {item["order_id"]: item for item in carrier_view["orders"]}
        self.assertEqual(set(by_id.keys()), {oid1, "O99"})
        self.assertEqual(by_id["O99"]["proximity_stage"], "ARRIVING")
        self.assertGreater(by_id[oid1]["distance_m"], 200)


class TestGpsHttpAndAwsIntegration(unittest.TestCase):
    def test_gps_disabled_mode_preserves_full_order_and_credits_flow(self) -> None:
        # Scenario 1, 2, 3, 17: App with GPS disabled works 100% normally
        engine = RelayEngine(seed=5)
        server = create_server("127.0.0.1", 0, engine=engine, gps_enabled=False)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def get_raw(path: str) -> tuple[int, dict[str, Any]]:
                try:
                    with request.urlopen(f"{base}{path}") as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                except error.HTTPError as exc:
                    return exc.code, json.loads(exc.read().decode("utf-8"))

            def post(path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                req = request.Request(
                    f"{base}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with request.urlopen(req) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                except error.HTTPError as exc:
                    return exc.code, json.loads(exc.read().decode("utf-8"))

            st, res = get_raw("/api/gps/status?role=receiver&student_id=ST01")
            self.assertEqual(st, 403)
            self.assertFalse(res["ok"])
            self.assertFalse(res["gps_enabled"])

            st, upd = post("/api/gps/update", {"student_id": "ST01", "order_id": "O1", "role": "receiver", "lat": 10.9, "lng": 76.9})
            self.assertEqual(st, 403)

            # Normal order -> accept -> bill -> deliver -> OTP -> +10 credits & rating
            st, created = post("/api/orders", {
                "receiver_id": "ST01", "food": "Idli", "location": "H3 Gate",
                "earliest_delivery": "20:05", "latest_delivery": "20:25", "contact_number": "9000000001",
            })
            self.assertEqual(st, 201)
            oid = created["order_id"]
            self.assertEqual(post("/api/source/status", {"student_id": "ST04", "active": True, "contact_number": "94", "destination": "H3 Gate"})[0], 200)
            self.assertEqual(post("/api/orders/accept", {"student_id": "ST04", "order_id": oid})[0], 200)
            self.assertEqual(post("/api/orders/bill", {"student_id": "ST04", "order_id": oid, "expected_delivery_time": "20:20", "bill_ref": "B1"})[0], 200)
            self.assertEqual(post("/api/orders/delivering", {"student_id": "ST04", "order_id": oid})[0], 200)

            _, r_view = get_raw("/api/view/receiver?student_id=ST01")
            otp = r_view["data"]["my_orders"][0]["otp"]
            self.assertEqual(post("/api/orders/verify-otp", {"student_id": "ST04", "order_id": oid, "otp": otp})[0], 200)
            self.assertEqual(post("/api/orders/rate", {"rater_id": "ST01", "order_id": oid, "stars": 5})[0], 200)

            _, mon = get_raw("/api/view/monitor")
            self.assertEqual(mon["data"]["rewards_ledger"][0]["points"], 10)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_http_server_gps_routes_and_auto_clear(self) -> None:
        engine = RelayEngine(seed=3)
        gps_store = InMemoryGpsStore()
        server = create_server("127.0.0.1", 0, engine=engine, gps_store=gps_store)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def get(path: str) -> tuple[int, str]:
                try:
                    with request.urlopen(f"{base}{path}") as resp:
                        return resp.status, resp.read().decode("utf-8")
                except error.HTTPError as exc:
                    return exc.code, exc.read().decode("utf-8")

            def post(path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                req = request.Request(
                    f"{base}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with request.urlopen(req) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                except error.HTTPError as exc:
                    return exc.code, json.loads(exc.read().decode("utf-8"))

            status, js_body = get("/static/gps_radar.js")
            self.assertEqual(status, 200)
            self.assertIn("mountGpsRadar", js_body)

            oid, otp = _setup_delivering_order(engine)
            st, r_res = post("/api/gps/update", {
                "student_id": "ST01", "order_id": oid, "role": "receiver", "lat": 10.9027, "lng": 76.9006, "accuracy_m": 12
            })
            self.assertEqual(st, 200)
            self.assertFalse(_collect_keys(r_res) & FORBIDDEN_COORD_KEYS)

            st, s_res = post("/api/gps/update", {
                "student_id": "ST04", "order_id": oid, "role": "source", "lat": 10.9041, "lng": 76.9000, "accuracy_m": 20
            })
            self.assertEqual(st, 200)
            self.assertFalse(_collect_keys(s_res) & FORBIDDEN_COORD_KEYS)
            self.assertEqual(s_res["data"]["proximity_stage"], "APPROACHING")

            st, raw_status = get("/api/gps/status?role=receiver&student_id=ST01")
            self.assertEqual(st, 200)
            parsed = json.loads(raw_status)
            self.assertFalse(_collect_keys(parsed) & FORBIDDEN_COORD_KEYS)
            self.assertEqual(parsed["data"]["orders"][0]["distance_m"], 150)

            # Opt-in ?exact=1 on isolated loopback server returns exact distance & debug coords
            st_ex, raw_exact = get("/api/gps/status?role=receiver&student_id=ST01&exact=1")
            self.assertEqual(st_ex, 200)
            parsed_exact = json.loads(raw_exact)
            self.assertTrue(parsed_exact["data"]["exact_mode"])
            self.assertIn("exact_debug", parsed_exact["data"]["orders"][0])
            self.assertIsInstance(parsed_exact["data"]["orders"][0]["distance_m"], float)

            # OTP verify auto-clears stored GPS record
            st, _ = post("/api/orders/verify-otp", {"student_id": "ST04", "order_id": oid, "otp": otp})
            self.assertEqual(st, 200)
            self.assertIsNone(gps_store.get(oid))

            # Mutual cancel auto-clears stored GPS record
            oid_mc, _ = _setup_delivering_order(engine)
            post("/api/gps/update", {"student_id": "ST01", "order_id": oid_mc, "role": "receiver", "lat": 10.9027, "lng": 76.9006})
            post("/api/gps/update", {"student_id": "ST04", "order_id": oid_mc, "role": "source", "lat": 10.9041, "lng": 76.9000})
            self.assertIsNotNone(gps_store.get(oid_mc))
            post("/api/orders/cancel-request", {"actor_id": "ST01", "order_id": oid_mc, "reason": "Change"})
            post("/api/orders/cancel-respond", {"actor_id": "ST04", "order_id": oid_mc, "approve": True})
            self.assertIsNone(gps_store.get(oid_mc))

            # Pre-bill cancel auto-clears receiver pin
            o3 = engine.create_order(
                receiver_id="ST01", food="Tea", location="H3", earliest_delivery="20:05", latest_delivery="20:25", contact_number="91"
            )
            engine.accept_order(student_id="ST04", order_id=o3.order_id)
            post("/api/gps/update", {"student_id": "ST01", "order_id": o3.order_id, "role": "receiver", "lat": 10.9027, "lng": 76.9006})
            self.assertIsNotNone(gps_store.get(o3.order_id))
            post("/api/orders/cancel", {"receiver_id": "ST01", "order_id": o3.order_id, "reason": "Cancel test"})
            self.assertIsNone(gps_store.get(o3.order_id))

            # Reset clears any remaining GPS entries
            oid2, _ = _setup_delivering_order(engine)
            post("/api/gps/update", {
                "student_id": "ST01", "order_id": oid2, "role": "receiver", "lat": 10.9027, "lng": 76.9006
            })
            self.assertIsNotNone(gps_store.get(oid2))
            st, _ = post("/api/reset", {})
            self.assertEqual(st, 200)
            self.assertIsNone(gps_store.get(oid2))

            # Order Placed (Random) scenario activates S1..S6 and places W1..W6 orders with matching & non-matching destinations
            st, rand_res = post("/api/demo/scenario", {"scenario": "order_placed_random"})
            self.assertEqual(st, 200)
            self.assertEqual(len(rand_res["data"]["santas"]), 6)
            self.assertEqual(len(rand_res["data"]["orders"]), 6)
            self.assertGreaterEqual(rand_res["data"]["matched_count"], 4)
            s_dests = {s["destination"] for s in rand_res["data"]["santas"]}
            self.assertEqual(len(s_dests), 6)

            _, mon_raw = get("/api/view/monitor")
            mon_data = json.loads(mon_raw)["data"]
            self.assertEqual(len(mon_data["sources"]), 6)
            self.assertEqual(len(mon_data["orders"]), 6)
            self.assertIn("gps_by_order", mon_data)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_lambda_dynamodb_gps_isolated_from_session_lock_and_auth_guard(self) -> None:
        client = MockGpsDynamoClient()
        store = DynamoDBStore(table_name="FoodRelayGpsTest", client=client)

        def call(
            method: str,
            path: str,
            body: dict[str, Any] | None = None,
            query: dict[str, str] | None = None,
            **kwargs: Any,
        ) -> tuple[int, dict[str, Any]]:
            resp = lambda_handler.handle_event(_apigw_event(method, path, body=body, query=query), store=store, **kwargs)
            return resp["statusCode"], json.loads(resp["body"])

        # Seed order via Lambda
        st, created = call("POST", "/api/orders", {
            "receiver_id": "ST01", "food": "Soup", "location": "H3 Gate",
            "earliest_delivery": "20:05", "latest_delivery": "20:25", "contact_number": "9000000001",
        })
        self.assertEqual(st, 201)
        oid = created["order_id"]
        call("POST", "/api/source/status", {
            "student_id": "ST04", "active": True, "contact_number": "9000000004",
            "approx_leave_time": "20:00", "destination": "H3 Gate",
        })
        call("POST", "/api/orders/accept", {"student_id": "ST04", "order_id": oid})
        call("POST", "/api/orders/bill", {
            "student_id": "ST04", "order_id": oid, "expected_delivery_time": "20:15", "bill_ref": "B9",
        })
        call("POST", "/api/orders/delivering", {"student_id": "ST04", "order_id": oid})
        _, r_view = call("GET", "/api/view/receiver", query={"student_id": "ST01"})
        otp = r_view["data"]["my_orders"][0]["otp"]

        # Default AWS mode without auth tokens keeps real GPS disabled unless isolated real_gps_enabled=True
        st_blocked, err_blocked = call("POST", "/api/gps/update", {
            "student_id": "ST01", "order_id": oid, "role": "receiver", "lat": 10.9027, "lng": 76.9006, "simulated": False
        })
        self.assertEqual(st_blocked, 400)
        self.assertIn("disabled", err_blocked["error"].lower())

        # GPS disabled mode on Lambda returns 403 without affecting order routes
        st_off, _ = call("GET", "/api/gps/status", query={"student_id": "ST01", "role": "receiver"}, gps_enabled=False)
        self.assertEqual(st_off, 403)

        # Snapshot version before GPS pings
        ver_before, _ = store.load()

        # Rapid GPS updates use separate pk="GPS#<oid>" with ttl_epoch and do NOT bump SESSION#DEFAULT version
        st, r_pin = call("POST", "/api/gps/update", {
            "student_id": "ST01", "order_id": oid, "role": "receiver", "lat": 10.9027, "lng": 76.9006, "accuracy_m": 15
        }, real_gps_enabled=True)
        self.assertEqual(st, 200)
        st, s_ping = call("POST", "/api/gps/update", {
            "student_id": "ST04", "order_id": oid, "role": "source", "lat": 10.9041, "lng": 76.9000, "accuracy_m": 25, "exact": True
        }, real_gps_enabled=True)
        self.assertEqual(st, 200)
        # AWS mode ignores exact=True unless gps_exact_test=True is explicitly injected
        self.assertFalse(s_ping["data"]["exact_mode"])
        self.assertFalse(_collect_keys(r_pin) & FORBIDDEN_COORD_KEYS)
        self.assertFalse(_collect_keys(s_ping) & FORBIDDEN_COORD_KEYS)

        ver_after, _ = store.load()
        self.assertEqual(ver_before, ver_after, "GPS pings must not contend with SESSION#DEFAULT version")

        gps_item = client.tables["FoodRelayGpsTest"][f"GPS#{oid}"]
        self.assertIn("ttl_epoch", gps_item)
        self.assertGreater(int(gps_item["ttl_epoch"]["N"]), int(time.time()))

        # Verify OTP deletes GPS#<oid> from DynamoDB
        st, _ = call("POST", "/api/orders/verify-otp", {"student_id": "ST04", "order_id": oid, "otp": otp})
        self.assertEqual(st, 200)
        self.assertNotIn(f"GPS#{oid}", client.tables["FoodRelayGpsTest"])

    def test_dynamodb_gps_store_ignores_expired_ttl(self) -> None:
        client = MockGpsDynamoClient()
        gps_store = DynamoDBGpsStore(table_name="FoodRelayTtlTest", client=client, ttl_seconds=60)
        client.put_item(
            TableName="FoodRelayTtlTest",
            Item={
                "pk": {"S": "GPS#O9"},
                "gps_json": {"S": json.dumps({"carrier_lat": 10.9, "carrier_lng": 76.9})},
                "ttl_epoch": {"N": str(int(time.time()) - 5)},
            },
        )
        self.assertIsNone(gps_store.get("O9"))


class TestGpsRadarJsSmoke(unittest.TestCase):
    def test_gps_radar_js_exports_and_html_wiring(self) -> None:
        for page in ("index", "receiver", "source"):
            html = (ROOT / "web" / f"{page}.html").read_text(encoding="utf-8")
            self.assertIn('<script type="module" src="/static/gps_radar.js"></script>', html, page)

        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = r"""
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync("web/gps_radar.js", "utf8");
const mod = await import(`data:text/javascript;base64,${Buffer.from(src).toString("base64")}`);
assert.equal(mod.detectRoleAndStudent(new URL("http://localhost:8000/source?student=ST05")).role, "source");
assert.equal(mod.detectRoleAndStudent(new URL("http://localhost:8000/source?student=ST05")).studentId, "ST05");
assert.equal(mod.detectRoleAndStudent(new URL("http://localhost:8000/receiver")).studentId, "ST01");
assert.equal(mod.detectRoleAndStudent(new URL("http://localhost:8000/monitor")), null);

// Real app context detection on /
const realDoc = {
  getElementById(id) {
    if (id === "appShell") return { hidden: false };
    if (id === "modeSantaBtn") return { classList: { contains: (c) => c === "active" } };
    return null;
  },
};
const realStorage = {
  getItem: (k) => k === "santarelay_session_v1" ? JSON.stringify({ student_id: "MEERA_K" }) : null,
};
assert.deepEqual(mod.detectContext(new URL("http://localhost:8000/"), realDoc, realStorage), {
  surface: "real_app", role: "source", studentId: "MEERA_K",
});
assert.equal(mod.detectContext(new URL("http://localhost:8000/"), { getElementById: () => ({ hidden: true }) }, realStorage), null);

assert.equal(mod.stageTone("ARRIVING", false), "arriving");
assert.equal(mod.stageTone("ARRIVING", true), "stale");
assert.equal(mod.resolveGpsApiUrl("/api/gps/status", { getItem: (k) => k === "foodrelay_api_mode" ? "aws" : "https://abc.execute-api.us-east-1.amazonaws.com/" }), "https://abc.execute-api.us-east-1.amazonaws.com/api/gps/status");
const start = mod.interpolateDemoPoint(0, 5);
const end = mod.interpolateDemoPoint(5, 5);
assert.ok(start.lat > end.lat);

const mapSrc = readFileSync("web/map.js", "utf8");
const mapMod = await import(`data:text/javascript;base64,${Buffer.from(mapSrc).toString("base64")}`);
const metrics = mapMod.computeExactMapMetrics(
  { lat: 10.9027, lng: 76.9006 },
  { lat: 10.9041, lng: 76.9000 },
);
assert.ok(metrics.distance_m > 160 && metrics.distance_m < 180);
assert.equal(typeof metrics.bearing_deg, "number");
assert.equal(mapMod.HIGH_ACCURACY_GEO_OPTIONS.maximumAge, 0);
"""
        proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_mount_gps_radar_renders_collapsible_card_stale_and_offline_recovery(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = r"""
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync("web/gps_radar.js", "utf8");
const mod = await import(`data:text/javascript;base64,${Buffer.from(src).toString("base64")}`);
const makeEl = (tag) => {
  const el = {
    tagName: tag.toUpperCase(), id: "", className: "", hidden: false, innerHTML: "",
    textContent: "", dataset: {}, handlers: {}, children: [], style: {}, isConnected: false,
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k]; },
    append(...c) { this.children.push(...c); c.forEach((x) => { x.parentNode = this; x.isConnected = true; }); },
    addEventListener(e, fn) { this.handlers[e] = fn; },
    querySelector(sel) {
      if (sel === "#gpsRadarBody") return this._body || (this._body = makeEl("div"));
      if (sel === "#gpsRadarCollapseBody") return this._cbody || (this._cbody = makeEl("div"));
      if (sel === "#gpsRadarToggleBtn") return this._tbtn || (this._tbtn = makeEl("button"));
      if (sel === "#gpsRadarSummaryPill") return this._pill || (this._pill = makeEl("span"));
      return null;
    },
    querySelectorAll() { return []; },
  };
  return el;
};
const head = makeEl("head");
const body = makeEl("body");
const main = makeEl("main");
const cardAnchor = makeEl("section");
cardAnchor.parentNode = main;
cardAnchor.parentNode.insertBefore = (n) => { main.children.unshift(n); n.parentNode = main; n.isConnected = true; };
const myList = makeEl("div");
myList.closest = () => cardAnchor;
const doc = {
  head, body, readyState: "complete",
  getElementById(id) {
    if (id === "myOrdersList") return myList;
    if (id === "gps-radar-styles") return head.children.find((c) => c.id === id);
    return null;
  },
  createElement: makeEl,
  querySelector(s) { return s === "main" ? main : null; },
  addEventListener() {},
};
let failNext = false;
const win = {
  isSecureContext: false,
  location: new URL("http://192.168.1.50:8000/receiver?student=ST01"),
  navigator: { geolocation: { clearWatch() {} } },
  addEventListener() {},
  setInterval() { return 1; },
  clearInterval() {},
  async fetch(url) {
    if (failNext) throw new Error("Network offline");
    assert.match(url, /\/api\/gps\/status\?role=receiver&student_id=ST01/);
    return {
      ok: true,
      async json() {
        return {
          ok: true,
          data: {
            gps_enabled: true,
            real_gps_enabled: true,
            orders: [{
              order_id: "O1", food: "Pasta", canteen: "Main Canteen", location: "H3 Gate",
              status: "DELIVERING", can_share_carrier: false, can_pin_receiver: true,
              real_gps_enabled: true, carrier_sharing: true, receiver_pin_set: true,
              distance_m: 150, distance_label: "~150 m away", proximity_stage: "APPROACHING",
              eta_min: 2, eta_label: "~2 min walk", progress_pct: 64,
              accuracy_m: 20, accuracy_label: "Fair (±20 m)",
              bearing_deg: 345, bearing_label: "N",
              age_seconds: 40, age_label: "Last seen 40s ago", stale: true, simulated: false,
              notice: "Location paused — GPS updates stop in browsers when the carrier's screen locks.",
            }],
          },
        };
      },
    };
  },
};
const mounted = mod.mountGpsRadar(doc, win);
await new Promise(setImmediate);
await new Promise(setImmediate);
assert.equal(mounted.card.hidden, false);
assert.match(mounted.card.innerHTML, /requires HTTPS/i);
const html = mounted.card.querySelector("#gpsRadarBody").innerHTML;
assert.match(html, /~150 m away/);
assert.match(html, /Last seen 40s ago/);
assert.match(html, /Fair \(±20 m\)/);
assert.match(html, /64%/);
assert.match(html, /screen locks/i);
assert.match(html, /Simulated GPS Demo Mode/i);
assert.match(html, /Live Distance Trend/);
assert.match(html, /Start: 150 m/);

// Second real update with decreased distance renders decreasing trend + polyline
let nextDist = 60;
win.fetch = async () => {
  if (failNext) throw new Error("offline");
  return {
    ok: true,
    status: 200,
    async json() {
      return {
        ok: true,
        data: {
          gps_enabled: true,
          real_gps_enabled: true,
          orders: [{
            order_id: "O1", food: "Pasta", canteen: "Main Canteen", location: "H3 Gate",
            status: "DELIVERING", can_share_carrier: false, can_pin_receiver: true,
            real_gps_enabled: true, carrier_sharing: true, receiver_pin_set: true,
            distance_m: nextDist, distance_label: `~${nextDist} m away`, proximity_stage: "APPROACHING",
            eta_min: 1, eta_label: "~1 min walk", progress_pct: 85,
            accuracy_m: 12, accuracy_label: "Good (±12 m)",
            bearing_deg: 345, bearing_label: "N",
            age_seconds: 2, age_label: "Last seen 2s ago", stale: false, simulated: false,
          }],
        },
      };
    },
  };
};
await mounted.poll();
const html2 = mounted.card.querySelector("#gpsRadarBody").innerHTML;
assert.match(html2, /↓ 90 m closer/);
assert.match(html2, /Now: 60 m/);
assert.match(html2, /<polyline /);

// Scenario 9: Network interruption leaves existing radar visible and recovers
failNext = true;
await mounted.poll();
assert.equal(mounted.card.hidden, false);
failNext = false;
await mounted.poll();
assert.equal(mounted.card.hidden, false);
mounted.stop();
"""
        proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class TestGpsTwoBrowserEndToEnd(unittest.TestCase):
    def test_two_browser_santa_and_receiver_geolocation_and_errors(self) -> None:
        engine = RelayEngine(seed=17)
        gps_store = InMemoryGpsStore()
        server = create_server("127.0.0.1", 0, engine=engine, gps_store=gps_store)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)

                # Two completely separate browser sessions (Receiver mobile + Santa desktop)
                receiver_ctx = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    geolocation={"latitude": 10.9027, "longitude": 76.9006, "accuracy": 12},
                    permissions=["geolocation"],
                )
                santa_ctx = browser.new_context(
                    viewport={"width": 1280, "height": 800},
                    geolocation={"latitude": 10.9062, "longitude": 76.8990, "accuracy": 15},
                    permissions=["geolocation"],
                )

                r_page = receiver_ctx.new_page()
                s_page = santa_ctx.new_page()

                # Login both users in real SantaRelay app at /
                r_page.goto(f"{base}/", wait_until="networkidle")
                r_page.fill("#guestName", "WisherR")
                r_page.click("#guestForm button[type=submit]")
                r_page.wait_for_selector("#appShell:not([hidden])")
                r_page.click("#openProfileBtn")
                r_page.fill("#profPhone", "9000000001")
                r_page.fill("#profAddress", "H3 Gate")
                r_page.click("#profileForm button[type=submit]")
                r_page.wait_for_timeout(200)

                s_page.goto(f"{base}/", wait_until="networkidle")
                s_page.fill("#guestName", "SantaS")
                s_page.click("#guestForm button[type=submit]")
                s_page.wait_for_selector("#appShell:not([hidden])")
                s_page.click("#openProfileBtn")
                s_page.fill("#profPhone", "9000000004")
                s_page.click("#profileForm button[type=submit]")
                s_page.click("#modeSantaBtn")
                s_page.wait_for_timeout(200)

                # Before any order: GPS radar card stays hidden (no clutter)
                self.assertTrue(r_page.locator("#gpsRadarCard").is_hidden())
                self.assertTrue(s_page.locator("#gpsRadarCard").is_hidden())

                # Receiver posts wish
                r_page.click('[data-add-item="Masala Dosa"]')
                r_page.click("#postWishBtn")
                r_page.wait_for_timeout(500)

                # Santa accepts, bills, marks delivering ("On My Way")
                s_page.locator("[data-accept-wish]").first.click()
                s_page.locator("[data-quick-bill]").first.click()
                s_page.locator("[data-delivering]").first.click()

                # Both pages show Live GPS Radar card
                r_page.wait_for_selector("#gpsRadarCard:not([hidden])", timeout=7000)
                s_page.wait_for_selector("#gpsRadarCard:not([hidden])", timeout=7000)

                # Receiver pins drop-off; Santa starts live sharing
                r_page.click('[data-gps-action="pin-once"]')
                s_page.click('[data-gps-action="start-watch"]')
                r_page.wait_for_function(
                    "() => document.querySelector('#gpsRadarBody')?.textContent?.includes('away')",
                    timeout=8000,
                )
                s_text = s_page.locator("#gpsRadarBody").inner_text()
                r_text = r_page.locator("#gpsRadarBody").inner_text()
                self.assertIn("Sharing Live", s_text)
                self.assertIn("away", r_text)
                self.assertIn("walk", r_text)
                # Ensure no raw coordinates leak in rendered DOM
                self.assertNotIn("10.9062", r_text)
                self.assertNotIn("76.899", r_text)

                # Test collapsible card toggle
                r_page.click("#gpsRadarToggleBtn")
                self.assertTrue(r_page.locator("#gpsRadarCollapseBody").is_hidden())
                r_page.click("#gpsRadarToggleBtn")
                self.assertFalse(r_page.locator("#gpsRadarCollapseBody").is_hidden())

                # Move Santa closer (< 40m) -> Receiver sees Arriving now!
                santa_ctx.set_geolocation({"latitude": 10.9028, "longitude": 76.9006, "accuracy": 10})
                r_page.wait_for_function(
                    "() => document.querySelector('#gpsRadarBody')?.textContent?.includes('Arriving now')",
                    timeout=10000,
                )

                # Verify mobile no horizontal overflow
                overflow = r_page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
                self.assertFalse(overflow)

                # Verify OTP completion auto-clears GPS card
                otp_digits = r_page.evaluate(
                    "() => Array.from(document.querySelectorAll('.otp-digit, .santa-otp-digit')).map(e => e.textContent.trim()).join('') || document.querySelector('.otp-box')?.textContent?.trim()"
                )
                if not otp_digits or len(otp_digits) != 4:
                    sid_r = r_page.evaluate("() => JSON.parse(localStorage.getItem('santarelay_session_v1')).student_id")
                    otp_digits = engine.get_receiver_view(sid_r)["my_orders"][0]["otp"]
                s_page.locator("[data-otp-input]").first.fill(otp_digits)
                s_page.locator("[data-verify-otp]").first.click()
                r_page.wait_for_selector("#gpsRadarCard[hidden]", state="attached", timeout=7000)
                s_page.wait_for_selector("#gpsRadarCard[hidden]", state="attached", timeout=7000)

                # Scenario 6 & 7: Permission denied & GPS unavailable on /receiver and /source
                denied_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                d_page = denied_ctx.new_page()
                oid_err, _ = _setup_delivering_order(engine)
                d_page.goto(f"{base}/source?student=ST04", wait_until="networkidle")
                d_page.wait_for_selector("#gpsRadarCard:not([hidden])", timeout=7000)
                # Campus map section remains present and preserved alongside GPS card
                self.assertEqual(d_page.locator("[data-campus-map]").count(), 1)
                d_page.evaluate("""() => {
                    navigator.geolocation.watchPosition = (_ok, err) => { err({ code: 1, message: 'denied' }); return 1; };
                }""")
                d_page.click('[data-gps-action="start-watch"]')
                d_page.wait_for_function(
                    "() => document.querySelector('#gpsRadarBody')?.textContent?.toLowerCase().includes('denied')",
                    timeout=5000,
                )
                d_page.evaluate("""() => {
                    navigator.geolocation.watchPosition = (_ok, err) => { err({ code: 2, message: 'unavailable' }); return 1; };
                }""")
                d_page.click('[data-gps-action="start-watch"]')
                d_page.wait_for_function(
                    "() => document.querySelector('#gpsRadarBody')?.textContent?.toLowerCase().includes('unavailable')",
                    timeout=5000,
                )
                d_page.click('[data-gps-action="stop"]')
                d_page.wait_for_selector('[data-gps-action="start-watch"]', timeout=5000)

                # Verify switching student stops watch & refreshes context
                d_page.evaluate("""() => {
                    window.__cleared = false;
                    navigator.geolocation.watchPosition = () => 99;
                    navigator.geolocation.clearWatch = (id) => { if (id === 99) window.__cleared = true; };
                }""")
                d_page.click('[data-gps-action="start-watch"]')
                d_page.click("button.student-chip:has-text('S2')")
                d_page.wait_for_function("() => window.__cleared === true", timeout=4000)
                self.assertTrue(d_page.evaluate("() => window.__cleared"))

                # Verify Monitor shows W1..W6, S1..S6, Order Placed (Random), and Live Split Panes without errors
                m_page = santa_ctx.new_page()
                m_errs = []
                m_page.on("pageerror", lambda e: m_errs.append(str(e)))
                m_page.goto(f"{base}/monitor", wait_until="networkidle")
                m_page.click("#btnRandomOrders")
                m_page.wait_for_function(
                    "() => document.querySelector('#ordersTable')?.textContent?.includes('W1')",
                    timeout=6000,
                )
                m_text = m_page.locator("main").inner_text()
                self.assertIn("S1", m_text)
                self.assertIn("S6", m_text)
                self.assertIn("W1", m_text)
                self.assertIn("W6", m_text)

                m_page.click("#toggleSplitFramesBtn")
                m_page.wait_for_timeout(500)
                self.assertFalse(m_page.locator("#liveSplitFrames").is_hidden())
                self.assertEqual(m_errs, [])
                m_page.close()

                denied_ctx.close()
                receiver_ctx.close()
                santa_ctx.close()
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
