"""Isolated unit tests for high-accuracy WGS84 GPS helpers in web/map.js."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node.js is required for map.js module tests")
class TestMapHighAccuracy(unittest.TestCase):
    def test_exact_haversine_bearing_and_geolocation_options(self) -> None:
        script = r"""
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync("web/map.js", "utf8");
const mod = await import(`data:text/javascript;base64,${Buffer.from(src).toString("base64")}`);

assert.equal(mod.HIGH_ACCURACY_GEO_OPTIONS.enableHighAccuracy, true);
assert.equal(mod.HIGH_ACCURACY_GEO_OPTIONS.maximumAge, 0);
assert.equal(mod.HIGH_ACCURACY_GEO_OPTIONS.timeout, 15000);

assert.equal(mod.haversineMeters(10.9027, 76.9006, 10.9027, 76.9006), 0);
const northM = mod.haversineMeters(10.9000, 76.9000, 10.9010, 76.9000);
assert.ok(northM > 108 && northM < 114, `Unexpected 0.001 deg lat distance: ${northM}`);

assert.equal(mod.bearingDegrees(10.90, 76.90, 10.91, 76.90, { exact: true }), 0);
assert.equal(mod.compassLabel(0), "N");
assert.equal(mod.bearingDegrees(10.90, 76.90, 10.90, 76.91, { exact: true }), 90);
assert.equal(mod.compassLabel(90), "E");

const metrics = mod.computeExactMapMetrics(
  { lat: 10.9027, lng: 76.9006 },
  { lat: 10.9041, lng: 76.9000 },
);
assert.ok(metrics.distance_m > 160 && metrics.distance_m < 180);
assert.equal(typeof metrics.bearing_deg, "number");
assert.ok(metrics.walk_seconds > 100);
assert.ok(metrics.walk_minutes >= 2);

const pos = await mod.acquireExactBrowserPosition({
  getCurrentPosition(ok, _err, opts) {
    assert.equal(opts.enableHighAccuracy, true);
    assert.equal(opts.maximumAge, 0);
    ok({ coords: { latitude: 10.9027, longitude: 76.9006, accuracy: 4.5 } });
  },
});
assert.deepEqual(pos, { lat: 10.9027, lng: 76.9006, accuracy_m: 4.5 });
"""
        proc = subprocess.run(
            [NODE, "--input-type=module", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)


if __name__ == "__main__":
    unittest.main()
