"""Deterministic stand-ins for testing vector and reranking plumbing."""

import hashlib
import re

from intellirepo.retrieval_config import EmbeddingProfile, Models


TOKEN = re.compile(r"[a-z0-9]+")
DIMENSIONS = 48


class FixtureEmbedder:
    profile = EmbeddingProfile("fixture", "feature-hashing", "1", DIMENSIONS)

    def __init__(self):
        self.inputs = []

    def embed(self, inputs):
        self.inputs.extend(inputs)
        vectors = []
        for text in inputs:
            values = [0.0] * DIMENSIONS
            values[0] = 0.05
            for word in TOKEN.findall(text.lower()):
                slot = int.from_bytes(hashlib.blake2s(word.encode(), digest_size=2).digest(), "big")
                values[slot % (DIMENSIONS - 1) + 1] += 1
            vectors.append(values)
        return vectors


class FixtureReranker:
    def metadata(self):
        return {"provider": "fixture", "model": "token-overlap", "revision": "1"}

    def score(self, query, inputs):
        question_terms = set(TOKEN.findall(query.lower()))
        return [len(question_terms.intersection(TOKEN.findall(text.lower()))) for text in inputs]


def fixture_models():
    return Models(FixtureEmbedder(), FixtureReranker())
