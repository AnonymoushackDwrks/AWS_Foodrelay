/* Shared lightweight helpers for FoodRelay M1 live 3-page simulator */

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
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

async function apiGet(url) {
  const res = await fetch(url, { cache: "no-store" });
  const body = await res.json();
  if (!res.ok || !body.ok) {
    throw new Error(body.error || `Request failed (${res.status})`);
  }
  return body.data;
}

async function apiPost(url, payload = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await res.json();
  if (!res.ok || !body.ok) {
    throw new Error(body.error || `Request failed (${res.status})`);
  }
  return body;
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
