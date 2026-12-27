"""Register versioned retrieval indexes and repository-local embedding keys."""

from alembic import op


revision = "0003_retrieval_indexes"
down_revision = "0002_application"


def upgrade():
    connection = op.get_bind().connection.driver_connection
    connection.execute("""
        CREATE TABLE retrieval_indexes (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            repository_id bigint NOT NULL REFERENCES repositories ON DELETE CASCADE,
            snapshot_id bigint NOT NULL,
            profile_key text NOT NULL,
            profile jsonb NOT NULL,
            statistics jsonb NOT NULL DEFAULT '{}'::jsonb,
            FOREIGN KEY (repository_id, snapshot_id)
                REFERENCES snapshots (repository_id, id) ON DELETE CASCADE,
            UNIQUE (snapshot_id, profile_key)
        );

        CREATE TABLE retrieval_embeddings (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            repository_id bigint NOT NULL REFERENCES repositories ON DELETE CASCADE,
            profile_key text NOT NULL,
            input_key text NOT NULL,
            model_input text NOT NULL,
            UNIQUE (repository_id, profile_key, input_key)
        );

        CREATE TABLE retrieval_entries (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            index_id bigint NOT NULL REFERENCES retrieval_indexes ON DELETE CASCADE,
            embedding_id bigint NOT NULL REFERENCES retrieval_embeddings ON DELETE CASCADE,
            corpus text NOT NULL CHECK (corpus IN ('fixed', 'structured', 'change')),
            commit_oid text NOT NULL,
            path bytea NOT NULL,
            blob_oid text,
            source_kind text,
            start_line integer,
            end_line integer,
            change_id bigint REFERENCES file_changes ON DELETE CASCADE,
            hunk integer,
            parent_oid text,
            contents text NOT NULL,
            search_text text NOT NULL,
            exact_terms text[] NOT NULL,
            path_terms text[] NOT NULL,
            search_vector tsvector GENERATED ALWAYS AS (to_tsvector('english', search_text)) STORED,
            CHECK ((corpus = 'change' AND change_id IS NOT NULL AND parent_oid IS NOT NULL)
                OR (corpus <> 'change' AND blob_oid IS NOT NULL AND start_line >= 1 AND end_line >= start_line))
        );

        CREATE INDEX retrieval_entries_scope ON retrieval_entries (index_id, corpus, commit_oid);
        CREATE INDEX retrieval_entries_embedding ON retrieval_entries (embedding_id);
        CREATE INDEX retrieval_entries_change ON retrieval_entries (change_id);
    """)
