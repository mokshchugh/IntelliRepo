"""Command-line entry point for local repository inspection."""

import argparse
from dataclasses import asdict
import json
import sys

from .git import Repository, RepositoryError
from .index_cli import add_commands, run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    inspect = commands.add_parser("inspect", help="List a revision's files and reachable history")
    inspect.add_argument("repository")
    inspect.add_argument("revision")
    inspect.add_argument("--history-limit", type=int, default=100)

    diff = commands.add_parser("diff", help="Show a commit's patch against a selected parent")
    diff.add_argument("repository")
    diff.add_argument("revision")
    diff.add_argument("--parent", type=int, default=1, help="Parent number, starting at 1")

    source = commands.add_parser("source", help="Read a file at a committed revision")
    source.add_argument("repository")
    source.add_argument("revision")
    source.add_argument("path")

    add_commands(commands)
    arguments = parser.parse_args()
    try:
        if arguments.command not in {"inspect", "diff", "source"}:
            return run(arguments)
        repository = Repository(arguments.repository)
        if arguments.command == "inspect":
            index = repository.inspect(arguments.revision, history_limit=arguments.history_limit)
            print(json.dumps(asdict(index), indent=2))
        elif arguments.command == "diff":
            diff = repository.parent_diff(arguments.revision, parent_number=arguments.parent)
            print(f"commit {diff.commit}\nparent {diff.parent or '(root)'}", flush=True)
            sys.stdout.buffer.write(diff.patch)
        else:
            sys.stdout.buffer.write(repository.read_blob(arguments.revision, arguments.path))
    except RepositoryError as error:
        print(f"intellirepo: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
