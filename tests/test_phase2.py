"""End-to-end checks for the application, using a temporary PostgreSQL schema."""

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


ROOT = Path(__file__).resolve().parents[1]
HAS_DATABASE = bool(os.environ.get("INTELLIREPO_TEST_DSN")) and all(
    importlib.util.find_spec(dependency) for dependency in ("psycopg", "fastapi", "sqlalchemy", "alembic", "streamlit")
)
OWNER = "operator-" + "a" * 32
READER = "reader-" + "b" * 32
OTHER = "other-" + "c" * 32
QUERY = {"revision": "v1.1", "question": "Where is should_retry implemented?"}


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "Install Streamlit")
class WorkspaceSignInTests(unittest.TestCase):
    def test_guided_comparison_keeps_results_scoped_to_the_search(self):
        import httpx
        from streamlit.testing.v1 import AppTest

        refs = {"refs/tags/v1.0": "abc", "refs/tags/v1.1": "def"}
        detail = {"refs": refs, "published_snapshot": 7}
        result = {"limits": [], "revisions": [], "evidence": [], "finding": "First result"}
        with patch("httpx.request") as backend:
            backend.side_effect = lambda method, url, **kwargs: httpx.Response(
                200, json=[{"name": "retry"}] if url.endswith("/repositories") else
                result if method == "POST" else detail)
            ui = AppTest.from_file(str(ROOT / "intellirepo" / "workspace.py"), default_timeout=15).run()
            ui.text_input[0].set_value(OWNER)
            ui.button[0].click().run()
            self.assertEqual(ui.sidebar.radio[0].value, "Overview")
            ui.button(key="start_comparison").click().run()
            self.assertEqual(ui.sidebar.radio[0].value, "Investigate")
            self.assertIn("POST", ui.text_input[0].value)
            next(button for button in ui.button if button.label == "Find evidence").click().run()
            body = backend.call_args.kwargs["json"]
            self.assertEqual((body["view"], body["revision"], body["other"]), ("comparison", *refs))
            self.assertTrue(any(text.value == "First result" for text in ui.text))
            next(widget for widget in ui.selectbox if widget.label == "Before revision").set_value("refs/tags/v1.1").run()
            self.assertFalse(ui.exception)
            self.assertFalse(any(text.value == "First result" for text in ui.text))

    def test_sign_in_sign_out_and_revocation(self):
        import httpx
        from streamlit.testing.v1 import AppTest

        with patch("httpx.request") as backend:
            ui = AppTest.from_file(str(ROOT / "intellirepo" / "workspace.py"), default_timeout=15).run()
            backend.assert_not_called()
            self.assertFalse(ui.radio)
            self.assertFalse(ui.sidebar.text_input)
            backend.return_value = httpx.Response(401)
            ui.text_input[0].set_value("wrong")
            ui.button[0].click().run()
            self.assertTrue(ui.error)
            self.assertFalse(ui.selectbox)

            backend.side_effect = [httpx.Response(200, json=[{"name": "retry"}])] * 2 + [
                httpx.Response(200, json={"refs": []})]
            ui.text_input[0].set_value(OWNER)
            ui.button[0].click().run()
            self.assertFalse(ui.exception)
            self.assertFalse(ui.text_input)
            self.assertEqual(ui.radio[0].label, "Workspace")
            ui.session_state["query_result"] = "private"
            ui.sidebar.button[0].click().run()
            self.assertNotIn("access_token", ui.session_state)
            self.assertNotIn("query_result", ui.session_state)
            self.assertEqual(ui.text_input[0].value, "")

            backend.side_effect = None
            backend.return_value = httpx.Response(200, json=[])
            ui.text_input[0].set_value(READER)
            ui.button[0].click().run()
            self.assertTrue(ui.info)
            self.assertFalse(ui.text_input)
            backend.return_value = httpx.Response(401)
            ui.run()
            self.assertFalse(ui.exception)
            self.assertTrue(ui.warning)
            self.assertNotIn("access_token", ui.session_state)
            self.assertEqual(ui.text_input[0].label, "Workspace access token")


@unittest.skipUnless(HAS_DATABASE, "Install requirements.txt and set INTELLIREPO_TEST_DSN")
class ApplicationTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from psycopg import sql

        from intellirepo.api import create_app
        from intellirepo.database import Database
        from intellirepo.ingestion import run_next
        from intellirepo.service_config import CatalogEntry, InferenceSettings, ServiceSettings

        self.database = Database(os.environ["INTELLIREPO_TEST_DSN"], f"intellirepo_p2_{uuid4().hex}")

        def drop_schema():
            with self.database.connect() as connection:
                connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(self.database.schema)))

        self.addCleanup(drop_schema)
        self.database.migrate()
        self.database.migrate()

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repository = Path(directory.name) / "retry"
        create_repository(self.repository)
        entry = CatalogEntry(path=str(self.repository), refs=("refs/tags/v1.0", "refs/tags/v1.1", "refs/heads/main"),
                             external_inference=True)
        inference = InferenceSettings(local_model="local-fixture", external_url="https://model.example.invalid/chat",
                                      external_model="remote-fixture", external_key="mock-provider-key")
        self.settings = ServiceSettings.from_tokens(
            {"operator": OWNER, "reader": READER, "other": OTHER}, {"operator"}, {"retry": entry}, inference, 500,
        )
        self.client = TestClient(create_app(self.database, self.settings))
        self.addCleanup(self.client.close)
        self.route = "/repositories/retry"
        self.assertEqual(self.call("POST", "/catalog/retry/activate").status_code, 200)
        queued = self.call("POST", self.route + "/jobs")
        self.assertEqual(queued.status_code, 202, queued.text)
        self.snapshot = queued.json()["id"]
        self.assertEqual(run_next(self.database)["state"], "published")

    def call(self, method, route, data=None, token=OWNER):
        return self.client.request(method, route, json=data, headers={"Authorization": f"Bearer {token}"} if token else {})

    def test_auth_scope_grants_and_pinned_evidence(self):
        self.assertEqual(self.call("GET", "/health", token=None).status_code, 200)
        self.assertEqual(self.call("GET", "/repositories", token=None).status_code, 401)
        self.assertEqual(self.call("POST", "/catalog/retry/activate", token=READER).status_code, 403)
        self.assertEqual(self.call("POST", self.route + "/search", QUERY, token=READER).status_code, 404)
        self.assertEqual(self.call("PUT", self.route + "/grants/reader", {}).status_code, 204)
        self.assertEqual(self.call("POST", self.route + "/jobs", token=READER).status_code, 404)

        detail = self.call("GET", self.route, token=READER).json()
        evaluation = self.call("GET", self.route + "/evaluation", token=READER).json()
        self.assertEqual(len(evaluation["runs"]), 300)
        self.assertEqual(evaluation["tables"]["held_out"]["all"][0]["n"], 30)
        self.assertNotIn(str(self.repository), json.dumps(evaluation))
        trial_route = self.route + "/evaluation?profile=jina15-qwen"
        trial = self.call("GET", trial_route, token=READER).json()
        self.assertEqual(trial["config"]["reranker"]["provider"], "llama.cpp")
        self.assertEqual(trial["config"]["embedding"]["dimensions"], 1536)
        self.assertEqual(trial["pilots"], {})
        self.assertNotIn("path", detail)
        self.assertEqual(detail["published_snapshot"], self.snapshot)
        result = self.call("POST", self.route + "/search", QUERY, token=READER).json()
        self.assertTrue(result["evidence"])
        evidence_request = {**QUERY, "snapshot": self.snapshot, "evidence_id": result["evidence"][0]["id"]}
        opened = self.call("POST", self.route + "/evidence", evidence_request, token=READER)
        self.assertEqual(opened.json()["evidence"]["contents"], result["evidence"][0]["contents"])

        saved = self.call("POST", self.route + "/ask", {**QUERY, "save": True}, token=READER)
        self.assertEqual(saved.status_code, 200, saved.text)
        saved_route = f"{self.route}/saved/{saved.json()['saved_id']}"
        self.assertEqual(self.call("GET", saved_route + "/export", token=READER).status_code, 200)
        self.assertEqual(self.call("DELETE", self.route + "/grants/reader").status_code, 204)
        self.assertEqual(self.call("GET", self.route + "/evaluation", token=READER).status_code, 404)
        self.assertEqual(self.call("GET", trial_route, token=READER).status_code, 404)
        for suffix in ("", "/export", "/evidence/E1"):
            self.assertEqual(self.call("GET", saved_route + suffix, token=READER).status_code, 404)
        self.assertEqual(self.call("POST", self.route + "/evidence", evidence_request, token=READER).status_code, 404)
        self.assertEqual(self.call("PUT", self.route + "/grants/reader", {"can_manage": True}).status_code, 204)
        self.assertEqual(self.call("DELETE", self.route + "/grants/operator", token=READER).status_code, 204)
        self.assertEqual(self.call("POST", "/catalog/retry/activate").status_code, 403)
        self.assertEqual(self.call("GET", self.route).status_code, 404)

    def test_refresh_preserves_saved_scope_and_reuses_blobs(self):
        from intellirepo.ingestion import run_next

        main = {**QUERY, "revision": "main"}
        original = self.call("POST", self.route + "/ask", {**main, "save": True}).json()
        old_revision = original["revisions"][0]["commit"]
        original_id = original["saved_id"]
        earlier = self.call("GET", self.route).json()["refs"]["refs/tags/v1.0"]
        subprocess.run(["git", "-C", str(self.repository), "update-ref", "refs/heads/main", earlier], check=True)

        queued = self.call("POST", self.route + "/jobs").json()
        with patch("intellirepo.git.Repository.blob", side_effect=AssertionError("unchanged blob read again")):
            result = run_next(self.database)
        self.assertEqual(result["state"], "published")
        self.assertGreater(result["coverage"]["reused_source_blobs"], 0)
        latest = self.call("POST", self.route + "/search", main).json()
        self.assertEqual(latest["snapshot"], queued["id"])
        self.assertEqual(latest["revisions"][0]["commit"], earlier)
        self.assertNotEqual(earlier, old_revision)

        archive = f"{self.route}/saved/{original_id}"
        saved = self.call("GET", archive).json()["result"]
        self.assertEqual((saved["snapshot"], saved["revisions"][0]["commit"]), (self.snapshot, old_revision))
        self.assertEqual(self.call("GET", archive + "/evidence/E1").status_code, 200)
        self.assertEqual(self.call("GET", archive + "/export").json()["result"]["snapshot"], self.snapshot)

        failed = self.call("POST", self.route + "/jobs").json()["id"]
        self.assertEqual(run_next(self.database, object_limit_kib=1)["state"], "failed")
        self.assertEqual(self.call("GET", f"{self.route}/jobs/{failed}").json()["state"], "failed")
        self.assertEqual(self.call("GET", self.route).json()["published_snapshot"], queued["id"])

    def test_generation_fallback_and_minimized_external_evidence(self):
        from intellirepo.generation import GenerationError

        with patch("intellirepo.api.OllamaGenerator.generate", side_effect=GenerationError("Provider unavailable")):
            result = self.call("POST", self.route + "/ask", {**QUERY, "mode": "local"}).json()
        self.assertEqual(result["status"], "search_only")
        self.assertTrue(result["evidence"])

        scoped = {**QUERY, "question": "POST should_retry at timeout literal-example token=synthetic-test-token",
                  "view": "history", "snapshot": self.snapshot}
        evidence = self.call("POST", self.route + "/search", scoped).json()["evidence"]
        selected = next(item for item in evidence if item["path"] == "transport/client.py")
        rejected = self.call("POST", self.route + "/ask", {**scoped, "mode": "external"})
        self.assertEqual(rejected.status_code, 422)
        sent = {}

        def provider(_prompt, payload):
            sent.update(payload)
            return "test", {"claims": [{"status": "observed", "text": "The restriction is in the client.",
                                        "evidence": [selected["id"]]}]}

        with patch("intellirepo.api.RemoteChat.generate", side_effect=provider) as generate:
            stale = self.call("POST", self.route + "/ask", {**scoped, "mode": "external",
                              "evidence_ids": [selected["id"]], "run_key": "0" * 64})
            self.assertEqual(stale.status_code, 409)
            result = self.call("POST", self.route + "/ask", {**scoped, "mode": "external",
                               "evidence_ids": [selected["id"]], "redact_literals": ["literal-example"]}).json()
            fenced = self.call("POST", self.route + "/ask", {**scoped, "mode": "external",
                               "evidence_ids": [selected["id"]], "excluded_paths": ["transport/*"]}).json()
            self.assertEqual(generate.call_count, 1)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(fenced["status"], "search_only")
        self.assertEqual([item["id"] for item in sent["evidence"]], [selected["id"]])
        self.assertNotIn("path_key", sent["evidence"][0])
        self.assertNotIn("literal-example", json.dumps(sent))
        self.assertNotIn("synthetic-test-token", json.dumps(sent))

    def test_disconnection_removes_all_generations_and_dependents(self):
        from intellirepo.ingestion import run_next

        self.call("POST", self.route + "/ask", {**QUERY, "save": True})
        self.call("POST", self.route + "/jobs")
        self.assertEqual(run_next(self.database)["state"], "published")
        self.call("POST", self.route + "/jobs")
        self.assertEqual(self.call("DELETE", self.route).status_code, 204)
        self.assertEqual(self.call("GET", self.route).status_code, 404)
        self.assertIsNone(run_next(self.database))
        with self.database.connect() as connection:
            tables = connection.execute("""
                SELECT table_name FROM information_schema.tables WHERE table_schema = %s
            """, (self.database.schema,)).fetchall()
            from psycopg import sql
            for table in tables:
                name = table["table_name"]
                if name not in {"alembic_version", "request_quotas"}:
                    self.assertEqual(connection.execute(sql.SQL("SELECT count(*) AS count FROM {}")
                                                       .format(sql.Identifier(name))).fetchone()["count"], 0, name)
        self.assertTrue(self.repository.is_dir())

    def test_quota_applies_to_authenticated_requests(self):
        from fastapi.testclient import TestClient

        from intellirepo.api import create_app

        app = create_app(self.database, replace(self.settings, requests_per_minute=2))
        with TestClient(app) as client:
            responses = [client.get("/repositories", headers={"Authorization": f"Bearer {OTHER}"}) for _ in range(3)]
        self.assertEqual([response.status_code for response in responses], [200, 200, 429])

    def test_demo_bootstrap_preserves_disconnection(self):
        from examples.bootstrap_workspace import main

        config = {
            "INTELLIREPO_API_TOKENS": json.dumps({"operator": OWNER}),
            "INTELLIREPO_OPERATORS": "operator",
            "INTELLIREPO_BOOTSTRAP_PRINCIPAL": "operator",
            "INTELLIREPO_CATALOG": json.dumps({"retry": self.settings.catalog["retry"].model_dump()}),
        }
        with patch.dict(os.environ, config), patch("examples.bootstrap_workspace.Database", return_value=self.database):
            main()
            self.assertEqual(self.call("DELETE", self.route).status_code, 204)
            main()
        self.assertEqual(self.call("GET", self.route).status_code, 404)

    def test_inherited_database_schema_migrates_without_losing_rows(self):
        import psycopg
        from psycopg import sql

        from intellirepo.database import Database

        legacy = Database(self.database.dsn, self.database.schema + "_legacy")
        with psycopg.connect(legacy.dsn) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(legacy.schema)))
            connection.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(sql.Identifier(legacy.schema)))
            connection.execute("CREATE TABLE schema_migrations (name text PRIMARY KEY)")
            for path in sorted((ROOT / "intellirepo" / "migrations").glob("*.sql")):
                connection.execute(path.read_text())
                connection.execute("INSERT INTO schema_migrations VALUES (%s)", (path.name,))
            connection.execute("INSERT INTO repositories (name, path, policy) VALUES ('legacy', '/tmp/legacy', '{}')")

        def drop():
            with legacy.connect() as connection:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(legacy.schema)))

        self.addCleanup(drop)
        legacy.migrate()
        with legacy.connect() as connection:
            self.assertEqual(connection.execute("SELECT name FROM repositories").fetchone()["name"], "legacy")
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchone()["version_num"],
                             "0003_retrieval_indexes")

    def test_workspace_opens_historical_source_and_index_job(self):
        from streamlit.testing.v1 import AppTest

        def backend(method, url, **kwargs):
            return self.client.request(method, url.removeprefix("http://127.0.0.1:8000"),
                                       headers=kwargs["headers"], json=kwargs.get("json"))

        with patch.dict(os.environ, {"INTELLIREPO_API_URL": "http://127.0.0.1:8000"}), patch("httpx.request", side_effect=backend):
            ui = AppTest.from_file(str(ROOT / "intellirepo" / "workspace.py"), default_timeout=15).run()
            ui.text_input[0].set_value(OWNER)
            ui.button[0].click().run()
            ui.sidebar.radio[0].set_value("Investigate").run()
            revision = next(widget for widget in ui.selectbox if widget.label == "Revision")
            revision.set_value("refs/tags/v1.0").run()
            next(widget for widget in ui.text_input if widget.label == "Question").set_value(QUERY["question"])
            next(widget for widget in ui.button if widget.label == "Find evidence").click().run()
            next(widget for widget in ui.button if widget.label == "Open source or diff").click().run()
            self.assertFalse(ui.exception)
            self.assertTrue(any("def should_retry" in code.value for code in ui.code))
            next(widget for widget in ui.radio if widget.label == "Workspace").set_value("Index").run()
            self.assertFalse(ui.exception)
            self.assertTrue(any(widget.label == "Index job" for widget in ui.selectbox))
            next(widget for widget in ui.radio if widget.label == "Workspace").set_value("Evaluation").run()
            self.assertFalse(ui.exception)
            self.assertEqual(len(ui.dataframe[0].value), 6)
            next(widget for widget in ui.selectbox if widget.label == "Category").set_value("history").run()
            self.assertFalse(ui.exception)
            self.assertEqual(set(ui.dataframe[0].value["Cases"]), {5})
