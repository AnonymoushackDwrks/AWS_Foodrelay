"""Master integration tests for server.py Phase 1 routes, Idempotency-Key & merge_check."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from urllib import error, request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import merge_check
from relay import RelayEngine
from server import create_server


class Phase1StubEngine(RelayEngine):
    """Test double implementing the Phase 1 (#1-#2) method contracts without touching relay.py."""

    def dispatch_order(self, order_id: str) -> dict:
        return {"order_id": order_id, "status": "OFFERED", "offered_to": "ST04"}

    def respond_to_offer(self, student_id: str, order_id: str, accept: bool) -> dict:
        return {"order_id": order_id, "student_id": student_id, "status": "ACCEPTED" if accept else "OPEN"}

    def request_mutual_cancel(self, actor_id: str, order_id: str, reason: str = "") -> dict:
        return {"order_id": order_id, "requested_by": actor_id, "status": "CANCEL_REQUESTED", "reason": reason}

    def respond_to_cancel_request(self, actor_id: str, order_id: str, approve: bool, note: str = "") -> dict:
        return {"order_id": order_id, "status": "CANCELLED_MUTUAL" if approve else "MANUAL_REVIEW", "note": note}

    def send_chat_message(self, sender_id: str, order_id: str, text: str) -> dict:
        return {"order_id": order_id, "message": {"sender_id": sender_id, "text": text}}

    def verify_audit_chain(self) -> dict:
        return {"valid": True, "entries": len(self.events), "head_hash": "abc123"}

    def get_demand_pulse(self) -> list[dict]:
        return [{"canteen": "Main Canteen", "location": "H3 Gate", "open_count": 3, "potential_points": 35}]


class TestMasterIntegration(unittest.TestCase):
    def _start_server(self, engine: RelayEngine):
        server = create_server("127.0.0.1", 0, engine=engine)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, f"http://127.0.0.1:{port}"

    def _stop_server(self, server, thread) -> None:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    def _get_json(self, url: str) -> tuple[int, dict]:
        try:
            with request.urlopen(url) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def _post_json(self, url: str, payload: dict, headers: dict | None = None) -> tuple[int, dict, dict]:
        hdrs = {"Content-Type": "application/json", **(headers or {})}
        req = request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST")
        try:
            with request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8")), dict(resp.headers)
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8")), dict(exc.headers)

    def test_phase1_routes_live_after_merge_and_demand_pulse(self) -> None:
        server, thread, base = self._start_server(RelayEngine(seed=1))
        try:
            # Phase 1 (#1-#2) is merged: routes execute real domain logic (400 on missing order, 200 on audit verify)
            for path, body in [
                ("/api/orders/dispatch", {"order_id": "O999"}),
                ("/api/orders/offer-respond", {"student_id": "ST04", "order_id": "O999", "accept": True}),
                ("/api/orders/cancel-request", {"actor_id": "ST01", "order_id": "O999", "reason": "late"}),
                ("/api/orders/cancel-respond", {"actor_id": "ST04", "order_id": "O999", "approve": True}),
                ("/api/orders/chat", {"sender_id": "ST01", "order_id": "O999", "text": "At gate"}),
            ]:
                status, res, _ = self._post_json(f"{base}{path}", body)
                self.assertEqual(status, 400, path)
                self.assertFalse(res.get("ok"), path)

            status, res = self._get_json(f"{base}/api/audit/verify")
            self.assertEqual(status, 200)
            self.assertTrue(res.get("valid"))

            # Demand pulse fallback aggregates 2+ OPEN orders with 0 active sources anonymously
            self._post_json(f"{base}/api/orders", {"receiver_id": "ST01", "food": "Pasta", "location": "H3 Gate", "earliest_delivery": "20:05", "latest_delivery": "20:25", "contact_number": "91"})
            self._post_json(f"{base}/api/orders", {"receiver_id": "ST02", "food": "Juice", "location": "H3 Gate", "earliest_delivery": "20:05", "latest_delivery": "20:25", "contact_number": "92"})
            status, pulse_res = self._get_json(f"{base}/api/demand-pulse")
            self.assertEqual(status, 200)
            self.assertEqual(len(pulse_res["data"]), 1)
            self.assertEqual(pulse_res["data"][0]["open_count"], 2)
            self.assertNotIn("receiver_id", pulse_res["data"][0])

            # Adding an active source at Main Canteen clears the zero-source pulse
            self._post_json(f"{base}/api/source/status", {"student_id": "ST04", "active": True, "contact_number": "94", "capacity": 3})
            status, pulse_res = self._get_json(f"{base}/api/demand-pulse")
            self.assertEqual(status, 200)
            self.assertEqual(pulse_res["data"], [])
        finally:
            self._stop_server(server, thread)

    def test_phase1_routes_dispatch_with_stub_engine(self) -> None:
        server, thread, base = self._start_server(Phase1StubEngine(seed=1))
        try:
            self.assertEqual(self._post_json(f"{base}/api/orders/dispatch", {"order_id": "O1"})[1]["status"], "OFFERED")
            self.assertEqual(self._post_json(f"{base}/api/orders/offer-respond", {"student_id": "ST04", "order_id": "O1", "accept": True})[1]["status"], "ACCEPTED")
            self.assertEqual(self._post_json(f"{base}/api/orders/cancel-request", {"actor_id": "ST01", "order_id": "O1", "reason": "no food"})[1]["status"], "CANCEL_REQUESTED")
            self.assertEqual(self._post_json(f"{base}/api/orders/cancel-respond", {"actor_id": "ST04", "order_id": "O1", "approve": True})[1]["status"], "CANCELLED_MUTUAL")
            self.assertEqual(self._post_json(f"{base}/api/orders/chat", {"sender_id": "ST01", "order_id": "O1", "text": "Here"})[1]["message"]["text"], "Here")
            self.assertTrue(self._get_json(f"{base}/api/audit/verify")[1]["valid"])
            self.assertEqual(self._get_json(f"{base}/api/demand-pulse")[1]["data"][0]["potential_points"], 35)
        finally:
            self._stop_server(server, thread)

    def test_idempotency_key_prevents_duplicate_order_creation(self) -> None:
        engine = RelayEngine(seed=1)
        server, thread, base = self._start_server(engine)
        try:
            payload = {
                "receiver_id": "ST01",
                "food": "Tea",
                "location": "Library",
                "earliest_delivery": "20:05",
                "latest_delivery": "20:25",
                "contact_number": "91",
            }
            s1, r1, h1 = self._post_json(f"{base}/api/orders", payload, headers={"Idempotency-Key": "req-abc-123"})
            s2, r2, h2 = self._post_json(f"{base}/api/orders", payload, headers={"Idempotency-Key": "req-abc-123"})
            self.assertEqual(s1, 201)
            self.assertEqual(s2, 201)
            self.assertEqual(r1["order_id"], r2["order_id"])
            self.assertIsNone(h1.get("X-Idempotent-Replay"))
            self.assertEqual(h2.get("X-Idempotent-Replay"), "true")
            self.assertEqual(len(engine.orders), 1)
        finally:
            self._stop_server(server, thread)

    def test_merge_check_role_inference(self) -> None:
        self.assertEqual(merge_check.infer_role_from_branch("feat/p1-core-dispatch-cancel"), "core")
        self.assertEqual(merge_check.infer_role_from_branch("feat/p1-ui-map"), "ui")
        self.assertEqual(merge_check.infer_role_from_branch("feat/p1-aws-dynamodb-sam"), "aws")
        self.assertEqual(merge_check.infer_role_from_branch("docs/readme"), "master")


if __name__ == "__main__":
    unittest.main()
