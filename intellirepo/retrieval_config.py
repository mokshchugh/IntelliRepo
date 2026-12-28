"""Fixed experiment configurations and interchangeable local model interfaces."""

from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from .ingestion import IndexingError


INDEX_VERSION = "retrieval-corpora-v1"
RANKING_VERSION = "phase3-ranking-v1"
INPUT_VERSION = "prefix-and-first-4000-characters-v1"
MODEL_TEXT_LIMIT = 4000
CANDIDATE_LIMIT = 8
RRF_CONSTANT = 60


@dataclass(frozen=True)
class Strategy:
    corpus: str
    channels: tuple[str, ...]
    rerank: bool = False
    indexed_changes: bool = False


STRATEGIES = {
    "R0": Strategy("fixed", ("lexical",)),
    "R1": Strategy("fixed", ("dense",)),
    "R2": Strategy("structured", ("dense",)),
    "R3": Strategy("structured", ("lexical", "dense")),
    "R4": Strategy("structured", ("lexical", "dense"), rerank=True),
    "R5": Strategy("structured", ("lexical", "dense"), rerank=True, indexed_changes=True),
}


@dataclass(frozen=True)
class EmbeddingProfile:
    provider: str
    model: str
    revision: str
    dimensions: int
    document_prefix: str = ""
    query_prefix: str = ""

    def __post_init__(self):
        if not self.provider or not self.model or not self.revision or not 1 <= self.dimensions <= 4096:
            raise ValueError("The embedding profile requires a model, an immutable revision, and 1–4096 dimensions")
        if any(len(prefix) > 256 for prefix in (self.document_prefix, self.query_prefix)):
            raise ValueError("Embedding prefixes may contain at most 256 characters")

    def document(self, text: str) -> str:
        return self.document_prefix + text[:MODEL_TEXT_LIMIT]

    def query(self, text: str) -> str:
        return self.query_prefix + text[:MODEL_TEXT_LIMIT]

    def metadata(self) -> dict:
        return {**asdict(self), "input_version": INPUT_VERSION}

    @property
    def key(self) -> str:
        return hashlib.sha256(json.dumps(self.metadata(), sort_keys=True).encode()).hexdigest()


class Embedder(Protocol):
    profile: EmbeddingProfile

    def embed(self, inputs: list[str]) -> list[list[float]]: ...


class Reranker(Protocol):
    def metadata(self) -> dict: ...

    def score(self, query: str, inputs: list[str]) -> list[float]: ...


@dataclass(frozen=True)
class Models:
    embedder: Embedder | None = None
    reranker: Reranker | None = None

    @classmethod
    def from_environment(cls):
        try:
            config = json.loads(os.environ.get("INTELLIREPO_RETRIEVAL_MODELS", "{}"))
            embedding = config.get("embedding")
            reranking = config.get("reranker")
            embedder = None
            if embedding and embedding.get("provider") == "llama.cpp":
                from .llama import JINA, JinaEmbedder

                if set(embedding) - {"provider", "url", "model"}:
                    raise ValueError("The Jina profile is pinned")
                embedder = JinaEmbedder(embedding.get("url", JINA.url), model=embedding.get("model", "jina-0.5b"))
            elif embedding:
                if embedding.get("provider", "ollama") != "ollama":
                    raise ValueError("Unsupported embedding provider")
                embedder = OllamaEmbedder(
                    EmbeddingProfile("ollama", embedding["model"], embedding["revision"], embedding["dimensions"],
                                     embedding.get("document_prefix", ""), embedding.get("query_prefix", "")),
                    embedding.get("url", "http://127.0.0.1:11434"),
                )
            reranker = None
            if reranking and reranking.get("provider") == "tinybert":
                from pathlib import Path
                from examples.benchmark_models import TinyBERT

                try:
                    reranker = TinyBERT(Path(reranking["directory"]))
                except (ImportError, OSError, RuntimeError, ValueError):
                    raise IndexingError("Install the optional CPU dependencies and verify the TinyBERT files") from None
            elif reranking and reranking.get("provider") == "llama.cpp":
                from .llama import QwenReranker, RERANKER

                if set(reranking) - {"provider", "url"}:
                    raise ValueError("The Qwen reranker is pinned")
                reranker = QwenReranker(reranking.get("url", RERANKER.url))
            elif reranking:
                if reranking.get("provider", "tei") != "tei":
                    raise ValueError("Unsupported reranking provider")
                reranker = TEIReranker(reranking["model"], reranking["revision"],
                                       reranking.get("url", "http://127.0.0.1:8080"))
        except (AttributeError, KeyError, TypeError, ValueError):
            raise IndexingError("Invalid INTELLIREPO_RETRIEVAL_MODELS configuration") from None
        return cls(embedder, reranker)


def _local_url(url: str) -> str:
    address = urlsplit(url)
    if (address.scheme != "http" or address.hostname not in {"127.0.0.1", "::1"}
        or address.username or address.password or address.path not in {"", "/"} or address.query or address.fragment):
        raise ValueError("Retrieval models require an HTTP loopback endpoint")
    return url.rstrip("/")


def _request(url, method, path, payload=None):
    try:
        with httpx.Client(base_url=_local_url(url), timeout=30, follow_redirects=False, trust_env=False) as client:
            response = client.request(method, path, json=payload)
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError):
        raise IndexingError("The local retrieval model is unavailable or returned invalid data") from None


@dataclass(frozen=True)
class OllamaEmbedder:
    profile: EmbeddingProfile
    url: str

    def __post_init__(self):
        _local_url(self.url)
        if self.profile.model.lower().endswith((":cloud", "-cloud")):
            raise ValueError("Use an installed local embedding model")

    def embed(self, inputs: list[str]) -> list[list[float]]:
        try:
            models = _request(self.url, "GET", "/api/tags")["models"]
            selected = next((item for item in models if self.profile.model in
                             (item["name"], item["name"].removesuffix(":latest"))), None)
            if (selected is None or selected["digest"].removeprefix("sha256:") != self.profile.revision.removeprefix("sha256:")
                or selected.get("remote_host") or selected.get("remote_model")):
                raise IndexingError("The installed embedding model does not match the configured local revision")
            result = _request(self.url, "POST", "/api/embed", {
                "model": selected["name"], "input": inputs, "truncate": False,
            })
            return result["embeddings"]
        except (KeyError, TypeError, AttributeError):
            raise IndexingError("The local embedding model returned invalid data") from None


@dataclass(frozen=True)
class TEIReranker:
    model: str
    revision: str
    url: str

    def __post_init__(self):
        _local_url(self.url)
        if not self.model or not self.revision:
            raise ValueError("The reranker requires a model and an immutable revision")

    def metadata(self) -> dict:
        return {"provider": "tei", "model": self.model, "revision": self.revision, "input_version": INPUT_VERSION}

    def score(self, query: str, inputs: list[str]) -> list[float]:
        try:
            result = _request(self.url, "POST", "/rerank", {
                "query": query[:MODEL_TEXT_LIMIT], "texts": [text[:MODEL_TEXT_LIMIT] for text in inputs],
                "raw_scores": True, "truncate": False,
            })
            positions = {item["index"]: item["score"] for item in result}
            if sorted(positions) != list(range(len(inputs))) or len(result) != len(inputs):
                raise ValueError("reranking response does not match the input")
            return [positions[index] for index in range(len(inputs))]
        except (AttributeError, KeyError, TypeError, ValueError):
            raise IndexingError("The local reranker returned invalid data") from None


def vector_literals(embedder: Embedder, inputs: list[str]) -> list[str]:
    vectors = embedder.embed(inputs)
    if not isinstance(vectors, (list, tuple)) or len(vectors) != len(inputs):
        raise IndexingError("The embedding model returned the wrong number of vectors")
    output = []
    for vector in vectors:
        if not isinstance(vector, (list, tuple)) or len(vector) != embedder.profile.dimensions:
            raise IndexingError("The embedding model returned the wrong vector dimensions")
        if any(not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 1e15 for value in vector):
            raise IndexingError("The embedding model returned a non-finite or out-of-range coordinate")
        if not any(abs(value) > 1e-15 for value in vector):
            raise IndexingError("Cosine search requires a nonzero embedding")
        output.append("[" + ",".join(format(value, ".9g") for value in vector) + "]")
    return output
