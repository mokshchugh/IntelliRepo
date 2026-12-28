"""Download or load the two pinned CPU models used for the published comparison."""

import argparse
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

from intellirepo.retrieval_config import EmbeddingProfile, MODEL_TEXT_LIMIT, Models


# Verify every file before passing it to a model runtime. Only the explicit
# download command uses the network. Inference uses ordinary local files.
PINS = {
    "embedding": (
        "sentence-transformers/all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        {"tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
         "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"},
    ),
    "reranker": (
        "cross-encoder/ms-marco-TinyBERT-L2-v2", "81d1926f67cb8eee2c2be17ca9f793c7c3bd20cc",
        {"tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
         "onnx/model.onnx": "0eac39ee56a3edf98d0beee17fa1bb368a5a1d8c8671b5afd6dd71677f8d8496"},
    ),
}


def checksum(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def download(root: Path, *, reranker_only=False):
    import httpx

    for kind, (model, revision, files) in PINS.items():
        if reranker_only and kind != "reranker":
            continue
        folder = root / kind
        folder.mkdir(parents=True, exist_ok=True)
        for name, expected in files.items():
            target = folder / Path(name).name
            if target.exists():
                if checksum(target) != expected:
                    raise ValueError(f"Unexpected existing model file {target}")
                continue
            url = f"https://huggingface.co/{model}/resolve/{revision}/{name}"
            with NamedTemporaryFile(dir=folder, delete=False) as output:
                temporary = Path(output.name)
                try:
                    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
                        response.raise_for_status()
                        for part in response.iter_bytes():
                            output.write(part)
                            if output.tell() > 100_000_000:
                                raise ValueError("Model file exceeded its size limit")
                    output.flush()
                    if checksum(temporary) != expected:
                        raise ValueError(f"Checksum mismatch for {model}/{name}")
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)


class Encoder:
    def __init__(self, root: Path, kind: str):
        import onnxruntime
        from tokenizers import Tokenizer

        self.model, self.revision, files = PINS[kind]
        folder = root / kind
        for name, expected in files.items():
            if checksum(folder / Path(name).name) != expected:
                raise ValueError(f"Checksum mismatch for {self.model}/{name}")
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_padding()
        self.tokenizer.enable_truncation(max_length=256)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.tokens = 0

    def encode(self, texts):
        import numpy as np

        batch = self.tokenizer.encode_batch(texts)
        inputs = {key: np.asarray([getattr(entry, attribute) for entry in batch], dtype=np.int64)
                  for key, attribute in (("input_ids", "ids"), ("attention_mask", "attention_mask"),
                                         ("token_type_ids", "type_ids"))}
        mask = inputs["attention_mask"]
        self.tokens += int(mask.sum())
        return self.session.run(None, inputs)[0], mask


class MiniLM(Encoder):
    def __init__(self, root):
        super().__init__(root, "embedding")
        self.profile = EmbeddingProfile("onnx-mean-256-v1", self.model, self.revision, 384)

    def embed(self, inputs):
        hidden, mask = self.encode(inputs)
        weights = mask[:, :, None].astype(hidden.dtype)
        # Exact cosine distance in pgvector accounts for the vector norm.
        return ((hidden * weights).sum(axis=1) / weights.sum(axis=1)).tolist()


class TinyBERT(Encoder):
    def __init__(self, root):
        super().__init__(root, "reranker")

    def metadata(self):
        return {"provider": "onnx", "model": self.model, "revision": self.revision,
                "input_version": "paired-longest-first-256-v1"}

    def score(self, query, inputs):
        pairs = [(query[:MODEL_TEXT_LIMIT], text[:MODEL_TEXT_LIMIT]) for text in inputs]
        logits, _ = self.encode(pairs)
        return logits[:, 0].tolist()


def cpu_models(root: Path) -> Models:
    return Models(MiniLM(root), TinyBERT(root))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--reranker-only", action="store_true", help="Skip MiniLM when Jina supplies embeddings")
    args = parser.parse_args()
    download(args.directory, reranker_only=args.reranker_only)
