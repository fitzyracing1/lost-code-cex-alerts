import contextlib
import io
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET

from helpers import *  # noqa: F401,F403
from lost_code_cex_alerts import cli
from lost_code_cex_alerts.demo import DEMO_TOKENS, World, files, run_demo
from lost_code_cex_alerts.scanner import load_state, run_scan


class ScanTests(unittest.TestCase):
    def test_baseline_then_change(self):
        w = World()
        state, alerts, rep = run_scan(w.fetcher(), DEMO_TOKENS, None, "t0")
        self.assertTrue(rep["baseline"])
        self.assertEqual(alerts, [])
        w.repos["demo/geth"]["release"] = "v9"
        state2, alerts2, rep2 = run_scan(w.fetcher(), DEMO_TOKENS, state, "t1")
        self.assertFalse(rep2["baseline"])
        self.assertEqual([a["event_type"] for a in alerts2], ["RELEASE_PUBLISHED"])
        self.assertEqual(state2["scans"], 2)

    def test_transient_error_keeps_previous_snapshot(self):
        w = World()
        state, _, _ = run_scan(w.fetcher(), DEMO_TOKENS, None, "t0")
        before = dict(state["repos"]["demo/bitcoin"])
        w.repos["demo/bitcoin"]["http"] = 403
        state2, alerts, rep = run_scan(w.fetcher(), DEMO_TOKENS, state, "t1")
        self.assertEqual(alerts, [])
        self.assertEqual(state2["repos"]["demo/bitcoin"], before)
        self.assertTrue(rep["errors"])
        w.repos["demo/bitcoin"]["http"] = 200
        _, alerts3, _ = run_scan(w.fetcher(), DEMO_TOKENS, state2, "t2")
        self.assertEqual(alerts3, [])

    def test_repo_missing_on_baseline_then_live_is_restored(self):
        w = World()
        w.repos["demo/dogecoin"]["http"] = 404
        state, _, _ = run_scan(w.fetcher(), DEMO_TOKENS, None, "t0")
        w.repos["demo/dogecoin"]["http"] = 200
        _, alerts, _ = run_scan(w.fetcher(), DEMO_TOKENS, state, "t1")
        self.assertEqual([(a["symbol"], a["event_type"]) for a in alerts], [("DOGE", "REPO_RESTORED")])


class DemoAndCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = cli.main(argv)
        return code, buf.getvalue()

    def test_demo_all_checks_pass(self):
        steps, failed, alerts = run_demo(os.path.join(self.dir, "demo"), out=lambda s: None)
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(steps, 20)

    def test_demo_is_deterministic(self):
        a = os.path.join(self.dir, "a")
        b = os.path.join(self.dir, "b")
        run_demo(a, out=lambda s: None)
        run_demo(b, out=lambda s: None)
        for name in ("alerts.json", "feed.xml", "digest.md"):
            with open(os.path.join(a, name)) as fa, open(os.path.join(b, name)) as fb:
                self.assertEqual(fa.read(), fb.read(), name)

    def test_demo_cli(self):
        code, out = self.run_cli(["demo", "--out", os.path.join(self.dir, "d")])
        self.assertEqual(code, 0)
        self.assertIn("21/21 checks passed", out)

    def test_list_tokens_cli(self):
        code, out = self.run_cli(["list-tokens"])
        self.assertEqual(code, 0)
        self.assertIn("bitcoin/bitcoin", out)
        self.assertIn("15 tokens", out)

    def test_list_tokens_json(self):
        code, out = self.run_cli(["list-tokens", "--json", "--tokens", "SOL"])
        self.assertEqual(json.loads(out)[0]["repo"], "anza-xyz/agave")

    def test_list_tokens_unknown(self):
        code, out = self.run_cli(["list-tokens", "--tokens", "ZZZ"])
        self.assertEqual(code, 2)

    def test_scan_requires_live(self):
        code, out = self.run_cli(["scan"])
        self.assertEqual(code, 2)
        self.assertIn("--live", out)

    def test_demo_outputs_parse(self):
        d = os.path.join(self.dir, "demo")
        run_demo(d, out=lambda s: None)
        with open(os.path.join(d, "alerts.json")) as fh:
            log = json.load(fh)
        self.assertEqual(log["count"], 11)
        root = ET.parse(os.path.join(d, "feed.xml")).getroot()
        self.assertEqual(len(root.findall("channel/item")), 11)
        st = load_state(os.path.join(d, "state.json"))
        self.assertEqual(st["scans"], 7)
        self.assertEqual(st["repos"]["demo/dogecoin"]["status"], "deleted")
        self.assertEqual(st["repos"]["demo/avalanchego"]["status"], "deleted")  # 451 at tick 5, then 404 at tick 6


if __name__ == "__main__":
    unittest.main()
