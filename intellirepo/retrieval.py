"""Scope evidence to a published Git snapshot before lexical ranking."""

from collections import Counter
from dataclasses import asdict, replace
import hashlib
import json
import re
from time import monotonic
from urllib.parse import quote_from_bytes

from .database import Database
from .evidence import Evidence, Retrieval, Revision, change_description, display_path as _path
from .ingestion import IndexingError, registration
from .parsing import exact_terms, lines
from .ranking import SearchScope, candidate_trace, rank_side
from .retrieval_config import CANDIDATE_LIMIT, RANKING_VERSION, RRF_CONSTANT, STRATEGIES, Models, vector_literals
from .retrieval_index import find_index


def _walk(start: str, parents: dict, permitted: set[str], *, first_parent: bool = False) -> tuple[str, ...]:
    stack = [start]
    seen = set()
    history = []
    while stack:
        commit = stack.pop()
        if commit in seen or commit not in permitted:
            continue
        seen.add(commit)
        history.append(commit)
        stack.extend(reversed(parents[commit][:1] if first_parent else parents[commit]))
    return tuple(history)


def _resolve(requested: str, refs: dict, parents: dict, members: dict) -> tuple[str, set[str]]:
    if requested in refs:
        return refs[requested]["oid"], members[requested]
    names = [name for name in refs if name.split("/", 2)[-1] == requested]
    if len(names) > 1:
        raise IndexingError(f"Revision {requested!r} is ambiguous. Use the full branch or tag ref.")
    if names:
        ref = names[0]
        return refs[ref]["oid"], members[ref]
    if requested in parents:
        return requested, set(parents)
    suffix = re.fullmatch(r"(.+?)([\^~])(\d*)", requested)
    if suffix:
        base, operator, raw_distance = suffix.groups()
        commit, permitted = _resolve(base, refs, parents, members)
        distance = int(raw_distance) if raw_distance else 1
        for number in ([distance] if operator == "^" else [1] * min(distance, len(permitted) + 1)):
            if number == 0:
                continue
            edges = parents[commit]
            if number > len(edges) or edges[number - 1] not in permitted:
                raise IndexingError(f"Revision {requested!r} is outside indexed history")
            commit = edges[number - 1]
        return commit, permitted
    raise IndexingError(f"Revision {requested!r} is unavailable in the published repository scope")


def _lexical(connection, snapshot: int, side: str, commits: tuple[str, ...], question: str, limit: int):
    terms = exact_terms(question)
    words = sorted(set(re.findall(r"[A-Za-z0-9]{2,}", question)))
    if not terms and not words:
        return []
    rows = connection.execute(
        """WITH query AS (
               SELECT to_tsquery('english', %s) AS patterns, %s::text[] AS terms, %s::text[] AS commits
           ), eligible AS MATERIALIZED (
               SELECT o.commit_oid, o.path, o.kind, o.path_terms, p.blob_oid,
                      p.start_line, p.end_line, p.contents, p.exact_terms, p.search_vector
               FROM source_occurrences o JOIN passages p USING (snapshot_id, blob_oid), query q
               WHERE o.snapshot_id = %s AND o.commit_oid = ANY(q.commits)
                   AND (p.search_vector @@ q.patterns OR p.exact_terms && q.terms OR o.path_terms && q.terms)
           ), scored AS (
               SELECT e.*, array_position(q.commits, e.commit_oid) AS depth,
                      cardinality(ARRAY(SELECT unnest(e.path_terms) INTERSECT SELECT unnest(q.terms))) AS path_hits,
                      cardinality(ARRAY(SELECT unnest(e.exact_terms) INTERSECT SELECT unnest(q.terms))) AS exact_hits,
                      ts_rank(e.search_vector, q.patterns) AS lexical_rank
               FROM eligible e CROSS JOIN query q
           ), ranked AS (
               SELECT *, row_number() OVER (PARTITION BY path, blob_oid, start_line ORDER BY depth) AS occurrence
               FROM scored
           )
           SELECT * FROM ranked WHERE occurrence = 1
           ORDER BY path_hits DESC, exact_hits DESC, lexical_rank DESC, depth, path, start_line LIMIT %s""",
        (" | ".join(words), terms, list(commits), snapshot, limit),
    )
    evidence = []
    for rank, row in enumerate(rows, 1):
        origins = tuple(name for name, hits in (
            ("exact_path", row["path_hits"]), ("exact_term", row["exact_hits"]), ("full_text", row["lexical_rank"]),
        ) if hits)
        evidence.append(Evidence(
            "", row["kind"], side, row["commit_oid"], _path(row["path"]), quote_from_bytes(row["path"]),
            row["contents"], origins, rank, row["start_line"], row["end_line"],
        ))
    return evidence


def _change_context(connection, snapshot, scope: set[str], changes: tuple[str, ...], passages: list[Evidence]):
    if not changes or not passages:
        return []
    paths = {item.path_key for item in passages}
    rows = connection.execute(
        """SELECT c.*, d.parent_oid, h.position, h.patch, h.old_start, h.old_count, h.new_start, h.new_count
           FROM file_changes c JOIN parent_comparisons d USING (snapshot_id, commit_oid, parent_number)
           LEFT JOIN diff_hunks h ON h.change_id = c.id
           WHERE c.snapshot_id = %s AND c.commit_oid = ANY(%s)
             AND (d.parent_oid IS NULL OR d.parent_oid = ANY(%s))
           ORDER BY array_position(%s::text[], c.commit_oid), c.parent_number, c.old_path, c.new_path, h.position""",
        (snapshot, list(changes), list(scope), list(changes)),
    ).fetchall()
    # Follow only exact, unambiguous rename candidates during contextual expansion.
    renames = {(quote_from_bytes(row["old_path"]), quote_from_bytes(row["new_path"])) for row in rows
               if row["status"] == "R" and not row["uncertain_rename"]}
    while related := {path for old, new in renames if old in paths or new in paths for path in (old, new)} - paths:
        paths.update(related)
    evidence = []
    for row in rows:
        old_path, new_path = row["old_path"], row["new_path"]
        if not any(path is not None and quote_from_bytes(path) in paths for path in (old_path, new_path)):
            continue
        # Root additions do not indicate a historical transition within the inspected range.
        if row["parent_oid"] is None:
            continue
        contents = _path(row["patch"]) if row["patch"] is not None else change_description(row)
        path = new_path if new_path is not None else old_path
        evidence.append(Evidence(
            "", "diff" if row["patch"] is not None else "change", "change", row["commit_oid"],
            _path(path), quote_from_bytes(path), contents, ("parent_context",),
            parent=row["parent_oid"], parent_number=row["parent_number"], change_id=row["id"],
            hunk=row["position"], old_start=row["old_start"], old_count=row["old_count"],
            new_start=row["new_start"], new_count=row["new_count"], old_path=_path(old_path),
            new_path=_path(new_path), status=row["status"],
        ))
        patch_lines = row["patch"].split(b"\n")[1:] if row["patch"] is not None else ()
        removes_line = any(line.startswith(b"-") for line in patch_lines)
        adds_line = any(line.startswith(b"+") for line in patch_lines)
        if removes_line and not adds_line and old_path is not None:
            source = connection.execute(
                """SELECT t.contents, o.kind FROM source_occurrences o JOIN source_texts t USING (snapshot_id, blob_oid)
                   WHERE o.snapshot_id = %s AND o.commit_oid = %s AND o.path = %s""",
                (snapshot, row["parent_oid"], old_path),
            ).fetchone()
            if source:
                start = row["old_start"]
                end = start + min(24, row["old_count"]) - 1
                evidence.append(Evidence(
                    "", source["kind"], "change", row["parent_oid"], _path(old_path), quote_from_bytes(old_path),
                    "\n".join(lines(source["contents"])[start - 1:end]), ("deleted_parent_source",), start=start, end=end,
                    change_id=row["id"],
                ))
        if len(evidence) >= 24:
            break
    return evidence


def retrieve(database: Database, name: str, question: str, revision: str, *, view: str = "snapshot",
             other: str | None = None, ancestry: str = "reachable", snapshot: int | None = None,
             strategy: str = "R0", models: Models | None = None) -> Retrieval:
    started = monotonic()
    configuration = STRATEGIES.get(strategy)
    if configuration is None:
        raise IndexingError("Choose a retrieval configuration from R0 through R5")
    if not 1 <= len(question.strip()) <= 4000:
        raise IndexingError("Provide a question of 1–4000 characters")
    if view not in {"snapshot", "history", "comparison"} or (view == "comparison") != (other is not None):
        raise IndexingError("Provide one revision for snapshot or history, or two for comparison")
    if ancestry not in {"reachable", "first-parent"}:
        raise IndexingError("Use reachable or first-parent history")
    if re.search(r"\b(previous|prior) version\b", question, re.IGNORECASE) and other is None:
        raise IndexingError("Choose the parent commit or earlier release explicitly as a comparison endpoint")

    with database.connect() as connection:
        repository = registration(connection, name)
        snapshot = snapshot if snapshot is not None else repository["published_snapshot"]
        stored = connection.execute("SELECT coverage FROM snapshots WHERE id = %s AND repository_id = %s", (
            snapshot, repository["id"],
        )).fetchone()
        if stored is None:
            raise IndexingError(f"Repository {name!r} has no matching published snapshot")
        parents = {row["oid"]: row["parents"] for row in connection.execute(
            "SELECT oid, parents FROM commits WHERE snapshot_id = %s", (snapshot,),
        )}
        refs = {row["name"]: row for row in connection.execute(
            "SELECT * FROM revision_refs WHERE snapshot_id = %s", (snapshot,),
        )}
        members = {name: set() for name in refs}
        for row in connection.execute("SELECT ref, oid FROM revision_commits WHERE snapshot_id = %s", (snapshot,)):
            members[row["ref"]].add(row["oid"])
        requests = [("before", revision), ("after", other)] if other is not None else [("target", revision)]
        revisions = []
        limits = []
        for label, requested in requests:
            commit, permitted = _resolve(requested, refs, parents, members)
            history = _walk(commit, parents, permitted, first_parent=ancestry == "first-parent")
            revisions.append(Revision(label, requested, commit, history if view != "snapshot" else (commit,)))
            if view != "snapshot" and any(edge not in permitted for oid in history for edge in parents[oid]):
                limits.append(f"The indexed history for {label} ends at a shallow or capped parent boundary.")

        scope = {oid for item in revisions for oid in item.history}
        coverage = stored["coverage"].get("by_commit", {})
        counts = Counter()
        for oid in scope:
            counts.update(coverage.get(oid, {}))
        if counts:
            summary = ", ".join(f"{count} {reason.replace('_', ' ')}" for reason, count in sorted(counts.items()))
            limits.append(f"Indexed coverage in this scope includes {summary}.")
        tags = {name: row["oid"] for name, row in refs.items() if name.startswith("refs/tags/") and row["oid"] in scope}
        changes = ()
        if view == "history":
            changes = revisions[0].history
        elif view == "comparison":
            before, after = revisions
            differing = set(before.history) ^ set(after.history)
            changes = tuple(oid for oid in (*after.history, *before.history) if oid in differing)

        index = None
        vector = None
        embedding_ms = None
        reranker = None
        if strategy != "R0":
            models = models if models is not None else Models.from_environment()
            if models.embedder is None:
                raise IndexingError("Configure a local embedding model to use R1–R5")
            if configuration.rerank and models.reranker is None:
                raise IndexingError("Configure a local cross-encoder to use R4 or R5")
            index = find_index(connection, repository["id"], snapshot, models.embedder.profile)
            if index is None:
                raise IndexingError("Build the retrieval index for this snapshot and embedding profile first")
            reranker = models.reranker if configuration.rerank else None
            embed_start = monotonic()
            vector = vector_literals(models.embedder, [models.embedder.profile.query(question)])[0]
            embedding_ms = round((monotonic() - embed_start) * 1000, 3)

        matches = []
        traces = []
        for endpoint in revisions:
            query_commits = endpoint.history if view == "history" else (endpoint.commit,)
            if index is None:
                rank_start = monotonic()
                ranked = _lexical(connection, snapshot, endpoint.label, query_commits, question, CANDIDATE_LIMIT)
                ranks = {"side": endpoint.label, "candidate_count": len(ranked), "rerank_ms": None,
                         "elapsed_ms": round((monotonic() - rank_start) * 1000, 3),
                         "candidates": [candidate_trace(item) for item in ranked]}
            else:
                change_pool = changes if configuration.indexed_changes and view == "history" else ()
                search_scope = SearchScope(endpoint.label, query_commits, change_pool, tuple(sorted(scope)))
                ranked, ranks = rank_side(connection, index, configuration, search_scope, question, vector, reranker)
            matches.append(ranked)
            traces.append(ranks)
            if not ranked:
                limits.append(f"No {'lexical matches' if strategy == 'R0' else 'matches'} for {endpoint.label} in the selected scope.")

        context = []
        if configuration.indexed_changes and view == "comparison" and changes:
            comparison_scope = SearchScope("change", (), changes, tuple(sorted(scope)))
            context, ranks = rank_side(connection, index, configuration, comparison_scope, question, vector, reranker)
            traces.append(ranks)
        context.extend(_change_context(connection, snapshot, scope, changes, [item for group in matches for item in group]))

    evidence = []
    included_changes = set()
    # Give both endpoints the same per-side budget before adding diff context.
    for group, budget, count in [(group, 6000, 4) for group in matches] + [(context, 9000, 10)]:
        accepted = 0
        for item in group:
            if len(item.contents) > budget:
                continue
            if item.change_id is not None:
                identity = (item.change_id, item.hunk, item.start, item.end)
                if identity in included_changes:
                    continue
                included_changes.add(identity)
            evidence.append(replace(item, id=f"E{len(evidence) + 1}"))
            budget -= len(item.contents)
            accepted += 1
            if accepted == count:
                break
    trace = {
        "ranking_version": RANKING_VERSION, "configuration": asdict(configuration),
        "candidate_limit": CANDIDATE_LIMIT, "rrf_constant": RRF_CONSTANT if len(configuration.channels) == 2 else None,
        "index": {"id": index["id"], **index["profile"]} if index else {"index_version": "phase1-fixed", "snapshot": snapshot},
        "reranker": reranker.metadata() if reranker is not None else None, "embedding_ms": embedding_ms,
        "elapsed_ms": round((monotonic() - started) * 1000, 3), "sides": traces,
        "packet": [{"id": item.id, **candidate_trace(item)} for item in evidence],
    }
    # A live evidence ID is meaningful only in the packet that originally assigned it.
    identity = {"repository": name, "snapshot": snapshot, "question": question, "view": view,
                "ancestry": ancestry, "revisions": [asdict(item) for item in revisions],
                "strategy": strategy, "ranking_version": RANKING_VERSION, "index": trace["index"],
                "reranker": trace["reranker"], "packet": trace["packet"]}
    trace["run_key"] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return Retrieval(name, snapshot, view, ancestry, tuple(revisions), tags, tuple(limits), tuple(evidence), strategy, trace)
