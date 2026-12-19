"""Exercise sync against a temporary release store. No network or signing key."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import github_sync as sync


store = sync.store
BASE = "a" * 40
PATCH = "b" * 40
NEW = BASE[:7] + "c" * 33  # Same short prefix as BASE.
AUTO = "2026.01.01-aaaaaaa"
MANUAL = "manual-ui"


class SyncTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.enterContext(patch.object(store, "DATA_ROOT", self.root))
        store.ensure_dirs()
        store.init_db()
        self.lookup = self.enterContext(patch.object(sync, "_latest_commit", return_value={"sha": BASE}))
        self.ci = self.enterContext(patch.object(sync, "_ci_green", return_value=(True, "ok")))
        self.fetch = self.enterContext(patch.object(sync, "_git_tree", return_value=self.root))
        self.enterContext(patch.object(sync, "_log"))
        self.enterContext(patch.object(store, "validate_keypatch_tree", return_value=(True, "ok")))
        self.build = self.enterContext(patch.object(store, "build_content_pack", side_effect=self.create))
        self.notice = self.enterContext(patch.object(sync, "_create_announcement"))

    def create(self, tree, *, version, commit, notes=""):
        filename = version + ".zip"
        (self.root / "content" / "packs" / filename).write_bytes(b"test")
        with store.db() as con:
            con.execute(
                "INSERT OR REPLACE INTO content_releases"
                "(version,filename,sha256,size,commit_sha,status,published_at) VALUES(?,?,?,?,?,?,?)",
                (version, filename, "0" * 64, 4, commit, "ready", store.now_iso()),
            )
        return {"size": 4}

    def select_manual(self, commit=PATCH):
        self.create(self.root, version=AUTO, commit=BASE)
        store.publish_content(AUTO, "github-sync", "system")
        store.set_github_state(github_last_sha=BASE, github_last_version=AUTO)
        self.create(self.root, version=MANUAL, commit=commit)
        store.publish_content(MANUAL, "operator", "updater")

    def test_manual_selection_survives_repeated_sync(self):
        self.select_manual()
        for _ in range(2):
            self.assertEqual(sync.sync_once()["status"], "kept_current")
            self.assertEqual(store.current_content()["version"], MANUAL)
            self.assertEqual(store.github_state()["github_last_version"], AUTO)
            self.assertTrue(store.github_state()["github_last_sync_at"])
        self.fetch.assert_not_called()
        self.build.assert_not_called()
        self.notice.assert_not_called()

    def test_no_commit_metadata_on_manual_upload(self):
        self.select_manual(commit="")
        self.assertEqual(sync.sync_once()["status"], "kept_current")
        self.assertEqual(store.current_content()["version"], MANUAL)

    def test_new_revision_waits_for_ci_then_publishes(self):
        self.select_manual()
        self.lookup.return_value = {"sha": NEW}
        self.ci.return_value = False, "pending"
        self.assertEqual(sync.sync_once()["status"], "waiting_ci")
        self.assertEqual(store.github_state()["github_last_sha"], NEW)
        self.assertEqual(store.current_content()["version"], MANUAL)
        self.ci.return_value = True, "ok"
        self.assertEqual(sync.sync_once()["status"], "published")
        self.assertEqual(store.current_content()["commit_sha"], NEW)
        self.assertEqual(sync.sync_once()["status"], "up_to_date")
        self.notice.assert_called_once()

    def test_force_still_republishes(self):
        self.select_manual()
        self.assertEqual(sync.sync_once(force=True)["status"], "published")
        self.assertEqual(store.current_content()["commit_sha"], BASE)
        self.notice.assert_called_once()

    def test_initial_release_and_missing_history(self):
        store.set_github_state(github_last_version="missing")
        self.assertEqual(sync.sync_once()["status"], "published")
        self.assertEqual(store.current_content()["commit_sha"], BASE)
        self.assertEqual(sync.sync_once()["status"], "up_to_date")
        store.set_github_state(github_last_version="missing")
        self.lookup.return_value = {"sha": NEW}
        self.assertEqual(sync.sync_once()["status"], "published")
        self.assertEqual(store.current_content()["commit_sha"], NEW)


if __name__ == "__main__":
    unittest.main()
