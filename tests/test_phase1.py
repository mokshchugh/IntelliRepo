from dataclasses import replace
import importlib.util
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from examples.retry_history import create_repository
from intellirepo.git import Repository, RepositoryError
from intellirepo.parsing import passages, structure


class ParsingTests(unittest.TestCase):
    def test_parser_preserves_symbols_and_fallback_line_ranges(self):
        source = "from pathlib import Path\n\nclass Reader:\n    def read(self, path: Path) -> str:\n        return ''\n"
        kind, symbols, fallback = structure("reader.py", source)
        self.assertEqual((kind, fallback), ("python", None))
        self.assertEqual([node["kind"] for node in symbols], ["import", "class", "method"])
        self.assertEqual(symbols[2]["signature"], "read(self, path: Path) -> str")
        self.assertEqual((symbols[2]["start"], symbols[2]["end"]), (4, 5))
        self.assertEqual(structure("invalid.py", "def bad(\n")[2], "python_parse_failure")
        self.assertEqual(list(passages("def bad(\n"))[0][:3], (1, 1, "def bad("))

    def test_markdown_sections_and_test_metadata(self):
        text = "# Guide\n```python\n# comment\n```\n## Details\ntext\n# Next"
        self.assertEqual([(node["name"], node["start"], node["end"]) for node in structure("guide.md", text)[1]],
                         [("Guide", 1, 6), ("Details", 5, 6), ("Next", 7, 7)])
        heading = structure("guide.md", "A heading\n=========\ncontents\n")[1][0]
        self.assertEqual((heading["name"], heading["start"], heading["end"]), ("A heading", 1, 3))
        self.assertTrue(structure("tests/test_reader.py", "def test_reader():\n    pass\n")[1][0]["test"])


class ClaimGenerator:
    """Respond with an evidence-dependent draft for integration testing."""

    def generate(self, prompt, payload):
        question = payload["question"]
        evidence = payload["evidence"]
        if "production" in question:
            claims = [{"status": "unresolved", "text": "Production telemetry would be needed.", "evidence": []}]
        elif "rationale" in question:
            note = next((e for e in evidence if e["kind"] == "documentation" and "duplicate order" in e["contents"]), None)
            if note:
                claims = [{"status": "documented", "text": "A timeout retry could create a duplicate order.", "evidence": [note["id"]]}]
            else:
                claims = [{"status": "unresolved", "text": "The eligible evidence contains no documented rationale.", "evidence": []}]
        elif "introduced" in question:
            hunks = [e for e in evidence if e["kind"] == "diff" and '+    return timed_out and attempt == 1 and method in' in e["contents"]]
            claims = [{"status": "observed", "text": "The feature change and the merge each show the new restriction.",
                       "evidence": [e["id"] for e in hunks]}]
        elif payload["view"] == "comparison":
            before = next(e for e in evidence if e["kind"] == "python" and e["side"] == "before")
            after = next(e for e in evidence if e["kind"] == "python" and e["side"] == "after")
            if "method in" not in before["contents"] and "method in" in after["contents"]:
                claims = [{"status": "observed", "text": "POST was eligible before the change and ineligible after it.",
                           "evidence": [before["id"], after["id"]]}]
            else:
                claims = [{"status": "unresolved", "text": "The excerpts do not establish the expected change.", "evidence": []}]
        else:
            implementation = [e for e in evidence if e["kind"] == "python" and "def should_retry" in e["contents"]]
            restricted = any('method in {"GET", "HEAD"}' in e["contents"] for e in implementation)
            finding = "POST retries are restricted." if restricted else "POST retries are allowed."
            claims = [{"status": "observed", "text": finding, "evidence": [e["id"] for e in implementation]}]
        return "integration-fixture/v1", {"claims": claims}


HAS_DATABASE = bool(os.environ.get("INTELLIREPO_TEST_DSN") and importlib.util.find_spec("psycopg"))


@unittest.skipUnless(HAS_DATABASE, "Set INTELLIREPO_TEST_DSN and install requirements.txt to run PostgreSQL tests")
class PhaseOneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from psycopg import sql

        from intellirepo.database import Database
        from intellirepo.ingestion import Policy, enqueue, register, run_next

        cls.database = Database(os.environ["INTELLIREPO_TEST_DSN"], f"intellirepo_test_{uuid4().hex}")
        cls.database.migrate()

        def drop_test_schema():
            with cls.database.connect() as connection:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.database.schema)))

        cls.addClassCleanup(drop_test_schema)
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.path = Path(directory.name) / "retry-history"
        create_repository(cls.path)
        cls.git = Repository(cls.path)
        cls.policy = Policy(("refs/tags/v1.0", "refs/tags/v1.1", "refs/heads/main"))
        register(cls.database, "retry", str(cls.path), cls.policy)
        queued = enqueue(cls.database, "retry")
        outcome = run_next(cls.database)
        if outcome["state"] != "published":
            raise AssertionError(outcome)
        cls.snapshot = queued["id"]

    def test_git_storage_and_content_occurrences(self):
        from intellirepo.ingestion import job_status

        job = job_status(self.database, "retry", self.snapshot)
        self.assertEqual(job["state"], "published")
        self.assertEqual(set(job["coverage"]["revisions"]), set(self.policy.refs))
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM file_changes WHERE snapshot_id = %s AND status = 'R'", (self.snapshot,),
            ).fetchall()
            self.assertEqual([(row["old_path"], row["new_path"], row["similarity"]) for row in rows],
                             [(b"client.py", b"transport/client.py", 100)])
            self.assertFalse(rows[0]["uncertain_rename"])
            blob_oid = rows[0]["new_oid"]
            paths = {row["path"] for row in connection.execute(
                "SELECT path FROM source_occurrences WHERE snapshot_id = %s AND blob_oid = %s",
                (self.snapshot, blob_oid),
            )}
            self.assertEqual(paths, {b"client.py", b"transport/client.py"})
            self.assertEqual(connection.execute(
                "SELECT count(*) AS count FROM source_texts WHERE snapshot_id = %s AND blob_oid = %s",
                (self.snapshot, blob_oid),
            ).fetchone()["count"], 1)

    def test_snapshot_comparison_history_and_rationale(self):
        from intellirepo.generation import answer
        from intellirepo.retrieval import retrieve

        question = "Where is should_retry implemented for POST timeout retries?"
        older = retrieve(self.database, "retry", question, "v1.0")
        newer = retrieve(self.database, "retry", question, "v1.1")
        self.assertIn("exact_term", newer.evidence[0].origins)
        self.assertEqual({item.commit for item in newer.evidence}, {self.git.resolve("v1.1")})
        self.assertEqual(answer(self.database, older, question, ClaimGenerator())["finding"], "POST retries are allowed.")
        self.assertEqual(answer(self.database, newer, question, ClaimGenerator())["finding"], "POST retries are restricted.")

        comparison = retrieve(self.database, "retry", question, "v1.0", view="comparison", other="v1.1")
        self.assertEqual({e.side for e in comparison.evidence}, {"before", "after", "change"})
        self.assertTrue(any(e.status == "R" for e in comparison.evidence))
        compared = answer(self.database, comparison, question, ClaimGenerator())
        self.assertEqual(compared["status"], "answered")
        self.assertEqual(compared["finding"], "POST was eligible before the change and ineligible after it.")
        self.assertEqual(len(compared["claims"][0]["evidence"]), 2)

        rationale = "What rationale was documented for retrying POST after a timeout?"
        merge = retrieve(self.database, "retry", rationale, "v1.1^", view="history")
        self.assertNotIn(self.git.resolve("v1.1"), {item.commit for item in merge.evidence})
        self.assertFalse(any(item.path == "docs/retries.md" for item in merge.evidence))
        self.assertEqual(answer(self.database, merge, rationale, ClaimGenerator())["claims"][0]["status"], "unresolved")
        documented = retrieve(self.database, "retry", rationale, "v1.1", view="history")
        self.assertEqual(answer(self.database, documented, rationale, ClaimGenerator())["claims"][0]["status"], "documented")
        production = "Did this eliminate duplicate orders in production?"
        retrieved = retrieve(self.database, "retry", production, "v1.1", view="history")
        self.assertEqual(answer(self.database, retrieved, production, ClaimGenerator())["claims"][0]["status"], "unresolved")

    def test_change_attribution_preserves_the_selected_parent(self):
        from intellirepo.generation import answer
        from intellirepo.retrieval import retrieve

        question = "Which change introduced the should_retry POST restriction?"
        found = retrieve(self.database, "retry", question, "v1.1", view="history")
        merge_oid = self.git.resolve("v1.1^")
        feature_oid = self.git.resolve("retry-policy")
        relevant = [e for e in found.evidence if e.kind == "diff" and "method in" in e.contents]
        self.assertTrue({merge_oid, feature_oid} <= {e.commit for e in relevant})
        self.assertTrue(all(e.parent == self.git.resolve("v1.0") for e in relevant))
        self.assertEqual(answer(self.database, found, question, ClaimGenerator())["status"], "answered")
        first_parent = retrieve(self.database, "retry", question, "v1.1", view="history", ancestry="first-parent")
        self.assertNotIn(feature_oid, first_parent.revisions[0].history)
        self.assertNotIn(feature_oid, {e.commit for e in first_parent.evidence})

    def test_disallowed_scope_and_forged_location(self):
        from intellirepo.generation import answer
        from intellirepo.ingestion import IndexingError
        from intellirepo.retrieval import retrieve

        with self.assertRaisesRegex(IndexingError, "unavailable"):
            retrieve(self.database, "retry", "retry", "v2.0")
        with self.assertRaisesRegex(IndexingError, "earlier release"):
            retrieve(self.database, "retry", "What changed since the previous version?", "v1.1")
        question = "where is should_retry implemented?"
        result = retrieve(self.database, "retry", question, "v1.1")
        self.assertEqual(answer(self.database, result, question, None)["status"], "search_only")
        forged = tuple(replace(item, path_key="client.py") if item.kind == "python" else item for item in result.evidence)
        output = answer(self.database, replace(result, evidence=forged), question, ClaimGenerator())
        self.assertEqual(output["status"], "search_only")
        self.assertIn("did not match", output["finding"])

    def test_exclusion_and_failed_publication_preserve_the_previous_index(self):
        from intellirepo.ingestion import enqueue, register, run_next
        from intellirepo.retrieval import retrieve

        restricted = replace(self.policy, excluded_paths=("docs/*",))
        register(self.database, "restricted", str(self.path), restricted)
        old = enqueue(self.database, "restricted")["id"]
        self.assertEqual(run_next(self.database)["state"], "published")
        question = "where is should_retry and docs/retries.md?"
        original = retrieve(self.database, "restricted", question, "v1.1", view="history")
        self.assertFalse(any(item.path.startswith("docs/") for item in original.evidence))
        enqueue(self.database, "restricted")
        with patch("intellirepo.ingestion._index_changes", side_effect=RepositoryError("simulated Git read failure")):
            self.assertEqual(run_next(self.database)["state"], "failed")
        current = retrieve(self.database, "restricted", question, "v1.1", view="history")
        self.assertEqual(current, original)
        self.assertEqual(current.snapshot, old)

    def test_queue_pins_a_branch_and_publishes_a_new_generation(self):
        from intellirepo.ingestion import Policy, enqueue, job_status, register, run_next
        from intellirepo.retrieval import retrieve

        with TemporaryDirectory() as directory:
            path = Path(directory) / "rewritten"
            create_repository(path)
            git = Repository(path)
            register(self.database, "rewritten", str(path), Policy(("refs/heads/main",)))
            first = enqueue(self.database, "rewritten")["id"]
            original_oid = git.resolve("main")
            new_oid = git.resolve("v1.0")
            subprocess.run(["git", "-C", str(path), "update-ref", "refs/heads/main", new_oid], check=True)
            self.assertEqual(run_next(self.database)["state"], "published")
            self.assertEqual(retrieve(self.database, "rewritten", "should_retry", "main").revisions[0].commit, original_oid)
            enqueue(self.database, "rewritten")
            self.assertEqual(run_next(self.database)["state"], "published")
            self.assertEqual(retrieve(self.database, "rewritten", "should_retry", "main").revisions[0].commit, new_oid)
            self.assertEqual(retrieve(self.database, "rewritten", "should_retry", "main", snapshot=first).revisions[0].commit, original_oid)
            subprocess.run(["git", "-C", str(path), "update-ref", "-d", "refs/heads/main"], check=True)
            missing = enqueue(self.database, "rewritten")
            self.assertEqual(run_next(self.database)["state"], "failed")
            self.assertEqual(job_status(self.database, "rewritten", missing["id"])["coverage"]["missing_refs"],
                             ["refs/heads/main"])
            self.assertEqual(retrieve(self.database, "rewritten", "should_retry", "main").revisions[0].commit, new_oid)

    def test_removed_file_links_parent_and_unrelated_branch_is_excluded(self):
        from intellirepo.ingestion import Policy, enqueue, register, run_next
        from intellirepo.retrieval import retrieve

        with TemporaryDirectory() as directory:
            path = Path(directory) / "branching"
            create_repository(path)

            def git(*args):
                subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                "-c", "commit.gpgsign=false", "-C", str(path), *args], check=True)

            git("switch", "--quiet", "-c", "unrelated", "v1.0")
            (path / "unrelated.py").write_text("def should_retry():\n    return 'unrelated branch'\n", encoding="utf-8")
            git("add", "unrelated.py")
            git("commit", "--quiet", "-m", "Unrelated implementation")
            git("switch", "--quiet", "main")
            parent = Repository(path).resolve("main")
            (path / "transport" / "client.py").unlink()
            git("commit", "--quiet", "-am", "Remove the transport client")

            register(self.database, "branching", str(path), Policy(("refs/heads/main", "refs/heads/unrelated")))
            enqueue(self.database, "branching")
            self.assertEqual(run_next(self.database)["state"], "published")
            question = "Where is should_retry in transport/client.py?"
            snapshot = retrieve(self.database, "branching", question, "main")
            self.assertFalse(any(e.path == "transport/client.py" for e in snapshot.evidence))
            history = retrieve(self.database, "branching", question, "main", view="history")
            self.assertFalse(any(e.path == "unrelated.py" for e in history.evidence))
            deletion = next(e for e in history.evidence if e.status == "D")
            source = next(e for e in history.evidence if e.origins == ("deleted_parent_source",))
            self.assertEqual((deletion.parent, source.commit), (parent, parent))
            self.assertEqual(deletion.change_id, source.change_id)

    def test_local_provider_protocol_and_unknown_evidence_fallback(self):
        from intellirepo.generation import OllamaGenerator, answer
        from intellirepo.retrieval import retrieve

        question = "Where is should_retry implemented?"
        result = retrieve(self.database, "retry", question, "v1.1")
        draft = {"claims": [{"status": "observed", "text": "The model invented a location.", "evidence": ["E999"]}]}
        responses = [
            {"models": [{"name": "test:latest", "digest": "test-model-revision"}]},
            {"message": {"content": json.dumps(draft)}},
        ]
        with patch("intellirepo.generation.OllamaGenerator._response", side_effect=responses), \
             patch("intellirepo.generation.http.client.HTTPConnection") as connection:
            output = answer(self.database, result, question, OllamaGenerator("test"))
        connection.assert_called_once_with("127.0.0.1", 11434, timeout=60)
        self.assertEqual(output["status"], "search_only")
        self.assertIn("outside the request", output["finding"])
