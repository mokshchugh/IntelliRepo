# Phase 1 implementation notes

This document records build order, data contracts, and verification for the core features. [Roadmap](../ROADMAP.md)

## 1.1 Git and the persisted version model

The local Git reader pins branches, tags and expressions to commit IDs. The index keeps that identity in PostgreSQL alongside ordered parents, per-ref traversal coverage, committed tree entries, and changes for each parent comparison. A root comparison has no parent. A shallow or capped boundary can retain a parent ID even when the parent itself is outside indexed coverage.

The database keeps each successful snapshot under its own ID. A repository points to its latest published snapshot, so a ref moving forward or being rewritten cannot change a previously recorded commit or hunk. Git paths and patches are stored as bytes so Git filenames and hunk contents survive round trips. Rename similarity is a candidate, and a rename with incomplete or ambiguous evidence carries an uncertainty flag.

The local index uses Psycopg and ordered SQL migrations. The SQLAlchemy and Alembic application integration remains in Phase 2. Git raw output supplies the path and status records, and parameter binding keeps repository data separate from SQL statements. [Git diff format](https://git-scm.com/docs/diff-format) · [Psycopg parameter binding](https://www.psycopg.org/psycopg3/docs/basic/params.html)

## 1.2 Scoped ingestion and parsing

An operator registers a local checkout of a selected public or purpose-built repository under a name and explicit full branch or tag refs. `plan` previews commit IDs and policy, and `enqueue` stores a pinned plan. The worker reads those commit IDs even when a branch moves while a job is waiting. Phase 1 registrations have a fixed path and scope. Register a separate name to try another policy.

The defaults cover 100 commits per ref, 10,000 entries per tree, and source blobs up to 256 KiB. A tree beyond the limit fails the job. Files over the size limit, unsupported files, non-UTF-8 text, excluded paths, parse fallbacks and unavailable parent comparisons appear in job coverage. A missing registered ref appears in the plan and failed job coverage. Exclusions use Python shell-style globs against repository-relative paths. A change across an excluded path is omitted. Commit messages are stored as bytes, and Git, Python AST, and text parsers read repository contents without running them.

Text is stored once per blob within a snapshot. Each source occurrence retains its commit, path, file type, and structural metadata. Python records classes, functions, methods, imports and signatures, with markers for tests. Markdown records heading spans and skips headings inside code fences. Configuration uses a lightweight section and key scan. The lexical corpus uses 24-line passages with four lines of overlap and records fallbacks separately.

`worker` handles one job by default or polls with `--watch`. Jobs publish source, changes, indexes, coverage and the repository’s snapshot pointer in one transaction. Failed jobs preserve the prior index. A worker holds a repository-level advisory lock while it publishes, so another worker can resume an abandoned job after the connection closes. [PostgreSQL advisory locks](https://www.postgresql.org/docs/18/explicit-locking.html#ADVISORY-LOCKS)

## 1.3 Evidence scope and lexical search

`search` resolves the published ref or a full indexed commit ID before issuing a retrieval query. It also accepts indexed `^` and `~` ancestry expressions. Snapshot searches use one tree. Historical searches walk reachable parents or the first-parent chain. Comparisons label both endpoints and reserve evidence space for each. Historical and comparison searches can attach relevant parent-specific diffs for paths matched by lexical search. The indexed change corpus becomes a ranking input in R5.

PostgreSQL ranks eligible passages by exact path and term hits, then full-text relevance. A result records its rank and the channels that found it. The evidence budget reserves up to four passages and 6,000 characters per endpoint or historical view, plus up to ten change excerpts and 9,000 characters. Exact and unambiguous renames can expand a matched path to its previous name. When a selected hunk deletes lines, a parent-source excerpt shares the change identity. [PostgreSQL full-text search](https://www.postgresql.org/docs/18/textsearch-controls.html)

## 1.4 Citations and grounded answers

`ask` uses the same selection and evidence as `search`. Its generator interface accepts a bounded evidence packet and returns a model identity and structured claims. The prompt asks for a finding first and distinguishes implementation, change attribution, comparison, documented reasons, plausible inference and unresolved questions. Comparisons supply both endpoint labels and relevant parent diffs. Test evidence expresses expectations, and production questions require independent runtime evidence.

Citations use IDs from the evidence packet. The backend checks each cited ID, selected revision scope, repository, snapshot, path and exact source lines or stored hunk. Reopen a result by rerunning the search with its original inputs and `--snapshot` and `--evidence`. Citation validation verifies the source location and excerpt. Claim support and answer quality are measured in Phase 4.

Without a model, or when a provider fails, `ask` returns the inspectable lexical results. The optional Ollama adapter uses a loopback connection and an installed local model selected by the operator. It reports the model tag and digest alongside the prompt version. Run Ollama with cloud features turned off if you enable the adapter. PostgreSQL integration tests use deterministic answer drafts to exercise the full citation path. The real model’s answer quality remains unmeasured. [Ollama chat API](https://docs.ollama.com/api/chat)

## Run the Phase 1 demo

Use Python 3.10 or newer, libpq, Git with `--attr-source` support, and a PostgreSQL database where your role can create a schema. Run these commands from the project root. Set `INTELLIREPO_DSN` to your database connection string. The example assumes a database named `intellirepo`.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
export INTELLIREPO_DSN='dbname=intellirepo'

demo_dir=$(mktemp -d)/retry-history
python -m examples.retry_history "$demo_dir"
python -m intellirepo index-init
python -m intellirepo register retry "$demo_dir" \
  --ref refs/tags/v1.0 --ref refs/tags/v1.1 --ref refs/heads/main
python -m intellirepo plan retry
python -m intellirepo enqueue retry
python -m intellirepo worker
```

`enqueue` prints a job ID and `worker` prints the publication result. Use `python -m intellirepo job retry JOB_ID` for persisted status. Query both tags, compare them, and check which rationale is eligible at the earlier merge.

```sh
python -m intellirepo search retry v1.0 'Where is should_retry implemented?'
python -m intellirepo search retry v1.1 'Where is should_retry implemented?'
python -m intellirepo search retry v1.0 'What changed about POST retries?' \
  --view comparison --other v1.1
python -m intellirepo search retry 'v1.1^' 'What rationale was documented for POST retries?' \
  --view history
python -m intellirepo search retry v1.1 'What rationale was documented for POST retries?' \
  --view history
```

The comparison contains evidence labelled `before`, `after`, and `change`. The merge search excludes `docs/retries.md`, and the `v1.1` history can return it. To open one stable result, rerun the same `search` with `--snapshot` set to the returned snapshot number and `--evidence` set to the returned ID, such as `E1`.

Use `ask` with the same scope options and `--model` followed by your installed local Ollama model to generate an answer. For the production check, ask `Did this eliminate all duplicate orders in production?` at `v1.1` with `--view history`. The repository can show the risk and test expectation. A production conclusion requires telemetry or an incident record.

## Verification

```sh
python -m unittest discover -v
INTELLIREPO_TEST_DSN='dbname=intellirepo' python -m unittest discover -v
```

The second command also runs the PostgreSQL integration tests. They create and remove a dedicated temporary schema and use the generated Git fixture. The tests check publication and rollback, immutable ref identities, source deduplication, historical and comparison scope, citations for deleted source, provider failure, rationale timing, and abstention.

Phase 1 passed all 17 tests on PostgreSQL 18.7. The CLI smoke test also ran registration, preview, publication, search at both release tags, comparison, evidence reopening, rationale before and after its publication, and the search fallback.
