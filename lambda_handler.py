"""FoodRelay AWS Lambda Handler (Issue #6 / P1-AWS-1).

Wraps the pure Python RelayEngine behind Amazon API Gateway HTTP API (v2.0) events
using DynamoDBStore (when FOODRELAY_TABLE is set) or InMemoryStore fallback.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from aws_store import DynamoDBStore
from relay import DEFAULT_CANTEEN, DEFAULT_CAPACITY, RelayEngine, RelayError
from store import ConcurrencyConflictError, InMemoryStore, StateStore

CORS_HEADERS = {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Idempotency-Key",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
}

_DEFAULT_MEM_STORE = InMemoryStore()
_LOCAL_IDEMPOTENCY: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}


def _json_response(status: int, payload: dict[str, Any], idempotent_replay: bool = False) -> dict[str, Any]:
    headers = dict(CORS_HEADERS)
    if idempotent_replay:
        headers["X-Idempotent-Replay"] = "true"
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(payload),
    }


def _extract_method_and_path(event: dict[str, Any]) -> tuple[str, str]:
    req_ctx = event.get("requestContext") or {}
    http_info = req_ctx.get("http") or {}
    method = (http_info.get("method") or event.get("httpMethod") or "GET").upper()
    raw_path = event.get("rawPath") or event.get("path") or "/"
    path = raw_path.rstrip("/") or "/"
    return method, path


def _extract_query_params(event: dict[str, Any]) -> dict[str, str]:
    params = event.get("queryStringParameters") or {}
    return {str(k): str(v) for k, v in params.items() if v is not None}


def _extract_headers(event: dict[str, Any]) -> dict[str, str]:
    raw = event.get("headers") or {}
    return {str(k).lower(): str(v) for k, v in raw.items() if v is not None}


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body")
    if not raw:
        return {}
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RelayError(f"Invalid JSON body: {exc}") from exc
    if not isinstance(data, dict):
        raise RelayError("JSON body must be an object.")
    return data


def _compute_demand_pulse_fallback(engine: RelayEngine) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for order in engine.orders.values():
        if order.status != "OPEN":
            continue
        key = (order.canteen.strip().lower(), order.location.strip().lower())
        entry = groups.setdefault(
            key,
            {"canteen": order.canteen, "location": order.location, "open_count": 0},
        )
        entry["open_count"] += 1

    active_canteens = {s.canteen.strip().lower() for s in engine.sources.values() if s.active}
    pulse: list[dict[str, Any]] = []
    for (canteen_key, _), entry in groups.items():
        if entry["open_count"] >= 2 and canteen_key not in active_canteens:
            count = entry["open_count"]
            pulse.append(
                {
                    "canteen": entry["canteen"],
                    "location": entry["location"],
                    "open_count": count,
                    "potential_points": count * 10 + (count // 3) * 5,
                }
            )
    pulse.sort(key=lambda item: (-item["open_count"], item["canteen"], item["location"]))
    return pulse


def _call_phase1(engine: RelayEngine, method_name: str, issue_ref: str, *args: Any, **kwargs: Any) -> tuple[bool, Any]:
    fn = getattr(engine, method_name, None)
    if not callable(fn):
        return False, {
            "ok": False,
            "error": f"Phase 1 engine method '{method_name}' not merged yet (waiting on {issue_ref}).",
            "code": "PHASE1_PENDING",
        }
    return True, fn(*args, **kwargs)


def _resolve_store(store: StateStore | None) -> StateStore:
    if store is not None:
        return store
    table = os.environ.get("FOODRELAY_TABLE", "").strip()
    if table:
        return DynamoDBStore(table_name=table)
    return _DEFAULT_MEM_STORE


def _load_engine(store: StateStore) -> tuple[int, RelayEngine]:
    version, snapshot = store.load()
    if snapshot is None:
        return version, RelayEngine()
    return version, RelayEngine.from_snapshot(snapshot)


def _get_idem(store: StateStore, route: str, key: str) -> tuple[int, dict[str, Any]] | None:
    if isinstance(store, DynamoDBStore):
        return store.get_idempotency(route, key)
    return _LOCAL_IDEMPOTENCY.get((route, key))


def _put_idem(store: StateStore, route: str, key: str, status: int, payload: dict[str, Any]) -> None:
    if isinstance(store, DynamoDBStore):
        store.put_idempotency(route, key, status, payload)
    else:
        _LOCAL_IDEMPOTENCY[(route, key)] = (status, payload)


def handle_event(
    event: dict[str, Any],
    store: StateStore | None = None,
) -> dict[str, Any]:
    """Testable Lambda core entrypoint accepting an optional StateStore."""
    active_store = _resolve_store(store)
    method, path = _extract_method_and_path(event)

    if method == "OPTIONS":
        return {"statusCode": 204, "headers": CORS_HEADERS, "body": ""}

    if method == "GET":
        qs = _extract_query_params(event)
        try:
            version, engine = _load_engine(active_store)
            if path == "/api/health":
                return _json_response(200, {"ok": True, "backend": type(active_store).__name__, "version": version})
            if path == "/api/view/source":
                return _json_response(200, {"ok": True, "data": engine.get_source_view(qs.get("student_id", "ST04"))})
            if path == "/api/view/receiver":
                return _json_response(200, {"ok": True, "data": engine.get_receiver_view(qs.get("student_id", "ST01"))})
            if path == "/api/view/monitor":
                return _json_response(200, {"ok": True, "data": engine.get_monitor_view()})
            if path == "/api/snapshot":
                return _json_response(200, {"ok": True, "data": {"version": version, "snapshot": engine.to_snapshot()}})
            if path == "/api/audit/verify":
                ok, result = _call_phase1(engine, "verify_audit_chain", "#2 (P1-CORE-2)")
                if not ok:
                    return _json_response(501, result)
                return _json_response(200, {"ok": True, **result} if isinstance(result, dict) else {"ok": True, "data": result})
            if path == "/api/demand-pulse":
                ok, result = _call_phase1(engine, "get_demand_pulse", "#2 (P1-CORE-2)")
                pulse = result if ok else _compute_demand_pulse_fallback(engine)
                return _json_response(200, {"ok": True, "data": pulse})
        except RelayError as exc:
            return _json_response(400, {"ok": False, "error": str(exc)})
        return _json_response(404, {"ok": False, "error": f"Unknown route: {path}"})

    if method != "POST":
        return _json_response(405, {"ok": False, "error": f"Method '{method}' not allowed."})

    headers = _extract_headers(event)
    idem_key = headers.get("idempotency-key", "").strip()
    if idem_key and path != "/api/reset":
        cached = _get_idem(active_store, path, idem_key)
        if cached is not None:
            return _json_response(cached[0], cached[1], idempotent_replay=True)

    try:
        body = _parse_body(event)
        version, engine = _load_engine(active_store)
        status_code = 200
        payload: dict[str, Any]

        if path == "/api/orders":
            order = engine.create_order(
                receiver_id=body.get("receiver_id", ""),
                food=body.get("food", ""),
                location=body.get("location", ""),
                earliest_delivery=body.get("earliest_delivery", ""),
                latest_delivery=body.get("latest_delivery", ""),
                contact_number=body.get("contact_number", ""),
                canteen=body.get("canteen", DEFAULT_CANTEEN),
            )
            status_code = 201
            payload = {"ok": True, "order_id": order.order_id}
        elif path == "/api/orders/cancel":
            order = engine.cancel_order_by_receiver(
                receiver_id=body.get("receiver_id", ""),
                order_id=body.get("order_id", ""),
                reason=body.get("reason", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/source/status":
            src = engine.set_source_status(
                student_id=body.get("student_id", ""),
                active=bool(body.get("active", False)),
                contact_number=body.get("contact_number", ""),
                canteen=body.get("canteen", DEFAULT_CANTEEN),
                approx_leave_time=body.get("approx_leave_time"),
                destination=body.get("destination", ""),
                walk_minutes=body.get("walk_minutes"),
                capacity=body.get("capacity", DEFAULT_CAPACITY),
            )
            payload = {"ok": True, "source_id": src.source_id, "active": src.active, "capacity": src.capacity}
        elif path == "/api/orders/accept":
            order = engine.accept_order(
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "batch_id": order.batch_id, "status": order.status}
        elif path == "/api/orders/expected-bill":
            order = engine.set_expected_bill_time(
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
                expected_bill_time=body.get("expected_bill_time", ""),
            )
            payload = {"ok": True, "order_id": order.order_id}
        elif path == "/api/orders/bill":
            order = engine.mark_billed(
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
                expected_delivery_time=body.get("expected_delivery_time", ""),
                bill_ref=body.get("bill_ref", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/withdraw":
            order = engine.withdraw_by_source(
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
                reason=body.get("reason", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/delivering":
            order = engine.mark_delivering(
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/verify-otp":
            order = engine.verify_otp_and_complete(
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
                otp=body.get("otp", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/kitchen-delay":
            order = engine.flag_kitchen_delay(
                actor=body.get("actor", "CANTEEN"),
                order_id=body.get("order_id", ""),
                new_ready_time=body.get("new_ready_time", ""),
                note=body.get("note", ""),
            )
            payload = {"ok": True, "order_id": order.order_id}
        elif path == "/api/orders/report-issue":
            order = engine.report_manual_review(
                actor_id=body.get("actor_id", "TESTER"),
                order_id=body.get("order_id", ""),
                reason=body.get("reason", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/resolve-review":
            order = engine.resolve_manual_review(
                order_id=body.get("order_id", ""),
                outcome=body.get("outcome", ""),
                resolution_note=body.get("resolution_note", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/rate":
            stars = body.get("stars")
            if isinstance(stars, str) and stars.isdigit():
                stars = int(stars)
            order = engine.submit_rating(
                rater_id=body.get("rater_id", ""),
                order_id=body.get("order_id", ""),
                stars=stars,
            )
            payload = {"ok": True, "order_id": order.order_id}
        elif path == "/api/clock/advance":
            minutes = body.get("minutes")
            if isinstance(minutes, str) and minutes.isdigit():
                minutes = int(minutes)
            payload = {"ok": True, "data": engine.advance_time(minutes)}
        elif path == "/api/clock/jump":
            payload = {"ok": True, "data": engine.jump_to_time(body.get("time", ""))}
        elif path == "/api/orders/dispatch":
            ok, result = _call_phase1(engine, "dispatch_order", "#1 (P1-CORE-1)", order_id=body.get("order_id", ""))
            if not ok:
                return _json_response(501, result)
            payload = {"ok": True, **(result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status})}
        elif path == "/api/orders/offer-respond":
            ok, result = _call_phase1(
                engine,
                "respond_to_offer",
                "#1 (P1-CORE-1)",
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
                accept=bool(body.get("accept", False)),
            )
            if not ok:
                return _json_response(501, result)
            payload = {"ok": True, **(result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status})}
        elif path == "/api/orders/cancel-request":
            ok, result = _call_phase1(
                engine,
                "request_mutual_cancel",
                "#1 (P1-CORE-1)",
                actor_id=body.get("actor_id", ""),
                order_id=body.get("order_id", ""),
                reason=body.get("reason", ""),
            )
            if not ok:
                return _json_response(501, result)
            payload = {"ok": True, **(result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status})}
        elif path == "/api/orders/cancel-respond":
            method_name = "respond_to_cancel_request" if hasattr(engine, "respond_to_cancel_request") else "respond_mutual_cancel"
            ok, result = _call_phase1(
                engine,
                method_name,
                "#1 (P1-CORE-1)",
                actor_id=body.get("actor_id", ""),
                order_id=body.get("order_id", ""),
                approve=bool(body.get("approve", False)),
                note=body.get("note", ""),
            )
            if not ok:
                return _json_response(501, result)
            payload = {"ok": True, **(result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status})}
        elif path == "/api/orders/chat":
            ok, result = _call_phase1(
                engine,
                "send_chat_message",
                "#2 (P1-CORE-2)",
                sender_id=body.get("sender_id", ""),
                order_id=body.get("order_id", ""),
                text=body.get("text", ""),
            )
            if not ok:
                return _json_response(501, result)
            payload = {"ok": True, **(result if isinstance(result, dict) else {"data": result})}
        elif path == "/api/reset":
            engine.reset()
            version = active_store.clear()
            _LOCAL_IDEMPOTENCY.clear()
            payload = {"ok": True, "data": {"now_hhmm": engine.get_monitor_view()["now_hhmm"]}}
        else:
            return _json_response(404, {"ok": False, "error": f"Unknown route: {path}"})

        active_store.save(engine.to_snapshot(), expected_version=version)
        if idem_key and path != "/api/reset":
            _put_idem(active_store, path, idem_key, status_code, payload)
        return _json_response(status_code, payload)
    except ConcurrencyConflictError as exc:
        return _json_response(409, {"ok": False, "error": str(exc), "code": "CONCURRENCY_CONFLICT"})
    except RelayError as exc:
        return _json_response(400, {"ok": False, "error": str(exc)})
    except Exception as exc:  # pragma: no cover - defensive Lambda boundary
        return _json_response(500, {"ok": False, "error": f"Server error: {exc}"})


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """AWS Lambda entrypoint configured in template.yaml."""
    return handle_event(event)
