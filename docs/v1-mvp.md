# IntelliRepo v1.0 MVP engineering report

**Status: Feature-complete for the first MVP. Independent release validation is pending.**

IntelliRepo helps a developer answer three questions about a Python repository. What did the code do at a particular revision? Which change introduced that behavior? What explanation was actually available at the time? The application returns inspectable source lines and parent-relative diffs before offering an optional generated explanation.

**Release decision.** Conclude the four planned engineering phases and keep the model-free demo as the default. The strongest measured search profile recovered 72.7% of expected evidence groups in the first five positions on average. Generated answers still made factual mistakes. Keep generation opt-in, preserve source navigation and spend the next validation effort on independent reproduction and review.

**Version boundary.** This report covers the work committed after checkpoint `6ffb64e`, including the subsequent model trials and documentation. The checkpoint alone omits those additions. The `v1.0.0` tag awaits independent validation and sign-off. The `v1.0` and `v1.1` tags used in examples belong to the sample repository.

[Run the demo](setup-and-operations.md) · [Inspect the measurements](#evaluation-results) · [Check release readiness](#release-readiness) · [Review the closure checklist](#closure-checklist)

## What a developer can do

The first release is designed for maintainers tracing a change, contributors learning a codebase and reviewers checking whether an explanation agrees with a specific release. It reads selected public and demonstration repositories. It leaves the source checkout unchanged.

| Developer task | What the MVP provides |
| --- | --- |
| Locate an implementation | Search a published revision, inspect the resolved Git commit and open the exact source interval. |
| Trace a change | Choose reachable history or first-parent history, inspect a merge against a particular parent and follow renamed files. |
| Compare releases | Select before and after revisions, inspect both trees and open the relevant patches. |
| Investigate intent | Separate observed behavior, documented rationale, inference and unresolved questions. Check each claim against its citations. |
| Maintain a searchable repository | Preview the authorized scope, queue a refresh, inspect coverage and continue using the prior publication if a refresh fails. |
| Preserve or share work | Save a response under the current account, reopen evidence at the original snapshot and export JSON. Managers control repository grants. |
| Compare search methods | Explore the published benchmark by model profile, strategy, category, split and individual question in **Evaluation**. |

### A demonstration that exposes the hard part

On the `retry` fixture, ask **“Where is `should_retry` implemented?”** at both tags. At `v1.0` the implementation is in `client.py`. At `v1.1` it is in `transport/client.py` and permits a retry only after a timeout on the first attempt for GET or HEAD. The test rejects POST.

Now inspect the merge at `v1.1^`. The patch establishes the restriction. The duplicate-order risk note appears later, so an answer scoped to the merge must withhold that note. Even at `v1.1`, the warning and test cannot establish whether production duplicates went down. That conclusion requires operational evidence. The [first investigation](setup-and-operations.md#first-investigation) walks through the dashboard. The [fixture guide](phase-1.md) covers Git expressions beyond the published ref picker.

## Four phases delivered

| Phase | Engineering objective | Evidence of completion |
| --- | --- | --- |
| [1 · Core](phase-1.md) | Resolve revisions and retrieve trustworthy evidence. | Pinned Git objects, scoped ingestion, Python and Markdown parsing, lexical search, parent-aware citations and search fallback. |
| [2 · Application](phase-2.md) | Make the workflow usable by multiple authorized accounts. | FastAPI, Streamlit, grants and revocation, saved responses, incremental publication, worker recovery and Docker Compose. |
| [3 · Retrieval](phase-3.md) | Compare alternative retrieval designs on the same historical scope. | Versioned embeddings, exact vector search, structured passages, rank fusion, reranking, direct change retrieval and replayable traces. |
| [4 · Evaluation](phase-4.md) | Measure retrieval and generation separately and verify deployment. | Frozen benchmark, scored matrices, reviewed pilots, dashboard reports, regression workflows and clean deployment checks. The human timing study is still open. |

The [roadmap](../ROADMAP.md) records implementation milestones. The [Phase 4 commit history](phase-4.md#48-phase-4-commit-history) indexes the 13 checkpoint commits after `4683345`. The later experiments extend those measurements without changing the demo default.

## Architecture and engineering decisions

### Application and deployment

```mermaid
flowchart LR
    Browser["Developer browser"] --> UI["Streamlit workspace"]
    UI --> API["FastAPI"]
    API --> DB[("PostgreSQL and pgvector")]
    API --> Providers["Optional local model services"]
    Worker["Index worker"] --> DB
    Worker --> Git["Selected Git checkout"]
    CLI["Operator CLI"] --> Git
    CLI --> DB
    CLI --> Providers
    API --> Reports["Bundled public reports"]
```

FastAPI owns authenticated application requests, repository scope and provider configuration. Streamlit gives developers one place to inspect evidence, jobs, saved answers and experiments. SQLAlchemy manages connections, Alembic versions the schema and PostgreSQL stores publications, permissions and search data together. Using pgvector keeps vector queries alongside the revision and repository filters. The operator CLI has direct database access and belongs on a trusted machine.

Docker Compose runs the database, bootstrap task, API, worker and workspace for a model-free demonstration. For local inference the tested setup places the API and model processes on the same host, with PostgreSQL in Docker. A container’s loopback address does not reach the host’s model servers.

### Ingestion and publication

```mermaid
flowchart TD
    Policy["Catalog path, refs and limits"] --> Plan["Preview scope and pin commits"]
    Plan --> Queue["Queue ingestion job"]
    Queue --> Worker["Read trees, blobs and parent diffs"]
    Worker --> Stage["Reuse eligible text and stage new occurrences"]
    Stage --> Check{"Publication checks pass?"}
    Check -->|Yes| Publish["Publish snapshot with lexical search"]
    Check -->|No| Fail["Record failure and retain previous snapshot"]
    Publish --> Build["Optional retrieval build for embedding profile"]
    Build --> Index["Snapshot-specific semantic index"]
```

A reusable blob and its occurrence have different identities. A rename can reuse decoded content while retaining the correct historical path. Embedding reuse also requires the same registration, complete model input and profile. Publishing a new snapshot makes R0 available first. A separate retrieval build enables compatible semantic strategies for that publication.

### Retrieval and generation

```mermaid
flowchart LR
    Q["Question and revision view"] --> Scope["Resolve eligible commits and parents"]
    Scope --> L["Lexical candidates"]
    Scope --> D["Dense candidates"]
    L --> Select["Select or fuse rankings"]
    D --> Select
    Select --> Rank["Optional reranking"]
    Rank --> Packet["Bounded evidence packet"]
    Packet --> Inspect["Inspect source or diff"]
    Packet --> Draft["Optional structured claims"]
    Draft --> Check{"Application citation checks pass?"}
    Check -->|Yes| Answer["Display claims and evidence"]
    Check -->|No| Inspect
```

Fixed passages give a repeatable baseline. Structured passages preserve useful boundaries such as functions and sections. Dense search can recover related concepts, while lexical ranking preserves exact names. Reciprocal rank fusion combines their orderings. Reranking scores each shortlisted candidate with the question. It cannot recover an omitted candidate. Generation operates on the selected packet and can fail without removing the underlying evidence.

### Local model roles

```mermaid
flowchart TD
    Text["Source, changes and questions"] --> Jina["Jina Code 0.5B on 18081"]
    Jina --> Vectors["Dense retrieval with pgvector"]
    Vectors --> Pool["Hybrid shortlist with lexical hits"]
    Pool --> Rerank["Qwen3-Reranker 0.6B on 18082"]
    Rerank --> Evidence["Eligible excerpts and evidence IDs"]
    Evidence --> Qwen["Qwen3.5-9B on 18080"]
    Qwen --> Claims["Structured draft for verification"]
```

The local trials use llama.cpp because the project can pin GGUF revisions and checksums, choose pooling, constrain generation to the available evidence IDs and control GPU offload per role. Existing Ollama adapters remain available for locally installed generators and embedders. The project did not benchmark identical weights through both engines, so the measurements do not establish a runtime speed advantage.

Local inference keeps the experiment on the workstation and avoids external provider charges. An optional hosted provider requires operator configuration, repository permission and an explicit request. It introduces data-sharing and provider-retention considerations. The documented demo and host presets leave it disabled.

### Authentication and evidence verification

```mermaid
flowchart TD
    Token["Bearer token"] --> Grant{"Account and repository access valid?"}
    Grant -->|No| Deny["Reject request"]
    Grant -->|Yes| Search["Resolve authorized snapshot and scope"]
    Search --> Packet["Build evidence packet and run key"]
    Packet --> Inspect["Inspect evidence locally"]
    Packet --> Local["Request local generation"]
    Packet --> Share{"External use enabled and selection current?"}
    Share -->|No| Stop["Block external request"]
    Share -->|Yes| Filter["Apply selected IDs, exclusions, redactions and limits"]
    Filter --> Remote["External generator"]
    Remote --> Verify["Validate claims and reopen cited locations"]
    Local --> Verify
    Verify --> Result["Return checked result or search fallback"]
```

An evidence ID such as `E2` is meaningful within one ordered packet. For R1–R5 the API requires the reviewed run key for external sharing and rejects a changed packet. Access checks apply again when reopening saved answers, citations and exports. Already downloaded exports are independent copies. Source and saved responses persist in PostgreSQL. Keep credentials and private traces out of published results.

### Evaluation workflow

```mermaid
flowchart TD
    Labels["Frozen questions, scopes and reference facts"] --> Git["Verify labels against Git"]
    Git --> Scratch["Publish isolated benchmark snapshots"]
    Scratch --> Matrix["Run six strategies per question"]
    Matrix --> Integrity["Check scope, trace and source references"]
    Integrity --> Scores["Score the ordered packet"]
    Scratch --> Pilot["Generate ten answers without labels"]
    Pilot --> Review["Review facts, errors, citations and declines"]
    Scores --> Report["Publish locations, metrics and reviewed digests"]
    Review --> Report
    Report --> View["Authenticated Evaluation tab"]
```

The benchmark checks the retrieval system against independent Git walks. Source identity can be verified mechanically. Whether a cited passage justifies the prose requires a separate judgment. Deterministic ranking checks run in ordinary CI. A manually dispatched workflow runs the pinned CPU evaluation. The local GPU trials are separate from those jobs.

## Configuration decision

| Use | Configuration | Reason |
| --- | --- | --- |
| Default demo | R0 with no generator | Runs without model weights and keeps source inspection available. |
| Original local preset | Qwen2.5-Coder 7B, Jina 0.5B and CPU TinyBERT | Preserves the [checkpoint configuration](../examples/llama.env.example) and existing comparison. |
| Preferred model-enabled search | R5 with Jina Code 0.5B Q8_0 and Qwen3-Reranker 0.6B Q8_0 | Highest measured R5 recall, reciprocal rank and graded ranking score. |
| Optional generator for that search | Qwen3.5-9B Q4_K_M through llama.cpp, 800 output tokens | The [three-server preset](../examples/llama-jina05-qwen.env.example) completed all ten pilot questions. Verify each answer. |
| Highest pilot fact coverage | Qwen3.5-9B at 800 tokens with Jina 0.5B and TinyBERT | Covered 19 of 23 expected facts in the sample. |

This recommendation leaves the existing defaults intact. Selecting a profile in **Evaluation** changes the displayed report only. Follow the [operating guide](setup-and-operations.md) to change live providers.

## Evaluation results

The [frozen dataset](../examples/benchmark/v1.json) contains 50 questions and 118 acceptable evidence locations. The 20 development questions cover the retry fixture and six Click cases. All 30 held-out questions come from other Click families. Each live retrieval profile includes 300 case–strategy runs. The five profiles therefore represent 1,500 recorded runs on the same 50 questions. The deterministic test fixture is separate.

### Six strategies on the preferred search profile

The [Jina 0.5B and Qwen3 report](../examples/benchmark/jina05-qwen.json) provides the following measurements. Recall@5 averages the fraction of expected evidence groups found in the first five positions. MRR rewards an early first hit. nDCG@10 rewards early, highly relevant evidence. Times cover search and packet assembly, excluding generation and index construction.

| Strategy | Retrieval method | Recall@5 | MRR | nDCG@10 | Median / p95 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| R0 | Fixed lexical passages | 38.3% | 0.381 | 0.347 | 32.2 / 88.7 |
| R1 | Fixed dense passages | 51.7% | 0.518 | 0.449 | 44.6 / 123.0 |
| R2 | Structured dense passages | 55.0% | 0.571 | 0.503 | 61.5 / 137.3 |
| R3 | Structured lexical and dense fusion | 54.0% | 0.564 | 0.490 | 106.1 / 252.2 |
| R4 | Rerank the fused shortlist | 69.0% | 0.694 | 0.608 | 247.1 / 431.9 |
| R5 | Also rank eligible indexed changes | 72.7% | 0.746 | 0.669 | 237.4 / 567.6 |

### Five R5 retrieval profiles

Each row links to its underlying report. The index columns measure the Click retrieval build and incremental database storage for that run. Index storage excludes downloaded models.

| Embeddings + reranker | Recall@5 | Held-out Recall@5 | MRR | nDCG@10 | Median / p95 ms | Index s | Index MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [MiniLM + TinyBERT](../examples/benchmark/results.json) | 63.0% | 55.0% | 0.676 | 0.595 | 91.5 / 221.5 | 117.8 | 163.0 |
| [Jina 0.5B + TinyBERT](../examples/benchmark/jina.json) | 64.7% | 59.4% | 0.733 | 0.635 | 145.8 / 370.8 | 88.9 | 176.5 |
| [Jina 1.5B + TinyBERT](../examples/benchmark/jina15.json) | 61.0% | 53.3% | 0.711 | 0.608 | 168.2 / 298.1 | 149.8 | 198.1 |
| [Jina 1.5B + Qwen3](../examples/benchmark/jina15-qwen.json) | 65.0% | 56.7% | 0.705 | 0.616 | 246.1 / 582.6 | 148.4 | 198.1 |
| [Jina 0.5B + Qwen3](../examples/benchmark/jina05-qwen.json) | 72.7% | 72.8% | 0.746 | 0.669 | 237.4 / 567.6 | 90.5 | 176.5 |

With Jina 0.5B fixed, switching from TinyBERT to Qwen3 improved R5 recall by **8.0 percentage points** and added about **92 ms** to median search time. Eight cases improved, one declined and 41 tied. The two runs matched on all 130 R4/R5 candidate sets across cases and comparison sides. The larger embedder cost more to index and underperformed the smaller one on R5 with either reranker.

### Seven generation pilots

Each pilot asks the same ten questions, one per repository and category. “Accepted” means the response passed application validation. “Facts” counts the 23 expected facts across all ten questions, including fallbacks. “Errors” counts material claim errors. “Support” counts supported claim–citation pairs. “Declines” measures the three cases requiring an explicit limit on what the evidence can establish. Times include retrieval, generation and application validation.

| Generator | Retrieval | Output tokens allowed | Accepted | Facts | Errors | Support | Declines | Median / p95 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Qwen2.5 1.5B](../examples/benchmark/answers.json) | R0 | 384 | 7/10 | 1/23 | 12 | 13/59 | 0/3 | 40.76 / 131.45 |
| [Qwen3 4B](../examples/benchmark/answers.json) | R0 | 384 | 7/10 | 9/23 | 5 | 53/84 | 1/3 | 11.99 / 18.54 |
| [Qwen3 4B](../examples/benchmark/answers.json) | R5 MiniLM + TinyBERT | 384 | 8/10 | 13/23 | 6 | 59/94 | 2/3 | 11.31 / 16.75 |
| [Qwen2.5-Coder 7B](../examples/benchmark/coder.json) | R5 Jina 0.5B + TinyBERT | 384 | 9/10 | 5/23 | 3 | 17/85 | 2/3 | 5.61 / 8.98 |
| [Qwen3.5 9B](../examples/benchmark/qwen35.json) | R5 Jina 0.5B + TinyBERT | 384 | 2/10 | 4/23 | 1 | 11/14 | 1/3 | 10.66 / 13.59 |
| [Qwen3.5 9B](../examples/benchmark/qwen35.json) | R5 Jina 0.5B + TinyBERT | 800 | 9/10 | 19/23 | 4 | 87/101 | 2/3 | 11.50 / 18.10 |
| [Qwen3.5 9B](../examples/benchmark/qwen35-jina05-qwen.json) | R5 Jina 0.5B + Qwen3 | 800 | 10/10 | 18/23 | 5 | 85/105 | 3/3 | 13.51 / 21.84 |

The 9B generator ran out of tokens on seven questions at 384 tokens. At 800 tokens it recovered seven responses with the same retrieval configuration. The 7B model has no equivalent 800-token control. The comparison cannot attribute the improvement to model size alone.

**Why retrieval and answer quality diverge.** With the 9B model held at 800 tokens, Qwen3 reranking helped the system decline an unsupported laptop timing estimate. It also returned an answer that correctly identified the Click merge and then incorrectly called the release commit that merge. In the retry comparison it claimed PUT and DELETE kept their previous behavior despite the GET and HEAD allowlist. The highest-recall profile covered one fewer fact and made one more material error than the TinyBERT profile. See the [case analysis](phase-4.md#410-jina-05b-with-qwen3-reranking-and-qwen35-generation).

## Resources, costs and limits

The local trials used an RTX 4060 Laptop GPU with 8,188 MiB of VRAM. Q4_K_M generators and Q8_0 retrieval models allowed experiments within a limited memory budget. The measurements below are GPU-wide samples taken every 500 ms. They can miss short peaks and depend on what else is running.

| Resident models | Placement and workload | Peak MiB | Headroom MiB |
| --- | --- | ---: | ---: |
| 9B + Jina 0.5B + TinyBERT | CPU reranker, both generation budgets | 6,434 | 1,754 |
| 7B + Jina 1.5B + TinyBERT | CPU reranker, generator idle during retrieval | 7,330 | 858 |
| 9B + Jina 1.5B + Qwen3 | 19 generator layers on GPU, retrieval and one integration answer | 7,722 | 466 |
| 9B + Jina 0.5B + Qwen3 | Full GPU offload requested, retrieval and ten answers | 7,894 | 294 |

The preferred three-server setup needs about 6.9 GB of weight files plus the runtime, database, source checkout and download space. Host RAM and latency requirements depend on how many layers run on CPU. Lower the generator layer count or move embeddings to CPU if other applications need GPU memory. The larger Jina trial used a different placement, so its lower peak does not imply a smaller model footprint.

The measured local pilots incurred **$0 in external inference fees**. They still consumed hardware capacity, electricity and operator time. No paired developer study has measured time saved. Median query latency cannot substitute for time spent finding and verifying an answer.

### Known limitations

- **Coverage.** The release focuses on selected public or demonstration repositories, Python source, tests, Markdown and selected configuration files. History depth, file size, exclusions and indexing limits can omit relevant evidence. Inspect coverage before interpreting an absence.
- **Evaluation.** The held-out split covers Click topics within one library. Repeated follow-up experiments have exposed those questions. Ten answers per pilot and one assistant reviewer provide limited evidence of performance on new repositories.
- **Generation.** A real citation can accompany an unsupported explanation. Treat motivations, production outcomes and merge attribution as claims to check. Preserve the ability to stop at the source.
- **Licensing.** Both Jina Code GGUF variants carry CC BY-NC 4.0 according to the [model inventory](models.md#model-inventory). Review rights before commercial use. Switching Jina sizes leaves the restriction in place.
- **Operations.** The supplied configuration targets trusted local development. Model ports have no IntelliRepo authentication. A shared deployment needs a protected network boundary, TLS, managed secrets and an operator-owned backup and recovery plan. The demo does not provide those production controls.

## Release readiness

The [manifesto’s ten readiness checks](../IntelliRepo_Manifesto.md#12-how-we-will-know-the-project-is-ready) require another developer to reproduce the demonstration without guidance. **Verified** below means the project has recorded local evidence for that individual check. **Implemented, awaiting independent validation** identifies behavior requiring further review of the user-visible result. Independent reproduction of the release as a whole remains open.

| Manifesto criterion | Assessment | Evidence or remaining check |
| --- | --- | --- |
| 1. Same question at two revisions | Verified | The [deployment check](../examples/release_check.py) searches both tags and checks commit identity and the implementation path. |
| 2. Branch, merge, rename and reversal | Verified | The [retry fixture](../examples/retry_history.py) and [Git tests](../tests/test_git.py) exercise the history. |
| 3. Comparison links and explains both versions | Implemented, awaiting independent validation | Both endpoints and a parent diff can be reopened. Independently check the generated comparison against the method guard. |
| 4. Later rationale stays out of earlier answers | Implemented, awaiting independent validation | Scope tests check source eligibility. Inspect the generated explanation at the merge for claims that go beyond that evidence. |
| 5. Uncertain motives and conflicting evidence | Implemented, awaiting independent validation | Claim labels and citations expose the reasoning available to the reader. The pilot still contains unsupported conclusions. |
| 6. Repeatable refresh and failed-update recovery | Verified | [Ingestion tests](../tests/test_phase1.py) and [reuse tests](../tests/test_phase3.py) cover preservation of the previous publication and profile-specific reuse. |
| 7. Access, revocation and unavailable dependencies | Verified | [Application tests](../tests/test_phase2.py) and the isolated deployment check cover grants, saved evidence, disabled inference and a stopped database. |
| 8. Inspectable benchmark and scoring | Verified | The dataset, five retrieval reports, seven pilot reviews, [scoring code](../intellirepo/evaluation/metrics.py) and dashboard are available. |
| 9. Clean deployment with sample data | Verified | The disposable Compose release check passed locally using the offline build target. A fresh checkout of the final commit still needs independent reproduction. |
| 10. Documentation and failure analysis | Verified | Setup, architecture, data handling, measured tradeoffs and [retrieval failure analysis](phase-4.md#44-retrieval-results-and-decision) are documented. |

**Verification record.** The latest recorded PostgreSQL and pgvector suite passed 49 tests. The isolated host check also built the vector index, exercised R5, loaded the evaluation report and saved a local answer. Across the five live matrices the saved runs report zero scope violations, trace mismatches or invalid references. The seven pilot summaries report zero invented or out-of-scope references. Finite checks cannot establish that such failures are impossible.

**Release blockers.** Any observed unauthorized disclosure, invented source reference or use of forbidden future evidence blocks release. Investigate the case, fix the cause and rerun the relevant checks. Resource constraints justify stopping model optimization. They do not relax these boundaries.

**Deferred.** Paired Git versus IntelliRepo participant timings remain an open roadmap item. The [effort tool](../intellirepo/evaluation/effort.py) can score verified pairs when collected. Keep productivity claims out of release materials until those results exist.

**Outside v1 scope.** Repository writes, automated repair, CI failure investigation, autonomous code review, fine-tuning and multi-agent orchestration remain outside the first release.

## Proposed follow-up work

These milestones describe priorities without delivery dates or release commitments.

| Milestone | Proposed work | Evidence to collect |
| --- | --- | --- |
| v1.1 | Improve grounding, context selection and concise answers. | Repeat 7B and 9B at identical budgets on matched packets. Check unsupported claims and timeouts. |
| v1.2 | Extend evaluation beyond the current questions. | Fresh repositories, independent answer reviews and paired developer timings including failed attempts. |
| v1.3 | Improve candidate recovery and extend language support. | Cases where the necessary source never reached the shortlist, plus language-specific parser and citation tests. |
| v2.0 | Explore richer symbol relationships, dated discussion links, integrations and deployment controls. | Demonstrate a concrete developer task for each extension while preserving access and revision boundaries. |

## Closure checklist

- [ ] Reconcile the roadmap with the latest model results and keep the participant study explicitly deferred.
- [ ] Finalize the README and public guides. Verify that all linked presets, benchmark files and setup instructions are included in the release candidate.
- [x] Review and commit the outstanding model, evaluation, test and documentation changes in dependency order. Exclude credentials, local weights and raw traces.
- [ ] Have another developer start from the proposed release commit, follow the setup guide unaided, reproduce the retry scenario and check the comparison, uncertainty labels and access behavior.
- [ ] Reproduce the benchmark comparison, review regressions by case, record any discrepancies and clear all release blockers.
- [ ] Record the independently verified commit and create the `v1.0.0` release tag only after sign-off.
- [ ] Carry deferred measurements and improvements into the backlog with their proposed acceptance checks.

## Documentation index

| Reader goal | Start here |
| --- | --- |
| Understand the original promise and implementation order | [Manifesto](../IntelliRepo_Manifesto.md) · [Roadmap](../ROADMAP.md) |
| Start the application and use the dashboard | [Setup and operations](setup-and-operations.md) |
| Inspect Git history and citations | [Phase 1](phase-1.md) |
| Understand service boundaries, retention and access | [Phase 2](phase-2.md) |
| Compare retrieval strategies and indexes | [Phase 3](phase-3.md) |
| Reproduce evaluation and inspect release checks | [Phase 4](phase-4.md) · [Benchmark files](../examples/benchmark/) |
| Choose a model and run local inference | [Model selection](models.md) · [llama.cpp setup](llama-cpp.md) |

**Conclusion.** The MVP delivers a complete path from a revision-specific question to verifiable source evidence. Its experiments show where a better ranking helps and where generated explanations still fail. The next release decision depends on independent verification of that workflow.
