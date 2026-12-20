/* Shared lightweight helpers for FoodRelay M1 live 3-page simulator */

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

const WISHER_IDS = ["ST01", "ST02", "ST03", "ST07", "ST08", "ST09"];
const SANTA_IDS = ["ST04", "ST05", "ST06", "ST10", "ST11", "ST12"];

const STUDENT_ROLE_LABELS = {
  ST01: "W1",
  ST02: "W2",
  ST03: "W3",
  ST07: "W4",
  ST08: "W5",
  ST09: "W6",
  ST04: "S1",
  ST05: "S2",
  ST06: "S3",
  ST10: "S4",
  ST11: "S5",
  ST12: "S6",
};

const AMRITA_CAMPUS_SPOTS = [
  "Main Canteen",
  "IT Canteen (AB3)",
  "MBA Canteen",
  "Night Canteen",
  "Library Kiosk",
  "Campus Store",
  "Stationery",
  "Pharmacy",
];

const AMRITA_DROP_LOCATIONS = [
  "H3 Gate",
  "Library",
  "AB1",
  "AB3",
  "Hostel A",
  "Hostel B",
];

function studentDisplayLabel(id) {
  return STUDENT_ROLE_LABELS[id] || id;
}

function simulatorRoleBadge(id) {
  const clean = String(id || "");
  if (!clean) return "—";
  const label = STUDENT_ROLE_LABELS[clean];
  return label ? `${label} (${clean})` : clean;
}

function addMinutesHHMM(hhmm, addMins) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(hhmm || "").trim());
  const now = new Date();
  const base = m
    ? Math.min(23 * 60 + 59, Number(m[1]) * 60 + Number(m[2]))
    : now.getHours() * 60 + now.getMinutes();
  const total = Math.max(0, Math.min(23 * 60 + 59, base + Number(addMins || 0)));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

function simulatorChipsForRole(students, role, currentId) {
  const list = Array.isArray(students) ? students : [];
  const allowed = role === "source" ? SANTA_IDS : WISHER_IDS;
  const byId = new Map(list.map((s) => [s.student_id, s]));
  const ordered = [];
  for (const sid of allowed) {
    if (byId.has(sid)) ordered.push(byId.get(sid));
  }
  if (currentId && byId.has(currentId) && !allowed.includes(currentId)) {
    ordered.unshift(byId.get(currentId));
  }
  return ordered.length ? ordered : list;
}

function showToast(message, isError = false) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = message;
  el.className = `toast show ${isError ? "err" : "ok"}`;
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => {
    el.className = "toast";
  }, 5500);
}

function jsonPost(payload) {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}

const API_MODE_STORAGE_KEY = "foodrelay_api_mode";
const AWS_API_URL_STORAGE_KEY = "foodrelay_aws_api_url";

function normalizeApiBaseUrl(rawUrl) {
  return String(rawUrl ?? "").trim().replace(/\/+$/, "");
}

function getApiMode() {
  try {
    return localStorage.getItem(API_MODE_STORAGE_KEY) === "aws" ? "aws" : "local";
  } catch {
    return "local";
  }
}

function getAwsApiBaseUrl() {
  try {
    return normalizeApiBaseUrl(localStorage.getItem(AWS_API_URL_STORAGE_KEY) || "");
  } catch {
    return "";
  }
}

function getApiBaseUrl() {
  if (getApiMode() === "aws") {
    const awsUrl = getAwsApiBaseUrl();
    if (awsUrl) return awsUrl;
  }
  return "";
}

function resolveApiUrl(url) {
  const raw = String(url ?? "");
  if (/^https?:\/\//i.test(raw)) return raw;
  const base = getApiBaseUrl();
  if (!base) return raw;
  return `${base}${raw.startsWith("/") ? "" : "/"}${raw}`;
}

function setApiConfig({ mode, awsUrl } = {}) {
  const nextMode = mode === "aws" ? "aws" : "local";
  const nextUrl = awsUrl !== undefined ? normalizeApiBaseUrl(awsUrl) : getAwsApiBaseUrl();
  try {
    localStorage.setItem(API_MODE_STORAGE_KEY, nextMode);
    if (awsUrl !== undefined) {
      localStorage.setItem(AWS_API_URL_STORAGE_KEY, nextUrl);
    }
  } catch {}
  syncApiModeBadges();
  return { mode: nextMode, awsUrl: nextUrl };
}

let detectedBackendMode = null;

function syncApiModeBadges() {
  if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") return;
  const mode = getApiMode();
  const awsUrl = getAwsApiBaseUrl();
  const explicitAws = mode === "aws" && Boolean(awsUrl);
  const sameOriginAws = mode === "local" && detectedBackendMode === "aws";
  const activeAws = explicitAws || sameOriginAws;
  document.querySelectorAll("[data-api-mode-badge]").forEach((el) => {
    el.textContent = activeAws ? "LIVE AWS" : "LOCAL";
    el.className = `badge ${activeAws ? "badge-delivered" : "badge-accepted"}`;
    el.title = explicitAws
      ? awsUrl
      : sameOriginAws
        ? "Same-origin CloudFront → API Gateway → Lambda → DynamoDB"
        : "Same-origin local server";
  });
}

function updateBackendFromResponse(res) {
  const headerMode = res?.headers?.get?.("X-FoodRelay-Backend");
  if (headerMode === "aws" || headerMode === "local") {
    detectedBackendMode = headerMode;
  }
}

function updateLatencyBadge(ms, ok = true) {
  if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") return;
  const rounded = Math.max(0, Math.round(ms));
  document.querySelectorAll("[data-api-latency-badge]").forEach((el) => {
    el.textContent = ok ? `${rounded} ms` : `ERR · ${rounded} ms`;
    el.className = `badge mono ${ok ? (rounded < 250 ? "tier-good" : "tier-mid") : "tier-low"}`;
  });
  syncApiModeBadges();
}

function mountApiBackendBar(containerId = "apiBackendBar") {
  const host = document.getElementById(containerId);
  if (!host) return;
  const mode = getApiMode();
  const awsUrl = getAwsApiBaseUrl();
  host.innerHTML = `
    <div class="api-bar-inner">
      <div class="row">
        <span class="muted"><strong>Backend API:</strong></span>
        <button type="button" class="sm ${mode === "local" ? "primary" : ""}" data-api-switch="local">Local</button>
        <button type="button" class="sm ${mode === "aws" ? "primary" : ""}" data-api-switch="aws">Live AWS</button>
        <input type="url" id="awsApiUrlInput" class="api-url-input" value="${esc(awsUrl)}"
               placeholder="https://xxxx.execute-api.ap-south-1.amazonaws.com" />
        <button type="button" class="sm success" id="btnSaveAwsApi">Save URL</button>
      </div>
      <div class="row">
        <span class="badge badge-accepted" data-api-mode-badge>LOCAL</span>
        <span class="badge mono" data-api-latency-badge>-- ms</span>
      </div>
    </div>
  `;
  syncApiModeBadges();
  if (typeof host.querySelector !== "function" || typeof host.querySelectorAll !== "function") return;

  const urlInput = host.querySelector("#awsApiUrlInput");
  host.querySelectorAll("[data-api-switch]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetMode = btn.dataset.apiSwitch;
      const candidateUrl = normalizeApiBaseUrl(urlInput?.value || getAwsApiBaseUrl());
      if (targetMode === "aws" && !candidateUrl) {
        showToast("Enter your Live AWS API Gateway URL first, then click Live AWS.", true);
        urlInput?.focus();
        return;
      }
      setApiConfig({ mode: targetMode, awsUrl: candidateUrl });
      mountApiBackendBar(containerId);
      showToast(`API backend switched to ${targetMode === "aws" ? `LIVE AWS (${candidateUrl})` : "LOCAL"}.`);
    });
  });

  host.querySelector("#btnSaveAwsApi")?.addEventListener("click", () => {
    const cleaned = normalizeApiBaseUrl(urlInput?.value || "");
    if (cleaned && !/^https?:\/\//i.test(cleaned)) {
      showToast("API URL must start with http:// or https://", true);
      return;
    }
    setApiConfig({ mode: cleaned ? "aws" : "local", awsUrl: cleaned });
    mountApiBackendBar(containerId);
    showToast(cleaned ? `Saved Live AWS API URL: ${cleaned}` : "Cleared AWS URL; using LOCAL backend.");
  });
}

async function requestJson(url, options, { legacyEnvelope = false, optional = false } = {}) {
  const started = typeof performance !== "undefined" ? performance.now() : Date.now();
  let ok = false;
  try {
    const res = await fetch(resolveApiUrl(url), options);
    updateBackendFromResponse(res);
    ok = res.ok;
    // Older servers return 404. The Phase 1 route can also exist before Core is wired.
    if (optional && (res.status === 404 || res.status === 501)) return undefined;

    const body = await res.json();
    if (!res.ok || body?.ok === false || (legacyEnvelope && !body?.ok)) {
      ok = false;
      throw new Error(body?.error || `Request failed (${res.status})`);
    }
    return body;
  } finally {
    const elapsed = (typeof performance !== "undefined" ? performance.now() : Date.now()) - started;
    updateLatencyBadge(elapsed, ok);
  }
}

async function apiGet(url, options = {}) {
  const body = await requestJson(url, { ...options, cache: "no-store" }, { legacyEnvelope: true });
  return body.data;
}

function apiPost(url, payload = {}) {
  return requestJson(url, jsonPost(payload), { legacyEnvelope: true });
}

function phaseOneRequest(url, options = {}) {
  return requestJson(url, { ...options, cache: "no-store" }, { optional: true });
}

function respondToOffer(studentId, orderId, accept) {
  return phaseOneRequest("/api/orders/offer-respond", jsonPost({
    student_id: studentId,
    order_id: orderId,
    accept,
  }));
}

function formatSimulatorMinute(minutes) {
  if (!Number.isInteger(minutes) || minutes < 0) return "";
  const time = Math.min(minutes, 23 * 60 + 59);
  return `${String(Math.floor(time / 60)).padStart(2, "0")}:${String(time % 60).padStart(2, "0")}`;
}

function readIncomingOffers(data, studentId) {
  // Core returns a role-scoped offered_orders array. Older views omit it.
  // Keep support for the earlier single-offer projection during integration.
  const offers = Array.isArray(data.offered_orders) ? data.offered_orders : [data.incoming_offer];
  const incoming = new Map();
  for (const offer of offers) {
    if (offer?.status !== "OFFERED" || (offer.offered_to_carrier_id ?? offer.offered_to) !== studentId ||
        typeof offer.order_id !== "string" || !offer.order_id || !Number.isInteger(offer.offer_deadline) ||
        offer.offer_deadline < 0 || !Number.isInteger(data.now) || incoming.has(offer.order_id)) continue;

    incoming.set(offer.order_id, {
      key: JSON.stringify([studentId, offer.order_id, offer.offered_to_source_id, offer.offered_at, offer.offer_deadline]),
      orderId: offer.order_id,
      details: `${offer.order_id} · ${offer.food} · ${offer.canteen} → ${offer.location}`,
      deadline: offer.offer_deadline_hhmm || formatSimulatorMinute(offer.offer_deadline),
      deadlineReached: data.now >= offer.offer_deadline,
    });
  }
  return incoming;
}

function readMutualCancellation(order, studentId) {
  const { order_id: orderId, status, receiver_id: receiver, carrier_id: carrier } = order;
  const participant = studentId === receiver || studentId === carrier;
  // Core projects the cancel_* fields directly on both role views.
  // Keep the short aliases used by earlier integration fixtures.
  const requester = order.cancel_requested_by ?? order.requested_by;
  const reason = order.cancel_reason || order.reason || "";
  const requestedAt = order.cancel_requested_at_hhmm || formatSimulatorMinute(order.cancel_requested_at);
  const validPair = Boolean(receiver && carrier && receiver !== carrier);
  let mode;
  if (participant && validPair && (status === "BILLED" || status === "DELIVERING")) {
    mode = "request";
  } else if (participant && validPair && status === "CANCEL_REQUESTED" &&
             (requester === receiver || requester === carrier)) {
    mode = requester === studentId ? "pending" : "respond";
  }
  return { orderId, status, participant, mode, reason, requestedAt,
    key: JSON.stringify([mode, requester, order.cancel_requested_at, requestedAt, reason]) };
}

function createMutualCancellation(containerId, getStudent, refresh) {
  const dialog = document.getElementById("cancellationDialog");
  const form = document.getElementById("cancellationForm");
  const title = document.getElementById("cancellationTitle");
  const label = document.getElementById("cancellationLabel");
  const input = document.getElementById("cancellationInput");
  const feedback = document.getElementById("cancellationFeedback");
  const confirm = document.getElementById("cancellationConfirm");
  const attempts = new Map();
  let orders = new Map();
  let active = null;

  function close() {
    active = null;
    if (dialog.open) dialog.close();
    input.value = "";
  }

  function syncDialog() {
    if (!active) return;
    const attempt = attempts.get(active.attemptId);
    const locked = Boolean(attempt?.pending || attempt?.sent);
    confirm.disabled = locked;
    input.readOnly = locked;
    const message = attempt?.pending ? "Sending…" : attempt?.message || "";
    if (feedback.textContent !== message) feedback.textContent = message;
  }

  async function sendRevert(orderId) {
    const order = orders.get(orderId);
    if (!order || order.status !== "CANCEL_REQUESTED") return;
    const actor = getStudent();
    const attemptId = JSON.stringify([actor, orderId, "revert"]);
    const previous = attempts.get(attemptId);
    if (previous?.pending || previous?.sent) return;
    const attempt = { actor, order, pending: true, draft: "" };
    attempts.set(attemptId, attempt);
    try {
      const result = await phaseOneRequest("/api/orders/cancel-revert", jsonPost({
        actor_id: actor,
        order_id: orderId,
        note: "",
      }));
      attempt.sent = result !== undefined;
      if (attempt.sent) {
        showToast(`Reverted cancellation on ${orderId}.`);
      } else {
        showToast("Revert cancellation is unavailable on this server.", true);
      }
    } catch (error) {
      showToast(error.message, true);
    } finally {
      attempt.pending = false;
      if (actor === getStudent()) refresh();
    }
  }

  function open(orderId, action) {
    const order = orders.get(orderId);
    if (!order || active) return;
    if (action === "revert") {
      sendRevert(orderId);
      return;
    }
    const requestedMode = action === "request" ? "request" : "respond";
    if (order?.mode !== requestedMode) return;
    const actor = getStudent();
    const attemptId = JSON.stringify([actor, orderId, action]);
    active = { actor, order, action, attemptId };
    title.textContent = action === "request" ? `Request cancellation for ${orderId}`
      : action === "approve" ? `Approve cancellation for ${orderId}`
      : `Reject cancellation for ${orderId}`;
    label.textContent = action === "request" ? "Reason for cancellation (required)"
      : "Note (optional)";
    input.value = attempts.get(attemptId)?.draft || "";
    input.required = action === "request";
    confirm.textContent = action === "request" ? "Send Request"
      : action === "approve" ? "Confirm Approval" : "Confirm Rejection";
    syncDialog();
    dialog.showModal();
  }

  function onCancellationClick(event) {
    const button = event.target?.closest?.("[data-cancellation-action]");
    if (button) open(button.dataset.cancellationOrder, button.dataset.cancellationAction);
  }
  document.getElementById(containerId).addEventListener("click", onCancellationClick);
  const urgentOverlay = typeof document.getElementById === "function"
    ? document.getElementById("cancelRequestOverlay")
    : null;
  if (urgentOverlay && typeof urgentOverlay.addEventListener === "function") {
    urgentOverlay.addEventListener("click", onCancellationClick);
  }
  document.getElementById("cancellationDismiss").addEventListener("click", close);
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const selection = active;
    if (!selection || selection.actor !== getStudent() ||
        orders.get(selection.order.orderId)?.key !== selection.order.key) return;
    const { actor, order, action, attemptId } = selection;
    const previous = attempts.get(attemptId);
    if (previous?.pending || previous?.sent) return;
    const text = input.value.trim();
    if (action === "request" && !text) {
      feedback.textContent = "Enter a reason before sending the request.";
      return;
    }

    const attempt = { actor, order, pending: true, draft: input.value };
    attempts.set(attemptId, attempt);
    syncDialog();
    const payload = { actor_id: actor, order_id: order.orderId };
    const path = action === "request" ? "cancel-request" : "cancel-respond";
    if (action === "request") {
      payload.reason = text;
    } else {
      payload.approve = action === "approve";
      payload.note = text;
    }
    try {
      const result = await phaseOneRequest(`/api/orders/${path}`, jsonPost(payload));
      attempt.sent = result !== undefined;
      attempt.message = attempt.sent ? "Sent. Waiting for the server to update the order."
        : "Mutual cancellation is unavailable on this server.";
    } catch (error) {
      attempt.message = error.message;
    } finally {
      attempt.pending = false;
      if (active?.attemptId === attemptId) syncDialog();
      if (actor === getStudent()) refresh();
    }
  });

  function update(items) {
    const actor = getStudent();
    const previousOrders = orders;
    orders = new Map(items.map((item) => [item.order_id, readMutualCancellation(item, actor)]));
    for (const [id, attempt] of attempts) {
      if (attempt.actor === actor && !attempt.pending &&
          orders.get(attempt.order.orderId)?.key !== attempt.order.key) attempts.delete(id);
    }
    if (active && orders.get(active.order.orderId)?.key !== active.order.key) close();
    return orders.size !== previousOrders.size || [...orders].some(([id, order]) =>
      order.status !== previousOrders.get(id)?.status || order.key !== previousOrders.get(id)?.key
    );
  }

  function render(orderId) {
    const order = orders.get(orderId);
    if (!order?.participant) return "";
    const button = (action, text) =>
      `<button type="button" class="sm" data-cancellation-action="${action}" data-cancellation-order="${esc(orderId)}">${text}</button>`;
    const reason = order.reason ? `<p class="muted">Reason: ${esc(order.reason)}</p>` : "";
    if (order.mode === "request") return button("request", "Request Cancellation");
    if (order.status === "CANCEL_REQUESTED") {
      const message = order.mode === "pending" ? "Your request is pending. Waiting for the other participant."
        : "A cancellation request is pending. OTP and handoff details stay visible until resolved.";
      const actions = order.mode === "respond"
        ? `<div class="row">${button("approve", "Approve")}
        ${button("reject", "Reject")}
        ${button("revert", "Revert Cancellation")}</div>`
        : `<div class="row">${button("revert", "Revert Cancellation")}</div>`;
      const time = order.requestedAt ? `<p class="muted">Requested at ${esc(order.requestedAt)}</p>` : "";
      return `<div class="lock-note cancellation-state">${message}${time}${reason}${actions}</div>`;
    }
    if (order.status === "CANCELLED_MUTUAL") {
      return `<div class="lock-note cancellation-state">Both participants agreed to cancel.${reason}</div>`;
    }
    return "";
  }

  return { update, render, reset() { orders.clear(); close(); } };
}

const CHAT_ORDER_STATES = new Set(["ACCEPTED", "BILLED", "DELIVERING", "CANCEL_REQUESTED", "MANUAL_REVIEW"]);

function readOrderChat(order, studentId) {
  const { receiver_id: receiver, carrier_id: carrier } = order;
  if (!receiver || !carrier || receiver === carrier ||
      (studentId !== receiver && studentId !== carrier) ||
      !CHAT_ORDER_STATES.has(order.status) || order.chat_enabled === false) return null;

  // Provisional Source/Receiver view contract: ordered messages[] of {sender_id, text},
  // optionally timestamped with sent_at_hhmm (or time_hhmm, like the simulator timeline).
  // An explicit chat_enabled: false revokes access. An omitted history is treated as empty.
  const messages = Array.isArray(order.messages) ? order.messages : [];
  return {
    peer: studentId === receiver ? carrier : receiver,
    messages: messages.filter((message) => [receiver, carrier].includes(message?.sender_id) &&
      typeof message.text === "string").map((message) => ({
      sender: message.sender_id,
      text: message.text,
      timestamp: message.sent_at_hhmm || message.time_hhmm || "",
    })),
  };
}

function createOrderChat(containerId, getStudent, refresh) {
  const container = document.getElementById(containerId);
  const drawer = document.getElementById("orderChat");
  const title = document.getElementById("chatTitle");
  const history = document.getElementById("chatHistory");
  const empty = document.getElementById("chatEmpty");
  const input = document.getElementById("chatInput");
  const send = document.getElementById("chatSend");
  const feedback = document.getElementById("chatFeedback");
  const form = document.getElementById("chatForm");
  const chats = new Map();
  const seenPeerCounts = new Map();
  let activeOrderId = null;
  let displayedHistory = null;

  function countPeerMessages(chat, student) {
    return chat.messages.filter((m) => m.sender !== student).length;
  }

  function getUnreadCount(orderId) {
    const chat = chats.get(orderId);
    if (!chat) return 0;
    const totalPeer = countPeerMessages(chat, getStudent());
    const seen = seenPeerCounts.get(orderId) || 0;
    return Math.max(0, totalPeer - seen);
  }

  function markChatRead(orderId) {
    const chat = chats.get(orderId);
    if (!chat) return;
    seenPeerCounts.set(orderId, countPeerMessages(chat, getStudent()));
    const btn = Array.from(container.querySelectorAll("[data-open-chat]"))
      .find((el) => el.dataset.openChat === orderId);
    if (btn) {
      btn.classList.remove("chat-has-unread");
      btn.innerHTML = "Open Chat";
      btn.setAttribute("aria-label", `Open chat for order ${orderId}`);
    }
  }

  function close(restoreFocus = false) {
    const orderId = activeOrderId;
    activeOrderId = null;
    displayedHistory = null;
    drawer.hidden = true;
    title.textContent = input.value = feedback.textContent = "";
    history.replaceChildren();
    history.scrollTop = 0;
    empty.hidden = true;
    if (restoreFocus) {
      const trigger = Array.from(container.querySelectorAll("[data-open-chat]"))
        .find((button) => button.dataset.openChat === orderId);
      trigger?.focus();
    }
  }

  function renderHistory(chat) {
    const signature = JSON.stringify(chat.messages);
    if (signature === displayedHistory) return;
    const scrollTop = history.scrollTop;
    const stayAtEnd = displayedHistory === null ||
      history.scrollHeight - history.clientHeight - scrollTop <= 12;
    const student = getStudent();
    const rows = chat.messages.map((message) => {
      const row = document.createElement("li");
      row.className = message.sender === student ? "chat-message chat-message-own" : "chat-message";
      const header = document.createElement("div");
      header.className = "chat-message-header";
      const sender = document.createElement("strong");
      sender.textContent = message.sender === student ? `You (${student})` : message.sender;
      header.append(sender);
      if (message.timestamp) {
        const time = document.createElement("span");
        time.textContent = message.timestamp;
        header.append(time);
      }
      const text = document.createElement("p");
      text.textContent = message.text;
      row.append(header, text);
      return row;
    });
    history.replaceChildren(...rows);
    empty.hidden = rows.length > 0;
    history.scrollTop = stayAtEnd ? history.scrollHeight : scrollTop;
    displayedHistory = signature;
  }

  function renderComposer(chat) {
    send.disabled = chat.sending || !chat.draft.trim();
    const message = chat.sending ? "Sending…" : chat.feedback;
    if (feedback.textContent !== message) feedback.textContent = message;
  }

  container.addEventListener("click", (event) => {
    const orderId = event.target.closest("[data-open-chat]")?.dataset.openChat;
    const chat = chats.get(orderId);
    if (!chat) return;
    if (orderId !== activeOrderId) {
      activeOrderId = orderId;
      displayedHistory = null;
      title.textContent = `Order ${orderId} chat`;
      input.value = chat.draft;
      drawer.hidden = false;
      markChatRead(orderId);
      renderHistory(chat);
      renderComposer(chat);
    }
    input.focus();
  });
  document.getElementById("chatClose").addEventListener("click", () => close(true));
  drawer.addEventListener("keydown", (event) => {
    if (event.key === "Escape") close(true);
  });
  input.addEventListener("input", () => {
    const chat = chats.get(activeOrderId);
    if (!chat) return;
    chat.draft = input.value;
    chat.feedback = "";
    renderComposer(chat);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    form.requestSubmit();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const orderId = activeOrderId;
    const chat = chats.get(orderId);
    if (!chat || chat.sending || !chat.draft.trim()) return;

    const draft = chat.draft;
    chat.sending = true;
    chat.feedback = "";
    renderComposer(chat);
    try {
      const result = await phaseOneRequest("/api/orders/chat", jsonPost({
        sender_id: getStudent(),
        order_id: orderId,
        text: draft.trim(),
      }));
      if (result === undefined) {
        chat.feedback = "Chat is unavailable on this server. Your draft was kept.";
      } else if (result?.ok !== true) {
        chat.feedback = "The server did not confirm your message. Your draft was kept.";
      } else if (chat.draft === draft) {
        chat.draft = "";
      }
    } catch (error) {
      chat.feedback = error.message;
    } finally {
      chat.sending = false;
      // The request may have finished after a student switch or reassignment.
      if (chats.get(orderId) === chat) {
        if (activeOrderId === orderId) {
          if (input.value !== chat.draft) input.value = chat.draft;
          renderComposer(chat);
        }
        refresh();
      }
    }
  });

  function update(orders) {
    const eligible = new Map();
    const student = getStudent();
    for (const order of orders) {
      const view = readOrderChat(order, student);
      if (view) eligible.set(order.order_id, view);
    }
    let accessChanged = false;
    for (const [id, chat] of chats) {
      if (eligible.get(id)?.peer !== chat.peer) {
        chats.delete(id);
        seenPeerCounts.delete(id);
        if (id === activeOrderId) close();
        accessChanged = true;
      }
    }
    for (const [id, view] of eligible) {
      const chat = chats.get(id);
      const prevPeerCount = chat ? countPeerMessages(chat, student) : 0;
      const nextPeerCount = countPeerMessages(view, student);
      if (chat) {
        const prevUnread = getUnreadCount(id);
        chat.messages = view.messages;
        if (id === activeOrderId && !drawer.hidden) {
          seenPeerCounts.set(id, nextPeerCount);
        } else if (nextPeerCount > prevPeerCount) {
          const latestPeerMsg = [...view.messages].reverse().find((m) => m.sender !== student);
          const preview = latestPeerMsg ? latestPeerMsg.text.slice(0, 60) : "";
          showToast(`New message from ${view.peer} on ${id}: "${preview}"`);
          if (typeof playSantaChime === "function") playSantaChime("confirm");
          if (typeof sendBrowserNotification === "function") sendBrowserNotification(`💬 Message from ${view.peer}`, preview, `chat-${id}`);
        }
        const nextUnread = getUnreadCount(id);
        if (nextUnread !== prevUnread) accessChanged = true;
      } else {
        chats.set(id, { ...view, draft: "", feedback: "", sending: false });
        if (!seenPeerCounts.has(id)) seenPeerCounts.set(id, 0);
        accessChanged = true;
      }
    }
    const activeChat = chats.get(activeOrderId);
    if (activeChat) renderHistory(activeChat);
    return accessChanged;
  }

  function renderButton(orderId) {
    if (!chats.has(orderId)) return "";
    const unread = getUnreadCount(orderId);
    const label = unread > 0
      ? `Open Chat (${unread})`
      : "Open Chat";
    const cls = unread > 0 ? "sm chat-has-unread" : "sm";
    const aria = unread > 0
      ? `Open chat for order ${esc(orderId)} (${unread} unread)`
      : `Open chat for order ${esc(orderId)}`;
    return `<div class="row chat-order-action"><button type="button" class="${cls}" aria-controls="orderChat" aria-label="${aria}" data-open-chat="${esc(orderId)}">${label}</button></div>`;
  }

  return { update, renderButton, reset() { chats.clear(); seenPeerCounts.clear(); close(); } };
}

function statusBadge(status) {
  const cls = `badge badge-${String(status || "").toLowerCase()}`;
  return `<span class="${cls}">${esc(status)}</span>`;
}

function tierBadge(tier, label) {
  const cls = tier === 0 ? "tier-good" : tier === 1 || tier === 2 ? "tier-mid" : "tier-low";
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function profileChips(profile) {
  if (!profile) return "";
  const rating = profile.avg_rating !== null && profile.avg_rating !== undefined
    ? `★ ${Number(profile.avg_rating).toFixed(1)}`
    : "★ New";
  const pts = profile.points_balance !== undefined
    ? ` <span class="badge tier-good" title="Non-cash reward points">${esc(profile.points_balance)} pts</span>`
    : "";
  return `<span class="badge" title="Privacy-safe score (no order count shown)">Honor ${esc(profile.honor_score)}%</span> <span class="badge">${rating}</span>${pts}`;
}

function batchBadge(batchId) {
  if (!batchId) return "";
  return `<span class="badge badge-batch">Batch ${esc(batchId)}</span>`;
}

function getQueryStudent(defaultId) {
  const params = new URLSearchParams(window.location.search);
  return (params.get("student") || defaultId).toUpperCase();
}

function isEditingInside(container) {
  if (!container) return false;
  const active = document.activeElement;
  if (!active || !container.contains(active)) return false;
  return ["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName);
}

function ratingButtons(orderId, currentStars) {
  if (currentStars) {
    return `<span class="badge tier-good">You rated ${esc(currentStars)}★</span>`;
  }
  return [1, 2, 3, 4, 5]
    .map((n) => `<button class="sm" data-rate-order="${esc(orderId)}" data-stars="${n}">${n}★</button>`)
    .join(" ");
}

function cancelPenaltyControls(order, viewerId) {
  if (!["CANCELLED", "CANCELLED_MUTUAL"].includes(order.status)) return "";
  if (!order.carrier_id || !order.receiver_id) return "";
  const isR = viewerId === order.receiver_id;
  const isS = viewerId === order.carrier_id;
  if (!isR && !isS) return "";
  const peerId = isR ? order.carrier_id : order.receiver_id;
  const submitted = isR ? order.r_cancel_penalty_on_s : order.s_cancel_penalty_on_r;
  const submittedNote = isR ? order.r_cancel_penalty_note : order.s_cancel_penalty_note;
  if (submitted !== null && submitted !== undefined) {
    const label = submitted === 0 ? "0 pts (Valid reason)" : `-${submitted} pts`;
    return `<div class="lock-note" style="margin-top:8px;">
      You rated <strong>${esc(peerId)}</strong>'s cancellation: <span class="badge ${submitted === 0 ? "tier-good" : "tier-low"}">${esc(label)}</span>${submittedNote ? ` — ${esc(submittedNote)}` : ""}
    </div>`;
  }
  const choices = [
    { pts: 0, label: "0 pts (Valid)" },
    { pts: 2, label: "-2 pts" },
    { pts: 5, label: "-5 pts" },
    { pts: 8, label: "-8 pts" },
    { pts: 10, label: "-10 pts (Prank)" },
  ];
  return `
    <div class="lock-note" style="margin-top:8px;">
      <div class="muted" style="margin-bottom:6px;">
        Rate <strong>${esc(peerId)}</strong>'s cancellation reason (deduct points if invalid/prank):
      </div>
      <div class="row">
        ${choices.map((c) =>
          `<button type="button" class="sm ${c.pts >= 5 ? "danger" : c.pts === 0 ? "success" : "warn"}" data-cancel-rate-order="${esc(order.order_id)}" data-penalty-points="${c.pts}">${esc(c.label)}</button>`
        ).join("")}
      </div>
    </div>
  `;
}
