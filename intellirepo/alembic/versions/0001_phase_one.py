"""Adopt the Phase 1 index schema, including installations made by index-init."""

from pathlib import Path

from alembic import op


revision = "0001_phase_one"
down_revision = None


def upgrade():
    connection = op.get_bind().connection.driver_connection
    legacy = connection.execute("SELECT to_regclass('schema_migrations')").fetchone()[0]
    applied = set()
    if legacy is not None:
        applied = {row[0] for row in connection.execute("SELECT name FROM schema_migrations")}
    migrations = Path(__file__).resolve().parents[2] / "migrations"
    for filename in ("001_git_history.sql", "002_source_passages.sql"):
        if filename not in applied:
            connection.execute((migrations / filename).read_text(encoding="utf-8"))
