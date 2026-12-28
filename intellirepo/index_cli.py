"""Commands for the PostgreSQL-backed Phase 1 index."""

from dataclasses import asdict
import datetime
import json
import os
import sys
import time


def add_commands(commands) -> None:
    commands.add_parser("index-init", help="Apply the PostgreSQL index migrations")
    register = commands.add_parser("register", help="Register a selected local public or demo repository")
    register.add_argument("name")
    register.add_argument("path")
    register.add_argument("--ref", action="append", required=True, help="Full branch or tag ref, repeatable")
    register.add_argument("--file-type", action="append", help="Supported extension, repeatable")
    register.add_argument("--exclude", action="append", default=[], help="Excluded repository-relative glob, repeatable")
    register.add_argument("--history-limit", type=int, default=100)
    register.add_argument("--file-bytes", type=int, default=256 * 1024)
    register.add_argument("--tree-limit", type=int, default=10_000)
    commands.add_parser("plan", help="Preview authorized refs and indexing limits").add_argument("name")
    commands.add_parser("enqueue", help="Queue indexing at pinned commits").add_argument("name")
    worker = commands.add_parser("worker", help="Process one job or wait for jobs as a separate process")
    worker.add_argument("--watch", action="store_true")
    worker.add_argument("--job-seconds", type=int, choices=range(1, 3601), default=120, metavar="SECONDS")
    worker.add_argument("--object-limit-kib", type=int, default=512 * 1024)
    job = commands.add_parser("job", help="Inspect indexing state and coverage")
    job.add_argument("name")
    job.add_argument("job_id", type=int)
    build = commands.add_parser("build-retrieval", help="Build pgvector corpora for a published snapshot")
    build.add_argument("name")
    build.add_argument("--snapshot", type=int)
    build.add_argument("--entry-limit", type=int, default=100_000)
    build.add_argument("--timeout", type=int, default=600)
    for command in ("search", "ask"):
        query = commands.add_parser(command, help="Search the lexical index" if command == "search" else "Generate a grounded answer")
        query.add_argument("name")
        query.add_argument("revision")
        query.add_argument("question")
        query.add_argument("--view", choices=("snapshot", "history", "comparison"), default="snapshot")
        query.add_argument("--other", help="Second endpoint for a comparison")
        query.add_argument("--ancestry", choices=("reachable", "first-parent"), default="reachable")
        query.add_argument("--snapshot", type=int, help="Use a specific published index snapshot")
        query.add_argument("--strategy", choices=("R0", "R1", "R2", "R3", "R4", "R5"), default="R0")
        if command == "ask":
            query.add_argument("--model", help="llama.cpp, llama.cpp:qwen3.5 or an installed Ollama model name")
        else:
            query.add_argument("--evidence", help="Open a single evidence ID from the same search")
            query.add_argument("--run-key", help="Run key from the original evidence packet")


def _print(result: dict) -> None:
    print(json.dumps(result, indent=2, default=datetime.datetime.isoformat), flush=True)


def run(args) -> int:
    try:
        import psycopg
        from sqlalchemy.exc import SQLAlchemyError
    except ImportError:
        print("intellirepo: Install the index dependencies from requirements.txt", file=sys.stderr)
        return 1

    from .database import Database
    from .generation import OllamaGenerator, answer
    from .llama import GENERATORS, QwenGenerator
    from .ingestion import DEFAULT_FILE_TYPES, IndexingError, Policy, enqueue, job_status, plan, register, run_next
    from .retrieval import retrieve
    from .retrieval_config import Models
    from .retrieval_index import build_index

    database = Database(os.environ.get("INTELLIREPO_DSN", ""))
    try:
        if args.command == "index-init":
            database.migrate()
            _print({"schema": database.schema, "status": "ready"})
        elif args.command == "register":
            policy = Policy(tuple(args.ref), tuple(args.file_type or DEFAULT_FILE_TYPES), tuple(args.exclude),
                            args.history_limit, args.file_bytes, args.tree_limit)
            _print(register(database, args.name, args.path, policy))
        elif args.command == "plan":
            _print(plan(database, args.name))
        elif args.command == "enqueue":
            _print(enqueue(database, args.name))
        elif args.command == "job":
            _print(job_status(database, args.name, args.job_id))
        elif args.command == "build-retrieval":
            embedder = Models.from_environment().embedder
            if embedder is None:
                raise IndexingError("Configure a local embedding model before building retrieval indexes")
            _print(build_index(database, args.name, embedder, snapshot=args.snapshot,
                               entry_limit=args.entry_limit, timeout=args.timeout))
        elif args.command == "worker":
            if args.object_limit_kib < 1:
                raise IndexingError("The Git object storage limit must be positive")
            while True:
                result = run_next(database, job_seconds=args.job_seconds, object_limit_kib=args.object_limit_kib)
                if result:
                    _print(result)
                if not args.watch:
                    if result is None:
                        _print({"state": "idle"})
                    return int(result is not None and result["state"] == "failed")
                if result is None:
                    time.sleep(1)
        else:
            result = retrieve(database, args.name, args.question, args.revision, view=args.view,
                              other=args.other, ancestry=args.ancestry, snapshot=args.snapshot,
                              strategy=args.strategy)
            if args.command == "ask":
                generator = None
                if args.model:
                    weights = GENERATORS.get(args.model)
                    generator = QwenGenerator(weights=weights) if weights else OllamaGenerator(args.model)
                _print(answer(database, result, args.question, generator))
            elif args.evidence:
                if args.strategy != "R0" and args.run_key is None:
                    raise IndexingError("Use --run-key from the original experimental retrieval result")
                if args.run_key is not None and args.run_key != result.trace["run_key"]:
                    raise IndexingError("The retrieval packet changed. Run the search again or open a saved response.")
                item = next((item for item in result.evidence if item.id == args.evidence), None)
                if item is None:
                    raise IndexingError(f"Evidence {args.evidence!r} is unavailable in this search")
                _print({"repository": result.repository, "snapshot": result.snapshot, **asdict(item)})
            else:
                _print(asdict(result))
    except KeyboardInterrupt:
        return 130
    except IndexingError as error:
        print(f"intellirepo: {error}", file=sys.stderr)
        return 1
    except (psycopg.Error, SQLAlchemyError) as error:
        sqlstate = getattr(error, "sqlstate", None)
        state = f" (SQLSTATE {sqlstate})" if sqlstate else ""
        print(f"intellirepo: PostgreSQL request failed{state}. Check the database and run index-init.", file=sys.stderr)
        return 1
    return 0
