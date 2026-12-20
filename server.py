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
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from relay import DEFAULT_CANTEEN, DEFAULT_CAPACITY, RelayEngine, RelayError
from store import InMemoryStore, StateStore

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

PAGE_ROUTES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/source": "source.html",
    "/receiver": "receiver.html",
    "/monitor": "monitor.html",
}


def run_demo_scenario(engine: RelayEngine, lock: threading.Lock, name: str) -> dict[str, Any]:
    """One-click repeatable scenario runner for instant testing & demo playback."""
    if name == "batch_3r_1s":
        with lock:
            engine.reset()
            o1 = engine.create_order("ST01", "Pasta", "H3 Gate", "20:05", "20:25", "9000000001")
            o2 = engine.create_order("ST02", "Juice", "H3 Gate", "20:05", "20:25", "9000000002")
            o3 = engine.create_order("ST03", "Sandwich", "H3 Gate", "20:05", "20:25", "9000000003")
            engine.set_source_status("ST04", True, "9000000004", approx_leave_time="20:00", destination="H3 Gate", walk_minutes=10, capacity=1)
            engine.accept_order("ST04", o1.order_id)
            return {"message": f"1R-1S mode on main: ST04 accepted {o1.order_id} ({o2.order_id}, {o3.order_id} stay OPEN). Full 3R-1S batching is on feat/batching-3r-1s."}

    if name == "buffer_timeout":
        with lock:
            engine.reset()
            o1 = engine.create_order("ST01", "Dosa", "Library", "20:05", "20:30", "9000000001")
            engine.set_source_status("ST04", True, "9000000004", approx_leave_time="20:00", destination="Library", capacity=1)
            engine.accept_order("ST04", o1.order_id)
            engine.advance_time(5)
            return {"message": f"5-min buffer expired: {o1.order_id} reopened and ST04 honor score dropped to {engine.students['ST04'].honor_score()}%."}

    if name == "billing_lock":
        with lock:
            engine.reset()
            o1 = engine.create_order("ST01", "Maggi", "AB1", "20:05", "20:25", "9000000001")
            engine.set_source_status("ST04", True, "9000000004", approx_leave_time="20:00", destination="AB1", capacity=1)
            engine.accept_order("ST04", o1.order_id)
            engine.mark_billed("ST04", o1.order_id, "20:15", bill_ref="DEMO-101")
            blocked = []
            try:
                engine.cancel_order_by_receiver("ST01", o1.order_id)
            except RelayError:
                blocked.append("R")
            try:
                engine.withdraw_by_source("ST04", o1.order_id)
            except RelayError:
                blocked.append("S")
            return {"message": f"{o1.order_id} billed! Cancel blocked for: {', '.join(blocked)}."}

    if name == "race_accept":
        with lock:
            engine.reset()
            o1 = engine.create_order("ST01", "Roll", "H4", "20:05", "20:25", "9000000001")
            engine.set_source_status("ST04", True, "9000000004", approx_leave_time="20:00", destination="H4", capacity=1)
            engine.set_source_status("ST05", True, "9000000005", approx_leave_time="20:00", destination="H4", capacity=1)
            oid = o1.order_id

        barrier = threading.Barrier(2)
        results: list[dict[str, Any]] = []
        res_lock = threading.Lock()

        def try_accept(sid: str) -> None:
            barrier.wait()
            with lock:
                try:
                    engine.accept_order(sid, oid)
                    outcome = {"student_id": sid, "won": True, "detail": f"{sid} won atomic accept"}
                except RelayError as exc:
                    outcome = {"student_id": sid, "won": False, "detail": str(exc)}
            with res_lock:
                results.append(outcome)

        t1 = threading.Thread(target=try_accept, args=("ST04",))
        t2 = threading.Thread(target=try_accept, args=("ST05",))
        t1.start()
        t2.start()
        t1.join(timeout=2)
        t2.join(timeout=2)

        winners = [r["student_id"] for r in results if r["won"]]
        return {
            "message": f"Simultaneous accept race on {oid}: {len(winners)} winner ({winners[0] if winners else 'none'}), 1 safely blocked.",
            "race_results": results,
        }

    raise RelayError(f"Unknown demo scenario '{name}'.")


def _compute_demand_pulse_fallback(engine: RelayEngine) -> list[dict[str, Any]]:
    """Read-only anonymous Demand Pulse fallback before P1-CORE-2 (#2) merges."""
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
            full_batches = count // 3
            potential_points = count * 10 + full_batches * 5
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


def make_handler(engine: RelayEngine, lock: threading.Lock, store: StateStore):
    idempotency_cache: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}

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
                    if path == "/api/view/source":
                        student_id = (qs.get("student_id") or ["ST04"])[0]
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": engine.get_source_view(student_id)})
                        return
                    if path == "/api/view/receiver":
                        student_id = (qs.get("student_id") or ["ST01"])[0]
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": engine.get_receiver_view(student_id)})
                        return
                    if path == "/api/view/monitor":
                        self._send_json(HTTPStatus.OK, {"ok": True, "data": engine.get_monitor_view()})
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
                        persist_locked()
                        self._send_json(HTTPStatus.OK, {"ok": True, "order_id": order.order_id, "status": order.status})
                        return

                    if path == "/api/orders/resolve-review":
                        order = engine.resolve_manual_review(
                            order_id=body.get("order_id", ""),
                            outcome=body.get("outcome", ""),
                            resolution_note=body.get("resolution_note", ""),
                        )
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

                    if path == "/api/reset":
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
) -> ThreadingHTTPServer:
    shared_engine = engine if engine is not None else RelayEngine()
    shared_store = store if store is not None else InMemoryStore()
    ver, _ = shared_store.load()
    shared_store.save(shared_engine.to_snapshot(), expected_version=ver)
    shared_lock = threading.Lock()
    handler = make_handler(shared_engine, shared_lock, shared_store)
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
