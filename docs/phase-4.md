# Phase 4 evaluation and release verification

## 4.1 Freeze the questions before measuring retrieval

[Benchmark v1](../examples/benchmark/v1.json) contains 50 hand-authored questions and 118 acceptable evidence locations. The five original questions remain in development. The development split has all 14 retry cases and six Click shell-completion and decorator cases. All 30 held-out cases belong to other Click families. Members of a family stay together. Both splits contain Click, so the holdout measures transfer across topics within one library. It cannot establish performance across arbitrary repositories.

The fixture adds an opt-in `unrelated` branch with a second `should_retry` and a misleading commit title. The ordinary demo keeps its original five commits. The benchmark also exercises the first-parent merge, later rationale, pure rename, reversed policy and an earlier tree that must exclude a later fix.

The second repository is [Pallets Click](https://github.com/pallets/click). Use the exact [8.2.1](https://github.com/pallets/click/tree/fd183b2ced1cb5857784fe7fb22f4982f671f098) and [8.3.0](https://github.com/pallets/click/tree/00fadb8904387158ce6e9aa1573be770446895c1) trees. Index at most nine topologically ordered commits per ref. The JSON records every permitted history, the in-corpus complement, the extension allowlist and excluded globs. Incoming evidence must also pass a positive membership check. A hash outside both lists is ineligible.

[The loader](../intellirepo/evaluation/benchmark.py) checks the SHA-256 of the LF-normalized file, the family split and counts. It independently checks the resolved Git objects, walks, inclusive source lines, ordered parent edges, hunk coordinates and excerpt hashes before ingestion. Labels were inspected against Git, with no independent second reviewer. Preserve the original version when correcting labels. Add the change and reason to a new benchmark, reassign any exposed cases to development and use a fresh holdout before tuning.

## 4.2 Reproduce the comparison

Use Python 3.12, Git with `--attr-source` support, Docker and a disposable database. These commands run from the project root in a single POSIX shell. The database needs permission to install pgvector in `public`. Each run creates a unique schema and drops only that schema on exit. The database extension remains until the disposable container is removed.

```sh
lab=$(mktemp -d)
python3.12 -m venv "$lab/venv"
. "$lab/venv/bin/activate"
python -m pip install -r requirements.txt
git init --bare "$lab/click"
git -C "$lab/click" fetch --no-tags --depth=60 https://github.com/pallets/click.git \
  refs/tags/8.2.1:refs/tags/8.2.1 refs/tags/8.3.0:refs/tags/8.3.0
export POSTGRES_PASSWORD=$(python -c 'import secrets; print(secrets.token_hex(24))')
db=$(docker run -d --rm -p 127.0.0.1::5432 -e POSTGRES_PASSWORD pgvector/pgvector:1.0.0-pg18-bookworm)
port=$(docker port "$db" 5432 | cut -d: -f2)
export INTELLIREPO_TEST_DSN="host=127.0.0.1 port=$port dbname=postgres user=postgres password=$POSTGRES_PASSWORD"
until docker exec "$db" pg_isready -U postgres; do sleep 1; done
INTELLIREPO_REQUIRE_VECTOR_TESTS=1 python -m unittest discover -v
python -m intellirepo.evaluation --click "$lab/click" --output "$lab/check.json" \
  --baseline examples/benchmark/fixture.json
```

The first matrix uses deterministic feature hashing and token overlap. It checks indexing, scope and rank stability. Use `--retry-only` in place of `--click` and leave out `--baseline` for the offline 84-run subset. For the CPU model comparison continue in the same environment.

```sh
python -m pip install -r examples/benchmark/requirements.txt
python -m examples.benchmark_models "$lab/models"
python -m intellirepo.evaluation --click "$lab/click" --models "$lab/models" \
  --output "$lab/live.json" --trace "$lab/trace.jsonl" --baseline examples/benchmark/results.json
```

The optional [CPU adapter](../examples/benchmark_models.py) checks pinned weights and tokenizer digests for [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) and [TinyBERT](https://huggingface.co/cross-encoder/ms-marco-TinyBERT-L2-v2). It uses masked mean pooling and cosine distance for embeddings, paired logits for reranking, four CPU threads and a 256-token limit. All inference is local. No upstream code executes. The adapter is confined to evaluation. The running application still uses its configured [retrieval providers](phase-3.md).

Each command needs fresh output paths. Keep trace files private. They include the retrieved source, candidate ranks, scores and timings. The [published comparison](../examples/benchmark/results.json) stores metadata, first matching ranks and a dictionary of full locations. Each packet holds zero-based indexes into `locations` in display order. The first packet position is E1. The [fixture baseline](../examples/benchmark/fixture.json) records ordered ranking fingerprints and first hits. Neither file contains input source excerpts.

## 4.3 Score retrieval

All strategies use a single snapshot per repository and the same endpoint budgets. For each question, rotate which strategy runs first. R0 uses fixed lexical passages, R1 embeds fixed passages, R2 embeds structure-aware passages, R3 adds lexical fusion, R4 reranks and R5 also ranks indexed changes directly. Every variant can receive path-based parent context. See [Phase 3](phase-3.md) for the budgets and ordering.

[Scoring](../intellirepo/evaluation/metrics.py) uses the actual packet order, including both endpoints and any appended change context. A source must contain the full labeled span on the correct side, commit and path. Changes require the same child and parent, parent number, paths, status, hunk and old/new coordinates. Alternative locations satisfy one group. A miss stays in the denominator. Insufficient-evidence questions have positive labels for what the sources can establish.

- Recall@5 is the fraction of required groups with any match in positions 1–5.
- MRR averages the reciprocal of the first matching rank in the full packet. A miss contributes zero.
- nDCG@10 uses gain `2^grade − 1` and discount `1 / log2(rank + 1)`. Count a group only on its first hit. Credit the strongest new grade at each rank and normalize by the top ten ideal grades.
- A scope failure anywhere in the candidate lists, revision metadata or returned evidence blocks the run. Every returned item also passes the stored citation verifier. These checks address eligibility and integrity. Semantic support is reviewed separately.

## 4.4 Retrieval results and decision

The CPU run checked 3,710 candidates and 2,303 returned items in 300 searches. There were zero observed scope violations, trace mismatches or invalid references. Each cell shows mean Recall@5 / MRR / nDCG@10, with one vote per case. Split rows and category rows describe the same 50 cases.

| Cases | n per strategy | R0 | R1 | R2 | R3 | R4 | R5 |
| --- | ---: | --- | --- | --- | --- | --- | --- |
| All | 50 | .383 / .381 / .347 | .557 / .553 / .510 | .580 / .558 / .520 | .500 / .553 / .491 | .600 / .635 / .556 | .630 / .676 / .595 |
| Development | 20 | .608 / .630 / .568 | .792 / .770 / .715 | .750 / .770 / .674 | .675 / .785 / .686 | .750 / .802 / .702 | .750 / .860 / .720 |
| Held out | 30 | .233 / .216 / .200 | .400 / .408 / .374 | .467 / .417 / .417 | .383 / .398 / .361 | .500 / .524 / .459 | .550 / .554 / .512 |
| Implementation | 15 | .400 / .283 / .292 | .733 / .667 / .618 | .767 / .694 / .653 | .567 / .567 / .510 | .633 / .683 / .615 | .633 / .683 / .615 |
| History | 10 | .283 / .282 / .293 | .383 / .363 / .373 | .383 / .353 / .344 | .333 / .298 / .325 | .383 / .439 / .354 | .533 / .644 / .586 |
| Comparison | 10 | .133 / .200 / .171 | .300 / .301 / .354 | .467 / .388 / .466 | .317 / .417 / .392 | .617 / .595 / .569 | .617 / .595 / .562 |
| Rationale | 10 | .700 / .650 / .623 | .800 / .850 / .703 | .750 / .783 / .671 | .800 / .900 / .750 | .800 / .783 / .706 | .800 / .783 / .706 |
| Insufficient | 5 | .400 / .700 / .423 | .400 / .500 / .391 | .300 / .450 / .278 | .400 / .600 / .449 | .500 / .667 / .462 | .500 / .667 / .397 |

| Search latency in milliseconds | R0 | R1 | R2 | R3 | R4 | R5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Median, n=50 each | 35.4 | 30.5 | 44.0 | 79.4 | 90.9 | 91.5 |
| p95, n=50 each | 88.8 | 60.5 | 98.7 | 193.1 | 203.8 | 221.5 |

Measured on an i7-13700H, Python 3.12.13, PostgreSQL 18.7 and pgvector 1.0.0. Time covers one retrieval call including connection setup. Verification, indexing and generation are separate. p95 uses nearest rank. One run per pair of question and strategy gives no reliable estimate of variance under concurrent load.

| Repository | Source seconds | Extra model-index seconds | Source bytes | Extra bytes | Distinct embeddings | Non-padding tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Retry | 0.192 | 0.179 | 262144 | 237568 | 21 | 973 |
| Click | 4.999 | 117.795 | 20021248 | 170876928 | 5476 | 907270 |

Storage is the change in PostgreSQL table size including indexes and TOAST across each stage. The extra index holds all three experimental corpora together. Model weights, Git objects and WAL are excluded. R0 requires only the source index.

**Decision.** Keep R0 as the model-free demo default. Prefer R5 for a model-enabled history investigation, subject to verifying the installed providers. Its direct change ranking improved history Recall@5 from .383 to .533 over R4 on ten paired cases. R2 led implementation questions at .767 and had a much lower p95 than R5. The five insufficient-evidence cases are especially sensitive to individual errors. No provider or ranking parameter was tuned on these results.

**Failure analysis.** For `old-future-fix` the question asks which later release fixed an EOF regression as of 8.2.1. Every strategy missed both positive groups. R0 selected three changelog windows and the prompt guide. R5 included `src/click/testing.py` lines 285–308 among its candidates, but the relevant wrapper is at lines 119–124 and the prompt calls at 349–351 or 357–360. No reranking of that shortlist could recover those spans. The scope boundary correctly excluded the later fix. A useful response would explain the behavior in the old tree and decline to identify a future release. Test symbol expansion on fresh development cases before changing retrieval.

## 4.5 Evaluate generated answers separately

Use the first case from each category in each repository, always in benchmark order. This gives ten questions with 23 expected facts, two history attribution opportunities, and three cases requiring explicit abstention including missing rationale at the merge. Some cases are development examples. The small pilot is descriptive and cannot certify a production model.

The [pilot](../intellirepo/evaluation/pilot.py) calls the ordinary `answer` path with a local llama.cpp adapter. It supplies the question, scope, limitations and eligible packet. No labels are supplied. The grammar constrains the shape and evidence IDs in the JSON, so a low invented-ID count partly reflects that constraint. The same application citation verifier runs on returned claims. Hardware and model-specific chat templates can change outputs. The public workspace uses a separate optional Ollama provider.

The experiment uses the following artifacts. Check the digest before loading. Place the weights outside the repository on a filesystem with room for the model. The CLI rejects other hashes.

| Generator | Source | SHA-256 |
| --- | --- | --- |
| Qwen2.5 1.5B Instruct | [Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf) | `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e` |
| Qwen3 4B Instruct 2507 | [Model card](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) · [Q4_K_M](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/blob/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf) | `3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597` |

Example for a CPU build of [llama-cpp-python](https://github.com/abetlen/llama-cpp-python). For GPU use a compatible CUDA build and add `--gpu` to the pilot. Use the same model without `--models` for R0. Each invocation allows at most ten requests, 12,288 context tokens per request, 384 generated tokens per request, seed 42 and temperature zero.

```sh
python -m pip install llama-cpp-python==0.3.16
python -m intellirepo.evaluation.pilot --click "$lab/click" --models "$lab/models" \
  --model /absolute/path/to/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --output "$lab/answers.jsonl"
python -m intellirepo.evaluation.review "$lab/answers.jsonl" "$lab/review.json" --template
```

Inspect each private answer next to the reference rubric, Git locations and corresponding trace. The [review tool](../intellirepo/evaluation/review.py) binds judgments to the exact answer, run key, configuration and packet. Fill the template before scoring.

1. Record one-based `correct_facts` only for complete, accurate expected facts. Mark materially wrong claims with `error`. Missing facts already lower completeness. Do not count a mere omission as a false claim.
2. For each claim, mark `material` and list only its own supporting IDs in `supported_by`. Count distinct citations per claim. Repeated claims count each time they appear. Coverage requires at least one supporting citation and no material error. A claim may be true yet cite the wrong item.
3. Record the full `attributed_commit` when the response identifies a specific change unambiguously. Compare it with the accepted attribution set. A relevant commit somewhere in the packet earns no credit by itself.
4. Mark `declined` only for an explicit, appropriate limitation. Track whether supported facts survived the decline and whether the model unnecessarily refused an answerable question. A search fallback gets no credit for a decline. Flag invented references in the prose even when the structured IDs exist. Include a short reason in `note`.

```sh
python -m intellirepo.evaluation.review "$lab/answers.jsonl" "$lab/review.json"
docker stop "$db"
unset INTELLIREPO_TEST_DSN POSTGRES_PASSWORD
```

[Published judgments](../examples/benchmark/answers.json) keep per-claim digests, cited IDs, review notes, model identities, timings and provider token counts. The locations come from the matching retrieval packet. Private generation text stays out of the repository. Judgments are a single assistant review. An independent developer should examine fresh outputs before adoption.

### Answer results

Each row covers the same ten questions. “Answered” counts structurally accepted responses, including unhelpful repetitions and unresolved claims. The denominator for correctness includes all 23 facts even on fallback. Support counts claim-citation pairs. Coverage counts material claims with supporting evidence and no material error. The final fact in each abstention case describes the limitation. A useful decline also conveys a supported fact beyond that limitation.

| Generator and retrieval | Answered | Correct facts | Errors | Support | Coverage | Correct attribution | Required declines | Useful declines |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen2.5 1.5B, lexical | 7/10 | 1/23 | 12 | 13/59 | 11/36 | 0/2 | 0/3 | 0/3 |
| Qwen3 4B, lexical | 7/10 | 9/23 | 5 | 53/84 | 27/42 | 0/2 | 1/3 | 0/3 |
| Qwen3 4B, MiniLM R5 | 8/10 | 13/23 | 6 | 59/94 | 33/48 | 0/2 | 2/3 | 1/3 |
| Qwen2.5-Coder 7B, Jina R5 | 9/10 | 5/23 | 3 | 17/85 | 13/24 | 0/2 | 2/3 | 0/3 |

| Generator and retrieval | Prompt tokens | Output tokens | Median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Qwen2.5 1.5B, lexical | 31471 | 2577 | 40762 | 131448 |
| Qwen3 4B, lexical | 31471 | 3509 | 11985 | 18543 |
| Qwen3 4B, MiniLM R5 | 32535 | 3496 | 11307 | 16746 |
| Qwen2.5-Coder 7B, Jina R5 | 30768 | 1858 | 5607 | 8977 |

These local runs incurred $0 in provider fees per answer. Hardware, electricity and operator time were unpriced. Timings include retrieval, generation and validation, excluding model load and index construction. The 1.5B model used CPU. The others used an RTX 4060 Laptop GPU. The two R5 runs changed both retrieval and generation models and used different llama.cpp interfaces. Timing and quality differences cannot be attributed solely to parameter count. Check the workspace for per-category counts, each based on just two pilot questions. Across all four pilots no cited ID was invented or outside the packet scope. Unsupported claims still occurred. For example, the small generator asserted 128 ms of laptop savings without a measurement.

### Jina and Qwen2.5-Coder follow-up

The [llama.cpp setup](llama-cpp.md) uses [Qwen2.5-Coder 7B](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF) for generation and [Jina Code 0.5B](https://huggingface.co/jinaai/jina-code-embeddings-0.5b-GGUF) for 896-dimensional embeddings with last-token pooling. TinyBERT reranks on CPU. The [additional retrieval report](../examples/benchmark/jina.json) and [answer review](../examples/benchmark/coder.json) are separate from the original comparison. The same frozen cases were revisited after seeing earlier results. Treat this as a follow-up experiment. No ranking parameters were changed.

| Strategy | Cases | Recall@5 | MRR | nDCG@10 | Held-out Recall@5 (30) | Median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| R0 | 50 | .383 | .381 | .347 | .233 | 34.0 | 85.3 |
| R1 | 50 | .517 | .518 | .449 | .400 | 78.7 | 158.9 |
| R2 | 50 | .550 | .571 | .503 | .467 | 81.1 | 190.2 |
| R3 | 50 | .540 | .564 | .490 | .417 | 129.4 | 310.3 |
| R4 | 50 | .610 | .667 | .568 | .533 | 144.0 | 313.7 |
| R5 | 50 | .647 | .733 | .635 | .594 | 145.8 | 370.8 |

All 3,752 candidates and 2,322 returned items passed scope checks. All returned references verified. The shared retrieval index added 303,104 bytes for retry in 1.41 seconds and 185,081,856 bytes for Click in 88.86 seconds. The embedding servers reported 776 and 836,934 input tokens respectively. R5 Recall@5 by category was .767 for implementation (15), .567 for history (10), .517 for comparison (10), .800 for rationale (10) and .400 for insufficient evidence (5).

**Failure analysis.** For `empty-boolean`, Jina R5 returned the old rejection at rank 1 and the new mapping at rank 6. Qwen2.5-Coder restated the question and cited all 18 packet entries. The response passed structural validation but conveyed zero of two facts. For `runner-eof-introduction` the correct wrapper patch appeared first, yet the generator said it could not identify the merge. Keep this pairing opt-in. Before promoting a generator, check for question repetition, indiscriminate citation lists, unsupported claims and failure to use available evidence on new cases.

## 4.6 Developer effort

The operating-cost numbers above are measured. Developer effort remains open. No human participants have been timed. Search latency cannot answer the workflow question.

For each pseudonymous participant, assign the same case to Git plus their normal editor and to IntelliRepo. Counterbalance which workflow goes first across cases and participants. Start at the same pinned revision with both tools ready. Record time to the first proposed evidence, then the additional time to verify the answer with source or parent diff. Keep the rubric hidden until the attempt ends. Have a reviewer check the answer and location against the rubric. Preserve failed and timed-out trials, including elapsed time. Repeat exposure may benefit the second attempt.

Use one private JSON object per line with `participant`, `case`, `workflow` (`git` or `intellirepo`), `order` (1 or 2), `find_seconds`, `verify_seconds` and `verified` (boolean). Run `python -m intellirepo.evaluation.effort /path/to/trials.jsonl`. The tool reports both completion counts, paired medians and p95s for successful pairs, and the median within-pair time saved. A study with no successful pair produces no timing estimate.

## 4.7 Regression and release checks

- The [proposed-change workflow](../.github/workflows/tests.yml) runs the existing application tests and compares all 300 deterministic runs. The [manual job](../.github/workflows/evaluation.yml) has a 40-minute limit, 50 fixed cases, six strategies and local CPU inference. Neither uses a paid API. The separate generation command requires explicit local weights and a human-readable review.
- Check the manifest before interpreting deltas. A version or configuration change requires an explicit comparison and review. The first bundled runs are candidate baselines. The CLI flags changed ordering even with unchanged first hits and prints regressions by case. Inspect the local traces before accepting a new baseline. Never promote a baseline automatically.
- For a reported correction, reproduce the original revision and packet under current access, check the proposed source against Git, and separate an incorrect label from a retrieval or generation error. Create a minimized public or synthetic development regression. Keep private content and user identifiers out of the fixtures. Record why a label changed and freeze a new version if necessary.
- The **Evaluation** tab is available after signing into the [workspace](phase-2.md#28-run-the-public-demo). Choose a split and category, inspect an individual question’s first hits and packet, then examine the separate answer pilot. The API checks the current grant on `GET /repositories/{name}/evaluation` and serves only the bundled public results. It never runs inference or reads private evaluation files. External generation with R1–R5 also requires the approved run key. A changed packet requires a new review.
- Run `python -m examples.release_check` from the root with Docker Compose and the Python dependencies installed. Add `--wheelhouse /absolute/path/to/wheels` for the offline target. It builds a unique image, creates an isolated Compose project with new volumes, accounts and loopback ports, stops that project’s database for the outage test, and removes its own containers, volumes and image. It does not use the regular demo credentials.

The clean offline-target run passed both tag lookups, a reopened parent diff, authentication, grants, revocation including saved evidence and exports, the evaluation endpoint, unavailable model fallback, a missing revision, disabled external inference and a database outage. Tests also exercise failed indexing and stale evidence approvals. A finite suite cannot prove absence of failures. Any observed unauthorized disclosure, invented source reference or forbidden evidence blocks release. An answer with valid links can still be wrong. Keep generated answers opt-in and review their substance before relying on them.

The local verification run passed all 43 tests against PostgreSQL with pgvector. Both the baseline and the Jina follow-up are available in the Evaluation tab.

## 4.8 Phase 4 commit history

This checkpoint starts from `4683345` and records the working project before the next model trials. Run `git show <hash>` to inspect a step or `git diff 4683345 2eb1e28` to review the combined changes.

| Step | Commit | Subject | What changed |
| ---: | --- | --- | --- |
| 1 | `b8b6902` | `feat: freeze 50 revision-scoped benchmark cases` | Pin the retry and Click histories and verify evidence spans and parent diffs against Git. |
| 2 | `67c46b9` | `feat: score ranked evidence and paired developer timings` | Measure recall, reciprocal rank, graded relevance and scope integrity. Summarize paired Git and IntelliRepo trials. |
| 3 | `9ed8a17` | `feat: add pinned CPU embedding and reranking models` | Verify MiniLM and TinyBERT artifacts before local ONNX inference and keep their dependencies optional. |
| 4 | `ced1d0f` | `feat: connect Qwen2.5-Coder and Jina through llama.cpp` | Launch verified GGUF models, support local generation and semantic search through the CLI and API, and test the server contracts. |
| 5 | `8c38513` | `fix: verify the approved retrieval packet before external inference` | Pass the selected run key from Streamlit and reject stale evidence approvals before invoking an external provider. |
| 6 | `83a9d07` | `feat: benchmark R0 through R5 in isolated PostgreSQL schemas` | Run the six strategies on shared snapshots, validate returned citations and compare case rankings with a baseline. |
| 7 | `4addc2e` | `feat: run bounded generation pilots and grade reviewed answers` | Bind reviewer judgments to individual answer packets and score facts, citations, attribution and abstention. |
| 8 | `2c13527` | `data: record Phase 4 retrieval baselines and answer reviews` | Preserve deterministic rankings, MiniLM and Jina measurements, and four reviewed answer pilots without raw model output. |
| 9 | `c250bd3` | `feat: expose benchmark comparisons in the authenticated workspace` | Add a grant-checked evaluation endpoint and a Streamlit view for comparing strategies, inspecting evidence ranks and reading pilot results. |
| 10 | `bd30674` | `test: verify Phase 4 metrics and clean Compose deployments` | Check benchmark integrity, review scoring, source access, revocation and unavailable dependencies in the isolated demo. |
| 11 | `ce6a552` | `ci: separate deterministic ranking checks from live CPU evaluation` | Check fixture rankings on proposed changes and run the budgeted CPU model comparison on manual dispatch. |
| 12 | `2eb1e28` | `docs: publish the Phase 4 results and local llama.cpp setup` | Record measured tradeoffs, reproducible setup, remaining evaluation work and the release decision before further model trials. |
| 13 | This section | `docs: index the Phase 4 checkpoint commits` | Record the preceding twelve commits in implementation order. |

## 4.9 Model trials after the checkpoint

These are follow-up runs on previously inspected cases. The [local setup](llama-cpp.md) keeps the checkpoint configuration available. Each trial changes one model at a time. Memory figures are sampled GPU-wide usage on the 8,188 MiB RTX 4060 Laptop GPU at 500 ms intervals. A sample can miss a transient peak.

### Generator trial

The [Qwen3.5-9B Q4_K_M reviews](../examples/benchmark/qwen35.json) use Jina 0.5B, TinyBERT and R5. The 384-token run matched all ten ordered evidence packets from the [7B pilot](../examples/benchmark/coder.json). The same generation prompt, seed, schema and application checks apply. Thinking is disabled for Qwen3.5. The 800-token run checks the application budget separately. These are single-reviewer judgments and need independent review.

| Generator | Output limit | Answered | Facts | Supported citations | Required declines | Median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen2.5-Coder 7B | 384 | 9/10 | 5/23 | 17/85 | 2/3 | 5,607 | 8,977 |
| Qwen3.5 9B | 384 | 2/10 | 4/23 | 11/14 | 1/3 | 10,663 | 13,590 |
| Qwen3.5 9B | 800 | 9/10 | 19/23 | 87/101 | 2/3 | 11,502 | 18,100 |

Both 9B runs peaked at 6,434 MiB and matched the original evidence locations. Seven 384-token responses reached the generation limit. Both runs rejected the startup-savings answer during claim validation. The 800-token trial recovered the comparison between the two boolean implementations but still confused the retry merge with first introduction, and overstated production impact. Four claims were marked erroneous in that run. Keep the 9B model opt-in at the application budget. An 800-token 7B control would be needed to attribute that improvement to the generator alone.

### Embedding trial

The [Jina 1.5B retrieval report](../examples/benchmark/jina15.json) retains TinyBERT and all 50 cases per strategy. Generation was idle. With 7B loaded, peak usage was 7,330 MiB. Click indexing took 149.76 seconds versus 88.86 for Jina 0.5B.

| Strategy | Recall@5 | MRR | nDCG@10 | Median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| R0 | .383 | .381 | .347 | 36.5 | 99.6 |
| R1 | .550 | .449 | .433 | 88.6 | 210.1 |
| R2 | .523 | .542 | .498 | 103.3 | 256.6 |
| R3 | .553 | .549 | .499 | 159.9 | 363.3 |
| R4 | .600 | .667 | .570 | 161.9 | 343.4 |
| R5 | .610 | .711 | .608 | 168.2 | 298.1 |

R1 and R3 improved Recall@5, but R5 fell from .647 to .610 and its MRR fell from .733 to .711. All 300 runs passed evidence checks. Keep 0.5B as the default.

### Reranker trial and combined verification

The [Qwen3-Reranker 0.6B report](../examples/benchmark/jina15-qwen.json) uses Jina 1.5B. The 130 R4/R5 shortlists matched the TinyBERT run by case, strategy, side and candidate locations before considering the final scores or order. R0–R3 retained the same aggregate retrieval scores. All 300 runs passed scope, trace and reference checks.

| Strategy | Reranker | Recall@5 | MRR | nDCG@10 | Median ms | p95 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| R4 | TinyBERT | .600 | .667 | .570 | 161.9 | 343.4 |
| R4 | Qwen3 | .630 | .667 | .578 | 274.4 | 462.2 |
| R5 | TinyBERT | .610 | .711 | .608 | 168.2 | 298.1 |
| R5 | Qwen3 | .650 | .705 | .616 | 246.1 | 582.6 |

The 9B generator was idle during retrieval, with 19 layers on GPU. Jina and the Qwen reranker used GPU offloading. After the matrix, a fresh retry index and an R5 query exercised all three servers with the 800-token application setting. The response identified `should_retry` in `transport/client.py` and passed citation validation in 25.05 seconds. This was one integration check. The ten-case answer results above used the original retrieval models. GPU usage peaked at 7,722 MiB, leaving 466 MiB. On shutdown llama.cpp reported a CUDA compute buffer size of 105.38 MiB against an estimate of 97.38 MiB. The run completed without an allocation failure.

**Decision.** Retain the original preset. Relative to Jina 0.5B with TinyBERT, the combined retrieval change improved R5 Recall@5 on five cases, lost on five and tied on forty. Overall Recall@5 changed from .647 to .650, but held-out Recall@5 fell from .594 to .567, MRR from .733 to .705, and median search time rose from 146 to 246 ms. Latencies include other system activity and different resident generators. Use the [trial preset](../examples/llama-trial.env.example) for local experiments. Jina 1.5B remains subject to CC BY-NC 4.0.

The **Evaluation** tab offers both new retrieval reports. Select Jina Code 0.5B with TinyBERT to inspect the two 9B pilot budgets. The full PostgreSQL and pgvector suite passed all 48 tests, including report access after grant revocation.

## 4.10 Jina 0.5B with Qwen3 reranking and Qwen3.5 generation

The [retrieval report](../examples/benchmark/jina05-qwen.json) pairs the original Jina Code 0.5B Q8_0 index profile with Qwen3-Reranker 0.6B Q8_0. The [trial setup](llama-cpp.md#trial-4--jina-05b-with-both-qwen-servers) requests GPU offloading for all three servers. Qwen3.5-9B was idle during retrieval. The 50 questions have been inspected in earlier experiments, so the held-out split is a follow-up comparison on familiar data.

| Embedding and reranker | Strategy | Recall@5 | Held-out Recall@5 | MRR | nDCG@10 | Median ms | p95 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Jina 0.5B and TinyBERT | R5 | .647 | .594 | .733 | .635 | 146 | 371 |
| Jina 1.5B and Qwen3 | R5 | .650 | .567 | .705 | .616 | 246 | 583 |
| Jina 0.5B and Qwen3 | R5 | .727 | .728 | .746 | .669 | 237 | 568 |

The TinyBERT and Qwen3 runs with 0.5B embeddings had matching candidate locations on all 130 R4/R5 shortlists, compared by case, strategy and side. R0–R3 retained their aggregate scores. R4 Recall@5 improved from .610 to .690. R5 Recall@5 improved on eight questions, declined on `reversal-motive` and tied on 41. History recall rose from .567 to .667 and implementation recall from .767 to .867. Comparison recall stayed at .517. All 300 retrieval runs passed reference, scope and trace checks. Click indexing took 90.49 seconds.

### Answer pilot at 800 tokens

The [reviewed answers](../examples/benchmark/qwen35-jina05-qwen.json) use the same ten questions, 9B model, context and output budgets as the earlier 800-token pilot. Reranking changes the evidence order and can change which excerpts reach generation. A single assistant reviewed these answers against the frozen facts and cited evidence. Independent review remains open.

| Reranker | Accepted | Facts | Errors | Supported citations | Required declines | Median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TinyBERT | 9/10 | 19/23 | 4 | 87/101 | 2/3 | 11,502 | 18,100 |
| Qwen3 | 10/10 | 18/23 | 5 | 85/105 | 3/3 | 13,510 | 21,836 |

The new run correctly declined to estimate laptop savings without measurements. It also claimed that PUT and DELETE retained their previous behavior despite a GET and HEAD allowlist. It named the correct Click merge, then incorrectly described the release commit as that merge. There were no invented or out-of-scope references. Passing structural checks still leaves factual errors.

**Decision.** Prefer Jina 0.5B and Qwen3 reranking for R5 searches where finding more relevant evidence matters more than the extra 92 ms of median latency. Keep the application defaults unchanged. This pilot shows no improvement in fact coverage. GPU usage peaked at 7,894 of 8,188 MiB with the launcher requesting full offload, leaving 294 MiB of sampled headroom. The 1.5B run used a 19-layer generator cap, so the peaks reflect different offload settings. Lower `--generator-layers` if other processes need VRAM. In **Evaluation**, choose **Jina Code 0.5B · Qwen3-Reranker 0.6B** for the new results.
