"""Build immutable semantic corpora from an existing published Git snapshot."""

from collections import Counter
from dataclasses import dataclass
import hashlib
from itertools import islice
from time import monotonic

from psycopg.types.json import Jsonb

from .database import Database
from .evidence import change_description, display_path
from .ingestion import IndexingError, registration
from .parsing import exact_terms, lines
from .retrieval_config import Embedder, EmbeddingProfile, INDEX_VERSION, vector_literals


@dataclass(frozen=True)
class Entry:
    corpus: str
    commit: str
    path: bytes
    contents: str
    search_text: str
    path_terms: list[str]
    blob: str | None = None
    source_kind: str | None = None
    start: int | None = None
    end: int | None = None
    change: int | None = None
    hunk: int | None = None
    parent: str | None = None


def structured_passages(text: str, structure: list[dict], kind: str):
    source = lines(text)
    count = len(source)
    valid = sorted({(node["start"], node["end"]) for node in structure if 1 <= node["start"] <= node["end"] <= count})
    if kind in {"documentation", "configuration"} and valid:
        boundaries = sorted({1, *(start for start, _ in valid), count + 1})
        blocks = [(start, end - 1) for start, end in zip(boundaries, boundaries[1:])]
    else:
        blocks = []
        cursor = 1
        for start, end in valid:
            if start > cursor:
                blocks.append((cursor, start - 1))
            blocks.append((start, end))
            cursor = max(cursor, end + 1)
        if cursor <= count:
            blocks.append((cursor, count))

    spans = set()
    for start, end in blocks:
        for offset in range(start, end + 1, 20):
            finish = min(offset + 23, end)
            spans.add((offset, finish))
            if finish == end:
                break
    for start, end in sorted(spans):
        yield start, end, "\n".join(source[start - 1:end])


def index_key(profile: EmbeddingProfile) -> str:
    return f"{INDEX_VERSION}:{profile.key}"


def find_index(connection, repository_id: int, snapshot: int, profile: EmbeddingProfile):
    return connection.execute("""
        SELECT id, snapshot_id, profile, statistics
        FROM retrieval_indexes WHERE repository_id = %s AND snapshot_id = %s AND profile_key = %s
    """, (repository_id, snapshot, index_key(profile))).fetchone()


def _ensure_vectors(database: Database):
    # Keep the Git index and R0 usable on PostgreSQL installations without pgvector.
    with database.connect() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(hashtext('intellirepo vector extension'), 0)")
        if connection.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'").fetchone() is None:
            raise IndexingError("Install the pgvector extension on PostgreSQL before building a semantic index")
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        installed = connection.execute("""
            SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
            WHERE e.extname = 'vector'
        """).fetchone()
        if installed["nspname"] != "public":
            raise IndexingError("IntelliRepo expects pgvector in the public schema")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS retrieval_vectors (
                embedding_id bigint PRIMARY KEY REFERENCES retrieval_embeddings ON DELETE CASCADE,
                embedding public.vector NOT NULL
            )
        """)


def _entries(connection, snapshot):
    with connection.cursor(name="fixed_retrieval_entries") as cursor:
        cursor.execute("""
            SELECT o.commit_oid, o.path, o.kind, o.path_terms, o.blob_oid, p.start_line, p.end_line, p.contents
            FROM source_occurrences o JOIN passages p USING (snapshot_id, blob_oid)
            WHERE o.snapshot_id = %s ORDER BY o.commit_oid, o.path, p.start_line
        """, (snapshot,))
        for row in cursor:
            yield Entry("fixed", row["commit_oid"], row["path"], row["contents"], row["contents"], row["path_terms"],
                        row["blob_oid"], row["kind"], row["start_line"], row["end_line"])

    with connection.cursor(name="structured_retrieval_entries") as cursor:
        cursor.execute("""
            SELECT o.commit_oid, o.path, o.kind, o.path_terms, o.blob_oid, o.structure, t.contents
            FROM source_occurrences o JOIN source_texts t USING (snapshot_id, blob_oid)
            WHERE o.snapshot_id = %s ORDER BY o.commit_oid, o.path
        """, (snapshot,))
        for row in cursor:
            for start, end, text in structured_passages(row["contents"], row["structure"], row["kind"]):
                yield Entry("structured", row["commit_oid"], row["path"], text, text, row["path_terms"],
                            row["blob_oid"], row["kind"], start, end)

    with connection.cursor(name="change_retrieval_entries") as cursor:
        cursor.execute("""
            SELECT c.*, d.parent_oid, h.position, h.patch
            FROM file_changes c JOIN parent_comparisons d USING (snapshot_id, commit_oid, parent_number)
            LEFT JOIN diff_hunks h ON h.change_id = c.id
            WHERE c.snapshot_id = %s AND d.available AND d.parent_oid IS NOT NULL
            ORDER BY c.commit_oid, c.parent_number, c.old_path, c.new_path, h.position
        """, (snapshot,))
        for row in cursor:
            title = change_description(row)
            contents = display_path(row["patch"]) if row["patch"] is not None else title
            terms = set()
            for path in (display_path(row["old_path"]), display_path(row["new_path"])):
                if path is not None:
                    terms.update(exact_terms(path) + exact_terms(path.rsplit("/", 1)[-1]))
            yield Entry("change", row["commit_oid"], row["new_path"] or row["old_path"], contents,
                        f"{title}\n{contents}" if contents != title else title, sorted(terms),
                        change=row["id"], hunk=row["position"], parent=row["parent_oid"])


def _embed_batch(connection, repository_id, embedder, batch, cached, statistics):
    profile = embedder.profile
    pending = {}
    keys = []
    for entry in batch:
        model_input = profile.document(entry.search_text)
        key = hashlib.sha256(model_input.encode()).hexdigest()
        keys.append(key)
        if key not in cached and key not in pending:
            row = connection.execute("""
                SELECT e.id, e.model_input FROM retrieval_embeddings e
                JOIN retrieval_vectors v ON v.embedding_id = e.id
                WHERE e.repository_id = %s AND e.profile_key = %s AND e.input_key = %s
            """, (repository_id, profile.key, key)).fetchone()
            if row is None:
                pending[key] = model_input
            elif row["model_input"] != model_input:
                raise IndexingError("The stored embedding input does not match its cache key")
            else:
                cached[key] = row["id"]
                statistics["reused_embeddings"] += 1

    if pending:
        vectors = vector_literals(embedder, list(pending.values()))
        for (key, model_input), vector in zip(pending.items(), vectors):
            stored = connection.execute("""
                INSERT INTO retrieval_embeddings (repository_id, profile_key, input_key, model_input)
                VALUES (%s, %s, %s, %s) RETURNING id
            """, (repository_id, profile.key, key, model_input)).fetchone()["id"]
            connection.execute("INSERT INTO retrieval_vectors VALUES (%s, %s::public.vector)", (stored, vector))
            cached[key] = stored
            statistics["computed_embeddings"] += 1
    return [cached[key] for key in keys]


def build_index(database: Database, name: str, embedder: Embedder, *, snapshot: int | None = None,
                entry_limit: int = 100_000, timeout: int = 600) -> dict:
    if min(entry_limit, timeout) < 1:
        raise IndexingError("Retrieval index build limits must be positive")
    _ensure_vectors(database)
    with database.connect() as connection:
        original = registration(connection, name)
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (original["id"],))
        repository = registration(connection, name)
        if repository["id"] != original["id"]:
            raise IndexingError("The repository registration changed during index preparation")
        snapshot = snapshot if snapshot is not None else repository["published_snapshot"]
        if connection.execute("SELECT 1 FROM snapshots WHERE id = %s AND repository_id = %s",
                              (snapshot, repository["id"])).fetchone() is None:
            raise IndexingError("Publish a matching Git snapshot before building retrieval indexes")
        existing = find_index(connection, repository["id"], snapshot, embedder.profile)
        if existing:
            return {**existing, "existing": True}

        connection.execute("SELECT set_config('statement_timeout', %s, true)", (f"{timeout}s",))
        started = monotonic()
        profile = {"embedding": embedder.profile.metadata(), "index_version": INDEX_VERSION,
                   "distance": "exact_cosine"}
        index = connection.execute("""
            INSERT INTO retrieval_indexes (repository_id, snapshot_id, profile_key, profile)
            VALUES (%s, %s, %s, %s) RETURNING id
        """, (repository["id"], snapshot, index_key(embedder.profile), Jsonb(profile))).fetchone()["id"]
        counts = Counter()
        statistics = {"computed_embeddings": 0, "reused_embeddings": 0}
        cached = {}
        entries = _entries(connection, snapshot)
        try:
            while batch := list(islice(entries, 16)):
                if monotonic() - started >= timeout or sum(counts.values()) + len(batch) > entry_limit:
                    raise IndexingError("The retrieval index exceeded its time or entry limit")
                vectors = _embed_batch(connection, repository["id"], embedder, batch, cached, statistics)
                with connection.cursor() as cursor:
                    cursor.executemany("""
                        INSERT INTO retrieval_entries
                            (index_id, embedding_id, corpus, commit_oid, path, blob_oid, source_kind,
                             start_line, end_line, change_id, hunk, parent_oid, contents, search_text, exact_terms, path_terms)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """, [(index, vector, entry.corpus, entry.commit, entry.path, entry.blob, entry.source_kind,
                           entry.start, entry.end, entry.change, entry.hunk, entry.parent, entry.contents,
                           entry.search_text, exact_terms(entry.search_text), entry.path_terms)
                          for entry, vector in zip(batch, vectors)])
                counts.update(entry.corpus for entry in batch)
        finally:
            entries.close()
        if monotonic() - started >= timeout:
            raise IndexingError("The retrieval index exceeded its time limit")
        statistics.update(entries=dict(sorted(counts.items())), elapsed_ms=round((monotonic() - started) * 1000, 3))
        connection.execute("UPDATE retrieval_indexes SET statistics = %s WHERE id = %s",
                           (Jsonb(statistics), index))
        return {"id": index, "snapshot_id": snapshot, "profile": profile, "statistics": statistics, "existing": False}
