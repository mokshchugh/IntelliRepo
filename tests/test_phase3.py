"""Phase 3 scope, reproducibility, and embedding lifecycle regressions."""

from dataclasses import replace
import importlib.util
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from examples.retry_history import create_repository


HAS_RUNTIME = all(importlib.util.find_spec(package) for package in ("psycopg", "sqlalchemy", "alembic", "httpx"))


@unittest.skipUnless(HAS_RUNTIME, "Install requirements.txt to test retrieval providers")
class RetrievalProviderTests(unittest.TestCase):
    def test_structure_boundaries_and_unchanged_text(self):
        from intellirepo.parsing import structure
        from intellirepo.retrieval_index import structured_passages

        text = "# First\nDon't merge me.\n## Inner\nAnother section.\n# Last\nEnd."
        kind, metadata, _ = structure("guide.md", text)
        self.assertEqual(list(structured_passages(text, metadata, kind)), [
            (1, 2, "# First\nDon't merge me."), (3, 4, "## Inner\nAnother section."), (5, 6, "# Last\nEnd."),
        ])
        python = "class Demo:\n    def first(self):\n        return 1\n\n    def second(self):\n        return 2\n"
        kind, metadata, _ = structure("reader.py", python)
        chunks = {(start, end): source for start, end, source in structured_passages(python, metadata, kind)}
        self.assertIn((1, 6), chunks)
        self.assertEqual(chunks[(2, 3)], "    def first(self):\n        return 1")

    def test_local_model_transports_record_profiles_and_match_order(self):
        from intellirepo.ingestion import IndexingError
        from intellirepo.retrieval_config import EmbeddingProfile, OllamaEmbedder, TEIReranker, vector_literals

        profile = EmbeddingProfile("ollama", "embed", "same", 2, "doc ", "query ")
        embedder = OllamaEmbedder(profile, "http://127.0.0.1:11434")
        with patch("intellirepo.retrieval_config._request", side_effect=[
            {"models": [{"name": "embed:latest", "digest": "same"}]}, {"embeddings": [[1, 2]]},
        ]) as request:
            self.assertEqual(vector_literals(embedder, [profile.query("example")]), ["[1,2]"])
        self.assertEqual(request.call_args.args[-1]["input"], ["query example"])
        self.assertFalse(request.call_args.args[-1]["truncate"])
        with patch("intellirepo.retrieval_config._request", return_value={
            "models": [{"name": "embed:latest", "digest": "new"}],
        }), self.assertRaisesRegex(IndexingError, "configured local revision"):
            embedder.embed(["sensitive passage"])
        with self.assertRaises(ValueError):
            OllamaEmbedder(profile, "https://remote.example.invalid")

        reranker = TEIReranker("rank-model", "version-1", "http://127.0.0.1:8080")
        with patch("intellirepo.retrieval_config._request", return_value=[
            {"index": 1, "score": 0.9}, {"index": 0, "score": 0.1},
        ]):
            self.assertEqual(reranker.score("query", ["first", "second"]), [0.1, 0.9])
        self.assertEqual(reranker.metadata()["revision"], "version-1")


@unittest.skipUnless(HAS_RUNTIME and os.environ.get("INTELLIREPO_TEST_DSN"), "Set INTELLIREPO_TEST_DSN with pgvector")
class RetrievalIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from psycopg import sql

        from examples.retrieval_models import fixture_models
        from intellirepo.database import Database
        from intellirepo.ingestion import Policy, enqueue, register, run_next
        from intellirepo.retrieval_index import build_index

        cls.database = Database(os.environ["INTELLIREPO_TEST_DSN"], f"intellirepo_p3_{uuid4().hex}")
        with cls.database.connect() as connection:
            vector = connection.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'").fetchone()
        if vector is None:
            if os.environ.get("INTELLIREPO_REQUIRE_VECTOR_TESTS") == "1":
                raise AssertionError("CI requires the pgvector extension")
            raise unittest.SkipTest("pgvector extension is not installed")

        def drop_schema():
            with cls.database.connect() as connection:
                connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(cls.database.schema)))

        cls.addClassCleanup(drop_schema)
        cls.database.migrate()
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.path = Path(directory.name) / "retry"
        create_repository(cls.path)
        cls._git("switch", "--quiet", "-c", "unrelated", "v1.0")
        (cls.path / "unrelated.py").write_text("def should_retry():\n    return 'unrelated branch'\n", encoding="utf-8")
        cls._git("add", "unrelated.py")
        cls._git("commit", "--quiet", "-m", "Another implementation")
        cls._git("switch", "--quiet", "main")

        cls.refs = ("refs/tags/v1.0", "refs/tags/v1.1", "refs/heads/main", "refs/heads/unrelated")
        register(cls.database, "retry", str(cls.path), Policy(cls.refs))
        cls.snapshot = enqueue(cls.database, "retry")["id"]
        outcome = run_next(cls.database)
        if outcome["state"] != "published":
            raise AssertionError(outcome)
        cls.models = fixture_models()
        cls.built = build_index(cls.database, "retry", cls.models.embedder)

    @classmethod
    def _git(cls, *args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "-C", str(cls.path), *args], check=True)

    def test_all_development_cases_use_the_same_scope_and_record_rankings(self):
        from examples.retrieval_runs import development_runs

        runs = list(development_runs(self.database, "retry", self.models, snapshot=self.snapshot))
        self.assertEqual(len(runs), 30)
        self.assertTrue(all(run["scope_check"] == "passed" for run in runs))
        self.assertFalse(any(item["path"] == "unrelated.py" for run in runs
                             for side in run["trace"]["sides"] for item in side["candidates"]))
        self.assertTrue(any(item["change_id"] for run in runs if run["strategy"] == "R5"
                            for side in run["trace"]["sides"] for item in side["candidates"]))
        for case in {run["case_id"] for run in runs}:
            by_strategy = {run["strategy"]: run for run in runs if run["case_id"] == case}
            self.assertEqual(by_strategy["R0"]["trace"]["configuration"]["corpus"], "fixed")
            self.assertEqual(by_strategy["R1"]["trace"]["configuration"]["corpus"], "fixed")
            self.assertEqual(by_strategy["R2"]["trace"]["configuration"]["corpus"], "structured")
            self.assertEqual(by_strategy["R4"]["trace"]["reranker"]["model"], "token-overlap")
            for r3, r4 in zip(by_strategy["R3"]["trace"]["sides"], by_strategy["R4"]["trace"]["sides"]):
                def locate(side):
                    return {(item["commit"], item["path_key"], tuple(item["lines"] or ()))
                            for item in side["candidates"] if item["rank"] is not None}

                self.assertEqual(locate(r3), locate(r4))

    def test_exact_source_and_indexed_change_citations_verify(self):
        from intellirepo.generation import _verify_citation
        from intellirepo.retrieval import retrieve

        query = retrieve(self.database, "retry", "Where is should_retry in transport/client.py?", "v1.1",
                         view="history", strategy="R5", snapshot=self.snapshot, models=self.models)
        ranked = [item for side in query.trace["sides"] for item in side["candidates"]]
        self.assertTrue(any("exact_path" in item["origins"] for item in ranked))
        self.assertTrue(any(item.kind == "diff" for item in query.evidence))
        for ancestry in ("first-parent", "reachable"):
            scoped = retrieve(self.database, "retry", "What changed about POST retries?", "v1.1^",
                              view="history", ancestry=ancestry, strategy="R5",
                              snapshot=self.snapshot, models=self.models)
            with self.database.connect() as connection:
                for evidence in scoped.evidence:
                    self.assertTrue(_verify_citation(connection, scoped, evidence), evidence)
                    self.assertNotEqual(evidence.path, "docs/retries.md")
                    if evidence.parent:
                        self.assertIn(evidence.parent, scoped.revisions[0].history)

    def test_embeddings_reuse_only_identical_inputs_and_profiles(self):
        from examples.retrieval_models import FixtureEmbedder
        from intellirepo.ingestion import Policy, enqueue, register, run_next
        from intellirepo.retrieval import retrieve
        from intellirepo.retrieval_index import build_index

        register(self.database, "refresh", str(self.path), Policy(self.refs))
        before = enqueue(self.database, "refresh")["id"]
        self.assertEqual(run_next(self.database)["state"], "published")
        model = FixtureEmbedder()
        old = build_index(self.database, "refresh", model, snapshot=before)
        self.assertEqual(old["statistics"]["reused_embeddings"], 0)
        self.assertEqual(len(model.inputs), old["statistics"]["computed_embeddings"])

        self._git("switch", "--quiet", "-c", "refresh-change", "main")
        try:
            path = self.path / "transport" / "client.py"
            with path.open("a", encoding="utf-8") as file:
                file.write("\nPHASE_THREE_REFRESH = True\n")
            self._git("commit", "--quiet", "-am", "Add one new configuration value")
            self._git("branch", "-f", "main", "HEAD")
            model.inputs.clear()
            after = enqueue(self.database, "refresh")["id"]
            self.assertEqual(run_next(self.database)["state"], "published")
            fresh = build_index(self.database, "refresh", model, snapshot=after)
            self.assertGreater(fresh["statistics"]["reused_embeddings"], 0)
            self.assertGreater(fresh["statistics"]["computed_embeddings"], 0)
            self.assertEqual(len(model.inputs), fresh["statistics"]["computed_embeddings"])
            self.assertTrue(any("PHASE_THREE_REFRESH" in text for text in model.inputs))
            self.assertTrue(build_index(self.database, "refresh", model, snapshot=after)["existing"])
            self.assertEqual(retrieve(self.database, "refresh", "should_retry", "main", snapshot=before).snapshot, before)

            other_profile = FixtureEmbedder()
            other_profile.profile = replace(model.profile, document_prefix="document: ")
            rebuilt = build_index(self.database, "refresh", other_profile, snapshot=after)
            self.assertEqual(rebuilt["statistics"]["reused_embeddings"], 0)
        finally:
            self._git("branch", "-f", "main", "refresh-change^")
            self._git("switch", "--quiet", "main")

    def test_model_failure_rolls_back_and_repository_disconnect_purges_vectors(self):
        from fastapi.testclient import TestClient

        from examples.retrieval_models import FixtureEmbedder
        from intellirepo.api import create_app
        from intellirepo.ingestion import IndexingError, run_next
        from intellirepo.retrieval_index import build_index
        from intellirepo.service_config import CatalogEntry, ServiceSettings

        token = "operator-" + "a" * 32
        settings = ServiceSettings.from_tokens({"operator": token}, {"operator"},
                                               {"delete-me": CatalogEntry(path=str(self.path), refs=self.refs)})
        with TestClient(create_app(self.database, settings, self.models), headers={"Authorization": f"Bearer {token}"}) as client:
            self.assertEqual(client.post("/catalog/delete-me/activate").status_code, 200)
            self.assertEqual(client.post("/repositories/delete-me/jobs").status_code, 202)
            self.assertEqual(run_next(self.database)["state"], "published")
            failing = FixtureEmbedder()
            with patch.object(failing, "embed", side_effect=IndexingError("fixture outage")), self.assertRaises(IndexingError):
                build_index(self.database, "delete-me", failing)
            details = client.get("/repositories/delete-me").json()
            self.assertEqual(details["retrieval_strategies"], ["R0"])
            self.assertEqual(client.post("/repositories/delete-me/search", json={
                "revision": "v1.1", "question": "where is should_retry?",
            }).status_code, 200)
            self.assertEqual(client.post("/repositories/delete-me/search", json={
                "revision": "v1.1", "question": "where is should_retry?", "strategy": "R3",
            }).status_code, 422)

            built = build_index(self.database, "delete-me", self.models.embedder)
            self.assertEqual(built["statistics"]["reused_embeddings"], 0)
            result = client.post("/repositories/delete-me/search", json={
                "revision": "v1.1", "question": "where is should_retry?", "strategy": "R3",
            })
            self.assertEqual(result.status_code, 200, result.text)
            packet = result.json()
            self.assertEqual(packet["strategy"], "R3")
            evidence = {"revision": "v1.1", "question": "where is should_retry?", "strategy": "R3",
                        "snapshot": packet["snapshot"], "evidence_id": packet["evidence"][0]["id"]}
            self.assertEqual(client.post("/repositories/delete-me/evidence", json=evidence).status_code, 422)
            opened = client.post("/repositories/delete-me/evidence", json={**evidence, "run_key": packet["trace"]["run_key"]})
            self.assertEqual(opened.status_code, 200, opened.text)
            self.assertEqual(opened.json()["evidence"], packet["evidence"][0])
            changed = client.post("/repositories/delete-me/evidence", json={**evidence, "run_key": "0" * 64})
            self.assertEqual(changed.status_code, 409)
            self.assertEqual(client.delete("/repositories/delete-me").status_code, 204)
            self.assertEqual(client.get("/repositories/delete-me").status_code, 404)
        with self.database.connect() as connection:
            self.assertIsNone(connection.execute("SELECT id FROM retrieval_indexes WHERE id = %s", (built["id"],)).fetchone())
            self.assertIsNone(connection.execute("""
                SELECT 1 FROM retrieval_vectors v LEFT JOIN retrieval_embeddings e ON e.id = v.embedding_id
                WHERE e.id IS NULL
            """).fetchone())
