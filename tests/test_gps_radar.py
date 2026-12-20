"""Unit, privacy, HTTP API, AWS DynamoDB Lambda, and cleanup tests for GPS Radar."""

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
from relay import RelayEngine, RelayError
from server import create_server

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


def _setup_delivering_order(engine: RelayEngine) -> tuple[str, str]:
    order = engine.create_order(
        receiver_id="ST01",
        food="Pasta",
        location="H3 Gate",
        earliest_delivery="20:05",
        latest_delivery="20:25",
        contact_number="9000000001",
    )
    engine.set_source_status(
        student_id="ST04",
        active=True,
        contact_number="9000000004",
        approx_leave_time="20:00",
        destination="H3 Gate",
    )
    engine.accept_order(student_id="ST04", order_id=order.order_id)
    engine.mark_billed(
        student_id="ST04",
        order_id=order.order_id,
        expected_delivery_time="20:15",
        bill_ref="B100",
    )
    engine.mark_delivering(student_id="ST04", order_id=order.order_id)
    otp = engine.get_receiver_view("ST01")["my_orders"][0]["otp"]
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
        self.assertEqual(round_accuracy_band(180.0), (180, "Low (±100+ m)"))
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

        # Receiver pins drop-off first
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

        # Carrier starts ~420 m away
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

        # Carrier walks closer (~160 m away) -> progress rises, receiver gets rounded radar only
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

        # Screen lock simulation: 40s passes without new ping -> stale True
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

        # Carrier arrives (<40m) -> ARRIVING & 100%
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

        # Carrier stops sharing -> coords cleared; receiver pin remains
        stopped_s = stop_gps_sharing(
            self.engine, self.gps_store, student_id="ST04", order_id=oid, role="source", now_epoch=t0 + 65
        )
        self.assertFalse(stopped_s["carrier_sharing"])
        self.assertTrue(stopped_s["receiver_pin_set"])

        # Receiver clears pin -> record completely erased from store
        stop_gps_sharing(
            self.engine, self.gps_store, student_id="ST01", order_id=oid, role="receiver", now_epoch=t0 + 66
        )
        self.assertIsNone(self.gps_store.get(oid))

    def test_auth_and_state_guards(self) -> None:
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

        # Invalid coords / accuracy rejected
        self.engine.mark_billed(
            student_id="ST04", order_id=order.order_id, expected_delivery_time="20:15", bill_ref="B1"
        )
        self.engine.mark_delivering(student_id="ST04", order_id=order.order_id)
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


class TestGpsHttpAndAwsIntegration(unittest.TestCase):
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

            # OTP verify auto-clears stored GPS record
            st, _ = post("/api/orders/verify-otp", {"student_id": "ST04", "order_id": oid, "otp": otp})
            self.assertEqual(st, 200)
            self.assertIsNone(gps_store.get(oid))

            # Reset clears any remaining GPS entries
            oid2, _ = _setup_delivering_order(engine)
            post("/api/gps/update", {
                "student_id": "ST01", "order_id": oid2, "role": "receiver", "lat": 10.9027, "lng": 76.9006
            })
            self.assertIsNotNone(gps_store.get(oid2))
            st, _ = post("/api/reset", {})
            self.assertEqual(st, 200)
            self.assertIsNone(gps_store.get(oid2))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_lambda_dynamodb_gps_isolated_from_session_lock(self) -> None:
        client = MockGpsDynamoClient()
        store = DynamoDBStore(table_name="FoodRelayGpsTest", client=client)

        def call(method: str, path: str, body: dict[str, Any] | None = None, query: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
            resp = lambda_handler.handle_event(_apigw_event(method, path, body=body, query=query), store=store)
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

        # Snapshot version before GPS pings
        ver_before, _ = store.load()

        # Rapid GPS updates use separate pk="GPS#<oid>" with ttl_epoch and do NOT bump SESSION#DEFAULT version
        st, r_pin = call("POST", "/api/gps/update", {
            "student_id": "ST01", "order_id": oid, "role": "receiver", "lat": 10.9027, "lng": 76.9006, "accuracy_m": 15
        })
        self.assertEqual(st, 200)
        st, s_ping = call("POST", "/api/gps/update", {
            "student_id": "ST04", "order_id": oid, "role": "source", "lat": 10.9041, "lng": 76.9000, "accuracy_m": 25
        })
        self.assertEqual(st, 200)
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
        for page in ("receiver", "source"):
            html = (ROOT / "web" / f"{page}.html").read_text(encoding="utf-8")
            self.assertIn('<script type="module" src="/static/gps_radar.js"></script>', html)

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
assert.equal(mod.stageTone("ARRIVING", false), "arriving");
assert.equal(mod.stageTone("ARRIVING", true), "stale");
assert.equal(mod.resolveGpsApiUrl("/api/gps/status", { getItem: (k) => k === "foodrelay_api_mode" ? "aws" : "https://abc.execute-api.us-east-1.amazonaws.com/" }), "https://abc.execute-api.us-east-1.amazonaws.com/api/gps/status");
const start = mod.interpolateDemoPoint(0, 5);
const end = mod.interpolateDemoPoint(5, 5);
assert.ok(start.lat > end.lat);
"""
        proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_mount_gps_radar_renders_stale_range_and_https_warning(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = r"""
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync("web/gps_radar.js", "utf8");
const mod = await import(`data:text/javascript;base64,${Buffer.from(src).toString("base64")}`);
const makeEl = (tag) => ({
  tagName: tag.toUpperCase(), id: "", className: "", hidden: false, innerHTML: "",
  textContent: "", dataset: {}, handlers: {}, children: [], style: {},
  setAttribute() {},
  append(...c) { this.children.push(...c); },
  addEventListener(e, fn) { this.handlers[e] = fn; },
  querySelector(sel) {
    if (sel === "#gpsRadarBody") return this._body || (this._body = makeEl("div"));
    return null;
  },
  querySelectorAll() { return []; },
});
const head = makeEl("head");
const body = makeEl("body");
const main = makeEl("main");
const cardAnchor = makeEl("section");
cardAnchor.parentNode = main;
cardAnchor.parentNode.insertBefore = (n) => main.children.unshift(n);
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
const win = {
  isSecureContext: false,
  location: new URL("http://192.168.1.50:8000/receiver?student=ST01"),
  navigator: { geolocation: { clearWatch() {} } },
  addEventListener() {},
  setInterval() { return 1; },
  clearInterval() {},
  async fetch(url) {
    assert.match(url, /\/api\/gps\/status\?role=receiver&student_id=ST01/);
    return {
      ok: true,
      async json() {
        return {
          ok: true,
          data: {
            orders: [{
              order_id: "O1", food: "Pasta", canteen: "Main Canteen", location: "H3 Gate",
              status: "DELIVERING", can_share_carrier: false, can_pin_receiver: true,
              carrier_sharing: true, receiver_pin_set: true,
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
assert.match(html, /Indoor demo mode/i);
mounted.stop();
"""
        proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
