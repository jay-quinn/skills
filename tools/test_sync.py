import tempfile
import unittest
from pathlib import Path
import subprocess
from unittest.mock import patch
import sync_skills as sync


class SyncTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.origin = root / "origin"
        self.repo = root / "skills"
        self.target = root / "skills target"
        self.dest = self.target / "wide-search"
        self.git("init", "-b", "main", str(self.origin), cwd=root)
        self.commit("catalog", "one")
        self.git("switch", "-c", "skill/wide-search")
        self.commit(
            "SKILL.md",
            "---\nname: wide-search\ndescription: sufficiently descriptive skill name\n---\n",
        )
        self.git(
            "clone",
            "--single-branch",
            "-b",
            "main",
            str(self.origin),
            str(self.repo),
            cwd=root,
        )
        allow = patch.object(
            sync, "ORIGINS", {str(self.origin), self.origin.as_posix()}
        )
        allow.start()
        self.addCleanup(allow.stop)
        self.record = {}

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
            cwd=cwd or self.origin,
            capture_output=True,
            check=True,
        ).stdout

    def commit(self, name, data):
        (self.origin / name).write_text(data, encoding="utf8")
        self.git("add", name)
        self.git("commit", "-m", "fixture")

    def run_sync(self):
        if "skill" in self.record:
            self.record["previous"] = self.record["skill"]
        return sync.install(self.repo, self.target, self.record)

    def test_install_noop_update_and_backup(self):
        self.assertEqual(self.run_sync(), "updated")
        self.assertEqual(self.run_sync(), "unchanged")
        self.commit("new.txt", "new")
        self.git("switch", "main")
        self.commit("catalog", "two")
        self.assertEqual(self.run_sync(), "updated")
        self.assertEqual((self.repo / "catalog").read_text(), "two")
        self.assertTrue((Path(self.record["backup"]) / "SKILL.md").exists())
        self.assertEqual((self.dest / "new.txt").read_text(), "new")

    def test_dirty(self):
        (self.repo / "catalog").write_text("local")
        with self.assertRaisesRegex(ValueError, "dirty"):
            self.run_sync()
        self.assertFalse(self.dest.exists())

    def test_local_skill(self):
        self.run_sync()
        (self.dest / "edit").write_text("keep")
        with self.assertRaisesRegex(ValueError, "local skill"):
            self.run_sync()
        self.assertEqual((self.dest / "edit").read_text(), "keep")

    def test_invalid_branch(self):
        self.run_sync()
        self.commit("SKILL.md", "bad")
        with self.assertRaisesRegex(ValueError, "invalid"):
            self.run_sync()
        self.assertTrue((self.dest / "SKILL.md").read_text().startswith("---"))

    def test_diverged(self):
        self.git("commit", "--allow-empty", "-m", "local", cwd=self.repo)
        with self.assertRaisesRegex(ValueError, "merge-base"):
            self.run_sync()
        self.assertFalse(self.dest.exists())

    def test_restore(self):
        self.run_sync()
        self.commit("new.txt", "new")
        rename = Path.rename

        def fail(src, dest):
            if src.name == "wide-search" and dest == self.dest:
                raise PermissionError()
            return rename(src, dest)

        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            self.run_sync()
        self.assertTrue((self.dest / "SKILL.md").exists())
        self.assertFalse((self.dest / "new.txt").exists())
