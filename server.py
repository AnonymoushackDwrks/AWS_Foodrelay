"""FoodRelay M2 Local HTTP Server (Python stdlib only).

Serves 4 live-synced pages backed by ONE shared RelayEngine + pluggable StateStore:
  /          -> Hub (open Source, Receiver, and Monitor side-by-side)
  /source    -> Source (S) interactive page (supports capacity 1-3 batching)
  /receiver  -> Receiver (R) interactive page
  /monitor   -> Interaction Monitor + Clock + Rewards Ledger + Coordinator Review + Demo Scenarios
"""

from __future__ import annotations

import json
import mimetypes
import os
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from demo_scenarios import (
    compute_demand_pulse_fallback as _compute_demand_pulse_fallback,
    run_demo_scenario as _run_demo_scenario,
)
from gps_radar import (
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
from store import InMemoryStore, StateStore

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

PAGE_ROUTES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/app": "index.html",
    "/source": "source.html",
    "/receiver": "receiver.html",
    "/monitor": "monitor.html",
}


def run_demo_scenario(engine: RelayEngine, lock: threading.Lock, name: str) -> dict[str, Any]:
    """One-click repeatable scenario runner for instant testing & demo playback."""
    return _run_demo_scenario(engine, name, lock=lock)


def make_handler(
    engine: RelayEngine,
    lock: threading.Lock,
    store: StateStore,
    gps_store: GpsStore | None = None,
    gps_enabled: bool | None = None,
    real_gps_enabled: bool | None = None,
    gps_exact_test: bool | None = None,
):
    active_gps_store: GpsStore = gps_store if gps_store is not None else InMemoryGpsStore()
    active_gps_enabled = parse_env_bool("FOODRELAY_GPS_ENABLED", True) if gps_enabled is None else bool(gps_enabled)
    active_real_gps_enabled = parse_env_bool("FOODRELAY_ALLOW_REAL_GPS", True) if real_gps_enabled is None else bool(real_gps_enabled)
    allow_exact_flag = parse_env_bool("FOODRELAY_GPS_EXACT_TEST", True) if gps_exact_test is None else bool(gps_exact_test)
    default_exact = parse_env_bool("FOODRELAY_GPS_EXACT_TEST", False) if gps_exact_test is None else bool(gps_exact_test)
    idempotency_cache: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}

    def resolve_exact_mode(requested: Any) -> bool:
        if not active_real_gps_enabled or not allow_exact_flag:
            return False
        if isinstance(requested, bool):
            return requested
        clean = str(requested or "").strip().lower()
        if clean in {"1", "true", "yes", "on"}:
            return True
        if clean in {"0", "false", "no", "off"}:
            return False
        return default_exact

    def persist_locked() -> None:
        ver, _ = store.load()
        store.save(engine.to_snapshot(), expected_version=ver)

    def _call_engine_method(method_name: str, issue_ref: str, *args: Any, **kwargs: Any) -> tuple[bool, Any]:
        fn = getattr(engine, method_name, None)
        if not callable(fn):
            return False, {
                "ok": False,
                "error": f"Phase 1 engine method '{method_name}' not merged yet (waiting on {issue_ref}).",
                "code": "PHASE1_PENDING",
            }
        return True, fn(*args, **kwargs)

    class FoodRelayHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _send_json(self, status: int, payload: dict[str, Any], idempotent_replay: bool = False) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            if idempotent_replay:
                self.send_header("X-Idempotent-Replay", "true")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_cached_or_json(
            self,
            status: int,
            payload: dict[str, Any],
            cache_key: tuple[str, str] | None = None,
        ) -> None:
            if cache_key is not None and 200 <= status < 300:
                idempotency_cache[cache_key] = (status, payload)
            self._send_json(status, payload)

        def _send_file(self, file_path: Path) -> None:
            if not file_path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise RelayError(f"Invalid JSON body: {exc}") from exc
            if not isinstance(data, dict):
                raise RelayError("JSON body must be an object.")
            return data

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = parse_qs(parsed.query)

            if path == "/sw.js":
                sw_path = WEB_DIR / "sw.js"
                if not sw_path.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
                    return
                data = sw_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Service-Worker-Allowed", "/")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if path in PAGE_ROUTES:
                self._send_file(WEB_DIR / PAGE_ROUTES[path])
                return

            if path.startswith("/static/"):
                rel = path.removeprefix("/static/").lstrip("/")
                candidate = (WEB_DIR / rel).resolve()
                if WEB_DIR.resolve() not in candidate.parents:
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden"})
                    return
                self._send_file(candidate)
                return

            try:
                with lock:
                    if path == "/api/health":
                        ver, _ = store.load()
                        self._send_json(
                            HTTPStatus.OK,
                            {"ok": True, "backend": type(store).__name__, "mode": "local", "version": ver},
                        )
                        return
                    if path == "/api/view/source":
                        student_id = (qs.get("student_id") or ["ST04"])[0]
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": engine.get_source_view(student_id)})
                        return
                    if path == "/api/view/receiver":
                        student_id = (qs.get("student_id") or ["ST01"])[0]
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": engine.get_receiver_view(student_id)})
                        return
                    if path == "/api/view/monitor":
                        monitor_data = engine.get_monitor_view()
                        if active_gps_enabled:
                            monitor_data["gps_by_order"] = get_monitor_gps_summary(engine, active_gps_store)
                        else:
                            monitor_data["gps_by_order"] = {}
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": monitor_data})
                        return
                    if path == "/api/snapshot":
                        ver, _ = store.load()
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": {"version": ver, "snapshot": engine.to_snapshot()}})
                        return
                    if path == "/api/audit/verify":
                        ok, result = _call_engine_method("verify_audit_chain", "#2 (P1-CORE-2)")
                        if not ok:
                            self._send_json(HTTPStatus.NOT_IMPLEMENTED, result)
                            return
                        self._send_json(HTTPStatus.OK, {"ok": True, **result} if isinstance(result, dict) else {"ok": True, "data": result})
                        return
                    if path == "/api/demand-pulse":
                        ok, result = _call_engine_method("get_demand_pulse", "#2 (P1-CORE-2)")
                        pulse = result if ok else _compute_demand_pulse_fallback(engine)
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": pulse})
                        return
                    if path == "/api/gps/status":
                        if not active_gps_enabled:
                            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "GPS tracking is disabled.", "gps_enabled": False})
                            return
                        role = (qs.get("role") or ["receiver"])[0]
                        student_id = (qs.get("student_id") or [""])[0]
                        order_id = (qs.get("order_id") or [None])[0]
                        data = get_gps_status_for_student(
                            engine,
                            active_gps_store,
                            student_id=student_id,
                            role=role,
                            order_id=order_id,
                            real_gps_enabled=active_real_gps_enabled,
                            exact_mode=resolve_exact_mode((qs.get("exact") or [None])[0]),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": data})
                        return
            except RelayError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown route: {path}"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/")
            try:
                body = self._read_json_body()
                if path == "/api/demo/scenario":
                    with lock:
                        clear_gps_for_all_orders(engine, active_gps_store)
                    result = run_demo_scenario(engine, lock, str(body.get("scenario", "")))
                    with lock:
                        persist_locked()
                    self._send_json(HTTPStatus.OK, {"ok": True, "data": result})
                    return

                idem_header = (self.headers.get("Idempotency-Key") or "").strip()
                cache_key = (path, idem_header) if idem_header and path != "/api/reset" else None
                if cache_key is not None:
                    with lock:
                        cached = idempotency_cache.get(cache_key)
                    if cached is not None:
                        self._send_json(cached[0], cached[1], idempotent_replay=True)
                        return

                with lock:
                    if path == "/api/orders":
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
                        persist_locked()
                        self._send_cached_or_json(HTTPStatus.CREATED, {"ok": True, "order_id": order.order_id}, cache_key)
                        return

                    if path == "/api/orders/cancel":
                        order = engine.cancel_order_by_receiver(
                            receiver_id=body.get("receiver_id", ""),
                            order_id=body.get("order_id", ""),
                            reason=body.get("reason", ""),
                        )
                        clear_gps_for_order(active_gps_store, order.order_id)
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/source/status":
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
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "source_id": src.source_id, "active": src.active, "capacity": src.capacity})
                        return

                    if path == "/api/orders/accept":
                        order = engine.accept_order(
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "batch_id": order.batch_id, "status": order.status})
                        return

                    if path == "/api/orders/expected-bill":
                        order = engine.set_expected_bill_time(
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                            expected_bill_time=body.get("expected_bill_time", ""),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id})
                        return

                    if path == "/api/orders/bill":
                        order = engine.mark_billed(
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                            expected_delivery_time=body.get("expected_delivery_time", ""),
                            bill_ref=body.get("bill_ref", ""),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/orders/withdraw":
                        order = engine.withdraw_by_source(
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                            reason=body.get("reason", ""),
                        )
                        clear_gps_for_order(active_gps_store, order.order_id)
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/orders/delivering":
                        order = engine.mark_delivering(
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/orders/verify-otp":
                        order = engine.verify_otp_and_complete(
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                            otp=body.get("otp", ""),
                        )
                        clear_gps_for_order(active_gps_store, order.order_id)
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/orders/kitchen-delay":
                        order = engine.flag_kitchen_delay(
                            actor=body.get("actor", "CANTEEN"),
                            order_id=body.get("order_id", ""),
                            new_ready_time=body.get("new_ready_time", ""),
                            note=body.get("note", ""),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id})
                        return

                    if path == "/api/orders/report-issue":
                        order = engine.report_manual_review(
                            actor_id=body.get("actor_id", "TESTER"),
                            order_id=body.get("order_id", ""),
                            reason=body.get("reason", ""),
                        )
                        clear_gps_for_order(active_gps_store, order.order_id)
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/orders/resolve-review":
                        order = engine.resolve_manual_review(
                            order_id=body.get("order_id", ""),
                            outcome=body.get("outcome", ""),
                            resolution_note=body.get("resolution_note", ""),
                        )
                        if order.status in TERMINAL_CLEAR_STATES:
                            clear_gps_for_order(active_gps_store, order.order_id)
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/orders/rate":
                        stars = body.get("stars")
                        if isinstance(stars, str) and stars.isdigit():
                            stars = int(stars)
                        order = engine.submit_rating(
                            rater_id=body.get("rater_id", ""),
                            order_id=body.get("order_id", ""),
                            stars=stars,
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id})
                        return

                    if path == "/api/clock/advance":
                        minutes = body.get("minutes")
                        if isinstance(minutes, str) and minutes.isdigit():
                            minutes = int(minutes)
                        result = engine.advance_time(minutes)
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": result})
                        return

                    if path == "/api/clock/sync":
                        res = engine.sync_real_clock(body.get("time"))
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": res})
                        return

                    if path == "/api/clock/jump":
                        result = engine.jump_to_time(body.get("time", ""))
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": result})
                        return

                    if path == "/api/orders/dispatch":
                        ok, result = _call_engine_method(
                            "dispatch_order",
                            "#1 (P1-CORE-1)",
                            order_id=body.get("order_id", ""),
                        )
                        if not ok:
                            self._send_json(HTTPStatus.NOT_IMPLEMENTED, result)
                            return
                        persist_locked()
                        payload = result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status}
                        self._send_cached_or_json(HTTPStatus.OK, {"ok": True, **payload}, cache_key)
                        return

                    if path == "/api/orders/offer-respond":
                        ok, result = _call_engine_method(
                            "respond_to_offer",
                            "#1 (P1-CORE-1)",
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                            accept=bool(body.get("accept", False)),
                        )
                        if not ok:
                            self._send_json(HTTPStatus.NOT_IMPLEMENTED, result)
                            return
                        persist_locked()
                        payload = result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status}
                        self._send_cached_or_json(HTTPStatus.OK, {"ok": True, **payload}, cache_key)
                        return

                    if path == "/api/orders/cancel-request":
                        ok, result = _call_engine_method(
                            "request_mutual_cancel",
                            "#1 (P1-CORE-1)",
                            actor_id=body.get("actor_id", ""),
                            order_id=body.get("order_id", ""),
                            reason=body.get("reason", ""),
                        )
                        if not ok:
                            self._send_json(HTTPStatus.NOT_IMPLEMENTED, result)
                            return
                        persist_locked()
                        payload = result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status}
                        self._send_cached_or_json(HTTPStatus.OK, {"ok": True, **payload}, cache_key)
                        return

                    if path == "/api/orders/cancel-respond":
                        method_name = "respond_to_cancel_request" if hasattr(engine, "respond_to_cancel_request") else "respond_mutual_cancel"
                        ok, result = _call_engine_method(
                            method_name,
                            "#1 (P1-CORE-1)",
                            actor_id=body.get("actor_id", ""),
                            order_id=body.get("order_id", ""),
                            approve=bool(body.get("approve", False)),
                            note=body.get("note", ""),
                        )
                        if not ok:
                            self._send_json(HTTPStatus.NOT_IMPLEMENTED, result)
                            return
                        persist_locked()
                        payload = result if isinstance(result, dict) else {"order_id": result.order_id, "status": result.status}
                        if payload.get("status") in TERMINAL_CLEAR_STATES:
                            clear_gps_for_order(active_gps_store, payload.get("order_id"))
                        self._send_cached_or_json(HTTPStatus.OK, {"ok": True, **payload}, cache_key)
                        return

                    if path == "/api/orders/cancel-revert":
                        order = engine.revert_cancel_request(
                            actor_id=body.get("actor_id", ""),
                            order_id=body.get("order_id", ""),
                            note=body.get("note", ""),
                        )
                        persist_locked()
                        self._send_cached_or_json(
                            HTTPStatus.OK,
                            {"ok": True, "order_id": order.order_id, "status": order.status},
                            cache_key,
                        )
                        return

                    if path == "/api/orders/alive-ping":
                        order = engine.ping_santa_alive(
                            receiver_id=body.get("receiver_id", ""),
                            order_id=body.get("order_id", ""),
                        )
                        persist_locked()
                        self._send_cached_or_json(
                            HTTPStatus.OK,
                            {
                                "ok": True,
                                "order_id": order.order_id,
                                "status": order.status,
                                "alive_ping_at": order.alive_ping_at,
                                "alive_hard_deadline": order.alive_hard_deadline(),
                                "alive_hard_deadline_hhmm": order.to_dict()["alive_hard_deadline_hhmm"],
                            },
                            cache_key,
                        )
                        return

                    if path == "/api/orders/alive-ack":
                        order = engine.ack_santa_alive(
                            carrier_id=body.get("carrier_id", ""),
                            order_id=body.get("order_id", ""),
                        )
                        persist_locked()
                        self._send_cached_or_json(
                            HTTPStatus.OK,
                            {
                                "ok": True,
                                "order_id": order.order_id,
                                "status": order.status,
                                "alive_ack_at": order.alive_ack_at,
                                "alive_hard_deadline": order.alive_hard_deadline(),
                                "alive_hard_deadline_hhmm": order.to_dict()["alive_hard_deadline_hhmm"],
                            },
                            cache_key,
                        )
                        return

                    if path == "/api/orders/cancel-rate":
                        penalty_points = body.get("penalty_points")
                        if isinstance(penalty_points, str) and penalty_points.isdigit():
                            penalty_points = int(penalty_points)
                        order = engine.submit_cancel_penalty_rating(
                            rater_id=body.get("rater_id", ""),
                            order_id=body.get("order_id", ""),
                            penalty_points=penalty_points,
                            note=body.get("note", ""),
                        )
                        persist_locked()
                        self._send_cached_or_json(
                            HTTPStatus.OK,
                            {"ok": True, "order_id": order.order_id, "status": order.status},
                            cache_key,
                        )
                        return

                    if path == "/api/orders/chat":
                        ok, result = _call_engine_method(
                            "send_chat_message",
                            "#2 (P1-CORE-2)",
                            sender_id=body.get("sender_id", ""),
                            order_id=body.get("order_id", ""),
                            text=body.get("text", ""),
                        )
                        if not ok:
                            self._send_json(HTTPStatus.NOT_IMPLEMENTED, result)
                            return
                        persist_locked()
                        payload = result if isinstance(result, dict) else {"data": result}
                        self._send_cached_or_json(HTTPStatus.OK, {"ok": True, **payload}, cache_key)
                        return

                    if path == "/api/auth/login":
                        account = engine.register_or_login(
                            username=body.get("username", ""),
                            password=body.get("password", ""),
                            mode=body.get("mode", "login"),
                            display_name=body.get("display_name", ""),
                            contact_number=body.get("contact_number", ""),
                            default_address=body.get("default_address", ""),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "account": account})
                        return

                    if path == "/api/auth/guest":
                        account = engine.login_guest(
                            name=body.get("name", ""),
                            contact_number=body.get("contact_number", ""),
                            default_address=body.get("default_address", ""),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "account": account})
                        return

                    if path == "/api/profile/update":
                        account = engine.update_profile(
                            student_id=body.get("student_id", ""),
                            display_name=body.get("display_name"),
                            contact_number=body.get("contact_number"),
                            default_address=body.get("default_address"),
                        )
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "account": account})
                        return

                    if path == "/api/gps/update":
                        if not active_gps_enabled:
                            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "GPS tracking is disabled.", "gps_enabled": False})
                            return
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
                            exact_mode=resolve_exact_mode(body.get("exact")),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": radar})
                        return

                    if path == "/api/gps/stop":
                        if not active_gps_enabled:
                            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "GPS tracking is disabled.", "gps_enabled": False})
                            return
                        radar = stop_gps_sharing(
                            engine,
                            active_gps_store,
                            student_id=body.get("student_id", ""),
                            order_id=body.get("order_id", ""),
                            role=body.get("role", ""),
                            real_gps_enabled=active_real_gps_enabled,
                            exact_mode=resolve_exact_mode(body.get("exact")),
                        )
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": radar})
                        return

                    if path == "/api/reset":
                        clear_gps_for_all_orders(engine, active_gps_store)
                        engine.reset()
                        store.clear()
                        idempotency_cache.clear()
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": {"now_hhmm": engine.get_monitor_view()["now_hhmm"]}})
                        return
            except RelayError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:  # pragma: no cover - defensive boundary
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": f"Server error: {exc}"})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown route: {path}"})

    return FoodRelayHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    engine: RelayEngine | None = None,
    store: StateStore | None = None,
    gps_store: GpsStore | None = None,
    gps_enabled: bool | None = None,
    real_gps_enabled: bool | None = None,
    gps_exact_test: bool | None = None,
) -> ThreadingHTTPServer:
    shared_engine = engine if engine is not None else RelayEngine()
    shared_store = store if store is not None else InMemoryStore()
    shared_gps_store = gps_store if gps_store is not None else InMemoryGpsStore()
    if real_gps_enabled is None:
        if os.environ.get("FOODRELAY_ALLOW_REAL_GPS", "").strip():
            resolved_real_gps = parse_env_bool("FOODRELAY_ALLOW_REAL_GPS", False)
        else:
            resolved_real_gps = host in {"127.0.0.1", "localhost", "::1"}
    else:
        resolved_real_gps = bool(real_gps_enabled)
    ver, _ = shared_store.load()
    shared_store.save(shared_engine.to_snapshot(), expected_version=ver)
    shared_lock = threading.Lock()
    handler = make_handler(
        shared_engine,
        shared_lock,
        shared_store,
        gps_store=shared_gps_store,
        gps_enabled=gps_enabled,
        real_gps_enabled=resolved_real_gps,
        gps_exact_test=gps_exact_test,
    )
    return ThreadingHTTPServer((host, port), handler)


def main() -> None:
    host, port = "127.0.0.1", 8000
    server = create_server(host, port)
    print(f"FoodRelay M2 Simulator running at http://{host}:{port}")
    print(f"  Hub:      http://{host}:{port}/")
    print(f"  Source:   http://{host}:{port}/source")
    print(f"  Receiver: http://{host}:{port}/receiver")
    print(f"  Monitor:  http://{host}:{port}/monitor")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
