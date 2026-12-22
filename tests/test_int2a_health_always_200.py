"""INT-2a (0.0.26) — `/api/health` answers 200 with what is known NOW, never a bare 202 job handle.

The contract probe flaked under box load (P33/P35/P38/P39): the checks are the `health.check` job,
and past P32's 300 ms sync window the route answered 202 + handle — a different shape from the
same probe. The fix: the checks still run as that job, but the route always answers 200; while they
run, the body is the CHECKING shape (every row group `checking`, `checking: true`, the job in
`pending`), and `job=<id>` fetches the finished rows. These tests SIMULATE load deterministically
(the check blocks on an Event), so they do not depend on how busy the box is.

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0.
"""
import json
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)
from _ide_pair import pair as _pair  # 0.0.30 F1: a nonce -> a viewer session

from _health_answer import finished_health
from mokata import fixes
from mokata.ide import contract as C


def _client(root):
    from starlette.testclient import TestClient
    from mokata.ide.server import build_app
    from mokata.ide.appstate import AppState
    c = TestClient(build_app(AppState(root, "tok", 9999, None, False)),
                   base_url="http://127.0.0.1:9999")
    _pair(c)
    return c


def _health_schema():
    with open(C.CORE_FILE, encoding="utf-8") as fh:
        core = json.load(fh)
    entry = next(e for e in core["routes"] if e["path"] == "/api/health")
    return entry, core["schemas"]


class HealthAnswersTwoHundredUnderLoad(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="mk-int2a-")
        self.addCleanup(shutil.rmtree, self.root, True)
        from mokata.ide import health as H
        self.H = H
        self.gate = threading.Event()
        real = H.health

        def slow(*a, **kw):                     # a loaded box: the checks take as long as we say
            self.gate.wait(30)
            return real(*a, **kw)

        p = mock.patch.object(H, "health", side_effect=slow)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.gate.set)
        self.c = _client(self.root)

    def test_INT2a_slow_checks_answer_200_checking_never_202(self):
        """(Firing control: route `/api/health` back through `_json(job=…)` and this is a 202.)"""
        r = self.c.get("/api/health", params={"sync_ms": "50"})
        self.assertEqual(200, r.status_code, r.text)
        body = r.json()
        self.assertTrue(body["checking"])
        self.assertTrue(body["rows"])
        self.assertTrue(all(row["state"] in ("checking", "not set up") for row in body["rows"]))
        self.assertEqual("health.check", body["pending"]["kind"])
        entry, schemas = _health_schema()
        self.assertEqual(["200"], sorted(entry["responses"]), "health declares ONE status")
        self.assertEqual([], C.validate(body, entry["responses"]["200"]["schema"], schemas),
                         "the checking body must satisfy the same 200 schema")

    def test_INT2a_sync_ms_zero_is_still_200(self):
        r = self.c.get("/api/health", params={"full": "1", "sync_ms": "0"})
        self.assertEqual(200, r.status_code)
        self.assertTrue(r.json()["checking"])

    def test_INT2a_the_finished_rows_follow_from_the_pending_job(self):
        first = self.c.get("/api/health", params={"sync_ms": "0"}).json()
        self.assertTrue(first["checking"])
        self.gate.set()                         # the load lifts; the job finishes
        done = finished_health(self.c).json()
        self.assertNotIn("checking", done)
        self.assertNotIn("checking", {row["state"] for row in done["rows"]})
        self.assertIn("mokata", {row["key"] for row in done["rows"]})

    def test_INT2a_fast_checks_answer_the_rows_directly(self):
        self.gate.set()
        r = self.c.get("/api/health", params={"sync_ms": "2000"})
        self.assertEqual(200, r.status_code)
        self.assertFalse(r.json().get("checking", False))


class HealthSaysABrokenManifest(unittest.TestCase):
    """0.0.30 G1 (`E2E-HEALTH-409-ONCE`, ruling D12) — the health view never goes blank because the
    repo's manifest cannot be read. A manifest that does not parse (a hand-edit typo, or the instant
    an outside writer truncated it) is ONE broken `config` row naming the note and `mokata doctor`;
    the rows that need the config (wiring / doctor, and the graph that is built from it) are not run
    beside it, so one fact is said once. RED before: 409 `ConfigError` (probe409.out.txt).

    The rows read are always the FINISHED ones (`finished_health`): a CHECKING 200 has no rows to
    grade, and a test that accepted it would pass with no fix at all."""

    #: every shape a torn or hand-broken manifest takes on disk
    TORN = {"empty": b"", "half": None, "brace": b"{torn", "bom-only": "﻿".encode("utf-8"),
            "mid-codepoint": b'{"name": "caf\xc3'}

    def setUp(self):
        import os
        import subprocess
        self.root = tempfile.mkdtemp(prefix="mk-g1-")
        self.addCleanup(shutil.rmtree, self.root, True)
        subprocess.run(["git", "init", "-q", self.root], check=True, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.makedirs(os.path.join(self.root, "shop"))
        with open(os.path.join(self.root, "shop", "text.py"), "w", encoding="utf-8") as fh:
            fh.write("def shout(s):\n    return s.upper()\n")
        from mokata.init import init_repo
        init_repo(root=self.root, profile="standard", assume_yes=True, out=lambda *a, **k: None)
        from mokata.ide import nav
        nav.close_layers()
        self.addCleanup(nav.close_layers)
        self.man = os.path.join(self.root, ".mokata", "manifest.json")
        with open(self.man, "rb") as fh:
            self.whole = fh.read()
        self.TORN = dict(self.TORN, half=self.whole[: len(self.whole) // 2])
        self.c = _client(self.root)

    def put(self, data):
        # a TEST of a torn manifest writes it torn on purpose; the bytes are the subject
        with open(self.man, "wb") as fh:
            fh.write(data)

    def rows(self, **params):
        r = finished_health(self.c, dict({"sync_ms": "20000"}, **params))
        self.assertEqual(200, r.status_code, r.text)
        body = r.json()
        self.assertNotIn("checking", body, "graded on the FINISHED rows only")
        entry, schemas = _health_schema()
        self.assertEqual([], C.validate(body, entry["responses"]["200"]["schema"], schemas),
                         "the broken-manifest body satisfies the ONE declared 200 schema")
        return body

    def assert_one_config_row(self, body, label):
        keys = [row["key"] for row in body["rows"]]
        cfg = [row for row in body["rows"] if row["key"] == "config"]
        self.assertEqual(1, len(cfg), "%s: exactly one config row: %r" % (label, keys))
        row = cfg[0]
        self.assertEqual("broken", row["state"], label)
        self.assertTrue(row["detail"].startswith("the manifest could not be read ("), row["detail"])
        self.assertIn("manifest", row["detail"])
        self.assertNotIn("\n", row["detail"], "one line")
        self.assertLessEqual(len(row["detail"]), 400, "a bounded detail")
        # 0.0.30 D (FR-4): the fix is the door's line — ONE command (`mokata doctor`) and its cost
        parsed = fixes.parse(row["fix"])
        self.assertIsNotNone(parsed, "%s: one backticked command + a costs: clause: %r"
                             % (label, row["fix"]))
        self.assertEqual("mokata doctor", parsed[0], label)
        said_twice = [k for k in keys if k in ("wiring", "doctor", "graph")
                      or k.startswith("doctor:")]
        self.assertEqual([], said_twice, "%s: the same fact said again by rows that need the "
                                         "config: %r" % (label, keys))
        self.assertIn("mokata", keys, "%s: the rows that do not need the config still run" % label)
        self.assertGreaterEqual(body["problems"], 1, label)

    def test_every_torn_shape_is_200_with_one_config_row_page_load_and_full(self):
        for label, data in self.TORN.items():
            with self.subTest(label):
                self.put(data)
                self.assert_one_config_row(self.rows(), label + " (page load)")
                self.assert_one_config_row(self.rows(full="1"), label + " (full)")

    def test_a_healed_manifest_answers_the_normal_rows(self):
        self.put(b"")
        self.assert_one_config_row(self.rows(), "torn")
        self.put(self.whole)
        body = self.rows()
        self.assertNotIn("config", [row["key"] for row in body["rows"]], "healed: no config row")
        self.assertIn("graph", [row["key"] for row in body["rows"]], "healed: the graph is back")

    def test_a_fresh_server_whose_first_ask_is_torn_is_200(self):
        self.put(b"")
        self.c = _client(self.root)
        self.assert_one_config_row(self.rows(), "fresh server")

    def test_impact_on_a_torn_manifest_is_the_designed_409_with_its_note(self):
        """The P29 refusal stays: impact NEEDS the config to load the graph, so it says why."""
        self.put(b"{torn")
        r = self.c.get("/api/impact", params={"path": "shop/text.py", "lines": "1-2",
                                              "sync_ms": "20000"})
        self.assertEqual(409, r.status_code, r.text)
        self.assertEqual("ConfigError", r.json()["error"])
        self.assertIn("manifest is not valid JSON", r.json()["note"])

    def test_a_graph_view_refused_by_the_torn_manifest_is_not_a_second_row(self):
        """The page asks impact and health together at load: the impact job's ConfigError is the
        config row's fact, not a "graph views failing" row beside it."""
        self.put(b"")
        r = self.c.get("/api/impact", params={"path": "shop/text.py", "lines": "1-2",
                                              "sync_ms": "20000"})
        self.assertEqual(409, r.status_code, r.text)
        self.assert_one_config_row(self.rows(), "after a refused impact")


if __name__ == "__main__":
    unittest.main()
