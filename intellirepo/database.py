"""SQLAlchemy connection ownership with PostgreSQL-native index queries."""

from contextlib import contextmanager
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from alembic import command
from alembic.config import Config
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool


@dataclass(frozen=True)
class Database:
    dsn: str
    schema: str = "intellirepo"

    @cached_property
    def engine(self):
        # Each worker's advisory lock belongs to its physical connection.
        return create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(self.dsn), poolclass=NullPool)

    @contextmanager
    def connect(self):
        lease = self.engine.raw_connection()
        connection = lease.driver_connection
        connection.row_factory = dict_row
        try:
            connection.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(
                sql.Identifier(self.schema)
            ))
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            lease.close()

    def migrate(self) -> None:
        with self.engine.begin() as bind:
            connection = bind.connection.driver_connection
            connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s), 0)", (self.schema,))
            connection.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(
                sql.Identifier(self.schema)
            ))
            connection.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(self.schema)))
            config = Config()
            config.set_main_option("script_location", str(Path(__file__).with_name("alembic")))
            config.attributes["connection"] = bind
            command.upgrade(config, "head")
