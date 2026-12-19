"""Exercise the campus map and form wiring with isolated browser fixtures."""

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

MAP_FIXTURE = r"""
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = readFileSync("web/map.js", "utf8");
const { campusLandmarks, mountCampusMap, createPedestrianRouter } = await import(
  `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`
);

// Synthetic test points. Fake Leaflet never downloads tiles for these fixtures.
const fixtures = [
  { id: "test-pickup", label: "Test fixture pickup", kind: "canteen", lat: 0.01, lng: 0.03, publicAccess: true,
    verification: { sourceUrl: "https://example.invalid/fixture-a", checkedOn: "2026-12-19" } },
  { id: "test-drop", label: "Test fixture drop", lat: 0.02, lng: 0.04, publicAccess: true,
    verification: { sourceUrl: "https://example.invalid/fixture-b", checkedOn: "2026-12-19" } },
  { id: "test-other", label: "Test fixture alternate", kind: "canteen", lat: 0.03, lng: 0.05,
    publicAccess: true, verification: { sourceUrl: "https://example.invalid/fixture-c", checkedOn: "2026-12-19" } },
];
const geometry = { type: "LineString", coordinates: [[0.03, 0.01], [0.04, 0.02]] };
const preview = { minutes: 2, distance: 430, geometry };
const flush = () => new Promise(setImmediate);

function fixture(page) {
  const markup = readFileSync(`web/${page}.html`, "utf8");
  assert.match(markup, /<script type="module" src="\/static\/map\.js"><\/script>/);
  const url = new URL(`http://127.0.0.1:8000/${page}`);
  const elements = new Map();
  const head = { children: [], append(node) { this.children.push(node); } };
  const doc = {
    head, location: url, defaultView: {},
    getElementById(id) { return elements.get(id) || head.children.find((node) => node.id === id); },
    createElement: makeElement,
  };

  function makeElement(tag) {
    return {
      tagName: tag.toUpperCase(), ownerDocument: doc,
      dataset: {}, handlers: {}, children: [], value: "", textContent: "", innerHTML: "",
      append(node) { node.parent = this; this.children.push(node); },
      replaceChildren(...children) { this.children = children; },
      close() { this.open = false; },
      showModal() { this.open = true; },
      insertBefore(node, next) { node.parent = this; this.children.splice(this.children.indexOf(next), 0, node); },
      remove() {
        if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1);
      },
      addEventListener(name, listener) {
        const previous = this.handlers[name];
        this.handlers[name] = previous ? (event) => { previous(event); listener(event); } : listener;
      },
      dispatchEvent(event) { this.handlers[event.type]?.(event); },
      setAttribute() {},
      querySelectorAll() { return []; },
      querySelector() { return undefined; },
    };
  }

  for (const [, tag, id] of markup.matchAll(/<([\w-]+)[^>]*\bid="([^"]+)"/g)) {
    elements.set(id, makeElement(tag));
  }
  const destId = markup.match(/data-campus-map="([^"]+)"/)[1];
  const container = makeElement("section");
  const status = makeElement("p");
  container.dataset.campusMap = destId;
  container.dataset.campusPickup = markup.match(/data-campus-pickup="([^"]+)"/)[1];
  container.dataset.campusWalk = markup.match(/data-campus-walk="([^"]+)"/)?.[1];
  elements.get(destId).form = elements.get(page === "source" ? "sourceForm" : "orderForm");
  container.querySelector = (selector) => selector === "[data-map-status]" ? status : undefined;
  container.append(status);
  const routeStatus = () => container.children.find((node) => node.className === "campus-map-route");
  return { doc, markup, container, status, input: elements.get(destId), url, routeStatus };
}

function leafletFixture() {
  const markers = [];
  const tileEvents = {};
  const state = {};
  const L = {
    map(element) {
      state.viewport = element;
      return { fitBounds(points) { state.bounds = points; }, remove() {} };
    },
    tileLayer(url, options) {
      Object.assign(state, { url, attribution: options.attribution });
      return { on(name, callback) { tileEvents[name] = callback; }, addTo() {} };
    },
    divIcon(options) { return options; },
    geoJSON(value) {
      state.geometry = value;
      state.removed = false;
      return { addTo() { return this; }, getBounds() { return "route-bounds"; },
        remove() { state.removed = true; } };
    },
    marker(coords) {
      const marker = {
        coords, events: {}, addTo() { return this; },
        on(name, callback) { this.events[name] = callback; return this; },
      };
      markers.push(marker);
      return marker;
    },
  };
  return { L, markers, tileEvents, state };
}

function startPage({ doc, markup, url }) {
  const requests = [];
  const context = vm.createContext({
    document: doc, window: { location: url }, URL, URLSearchParams, Event, AbortController,
    Date: { now: () => 0 }, setTimeout() {}, clearTimeout() {},
    history: { replaceState(_state, _title, next) { url.href = next.href; } },
    setInterval() {},
    fetch(path, options) {
      if (path === "/api/demand-pulse") {
        return Promise.resolve({ ok: false, status: 404 });
      }
      return new Promise((resolve) => requests.push({ path, options, resolve }));
    },
  });
  vm.runInContext(readFileSync("web/app.js", "utf8"), context);
  vm.runInContext(markup.match(/<script>([\s\S]*?)<\/script>/)[1], context);
  return { requests, context };
}

function replyToSource(request, destination) {
  request.resolve({
    ok: true,
    json: async () => ({ ok: true, data: {
      now_hhmm: "19:50", students: [], me: {}, default_canteen: "Main Canteen",
      active_source: { source_id: "S1", canteen: "Main Canteen", capacity: 3, destination },
      open_orders: [], my_carrier_orders: [],
    } }),
  });
  return new Promise(setImmediate);
}
"""


@unittest.skipUnless(NODE, "Node.js is required for campus map smoke tests")
class TestCampusMapSmoke(unittest.TestCase):
    def exercise_map(self, script):
        result = subprocess.run(
            [NODE, "--input-type=module", "-"],
            input=MAP_FIXTURE + "\n" + script,
            text=True, encoding="utf-8", capture_output=True, cwd=ROOT, timeout=12,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_no_verified_landmarks_means_no_tiles_or_prefill(self):
        self.exercise_map(r"""
const { container, input, status } = fixture("source");
assert.ok(campusLandmarks.every((landmark) => !landmark.verification.sourceUrl.includes("example.invalid")));
await mountCampusMap(container, {
  landmarks: [
    { ...fixtures[0], verification: null },
    { ...fixtures[1], publicAccess: false },
    { ...fixtures[0], lat: 91 },
  ],
  load: () => assert.fail("No Leaflet resources should load without verified data"),
});
assert.match(status.textContent, /No verified campus landmarks/);
assert.equal(input.value, "");
assert.equal(container.children.length, 1);
""")

    def test_markers_fill_only_the_existing_destination_on_both_pages(self):
        self.exercise_map(r"""
for (const [page, inputId] of [["source", "sDest"], ["receiver", "rLocation"]]) {
  const { container, input, doc } = fixture(page);
  const { L, markers, state } = leafletFixture();
  let submissions = 0;
  let changes = 0;
  doc.getElementById(page === "source" ? "sourceForm" : "orderForm")
    .addEventListener("submit", () => submissions++);
  input.addEventListener("input", () => changes++);
  await mountCampusMap(container, { landmarks: fixtures, load: async () => L });
  assert.equal(input, doc.getElementById(inputId));
  assert.equal(input.value, "");
  assert.deepEqual(markers.map((marker) => marker.coords), [[0.01, 0.03], [0.02, 0.04], [0.03, 0.05]]);
  assert.match(state.url, /^https:\/\/tile\.openstreetmap\.org\//);
  assert.match(state.attribution, /OpenStreetMap contributors/);
  markers[1].events.click();
  assert.equal(input.value, "Test fixture drop");
  assert.equal(changes, 1);
  assert.equal(submissions, 0);
  if (page === "source") assert.equal(doc.getElementById("sWalk").value, "");
  input.value = "Manual drop-off";
  input.dispatchEvent(new Event("input"));
  assert.equal(input.value, "Manual drop-off");
}
""")

    def test_failed_leaflet_resources_leave_the_landmark_list_usable(self):
        self.exercise_map(r"""
const { container, input, status, doc } = fixture("receiver");
const assets = [];
const originalAppend = doc.head.append.bind(doc.head);
doc.head.append = (node) => {
  originalAppend(node);
  if (node.href || node.src) {
    assets.push(node);
    queueMicrotask(() => node.href ? node.onload() : node.onerror());
  }
};
await mountCampusMap(container, { landmarks: fixtures });
assert.equal(assets.length, 2);
for (const asset of assets) {
  assert.match(asset.href || asset.src, /leaflet@1\.9\.4\/dist\/leaflet\.(css|js)$/);
  assert.match(asset.integrity, /^sha256-/);
  assert.equal(asset.crossOrigin, "anonymous");
}
assert.match(status.textContent, /Campus map unavailable/);
assert.equal(container.children.length, 4);
const button = container.children.find((node) => node.className === "campus-map-landmarks").children[1].children[0];
assert.equal(button.type, "button");
button.handlers.click();
assert.equal(input.value, "Test fixture drop");
""")

    def test_tile_failure_keeps_pins_and_manual_input_usable(self):
        self.exercise_map(r"""
const { container, status, input } = fixture("source");
const { L, markers, tileEvents } = leafletFixture();
await mountCampusMap(container, { landmarks: fixtures, load: async () => L });
tileEvents.tileerror();
tileEvents.load();
assert.match(status.textContent, /Map tiles are unavailable/);
markers[0].events.click();
assert.equal(input.value, "Test fixture pickup");
input.value = "Manual destination during outage";
assert.equal(input.value, "Manual destination during outage");
tileEvents.loading();
tileEvents.load();
assert.match(status.textContent, /Choose a public landmark/);
""")

    def test_source_seed_and_student_switch_respect_explicit_selection(self):
        self.exercise_map(r"""
const page = fixture("source");
const { L, markers } = leafletFixture();
const { context, requests } = startPage(page);
await mountCampusMap(page.container, { landmarks: fixtures, load: async () => L });

markers[1].events.click();
await replyToSource(requests.shift(), "First saved destination");
assert.equal(page.input.value, "Test fixture drop");

vm.runInContext('selectStudent("ST05")', context);
assert.equal(requests[0].path, "/api/view/source?student_id=ST05");
await replyToSource(requests.shift(), "Second saved destination");
assert.equal(page.input.value, "Second saved destination");

vm.runInContext('selectStudent("ST06")', context);
markers[0].events.click();
await replyToSource(requests.shift(), "Third saved destination");
assert.equal(page.input.value, "Test fixture pickup");
assert.equal(requests.length, 0, "Selecting markers must not issue API requests");
""")

    def test_pedestrian_client_orders_coordinates_rounds_caches_and_limits(self):
        self.exercise_map(r"""
let tick = 0;
const calls = [];
const delays = [];
const records = new Map();
const lockNames = [];
const router = createPedestrianRouter({
  now: () => tick,
  wait: async (ms) => { delays.push(ms); tick += ms; },
  locks: { request: async (name, options, run) => { lockNames.push(name); return run(); } },
  storage: { getItem: (key) => records.get(key), setItem: (key, value) => records.set(key, value) },
  fetcher: async (url, options) => {
    calls.push({ url, options, tick });
    return { ok: true, json: async () => ({ code: "Ok", routes: [{ distance: 430, duration: 61, geometry }] }) };
  },
});
const { signal } = new AbortController();
assert.deepEqual(await router(fixtures[0], fixtures[1], signal), preview);
assert.equal(new URL(calls[0].url).pathname, "/routed-foot/route/v1/foot/0.03,0.01;0.04,0.02");
assert.match(calls[0].url, /geometries=geojson/);
assert.doesNotMatch(calls[0].url, /Test|fixture|student/);
assert.equal(calls[0].options.credentials, "omit");
await router(fixtures[0], fixtures[1], signal);
assert.equal(calls.length, 1);
await router(fixtures[0], fixtures[2], signal);
assert.deepEqual(delays, [1000]);
assert.deepEqual(calls.map(({ tick }) => tick), [0, 1000]);
assert.equal(new Set(lockNames).size, 1);
await assert.rejects(router({ ...fixtures[0], lng: 181 }, fixtures[1], signal), /invalid coordinates/);
assert.equal(calls.length, 2);
""")

    def test_pedestrian_client_handles_no_route_errors_and_invalid_geometry(self):
        self.exercise_map(r"""
const { signal } = new AbortController();
const api = (fetcher) => createPedestrianRouter({ fetcher, locks: null });
await assert.rejects(api(async () => ({ ok: false, json: async () => ({ code: "NoSegment" }) }))
  (fixtures[0], fixtures[1], signal), /No walking route/);
await assert.rejects(api(async () => { throw new TypeError("offline"); })
  (fixtures[0], fixtures[1], signal), /temporarily unavailable/);
await assert.rejects(api(async () => ({
  ok: true, json: async () => ({
    code: "Ok", routes: [{ distance: 20, duration: 9, geometry: { ...geometry, coordinates: [[181, 0], [1, 0]] } }],
  }),
}))(fixtures[0], fixtures[1], signal), /invalid walking route/);
const slowRouter = createPedestrianRouter({ locks: null, timeoutMs: 10,
  fetcher: (_url, { signal: requestSignal }) => new Promise((_resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("fixture did not time out")), 500);
    requestSignal.addEventListener("abort", () => { clearTimeout(timer); reject(requestSignal.reason); });
  }),
});
await assert.rejects(slowRouter(fixtures[0], fixtures[1], signal), /timed out/);
""")

    def test_route_render_and_source_autofill_preserve_manual_time_and_payloads(self):
        self.exercise_map(r"""
for (const pageName of ["source", "receiver"]) {
  const page = fixture(pageName);
  const sourcePage = pageName === "source";
  const { L, markers, state } = leafletFixture();
  const { requests } = startPage(page);
  const pickup = page.doc.getElementById(sourcePage ? "sCanteen" : "rCanteen");
  const walk = page.doc.getElementById("sWalk");
  pickup.value = fixtures[0].label;
  const routes = [];
  await mountCampusMap(page.container, {
    landmarks: fixtures, load: async () => L, route: async (start, end) => {
      routes.push([start.id, end.id]);
      return preview;
    },
  });
  assert.equal(requests.length, 1, "Only the existing page view should be requested on load");
  assert.equal(routes.length, 0);
  markers[1].events.click();
  await flush();
  assert.deepEqual(routes, [["test-pickup", "test-drop"]]);
  assert.match(page.routeStatus().textContent, /Walking estimate: 2 min · 430 m/);
  assert.equal(state.geometry, geometry);
  assert.equal(state.bounds, "route-bounds");
  if (sourcePage) assert.equal(walk.value, "2");
  const form = page.doc.getElementById(sourcePage ? "sourceForm" : "orderForm");
  form.handlers.submit({ preventDefault() {} });
  const request = requests[1];
  const payload = JSON.parse(request.options.body);
  assert.equal(request.path, sourcePage ? "/api/source/status" : "/api/orders");
  assert.equal(payload[sourcePage ? "destination" : "location"], fixtures[1].label);
  if (sourcePage) {
    assert.equal(payload.walk_minutes, "2");
    walk.value = "14";
    walk.dispatchEvent(new Event("input"));
    pickup.value = fixtures[2].label;
    pickup.dispatchEvent(new Event("input"));
    await flush();
    assert.equal(walk.value, "14");
  } else {
    assert.ok(!("walk_minutes" in payload));
  }
}
""")

    def test_stale_routes_cancel_on_fast_changes_and_student_switch(self):
        self.exercise_map(r"""
const page = fixture("source");
const { L, markers, state } = leafletFixture();
const { doc, input } = page;
const { context } = startPage(page);
const pickup = doc.getElementById("sCanteen");
const walk = doc.getElementById("sWalk");
pickup.value = fixtures[0].label;
const pending = [];
await mountCampusMap(page.container, {
  landmarks: fixtures, load: async () => L,
  route: (start, end, signal) => new Promise((resolve, reject) => pending.push({ end, signal, resolve, reject })),
});
markers[1].events.click();
markers[2].events.click();
assert.equal(pending[0].signal.aborted, true);
pending[0].resolve(preview);
await flush();
assert.equal(walk.value, "");
pending[1].resolve({ ...preview, minutes: 4 });
await flush();
assert.equal(walk.value, "4");
markers[1].events.click();
assert.equal(walk.value, "");
assert.equal(state.removed, true);
input.value = "Private room details";
input.dispatchEvent(new Event("input"));
assert.equal(pending[2].signal.aborted, true);
assert.equal(pending.length, 3, "Private free text does not trigger routing");
markers[2].events.click();
vm.runInContext('selectStudent("ST05")', context);
assert.equal(pending[3].signal.aborted, true);
pending[3].resolve(preview);
await flush();
assert.equal(walk.value, "");
assert.doesNotMatch(page.routeStatus().textContent, /2 min/);
""")
