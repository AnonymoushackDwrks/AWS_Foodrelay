"""FoodRelay AWS Lambda Handler (Issue #6 / P1-AWS-1).

Wraps the pure Python RelayEngine behind Amazon API Gateway HTTP API (v2.0) events
using DynamoDBStore (when FOODRELAY_TABLE is set) or InMemoryStore fallback.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
from pathlib import Path
from typing import Any

from aws_store import DynamoDBStore
from demo_scenarios import compute_demand_pulse_fallback, run_demo_scenario
from gps_radar import (
    DynamoDBGpsStore,
    GpsStore,
    InMemoryGpsStore,
    TERMINAL_CLEAR_STATES,
    clear_gps_for_all_orders,
    clear_gps_for_order,
    get_gps_status_for_student,
    get_monitor_gps_summary,
    parse_env_bool,
    stop_gps_sharing,
    update_gps_location,
)
from relay import DEFAULT_CANTEEN, DEFAULT_CAPACITY, RelayEngine, RelayError
from store import ConcurrencyConflictError, InMemoryStore, StateStore

PAGE_ROUTES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/app": "index.html",
    "/source": "source.html",
    "/source.html": "source.html",
    "/receiver": "receiver.html",
    "/receiver.html": "receiver.html",
    "/monitor": "monitor.html",
    "/monitor.html": "monitor.html",
}

_LOCAL_WEB_DIR = Path(__file__).resolve().parent / "web"
_S3_CLIENT: Any | None = None


def _get_s3_client() -> Any:
    global _S3_CLIENT
    if _S3_CLIENT is None:
        import boto3  # Imported lazily so local mocked tests need no boto3

        _S3_CLIENT = boto3.client("s3")
    return _S3_CLIENT


def _serve_web_object(rel_path: str) -> dict[str, Any]:
    clean_rel = rel_path.lstrip("/")
    if not clean_rel or ".." in Path(clean_rel).parts:
        return _json_response(403, {"ok": False, "error": "Forbidden"})

    mime, _ = mimetypes.guess_type(clean_rel)
    if clean_rel.endswith(".js"):
        mime = "application/javascript"
    elif clean_rel.endswith(".css"):
        mime = "text/css"
    elif clean_rel.endswith(".html"):
        mime = "text/html"
    content_type = mime or "application/octet-stream"
    is_text = content_type.startswith("text/") or content_type in {
        "application/javascript",
        "application/json",
        "image/svg+xml",
    }

    bucket = os.environ.get("FOODRELAY_WEB_BUCKET", "").strip()
    data: bytes | None = None
    if bucket:
        try:
            obj = _get_s3_client().get_object(Bucket=bucket, Key=clean_rel)
            data = obj["Body"].read()
        except Exception as exc:
            err_code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if err_code in {"NoSuchKey", "404", "AccessDenied"}:
                data = None
            else:
                return _json_response(500, {"ok": False, "error": f"Failed to load web asset: {exc}"})

    if data is None:
        candidate = (_LOCAL_WEB_DIR / clean_rel).resolve()
        if _LOCAL_WEB_DIR.resolve() not in candidate.parents or not candidate.is_file():
            return _json_response(404, {"ok": False, "error": "Not found"})
        data = candidate.read_bytes()

    headers = {
        "Content-Type": f"{content_type}; charset=utf-8" if is_text else content_type,
        "Cache-Control": "no-store",
        "X-FoodRelay-Backend": "aws" if os.environ.get("FOODRELAY_TABLE", "").strip() else "local",
    }
    if is_text:
        return {
            "statusCode": 200,
            "headers": headers,
            "body": data.decode("utf-8"),
            "isBase64Encoded": False,
        }
    return {
        "statusCode": 200,
        "headers": headers,
        "body": base64.b64encode(data).decode("ascii"),
        "isBase64Encoded": True,
    }

CORS_HEADERS = {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Idempotency-Key",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Expose-Headers": "X-Idempotent-Replay,X-FoodRelay-Backend",
}

_DEFAULT_MEM_STORE = InMemoryStore()
_DEFAULT_MEM_GPS_STORE = InMemoryGpsStore()
_LOCAL_IDEMPOTENCY: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}


def _json_response(
    status: int,
    payload: dict[str, Any],
    idempotent_replay: bool = False,
    backend_mode: str | None = None,
) -> dict[str, Any]:
    headers = dict(CORS_HEADERS)
    if idempotent_replay:
        headers["X-Idempotent-Replay"] = "true"
    if backend_mode:
        headers["X-FoodRelay-Backend"] = backend_mode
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
    return compute_demand_pulse_fallback(engine)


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


def _resolve_gps_store(active_store: StateStore, gps_store: GpsStore | None = None) -> GpsStore:
    if gps_store is not None:
        return gps_store
    if isinstance(active_store, DynamoDBStore):
        return DynamoDBGpsStore(table_name=active_store.table_name, client=active_store._client)
    return _DEFAULT_MEM_GPS_STORE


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
    gps_store: GpsStore | None = None,
    gps_enabled: bool | None = None,
    real_gps_enabled: bool | None = None,
    gps_exact_test: bool | None = None,
) -> dict[str, Any]:
    """Testable Lambda core entrypoint accepting an optional StateStore."""
    active_store = _resolve_store(store)
    active_gps_store = _resolve_gps_store(active_store, gps_store)
    backend_mode = "aws" if isinstance(active_store, DynamoDBStore) else "local"
    active_gps_enabled = parse_env_bool("FOODRELAY_GPS_ENABLED", True) if gps_enabled is None else bool(gps_enabled)
    if real_gps_enabled is not None:
        active_real_gps_enabled = bool(real_gps_enabled)
    elif os.environ.get("FOODRELAY_ALLOW_REAL_GPS", "").strip():
        active_real_gps_enabled = parse_env_bool("FOODRELAY_ALLOW_REAL_GPS", False)
    else:
        # Without signed session tokens, keep real GPS tracking disabled in AWS mode unless explicitly enabled for testing.
        active_real_gps_enabled = backend_mode != "aws"

    def _resolve_exact(requested: Any) -> bool:
        if not active_real_gps_enabled or backend_mode == "aws":
            return bool(gps_exact_test) if gps_exact_test is not None and active_real_gps_enabled else False
        if gps_exact_test is False:
            return False
        if isinstance(requested, bool):
            return requested
        clean = str(requested or "").strip().lower()
        if clean in {"1", "true", "yes", "on"}:
            return True
        return bool(gps_exact_test)

    method, path = _extract_method_and_path(event)

    if method == "OPTIONS":
        return {"statusCode": 204, "headers": CORS_HEADERS, "body": ""}

    if method == "GET" and not path.startswith("/api/"):
        if path == "/sw.js":
            res = _serve_web_object("sw.js")
            if isinstance(res, dict) and isinstance(res.get("headers"), dict):
                res["headers"]["Service-Worker-Allowed"] = "/"
            return res
        if path in PAGE_ROUTES:
            return _serve_web_object(PAGE_ROUTES[path])
        if path.startswith("/static/"):
            return _serve_web_object(path.removeprefix("/static/"))
        return _json_response(404, {"ok": False, "error": f"Not found: {path}"})

    if method == "GET":
        qs = _extract_query_params(event)
        try:
            version, engine = _load_engine(active_store)
            if path == "/api/health":
                is_aws = isinstance(active_store, DynamoDBStore)
                health_payload: dict[str, Any] = {
                    "ok": True,
                    "backend": type(active_store).__name__,
                    "mode": backend_mode,
                    "version": version,
                }
                if is_aws:
                    health_payload["table"] = active_store.table_name
                return _json_response(200, health_payload, backend_mode=backend_mode)
            if path == "/api/view/source":
                return _json_response(200, {"ok": True, "data": engine.get_source_view(qs.get("student_id", "ST04"))}, backend_mode=backend_mode)
            if path == "/api/view/receiver":
                return _json_response(200, {"ok": True, "data": engine.get_receiver_view(qs.get("student_id", "ST01"))}, backend_mode=backend_mode)
            if path == "/api/view/monitor":
                monitor_data = engine.get_monitor_view()
                monitor_data["gps_by_order"] = (
                    get_monitor_gps_summary(engine, active_gps_store)
                    if active_gps_enabled
                    else {}
                )
                return _json_response(200, {"ok": True, "data": monitor_data}, backend_mode=backend_mode)
            if path == "/api/snapshot":
                return _json_response(200, {"ok": True, "data": {"version": version, "snapshot": engine.to_snapshot()}}, backend_mode=backend_mode)
            if path == "/api/audit/verify":
                ok, result = _call_phase1(engine, "verify_audit_chain", "#2 (P1-CORE-2)")
                if not ok:
                    return _json_response(501, result)
                return _json_response(200, {"ok": True, **result} if isinstance(result, dict) else {"ok": True, "data": result})
            if path == "/api/demand-pulse":
                ok, result = _call_phase1(engine, "get_demand_pulse", "#2 (P1-CORE-2)")
                pulse = result if ok else _compute_demand_pulse_fallback(engine)
                return _json_response(200, {"ok": True, "data": pulse})
            if path == "/api/gps/status":
                if not active_gps_enabled:
                    return _json_response(403, {"ok": False, "error": "GPS tracking is disabled.", "gps_enabled": False}, backend_mode=backend_mode)
                data = get_gps_status_for_student(
                    engine,
                    active_gps_store,
                    student_id=qs.get("student_id", ""),
                    role=qs.get("role", "receiver"),
                    order_id=qs.get("order_id"),
                    real_gps_enabled=active_real_gps_enabled,
                    exact_mode=_resolve_exact(qs.get("exact")),
                )
                return _json_response(200, {"ok": True, "data": data}, backend_mode=backend_mode)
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

    engine: RelayEngine | None = None
    version = 0
    initial_event_count = 0
    try:
        body = _parse_body(event)
        version, engine = _load_engine(active_store)
        initial_event_count = len(engine.events)
        status_code = 200
        payload: dict[str, Any]

        if path == "/api/gps/update":
            if not active_gps_enabled:
                return _json_response(403, {"ok": False, "error": "GPS tracking is disabled.", "gps_enabled": False}, backend_mode=backend_mode)
            radar = update_gps_location(
                engine,
                active_gps_store,
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
                role=body.get("role", ""),
                lat=body.get("lat"),
                lng=body.get("lng"),
                accuracy_m=body.get("accuracy_m"),
                simulated=bool(body.get("simulated", False)),
                real_gps_enabled=active_real_gps_enabled,
                exact_mode=_resolve_exact(body.get("exact")),
            )
            return _json_response(200, {"ok": True, "data": radar}, backend_mode=backend_mode)
        if path == "/api/gps/stop":
            if not active_gps_enabled:
                return _json_response(403, {"ok": False, "error": "GPS tracking is disabled.", "gps_enabled": False}, backend_mode=backend_mode)
            radar = stop_gps_sharing(
                engine,
                active_gps_store,
                student_id=body.get("student_id", ""),
                order_id=body.get("order_id", ""),
                role=body.get("role", ""),
                real_gps_enabled=active_real_gps_enabled,
                exact_mode=_resolve_exact(body.get("exact")),
            )
            return _json_response(200, {"ok": True, "data": radar}, backend_mode=backend_mode)

        if path == "/api/demo/scenario":
            clear_gps_for_all_orders(engine, active_gps_store)
            result = run_demo_scenario(engine, str(body.get("scenario", "")))
            payload = {"ok": True, "data": result}
        elif path == "/api/orders":
            order = engine.create_order(
                receiver_id=body.get("receiver_id", ""),
                food=body.get("food", ""),
                location=body.get("location", ""),
                earliest_delivery=body.get("earliest_delivery", ""),
                latest_delivery=body.get("latest_delivery", ""),
                contact_number=body.get("contact_number", ""),
                canteen=body.get("canteen", DEFAULT_CANTEEN),
                auto_expire_minutes=body.get("auto_expire_minutes"),
                retry_of_order_id=body.get("retry_of_order_id"),
            )
            status_code = 201
            payload = {"ok": True, "order_id": order.order_id}
        elif path == "/api/orders/cancel":
            order = engine.cancel_order_by_receiver(
                receiver_id=body.get("receiver_id", ""),
                order_id=body.get("order_id", ""),
                reason=body.get("reason", ""),
            )
            clear_gps_for_order(active_gps_store, order.order_id)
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
            clear_gps_for_order(active_gps_store, order.order_id)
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
            clear_gps_for_order(active_gps_store, order.order_id)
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
            clear_gps_for_order(active_gps_store, order.order_id)
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/resolve-review":
            order = engine.resolve_manual_review(
                order_id=body.get("order_id", ""),
                outcome=body.get("outcome", ""),
                resolution_note=body.get("resolution_note", ""),
            )
            if order.status in TERMINAL_CLEAR_STATES:
                clear_gps_for_order(active_gps_store, order.order_id)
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
        elif path == "/api/clock/sync":
            payload = {"ok": True, "data": engine.sync_real_clock(body.get("time"))}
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
            if payload.get("status") in TERMINAL_CLEAR_STATES:
                clear_gps_for_order(active_gps_store, payload.get("order_id"))
        elif path == "/api/orders/cancel-revert":
            order = engine.revert_cancel_request(
                actor_id=body.get("actor_id", ""),
                order_id=body.get("order_id", ""),
                note=body.get("note", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
        elif path == "/api/orders/alive-ping":
            order = engine.ping_santa_alive(
                receiver_id=body.get("receiver_id", ""),
                order_id=body.get("order_id", ""),
            )
            payload = {
                "ok": True,
                "order_id": order.order_id,
                "status": order.status,
                "alive_ping_at": order.alive_ping_at,
                "alive_hard_deadline": order.alive_hard_deadline(),
                "alive_hard_deadline_hhmm": order.to_dict()["alive_hard_deadline_hhmm"],
            }
        elif path == "/api/orders/alive-ack":
            order = engine.ack_santa_alive(
                carrier_id=body.get("carrier_id", ""),
                order_id=body.get("order_id", ""),
            )
            payload = {
                "ok": True,
                "order_id": order.order_id,
                "status": order.status,
                "alive_ack_at": order.alive_ack_at,
                "alive_hard_deadline": order.alive_hard_deadline(),
                "alive_hard_deadline_hhmm": order.to_dict()["alive_hard_deadline_hhmm"],
            }
        elif path == "/api/orders/cancel-rate":
            penalty_points = body.get("penalty_points")
            if isinstance(penalty_points, str) and penalty_points.isdigit():
                penalty_points = int(penalty_points)
            order = engine.submit_cancel_penalty_rating(
                rater_id=body.get("rater_id", ""),
                order_id=body.get("order_id", ""),
                penalty_points=penalty_points,
                note=body.get("note", ""),
            )
            payload = {"ok": True, "order_id": order.order_id, "status": order.status}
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
        elif path == "/api/auth/login":
            account = engine.register_or_login(
                username=body.get("username", ""),
                password=body.get("password", ""),
                mode=body.get("mode", "login"),
                display_name=body.get("display_name", ""),
                contact_number=body.get("contact_number", ""),
                default_address=body.get("default_address", ""),
            )
            payload = {"ok": True, "account": account}
        elif path == "/api/auth/guest":
            account = engine.login_guest(
                name=body.get("name", ""),
                contact_number=body.get("contact_number", ""),
                default_address=body.get("default_address", ""),
            )
            payload = {"ok": True, "account": account}
        elif path == "/api/profile/update":
            account = engine.update_profile(
                student_id=body.get("student_id", ""),
                display_name=body.get("display_name"),
                contact_number=body.get("contact_number"),
                default_address=body.get("default_address"),
            )
            payload = {"ok": True, "account": account}
        elif path == "/api/reset":
            clear_gps_for_all_orders(engine, active_gps_store)
            engine.reset()
            version = active_store.clear()
            _LOCAL_IDEMPOTENCY.clear()
            payload = {"ok": True, "data": {"now_hhmm": engine.get_monitor_view()["now_hhmm"]}}
        else:
            return _json_response(404, {"ok": False, "error": f"Unknown route: {path}"})

        active_store.save(engine.to_snapshot(), expected_version=version)
        if idem_key and path != "/api/reset":
            _put_idem(active_store, path, idem_key, status_code, payload)
        return _json_response(status_code, payload, backend_mode=backend_mode)
    except ConcurrencyConflictError as exc:
        return _json_response(409, {"ok": False, "error": str(exc), "code": "CONCURRENCY_CONFLICT"})
    except RelayError as exc:
        # Persist blocked-attempt audit events logged by RelayEngine._fail() so
        # Monitor and SHA-256 hash chain match local server behavior exactly.
        if engine is not None and len(engine.events) > initial_event_count:
            try:
                active_store.save(engine.to_snapshot(), expected_version=version)
            except ConcurrencyConflictError:
                pass
        return _json_response(400, {"ok": False, "error": str(exc)})
    except Exception as exc:  # pragma: no cover - defensive Lambda boundary
        return _json_response(500, {"ok": False, "error": f"Server error: {exc}"})


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """AWS Lambda entrypoint configured in template.yaml."""
    return handle_event(event)
