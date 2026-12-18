import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TOKEN = {"symbol": "BTC", "name": "Bitcoin", "repo": "demo/bitcoin",
         "cexs": ["Coinbase", "Kraken", "Binance"]}


def snap(head="a" * 40, status="live", http=200, branches=None, archived=False, default="master",
         license="MIT", release="v1.0.0", compare=None, observed_at="2026-12-02T00:00:00Z", **extra):
    s = {
        "repo": "demo/bitcoin", "observed_at": observed_at, "status": status, "http_status": http,
        "archived": archived, "default_branch": default, "license": license,
        "latest_commit": {"sha": head, "date": "", "author": "", "message": "msg"} if head else None,
        "branches": branches if branches is not None else {default: head, "dev": "d" * 40},
        "latest_release": {"tag": release, "name": release, "published_at": "", "url": ""} if release else None,
        "compare": compare,
    }
    s.update(extra)
    return s


def gone(status="deleted", http=404):
    return {"repo": "demo/bitcoin", "observed_at": "2026-12-03T00:00:00Z", "status": status, "http_status": http}


def cmp(status="ahead", additions=10, deletions=5, files=3, removed=0, ahead_by=2, behind_by=0, http=200):
    if http != 200:
        return {"http_status": http, "base": "a" * 40, "head": "b" * 40}
    return {"http_status": 200, "status": status, "ahead_by": ahead_by, "behind_by": behind_by,
            "total_commits": ahead_by, "files": files, "additions": additions, "deletions": deletions,
            "deleted_files": removed, "files_truncated": False, "commits": []}


def clone(d):
    return copy.deepcopy(d)
