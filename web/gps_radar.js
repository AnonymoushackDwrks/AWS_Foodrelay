/* FoodRelay Privacy-Safe GPS Radar Widget (no maps, zero external libraries).
 *
 * Self-mounts on /receiver and /source without modifying app.js or styles.css.
 * - Uses navigator.geolocation ONLY after explicit user click.
 * - Auto-stops watching when order leaves DELIVERING, student changes, or tab closes.
 * - Displays rounded distance buckets, walking ETA, accuracy band, and "Last seen Xs ago"
 *   staleness alerts when a mobile browser locks its screen.
 * - Server never sends opposite participant's raw lat/lng back to the browser.
 */

const API_MODE_KEY = "foodrelay_api_mode";
const AWS_URL_KEY = "foodrelay_aws_api_url";
const POLL_INTERVAL_MS = 2500;
const MIN_PING_GAP_MS = 3000;
const DEMO_DROP_PIN = { lat: 10.9027, lng: 76.9006, accuracy_m: 15 };
const DEMO_START_PIN = { lat: 10.9062, lng: 76.8990, accuracy_m: 20 };

export function resolveGpsApiUrl(path, storage = globalThis.localStorage) {
  const raw = String(path ?? "");
  if (/^https?:\/\//i.test(raw)) return raw;
  try {
    if (storage?.getItem(API_MODE_KEY) === "aws") {
      const base = String(storage.getItem(AWS_URL_KEY) || "").trim().replace(/\/+$/, "");
      if (base) return `${base}${raw.startsWith("/") ? "" : "/"}${raw}`;
    }
  } catch {
    // Ignore storage denial and stay same-origin.
  }
  return raw;
}

export function detectRoleAndStudent(loc = globalThis.location) {
  const pathname = String(loc?.pathname || "");
  let role = null;
  if (pathname.startsWith("/source")) role = "source";
  else if (pathname.startsWith("/receiver")) role = "receiver";
  if (!role) return null;
  const params = new URLSearchParams(loc?.search || "");
  const studentId = params.get("student") || (role === "source" ? "ST04" : "ST01");
  return { role, studentId };
}

export function interpolateDemoPoint(stepIndex, totalSteps = 5) {
  const t = Math.min(1, Math.max(0, stepIndex / Math.max(1, totalSteps)));
  return {
    lat: DEMO_START_PIN.lat + (DEMO_DROP_PIN.lat - DEMO_START_PIN.lat) * t,
    lng: DEMO_START_PIN.lng + (DEMO_DROP_PIN.lng - DEMO_START_PIN.lng) * t,
    accuracy_m: stepIndex >= totalSteps ? 10 : 20,
  };
}

export function stageTone(stage, stale) {
  if (stale) return "stale";
  if (stage === "ARRIVING" || stage === "NEAR") return "arriving";
  if (stage === "APPROACHING" || stage === "EN_ROUTE" || stage === "FAR") return "live";
  return "idle";
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function injectStyles(doc) {
  if (doc.getElementById("gps-radar-styles")) return;
  const style = doc.createElement("style");
  style.id = "gps-radar-styles";
  style.textContent = `
    .gps-radar-card {
      margin: 14px 0;
      padding: 14px 16px;
      border-radius: var(--radius, 12px);
      border: 1px solid var(--border, rgba(148, 163, 184, 0.25));
      background: linear-gradient(135deg, rgba(15, 23, 42, 0.92), rgba(14, 30, 52, 0.88));
      color: var(--text, #f1f5f9);
      box-shadow: 0 8px 24px rgba(2, 6, 23, 0.28);
    }
    .gps-radar-card[hidden] { display: none !important; }
    .gps-radar-head {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 10px;
    }
    .gps-radar-title {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 15px;
      font-weight: 700;
      margin: 0;
    }
    .gps-privacy-pill {
      font-size: 11px;
      font-weight: 600;
      padding: 3px 9px;
      border-radius: 999px;
      border: 1px solid rgba(56, 189, 248, 0.35);
      background: rgba(14, 165, 233, 0.14);
      color: #7dd3fc;
      white-space: nowrap;
    }
    .gps-https-warn {
      margin: 0 0 10px;
      padding: 8px 10px;
      border-radius: 8px;
      font-size: 12px;
      background: rgba(245, 158, 11, 0.14);
      border: 1px solid rgba(245, 158, 11, 0.4);
      color: #fde68a;
    }
    .gps-order-item {
      padding: 12px;
      border-radius: 10px;
      border: 1px solid rgba(148, 163, 184, 0.2);
      background: rgba(15, 23, 42, 0.55);
      margin-top: 8px;
    }
    .gps-order-item:first-child { margin-top: 0; }
    .gps-order-top {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    .gps-main-row {
      display: flex;
      align-items: center;
      gap: 14px;
      min-width: 0;
    }
    .gps-dial {
      position: relative;
      width: 56px;
      height: 56px;
      flex: 0 0 56px;
      border-radius: 50%;
      display: grid;
      place-items: center;
      border: 2px solid rgba(56, 189, 248, 0.45);
      background: radial-gradient(circle, rgba(14, 165, 233, 0.22), rgba(15, 23, 42, 0.9));
    }
    .gps-dial::after {
      content: "";
      position: absolute;
      inset: -4px;
      border-radius: 50%;
      border: 2px solid transparent;
      pointer-events: none;
    }
    .gps-dial.tone-live::after {
      border-color: rgba(56, 189, 248, 0.45);
      animation: gpsPulse 2s ease-out infinite;
    }
    .gps-dial.tone-arriving {
      border-color: rgba(52, 211, 153, 0.85);
      background: radial-gradient(circle, rgba(16, 185, 129, 0.3), rgba(15, 23, 42, 0.9));
    }
    .gps-dial.tone-arriving::after {
      border-color: rgba(52, 211, 153, 0.65);
      animation: gpsPulse 1.2s ease-out infinite;
    }
    .gps-dial.tone-stale {
      border-color: rgba(251, 191, 36, 0.75);
      background: radial-gradient(circle, rgba(245, 158, 11, 0.2), rgba(15, 23, 42, 0.9));
    }
    @keyframes gpsPulse {
      0% { transform: scale(0.95); opacity: 0.9; }
      100% { transform: scale(1.28); opacity: 0; }
    }
    .gps-arrow {
      width: 24px;
      height: 24px;
      transition: transform 0.35s ease;
    }
    .gps-readout { min-width: 0; }
    .gps-distance {
      font-size: 20px;
      font-weight: 800;
      letter-spacing: -0.02em;
      line-height: 1.15;
    }
    .gps-meta {
      font-size: 12px;
      color: #cbd5e1;
      margin-top: 2px;
    }
    .gps-chips {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 6px;
    }
    .gps-chip {
      font-size: 11px;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(148, 163, 184, 0.16);
      color: #e2e8f0;
    }
    .gps-chip.stale {
      background: rgba(245, 158, 11, 0.22);
      color: #fde68a;
    }
    .gps-chip.arriving {
      background: rgba(16, 185, 129, 0.22);
      color: #6ee7b7;
    }
    .gps-chip.demo {
      background: rgba(168, 85, 247, 0.25);
      color: #d8b4fe;
    }
    .gps-progress-wrap {
      margin-top: 10px;
      display: grid;
      grid-template-columns: auto 1fr auto;
      align-items: center;
      gap: 8px;
      font-size: 11px;
      color: #94a3b8;
    }
    .gps-progress-track {
      position: relative;
      height: 8px;
      border-radius: 999px;
      background: rgba(148, 163, 184, 0.2);
      overflow: hidden;
    }
    .gps-progress-fill {
      height: 100%;
      border-radius: 999px;
      background: linear-gradient(90deg, #38bdf8, #34d399);
      transition: width 0.45s ease;
    }
    .gps-progress-fill.tone-stale {
      background: linear-gradient(90deg, #f59e0b, #fbbf24);
    }
    .gps-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 10px;
      align-items: center;
    }
    .gps-btn {
      appearance: none;
      border: 1px solid rgba(56, 189, 248, 0.45);
      background: rgba(14, 165, 233, 0.2);
      color: #e0f2fe;
      border-radius: 8px;
      padding: 6px 11px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .gps-btn:hover { background: rgba(14, 165, 233, 0.32); }
    .gps-btn.primary {
      background: #0284c7;
      border-color: #38bdf8;
      color: #ffffff;
    }
    .gps-btn.stop {
      background: rgba(239, 68, 68, 0.18);
      border-color: rgba(248, 113, 113, 0.5);
      color: #fecaca;
    }
    .gps-btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .gps-notice {
      font-size: 12px;
      color: #cbd5e1;
      margin: 8px 0 0;
    }
    .gps-notice.stale { color: #fde68a; }
    .gps-notice.err { color: #fca5a5; }
    .gps-demo-details {
      margin-top: 8px;
      font-size: 11.5px;
      color: #94a3b8;
    }
    .gps-demo-details summary { cursor: pointer; }
    .gps-demo-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  `;
  doc.head.append(style);
}

function dialIconSvg(bearingDeg, tone) {
  const color = tone === "arriving" ? "#6ee7b7" : tone === "stale" ? "#fde68a" : "#7dd3fc";
  if (typeof bearingDeg === "number" && Number.isFinite(bearingDeg)) {
    return `
      <svg class="gps-arrow" viewBox="0 0 24 24" style="transform: rotate(${bearingDeg}deg);" aria-hidden="true">
        <path d="M12 2L19 20L12 16L5 20L12 2Z" fill="${color}" />
      </svg>
    `;
  }
  return `
    <svg class="gps-arrow" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="5" fill="${color}" opacity="0.9" />
      <circle cx="12" cy="12" r="9" fill="none" stroke="${color}" stroke-width="1.6" opacity="0.45" />
    </svg>
  `;
}

function makeOrderMarkup(order, role, state) {
  const tone = stageTone(order.proximity_stage, order.stale);
  const watchingThis = state.watchingOrderId === order.order_id;
  const distText = order.distance_label || (
    order.proximity_stage === "WAITING_PIN" ? "Waiting for drop pin"
      : order.proximity_stage === "WAITING_CARRIER" ? "Waiting for live GPS"
      : "Radar idle"
  );
  const metaParts = [`${order.order_id} · ${order.food || "Order"} → ${order.location || "Campus drop"}`];
  if (order.eta_label) metaParts.push(order.eta_label);
  if (order.bearing_label && order.distance_m > 25) metaParts.push(`Bearing ${order.bearing_label}`);

  const chips = [];
  if (order.status) chips.push(`<span class="gps-chip">${escapeHtml(order.status)}</span>`);
  if (order.age_label) {
    chips.push(`<span class="gps-chip ${order.stale ? "stale" : ""}">${escapeHtml(order.age_label)}</span>`);
  }
  if (order.accuracy_label) {
    chips.push(`<span class="gps-chip">GPS ${escapeHtml(order.accuracy_label)}</span>`);
  }
  if (order.proximity_stage === "ARRIVING") {
    chips.push(`<span class="gps-chip arriving">Almost at handoff</span>`);
  }
  if (order.simulated) {
    chips.push(`<span class="gps-chip demo">DEMO</span>`);
  }

  const progressBar = typeof order.progress_pct === "number"
    ? `
      <div class="gps-progress-wrap" aria-label="Estimated walk progress">
        <span>${escapeHtml(order.canteen || "Canteen")}</span>
        <div class="gps-progress-track">
          <div class="gps-progress-fill tone-${tone}" style="width:${order.progress_pct}%"></div>
        </div>
        <span>${order.progress_pct}%</span>
      </div>
    `
    : "";

  const buttons = [];
  if (role === "source") {
    if (watchingThis) {
      buttons.push(`<button type="button" class="gps-btn stop" data-gps-action="stop" data-order-id="${escapeHtml(order.order_id)}">Stop Sharing GPS</button>`);
    } else if (order.can_share_carrier) {
      buttons.push(`<button type="button" class="gps-btn primary" data-gps-action="start-watch" data-order-id="${escapeHtml(order.order_id)}">Share Live GPS</button>`);
      if (order.carrier_sharing) {
        buttons.push(`<button type="button" class="gps-btn stop" data-gps-action="stop" data-order-id="${escapeHtml(order.order_id)}">Clear Location</button>`);
      }
    }
  } else {
    buttons.push(`<button type="button" class="gps-btn primary" data-gps-action="pin-once" data-order-id="${escapeHtml(order.order_id)}">${order.receiver_pin_set ? "Update My Drop Pin" : "Pin My Drop-Off"}</button>`);
    if (order.receiver_pin_set) {
      buttons.push(`<button type="button" class="gps-btn stop" data-gps-action="stop" data-order-id="${escapeHtml(order.order_id)}">Clear Pin</button>`);
    }
  }

  const notice = state.feedbackByOrder.get(order.order_id);
  const noticeHtml = notice
    ? `<p class="gps-notice ${notice.isError ? "err" : ""}" role="status">${escapeHtml(notice.text)}</p>`
    : order.notice
      ? `<p class="gps-notice ${order.stale ? "stale" : ""}">${escapeHtml(order.notice)}</p>`
      : "";

  const demoStep = state.demoStepByOrder.get(order.order_id) ?? 0;
  const demoControls = role === "source" && order.can_share_carrier
    ? `<button type="button" class="gps-btn" data-gps-action="demo-step" data-order-id="${escapeHtml(order.order_id)}">Simulate Step (${Math.min(demoStep + 1, 5)}/5)</button>`
    : role === "receiver"
      ? `<button type="button" class="gps-btn" data-gps-action="demo-pin" data-order-id="${escapeHtml(order.order_id)}">Use Demo Campus Pin</button>`
      : "";

  const demoHtml = demoControls
    ? `<details class="gps-demo-details"><summary>Indoor demo mode (no real GPS needed)</summary><div class="gps-demo-row">${demoControls}</div></details>`
    : "";

  return `
    <div class="gps-order-item" data-gps-order="${escapeHtml(order.order_id)}">
      <div class="gps-order-top">
        <div class="gps-main-row">
          <div class="gps-dial tone-${tone}" title="${escapeHtml(order.bearing_label ? `Direction ${order.bearing_label}` : "GPS radar")}">
            ${dialIconSvg(order.bearing_deg, tone)}
          </div>
          <div class="gps-readout">
            <div class="gps-distance">${escapeHtml(distText)}</div>
            <div class="gps-meta">${escapeHtml(metaParts.join(" · "))}</div>
            <div class="gps-chips">${chips.join("")}</div>
          </div>
        </div>
      </div>
      ${progressBar}
      <div class="gps-actions">${buttons.join("")}</div>
      ${noticeHtml}
      ${demoHtml}
    </div>
  `;
}

export function mountGpsRadar(doc = globalThis.document, win = globalThis.window) {
  if (!doc || !win) return null;
  const info = detectRoleAndStudent(win.location);
  if (!info) return null;

  injectStyles(doc);
  const card = doc.createElement("section");
  card.id = "gpsRadarCard";
  card.className = "gps-radar-card";
  card.setAttribute("aria-label", "Live GPS Radar");
  card.hidden = true;

  const isInsecure = win.isSecureContext === false;
  card.innerHTML = `
    <div class="gps-radar-head">
      <h2 class="gps-radar-title">
        <span aria-hidden="true">◉</span>
        <span>Live GPS Radar (No Map)</span>
      </h2>
      <span class="gps-privacy-pill">No raw coords shared · Auto-clears on OTP</span>
    </div>
    ${isInsecure ? `<p class="gps-https-warn" role="alert">Live GPS requires HTTPS in browsers (localhost and your AWS HTTPS URL work automatically). You can still use Indoor Demo Mode below.</p>` : ""}
    <div id="gpsRadarBody"></div>
  `;

  const anchorList = doc.getElementById(info.role === "source" ? "myCarrierOrders" : "myOrdersList");
  const anchorCard = anchorList?.closest?.("section.card");
  if (anchorCard?.parentNode) {
    anchorCard.parentNode.insertBefore(card, anchorCard);
  } else {
    (doc.querySelector("main") || doc.body).append(card);
  }

  const bodyEl = card.querySelector("#gpsRadarBody");
  const state = {
    role: info.role,
    studentId: info.studentId,
    watchId: null,
    watchingOrderId: null,
    lastSentAt: 0,
    inFlight: false,
    orders: [],
    feedbackByOrder: new Map(),
    demoStepByOrder: new Map(),
  };

  function setFeedback(orderId, text, isError = false) {
    state.feedbackByOrder.set(orderId, { text, isError });
    render();
  }

  function stopBrowserWatch() {
    if (state.watchId !== null && win.navigator?.geolocation?.clearWatch) {
      win.navigator.geolocation.clearWatch(state.watchId);
    }
    state.watchId = null;
    state.watchingOrderId = null;
  }

  async function postGps(path, payload) {
    const res = await win.fetch(resolveGpsApiUrl(path), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `GPS request failed (${res.status})`);
    }
    return data.data;
  }

  async function sendPin(orderId, coords, simulated = false) {
    const updated = await postGps("/api/gps/update", {
      student_id: state.studentId,
      order_id: orderId,
      role: state.role,
      lat: coords.lat,
      lng: coords.lng,
      accuracy_m: coords.accuracy_m ?? null,
      simulated,
    });
    state.feedbackByOrder.delete(orderId);
    state.orders = state.orders.map((o) => (o.order_id === orderId ? updated : o));
    render();
  }

  function startWatch(orderId) {
    if (!win.navigator?.geolocation?.watchPosition) {
      setFeedback(orderId, "This browser does not support Geolocation. Use Indoor Demo Mode below.", true);
      return;
    }
    stopBrowserWatch();
    state.watchingOrderId = orderId;
    state.lastSentAt = 0;
    setFeedback(orderId, "Waiting for GPS lock… (Keep screen awake for continuous updates.)");
    state.watchId = win.navigator.geolocation.watchPosition(
      async (pos) => {
        const nowMs = Date.now();
        if (nowMs - state.lastSentAt < MIN_PING_GAP_MS) return;
        state.lastSentAt = nowMs;
        try {
          await sendPin(orderId, {
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            accuracy_m: pos.coords.accuracy,
          });
        } catch (err) {
          setFeedback(orderId, err.message, true);
          stopBrowserWatch();
        }
      },
      (err) => {
        const msg = err?.code === 1
          ? "Location permission denied. Enable it in browser settings or use Indoor Demo Mode."
          : "GPS signal unavailable right now. Try moving near open sky or use Indoor Demo Mode.";
        setFeedback(orderId, msg, true);
        stopBrowserWatch();
      },
      { enableHighAccuracy: true, maximumAge: 3000, timeout: 10000 },
    );
    render();
  }

  function pinOnce(orderId) {
    if (!win.navigator?.geolocation?.getCurrentPosition) {
      setFeedback(orderId, "This browser does not support Geolocation. Use Indoor Demo Mode below.", true);
      return;
    }
    setFeedback(orderId, "Getting your drop-off pin…");
    win.navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          await sendPin(orderId, {
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            accuracy_m: pos.coords.accuracy,
          });
        } catch (err) {
          setFeedback(orderId, err.message, true);
        }
      },
      () => {
        setFeedback(orderId, "Could not read your GPS pin. Allow permission or use Indoor Demo Mode.", true);
      },
      { enableHighAccuracy: true, maximumAge: 10000, timeout: 10000 },
    );
  }

  async function stopSharing(orderId) {
    if (state.watchingOrderId === orderId) stopBrowserWatch();
    try {
      const updated = await postGps("/api/gps/stop", {
        student_id: state.studentId,
        order_id: orderId,
        role: state.role,
      });
      state.feedbackByOrder.delete(orderId);
      state.demoStepByOrder.delete(orderId);
      state.orders = state.orders.map((o) => (o.order_id === orderId ? updated : o));
      render();
    } catch (err) {
      setFeedback(orderId, err.message, true);
    }
  }

  async function demoStep(orderId) {
    const nextStep = Math.min(5, (state.demoStepByOrder.get(orderId) ?? -1) + 1);
    state.demoStepByOrder.set(orderId, nextStep);
    try {
      await sendPin(orderId, interpolateDemoPoint(nextStep, 5), true);
    } catch (err) {
      setFeedback(orderId, err.message, true);
    }
  }

  async function demoPin(orderId) {
    try {
      await sendPin(orderId, DEMO_DROP_PIN, true);
    } catch (err) {
      setFeedback(orderId, err.message, true);
    }
  }

  function render() {
    if (!state.orders.length) {
      card.hidden = true;
      bodyEl.innerHTML = "";
      return;
    }
    card.hidden = false;
    const openDetails = new Set(
      Array.from(bodyEl.querySelectorAll("details[open]"))
        .map((d) => d.closest("[data-gps-order]")?.dataset.gpsOrder)
        .filter(Boolean),
    );
    bodyEl.innerHTML = state.orders.map((o) => makeOrderMarkup(o, state.role, state)).join("");
    openDetails.forEach((oid) => {
      const det = bodyEl.querySelector(`[data-gps-order="${oid}"] details`);
      if (det) det.open = true;
    });
  }

  async function poll() {
    const latest = detectRoleAndStudent(win.location);
    if (latest && latest.studentId !== state.studentId) {
      stopBrowserWatch();
      state.studentId = latest.studentId;
      state.role = latest.role;
      state.feedbackByOrder.clear();
      state.demoStepByOrder.clear();
    }
    if (state.inFlight) return;
    state.inFlight = true;
    try {
      const url = resolveGpsApiUrl(
        `/api/gps/status?role=${encodeURIComponent(state.role)}&student_id=${encodeURIComponent(state.studentId)}`,
      );
      const res = await win.fetch(url, { cache: "no-store" });
      if (!res.ok) return;
      const json = await res.json();
      if (!json?.ok) return;
      state.orders = Array.isArray(json.data?.orders) ? json.data.orders : [];
      if (
        state.watchingOrderId &&
        !state.orders.some((o) => o.order_id === state.watchingOrderId && o.can_share_carrier)
      ) {
        stopBrowserWatch();
      }
      render();
    } catch {
      // Quietly retry on next tick when offline / switching tabs.
    } finally {
      state.inFlight = false;
    }
  }

  card.addEventListener("click", (ev) => {
    const btn = ev.target?.closest?.("[data-gps-action]");
    if (!btn) return;
    const action = btn.dataset.gpsAction;
    const orderId = btn.dataset.orderId;
    if (!orderId) return;
    if (action === "start-watch") startWatch(orderId);
    else if (action === "pin-once") pinOnce(orderId);
    else if (action === "stop") stopSharing(orderId);
    else if (action === "demo-step") demoStep(orderId);
    else if (action === "demo-pin") demoPin(orderId);
  });

  win.addEventListener("popstate", poll);
  win.addEventListener("pagehide", stopBrowserWatch);
  win.addEventListener("beforeunload", stopBrowserWatch);

  poll();
  const timer = win.setInterval(poll, POLL_INTERVAL_MS);
  return { stop: () => { win.clearInterval(timer); stopBrowserWatch(); }, poll, card };
}

if (typeof document !== "undefined" && typeof window !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => mountGpsRadar(document, window), { once: true });
  } else {
    mountGpsRadar(document, window);
  }
}
