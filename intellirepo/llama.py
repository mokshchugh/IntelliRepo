"""Pinned llama-server clients for local code retrieval and grounded generation."""

from dataclasses import dataclass
import json
import math

import httpx

from .generation import GenerationError, STATUSES
from .ingestion import IndexingError
from .retrieval_config import EmbeddingProfile, MODEL_TEXT_LIMIT, _local_url


@dataclass(frozen=True)
class Weights:
    repository: str
    revision: str
    filename: str
    sha256: str
    port: int

    @property
    def alias(self):
        return f"{self.filename.removesuffix('.gguf')}-{self.sha256[:16]}"

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"


QWEN = Weights(
    "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF", "13fb94bfda8c8cf22497dc57b78f391a9acb426a",
    "qwen2.5-coder-7b-instruct-q4_k_m.gguf",
    "509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c", 18080,
)
QWEN35 = Weights(
    "unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5",
    "Qwen3.5-9B-Q4_K_M.gguf",
    "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8", 18080,
)
GENERATORS = {"llama.cpp": QWEN, "llama.cpp:qwen3.5": QWEN35}
JINA = Weights(
    "jinaai/jina-code-embeddings-0.5b-GGUF", "941797c2653f7f0425a06a860d5035f77a685731",
    "jina-code-embeddings-0.5b-Q8_0.gguf",
    "2f8aa3f34f1fae493ff9f6f7894ca7ba390b0d9a58fa0b4e65709a041beb0dc5", 18081,
)

JINA15 = Weights(
    "jinaai/jina-code-embeddings-1.5b-GGUF", "2330b9417fd033091c2765c9b46ec97448cb91e6",
    "jina-code-embeddings-1.5b-Q8_0.gguf",
    "3a09a8817b852b5a4faaa6ebb1a5590322746d2b570b578d0b7e3b6e849062aa", 18081,
)
EMBEDDERS = {"jina-0.5b": JINA, "jina-1.5b": JINA15}

RERANKER = Weights(
    "ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF", "a02f48bb4f057028298c21fa033da2b30d7742d5",
    "qwen3-reranker-0.6b-q8_0.gguf",
    "22c9979ce4fbcdc5acdc310c6641c32797eff1aa980b8f7a2db8a8ea23429a48", 18082,
)


def _send(weights, url, path, payload):
    # The launcher verifies the file hash. Check its alias before sending any evidence.
    with httpx.Client(base_url=_local_url(url), trust_env=False, follow_redirects=False,
                      timeout=httpx.Timeout(120, connect=3)) as client:
        models = client.get("/v1/models").raise_for_status().json()["data"]
        if [item["id"] for item in models] != [weights.alias]:
            raise ValueError("Unexpected llama-server model")
        return client.post(path, json={"model": weights.alias, **payload}).raise_for_status().json()


class JinaEmbedder:
    def __init__(self, url=JINA.url, *, model="jina-0.5b"):
        self.weights = EMBEDDERS[model]
        self.profile = EmbeddingProfile(
            "llama.cpp-last-nl2code-v1", self.weights.filename, self.weights.sha256,
            1536 if self.weights == JINA15 else 896,
            "Candidate code snippet:\n", "Find the most relevant code snippet given the following query:\n",
        )
        self.url = _local_url(url)
        self.tokens = 0

    def embed(self, inputs):
        try:
            response = _send(self.weights, self.url, "/v1/embeddings", {"input": inputs, "encoding_format": "float"})
            rows = sorted(response["data"], key=lambda item: item["index"])
            if [row["index"] for row in rows] != list(range(len(inputs))):
                raise ValueError("Missing or duplicate embedding")
            self.tokens += response.get("usage", {}).get("prompt_tokens", 0)
            return [row["embedding"] for row in rows]
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
            raise IndexingError("Jina llama-server unavailable or returned invalid embeddings") from None


class QwenReranker:
    def __init__(self, url=RERANKER.url):
        self.url = _local_url(url)

    def metadata(self):
        return {"provider": "llama.cpp", "model": RERANKER.filename, "revision": RERANKER.sha256,
                "input_version": f"rerank-first-{MODEL_TEXT_LIMIT}-characters-v1"}

    def score(self, query, inputs):
        if not inputs:
            return []
        try:
            response = _send(RERANKER, self.url, "/v1/rerank", {
                "query": query[:MODEL_TEXT_LIMIT],
                "documents": [text[:MODEL_TEXT_LIMIT] for text in inputs],
                "top_n": len(inputs),
            })
            rows = sorted(response["results"], key=lambda item: item["index"])
            if len(rows) != len(inputs) or any(type(row["index"]) is not int or row["index"] != i
                                               for i, row in enumerate(rows)):
                raise ValueError("Missing or duplicate reranking result")
            scores = [row["relevance_score"] for row in rows]
            if any(type(score) not in (int, float) or not math.isfinite(score) for score in scores):
                raise ValueError("Invalid relevance score")
            return scores
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
            raise IndexingError("Qwen llama-server unavailable or returned invalid rankings") from None


def claim_schema(ids):
    claim = {"type": "object", "properties": {
        "status": {"enum": list(STATUSES)}, "text": {"type": "string"},
        "evidence": {"type": "array", "items": {"enum": ids}},
    }, "required": ["status", "text", "evidence"]}
    return {"type": "object", "properties": {"claims": {
        "type": "array", "minItems": 1, "maxItems": 6, "items": claim,
    }}, "required": ["claims"]}


class QwenGenerator:
    def __init__(self, output_tokens=800, url=QWEN.url, *, weights=QWEN):
        self.weights = weights
        self.output_tokens = output_tokens
        self.url = _local_url(url)
        self.usage = {}

    def generate(self, system_prompt, payload):
        schema = claim_schema([item["id"] for item in payload["evidence"]])
        try:
            response = _send(self.weights, self.url, "/v1/chat/completions", {
                **({"chat_template_kwargs": {"enable_thinking": False}} if self.weights == QWEN35 else {}),
                "messages": [{"role": "system", "content": system_prompt},
                             {"role": "user", "content": json.dumps(payload)}],
                "temperature": 0, "seed": 42, "max_tokens": self.output_tokens, "stream": False,
                "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
            })
            self.usage = response["usage"]
            choice = response["choices"][0]
            if choice["finish_reason"] != "stop":
                raise GenerationError("Qwen did not finish within its generation budget")
            return f"llama.cpp/{self.weights.filename}@{self.weights.sha256}", json.loads(choice["message"]["content"])
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError):
            raise GenerationError("Qwen llama-server unavailable or returned an invalid answer") from None
