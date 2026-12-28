"""Frozen, independently checked revision scopes and evidence judgments."""

from collections import Counter
from functools import lru_cache
import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..evidence import change_description
from ..git import Repository
from ..parsing import lines


DATA = Path(__file__).resolve().parents[2] / "examples" / "benchmark"
DIGEST = "6432ffe8cb1ae002d14fd660d4105ea96c98bed6fcc0e8c30b646ec26286632a"
DISTRIBUTION = {"implementation": 15, "history": 10, "comparison": 10, "rationale": 10, "insufficient": 5}


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Corpus(Record):
    refs: dict[str, str]
    history_limit: int
    file_types: tuple[str, ...]
    excluded_paths: tuple[str, ...]


class Scope(Record):
    repository: Literal["retry", "click"]
    view: Literal["snapshot", "comparison", "history"]
    revision: str
    other: str | None
    ancestry: Literal["reachable", "first-parent"]
    allowed: dict[str, tuple[str, ...]]
    forbidden: tuple[str, ...]

    @property
    def commits(self) -> set[str]:
        return {oid for walk in self.allowed.values() for oid in walk}

    @property
    def changes(self) -> set[str]:
        if self.view == "comparison":
            return set(self.allowed["before"]) ^ set(self.allowed["after"])
        return self.commits if self.view == "history" else set()


class Location(Record):
    side: Literal["target", "before", "after", "change"]
    commit: str
    path: str
    digest: str
    lines: tuple[int, int] | None = None
    parent: str | None = None
    parent_number: int | None = None
    old_path: str | None = None
    new_path: str | None = None
    status: str | None = None
    hunk: int | None = None
    old_lines: tuple[int, int] | None = None
    new_lines: tuple[int, int] | None = None


class Judgment(Record):
    grade: Literal[1, 2, 3]
    alternatives: tuple[Location, ...]


class Case(Record):
    id: str
    group: str
    split: Literal["development", "held_out"]
    category: str
    scope: str
    question: str
    facts: tuple[str, ...]
    rubric: str
    abstain: bool
    attribution: tuple[str, ...]
    evidence: tuple[Judgment, ...]


class Benchmark(Record):
    version: str
    repositories: dict[str, Corpus]
    scopes: dict[str, Scope]
    cases: tuple[Case, ...]

    def validate_cases(self) -> None:
        if Counter(c.category for c in self.cases) != DISTRIBUTION:
            raise ValueError("Unexpected category counts")
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("Duplicate case ID")
        groups = {}
        for case in self.cases:
            if groups.setdefault(case.group, case.split) != case.split:
                raise ValueError(f"Family straddles the split: {case.group}")
            scope = self.scopes[case.scope]
            if not case.evidence or not case.facts or not case.rubric or not case.question.strip():
                raise ValueError(f"Incomplete case: {case.id}")
            if (case.category == "history") != bool(case.attribution) or not set(case.attribution) <= scope.changes:
                raise ValueError(f"Invalid commit attribution: {case.id}")
            if case.category == "insufficient" and not case.abstain:
                raise ValueError(f"Missing abstention requirement: {case.id}")
            for judgment in case.evidence:
                if not judgment.alternatives:
                    raise ValueError(f"Unanchored judgment: {case.id}")
                for loc in judgment.alternatives:
                    if loc.side == "change":
                        valid = loc.commit in scope.changes and loc.parent in scope.commits and not loc.lines
                    else:
                        walk = scope.allowed[loc.side]
                        valid = bool(loc.lines) and loc.commit in (walk if scope.view == "history" else walk[:1])
                    if not valid or loc.commit in scope.forbidden or loc.parent in scope.forbidden:
                        raise ValueError(f"Out-of-scope judgment: {case.id}")


def load_benchmark(path: Path = DATA / "v1.json") -> Benchmark:
    # Normalize line endings so a checkout with core.autocrlf still verifies.
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Frozen benchmark changed. Create a versioned benchmark before measuring new labels.")
    data = Benchmark.model_validate_json(raw)
    data.validate_cases()
    return data


def verify_repository(data: Benchmark, name: str, git: Repository) -> int:
    """Check every reference against Git objects without consulting the search index."""
    config = data.repositories[name]
    histories = {}
    for ref, pinned in config.refs.items():
        if git.resolve_ref(ref) != pinned:
            raise ValueError(f"Moved benchmark ref: {ref}")
        ancestry = git.inspect(ref, history_limit=config.history_limit).history
        histories[ref.split("/", 2)[-1]] = {entry.oid: entry.parents for entry in ancestry}
    all_commits = set().union(*histories.values())

    def walk(revision, scope):
        base = revision.removesuffix("^")
        graph = histories[base]
        start = git.resolve(revision)
        ordered = []

        def visit(oid):
            if oid in ordered or oid not in graph:
                return
            ordered.append(oid)
            if scope.view != "snapshot":
                for parent in graph[oid][:1] if scope.ancestry == "first-parent" else graph[oid]:
                    visit(parent)

        visit(start)
        return tuple(ordered)

    for key, scope in data.scopes.items():
        if scope.repository != name:
            continue
        expected = ({"before": walk(scope.revision, scope), "after": walk(scope.other, scope)}
                    if scope.other else {"target": walk(scope.revision, scope)})
        if expected != scope.allowed or set(scope.forbidden) != all_commits - scope.commits:
            raise ValueError(f"Incorrect frozen history: {key}")

    @lru_cache(maxsize=128)
    def source(commit, path):
        return lines(git.read_blob(commit, path).decode("utf-8"))

    @lru_cache(maxsize=32)
    def changes(commit, number):
        if git.resolve(f"{commit}^{number}") != parents[commit][number - 1]:
            raise ValueError("Inconsistent benchmark parent order")
        return git.changes(commit, parents[commit][number - 1])

    parents = {oid: edges for graph in histories.values() for oid, edges in graph.items()}
    count = 0
    for case in data.cases:
        if data.scopes[case.scope].repository != name:
            continue
        for group in case.evidence:
            for loc in group.alternatives:
                if loc.lines:
                    start, end = loc.lines
                    text = source(loc.commit, loc.path)
                    if not 1 <= start <= end <= len(text):
                        raise ValueError(f"Invalid line range: {case.id}")
                    excerpt = "\n".join(text[start - 1:end])
                else:
                    if not loc.parent_number or loc.parent_number < 1 or (
                        parents[loc.commit][loc.parent_number - 1] != loc.parent
                    ):
                        raise ValueError(f"Incorrect parent: {case.id}")
                    change = next((row for row in changes(loc.commit, loc.parent_number)
                                   if (row.new_path or row.old_path).decode() == loc.path), None)
                    if not change or (change.status, change.old_path, change.new_path) != (
                        loc.status, loc.old_path and loc.old_path.encode(), loc.new_path and loc.new_path.encode()
                    ):
                        raise ValueError(f"Incorrect change: {case.id}")
                    if loc.hunk is None:
                        if change.hunks:
                            raise ValueError(f"Missing hunk: {case.id}")
                        excerpt = change_description({**vars(change), "uncertain_rename": False})
                    else:
                        hunk = change.hunks[loc.hunk - 1]
                        if loc.old_lines != (hunk.old_start, hunk.old_count) or loc.new_lines != (
                            hunk.new_start, hunk.new_count
                        ):
                            raise ValueError(f"Incorrect hunk coordinates: {case.id}")
                        excerpt = hunk.patch.decode("utf-8")
                if hashlib.sha256(excerpt.encode()).hexdigest() != loc.digest:
                    raise ValueError(f"Reference excerpt mismatch: {case.id}")
                count += 1
    return count
