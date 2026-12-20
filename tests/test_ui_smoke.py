"""Run simulator page scripts against isolated API responses and a DOM fixture."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

SOURCE_FIXTURE = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const page = process.argv[2];
const markup = fs.readFileSync(`web/${page}.html`, "utf8");
function makeElement(tagName) {
  return {
    tagName: tagName.toUpperCase(),
    dataset: {},
    textContent: "",
    innerHTML: "",
    handlers: {},
    children: [],
    style: {},
    open: false,
    value: "",
    scrollTop: 0,
    scrollHeight: 0,
    clientHeight: 80,
    addEventListener(event, handler) {
      const previous = this.handlers[event];
      this.handlers[event] = previous
        ? (...args) => { previous(...args); return handler(...args); } : handler;
    },
    dispatchEvent(event) { return this.handlers[event.type]?.(event); },
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) {
      this.innerHTML = "";
      this.children = children;
      this.scrollHeight = children.length * 40;
    },
    querySelectorAll() { return []; },
    focus() { document.activeElement = this; },
    contains(element) { return this.children.includes(element); },
    showModal() { this.open = true; },
    close() { this.open = false; },
    requestSubmit() { return this.handlers.submit({ preventDefault() {} }); },
  };
}
const elements = new Map(Array.from(markup.matchAll(/<([\w-]+)[^>]*\bid="([^"]+)"/g),
  ([, tagName, id]) => [id, makeElement(tagName)]));
const el = (id) => elements.get(id);
const document = {
  getElementById: el, createElement: makeElement, activeElement: null, querySelectorAll() { return []; },
};
const requests = [];
const pulseRequests = [];
let nowMs = 0;
const student = page === "source" ? "ST04" : "ST01";
const location = new URL(`http://localhost/${page}?student=${student}`);
const context = vm.createContext({
  document,
  window: { location },
  history: { replaceState() {} },
  URL, URLSearchParams, AbortController,
  Event: class Event { constructor(type) { this.type = type; } },
  Date: { now: () => nowMs },
  confirm() { return true; },
  setInterval(tick) { context.tick = tick; },
  setTimeout() {}, clearTimeout() {},
  fetch(url, options) {
    if (url === "/api/demand-pulse" && process.argv[3] !== "pulse") {
      return Promise.resolve({ ok: false, status: 404 });
    }
    const queue = url === "/api/demand-pulse" ? pulseRequests : requests;
    return new Promise((resolve, reject) => queue.push({ url, options, resolve, reject }));
  },
});
const run = (script) => vm.runInContext(script, context);
const flush = () => new Promise(setImmediate);

function request(url, payload) {
  const next = (url === "/api/demand-pulse" ? pulseRequests : requests).shift();
  assert.ok(next, "Expected a browser request");
  assert.equal(next.url, url);
  if (payload) {
    assert.equal(next.options.method, "POST");
    assert.deepEqual(JSON.parse(next.options.body), payload);
  }
  return next;
}

function reply(next, body, status = 200) {
  next.resolve({
    ok: status >= 200 && status < 300, status,
    json: async () => body,
  });
}

function view(overrides = {}) {
  return { ok: true, data: {
    now: 1190,
    now_hhmm: "19:50",
    students: [],
    me: {},
    active_source: { source_id: "S1", capacity: 3, remaining_capacity: 3 },
    open_orders: [],
    my_carrier_orders: [],
    my_orders: [],
    active_sources: [],
    sources: [],
    batches: [],
    orders: [],
    events: [],
    rewards_ledger: [],
    ...overrides,
  } };
}

const sourceView = "/api/view/source?student_id=ST04";
const participantView = `/api/view/${page}?student_id=${student}`;
const ordersList = el(page === "source" ? "myCarrierOrders" : "myOrdersList");
const offerResponse = "/api/orders/offer-respond";
const monitorView = "/api/view/monitor";
const verifyPath = "/api/audit/verify";
const pulsePath = "/api/demand-pulse";
const order = {
  order_id: "O1",
  food: "Pasta",
  canteen: "Main Canteen",
  location: "H3 Gate",
  batch_compatible: true,
};
const coreOffer = {
  ...order,
  status: "OFFERED",
  offered_to_carrier_id: "ST04",
  offered_to_source_id: "S1",
  offered_at: 1190,
  offer_deadline: 1192,
  offer_deadline_hhmm: "19:52",
  receiver_contact: null,
  carrier_contact: null,
  otp: null,
  carrier_id: null,
  can_cancel: true,
};

function offerClick(orderId, response, key = run(`currentOffers.get(${JSON.stringify(orderId)})?.key`)) {
  return el("offerList").handlers.click({ target: { closest: () => ({
    dataset: { offerOrder: orderId, offerKey: key, offerResponse: response },
  }) } });
}

function offerCard(orderId) {
  return el("offerList").innerHTML.split("</article>").find((card) =>
    card.includes(`data-offer-card="${orderId}"`)) || "";
}

if (page === "receiver") {
  ordersList.querySelectorAll = (selector) => {
    if (selector !== "[data-cancel-order]") return [];
    for (const button of ordersList.cancelButtons || []) button.isConnected = false;
    ordersList.cancelButtons = Array.from(ordersList.innerHTML.matchAll(/data-cancel-order="([^"]+)"( disabled)?/g),
      ([, orderId, disabled]) => ({
        ...makeElement("button"), dataset: { cancelOrder: orderId }, isConnected: true, disabled: Boolean(disabled),
      }));
    return ordersList.cancelButtons;
  };
}

function billedView(status, fields = {}) {
  const assignedOrder = { ...order, status, receiver_id: "ST01", carrier_id: "ST04", ...fields };
  return view({ [page === "source" ? "my_carrier_orders" : "my_orders"]: [assignedOrder] });
}

function cancellationAction(action) {
  ordersList.handlers.click({ target: { closest: () => ({
    dataset: { cancellationAction: action, cancellationOrder: "O1" },
  }) } });
}

function submitCancellation() {
  return el("cancellationForm").handlers.submit({ preventDefault() {} });
}

function openChat() {
  ordersList.handlers.click({ target: { closest: (selector) => selector === "[data-open-chat]"
    ? { dataset: { openChat: "O1" } } : null } });
}

function chatDraft(text) {
  const input = el("chatInput");
  input.value = text;
  input.handlers.input();
}

const peer = page === "source" ? "ST01" : "ST04";
const chatMessage = { sender_id: peer, text: "Meet at H3 Gate", sent_at_hhmm: "19:52" };

async function showOffer() {
  reply(request(sourceView), view({ offered_orders: [coreOffer] }));
  await flush();
  assert.equal(el("offerBanner").hidden, false);
}

run(fs.readFileSync("web/app.js", "utf8"));
run(markup.match(/<script>([\s\S]*?)<\/script>/)[1]);
"""


@unittest.skipUnless(NODE, "Node.js is required for frontend script smoke tests")
class TestSourceUiSmoke(unittest.TestCase):
    def exercise_page(self, scenario, page="source", *, pulse=False):
        program = SOURCE_FIXTURE + "\n(async () => {\n" + scenario + r"""
})().then(() => console.log("SOURCE_UI_SMOKE_OK")).catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
"""
        result = subprocess.run(
            [NODE, "-", page, "pulse" if pulse else ""],
            input=program, text=True, encoding="utf-8", capture_output=True,
            cwd=ROOT, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SOURCE_UI_SMOKE_OK", result.stdout)

    def test_legacy_view_and_api_envelopes(self):
        self.exercise_page(r"""
  reply(request(sourceView), view({ open_orders: [{ ...order, status: "OPEN" }] }));
  await flush();
  assert.equal(el("offerBanner").hidden, true);
  assert.match(el("openOrdersList").innerHTML, /Accept Order/);

  const get = run('apiGet("/legacy-get")');
  reply(request("/legacy-get"), { ok: true, data: 42 });
  assert.equal(await get, 42);

  const post = run('apiPost("/legacy-post", { count: 1 })');
  reply(request("/legacy-post", { count: 1 }), { ok: true, batch_id: "B1" });
  assert.equal((await post).batch_id, "B1");

  const phaseOneGet = run('phaseOneRequest("/phase-one")');
  reply(request("/phase-one"), [{ order_id: "O1" }]);
  assert.deepEqual(await phaseOneGet, [{ order_id: "O1" }]);
""")

    def test_accept_is_sent_once_and_waits_for_server_view(self):
        self.exercise_page(r"""
  reply(request(sourceView), view({
    offered_orders: [coreOffer],
    open_orders: [{ ...order, status: "OPEN" }],
  }));
  await flush();
  assert.equal(el("offerBanner").hidden, false);
  assert.match(offerCard("O1"), /O1 · Pasta · Main Canteen → H3 Gate/);
  assert.match(offerCard("O1"), /19:52/);
  assert.doesNotMatch(el("openOrdersList").innerHTML, /data-accept-order/);

  const accept = offerClick("O1", "accept");
  await offerClick("O1", "decline");
  assert.match(offerCard("O1"), /data-offer-response="accept" disabled/);
  assert.match(offerCard("O1"), /data-offer-response="decline" disabled/);
  const post = request(offerResponse, { student_id: "ST04", order_id: "O1", accept: true });
  assert.equal(requests.length, 0);
  context.tick();
  const oldPoll = request(sourceView);
  reply(post, { ok: true, status: "ACCEPTED" });
  await accept;
  assert.equal(oldPoll.options.signal.aborted, true);
  assert.equal(el("offerBanner").hidden, false);
  const refresh = request(sourceView);
  reply(refresh, view());
  await flush();
  reply(oldPoll, view({ offered_orders: [coreOffer] }));
  await flush();
  assert.equal(el("offerBanner").hidden, true);
""")

    def test_decline_waits_for_redispatch_from_server(self):
        self.exercise_page(r"""
  await showOffer();
  const decline = offerClick("O1", "decline");
  reply(request(offerResponse, { student_id: "ST04", order_id: "O1", accept: false }),
    { ok: true, status: "OFFERED" });
  await decline;
  reply(request(sourceView), view({ offered_orders: [coreOffer] }));
  await flush();
  assert.match(offerCard("O1"), /data-offer-response="decline" disabled/);
  await offerClick("O1", "accept");
  assert.equal(requests.length, 0);
  context.tick();
  reply(request(sourceView), view({ offered_orders: [{ ...coreOffer, offered_to_carrier_id: "ST05" }] }));
  await flush();
  assert.equal(el("offerBanner").hidden, true);
""")

    def test_missing_route_and_unwired_core_keep_legacy_requests_available(self):
        for status in (404, 501):
            with self.subTest(status=status):
                self.exercise_page(r"""
  const nextView = view({
    offered_orders: [coreOffer],
    open_orders: [{ ...order, order_id: "O2", status: "OPEN" }],
  });
  reply(request(sourceView), nextView);
  await flush();
  const accept = offerClick("O1", "accept");
  request(offerResponse, { student_id: "ST04", order_id: "O1", accept: true }).resolve({
    status: STATUS_CODE, ok: false,
    json() { throw new Error("This response contains no JSON"); },
  });
  await accept;
  reply(request(sourceView), nextView);
  await flush();
  assert.match(offerCard("O1"), /unavailable/);
  assert.match(offerCard("O1"), /data-offer-response="accept" disabled/);
  assert.match(el("openOrdersList").innerHTML, /data-accept-order="O2"/);
""".replace("STATUS_CODE", str(status)))

    def test_rejected_response_is_visible_and_can_be_retried(self):
        self.exercise_page(r"""
  await showOffer();
  const accept = offerClick("O1", "accept");
  reply(request(offerResponse, { student_id: "ST04", order_id: "O1", accept: true }),
    { ok: false, error: "Offer could not be accepted." }, 409);
  await accept;
  reply(request(sourceView), view({ offered_orders: [coreOffer] }));
  await flush();
  assert.match(offerCard("O1"), /Offer could not be accepted\./);
  assert.doesNotMatch(offerCard("O1"), /data-offer-response="accept" disabled/);
""")

    def test_student_switch_discards_late_source_view(self):
        self.exercise_page(r"""
  const previous = request(sourceView);
  context.tick();
  assert.equal(requests.length, 0);
  run('selectStudent("ST05")');
  assert.equal(previous.options.signal.aborted, true);
  reply(request("/api/view/source?student_id=ST05"), view({ now_hhmm: "19:51" }));
  await flush();
  reply(previous, view({ offered_orders: [coreOffer] }));
  await flush();
  assert.equal(el("offerBanner").hidden, true);
  assert.equal(el("clockChip").textContent, "19:51");
""")

    def test_server_clock_disables_actions_at_deadline_without_redispatching(self):
        self.exercise_page(r"""
  await showOffer();
  context.tick();
  reply(request(sourceView), view({ now: 1192, offered_orders: [coreOffer] }));
  await flush();
  assert.equal(el("offerBanner").hidden, false);
  assert.match(offerCard("O1"), /Waiting for the server/);
  assert.match(offerCard("O1"), /data-offer-response="accept" disabled/);
  assert.match(offerCard("O1"), /data-offer-response="decline" disabled/);
  await offerClick("O1", "accept");
  assert.equal(requests.length, 0);
""")

    def test_source_can_respond_to_multiple_core_offers_independently(self):
        self.exercise_page(r"""
  const second = { ...coreOffer, order_id: "O2", food: "Juice", offer_deadline: 1193,
    offer_deadline_hhmm: "19:53" };
  reply(request(sourceView), view({ offered_orders: [
    coreOffer, second, { ...coreOffer, order_id: "PRIVATE", offered_to_carrier_id: "ST05" },
  ] }));
  await flush();
  assert.match(offerCard("O1"), /19:52/);
  assert.match(offerCard("O2"), /19:53/);
  assert.doesNotMatch(el("offerList").innerHTML, /PRIVATE/);
  const oldKey = run('currentOffers.get("O2").key');
  const first = offerClick("O1", "accept");
  const firstWrite = request(offerResponse, { student_id: "ST04", order_id: "O1", accept: true });
  assert.match(offerCard("O1"), /data-offer-response="accept" disabled/);
  assert.doesNotMatch(offerCard("O2"), / disabled/);
  const decline = offerClick("O2", "decline");
  const secondWrite = request(offerResponse, { student_id: "ST04", order_id: "O2", accept: false });
  reply(firstWrite, { ok: true, order_id: "O1", status: "ACCEPTED" });
  await first;
  reply(request(sourceView), view({ offered_orders: [second] }));
  await flush();
  assert.equal(offerCard("O1"), "");
  assert.match(offerCard("O2"), /Sending your response/);
  reply(secondWrite, { ok: true, order_id: "O2", status: "OFFERED" });
  await decline;
  reply(request(sourceView), view({ offered_orders: [{
    ...second, offered_to_source_id: "S2", offered_at: 1191,
  }] }));
  await flush();
  assert.doesNotMatch(offerCard("O2"), / disabled/);
  await offerClick("O2", "accept", oldKey);
  assert.equal(requests.length, 0, "A detached old offer cannot respond to the new offer");
""")

    def test_offers_array_takes_precedence_over_the_provisional_single_offer(self):
        self.exercise_page(r"""
  const legacy = { ...order, status: "OFFERED", offered_to: "ST04", offer_deadline: 1192 };
  reply(request(sourceView), view({ incoming_offer: legacy }));
  await flush();
  assert.match(offerCard("O1"), /19:52/);
  context.tick();
  reply(request(sourceView), view({ offered_orders: [], incoming_offer: legacy }));
  await flush();
  assert.equal(el("offerBanner").hidden, true);
""")

    def test_receiver_offered_status_keeps_private_fields_hidden_and_preserves_cancel(self):
        self.exercise_page(r"""
  const offeredView = billedView("OFFERED", {
    ...coreOffer, receiver_id: student, offered_to_carrier_id: "PRIVATE_CARRIER",
    offered_to_source_id: "PRIVATE_LISTING", carrier_contact: "PRIVATE_PHONE",
    otp: "PRIVATE_OTP", messages: [{ sender_id: student, text: "PRIVATE_CHAT" }],
  });
  reply(request(participantView), offeredView);
  await flush();
  assert.match(ordersList.innerHTML, /OFFERED/);
  assert.match(ordersList.innerHTML, /Waiting for a Source to respond by <strong>19:52/);
  assert.doesNotMatch(ordersList.innerHTML, /PRIVATE_|data-open-chat|class="otp-box"/);
  const cancel = ordersList.cancelButtons[0];
  context.window.prompt = () => "Changed mind";
  const submission = cancel.handlers.click();
  await cancel.handlers.click();
  const post = request("/api/orders/cancel", { receiver_id: student, order_id: "O1", reason: "Changed mind" });
  assert.equal(requests.length, 0);
  context.tick();
  reply(request(participantView), offeredView);
  await flush();
  assert.equal(ordersList.cancelButtons[0].disabled, true);
  reply(post, { ok: true, status: "CANCELLED" });
  await submission;
  reply(request(participantView), billedView("CANCELLED"));
  await flush();
  assert.doesNotMatch(ordersList.innerHTML, /data-cancel-order/);
  context.tick();
  reply(request(participantView), billedView("ACCEPTED", { carrier_contact: "AFTER_ACCEPT_PHONE", otp: "1234" }));
  await flush();
  assert.match(ordersList.innerHTML, /AFTER_ACCEPT_PHONE/);
  assert.match(ordersList.innerHTML, /class="otp-box">1234/);
  assert.match(ordersList.innerHTML, /data-open-chat/);
""", "receiver")

    def test_request_on_each_page_preserves_input_and_waits_for_authoritative_status(self):
        for page in ("source", "receiver"):
            with self.subTest(page=page):
                self.exercise_page(r"""
  reply(request(participantView), billedView("BILLED"));
  await flush();
  assert.match(ordersList.innerHTML, /Request Cancellation/);
  assert.doesNotMatch(ordersList.innerHTML, /data-(withdraw|cancel-order)/);
  cancellationAction("request");
  assert.equal(el("cancellationDialog").open, true);
  await submitCancellation();
  assert.equal(requests.length, 0, "An empty reason sends no request");
  el("cancellationInput").value = "  Food unavailable  ";
  context.tick();
  reply(request(participantView), billedView("DELIVERING"));
  await flush();
  assert.equal(el("cancellationDialog").open, true);
  assert.equal(el("cancellationInput").value, "  Food unavailable  ");
  const submit = submitCancellation();
  await submitCancellation();
  const write = request("/api/orders/cancel-request", {
    actor_id: student, order_id: "O1", reason: "Food unavailable",
  });
  assert.equal(requests.length, 0);
  assert.equal(el("cancellationConfirm").disabled, true);
  context.tick();
  const stale = request(participantView);
  reply(write, { ok: true, status: "CANCEL_REQUESTED" });
  await submit;
  assert.equal(stale.options.signal.aborted, true);
  assert.equal(el("cancellationDialog").open, true);
  assert.doesNotMatch(ordersList.innerHTML, /Your request is pending/);
  reply(request(participantView), billedView("CANCEL_REQUESTED", {
    cancel_requested_by: student, cancel_requested_at: 1190, cancel_requested_at_hhmm: "19:50",
    cancel_reason: "<Food unavailable>",
  }));
  await flush();
  reply(stale, billedView("BILLED"));
  await flush();
  assert.equal(el("cancellationDialog").open, false);
  assert.match(ordersList.innerHTML, /Your request is pending/);
  assert.match(ordersList.innerHTML, /&lt;Food unavailable&gt;/);
  assert.match(ordersList.innerHTML, /Requested at 19:50/);
  assert.doesNotMatch(ordersList.innerHTML, /data-cancellation-action="(approve|reject)"/);
  assert.match(ordersList.innerHTML, /data-cancellation-action="revert"/);
  cancellationAction("approve");
  await submitCancellation();
  assert.equal(requests.length, 0);
""", page)

    def test_only_counterparty_can_approve_or_reject(self):
        for page, action, expected in (
            ("source", "approve", "CANCELLED_MUTUAL"),
            ("receiver", "reject", "MANUAL_REVIEW"),
        ):
            with self.subTest(page=page, action=action):
                self.exercise_page(r"""
  const action = "ACTION";
  const expected = "OUTCOME";
  reply(request(participantView), billedView("CANCEL_REQUESTED", { cancel_reason: "Need help" }));
  await flush();
  assert.doesNotMatch(ordersList.innerHTML, /data-cancellation-action="(approve|reject)"/);
  assert.match(ordersList.innerHTML, /data-cancellation-action="revert"/);
  context.tick();
  const update = request(participantView);
  reply(update, billedView("CANCEL_REQUESTED", {
    cancel_requested_by: student === "ST04" ? "ST01" : "ST04",
    cancel_requested_at: 1191, cancel_requested_at_hhmm: "19:51", cancel_reason: "Need help",
  }));
  await flush();
  assert.match(ordersList.innerHTML, /data-cancellation-action="approve"/);
  assert.match(ordersList.innerHTML, /data-cancellation-action="reject"/);
  cancellationAction(action);
  el("cancellationInput").value = "Order already packed";
  const submit = submitCancellation();
  const write = request("/api/orders/cancel-respond", {
    actor_id: student, order_id: "O1", approve: action === "approve", note: "Order already packed",
  });
  reply(write, { ok: true, status: expected });
  await submit;
  await submitCancellation();
  assert.equal(requests.length, 1);
  assert.doesNotMatch(ordersList.innerHTML, new RegExp(expected));
  reply(request(participantView), billedView(expected, { review_reason: "Coordinator needed" }));
  await flush();
  assert.equal(el("cancellationDialog").open, false);
  assert.match(ordersList.innerHTML, new RegExp(expected));
  assert.doesNotMatch(ordersList.innerHTML, /data-cancellation-action/);
""".replace("ACTION", action).replace("OUTCOME", expected), page)

    def test_unavailable_endpoints_keep_the_dialog_and_reason_or_note(self):
        for page, endpoint, code in (("source", "cancel-request", 404), ("receiver", "cancel-respond", 501)):
            with self.subTest(page=page, endpoint=endpoint, code=code):
                self.exercise_page(r"""
  const requesting = page === "source";
  const before = requesting ? billedView("BILLED")
    : billedView("CANCEL_REQUESTED", { cancel_requested_by: "ST04", cancel_reason: "Original reason" });
  reply(request(participantView), before);
  await flush();
  cancellationAction(requesting ? "request" : "reject");
  el("cancellationInput").value = "Keep this text";
  const submit = submitCancellation();
  request("/api/orders/ENDPOINT", {
    actor_id: student, order_id: "O1",
    ...(requesting ? { reason: "Keep this text" } : { approve: false, note: "Keep this text" }),
  }).resolve({ ok: false, status: CODE, json() { throw new Error("No JSON"); } });
  await submit;
  reply(request(participantView), before);
  await flush();
  assert.equal(el("cancellationDialog").open, true);
  assert.equal(el("cancellationInput").value, "Keep this text");
  assert.match(el("cancellationFeedback").textContent, /unavailable/);
  assert.equal(el("cancellationConfirm").disabled, false);
  assert.doesNotMatch(ordersList.innerHTML, /CANCELLED_MUTUAL|MANUAL_REVIEW/);
""".replace("ENDPOINT", endpoint).replace("CODE", str(code)), page)

    def test_pre_billing_controls_remain_and_receiver_discards_old_identity(self):
        for page in ("source", "receiver"):
            with self.subTest(page=page):
                self.exercise_page(r"""
  reply(request(participantView), billedView("ACCEPTED"));
  await flush();
  assert.match(ordersList.innerHTML, page === "source" ? /data-withdraw/ : /data-cancel-order/);
  assert.doesNotMatch(ordersList.innerHTML, /data-cancellation-action/);
  context.tick();
  reply(request(participantView), billedView("BILLED"));
  await flush();
  cancellationAction("request");
  el("cancellationInput").value = "Private draft";
  context.tick();
  const previous = request(participantView);
  run('selectStudent("ST05")');
  assert.equal(el("cancellationDialog").open, false);
  assert.equal(previous.options.signal.aborted, true);
  reply(request(`/api/view/${page}?student_id=ST05`), billedView("CANCEL_REQUESTED", {
    cancel_requested_by: student, cancel_reason: "Another student's request",
  }));
  await flush();
  reply(previous, billedView("BILLED"));
  await flush();
  assert.doesNotMatch(ordersList.innerHTML, /data-cancellation-action|Private draft/);
  cancellationAction("reject");
  await submitCancellation();
  assert.equal(requests.length, 0);
""", page)

    def test_chat_access_is_limited_to_active_assigned_participants(self):
        for page in ("source", "receiver"):
            with self.subTest(page=page):
                self.exercise_page(r"""
  reply(request(participantView), billedView("OPEN", { messages: [chatMessage] }));
  await flush();
  for (const [status, fields] of [
    ["OFFERED", {}],
    ["ACCEPTED", { receiver_id: "ST02", carrier_id: "ST03" }],
    ["ACCEPTED", { carrier_id: null }],
    ["ACCEPTED", { chat_enabled: false }],
    ["DELIVERED", {}],
  ]) {
    assert.doesNotMatch(ordersList.innerHTML, /data-open-chat/);
    openChat();
    assert.equal(el("chatHistory").children.length, 0);
    context.tick();
    reply(request(participantView), billedView(status, { messages: [chatMessage], ...fields }));
    await flush();
  }
  assert.doesNotMatch(ordersList.innerHTML, /data-open-chat/);
  context.tick();
  reply(request(participantView), billedView("ACCEPTED", { messages: [chatMessage] }));
  await flush();
  assert.match(ordersList.innerHTML, /Open Chat/);
  openChat();
  assert.equal(el("orderChat").hidden, false);
  assert.equal(el("chatHistory").children.length, 1);
  chatDraft("Private draft");
  context.tick();
  reply(request(participantView), billedView("BILLED", { chat_enabled: false, messages: [chatMessage] }));
  await flush();
  assert.equal(el("orderChat").hidden, true);
  assert.equal(el("chatInput").value, "");
  assert.equal(el("chatHistory").children.length, 0);
  context.tick();
  reply(request(participantView), billedView("BILLED"));
  await flush();
  openChat();
  assert.equal(el("chatInput").value, "");
""", page)

    def test_chat_send_uses_documented_payload_and_polled_history(self):
        for page in ("source", "receiver"):
            with self.subTest(page=page):
                self.exercise_page(r"""
  reply(request(participantView), billedView("ACCEPTED", { messages: [chatMessage] }));
  await flush();
  openChat();
  chatDraft("    ");
  await el("chatForm").requestSubmit();
  assert.equal(requests.length, 0);
  chatDraft("  On my way  ");
  const enter = { key: "Enter", preventDefault() { this.prevented = true; } };
  el("chatInput").handlers.keydown({ ...enter, isComposing: true });
  el("chatInput").handlers.keydown({ ...enter, shiftKey: true });
  assert.equal(requests.length, 0);
  el("chatInput").handlers.keydown(enter);
  assert.equal(enter.prevented, true);
  const write = request("/api/orders/chat", { sender_id: student, order_id: "O1", text: "On my way" });
  await el("chatForm").requestSubmit();
  assert.equal(requests.length, 0);
  assert.equal(el("chatSend").disabled, true);
  chatDraft("Another draft");
  context.tick();
  const stale = request(participantView);
  const outgoing = { sender_id: student, text: "On my way" };
  reply(write, { ok: true, message: outgoing });
  await flush();
  assert.equal(stale.options.signal.aborted, true);
  assert.equal(el("chatHistory").children.length, 1, "The POST response adds no bubble");
  assert.equal(el("chatInput").value, "Another draft");
  const next = request(participantView);
  reply(next, billedView("ACCEPTED", { messages: [chatMessage, outgoing] }));
  await flush();
  reply(stale, billedView("ACCEPTED", { messages: [chatMessage] }));
  await flush();
  const rows = el("chatHistory").children;
  assert.equal(rows.length, 2);
  assert.equal(rows[0].children[0].children[0].textContent, peer);
  assert.equal(rows[0].children[0].children[1].textContent, "19:52");
  assert.match(rows[1].className, /chat-message-own/);
  assert.equal(rows[1].children[0].children[0].textContent, `You (${student})`);
  assert.equal(rows[1].children[1].textContent, "On my way");
""", page)

    def test_chat_polling_retains_draft_focus_and_scroll_and_renders_only_text(self):
        self.exercise_page(r"""
  const html = '<img src=x onerror="globalThis.compromised=true">';
  const initial = Array.from({ length: 8 }, (_, i) => ({ ...chatMessage, text: `Message ${i}` }));
  reply(request(participantView), billedView("BILLED", { messages: initial }));
  await flush();
  openChat();
  const history = el("chatHistory");
  history.scrollTop = 50;
  chatDraft("Typing a message");
  context.tick();
  reply(request(participantView), billedView("DELIVERING", { messages: [
    ...initial, { ...chatMessage, text: html }, { sender_id: "ST06", text: "Unrelated sender" },
  ] }));
  await flush();
  assert.equal(history.scrollTop, 50);
  assert.equal(history.children.length, 9);
  const messageBody = history.children[8].children[1];
  assert.equal(messageBody.textContent, html);
  assert.equal(messageBody.innerHTML, "");
  assert.equal(el("chatInput").value, "Typing a message");
  assert.equal(document.activeElement, el("chatInput"));
  el("chatClose").handlers.click();
  assert.equal(history.children.length, 0);
  openChat();
  assert.equal(el("chatInput").value, "Typing a message");
""")

    def test_chat_switching_student_discards_old_poll_and_write(self):
        self.exercise_page(r"""
  reply(request(participantView), billedView("BILLED", { messages: [chatMessage] }));
  await flush();
  openChat();
  chatDraft("Old student's private draft");
  const send = el("chatForm").requestSubmit();
  const write = request("/api/orders/chat", {
    sender_id: student, order_id: "O1", text: "Old student's private draft",
  });
  context.tick();
  const stale = request(participantView);
  run('selectStudent("ST05")');
  assert.equal(stale.options.signal.aborted, true);
  assert.equal(el("orderChat").hidden, true);
  assert.equal(el("chatHistory").children.length, 0);
  assert.equal(el("chatInput").value, "");
  reply(request("/api/view/receiver?student_id=ST05"), view());
  await flush();
  reply(stale, billedView("BILLED", { messages: [chatMessage] }));
  reply(write, { ok: false, error: "Private failure" }, 400);
  await send;
  await flush();
  assert.equal(el("chatFeedback").textContent, "");
  assert.equal(requests.length, 0);
  run('selectStudent("ST01")');
  reply(request(participantView), billedView("BILLED"));
  await flush();
  openChat();
  assert.equal(el("chatInput").value, "");
  assert.equal(el("chatHistory").children.length, 0);
""", "receiver")

    def test_missing_chat_endpoints_preserve_draft_without_adding_a_message(self):
        for page, status in (("source", 404), ("receiver", 501)):
            with self.subTest(page=page, status=status):
                self.exercise_page(r"""
  reply(request(participantView), billedView("ACCEPTED"));
  await flush();
  openChat();
  chatDraft("Keep this draft");
  const submit = el("chatForm").requestSubmit();
  request("/api/orders/chat", { sender_id: student, order_id: "O1", text: "Keep this draft" })
    .resolve({ status: STATUS_CODE, ok: false, json() { throw Error("No JSON"); } });
  await submit;
  reply(request(participantView), billedView("ACCEPTED"));
  await flush();
  assert.equal(el("chatInput").value, "Keep this draft");
  assert.match(el("chatFeedback").textContent, /unavailable/);
  assert.equal(el("chatHistory").children.length, 0);
  assert.equal(el("chatSend").disabled, false);
  const retry = el("chatForm").requestSubmit();
  reply(request("/api/orders/chat", { sender_id: student, order_id: "O1", text: "Keep this draft" }),
    { ok: true });
  await retry;
  reply(request(participantView), billedView("ACCEPTED"));
  await flush();
  assert.equal(el("chatFeedback").textContent, "");
  assert.equal(el("chatInput").value, "");
  assert.equal(el("chatHistory").children.length, 0);
""".replace("STATUS_CODE", str(status)), page)

    def test_demand_pulse_renders_aggregate_results_only_and_avoids_overlap(self):
        self.exercise_page(r"""
  assert.match(markup, /id="demandPulseStatus"[^>]*>Loading demand/);
  reply(request(sourceView), view());
  const initial = request(pulsePath);
  assert.equal(initial.options.method ?? "GET", "GET");
  assert.equal(initial.options.cache, "no-store");
  await flush();
  nowMs += 6000;
  context.tick();
  assert.equal(pulseRequests.length, 0);
  reply(request(sourceView), view());
  reply(initial, [{
    canteen: "Main Canteen", location: "<img src=x>", open_count: 3, potential_points: 35,
    student_id: "PRIVATE STUDENT", contact_number: "PRIVATE PHONE",
    orders: [{ order_id: "PRIVATE ORDER" }],
  }]);
  await flush();
  const list = el("demandPulseList");
  assert.equal(list.hidden, false);
  assert.match(list.innerHTML, /Main Canteen → &lt;img src=x&gt;/);
  assert.match(list.innerHTML, /3 open requests · 35 potential points/);
  assert.doesNotMatch(list.innerHTML, /PRIVATE|<img/);
  nowMs += 4999;
  context.tick();
  reply(request(sourceView), view());
  assert.equal(pulseRequests.length, 0);
  await flush();
  nowMs += 1;
  context.tick();
  reply(request(sourceView), view());
  reply(request(pulsePath), { ok: true, data: [] });
  await flush();
  assert.equal(list.hidden, true);
  assert.match(el("demandPulseStatus").textContent, /No demand/);
""", pulse=True)

    def test_demand_pulse_errors_and_unavailable_routes_retry_without_blocking_source(self):
        for status in (404, 501):
            with self.subTest(status=status):
                self.exercise_page(r"""
  reply(request(sourceView), view());
  request(pulsePath).reject(new Error("Network offline"));
  await flush();
  assert.match(el("demandPulseStatus").textContent, /Could not load/);
  assert.equal(el("clockChip").textContent, "19:50");
  nowMs += 15000;
  context.tick();
  reply(request(sourceView), view({ now_hhmm: "19:51" }));
  request(pulsePath).resolve({ ok: false, status: STATUS_CODE, json() { throw Error("No JSON"); } });
  await flush();
  assert.match(el("demandPulseStatus").textContent, /unavailable/);
  assert.equal(el("clockChip").textContent, "19:51");
  nowMs += 29999;
  context.tick();
  reply(request(sourceView), view());
  assert.equal(pulseRequests.length, 0);
  await flush();
  nowMs += 1;
  context.tick();
  reply(request(sourceView), view());
  reply(request(pulsePath), { ok: true, data: [
    { canteen: "Main Canteen", location: "H3 Gate", open_count: 1, potential_points: 10 },
  ] });
  await flush();
  assert.match(el("demandPulseList").innerHTML, /1 open request · 10 potential points/);
  assert.equal(el("demandPulseStatus").hidden, true);
""".replace("STATUS_CODE", str(status)), pulse=True)

    def test_monitor_uses_authoritative_thermal_warnings_and_ignores_stale_poll(self):
        self.exercise_page(r"""
  const stale = request(monitorView);
  context.tick();
  assert.equal(requests.length, 0);
  run("poll()");
  assert.equal(stale.options.signal.aborted, true);
  const latest = request(monitorView);
  reply(latest, view({ now_hhmm: "19:51", orders: [
    { ...order, food: "Warned order", status: "BILLED", thermal_warning: "<em>Budget exceeded</em>",
      warmth_budget_minutes: 12, kitchen_delay_note: "Busy", kitchen_delayed_until_hhmm: "20:12" },
    { ...order, order_id: "O2", status: "BILLED", food: "No warning",
      thermal_warning: false, warmth_budget_minutes: 0, expected_delivery_time_hhmm: "23:50" },
    { ...order, order_id: "O3", status: "BILLED", food: "Boolean warning", thermal_warning: true },
  ] }));
  await flush();
  reply(stale, view({ orders: [] }));
  await flush();
  const rows = el("ordersTable").innerHTML.split("<tr>");
  const warned = rows.find((row) => row.includes("Warned order"));
  const silent = rows.find((row) => row.includes("No warning"));
  const boolean = rows.find((row) => row.includes("Boolean warning"));
  assert.equal(el("clockChip").textContent, "19:51");
  assert.match(warned, /Thermal freshness warning/);
  assert.match(warned, /Warmth budget: 12 min/);
  assert.match(warned, /Kitchen delay → 20:12/);
  assert.match(warned, /&lt;em&gt;Budget exceeded&lt;\/em&gt;/);
  assert.doesNotMatch(silent, /Thermal freshness|Warmth budget|food safety/);
  assert.match(boolean, /Thermal freshness warning/);
  assert.doesNotMatch(boolean, /Warmth budget/);
""", "monitor")

    def test_audit_checks_on_demand_and_distinguishes_valid_from_failed_integrity(self):
        self.exercise_page(r"""
  reply(request(monitorView), view());
  await flush();
  assert.equal(requests.length, 0, "No verification starts automatically");
  const button = el("verifyAudit");
  const first = button.handlers.click();
  assert.equal(button.disabled, true);
  assert.match(el("auditMessage").textContent, /Checking/);
  await button.handlers.click();
  const check = request(verifyPath);
  assert.equal(requests.length, 0);
  assert.equal(check.options.method ?? "GET", "GET");
  assert.equal(el("auditDetails").textContent, "");
  reply(check, { ok: true, valid: true, entries: 42, head_hash: "abc123" });
  await first;
  assert.equal(button.disabled, false);
  assert.match(el("auditResult").className, /audit-valid/);
  assert.match(el("auditDetails").textContent, /42 entries · Head hash: abc123/);
  const second = button.handlers.click();
  assert.match(el("auditMessage").textContent, /Checking/);
  reply(request(verifyPath), { ok: true, valid: false, entries: 1, head_hash: null });
  await second;
  assert.match(el("auditResult").className, /audit-invalid/);
  assert.match(el("auditMessage").textContent, /failed the integrity check/);
  assert.equal(el("auditDetails").textContent, "1 entry");
""", "monitor")

    def test_audit_handles_unavailable_network_error_and_malformed_success(self):
        self.exercise_page(r"""
  reply(request(monitorView), view());
  await flush();
  const button = el("verifyAudit");
  for (const status of [404, 501]) {
    const check = button.handlers.click();
    request(verifyPath).resolve({ ok: false, status, json() { throw Error("No JSON"); } });
    await check;
    assert.match(el("auditResult").className, /audit-unavailable/);
    assert.match(el("auditMessage").textContent, /unavailable/);
  }
  const lost = button.handlers.click();
  request(verifyPath).reject(new Error("Network offline"));
  await lost;
  assert.match(el("auditResult").className, /audit-error/);
  for (const result of [
    { ok: true, valid: true, entries: 4 },
    { ok: true, valid: true, entries: 0, head_hash: 42 },
  ]) {
    const malformed = button.handlers.click();
    reply(request(verifyPath), result);
    await malformed;
    assert.match(el("auditResult").className, /audit-error/);
    assert.doesNotMatch(el("auditMessage").textContent, /failed the integrity check|was valid/);
  }
  assert.equal(button.disabled, false);
""", "monitor")

    def test_reset_invalidates_an_in_flight_audit_result(self):
        self.exercise_page(r"""
  reply(request(monitorView), view());
  await flush();
  const pending = el("verifyAudit").handlers.click();
  const oldCheck = request(verifyPath);
  const reset = el("btnReset").handlers.click();
  reply(request("/api/reset", {}), { ok: true, data: { now_hhmm: "19:50" } });
  await reset;
  assert.equal(oldCheck.options.signal.aborted, true);
  assert.equal(el("auditResult").hidden, true);
  reply(request(monitorView), view());
  reply(oldCheck, { ok: true, valid: true, entries: 1, head_hash: "old" });
  await pending;
  assert.equal(el("auditResult").hidden, true);
  assert.equal(el("auditDetails").textContent, "");
""", "monitor")
