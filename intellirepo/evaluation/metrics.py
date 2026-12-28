"""Score the ordered user-visible packet against source and parent-diff judgments."""

import hashlib
import json
from math import ceil, log2
from statistics import mean, median

from ..evidence import Evidence, Retrieval
from ..ranking import candidate_trace
from .benchmark import Case, Location, Scope


SCORING_VERSION = "packet-v1"
MEASURES = ("recall_at_5", "mrr", "ndcg_at_10")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def location(item: Evidence) -> dict:
    """Portable source address without database IDs, excerpts, or model scores."""
    trace = candidate_trace(item)
    address = {key: trace[key] for key in (
        "side", "commit", "path", "lines", "parent", "parent_number", "hunk", "old_lines", "new_lines"
    ) if trace[key] is not None}
    if item.parent is not None:
        address.update(status=item.status, old_path=item.old_path, new_path=item.new_path)
    return address


def eligible(scope: Scope, address: dict) -> bool:
    side, commit, parent = address["side"], address["commit"], address.get("parent")
    if commit in scope.forbidden or parent in scope.forbidden:
        return False
    if side == "change":
        if parent is None:
            # A deleted passage is excerpted at its parent, alongside the patch.
            return bool(scope.changes and commit in scope.commits and address.get("lines")
                        and "deleted_parent_source" in address.get("origins", ()))
        return commit in scope.changes and parent in scope.commits and not address.get("lines")
    walk = scope.allowed.get(side, ())
    return parent is None and commit in (walk if scope.view == "history" else walk[:1])


def scope_checks(scope: Scope, result: Retrieval) -> dict:
    """The oracle is the frozen Git walk, never the search engine's own history."""
    expected = [(label, scope.revision if label != "after" else scope.other, walk[0], walk)
                for label, walk in scope.allowed.items()]
    actual = [(rev.label, rev.requested, rev.commit, rev.history) for rev in result.revisions]
    wrong_scope = (result.repository != scope.repository or result.view != scope.view or
                   result.ancestry != scope.ancestry or actual != expected or
                   not set(result.tags.values()) <= scope.commits)
    candidates = [item for side in result.trace["sides"] for item in side["candidates"]]
    packet = [{"id": item.id, **candidate_trace(item)} for item in result.evidence]
    return {
        "candidates": len(candidates), "passages": len(packet),
        "scope_violations": int(wrong_scope) + sum(not eligible(scope, row) for row in candidates + packet),
        "trace_mismatch": int(packet != result.trace["packet"] or
                              [item.id for item in result.evidence] != [f"E{i+1}" for i in range(len(packet))]),
    }


def matches(reference: Location, address: dict) -> bool:
    if (reference.side, reference.commit, reference.path) != (
        address["side"], address["commit"], address["path"]
    ):
        return False
    if reference.lines:
        span = address.get("lines")
        return bool(span and span[0] <= reference.lines[0] and span[1] >= reference.lines[1])
    expected = reference.model_dump(mode="json", exclude={"digest"})
    return all(address.get(key) == value for key, value in expected.items())


def first_ranks(case: Case, packet: list[dict]) -> list[int | None]:
    return [
        next((rank for rank, item in enumerate(packet, 1)
              if any(matches(ref, item) for ref in group.alternatives)), None)
        for group in case.evidence
    ]


def scores(case: Case, ranks: list[int | None]) -> dict:
    """Credit each group once and use at most one graded gain per packet position."""
    gains = {}
    for judgment, rank in zip(case.evidence, ranks, strict=True):
        if rank is not None:
            if type(rank) is not int or rank < 1:
                raise ValueError("Packet ranks start at one")
            gains[rank] = max(gains.get(rank, 0), judgment.grade)
    ideal = sorted((item.grade for item in case.evidence), reverse=True)[:10]
    dcg = sum((2**grade - 1) / log2(rank + 1) for rank, grade in gains.items() if rank <= 10)
    best = sum((2**grade - 1) / log2(rank + 1) for rank, grade in enumerate(ideal, 1))
    return {
        "recall_at_5": sum(rank is not None and rank <= 5 for rank in ranks) / len(ranks),
        "mrr": 1 / min(gains) if gains else 0.0,
        "ndcg_at_10": dcg / best,
    }


def latency(samples: list[float]) -> dict:
    if not samples:
        return {"n": 0, "median_ms": None, "p95_ms": None}
    return {"n": len(samples), "median_ms": round(median(samples), 3),
            "p95_ms": round(sorted(samples)[ceil(0.95 * len(samples)) - 1], 3)}


def summarize(cases: dict[str, Case], runs: list[dict]) -> list[dict]:
    """Macro-average selected cases, including misses, for each strategy."""
    output = []
    for strategy in sorted({row["strategy"] for row in runs}):
        selected = [row for row in runs if row["case"] in cases and row["strategy"] == strategy]
        if not selected:
            continue
        values = [scores(cases[row["case"]], row["ranks"]) for row in selected]
        output.append({
            "strategy": strategy,
            **{key: round(mean(value[key] for value in values), 6) for key in MEASURES},
            **latency([row["elapsed_ms"] for row in selected]),
            **{key: sum(row[key] for row in selected) for key in (
                "passages", "candidates", "scope_violations", "invalid_references", "trace_mismatch"
            )},
        })
    return output
