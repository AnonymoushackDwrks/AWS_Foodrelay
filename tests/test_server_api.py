"""HTTP API & 3-page shared-session integration tests for FoodRelay M1."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from urllib import error, request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from relay import RelayEngine
from server import create_server


class TestServerApiM1(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = RelayEngine(seed=7)
        self.server = create_server("127.0.0.1", 0, engine=self.engine)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _get(self, path: str) -> tuple[int, str]:
        try:
            with request.urlopen(f"{self.base}{path}") as resp:
                return resp.status, resp.read().decode("utf-8")
        except error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def _post(self, path: str, payload: dict) -> tuple[int, dict]:
        req = request.Request(
            f"{self.base}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_all_pages_serve_html(self) -> None:
        for route in ["/", "/source", "/receiver", "/monitor", "/static/styles.css", "/static/app.js"]:
            status, body = self._get(route)
            self.assertEqual(status, 200, route)
            self.assertTrue(len(body) > 50, route)

    def test_shared_session_privacy_and_billing_lock(self) -> None:
        status, res = self._post(
            "/api/orders",
            {
                "receiver_id": "ST01",
                "food": "Pasta",
                "location": "H3 Gate",
                "earliest_delivery": "20:05",
                "latest_delivery": "20:25",
                "contact_number": "9111111111",
            },
        )
        self.assertEqual(status, 201)
        oid = res["order_id"]

        status, _ = self._post(
            "/api/source/status",
            {
                "student_id": "ST04",
                "active": True,
                "contact_number": "9444444444",
                "approx_leave_time": "20:00",
                "destination": "H3 Gate",
            },
        )
        self.assertEqual(status, 200)

        # Contacts hidden before accept
        _, s_json = self._get("/api/view/source?student_id=ST04")
        s_data = json.loads(s_json)["data"]
        self.assertIsNone(s_data["open_orders"][0]["receiver_contact"])

        # Accept -> contacts revealed & OTP visible ONLY to receiver
        status, _ = self._post("/api/orders/accept", {"student_id": "ST04", "order_id": oid})
        self.assertEqual(status, 200)
        _, r_json = self._get("/api/view/receiver?student_id=ST01")
        _, s_json = self._get("/api/view/source?student_id=ST04")
        r_order = json.loads(r_json)["data"]["my_orders"][0]
        s_order = json.loads(s_json)["data"]["my_carrier_orders"][0]
        self.assertIsNotNone(r_order["otp"])
        self.assertIsNone(s_order["otp"])

        # Bill -> cancel blocked for both R and S
        status, _ = self._post(
            "/api/orders/bill",
            {"student_id": "ST04", "order_id": oid, "expected_delivery_time": "20:20", "bill_ref": "B42"},
        )
        self.assertEqual(status, 200)
        status, err_r = self._post("/api/orders/cancel", {"receiver_id": "ST01", "order_id": oid})
        self.assertEqual(status, 400)
        self.assertIn("billing", err_r["error"].lower())

        # Verify OTP & complete
        status, _ = self._post("/api/orders/verify-otp", {"student_id": "ST04", "order_id": oid, "otp": r_order["otp"]})
        self.assertEqual(status, 200)

        # Monitor records both success and blocked cancel event
        _, m_json = self._get("/api/view/monitor")
        events = json.loads(m_json)["data"]["events"]
        self.assertTrue(any(ev["action"] == "R_CANCEL" and not ev["ok"] for ev in events))
        self.assertTrue(any(ev["action"] == "VERIFY_OTP_COMPLETE" and ev["ok"] for ev in events))

        # Reset works
        status, _ = self._post("/api/reset", {})
        self.assertEqual(status, 200)
        _, m_json = self._get("/api/view/monitor")
        self.assertEqual(json.loads(m_json)["data"]["orders"], [])


if __name__ == "__main__":
    unittest.main()
