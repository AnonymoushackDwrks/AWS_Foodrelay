"""End-to-end live verification against deployed FoodRelay AWS stack.

Tests both CloudFront (WebUrl: pages + static assets + same-origin /api/*) and
API Gateway directly (ApiUrl: CORS, DynamoDBStore health, full lifecycle,
cancel-revert, cancel-rate, demo scenarios, blocked-attempt audit persistence,
idempotency replay, SHA-256 hash-chain verify, and a real parallel HTTP
double-accept race).
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.error
import urllib.request
import uuid
from typing import Any


def http_req(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
) -> tuple[int, dict[str, str], str]:
    req_headers = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, resp_headers, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        resp_headers = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, resp_headers, exc.read().decode("utf-8")


def assert_eq(actual: Any, expected: Any, label: str) -> None:
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def verify(web_url: str, api_url: str) -> None:
    web = web_url.rstrip("/")
    api = api_url.rstrip("/")

    print("1. Checking hosted AWS HTTPS pages & static assets (0 local server)...")
    for route, needle in [
        ("/", "FoodRelay"),
        ("/source", "Source (S)"),
        ("/receiver", "Receiver (R)"),
        ("/monitor", "Interaction Monitor"),
        ("/static/styles.css", "body"),
        ("/static/app.js", "updateBackendFromResponse"),
        ("/static/map.js", "campusLandmarks"),
    ]:
        status, _, body = http_req("GET", f"{web}{route}")
        assert_eq(status, 200, f"GET {web}{route}")
        if needle not in body:
            raise AssertionError(f"GET {web}{route} missing expected content {needle!r}")
    print("   OK: All 7 web routes & static assets served via HTTPS AWS.")

    print("2. Checking /api/health on hosted HTTPS URL & API Gateway...")
    for label, base in [("WebUrl", web), ("ApiGateway", api)]:
        status, _, body = http_req("GET", f"{base}/api/health")
        assert_eq(status, 200, f"{label} /api/health")
        health = json.loads(body)
        assert_eq(health.get("backend"), "DynamoDBStore", f"{label} backend")
        assert_eq(health.get("mode"), "aws", f"{label} mode")
    print("   OK: Both endpoints wired to DynamoDBStore (mode=aws).")

    print("3. Checking CORS OPTIONS preflight on direct API Gateway...")
    status, hdrs, _ = http_req(
        "OPTIONS",
        f"{api}/api/orders",
        headers={
            "Origin": "https://example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,idempotency-key",
        },
    )
    assert_eq(status, 204, "OPTIONS /api/orders")
    assert_eq(hdrs.get("access-control-allow-origin"), "*", "CORS ACAO")
    print("   OK: CORS preflight passed.")

    print("4. Checking reset + full lifecycle via CloudFront same-origin /api/*...")
    status, _, body = http_req("POST", f"{web}/api/reset", {})
    assert_eq(status, 200, "POST /api/reset")

    idem_key = f"verify-{uuid.uuid4().hex}"
    order_payload = {
        "receiver_id": "ST01",
        "food": "AWS Pasta",
        "location": "H3 Gate",
        "earliest_delivery": "20:05",
        "latest_delivery": "20:25",
        "contact_number": "9111111111",
    }
    status1, hdrs1, body1 = http_req("POST", f"{web}/api/orders", order_payload, {"Idempotency-Key": idem_key})
    assert_eq(status1, 201, "POST /api/orders #1")
    oid = json.loads(body1)["order_id"]

    status2, hdrs2, body2 = http_req("POST", f"{web}/api/orders", order_payload, {"Idempotency-Key": idem_key})
    assert_eq(status2, 201, "POST /api/orders #2 (replay)")
    assert_eq(json.loads(body2)["order_id"], oid, "Idempotent order_id")
    assert_eq(hdrs2.get("x-idempotent-replay"), "true", "X-Idempotent-Replay header")
    print(f"   OK: Idempotent order {oid} created & replayed safely.")

    status, _, _ = http_req(
        "POST",
        f"{web}/api/source/status",
        {
            "student_id": "ST04",
            "active": True,
            "contact_number": "9444444444",
            "approx_leave_time": "20:00",
            "destination": "H3 Gate",
        },
    )
    assert_eq(status, 200, "POST /api/source/status")

    # Contacts hidden before accept
    _, _, s_raw = http_req("GET", f"{web}/api/view/source?student_id=ST04")
    s_view = json.loads(s_raw)["data"]
    assert_eq(s_view["open_orders"][0]["receiver_contact"], None, "Hidden receiver contact before accept")

    # Accept -> OTP visible ONLY to receiver
    status, _, _ = http_req("POST", f"{web}/api/orders/accept", {"student_id": "ST04", "order_id": oid})
    assert_eq(status, 200, "POST /api/orders/accept")
    _, _, r_raw = http_req("GET", f"{web}/api/view/receiver?student_id=ST01")
    _, _, s_raw = http_req("GET", f"{web}/api/view/source?student_id=ST04")
    r_order = json.loads(r_raw)["data"]["my_orders"][0]
    s_order = json.loads(s_raw)["data"]["my_carrier_orders"][0]
    if not r_order.get("otp"):
        raise AssertionError("Receiver OTP missing after accept")
    assert_eq(s_order.get("otp"), None, "Source OTP must stay hidden")

    # Chat unlocked after accept
    status, _, _ = http_req(
        "POST",
        f"{web}/api/orders/chat",
        {"sender_id": "ST01", "order_id": oid, "text": "At H3 Gate!"},
    )
    assert_eq(status, 200, "POST /api/orders/chat")

    # Bill -> unilateral cancel blocked AND logged in DynamoDB audit events
    status, _, _ = http_req(
        "POST",
        f"{web}/api/orders/bill",
        {"student_id": "ST04", "order_id": oid, "expected_delivery_time": "20:20", "bill_ref": "AWS-42"},
    )
    assert_eq(status, 200, "POST /api/orders/bill")

    status, _, err_body = http_req("POST", f"{web}/api/orders/cancel", {"receiver_id": "ST01", "order_id": oid})
    assert_eq(status, 400, "Blocked unilateral cancel after billing")
    if "billing" not in json.loads(err_body)["error"].lower():
        raise AssertionError(f"Unexpected cancel error: {err_body}")

    _, _, m_raw = http_req("GET", f"{web}/api/view/monitor")
    events = json.loads(m_raw)["data"]["events"]
    if not any(ev["action"] == "R_CANCEL" and not ev["ok"] for ev in events):
        raise AssertionError("Blocked R_CANCEL event was NOT persisted in DynamoDB audit timeline!")
    print("   OK: Blocked cancel audit event persisted in DynamoDB.")

    # Mutual cancel request -> revert -> request -> approve -> cancel penalty rate
    status, _, _ = http_req(
        "POST",
        f"{web}/api/orders/cancel-request",
        {"actor_id": "ST01", "order_id": oid, "reason": "Wrong item"},
    )
    assert_eq(status, 200, "POST /api/orders/cancel-request")

    status, _, rev_body = http_req(
        "POST",
        f"{web}/api/orders/cancel-revert",
        {"actor_id": "ST01", "order_id": oid, "note": "Keep order"},
    )
    assert_eq(status, 200, "POST /api/orders/cancel-revert")
    assert_eq(json.loads(rev_body)["status"], "BILLED", "Reverted order back to BILLED")

    status, _, _ = http_req(
        "POST",
        f"{web}/api/orders/cancel-request",
        {"actor_id": "ST01", "order_id": oid, "reason": "Leaving campus"},
    )
    assert_eq(status, 200, "POST /api/orders/cancel-request #2")

    status, _, app_body = http_req(
        "POST",
        f"{web}/api/orders/cancel-respond",
        {"actor_id": "ST04", "order_id": oid, "approve": True, "note": "OK"},
    )
    assert_eq(status, 200, "POST /api/orders/cancel-respond")
    assert_eq(json.loads(app_body)["status"], "CANCELLED_MUTUAL", "Mutual cancel status")

    status, _, _ = http_req(
        "POST",
        f"{web}/api/orders/cancel-rate",
        {"rater_id": "ST04", "order_id": oid, "penalty_points": 5, "note": "Late cancel"},
    )
    assert_eq(status, 200, "POST /api/orders/cancel-rate")
    print("   OK: cancel-request -> cancel-revert -> approve -> cancel-rate all passed on AWS.")

    print("5. Checking /api/demo/scenario & /api/audit/verify...")
    status, _, scen_body = http_req("POST", f"{web}/api/demo/scenario", {"scenario": "billing_lock"})
    assert_eq(status, 200, "POST /api/demo/scenario (billing_lock)")
    if "billed" not in json.loads(scen_body)["data"]["message"].lower():
        raise AssertionError(f"Unexpected scenario response: {scen_body}")

    status, _, audit_body = http_req("GET", f"{web}/api/audit/verify")
    assert_eq(status, 200, "GET /api/audit/verify")
    audit = json.loads(audit_body)
    assert_eq(audit.get("valid"), True, "Audit chain valid")
    print(f"   OK: Audit chain valid ({audit.get('entries')} entries, head={str(audit.get('head_hash'))[:12]}...).")

    print("6. Running REAL parallel HTTP double-accept race against live DynamoDB...")
    assert_eq(http_req("POST", f"{web}/api/reset", {})[0], 200, "Reset before race")
    st, _, obody = http_req("POST", f"{web}/api/orders", order_payload)
    assert_eq(st, 201, "Create race order")
    race_oid = json.loads(obody)["order_id"]
    for sid, phone in [("ST04", "9444444444"), ("ST05", "9555555555")]:
        st, _, _ = http_req(
            "POST",
            f"{web}/api/source/status",
            {"student_id": sid, "active": True, "contact_number": phone, "destination": "H3 Gate"},
        )
        assert_eq(st, 200, f"Activate {sid}")

    barrier = threading.Barrier(2)
    results: list[tuple[str, int, str]] = []
    rlock = threading.Lock()

    def race(sid: str) -> None:
        barrier.wait()
        code, _, txt = http_req(
            "POST",
            f"{api}/api/orders/accept",
            {"student_id": sid, "order_id": race_oid},
        )
        with rlock:
            results.append((sid, code, txt))

    t1 = threading.Thread(target=race, args=("ST04",))
    t2 = threading.Thread(target=race, args=("ST05",))
    t1.start()
    t2.start()
    t1.join(timeout=20)
    t2.join(timeout=20)

    winners = [r for r in results if r[1] == 200]
    blocked = [r for r in results if r[1] in (400, 409)]
    if len(winners) != 1 or len(blocked) != 1:
        raise AssertionError(f"Expected 1 winner + 1 blocked (400/409), got: {results}")
    print(f"   OK: Real live race passed! Winner={winners[0][0]} (200), Blocked={blocked[0][0]} ({blocked[0][1]}).")

    # Leave session clean for user testing
    assert_eq(http_req("POST", f"{web}/api/reset", {})[0], 200, "Final reset")
    print("\nALL LIVE AWS VERIFICATION CHECKS PASSED!")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--web-url", required=True)
    parser.add_argument("--api-url", required=True)
    args = parser.parse_args()
    verify(args.web_url, args.api_url)


if __name__ == "__main__":
    main()
