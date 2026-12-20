"""Unit tests for tools/audit_verify.py (standalone SHA-256 audit chain verifier)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.audit_verify import (
    GENESIS_HASH,
    build_hash_chain,
    extract_events,
    main,
    run_tamper_demo,
    sample_events,
    verify_hash_chain,
)


class TestAuditVerifyTool(unittest.TestCase):
    def test_extract_events_supports_snapshot_envelope_and_raw_shapes(self) -> None:
        ev = sample_events()
        self.assertEqual(len(extract_events(ev)), 3)
        self.assertEqual(len(extract_events({"events": ev})), 3)
        self.assertEqual(len(extract_events({"snapshot": {"events": ev}})), 3)
        self.assertEqual(len(extract_events({"ok": True, "data": {"version": 2, "snapshot": {"events": ev}}})), 3)
        with self.assertRaises(ValueError):
            extract_events({"unexpected": True})

    def test_build_and_verify_hash_chain(self) -> None:
        chained = build_hash_chain(sample_events())
        self.assertEqual(chained[0]["prev_hash"], GENESIS_HASH)
        for i in range(1, len(chained)):
            self.assertEqual(chained[i]["prev_hash"], chained[i - 1]["event_hash"])

        res = verify_hash_chain(chained)
        self.assertTrue(res["valid"])
        self.assertEqual(res["entries"], 3)
        self.assertEqual(res["head_hash"], chained[-1]["event_hash"])

    def test_tamper_demo_detects_single_altered_field(self) -> None:
        demo = run_tamper_demo(sample_events())
        self.assertTrue(demo["original"]["valid"])
        self.assertFalse(demo["tampered"]["valid"])
        self.assertEqual(demo["tampered"]["broken_at_index"], 1)
        self.assertEqual(demo["tampered"]["reason"], "event_hash tampered")
        self.assertTrue(demo["tamper_detected"])

    def test_cli_on_exported_snapshot_and_tamper_demo(self) -> None:
        self.assertEqual(main(["--tamper-demo"]), 0)

        with tempfile.TemporaryDirectory() as tmp:
            snap_path = Path(tmp) / "snapshot.json"
            payload = {"ok": True, "data": {"version": 1, "snapshot": {"events": sample_events()}}}
            snap_path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(main([str(snap_path)]), 0)

            # Tampered pre-chained snapshot fails with exit code 1
            bad_events = build_hash_chain(sample_events())
            bad_events[0]["prev_hash"] = "a" * 64
            bad_path = Path(tmp) / "bad_snapshot.json"
            bad_path.write_text(json.dumps({"events": bad_events}), encoding="utf-8")
            self.assertEqual(main([str(bad_path)]), 1)


if __name__ == "__main__":
    unittest.main()
