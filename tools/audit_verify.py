"""FoodRelay Standalone SHA-256 Audit Chain Verifier.

Pure Python (stdlib hashlib + json). Works with exported `/api/snapshot` JSON
files whether or not events already contain `prev_hash` / `event_hash`.

Usage:
    python3 tools/audit_verify.py path/to/snapshot.json
    python3 tools/audit_verify.py --tamper-demo
    python3 tools/audit_verify.py path/to/snapshot.json --tamper-demo
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64


def compute_event_hash(entry: dict[str, Any]) -> str:
    """Compute canonical SHA-256 hash over an event dict excluding `event_hash`."""
    payload = {k: v for k, v in entry.items() if k != "event_hash"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def extract_events(raw_data: Any) -> list[dict[str, Any]]:
    """Extract `events[]` from an `/api/snapshot` envelope, raw snapshot, or event list."""
    if isinstance(raw_data, list):
        return [dict(e) for e in raw_data]
    if isinstance(raw_data, dict):
        if "data" in raw_data and isinstance(raw_data["data"], dict):
            inner = raw_data["data"]
            if "snapshot" in inner and isinstance(inner["snapshot"], dict):
                return [dict(e) for e in inner["snapshot"].get("events", [])]
            if "events" in inner and isinstance(inner["events"], list):
                return [dict(e) for e in inner["events"]]
        if "snapshot" in raw_data and isinstance(raw_data["snapshot"], dict):
            return [dict(e) for e in raw_data["snapshot"].get("events", [])]
        if "events" in raw_data and isinstance(raw_data["events"], list):
            return [dict(e) for e in raw_data["events"]]
    raise ValueError("Unsupported JSON shape: expected /api/snapshot envelope, snapshot dict, or events list.")


def build_hash_chain(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a deep-copied event list with `prev_hash` -> `event_hash` SHA-256 links."""
    chained: list[dict[str, Any]] = []
    prev_hash = GENESIS_HASH
    for event in events:
        entry = {k: copy.deepcopy(v) for k, v in event.items() if k not in {"prev_hash", "event_hash"}}
        entry["prev_hash"] = prev_hash
        entry["event_hash"] = compute_event_hash(entry)
        prev_hash = entry["event_hash"]
        chained.append(entry)
    return chained


def verify_hash_chain(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify every `prev_hash` link and `event_hash` digest across `events`."""
    expected_prev = GENESIS_HASH
    for idx, entry in enumerate(events):
        if entry.get("prev_hash") != expected_prev:
            return {
                "valid": False,
                "entries": len(events),
                "broken_at_index": idx,
                "broken_event_id": entry.get("event_id"),
                "reason": "prev_hash mismatch",
                "head_hash": events[-1].get("event_hash") if events else GENESIS_HASH,
            }
        recomputed = compute_event_hash(entry)
        if entry.get("event_hash") != recomputed:
            return {
                "valid": False,
                "entries": len(events),
                "broken_at_index": idx,
                "broken_event_id": entry.get("event_id"),
                "reason": "event_hash tampered",
                "head_hash": events[-1].get("event_hash") if events else GENESIS_HASH,
            }
        expected_prev = entry["event_hash"]
    return {
        "valid": True,
        "entries": len(events),
        "head_hash": expected_prev,
    }


def _has_existing_chain(events: list[dict[str, Any]]) -> bool:
    return bool(events) and all("prev_hash" in e and "event_hash" in e for e in events)


def sample_events() -> list[dict[str, Any]]:
    return [
        {
            "event_id": "E001",
            "time_hhmm": "19:50",
            "actor": "SYSTEM",
            "action": "SESSION_RESET",
            "ok": True,
            "message": "Session initialized.",
        },
        {
            "event_id": "E002",
            "time_hhmm": "19:51",
            "actor": "ST01",
            "action": "CREATE_ORDER",
            "ok": True,
            "order_id": "O1",
            "message": "Order O1 created for H3 Gate.",
        },
        {
            "event_id": "E003",
            "time_hhmm": "19:52",
            "actor": "ST04",
            "action": "S_ACCEPT",
            "ok": True,
            "order_id": "O1",
            "message": "ST04 accepted O1.",
        },
    ]


def run_tamper_demo(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Prove that altering a single field invalidates the SHA-256 hash chain."""
    chained = events if _has_existing_chain(events) else build_hash_chain(events)
    original_check = verify_hash_chain(chained)

    tampered = copy.deepcopy(chained)
    if tampered:
        idx = min(1, len(tampered) - 1)
        tampered[idx]["message"] = f"{tampered[idx].get('message', '')} [ALTERED]"
    tampered_check = verify_hash_chain(tampered)

    return {
        "original": original_check,
        "tampered": tampered_check,
        "tamper_detected": original_check["valid"] and not tampered_check["valid"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify or build a SHA-256 hash chain for /api/snapshot events.")
    parser.add_argument("snapshot", nargs="?", help="Path to exported /api/snapshot JSON file.")
    parser.add_argument(
        "--tamper-demo",
        action="store_true",
        help="Prove that modifying a single field breaks the SHA-256 hash chain.",
    )
    parser.add_argument(
        "--write-chained",
        default=None,
        help="Optional output path to write the hash-chained events JSON.",
    )
    args = parser.parse_args(argv)

    if args.snapshot:
        path = Path(args.snapshot)
        raw = json.loads(path.read_text(encoding="utf-8"))
        events = extract_events(raw)
    elif args.tamper_demo:
        events = sample_events()
    else:
        parser.error("Provide a snapshot JSON path or pass --tamper-demo.")

    if args.tamper_demo:
        demo = run_tamper_demo(events)
        print("=== FoodRelay SHA-256 Audit Tamper Demo ===")
        print(f"Original chain : valid={demo['original']['valid']} entries={demo['original']['entries']} head={demo['original']['head_hash'][:16]}...")
        print(
            f"Tampered chain : valid={demo['tampered']['valid']} "
            f"broken_at_index={demo['tampered'].get('broken_at_index')} "
            f"event_id={demo['tampered'].get('broken_event_id')} "
            f"reason={demo['tampered'].get('reason')}"
        )
        print(f"Tamper detected: {demo['tamper_detected']}")
        return 0 if demo["tamper_detected"] else 1

    chained = events if _has_existing_chain(events) else build_hash_chain(events)
    if args.write_chained:
        Path(args.write_chained).write_text(json.dumps({"events": chained}, indent=2), encoding="utf-8")

    result = verify_hash_chain(chained)
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
