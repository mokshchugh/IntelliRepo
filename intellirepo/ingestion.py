"""Register explicit local scopes and publish their Git evidence in PostgreSQL."""

from collections import Counter, defaultdict
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from fnmatch import fnmatchcase
import os
import re
from time import monotonic

import psycopg
from psycopg.types.json import Jsonb

from .database import Database
from .git import Repository, RepositoryError
from .parsing import exact_terms, passages, structure


DEFAULT_FILE_TYPES = (".py", ".md", ".markdown", ".toml", ".ini", ".cfg", ".yaml", ".yml", ".json", ".txt")
SOURCE_INDEX_VERSION = "fixed-v1"


class IndexingError(Exception):
    """An index, registration, or requested scope could not be used."""


@dataclass(frozen=True)
class Policy:
    refs: tuple[str, ...]
    file_types: tuple[str, ...] = DEFAULT_FILE_TYPES
    excluded_paths: tuple[str, ...] = ()
    history_limit: int = 100
    file_bytes: int = 256 * 1024
    tree_limit: int = 10_000

    def excludes(self, path: bytes) -> bool:
        name = os.fsdecode(path)
        return any(fnmatchcase(name, pattern) for pattern in self.excluded_paths)


def registration(connection, name: str):
    row = connection.execute("SELECT * FROM repositories WHERE name = %s", (name,)).fetchone()
    if row is None:
        raise IndexingError(f"Repository {name!r} is not registered")
    return row


def register(database: Database, name: str, path: str, policy: Policy, *, connection=None) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise IndexingError("Use letters, numbers, dots, underscores, or hyphens in a repository name")
    if not policy.refs or len(set(policy.refs)) != len(policy.refs) or any(
        not ref.startswith(("refs/heads/", "refs/tags/")) for ref in policy.refs
    ):
        raise IndexingError("Register one or more distinct full branch or tag refs")
    if min(policy.history_limit, policy.file_bytes, policy.tree_limit) < 1:
        raise IndexingError("Indexing limits must be positive")
    if not policy.file_types or any(not suffix.startswith(".") for suffix in policy.file_types):
        raise IndexingError("File types must be extensions beginning with a dot")
    git = Repository(path)
    for ref in policy.refs:
        git.resolve_ref(ref)
    values = asdict(policy)
    for key in ("refs", "file_types", "excluded_paths"):
        values[key] = list(values[key])
    manager = database.connect() if connection is None else nullcontext(connection)
    with manager as connection:
        connection.execute(
            "INSERT INTO repositories (name, path, policy) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (name, str(git.path), Jsonb(values)),
        )
        row = registration(connection, name)
        if row["path"] != str(git.path) or row["policy"] != values:
            raise IndexingError(f"Repository {name!r} already has a different path or scope. Use a new registration name.")
        return row


def _plan(row: dict) -> dict:
    git = Repository(row["path"])
    resolved = {}
    missing = []
    for ref in row["policy"]["refs"]:
        try:
            resolved[ref] = git.resolve_ref(ref)
        except RepositoryError:
            missing.append(ref)
    return {"repository": row["name"], "revisions": resolved, "missing_refs": missing, "policy": row["policy"]}


def plan(database: Database, name: str) -> dict:
    with database.connect() as connection:
        return _plan(registration(connection, name))


def enqueue(database: Database, name: str, *, connection=None) -> dict:
    manager = database.connect() if connection is None else nullcontext(connection)
    with manager as connection:
        row = registration(connection, name)
        return connection.execute(
            "INSERT INTO ingestion_jobs (repository_id, plan) VALUES (%s, %s) RETURNING id, state, plan",
            (row["id"], Jsonb(_plan(row))),
        ).fetchone()


def job_status(database: Database, name: str, job_id: int) -> dict:
    with database.connect() as connection:
        row = connection.execute(
            """SELECT j.* FROM ingestion_jobs j JOIN repositories r ON r.id = j.repository_id
               WHERE r.name = %s AND j.id = %s""", (name, job_id),
        ).fetchone()
        if row is None:
            raise IndexingError(f"Job {job_id} is unavailable for repository {name!r}")
        return row


class Coverage:
    def __init__(self):
        self.counts = Counter()
        self.examples = defaultdict(list)
        self.by_commit = defaultdict(Counter)

    def record(self, reason: str, location: str) -> None:
        self.counts[reason] += 1
        commit = re.split(r"[:^]", location, maxsplit=1)[0]
        self.by_commit[commit][reason] += 1
        if len(self.examples[reason]) < 8:
            self.examples[reason].append(location)

    def describe(self) -> dict:
        return {"counts": dict(self.counts), "examples": dict(self.examples), "by_commit": dict(self.by_commit)}


def _display(path: bytes) -> str:
    return path.decode("utf-8", errors="backslashreplace")


def _index_trees(connection, git: Repository, snapshot: int, commits, policy: Policy, coverage: Coverage, previous):
    indexed_files = {}
    trees = {}
    source_cache = {}
    reused = 0
    file_types = tuple(policy.file_types)
    for commit in commits:
        entries = git.tree(commit)
        if len(entries) > policy.tree_limit:
            raise IndexingError(f"Tree {commit} exceeds the registered limit of {policy.tree_limit} entries")
        indexed = set()
        trees[commit] = {}
        indexed_files[commit] = indexed
        for entry in entries:
            path = os.fsencode(entry.path)
            location = f"{commit}:{_display(path)}"
            if policy.excludes(path):
                coverage.record("excluded_path", location)
                continue
            trees[commit][path] = entry.oid
            connection.execute("INSERT INTO tree_entries VALUES (%s, %s, %s, %s, %s, %s)", (
                snapshot, commit, path, entry.oid, entry.kind, entry.mode,
            ))
            if entry.kind != "blob" or not entry.mode.startswith("100") or not entry.path.lower().endswith(file_types):
                coverage.record("unsupported_file", location)
                continue
            if entry.oid not in source_cache:
                reason = None
                text = None
                prior = connection.execute("""INSERT INTO source_texts (snapshot_id, blob_oid, contents)
                    SELECT %s, blob_oid, contents FROM source_texts WHERE snapshot_id = %s AND blob_oid = %s
                    RETURNING contents""", (snapshot, previous, entry.oid)).fetchone() if previous is not None else None
                if prior is not None:
                    text = prior["contents"]
                    reused += 1
                    connection.execute("""INSERT INTO passages
                        (snapshot_id, blob_oid, start_line, end_line, contents, exact_terms)
                        SELECT %s, blob_oid, start_line, end_line, contents, exact_terms FROM passages
                        WHERE snapshot_id = %s AND blob_oid = %s""", (snapshot, previous, entry.oid))
                elif git.blob_size(entry.oid) > policy.file_bytes:
                    reason = "file_too_large"
                else:
                    payload = git.blob(entry.oid)
                    try:
                        text = payload.decode("utf-8")
                        if "\0" in text:
                            text, reason = None, "binary_file"
                    except UnicodeDecodeError:
                        reason = "unsupported_encoding"
                source_cache[entry.oid] = (text, reason)
                if text is not None and prior is None:
                    connection.execute("INSERT INTO source_texts VALUES (%s, %s, %s)", (snapshot, entry.oid, text))
                    with connection.cursor() as cursor:
                        cursor.executemany(
                            """INSERT INTO passages (snapshot_id, blob_oid, start_line, end_line, contents, exact_terms)
                               VALUES (%s, %s, %s, %s, %s, %s)""",
                            ((snapshot, entry.oid, *passage) for passage in passages(text)),
                        )
            text, reason = source_cache[entry.oid]
            if reason:
                coverage.record(reason, location)
                continue
            name = _display(path)
            kind, symbols, fallback = structure(name, text)
            if fallback:
                coverage.record(fallback, location)
            terms = sorted(set(exact_terms(name) + exact_terms(name.rsplit("/", 1)[-1])))
            connection.execute("INSERT INTO source_occurrences VALUES (%s, %s, %s, %s, %s, %s, %s)", (
                snapshot, commit, path, entry.oid, kind, Jsonb(symbols), terms,
            ))
            indexed.add(path)
    return trees, indexed_files, reused


def _index_changes(connection, git, snapshot, commits, trees, indexed_files, policy, coverage):
    object_counts = {commit: Counter(tree.values()) for commit, tree in trees.items()}
    for commit, record in commits.items():
        for number, parent in enumerate(record.parents or (None,), 1):
            available = parent is None or parent in commits
            connection.execute("INSERT INTO parent_comparisons VALUES (%s, %s, %s, %s, %s)", (
                snapshot, commit, number, parent, available,
            ))
            if not available:
                coverage.record("unindexed_parent", f"{commit}^{number} ({parent})")
                continue
            for change in git.changes(commit, parent):
                if any(policy.excludes(path) for path in (change.old_path, change.new_path) if path is not None):
                    coverage.record("excluded_change", f"{commit}^{number}")
                    continue
                uncertain = change.status == "R" and (
                    change.similarity != 100 or object_counts[parent][change.old_oid] > 1
                    or object_counts[commit][change.new_oid] > 1
                )
                change_id = connection.execute(
                    """INSERT INTO file_changes (snapshot_id, commit_oid, parent_number, status, old_path,
                         new_path, old_oid, new_oid, similarity, uncertain_rename)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                    (snapshot, commit, number, change.status, change.old_path, change.new_path,
                     change.old_oid, change.new_oid, change.similarity, uncertain),
                ).fetchone()["id"]
                if (change.old_path is not None and change.old_path not in indexed_files.get(parent, ())) or (
                    change.new_path is not None and change.new_path not in indexed_files[commit]
                ):
                    if change.hunks:
                        coverage.record("unindexed_change_text", f"{commit}^{number}")
                    continue
                with connection.cursor() as cursor:
                    cursor.executemany("INSERT INTO diff_hunks VALUES (%s, %s, %s, %s, %s, %s, %s)", (
                        (change_id, position, hunk.old_start, hunk.old_count, hunk.new_start, hunk.new_count, hunk.patch)
                        for position, hunk in enumerate(change.hunks, 1)
                    ))


def _check_index(connection, snapshot: int, expected_occurrences: int) -> None:
    check = connection.execute(
        """SELECT (SELECT count(*) FROM source_occurrences WHERE snapshot_id = %s) AS occurrences,
                  EXISTS (SELECT 1 FROM source_texts t WHERE t.snapshot_id = %s AND t.contents <> ''
                          AND NOT EXISTS (SELECT 1 FROM passages p
                                          WHERE (p.snapshot_id, p.blob_oid) = (t.snapshot_id, t.blob_oid))) AS incomplete""",
        (snapshot, snapshot),
    ).fetchone()
    if check["occurrences"] != expected_occurrences or check["incomplete"]:
        raise IndexingError("Staged source occurrences and passages failed the coverage check")


def _publish(connection, job: dict, repository: dict, deadline: float, object_limit_kib: int) -> dict:
    if missing := job["plan"].get("missing_refs"):
        raise IndexingError(f"Registered refs were unavailable when this job was queued: {', '.join(missing)}")
    if job["plan"]["policy"] != repository["policy"] or set(job["plan"]["revisions"]) != set(repository["policy"]["refs"]):
        raise IndexingError("The indexing plan is outside the registered repository scope")
    git = Repository(repository["path"], deadline=deadline)
    if git.object_storage_kib() > object_limit_kib:
        raise IndexingError(f"Repository Git objects exceed the worker limit of {object_limit_kib} KiB")
    policy = Policy(**repository["policy"])
    snapshot = job["id"]
    coverage = Coverage()
    revisions = {
        ref: git.inspect(oid, history_limit=policy.history_limit)
        for ref, oid in sorted(job["plan"]["revisions"].items())
    }
    commits = {commit.oid: commit for revision in revisions.values() for commit in revision.history}
    previous = connection.execute("""SELECT id FROM snapshots WHERE id = %s AND repository_id = %s
        AND source_index_version = %s""", (repository["published_snapshot"], repository["id"], SOURCE_INDEX_VERSION)).fetchone()
    connection.execute("""INSERT INTO snapshots (id, repository_id, coverage, source_index_version)
        VALUES (%s, %s, '{}'::jsonb, %s)""", (
        snapshot, repository["id"], SOURCE_INDEX_VERSION,
    ))
    with connection.cursor() as cursor:
        cursor.executemany("INSERT INTO commits VALUES (%s, %s, %s, %s)", (
            (snapshot, oid, list(record.parents), git.commit_message(oid)) for oid, record in commits.items()
        ))
    for ref, revision in revisions.items():
        connection.execute("INSERT INTO revision_refs VALUES (%s, %s, %s, %s, %s)", (
            snapshot, ref, revision.commit, revision.shallow, revision.history_truncated,
        ))
        with connection.cursor() as cursor:
            cursor.executemany("INSERT INTO revision_commits VALUES (%s, %s, %s, %s)", (
                (snapshot, ref, record.oid, position) for position, record in enumerate(revision.history)
            ))
    trees, indexed_files, reused = _index_trees(connection, git, snapshot, commits, policy, coverage,
                                               previous["id"] if previous else None)
    _index_changes(connection, git, snapshot, commits, trees, indexed_files, policy, coverage)
    occurrence_count = sum(map(len, indexed_files.values()))
    _check_index(connection, snapshot, occurrence_count)
    if monotonic() >= deadline:
        raise IndexingError("The index job exceeded its time limit")
    report = {
        "revisions": {ref: {"commit": revision.commit, "shallow": revision.shallow,
                            "truncated": revision.history_truncated, "commits": len(revision.history)}
                      for ref, revision in revisions.items()},
        "source_occurrences": occurrence_count,
        "reused_source_blobs": reused,
        **coverage.describe(),
    }
    connection.execute("UPDATE snapshots SET coverage = %s WHERE id = %s", (Jsonb(report), snapshot))
    connection.execute("UPDATE repositories SET published_snapshot = %s WHERE id = %s", (snapshot, repository["id"]))
    connection.execute(
        "UPDATE ingestion_jobs SET state = 'published', finished_at = now(), coverage = %s WHERE id = %s",
        (Jsonb(report), snapshot),
    )
    return report


def run_next(database: Database, *, job_seconds: int = 120, object_limit_kib: int = 512 * 1024) -> dict | None:
    """Process one job. The session lock serializes publication for its repository."""
    with database.connect() as connection:
        candidates = connection.execute(
            """SELECT min(j.id) AS id, j.repository_id FROM ingestion_jobs j
               WHERE state IN ('queued', 'running') GROUP BY j.repository_id ORDER BY min(j.id)"""
        ).fetchall()
        for candidate in candidates:
            repository_id = candidate["repository_id"]
            lock = connection.execute("SELECT pg_try_advisory_lock(%s) AS acquired", (repository_id,)).fetchone()
            if not lock["acquired"]:
                continue
            job = connection.execute(
                """UPDATE ingestion_jobs SET state = 'running', started_at = now()
                   WHERE id = %s AND state IN ('queued', 'running') RETURNING *""", (candidate["id"],),
            ).fetchone()
            if job is None:
                connection.execute("SELECT pg_advisory_unlock(%s)", (repository_id,))
                continue
            repository = connection.execute("SELECT * FROM repositories WHERE id = %s", (repository_id,)).fetchone()
            connection.commit()
            try:
                with connection.transaction():
                    connection.execute("SELECT set_config('statement_timeout', %s, true)", (f"{job_seconds}s",))
                    report = _publish(connection, job, repository, monotonic() + job_seconds, object_limit_kib)
            except (RepositoryError, IndexingError, psycopg.Error) as error:
                detail = f"PostgreSQL rejected the staged snapshot (SQLSTATE {error.sqlstate})" if isinstance(error, psycopg.Error) else str(error)
                report = {"missing_refs": job["plan"].get("missing_refs", [])}
                connection.execute(
                    "UPDATE ingestion_jobs SET state = 'failed', finished_at = now(), error = %s, coverage = %s WHERE id = %s",
                    (detail, Jsonb(report), job["id"]),
                )
                return {"id": job["id"], "state": "failed", "error": detail, "coverage": report}
            return {"id": job["id"], "state": "published", "coverage": report}
        return None
