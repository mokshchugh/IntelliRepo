"""Run a fixed Phase 3 development matrix and emit reproducible run records."""

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sys

from psycopg import Error as PostgresError
from sqlalchemy.exc import SQLAlchemyError

from intellirepo.database import Database
from intellirepo.ingestion import IndexingError
from intellirepo.retrieval import retrieve
from intellirepo.retrieval_config import Models, STRATEGIES
from intellirepo.retrieval_index import build_index

from .retrieval_models import fixture_models


CASES = Path(__file__).with_name("retry_answer_keys.json")


def _assert_scope(case, result):
    expected = case["revisions"]
    if any(item.commit != expected[item.requested] for item in result.revisions):
        raise IndexingError("The fixture's revision IDs differ from the development cases")
    revisions = {revision.label: revision for revision in result.revisions}
    allowed = {oid for revision in result.revisions for oid in revision.history}
    disallowed = set(case.get("disallowed_commits", ()))
    candidates = list(result.trace["packet"])
    for side in result.trace["sides"]:
        candidates.extend(side["candidates"])
    for item in candidates:
        if item["side"] == "change":
            eligible = allowed if result.view != "snapshot" else set()
        else:
            revision = revisions[item["side"]]
            eligible = set(revision.history) if result.view == "history" else {revision.commit}
        if item["commit"] not in eligible or item["commit"] in disallowed or (
            item["parent"] is not None and (item["parent"] not in allowed or item["parent"] in disallowed)
        ):
            raise IndexingError(f"Scope violation in {case['id']} or its candidate trace")


def development_runs(database: Database, name: str, models: Models, *, snapshot=None):
    if models.embedder is None or models.reranker is None:
        raise IndexingError("Configure both retrieval models or use --fixture-models")
    built = build_index(database, name, models.embedder, snapshot=snapshot)
    reference = CASES.read_bytes()
    reference_digest = hashlib.sha256(reference).hexdigest()
    for case in json.loads(reference)["cases"]:
        refs = list(case["revisions"])
        for strategy in STRATEGIES:
            result = retrieve(database, name, case["question"], refs[0], view=case["view"],
                              other=refs[1] if len(refs) > 1 else None, snapshot=built["snapshot_id"],
                              strategy=strategy, models=models)
            _assert_scope(case, result)
            yield {
                "case_id": case["id"], "question": case["question"], "scope_check": "passed",
                "reference_set": CASES.name, "reference_digest": reference_digest, **asdict(result),
            }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", help="Registration name of the indexed retry fixture")
    parser.add_argument("--snapshot", type=int)
    parser.add_argument("--fixture-models", action="store_true", help="Use deterministic test-only providers")
    args = parser.parse_args()
    database = Database(os.environ.get("INTELLIREPO_DSN", ""))
    try:
        models = fixture_models() if args.fixture_models else Models.from_environment()
        for run in development_runs(database, args.repository, models, snapshot=args.snapshot):
            print(json.dumps(run), flush=True)
    except IndexingError as error:
        print(f"intellirepo: {error}", file=sys.stderr)
        return 1
    except (PostgresError, SQLAlchemyError):
        print("intellirepo: PostgreSQL request failed. Check the index and pgvector installation.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
