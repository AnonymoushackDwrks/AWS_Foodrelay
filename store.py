"""FoodRelay M2 Pluggable Storage Adapter (ready for M3 AWS DynamoDB swap).

Separates state persistence and atomic optimistic-locking semantics from relay.py.
- M1/M2: InMemoryStore (thread-safe optimistic version check + snapshot export/import)
- M3:    DynamoDBStore implements this exact interface using ConditionExpression.
"""

from __future__ import annotations

import copy
import json
import threading
from abc import ABC, abstractmethod
from typing import Any


class ConcurrencyConflictError(RuntimeError):
    """Raised when an optimistic version check fails (two actors raced on the same state)."""


class StateStore(ABC):
    @abstractmethod
    def load(self) -> tuple[int, dict[str, Any] | None]:
        """Return (version, snapshot_dict_or_none)."""

    @abstractmethod
    def save(self, snapshot: dict[str, Any], expected_version: int) -> int:
        """Atomically persist snapshot iff current version == expected_version.

        Returns the new incremented version. Raises ConcurrencyConflictError on mismatch.
        """

    @abstractmethod
    def clear(self) -> int:
        """Reset stored snapshot and bump version."""


class InMemoryStore(StateStore):
    """Local thread-safe store simulating DynamoDB optimistic locking (expected_version)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._version: int = 0
        self._snapshot: dict[str, Any] | None = None

    def load(self) -> tuple[int, dict[str, Any] | None]:
        with self._lock:
            snap = copy.deepcopy(self._snapshot) if self._snapshot is not None else None
            return self._version, snap

    def save(self, snapshot: dict[str, Any], expected_version: int) -> int:
        with self._lock:
            if expected_version != self._version:
                raise ConcurrencyConflictError(
                    f"Version conflict: expected {expected_version}, current {self._version}."
                )
            self._snapshot = copy.deepcopy(snapshot)
            self._version += 1
            return self._version

    def clear(self) -> int:
        with self._lock:
            self._snapshot = None
            self._version += 1
            return self._version

    def export_json(self) -> str:
        with self._lock:
            return json.dumps({"version": self._version, "snapshot": self._snapshot}, indent=2)

    def import_json(self, raw: str) -> int:
        parsed = json.loads(raw)
        with self._lock:
            self._snapshot = copy.deepcopy(parsed.get("snapshot"))
            self._version += 1
            return self._version
