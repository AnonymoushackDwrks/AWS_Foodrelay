"""SantaRelay Privacy-Safe GPS Radar Tracker (no maps, no extra AWS services).

Computes rounded walking distance, ETA, progress %, compass bearing, and staleness
entirely from raw GPS coordinates via Haversine math. Never leaks raw lat/lng to
the opposite participant.

Storage reuses the existing stack:
  - Local: InMemoryGpsStore (thread-safe, separate from engine snapshot lock)
  - AWS:   DynamoDBGpsStore (pk = "GPS#<order_id>" in existing FOODRELAY_TABLE
           with automatic DynamoDB TTL expiry — zero optimistic-lock contention
           with SESSION#DEFAULT and zero extra AWS services or IAM policies).

Security / Auth note:
  - Backend validates order ownership and role/status eligibility (`DELIVERING`
    only for live carrier pings).
  - Because SantaRelay currently relies on client-supplied `student_id` values
    without signed session tokens, real (non-simulated) GPS updates should be
    kept disabled outside isolated testing (`real_gps_enabled=False`).
"""

from __future__ import annotations

import copy
import json
import math
import os
import threading
import time
from abc import ABC, abstractmethod
from typing import Any

from relay import (
    STATE_ACCEPTED,
    STATE_BILLED,
    STATE_CANCELLED,
    STATE_CANCELLED_MUTUAL,
    STATE_CANCEL_REQUESTED,
    STATE_DELIVERED,
    STATE_DELIVERING,
    STATE_EXPIRED,
    RelayEngine,
    RelayError,
)

# Role eligibility:
#   - Receiver may pin their drop-off spot anytime after accept so it is ready.
#   - Carrier may ONLY stream live GPS while status is DELIVERING.
RECEIVER_PIN_STATES = frozenset({STATE_ACCEPTED, STATE_BILLED, STATE_DELIVERING, STATE_CANCEL_REQUESTED})
CARRIER_SHARE_STATES = frozenset({STATE_DELIVERING})
TERMINAL_CLEAR_STATES = frozenset({STATE_CANCELLED, STATE_CANCELLED_MUTUAL, STATE_DELIVERED, STATE_EXPIRED})

EARTH_RADIUS_M = 6_371_000.0
WALK_SPEED_MPS = 1.3  # ~4.7 km/h campus walking pace
STALE_AFTER_SECONDS = 25
GPS_TTL_SECONDS = 15 * 60  # Auto-expire abandoned GPS pings after 15 minutes
MAX_ACCURACY_METERS = 100_000.0  # Allow desktop/Wi-Fi fallback accuracy without 400 errors; report low band instead
ARRIVING_RADIUS_M = 40.0
NEAR_RADIUS_M = 90.0
BEARING_ROUND_DEG = 15
BEARING_DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
GPS_PK_PREFIX = "GPS#"


def parse_env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    clean = raw.strip().lower()
    if clean in {"1", "true", "yes", "on"}:
        return True
    if clean in {"0", "false", "no", "off"}:
        return False
    return default


def _validate_coord(lat: Any, lng: Any, label: str = "coordinate") -> tuple[float, float]:
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError) as exc:
        raise RelayError(f"Invalid {label}: latitude and longitude must be numbers.") from exc
    if not (math.isfinite(lat_f) and math.isfinite(lng_f)):
        raise RelayError(f"Invalid {label}: coordinates must be finite numbers.")
    if not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lng_f <= 180.0):
        raise RelayError(f"Invalid {label}: latitude must be [-90, 90] and longitude [-180, 180].")
    return lat_f, lng_f


def _validate_accuracy(accuracy_m: Any) -> float | None:
    if accuracy_m is None or accuracy_m == "":
        return None
    try:
        val = float(accuracy_m)
    except (TypeError, ValueError) as exc:
        raise RelayError("Invalid GPS accuracy: must be a non-negative number.") from exc
    if not math.isfinite(val) or val < 0.0 or val > MAX_ACCURACY_METERS:
        raise RelayError(f"Invalid GPS accuracy: must be between 0 and {int(MAX_ACCURACY_METERS)} meters.")
    return val


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two WGS84 points in meters."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_M * c


def bearing_degrees(lat1: float, lng1: float, lat2: float, lng2: float, *, exact: bool = False) -> int:
    """Initial compass bearing from point 1 toward point 2 (rounded to 15° unless exact=True)."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_lambda = math.radians(lng2 - lng1)
    x = math.sin(d_lambda) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lambda)
    raw_deg = (math.degrees(math.atan2(x, y)) + 360.0) % 360.0
    if exact:
        return int(round(raw_deg)) % 360
    rounded = int(round(raw_deg / BEARING_ROUND_DEG) * BEARING_ROUND_DEG) % 360
    return rounded


def compass_label(deg: int) -> str:
    idx = int(((deg % 360) + 22.5) // 45) % 8
    return BEARING_DIRECTIONS[idx]


def round_distance_bucket(distance_m: float) -> tuple[int, str, str]:
    """Return (rounded_meters, human_label, proximity_stage) without false precision."""
    d = max(0.0, distance_m)
    if d <= ARRIVING_RADIUS_M:
        return int(ARRIVING_RADIUS_M), "Arriving now", "ARRIVING"
    if d <= NEAR_RADIUS_M:
        rounded = int(round(d / 25.0) * 25)
        rounded = max(50, rounded)
        return rounded, f"Almost here (~{rounded} m)", "NEAR"
    if d <= 500.0:
        rounded = int(round(d / 50.0) * 50)
        rounded = max(100, rounded)
        return rounded, f"~{rounded} m away", "APPROACHING"
    if d <= 2000.0:
        rounded = int(round(d / 50.0) * 50)
        if rounded >= 1000:
            km = round(rounded / 1000.0, 1)
            return rounded, f"~{km:g} km away", "EN_ROUTE"
        return rounded, f"~{rounded} m away", "EN_ROUTE"
    rounded = int(round(d / 100.0) * 100)
    km = round(rounded / 1000.0, 1)
    return rounded, f"~{km:g} km away", "FAR"


def round_accuracy_band(accuracy_m: float | None) -> tuple[int | None, str | None]:
    if accuracy_m is None:
        return None, None
    rounded = max(5, int(round(accuracy_m / 5.0) * 5))
    if accuracy_m <= 15.0:
        return rounded, f"Good (±{rounded} m)"
    if accuracy_m <= 35.0:
        return rounded, f"Fair (±{rounded} m)"
    if accuracy_m <= 80.0:
        return rounded, f"Rough (±{rounded} m)"
    if accuracy_m <= 500.0:
        return rounded, f"Low (±{rounded} m)"
    km = round(accuracy_m / 1000.0, 1)
    return rounded, f"Low (±{km:g} km Wi-Fi/IP)"


def estimate_eta_minutes(distance_m: float) -> tuple[int, str]:
    if distance_m <= ARRIVING_RADIUS_M:
        return 0, "Here now"
    mins = max(1, int(math.ceil(distance_m / WALK_SPEED_MPS / 60.0)))
    return mins, f"~{mins} min walk"


def format_age_label(age_seconds: int) -> str:
    age = max(0, int(age_seconds))
    if age < 5:
        return "Updated just now"
    if age < 60:
        return f"Last seen {age}s ago"
    mins, secs = divmod(age, 60)
    if mins < 60:
        return f"Last seen {mins}m {secs}s ago" if secs >= 10 and mins < 10 else f"Last seen {mins}m ago"
    hours = mins // 60
    return f"Last seen {hours}h+ ago"


def _is_order_active(order: Any) -> bool:
    return getattr(order, "status", None) in RECEIVER_PIN_STATES


def _has_carrier_pin(record: dict[str, Any] | None) -> bool:
    return bool(
        record
        and record.get("carrier_lat") is not None
        and record.get("carrier_lng") is not None
        and record.get("carrier_updated_at") is not None
    )


def _has_receiver_pin(record: dict[str, Any] | None) -> bool:
    return bool(
        record
        and record.get("receiver_lat") is not None
        and record.get("receiver_lng") is not None
    )


def _is_record_empty(record: dict[str, Any]) -> bool:
    return not _has_carrier_pin(record) and not _has_receiver_pin(record)


def project_radar_view(
    order: Any,
    record: dict[str, Any] | None,
    *,
    viewer_role: str,
    now_epoch: float | None = None,
    real_gps_enabled: bool = True,
    exact_mode: bool = False,
) -> dict[str, Any]:
    """Return privacy-safe radar metrics ONLY unless exact_mode=True in isolated local testing."""
    use_exact = bool(exact_mode and real_gps_enabled)
    now_ts = int(time.time() if now_epoch is None else now_epoch)
    carrier_sharing = _has_carrier_pin(record)
    receiver_pin_set = _has_receiver_pin(record)
    can_share_carrier = order.status in CARRIER_SHARE_STATES
    can_pin_receiver = order.status in RECEIVER_PIN_STATES
    simulated = bool(record.get("simulated")) if record else False
    receiver_simulated = bool(record.get("receiver_simulated")) if record else False

    payload: dict[str, Any] = {
        "order_id": order.order_id,
        "food": order.food,
        "canteen": order.canteen,
        "location": order.location,
        "status": order.status,
        "can_share_carrier": can_share_carrier,
        "can_pin_receiver": can_pin_receiver,
        "real_gps_enabled": bool(real_gps_enabled),
        "exact_mode": use_exact,
        "carrier_sharing": carrier_sharing,
        "receiver_pin_set": receiver_pin_set,
        "distance_m": None,
        "distance_label": None,
        "proximity_stage": "IDLE",
        "eta_min": None,
        "eta_label": None,
        "progress_pct": None,
        "accuracy_m": None,
        "accuracy_label": None,
        "bearing_deg": None,
        "bearing_label": None,
        "updated_at": None,
        "age_seconds": None,
        "age_label": None,
        "stale": False,
        "stale_after_seconds": STALE_AFTER_SECONDS,
        "simulated": simulated or receiver_simulated,
        "notice": None,
    }

    if carrier_sharing and record is not None:
        updated_at = int(record["carrier_updated_at"])
        age_seconds = max(0, now_ts - updated_at)
        stale = age_seconds > STALE_AFTER_SECONDS
        raw_acc = record.get("carrier_accuracy_m")
        if use_exact and raw_acc is not None:
            acc_m = round(float(raw_acc), 1)
            acc_label = f"Exact (±{acc_m:g} m)"
        else:
            acc_m, acc_label = round_accuracy_band(raw_acc)
        payload["updated_at"] = updated_at
        payload["age_seconds"] = age_seconds
        payload["age_label"] = format_age_label(age_seconds)
        payload["stale"] = stale
        payload["accuracy_m"] = acc_m
        payload["accuracy_label"] = acc_label

    if use_exact and record is not None:
        exact_debug: dict[str, Any] = {}
        if carrier_sharing:
            exact_debug["carrier"] = {
                "lat": float(record["carrier_lat"]),
                "lng": float(record["carrier_lng"]),
                "accuracy_m": record.get("carrier_accuracy_m"),
            }
        if receiver_pin_set:
            exact_debug["receiver"] = {
                "lat": float(record["receiver_lat"]),
                "lng": float(record["receiver_lng"]),
                "accuracy_m": record.get("receiver_accuracy_m"),
            }
        if exact_debug:
            payload["exact_debug"] = exact_debug

    if not carrier_sharing and not receiver_pin_set:
        payload["proximity_stage"] = "IDLE"
        if viewer_role == "source":
            payload["notice"] = (
                "Tap Start Sharing Location to send privacy-safe distance updates."
                if can_share_carrier
                else "Mark order On My Way / Delivering to enable live GPS sharing."
            )
        else:
            payload["notice"] = "Pin your drop-off spot so distance & ETA appear once Santa starts walking."
        return payload

    if carrier_sharing and not receiver_pin_set:
        payload["proximity_stage"] = "WAITING_PIN"
        payload["notice"] = (
            "Santa GPS is live — waiting for receiver drop-off pin to compute distance."
            if viewer_role == "source"
            else "Santa GPS is live! Pin your drop-off spot to see live distance & ETA."
        )
        return payload

    if receiver_pin_set and not carrier_sharing:
        payload["proximity_stage"] = "WAITING_CARRIER"
        payload["notice"] = (
            "Drop-off pin saved — share live GPS once you leave the pickup spot."
            if viewer_role == "source"
            else "Your drop-off pin is saved. Waiting for Santa to share live GPS."
        )
        return payload

    assert record is not None
    c_lat = float(record["carrier_lat"])
    c_lng = float(record["carrier_lng"])
    r_lat = float(record["receiver_lat"])
    r_lng = float(record["receiver_lng"])
    raw_dist = haversine_meters(c_lat, c_lng, r_lat, r_lng)
    rounded_m, dist_label, stage = round_distance_bucket(raw_dist)
    eta_min, eta_label = estimate_eta_minutes(raw_dist)

    if use_exact:
        exact_m = round(raw_dist, 1)
        exact_secs = int(round(raw_dist / WALK_SPEED_MPS))
        if exact_secs < 60:
            exact_eta_label = f"{exact_secs}s walk"
        else:
            em, es = divmod(exact_secs, 60)
            exact_eta_label = f"{em}m {es}s walk"
        dist_out: int | float = exact_m
        dist_label_out = f"{exact_m:,.1f} m away"
        eta_min_out: int | float = round(exact_secs / 60.0, 2)
        eta_label_out = exact_eta_label
    else:
        dist_out = rounded_m
        dist_label_out = dist_label
        eta_min_out = eta_min
        eta_label_out = eta_label

    start_dist = record.get("start_distance_m")
    if isinstance(start_dist, (int, float)) and start_dist > ARRIVING_RADIUS_M:
        if raw_dist <= ARRIVING_RADIUS_M:
            progress = 100
        else:
            ratio = 1.0 - (raw_dist - ARRIVING_RADIUS_M) / max(1.0, float(start_dist) - ARRIVING_RADIUS_M)
            progress = max(5, min(98, int(round(ratio * 100))))
    else:
        progress = 100 if raw_dist <= ARRIVING_RADIUS_M else 10

    if use_exact and raw_dist >= 1.0:
        b_deg = bearing_degrees(r_lat, r_lng, c_lat, c_lng, exact=True) if viewer_role == "receiver" else bearing_degrees(c_lat, c_lng, r_lat, r_lng, exact=True)
        payload["bearing_deg"] = b_deg
        payload["bearing_label"] = f"{compass_label(b_deg)} ({b_deg}°)"
    elif raw_dist > 25.0:
        if viewer_role == "receiver":
            b_deg = bearing_degrees(r_lat, r_lng, c_lat, c_lng)
        else:
            b_deg = bearing_degrees(c_lat, c_lng, r_lat, r_lng)
        payload["bearing_deg"] = b_deg
        payload["bearing_label"] = compass_label(b_deg)

    payload.update(
        {
            "distance_m": dist_out,
            "distance_label": dist_label_out,
            "proximity_stage": stage,
            "eta_min": eta_min_out,
            "eta_label": eta_label_out,
            "progress_pct": progress,
        }
    )

    if payload["stale"]:
        payload["notice"] = "Location paused — GPS updates stop in browsers when the carrier's screen locks."
    elif stage == "ARRIVING":
        payload["notice"] = "Almost face-to-face! Share the 4-digit OTP at handoff."

    return payload


class GpsStore(ABC):
    """Lightweight ephemeral storage adapter for latest GPS pins per order."""

    @abstractmethod
    def get(self, order_id: str) -> dict[str, Any] | None:
        """Return latest GPS record for order_id or None."""

    @abstractmethod
    def put(self, order_id: str, record: dict[str, Any]) -> None:
        """Overwrite latest GPS record for order_id (no history kept)."""

    @abstractmethod
    def delete(self, order_id: str) -> None:
        """Immediately erase GPS record for order_id."""


class InMemoryGpsStore(GpsStore):
    """Thread-safe local ephemeral GPS store with TTL expiry (mirrors DynamoDBGpsStore)."""

    def __init__(self, ttl_seconds: int = GPS_TTL_SECONDS) -> None:
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, Any]] = {}
        self._ttl_by_order: dict[str, int] = {}
        self.ttl_seconds = ttl_seconds

    def get(self, order_id: str) -> dict[str, Any] | None:
        with self._lock:
            ttl = self._ttl_by_order.get(order_id)
            if ttl is not None and ttl <= int(time.time()):
                self._records.pop(order_id, None)
                self._ttl_by_order.pop(order_id, None)
                return None
            rec = self._records.get(order_id)
            return copy.deepcopy(rec) if rec is not None else None

    def put(self, order_id: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._records[order_id] = copy.deepcopy(record)
            self._ttl_by_order[order_id] = int(time.time()) + self.ttl_seconds

    def delete(self, order_id: str) -> None:
        with self._lock:
            self._records.pop(order_id, None)
            self._ttl_by_order.pop(order_id, None)

    def purge_inactive(self, engine: RelayEngine) -> None:
        with self._lock:
            now_ts = int(time.time())
            for oid in list(self._records.keys()):
                ttl = self._ttl_by_order.get(oid)
                order = engine.orders.get(oid)
                if (ttl is not None and ttl <= now_ts) or order is None or not _is_order_active(order):
                    self._records.pop(oid, None)
                    self._ttl_by_order.pop(oid, None)

    def clear_all(self) -> None:
        with self._lock:
            self._records.clear()
            self._ttl_by_order.clear()


class DynamoDBGpsStore(GpsStore):
    """Single-table DynamoDB GPS store reusing FOODRELAY_TABLE with TTL expiry.

    Stores each active order under pk="GPS#<order_id>" so frequent GPS pings
    never collide with optimistic-lock writes on pk="SESSION#DEFAULT".
    """

    def __init__(
        self,
        table_name: str | None = None,
        client: Any | None = None,
        ttl_seconds: int = GPS_TTL_SECONDS,
        region_name: str | None = None,
    ) -> None:
        self.table_name = table_name or os.environ.get("FOODRELAY_TABLE", "FoodRelayState")
        self.ttl_seconds = ttl_seconds
        self._region_name = region_name or os.environ.get("AWS_REGION")
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            import boto3

            kwargs: dict[str, Any] = {}
            if self._region_name:
                kwargs["region_name"] = self._region_name
            self._client = boto3.client("dynamodb", **kwargs)
        return self._client

    @staticmethod
    def _pk(order_id: str) -> str:
        return f"{GPS_PK_PREFIX}{order_id}"

    def get(self, order_id: str) -> dict[str, Any] | None:
        resp = self.client.get_item(
            TableName=self.table_name,
            Key={"pk": {"S": self._pk(order_id)}},
            ConsistentRead=True,
        )
        item = resp.get("Item")
        if not item:
            return None
        ttl_val = item.get("ttl_epoch", {}).get("N")
        if ttl_val and int(ttl_val) <= int(time.time()):
            return None
        raw = item.get("gps_json", {}).get("S")
        return json.loads(raw) if raw else None

    def put(self, order_id: str, record: dict[str, Any]) -> None:
        ttl_epoch = int(time.time()) + self.ttl_seconds
        self.client.put_item(
            TableName=self.table_name,
            Item={
                "pk": {"S": self._pk(order_id)},
                "gps_json": {"S": json.dumps(record)},
                "ttl_epoch": {"N": str(ttl_epoch)},
            },
        )

    def delete(self, order_id: str) -> None:
        key = {"pk": {"S": self._pk(order_id)}}
        deleter = getattr(self.client, "delete_item", None)
        if callable(deleter):
            deleter(TableName=self.table_name, Key=key)
            return
        # Fallback for minimal mock clients without delete_item: overwrite with expired TTL.
        self.client.put_item(
            TableName=self.table_name,
            Item={"pk": key["pk"], "ttl_epoch": {"N": "0"}},
        )


def _require_order_and_participant(
    engine: RelayEngine,
    order_id: str,
    student_id: str,
    role: str,
) -> Any:
    clean_oid = str(order_id or "").strip().upper()
    clean_sid = str(student_id or "").strip()
    clean_role = str(role or "").strip().lower()
    if clean_role not in {"source", "receiver"}:
        raise RelayError("Invalid GPS role: must be 'source' or 'receiver'.")
    if not clean_oid or clean_oid not in engine.orders:
        raise RelayError(f"Unknown order '{order_id}'.")
    order = engine.orders[clean_oid]
    if clean_role == "source":
        if not clean_sid or order.carrier_id != clean_sid:
            raise RelayError("Only the assigned carrier can share carrier GPS for this order.")
    else:
        if not clean_sid or order.receiver_id != clean_sid:
            raise RelayError("Only the order receiver can set the drop-off pin for this order.")
    return order


def update_gps_location(
    engine: RelayEngine,
    gps_store: GpsStore,
    *,
    student_id: str,
    order_id: str,
    role: str,
    lat: Any,
    lng: Any,
    accuracy_m: Any = None,
    simulated: bool = False,
    now_epoch: float | None = None,
    real_gps_enabled: bool = True,
    exact_mode: bool = False,
) -> dict[str, Any]:
    """Validate and store the latest GPS pin (overwrites previous; never keeps history)."""
    clean_role = str(role or "").strip().lower()
    order = _require_order_and_participant(engine, order_id, student_id, clean_role)

    if not simulated and not real_gps_enabled:
        raise RelayError(
            "Real GPS tracking is disabled outside isolated testing because the app lacks signed session authentication. "
            "Use simulated demo mode instead."
        )

    if clean_role == "source" and order.status not in CARRIER_SHARE_STATES:
        raise RelayError("Carrier GPS sharing is only allowed while order status is DELIVERING.")
    if clean_role == "receiver" and order.status not in RECEIVER_PIN_STATES:
        raise RelayError("Receiver drop-off pin is only available for active accepted orders.")

    lat_f, lng_f = _validate_coord(lat, lng, label=f"{clean_role} GPS coordinate")
    acc_f = _validate_accuracy(accuracy_m)
    now_ts = int(time.time() if now_epoch is None else now_epoch)

    record = gps_store.get(order.order_id) or {}
    if clean_role == "source":
        record["carrier_lat"] = lat_f
        record["carrier_lng"] = lng_f
        record["carrier_accuracy_m"] = acc_f
        record["carrier_updated_at"] = now_ts
        record["simulated"] = bool(simulated)
    else:
        record["receiver_lat"] = lat_f
        record["receiver_lng"] = lng_f
        record["receiver_accuracy_m"] = acc_f
        record["receiver_updated_at"] = now_ts
        record["receiver_simulated"] = bool(simulated)

    if _has_carrier_pin(record) and _has_receiver_pin(record):
        current_dist = haversine_meters(
            float(record["carrier_lat"]),
            float(record["carrier_lng"]),
            float(record["receiver_lat"]),
            float(record["receiver_lng"]),
        )
        prev_start = record.get("start_distance_m")
        if not isinstance(prev_start, (int, float)) or current_dist > float(prev_start):
            record["start_distance_m"] = current_dist

    gps_store.put(order.order_id, record)
    return project_radar_view(
        order,
        record,
        viewer_role=clean_role,
        now_epoch=now_ts,
        real_gps_enabled=real_gps_enabled,
        exact_mode=exact_mode,
    )


def stop_gps_sharing(
    engine: RelayEngine,
    gps_store: GpsStore,
    *,
    student_id: str,
    order_id: str,
    role: str,
    now_epoch: float | None = None,
    real_gps_enabled: bool = True,
    exact_mode: bool = False,
) -> dict[str, Any]:
    """Erase the caller's GPS pin immediately (and delete the record if empty)."""
    clean_role = str(role or "").strip().lower()
    order = _require_order_and_participant(engine, order_id, student_id, clean_role)
    record = gps_store.get(order.order_id) or {}

    if clean_role == "source":
        for key in ("carrier_lat", "carrier_lng", "carrier_accuracy_m", "carrier_updated_at", "start_distance_m", "simulated"):
            record.pop(key, None)
    else:
        for key in ("receiver_lat", "receiver_lng", "receiver_accuracy_m", "receiver_updated_at", "start_distance_m", "receiver_simulated"):
            record.pop(key, None)

    if _is_record_empty(record):
        gps_store.delete(order.order_id)
        final_record = None
    else:
        gps_store.put(order.order_id, record)
        final_record = record

    return project_radar_view(
        order,
        final_record,
        viewer_role=clean_role,
        now_epoch=now_epoch,
        real_gps_enabled=real_gps_enabled,
        exact_mode=exact_mode,
    )


def get_gps_status_for_student(
    engine: RelayEngine,
    gps_store: GpsStore,
    *,
    student_id: str,
    role: str,
    order_id: str | None = None,
    now_epoch: float | None = None,
    real_gps_enabled: bool = True,
    exact_mode: bool = False,
) -> dict[str, Any]:
    """Return privacy-safe radar views ONLY for the caller's active orders."""
    clean_role = str(role or "").strip().lower()
    clean_sid = str(student_id or "").strip()
    if clean_role not in {"source", "receiver"}:
        raise RelayError("Invalid GPS role: must be 'source' or 'receiver'.")
    if not clean_sid:
        raise RelayError("Missing student_id.")

    if isinstance(gps_store, InMemoryGpsStore):
        gps_store.purge_inactive(engine)

    now_ts = int(time.time() if now_epoch is None else now_epoch)
    items: list[dict[str, Any]] = []

    if order_id:
        order = _require_order_and_participant(engine, order_id, clean_sid, clean_role)
        candidates = [order]
    else:
        candidates = [
            o
            for o in engine.orders.values()
            if (o.carrier_id == clean_sid if clean_role == "source" else o.receiver_id == clean_sid)
            and _is_order_active(o)
        ]

    # Put DELIVERING orders first so the active walk is front and center.
    candidates.sort(key=lambda o: (0 if o.status == STATE_DELIVERING else 1, o.order_id))

    for order in candidates:
        if not _is_order_active(order):
            gps_store.delete(order.order_id)
            continue
        rec = gps_store.get(order.order_id)
        items.append(
            project_radar_view(
                order,
                rec,
                viewer_role=clean_role,
                now_epoch=now_ts,
                real_gps_enabled=real_gps_enabled,
                exact_mode=exact_mode,
            )
        )

    return {
        "role": clean_role,
        "student_id": clean_sid,
        "gps_enabled": True,
        "real_gps_enabled": bool(real_gps_enabled),
        "exact_mode": bool(exact_mode and real_gps_enabled),
        "server_time": now_ts,
        "stale_after_seconds": STALE_AFTER_SECONDS,
        "orders": items,
    }


def clear_gps_for_order(gps_store: GpsStore, order_id: str | None) -> None:
    if order_id:
        gps_store.delete(str(order_id))


def clear_gps_for_all_orders(engine: RelayEngine, gps_store: GpsStore) -> None:
    if isinstance(gps_store, InMemoryGpsStore):
        gps_store.clear_all()
        return
    for oid in list(engine.orders.keys()):
        gps_store.delete(oid)


def get_monitor_gps_summary(
    engine: RelayEngine,
    gps_store: GpsStore,
    *,
    now_epoch: float | None = None,
) -> dict[str, dict[str, Any]]:
    """Return privacy-safe GPS radar status per active order for the Monitor view (no raw coords)."""
    if isinstance(gps_store, InMemoryGpsStore):
        gps_store.purge_inactive(engine)
    now_ts = int(time.time() if now_epoch is None else now_epoch)
    summary: dict[str, dict[str, Any]] = {}
    for oid, order in engine.orders.items():
        if not _is_order_active(order):
            continue
        rec = gps_store.get(oid)
        if not rec:
            continue
        view = project_radar_view(order, rec, viewer_role="receiver", now_epoch=now_ts)
        summary[oid] = {
            "carrier_sharing": view["carrier_sharing"],
            "receiver_pin_set": view["receiver_pin_set"],
            "proximity_stage": view["proximity_stage"],
            "distance_label": view["distance_label"],
            "eta_label": view["eta_label"],
            "age_label": view["age_label"],
            "stale": view["stale"],
            "simulated": view["simulated"],
        }
    return summary
