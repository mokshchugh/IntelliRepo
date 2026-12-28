"""Run all six retrievers on the same published snapshots in a disposable schema."""

from contextlib import contextmanager
from dataclasses import asdict
from importlib.metadata import version
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

import psycopg
from psycopg import sql

from examples.retry_history import create_repository
from ..database import Database
from ..generation import PROMPT_VERSION, SYSTEM_PROMPT, _verify_citation
from ..git import Repository
from ..ingestion import Policy, SOURCE_INDEX_VERSION, enqueue, register, run_next
from ..retrieval import retrieve
from ..retrieval_config import CANDIDATE_LIMIT, INDEX_VERSION, RANKING_VERSION, RRF_CONSTANT, STRATEGIES
from ..retrieval_index import build_index
from .benchmark import DIGEST, load_benchmark, verify_repository
from .metrics import SCORING_VERSION, digest, first_ranks, location, scope_checks


def llama_models(args, parser):
    from ..llama import JinaEmbedder, QwenReranker
    from ..retrieval_config import Models

    if args.qwen_reranker:
        reranker = QwenReranker()
    else:
        if not args.models:
            parser.error("--llama requires --models for TinyBERT or --qwen-reranker")
        from examples.benchmark_models import TinyBERT
        reranker = TinyBERT(args.models)
    return Models(JinaEmbedder(model=args.embedding or "jina-0.5b"), reranker)


@contextmanager
def scratch_database(dsn):
    db = Database(dsn, "evaluation_" + uuid4().hex)
    schema = sql.Identifier(db.schema)
    with psycopg.connect(dsn) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    try:
        db.migrate()
        yield db
    finally:
        with psycopg.connect(dsn) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def storage(db):
    with db.connect() as connection:
        return int(connection.execute("""
            SELECT sum(pg_total_relation_size(oid)) AS bytes FROM pg_class
            WHERE relnamespace = current_schema()::regnamespace AND relkind = 'r'
        """).fetchone()["bytes"])


def elapsed(start):
    return round((monotonic() - start) * 1000, 3)


def prepare(db, data, name, path, models):
    config = data.repositories[name]
    count = verify_repository(data, name, Repository(path))
    before = storage(db)
    started = monotonic()
    register(db, name, str(path), Policy(tuple(config.refs), config.file_types,
                                         config.excluded_paths, config.history_limit))
    job = enqueue(db, name)
    published = run_next(db, job_seconds=600)
    if not published or published["id"] != job["id"] or published["state"] != "published":
        raise ValueError(f"Failed to publish {name}: {(published or {}).get('error')}")
    indexing = elapsed(started)
    base = storage(db)
    print(f"{name} verified {count} anchors and published snapshot {job['id']}", flush=True)
    if models is None:
        return job["id"], {"anchors": count, "source_ms": indexing, "source_bytes": base - before}
    started = monotonic()
    previous = getattr(models.embedder, "tokens", 0)
    built = build_index(db, name, models.embedder, snapshot=job["id"], entry_limit=200_000, timeout=1800)
    return job["id"], {
        "anchors": count, "source_ms": indexing, "retrieval_ms": elapsed(started),
        "source_bytes": base - before, "retrieval_bytes": storage(db) - base,
        "embedding_tokens": models.embedder.tokens - previous if hasattr(models.embedder, "tokens") else None,
        **built["statistics"],
    }


def measure(db, case, scope, snapshot, strategy, models, trace):
    started = monotonic()
    result = retrieve(db, scope.repository, case.question, scope.revision, view=scope.view, other=scope.other,
                      ancestry=scope.ancestry, snapshot=snapshot, strategy=strategy, models=models)
    duration = elapsed(started)
    checks = scope_checks(scope, result)
    with db.connect() as connection:
        invalid = sum(not _verify_citation(connection, result, item) for item in result.evidence)
    packet = [location(item) for item in result.evidence]
    # Surrogate change IDs can vary across publications. Compare portable locations and ranks.
    candidates = [{k: v for k, v in item.items() if k not in ("change_id", "scores")}
                  for side in result.trace["sides"] for item in side["candidates"]]
    row = {"case": case.id, "strategy": strategy, **checks, "invalid_references": invalid,
           "elapsed_ms": duration, "ranks": first_ranks(case, packet), "ranking": digest([candidates, packet])}
    if trace:
        print(json.dumps({"case": case.id, **asdict(result)}), file=trace, flush=True)
    if checks["scope_violations"] or checks["trace_mismatch"] or invalid:
        raise ValueError(f"Release blocked by evidence integrity failure {row}")
    return row, packet


def evaluate(dsn, click, models, *, trace=None, fixture=False):
    data = load_benchmark()
    if not models.embedder or not models.reranker:
        raise ValueError("The full matrix needs both an embedder and a reranker")
    config = {
        "dataset": data.version, "sha256": DIGEST, "scoring": SCORING_VERSION,
        "parser": SOURCE_INDEX_VERSION, "index": INDEX_VERSION, "ranking": RANKING_VERSION,
        "prompt": PROMPT_VERSION, "prompt_digest": digest(SYSTEM_PROMPT), "generator": None,
        "embedding": models.embedder.profile.metadata(), "reranker": models.reranker.metadata(),
        "candidate_limit": CANDIDATE_LIMIT, "rrf_constant": RRF_CONSTANT,
        "strategies": {key: asdict(value) for key, value in STRATEGIES.items()},
    }
    runtime = {"python": platform.python_version()}
    if models.reranker.metadata()["provider"] == "onnx":
        runtime.update({key: version(key) for key in ("onnxruntime", "tokenizers", "numpy")})
    report = {"config": config, "runtime": runtime, "indexes": {}, "runs": []}
    addresses = {}
    with TemporaryDirectory() as root, scratch_database(dsn) as db:
        retry = Path(root) / "retry"
        create_repository(retry, include_decoy=True)
        for name, path in (("retry", retry), ("click", click)):
            if path is None:
                continue
            snapshot, timings = prepare(db, data, name, path, models)
            report["indexes"][name] = timings
            print(f"{name} indexed {timings['entries']}", flush=True)
            cases = [case for case in data.cases if data.scopes[case.scope].repository == name]
            for number, case in enumerate(cases):
                # Rotate the starting strategy to distribute cache warmup.
                order = list(STRATEGIES)
                offset = number % len(order)
                for strategy in order[offset:] + order[:offset]:
                    row, packet = measure(db, case, data.scopes[case.scope], snapshot, strategy, models, trace)
                    if not fixture:
                        row["packet"] = [addresses.setdefault(json.dumps(item), len(addresses)) for item in packet]
                    report["runs"].append(row)
        with db.connect() as connection:
            runtime.update(connection.execute("""SELECT current_setting('server_version') AS postgres,
                extversion AS pgvector FROM pg_extension WHERE extname = 'vector'""").fetchone())
    if addresses:
        report["locations"] = [json.loads(key) for key in addresses]
    return report
