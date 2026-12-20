/* SantaRelay Privacy-Safe GPS Radar Widget (no external map libraries).
 *
 * Self-mounts cleanly on /, /receiver, and /source without modifying app.js, map.js, or styles.css.
 * - Uses navigator.geolocation ONLY after explicit user click (explicit consent).
 * - Auto-stops watching when order leaves DELIVERING, role/student changes, user signs out, or tab closes.
 * - Displays rounded distance buckets, compass bearing, walking ETA, accuracy band, and "Last seen Xs ago"
 *   staleness alerts when a mobile browser locks its screen.
 * - Server never sends opposite participant's raw lat/lng back to the browser.
 */

const API_MODE_KEY = "foodrelay_api_mode";
const AWS_URL_KEY = "foodrelay_aws_api_url";
const REAL_SESSION_KEY = "santarelay_session_v1";
const POLL_INTERVAL_MS = 2500;
const MIN_PING_GAP_MS = 3000;
const EXACT_MIN_PING_GAP_MS = 1000;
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

export function detectContext(loc = globalThis.location, doc = globalThis.document, storage = globalThis.localStorage) {
  const pathname = String(loc?.pathname || "/");
  if (pathname.startsWith("/source")) {
    const params = new URLSearchParams(loc?.search || "");
    return {
      surface: "simulator",
      role: "source",
      studentId: (params.get("student") || "ST04").toUpperCase(),
    };
  }
  if (pathname.startsWith("/receiver")) {
    const params = new URLSearchParams(loc?.search || "");
    return {
      surface: "simulator",
      role: "receiver",
      studentId: (params.get("student") || "ST01").toUpperCase(),
    };
  }
  // Real SantaRelay app at / or /index.html or /app
  if (pathname === "/" || pathname === "/index.html" || pathname === "/app") {
    const appShell = doc?.getElementById?.("appShell");
    if (appShell && appShell.hidden) return null;
    try {
      const raw = storage?.getItem?.(REAL_SESSION_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      const studentId = String(parsed?.student_id || "").trim();
      if (!studentId) return null;
      const santaBtn = doc?.getElementById?.("modeSantaBtn");
      const santaView = doc?.getElementById?.("santaModeView");
      const isSanta = Boolean(
        santaBtn?.classList?.contains?.("active") || (santaView && santaView.hidden === false),
      );
      return {
        surface: "real_app",
        role: isSanta ? "source" : "receiver",
        studentId,
      };
    } catch {
      return null;
    }
  }
  return null;
}

export function detectRoleAndStudent(loc = globalThis.location, doc = globalThis.document, storage = globalThis.localStorage) {
  const ctx = detectContext(loc, doc, storage);
  return ctx ? { role: ctx.role, studentId: ctx.studentId } : null;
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
    .sr-gps-card {
      margin: 12px 0;
      padding: 14px 16px;
      border-radius: var(--radius-card, 20px);
      border: 1px solid var(--border, #2b3f60);
      background:
        radial-gradient(360px 140px at 95% 0%, rgba(103, 232, 249, 0.08), transparent 65%),
        linear-gradient(180deg, rgba(22, 36, 61, 0.96), rgba(16, 28, 49, 0.98));
      color: var(--text, #f8fafc);
      box-shadow: var(--shadow-card, 0 10px 28px rgba(4, 9, 20, 0.36));
      font-family: var(--font-sans, "Inter", system-ui, sans-serif);
    }
    .sr-gps-card[hidden] { display: none !important; }
    .sr-gps-head {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .sr-gps-head-left {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
      flex-wrap: wrap;
    }
    .sr-gps-title {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      font-size: 15px;
      font-weight: 700;
      margin: 0;
      color: var(--text, #f8fafc);
      letter-spacing: -0.015em;
    }
    .sr-gps-head-right {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .sr-gps-summary-pill {
      font-size: 11px;
      font-weight: 700;
      padding: 3px 9px;
      border-radius: 9999px;
      border: 1px solid rgba(103, 232, 249, 0.4);
      background: rgba(103, 232, 249, 0.12);
      color: var(--frost-cyan, #67e8f9);
      white-space: nowrap;
    }
    .sr-gps-summary-pill.tone-arriving {
      border-color: rgba(33, 160, 104, 0.6);
      background: rgba(33, 160, 104, 0.18);
      color: #86efac;
    }
    .sr-gps-summary-pill.tone-stale {
      border-color: rgba(245, 196, 81, 0.55);
      background: rgba(245, 196, 81, 0.15);
      color: var(--candlelight, #f5c451);
    }
    .sr-gps-collapse-btn {
      min-height: 28px;
      padding: 3px 10px;
      border-radius: 9999px;
      border: 1px solid var(--border, #2b3f60);
      background: var(--midnight-start, #0b1526);
      color: var(--muted, #bccbde);
      font-size: 11.5px;
      font-weight: 600;
      cursor: pointer;
    }
    .sr-gps-collapse-btn:hover {
      border-color: var(--candlelight, #f5c451);
      color: var(--text, #f8fafc);
    }
    .sr-gps-body {
      margin-top: 10px;
    }
    .sr-gps-body[hidden] { display: none !important; }
    .sr-gps-privacy-note {
      margin: 0 0 8px;
      font-size: 11.5px;
      color: var(--muted, #bccbde);
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .sr-gps-https-warn {
      margin: 0 0 10px;
      padding: 8px 10px;
      border-radius: 10px;
      font-size: 12px;
      background: rgba(245, 196, 81, 0.12);
      border: 1px solid rgba(245, 196, 81, 0.45);
      color: #fde68a;
    }
    .sr-gps-order-item {
      padding: 12px;
      border-radius: 14px;
      border: 1px solid var(--border-subtle, #223452);
      background: rgba(11, 21, 38, 0.68);
      margin-top: 8px;
    }
    .sr-gps-order-item:first-child { margin-top: 0; }
    .sr-gps-main-row {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
    }
    .sr-gps-dial {
      position: relative;
      width: 58px;
      height: 58px;
      flex: 0 0 58px;
      border-radius: 50%;
      display: grid;
      place-items: center;
      border: 2px solid rgba(103, 232, 249, 0.58);
      box-shadow: 0 0 16px rgba(103, 232, 249, 0.22), inset 0 0 12px rgba(103, 232, 249, 0.14);
      background:
        repeating-radial-gradient(circle, rgba(103, 232, 249, 0.14) 0 1px, transparent 1px 11px),
        radial-gradient(circle, rgba(103, 232, 249, 0.24), rgba(8, 19, 38, 0.96));
    }
    .sr-gps-dial::after {
      content: "";
      position: absolute;
      inset: -4px;
      border-radius: 50%;
      border: 2px solid transparent;
      pointer-events: none;
    }
    .sr-gps-dial.tone-live::after {
      border-color: rgba(103, 232, 249, 0.48);
      animation: srGpsPulse 2s ease-out infinite;
    }
    .sr-gps-dial.tone-arriving {
      border-color: rgba(33, 160, 104, 0.85);
      background: radial-gradient(circle, rgba(33, 160, 104, 0.28), rgba(11, 21, 38, 0.92));
    }
    .sr-gps-dial.tone-arriving::after {
      border-color: rgba(33, 160, 104, 0.65);
      animation: srGpsPulse 1.2s ease-out infinite;
    }
    .sr-gps-dial.tone-stale {
      border-color: rgba(245, 196, 81, 0.78);
      background: radial-gradient(circle, rgba(245, 196, 81, 0.2), rgba(11, 21, 38, 0.92));
    }
    @keyframes srGpsPulse {
      0% { transform: scale(0.95); opacity: 0.9; }
      100% { transform: scale(1.26); opacity: 0; }
    }
    .sr-gps-arrow {
      width: 22px;
      height: 22px;
      transition: transform 0.35s ease;
    }
    .sr-gps-readout { min-width: 0; flex: 1; }
    .sr-gps-distance {
      font-size: 18px;
      font-weight: 800;
      letter-spacing: -0.02em;
      line-height: 1.2;
      color: var(--text, #f8fafc);
    }
    .sr-gps-meta {
      font-size: 12px;
      color: var(--muted, #bccbde);
      margin-top: 2px;
      overflow-wrap: anywhere;
    }
    .sr-gps-chips {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 6px;
    }
    .sr-gps-chip {
      font-size: 11px;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 9999px;
      background: rgba(143, 166, 194, 0.16);
      color: var(--text, #f8fafc);
    }
    .sr-gps-chip.live {
      background: rgba(33, 160, 104, 0.22);
      color: #86efac;
    }
    .sr-gps-chip.stale {
      background: rgba(245, 196, 81, 0.2);
      color: var(--candlelight, #f5c451);
    }
    .sr-gps-chip.arriving {
      background: rgba(33, 160, 104, 0.26);
      color: #86efac;
    }
    .sr-gps-chip.demo {
      background: rgba(196, 181, 253, 0.2);
      color: var(--purple, #c4b5fd);
    }
    .sr-gps-progress-wrap {
      margin-top: 10px;
      display: grid;
      grid-template-columns: auto 1fr auto;
      align-items: center;
      gap: 8px;
      font-size: 11px;
      color: var(--muted, #bccbde);
    }
    .sr-gps-progress-track {
      position: relative;
      height: 7px;
      border-radius: 9999px;
      background: rgba(43, 63, 96, 0.65);
      overflow: hidden;
    }
    .sr-gps-progress-fill {
      height: 100%;
      border-radius: 9999px;
      background: linear-gradient(90deg, #67e8f9, #21a068);
      transition: width 0.45s ease;
    }
    .sr-gps-progress-fill.tone-stale {
      background: linear-gradient(90deg, #f5c451, #fbbf24);
    }
    .sr-gps-graph-card {
      margin-top: 10px;
      padding: 10px 12px;
      border-radius: 12px;
      background: linear-gradient(180deg, rgba(9, 20, 38, 0.92), rgba(14, 30, 56, 0.85));
      border: 1px solid rgba(103, 232, 249, 0.28);
      box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
    }
    .sr-gps-graph-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      font-size: 11px;
      font-weight: 700;
      color: var(--muted, #bccbde);
      margin-bottom: 6px;
    }
    .sr-gps-graph-delta {
      font-size: 11px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 9999px;
      background: rgba(103, 232, 249, 0.16);
      color: #67e8f9;
    }
    .sr-gps-graph-delta.closer {
      background: rgba(33, 160, 104, 0.24);
      color: #86efac;
    }
    .sr-gps-graph-delta.away {
      background: rgba(245, 196, 81, 0.22);
      color: #f5c451;
    }
    .sr-gps-graph-svg {
      display: block;
      width: 100%;
      height: 76px;
      overflow: visible;
    }
    .sr-gps-graph-foot {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 10.5px;
      color: var(--subtle, #8fa6c2);
      margin-top: 4px;
    }
    .sr-gps-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 7px;
      margin-top: 10px;
      align-items: center;
    }
    .sr-gps-btn {
      appearance: none;
      min-height: 34px;
      border: 1px solid rgba(103, 232, 249, 0.45);
      background: rgba(103, 232, 249, 0.14);
      color: var(--frost-cyan, #67e8f9);
      border-radius: 10px;
      padding: 6px 12px;
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
    }
    .sr-gps-btn:hover { background: rgba(103, 232, 249, 0.24); }
    .sr-gps-btn.primary {
      background: var(--pine, #21a068);
      border-color: #34d399;
      color: var(--on-pine, #062116);
    }
    .sr-gps-btn.track {
      background: var(--candlelight, #f5c451);
      border-color: var(--candlelight, #f5c451);
      color: var(--on-candlelight, #0b1526);
    }
    .sr-gps-btn.stop {
      background: rgba(217, 65, 78, 0.18);
      border-color: rgba(217, 65, 78, 0.55);
      color: #fecaca;
    }
    .sr-gps-btn:disabled { opacity: 0.5; cursor: not-allowed; }
    .sr-gps-notice {
      font-size: 12px;
      color: var(--muted, #bccbde);
      margin: 8px 0 0;
    }
    .sr-gps-notice.stale { color: var(--candlelight, #f5c451); }
    .sr-gps-notice.err { color: #fca5a5; }
    .sr-gps-demo-details {
      margin-top: 8px;
      font-size: 11.5px;
      color: var(--subtle, #8fa6c2);
    }
    .sr-gps-demo-details summary { cursor: pointer; }
    .sr-gps-demo-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
    .sr-gps-exact-row {
      margin-top: 8px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 11.5px;
      color: var(--subtle, #8fa6c2);
    }
    .sr-gps-exact-toggle {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      cursor: pointer;
      color: var(--candlelight, #f5c451);
      font-weight: 600;
    }
    .sr-gps-exact-box {
      margin-top: 8px;
      padding: 8px 10px;
      border-radius: 10px;
      border: 1px dashed rgba(245, 196, 81, 0.55);
      background: rgba(245, 196, 81, 0.08);
      font-family: var(--font-mono, monospace);
      font-size: 11.5px;
      color: #fde68a;
      overflow-wrap: anywhere;
    }
    .sr-gps-exact-box a {
      color: var(--frost-cyan, #67e8f9);
      text-decoration: underline;
      margin-left: 6px;
    }
  `;
  doc.head.append(style);
}

function dialIconSvg(bearingDeg, tone) {
  const color = tone === "arriving" ? "#86efac" : tone === "stale" ? "#f5c451" : "#67e8f9";
  if (typeof bearingDeg === "number" && Number.isFinite(bearingDeg)) {
    return `
      <svg class="sr-gps-arrow" viewBox="0 0 24 24" style="transform: rotate(${bearingDeg}deg);" aria-hidden="true">
        <path d="M12 2L19 20L12 16L5 20L12 2Z" fill="${color}" />
      </svg>
    `;
  }
  return `
    <svg class="sr-gps-arrow" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="5" fill="${color}" opacity="0.9" />
      <circle cx="12" cy="12" r="9" fill="none" stroke="${color}" stroke-width="1.6" opacity="0.45" />
    </svg>
  `;
}

function availabilityLabel(role, order, state) {
  if (state.availabilityState === "denied") return "GPS Permission Denied";
  if (state.availabilityState === "unavailable") return "GPS Unavailable";
  if (state.availabilityState === "unsupported") return "No Browser GPS";
  if (order.real_gps_enabled === false) return "Real GPS Disabled (Auth)";
  if (role === "source") {
    if (state.watchingOrderId === order.order_id || order.carrier_sharing) return "Sharing Live";
    return order.can_share_carrier ? "GPS Ready" : "Unlocks on Delivering";
  }
  if (order.carrier_sharing && order.receiver_pin_set) return order.stale ? "Signal Paused" : "Tracking Live";
  return order.receiver_pin_set ? "Drop Pin Saved" : "Pin Optional";
}

function formatMetersCompact(meters) {
  const m = Math.max(0, Math.round(Number(meters) || 0));
  if (m >= 1000) return `${(m / 1000).toFixed(2)} km`;
  return `${m} m`;
}

function recordDistanceHistory(orders, historyMap) {
  const activeIds = new Set();
  const now = Date.now();
  for (const order of orders) {
    if (
      !order ||
      order.simulated ||
      !order.carrier_sharing ||
      !order.receiver_pin_set ||
      typeof order.distance_m !== "number" ||
      !Number.isFinite(order.distance_m)
    ) {
      continue;
    }
    activeIds.add(order.order_id);
    const list = historyMap.get(order.order_id) || [];
    const last = list[list.length - 1];
    if (!last || last.d !== order.distance_m || now - last.t >= 3000) {
      list.push({ t: now, d: order.distance_m });
      if (list.length > 36) list.shift();
      historyMap.set(order.order_id, list);
    }
  }
  for (const oid of Array.from(historyMap.keys())) {
    if (!activeIds.has(oid)) historyMap.delete(oid);
  }
}

function renderDistanceGraph(order, history, tone) {
  if (
    order.simulated ||
    !order.carrier_sharing ||
    !order.receiver_pin_set ||
    typeof order.distance_m !== "number" ||
    !Number.isFinite(order.distance_m)
  ) {
    return "";
  }
  const pts = Array.isArray(history) && history.length > 0
    ? history
    : [{ t: Date.now(), d: order.distance_m }];
  const startDist = pts[0].d;
  const nowDist = pts[pts.length - 1].d;
  const delta = startDist - nowDist;
  const maxDist = Math.max(...pts.map((p) => p.d), 10);

  const W = 280;
  const H = 76;
  const padX = 8;
  const padTop = 8;
  const padBot = 12;
  const plotW = W - padX * 2;
  const plotH = H - padTop - padBot;

  const coords = pts.map((p, idx) => {
    const x = pts.length === 1
      ? padX + plotW * 0.5
      : padX + (idx / (pts.length - 1)) * plotW;
    const ratio = Math.max(0, Math.min(1, p.d / maxDist));
    const y = padTop + (1 - ratio) * plotH;
    return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)) };
  });

  const linePoints = coords.map((c) => `${c.x},${c.y}`).join(" ");
  const baselineY = padTop + plotH;
  const areaPoints = coords.length === 1
    ? `${padX},${baselineY} ${coords[0].x},${coords[0].y} ${W - padX},${baselineY}`
    : `${coords[0].x},${baselineY} ${linePoints} ${coords[coords.length - 1].x},${baselineY}`;
  const lastPt = coords[coords.length - 1];

  const deltaCls = delta > 2 ? "closer" : delta < -2 ? "away" : "";
  const strokeColor = tone === "stale"
    ? "#f5c451"
    : delta > 2 || tone === "arriving"
      ? "#34d399"
      : "#67e8f9";
  const deltaLabel = delta > 2
    ? `↓ ${formatMetersCompact(delta)} closer`
    : delta < -2
      ? `↑ +${formatMetersCompact(Math.abs(delta))} farther`
      : `Live · ${formatMetersCompact(nowDist)}`;
  const gradId = `srDistGrad_${String(order.order_id || "x").replace(/[^a-zA-Z0-9_-]/g, "_")}`;

  return `
    <div class="sr-gps-graph-card" aria-label="Live distance decreasing graph">
      <div class="sr-gps-graph-head">
        <span>📉 Live Distance Trend</span>
        <span class="sr-gps-graph-delta ${deltaCls}">${escapeHtml(deltaLabel)}</span>
      </div>
      <svg class="sr-gps-graph-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${strokeColor}" stop-opacity="0.38" />
            <stop offset="100%" stop-color="${strokeColor}" stop-opacity="0.02" />
          </linearGradient>
        </defs>
        <line x1="${padX}" y1="${baselineY}" x2="${W - padX}" y2="${baselineY}" stroke="rgba(134,239,172,0.35)" stroke-width="1" stroke-dasharray="4 3" />
        <polygon points="${areaPoints}" fill="url(#${gradId})" />
        ${coords.length > 1 ? `<polyline points="${linePoints}" fill="none" stroke="${strokeColor}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />` : ""}
        <circle cx="${lastPt.x}" cy="${lastPt.y}" r="4.2" fill="${strokeColor}" stroke="#0b1526" stroke-width="1.5" />
      </svg>
      <div class="sr-gps-graph-foot">
        <span>Start: ${escapeHtml(formatMetersCompact(startDist))}</span>
        <span>Drop-off: 0 m</span>
        <span>Now: ${escapeHtml(formatMetersCompact(nowDist))}</span>
      </div>
    </div>
  `;
}

function makeOrderMarkup(order, role, state) {
  const tone = stageTone(order.proximity_stage, order.stale);
  const watchingThis = state.watchingOrderId === order.order_id;
  const distText = order.distance_label || (
    order.proximity_stage === "WAITING_PIN"
      ? (role === "receiver" ? "Santa GPS is LIVE — pin your spot" : "Santa GPS live (waiting for receiver pin)")
      : order.proximity_stage === "WAITING_CARRIER" ? "Drop pin saved · waiting for Santa GPS"
      : (order.can_share_carrier ? "Ready to share live GPS" : "Radar unlocks on Delivering")
  );
  const metaParts = [`${order.order_id} · ${order.food || "Order"} → ${order.location || "Campus drop"}`];
  if (order.eta_label) metaParts.push(order.eta_label);
  if (order.bearing_label && (order.distance_m > 25 || order.exact_mode)) metaParts.push(`Dir ${order.bearing_label}`);

  const chips = [];
  const avail = availabilityLabel(role, order, state);
  const availCls = watchingThis || order.carrier_sharing ? "live" : "";
  chips.push(`<span class="sr-gps-chip ${availCls}">${escapeHtml(avail)}</span>`);
  if (order.status) chips.push(`<span class="sr-gps-chip">${escapeHtml(order.status)}</span>`);
  if (order.age_label) {
    chips.push(`<span class="sr-gps-chip ${order.stale ? "stale" : ""}">${escapeHtml(order.age_label)}</span>`);
  }
  if (order.accuracy_label) {
    chips.push(`<span class="sr-gps-chip">GPS ${escapeHtml(order.accuracy_label)}</span>`);
  }
  if (order.proximity_stage === "ARRIVING") {
    chips.push(`<span class="sr-gps-chip arriving">Almost at handoff</span>`);
  }
  if (order.simulated) {
    chips.push(`<span class="sr-gps-chip demo">DEMO</span>`);
  }

  const distanceGraph = renderDistanceGraph(order, state.distanceHistoryByOrder?.get(order.order_id), tone);

  const progressBar = !order.simulated && typeof order.progress_pct === "number"
    ? `
      <div class="sr-gps-progress-wrap" aria-label="Estimated walk progress">
        <span>${escapeHtml(order.canteen || "Pickup")}</span>
        <div class="sr-gps-progress-track">
          <div class="sr-gps-progress-fill tone-${tone}" style="width:${order.progress_pct}%"></div>
        </div>
        <span>${order.progress_pct}%</span>
      </div>
    `
    : "";

  const buttons = [];
  const realAllowed = order.real_gps_enabled !== false;
  if (role === "source") {
    if (watchingThis) {
      buttons.push(`<button type="button" class="sr-gps-btn stop" data-gps-action="stop" data-order-id="${escapeHtml(order.order_id)}">Stop Sharing Location</button>`);
    } else if (order.can_share_carrier) {
      if (realAllowed) {
        buttons.push(`<button type="button" class="sr-gps-btn primary" data-gps-action="start-watch" data-order-id="${escapeHtml(order.order_id)}">Start Sharing Location</button>`);
      }
      if (order.carrier_sharing) {
        buttons.push(`<button type="button" class="sr-gps-btn stop" data-gps-action="stop" data-order-id="${escapeHtml(order.order_id)}">Stop Sharing Location</button>`);
      }
    }
  } else {
    if (realAllowed) {
      buttons.push(`<button type="button" class="sr-gps-btn track" data-gps-action="pin-once" data-order-id="${escapeHtml(order.order_id)}">${order.receiver_pin_set ? "Update Drop-Off Pin" : "Track Santa (Pin Drop-Off)"}</button>`);
    }
    if (order.receiver_pin_set) {
      buttons.push(`<button type="button" class="sr-gps-btn stop" data-gps-action="stop" data-order-id="${escapeHtml(order.order_id)}">Clear Pin</button>`);
    }
  }

  const notice = state.feedbackByOrder.get(order.order_id);
  const noticeHtml = notice
    ? `<p class="sr-gps-notice ${notice.isError ? "err" : ""}" role="status">${escapeHtml(notice.text)}</p>`
    : !realAllowed
      ? `<p class="sr-gps-notice">Real GPS requires signed session auth in this environment. Use Simulated Demo Mode below.</p>`
      : order.notice
        ? `<p class="sr-gps-notice ${order.stale ? "stale" : ""}">${escapeHtml(order.notice)}</p>`
        : "";

  const demoStep = state.demoStepByOrder.get(order.order_id) ?? 0;
  const demoControls = role === "source" && order.can_share_carrier
    ? `<button type="button" class="sr-gps-btn" data-gps-action="demo-step" data-order-id="${escapeHtml(order.order_id)}">Simulate Step (${Math.min(demoStep + 1, 5)}/5)</button>`
    : role === "receiver"
      ? `<button type="button" class="sr-gps-btn" data-gps-action="demo-pin" data-order-id="${escapeHtml(order.order_id)}">Use Demo Campus Pin</button>`
      : "";

  const demoHtml = demoControls
    ? `<details class="sr-gps-demo-details"${state.availabilityState === "denied" || state.availabilityState === "unavailable" || order.real_gps_enabled === false ? " open" : ""}><summary>Simulated GPS Demo Mode (separate from real GPS)</summary><div class="sr-gps-demo-row">${demoControls}</div></details>`
    : "";

  let exactDebugHtml = "";
  if (order.exact_mode && order.exact_debug) {
    const c = order.exact_debug.carrier;
    const r = order.exact_debug.receiver;
    const lines = [];
    if (c) {
      lines.push(`Santa: ${c.lat.toFixed(6)}, ${c.lng.toFixed(6)} (±${c.accuracy_m ?? "?"} m) <a href="https://maps.google.com/?q=${c.lat},${c.lng}" target="_blank" rel="noopener">Maps ↗</a>`);
    }
    if (r) {
      lines.push(`Drop: ${r.lat.toFixed(6)}, ${r.lng.toFixed(6)} (±${r.accuracy_m ?? "?"} m) <a href="https://maps.google.com/?q=${r.lat},${r.lng}" target="_blank" rel="noopener">Maps ↗</a>`);
    }
    if (lines.length) {
      exactDebugHtml = `<div class="sr-gps-exact-box"><strong>🧪 Exact Test Mode (Privacy Off):</strong><br/>${lines.join("<br/>")}</div>`;
    }
  }

  return `
    <div class="sr-gps-order-item" data-gps-order="${escapeHtml(order.order_id)}">
      <div class="sr-gps-main-row">
        <div class="sr-gps-dial tone-${tone}" title="${escapeHtml(order.bearing_label ? `Direction ${order.bearing_label}` : "GPS radar")}">
          ${dialIconSvg(order.bearing_deg, tone)}
        </div>
        <div class="sr-gps-readout">
          <div class="sr-gps-distance">${escapeHtml(distText)}</div>
          <div class="sr-gps-meta">${escapeHtml(metaParts.join(" · "))}</div>
          <div class="sr-gps-chips">${chips.join("")}</div>
        </div>
      </div>
      ${distanceGraph}
      ${progressBar}
      <div class="sr-gps-actions">${buttons.join("")}</div>
      ${noticeHtml}
      ${exactDebugHtml}
      ${demoHtml}
    </div>
  `;
}

function placeCardForContext(doc, card, ctx) {
  if (!ctx) return;
  if (ctx.surface === "real_app") {
    if (ctx.role === "receiver") {
      const wishView = doc.getElementById("wishModeView");
      const activeWishesCard = doc.getElementById("myActiveWishesList")?.closest?.("section.sr-section-card");
      if (wishView && activeWishesCard && activeWishesCard.parentNode === wishView) {
        if (card.previousElementSibling !== activeWishesCard) {
          activeWishesCard.after(card);
        }
        return;
      }
      if (wishView && card.parentNode !== wishView) {
        wishView.prepend(card);
      }
      return;
    }
    const santaView = doc.getElementById("santaModeView");
    const activeDelivCard = doc.getElementById("santaActiveDeliveryCard");
    if (santaView && activeDelivCard && activeDelivCard.parentNode === santaView) {
      if (card.previousElementSibling !== activeDelivCard) {
        activeDelivCard.after(card);
      }
      return;
    }
    if (santaView && card.parentNode !== santaView) {
      santaView.append(card);
    }
    return;
  }

  if (card.isConnected) return;
  const anchorList = doc.getElementById(ctx.role === "source" ? "myCarrierOrders" : "myOrdersList");
  const anchorCard = anchorList?.closest?.("section.card");
  if (anchorCard?.parentNode) {
    anchorCard.parentNode.insertBefore(card, anchorCard);
  } else {
    (doc.querySelector("main") || doc.body).append(card);
  }
}

export function mountGpsRadar(doc = globalThis.document, win = globalThis.window) {
  if (!doc || !win) return null;
  const initialCtx = detectContext(win.location, doc, win.localStorage);

  injectStyles(doc);
  const card = doc.createElement("section");
  card.id = "gpsRadarCard";
  card.className = "sr-gps-card gps-radar-card";
  card.setAttribute("aria-label", "Live GPS Radar");
  card.hidden = true;

  const isInsecure = win.isSecureContext === false;
  card.innerHTML = `
    <div class="sr-gps-head">
      <div class="sr-gps-head-left">
        <h2 class="sr-gps-title">
          <span aria-hidden="true">📡</span>
          <span>Live GPS Radar</span>
        </h2>
        <span class="sr-gps-summary-pill" id="gpsRadarSummaryPill">Idle</span>
      </div>
      <div class="sr-gps-head-right">
        <button type="button" class="sr-gps-collapse-btn" id="gpsRadarToggleBtn" data-gps-toggle-collapse aria-expanded="true">Hide</button>
      </div>
    </div>
    <div class="sr-gps-body" id="gpsRadarCollapseBody">
      <p class="sr-gps-privacy-note">
        <span>🔒 Privacy-safe: shares only rounded distance &amp; direction (never raw coordinates). Auto-clears on handoff.</span>
      </p>
      ${isInsecure ? `<p class="sr-gps-https-warn" role="alert">Live GPS requires HTTPS in browsers (localhost and AWS HTTPS work automatically). Simulated Demo Mode remains available below.</p>` : ""}
      <div id="gpsRadarBody"></div>
      <div class="sr-gps-exact-row">
        <label class="sr-gps-exact-toggle" title="Local testing only: disables rounding and shows exact meters, 1° bearing, and coordinates">
          <input type="checkbox" id="gpsExactToggle" data-gps-exact-toggle />
          <span>🧪 Exact Accuracy Test (Local only · disables privacy rounding)</span>
        </label>
      </div>
    </div>
  `;

  if (initialCtx) {
    placeCardForContext(doc, card, initialCtx);
  } else if (doc.querySelector("main") || doc.body) {
    (doc.querySelector("main") || doc.body).append(card);
  }

  const bodyEl = card.querySelector("#gpsRadarBody");
  const collapseBodyEl = card.querySelector("#gpsRadarCollapseBody");
  const toggleBtnEl = card.querySelector("#gpsRadarToggleBtn");
  const summaryPillEl = card.querySelector("#gpsRadarSummaryPill");

  const state = {
    surface: initialCtx?.surface || null,
    role: initialCtx?.role || null,
    studentId: initialCtx?.studentId || null,
    watchId: null,
    watchingOrderId: null,
    lastSentAt: 0,
    pendingWatchTimer: null,
    pendingWatchCoords: null,
    inFlight: false,
    pollAbort: null,
    pollEpoch: 0,
    collapsed: false,
    gpsDisabled: false,
    exactMode: false,
    availabilityState: "ready",
    orders: [],
    feedbackByOrder: new Map(),
    demoStepByOrder: new Map(),
    distanceHistoryByOrder: new Map(),
  };

  function setFeedback(orderId, text, isError = false) {
    state.feedbackByOrder.set(orderId, { text, isError });
    render();
  }

  function stopBrowserWatch({ sendServerStop = false } = {}) {
    const prevOid = state.watchingOrderId;
    const prevSid = state.studentId;
    const prevRole = state.role;
    if (state.pendingWatchTimer !== null) {
      win.clearTimeout?.(state.pendingWatchTimer);
      state.pendingWatchTimer = null;
    }
    state.pendingWatchCoords = null;
    if (state.watchId !== null && win.navigator?.geolocation?.clearWatch) {
      win.navigator.geolocation.clearWatch(state.watchId);
    }
    state.watchId = null;
    state.watchingOrderId = null;
    if (sendServerStop && prevOid && prevSid && prevRole) {
      try {
        win.fetch?.(resolveGpsApiUrl("/api/gps/stop", win.localStorage), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ student_id: prevSid, order_id: prevOid, role: prevRole }),
          keepalive: true,
        })?.catch?.(() => {});
      } catch {
        // Best-effort cleanup on unload/sign-out.
      }
    }
  }

  async function postGps(path, payload) {
    const res = await win.fetch(resolveGpsApiUrl(path, win.localStorage), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 403 && data?.gps_enabled === false) {
      state.gpsDisabled = true;
      stopBrowserWatch();
      render();
    }
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `GPS request failed (${res.status})`);
    }
    return data.data;
  }

  async function sendPin(orderId, coords, simulated = false) {
    const reqSid = state.studentId;
    const reqRole = state.role;
    const updated = await postGps("/api/gps/update", {
      student_id: reqSid,
      order_id: orderId,
      role: reqRole,
      lat: coords.lat,
      lng: coords.lng,
      accuracy_m: coords.accuracy_m ?? null,
      simulated,
      exact: state.exactMode,
    });
    if (state.studentId !== reqSid || state.role !== reqRole) return;
    state.feedbackByOrder.delete(orderId);
    state.orders = state.orders.map((o) => (o.order_id === orderId ? updated : o));
    recordDistanceHistory(state.orders, state.distanceHistoryByOrder);
    render();
  }

  function startWatch(orderId) {
    if (!win.navigator?.geolocation?.watchPosition) {
      state.availabilityState = "unsupported";
      setFeedback(orderId, "This browser does not support Geolocation. Use Simulated Demo Mode below.", true);
      return;
    }
    stopBrowserWatch();
    state.availabilityState = "ready";
    state.watchingOrderId = orderId;
    state.lastSentAt = 0;
    setFeedback(orderId, "Consent recorded. Requesting GPS lock… (Keep screen awake for live updates.)");

    async function flushWatchCoords() {
      const coords = state.pendingWatchCoords;
      if (!coords || state.watchingOrderId !== orderId) return;
      state.pendingWatchCoords = null;
      state.lastSentAt = Date.now();
      try {
        await sendPin(orderId, coords, false);
      } catch (err) {
        setFeedback(orderId, err.message, true);
        stopBrowserWatch();
      }
    }

    state.watchId = win.navigator.geolocation.watchPosition(
      (pos) => {
        state.availabilityState = "ready";
        const coords = {
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          accuracy_m: pos.coords.accuracy,
        };
        state.pendingWatchCoords = coords;
        const minGap = state.exactMode ? EXACT_MIN_PING_GAP_MS : MIN_PING_GAP_MS;
        const elapsed = Date.now() - state.lastSentAt;
        if (elapsed >= minGap) {
          if (state.pendingWatchTimer !== null) {
            win.clearTimeout?.(state.pendingWatchTimer);
            state.pendingWatchTimer = null;
          }
          flushWatchCoords();
        } else if (state.pendingWatchTimer === null && typeof win.setTimeout === "function") {
          state.pendingWatchTimer = win.setTimeout(() => {
            state.pendingWatchTimer = null;
            flushWatchCoords();
          }, minGap - elapsed);
        }
      },
      (err) => {
        const denied = err?.code === 1;
        state.availabilityState = denied ? "denied" : "unavailable";
        const msg = denied
          ? "Location permission denied. Enable location access in browser settings or use Demo Mode."
          : "GPS signal unavailable right now. Move near open sky or use Demo Mode.";
        setFeedback(orderId, msg, true);
        if (denied) {
          stopBrowserWatch();
        }
      },
      { enableHighAccuracy: true, maximumAge: 0, timeout: 15000 },
    );
    render();
  }

  function pinOnce(orderId) {
    if (!win.navigator?.geolocation?.getCurrentPosition) {
      state.availabilityState = "unsupported";
      setFeedback(orderId, "This browser does not support Geolocation. Use Simulated Demo Mode below.", true);
      return;
    }
    state.availabilityState = "ready";
    setFeedback(orderId, "Consent recorded. Reading your drop-off GPS pin…");
    win.navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          await sendPin(orderId, {
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            accuracy_m: pos.coords.accuracy,
          }, false);
        } catch (err) {
          setFeedback(orderId, err.message, true);
        }
      },
      (err) => {
        const denied = err?.code === 1;
        state.availabilityState = denied ? "denied" : "unavailable";
        const msg = denied
          ? "Location permission denied. Allow location permission or use Demo Mode."
          : "GPS pin unavailable right now. Use Demo Mode or enter landmark manually.";
        setFeedback(orderId, msg, true);
      },
      { enableHighAccuracy: true, maximumAge: 0, timeout: 15000 },
    );
  }

  async function stopSharing(orderId) {
    if (state.watchingOrderId === orderId) stopBrowserWatch();
    try {
      const updated = await postGps("/api/gps/stop", {
        student_id: state.studentId,
        order_id: orderId,
        role: state.role,
        exact: state.exactMode,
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

  function updateSummaryPill() {
    if (!summaryPillEl) return;
    const primary = state.orders[0];
    if (!primary) {
      summaryPillEl.textContent = "Idle";
      summaryPillEl.className = "sr-gps-summary-pill";
      return;
    }
    const tone = stageTone(primary.proximity_stage, primary.stale);
    summaryPillEl.className = `sr-gps-summary-pill tone-${tone}`;
    if (primary.distance_label) {
      summaryPillEl.textContent = primary.eta_label
        ? `${primary.distance_label} · ${primary.eta_label}`
        : primary.distance_label;
    } else if (primary.carrier_sharing || state.watchingOrderId === primary.order_id) {
      summaryPillEl.textContent = "Sharing Live";
    } else if (primary.receiver_pin_set) {
      summaryPillEl.textContent = "Pin Saved";
    } else {
      summaryPillEl.textContent = primary.can_share_carrier ? "Ready to Share" : primary.status;
    }
  }

  function syncCollapseUI() {
    if (collapseBodyEl) collapseBodyEl.hidden = state.collapsed;
    if (toggleBtnEl) {
      toggleBtnEl.textContent = state.collapsed ? "Show" : "Hide";
      toggleBtnEl.setAttribute("aria-expanded", state.collapsed ? "false" : "true");
    }
  }

  function render() {
    if (state.gpsDisabled || !state.studentId || !state.role || !state.orders.length) {
      card.hidden = true;
      if (bodyEl) bodyEl.innerHTML = "";
      return;
    }
    card.hidden = false;
    updateSummaryPill();
    syncCollapseUI();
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

  function resetOnContextChange(nextCtx) {
    stopBrowserWatch({ sendServerStop: true });
    state.pollAbort?.abort?.();
    state.pollAbort = null;
    state.inFlight = false;
    state.pollEpoch += 1;
    state.orders = [];
    state.feedbackByOrder.clear();
    state.demoStepByOrder.clear();
    state.distanceHistoryByOrder.clear();
    state.availabilityState = "ready";
    state.surface = nextCtx?.surface || null;
    state.role = nextCtx?.role || null;
    state.studentId = nextCtx?.studentId || null;
    if (nextCtx) placeCardForContext(doc, card, nextCtx);
    render();
  }

  async function poll() {
    const latest = detectContext(win.location, doc, win.localStorage);
    if (!latest) {
      if (state.studentId !== null || state.watchingOrderId !== null) {
        resetOnContextChange(null);
      }
      return;
    }
    if (latest.studentId !== state.studentId || latest.role !== state.role || latest.surface !== state.surface) {
      resetOnContextChange(latest);
    } else {
      placeCardForContext(doc, card, latest);
    }
    if (state.inFlight) return;

    const myEpoch = state.pollEpoch;
    const reqSid = state.studentId;
    const reqRole = state.role;
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    state.pollAbort = controller;
    state.inFlight = true;
    try {
      const url = resolveGpsApiUrl(
        `/api/gps/status?role=${encodeURIComponent(reqRole)}&student_id=${encodeURIComponent(reqSid)}${state.exactMode ? "&exact=1" : ""}`,
        win.localStorage,
      );
      const res = await win.fetch(url, { cache: "no-store", signal: controller?.signal });
      if (myEpoch !== state.pollEpoch || reqSid !== state.studentId || reqRole !== state.role) return;
      if (res.status === 403) {
        const body = await res.json().catch(() => ({}));
        if (body?.gps_enabled === false) {
          state.gpsDisabled = true;
          stopBrowserWatch();
          render();
        }
        return;
      }
      if (!res.ok) return;
      const json = await res.json();
      if (!json?.ok || myEpoch !== state.pollEpoch) return;
      state.gpsDisabled = json.data?.gps_enabled === false;
      state.orders = Array.isArray(json.data?.orders) ? json.data.orders : [];
      recordDistanceHistory(state.orders, state.distanceHistoryByOrder);
      if (
        state.watchingOrderId &&
        !state.orders.some((o) => o.order_id === state.watchingOrderId && o.can_share_carrier)
      ) {
        stopBrowserWatch();
      }
      render();
    } catch {
      // Quietly retry on next tick when offline / aborted / switching tabs.
    } finally {
      if (state.pollAbort === controller) state.pollAbort = null;
      state.inFlight = false;
    }
  }

  card.addEventListener("change", (ev) => {
    const exactBox = ev.target?.closest?.("[data-gps-exact-toggle]");
    if (!exactBox) return;
    state.exactMode = Boolean(exactBox.checked);
    poll();
  });

  card.addEventListener("click", (ev) => {
    const collapseBtn = ev.target?.closest?.("[data-gps-toggle-collapse]");
    if (collapseBtn) {
      state.collapsed = !state.collapsed;
      syncCollapseUI();
      return;
    }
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

  // React promptly to real-app mode switching, login/logout, and simulator student switching.
  doc.getElementById?.("modeWishBtn")?.addEventListener?.("click", () => win.setTimeout?.(poll, 0));
  doc.getElementById?.("modeSantaBtn")?.addEventListener?.("click", () => win.setTimeout?.(poll, 0));
  doc.getElementById?.("signOutBtn")?.addEventListener?.("click", () => resetOnContextChange(null));
  doc.getElementById?.("sourceForm")?.addEventListener?.("foodrelay:student-changed", () => win.setTimeout?.(poll, 0));
  doc.getElementById?.("orderForm")?.addEventListener?.("foodrelay:student-changed", () => win.setTimeout?.(poll, 0));
  win.addEventListener("popstate", poll);
  win.addEventListener("storage", poll);
  win.addEventListener("pagehide", () => stopBrowserWatch({ sendServerStop: true }));
  win.addEventListener("beforeunload", () => stopBrowserWatch({ sendServerStop: true }));

  // Immediately react when the Real App toggles between authScreen and appShell or Wish/Santa views.
  const appShellEl = doc.getElementById?.("appShell");
  if (appShellEl && typeof win.MutationObserver === "function") {
    new win.MutationObserver(() => poll()).observe(appShellEl, {
      attributes: true,
      attributeFilter: ["hidden"],
    });
  }

  poll();
  const timer = win.setInterval(poll, POLL_INTERVAL_MS);
  return {
    stop: () => {
      win.clearInterval(timer);
      state.pollAbort?.abort?.();
      stopBrowserWatch({ sendServerStop: false });
    },
    poll,
    card,
  };
}

if (typeof document !== "undefined" && typeof window !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => mountGpsRadar(document, window), { once: true });
  } else {
    mountGpsRadar(document, window);
  }
}
