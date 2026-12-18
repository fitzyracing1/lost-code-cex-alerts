"""Deterministic multi-tick end-to-end demo. Offline: a scripted mock GitHub, no network."""
import json
import os
import xml.etree.ElementTree as ET

from . import notifiers
from .detector import (BRANCH_DELETED, DEFAULT_BRANCH_CHANGED, DMCA_TAKEDOWN, FORCE_PUSH_ORPHAN,
                       LARGE_DIFF, LICENSE_CHANGED, MASS_DELETION, NEW_COMMITS, RELEASE_PUBLISHED,
                       REPO_ARCHIVED, REPO_DELETED)
from .poller import MockFetcher
from .scanner import emit_outputs, run_scan

TICKS = [
    "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z", "2026-12-03T00:00:00Z", "2026-12-04T00:00:00Z",
    "2026-12-05T00:00:00Z", "2026-12-06T00:00:00Z", "2026-12-07T00:00:00Z",
]

DEMO_TOKENS = [
    {"symbol": "BTC", "name": "Bitcoin", "repo": "demo/bitcoin", "cexs": ["Coinbase", "Kraken"]},
    {"symbol": "ETH", "name": "Ether", "repo": "demo/geth", "cexs": ["Coinbase", "Binance"]},
    {"symbol": "SOL", "name": "Solana", "repo": "demo/agave", "cexs": ["OKX", "Gemini"]},
    {"symbol": "LINK", "name": "Chainlink", "repo": "demo/chainlink", "cexs": ["Coinbase", "Kraken"]},
    {"symbol": "UNI", "name": "Uniswap", "repo": "demo/v3-core", "cexs": ["Binance", "OKX"]},
    {"symbol": "AVAX", "name": "Avalanche", "repo": "demo/avalanchego", "cexs": ["Coinbase", "Gemini"]},
    {"symbol": "DOGE", "name": "Dogecoin", "repo": "demo/dogecoin", "cexs": ["Kraken", "Binance"]},
    {"symbol": "LTC", "name": "Litecoin", "repo": "demo/litecoin", "cexs": ["Coinbase"]},
]


def sha(tag):
    """Deterministic fake 40-hex commit id derived from a short label."""
    import hashlib
    return hashlib.sha1(("demo-commit:" + tag).encode()).hexdigest()


class World:
    """Scripted GitHub state; served through MockFetcher routes."""

    def __init__(self):
        self.repos = {}
        for t in DEMO_TOKENS:
            r = t["repo"]
            self.repos[r] = {
                "http": 200, "archived": False, "default_branch": "master" if t["symbol"] in ("BTC", "LTC", "DOGE") else "main",
                "license": "MIT", "release": "v1.0.0", "head": sha(r + ":0"),
                "branches": {}, "message": "initial commit",
            }
            d = self.repos[r]["default_branch"]
            self.repos[r]["branches"] = {d: self.repos[r]["head"], "feature/x": sha(r + ":fx"),
                                        "release/1.0": sha(r + ":r10")}
        self.compares = {}  # (repo, base, head) -> compare dict or http status

    def fetcher(self):
        routes = {}
        for r, st in self.repos.items():
            routes["/repos/%s" % r] = self._repo_route(r)
            routes["/repos/%s/commits/%s" % (r, st["default_branch"])] = self._commit_route(r)
            routes["/repos/%s/branches?per_page=100" % r] = self._branches_route(r)
            routes["/repos/%s/releases/latest" % r] = self._release_route(r)
        for (r, base, head) in list(self.compares):
            routes["/repos/%s/compare/%s...%s" % (r, base, head)] = self._compare_route(r, base, head)
        # default-branch commit route must also work if the default branch is renamed mid-run
        for r, st in self.repos.items():
            for b in ("master", "main", "develop"):
                routes.setdefault("/repos/%s/commits/%s" % (r, b), self._commit_route(r))
        return MockFetcher(routes)

    def _repo_route(self, r):
        def f():
            st = self.repos[r]
            if st["http"] != 200:
                return st["http"], {"message": "not available"}
            return 200, {"full_name": r, "archived": st["archived"], "default_branch": st["default_branch"],
                         "license": {"spdx_id": st["license"]} if st["license"] else None,
                         "pushed_at": "2026-12-01T00:00:00Z"}
        return f

    def _commit_route(self, r):
        def f():
            st = self.repos[r]
            return 200, {"sha": st["head"], "commit": {"author": {"name": "Demo Dev", "date": "2026-12-01T00:00:00Z"},
                                                     "message": st["message"]}}
        return f

    def _branches_route(self, r):
        def f():
            st = self.repos[r]
            return 200, [{"name": n, "commit": {"sha": s}} for n, s in sorted(st["branches"].items())]
        return f

    def _release_route(self, r):
        def f():
            st = self.repos[r]
            if not st["release"]:
                return 404, {"message": "Not Found"}
            return 200, {"tag_name": st["release"], "name": st["release"], "published_at": "2026-11-01T00:00:00Z",
                         "html_url": "https://github.com/%s/releases/tag/%s" % (r, st["release"])}
        return f

    def _compare_route(self, r, base, head):
        def f():
            c = self.compares[(r, base, head)]
            if isinstance(c, int):
                return c, {"message": "Not Found"}
            files = c.get("_files", None)
            return 200, dict({k: v for k, v in c.items() if k != "_files"}, files=files or [])
        return f

    def move(self, r, label, files, status="ahead", ahead_by=1, behind_by=0, message="update"):
        st = self.repos[r]
        old = st["head"]
        st["head"] = sha(r + ":" + label)
        st["branches"][st["default_branch"]] = st["head"]
        st["message"] = message
        self.compares[(r, old, st["head"])] = {
            "status": status, "ahead_by": ahead_by, "behind_by": behind_by, "total_commits": ahead_by,
            "commits": [], "_files": files}
        return old, st["head"]


def files(n, additions=0, deletions=0, removed=0):
    out = []
    for i in range(n):
        out.append({"filename": "src/f%03d.py" % i, "status": "removed" if i < removed else "modified",
                    "additions": additions // max(1, n), "deletions": deletions // max(1, n)})
    # fix rounding so totals are exact
    if out:
        out[0]["additions"] += additions - sum(f["additions"] for f in out)
        out[0]["deletions"] += deletions - sum(f["deletions"] for f in out)
    return out


class Checker:
    def __init__(self, out=print):
        self.steps = 0
        self.failed = 0
        self.out = out

    def check(self, label, cond, detail=""):
        self.steps += 1
        ok = bool(cond)
        if not ok:
            self.failed += 1
        self.out("  [%s] check %02d: %s%s" % ("PASS" if ok else "FAIL", self.steps, label,
                                           (" (%s)" % detail) if detail else ""))
        return ok


def _types(alerts, symbol=None):
    return sorted(a["event_type"] for a in alerts if symbol is None or a["symbol"] == symbol)


def run_demo(out_dir, out=print):
    os.makedirs(out_dir, exist_ok=True)
    for name in ("alerts.json", "feed.xml", "digest.md"):
        p = os.path.join(out_dir, name)
        if os.path.exists(p):
            os.remove(p)
    ck = Checker(out)
    world = World()
    state = None
    per_tick = []

    def tick(i, label):
        nonlocal state
        state, alerts, report = run_scan(world.fetcher(), DEMO_TOKENS, state, TICKS[i])
        per_tick.append(alerts)
        emit_outputs(out_dir, alerts, TICKS[i], accumulate=True, webhook_format="all" if i == 6 else None)
        out("tick %d (%s): %s -> %d alert(s)%s" % (
            i, TICKS[i], label, len(alerts),
            "" if not alerts else ": " + ", ".join("%s/%s[%s]" % (a["symbol"], a["event_type"], a["severity"])
                                                 for a in alerts)))
        return alerts, report

    out("lost-code-cex-alerts demo (offline, scripted mock GitHub)")
    a0, r0 = tick(0, "baseline")
    ck.check("baseline scan stores snapshots and emits no alerts", r0["baseline"] and not a0
             and len(state["repos"]) == len(DEMO_TOKENS))

    # tick 1: codebase changes
    world.move("demo/bitcoin", "1", files(60, additions=1500, deletions=300), ahead_by=4, message="refactor p2p")
    world.repos["demo/geth"]["release"] = "v1.1.0"
    world.repos["demo/litecoin"]["license"] = "Apache-2.0"
    a1, _ = tick(1, "codebase changes")
    ck.check("tick 1: BTC NEW_COMMITS", NEW_COMMITS in _types(a1, "BTC"))
    ck.check("tick 1: BTC LARGE_DIFF", LARGE_DIFF in _types(a1, "BTC"))
    ck.check("tick 1: ETH RELEASE_PUBLISHED v1.1.0",
             [a for a in a1 if a["symbol"] == "ETH" and a["event_type"] == RELEASE_PUBLISHED
              and a["details"]["tag"] == "v1.1.0"] != [])
    ck.check("tick 1: LTC LICENSE_CHANGED MIT -> Apache-2.0",
             [a for a in a1 if a["symbol"] == "LTC" and a["event_type"] == LICENSE_CHANGED] != [])

    # tick 2: force-push orphan on SOL
    world.move("demo/agave", "2", files(5, additions=20, deletions=40), status="diverged", ahead_by=2,
               behind_by=3, message="rewritten history")
    a2, _ = tick(2, "force-push orphan")
    fp = [a for a in a2 if a["event_type"] == FORCE_PUSH_ORPHAN]
    ck.check("tick 2: SOL FORCE_PUSH_ORPHAN (compare status diverged)",
             len(fp) == 1 and fp[0]["symbol"] == "SOL" and fp[0]["details"]["compare_status"] == "diverged")
    ck.check("tick 2: force-push is HIGH and not reported as NEW_COMMITS",
             fp and fp[0]["severity"] == "HIGH" and NEW_COMMITS not in _types(a2, "SOL"))

    # tick 3: branch deletion on LINK
    del world.repos["demo/chainlink"]["branches"]["feature/x"]
    a3, _ = tick(3, "branch deletion")
    bd = [a for a in a3 if a["event_type"] == BRANCH_DELETED]
    ck.check("tick 3: LINK BRANCH_DELETED feature/x",
             len(bd) == 1 and bd[0]["symbol"] == "LINK" and bd[0]["details"]["branch"] == "feature/x")

    # tick 4: mass deletion on UNI
    world.move("demo/v3-core", "4", files(30, additions=10, deletions=2400, removed=25), ahead_by=1,
               message="remove legacy contracts")
    a4, _ = tick(4, "mass deletion")
    md = [a for a in a4 if a["event_type"] == MASS_DELETION]
    ck.check("tick 4: UNI MASS_DELETION (2400 deletions, 25 files removed)",
             len(md) == 1 and md[0]["symbol"] == "UNI" and md[0]["details"]["deletions"] == 2400
             and md[0]["details"]["deleted_files"] == 25)
    ck.check("tick 4: mass deletion replaces LARGE_DIFF", LARGE_DIFF not in _types(a4, "UNI"))

    # tick 5: DMCA on AVAX, archive on LTC
    world.repos["demo/avalanchego"]["http"] = 451
    world.repos["demo/litecoin"]["archived"] = True
    a5, _ = tick(5, "DMCA takedown")
    dm = [a for a in a5 if a["event_type"] == DMCA_TAKEDOWN]
    ck.check("tick 5: AVAX DMCA_TAKEDOWN CRITICAL",
             len(dm) == 1 and dm[0]["symbol"] == "AVAX" and dm[0]["severity"] == "CRITICAL")
    ck.check("tick 5: LTC REPO_ARCHIVED", REPO_ARCHIVED in _types(a5, "LTC"))

    # tick 6: repo deletion on DOGE (and AVAX now 404 too, but it was already taken down)
    world.repos["demo/dogecoin"]["http"] = 404
    world.repos["demo/avalanchego"]["http"] = 404
    a6, _ = tick(6, "repo deletion")
    rd = [a for a in a6 if a["event_type"] == REPO_DELETED]
    ck.check("tick 6: DOGE REPO_DELETED CRITICAL", len(rd) == 1 and rd[0]["symbol"] == "DOGE"
             and rd[0]["severity"] == "CRITICAL")
    ck.check("tick 6: AVAX (already 451) does not re-alert as deleted", "AVAX" not in [a["symbol"] for a in a6])

    # outputs
    with open(os.path.join(out_dir, "alerts.json"), encoding="utf-8") as fh:
        log = json.load(fh)
    alerts = log["alerts"]
    expected = {NEW_COMMITS, LARGE_DIFF, RELEASE_PUBLISHED, LICENSE_CHANGED, FORCE_PUSH_ORPHAN,
                BRANCH_DELETED, MASS_DELETION, DMCA_TAKEDOWN, REPO_ARCHIVED, REPO_DELETED}
    got = set(a["event_type"] for a in alerts)
    ck.check("alerts.json contains every expected event type", expected <= got,
             "missing: %s" % sorted(expected - got) if expected - got else "%d alerts" % len(alerts))
    ck.check("alerts.json ids are unique", len({a["id"] for a in alerts}) == len(alerts))
    ck.check("every alert lists token, CEXs, repo and links",
             all(a["symbol"] and a["cexs"] and a["repo"] and a["links"].get("repo") for a in alerts))

    ok, msg, n = notifiers.validate_rss(os.path.join(out_dir, "feed.xml"))
    ck.check("feed.xml is valid RSS 2.0 with guid/pubDate/link on every item", ok and n == len(alerts),
             "%s, %d items" % (msg, n))
    root = ET.parse(os.path.join(out_dir, "feed.xml")).getroot()
    cats = [c.text for c in root.iter("category")]
    ck.check("feed.xml items carry CEX tags", any((c or "").startswith("cex:") for c in cats))

    with open(os.path.join(out_dir, "digest.md"), encoding="utf-8") as fh:
        digest = fh.read()
    ck.check("digest.md groups by severity (CRITICAL, HIGH present)",
             "## CRITICAL" in digest and "## HIGH" in digest and "Informational only" in digest)
    for f in ("generic", "discord", "slack"):
        with open(os.path.join(out_dir, "webhook-%s.json" % f), encoding="utf-8") as fh:
            json.load(fh)
    ck.check("webhook payload files (generic, discord, slack) are valid JSON", True)

    with open(os.path.join(out_dir, "state.json"), "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
    out("outputs: %s" % ", ".join(sorted(os.listdir(out_dir))))
    out("demo: %d/%d checks passed" % (ck.steps - ck.failed, ck.steps))
    return ck.steps, ck.failed, alerts
