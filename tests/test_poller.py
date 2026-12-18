import unittest

from helpers import *  # noqa: F401,F403
from lost_code_cex_alerts import poller
from lost_code_cex_alerts.poller import MockFetcher

R = "demo/bitcoin"
H1, H2 = "1" * 40, "2" * 40


def routes(head=H1, http=200, branches=None, release="v1.0.0", archived=False, license="MIT", default="master"):
    rt = {"/repos/%s" % R: (http, {"full_name": R, "archived": archived, "default_branch": default,
                                  "license": {"spdx_id": license} if license else None,
                                  "pushed_at": "2026-12-01T00:00:00Z"} if http == 200 else {"message": "x"})}
    rt["/repos/%s/commits/%s" % (R, default)] = (200, {"sha": head, "commit": {
        "author": {"name": "Alice", "date": "2026-12-01T10:00:00Z"}, "message": "Fix bug\n\nlonger body"}})
    br = branches if branches is not None else {default: head, "dev": "d" * 40}
    rt["/repos/%s/branches?per_page=100" % R] = (200, [{"name": n, "commit": {"sha": s}} for n, s in br.items()])
    rt["/repos/%s/releases/latest" % R] = ((200, {"tag_name": release, "name": release, "published_at": "p",
                                                 "html_url": "u"}) if release else (404, {"message": "Not Found"}))
    return rt


class PollerTests(unittest.TestCase):
    def test_live_snapshot_fields(self):
        s = poller.snapshot_repo(MockFetcher(routes()), R, observed_at="t")
        self.assertEqual(s["status"], "live")
        self.assertEqual(s["http_status"], 200)
        self.assertEqual(s["default_branch"], "master")
        self.assertEqual(s["license"], "MIT")
        self.assertFalse(s["archived"])
        self.assertEqual(s["latest_commit"], {"sha": H1, "date": "2026-12-01T10:00:00Z", "author": "Alice",
                                            "message": "Fix bug"})
        self.assertEqual(s["branches"], {"dev": "d" * 40, "master": H1})
        self.assertEqual(s["latest_release"]["tag"], "v1.0.0")
        self.assertIsNone(s["compare"])

    def test_404_is_deleted(self):
        s = poller.snapshot_repo(MockFetcher(routes(http=404)), R)
        self.assertEqual((s["status"], s["http_status"]), ("deleted", 404))

    def test_451_is_takedown(self):
        s = poller.snapshot_repo(MockFetcher(routes(http=451)), R)
        self.assertEqual((s["status"], s["http_status"]), ("takedown", 451))

    def test_403_is_error_not_deleted(self):
        s = poller.snapshot_repo(MockFetcher(routes(http=403)), R)
        self.assertEqual(s["status"], "error")

    def test_no_release(self):
        s = poller.snapshot_repo(MockFetcher(routes(release=None)), R)
        self.assertIsNone(s["latest_release"])

    def test_compare_when_head_moved(self):
        prev = poller.snapshot_repo(MockFetcher(routes(head=H1)), R)
        rt = routes(head=H2)
        rt["/repos/%s/compare/%s...%s" % (R, H1, H2)] = (200, {
            "status": "ahead", "ahead_by": 3, "behind_by": 0, "total_commits": 3,
            "commits": [{"sha": H2}],
            "files": [{"status": "modified", "additions": 10, "deletions": 2},
                      {"status": "removed", "additions": 0, "deletions": 50}]})
        s = poller.snapshot_repo(MockFetcher(rt), R, previous=prev)
        c = s["compare"]
        self.assertEqual(c["status"], "ahead")
        self.assertEqual((c["files"], c["additions"], c["deletions"], c["deleted_files"]), (2, 10, 52, 1))

    def test_no_compare_when_head_unchanged(self):
        prev = poller.snapshot_repo(MockFetcher(routes(head=H1)), R)
        f = MockFetcher(routes(head=H1))
        s = poller.snapshot_repo(f, R, previous=prev)
        self.assertIsNone(s["compare"])
        self.assertFalse(any("/compare/" in c for c in f.calls))

    def test_compare_missing_base(self):
        prev = poller.snapshot_repo(MockFetcher(routes(head=H1)), R)
        s = poller.snapshot_repo(MockFetcher(routes(head=H2)), R, previous=prev)  # compare route absent -> 404
        self.assertEqual(s["compare"]["http_status"], 404)

    def test_branch_pagination_follows_link_header(self):
        rt = routes()
        nxt = "https://api.github.com/repos/%s/branches?per_page=100&page=2" % R
        rt["/repos/%s/branches?per_page=100" % R] = (
            200, [{"name": "master", "commit": {"sha": H1}}], {"Link": '<%s>; rel="next"' % nxt})
        rt[nxt] = (200, [{"name": "dev", "commit": {"sha": "d" * 40}}])
        self.assertEqual(poller.list_branches(MockFetcher(rt), R), ({"dev": "d" * 40, "master": H1}, True))

    def test_renamed_repo_recorded(self):
        rt = routes()
        rt["/repos/%s" % R] = (200, {"full_name": "demo/bitcoin-new", "archived": False,
                                    "default_branch": "master", "license": None})
        s = poller.snapshot_repo(MockFetcher(rt), R)
        self.assertEqual(s["renamed_to"], "demo/bitcoin-new")
        self.assertIsNone(s["license"])

    def test_poll_all_uses_previous_state_keys(self):
        prev_state = {"repos": {R: poller.snapshot_repo(MockFetcher(routes(head=H1)), R)}}
        out = poller.poll_all(MockFetcher(routes(head=H1)), [R], prev_state)
        self.assertEqual(out[R]["status"], "live")

    def test_fetchers_are_get_only(self):
        import inspect
        for cls in (poller.UrllibFetcher, poller.GhCliFetcher):
            src = inspect.getsource(cls)
            for verb in ("POST", "PUT", "PATCH", "DELETE"):
                self.assertNotIn('"%s"' % verb, src)

    def test_branch_listing_cut_off_marked_incomplete(self):
        rt = routes()
        nxt = "https://api.github.com/repos/%s/branches?per_page=100&page=2" % R
        rt["/repos/%s/branches?per_page=100" % R] = (
            200, [{"name": "master", "commit": {"sha": H1}}], {"Link": '<%s>; rel="next"' % nxt})
        branches, complete = poller.list_branches(MockFetcher(rt), R, max_pages=1)
        self.assertFalse(complete)
        s = poller.snapshot_repo(MockFetcher(rt), R, max_branch_pages=1)
        self.assertIn("branch_error", s)


if __name__ == "__main__":
    unittest.main()
