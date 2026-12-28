"""Local server contract and regression checks without model downloads."""

import importlib.util
import json
import os
import unittest
from unittest.mock import patch


@unittest.skipUnless(all(importlib.util.find_spec(dep) for dep in ("psycopg", "alembic", "httpx", "sqlalchemy")),
                     "Install requirements.txt for local inference tests")
class LlamaTests(unittest.TestCase):
    def test_profile_and_provider_isolation(self):
        from intellirepo.llama import JINA, JinaEmbedder
        from intellirepo.retrieval_config import Models

        with patch.dict(os.environ, INTELLIREPO_RETRIEVAL_MODELS='{"embedding":{"provider":"llama.cpp"}}'):
            embedder = Models.from_environment().embedder
        self.assertIsInstance(embedder, JinaEmbedder)
        self.assertEqual(embedder.profile.dimensions, 896)
        self.assertEqual(embedder.profile.revision, JINA.sha256)
        self.assertTrue(embedder.profile.document("def").startswith("Candidate code snippet:\ndef"))
        self.assertTrue(embedder.profile.query("text").endswith("query:\ntext"))
        with self.assertRaises(ValueError):
            JinaEmbedder("https://example.com")

    def test_reorders_vectors_and_rejects_duplicate_indices(self):
        from intellirepo.llama import JinaEmbedder, IndexingError
        from intellirepo.retrieval_config import vector_literals

        client = JinaEmbedder()
        rows = [{"index": 1, "embedding": [2.0] * 896}, {"index": 0, "embedding": [1.0] * 896}]
        with patch("intellirepo.llama._send", return_value={"data": rows}):
            self.assertTrue(vector_literals(client, ["one", "two"])[0].startswith("[1,"))
            rows[1]["index"] = 1
            with self.assertRaises(IndexingError):
                client.embed(["one", "two"])

    def test_wrong_alias_blocks_payload_and_generation(self):
        from intellirepo.llama import GenerationError, JinaEmbedder, IndexingError, QwenGenerator

        with patch("intellirepo.llama.httpx.Client") as constructor:
            client = constructor.return_value.__enter__.return_value
            client.get.return_value.raise_for_status.return_value.json.return_value = {"data": [{"id": "wrong"}]}
            with self.assertRaises(IndexingError):
                JinaEmbedder().embed(["private"])
            with self.assertRaises(GenerationError):
                QwenGenerator().generate("system", {"evidence": [{"id": "E1"}]})
            client.post.assert_not_called()

    def test_generator_constrains_ids_and_handles_truncation(self):
        from intellirepo.llama import GenerationError, QWEN, QwenGenerator

        draft = {"claims": [{"status": "observed", "text": "Example", "evidence": ["E3"]}]}
        choice = {"message": {"content": json.dumps(draft)}, "finish_reason": "stop"}
        inputs = {"evidence": [{"id": "E3"}]}
        with patch("intellirepo.llama._send", return_value={"choices": [choice], "usage": {}}) as request:
            identity, result = QwenGenerator(123).generate("system", inputs)
            self.assertIn(QWEN.sha256, identity)
            self.assertEqual(result, draft)
            body = request.call_args.args[-1]
            self.assertEqual(body["max_tokens"], 123)
            claim = body["response_format"]["json_schema"]["schema"]["properties"]["claims"]["items"]
            self.assertEqual(claim["properties"]["evidence"]["items"]["enum"], ["E3"])
            choice["finish_reason"] = "length"
            with self.assertRaises(GenerationError):
                QwenGenerator().generate("system", inputs)

    def test_qwen35_is_opt_in_and_disables_thinking(self):
        from intellirepo.llama import GENERATORS, QWEN, QWEN35, QwenGenerator

        self.assertEqual(GENERATORS["llama.cpp"], QWEN)
        choice = {"message": {"content": '{"claims":[]}'}, "finish_reason": "stop"}
        with patch("intellirepo.llama._send", return_value={"choices": [choice], "usage": {}}) as request:
            generator = QwenGenerator(384, weights=GENERATORS["llama.cpp:qwen3.5"])
            identity, _ = generator.generate("system", {"evidence": [{"id": "E2"}]})
            self.assertIn(QWEN35.sha256, identity)
            self.assertEqual(request.call_args.args[0], QWEN35)
            body = request.call_args.args[-1]
            self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
            self.assertEqual(body["max_tokens"], 384)

    def test_larger_jina_uses_an_independent_index(self):
        from intellirepo.llama import JINA15, JinaEmbedder, IndexingError
        from intellirepo.retrieval_config import Models, vector_literals

        config = {"embedding": {"provider": "llama.cpp", "model": "jina-1.5b"}}
        with patch.dict(os.environ, INTELLIREPO_RETRIEVAL_MODELS=json.dumps(config)):
            client = Models.from_environment().embedder
        self.assertEqual(client.profile.dimensions, 1536)
        self.assertEqual(client.profile.revision, JINA15.sha256)
        self.assertNotEqual(client.profile.key, JinaEmbedder().profile.key)
        rows = [{"index": 0, "embedding": [1.0] * 896}]
        with patch("intellirepo.llama._send", return_value={"data": rows}) as request:
            with self.assertRaises(IndexingError):
                vector_literals(client, ["example"])
            self.assertEqual(request.call_args.args[0], JINA15)
        config["embedding"]["model"] = "unverified"
        with patch.dict(os.environ, INTELLIREPO_RETRIEVAL_MODELS=json.dumps(config)):
            with self.assertRaises(IndexingError):
                Models.from_environment()
