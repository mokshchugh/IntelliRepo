CREATE TABLE source_texts (
    snapshot_id bigint NOT NULL REFERENCES snapshots,
    blob_oid text NOT NULL,
    contents text NOT NULL,
    PRIMARY KEY (snapshot_id, blob_oid)
);

CREATE TABLE source_occurrences (
    snapshot_id bigint NOT NULL,
    commit_oid text NOT NULL,
    path bytea NOT NULL,
    blob_oid text NOT NULL,
    kind text NOT NULL,
    structure jsonb NOT NULL,
    path_terms text[] NOT NULL,
    PRIMARY KEY (snapshot_id, commit_oid, path),
    FOREIGN KEY (snapshot_id, commit_oid, path) REFERENCES tree_entries,
    FOREIGN KEY (snapshot_id, blob_oid) REFERENCES source_texts
);

CREATE INDEX source_occurrence_exact_path ON source_occurrences USING gin (path_terms);

CREATE TABLE passages (
    snapshot_id bigint NOT NULL,
    blob_oid text NOT NULL,
    start_line integer NOT NULL,
    end_line integer NOT NULL,
    contents text NOT NULL,
    exact_terms text[] NOT NULL,
    search_vector tsvector GENERATED ALWAYS AS (to_tsvector('english', contents)) STORED,
    PRIMARY KEY (snapshot_id, blob_oid, start_line),
    FOREIGN KEY (snapshot_id, blob_oid) REFERENCES source_texts,
    CHECK (start_line >= 1 AND end_line >= start_line)
);

CREATE INDEX passages_lexical ON passages USING gin (search_vector);
CREATE INDEX passages_exact_terms ON passages USING gin (exact_terms);
