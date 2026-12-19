"""FoodRelay Standalone Multi-Hop (2-Leg) Relay Proof of Concept.

Zero edits to `relay.py` and zero external/AWS dependencies.
Models a campus relay where long-distance deliveries split across two carriers
meeting at a public campus hub:

    Leg 1: S1 (Canteen -> Hub)      -- verified by Hop-1 OTP (+6 non-cash pts)
    Leg 2: S2 (Hub -> Far Hostel)   -- verified by Hop-2 OTP (+6 non-cash pts)
    Bonus: Relay coordination bonus (+3 non-cash pts, total 15 pts)
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

# Reward split constants (non-cash points)
LEG1_REWARD_POINTS = 6
LEG2_REWARD_POINTS = 6
RELAY_BONUS_POINTS = 3

# States
STATE_OPEN = "OPEN"
STATE_LEG1_ASSIGNED = "LEG1_ASSIGNED"
STATE_AT_HUB = "AT_HUB"
STATE_LEG2_ASSIGNED = "LEG2_ASSIGNED"
STATE_DELIVERED = "DELIVERED"


class MultiHopError(ValueError):
    """Domain validation or state-transition error for the 2-leg relay POC."""


def calculate_split_rewards(
    leg1_points: int = LEG1_REWARD_POINTS,
    leg2_points: int = LEG2_REWARD_POINTS,
    relay_bonus: int = RELAY_BONUS_POINTS,
) -> dict[str, int]:
    """Return the split reward breakdown for a completed 2-leg relay."""
    return {
        "leg1_points": leg1_points,
        "leg2_points": leg2_points,
        "relay_bonus": relay_bonus,
        "total_points": leg1_points + leg2_points + relay_bonus,
    }


@dataclass
class RelayLeg:
    leg_number: int
    carrier_id: str
    origin: str
    destination: str
    otp: str
    completed: bool = False


@dataclass
class MultiHopOrder:
    order_id: str
    receiver_id: str
    food: str
    canteen: str
    hub: str
    destination: str
    status: str = STATE_OPEN
    leg1: RelayLeg | None = None
    leg2: RelayLeg | None = None
    rewards_credited: list[dict[str, Any]] = field(default_factory=list)

    def reward_summary(self) -> dict[str, int]:
        return calculate_split_rewards()

    def to_dict(self, viewer_id: str | None = None) -> dict[str, Any]:
        """Serialize order while scoping OTP visibility to authorized roles."""
        show_hop1 = viewer_id is None or (self.leg2 and viewer_id == self.leg2.carrier_id) or viewer_id == self.hub
        show_hop2 = viewer_id is None or viewer_id == self.receiver_id
        return {
            "order_id": self.order_id,
            "receiver_id": self.receiver_id,
            "food": self.food,
            "canteen": self.canteen,
            "hub": self.hub,
            "destination": self.destination,
            "status": self.status,
            "leg1": (
                {
                    "carrier_id": self.leg1.carrier_id,
                    "origin": self.leg1.origin,
                    "destination": self.leg1.destination,
                    "completed": self.leg1.completed,
                    "otp": self.leg1.otp if show_hop1 else None,
                }
                if self.leg1
                else None
            ),
            "leg2": (
                {
                    "carrier_id": self.leg2.carrier_id,
                    "origin": self.leg2.origin,
                    "destination": self.leg2.destination,
                    "completed": self.leg2.completed,
                    "otp": self.leg2.otp if show_hop2 else None,
                }
                if self.leg2
                else None
            ),
            "reward_split": self.reward_summary(),
        }


class MultiHopRelayEngine:
    """Minimal standalone engine for 2-leg Hub-based food relays."""

    def __init__(self, seed: int | None = 42) -> None:
        self._rng = random.Random(seed)
        self._seq = 0
        self.orders: dict[str, MultiHopOrder] = {}
        self.rewards_ledger: list[dict[str, Any]] = []
        self._reward_ids: set[str] = set()

    def _gen_otp(self, avoid: str | None = None) -> str:
        otp = f"{self._rng.randint(1000, 9999)}"
        while avoid is not None and otp == avoid:
            otp = f"{self._rng.randint(1000, 9999)}"
        return otp

    def _credit_once(self, event_id: str, recipient: str, points: int, reason: str, order_id: str) -> bool:
        if event_id in self._reward_ids:
            return False
        self._reward_ids.add(event_id)
        self.rewards_ledger.append(
            {
                "event_id": event_id,
                "recipient": recipient,
                "points": points,
                "reason": reason,
                "order_id": order_id,
            }
        )
        return True

    def create_order(
        self,
        receiver_id: str,
        food: str,
        canteen: str,
        hub: str,
        destination: str,
    ) -> MultiHopOrder:
        if not food.strip() or not canteen.strip() or not hub.strip() or not destination.strip():
            raise MultiHopError("food, canteen, hub, and destination are all required.")
        if hub.strip().lower() == destination.strip().lower():
            raise MultiHopError("hub and final destination must be distinct locations for a 2-leg relay.")
        self._seq += 1
        order = MultiHopOrder(
            order_id=f"MH{self._seq}",
            receiver_id=receiver_id.strip().upper(),
            food=food.strip(),
            canteen=canteen.strip(),
            hub=hub.strip(),
            destination=destination.strip(),
        )
        self.orders[order.order_id] = order
        return order

    def assign_leg1(self, order_id: str, s1_id: str) -> MultiHopOrder:
        order = self._require(order_id)
        carrier = s1_id.strip().upper()
        if order.status != STATE_OPEN:
            raise MultiHopError(f"Cannot assign Leg 1 in state {order.status}.")
        if carrier == order.receiver_id:
            raise MultiHopError("Receiver cannot carry their own order on Leg 1.")
        order.leg1 = RelayLeg(
            leg_number=1,
            carrier_id=carrier,
            origin=order.canteen,
            destination=order.hub,
            otp=self._gen_otp(),
        )
        order.status = STATE_LEG1_ASSIGNED
        return order

    def complete_leg1_handoff(self, order_id: str, s1_id: str, otp: str) -> MultiHopOrder:
        order = self._require(order_id)
        carrier = s1_id.strip().upper()
        if order.status != STATE_LEG1_ASSIGNED or order.leg1 is None:
            raise MultiHopError(f"Leg 1 handoff not valid in state {order.status}.")
        if carrier != order.leg1.carrier_id:
            raise MultiHopError(f"Only Leg 1 carrier {order.leg1.carrier_id} can complete handoff.")
        if (otp or "").strip() != order.leg1.otp:
            raise MultiHopError("Invalid Hop-1 OTP.")

        order.leg1.completed = True
        order.status = STATE_AT_HUB
        self._credit_once(
            event_id=f"MH:{order.order_id}:LEG1",
            recipient=carrier,
            points=LEG1_REWARD_POINTS,
            reason=f"Leg 1 complete ({order.canteen} -> {order.hub})",
            order_id=order.order_id,
        )
        return order

    def assign_leg2(self, order_id: str, s2_id: str) -> MultiHopOrder:
        order = self._require(order_id)
        carrier = s2_id.strip().upper()
        if order.status != STATE_AT_HUB or order.leg1 is None:
            raise MultiHopError(f"Leg 2 can only be assigned when order is AT_HUB (currently {order.status}).")
        if carrier == order.receiver_id:
            raise MultiHopError("Receiver cannot carry their own order on Leg 2.")
        if carrier == order.leg1.carrier_id:
            raise MultiHopError("Leg 2 carrier must be a different student from Leg 1 carrier.")
        order.leg2 = RelayLeg(
            leg_number=2,
            carrier_id=carrier,
            origin=order.hub,
            destination=order.destination,
            otp=self._gen_otp(avoid=order.leg1.otp),
        )
        order.status = STATE_LEG2_ASSIGNED
        return order

    def complete_leg2_delivery(self, order_id: str, s2_id: str, otp: str) -> MultiHopOrder:
        order = self._require(order_id)
        carrier = s2_id.strip().upper()
        if order.status != STATE_LEG2_ASSIGNED or order.leg2 is None:
            raise MultiHopError(f"Leg 2 delivery not valid in state {order.status}.")
        if carrier != order.leg2.carrier_id:
            raise MultiHopError(f"Only Leg 2 carrier {order.leg2.carrier_id} can complete delivery.")
        if (otp or "").strip() != order.leg2.otp:
            raise MultiHopError("Invalid Hop-2 OTP.")

        order.leg2.completed = True
        order.status = STATE_DELIVERED
        self._credit_once(
            event_id=f"MH:{order.order_id}:LEG2",
            recipient=carrier,
            points=LEG2_REWARD_POINTS,
            reason=f"Leg 2 complete ({order.hub} -> {order.destination})",
            order_id=order.order_id,
        )
        self._credit_once(
            event_id=f"MH:{order.order_id}:RELAY_BONUS",
            recipient="RELAY_BONUS",
            points=RELAY_BONUS_POINTS,
            reason=f"2-leg relay completion bonus for {order.order_id}",
            order_id=order.order_id,
        )
        return order

    def get_points_balance(self, recipient: str) -> int:
        target = recipient.strip().upper()
        return sum(e["points"] for e in self.rewards_ledger if e["recipient"] == target)

    def get_total_rewards_awarded(self) -> int:
        return sum(e["points"] for e in self.rewards_ledger)

    def _require(self, order_id: str) -> MultiHopOrder:
        oid = order_id.strip().upper()
        if oid not in self.orders:
            raise MultiHopError(f"Multi-hop order '{order_id}' not found.")
        return self.orders[oid]
