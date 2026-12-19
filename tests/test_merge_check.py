"""Tests for tools/merge_check.py CLI merge checker."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import merge_check


class TestMergeCheck(unittest.TestCase):
    def test_role_scope_enforcement(self) -> None:
        self.assertEqual(merge_check.check_role_scope("core", ["relay.py", "tests/test_relay.py"]), [])
        self.assertEqual(merge_check.check_role_scope("core", ["web/source.html"]), ["web/source.html"])
        self.assertEqual(merge_check.check_role_scope("ui", ["web/map.js", "web/source.html"]), [])
        self.assertEqual(merge_check.check_role_scope("ui", ["relay.py"]), ["relay.py"])
        self.assertEqual(merge_check.check_role_scope("aws", ["aws_store.py", "template.yaml", "aws/deploy.ps1"]), [])
        self.assertEqual(merge_check.check_role_scope("aws", ["web/index.html"]), ["web/index.html"])
        self.assertEqual(merge_check.check_role_scope("master", ["relay.py", "web/index.html", "template.yaml"]), [])

    def test_secret_pattern_regex(self) -> None:
        fake_key = "AKIA" + "0123456789ABCDEF"
        matched = any(p.search(fake_key) for _, p in merge_check.SECRET_PATTERNS)
        self.assertTrue(matched)
        clean = "no secrets here"
        self.assertFalse(any(p.search(clean) for _, p in merge_check.SECRET_PATTERNS))


if __name__ == "__main__":
    unittest.main()
