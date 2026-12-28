"""Create the manifesto's retry example as a local Git repository."""

import argparse
import os
from pathlib import Path
import subprocess


CLIENT = '''def should_retry(method: str, timed_out: bool, attempt: int) -> bool:
    """Allow at most one retry after a timeout."""
    return timed_out and attempt == 1
'''

TEST = '''from client import should_retry


def test_post_after_timeout():
    assert should_retry("POST", timed_out=True, attempt=1)
'''


def create_repository(path: Path, *, include_decoy: bool = False) -> None:
    path.mkdir()
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    environment.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_NAME="IntelliRepo Demo",
        GIT_AUTHOR_EMAIL="demo@example.invalid",
        GIT_COMMITTER_NAME="IntelliRepo Demo",
        GIT_COMMITTER_EMAIL="demo@example.invalid",
    )

    def git(*args: str, day: int = 1) -> None:
        timestamp = f"2026-01-{day:02d}T12:00:00+00:00"
        subprocess.run(
            ["git", "-c", "core.autocrlf=false", "-C", str(path), *args],
            env={**environment, "GIT_AUTHOR_DATE": timestamp, "GIT_COMMITTER_DATE": timestamp},
            stdout=subprocess.DEVNULL,
            check=True,
        )

    git("init", "--quiet", "--initial-branch=main", "--object-format=sha1", "--template=")
    (path / "client.py").write_text(CLIENT, encoding="utf-8", newline="\n")
    (path / "test_client.py").write_text(TEST, encoding="utf-8", newline="\n")
    git("add", "--", "client.py", "test_client.py")
    git("commit", "--quiet", "-m", "Retry timed-out requests once")
    git("tag", "v1.0")

    git("switch", "--quiet", "-c", "retry-policy")
    restricted = CLIENT.replace("attempt == 1", 'attempt == 1 and method in {"GET", "HEAD"}')
    (path / "client.py").write_text(restricted, encoding="utf-8", newline="\n")
    (path / "test_client.py").write_text(
        TEST.replace("assert should_retry", "assert not should_retry"), encoding="utf-8", newline="\n"
    )
    git("commit", "--quiet", "-am", "Restrict timeout retries to GET and HEAD", day=2)

    git("switch", "--quiet", "main")
    git("merge", "--quiet", "--no-ff", "-m", "Merge retry policy", "retry-policy", day=3)

    (path / "transport").mkdir()
    git("mv", "client.py", "transport/client.py")
    (path / "test_client.py").write_text(
        TEST.replace("from client", "from transport.client").replace(
            "assert should_retry", "assert not should_retry"
        ),
        encoding="utf-8",
        newline="\n",
    )
    (path / "docs").mkdir()
    (path / "docs" / "retries.md").write_text(
        "# Timeout retries\n\nRetrying a POST after a timeout could create a duplicate order.\n",
        encoding="utf-8",
        newline="\n",
    )
    git("add", "--", "docs/retries.md", "test_client.py")
    git("commit", "--quiet", "-m", "Move the client and record the retry rationale", day=4)
    git("tag", "v1.1")

    (path / "transport" / "client.py").write_text(CLIENT, encoding="utf-8", newline="\n")
    (path / "test_client.py").write_text(
        TEST.replace("from client", "from transport.client"), encoding="utf-8", newline="\n"
    )
    git("commit", "--quiet", "-am", "Restore timeout retries for POST", day=5)

    if include_decoy:
        # The benchmark indexes a misleading subject and a second matching symbol
        # outside main's ancestry. Preserve all five original fixture commits.
        git("switch", "--quiet", "-c", "unrelated", "v1.0")
        (path / "unrelated.py").write_text(
            'def should_retry(method, timed_out, attempt):\n    return False\n', encoding="utf-8", newline="\n"
        )
        git("add", "unrelated.py")
        git("commit", "--quiet", "-m", "Disable all POST retries on main", day=6)
        git("switch", "--quiet", "main")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="New directory for the sample repository")
    create_repository(parser.parse_args().path)
