"""FoodRelay M2 Core Engine — 1R-1S & 3R-1S Batching, Honor Score, OTP & Rewards Ledger.

Pure Python domain engine (zero HTTP/AWS dependencies).
Times are integer minutes since midnight on a single simulated day (default start: 19:50 = 1190).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import random
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
import re
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))

# Constants
DEFAULT_START_TIME = 19 * 60 + 50  # 19:50 (1190)
DEFAULT_CANTEEN = "Main Canteen"
BUFFER_MINUTES = 5  # Anti-spam/prank lock after S accepts (if S sets no expected_bill_time and does not bill)
OFFER_TIMEOUT_MINUTES = 2  # Rapido-style auto-dispatch response deadline before re-dispatch
WARMTH_BUDGET_MINUTES = 20  # Hot-food freshness window between billing and delivery ETA
MAX_CHAT_LENGTH = 500
DEFAULT_WALK_MINUTES = 10
DEFAULT_CAPACITY = 1  # Strict 1S-1R peer-to-peer on main (3R-1S batching lives on feat/batching-3r-1s)
MAX_CAPACITY = 1
WISHER_STUDENT_IDS = ["ST01", "ST02", "ST03", "ST07", "ST08", "ST09"]  # Simulator W1..W6
SANTA_STUDENT_IDS = ["ST04", "ST05", "ST06", "ST10", "ST11", "ST12"]   # Simulator S1..S6
DEFAULT_STUDENT_IDS = [f"ST{i:02d}" for i in range(1, 13)]  # ST01..ST12 (6 Wishers + 6 Santas)
HONOR_PRIOR = 3  # Smoothed baseline: 0 events = 100%, 1 fault = 75%, 2 faults = 60%
GENESIS_HASH = "0" * 64

# Honor-gated privileges (zero raw order counts exposed!)
HONOR_TIER_TRUSTED = "TRUSTED"       # 85%+ : cap 3, 5-min buffer
HONOR_TIER_CAUTION = "CAUTION"       # 60-84%: cap 2, 3-min buffer
HONOR_TIER_RESTRICTED = "RESTRICTED" # <60% : cap 1, 2-min buffer
HONOR_TRUSTED_MIN = 85
HONOR_CAUTION_MIN = 60

# Non-cash reward points (illustrative, idempotent append-only ledger)
POINTS_PER_HANDOFF = 10
POINTS_BATCH_3_BONUS = 5

# Order states
STATE_OPEN = "OPEN"
STATE_OFFERED = "OFFERED"
STATE_ACCEPTED = "ACCEPTED"
STATE_BILLED = "BILLED"
STATE_DELIVERING = "DELIVERING"
STATE_DELIVERED = "DELIVERED"
STATE_CANCEL_REQUESTED = "CANCEL_REQUESTED"
STATE_CANCELLED = "CANCELLED"
STATE_CANCELLED_MUTUAL = "CANCELLED_MUTUAL"
STATE_EXPIRED = "EXPIRED"

ALIVE_MIN_X_MINUTES = 5
ALIVE_HARD_CAP_MINUTES = 120
ALIVE_GHOST_FAULT_WEIGHT = 3
STATE_MANUAL_REVIEW = "MANUAL_REVIEW"

ACTIVE_ORDER_STATES = {
    STATE_ACCEPTED,
    STATE_BILLED,
    STATE_DELIVERING,
    STATE_CANCEL_REQUESTED,
}
SLOT_HOLDING_STATES = {STATE_ACCEPTED, STATE_BILLED, STATE_DELIVERING, STATE_CANCEL_REQUESTED}
IDENTITY_REVEALED_STATES = {
    STATE_BILLED,
    STATE_DELIVERING,
    STATE_DELIVERED,
    STATE_CANCEL_REQUESTED,
    STATE_CANCELLED_MUTUAL,
    STATE_MANUAL_REVIEW,
}
TERMINAL_ORDER_STATES = {STATE_DELIVERED, STATE_CANCELLED, STATE_CANCELLED_MUTUAL, STATE_EXPIRED, STATE_MANUAL_REVIEW}


class RelayError(ValueError):
    """Domain validation or state-transition error (leaves state unchanged)."""


def parse_hhmm(value: str) -> int:
    """Convert 'HH:MM' string (00:00..23:59) into integer minutes since midnight."""
    if not isinstance(value, str):
        raise RelayError("Time must be in HH:MM format.")
    raw = value.strip()
    parts = raw.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise RelayError(f"Invalid time '{value}'. Use HH:MM (24-hour format).")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise RelayError(f"Time '{value}' is out of range (00:00 to 23:59).")
    return hour * 60 + minute


def format_hhmm(minutes: int | None) -> str | None:
    """Convert integer minutes since midnight to 'HH:MM'."""
    if minutes is None:
        return None
    clamped = max(0, min(23 * 60 + 59, int(minutes)))
    return f"{clamped // 60:02d}:{clamped % 60:02d}"


def normalize_text(text: str | None) -> str:
    return " ".join((text or "").strip().lower().split())


def _is_any_spot(canteen: str) -> bool:
    return normalize_text(canteen) in {"", "any", "any spot", "all", "all spots", "all campus spots"}


def _canteens_compatible(source_canteen: str, order_canteen: str) -> bool:
    return _is_any_spot(source_canteen) or normalize_text(source_canteen) == normalize_text(order_canteen)


LOCATION_MATCH_THRESHOLD = 0.65
_LOC_ABBREVS = {
    "blk": "block",
    "bldg": "building",
    "hstl": "hostel",
    "hst": "hostel",
    "dept": "department",
    "lib": "library",
    "acad": "academic",
    "audi": "auditorium",
    "gt": "gate",
    "flr": "floor",
    "rm": "room",
    "nr": "near",
    "opp": "opposite",
}
_LOC_UNIT_TOKENS = {"hostel", "block", "wing", "floor", "gate", "tower", "phase", "sector", "room", "building"}


def _clean_location_tokens(text: str | None) -> tuple[str, list[str]]:
    raw = re.sub(r"[^a-z0-9]+", " ", (text or "").strip().lower())
    tokens = [_LOC_ABBREVS.get(tok, tok) for tok in raw.split() if tok]
    return " ".join(tokens), tokens


def _extract_location_identifiers(tokens: list[str]) -> dict[str, str]:
    """Extract explicit short unit identifiers like ('hostel' -> 'a', 'block' -> '2')."""
    ids: dict[str, str] = {}
    for idx, tok in enumerate(tokens[:-1]):
        if tok in _LOC_UNIT_TOKENS:
            nxt = tokens[idx + 1]
            if len(nxt) <= 2 and (nxt.isdigit() or nxt.isalpha()):
                ids[tok] = nxt
    return ids


def compute_location_similarity(
    loc_a: str | None,
    loc_b: str | None,
    threshold: float = LOCATION_MATCH_THRESHOLD,
) -> dict[str, Any]:
    """Compute approximate location match score (0.0..1.0) without relying solely on string equality."""
    norm_a, tokens_a = _clean_location_tokens(loc_a)
    norm_b, tokens_b = _clean_location_tokens(loc_b)

    if not norm_a:
        return {"score": 0.5, "percent": 50, "match_type": "any", "matched": True}
    if not norm_b:
        return {"score": 0.0, "percent": 0, "match_type": "different", "matched": False}
    if norm_a == norm_b:
        return {"score": 1.0, "percent": 100, "match_type": "exact", "matched": True}

    # Guard against confusing distinct buildings/blocks like "Hostel A" vs "Hostel B"
    ids_a = _extract_location_identifiers(tokens_a)
    ids_b = _extract_location_identifiers(tokens_b)
    for unit_key in set(ids_a) & set(ids_b):
        if ids_a[unit_key] != ids_b[unit_key]:
            return {"score": 0.2, "percent": 20, "match_type": "different", "matched": False}

    # Sequence ratio handles typos (e.g. "Hostle" vs "Hostel")
    seq_ratio = SequenceMatcher(None, norm_a, norm_b).ratio()

    # Token Jaccard & overlap ratios handle word reordering (e.g. "B Block Hostel" vs "Hostel B Block")
    set_a, set_b = set(tokens_a), set(tokens_b)
    union = set_a | set_b
    inter = set_a & set_b
    jaccard = len(inter) / len(union) if union else 0.0
    overlap = len(inter) / min(len(set_a), len(set_b)) if (set_a and set_b) else 0.0

    # Also check sorted token sequence ratio
    sorted_ratio = SequenceMatcher(None, " ".join(sorted(tokens_a)), " ".join(sorted(tokens_b))).ratio()

    score = max(seq_ratio, sorted_ratio, 0.55 * seq_ratio + 0.45 * jaccard)
    if (norm_a in norm_b or norm_b in norm_a) and overlap >= 1.0:
        score = max(score, 0.85)
        match_type = "partial"
    elif score >= threshold:
        match_type = "fuzzy"
    else:
        match_type = "different"

    score = max(0.0, min(1.0, score))
    return {
        "score": round(score, 4),
        "percent": int(round(score * 100)),
        "match_type": match_type,
        "matched": score >= threshold,
    }


def locations_match(
    loc_a: str | None,
    loc_b: str | None,
    threshold: float = LOCATION_MATCH_THRESHOLD,
) -> bool:
    return bool(compute_location_similarity(loc_a, loc_b, threshold=threshold)["matched"])


def compute_event_hash(entry: dict[str, Any]) -> str:
    """Deterministic SHA-256 hash over an audit event entry excluding event_hash."""
    payload = {k: v for k, v in entry.items() if k != "event_hash"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def evaluate_thermal_freshness(
    billed_at: int | None,
    expected_delivery_time: int | None,
    budget_minutes: int = WARMTH_BUDGET_MINUTES,
) -> dict[str, Any]:
    """Check whether post-billing carry ETA exceeds the hot-food warmth budget."""
    if billed_at is None or expected_delivery_time is None:
        return {
            "carry_minutes": None,
            "warmth_budget_minutes": budget_minutes,
            "warmth_warning": False,
            "warmth_message": "",
        }
    carry_minutes = expected_delivery_time - billed_at
    warn = carry_minutes > budget_minutes
    message = (
        f"Warmth alert: estimated carry {carry_minutes}m exceeds {budget_minutes}m hot-food budget."
        if warn
        else ""
    )
    return {
        "carry_minutes": carry_minutes,
        "warmth_budget_minutes": budget_minutes,
        "warmth_warning": warn,
        "warmth_message": message,
    }


@dataclass
class Student:
    student_id: str
    contact_number: str = ""
    display_name: str = ""
    default_address: str = ""
    is_guest: bool = False
    password_salt: str = ""
    password_hash: str = ""
    # Internal counters for honor score & rating (NEVER exposed as raw order counts to peers)
    _completed_as_s: int = 0
    _faults_as_s: int = 0
    _completed_as_r: int = 0
    _faults_as_r: int = 0
    _ratings_received: list[int] = field(default_factory=list)

    def honor_score(self) -> int:
        completed = self._completed_as_s + self._completed_as_r
        faults = self._faults_as_s + self._faults_as_r
        return round(100 * (completed + HONOR_PRIOR) / (completed + faults + HONOR_PRIOR))

    def avg_rating(self) -> float:
        if not self._ratings_received:
            return 5.0
        return round(sum(self._ratings_received) / len(self._ratings_received), 2)

    def rank_label(self) -> str:
        """Display rank label: 'Newbie' until rated, then honor tier."""
        if not self._ratings_received:
            return "Newbie"
        return self.honor_tier().title()

    def honor_tier(self) -> str:
        score = self.honor_score()
        if score >= HONOR_TRUSTED_MIN:
            return HONOR_TIER_TRUSTED
        if score >= HONOR_CAUTION_MIN:
            return HONOR_TIER_CAUTION
        return HONOR_TIER_RESTRICTED

    def privileges(self) -> dict[str, Any]:
        """Honor-gated privileges (no raw order counts exposed)."""
        tier = self.honor_tier()
        if tier == HONOR_TIER_TRUSTED:
            return {"tier": tier, "max_capacity": 1, "buffer_minutes": 5}
        if tier == HONOR_TIER_CAUTION:
            return {"tier": tier, "max_capacity": 1, "buffer_minutes": 3}
        return {"tier": tier, "max_capacity": 1, "buffer_minutes": 2}

    def public_profile(self) -> dict[str, Any]:
        """Privacy-safe profile: NO raw order counts exposed."""
        return {
            "student_id": self.student_id,
            "honor_score": self.honor_score(),
            "avg_rating": self.avg_rating(),
            "rank_label": self.rank_label(),
        }

    def to_snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {
            "student_id": self.student_id,
            "contact_number": self.contact_number,
            "_completed_as_s": self._completed_as_s,
            "_faults_as_s": self._faults_as_s,
            "_completed_as_r": self._completed_as_r,
            "_faults_as_r": self._faults_as_r,
            "_ratings_received": list(self._ratings_received),
        }
        if self.display_name:
            snap["display_name"] = self.display_name
        if self.default_address:
            snap["default_address"] = self.default_address
        if self.is_guest:
            snap["is_guest"] = True
        if self.password_salt:
            snap["password_salt"] = self.password_salt
        if self.password_hash:
            snap["password_hash"] = self.password_hash
        return snap

    @classmethod
    def from_snapshot(cls, data: dict[str, Any]) -> "Student":
        return cls(
            student_id=data["student_id"],
            contact_number=data.get("contact_number", ""),
            display_name=data.get("display_name", ""),
            default_address=data.get("default_address", ""),
            is_guest=bool(data.get("is_guest", False)),
            password_salt=data.get("password_salt", ""),
            password_hash=data.get("password_hash", ""),
            _completed_as_s=int(data.get("_completed_as_s", 0)),
            _faults_as_s=int(data.get("_faults_as_s", 0)),
            _completed_as_r=int(data.get("_completed_as_r", 0)),
            _faults_as_r=int(data.get("_faults_as_r", 0)),
            _ratings_received=list(data.get("_ratings_received", [])),
        )


@dataclass
class SourceListing:
    source_id: str
    student_id: str
    canteen: str
    active: bool
    contact_number: str
    approx_leave_time: int | None = None
    destination: str = ""  # Optional free-text real_destination (no default hostel!)
    walk_minutes: int | None = None
    capacity: int = DEFAULT_CAPACITY
    batch_id: str | None = None
    active_order_ids: list[str] = field(default_factory=list)
    created_at: int = 0
    updated_at: int = 0

    @property
    def active_order_id(self) -> str | None:
        """Convenience property for M1 compatibility (first active order)."""
        return self.active_order_ids[0] if self.active_order_ids else None

    @active_order_id.setter
    def active_order_id(self, value: str | None) -> None:
        if value is None:
            self.active_order_ids.clear()
        elif value not in self.active_order_ids:
            self.active_order_ids.append(value)

    @property
    def remaining_capacity(self) -> int:
        return max(0, self.capacity - len(self.active_order_ids))

    def estimated_eta(self) -> int | None:
        if self.approx_leave_time is None:
            return None
        walk = self.walk_minutes if self.walk_minutes is not None else DEFAULT_WALK_MINUTES
        return self.approx_leave_time + walk

    def to_dict(self, include_contact: bool = False) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "student_id": self.student_id,
            "canteen": self.canteen,
            "active": self.active,
            "contact_number": self.contact_number if include_contact else None,
            "contact_hidden": not include_contact,
            "approx_leave_time": self.approx_leave_time,
            "approx_leave_time_hhmm": format_hhmm(self.approx_leave_time),
            "destination": self.destination,
            "walk_minutes": self.walk_minutes,
            "capacity": self.capacity,
            "slots_used": len(self.active_order_ids),
            "remaining_capacity": self.remaining_capacity,
            "batch_id": self.batch_id,
            "estimated_eta": self.estimated_eta(),
            "estimated_eta_hhmm": format_hhmm(self.estimated_eta()),
            "created_at": self.created_at,
            "created_at_hhmm": format_hhmm(self.created_at),
            "updated_at": self.updated_at,
            "updated_at_hhmm": format_hhmm(self.updated_at),
            "active_order_id": self.active_order_id,
            "active_order_ids": list(self.active_order_ids),
        }

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "student_id": self.student_id,
            "canteen": self.canteen,
            "active": self.active,
            "contact_number": self.contact_number,
            "approx_leave_time": self.approx_leave_time,
            "destination": self.destination,
            "walk_minutes": self.walk_minutes,
            "capacity": self.capacity,
            "batch_id": self.batch_id,
            "active_order_ids": list(self.active_order_ids),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_snapshot(cls, data: dict[str, Any]) -> "SourceListing":
        return cls(
            source_id=data["source_id"],
            student_id=data["student_id"],
            canteen=data["canteen"],
            active=bool(data["active"]),
            contact_number=data.get("contact_number", ""),
            approx_leave_time=data.get("approx_leave_time"),
            destination=data.get("destination", ""),
            walk_minutes=data.get("walk_minutes"),
            capacity=int(data.get("capacity", DEFAULT_CAPACITY)),
            batch_id=data.get("batch_id"),
            active_order_ids=list(data.get("active_order_ids", [])),
            created_at=int(data.get("created_at", 0)),
            updated_at=int(data.get("updated_at", 0)),
        )


@dataclass
class Batch:
    batch_id: str
    source_id: str
    carrier_id: str
    canteen: str
    shared_location: str
    order_ids: list[str] = field(default_factory=list)
    created_at: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "source_id": self.source_id,
            "carrier_id": self.carrier_id,
            "canteen": self.canteen,
            "shared_location": self.shared_location,
            "order_ids": list(self.order_ids),
            "created_at": self.created_at,
            "created_at_hhmm": format_hhmm(self.created_at),
        }

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "source_id": self.source_id,
            "carrier_id": self.carrier_id,
            "canteen": self.canteen,
            "shared_location": self.shared_location,
            "order_ids": list(self.order_ids),
            "created_at": self.created_at,
        }

    @classmethod
    def from_snapshot(cls, data: dict[str, Any]) -> "Batch":
        return cls(
            batch_id=data["batch_id"],
            source_id=data["source_id"],
            carrier_id=data["carrier_id"],
            canteen=data["canteen"],
            shared_location=data["shared_location"],
            order_ids=list(data.get("order_ids", [])),
            created_at=int(data.get("created_at", 0)),
        )


@dataclass
class Order:
    order_id: str
    receiver_id: str
    food: str
    location: str  # Free-text real_destination (no default hostel!)
    canteen: str
    earliest_delivery: int
    latest_delivery: int
    contact_number: str
    created_at: int
    status: str = STATE_OPEN
    source_id: str | None = None
    carrier_id: str | None = None
    batch_id: str | None = None
    accepted_at: int | None = None
    buffer_deadline: int | None = None
    expected_bill_time: int | None = None  # Option 1: set after S accepts (e.g. +30 min if eating)
    billed_at: int | None = None
    bill_ref: str = ""
    expected_delivery_time: int | None = None  # Option 2: set when S marks billed at counter
    delivering_at: int | None = None
    delivered_at: int | None = None
    cancelled_at: int | None = None
    cancelled_by: str | None = None
    cancel_reason: str = ""
    kitchen_delay_note: str = ""
    kitchen_delayed_until: int | None = None
    review_reason: str = ""
    review_resolution: str = ""
    # Rapido-style auto-dispatch offer metadata
    offered_to_source_id: str | None = None
    offered_to_carrier_id: str | None = None
    offered_at: int | None = None
    offer_deadline: int | None = None
    # Two-stage mutual cancel metadata (post-billing)
    cancel_requested_by: str | None = None
    cancel_requested_at: int | None = None
    cancel_pre_state: str | None = None
    cancel_responded_by: str | None = None
    cancel_response_note: str = ""
    # Post-cancellation opposite-party penalty rating (0..10 pts deducted from ledger)
    r_cancel_penalty_on_s: int | None = None
    s_cancel_penalty_on_r: int | None = None
    r_cancel_penalty_note: str = ""
    s_cancel_penalty_note: str = ""
    otp: str | None = None
    excluded_source_ids: set[str] = field(default_factory=set)
    r_rated_s: int | None = None
    s_rated_r: int | None = None
    unaccepted_deadline: int | None = None
    wait_id: str | None = None
    accumulated_wait_minutes: int = 0
    retry_count: int = 0
    # 2x -> 3x "Are You Alive?" post-billing heartbeat metadata
    alive_ping_at: int | None = None
    alive_ping_by: str | None = None
    alive_ack_at: int | None = None
    expired_by: str | None = None
    messages: list[dict[str, Any]] = field(default_factory=list)

    def alive_x_minutes(self) -> int:
        if self.billed_at is None or self.expected_delivery_time is None:
            return ALIVE_MIN_X_MINUTES
        return max(int(self.expected_delivery_time - self.billed_at), ALIVE_MIN_X_MINUTES)

    def alive_unlock_at(self) -> int | None:
        if self.billed_at is None:
            return None
        return int(self.billed_at + 2 * self.alive_x_minutes())

    def alive_hard_deadline(self) -> int | None:
        if self.billed_at is None:
            return None
        return int(self.billed_at + min(3 * self.alive_x_minutes(), ALIVE_HARD_CAP_MINUTES))

    def to_dict(
        self,
        include_r_contact: bool = False,
        include_s_contact: bool = False,
        s_contact: str | None = None,
        include_otp: bool = False,
        include_messages: bool = False,
    ) -> dict[str, Any]:
        thermal = evaluate_thermal_freshness(self.billed_at, self.expected_delivery_time)
        return {
            "order_id": self.order_id,
            "receiver_id": self.receiver_id,
            "food": self.food,
            "location": self.location,
            "canteen": self.canteen,
            "earliest_delivery": self.earliest_delivery,
            "earliest_delivery_hhmm": format_hhmm(self.earliest_delivery),
            "latest_delivery": self.latest_delivery,
            "latest_delivery_hhmm": format_hhmm(self.latest_delivery),
            "receiver_contact": self.contact_number if include_r_contact else None,
            "carrier_contact": s_contact if include_s_contact else None,
            "status": self.status,
            "source_id": self.source_id,
            "carrier_id": self.carrier_id,
            "batch_id": self.batch_id,
            "created_at": self.created_at,
            "created_at_hhmm": format_hhmm(self.created_at),
            "accepted_at": self.accepted_at,
            "accepted_at_hhmm": format_hhmm(self.accepted_at),
            "buffer_deadline": self.buffer_deadline,
            "buffer_deadline_hhmm": format_hhmm(self.buffer_deadline),
            "expected_bill_time": self.expected_bill_time,
            "expected_bill_time_hhmm": format_hhmm(self.expected_bill_time),
            "billed_at": self.billed_at,
            "billed_at_hhmm": format_hhmm(self.billed_at),
            "bill_ref": self.bill_ref,
            "expected_delivery_time": self.expected_delivery_time,
            "expected_delivery_time_hhmm": format_hhmm(self.expected_delivery_time),
            "delivering_at": self.delivering_at,
            "delivering_at_hhmm": format_hhmm(self.delivering_at),
            "delivered_at": self.delivered_at,
            "delivered_at_hhmm": format_hhmm(self.delivered_at),
            "cancelled_at": self.cancelled_at,
            "cancelled_at_hhmm": format_hhmm(self.cancelled_at),
            "cancelled_by": self.cancelled_by,
            "cancel_reason": self.cancel_reason,
            "kitchen_delay_note": self.kitchen_delay_note,
            "kitchen_delayed_until": self.kitchen_delayed_until,
            "kitchen_delayed_until_hhmm": format_hhmm(self.kitchen_delayed_until),
            "review_reason": self.review_reason,
            "review_resolution": self.review_resolution,
            "offered_to_source_id": self.offered_to_source_id,
            "offered_to_carrier_id": self.offered_to_carrier_id,
            "offered_at": self.offered_at,
            "offered_at_hhmm": format_hhmm(self.offered_at),
            "offer_deadline": self.offer_deadline,
            "offer_deadline_hhmm": format_hhmm(self.offer_deadline),
            "cancel_requested_by": self.cancel_requested_by,
            "cancel_requested_at": self.cancel_requested_at,
            "cancel_requested_at_hhmm": format_hhmm(self.cancel_requested_at),
            "cancel_pre_state": self.cancel_pre_state,
            "cancel_responded_by": self.cancel_responded_by,
            "cancel_response_note": self.cancel_response_note,
            "r_cancel_penalty_on_s": self.r_cancel_penalty_on_s,
            "s_cancel_penalty_on_r": self.s_cancel_penalty_on_r,
            "r_cancel_penalty_note": self.r_cancel_penalty_note,
            "s_cancel_penalty_note": self.s_cancel_penalty_note,
            "otp": self.otp if include_otp else None,
            "excluded_source_ids": sorted(self.excluded_source_ids),
            "r_rated_s": self.r_rated_s,
            "s_rated_r": self.s_rated_r,
            "unaccepted_deadline": self.unaccepted_deadline,
            "unaccepted_deadline_hhmm": format_hhmm(self.unaccepted_deadline),
            "wait_id": self.wait_id,
            "accumulated_wait_minutes": self.accumulated_wait_minutes,
            "retry_count": self.retry_count,
            "alive_x_minutes": self.alive_x_minutes() if self.billed_at is not None else None,
            "alive_unlock_at": self.alive_unlock_at(),
            "alive_unlock_at_hhmm": format_hhmm(self.alive_unlock_at()),
            "alive_hard_deadline": self.alive_hard_deadline(),
            "alive_hard_deadline_hhmm": format_hhmm(self.alive_hard_deadline()),
            "alive_ping_at": self.alive_ping_at,
            "alive_ping_at_hhmm": format_hhmm(self.alive_ping_at),
            "alive_ping_by": self.alive_ping_by,
            "alive_ack_at": self.alive_ack_at,
            "alive_ack_at_hhmm": format_hhmm(self.alive_ack_at),
            "expired_by": self.expired_by,
            "messages": list(self.messages) if include_messages else [],
            **thermal,
            "can_cancel": self.status in {STATE_OPEN, STATE_OFFERED, STATE_ACCEPTED},
            "billing_locked": self.status
            in {
                STATE_BILLED,
                STATE_DELIVERING,
                STATE_CANCEL_REQUESTED,
                STATE_DELIVERED,
                STATE_CANCELLED_MUTUAL,
                STATE_MANUAL_REVIEW,
            },
        }

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "receiver_id": self.receiver_id,
            "food": self.food,
            "location": self.location,
            "canteen": self.canteen,
            "earliest_delivery": self.earliest_delivery,
            "latest_delivery": self.latest_delivery,
            "contact_number": self.contact_number,
            "created_at": self.created_at,
            "status": self.status,
            "source_id": self.source_id,
            "carrier_id": self.carrier_id,
            "batch_id": self.batch_id,
            "accepted_at": self.accepted_at,
            "buffer_deadline": self.buffer_deadline,
            "expected_bill_time": self.expected_bill_time,
            "billed_at": self.billed_at,
            "bill_ref": self.bill_ref,
            "expected_delivery_time": self.expected_delivery_time,
            "delivering_at": self.delivering_at,
            "delivered_at": self.delivered_at,
            "cancelled_at": self.cancelled_at,
            "cancelled_by": self.cancelled_by,
            "cancel_reason": self.cancel_reason,
            "kitchen_delay_note": self.kitchen_delay_note,
            "kitchen_delayed_until": self.kitchen_delayed_until,
            "review_reason": self.review_reason,
            "review_resolution": self.review_resolution,
            "offered_to_source_id": self.offered_to_source_id,
            "offered_to_carrier_id": self.offered_to_carrier_id,
            "offered_at": self.offered_at,
            "offer_deadline": self.offer_deadline,
            "cancel_requested_by": self.cancel_requested_by,
            "cancel_requested_at": self.cancel_requested_at,
            "cancel_pre_state": self.cancel_pre_state,
            "cancel_responded_by": self.cancel_responded_by,
            "cancel_response_note": self.cancel_response_note,
            "r_cancel_penalty_on_s": self.r_cancel_penalty_on_s,
            "s_cancel_penalty_on_r": self.s_cancel_penalty_on_r,
            "r_cancel_penalty_note": self.r_cancel_penalty_note,
            "s_cancel_penalty_note": self.s_cancel_penalty_note,
            "otp": self.otp,
            "excluded_source_ids": sorted(self.excluded_source_ids),
            "r_rated_s": self.r_rated_s,
            "s_rated_r": self.s_rated_r,
            "unaccepted_deadline": self.unaccepted_deadline,
            "wait_id": self.wait_id,
            "accumulated_wait_minutes": self.accumulated_wait_minutes,
            "retry_count": self.retry_count,
            "alive_ping_at": self.alive_ping_at,
            "alive_ping_by": self.alive_ping_by,
            "alive_ack_at": self.alive_ack_at,
            "expired_by": self.expired_by,
            "messages": [dict(m) for m in self.messages],
        }

    @classmethod
    def from_snapshot(cls, data: dict[str, Any]) -> "Order":
        return cls(
            order_id=data["order_id"],
            receiver_id=data["receiver_id"],
            food=data["food"],
            location=data["location"],
            canteen=data["canteen"],
            earliest_delivery=int(data["earliest_delivery"]),
            latest_delivery=int(data["latest_delivery"]),
            contact_number=data.get("contact_number", ""),
            created_at=int(data["created_at"]),
            status=data.get("status", STATE_OPEN),
            source_id=data.get("source_id"),
            carrier_id=data.get("carrier_id"),
            batch_id=data.get("batch_id"),
            accepted_at=data.get("accepted_at"),
            buffer_deadline=data.get("buffer_deadline"),
            expected_bill_time=data.get("expected_bill_time"),
            billed_at=data.get("billed_at"),
            bill_ref=data.get("bill_ref", ""),
            expected_delivery_time=data.get("expected_delivery_time"),
            delivering_at=data.get("delivering_at"),
            delivered_at=data.get("delivered_at"),
            cancelled_at=data.get("cancelled_at"),
            cancelled_by=data.get("cancelled_by"),
            cancel_reason=data.get("cancel_reason", ""),
            kitchen_delay_note=data.get("kitchen_delay_note", ""),
            kitchen_delayed_until=data.get("kitchen_delayed_until"),
            review_reason=data.get("review_reason", ""),
            review_resolution=data.get("review_resolution", ""),
            offered_to_source_id=data.get("offered_to_source_id"),
            offered_to_carrier_id=data.get("offered_to_carrier_id"),
            offered_at=data.get("offered_at"),
            offer_deadline=data.get("offer_deadline"),
            cancel_requested_by=data.get("cancel_requested_by"),
            cancel_requested_at=data.get("cancel_requested_at"),
            cancel_pre_state=data.get("cancel_pre_state"),
            cancel_responded_by=data.get("cancel_responded_by"),
            cancel_response_note=data.get("cancel_response_note", ""),
            r_cancel_penalty_on_s=data.get("r_cancel_penalty_on_s"),
            s_cancel_penalty_on_r=data.get("s_cancel_penalty_on_r"),
            r_cancel_penalty_note=data.get("r_cancel_penalty_note", ""),
            s_cancel_penalty_note=data.get("s_cancel_penalty_note", ""),
            otp=data.get("otp"),
            excluded_source_ids=set(data.get("excluded_source_ids", [])),
            r_rated_s=data.get("r_rated_s"),
            s_rated_r=data.get("s_rated_r"),
            unaccepted_deadline=data.get("unaccepted_deadline"),
            wait_id=data.get("wait_id"),
            accumulated_wait_minutes=int(data.get("accumulated_wait_minutes", 0)),
            retry_count=int(data.get("retry_count", 0)),
            alive_ping_at=data.get("alive_ping_at"),
            alive_ping_by=data.get("alive_ping_by"),
            alive_ack_at=data.get("alive_ack_at"),
            expired_by=data.get("expired_by"),
            messages=[dict(m) for m in data.get("messages", [])],
        )


class RelayEngine:
    """Single shared in-memory FoodRelay engine supporting 1R-1S and 3R-1S batching."""

    def __init__(self, seed: int | None = None, start_time: int = DEFAULT_START_TIME) -> None:
        self._seed = seed
        self._rng = random.Random(seed)
        self._start_time = start_time
        self.reset()

    def reset(self) -> None:
        self._rng = random.Random(self._seed)
        self.now: int = self._start_time
        self._order_seq: int = 0
        self._source_seq: int = 0
        self._batch_seq: int = 0
        self._event_seq: int = 0
        self.students: dict[str, Student] = {
            sid: Student(student_id=sid, contact_number=f"90000000{i:02d}")
            for i, sid in enumerate(DEFAULT_STUDENT_IDS, start=1)
        }
        self.sources: dict[str, SourceListing] = {}
        self.batches: dict[str, Batch] = {}
        self.orders: dict[str, Order] = {}
        self.events: list[dict[str, Any]] = []
        self.rewards_ledger: list[dict[str, Any]] = []
        self._reward_event_ids: set[str] = set()
        self._log_event(
            actor="SYSTEM",
            action="SESSION_RESET",
            ok=True,
            message=f"Session initialized at {format_hhmm(self.now)} with {', '.join(DEFAULT_STUDENT_IDS)}.",
        )

    # ------------------------------------------------------------------
    # Snapshot Serialization (enables M3 AWS DynamoDB persistence!)
    # ------------------------------------------------------------------
    def to_snapshot(self) -> dict[str, Any]:
        return {
            "now": self.now,
            "start_time": self._start_time,
            "order_seq": self._order_seq,
            "source_seq": self._source_seq,
            "batch_seq": self._batch_seq,
            "event_seq": self._event_seq,
            "students": {sid: s.to_snapshot() for sid, s in self.students.items()},
            "sources": {sid: s.to_snapshot() for sid, s in self.sources.items()},
            "batches": {bid: b.to_snapshot() for bid, b in self.batches.items()},
            "orders": {oid: o.to_snapshot() for oid, o in self.orders.items()},
            "events": [dict(e) for e in self.events],
            "rewards_ledger": list(self.rewards_ledger),
        }

    @classmethod
    def from_snapshot(cls, snapshot: dict[str, Any], seed: int | None = None) -> "RelayEngine":
        engine = cls(seed=seed, start_time=int(snapshot.get("start_time", DEFAULT_START_TIME)))
        engine.now = int(snapshot["now"])
        engine._order_seq = int(snapshot.get("order_seq", 0))
        engine._source_seq = int(snapshot.get("source_seq", 0))
        engine._batch_seq = int(snapshot.get("batch_seq", 0))
        engine._event_seq = int(snapshot.get("event_seq", 0))
        engine.students = {sid: Student.from_snapshot(s) for sid, s in snapshot.get("students", {}).items()}
        engine.sources = {sid: SourceListing.from_snapshot(s) for sid, s in snapshot.get("sources", {}).items()}
        engine.batches = {bid: Batch.from_snapshot(b) for bid, b in snapshot.get("batches", {}).items()}
        engine.orders = {oid: Order.from_snapshot(o) for oid, o in snapshot.get("orders", {}).items()}
        engine.events = [dict(e) for e in snapshot.get("events", [])]
        engine.rewards_ledger = list(snapshot.get("rewards_ledger", []))
        engine._reward_event_ids = {entry["event_id"] for entry in engine.rewards_ledger}
        return engine

    # ------------------------------------------------------------------
    # Helpers & Event / Reward Logging
    # ------------------------------------------------------------------
    def _require_student(self, student_id: str) -> Student:
        sid = (student_id or "").strip().upper()
        if sid not in self.students:
            raise RelayError(f"Unknown student ID '{student_id}'. Choose one of {', '.join(DEFAULT_STUDENT_IDS)}.")
        return self.students[sid]

    @staticmethod
    def _normalize_username(raw_username: str) -> str:
        clean = re.sub(r"[^A-Za-z0-9_]", "_", (raw_username or "").strip()).strip("_").upper()
        if len(clean) < 2 or len(clean) > 24:
            raise RelayError("Username must be 2–24 letters, numbers, or underscores.")
        return clean

    @staticmethod
    def _hash_password(password: str, salt: str) -> str:
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return dk.hex()

    def _private_account_view(self, student: Student) -> dict[str, Any]:
        return {
            **student.public_profile(),
            "display_name": student.display_name or student.student_id,
            "default_address": student.default_address,
            "contact_number": student.contact_number,
            "is_guest": student.is_guest,
            "honor_tier": student.honor_tier(),
            "privileges": student.privileges(),
            "points_balance": self.get_points_balance(student.student_id),
        }

    def register_or_login(
        self,
        username: str,
        password: str,
        mode: str = "login",
        display_name: str = "",
        contact_number: str = "",
        default_address: str = "",
    ) -> dict[str, Any]:
        sid = self._normalize_username(username)
        pwd = str(password or "")
        if len(pwd) < 4:
            raise RelayError("Password must be at least 4 characters.")
        clean_mode = (mode or "login").strip().lower()
        existing = self.students.get(sid)

        if clean_mode == "register":
            if existing is not None:
                raise RelayError(f"Username '{sid}' is already taken. Sign in instead or pick another name.")
            salt = secrets.token_hex(16)
            student = Student(
                student_id=sid,
                display_name=(display_name or username).strip()[:40],
                contact_number=(contact_number or "").strip()[:24],
                default_address=(default_address or "").strip()[:80],
                is_guest=False,
                password_salt=salt,
                password_hash=self._hash_password(pwd, salt),
            )
            self.students[sid] = student
            self._log_event(sid, "ACCOUNT_REGISTER", True, f"New SantaRelay account created for {student.display_name}.")
            return self._private_account_view(student)

        if existing is None:
            if clean_mode == "auto":
                salt = secrets.token_hex(16)
                student = Student(
                    student_id=sid,
                    display_name=(display_name or username).strip()[:40],
                    contact_number=(contact_number or "").strip()[:24],
                    default_address=(default_address or "").strip()[:80],
                    is_guest=False,
                    password_salt=salt,
                    password_hash=self._hash_password(pwd, salt),
                )
                self.students[sid] = student
                self._log_event(sid, "ACCOUNT_REGISTER", True, f"New SantaRelay account created for {student.display_name}.")
                return self._private_account_view(student)
            raise RelayError(f"No account found for '{sid}'. Switch to Create Account to sign up.")

        if existing.is_guest or not existing.password_hash or not existing.password_salt:
            raise RelayError(f"'{sid}' is a guest or simulator ID without a password. Pick another username or use Guest.")
        computed = self._hash_password(pwd, existing.password_salt)
        if not hmac.compare_digest(computed, existing.password_hash):
            raise RelayError("Incorrect password. Please try again.")
        return self._private_account_view(existing)

    def login_guest(
        self,
        name: str = "",
        contact_number: str = "",
        default_address: str = "",
    ) -> dict[str, Any]:
        raw_name = (name or "").strip()
        if raw_name:
            slug = re.sub(r"[^A-Za-z0-9]", "", raw_name)[:14].upper() or "FRIEND"
            sid = f"GUEST_{slug}"
        else:
            sid = f"GUEST_{self._rng.randint(1000, 9999)}"
        existing = self.students.get(sid)
        if existing is not None and not existing.is_guest:
            sid = f"GUEST_{self._rng.randint(1000, 9999)}"
            existing = None
        if existing is None:
            student = Student(
                student_id=sid,
                display_name=raw_name[:40] if raw_name else f"Guest {sid[-4:]}",
                contact_number=(contact_number or "").strip()[:24],
                default_address=(default_address or "").strip()[:80],
                is_guest=True,
            )
            self.students[sid] = student
            self._log_event(sid, "GUEST_LOGIN", True, f"Guest joined as {student.display_name}.")
            return self._private_account_view(student)
        if contact_number and contact_number.strip():
            existing.contact_number = contact_number.strip()[:24]
        if default_address and default_address.strip():
            existing.default_address = default_address.strip()[:80]
        if raw_name:
            existing.display_name = raw_name[:40]
        return self._private_account_view(existing)

    def update_profile(
        self,
        student_id: str,
        display_name: str | None = None,
        contact_number: str | None = None,
        default_address: str | None = None,
    ) -> dict[str, Any]:
        student = self._require_student(student_id)
        if display_name is not None:
            clean = display_name.strip()[:40]
            if clean:
                student.display_name = clean
        if contact_number is not None:
            student.contact_number = contact_number.strip()[:24]
        if default_address is not None:
            student.default_address = default_address.strip()[:80]
        return self._private_account_view(student)

    def _require_order(self, order_id: str) -> Order:
        oid = (order_id or "").strip().upper()
        if oid not in self.orders:
            raise RelayError(f"Order '{order_id}' not found.")
        return self.orders[oid]

    def _generate_otp(self) -> str:
        return f"{self._rng.randint(1000, 9999)}"

    def _log_event(
        self,
        actor: str,
        action: str,
        ok: bool,
        message: str,
        order_id: str | None = None,
        source_id: str | None = None,
        batch_id: str | None = None,
        from_state: str | None = None,
        to_state: str | None = None,
        at_time: int | None = None,
    ) -> dict[str, Any]:
        self._event_seq += 1
        t = self.now if at_time is None else at_time
        prev_hash = self.events[-1]["event_hash"] if self.events else GENESIS_HASH
        entry = {
            "event_id": f"E{self._event_seq:03d}",
            "time": t,
            "time_hhmm": format_hhmm(t),
            "actor": actor,
            "action": action,
            "ok": ok,
            "order_id": order_id,
            "source_id": source_id,
            "batch_id": batch_id,
            "from_state": from_state,
            "to_state": to_state,
            "message": message,
            "prev_hash": prev_hash,
        }
        entry["event_hash"] = compute_event_hash(entry)
        self.events.append(entry)
        return entry

    def verify_audit_chain(self) -> dict[str, Any]:
        """Verify SHA-256 hash chain integrity across the full audit log."""
        expected_prev = GENESIS_HASH
        for idx, entry in enumerate(self.events):
            if entry.get("prev_hash") != expected_prev:
                return {
                    "valid": False,
                    "entries": len(self.events),
                    "broken_at_index": idx,
                    "broken_event_id": entry.get("event_id"),
                    "reason": "prev_hash mismatch",
                    "head_hash": self.events[-1].get("event_hash") if self.events else GENESIS_HASH,
                }
            recomputed = compute_event_hash(entry)
            if entry.get("event_hash") != recomputed:
                return {
                    "valid": False,
                    "entries": len(self.events),
                    "broken_at_index": idx,
                    "broken_event_id": entry.get("event_id"),
                    "reason": "event_hash tampered",
                    "head_hash": self.events[-1].get("event_hash") if self.events else GENESIS_HASH,
                }
            expected_prev = entry["event_hash"]
        return {
            "valid": True,
            "entries": len(self.events),
            "head_hash": expected_prev,
        }

    def _fail(
        self,
        actor: str,
        action: str,
        message: str,
        order_id: str | None = None,
        source_id: str | None = None,
        batch_id: str | None = None,
    ) -> None:
        self._log_event(
            actor=actor,
            action=action,
            ok=False,
            message=message,
            order_id=order_id,
            source_id=source_id,
            batch_id=batch_id,
        )
        raise RelayError(message)

    def credit_reward_idempotent(
        self,
        event_id: str,
        student_id: str,
        points: int,
        reason: str,
        order_id: str | None = None,
        batch_id: str | None = None,
    ) -> bool:
        """Append-only idempotent non-cash reward credit. Returns False if duplicate."""
        if event_id in self._reward_event_ids:
            return False
        self._reward_event_ids.add(event_id)
        entry = {
            "event_id": event_id,
            "time": self.now,
            "time_hhmm": format_hhmm(self.now),
            "student_id": student_id,
            "points": points,
            "reason": reason,
            "order_id": order_id,
            "batch_id": batch_id,
            "label": "non-cash points",
        }
        self.rewards_ledger.append(entry)
        return True

    def get_points_balance(self, student_id: str) -> int:
        return sum(e["points"] for e in self.rewards_ledger if e["student_id"] == student_id)

    def _award_completion_rewards(self, order: Order) -> None:
        if not order.carrier_id:
            return
        self.credit_reward_idempotent(
            event_id=f"REWARD:{order.order_id}:HANDOFF",
            student_id=order.carrier_id,
            points=POINTS_PER_HANDOFF,
            reason=f"Completed handoff for {order.order_id}",
            order_id=order.order_id,
            batch_id=order.batch_id,
        )
        # Check batch-of-3 completion bonus (once per batch!)
        if order.batch_id and order.batch_id in self.batches:
            batch = self.batches[order.batch_id]
            delivered_in_batch = [
                oid for oid in batch.order_ids if oid in self.orders and self.orders[oid].status == STATE_DELIVERED
            ]
            if len(delivered_in_batch) >= 3:
                awarded = self.credit_reward_idempotent(
                    event_id=f"REWARD:{batch.batch_id}:BATCH3_BONUS",
                    student_id=order.carrier_id,
                    points=POINTS_BATCH_3_BONUS,
                    reason=f"Batch-of-3 completion bonus ({batch.batch_id})",
                    batch_id=batch.batch_id,
                )
                if awarded:
                    self._log_event(
                        actor="SYSTEM",
                        action="REWARD_BATCH3_BONUS",
                        ok=True,
                        batch_id=batch.batch_id,
                        message=f"+{POINTS_BATCH_3_BONUS} non-cash bonus points awarded to {order.carrier_id} for completing 3 orders in {batch.batch_id}!",
                    )

    def _find_student_active_source(self, student_id: str) -> SourceListing | None:
        for src in reversed(list(self.sources.values())):
            if src.student_id == student_id and src.active:
                return src
        return None

    def _detach_order_from_source(self, order: Order, source_id: str | None) -> None:
        if source_id and source_id in self.sources:
            src = self.sources[source_id]
            if order.order_id in src.active_order_ids:
                src.active_order_ids.remove(order.order_id)
            if not src.active_order_ids:
                src.batch_id = None

    def _is_batch_destination_compatible(self, src: SourceListing, order: Order) -> bool:
        """All orders in the same batch share the same pickup canteen and drop location."""
        if not src.batch_id or src.batch_id not in self.batches or not src.active_order_ids:
            return True
        batch = self.batches[src.batch_id]
        return locations_match(batch.shared_location, order.location)

    def _clear_offer(self, order: Order) -> tuple[str | None, str | None]:
        """Clear pending auto-dispatch offer metadata and return (source_id, carrier_id)."""
        old_source_id = order.offered_to_source_id
        old_carrier_id = order.offered_to_carrier_id
        order.offered_to_source_id = None
        order.offered_to_carrier_id = None
        order.offered_at = None
        order.offer_deadline = None
        return old_source_id, old_carrier_id

    def _try_dispatch_order(
        self,
        order: Order,
        at_time: int,
        action: str = "DISPATCH_OFFER",
    ) -> dict[str, Any] | None:
        """Offer an OPEN order to the highest-ranked eligible active source (2-min deadline)."""
        ranked = self.rank_sources_for_order(order.order_id)
        if not ranked:
            self._clear_offer(order)
            order.status = STATE_OPEN
            return None
        top = ranked[0]
        order.status = STATE_OFFERED
        order.offered_to_source_id = top["source_id"]
        order.offered_to_carrier_id = top["student_id"]
        order.offered_at = at_time
        order.offer_deadline = at_time + OFFER_TIMEOUT_MINUTES
        return self._log_event(
            actor="SYSTEM",
            action=action,
            ok=True,
            order_id=order.order_id,
            source_id=top["source_id"],
            from_state=STATE_OPEN,
            to_state=STATE_OFFERED,
            at_time=at_time,
            message=(
                f"Auto-dispatched {order.order_id} to {top['student_id']} ({top['source_id']}). "
                f"Respond by {format_hhmm(order.offer_deadline)} ({OFFER_TIMEOUT_MINUTES}-min deadline)."
            ),
        )

    # ------------------------------------------------------------------
    # Virtual Clock & Automatic Expiries
    # ------------------------------------------------------------------
    def _process_expiries_up_to(self, target_time: int) -> list[dict[str, Any]]:
        """Process every offer timeout, buffer timeout, and open-order expiry chronologically."""
        triggered: list[dict[str, Any]] = []
        while True:
            candidates: list[tuple[int, int, str, str]] = []
            # 1) 2-min Rapido-style auto-dispatch offer timeout
            for order in self.orders.values():
                if (
                    order.status == STATE_OFFERED
                    and order.offer_deadline is not None
                    and order.offer_deadline <= target_time
                ):
                    candidates.append((order.offer_deadline, 0, "OFFER_TIMEOUT", order.order_id))
            # 2) 5-min anti-spam buffer expiry (only if ACCEPTED and NO expected_bill_time set yet)
            for order in self.orders.values():
                if (
                    order.status == STATE_ACCEPTED
                    and order.expected_bill_time is None
                    and order.buffer_deadline is not None
                    and order.buffer_deadline <= target_time
                ):
                    candidates.append((order.buffer_deadline, 0, "BUFFER_TIMEOUT", order.order_id))
            # 3) Open order past latest_delivery window OR 5-min unaccepted timeout
            for order in self.orders.values():
                if order.status == STATE_OPEN:
                    if order.unaccepted_deadline is not None and order.unaccepted_deadline <= target_time:
                        candidates.append((order.unaccepted_deadline, 1, "ORDER_UNACCEPTED_EXPIRED", order.order_id))
                    elif order.latest_delivery < target_time:
                        candidates.append((order.latest_delivery + 1, 1, "ORDER_EXPIRED", order.order_id))
            # 4) Post-billing 3x hard ceiling (capped at ALIVE_HARD_CAP_MINUTES) so ghosted orders never hang forever
            for order in self.orders.values():
                if order.status in {STATE_BILLED, STATE_DELIVERING, STATE_CANCEL_REQUESTED} and order.billed_at is not None:
                    hard_dl = order.alive_hard_deadline()
                    if hard_dl is not None and hard_dl <= target_time:
                        candidates.append((hard_dl, 2, "ALIVE_HARD_TIMEOUT", order.order_id))

            if not candidates:
                break

            candidates.sort()
            event_time, _, kind, oid = candidates[0]
            order = self.orders[oid]

            if kind == "OFFER_TIMEOUT":
                old_source_id, old_carrier_id = self._clear_offer(order)
                if old_source_id:
                    order.excluded_source_ids.add(old_source_id)
                order.status = STATE_OPEN

                timeout_ev = self._log_event(
                    actor="SYSTEM",
                    action="OFFER_TIMEOUT",
                    ok=True,
                    order_id=oid,
                    source_id=old_source_id,
                    from_state=STATE_OFFERED,
                    to_state=STATE_OPEN,
                    at_time=event_time,
                    message=(
                        f"Offer for {oid} to {old_carrier_id} ({old_source_id}) timed out after "
                        f"{OFFER_TIMEOUT_MINUTES} min; {old_source_id} excluded."
                    ),
                )
                triggered.append(timeout_ev)

                redispatch_ev = self._try_dispatch_order(order, at_time=event_time, action="OFFER_REDISPATCH")
                if redispatch_ev is not None:
                    triggered.append(redispatch_ev)

            elif kind == "BUFFER_TIMEOUT":
                old_source_id = order.source_id
                old_carrier_id = order.carrier_id
                old_batch_id = order.batch_id
                self._detach_order_from_source(order, old_source_id)
                if old_source_id:
                    order.excluded_source_ids.add(old_source_id)
                if old_carrier_id and old_carrier_id in self.students:
                    self.students[old_carrier_id]._faults_as_s += 1

                order.status = STATE_OPEN
                order.source_id = None
                order.carrier_id = None
                order.batch_id = None
                order.accepted_at = None
                order.buffer_deadline = None
                order.otp = None

                triggered.append(
                    self._log_event(
                        actor="SYSTEM",
                        action="BUFFER_TIMEOUT",
                        ok=True,
                        order_id=oid,
                        source_id=old_source_id,
                        batch_id=old_batch_id,
                        from_state=STATE_ACCEPTED,
                        to_state=STATE_OPEN,
                        at_time=event_time,
                        message=(
                            f"{old_carrier_id} did not set expected bill time or bill within "
                            f"{BUFFER_MINUTES} min. {oid} released back to OPEN (sibling orders unaffected); "
                            f"{old_carrier_id}'s honor score updated."
                        ),
                    )
                )
            elif kind == "ORDER_UNACCEPTED_EXPIRED":
                order.status = STATE_EXPIRED
                order.cancel_reason = "No Santa accepted within 5 min"
                triggered.append(
                    self._log_event(
                        actor="SYSTEM",
                        action="ORDER_EXPIRED",
                        ok=True,
                        order_id=oid,
                        from_state=STATE_OPEN,
                        to_state=STATE_EXPIRED,
                        at_time=event_time,
                        message=(
                            f"{oid} expired — no Santa accepted within 5 min. "
                            f"Available to retry in Past Activity."
                        ),
                    )
                )
            elif kind == "ALIVE_HARD_TIMEOUT":
                old_status = order.status
                old_source_id = order.source_id
                old_carrier_id = order.carrier_id
                old_batch_id = order.batch_id
                self._detach_order_from_source(order, old_source_id)
                order.status = STATE_EXPIRED
                order.cancelled_at = event_time
                order.otp = None
                if order.alive_ack_at is not None:
                    order.expired_by = "ALIVE_TIMEOUT"
                    order.cancel_reason = "Expired after 3x ETA grace window (Santa responded alive, no OTP)."
                    action_name = "ORDER_EXPIRED_ALIVE_TIMEOUT"
                    msg = (
                        f"{oid} expired at 3x ETA after Santa {old_carrier_id} confirmed alive. "
                        f"Zero honor penalty."
                    )
                else:
                    order.expired_by = "SANTA_GHOSTED"
                    if old_carrier_id and old_carrier_id in self.students:
                        self.students[old_carrier_id]._faults_as_s += ALIVE_GHOST_FAULT_WEIGHT
                    order.cancel_reason = (
                        "Expired — Santa did not respond to alive check before 3x ETA "
                        f"(+{ALIVE_GHOST_FAULT_WEIGHT} honor fault penalty)."
                    )
                    action_name = "ORDER_EXPIRED_SANTA_GHOSTED"
                    msg = (
                        f"{oid} expired — Santa {old_carrier_id} did not respond before 3x ETA. "
                        f"Heavy honor penalty (+{ALIVE_GHOST_FAULT_WEIGHT} faults) applied."
                    )
                triggered.append(
                    self._log_event(
                        actor="SYSTEM",
                        action=action_name,
                        ok=True,
                        order_id=oid,
                        source_id=old_source_id,
                        batch_id=old_batch_id,
                        from_state=old_status,
                        to_state=STATE_EXPIRED,
                        at_time=event_time,
                        message=msg,
                    )
                )
            elif kind == "ORDER_EXPIRED":
                order.status = STATE_EXPIRED
                triggered.append(
                    self._log_event(
                        actor="SYSTEM",
                        action="ORDER_EXPIRED",
                        ok=True,
                        order_id=oid,
                        from_state=STATE_OPEN,
                        to_state=STATE_EXPIRED,
                        at_time=event_time,
                        message=(
                            f"{oid} passed latest delivery window "
                            f"({format_hhmm(order.latest_delivery)}) with no carrier."
                        ),
                    )
                )

        return triggered

    def advance_time(self, minutes: int) -> dict[str, Any]:
        if not isinstance(minutes, int) or minutes <= 0:
            self._fail("TESTER", "ADVANCE_TIME", "Minutes to advance must be a positive integer.")
        target = self.now + minutes
        if target >= 24 * 60:
            self._fail("TESTER", "ADVANCE_TIME", "Cannot advance past 23:59 on the single simulated day.")
        triggered = self._process_expiries_up_to(target)
        old = self.now
        self.now = target
        self._log_event(
            actor="TESTER",
            action="CLOCK_ADVANCE",
            ok=True,
            message=f"Clock moved {format_hhmm(old)} → {format_hhmm(self.now)} (+{minutes}m).",
        )
        return {"now": self.now, "now_hhmm": format_hhmm(self.now), "triggered": triggered}

    def sync_real_clock(self, hhmm: str | None = None) -> dict[str, Any]:
        """Align engine clock to real current time (IST by default) without breaking active orders."""
        if hhmm and str(hhmm).strip():
            target = parse_hhmm(str(hhmm).strip())
        else:
            now_ist = datetime.now(IST)
            target = now_ist.hour * 60 + now_ist.minute
        triggered: list[dict[str, Any]] = []
        if target >= self.now:
            triggered = self._process_expiries_up_to(target)
            self.now = target
        else:
            # New day rollover: only step back safely
            self.now = target
            triggered = self._process_expiries_up_to(target)
        return {"now": self.now, "now_hhmm": format_hhmm(self.now), "triggered": triggered}

    def jump_to_time(self, hhmm: str) -> dict[str, Any]:
        target = parse_hhmm(hhmm)
        if target < self.now:
            self._fail(
                "TESTER",
                "JUMP_TIME",
                f"Cannot jump backwards from {format_hhmm(self.now)} to {format_hhmm(target)}.",
            )
        if target == self.now:
            self._process_expiries_up_to(self.now)
            return {"now": self.now, "now_hhmm": format_hhmm(self.now), "triggered": []}
        return self.advance_time(target - self.now)

    # ------------------------------------------------------------------
    # Matching & Sorting (Layer 1: Time → Batch Combine → Layer 2: Location)
    # ------------------------------------------------------------------
    def _score_pair(self, source: SourceListing, order: Order) -> dict[str, Any]:
        eta = source.estimated_eta()
        # Layer 1: Time compatibility
        if eta is None:
            time_tier = 1
            time_label = "Flexible (no leave time)"
        elif order.earliest_delivery <= eta <= order.latest_delivery:
            time_tier = 0
            time_label = f"Time match (ETA {format_hhmm(eta)})"
        else:
            time_tier = 2
            time_label = (
                f"Outside window (ETA {format_hhmm(eta)} vs "
                f"{format_hhmm(order.earliest_delivery)}–{format_hhmm(order.latest_delivery)})"
            )

        # Batch combine preference: if S already holds an active batch at same location with free slot
        can_batch_combine = (
            source.batch_id is not None
            and len(source.active_order_ids) > 0
            and source.remaining_capacity > 0
            and self._is_batch_destination_compatible(source, order)
        )
        batch_tier = 0 if can_batch_combine else 1

        # Layer 2: Approximate location compatibility (fuzzy + token + identifier guard)
        loc_sim = compute_location_similarity(source.destination, order.location)
        loc_score = loc_sim["percent"]
        loc_match_type = loc_sim["match_type"]
        if loc_match_type == "any":
            loc_tier = 2
            loc_label = "Any destination"
        elif loc_match_type == "exact":
            loc_tier = 0
            loc_label = f"Exact location match ({loc_score}%)"
        elif loc_sim["matched"]:
            loc_tier = 1
            loc_label = f"Approx match ({loc_score}% · {source.destination})"
        else:
            loc_tier = 3
            loc_label = f"Different destination ({loc_score}% · {source.destination})"

        s_honor = self.students[source.student_id].honor_score()
        sort_key = (
            time_tier,
            loc_tier,
            -loc_score,
            batch_tier,
            eta if eta is not None else 99999,
            -s_honor,
            source.source_id,
            order.order_id,
        )
        return {
            "time_tier": time_tier,
            "time_label": time_label,
            "batch_tier": batch_tier,
            "can_batch_combine": can_batch_combine,
            "loc_tier": loc_tier,
            "loc_label": loc_label,
            "loc_score": loc_score,
            "loc_match_type": loc_match_type,
            "eta_hhmm": format_hhmm(eta),
            "sort_key": sort_key,
        }

    def rank_sources_for_order(self, order_id: str) -> list[dict[str, Any]]:
        order = self._require_order(order_id)
        ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        for src in self.sources.values():
            if not src.active:
                continue
            if src.student_id == order.receiver_id:
                continue
            if not _canteens_compatible(src.canteen, order.canteen):
                continue
            if order.order_id not in src.active_order_ids:
                if src.remaining_capacity <= 0:
                    continue
                if not self._is_batch_destination_compatible(src, order):
                    continue
            if src.source_id in order.excluded_source_ids:
                continue
            info = self._score_pair(src, order)
            profile = self.students[src.student_id].public_profile()
            reveal_contact = (
                order.source_id == src.source_id and order.status in ACTIVE_ORDER_STATES | {STATE_DELIVERED}
            )
            item = {
                **src.to_dict(include_contact=reveal_contact),
                **profile,
                "time_tier": info["time_tier"],
                "time_label": info["time_label"],
                "loc_tier": info["loc_tier"],
                "loc_label": info["loc_label"],
                "loc_score": info["loc_score"],
                "loc_match_type": info["loc_match_type"],
                "can_batch_combine": info["can_batch_combine"],
            }
            ranked.append((info["sort_key"], item))
        ranked.sort(key=lambda pair: pair[0])
        return [item for _, item in ranked]

    def rank_open_orders_for_source(self, source_id: str) -> list[dict[str, Any]]:
        src = self.sources.get((source_id or "").strip().upper())
        if src is None or not src.active:
            return []
        ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        for order in self.orders.values():
            if order.status != STATE_OPEN:
                continue
            if order.receiver_id == src.student_id:
                continue
            if not _canteens_compatible(src.canteen, order.canteen):
                continue
            if src.source_id in order.excluded_source_ids:
                continue
            info = self._score_pair(src, order)
            profile = self.students[order.receiver_id].public_profile()
            batch_compatible = self._is_batch_destination_compatible(src, order)
            total_waited = order.accumulated_wait_minutes + max(0, self.now - order.created_at)
            item = {
                **order.to_dict(include_r_contact=False, include_s_contact=False, include_otp=False),
                "total_waited_minutes": total_waited,
                "receiver_profile": profile,
                "time_tier": info["time_tier"],
                "time_label": info["time_label"],
                "loc_tier": info["loc_tier"],
                "loc_label": info["loc_label"],
                "loc_score": info["loc_score"],
                "loc_match_type": info["loc_match_type"],
                "can_batch_combine": info["can_batch_combine"],
                "batch_compatible": batch_compatible,
            }
            ranked.append(((-total_waited, -order.retry_count, *info["sort_key"]), item))
        ranked.sort(key=lambda pair: pair[0])
        return [item for _, item in ranked]

    # ------------------------------------------------------------------
    # Receiver (R) Actions
    # ------------------------------------------------------------------
    def create_order(
        self,
        receiver_id: str,
        food: str,
        location: str,
        earliest_delivery: str,
        latest_delivery: str,
        contact_number: str,
        canteen: str = DEFAULT_CANTEEN,
        auto_expire_minutes: int | None = None,
        retry_of_order_id: str | None = None,
    ) -> Order:
        self._process_expiries_up_to(self.now)
        student = self._require_student(receiver_id)
        clean_food = (food or "").strip()
        clean_location = (location or "").strip()
        clean_canteen = (canteen or "").strip() or DEFAULT_CANTEEN
        clean_contact = (contact_number or "").strip() or student.contact_number

        if not clean_food:
            self._fail(student.student_id, "CREATE_ORDER", "Food item is required.")
        if not clean_location:
            self._fail(
                student.student_id,
                "CREATE_ORDER",
                "Delivery location is required (enter your real destination).",
            )
        if not clean_contact:
            self._fail(student.student_id, "CREATE_ORDER", "Contact number is required.")

        earliest = parse_hhmm(earliest_delivery)
        latest = parse_hhmm(latest_delivery)
        if earliest > latest:
            self._fail(
                student.student_id,
                "CREATE_ORDER",
                f"Invalid delivery window: earliest ({format_hhmm(earliest)}) is after latest ({format_hhmm(latest)}).",
            )
        if latest < self.now:
            self._fail(
                student.student_id,
                "CREATE_ORDER",
                f"Invalid delivery window: latest ({format_hhmm(latest)}) is already in the past (now {format_hhmm(self.now)}).",
            )

        student.contact_number = clean_contact
        prev_order = self.orders.get((retry_of_order_id or "").strip().upper())
        if prev_order is not None and prev_order.receiver_id != student.student_id:
            prev_order = None

        # Prevent duplicate spam when user isn't retrying a finished/expired wish
        if auto_expire_minutes is not None and prev_order is None:
            for existing in self.orders.values():
                if (
                    existing.receiver_id == student.student_id
                    and existing.status in {STATE_OPEN, STATE_OFFERED}
                    and normalize_text(existing.food) == normalize_text(clean_food)
                    and normalize_text(existing.canteen) == normalize_text(clean_canteen)
                ):
                    self._fail(
                        student.student_id,
                        "CREATE_ORDER",
                        f"You already have an active wish ({existing.order_id}) for {clean_food}.",
                    )

        self._order_seq += 1
        unaccepted_deadline: int | None = None
        if auto_expire_minutes is not None:
            try:
                mins = int(auto_expire_minutes)
                if mins > 0:
                    unaccepted_deadline = min(24 * 60 - 1, self.now + mins)
            except (TypeError, ValueError):
                pass
        if prev_order is not None:
            wait_id = prev_order.wait_id or f"W{prev_order.order_id.lstrip('O') or self._order_seq}"
            prev_end = prev_order.cancelled_at or prev_order.unaccepted_deadline or self.now
            accumulated_wait = prev_order.accumulated_wait_minutes + max(1, prev_end - prev_order.created_at)
            retry_count = prev_order.retry_count + 1
        else:
            wait_id = f"W{self._order_seq}"
            accumulated_wait = 0
            retry_count = 0

        order = Order(
            order_id=f"O{self._order_seq}",
            receiver_id=student.student_id,
            food=clean_food,
            location=clean_location,
            canteen=clean_canteen,
            earliest_delivery=earliest,
            latest_delivery=latest,
            contact_number=clean_contact,
            created_at=self.now,
            unaccepted_deadline=unaccepted_deadline,
            wait_id=wait_id,
            accumulated_wait_minutes=accumulated_wait,
            retry_count=retry_count,
        )
        self.orders[order.order_id] = order
        matched_count = len(self.rank_sources_for_order(order.order_id))
        self._log_event(
            actor=student.student_id,
            action="CREATE_ORDER",
            ok=True,
            order_id=order.order_id,
            from_state=None,
            to_state=STATE_OPEN,
            message=(
                f"Order {order.order_id}: '{clean_food}' → '{clean_location}' "
                f"({clean_canteen}, {format_hhmm(earliest)}–{format_hhmm(latest)}). "
                f"{matched_count} active source(s) visible."
            ),
        )
        return order

    def cancel_order_by_receiver(self, receiver_id: str, order_id: str, reason: str = "") -> Order:
        self._process_expiries_up_to(self.now)
        student = self._require_student(receiver_id)
        order = self._require_order(order_id)

        if order.receiver_id != student.student_id:
            self._fail(
                student.student_id,
                "R_CANCEL",
                f"Only receiver {order.receiver_id} can cancel {order.order_id}.",
                order_id=order.order_id,
            )
        if order.status in {
            STATE_BILLED,
            STATE_DELIVERING,
            STATE_CANCEL_REQUESTED,
            STATE_DELIVERED,
            STATE_MANUAL_REVIEW,
        }:
            self._fail(
                student.student_id,
                "R_CANCEL",
                f"Blocked: {order.order_id} is already {order.status}. Nobody can cancel unilaterally after billing; use mutual cancel request instead.",
                order_id=order.order_id,
                source_id=order.source_id,
                batch_id=order.batch_id,
            )
        if order.status in {STATE_CANCELLED, STATE_CANCELLED_MUTUAL, STATE_EXPIRED}:
            self._fail(
                student.student_id,
                "R_CANCEL",
                f"{order.order_id} is already {order.status}.",
                order_id=order.order_id,
            )

        old_state = order.status
        old_source_id = order.source_id
        old_batch_id = order.batch_id
        fault_applied = old_state == STATE_ACCEPTED
        if fault_applied:
            student._faults_as_r += 1
        self._detach_order_from_source(order, old_source_id)
        self._clear_offer(order)

        order.status = STATE_CANCELLED
        order.batch_id = None
        order.cancelled_at = self.now
        order.cancelled_by = student.student_id
        order.cancel_reason = (reason or "").strip()
        order.otp = None

        self._log_event(
            actor=student.student_id,
            action="R_CANCEL",
            ok=True,
            order_id=order.order_id,
            source_id=old_source_id,
            batch_id=old_batch_id,
            from_state=old_state,
            to_state=STATE_CANCELLED,
            message=(
                f"{student.student_id} cancelled {order.order_id} before billing"
                + (f" (remaining orders in {old_batch_id} continue normally)." if old_batch_id else ".")
                + (" Honor score impacted since carrier had accepted." if fault_applied else "")
            ),
        )
        return order

    # ------------------------------------------------------------------
    # Source (S) Actions
    # ------------------------------------------------------------------
    def set_source_status(
        self,
        student_id: str,
        active: bool,
        contact_number: str = "",
        canteen: str = DEFAULT_CANTEEN,
        approx_leave_time: str | None = None,
        destination: str = "",
        walk_minutes: int | str | None = None,
        capacity: int | str = DEFAULT_CAPACITY,
    ) -> SourceListing:
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        clean_canteen = (canteen or "").strip() or DEFAULT_CANTEEN
        clean_dest = (destination or "").strip()
        clean_contact = (contact_number or "").strip() or student.contact_number

        leave_min: int | None = None
        if approx_leave_time is not None and str(approx_leave_time).strip() != "":
            leave_min = parse_hhmm(str(approx_leave_time))
            if leave_min < self.now:
                self._fail(
                    student.student_id,
                    "SOURCE_UPDATE",
                    f"Approx leave time ({format_hhmm(leave_min)}) cannot be in the past (now {format_hhmm(self.now)}).",
                )

        walk_val: int | None = None
        if walk_minutes is not None and str(walk_minutes).strip() != "":
            try:
                walk_val = int(walk_minutes)
            except (TypeError, ValueError):
                self._fail(student.student_id, "SOURCE_UPDATE", "Walk minutes must be a whole number.")
            if walk_val <= 0:
                self._fail(student.student_id, "SOURCE_UPDATE", "Walk minutes must be greater than 0.")

        try:
            cap_val = int(capacity)
        except (TypeError, ValueError):
            self._fail(student.student_id, "SOURCE_UPDATE", "Capacity must be a number from 1 to 3.")
        if not (1 <= cap_val <= MAX_CAPACITY):
            self._fail(student.student_id, "SOURCE_UPDATE", f"Capacity must be between 1 and {MAX_CAPACITY}.")
        priv = student.privileges()
        if cap_val > priv["max_capacity"]:
            self._fail(
                student.student_id,
                "SOURCE_UPDATE",
                f"Honor tier {priv['tier']} ({student.honor_score()}%) allows max capacity {priv['max_capacity']}.",
            )

        existing = self._find_student_active_source(student.student_id)
        if not active:
            if existing is None:
                self._fail(student.student_id, "SOURCE_OFF", f"{student.student_id} is not currently active.")
            if existing.active_order_ids:
                first_oid = existing.active_order_ids[0]
                active_order = self.orders[first_oid]
                if active_order.status in {
                    STATE_BILLED,
                    STATE_DELIVERING,
                    STATE_CANCEL_REQUESTED,
                    STATE_MANUAL_REVIEW,
                }:
                    self._fail(
                        student.student_id,
                        "SOURCE_OFF",
                        f"Cannot turn OFF while carrying billed/review order {first_oid}.",
                        order_id=first_oid,
                        source_id=existing.source_id,
                    )
                self._fail(
                    student.student_id,
                    "SOURCE_OFF",
                    f"Withdraw from active order(s) {', '.join(existing.active_order_ids)} first before turning OFF.",
                    order_id=first_oid,
                    source_id=existing.source_id,
                )
            existing.active = False
            existing.updated_at = self.now
            self._log_event(
                actor=student.student_id,
                action="SOURCE_OFF",
                ok=True,
                source_id=existing.source_id,
                message=f"{student.student_id} turned OFF active source status ({existing.source_id}).",
            )
            return existing

        if not clean_contact:
            self._fail(student.student_id, "SOURCE_ON", "Contact number is required when turning ON.")

        if existing is not None and cap_val < len(existing.active_order_ids):
            self._fail(
                student.student_id,
                "SOURCE_UPDATE",
                f"Cannot reduce capacity to {cap_val} while carrying {len(existing.active_order_ids)} active order(s).",
                source_id=existing.source_id,
            )

        student.contact_number = clean_contact
        if existing is not None:
            existing.canteen = clean_canteen
            existing.approx_leave_time = leave_min
            existing.destination = clean_dest
            existing.walk_minutes = walk_val
            existing.capacity = cap_val
            existing.contact_number = clean_contact
            existing.updated_at = self.now
            src = existing
            action = "SOURCE_UPDATE"
        else:
            self._source_seq += 1
            src = SourceListing(
                source_id=f"S{self._source_seq}",
                student_id=student.student_id,
                canteen=clean_canteen,
                active=True,
                contact_number=clean_contact,
                approx_leave_time=leave_min,
                destination=clean_dest,
                walk_minutes=walk_val,
                capacity=cap_val,
                created_at=self.now,
                updated_at=self.now,
            )
            self.sources[src.source_id] = src
            action = "SOURCE_ON"

        leave_info = f"leave ~{format_hhmm(leave_min)}" if leave_min is not None else "no leave time"
        dest_info = f"dest '{clean_dest}'" if clean_dest else "any destination"
        self._log_event(
            actor=student.student_id,
            action=action,
            ok=True,
            source_id=src.source_id,
            message=f"{student.student_id} active at {clean_canteen} ({src.source_id}: cap {cap_val}, {leave_info}, {dest_info}).",
        )
        return src

    def dispatch_order(self, order_id: str) -> Order:
        """Rapido-style auto-dispatch: OPEN -> OFFERED to best active S (2-min deadline)."""
        self._process_expiries_up_to(self.now)
        order = self._require_order(order_id)
        if order.status != STATE_OPEN:
            self._fail(
                "SYSTEM",
                "DISPATCH_OFFER",
                f"Cannot dispatch {order.order_id}: status is {order.status} (must be OPEN).",
                order_id=order.order_id,
            )
        event = self._try_dispatch_order(order, at_time=self.now, action="DISPATCH_OFFER")
        if event is None:
            self._fail(
                "SYSTEM",
                "DISPATCH_OFFER",
                f"No eligible active source available to dispatch {order.order_id}.",
                order_id=order.order_id,
            )
        return order

    def respond_to_offer(
        self,
        student_id: str,
        order_id: str,
        accept: bool,
        reason: str = "",
    ) -> Order:
        """Offered source accepts (-> ACCEPTED) or declines (re-dispatches to next best S)."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        order = self._require_order(order_id)

        if order.status != STATE_OFFERED:
            self._fail(
                student.student_id,
                "OFFER_RESPOND",
                f"No active offer on {order.order_id} (status is {order.status}).",
                order_id=order.order_id,
            )
        if order.offered_to_carrier_id != student.student_id:
            self._fail(
                student.student_id,
                "OFFER_RESPOND",
                f"{order.order_id} is currently offered to {order.offered_to_carrier_id}, not {student.student_id}.",
                order_id=order.order_id,
            )

        if accept:
            old_offer = (
                order.offered_to_source_id,
                order.offered_to_carrier_id,
                order.offered_at,
                order.offer_deadline,
            )
            self._clear_offer(order)
            order.status = STATE_OPEN
            try:
                return self.accept_order(student.student_id, order.order_id)
            except RelayError:
                order.status = STATE_OFFERED
                (
                    order.offered_to_source_id,
                    order.offered_to_carrier_id,
                    order.offered_at,
                    order.offer_deadline,
                ) = old_offer
                raise

        # Decline: exclude this source listing and immediately re-dispatch to next best S
        declined_source_id, _ = self._clear_offer(order)
        if declined_source_id:
            order.excluded_source_ids.add(declined_source_id)
        order.status = STATE_OPEN
        clean_reason = (reason or "").strip()
        self._log_event(
            actor=student.student_id,
            action="OFFER_DECLINED",
            ok=True,
            order_id=order.order_id,
            source_id=declined_source_id,
            from_state=STATE_OFFERED,
            to_state=STATE_OPEN,
            message=(
                f"{student.student_id} ({declined_source_id}) declined offer for {order.order_id}"
                + (f" ({clean_reason})" if clean_reason else "")
                + f"; {declined_source_id} excluded."
            ),
        )
        self._try_dispatch_order(order, at_time=self.now, action="OFFER_REDISPATCH")
        return order

    def accept_order(self, student_id: str, order_id: str) -> Order:
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        order = self._require_order(order_id)

        src = self._find_student_active_source(student.student_id)
        if src is None:
            self._fail(
                student.student_id,
                "S_ACCEPT",
                f"{student.student_id} must turn ON active status at the canteen first.",
                order_id=order.order_id,
            )
        if order.receiver_id == student.student_id:
            self._fail(
                student.student_id,
                "S_ACCEPT",
                "Cannot accept your own order.",
                order_id=order.order_id,
                source_id=src.source_id,
            )
        if order.status != STATE_OPEN:
            self._fail(
                student.student_id,
                "S_ACCEPT",
                f"Cannot accept {order.order_id}: status is {order.status} (already taken or closed).",
                order_id=order.order_id,
                source_id=src.source_id,
            )
        if not _canteens_compatible(src.canteen, order.canteen):
            self._fail(
                student.student_id,
                "S_ACCEPT",
                f"Canteen mismatch: you are at '{src.canteen}', order is from '{order.canteen}'.",
                order_id=order.order_id,
                source_id=src.source_id,
            )
        if src.remaining_capacity <= 0:
            self._fail(
                student.student_id,
                "S_ACCEPT",
                f"Capacity full ({len(src.active_order_ids)}/{src.capacity}) on {src.source_id}.",
                order_id=order.order_id,
                source_id=src.source_id,
            )
        if not self._is_batch_destination_compatible(src, order):
            active_batch = self.batches[src.batch_id]
            self._fail(
                student.student_id,
                "S_ACCEPT",
                f"Batch {active_batch.batch_id} is locked to destination '{active_batch.shared_location}' (cannot mix '{order.location}').",
                order_id=order.order_id,
                source_id=src.source_id,
                batch_id=active_batch.batch_id,
            )
        if src.source_id in order.excluded_source_ids:
            self._fail(
                student.student_id,
                "S_ACCEPT",
                f"Source {src.source_id} previously withdrew or timed out on {order.order_id}.",
                order_id=order.order_id,
                source_id=src.source_id,
            )

        # Assign or reuse parent batch ID (B1, B2, ...)
        if src.batch_id and src.batch_id in self.batches and src.active_order_ids:
            batch = self.batches[src.batch_id]
        else:
            self._batch_seq += 1
            batch = Batch(
                batch_id=f"B{self._batch_seq}",
                source_id=src.source_id,
                carrier_id=student.student_id,
                canteen=src.canteen,
                shared_location=order.location,
                created_at=self.now,
            )
            self.batches[batch.batch_id] = batch
            src.batch_id = batch.batch_id

        if order.order_id not in batch.order_ids:
            batch.order_ids.append(order.order_id)
        if order.order_id not in src.active_order_ids:
            src.active_order_ids.append(order.order_id)

        priv = student.privileges()
        buf_min = priv["buffer_minutes"]
        order.status = STATE_ACCEPTED
        order.source_id = src.source_id
        order.carrier_id = student.student_id
        order.batch_id = batch.batch_id
        order.accepted_at = self.now
        order.buffer_deadline = self.now + buf_min
        order.otp = self._generate_otp()

        self._log_event(
            actor=student.student_id,
            action="S_ACCEPT",
            ok=True,
            order_id=order.order_id,
            source_id=src.source_id,
            batch_id=batch.batch_id,
            from_state=STATE_OPEN,
            to_state=STATE_ACCEPTED,
            message=(
                f"{student.student_id} ({src.source_id}) accepted {order.order_id} into {batch.batch_id} "
                f"({len(src.active_order_ids)}/{src.capacity} slots). "
                f"{buf_min}-min buffer until {format_hhmm(order.buffer_deadline)} ({priv['tier']} tier)."
            ),
        )
        return order

    def set_expected_bill_time(self, student_id: str, order_id: str, expected_bill_time: str) -> Order:
        """Option 1: S sets expected bill/purchase time after accepting (e.g. currently eating, +30m)."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        order = self._require_order(order_id)

        if order.carrier_id != student.student_id:
            self._fail(
                student.student_id,
                "SET_EXPECTED_BILL_TIME",
                f"Only assigned source {order.carrier_id} can set expected bill time.",
                order_id=order.order_id,
            )
        if order.status != STATE_ACCEPTED:
            self._fail(
                student.student_id,
                "SET_EXPECTED_BILL_TIME",
                f"Expected bill time can only be set in ACCEPTED state (currently {order.status}).",
                order_id=order.order_id,
            )
        bill_min = parse_hhmm(expected_bill_time)
        if bill_min < self.now:
            self._fail(
                student.student_id,
                "SET_EXPECTED_BILL_TIME",
                f"Expected bill time ({format_hhmm(bill_min)}) cannot be in the past (now {format_hhmm(self.now)}).",
                order_id=order.order_id,
            )

        order.expected_bill_time = bill_min
        self._log_event(
            actor=student.student_id,
            action="SET_EXPECTED_BILL_TIME",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=STATE_ACCEPTED,
            to_state=STATE_ACCEPTED,
            message=(
                f"{student.student_id} expects to bill {order.order_id} around {format_hhmm(bill_min)} "
                f"(buffer satisfied; R can still cancel until billed)."
            ),
        )
        return order

    def mark_billed(
        self,
        student_id: str,
        order_id: str,
        expected_delivery_time: str,
        bill_ref: str = "",
    ) -> Order:
        """Option 2: S marks order billed at counter and enters expected delivery time.

        After this transition, NEITHER R nor S can cancel/withdraw!
        """
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        order = self._require_order(order_id)

        if order.carrier_id != student.student_id:
            self._fail(
                student.student_id,
                "MARK_BILLED",
                f"Only assigned source {order.carrier_id} can mark {order.order_id} billed.",
                order_id=order.order_id,
            )
        if order.status != STATE_ACCEPTED:
            self._fail(
                student.student_id,
                "MARK_BILLED",
                f"Cannot mark billed from state {order.status}.",
                order_id=order.order_id,
            )
        eta_min = parse_hhmm(expected_delivery_time)
        if eta_min < self.now:
            self._fail(
                student.student_id,
                "MARK_BILLED",
                f"Expected delivery time ({format_hhmm(eta_min)}) cannot be in the past (now {format_hhmm(self.now)}).",
                order_id=order.order_id,
            )

        order.status = STATE_BILLED
        order.billed_at = self.now
        order.expected_delivery_time = eta_min
        order.bill_ref = (bill_ref or "").strip() or f"BILL-{order.order_id}"
        self._log_event(
            actor=student.student_id,
            action="MARK_BILLED",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=STATE_ACCEPTED,
            to_state=STATE_BILLED,
            message=(
                f"{student.student_id} billed {order.order_id} (ref: {order.bill_ref}), "
                f"expected delivery {format_hhmm(eta_min)}. Cancellation is now LOCKED for both R and S."
            ),
        )
        thermal = evaluate_thermal_freshness(order.billed_at, order.expected_delivery_time)
        if thermal["warmth_warning"]:
            self._log_event(
                actor="SYSTEM",
                action="THERMAL_WARNING",
                ok=True,
                order_id=order.order_id,
                source_id=order.source_id,
                batch_id=order.batch_id,
                message=thermal["warmth_message"],
            )
        return order

    def withdraw_by_source(self, student_id: str, order_id: str, reason: str = "") -> Order:
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        order = self._require_order(order_id)

        if order.carrier_id != student.student_id:
            self._fail(
                student.student_id,
                "S_WITHDRAW",
                f"Only assigned source {order.carrier_id} can withdraw from {order.order_id}.",
                order_id=order.order_id,
            )
        if order.status in {
            STATE_BILLED,
            STATE_DELIVERING,
            STATE_CANCEL_REQUESTED,
            STATE_DELIVERED,
            STATE_MANUAL_REVIEW,
        }:
            self._fail(
                student.student_id,
                "S_WITHDRAW",
                f"Blocked: {order.order_id} is already {order.status}. Nobody can withdraw/cancel unilaterally after billing; use mutual cancel request instead.",
                order_id=order.order_id,
                source_id=order.source_id,
                batch_id=order.batch_id,
            )
        if order.status != STATE_ACCEPTED:
            self._fail(
                student.student_id,
                "S_WITHDRAW",
                f"Cannot withdraw from state {order.status}.",
                order_id=order.order_id,
            )

        old_source_id = order.source_id
        old_batch_id = order.batch_id
        self._detach_order_from_source(order, old_source_id)
        if old_source_id:
            order.excluded_source_ids.add(old_source_id)

        student._faults_as_s += 1
        order.status = STATE_OPEN
        order.source_id = None
        order.carrier_id = None
        order.batch_id = None
        order.accepted_at = None
        order.buffer_deadline = None
        order.expected_bill_time = None
        order.otp = None

        self._log_event(
            actor=student.student_id,
            action="S_WITHDRAW",
            ok=True,
            order_id=order.order_id,
            source_id=old_source_id,
            batch_id=old_batch_id,
            from_state=STATE_ACCEPTED,
            to_state=STATE_OPEN,
            message=(
                f"{student.student_id} withdrew from {order.order_id} before billing"
                + (f" ({reason.strip()})" if (reason or "").strip() else "")
                + f". Order reopened; {old_source_id} excluded; honor score impacted."
            ),
        )
        return order

    def mark_delivering(self, student_id: str, order_id: str) -> Order:
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        order = self._require_order(order_id)

        if order.carrier_id != student.student_id:
            self._fail(
                student.student_id,
                "MARK_DELIVERING",
                f"Only assigned source {order.carrier_id} can mark {order.order_id} collected/delivering.",
                order_id=order.order_id,
            )
        if order.status != STATE_BILLED:
            self._fail(
                student.student_id,
                "MARK_DELIVERING",
                f"Order must be BILLED before starting delivery (currently {order.status}).",
                order_id=order.order_id,
            )

        order.status = STATE_DELIVERING
        order.delivering_at = self.now
        self._log_event(
            actor=student.student_id,
            action="MARK_DELIVERING",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=STATE_BILLED,
            to_state=STATE_DELIVERING,
            message=f"{student.student_id} collected {order.order_id} and is heading to '{order.location}'.",
        )
        return order

    def verify_otp_and_complete(self, student_id: str, order_id: str, otp: str) -> Order:
        self._process_expiries_up_to(self.now)
        student = self._require_student(student_id)
        order = self._require_order(order_id)

        if order.carrier_id != student.student_id:
            self._fail(
                student.student_id,
                "VERIFY_OTP",
                f"Only assigned source {order.carrier_id} can enter OTP for {order.order_id}.",
                order_id=order.order_id,
            )
        if order.status not in {STATE_BILLED, STATE_DELIVERING}:
            self._fail(
                student.student_id,
                "VERIFY_OTP",
                f"Order must be BILLED or DELIVERING before OTP completion (currently {order.status}).",
                order_id=order.order_id,
            )
        entered = (otp or "").strip()
        if entered != order.otp:
            self._fail(
                student.student_id,
                "VERIFY_OTP",
                f"Invalid OTP '{entered}' for {order.order_id}. Ask {order.receiver_id} for the 4-digit OTP.",
                order_id=order.order_id,
                source_id=order.source_id,
                batch_id=order.batch_id,
            )

        old_state = order.status
        order.status = STATE_DELIVERED
        order.delivered_at = self.now
        old_source_id = order.source_id
        self._detach_order_from_source(order, old_source_id)
        if old_source_id and old_source_id in self.sources:
            src_obj = self.sources[old_source_id]
            if not src_obj.active_order_ids:
                src_obj.active = False
                src_obj.updated_at = self.now

        self.students[order.carrier_id]._completed_as_s += 1
        self.students[order.receiver_id]._completed_as_r += 1
        self._award_completion_rewards(order)

        self._log_event(
            actor=student.student_id,
            action="VERIFY_OTP_COMPLETE",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=old_state,
            to_state=STATE_DELIVERED,
            message=(
                f"OTP verified! {order.order_id} delivered by {order.carrier_id} to {order.receiver_id}. "
                f"+{POINTS_PER_HANDOFF} non-cash pts credited; honor scores updated & mutual rating unlocked."
            ),
        )
        return order

    # ------------------------------------------------------------------
    # Two-Stage Mutual Cancel (Post-Billing: BILLED / DELIVERING)
    # ------------------------------------------------------------------
    def request_mutual_cancel(self, actor_id: str, order_id: str, reason: str = "") -> Order:
        """Stage 1: Either R or S requests mutual cancel/compromise after billing."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(actor_id)
        order = self._require_order(order_id)

        if student.student_id not in {order.receiver_id, order.carrier_id}:
            self._fail(
                student.student_id,
                "CANCEL_REQUEST",
                f"Only receiver {order.receiver_id} or carrier {order.carrier_id} can request mutual cancel on {order.order_id}.",
                order_id=order.order_id,
            )
        if order.status not in {STATE_BILLED, STATE_DELIVERING}:
            self._fail(
                student.student_id,
                "CANCEL_REQUEST",
                f"Mutual cancel is only for BILLED or DELIVERING orders (currently {order.status}).",
                order_id=order.order_id,
            )

        old_state = order.status
        clean_reason = (reason or "").strip() or "Mutual cancellation requested"
        order.status = STATE_CANCEL_REQUESTED
        order.cancel_requested_by = student.student_id
        order.cancel_requested_at = self.now
        order.cancel_pre_state = old_state
        order.cancel_reason = clean_reason
        order.cancel_responded_by = None
        order.cancel_response_note = ""

        self._log_event(
            actor=student.student_id,
            action="CANCEL_REQUESTED",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=old_state,
            to_state=STATE_CANCEL_REQUESTED,
            message=(
                f"{student.student_id} requested mutual cancellation on {order.order_id} "
                f"({clean_reason}). Waiting for the other party to approve or reject."
            ),
        )
        return order

    def respond_to_cancel_request(
        self,
        actor_id: str,
        order_id: str,
        approve: bool,
        note: str = "",
    ) -> Order:
        """Stage 2: Other party approves (-> CANCELLED_MUTUAL) or rejects (-> MANUAL_REVIEW)."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(actor_id)
        order = self._require_order(order_id)

        if order.status != STATE_CANCEL_REQUESTED:
            self._fail(
                student.student_id,
                "CANCEL_RESPOND",
                f"{order.order_id} has no pending mutual cancel request (status is {order.status}).",
                order_id=order.order_id,
            )
        if student.student_id not in {order.receiver_id, order.carrier_id}:
            self._fail(
                student.student_id,
                "CANCEL_RESPOND",
                f"Only receiver {order.receiver_id} or carrier {order.carrier_id} can respond to cancel request on {order.order_id}.",
                order_id=order.order_id,
            )
        if student.student_id == order.cancel_requested_by:
            self._fail(
                student.student_id,
                "CANCEL_RESPOND",
                f"Blocked: {student.student_id} initiated the cancel request. The other party must respond!",
                order_id=order.order_id,
            )

        clean_note = (note or "").strip()
        order.cancel_responded_by = student.student_id
        order.cancel_response_note = clean_note

        if approve:
            order.status = STATE_CANCELLED_MUTUAL
            order.cancelled_at = self.now
            order.cancelled_by = f"MUTUAL:{order.cancel_requested_by}+{student.student_id}"
            self._detach_order_from_source(order, order.source_id)
            self._log_event(
                actor=student.student_id,
                action="CANCELLED_MUTUAL",
                ok=True,
                order_id=order.order_id,
                source_id=order.source_id,
                batch_id=order.batch_id,
                from_state=STATE_CANCEL_REQUESTED,
                to_state=STATE_CANCELLED_MUTUAL,
                message=(
                    f"{student.student_id} approved mutual cancel on {order.order_id}"
                    + (f" ({clean_note})" if clean_note else "")
                    + ". Order closed as CANCELLED_MUTUAL with zero honor penalty."
                ),
            )
        else:
            order.status = STATE_MANUAL_REVIEW
            order.review_reason = (
                clean_note
                or f"Mutual cancel request from {order.cancel_requested_by} rejected by {student.student_id}"
            )
            self._log_event(
                actor=student.student_id,
                action="CANCEL_REJECTED",
                ok=True,
                order_id=order.order_id,
                source_id=order.source_id,
                batch_id=order.batch_id,
                from_state=STATE_CANCEL_REQUESTED,
                to_state=STATE_MANUAL_REVIEW,
                message=(
                    f"{student.student_id} rejected mutual cancel on {order.order_id} "
                    f"({order.review_reason}). Escalated to MANUAL_REVIEW."
                ),
            )
        return order

    def revert_cancel_request(self, actor_id: str, order_id: str, note: str = "") -> Order:
        """Revert a pending post-billing CANCEL_REQUESTED back to its prior active state."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(actor_id)
        order = self._require_order(order_id)

        if order.status != STATE_CANCEL_REQUESTED:
            self._fail(
                student.student_id,
                "CANCEL_REVERT",
                f"{order.order_id} has no pending cancellation request to revert (status is {order.status}).",
                order_id=order.order_id,
            )
        if student.student_id not in {order.receiver_id, order.carrier_id}:
            self._fail(
                student.student_id,
                "CANCEL_REVERT",
                f"Only receiver {order.receiver_id} or carrier {order.carrier_id} can revert cancellation on {order.order_id}.",
                order_id=order.order_id,
            )

        restored_state = (
            order.cancel_pre_state
            if order.cancel_pre_state in {STATE_BILLED, STATE_DELIVERING}
            else STATE_BILLED
        )
        clean_note = (note or "").strip()
        order.status = restored_state
        order.cancel_requested_by = None
        order.cancel_requested_at = None
        order.cancel_pre_state = None
        order.cancel_reason = ""
        order.cancel_responded_by = None
        order.cancel_response_note = ""

        self._log_event(
            actor=student.student_id,
            action="CANCEL_REVERTED",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=STATE_CANCEL_REQUESTED,
            to_state=restored_state,
            message=(
                f"{student.student_id} reverted the cancellation request on {order.order_id}"
                + (f" ({clean_note})" if clean_note else "")
                + f". Order restored to {restored_state}; OTP & handoff remain active."
            ),
        )
        return order

    def ping_santa_alive(self, receiver_id: str, order_id: str) -> Order:
        """Wisher triggers 'Are You Alive?' check on a BILLED/DELIVERING order once t >= 2x ETA."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(receiver_id)
        order = self._require_order(order_id)
        if student.student_id != order.receiver_id:
            self._fail(
                student.student_id,
                "ALIVE_PING",
                f"Only receiver {order.receiver_id} can send an alive check for {order.order_id}.",
                order_id=order.order_id,
            )
        if order.status not in {STATE_BILLED, STATE_DELIVERING, STATE_CANCEL_REQUESTED} or order.billed_at is None:
            self._fail(
                student.student_id,
                "ALIVE_PING",
                f"Alive check is only available for billed/delivering orders (status is {order.status}).",
                order_id=order.order_id,
            )
        unlock_at = order.alive_unlock_at()
        if unlock_at is not None and self.now < unlock_at:
            remaining = unlock_at - self.now
            self._fail(
                student.student_id,
                "ALIVE_PING",
                f"Alive check unlocks at 2x ETA ({format_hhmm(unlock_at)} — {remaining} min remaining).",
                order_id=order.order_id,
            )
        if order.alive_ping_at is not None:
            self._fail(
                student.student_id,
                "ALIVE_PING",
                f"Alive check already sent at {format_hhmm(order.alive_ping_at)}. Waiting for Santa until {format_hhmm(order.alive_hard_deadline())}.",
                order_id=order.order_id,
            )
        order.alive_ping_at = self.now
        order.alive_ping_by = student.student_id
        self._log_event(
            actor=student.student_id,
            action="ALIVE_PING_SENT",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=order.status,
            to_state=order.status,
            message=(
                f"{student.student_id} pinged Santa {order.carrier_id} (Are You Alive?) on {order.order_id}. "
                f"Respond before {format_hhmm(order.alive_hard_deadline())} to avoid heavy honor penalty."
            ),
        )
        return order

    def ack_santa_alive(self, carrier_id: str, order_id: str) -> Order:
        """Santa confirms they are still delivering, unlocking the grace window up to 3x ETA."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(carrier_id)
        order = self._require_order(order_id)
        if student.student_id != order.carrier_id:
            self._fail(
                student.student_id,
                "ALIVE_ACK",
                f"Only carrier {order.carrier_id} can confirm alive status for {order.order_id}.",
                order_id=order.order_id,
            )
        if order.status not in {STATE_BILLED, STATE_DELIVERING, STATE_CANCEL_REQUESTED} or order.billed_at is None:
            self._fail(
                student.student_id,
                "ALIVE_ACK",
                f"Order {order.order_id} is not active post-billing (status is {order.status}).",
                order_id=order.order_id,
            )
        if order.alive_ping_at is None:
            self._fail(
                student.student_id,
                "ALIVE_ACK",
                f"No pending alive check on {order.order_id}.",
                order_id=order.order_id,
            )
        if order.alive_ack_at is not None:
            return order
        order.alive_ack_at = self.now
        self._log_event(
            actor=student.student_id,
            action="ALIVE_ACK_RECEIVED",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=order.status,
            to_state=order.status,
            message=(
                f"Santa {student.student_id} confirmed alive on {order.order_id}. "
                f"Grace window active until 3x ETA ({format_hhmm(order.alive_hard_deadline())})."
            ),
        )
        return order

    def submit_cancel_penalty_rating(
        self,
        rater_id: str,
        order_id: str,
        penalty_points: int,
        note: str = "",
    ) -> Order:
        """After cancellation, opposite party chooses 0..10 point deduction based on reason validity."""
        self._process_expiries_up_to(self.now)
        rater = self._require_student(rater_id)
        order = self._require_order(order_id)

        if order.status not in {STATE_CANCELLED, STATE_CANCELLED_MUTUAL}:
            self._fail(
                rater.student_id,
                "CANCEL_PENALTY_RATE",
                f"Cancellation penalty rating is only for cancelled orders (currently {order.status}).",
                order_id=order.order_id,
            )
        if not order.carrier_id:
            self._fail(
                rater.student_id,
                "CANCEL_PENALTY_RATE",
                f"No opposite party to rate on {order.order_id} (no carrier was assigned).",
                order_id=order.order_id,
            )
        if isinstance(penalty_points, bool) or not isinstance(penalty_points, int) or not (0 <= penalty_points <= 10):
            self._fail(
                rater.student_id,
                "CANCEL_PENALTY_RATE",
                "Penalty points must be an integer between 0 and 10.",
                order_id=order.order_id,
            )

        clean_note = (note or "").strip()
        if rater.student_id == order.receiver_id:
            if order.r_cancel_penalty_on_s is not None:
                self._fail(
                    rater.student_id,
                    "CANCEL_PENALTY_RATE",
                    "You already submitted a cancellation rating for this order.",
                    order_id=order.order_id,
                )
            order.r_cancel_penalty_on_s = penalty_points
            order.r_cancel_penalty_note = clean_note
            target_id = order.carrier_id
        elif rater.student_id == order.carrier_id:
            if order.s_cancel_penalty_on_r is not None:
                self._fail(
                    rater.student_id,
                    "CANCEL_PENALTY_RATE",
                    "You already submitted a cancellation rating for this order.",
                    order_id=order.order_id,
                )
            order.s_cancel_penalty_on_r = penalty_points
            order.s_cancel_penalty_note = clean_note
            target_id = order.receiver_id
        else:
            self._fail(
                rater.student_id,
                "CANCEL_PENALTY_RATE",
                "Only the order's receiver or carrier can rate this cancellation.",
                order_id=order.order_id,
            )

        if penalty_points > 0:
            self.credit_reward_idempotent(
                event_id=f"PENALTY:{order.order_id}:CANCEL:{rater.student_id}",
                student_id=target_id,
                points=-penalty_points,
                reason=(
                    f"Cancellation penalty rated by {rater.student_id} on {order.order_id}"
                    + (f": {clean_note}" if clean_note else "")
                ),
                order_id=order.order_id,
                batch_id=order.batch_id,
            )

        self._log_event(
            actor=rater.student_id,
            action="CANCEL_PENALTY_RATE",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            message=(
                f"{rater.student_id} rated {target_id} -{penalty_points} pts for cancellation on {order.order_id}"
                + (f" ({clean_note})" if clean_note else "")
                + "."
            ),
        )
        return order

    # ------------------------------------------------------------------
    # M2 Canteen Delay Flag & Coordinator Manual Review
    # ------------------------------------------------------------------
    def flag_kitchen_delay(
        self,
        actor: str,
        order_id: str,
        new_ready_time: str,
        note: str = "",
    ) -> Order:
        self._process_expiries_up_to(self.now)
        order = self._require_order(order_id)
        if order.status in TERMINAL_ORDER_STATES:
            self._fail(actor, "KITCHEN_DELAY", f"Cannot flag delay on {order.status} order {order.order_id}.", order_id=order.order_id)
        delayed_min = parse_hhmm(new_ready_time)
        order.kitchen_delayed_until = delayed_min
        order.kitchen_delay_note = (note or "").strip() or "Kitchen delay reported"
        self._log_event(
            actor=actor or "CANTEEN",
            action="KITCHEN_DELAY",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            message=(
                f"Kitchen delay flagged on {order.order_id} until {format_hhmm(delayed_min)} "
                f"({order.kitchen_delay_note}). Sibling batch orders protected."
            ),
        )
        return order

    def report_manual_review(self, actor_id: str, order_id: str, reason: str) -> Order:
        self._process_expiries_up_to(self.now)
        order = self._require_order(order_id)
        if order.status not in {STATE_BILLED, STATE_DELIVERING}:
            self._fail(
                actor_id,
                "REPORT_ISSUE",
                f"Manual review is only for BILLED/DELIVERING orders (currently {order.status}).",
                order_id=order.order_id,
            )
        old_state = order.status
        order.status = STATE_MANUAL_REVIEW
        order.review_reason = (reason or "").strip() or "Issue reported after billing"
        self._log_event(
            actor=actor_id,
            action="MANUAL_REVIEW",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=old_state,
            to_state=STATE_MANUAL_REVIEW,
            message=f"{order.order_id} escalated to MANUAL_REVIEW (no auto-reassignment): {order.review_reason}.",
        )
        return order

    def resolve_manual_review(self, order_id: str, outcome: str, resolution_note: str = "") -> Order:
        order = self._require_order(order_id)
        if order.status != STATE_MANUAL_REVIEW:
            self._fail("COORDINATOR", "RESOLVE_REVIEW", f"{order.order_id} is not in MANUAL_REVIEW.", order_id=order.order_id)
        clean_outcome = (outcome or "").strip().upper()
        if clean_outcome not in {STATE_DELIVERED, STATE_CANCELLED}:
            self._fail("COORDINATOR", "RESOLVE_REVIEW", "Outcome must be DELIVERED or CANCELLED.", order_id=order.order_id)

        order.status = clean_outcome
        order.review_resolution = (resolution_note or "").strip() or f"Resolved as {clean_outcome}"
        self._detach_order_from_source(order, order.source_id)
        if clean_outcome == STATE_DELIVERED:
            order.delivered_at = self.now
            if order.carrier_id:
                self.students[order.carrier_id]._completed_as_s += 1
            self.students[order.receiver_id]._completed_as_r += 1
            self._award_completion_rewards(order)
        else:
            order.cancelled_at = self.now
            order.cancelled_by = "COORDINATOR"
            order.cancel_reason = order.review_resolution

        self._log_event(
            actor="COORDINATOR",
            action="RESOLVE_REVIEW",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            from_state=STATE_MANUAL_REVIEW,
            to_state=clean_outcome,
            message=f"Coordinator resolved {order.order_id} → {clean_outcome} ({order.review_resolution}).",
        )
        return order

    # ------------------------------------------------------------------
    # Mutual Rating (Unlocked ONLY after OTP-verified delivery)
    # ------------------------------------------------------------------
    def submit_rating(self, rater_id: str, order_id: str, stars: int) -> Order:
        self._process_expiries_up_to(self.now)
        rater = self._require_student(rater_id)
        order = self._require_order(order_id)

        if order.status != STATE_DELIVERED:
            self._fail(
                rater.student_id,
                "SUBMIT_RATING",
                f"Ratings are unlocked only after OTP-verified delivery (currently {order.status}).",
                order_id=order.order_id,
            )
        if not isinstance(stars, int) or not (1 <= stars <= 5):
            self._fail(rater.student_id, "SUBMIT_RATING", "Rating must be an integer from 1 to 5.", order_id=order.order_id)

        if rater.student_id == order.receiver_id:
            if order.r_rated_s is not None:
                self._fail(rater.student_id, "SUBMIT_RATING", "You already rated the source for this order.", order_id=order.order_id)
            assert order.carrier_id is not None
            order.r_rated_s = stars
            self.students[order.carrier_id]._ratings_received.append(stars)
            target_id = order.carrier_id
        elif rater.student_id == order.carrier_id:
            if order.s_rated_r is not None:
                self._fail(rater.student_id, "SUBMIT_RATING", "You already rated the receiver for this order.", order_id=order.order_id)
            order.s_rated_r = stars
            self.students[order.receiver_id]._ratings_received.append(stars)
            target_id = order.receiver_id
        else:
            self._fail(
                rater.student_id,
                "SUBMIT_RATING",
                "Only the order's receiver or carrier can rate this delivery.",
                order_id=order.order_id,
            )

        self._log_event(
            actor=rater.student_id,
            action="SUBMIT_RATING",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            message=f"{rater.student_id} rated {target_id} {stars}★ on {order.order_id}.",
        )
        return order

    # ------------------------------------------------------------------
    # In-App Order Chat (Unlocked ONLY after accept) & Demand Pulse
    # ------------------------------------------------------------------
    def send_chat_message(self, sender_id: str, order_id: str, text: str) -> dict[str, Any]:
        """Append a message to an accepted/active order's chat thread."""
        self._process_expiries_up_to(self.now)
        student = self._require_student(sender_id)
        order = self._require_order(order_id)

        if order.status not in ACTIVE_ORDER_STATES:
            self._fail(
                student.student_id,
                "CHAT_MESSAGE",
                f"Chat is unlocked only while order is active after acceptance (currently {order.status}).",
                order_id=order.order_id,
            )
        if student.student_id not in {order.receiver_id, order.carrier_id}:
            self._fail(
                student.student_id,
                "CHAT_MESSAGE",
                f"Only receiver {order.receiver_id} or carrier {order.carrier_id} can chat on {order.order_id}.",
                order_id=order.order_id,
            )
        clean_text = (text or "").strip()
        if not clean_text:
            self._fail(student.student_id, "CHAT_MESSAGE", "Chat message cannot be empty.", order_id=order.order_id)
        if len(clean_text) > MAX_CHAT_LENGTH:
            self._fail(
                student.student_id,
                "CHAT_MESSAGE",
                f"Chat message exceeds {MAX_CHAT_LENGTH} characters.",
                order_id=order.order_id,
            )

        msg = {
            "msg_id": f"M{len(order.messages) + 1}",
            "sender_id": student.student_id,
            "role": "R" if student.student_id == order.receiver_id else "S",
            "text": clean_text,
            "time": self.now,
            "time_hhmm": format_hhmm(self.now),
        }
        order.messages.append(msg)
        self._log_event(
            actor=student.student_id,
            action="CHAT_MESSAGE",
            ok=True,
            order_id=order.order_id,
            source_id=order.source_id,
            batch_id=order.batch_id,
            message=f"{student.student_id} sent a message on {order.order_id}.",
        )
        return {
            "order_id": order.order_id,
            "message": msg,
            "messages": list(order.messages),
        }

    def get_demand_pulse(self) -> list[dict[str, Any]]:
        """Anonymous summary of drop spots with 2+ OPEN orders and 0 matching active sources."""
        groups: dict[tuple[str, str], dict[str, Any]] = {}
        for order in self.orders.values():
            if order.status != STATE_OPEN:
                continue
            key = (normalize_text(order.canteen), normalize_text(order.location))
            entry = groups.setdefault(
                key,
                {"canteen": order.canteen, "location": order.location, "open_count": 0},
            )
            entry["open_count"] += 1

        pulse: list[dict[str, Any]] = []
        for (canteen_key, loc_key), entry in groups.items():
            if entry["open_count"] < 2:
                continue
            has_matching_source = any(
                src.active
                and _canteens_compatible(src.canteen, entry["canteen"])
                and locations_match(src.destination, entry["location"])
                for src in self.sources.values()
            )
            if has_matching_source:
                continue
            count = entry["open_count"]
            potential_points = count * POINTS_PER_HANDOFF + (count // 3) * POINTS_BATCH_3_BONUS
            pulse.append(
                {
                    "canteen": entry["canteen"],
                    "location": entry["location"],
                    "open_count": count,
                    "potential_points": potential_points,
                }
            )
        pulse.sort(key=lambda item: (-item["open_count"], item["canteen"], item["location"]))
        return pulse

    # ------------------------------------------------------------------
    # Role-Scoped Projections (Enforce Privacy for Source & Receiver!)
    # ------------------------------------------------------------------
    def _serialize_order_for_role(self, order: Order, viewer_id: str) -> dict[str, Any]:
        is_r = order.receiver_id == viewer_id
        is_s = order.carrier_id == viewer_id
        billed_or_later = order.status in IDENTITY_REVEALED_STATES
        s_contact = self.students[order.carrier_id].contact_number if order.carrier_id else None
        return {
            **order.to_dict(
                include_r_contact=is_r or (is_s and billed_or_later),
                include_s_contact=is_s or (is_r and billed_or_later),
                s_contact=s_contact,
                include_otp=is_r and order.status in ACTIVE_ORDER_STATES,
                include_messages=is_r or is_s,
            ),
            "identity_masked": not billed_or_later,
            "receiver_profile": self.students[order.receiver_id].public_profile(),
            "receiver_display_name": self.students[order.receiver_id].display_name or order.receiver_id,
            "carrier_profile": (
                self.students[order.carrier_id].public_profile() if order.carrier_id else None
            ),
            "carrier_display_name": (
                (self.students[order.carrier_id].display_name or order.carrier_id) if order.carrier_id else None
            ),
        }

    def get_source_view(self, student_id: str) -> dict[str, Any]:
        student = self._require_student(student_id)
        active_src = self._find_student_active_source(student.student_id)
        open_orders = self.rank_open_orders_for_source(active_src.source_id) if active_src else []
        if active_src is None:
            open_orders = [
                {
                    **o.to_dict(include_r_contact=False, include_s_contact=False, include_otp=False),
                    "total_waited_minutes": o.accumulated_wait_minutes + max(0, self.now - o.created_at),
                    "identity_masked": True,
                    "receiver_profile": self.students[o.receiver_id].public_profile(),
                    "receiver_display_name": self.students[o.receiver_id].display_name or o.receiver_id,
                    "time_tier": 1,
                    "time_label": "Turn ON active to rank & accept",
                    "loc_tier": 2,
                    "loc_label": o.location,
                    "can_batch_combine": False,
                    "batch_compatible": True,
                }
                for o in sorted(
                    (ord_item for ord_item in self.orders.values() if ord_item.status == STATE_OPEN and ord_item.receiver_id != student.student_id),
                    key=lambda x: (-(x.accumulated_wait_minutes + max(0, self.now - x.created_at)), -x.retry_count, x.created_at),
                )
            ]
        offered_orders = [
            {
                **o.to_dict(include_r_contact=False, include_s_contact=False, include_otp=False),
                "identity_masked": True,
                "receiver_profile": self.students[o.receiver_id].public_profile(),
            }
            for o in reversed(list(self.orders.values()))
            if o.status == STATE_OFFERED and o.offered_to_carrier_id == student.student_id
        ]
        my_carrier_orders = [
            self._serialize_order_for_role(o, student.student_id)
            for o in reversed(list(self.orders.values()))
            if o.carrier_id == student.student_id
        ]
        open_ids = {o.get("order_id") for o in open_orders}
        other_open_orders = [
            {
                **o.to_dict(include_r_contact=False, include_s_contact=False, include_otp=False),
                "total_waited_minutes": o.accumulated_wait_minutes + max(0, self.now - o.created_at),
                "identity_masked": True,
                "receiver_profile": self.students[o.receiver_id].public_profile(),
                "receiver_display_name": self.students[o.receiver_id].display_name or o.receiver_id,
                "other_spot": True,
            }
            for o in sorted(
                (ord_item for ord_item in self.orders.values() if ord_item.status == STATE_OPEN and ord_item.receiver_id != student.student_id and ord_item.order_id not in open_ids),
                key=lambda x: (-(x.accumulated_wait_minutes + max(0, self.now - x.created_at)), -x.retry_count, x.created_at),
            )
        ]
        return {
            "now": self.now,
            "now_hhmm": format_hhmm(self.now),
            "buffer_minutes": BUFFER_MINUTES,
            "default_canteen": DEFAULT_CANTEEN,
            "students": [s.public_profile() for s in self.students.values()],
            "me": {
                **student.public_profile(),
                "display_name": student.display_name or student.student_id,
                "default_address": student.default_address,
                "is_guest": student.is_guest,
                "honor_tier": student.honor_tier(),
                "privileges": student.privileges(),
                "contact_number": student.contact_number,
                "points_balance": self.get_points_balance(student.student_id),
            },
            "active_source": active_src.to_dict(include_contact=True) if active_src else None,
            "offered_orders": offered_orders,
            "demand_pulse": self.get_demand_pulse(),
            "open_orders": [
                {
                    **o,
                    "receiver_display_name": (
                        self.students[o["receiver_id"]].display_name or o["receiver_id"]
                        if o.get("receiver_id") in self.students else o.get("receiver_id", "")
                    ),
                }
                for o in open_orders
            ],
            "other_open_orders": other_open_orders,
            "my_carrier_orders": my_carrier_orders,
        }

    def get_receiver_view(self, student_id: str) -> dict[str, Any]:
        student = self._require_student(student_id)
        my_orders = []
        for o in reversed(list(self.orders.values())):
            if o.receiver_id != student.student_id:
                continue
            item = self._serialize_order_for_role(o, student.student_id)
            item["ranked_sources"] = self.rank_sources_for_order(o.order_id) if o.status == STATE_OPEN else []
            my_orders.append(item)

        active_sources = [
            {
                **src.to_dict(include_contact=False),
                **self.students[src.student_id].public_profile(),
                "display_name": self.students[src.student_id].display_name or src.student_id,
            }
            for src in self.sources.values()
            if src.active and src.student_id != student.student_id
        ]
        return {
            "now": self.now,
            "now_hhmm": format_hhmm(self.now),
            "buffer_minutes": BUFFER_MINUTES,
            "default_canteen": DEFAULT_CANTEEN,
            "students": [s.public_profile() for s in self.students.values()],
            "me": {
                **student.public_profile(),
                "display_name": student.display_name or student.student_id,
                "default_address": student.default_address,
                "is_guest": student.is_guest,
                "honor_tier": student.honor_tier(),
                "privileges": student.privileges(),
                "contact_number": student.contact_number,
                "points_balance": self.get_points_balance(student.student_id),
            },
            "my_orders": my_orders,
            "active_sources": active_sources,
        }

    def get_monitor_view(self) -> dict[str, Any]:
        orders_out = []
        for o in reversed(list(self.orders.values())):
            s_contact = self.students[o.carrier_id].contact_number if o.carrier_id else None
            orders_out.append(
                {
                    **o.to_dict(
                        include_r_contact=True,
                        include_s_contact=True,
                        s_contact=s_contact,
                        include_otp=True,
                        include_messages=True,
                    ),
                    "receiver_profile": self.students[o.receiver_id].public_profile(),
                    "carrier_profile": (
                        self.students[o.carrier_id].public_profile() if o.carrier_id else None
                    ),
                }
            )
        sources_out = [
            {
                **src.to_dict(include_contact=True),
                **self.students[src.student_id].public_profile(),
            }
            for src in reversed(list(self.sources.values()))
        ]
        students_out = [
            {
                **s.public_profile(),
                "honor_tier": s.honor_tier(),
                "privileges": s.privileges(),
                "points_balance": self.get_points_balance(s.student_id),
            }
            for s in self.students.values()
        ]
        return {
            "now": self.now,
            "now_hhmm": format_hhmm(self.now),
            "buffer_minutes": BUFFER_MINUTES,
            "default_canteen": DEFAULT_CANTEEN,
            "students": students_out,
            "sources": sources_out,
            "batches": [b.to_dict() for b in reversed(list(self.batches.values()))],
            "orders": orders_out,
            "demand_pulse": self.get_demand_pulse(),
            "rewards_ledger": list(reversed(self.rewards_ledger)),
            "events": list(reversed(self.events)),
            "audit_head_hash": self.events[-1]["event_hash"] if self.events else GENESIS_HASH,
        }
