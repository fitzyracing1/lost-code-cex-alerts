"""Command-line interface for lost-code-cex-alerts."""
import argparse
import json
import os
import sys

from . import __version__, notifiers, registry as reg
from .demo import run_demo
from .detector import DetectorConfig
from .poller import GhCliFetcher, UrllibFetcher
from .scanner import emit_outputs, load_state, registry_notes, run_scan, save_state, utc_now_iso


def _print_registry(registry, tokens):
    print("%-6s %-15s %-36s %s" % ("TOKEN", "NAME", "REPOSITORY", "LISTED ON (CEXs)"))
    for t in tokens:
        print("%-6s %-15s %-36s %s" % (t["symbol"], t["name"], t["repo"], ", ".join(t["cexs"])))
    print("\n%d tokens. %s" % (len(tokens), " ".join(registry_notes(registry))))


def cmd_list_tokens(args):
    registry = reg.load_registry(args.registry)
    tokens = reg.select(registry, args.tokens.split(",") if args.tokens else None)
    if args.json:
        print(json.dumps(tokens, indent=2))
    else:
        _print_registry(registry, tokens)
    return 0


def cmd_demo(args):
    steps, failed, _ = run_demo(args.out)
    return 0 if failed == 0 else 1


def cmd_scan(args):
    if not args.live:
        print("scan needs --live (it reads the public GitHub API). Use 'demo' for the offline simulation.",
              file=sys.stderr)
        return 2
    registry = reg.load_registry(args.registry)
    tokens = reg.select(registry, args.tokens.split(",") if args.tokens else None)
    fetcher = GhCliFetcher() if args.use_gh else UrllibFetcher()
    prev = None if args.reset else load_state(args.state)
    cfg = DetectorConfig(mass_min_deletions=args.mass_min_deletions,
                         mass_min_deleted_files=args.mass_min_deleted_files,
                         large_diff_min_changes=args.large_diff_min_changes,
                         large_diff_min_files=args.large_diff_min_files)
    now = utc_now_iso()
    state, alerts, report = run_scan(fetcher, tokens, prev, now, cfg)

    print("scan at %s via %s: %d repos%s" % (now, "gh api" if args.use_gh else "urllib",
                                          len(tokens), " (baseline)" if report["baseline"] else ""))
    for repo, e in report["repos"].items():
        print("  %-36s HTTP %-4s %-8s head %-12s archived=%-5s release=%-18s alerts=%d%s" % (
            repo, e["http_status"], e["status"], (e["head"] or "-")[:12], e["archived"],
            e["latest_release"] or "-", e["alerts"], ("  ERROR: " + e["error"]) if e.get("error") else ""))
    for a in alerts:
        print("  ALERT [%s] %s %s: %s" % (a["severity"], a["symbol"], a["event_type"], a["title"]))

    if report["baseline"]:
        print("baseline recorded: no previous state, so no alerts are emitted on the first scan.")
    else:
        print("%d new alert(s)." % len(alerts))

    if not args.no_save:
        save_state(args.state, state)
        print("state saved to %s" % args.state)
    notes = registry_notes(registry)
    merged, written = emit_outputs(args.out, alerts, now, accumulate=not args.fresh_outputs, notes=notes,
                                   webhook_format=args.webhook_format or ("all" if args.webhook_dry_run else None))
    print("wrote %s to %s" % (", ".join(written), args.out))
    ok, msg, n = notifiers.validate_rss(os.path.join(args.out, "feed.xml"))
    print("feed.xml check: %s (%d items)" % (msg, n))

    if args.webhook_url:
        fmt = args.webhook_format if args.webhook_format in notifiers.WEBHOOK_FORMATS else "generic"
        if alerts or args.webhook_send_empty:
            status = notifiers.post_webhook(args.webhook_url, notifiers.WEBHOOK_FORMATS[fmt](alerts, now))
            print("webhook (%s) POST status: %s" % (fmt, status))
        else:
            print("webhook: no new alerts, nothing sent")
    return 1 if report["errors"] else 0


def build_parser():
    p = argparse.ArgumentParser(prog="lost-code-cex-alerts",
                                description="Read-only watcher for lost-code and codebase-change events in the "
                                            "public GitHub repositories of CEX-listed tokens. Informational only.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    lt = sub.add_parser("list-tokens", help="print the token -> CEX -> repo registry")
    lt.add_argument("--registry", help="path to an alternative registry.json")
    lt.add_argument("--tokens", help="comma-separated symbols to filter")
    lt.add_argument("--json", action="store_true")
    lt.set_defaults(func=cmd_list_tokens)

    dm = sub.add_parser("demo", help="run the offline deterministic multi-tick demo")
    dm.add_argument("--out", default="demo-out", help="output directory (default: demo-out)")
    dm.set_defaults(func=cmd_demo)

    sc = sub.add_parser("scan", help="poll GitHub read-only, compare with state, write alerts/feed/digest")
    sc.add_argument("--live", action="store_true", help="poll the public GitHub API")
    sc.add_argument("--state", default="state.json", help="state file (default: state.json)")
    sc.add_argument("--out", default="out", help="output directory (default: out)")
    sc.add_argument("--use-gh", action="store_true", help="use 'gh api' (gh's login) instead of urllib")
    sc.add_argument("--registry", help="path to an alternative registry.json")
    sc.add_argument("--tokens", help="comma-separated symbols to scan")
    sc.add_argument("--reset", action="store_true", help="ignore existing state and record a new baseline")
    sc.add_argument("--no-save", action="store_true", help="do not write the state file")
    sc.add_argument("--fresh-outputs", action="store_true", help="alerts.json holds only this run's alerts")
    sc.add_argument("--mass-min-deletions", type=int, default=DetectorConfig.mass_min_deletions)
    sc.add_argument("--mass-min-deleted-files", type=int, default=DetectorConfig.mass_min_deleted_files)
    sc.add_argument("--large-diff-min-changes", type=int, default=DetectorConfig.large_diff_min_changes)
    sc.add_argument("--large-diff-min-files", type=int, default=DetectorConfig.large_diff_min_files)
    sc.add_argument("--webhook-format", choices=["generic", "discord", "slack", "all"],
                    help="also write webhook payload file(s) to --out")
    sc.add_argument("--webhook-dry-run", action="store_true", help="write all three webhook payload files")
    sc.add_argument("--webhook-url", help="explicitly POST this run's alerts to this URL (never sent otherwise)")
    sc.add_argument("--webhook-send-empty", action="store_true", help="POST even when there are no new alerts")
    sc.set_defaults(func=cmd_scan)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except reg.RegistryError as exc:
        print("registry error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
