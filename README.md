# IntelliRepo

**[v1.0 MVP engineering report](docs/v1-mvp.md)** · Feature-complete for the first MVP. Independent release validation is pending. Review the architecture, benchmark results, limitations and release checklist.

IntelliRepo helps developers understand how software behaves at a given revision and trace the changes that shaped it. The Streamlit workspace connects to a FastAPI service for scoped search, historical citations, indexing status, and saved answers. Its local CLI also reads Git objects directly. [Setup and dashboard guide](docs/setup-and-operations.md) · [Application architecture](docs/phase-2.md) · [Retrieval configurations](docs/phase-3.md) · [CLI demo](docs/phase-1.md) · [Roadmap](ROADMAP.md) · [Manifesto](IntelliRepo_Manifesto.md)

## Inspect the benchmark

See the [model selection history and comparisons](docs/models.md) for runtime choices, benchmark results and GPU tradeoffs. Use the [llama.cpp setup](docs/llama-cpp.md) to run Qwen2.5-Coder 7B and Jina Code Embeddings 0.5B locally. Both use verified GGUF files and loopback endpoints. Ollama is optional. The [model trials](docs/phase-4.md#49-model-trials-after-the-checkpoint) cover Qwen3.5-9B, Jina Code 1.5B and Qwen3-Reranker 0.6B.

Open **Evaluation** in the signed-in workspace to compare R0–R5, filter the 50 public cases and inspect ranked source locations. The [Phase 4 report](docs/phase-4.md) includes reproduction commands, answer reviews, failure analysis and the clean-deployment check. The public results are bundled with the application. Viewing them requires no model downloads.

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
