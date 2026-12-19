"""FoodRelay AWS DynamoDB StateStore implementation (Issue #6 / P1-AWS-1).

Implements the StateStore ABC from store.py using Amazon DynamoDB:
- Optimistic concurrency control via ConditionExpression (prevents double-accept races).
- Automatic item expiry via DynamoDB TTL (`ttl_epoch`).
- Cross-invocation Idempotency-Key persistence in the same single table.
- Lazy boto3 import + injectable client so unit tests run offline with zero AWS credentials.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from store import ConcurrencyConflictError, StateStore

DEFAULT_TABLE_NAME = "FoodRelayState"
DEFAULT_SESSION_PK = "SESSION#DEFAULT"
DEFAULT_TTL_SECONDS = 24 * 60 * 60  # 24 hours


def _is_conditional_check_failed(exc: Exception) -> bool:
    """Detect DynamoDB ConditionalCheckFailedException across boto3 and mock clients."""
    if "ConditionalCheckFailed" in type(exc).__name__:
        return True
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = response.get("Error", {}).get("Code", "")
        if code == "ConditionalCheckFailedException":
            return True
    return False


class DynamoDBStore(StateStore):
    """Single-table DynamoDB store with optimistic version locking and TTL."""

    def __init__(
        self,
        table_name: str | None = None,
        session_id: str = DEFAULT_SESSION_PK,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        client: Any | None = None,
        region_name: str | None = None,
    ) -> None:
        self.table_name = table_name or os.environ.get("FOODRELAY_TABLE", DEFAULT_TABLE_NAME)
        self.session_id = session_id
        self.ttl_seconds = ttl_seconds
        self._region_name = region_name or os.environ.get("AWS_REGION")
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            import boto3  # Imported lazily so local mocked tests need no boto3

            kwargs: dict[str, Any] = {}
            if self._region_name:
                kwargs["region_name"] = self._region_name
            self._client = boto3.client("dynamodb", **kwargs)
        return self._client

    def load(self) -> tuple[int, dict[str, Any] | None]:
        resp = self.client.get_item(
            TableName=self.table_name,
            Key={"pk": {"S": self.session_id}},
            ConsistentRead=True,
        )
        item = resp.get("Item")
        if not item:
            return 0, None
        version = int(item.get("version", {}).get("N", "0"))
        raw_snap = item.get("snapshot_json", {}).get("S")
        snapshot = json.loads(raw_snap) if raw_snap else None
        return version, snapshot

    def save(self, snapshot: dict[str, Any], expected_version: int) -> int:
        new_version = expected_version + 1
        ttl_epoch = int(time.time()) + self.ttl_seconds
        item = {
            "pk": {"S": self.session_id},
            "version": {"N": str(new_version)},
            "snapshot_json": {"S": json.dumps(snapshot)},
            "ttl_epoch": {"N": str(ttl_epoch)},
        }
        if expected_version == 0:
            condition = "attribute_not_exists(pk) OR version = :expected"
        else:
            condition = "version = :expected"

        try:
            self.client.put_item(
                TableName=self.table_name,
                Item=item,
                ConditionExpression=condition,
                ExpressionAttributeValues={":expected": {"N": str(expected_version)}},
            )
        except Exception as exc:
            if _is_conditional_check_failed(exc):
                raise ConcurrencyConflictError(
                    f"DynamoDB optimistic lock failed (expected version {expected_version})."
                ) from exc
            raise
        return new_version

    def clear(self) -> int:
        version, _ = self.load()
        new_version = version + 1
        ttl_epoch = int(time.time()) + self.ttl_seconds
        self.client.put_item(
            TableName=self.table_name,
            Item={
                "pk": {"S": self.session_id},
                "version": {"N": str(new_version)},
                "ttl_epoch": {"N": str(ttl_epoch)},
            },
        )
        return new_version

    # ------------------------------------------------------------------
    # Distributed Idempotency-Key Cache (survives Lambda cold starts)
    # ------------------------------------------------------------------
    def get_idempotency(self, route: str, key: str) -> tuple[int, dict[str, Any]] | None:
        pk = f"IDEM#{route}#{key}"
        resp = self.client.get_item(
            TableName=self.table_name,
            Key={"pk": {"S": pk}},
            ConsistentRead=True,
        )
        item = resp.get("Item")
        if not item:
            return None
        status_code = int(item["status_code"]["N"])
        payload = json.loads(item["payload_json"]["S"])
        return status_code, payload

    def put_idempotency(self, route: str, key: str, status_code: int, payload: dict[str, Any]) -> None:
        pk = f"IDEM#{route}#{key}"
        ttl_epoch = int(time.time()) + self.ttl_seconds
        try:
            self.client.put_item(
                TableName=self.table_name,
                Item={
                    "pk": {"S": pk},
                    "status_code": {"N": str(status_code)},
                    "payload_json": {"S": json.dumps(payload)},
                    "ttl_epoch": {"N": str(ttl_epoch)},
                },
                ConditionExpression="attribute_not_exists(pk)",
            )
        except Exception as exc:
            if not _is_conditional_check_failed(exc):
                raise
