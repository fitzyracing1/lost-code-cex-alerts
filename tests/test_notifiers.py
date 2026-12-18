import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET

from helpers import TOKEN, gone, snap  # noqa: F401
from lost_code_cex_alerts import detector as D
from lost_code_cex_alerts import notifiers as N

AT = "2026-12-03T00:00:00Z"


def sample_alerts():
    al = D.compare_snapshots(snap(), gone(), TOKEN)
    s2 = snap(head="b" * 40, release="v2.0.0", observed_at=AT)
    al += D.compare_snapshots(snap(), s2, dict(TOKEN, symbol="ETH", repo="demo/geth"))
    tricky = snap()
    g = gone("takedown", 451)
    al += D.compare_snapshots(tricky, g, dict(TOKEN, symbol="AVAX", name="Avalanche <&>", repo="demo/avax"))
    return [a.to_dict() for a in D.sort_alerts(al)]


class NotifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.alerts = sample_alerts()

    def tearDown(self):
        self.tmp.cleanup()

    def test_alerts_json(self):
        p = os.path.join(self.dir, "alerts.json")
        N.write_alerts_json(p, self.alerts, AT)
        with open(p) as fh:
            doc = json.load(fh)
        self.assertEqual(doc["count"], len(self.alerts))
        self.assertEqual(doc["by_severity"]["CRITICAL"], 2)
        self.assertIn("Informational only", doc["disclaimer"])

    def test_merge_dedupes_by_id(self):
        merged = N.merge_alerts(self.alerts, self.alerts)
        self.assertEqual(len(merged), len(self.alerts))

    def test_load_missing_log(self):
        self.assertEqual(N.load_alert_log(os.path.join(self.dir, "nope.json")), [])

    def test_rss_valid_with_required_fields(self):
        p = os.path.join(self.dir, "feed.xml")
        N.write_feed(p, self.alerts, AT)
        ok, msg, n = N.validate_rss(p)
        self.assertTrue(ok, msg)
        self.assertEqual(n, len(self.alerts))
        root = ET.parse(p).getroot()
        self.assertEqual(root.get("version"), "2.0")
        for item in root.iter("item"):
            self.assertTrue(item.find("guid").text.startswith("lost-code-cex-alerts:"))
            self.assertTrue(item.find("link").text.startswith("https://github.com/"))

    def test_rss_escapes_special_characters(self):
        text = N.build_rss(self.alerts, AT)
        self.assertIn("&lt;&amp;&gt;", text)
        ET.fromstring(text)

    def test_rss_cex_tags(self):
        root = ET.fromstring(N.build_rss(self.alerts, AT))
        cats = {c.text for c in root.iter("category")}
        self.assertIn("cex:Coinbase", cats)
        self.assertIn("token:BTC", cats)
        self.assertIn("severity:CRITICAL", cats)

    def test_rss_empty_feed_valid(self):
        ok, msg, n = N.validate_rss(N.build_rss([], AT), is_text=True)
        self.assertTrue(ok, msg)
        self.assertEqual(n, 0)

    def test_validate_rejects_bad_xml(self):
        ok, _, _ = N.validate_rss("<rss><channel>", is_text=True)
        self.assertFalse(ok)
        ok, _, _ = N.validate_rss("<feed/>", is_text=True)
        self.assertFalse(ok)

    def test_digest_grouped_by_severity(self):
        md = N.build_digest(self.alerts, AT)
        self.assertLess(md.index("## CRITICAL"), md.index("## INFO"))
        self.assertIn("Listed on: Coinbase, Kraken, Binance", md)
        self.assertIn("Informational only", md)

    def test_digest_no_alerts(self):
        self.assertIn("No alerts.", N.build_digest([], AT))

    def test_webhook_generic(self):
        p = N.webhook_generic(self.alerts, AT)
        self.assertEqual(p["count"], len(self.alerts))
        json.dumps(p)

    def test_webhook_discord(self):
        p = N.webhook_discord(self.alerts, AT)
        self.assertEqual(len(p["embeds"]), len(self.alerts))
        self.assertIn("title", p["embeds"][0])
        self.assertEqual(p["embeds"][0]["fields"][0]["name"], "Token")

    def test_webhook_slack(self):
        p = N.webhook_slack(self.alerts, AT)
        self.assertEqual(p["blocks"][0]["type"], "header")
        self.assertTrue(all("type" in b for b in p["blocks"]))


if __name__ == "__main__":
    unittest.main()
