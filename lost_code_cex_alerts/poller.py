"""Read-only GitHub poller.

Captures a per-repo snapshot from the public GitHub REST API using only GET requests:
HTTP status (200 / 404 / 451 / other), archived flag, default branch, license SPDX id,
latest default-branch commit, branch heads, latest release tag, and (when a previous
snapshot exists) compare stats between the previous default-branch head and the current one.

Fetchers implement one method, ``get(path) -> (status, data, headers)``, so tests and the
demo can use an offline mock fetcher with no network access.
"""
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
USER_AGENT = "lost-code-cex-alerts (read-only)"

LIVE, DELETED, TAKEDOWN, ERROR = "live", "deleted", "takedown", "error"


class FetchError(Exception):
    pass


class UrllibFetcher:
    """GET-only fetcher using urllib. Uses GITHUB_TOKEN from the environment if set."""

    def __init__(self, token=None, timeout=30, api=API):
        self._token = token if token is not None else (os.environ.get("GITHUB_TOKEN") or None)
        self.timeout = timeout
        self.api = api.rstrip("/")

    def get(self, path):
        url = path if path.startswith("http") else self.api + path
        headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT,
                   "X-GitHub-Api-Version": "2022-11-28"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(body) if body.strip() else None), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", "replace")
                data = json.loads(body) if body.strip() else None
            except Exception:
                data = None
            return exc.code, data, dict(exc.headers or {})
        except (urllib.error.URLError, OSError) as exc:
            raise FetchError("network error for %s: %s" % (path, exc))


class GhCliFetcher:
    """GET-only fetcher that shells out to ``gh api`` (uses gh's own login for rate limits)."""

    def __init__(self, gh="gh", timeout=60):
        self.gh = gh
        self.timeout = timeout

    def get(self, path):
        proc = subprocess.run([self.gh, "api", "--method", "GET", "-i", path],
                              capture_output=True, text=True, timeout=self.timeout)
        out = proc.stdout or ""
        if not out.startswith("HTTP/"):
            raise FetchError("gh api failed for %s: %s" % (path, (proc.stderr or "").strip()[:300]))
        head, sep, body = out.partition("\r\n\r\n")
        if not sep:
            head, sep, body = out.partition("\n\n")
        lines = head.splitlines()
        status = int(lines[0].split()[1])
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip()] = v.strip()
        try:
            data = json.loads(body) if body.strip() else None
        except ValueError:
            data = None
        return status, data, headers


class MockFetcher:
    """Offline fetcher: maps path -> (status, data[, headers]) or a callable returning that."""

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def get(self, path):
        self.calls.append(path)
        if path not in self.routes:
            return 404, {"message": "Not Found"}, {}
        val = self.routes[path]
        if callable(val):
            val = val()
        if len(val) == 2:
            return val[0], val[1], {}
        return val


def _next_link(headers):
    link = ""
    for k, v in (headers or {}).items():
        if k.lower() == "link":
            link = v or ""
    for part in link.split(","):
        if 'rel="next"' in part and "<" in part and ">" in part:
            return part[part.index("<") + 1:part.index(">")]
    return None


def _first_line(msg):
    return (msg or "").strip().splitlines()[0][:200] if (msg or "").strip() else ""


def _commit_info(c):
    commit = c.get("commit") or {}
    author = commit.get("author") or {}
    return {
        "sha": c.get("sha", ""),
        "date": author.get("date", ""),
        "author": author.get("name", ""),
        "message": _first_line(commit.get("message", "")),
    }


def head_sha(snap):
    if not snap:
        return ""
    lc = snap.get("latest_commit") or {}
    if lc.get("sha"):
        return lc["sha"]
    return (snap.get("branches") or {}).get(snap.get("default_branch", ""), "")


def list_branches(fetcher, repo, max_pages=60):
    """Return ({branch: head_sha}, complete). complete is False if listing failed or was cut off."""
    branches = {}
    path = "/repos/%s/branches?per_page=100" % repo
    pages = 0
    complete = True
    while path and pages < max_pages:
        status, data, headers = fetcher.get(path)
        if status != 200 or not isinstance(data, list):
            complete = False
            break
        for b in data:
            branches[b.get("name", "")] = (b.get("commit") or {}).get("sha", "")
        path = _next_link(headers)
        pages += 1
    if path:
        complete = False
    branches.pop("", None)
    return dict(sorted(branches.items())), complete


def compare(fetcher, repo, base, head):
    """Compare base...head. Returns stats, or a dict with non-200 http_status if base is gone."""
    status, data, _ = fetcher.get("/repos/%s/compare/%s...%s" % (repo, base, head))
    if status != 200 or not isinstance(data, dict):
        return {"http_status": status, "base": base, "head": head}
    files = data.get("files") or []
    return {
        "http_status": 200,
        "base": base,
        "head": head,
        "status": data.get("status", ""),
        "ahead_by": int(data.get("ahead_by", 0)),
        "behind_by": int(data.get("behind_by", 0)),
        "total_commits": int(data.get("total_commits", 0)),
        "files": len(files),
        "files_truncated": len(files) >= 300,
        "additions": sum(int(f.get("additions", 0)) for f in files),
        "deletions": sum(int(f.get("deletions", 0)) for f in files),
        "deleted_files": sum(1 for f in files if f.get("status") == "removed"),
        "commits": [c.get("sha", "") for c in (data.get("commits") or [])],
    }


def snapshot_repo(fetcher, repo, previous=None, observed_at=None, max_branch_pages=60):
    """Build a snapshot dict for one repo. ``previous`` is the last stored snapshot, if any."""
    snap = {"repo": repo, "observed_at": observed_at, "http_status": None, "status": ERROR,
            "html_url": "https://github.com/%s" % repo}
    try:
        status, data, _ = fetcher.get("/repos/%s" % repo)
    except FetchError as exc:
        snap["error"] = str(exc)
        return snap
    snap["http_status"] = status
    if status == 404:
        snap["status"] = DELETED
        return snap
    if status == 451:
        snap["status"] = TAKEDOWN
        snap["message"] = (data or {}).get("message", "") if isinstance(data, dict) else ""
        return snap
    if status != 200 or not isinstance(data, dict):
        snap["error"] = "unexpected HTTP %s" % status
        return snap

    snap["status"] = LIVE
    if data.get("full_name") and data["full_name"].lower() != repo.lower():
        snap["renamed_to"] = data["full_name"]
    snap["archived"] = bool(data.get("archived", False))
    snap["default_branch"] = data.get("default_branch", "")
    lic = data.get("license") or {}
    snap["license"] = lic.get("spdx_id") if isinstance(lic, dict) else None
    snap["pushed_at"] = data.get("pushed_at", "")

    default = snap["default_branch"]
    snap["latest_commit"] = None
    if default:
        try:
            cs, cd, _ = fetcher.get("/repos/%s/commits/%s" % (repo, urllib.parse.quote(default, safe="")))
            if cs == 200 and isinstance(cd, dict):
                snap["latest_commit"] = _commit_info(cd)
        except FetchError as exc:
            snap["commit_error"] = str(exc)
    try:
        snap["branches"], complete = list_branches(fetcher, repo, max_branch_pages)
        if not complete:
            snap["branch_error"] = "branch listing incomplete"
    except FetchError as exc:
        snap["branches"] = {}
        snap["branch_error"] = str(exc)
    if snap["latest_commit"] is None and default in snap["branches"]:
        snap["latest_commit"] = {"sha": snap["branches"][default], "date": "", "author": "", "message": ""}

    snap["latest_release"] = None
    try:
        rs, rd, _ = fetcher.get("/repos/%s/releases/latest" % repo)
        if rs == 200 and isinstance(rd, dict):
            snap["latest_release"] = {"tag": rd.get("tag_name", ""), "name": rd.get("name") or "",
                                      "published_at": rd.get("published_at") or "",
                                      "url": rd.get("html_url", "")}
    except FetchError as exc:
        snap["release_error"] = str(exc)

    snap["compare"] = None
    prev_head = head_sha(previous) if previous else ""
    cur_head = head_sha(snap)
    if previous and previous.get("status") == LIVE and prev_head and cur_head and prev_head != cur_head:
        try:
            snap["compare"] = compare(fetcher, repo, prev_head, cur_head)
        except FetchError as exc:
            snap["compare"] = {"http_status": None, "error": str(exc), "base": prev_head, "head": cur_head}
    return snap


def poll_all(fetcher, repos, previous_state=None, observed_at=None):
    prev = (previous_state or {}).get("repos", {})
    out = {}
    for repo in repos:
        out[repo] = snapshot_repo(fetcher, repo, prev.get(repo.lower()), observed_at)
    return out
