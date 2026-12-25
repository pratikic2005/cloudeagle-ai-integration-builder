"""Connector version history: every generation is kept, two versions can be compared, and an earlier one can be
restored as a new version. The gate rules do not change: a new version never inherits tests or approval."""
from __future__ import annotations

import copy
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from app import server
from app.config import Settings
from app.state import MAX_VERSIONS, GateError, Session

CALENDLY = "https://developer.calendly.com/api-docs/4b402d5ab3edd-calendly-developer"


def _variant(session: Session, *, drop_output: str | None = None, label: str = "Edited example") -> dict:
    """A copy of the current generation with one optional field removed, so its spec hash differs."""
    rec = copy.deepcopy(session.generation)
    rec["provenance"] = {**rec["provenance"], "label": label}
    if drop_output:
        for d in rec["spec"]["datasets"]:
            d["fields"] = [f for f in d["fields"] if f["output"] != drop_output]
    return rec


def _blocked_variant(session: Session) -> dict:
    rec = copy.deepcopy(session.generation)
    rec["provenance"] = {**rec["provenance"], "label": "Broken example"}
    rec["spec"]["datasets"][0]["evidence"] = []  # no evidence: the validator blocks it
    return rec


class VersionHistoryTests(unittest.TestCase):
    def setUp(self):
        self.s = Session()
        self.s.set_source(CALENDLY, "captured")
        self.s.generate("example")

    def _approve(self):
        self.s.test("success")
        self.s.approve()

    def test_every_generation_becomes_a_numbered_version(self):
        self.s._apply(_variant(self.s, drop_output="timezone"), self.s.pack())
        versions = self.s.view()["versions"]
        self.assertEqual([v["n"] for v in versions], [2, 1])  # newest first
        self.assertTrue(versions[0]["current"])
        self.assertFalse(versions[1]["current"])
        self.assertNotEqual(versions[0]["spec_hash"], versions[1]["spec_hash"])

    def test_a_new_version_cancels_the_old_approval(self):
        self._approve()
        self.s._apply(_variant(self.s, drop_output="timezone"), self.s.pack())
        old = next(v for v in self.s.view()["versions"] if v["n"] == 1)
        self.assertEqual(old["approval"]["status"], "cancelled")
        self.assertIn("v2", old["approval"]["reason"])
        self.assertIsNone(self.s.approval)
        with self.assertRaises(GateError):
            self.s.approve()  # v2 is untested

    def test_restore_adds_a_new_version_without_tests_or_approval(self):
        self._approve()
        self.s._apply(_variant(self.s, drop_output="timezone"), self.s.pack())
        self.s.restore_version(1)
        current = self.s.view()["versions"][0]
        self.assertEqual((current["n"], current["restored_from"]), (3, 1))
        self.assertEqual(current["runs"], [])
        self.assertIsNone(current["approval"])
        self.assertEqual(self.s.runs, [])
        self.assertIn("restored from v1", current["label"])
        with self.assertRaises(GateError):
            self.s.approve()

    def test_restoring_the_current_connector_is_refused(self):
        with self.assertRaises(GateError):
            self.s.restore_version(1)

    def test_unknown_version_is_refused(self):
        for bad in (99, "x", None):
            with self.assertRaises(GateError):
                self.s.restore_version(bad)

    def test_history_is_capped(self):
        for i in range(MAX_VERSIONS + 3):
            self.s._apply(_variant(self.s, label=f"Edit {i}", drop_output="timezone" if i % 2 else None), self.s.pack())
        versions = self.s.view()["versions"]
        self.assertEqual(len(versions), MAX_VERSIONS)
        self.assertEqual(versions[0]["n"], MAX_VERSIONS + 4)
        with self.assertRaises(GateError):
            self.s.restore_version(1)  # aged out

    def test_diff_between_a_blocked_and_a_valid_version(self):
        self.s._apply(_blocked_variant(self.s), self.s.pack())
        diff = self.s.diff_versions(1, 2)
        self.assertEqual(diff["validation"], {"a": "valid", "b": "blocked"})
        self.assertEqual(diff["code_available"], {"a": True, "b": False})
        self.assertTrue(any(c["kind"] == "evidence" or "evidence" in c["path"] for c in diff["spec_changes"]))
        self.assertTrue(diff["code_diff"])  # the whole valid connector shows as removed

    def test_diff_of_a_field_change_names_it(self):
        self.s._apply(_variant(self.s, drop_output="timezone"), self.s.pack())
        diff = self.s.diff_versions(1, 2)
        self.assertTrue(any("timezone" in json.dumps(c) for c in diff["spec_changes"]), diff["spec_changes"])
        self.assertTrue(any(line.startswith("-") and "timezone" in line for line in diff["code_diff"]))

    def test_changing_the_dataset_selection_clears_the_history(self):
        self.s._apply(_variant(self.s, drop_output="timezone"), self.s.pack())
        self.s.set_inputs(["users"], [])
        self.assertEqual(self.s.view()["versions"], [])
        self.assertTrue(any("Version history cleared" in e["text"] for e in self.s.events))

    def test_a_failed_run_marks_the_approval_revoked(self):
        self._approve()
        self.s.test("duplicate_row")
        self.assertEqual(self.s.view()["versions"][0]["approval"]["status"], "revoked")


class VersionHttpTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(server.configure, Settings())
        server.configure(Settings())
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        patcher = mock.patch.object(server.Handler, "log_message", lambda *a: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cookie = {}

    def call(self, path, body=None):
        headers = {**self.cookie, "Content-Type": "application/json"}
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method="POST" if body is not None else "GET", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                status, hdrs, raw = resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            with exc:
                status, hdrs, raw = exc.code, exc.headers, exc.read()
        if hdrs.get("Set-Cookie"):
            self.cookie = {"Cookie": hdrs["Set-Cookie"].split(";")[0]}
        return status, json.loads(raw)

    def test_restore_and_diff_over_http(self):
        self.call("/api/source", {"url": CALENDLY, "mode": "captured"})
        self.call("/api/generate", {"mode": "example"})
        self.call("/api/generate", {"mode": "example"})  # same spec again: v2
        status, out = self.call("/api/versions/restore", {"version": 1})
        self.assertEqual(status, 409)  # v1 has the same specification as the current v2
        status, diff = self.call("/api/versions/diff?a=1&b=2")
        self.assertEqual((status, diff["spec_changes"], diff["code_diff"]), (200, [], []))
        status, out = self.call("/api/versions/diff?a=1&b=9")
        self.assertEqual(status, 404)
        status, state = self.call("/api/state")
        self.assertEqual([v["n"] for v in state["versions"]], [2, 1])


if __name__ == "__main__":
    unittest.main()
