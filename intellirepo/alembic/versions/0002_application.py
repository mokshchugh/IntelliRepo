"""Add the application access, saved answers, and quota records."""

from alembic import op


revision = "0002_application"
down_revision = "0001_phase_one"


def upgrade():
    connection = op.get_bind().connection.driver_connection
    connection.execute("""
        CREATE TABLE repository_grants (
            repository_id bigint NOT NULL REFERENCES repositories ON DELETE CASCADE,
            principal text NOT NULL,
            can_manage boolean NOT NULL DEFAULT false,
            PRIMARY KEY (repository_id, principal)
        );
        CREATE INDEX repository_grants_principal ON repository_grants (principal);

        CREATE TABLE saved_answers (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            repository_id bigint NOT NULL REFERENCES repositories ON DELETE CASCADE,
            snapshot_id bigint NOT NULL,
            principal text NOT NULL,
            question text NOT NULL,
            result jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (repository_id, snapshot_id)
                REFERENCES snapshots (repository_id, id) ON DELETE CASCADE
        );
        CREATE INDEX saved_answers_owner ON saved_answers (repository_id, principal, id DESC);

        CREATE TABLE request_quotas (
            principal text PRIMARY KEY,
            minute bigint NOT NULL,
            requests integer NOT NULL
        );

        CREATE TABLE demo_initializations (name text PRIMARY KEY);

        ALTER TABLE snapshots ADD COLUMN source_index_version text;
    """)
