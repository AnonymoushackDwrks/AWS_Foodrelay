// Add only verified public handoff points. Each entry has a stable id, the
// label used in FoodRelay, lat/lng in WGS84, publicAccess: true, and
// verification: { sourceUrl, checkedOn: "YYYY-MM-DD" }.
// Set kind: "canteen" for a verified pickup. The proposed Ettimadai campus and
// access to each exact entrance still need campus-team confirmation:
// https://www.amrita.edu/campus/coimbatore/infrastructure/
// https://intranet.cb.amrita.edu/2025/Gokulashtami/Campus_Road_Descriptions.pdf
// https://www.openstreetmap.org/way/128964693 (campus boundary)
export const campusLandmarks = [];

const leafletBase = "https://unpkg.com/leaflet@1.9.4/dist";
const tilesUrl = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const tilesAttribution = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · <a href="https://www.openstreetmap.org/fixthemap">Report a map issue</a>';
const routingUrl = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/";
const routeSlot = "foodrelay-fossgis-foot";
const EARTH_RADIUS_M = 6_371_000.0;
const WALK_SPEED_MPS = 1.3;
const COMPASS_LABELS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
export const HIGH_ACCURACY_GEO_OPTIONS = Object.freeze({
  enableHighAccuracy: true,
  maximumAge: 0,
  timeout: 15000,
});
let leafletLoad;

function hasCoordinates(lat, lng) {
  return Number.isFinite(lat) && Math.abs(lat) <= 90 &&
    Number.isFinite(lng) && Math.abs(lng) <= 180;
}

export function haversineMeters(lat1, lng1, lat2, lng2) {
  if (!hasCoordinates(lat1, lng1) || !hasCoordinates(lat2, lng2)) {
    throw new Error("Invalid coordinates for Haversine calculation.");
  }
  const toRad = (deg) => (deg * Math.PI) / 180;
  const phi1 = toRad(lat1);
  const phi2 = toRad(lat2);
  const dPhi = toRad(lat2 - lat1);
  const dLambda = toRad(lng2 - lng1);
  const a = Math.min(
    1,
    Math.max(
      0,
      Math.sin(dPhi / 2) ** 2 + Math.cos(phi1) * Math.cos(phi2) * Math.sin(dLambda / 2) ** 2,
    ),
  );
  return EARTH_RADIUS_M * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

export function bearingDegrees(lat1, lng1, lat2, lng2, { exact = true } = {}) {
  const toRad = (deg) => (deg * Math.PI) / 180;
  const phi1 = toRad(lat1);
  const phi2 = toRad(lat2);
  const dLambda = toRad(lng2 - lng1);
  const x = Math.sin(dLambda) * Math.cos(phi2);
  const y = Math.cos(phi1) * Math.sin(phi2) - Math.sin(phi1) * Math.cos(phi2) * Math.cos(dLambda);
  const rawDeg = ((Math.atan2(x, y) * 180) / Math.PI + 360) % 360;
  if (exact) return Math.round(rawDeg) % 360;
  return (Math.round(rawDeg / 15) * 15) % 360;
}

export function compassLabel(deg) {
  return COMPASS_LABELS[Math.floor((((deg % 360) + 360) % 360 + 22.5) / 45) % 8];
}

export function computeExactMapMetrics(from, to) {
  const distanceM = Math.round(haversineMeters(from.lat, from.lng, to.lat, to.lng) * 10) / 10;
  const bearingDeg = distanceM >= 1 ? bearingDegrees(from.lat, from.lng, to.lat, to.lng, { exact: true }) : null;
  const walkSeconds = Math.round(distanceM / WALK_SPEED_MPS);
  return {
    distance_m: distanceM,
    bearing_deg: bearingDeg,
    bearing_label: bearingDeg !== null ? `${compassLabel(bearingDeg)} (${bearingDeg}°)` : null,
    walk_seconds: walkSeconds,
    walk_minutes: distanceM <= 40 ? 0 : Math.max(1, Math.ceil(walkSeconds / 60)),
  };
}

export function acquireExactBrowserPosition(geo = globalThis.navigator?.geolocation) {
  return new Promise((resolve, reject) => {
    if (!geo?.getCurrentPosition) {
      reject(new Error("Browser geolocation is unavailable."));
      return;
    }
    geo.getCurrentPosition(
      (pos) => resolve({
        lat: pos.coords.latitude,
        lng: pos.coords.longitude,
        accuracy_m: pos.coords.accuracy,
      }),
      (err) => reject(err),
      HIGH_ACCURACY_GEO_OPTIONS,
    );
  });
}

function waitForRouteSlot(ms, signal) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", cancel);
      resolve();
    }, ms);
    function cancel() {
      clearTimeout(timer);
      reject(signal.reason);
    }
    signal.addEventListener("abort", cancel, { once: true });
  });
}

function routeStorage() {
  try {
    return globalThis.localStorage;
  } catch {
    return undefined;
  }
}

export function createPedestrianRouter({
  fetcher = globalThis.fetch, now = Date.now, wait = waitForRouteSlot,
  locks = globalThis.navigator?.locks, storage = routeStorage(), timeoutMs = 8000,
} = {}) {
  const cache = new Map();
  let nextStart = 0;

  async function fetchWalkingRoute(key, signal) {
    signal.throwIfAborted();
    if (cache.has(key)) return cache.get(key);

    function nextAvailable() {
      try {
        return Math.max(nextStart, locks ? Number(storage?.getItem(routeSlot)) || 0 : 0);
      } catch {
        return nextStart;
      }
    }
    while (now() < nextAvailable()) {
      await wait(nextAvailable() - now(), signal);
      signal.throwIfAborted();
      if (cache.has(key)) return cache.get(key);
    }

    nextStart = now() + 1000;
    try {
      if (locks) storage?.setItem(routeSlot, String(nextStart));
    } catch {
      // This page keeps its limit when the browser denies cross-tab storage.
    }
    const timeout = AbortSignal.timeout(timeoutMs);
    const requestSignal = AbortSignal.any([signal, timeout]);
    const url = `${routingUrl}${key}?geometries=geojson&overview=full&steps=false`;
    let response;
    let data;
    try {
      response = await fetcher(url, {
        signal: requestSignal, credentials: "omit", referrerPolicy: "strict-origin-when-cross-origin",
      });
      data = await response.json();
      requestSignal.throwIfAborted();
    } catch (error) {
      signal.throwIfAborted();
      if (timeout.aborted) throw new Error("Walking route request timed out.");
      if (error instanceof SyntaxError && response?.ok) throw new Error("The routing service returned an invalid response.");
      throw new Error("Walking routes are temporarily unavailable.");
    }
    if (data?.code === "NoRoute" || data?.code === "NoSegment") {
      throw new Error("No walking route was found between these landmarks.");
    }
    if (!response.ok) throw new Error("Walking routes are temporarily unavailable.");

    const route = data?.routes?.[0];
    const geometry = route?.geometry;
    if (data?.code !== "Ok" || !Number.isFinite(route?.duration) || route.duration <= 0 ||
        !Number.isFinite(route.distance) || route.distance <= 0 || geometry?.type !== "LineString" ||
        !Array.isArray(geometry.coordinates) || geometry.coordinates.length < 2 ||
        !geometry.coordinates.every((point) => Array.isArray(point) &&
          point.length === 2 && hasCoordinates(point[1], point[0]))) {
      throw new Error("The routing service returned an invalid walking route.");
    }
    const result = { minutes: Math.ceil(route.duration / 60), distance: route.distance, geometry };
    cache.set(key, result);
    return result;
  }

  return async function pedestrianRoute(pickup, drop, signal) {
    signal.throwIfAborted();
    if (!hasCoordinates(pickup.lat, pickup.lng) || !hasCoordinates(drop.lat, drop.lng)) {
      throw new Error("A verified landmark has invalid coordinates.");
    }
    const key = `${pickup.lng},${pickup.lat};${drop.lng},${drop.lat}`;
    if (cache.has(key)) return cache.get(key);
    // Share the one-per-second limit across role tabs on this origin when Web
    // Locks is available. An older browser still limits requests in each tab.
    return locks ? locks.request(routeSlot, { signal }, () => fetchWalkingRoute(key, signal))
      : fetchWalkingRoute(key, signal);
  };
}

const pedestrianRoute = createPedestrianRouter();

function loadAsset(doc, element) {
  return new Promise((resolve, reject) => {
    const stopWaiting = () => {
      clearTimeout(timeout);
      element.onload = element.onerror = null;
    };
    const fail = () => {
      stopWaiting();
      element.remove();
      reject(new Error("Leaflet resource unavailable"));
    };
    const timeout = setTimeout(fail, 8000);
    element.onload = () => {
      stopWaiting();
      resolve();
    };
    element.onerror = fail;
    doc.head.append(element);
  });
}

function loadLeaflet(doc) {
  if (!leafletLoad) {
    const css = doc.createElement("link");
    css.rel = "stylesheet";
    css.href = `${leafletBase}/leaflet.css`;
    css.integrity = "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=";
    css.crossOrigin = "anonymous";

    const js = doc.createElement("script");
    js.src = `${leafletBase}/leaflet.js`;
    js.integrity = "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=";
    js.crossOrigin = "anonymous";
    js.async = true;

    leafletLoad = Promise.all([loadAsset(doc, css), loadAsset(doc, js)])
      .then(() => {
        const leaflet = doc.defaultView.L;
        if (leaflet?.version !== "1.9.4") throw new Error("Leaflet 1.9.4 unavailable");
        return leaflet;
      });
  }
  return leafletLoad;
}

function addMapStyles(doc) {
  if (doc.getElementById("campus-map-styles")) return;
  const style = doc.createElement("style");
  style.id = "campus-map-styles";
  style.textContent = `
    .campus-map { min-width: 0; margin-top: 10px; }
    .campus-map [data-map-status] {
      margin: 6px 0 0; padding: 8px 11px; border-radius: 10px;
      background: rgba(11, 21, 38, 0.72); border: 1px dashed var(--border);
      font-size: 12px; color: var(--muted);
    }
    .campus-map-viewport {
      width: 100%; height: clamp(190px, 38vw, 300px); isolation: isolate;
      border: 1px solid var(--border); border-radius: var(--radius);
      background: var(--surface-2); margin-top: 8px;
    }
    .campus-map .campus-map-pin {
      border: 2px solid #F8FAFC; border-radius: 50%;
      background: #F5C451; box-shadow: 0 2px 8px rgba(11, 21, 38, 0.8);
    }
    .campus-map .campus-map-pin:focus-visible { outline: 3px solid #67E8F9; }
    .campus-map-landmarks {
      display: flex; flex-wrap: wrap; gap: 6px;
      list-style: none; padding: 0; margin: 8px 0 0;
    }
    .campus-map-landmarks button { max-width: 100%; overflow-wrap: anywhere; }
    .campus-map-route { color: #67E8F9; font-weight: 600; font-size: 12.5px; margin: 8px 0 0; }
  `;
  doc.head.append(style);
}

function verifiedLandmarks(entries) {
  const ids = new Set();
  return entries.filter((entry) => {
    if (!entry || entry.publicAccess !== true ||
        typeof entry.id !== "string" || !entry.id.trim() || ids.has(entry.id) ||
        typeof entry.label !== "string" || !entry.label.trim() ||
        !hasCoordinates(entry.lat, entry.lng) ||
        typeof entry.verification?.sourceUrl !== "string" ||
        !entry.verification.sourceUrl.startsWith("https://") ||
        !/^\d{4}-\d{2}-\d{2}$/.test(entry.verification.checkedOn ?? "")) return false;

    ids.add(entry.id);
    return true;
  });
}

function mountRoutePreview(container, points, destination, route) {
  const doc = container.ownerDocument;
  const pickup = doc.getElementById(container.dataset.campusPickup);
  if (!pickup) return () => {};
  const walk = doc.getElementById(container.dataset.campusWalk);
  const normalize = (value) => value.trim().toLowerCase();
  const routes = doc.createElement("p");
  const privacy = doc.createElement("p");
  privacy.className = "muted";
  privacy.textContent = "Walking previews send the two selected public landmark coordinates to FOSSGIS.";
  routes.className = "campus-map-route";
  routes.setAttribute("role", "status");
  const prompt = "Choose a verified canteen and destination for a walking preview.";
  routes.textContent = prompt;
  container.append(privacy);
  container.append(routes);

  let active;
  let currentRoute;
  let draw = () => {};
  let generatedWalk;
  let walkRevision = 0;
  const scope = () => doc.location.search;
  const context = () => JSON.stringify([scope(), normalize(pickup.value), normalize(destination.value)]);

  function clearPreview() {
    active?.request.abort();
    active = null;
    currentRoute = null;
    draw(null);
    if (walk && generatedWalk !== undefined) {
      if (walk.value === generatedWalk) walk.value = "";
      delete walk.dataset.campusMapDraft;
      generatedWalk = undefined;
    }
    routes.textContent = prompt;
  }

  async function updateRoute() {
    const key = context();
    if (active?.key === key) return;
    clearPreview();
    const start = points.find((point) => point.kind === "canteen" &&
      normalize(point.label) === normalize(pickup.value));
    const end = points.find((point) => normalize(point.label) === normalize(destination.value));
    if (!start || !end) return;
    if (start.id === end.id || (start.lat === end.lat && start.lng === end.lng)) {
      routes.textContent = "Choose a different landmark to preview a walk.";
      return;
    }
    const request = new AbortController();
    const revision = walkRevision;
    active = { key, request };
    const isCurrent = () => active?.request === request && context() === key && !request.signal.aborted;
    routes.textContent = "Looking up the walking route…";
    try {
      const result = await route(start, end, request.signal);
      if (!isCurrent()) return;
      const distance = result.distance >= 1000
        ? `${(result.distance / 1000).toFixed(1)} km`
        : `${Math.round(result.distance)} m`;
      const direct = computeExactMapMetrics(start, end);
      const bearingInfo = direct.bearing_label ? ` · ${direct.bearing_label}` : "";
      routes.textContent = `Walking estimate: ${result.minutes} min · ${distance} (Direct ${direct.distance_m} m${bearingInfo})`;
      currentRoute = result.geometry;
      draw(currentRoute);
      if (walk && !walk.value.trim() && walkRevision === revision) {
        generatedWalk = String(result.minutes);
        walk.value = generatedWalk;
        walk.dataset.campusMapDraft = scope();
      }
    } catch (error) {
      if (!isCurrent()) return;
      clearPreview();
      routes.textContent = `${error.message} You can still enter the destination manually.`;
    }
  }

  pickup.addEventListener("input", updateRoute);
  destination.addEventListener("input", updateRoute);
  walk?.addEventListener("input", () => {
    walkRevision += 1;
    generatedWalk = undefined;
    walk.dataset.campusMapDraft = scope();
  });
  destination.form?.addEventListener("foodrelay:student-changed", clearPreview);
  destination.form?.addEventListener("foodrelay:route-context", () => {
    if (active && active.key !== context()) clearPreview();
  });
  return (renderer) => {
    draw = renderer;
    if (currentRoute) draw(currentRoute);
  };
}

export async function mountCampusMap(container, {
  landmarks = campusLandmarks, load = loadLeaflet, route = pedestrianRoute,
} = {}) {
  const doc = container.ownerDocument;
  const destination = doc.getElementById(container.dataset.campusMap);
  const status = container.querySelector("[data-map-status]");
  if (!destination || !status) return;

  const points = verifiedLandmarks(landmarks);
  if (!points.length) {
    status.textContent = "No verified campus landmarks are configured. Enter a destination manually.";
    return;
  }
  addMapStyles(doc);
  const attachRoute = mountRoutePreview(container, points, destination, route);

  function choose(landmark) {
    destination.value = landmark.label;
    // Let Source distinguish an explicit selection from a saved form value on
    // its first poll, including when the simulator identity has just changed.
    destination.dataset.campusMapSelection = doc.location.search;
    destination.dispatchEvent(new Event("input", { bubbles: true }));
  }

  const list = doc.createElement("ul");
  list.className = "campus-map-landmarks";
  list.setAttribute("aria-label", "Public campus landmarks");
  for (const point of points) {
    const item = doc.createElement("li");
    const button = doc.createElement("button");
    button.type = "button";
    button.className = "sm";
    button.textContent = point.label;
    button.addEventListener("click", () => choose(point));
    item.append(button);
    list.append(item);
  }
  container.append(list);
  status.textContent = "Loading campus map…";

  const viewport = doc.createElement("div");
  viewport.className = "campus-map-viewport";
  viewport.setAttribute("role", "group");
  viewport.setAttribute("aria-label", "Campus landmark map");
  let map;
  try {
    const L = await load(doc);
    container.insertBefore(viewport, list);
    map = L.map(viewport, { scrollWheelZoom: false });
    const ready = "Choose a public landmark, or enter a destination manually.";
    const tiles = L.tileLayer(tilesUrl, { maxZoom: 19, attribution: tilesAttribution });
    let tilesFailed = false;
    tiles.on("loading", () => { tilesFailed = false; });
    tiles.on("tileerror", () => {
      tilesFailed = true;
      status.textContent = "Map tiles are unavailable. Use the landmark list or enter a destination manually.";
    });
    tiles.on("load", () => {
      if (!tilesFailed) status.textContent = ready;
    });
    tiles.addTo(map);

    const icon = L.divIcon({ className: "campus-map-pin", iconSize: [18, 18] });
    for (const point of points) {
      L.marker([point.lat, point.lng], { icon, title: point.label, alt: point.label })
        .addTo(map)
        .on("click", () => choose(point));
    }
    map.fitBounds(points.map(({ lat, lng }) => [lat, lng]), { padding: [24, 24], maxZoom: 18 });
    let routeLayer;
    attachRoute((geometry) => {
      routeLayer?.remove();
      routeLayer = undefined;
      if (!geometry) return;
      routeLayer = L.geoJSON(geometry, { style: { color: "#67E8F9", weight: 5 } }).addTo(map);
      map.fitBounds(routeLayer.getBounds(), { padding: [24, 24], maxZoom: 18 });
    });
    if (!tilesFailed) status.textContent = ready;
  } catch {
    map?.remove();
    viewport.remove();
    status.textContent = "Campus map unavailable. Use the landmark list or enter a destination manually.";
  }
}

if (typeof document !== "undefined") {
  document.querySelectorAll("[data-campus-map]").forEach((container) => mountCampusMap(container));
}
