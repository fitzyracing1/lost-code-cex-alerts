"""Diff and event detector: compares the previous snapshot of a repo with the current one.

Emits typed Alert objects. Pure logic, no network. Informational only.

Lost-code events:
  REPO_DELETED (404), DMCA_TAKEDOWN (451), REPO_ARCHIVED, FORCE_PUSH_ORPHAN (previous
  default-branch head is no longer an ancestor of the current head), BRANCH_DELETED,
  MASS_DELETION (deletions or removed files over configurable thresholds).
Codebase-change events:
  NEW_COMMITS, LARGE_DIFF, RELEASE_PUBLISHED, LICENSE_CHANGED, DEFAULT_BRANCH_CHANGED.
Also: REPO_RESTORED (INFO) when a previously missing/taken-down repo is reachable again.

Transient failures (network errors, 403 rate limits, 5xx) never produce alerts and never
replace the stored snapshot, so a temporary outage cannot look like a deletion.
"""
import hashlib
import json
from dataclasses import dataclass, field, asdict

from .poller import head_sha

REPO_DELETED = "REPO_DELETED"
DMCA_TAKEDOWN = "DMCA_TAKEDOWN"
REPO_ARCHIVED = "REPO_ARCHIVED"
FORCE_PUSH_ORPHAN = "FORCE_PUSH_ORPHAN"
BRANCH_DELETED = "BRANCH_DELETED"
MASS_DELETION = "MASS_DELETION"
NEW_COMMITS = "NEW_COMMITS"
LARGE_DIFF = "LARGE_DIFF"
RELEASE_PUBLISHED = "RELEASE_PUBLISHED"
LICENSE_CHANGED = "LICENSE_CHANGED"
DEFAULT_BRANCH_CHANGED = "DEFAULT_BRANCH_CHANGED"
REPO_RESTORED = "REPO_RESTORED"

LOST_CODE_TYPES = (REPO_DELETED, DMCA_TAKEDOWN, REPO_ARCHIVED, FORCE_PUSH_ORPHAN,
                   BRANCH_DELETED, MASS_DELETION)
CHANGE_TYPES = (NEW_COMMITS, LARGE_DIFF, RELEASE_PUBLISHED, LICENSE_CHANGED, DEFAULT_BRANCH_CHANGED)
EVENT_TYPES = LOST_CODE_TYPES + CHANGE_TYPES + (REPO_RESTORED,)

CRITICAL, HIGH, MEDIUM, INFO = "CRITICAL", "HIGH", "MEDIUM", "INFO"
SEVERITIES = (CRITICAL, HIGH, MEDIUM, INFO)
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}

DEFAULT_SEVERITY = {
    REPO_DELETED: CRITICAL,
    DMCA_TAKEDOWN: CRITICAL,
    FORCE_PUSH_ORPHAN: HIGH,
    MASS_DELETION: HIGH,
    REPO_ARCHIVED: HIGH,
    BRANCH_DELETED: MEDIUM,
    LICENSE_CHANGED: MEDIUM,
    DEFAULT_BRANCH_CHANGED: MEDIUM,
    LARGE_DIFF: MEDIUM,
    NEW_COMMITS: INFO,
    RELEASE_PUBLISHED: INFO,
    REPO_RESTORED: INFO,
}

LIVE, DELETED, TAKEDOWN, ERROR = "live", "deleted", "takedown", "error"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def fingerprint(obj):
    return hashlib.sha256(("lost-code-cex-alerts-v1|" + canonical(obj)).encode("utf-8")).hexdigest()


@dataclass
class DetectorConfig:
    mass_min_deletions: int = 500        # lines deleted in the compare diff
    mass_min_deleted_files: int = 20     # files with status "removed"
    large_diff_min_changes: int = 1000   # additions + deletions
    large_diff_min_files: int = 50       # files touched

    def to_dict(self):
        return asdict(self)


@dataclass
class Alert:
    id: str
    event_type: str
    severity: str
    category: str
    repo: str
    symbol: str
    token_name: str
    cexs: list
    observed_at: str
    title: str
    summary: str
    links: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d[k] for k in d if k in cls.__dataclass_fields__})


def _gh(repo):
    return "https://github.com/%s" % repo


def make_alert(event_type, token, observed_at, title, summary, details=None, links=None, identity=None):
    repo = token["repo"]
    ident = {"repo": repo.lower(), "event_type": event_type}
    ident.update(identity or {})
    all_links = {"repo": _gh(repo)}
    all_links.update(links or {})
    return Alert(
        id=fingerprint(ident)[:16],
        event_type=event_type,
        severity=DEFAULT_SEVERITY[event_type],
        category="lost_code" if event_type in LOST_CODE_TYPES else "codebase_change",
        repo=repo,
        symbol=token["symbol"],
        token_name=token.get("name", token["symbol"]),
        cexs=list(token.get("cexs", [])),
        observed_at=observed_at or "",
        title=title,
        summary=summary,
        links=all_links,
        details=details or {},
    )


def _short(sha):
    return (sha or "")[:12]


def compare_snapshots(old, new, token, config=None):
    """Compare two snapshots of the same repo; return a list of Alerts."""
    cfg = config or DetectorConfig()
    repo = token["repo"]
    at = new.get("observed_at") or ""
    alerts = []
    if old is None or new.get("status") == ERROR:
        return alerts
    if old.get("status") == ERROR:
        return alerts

    label = "%s (%s)" % (token["symbol"], repo)

    # --- repo disappeared or taken down ---
    if new.get("status") in (DELETED, TAKEDOWN):
        if old.get("status") == LIVE:
            et = REPO_DELETED if new["status"] == DELETED else DMCA_TAKEDOWN
            code = 404 if et == REPO_DELETED else 451
            what = "is no longer reachable (HTTP 404: deleted, renamed or made private)" if et == REPO_DELETED \
                else "returns HTTP 451 (unavailable for legal reasons, e.g. a DMCA takedown)"
            prev_head = head_sha(old)
            alerts.append(make_alert(
                et, token, at,
                "%s: %s %s" % (et, label, "repository returns 404" if et == REPO_DELETED else "repository returns 451"),
                "The public repository %s %s. Last seen default-branch head: %s." % (repo, what, _short(prev_head) or "unknown"),
                details={"http_status": code, "previous_head": prev_head,
                         "previous_default_branch": old.get("default_branch", ""),
                         "previous_branches": sorted((old.get("branches") or {}).keys())},
                identity={"previous_head": prev_head}))
        return alerts

    if new.get("status") != LIVE:
        return alerts

    if old.get("status") in (DELETED, TAKEDOWN):
        alerts.append(make_alert(
            REPO_RESTORED, token, at, "REPO_RESTORED: %s is reachable again" % label,
            "The repository %s responds with HTTP 200 again after previously returning %s." % (
                repo, "404" if old.get("status") == DELETED else "451"),
            links={"commit": "%s/commit/%s" % (_gh(repo), head_sha(new))} if head_sha(new) else {},
            details={"head": head_sha(new)}, identity={"head": head_sha(new), "from": old.get("status")}))
        return alerts

    if old.get("status") != LIVE:
        return alerts

    # --- archived ---
    if new.get("archived") and not old.get("archived"):
        alerts.append(make_alert(
            REPO_ARCHIVED, token, at, "REPO_ARCHIVED: %s was archived" % label,
            "The repository %s is now marked archived (read-only) on GitHub." % repo,
            identity={"head": head_sha(new)}))

    # --- default branch renamed ---
    old_def, new_def = old.get("default_branch", ""), new.get("default_branch", "")
    default_changed = bool(old_def and new_def and old_def != new_def)
    if default_changed:
        alerts.append(make_alert(
            DEFAULT_BRANCH_CHANGED, token, at,
            "DEFAULT_BRANCH_CHANGED: %s default branch %s -> %s" % (label, old_def, new_def),
            "The default branch of %s changed from %s to %s." % (repo, old_def, new_def),
            links={"branches": "%s/branches" % _gh(repo)},
            details={"before": old_def, "after": new_def},
            identity={"before": old_def, "after": new_def}))

    # --- license ---
    if old.get("license") != new.get("license") and "license" in old and "license" in new:
        alerts.append(make_alert(
            LICENSE_CHANGED, token, at,
            "LICENSE_CHANGED: %s license %s -> %s" % (label, old.get("license"), new.get("license")),
            "The license GitHub detects for %s changed from %s to %s." % (repo, old.get("license"), new.get("license")),
            links={"license": "%s/blob/%s/LICENSE" % (_gh(repo), new_def or "HEAD")},
            details={"before": old.get("license"), "after": new.get("license")},
            identity={"before": old.get("license"), "after": new.get("license"), "head": head_sha(new)}))

    # --- release ---
    old_rel = (old.get("latest_release") or {}).get("tag") or ""
    new_rel = (new.get("latest_release") or {}).get("tag") or ""
    if new_rel and new_rel != old_rel:
        rel = new.get("latest_release") or {}
        alerts.append(make_alert(
            RELEASE_PUBLISHED, token, at, "RELEASE_PUBLISHED: %s release %s" % (label, new_rel),
            "A new latest release %s was published on %s%s." % (
                new_rel, repo, " (previous latest: %s)" % old_rel if old_rel else ""),
            links={"release": rel.get("url") or "%s/releases/tag/%s" % (_gh(repo), new_rel)},
            details={"tag": new_rel, "previous_tag": old_rel, "published_at": rel.get("published_at", ""),
                     "name": rel.get("name", "")},
            identity={"tag": new_rel}))

    # --- default branch history ---
    old_head, new_head = head_sha(old), head_sha(new)
    cmp_ = new.get("compare")
    if old_head and new_head and old_head != new_head and not default_changed:
        forced, reason = False, ""
        if cmp_ is None:
            forced, reason = False, "no compare data"
        elif cmp_.get("http_status") == 200:
            st = cmp_.get("status")
            if st in ("diverged", "behind"):
                forced, reason = True, "compare status %s (behind_by %s)" % (st, cmp_.get("behind_by"))
        elif cmp_.get("http_status") in (404, 422):
            forced, reason = True, "previous head %s not found for comparison (HTTP %s)" % (
                _short(old_head), cmp_.get("http_status"))
        compare_link = "%s/compare/%s...%s" % (_gh(repo), old_head, new_head)
        if forced:
            alerts.append(make_alert(
                FORCE_PUSH_ORPHAN, token, at,
                "FORCE_PUSH_ORPHAN: %s history rewritten on %s" % (label, new_def),
                "The previous head %s of %s on %s is no longer an ancestor of the current head %s (%s). "
                "Commits that were on the branch before may no longer be reachable from it." % (
                    _short(old_head), repo, new_def, _short(new_head), reason),
                links={"compare": compare_link, "previous_commit": "%s/commit/%s" % (_gh(repo), old_head),
                       "commit": "%s/commit/%s" % (_gh(repo), new_head)},
                details={"branch": new_def, "before_head": old_head, "after_head": new_head,
                         "reason": reason, "compare_status": (cmp_ or {}).get("status"),
                         "behind_by": (cmp_ or {}).get("behind_by")},
                identity={"before_head": old_head, "after_head": new_head}))
        else:
            lc = new.get("latest_commit") or {}
            n = (cmp_ or {}).get("ahead_by") or (cmp_ or {}).get("total_commits")
            alerts.append(make_alert(
                NEW_COMMITS, token, at,
                "NEW_COMMITS: %s %s on %s" % (label, ("%s new commit(s)" % n) if n else "new commits",
                                               new_def),
                "The default branch %s of %s moved from %s to %s%s. Latest commit: %s" % (
                    new_def, repo, _short(old_head), _short(new_head),
                    " (%s commit(s) ahead)" % n if n else "", lc.get("message", "")),
                links={"compare": compare_link, "commit": "%s/commit/%s" % (_gh(repo), new_head)},
                details={"branch": new_def, "before_head": old_head, "after_head": new_head,
                         "commits_ahead": n, "latest_commit": lc,
                         "files": (cmp_ or {}).get("files"), "additions": (cmp_ or {}).get("additions"),
                         "deletions": (cmp_ or {}).get("deletions")},
                identity={"before_head": old_head, "after_head": new_head}))

        if cmp_ and cmp_.get("http_status") == 200:
            additions = int(cmp_.get("additions", 0))
            deletions = int(cmp_.get("deletions", 0))
            removed = int(cmp_.get("deleted_files", 0))
            nfiles = int(cmp_.get("files", 0))
            stats = {"files": nfiles, "additions": additions, "deletions": deletions,
                     "deleted_files": removed, "files_truncated": bool(cmp_.get("files_truncated"))}
            mass = deletions >= cfg.mass_min_deletions or removed >= cfg.mass_min_deleted_files
            if mass:
                alerts.append(make_alert(
                    MASS_DELETION, token, at,
                    "MASS_DELETION: %s %s lines deleted, %s files removed" % (label, deletions, removed),
                    "Between %s and %s on %s, the compare diff shows %s deleted lines and %s removed files "
                    "(thresholds: %s deletions or %s removed files), across %s changed files." % (
                        _short(old_head), _short(new_head), repo, deletions, removed,
                        cfg.mass_min_deletions, cfg.mass_min_deleted_files, nfiles),
                    links={"compare": compare_link},
                    details=dict(stats, before_head=old_head, after_head=new_head,
                                 thresholds={"mass_min_deletions": cfg.mass_min_deletions,
                                             "mass_min_deleted_files": cfg.mass_min_deleted_files}),
                    identity={"before_head": old_head, "after_head": new_head}))
            elif additions + deletions >= cfg.large_diff_min_changes or nfiles >= cfg.large_diff_min_files:
                alerts.append(make_alert(
                    LARGE_DIFF, token, at,
                    "LARGE_DIFF: %s %s files changed (+%s/-%s)" % (label, nfiles, additions, deletions),
                    "Between %s and %s on %s, %s files changed with %s additions and %s deletions." % (
                        _short(old_head), _short(new_head), repo, nfiles, additions, deletions),
                    links={"compare": compare_link},
                    details=dict(stats, before_head=old_head, after_head=new_head),
                    identity={"before_head": old_head, "after_head": new_head}))

    # --- branch deletions ---
    old_br, new_br = old.get("branches") or {}, new.get("branches") or {}
    if old_br and new_br and "branch_error" not in new:
        gone = sorted(b for b in old_br if b not in new_br)
        if default_changed and old_def in gone:
            gone.remove(old_def)
        for b in gone:
            bhead = old_br.get(b, "")
            kept_elsewhere = bhead in set(new_br.values()) or bhead == new_head
            alerts.append(make_alert(
                BRANCH_DELETED, token, at, "BRANCH_DELETED: %s branch %s deleted" % (label, b),
                "Branch %s of %s (head %s) is no longer listed.%s" % (
                    b, repo, _short(bhead),
                    " Its head commit is still the head of another branch." if kept_elsewhere else ""),
                links={"branches": "%s/branches" % _gh(repo),
                       "previous_commit": "%s/commit/%s" % (_gh(repo), bhead)} if bhead else
                      {"branches": "%s/branches" % _gh(repo)},
                details={"branch": b, "branch_head": bhead, "head_kept_on_another_branch": kept_elsewhere},
                identity={"branch": b, "branch_head": bhead}))
    return alerts


def _field(a, name):
    return a.get(name, "") if isinstance(a, dict) else getattr(a, name)


def sort_alerts(alerts):
    """Sort Alert objects or alert dicts by severity, then time, token and type."""
    return sorted(alerts, key=lambda a: (SEVERITY_RANK.get(_field(a, "severity"), 9), _field(a, "observed_at"),
                                         _field(a, "symbol"), _field(a, "event_type")))
