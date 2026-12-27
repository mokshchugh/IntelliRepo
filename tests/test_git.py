import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from examples.retry_history import create_repository
from intellirepo.git import Repository, RepositoryError


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class RepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workspace = TemporaryDirectory()
        cls.addClassCleanup(workspace.cleanup)
        cls.path = Path(workspace.name) / "retry-history"
        create_repository(cls.path)
        cls.repository = Repository(cls.path)

    def test_tags_see_their_own_trees(self):
        old = self.repository.inspect("v1.0")
        new = self.repository.inspect("v1.1")
        self.assertNotEqual(old.commit, new.commit)
        self.assertEqual({file.path for file in old.files}, {"client.py", "test_client.py"})
        self.assertEqual(
            {file.path for file in new.files}, {"transport/client.py", "test_client.py", "docs/retries.md"}
        )
        self.assertNotIn(new.commit, {commit.oid for commit in old.history})
        with self.assertRaises(RepositoryError):
            self.repository.read_blob("v1.1^", "docs/retries.md")

    def test_merge_diff_depends_on_parent(self):
        merge = self.repository.inspect("v1.1^").history[0]
        first = self.repository.parent_diff(merge.oid)
        second = self.repository.parent_diff(merge.oid, parent_number=2)
        self.assertEqual(merge.parents, (first.parent, second.parent))
        self.assertEqual(first.parent, self.repository.resolve("v1.0"))
        self.assertEqual(second.parent, self.repository.resolve("retry-policy"))
        self.assertIn(b'+    return timed_out and attempt == 1 and method in {"GET", "HEAD"}', first.patch)
        self.assertEqual(second.patch, b"")
        with self.assertRaisesRegex(RepositoryError, "has 2 parents"):
            self.repository.parent_diff(merge.oid, parent_number=3)

    def test_root_diff_and_reversal(self):
        root = self.repository.parent_diff("v1.0")
        restored = self.repository.parent_diff("HEAD")
        self.assertIsNone(root.parent)
        self.assertIn(b"--- /dev/null", root.patch)
        self.assertIn(b'-    return timed_out and attempt == 1 and method in {"GET", "HEAD"}', restored.patch)
        self.assertIn(b"+    return timed_out and attempt == 1\n", restored.patch)

    def test_history_limit_is_reported(self):
        index = self.repository.inspect("v1.1", history_limit=1)
        self.assertTrue(index.history_truncated)
        self.assertEqual([commit.oid for commit in index.history], [index.commit])
        self.assertFalse(self.repository.inspect("v1.0", history_limit=1).history_truncated)

    def test_shallow_history_preserves_the_missing_parent_id(self):
        with TemporaryDirectory() as directory:
            shallow_path = Path(directory) / "shallow"
            subprocess.run(
                ["git", "clone", "--quiet", "--depth=1", self.path.as_uri(), str(shallow_path)],
                check=True,
            )
            shallow = Repository(shallow_path)
            index = shallow.inspect("HEAD")
            parent = self.repository.resolve("HEAD^")
            self.assertTrue(index.shallow)
            self.assertFalse(index.history_truncated)
            self.assertEqual(len(index.history), 1)
            self.assertEqual(index.history[0].parents, (parent,))
            with self.assertRaisesRegex(RepositoryError, f"Parent {parent} .* is unavailable"):
                shallow.parent_diff("HEAD")

    def test_answer_key_evidence_is_reproducible_and_in_scope(self):
        keys = json.loads((PROJECT_ROOT / "examples" / "retry_answer_keys.json").read_text())
        for case in keys["cases"]:
            with self.subTest(case=case["id"]):
                endpoints = set()
                reachable = set()
                for ref, expected_commit in case["revisions"].items():
                    index = self.repository.inspect(ref)
                    self.assertEqual(index.commit, expected_commit)
                    endpoints.add(index.commit)
                    reachable.update(commit.oid for commit in index.history)
                source_commits = reachable if case["view"] == "history" else endpoints
                self.assertTrue(reachable.isdisjoint(case.get("disallowed_commits", [])))
                for source in case.get("sources", []):
                    self.assertIn(source["commit"], source_commits)
                    lines = self.repository.read_blob(source["commit"], source["path"]).decode().splitlines()
                    start, end = source["lines"]
                    self.assertLessEqual(1, start)
                    self.assertLessEqual(start, end)
                    self.assertLessEqual(end, len(lines))
                    self.assertIn(source["contains"], "\n".join(lines[start - 1:end]))
                for diff in case.get("diffs", []):
                    self.assertIn(diff["commit"], reachable)
                    self.assertIn(diff["parent"], reachable)
                    result = self.repository.parent_diff(diff["commit"], parent_number=diff["parent_number"])
                    self.assertEqual(result.parent, diff["parent"])
                    self.assertIn(diff["contains"].encode(), result.patch)

    def test_cli_pins_revision_and_reports_missing_refs(self):
        args = [sys.executable, "-m", "intellirepo", "inspect", str(self.path)]
        result = subprocess.run([*args, "v1.1"], cwd=PROJECT_ROOT, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["commit"], self.repository.resolve("v1.1"))
        missing = subprocess.run([*args, "v1.2"], cwd=PROJECT_ROOT, capture_output=True, check=False)
        self.assertEqual(missing.returncode, 1)
        self.assertIn(b"Could not resolve revision 'v1.2'", missing.stderr)


if __name__ == "__main__":
    unittest.main()
