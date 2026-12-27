"""Shared scope and citation records for all retrieval strategies."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Revision:
    label: str
    requested: str
    commit: str
    history: tuple[str, ...]


@dataclass(frozen=True)
class Evidence:
    id: str
    kind: str
    side: str
    commit: str
    path: str
    path_key: str
    contents: str
    origins: tuple[str, ...]
    rank: int | None = None
    start: int | None = None
    end: int | None = None
    parent: str | None = None
    parent_number: int | None = None
    change_id: int | None = None
    hunk: int | None = None
    old_start: int | None = None
    old_count: int | None = None
    new_start: int | None = None
    new_count: int | None = None
    old_path: str | None = None
    new_path: str | None = None
    status: str | None = None
    channel_ranks: dict[str, int] | None = None


@dataclass(frozen=True)
class Retrieval:
    repository: str
    snapshot: int
    view: str
    ancestry: str
    revisions: tuple[Revision, ...]
    tags: dict
    limits: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    strategy: str = "R0"
    trace: dict | None = field(default=None, compare=False)


def display_path(path: bytes | None) -> str | None:
    return path.decode("utf-8", errors="backslashreplace") if path is not None else None


def change_description(row: dict) -> str:
    uncertainty = " (uncertain rename candidate)" if row["uncertain_rename"] else ""
    old_path = display_path(row["old_path"]) or "(absent)"
    new_path = display_path(row["new_path"]) or "(absent)"
    return f"{row['status']} {old_path} → {new_path}{uncertainty}"
