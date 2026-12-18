import unittest

from helpers import TOKEN, clone, cmp, gone, snap  # noqa: F401
from lost_code_cex_alerts import detector as D

A, B = "a" * 40, "b" * 40


def types(alerts):
    return sorted(a.event_type for a in alerts)


class DetectorTests(unittest.TestCase):
    def test_no_previous_snapshot_no_alerts(self):
        self.assertEqual(D.compare_snapshots(None, snap(), TOKEN), [])

    def test_unchanged_no_alerts(self):
        self.assertEqual(D.compare_snapshots(snap(), snap(), TOKEN), [])

    def test_repo_deleted(self):
        al = D.compare_snapshots(snap(), gone(), TOKEN)
        self.assertEqual(types(al), [D.REPO_DELETED])
        self.assertEqual(al[0].severity, D.CRITICAL)
        self.assertEqual(al[0].category, "lost_code")
        self.assertEqual(al[0].details["previous_head"], A)

    def test_dmca(self):
        al = D.compare_snapshots(snap(), gone("takedown", 451), TOKEN)
        self.assertEqual(types(al), [D.DMCA_TAKEDOWN])
        self.assertEqual(al[0].severity, D.CRITICAL)

    def test_deleted_twice_no_repeat(self):
        self.assertEqual(D.compare_snapshots(gone(), gone(), TOKEN), [])

    def test_takedown_then_deleted_no_repeat(self):
        self.assertEqual(D.compare_snapshots(gone("takedown", 451), gone(), TOKEN), [])

    def test_restored(self):
        al = D.compare_snapshots(gone(), snap(), TOKEN)
        self.assertEqual(types(al), [D.REPO_RESTORED])

    def test_error_snapshot_ignored(self):
        self.assertEqual(D.compare_snapshots(snap(), {"status": "error", "http_status": 403}, TOKEN), [])
        self.assertEqual(D.compare_snapshots({"status": "error"}, snap(), TOKEN), [])

    def test_archived(self):
        al = D.compare_snapshots(snap(), snap(archived=True), TOKEN)
        self.assertEqual(types(al), [D.REPO_ARCHIVED])
        self.assertEqual(al[0].severity, D.HIGH)

    def test_already_archived_no_alert(self):
        self.assertEqual(D.compare_snapshots(snap(archived=True), snap(archived=True), TOKEN), [])

    def test_new_commits(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(ahead_by=3)), TOKEN)
        self.assertEqual(types(al), [D.NEW_COMMITS])
        a = al[0]
        self.assertEqual(a.severity, D.INFO)
        self.assertEqual(a.details["commits_ahead"], 3)
        self.assertIn("/compare/%s...%s" % (A, B), a.links["compare"])
        self.assertIn("3 new commit(s)", a.title)

    def test_large_diff_by_changes(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(additions=900, deletions=200)), TOKEN)
        self.assertEqual(types(al), [D.LARGE_DIFF, D.NEW_COMMITS])

    def test_large_diff_by_files(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(files=50)), TOKEN)
        self.assertIn(D.LARGE_DIFF, types(al))

    def test_force_push_diverged(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp("diverged", behind_by=2)), TOKEN)
        self.assertEqual(types(al), [D.FORCE_PUSH_ORPHAN])
        self.assertEqual(al[0].severity, D.HIGH)
        self.assertEqual(al[0].details["before_head"], A)

    def test_force_push_behind(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp("behind", behind_by=4, ahead_by=0)), TOKEN)
        self.assertEqual(types(al), [D.FORCE_PUSH_ORPHAN])

    def test_force_push_previous_head_missing(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(http=404)), TOKEN)
        self.assertEqual(types(al), [D.FORCE_PUSH_ORPHAN])
        self.assertIn("not found", al[0].details["reason"])

    def test_branch_deleted(self):
        old = snap(branches={"master": A, "dev": "d" * 40, "feature": "f" * 40})
        new = snap(branches={"master": A, "dev": "d" * 40})
        al = D.compare_snapshots(old, new, TOKEN)
        self.assertEqual(types(al), [D.BRANCH_DELETED])
        self.assertEqual(al[0].details["branch"], "feature")
        self.assertFalse(al[0].details["head_kept_on_another_branch"])

    def test_branch_deleted_head_kept_elsewhere(self):
        old = snap(branches={"master": A, "feature": "d" * 40})
        new = snap(branches={"master": A, "dev": "d" * 40})
        al = D.compare_snapshots(old, new, TOKEN)
        self.assertTrue(al[0].details["head_kept_on_another_branch"])

    def test_branch_listing_error_does_not_report_deletions(self):
        old = snap(branches={"master": A, "feature": "f" * 40})
        new = snap(branches={"master": A}, branch_error="network")
        self.assertEqual(D.compare_snapshots(old, new, TOKEN), [])

    def test_default_branch_changed(self):
        old = snap(default="master", branches={"master": A})
        new = snap(default="main", branches={"main": A})
        al = D.compare_snapshots(old, new, TOKEN)
        self.assertEqual(types(al), [D.DEFAULT_BRANCH_CHANGED])

    def test_license_changed(self):
        al = D.compare_snapshots(snap(license="MIT"), snap(license="GPL-3.0"), TOKEN)
        self.assertEqual(types(al), [D.LICENSE_CHANGED])
        self.assertEqual(al[0].details, {"before": "MIT", "after": "GPL-3.0"})

    def test_release_published(self):
        al = D.compare_snapshots(snap(release="v1.0.0"), snap(release="v1.1.0"), TOKEN)
        self.assertEqual(types(al), [D.RELEASE_PUBLISHED])
        self.assertEqual(al[0].links["release"], "https://github.com/demo/bitcoin/releases/tag/v1.1.0")

    def test_first_release_when_none_before(self):
        al = D.compare_snapshots(snap(release=None), snap(release="v0.1.0"), TOKEN)
        self.assertEqual(types(al), [D.RELEASE_PUBLISHED])

    def test_mass_deletion_by_lines(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(deletions=500, additions=0)), TOKEN)
        self.assertEqual(types(al), [D.MASS_DELETION, D.NEW_COMMITS])

    def test_mass_deletion_by_removed_files(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(deletions=30, removed=20, files=20)), TOKEN)
        self.assertIn(D.MASS_DELETION, types(al))
        self.assertNotIn(D.LARGE_DIFF, types(al))

    def test_mass_deletion_thresholds_configurable(self):
        cfg = D.DetectorConfig(mass_min_deletions=10, mass_min_deleted_files=2)
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(deletions=12)), TOKEN, cfg)
        self.assertIn(D.MASS_DELETION, types(al))
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(deletions=12)), TOKEN)
        self.assertNotIn(D.MASS_DELETION, types(al))

    def test_mass_deletion_on_force_push(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp("diverged", deletions=5000, behind_by=1)), TOKEN)
        self.assertEqual(types(al), [D.FORCE_PUSH_ORPHAN, D.MASS_DELETION])

    def test_alert_carries_token_and_cexs(self):
        a = D.compare_snapshots(snap(), gone(), TOKEN)[0]
        self.assertEqual((a.symbol, a.cexs, a.repo), ("BTC", TOKEN["cexs"], "demo/bitcoin"))

    def test_alert_id_stable_across_observation_times(self):
        a1 = D.compare_snapshots(snap(), gone(), TOKEN)[0]
        g = gone()
        g["observed_at"] = "2027-01-01T00:00:00Z"
        a2 = D.compare_snapshots(snap(), g, TOKEN)[0]
        self.assertEqual(a1.id, a2.id)

    def test_sort_by_severity(self):
        al = D.compare_snapshots(snap(A), snap(B, compare=cmp(additions=2000)), TOKEN)
        al += D.compare_snapshots(snap(), gone(), TOKEN)
        self.assertEqual([a.severity for a in D.sort_alerts(al)], [D.CRITICAL, D.MEDIUM, D.INFO])
        dicts = [a.to_dict() for a in al]
        self.assertEqual([a["severity"] for a in D.sort_alerts(dicts)], [D.CRITICAL, D.MEDIUM, D.INFO])

    def test_event_type_lists(self):
        for t in (D.REPO_DELETED, D.DMCA_TAKEDOWN, D.FORCE_PUSH_ORPHAN, D.BRANCH_DELETED, D.MASS_DELETION):
            self.assertIn(t, D.LOST_CODE_TYPES)
        for t in D.EVENT_TYPES:
            self.assertIn(t, D.DEFAULT_SEVERITY)


if __name__ == "__main__":
    unittest.main()
