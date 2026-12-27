"""PostgreSQL connections and ordered migrations for the local index."""

from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row


@dataclass(frozen=True)
class Database:
    dsn: str
    schema: str = "intellirepo"

    def connect(self):
        connection = psycopg.connect(self.dsn, row_factory=dict_row)
        try:
            connection.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(
                sql.Identifier(self.schema)
            ))
        except Exception:
            connection.close()
            raise
        return connection

    def migrate(self) -> None:
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s), 0)", (self.schema,))
            connection.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(
                sql.Identifier(self.schema)
            ))
            connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
            applied = {row["name"] for row in connection.execute("SELECT name FROM schema_migrations")}
            migrations = Path(__file__).with_name("migrations")
            for path in sorted(migrations.glob("*.sql")):
                if path.name not in applied:
                    connection.execute(path.read_text(encoding="utf-8"))
                    connection.execute("INSERT INTO schema_migrations VALUES (%s)", (path.name,))
