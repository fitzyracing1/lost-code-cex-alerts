"""Scan orchestration: poll -> detect -> update state -> emit notifications."""
import json
import os
from datetime import datetime, timezone

from . import notifiers, registry as reg
from .detector import DetectorConfig, compare_snapshots, sort_alerts
from .poller import ERROR, poll_all

STATE_VERSION = 1


def utc_now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_state(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_state(path, state):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def run_scan(fetcher, tokens, previous_state=None, observed_at=None, config=None):
    """Poll all tokens' repos and compare with previous_state.

    Returns (new_state, alerts, report). The first scan (no previous state) is a baseline:
    snapshots are stored and no alerts are emitted.
    """
    observed_at = observed_at or utc_now_iso()
    cfg = config or DetectorConfig()
    repos = [t["repo"] for t in tokens]
    snaps = poll_all(fetcher, repos, previous_state, observed_at)
    prev_repos = dict((previous_state or {}).get("repos", {}))
    baseline = previous_state is None or not prev_repos

    new_repos = dict(prev_repos)
    alerts = []
    report = {"observed_at": observed_at, "baseline": baseline, "repos": {}, "errors": []}
    tok_by_repo = {t["repo"].lower(): t for t in tokens}

    for repo in repos:
        key = repo.lower()
        snap = snaps[repo]
        old = prev_repos.get(key)
        entry = {"http_status": snap.get("http_status"), "status": snap.get("status"),
                 "head": (snap.get("latest_commit") or {}).get("sha", ""),
                 "archived": snap.get("archived"),
                 "latest_release": (snap.get("latest_release") or {}).get("tag"),
                 "alerts": 0}
        if snap.get("status") == ERROR:
            entry["error"] = snap.get("error", "")
            report["errors"].append("%s: %s" % (repo, snap.get("error", "")))
            # keep the previous snapshot untouched
        else:
            if not baseline and old is not None:
                evs = compare_snapshots(old, snap, tok_by_repo[key], cfg)
                alerts.extend(evs)
                entry["alerts"] = len(evs)
            new_repos[key] = snap
        report["repos"][repo] = entry

    scans = int((previous_state or {}).get("scans", 0)) + 1
    new_state = {"version": STATE_VERSION, "updated_at": observed_at, "scans": scans,
                 "repos": new_repos}
    alerts = sort_alerts(alerts)
    report["alert_count"] = len(alerts)
    return new_state, [a.to_dict() for a in alerts], report


def emit_outputs(out_dir, new_alerts, generated_at, accumulate=True, notes=None, webhook_format=None):
    """Write alerts.json, feed.xml, digest.md (and optional webhook payload files) to out_dir.

    With accumulate=True, alerts.json keeps earlier alerts from previous runs (deduplicated by id),
    and the feed/digest are built from the full accumulated log.
    """
    os.makedirs(out_dir, exist_ok=True)
    alerts_path = os.path.join(out_dir, "alerts.json")
    existing = notifiers.load_alert_log(alerts_path) if accumulate else []
    merged = notifiers.merge_alerts(existing, new_alerts)
    notifiers.write_alerts_json(alerts_path, merged, generated_at, meta={"new_this_run": len(new_alerts)})
    notifiers.write_feed(os.path.join(out_dir, "feed.xml"), merged, generated_at)
    notifiers.write_digest(os.path.join(out_dir, "digest.md"), merged, generated_at, notes=notes)
    written = ["alerts.json", "feed.xml", "digest.md"]
    if webhook_format:
        fmts = list(notifiers.WEBHOOK_FORMATS) if webhook_format == "all" else [webhook_format]
        for f in fmts:
            p = os.path.join(out_dir, "webhook-%s.json" % f)
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(notifiers.WEBHOOK_FORMATS[f](new_alerts, generated_at), fh, indent=2)
                fh.write("\n")
            written.append(os.path.basename(p))
    return merged, written


def registry_notes(registry):
    notes = []
    nv = registry.get("cex_not_verified") or {}
    for k, v in sorted(nv.items()):
        notes.append("%s listings: %s" % (k, v))
    if registry.get("cex_listings_checked_at"):
        notes.append("CEX listings are a curated snapshot checked on %s." % registry["cex_listings_checked_at"])
    return notes


def load_tokens(registry_path=None, symbols=None):
    registry = reg.load_registry(registry_path)
    return registry, reg.select(registry, symbols)
