"""Read committed trees and history from a local Git repository."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
from time import monotonic


class RepositoryError(Exception):
    """A requested repository, revision, or object could not be read."""


@dataclass(frozen=True)
class Commit:
    oid: str
    parents: tuple[str, ...]


@dataclass(frozen=True)
class TreeEntry:
    path: str
    oid: str
    kind: str
    mode: str


@dataclass(frozen=True)
class RevisionIndex:
    requested_revision: str
    commit: str
    shallow: bool
    history_truncated: bool
    history: tuple[Commit, ...]
    files: tuple[TreeEntry, ...]


@dataclass(frozen=True)
class ParentDiff:
    commit: str
    parent: str | None
    patch: bytes


@dataclass(frozen=True)
class DiffHunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    patch: bytes


@dataclass(frozen=True)
class FileChange:
    status: str
    old_path: bytes | None
    new_path: bytes | None
    old_oid: str | None
    new_oid: str | None
    similarity: int | None
    hunks: tuple[DiffHunk, ...]


HUNK_HEADER = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


class Repository:
    """An explicitly selected working tree or bare repository."""

    def __init__(self, path: str | Path, *, deadline: float | None = None):
        self.path = Path(path).resolve()
        self._deadline = deadline
        self._env = {
            key: value for key, value in os.environ.items() if not key.startswith("GIT_")
        }
        self._env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_GRAFT_FILE=os.devnull,
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_NO_LAZY_FETCH="1",
            GIT_OPTIONAL_LOCKS="0",
            LC_ALL="C",
        )
        bare = self._read("rev-parse", "--is-bare-repository") == b"true\n"
        root_option = "--absolute-git-dir" if bare else "--show-toplevel"
        root = Path(os.fsdecode(self._read("rev-parse", root_option).removesuffix(b"\n")))
        if root.resolve() != self.path:
            raise RepositoryError(f"Select the repository root at {root}")

    def _read(self, *args: str) -> bytes:
        timeout = 30 if self._deadline is None else min(30, self._deadline - monotonic())
        if timeout <= 0:
            raise RepositoryError("The index job exceeded its time limit")
        try:
            result = subprocess.run(
                [
                    "git", "--no-pager", "-c", "protocol.allow=never",
                    "-c", "core.warnAmbiguousRefs=true", "-C", str(self.path), *args,
                ],
                env=self._env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise RepositoryError("Git read exceeded 30 seconds" if timeout == 30 else
                                  "The index job exceeded its time limit") from error
        except OSError as error:
            raise RepositoryError(f"Could not run Git: {error}") from error
        if result.returncode or b"is ambiguous" in result.stderr:
            detail = result.stderr.decode(errors="replace").strip()
            raise RepositoryError(detail or f"Git exited with status {result.returncode}")
        return result.stdout

    def resolve(self, revision: str) -> str:
        if not revision or "\0" in revision:
            raise RepositoryError("A Git revision is required")
        try:
            return self._read(
                "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"
            ).decode("ascii").strip()
        except RepositoryError as error:
            raise RepositoryError(f"Could not resolve revision {revision!r}: {error}") from error

    def resolve_ref(self, ref: str) -> str:
        self._read("check-ref-format", ref)
        oid = self._read("show-ref", "--verify", "--hash", "--", ref).decode("ascii").strip()
        return self.resolve(oid)

    def _parents(self, commit: str) -> tuple[str, ...]:
        header = self._read("cat-file", "commit", commit).split(b"\n\n", 1)[0]
        return tuple(
            line.removeprefix(b"parent ").decode("ascii")
            for line in header.split(b"\n")
            if line.startswith(b"parent ")
        )

    def _history(self, commit: str, count: int, *, shallow: bool) -> tuple[Commit, ...]:
        records = self._read(
            "log", "--no-show-signature", "--no-notes", "-z", "--format=%H %P",
            "--topo-order", f"--max-count={count}", commit, "--",
        )
        history = []
        for record in records.rstrip(b"\0").split(b"\0"):
            oid, *parents = record.decode("ascii").split()
            # Git's traversal omits the edges at a shallow boundary, even in %P.
            parent_ids = self._parents(oid) if shallow and not parents else tuple(parents)
            history.append(Commit(oid, parent_ids))
        return tuple(history)

    def _tree(self, commit: str) -> tuple[TreeEntry, ...]:
        records = self._read("ls-tree", "--full-tree", "-r", "-z", commit)
        entries = []
        for record in records.split(b"\0")[:-1]:
            metadata, path = record.split(b"\t", 1)
            mode, kind, oid = metadata.decode("ascii").split()
            entries.append(TreeEntry(os.fsdecode(path), oid, kind, mode))
        return tuple(entries)

    def inspect(self, revision: str, *, history_limit: int = 100) -> RevisionIndex:
        if history_limit < 1:
            raise RepositoryError("History limit must be positive")
        commit = self.resolve(revision)
        shallow = self._read("rev-parse", "--is-shallow-repository") == b"true\n"
        history = self._history(commit, history_limit + 1, shallow=shallow)
        return RevisionIndex(
            requested_revision=revision,
            commit=commit,
            shallow=shallow,
            history_truncated=len(history) > history_limit,
            history=history[:history_limit],
            files=self._tree(commit),
        )

    def read_blob(self, revision: str, path: str) -> bytes:
        if "\0" in path or any(part in ("", ".", "..") for part in path.split("/")):
            raise RepositoryError("Provide a repository-relative file path")
        commit = self.resolve(revision)
        return self._read("cat-file", "blob", f"{commit}:{path}")

    def blob_size(self, oid: str) -> int:
        return int(self._read("cat-file", "-s", "--", oid))

    def object_storage_kib(self) -> int:
        sizes = dict(line.split(b": ", 1) for line in self._read("count-objects", "-v").splitlines() if b": " in line)
        return sum(int(sizes.get(key, b"0")) for key in (b"size", b"size-pack", b"size-garbage"))

    def blob(self, oid: str) -> bytes:
        return self._read("cat-file", "blob", oid)

    def commit_message(self, commit: str) -> bytes:
        return self._read("cat-file", "commit", commit).partition(b"\n\n")[2]

    def tree(self, revision: str) -> tuple[TreeEntry, ...]:
        return self._tree(self.resolve(revision))

    def _parent(self, revision: str, parent_number: int) -> tuple[str, str | None]:
        if parent_number < 1:
            raise RepositoryError("Parent number must be positive")
        commit = self.resolve(revision)
        parents = self._parents(commit)
        if parent_number > max(1, len(parents)):
            raise RepositoryError(f"Commit {commit} has {len(parents)} parents")
        parent = parents[parent_number - 1] if parents else None
        if parent:
            try:
                self._read("cat-file", "-e", f"{parent}^{{tree}}")
            except RepositoryError as error:
                raise RepositoryError(f"Parent {parent} of {commit} is unavailable") from error

        return commit, parent

    def _patch(self, commit: str, parent: str | None, *format_options: str) -> bytes:
        comparison = (parent, commit) if parent else ("--root", commit)
        return self._read(
            f"--attr-source={commit}", "diff-tree", "-r", "-p", "--no-commit-id",
            "--no-ext-diff", "--no-textconv", "--no-color", "--no-relative", "--full-index",
            "--src-prefix=a/", "--dst-prefix=b/", "--diff-algorithm=myers",
            "--no-indent-heuristic", "--unified=3", "--inter-hunk-context=0",
            "--find-renames=50%", "-l1000", "--ignore-submodules=none", "--submodule=short",
            "-O" + os.devnull, *format_options, *comparison, "--",
        )

    def parent_diff(self, revision: str, *, parent_number: int = 1) -> ParentDiff:
        commit, parent = self._parent(revision, parent_number)
        return ParentDiff(commit, parent, self._patch(commit, parent))

    def changes(self, commit: str, parent: str | None) -> tuple[FileChange, ...]:
        """Read structured changes for an already scoped commit and parent."""
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit) or (
            parent is not None and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", parent)
        ):
            raise RepositoryError("File changes require full Git commit IDs")
        output = self._patch(commit, parent, "--raw", "-z", "--no-abbrev")
        if not output:
            return ()
        raw, separator, patch = output.partition(b"\0\0")
        if not separator:
            raise RepositoryError("Git returned an incomplete change record")
        paths = iter(raw.split(b"\0"))
        changes = []
        sections = iter(re.split(rb"(?m)(?=^diff --git )", patch)[1:])
        try:
            for metadata in paths:
                _, _, old_oid, new_oid, code = metadata.decode("ascii").split()
                old_path = next(paths)
                new_path = next(paths) if code[0] in "RC" else old_path
                section = next(sections)
                headers = list(HUNK_HEADER.finditer(section))
                hunks = []
                for index, header in enumerate(headers):
                    old_start, old_count, new_start, new_count = header.groups()
                    end = headers[index + 1].start() if index + 1 < len(headers) else len(section)
                    hunks.append(DiffHunk(
                        int(old_start), int(old_count or b"1"), int(new_start), int(new_count or b"1"),
                        section[header.start():end],
                    ))
                changes.append(FileChange(
                    code[0], None if code[0] == "A" else old_path,
                    None if code[0] == "D" else new_path,
                    old_oid if old_oid.strip("0") else None, new_oid if new_oid.strip("0") else None,
                    int(code[1:]) if code[1:] else None, tuple(hunks),
                ))
        except (StopIteration, ValueError) as error:
            raise RepositoryError("Git change metadata and patch sections do not match") from error
        if next(sections, None) is not None:
            raise RepositoryError("Git returned an unmatched patch section")
        return tuple(changes)
