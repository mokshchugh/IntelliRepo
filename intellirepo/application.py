"""Repository grants, saved answers, quotas, and repository removal."""

from psycopg import sql
from psycopg.types.json import Jsonb

from .ingestion import IndexingError


def access(connection, name: str, principal: str, *, manage: bool = False, exclusive: bool = False) -> dict:
    lock = sql.SQL("FOR UPDATE") if exclusive else sql.SQL("FOR SHARE")
    row = connection.execute(sql.SQL("""
        SELECT id, name, path, policy, published_snapshot FROM repositories WHERE name = %s {}
    """).format(lock), (name,)).fetchone()
    if row is None:
        raise IndexingError("Repository is unavailable for this account")
    # Read grants after acquiring the repository lock, even if it had to wait for a revocation.
    grant = connection.execute("""SELECT can_manage FROM repository_grants
        WHERE repository_id = %s AND principal = %s AND (can_manage OR NOT %s)""",
        (row["id"], principal, manage)).fetchone()
    if grant is None:
        raise IndexingError("Repository is unavailable for this account")
    return {**row, **grant}


def list_repositories(connection, principal: str) -> list[dict]:
    return connection.execute("""
        SELECT r.name, r.path, r.policy, r.published_snapshot, g.can_manage
        FROM repositories r JOIN repository_grants g ON r.id = g.repository_id
        WHERE g.principal = %s ORDER BY r.name
    """, (principal,)).fetchall()


def set_grant(connection, repository_id: int, principal: str, manage: bool) -> None:
    connection.execute("""
        INSERT INTO repository_grants (repository_id, principal, can_manage) VALUES (%s, %s, %s)
        ON CONFLICT (repository_id, principal) DO UPDATE SET can_manage = EXCLUDED.can_manage
    """, (repository_id, principal, manage))


def claim_registration(connection, repository_id: int, principal: str) -> bool:
    """Set the initial manager or confirm an existing manager's access."""
    connection.execute("SELECT id FROM repositories WHERE id = %s FOR UPDATE", (repository_id,))
    grants = connection.execute("SELECT principal, can_manage FROM repository_grants WHERE repository_id = %s",
                                (repository_id,)).fetchall()
    if grants:
        return any(grant["principal"] == principal and grant["can_manage"] for grant in grants)
    set_grant(connection, repository_id, principal, True)
    return True


def revoke(connection, repository_id: int, principal: str) -> None:
    connection.execute("DELETE FROM repository_grants WHERE repository_id = %s AND principal = %s",
                       (repository_id, principal))


def consume_quota(connection, principal: str, limit: int) -> bool:
    return connection.execute("""
        WITH counter AS (SELECT floor(extract(epoch FROM clock_timestamp()) / 60)::bigint AS minute)
        INSERT INTO request_quotas AS quota (principal, minute, requests)
        SELECT %s, counter.minute, 1 FROM counter
        ON CONFLICT (principal) DO UPDATE
        SET minute = EXCLUDED.minute,
            requests = CASE WHEN quota.minute < EXCLUDED.minute THEN 1 ELSE quota.requests + 1 END
        WHERE quota.minute < EXCLUDED.minute OR quota.requests < %s
        RETURNING requests
    """, (principal, limit)).fetchone() is not None


def save_answer(connection, repository_id: int, principal: str, question: str, result: dict) -> int:
    return connection.execute("""
        INSERT INTO saved_answers (repository_id, snapshot_id, principal, question, result)
        VALUES (%s, %s, %s, %s, %s) RETURNING id
    """, (repository_id, result["snapshot"], principal, question, Jsonb(result))).fetchone()["id"]


def saved_answer(connection, repository_id: int, principal: str, answer_id: int) -> dict:
    row = connection.execute("""
        SELECT id, question, result, created_at FROM saved_answers
        WHERE repository_id = %s AND principal = %s AND id = %s
    """, (repository_id, principal, answer_id)).fetchone()
    if row is None:
        raise IndexingError("Saved answer is unavailable for this account")
    return row


def disconnect(connection, repository_id: int) -> None:
    """Remove a disconnected repository and all indexed generations in one transaction."""
    connection.execute("UPDATE repositories SET published_snapshot = NULL WHERE id = %s", (repository_id,))
    connection.execute("""
        DELETE FROM diff_hunks h USING file_changes c, snapshots s
        WHERE h.change_id = c.id AND c.snapshot_id = s.id AND s.repository_id = %s
    """, (repository_id,))
    for table in ("file_changes", "parent_comparisons", "revision_commits", "revision_refs", "source_occurrences",
                  "passages", "source_texts", "tree_entries", "commits"):
        connection.execute(sql.SQL("""
            DELETE FROM {} AS entry USING snapshots s
            WHERE entry.snapshot_id = s.id AND s.repository_id = %s
        """).format(sql.Identifier(table)), (repository_id,))
    connection.execute("DELETE FROM snapshots WHERE repository_id = %s", (repository_id,))
    connection.execute("DELETE FROM ingestion_jobs WHERE repository_id = %s", (repository_id,))
    connection.execute("DELETE FROM repositories WHERE id = %s", (repository_id,))
