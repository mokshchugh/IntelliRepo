# Phase 3 retrieval configurations

Phase 3 introduces six selectable retrieval configurations behind the Phase 1 scope resolver and Phase 2 application. The default is R0 so existing queries and the public demo use the same lexical baseline while the variants await evaluation.

## 3.1 Build order and controlled comparisons

| Configuration | Candidate corpus | Ranking | Comparison |
| --- | --- | --- | --- |
| R0 | Original fixed passages | PostgreSQL full-text search with exact identifiers and paths ranked first | Baseline |
| R1 | The same fixed passage occurrences as R0 | Exact pgvector cosine distance | Compare lexical and dense ranking with passages held fixed |
| R2 | Structure-aware passages | The same exact dense ranking and embedding profile | Compare the effect of changing passage boundaries |
| R3 | The same structure-aware passages as R2 | Lexical and dense candidates combined with reciprocal rank fusion | Compare dense-only with hybrid search |
| R4 | The same structure-aware passages and fused shortlist as R3 | R3 followed by a local cross-encoder | Measure the effect of reranking the same candidates |
| R5 | R4 passages plus scoped file-change records and parent hunks | The same fusion and cross-encoder | Test the effect of additional historical evidence |

The strategy catalog uses an eight-candidate limit per channel. Fusion uses `1 / (60 + rank)` summed across channels and retains the top fused shortlist. The strongest exact path or code-identifier hit is kept in that shortlist if it would otherwise fall outside it. R4 reranks that shortlist with stable tie ordering. Phase 1’s evidence budgets and path-based diff context remain in use throughout. The generator and prompt remain shared. Phase 4 measures claim quality separately from retrieval.

R5 adds the change corpus only in history and comparison. In history it adds eligible changes to the candidate pool. For comparisons it keeps the independent endpoint lists for before and after and ranks a separate change list from their differing ancestry. Root comparisons and parents outside the selected history do not contribute to that list. Each indexed hunk retains the child commit, ordered parent and exact old/new hunk coordinates. Evidence verification reads the original stored source or change.

## 3.2 Scoped pgvector index and reuse

The Phase 1 Git worker still publishes the version model and lexical index first. `build-retrieval` stages fixed, structured and change entries for one immutable published snapshot. If it fails, the latest complete lexical index remains available. A request for an explicit semantic strategy with a missing model or index reports the missing dependency, which keeps experiment results attributable to the requested configuration.

The vector build creates the `vector` extension in the database’s `public` schema when first needed. Use a PostgreSQL instance with pgvector installed and allow the indexing role to create the extension or have an administrator create it. Fresh Compose and CI databases use the pgvector PostgreSQL 18 image. An ordinary PostgreSQL installation can still migrate and run R0. Each semantic query filters the selected repository index and the allowed source and parent commits before computing exact cosine distance. The current baseline uses exact search for reproducible scope-aware results. [pgvector exact search and filtering](https://github.com/pgvector/pgvector#filtering)

Structured passages reuse parser metadata already stored with source occurrences. Python uses class, function, method, import and test spans plus uncovered ranges. Markdown uses heading boundaries and configurations use recorded key and section boundaries. Fallback text retains fixed windows. Long ranges use overlapping windows of up to 24 lines. Passage occurrences retain exact one-based line ranges and raw Git paths for citation lookup.

Each embedding cache key binds the repository, embedding provider, model and revision, dimensions and prefixes, input format version, and actual model input. The cache also checks the stored input text when it reuses a key. Source inputs include the configured prefix and up to 4,000 characters of the passage. Identical input can be reused across publications and file moves within a repository. New or altered input is embedded again. Change inputs include the change description, so changing its paths or patch can change that input. Snapshot entries preserve the full source excerpt or hunk for inspection. The verification suite makes a small fixture commit and checks both reused and new vectors. It also checks that a changed embedding prefix or a different repository does not reuse those vectors.

The current build stages all three corpora together and records entry counts and the number of computed and reused embeddings. Index preparation uses repository locks and one transaction, and disconnection deletes the associated entries, embeddings and vectors. [Index implementation](../intellirepo/retrieval_index.py)

## 3.3 Select a local model profile

Configure the model profile on the CLI or API process with `INTELLIREPO_RETRIEVAL_MODELS`. Both model adapters use numeric loopback HTTP addresses. Run the host-side API and CLI in the same network namespace as the local model servers. Run Ollama with cloud features disabled when using local inference. The public Compose demo starts with R0 and does not bundle model weights.

Example configuration, with operator-supplied model revisions and dimensions:

```json
{
  "embedding": {
    "url": "http://127.0.0.1:11434",
    "model": "nomic-embed-text:latest",
    "revision": "<installed artifact digest from Ollama /api/tags>",
    "dimensions": 768,
    "document_prefix": "search_document: ",
    "query_prefix": "search_query: "
  },
  "reranker": {
    "url": "http://127.0.0.1:8080",
    "model": "BAAI/bge-reranker-base",
    "revision": "<exact revision of the model served by TEI>"
  }
}
```

The embedding adapter verifies the installed model digest and uses Ollama’s embedding route. Confirm the model’s actual output dimension and recommended prefixes before building an index. The reranker uses the Text Embeddings Inference cross-encoder route and records the operator’s declared model and revision. R1–R3 need an embedder. R4 and R5 also need the reranker. [Ollama embedding API](https://docs.ollama.com/api/embed) · [TEI cross-encoder reranking](https://huggingface.co/docs/text-embeddings-inference/en/quick_tour#re-ranker-models)

After publishing a Git index, build and search it as follows. `INTELLIREPO_DSN` selects the database used by both the CLI and API.

```sh
python -m intellirepo index-init
python -m intellirepo build-retrieval retry
python -m intellirepo search retry v1.1 'Where is should_retry implemented?' --strategy R3
python -m intellirepo search retry v1.1 'What changed about POST retries?' --view history --strategy R5
```

To index a previous publication, give `build-retrieval` its `--snapshot`. To reproduce a search, reuse that snapshot, the original query and version options, and the model configuration. The CLI `ask` takes the same strategy option. The API takes `strategy` on search, ask and evidence requests. The Streamlit selector offers variants when the selected repository has a built index matching the server model profile. Current authorized users can inspect stage rankings in the retrieval run expander.

To reopen a live experimental evidence ID, pass the original `trace.run_key` alongside the pinned query scope. The CLI uses `--run-key` and the evidence API uses `run_key`. The workspace supplies it automatically. Opening an existing ID after the model or packet changed asks the caller to run the search again. Saved responses retain their original evidence and can be opened independently of later ranking changes.

## 3.4 Record runs and verify the development scope

Each result records the strategy, ranking and input format versions, built index and model identity, per-side candidate order, source provenance, per-channel ranks, final packet, and elapsed time. Reranked configurations record reranker identity, scores and per-side latency. Ranking traces carry location metadata. The development records also include a fingerprint of the reference file, the question and selected excerpts. Store those records with the same access restrictions as the indexed source.

The development command executes the same five starter questions on all six configurations at one selected publication. It checks the fixture commit IDs and eligibility of both candidates and returned evidence. The deterministic fixture providers exercise pgvector and reranking data flow without model downloads. Use the same command without `--fixture-models` for configured local models. Development runs establish implementation and scope behavior. Held-out cases, model tuning, and quality measurements follow in Phase 4.

```sh
python -m examples.retrieval_runs retry --fixture-models
INTELLIREPO_TEST_DSN='dbname=intellirepo' INTELLIREPO_REQUIRE_VECTOR_TESTS=1 \
  python -m unittest discover -v
```

### Design decisions

- Repository-local content reuse avoids mixing evidence across access boundaries. A snapshot and embedding profile both remain part of the retrieval identity.
- The exact vector scan gives the variants a common scope boundary and avoids adding approximate index parameters to the first experiment. Candidate volumes and latency are measured before choosing an approximate index.
- R3 and R4 use the same shortlist by construction. R5 extends the historical candidate corpus while keeping separate comparison endpoints.
- The development fixture reranker is a token-overlap test double. The application adapter invokes a real cross-encoder via TEI when configured. The fixture results establish reproducibility and scope checks, and carry no evidence of live model quality.

## Verification record

All 31 tests passed against PostgreSQL 18 with pgvector 1.0.0. The CLI development command completed five cases for each of R0–R5 and verified every returned packet and candidate trace against its revision scope. The integration tests also checked that R3 and R4 see the same shortlist, that first-parent history restricts indexed changes, that source spans and diff coordinates verify against PostgreSQL, and that a failed semantic build preserves the lexical index.
