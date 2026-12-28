"""Run a bounded R0–R5 comparison against the pinned benchmark."""

import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path

from examples.retrieval_models import fixture_models
from ..llama import EMBEDDERS
from .benchmark import load_benchmark
from .metrics import MEASURES, scores, summarize
from .runner import evaluate, llama_models


def compare(previous, current, cases):
    if previous["config"] != current["config"]:
        raise ValueError("Configuration changed. Review both manifests before accepting a new baseline.")
    def keyed(report):
        rows = {(row["case"], row["strategy"]): row for row in report["runs"]}
        if len(rows) != len(report["runs"]):
            raise ValueError("Duplicate benchmark run")
        return rows

    before, after = keyed(previous), keyed(current)
    if before.keys() != after.keys():
        raise ValueError("Baseline and current run cover different cases or strategies")
    changes = []
    for key, row in after.items():
        prior = before[key]
        if prior["ranking"] != row["ranking"] or prior["ranks"] != row["ranks"]:
            case = cases[key[0]]
            old, new = scores(case, prior["ranks"]), scores(case, row["ranks"])
            changes.append({"case": key[0], "strategy": key[1], "previous": prior["ranks"],
                            "current": row["ranks"], "regressed": [m for m in MEASURES if new[m] < old[m]]})
    return changes


def private_file(path):
    return open(path, "x", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    suite = parser.add_mutually_exclusive_group(required=True)
    suite.add_argument("--click", type=Path, help="Local Git repository with both pinned Click tags")
    suite.add_argument("--retry-only", action="store_true", help="Run the 14 development fixture cases only")
    parser.add_argument("--models", type=Path, help="Verified ONNX model directory. Defaults to test doubles.")
    parser.add_argument("--llama", action="store_true", help="Use Jina via llama-server with TinyBERT or Qwen3 reranking")
    parser.add_argument("--trace", type=Path, help="New private JSONL file including the retrieved excerpts")
    parser.add_argument("--output", type=Path, required=True, help="New JSON report")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--embedding", choices=EMBEDDERS)
    parser.add_argument("--qwen-reranker", action="store_true", help="Use Qwen3 instead of TinyBERT")
    args = parser.parse_args()
    if (args.embedding or args.qwen_reranker) and not args.llama:
        parser.error("--embedding and --qwen-reranker require --llama")
    if not (dsn := os.getenv("INTELLIREPO_TEST_DSN")):
        parser.error("Set INTELLIREPO_TEST_DSN to a disposable PostgreSQL database with pgvector")
    if args.llama:
        models = llama_models(args, parser)
    elif args.models:
        from examples.benchmark_models import cpu_models
        models = cpu_models(args.models)
    else:
        models = fixture_models()
    with private_file(args.output) as output, (private_file(args.trace) if args.trace else nullcontext()) as trace:
        report = evaluate(dsn, args.click, models, trace=trace, fixture=not (args.models or args.llama))
        json.dump(report, output, separators=(",", ":"))
        output.write("\n")
    cases = {case.id: case for case in load_benchmark().cases}
    for row in summarize(cases, report["runs"]):
        print(json.dumps(row))
    if args.baseline:
        changes = compare(json.loads(args.baseline.read_text()), json.loads(args.output.read_text()), cases)
        for change in changes:
            print(json.dumps(change))
        if changes:
            raise SystemExit("Rankings changed. Inspect the listed cases before updating the baseline.")


if __name__ == "__main__":
    main()
