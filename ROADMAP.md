# IntelliRepo implementation roadmap

The first release is a read-only application for asking questions about selected Python repositories and inspecting the evidence at the right Git revision. The phases below follow implementation dependencies and use the [manifesto](IntelliRepo_Manifesto.md) as the feature scope. Each phase ends with a result we can verify before moving on.

## Phase 1 — Core features

**Objective.** Ask about a feature at two revisions, compare the versions, and inspect the evidence behind each answer.

### 1.1 Git foundation

- [x] Resolve local branches, tags and commit references to full commit IDs. Read the committed tree and source at a selected revision.
- [x] Inspect reachable ancestry and ordered parent edges. Read a commit’s diff against a selected parent and report shallow or capped history.
- [x] Generate the retry-history fixture with two tagged releases, a feature branch, merge, rename, later rationale and reversal. Supply five initial answer keys with pinned source locations.
- [x] Persist repository identity, refs and tags, commits, parent edges, tree entries, file changes and parent-specific diff hunks. Track rename candidates and flag uncertain matches. Retain the original commit identity if history is rewritten or a source becomes unavailable.

### 1.2 Scoped ingestion and parsing

- [x] Register selected public or purpose-built repositories. Record authorized refs, file types, excluded paths and indexing limits. Preview coverage and enforce repository scope in background indexing jobs.
- [x] Read files, diffs and commit messages as data. Record shallow history, capped history, excluded files, missing revisions, parse failures and fallbacks in the published coverage report.
- [x] Parse Python classes, functions, methods, imports and signatures. Split Markdown by heading, preserve useful test and configuration structure, and fall back to bounded text passages where needed.
- [x] Store text separately from its occurrences. Track the repository, commit, path, line range and source metadata for each occurrence, including identical content at different paths. Produce fixed passages for the lexical baseline and retain structural metadata for later experiments.
- [x] Create a background indexing process with persisted job state, coverage and actionable errors. Stage each index and publish it atomically after coverage and index checks. Make repeated ingestion stable and preserve the previous usable index if an update fails.

### 1.3 Evidence eligibility and lexical search

- [x] Resolve question scope before ranking. Support a snapshot containing only the selected tree, history constrained to reachable commits under the stated branch interpretation, and comparison with two pinned and labelled endpoints. Clarify ambiguous references such as “previous version” when parent and release give different answers.
- [x] Enforce repository access and version eligibility before ranking. Keep removed content out of snapshots and exclude later commits and unrelated branch evidence. Report missing revisions without silently substituting the default branch.
- [x] Add PostgreSQL full-text search over fixed passages and exact lookup for identifiers, paths and error codes. Preserve exact matches and record the origins and ranks of candidates. This is the R0 retrieval baseline.
- [x] Assemble a bounded evidence set with relevant code, callers, tests, configuration, documentation and parent comparisons. Keep both comparison sides represented, include relevant unchanged context and retain source locations when compressing excerpts.

### 1.4 Citations and grounded answers

- [x] Link evidence to the repository, full commit ID, path and line range or parent-specific diff hunk. Link removed code to the parent source and the removal diff. Validate that each cited location exists, is permitted and matches the retrieved passage.
- [x] Add an interchangeable generation interface with recorded model and prompt versions. Produce a finding, resolved revisions, evidence and limits. Distinguish **observed**, **documented**, **inferred** and **unresolved** claims. Explain conflicting sources and distinguish test expectations from recorded runtime results. Return inspectable search results if generation fails.
- [x] Support the five question types in the manifesto.
  - [x] **Current implementation.** Identify the entry point, checks and reading path through the code.
  - [x] **Historical implementation.** Explain behavior at a pinned revision with source from that tree.
  - [x] **Change attribution.** Distinguish first appearance in inspected ancestry, arrival on the selected branch and first tagged release. Account for merges, renames, reverts, reintroductions, coverage limits and ambiguous candidates.
  - [x] **Version comparison.** Explain the observable difference and supported compatibility implications with evidence from both endpoints and the relevant changes.
  - [x] **Engineering rationale.** Cite recorded reasons available at the requested revision, label inference and identify what evidence would settle unresolved questions.

**Completion check.** Resolve `v1.0` and `v1.1`, answer the retry-policy question for each, show both sides of the change, withhold the later rationale at the merge, and explain why the production outcome remains unresolved. Keep the checks runnable independently of the web app.

Phase 1 was verified on PostgreSQL 18.7 with the retry fixture and a deterministic test provider. The runbook records the local model setup and the verification scope. [Phase 1 implementation and runbook](docs/phase-1.md)

## Phase 2 — Dependent features

**Objective.** Turn the core workflow into a reproducible application with source inspection, job visibility and enforceable access controls.

- [x] **Application API.** Expose repository and revision selection, coverage, job status, search, answers, comparisons and source lookup through FastAPI with authenticated requests and typed Pydantic responses. Use the proposed SQLAlchemy and Alembic stack for PostgreSQL persistence and migrations.
- [x] **Developer workspace.** Add Streamlit panels for repository and revision selection, indexing coverage, questions, version comparison and source or diff inspection. Show selected passages, revision labels, candidate origins and rankings in the evidence view. Host the evaluation view once Phase 4 produces results.
- [x] **Saved answers and exports.** Keep original commit scope and source references when branches move. Recheck access on queries, citation opens, saved answers and exports. Restrict job credentials and repository access to the server side.
- [x] **Incremental indexing.** Reuse unchanged text and update occurrences for changed or moved files. Once embeddings are available, reuse them only when the complete input and model configuration match, including any path or context in the input. Keep reuse within repository access boundaries and stage incremental updates before publication.
- [x] **Inference data controls.** Let users control which excerpts can reach enabled external providers. Support path exclusions, excerpt minimization and redaction, and document residual risk. Keep raw source and prompts out of routine logs. Restrict diagnostic traces and document retention.
- [x] **Operational limits and recovery.** Add repository size limits, request quotas, job timeouts and token budgets. Report partial indexing, missing revisions and dependency failures. Keep search available during generation outages and exercise recovery in automated tests.
- [x] **Revocation and disconnection.** Deny further access on revocation. On disconnection, remove derived chunks, embeddings, cached answers and temporary copies under a documented deletion policy. Explain backup retention. Enable private ingestion only after access enforcement, revocation and deletion pass end-to-end tests.
- [x] **Demo and delivery.** Package the API, workspace, database and worker with Docker Compose and health checks. Run deterministic checks in GitHub Actions. Make the retry fixture reproducible from a clean setup and select a second independently maintained public repository for the evaluation. Document setup, architecture and data handling.

The public demo starts with selected public or purpose-built repositories. Wider language support, linked PR discussions, richer symbol relationships and MCP are future extensions. If linked discussions are added, date them separately and exclude later edits from strict historical answers when their earlier contents cannot be verified. Repository writes, automated repair, CI failure investigation, autonomous code review, fine-tuning and multi-agent orchestration are outside the first release.

**Completion check.** Run the public demo from a clean setup, inspect a historical citation and index job in the UI, and verify that a failed update preserves the previous index and an unavailable generator leaves search usable. Final release follows the evaluation checks in Phase 4.

Phase 2 passed the PostgreSQL and Streamlit integration suite and a clean Compose smoke test. [Phase 2 runbook](docs/phase-2.md)

## Phase 3 — Alternate RAG approaches

**Objective.** Build the manifesto’s retrieval configurations in order behind a shared interface so each change can be measured in Phase 4.

- [x] **R0 — Lexical, fixed passages.** Register the Phase 1 baseline as a reproducible run with full-text search and exact lookup for identifiers, paths and error codes.
- [x] **R1 — Dense, fixed passages.** Add a configurable embedding interface and pgvector search over the same passages as R0. Record model configuration and index metadata so we can compare dense and lexical retrieval while keeping passages fixed.
- [x] **R2 — Dense, structured passages.** Search Python, Markdown, test and configuration passages using the same dense retrieval setup as R1. This comparison isolates the effect of structure-aware chunking.
- [x] **R3 — Hybrid, structured passages.** Run lexical and dense search over the structured corpus. Combine rankings with reciprocal rank fusion and preserve exact hits and candidate origins. Compare with R2 to measure what lexical evidence adds.
- [x] **R4 — Hybrid with cross-encoder.** Add a configurable cross-encoder that reranks R3 candidates. Record the model and latency to compare quality and cost on the same candidates.
- [x] **R5 — R4 with indexed changes.** Add searchable change records and parent diffs with parent identities, old and new paths and hunk locations. Apply the same ancestry and access rules. Use the same historical cases as R4 to measure the effect of adding change evidence to the corpus.

- [x] Keep access and revision rules identical across configurations. Hold the generator, prompt, context budget and corpus fixed wherever the comparison allows. Record intentional differences for structure-aware passages and the added change corpus.
- [x] Record candidate ranks, provenance, configurations and run versions. Demonstrate incremental embedding reuse after a small change. Leave model provider and version selection configurable and use evaluation results to select a default retrieval approach.

**Completion check.** Run R0–R5 with fixed settings on the same development questions, reproduce each configuration, and verify that every variant excludes out-of-scope evidence. Tuning follows the held-out split and freeze in Phase 4.

Phase 3 passed all 30 development scope checks across R0–R5 using deterministic providers and PostgreSQL with pgvector. R0 remains the default pending Phase 4 evaluation. [Phase 3 runbook](docs/phase-3.md)

## Phase 4 — Evaluation and release verification

**Objective.** Measure retrieval and answer quality separately, compare configurations reproducibly, and publish the evidence for the release decision.

- [x] **Benchmark.** Expand the five starter answer keys into 50 manually verified cases using the fixture and a second public repository. Group related questions in the same split. Freeze the held-out set before tuning and record its version.

  | Question category | Cases |
  | --- | ---: |
  | Current implementation | 15 |
  | Historical change identification | 10 |
  | Version comparison | 10 |
  | Engineering rationale | 10 |
  | Insufficient evidence | 5 |
  | **Total** | **50** |

- [x] **Case records.** Pin repository, resolved commits and allowed history. Record expected facts, graded relevance, acceptable alternatives, stable source spans or diffs, forbidden future evidence and scoring rubrics. Cover a later fix, an unrelated branch with a similar symbol, a revert, a rename and a misleading commit message.
- [x] **Retrieval evaluation.** Run R0–R5 under controlled settings. Report Recall@5, mean reciprocal rank, nDCG@10 and retrieval scope violations. Keep ranks and source locations available for inspection.
- [x] **Answer evaluation.** Score commit attribution, answer correctness, citation support, citation coverage, cited-evidence scope violations and abstention. Check both whether the system declines unsupported conclusions and whether it answers the parts with evidence.
- [x] **Operating cost.** Record indexing time, storage, token use, provider cost per answer, and median and p95 latency.
- [ ] **Developer effort.** Collect paired participant timings for Git and IntelliRepo. The scoring tool is ready. No participant results have been collected.
- [x] **Regression jobs.** Run deterministic scope, citation integrity, indexing and ranking checks on proposed changes. Run live model evaluations in a separate budgeted job. Record model, prompt, dataset, parser and index versions, compare with the last accepted baseline and inspect regressions by case. Review user corrections as candidates for regression tests.
- [x] **Results and failure analysis.** Publish the benchmark, scoring procedure, configurations, per-category and overall results with denominators, limitations and at least one detailed failure analysis. Add the results to the evaluation view and use the measured tradeoffs to decide which retrieval configuration to ship.
- [x] **Release verification.** Reproduce the documented demo from a clean deployment and verify access, revocation and unavailable-dependency behavior for enabled features. Block release on any observed unauthorized disclosure, invented source reference or use of forbidden future evidence.

**Completion check.** Another developer can run the demo, verify its citations and reproduce the reported comparison from the documented benchmark and configurations.

[Phase 4 report and reproduction steps](docs/phase-4.md) · [Frozen benchmark](examples/benchmark/v1.json) · [CPU retrieval comparison](examples/benchmark/results.json) · [Answer pilots](examples/benchmark/answers.json)

The comparison covers 50 cases per strategy and a separate ten-case sample per generator configuration. R0 remains the demo default. R5 led held-out retrieval in the measured environment. The developer study and independent review remain open.

The [llama.cpp profile](docs/llama-cpp.md) adds a separate [Jina retrieval comparison](examples/benchmark/jina.json) and [Qwen2.5-Coder answer pilot](examples/benchmark/coder.json). Jina R5 reached 59.4% Recall@5 across 30 held-out cases. The paired generator conveyed 5 of 23 required facts in ten pilot questions. Keep the profile optional pending further answer-quality work.
