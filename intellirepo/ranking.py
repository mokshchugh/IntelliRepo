"""Scope-filtered lexical, vector, hybrid, and reranked candidates."""

from collections import defaultdict
from dataclasses import dataclass, replace
import math
import re
from time import monotonic
from urllib.parse import quote_from_bytes

from .evidence import Evidence, display_path
from .ingestion import IndexingError
from .parsing import exact_terms
from .retrieval_config import CANDIDATE_LIMIT, RRF_CONSTANT, Strategy


ELIGIBLE = """
    WITH criteria AS (
        SELECT %s::text[] AS source_commits, %s::text[] AS change_commits, %s::text[] AS parents
    ), eligible AS MATERIALIZED (
        SELECT e.*, array_position(q.source_commits || q.change_commits, e.commit_oid) AS depth,
               row_number() OVER (PARTITION BY e.path, e.blob_oid, e.start_line, e.change_id, e.hunk
                   ORDER BY array_position(q.source_commits || q.change_commits, e.commit_oid), e.id) AS occurrence
        FROM retrieval_entries e CROSS JOIN criteria q
        WHERE e.index_id = %s AND (
            (e.corpus = %s AND e.commit_oid = ANY(q.source_commits)) OR
            (e.corpus = 'change' AND e.commit_oid = ANY(q.change_commits) AND e.parent_oid = ANY(q.parents))
        )
    )
"""


@dataclass(frozen=True)
class SearchScope:
    side: str
    commits: tuple[str, ...]
    changes: tuple[str, ...] = ()
    parents: tuple[str, ...] = ()


def _lexical(connection, parameters, question):
    terms = exact_terms(question)
    # The same ASCII word splitting and SQL text-search configuration as R0.
    patterns = " | ".join(sorted(set(re.findall(r"[A-Za-z0-9]{2,}", question))))
    if not terms and not patterns:
        return []
    return connection.execute(ELIGIBLE + """
        , query AS (SELECT %s::text[] AS terms, to_tsquery('english', %s) AS patterns)
        SELECT e.*, ARRAY(SELECT unnest(e.path_terms) INTERSECT SELECT unnest(q.terms)) AS path_matches,
               ARRAY(SELECT unnest(e.exact_terms) INTERSECT SELECT unnest(q.terms)) AS exact_matches,
               ts_rank(e.search_vector, q.patterns) AS lexical_score
        FROM eligible e CROSS JOIN query q
        WHERE e.occurrence = 1 AND
            (e.search_vector @@ q.patterns OR e.exact_terms && q.terms OR e.path_terms && q.terms)
        ORDER BY cardinality(ARRAY(SELECT unnest(e.path_terms) INTERSECT SELECT unnest(q.terms))) DESC,
                 cardinality(ARRAY(SELECT unnest(e.exact_terms) INTERSECT SELECT unnest(q.terms))) DESC,
                 lexical_score DESC, depth, e.path, e.start_line, e.id
        LIMIT %s
    """, (*parameters, terms, patterns, CANDIDATE_LIMIT)).fetchall()


def _dense(connection, parameters, vector):
    return connection.execute(ELIGIBLE + """
        SELECT e.*, v.embedding OPERATOR(public.<=>) %s::public.vector AS distance
        FROM eligible e JOIN retrieval_vectors v ON v.embedding_id = e.embedding_id
        WHERE e.occurrence = 1
        ORDER BY distance, depth, e.path, e.start_line, e.id
        LIMIT %s
    """, (*parameters, vector, CANDIDATE_LIMIT)).fetchall()


def _item(row, side, rankings):
    channels = rankings[row["id"]]
    origins = list(channels)
    if row.get("path_matches"):
        origins.append("exact_path")
    if row.get("exact_matches"):
        origins.append("exact_term")
    if row.get("lexical_score"):
        origins.append("full_text")
    return Evidence(
        "", row["source_kind"] or ("diff" if row["hunk"] is not None else "change"),
        "change" if row["corpus"] == "change" else side, row["commit_oid"], display_path(row["path"]),
        quote_from_bytes(row["path"]), row["contents"], tuple(origins), start=row["start_line"],
        end=row["end_line"], parent=row["parent_oid"], change_id=row["change_id"], hunk=row["hunk"],
        channel_ranks=dict(channels),
    )


def _change_details(connection, item: Evidence, snapshot: int) -> Evidence:
    row = connection.execute("""
        SELECT c.status, c.parent_number, c.old_path, c.new_path, h.old_start, h.old_count, h.new_start, h.new_count
        FROM file_changes c LEFT JOIN diff_hunks h ON h.change_id = c.id AND h.position = %s
        WHERE c.id = %s AND c.snapshot_id = %s
    """, (item.hunk, item.change_id, snapshot)).fetchone()
    if row is None:
        raise IndexingError("The retrieval index references an unavailable parent change")
    return replace(item, status=row["status"], parent_number=row["parent_number"],
                   old_path=display_path(row["old_path"]), new_path=display_path(row["new_path"]),
                   old_start=row["old_start"], old_count=row["old_count"],
                   new_start=row["new_start"], new_count=row["new_count"])


def candidate_trace(item: Evidence, *, scores=None, rank=None) -> dict:
    return {
        "side": item.side, "commit": item.commit, "path": item.path, "path_key": item.path_key,
        "kind": item.kind, "lines": [item.start, item.end] if item.start is not None else None,
        "parent": item.parent, "parent_number": item.parent_number, "change_id": item.change_id, "hunk": item.hunk,
        "old_lines": [item.old_start, item.old_count] if item.old_start is not None else None,
        "new_lines": [item.new_start, item.new_count] if item.new_start is not None else None,
        "origins": item.origins,
        "channel_ranks": item.channel_ranks or ({"lexical": item.rank} if item.rank is not None else {}),
        "rank": item.rank if rank is None else rank, "scores": scores or {},
    }


def rank_side(connection, index, strategy: Strategy, scope: SearchScope, question: str, vector: str, reranker):
    parameters = (list(scope.commits), list(scope.changes), list(scope.parents), index["id"], strategy.corpus)
    started = monotonic()
    lists = {}
    if "lexical" in strategy.channels:
        lists["lexical"] = _lexical(connection, parameters, question)
    if "dense" in strategy.channels:
        lists["dense"] = _dense(connection, parameters, vector)

    rows = {}
    rankings = defaultdict(dict)
    for channel, results in lists.items():
        for rank, row in enumerate(results, 1):
            key = row["id"]
            rows[key] = {**rows.get(key, {}), **row}
            rankings[key][channel] = rank

    fusion = {}
    if len(lists) == 2:
        fusion = {key: sum(1 / (RRF_CONSTANT + rank) for rank in channels.values())
                  for key, channels in rankings.items()}
        ordered = sorted(rows, key=lambda key: (-fusion[key], min(rankings[key].values()), key))
        for rank, key in enumerate(ordered, 1):
            rankings[key]["rrf"] = rank
        pool = ordered[:CANDIDATE_LIMIT]
        strongest_exact = next((row["id"] for row in lists["lexical"] if row["path_matches"] or
                                any("_" in term or ("." in term and len(term) > 3) for term in row["exact_matches"])), None)
        if strongest_exact is not None and strongest_exact not in pool:
            pool[-1] = strongest_exact
    else:
        pool = list(rows)

    rerank_ms = None
    rerank_scores = {}
    if strategy.rerank and pool:
        rerank_start = monotonic()
        values = reranker.score(question, [rows[key]["search_text"] for key in pool])
        rerank_ms = round((monotonic() - rerank_start) * 1000, 3)
        if (not isinstance(values, (list, tuple)) or len(values) != len(pool)
            or any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in values)):
            raise IndexingError("The reranker must return one finite score per candidate")
        rerank_scores = dict(zip(pool, values))
        pool = sorted(pool, key=lambda key: -rerank_scores[key])
        for rank, key in enumerate(pool, 1):
            rankings[key]["cross_encoder"] = rank

    candidates = {}
    for key, row in rows.items():
        item = _item(row, scope.side, rankings)
        candidates[key] = _change_details(connection, item, index["snapshot_id"]) if item.change_id else item
    final = [replace(candidates[key], rank=rank) for rank, key in enumerate(pool, 1)]
    positions = {key: rank for rank, key in enumerate(pool, 1)}
    ordered_trace = list(pool) + [key for key in rows if key not in positions]
    trace = {
        "side": scope.side, "candidate_count": len(rows), "rerank_ms": rerank_ms,
        "elapsed_ms": round((monotonic() - started) * 1000, 3),
        "candidates": [candidate_trace(candidates[key], rank=positions.get(key), scores={
            label: value for label, value in (
                ("lexical", rows[key].get("lexical_score")), ("cosine_distance", rows[key].get("distance")),
                ("rrf", fusion.get(key)), ("cross_encoder", rerank_scores.get(key)),
            ) if value is not None
        }) for key in ordered_trace],
    }
    return final, trace
