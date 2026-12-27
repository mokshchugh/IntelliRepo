CREATE TABLE repositories (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,
    path text NOT NULL,
    policy jsonb NOT NULL,
    published_snapshot bigint
);

CREATE TABLE ingestion_jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    repository_id bigint NOT NULL REFERENCES repositories,
    plan jsonb NOT NULL,
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'published', 'failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    coverage jsonb,
    error text
);

CREATE TABLE snapshots (
    id bigint PRIMARY KEY REFERENCES ingestion_jobs,
    repository_id bigint NOT NULL REFERENCES repositories,
    coverage jsonb NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (repository_id, id)
);

ALTER TABLE repositories ADD FOREIGN KEY (id, published_snapshot) REFERENCES snapshots (repository_id, id);

CREATE TABLE commits (
    snapshot_id bigint NOT NULL REFERENCES snapshots,
    oid text NOT NULL,
    parents text[] NOT NULL,
    message bytea NOT NULL,
    PRIMARY KEY (snapshot_id, oid)
);

CREATE TABLE revision_refs (
    snapshot_id bigint NOT NULL,
    name text NOT NULL,
    oid text NOT NULL,
    shallow boolean NOT NULL,
    truncated boolean NOT NULL,
    PRIMARY KEY (snapshot_id, name),
    FOREIGN KEY (snapshot_id, oid) REFERENCES commits
);

CREATE TABLE revision_commits (
    snapshot_id bigint NOT NULL,
    ref text NOT NULL,
    oid text NOT NULL,
    position integer NOT NULL,
    PRIMARY KEY (snapshot_id, ref, oid),
    FOREIGN KEY (snapshot_id, ref) REFERENCES revision_refs,
    FOREIGN KEY (snapshot_id, oid) REFERENCES commits
);

CREATE TABLE tree_entries (
    snapshot_id bigint NOT NULL,
    commit_oid text NOT NULL,
    path bytea NOT NULL,
    object_oid text NOT NULL,
    kind text NOT NULL,
    mode text NOT NULL,
    PRIMARY KEY (snapshot_id, commit_oid, path),
    FOREIGN KEY (snapshot_id, commit_oid) REFERENCES commits
);

CREATE TABLE parent_comparisons (
    snapshot_id bigint NOT NULL,
    commit_oid text NOT NULL,
    parent_number integer NOT NULL CHECK (parent_number >= 1),
    parent_oid text,
    available boolean NOT NULL,
    PRIMARY KEY (snapshot_id, commit_oid, parent_number),
    FOREIGN KEY (snapshot_id, commit_oid) REFERENCES commits
);

CREATE TABLE file_changes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    snapshot_id bigint NOT NULL,
    commit_oid text NOT NULL,
    parent_number integer NOT NULL,
    status text NOT NULL,
    old_path bytea,
    new_path bytea,
    old_oid text,
    new_oid text,
    similarity integer,
    uncertain_rename boolean NOT NULL,
    FOREIGN KEY (snapshot_id, commit_oid, parent_number) REFERENCES parent_comparisons
);

CREATE INDEX file_changes_comparison ON file_changes (snapshot_id, commit_oid, parent_number);

CREATE TABLE diff_hunks (
    change_id bigint NOT NULL REFERENCES file_changes,
    position integer NOT NULL,
    old_start integer NOT NULL,
    old_count integer NOT NULL,
    new_start integer NOT NULL,
    new_count integer NOT NULL,
    patch bytea NOT NULL,
    PRIMARY KEY (change_id, position)
);
