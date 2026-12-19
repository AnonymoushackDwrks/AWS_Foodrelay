"""Offline mocked DynamoDB & Lambda HTTP API v2 tests for Issue #6 (P1-AWS-1)."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import lambda_handler
from aws_store import DynamoDBStore
from store import ConcurrencyConflictError


class ConditionalCheckFailedException(Exception):
    def __init__(self, message: str = "The conditional request failed") -> None:
        super().__init__(message)
        self.response = {"Error": {"Code": "ConditionalCheckFailedException", "Message": message}}


class MockDynamoDBClient:
    """In-memory mock of boto3 DynamoDB client evaluating ConditionExpression."""

    def __init__(self) -> None:
        self.tables: dict[str, dict[str, dict[str, Any]]] = {}

    def _table(self, name: str) -> dict[str, dict[str, Any]]:
        return self.tables.setdefault(name, {})

    def get_item(self, TableName: str, Key: dict[str, Any], ConsistentRead: bool = False) -> dict[str, Any]:
        pk = Key["pk"]["S"]
        item = self._table(TableName).get(pk)
        return {"Item": copy.deepcopy(item)} if item is not None else {}

    def put_item(
        self,
        TableName: str,
        Item: dict[str, Any],
        ConditionExpression: str | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        table = self._table(TableName)
        pk = Item["pk"]["S"]
        existing = table.get(pk)

        if ConditionExpression == "attribute_not_exists(pk)":
            if existing is not None:
                raise ConditionalCheckFailedException()
        elif ConditionExpression == "attribute_not_exists(pk) OR version = :expected":
            expected = (ExpressionAttributeValues or {})[":expected"]["N"]
            if existing is not None and existing.get("version", {}).get("N") != expected:
                raise ConditionalCheckFailedException()
        elif ConditionExpression == "version = :expected":
            expected = (ExpressionAttributeValues or {})[":expected"]["N"]
            if existing is None or existing.get("version", {}).get("N") != expected:
                raise ConditionalCheckFailedException()

        table[pk] = copy.deepcopy(Item)
        return {}


def apigw_v2_event(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    query: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "version": "2.0",
        "rawPath": path,
        "queryStringParameters": query or {},
        "headers": headers or {},
        "requestContext": {"http": {"method": method, "path": path}},
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
    }


class TestAwsStoreAndLambda(unittest.TestCase):
    def setUp(self) -> None:
        self.client = MockDynamoDBClient()
        self.store = DynamoDBStore(table_name="FoodRelayTest", client=self.client)

    def test_dynamodb_optimistic_lock_and_ttl(self) -> None:
        ver, snap = self.store.load()
        self.assertEqual(ver, 0)
        self.assertIsNone(snap)

        v1 = self.store.save({"now": 1190, "orders": {}}, expected_version=0)
        self.assertEqual(v1, 1)

        # Verify TTL attribute was written
        stored_item = self.client.tables["FoodRelayTest"]["SESSION#DEFAULT"]
        self.assertIn("ttl_epoch", stored_item)

        # Stale version 0 write must fail with ConcurrencyConflictError
        with self.assertRaises(ConcurrencyConflictError):
            self.store.save({"now": 1195}, expected_version=0)

        ver2, loaded = self.store.load()
        self.assertEqual(ver2, 1)
        self.assertEqual(loaded["now"], 1190)

        v_cleared = self.store.clear()
        self.assertEqual(v_cleared, 2)
        ver3, loaded_after_clear = self.store.load()
        self.assertEqual(ver3, 2)
        self.assertIsNone(loaded_after_clear)

    def test_lambda_full_lifecycle_cors_and_idempotency(self) -> None:
        # Preflight CORS
        opt_res = lambda_handler.handle_event(apigw_v2_event("OPTIONS", "/api/orders"), store=self.store)
        self.assertEqual(opt_res["statusCode"], 204)
        self.assertEqual(opt_res["headers"]["Access-Control-Allow-Origin"], "*")

        # Health check
        health = lambda_handler.handle_event(apigw_v2_event("GET", "/api/health"), store=self.store)
        self.assertEqual(health["statusCode"], 200)
        self.assertEqual(json.loads(health["body"])["backend"], "DynamoDBStore")

        # Create order with Idempotency-Key -> replay returns same order_id with header
        order_payload = {
            "receiver_id": "ST01",
            "food": "Pasta",
            "location": "H3 Gate",
            "earliest_delivery": "20:05",
            "latest_delivery": "20:25",
            "contact_number": "9000000001",
        }
        r1 = lambda_handler.handle_event(
            apigw_v2_event("POST", "/api/orders", order_payload, headers={"Idempotency-Key": "k-1"}),
            store=self.store,
        )
        r2 = lambda_handler.handle_event(
            apigw_v2_event("POST", "/api/orders", order_payload, headers={"Idempotency-Key": "k-1"}),
            store=self.store,
        )
        self.assertEqual(r1["statusCode"], 201)
        self.assertEqual(r2["statusCode"], 201)
        oid = json.loads(r1["body"])["order_id"]
        self.assertEqual(json.loads(r2["body"])["order_id"], oid)
        self.assertEqual(r2["headers"].get("X-Idempotent-Replay"), "true")

        # Activate source, accept, bill, read OTP from receiver view, verify OTP
        lambda_handler.handle_event(
            apigw_v2_event("POST", "/api/source/status", {"student_id": "ST04", "active": True, "contact_number": "94", "capacity": 3}),
            store=self.store,
        )
        acc = lambda_handler.handle_event(
            apigw_v2_event("POST", "/api/orders/accept", {"student_id": "ST04", "order_id": oid}),
            store=self.store,
        )
        self.assertEqual(acc["statusCode"], 200)

        bill = lambda_handler.handle_event(
            apigw_v2_event("POST", "/api/orders/bill", {"student_id": "ST04", "order_id": oid, "expected_delivery_time": "20:20"}),
            store=self.store,
        )
        self.assertEqual(bill["statusCode"], 200)

        r_view = lambda_handler.handle_event(
            apigw_v2_event("GET", "/api/view/receiver", query={"student_id": "ST01"}),
            store=self.store,
        )
        otp = json.loads(r_view["body"])["data"]["my_orders"][0]["otp"]
        self.assertRegex(otp, r"^\d{4}$")

        done = lambda_handler.handle_event(
            apigw_v2_event("POST", "/api/orders/verify-otp", {"student_id": "ST04", "order_id": oid, "otp": otp}),
            store=self.store,
        )
        self.assertEqual(done["statusCode"], 200)
        self.assertEqual(json.loads(done["body"])["status"], "DELIVERED")

        # Monitor confirms +10 reward points persisted in DynamoDB
        mon = lambda_handler.handle_event(apigw_v2_event("GET", "/api/view/monitor"), store=self.store)
        mon_data = json.loads(mon["body"])["data"]
        self.assertEqual(len(mon_data["rewards_ledger"]), 1)
        self.assertEqual(mon_data["rewards_ledger"][0]["points"], 10)

    def test_lambda_returns_409_on_concurrency_conflict_and_501_on_phase1(self) -> None:
        class ConflictStore(DynamoDBStore):
            def save(self, snapshot: dict[str, Any], expected_version: int) -> int:
                raise ConcurrencyConflictError("Simulated concurrent DynamoDB write")

        conflict_store = ConflictStore(table_name="FoodRelayTest", client=self.client)
        res = lambda_handler.handle_event(
            apigw_v2_event(
                "POST",
                "/api/orders",
                {"receiver_id": "ST01", "food": "Tea", "location": "AB1", "earliest_delivery": "20:05", "latest_delivery": "20:20", "contact_number": "91"},
            ),
            store=conflict_store,
        )
        self.assertEqual(res["statusCode"], 409)
        self.assertEqual(json.loads(res["body"])["code"], "CONCURRENCY_CONFLICT")

        # Phase 1 route is now merged: dispatching unknown order returns clean 400 RelayError
        p1 = lambda_handler.handle_event(
            apigw_v2_event("POST", "/api/orders/dispatch", {"order_id": "O999"}),
            store=self.store,
        )
        self.assertEqual(p1["statusCode"], 400)
        self.assertFalse(json.loads(p1["body"])["ok"])


if __name__ == "__main__":
    unittest.main()
