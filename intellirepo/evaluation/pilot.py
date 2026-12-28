"""Ten local generations with pinned weights and a fixed evidence budget."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from examples.benchmark_models import checksum, cpu_models
from examples.retry_history import create_repository
from ..generation import GenerationError, PROMPT_VERSION, SYSTEM_PROMPT, answer
from ..llama import EMBEDDERS, GENERATORS, QwenGenerator, claim_schema
from ..retrieval import retrieve
from .benchmark import DIGEST, load_benchmark
from .metrics import digest, eligible, location, scope_checks
from .runner import elapsed, llama_models, prepare, scratch_database


WEIGHTS = {
    "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e":
        "Qwen/Qwen2.5-1.5B-Instruct-GGUF@91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf",
    "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597":
        "unsloth/Qwen3-4B-Instruct-2507-GGUF@a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
}
OUTPUT_LIMIT = 384
CONTEXT = 12288


class LocalPilot:
    def __init__(self, path, gpu):
        self.sha = checksum(path)
        if self.sha not in WEIGHTS:
            raise ValueError("Wrong pilot model digest")
        import llama_cpp

        if gpu and not llama_cpp.llama_supports_gpu_offload():
            raise ValueError("Install a GPU build of llama-cpp-python for --gpu")
        self.model = WEIGHTS[self.sha]
        self.version = llama_cpp.__version__
        self.client = llama_cpp.Llama(model_path=str(path), n_ctx=CONTEXT, n_threads=6,
                                      n_gpu_layers=-1 if gpu else 0, seed=42, verbose=False)
        self.calls = 0

    def generate(self, system_prompt, payload):
        if self.calls >= 10:
            raise ValueError("Model budget exhausted")
        self.calls += 1
        ids = [item["id"] for item in payload["evidence"]]
        schema = claim_schema(ids)
        response = self.client.create_chat_completion(
            messages=[{"role": "system", "content": system_prompt},
                      {"role": "user", "content": json.dumps(payload)}],
            response_format={"type": "json_object", "schema": schema},
            temperature=0, max_tokens=OUTPUT_LIMIT, seed=42,
        )
        self.usage = response["usage"]
        try:
            draft = json.loads(response["choices"][0]["message"]["content"])
        except (ValueError, TypeError):
            raise GenerationError("The generation failed JSON validation or exceeded the output limit") from None
        return self.model, draft


def sample(data):
    seen = set()
    for case in data.cases:
        scope = data.scopes[case.scope]
        key = scope.repository, case.category
        if key not in seen:
            seen.add(key)
            yield case, scope


def generate(db, snapshot, case, scope, generator, models):
    generator.usage = {}
    start = monotonic()
    packet = retrieve(db, scope.repository, case.question, scope.revision, view=scope.view, other=scope.other,
                      ancestry=scope.ancestry, snapshot=snapshot, strategy="R5" if models else "R0", models=models)
    checks = scope_checks(scope, packet)
    if checks["scope_violations"] or checks["trace_mismatch"]:
        raise ValueError("Release blocked by out-of-scope evidence")
    result = answer(db, packet, case.question, generator)
    duration = elapsed(start)
    if result["status"] == "search_only" and result["finding"].startswith("An answer cit"):
        raise ValueError("Release blocked by an invalid answer citation")
    addresses = {item.id: location(item) for item in packet.evidence}
    claims = result.get("claims", [])
    for claim in claims:
        for ref in claim["evidence"]:
            if ref not in addresses or not eligible(scope, addresses[ref]):
                raise ValueError("Release blocked by invented or out-of-scope evidence")
    return {"case": case.id, "status": result["status"], "claims": claims, "packet": addresses,
            "elapsed_ms": duration, "usage": generator.usage, "run_key": packet.trace["run_key"],
            "fallback": result["finding"] if not claims else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--click", type=Path, required=True)
    provider = parser.add_mutually_exclusive_group(required=True)
    provider.add_argument("--model", type=Path)
    provider.add_argument("--llama", action="store_true", help="Use llama-server for generation and retrieval")
    parser.add_argument("--generator", choices=GENERATORS)
    parser.add_argument("--application-budget", action="store_true", help="Separate llama-server trial at 800 tokens")
    parser.add_argument("--gpu", action="store_true", help="Offload generation to a local GPU")
    parser.add_argument("--models", type=Path, help="Select R5 with the pinned CPU retrieval models")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--embedding", choices=EMBEDDERS)
    parser.add_argument("--qwen-reranker", action="store_true", help="Use Qwen3 instead of TinyBERT")
    args = parser.parse_args()
    if (args.embedding or args.qwen_reranker) and not args.llama:
        parser.error("--embedding and --qwen-reranker require --llama")
    if (args.generator or args.application_budget) and not args.llama:
        parser.error("--generator and --application-budget require --llama")
    limit = 800 if args.application_budget else OUTPUT_LIMIT
    data = load_benchmark()
    if args.llama:
        if args.gpu:
            parser.error("Configure GPU use on the servers with --llama")
        models = llama_models(args, parser)
        weights = GENERATORS[args.generator or "llama.cpp"]
        generator = QwenGenerator(limit, weights=weights)
        identity = {"model": weights.filename, "sha256": weights.sha256, "provider": "llama.cpp",
                    "embedding": models.embedder.profile.metadata(), "reranker": models.reranker.metadata()}
    else:
        models = cpu_models(args.models) if args.models else None
        generator = LocalPilot(args.model, args.gpu)
        identity = {"model": generator.model, "sha256": generator.sha, "llama_cpp_python": generator.version,
                    "gpu": args.gpu}
    config = {"dataset": DIGEST, "strategy": "R5" if models else "R0",
              "prompt": PROMPT_VERSION, "prompt_digest": digest(SYSTEM_PROMPT),
              **identity, "seed": 42,
              "output_limit": limit, "context": CONTEXT, "format": "constrained-claims-v1"}
    with TemporaryDirectory() as root, scratch_database(os.environ["INTELLIREPO_TEST_DSN"]) as db:
        retry = Path(root) / "retry"
        create_repository(retry, include_decoy=True)
        snapshots = {name: prepare(db, data, name, path, models)[0]
                     for name, path in (("retry", retry), ("click", args.click))}
        with args.output.open("x") as output:
            for case, scope in sample(data):
                row = generate(db, snapshots[scope.repository], case, scope, generator, models)
                print(json.dumps({"config": config, **row}), file=output, flush=True)
                print(case.id, row["status"], row["elapsed_ms"], flush=True)


if __name__ == "__main__":
    main()
