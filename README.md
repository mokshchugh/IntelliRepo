# IntelliRepo

IntelliRepo helps developers understand how software behaves at a given revision and trace the changes that shaped it. The Streamlit workspace connects to a FastAPI service for scoped search, historical citations, indexing status, and saved answers. Its local CLI also reads Git objects directly. [Workspace setup and demo](docs/phase-2.md) · [Retrieval configurations](docs/phase-3.md) · [CLI demo](docs/phase-1.md) · [Roadmap](ROADMAP.md) · [Manifesto](IntelliRepo_Manifesto.md)

## Run the retry example

From the project root, use Python 3.10 or newer and a Git version with `--attr-source` support. The commands use the Python standard library and the Git executable.

```sh
demo_dir=$(mktemp -d)/retry-history
python3 -m examples.retry_history "$demo_dir"
python3 -m intellirepo inspect "$demo_dir" v1.0
python3 -m intellirepo inspect "$demo_dir" v1.1
python3 -m intellirepo diff "$demo_dir" 'v1.1^' --parent 1
python3 -m intellirepo source "$demo_dir" v1.1 docs/retries.md
```

`inspect` resolves the revision to a full commit ID and prints the committed tree and reachable history as JSON. It reports shallow clones and history truncated by `--history-limit` (100 commits by default). Use the returned commit ID to keep later commands pinned to the same revision when a branch moves.

The example diff compares the retry policy merge to its first parent, where POST retries were still enabled. `--parent 2` compares the same merge to the feature branch tip, which already contains the restriction. The note explaining duplicate orders appears at `v1.1`. Its path is absent from the merge tree.

The [initial answer keys](examples/retry_answer_keys.json) record expected findings, full commit IDs and source locations for five questions. They include a historical rationale question that excludes the later note and a production question that the repository cannot settle.

## Verification

```sh
python3 -m unittest discover -v
```

The tests build the fixture in a temporary directory and verify Git behavior and the answer keys’ evidence locations. The PostgreSQL integration tests also verify indexing, lexical retrieval and citation validation. [PostgreSQL test setup](docs/phase-1.md#verification)
