"""Create and queue the purpose-built demo on a configured development instance."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from intellirepo.application import claim_registration
from intellirepo.database import Database
from intellirepo.ingestion import enqueue, register
from intellirepo.service_config import ServiceSettings

from .retry_history import create_repository


def main() -> None:
    settings = ServiceSettings.from_environment()
    owner = os.environ.get("INTELLIREPO_BOOTSTRAP_PRINCIPAL", "operator")
    if owner not in settings.operators:
        raise RuntimeError("The demo bootstrap principal must be a configured operator")
    entry = settings.catalog["retry"]
    if entry.classification != "demo":
        raise RuntimeError("The retry fixture needs a demo catalog entry")

    target = Path(entry.path)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as folder:
            generated = Path(folder) / "retry"
            create_repository(generated)
            generated.rename(target)

    database = Database(os.environ.get("INTELLIREPO_DSN", ""))
    database.migrate()
    with database.connect() as connection:
        initial = connection.execute("""
            INSERT INTO demo_initializations VALUES ('retry') ON CONFLICT DO NOTHING RETURNING name
        """).fetchone()
        if initial is None:
            return
        repo = register(database, "retry", str(target), entry.policy(), connection=connection)
        claim_registration(connection, repo["id"], owner)
        existing_job = connection.execute("""
            SELECT 1 FROM ingestion_jobs WHERE repository_id = %s AND state IN ('queued', 'running')
        """, (repo["id"],)).fetchone()
        if not existing_job and repo["published_snapshot"] is None:
            enqueue(database, "retry", connection=connection)


if __name__ == "__main__":
    main()
