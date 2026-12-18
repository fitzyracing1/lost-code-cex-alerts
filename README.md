# lost-code-cex-alerts

A standalone, read-only watcher that turns lost-code and codebase-change events in the public
GitHub repositories of **CEX-listed tokens** into informational alerts: a JSON alert log, an
RSS 2.0 feed, a Markdown digest, and webhook payloads.

> Informational only. Alerts are factual observations of public GitHub repositories (HTTP status,
> commits, branches, releases, licenses). Nothing here is financial or trading advice.

This is a separate project inspired by the event types of
[lost-code-crypto](https://github.com/fitzyracing1/lost-code-crypto) (`REPO_DELETED`,
`DMCA_TAKEDOWN`, `FORCE_PUSH_ORPHAN`, `BRANCH_DELETED`, `MASS_DELETION`). That project is not
modified or imported.

Pure Python 3 standard library. No dependencies. Only HTTP GET requests are made to GitHub.

## Quick start

```bash
python3 -m lost_code_cex_alerts list-tokens
python3 -m lost_code_cex_alerts demo --out demo-out
python3 -m lost_code_cex_alerts scan --live --state state.json --out out/
python3 -m lost_code_cex_alerts scan --live --use-gh --state state.json --out out/
python3 -m unittest discover -s tests -v
```

## How it works

    registry.json --> poller (GitHub GET) --> snapshot --> detector (vs. previous state) --> alerts
                                                                                          |
                                          alerts.json / feed.xml / digest.md / webhook payloads

### registry.py / registry.json
15 tokens mapped to their main public source repository and the centralized exchanges that list
them: BTC, ETH, SOL, LINK, UNI, AAVE, ARB, OP, SUI, AVAX, DOT, ATOM, NEAR, LTC, DOGE.
Every `owner/repo` slug was checked against the live GitHub API (HTTP 200) on 2026-12-18.
CEX listings were checked on 2026-12-18 against the public market-data APIs of Coinbase, Kraken,
Binance, OKX and Gemini; all 15 tokens were listed on all five. Bybit's public API returned HTTP 403
from the build environment, so Bybit listings are not included. Listings change over time; treat
them as a curated snapshot.

### poller.py
Per-repo snapshot: HTTP status (200 live / 404 deleted / 451 takedown / other = error), archived
flag, default branch, license SPDX id, latest default-branch commit (SHA, date, author, first line
of message), branch heads (paginated, up to 6,000 branches; incomplete listings are marked), latest
release tag, and, when the default-branch head moved since the previous snapshot, compare stats
(`status` including `diverged`/`behind`, `ahead_by`, `behind_by`, files, additions, deletions,
deleted files).

Fetchers: `UrllibFetcher` (optionally uses a `GITHUB_TOKEN` environment variable for higher rate
limits), `GhCliFetcher` (`--use-gh`, runs `gh api --method GET`), and `MockFetcher` for offline
tests and the demo.

### detector.py
| Event | Trigger | Severity |
|---|---|---|
| `REPO_DELETED` | live repo now returns 404 | CRITICAL |
| `DMCA_TAKEDOWN` | live repo now returns 451 | CRITICAL |
| `FORCE_PUSH_ORPHAN` | previous default-branch head is no longer an ancestor (compare `diverged`/`behind`, or previous head not found) | HIGH |
| `MASS_DELETION` | compare shows >= 500 deleted lines or >= 20 removed files (configurable) | HIGH |
| `REPO_ARCHIVED` | repo became archived | HIGH |
| `BRANCH_DELETED` | a branch listed before is no longer listed | MEDIUM |
| `LICENSE_CHANGED` | detected license SPDX id changed | MEDIUM |
| `DEFAULT_BRANCH_CHANGED` | default branch renamed | MEDIUM |
| `LARGE_DIFF` | >= 1,000 added+deleted lines or >= 50 files changed (configurable), not a mass deletion | MEDIUM |
| `NEW_COMMITS` | default branch fast-forwarded | INFO |
| `RELEASE_PUBLISHED` | latest release tag changed | INFO |
| `REPO_RESTORED` | repo reachable again after 404/451 | INFO |

Transient failures (network errors, 403 rate limits, 5xx) never produce alerts and never replace
the stored snapshot. Alert ids are content fingerprints that exclude observation time, so the
same event is not logged twice.

### notifiers.py
- `alerts.json`: structured alert log (accumulated across runs, deduplicated by id).
- `feed.xml`: RSS 2.0 with `<guid>`, `<pubDate>`, `<link>` and `<category>` tags for event type,
  severity, token and each CEX (`cex:Coinbase`, ...).
- `digest.md`: Markdown digest grouped by severity, with token, CEX list, repository and links to
  the exact commits/compares/releases.
- Webhook payloads: generic JSON, Discord-style embeds, Slack-style blocks. Written to files only
  with `--webhook-format`/`--webhook-dry-run`; sent only if `--webhook-url` is explicitly passed.

### CLI
- `list-tokens [--json] [--tokens BTC,ETH]`
- `demo [--out demo-out]`: deterministic 7-tick offline simulation (baseline, codebase changes,
  force-push orphan, branch deletion, mass deletion, DMCA takedown, repo deletion) with 21 checks.
- `scan --live [--use-gh] --state state.json --out out/ [--tokens ...] [--reset] [--no-save]
  [--fresh-outputs] [--mass-min-deletions N] [--mass-min-deleted-files N]
  [--large-diff-min-changes N] [--large-diff-min-files N] [--webhook-format ...] [--webhook-url URL]`

The first `scan` records a baseline and emits no alerts.

## Live baseline

`live-baseline/` holds a real read-only baseline scan of all 15 registry repositories taken on
2026-12-18 (all HTTP 200). To continue watching from it, copy `live-baseline/state.json` to your
state path and run `scan --live` again.

## Limitations

- A 404 can also mean a repository was renamed or made private; the alert says so.
- The GitHub compare API lists at most 300 files, so diff stats for very large changes are lower bounds.
- Branch deletions are detected from the branch list; whether the deleted branch's commits survive
  elsewhere is only checked against current branch heads.
- Only the default branch's history is compared for force pushes.

## License

MIT
