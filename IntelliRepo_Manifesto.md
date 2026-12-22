# IntelliRepo
## A manifesto for understanding software through its history

**Moksh Chugh · Founding edition · 23 December 2026**

> Every explanation of software belongs to a version. Every claim about its past should lead back to evidence.

A developer opens a service and finds a retry loop that seems unnecessary. The surrounding code explains how it works. A test shows what happens when the first request times out. Three releases earlier, a change removed retries for one class of requests. The reason lives in a short design note beside the change.

The developer has a decision to make. Is it safe to simplify this code?

IntelliRepo exists to help people reach that decision with the relevant evidence in front of them. We want a developer to be able to follow a behavior from its present implementation through the changes that shaped it, inspect the original sources, and recognize where the record ends.

This document defines our commitments and a proposed first release. It describes intended behavior. All benchmarks, milestones and release criteria below are plans until we publish measured results.

---

## 1. What we believe

**Software has a history, and that history changes the meaning of the code.** A function that looks redundant today may preserve compatibility with an older client. A seemingly cautious default may have appeared during an incomplete migration. Understanding a system requires knowing which version an explanation describes.

**Developers deserve to see the evidence.** Every material claim should lead to the smallest useful source passage, with enough context to challenge our interpretation. A developer should be able to disagree with an answer and use its citations to arrive at a better one.

**Intent deserves special care.** A diff can establish that a developer added a timeout. A design record may explain why. When only the diff survives, the motivation remains an inference. We will make that distinction visible.

**An unanswered question can be a useful result.** “The earliest indexed release already contains this behavior” tells a maintainer where the search stopped. A fabricated introduction date sends them in the wrong direction.

**Every retrieval decision is a hypothesis we can test.** We will compare search strategies using the same questions and evidence. A simpler approach that performs as well earns its place in the product.

**The engineer retains judgment.** IntelliRepo helps people read, verify and reason about software. Developers decide what to change.

## 2. The product promise

IntelliRepo is a read-only repository intelligence application built around evaluated retrieval-augmented generation (RAG). A developer selects a repository and revision, asks a question in ordinary language and receives an explanation linked to source code, tests, documentation and Git history.

We will support five kinds of work.

| Developer question | What an adequate answer contains |
| --- | --- |
| Where does a request get validated? | The entry point, relevant checks and the path a reader should follow through the code. |
| What did validation do in v1.4? | The implementation at the resolved v1.4 commit, with historical line references. |
| Which change introduced this behavior? | A candidate change, the relevant parent comparison, the search boundary and any ambiguity. |
| What changed between two releases? | Paired before-and-after evidence, the observable difference and any compatibility implications. |
| Why did the team change it? | Recorded rationale where available, clearly labelled inference elsewhere, and unresolved questions. |

The first useful outcome is a developer opening the right file at the right revision. The deeper outcome is a developer understanding why that file matters to the change they are considering.

## 3. Who we build for

- **A new contributor** needs a short reading path through an unfamiliar repository. We should explain one feature end to end and let them inspect each step.
- **A maintainer** needs to understand the historical constraints behind a proposed change. We should surface earlier implementations, tests and decision records, including evidence that challenges the apparent explanation.
- **A reviewer** needs to compare two revisions without losing sight of unchanged code that still governs behavior. We should show which conclusions follow directly from the diff and which depend on surrounding code.
- **An engineer evaluating the system** needs to reproduce an answer, inspect retrieval rankings and identify whether a mistake came from ingestion, search or generation.

These users share one need. They want to spend less time locating evidence while preserving their ability to verify it.

## 4. A worked example of the experience

Consider a fictional Python client. The following revisions and references are illustrative.

| Revision | Evidence in the repository |
| --- | --- |
| A · v1.0 | The client retries every timed-out request once. |
| B · feature branch | A change restricts automatic retries to GET and HEAD. A test checks that POST is sent only once. |
| C · main | The feature branch merges. The first parent still has the old behavior. |
| D · v1.1 | A design note explains that automatic retries could duplicate orders. |

A maintainer asks, **“When did we stop retrying POST requests, and why?”**

A satisfactory answer at D would read as follows.

> The restriction first appears in the inspected feature history at B. It reaches main at merge C. The v1.1 client retries only GET and HEAD after a timeout. The accompanying test expects a single POST attempt.
>
> The design note at D records the risk of duplicate orders. That explanation was documented after the implementation changed.
>
> **Inspect** — B against its parent, client.py lines 42–53 · B, test_client.py lines 81–96 · C against its first parent · D, docs/retries.md lines 8–14.

Now ask **“What rationale was documented as of C?”** The answer must change. The system can explain the test and the restriction. It must withhold the later note. It may offer duplicate orders as a possible explanation if clearly labelled as inference and supported by the available evidence.

Ask **“Did this eliminate all duplicate orders in production?”** The repository evidence is insufficient. A useful response names what would settle the question, such as production observations or an incident review.

This example is also a release test. The same question asked at different points in history should produce different answers when the available evidence changes.

## 5. The rules of historical accuracy

### Resolve the question before retrieving evidence

A branch name can move. Every request resolves its target to an immutable commit ID and displays that revision. A comparison resolves both endpoints. A saved answer retains its original scope when the branch advances.

If a user asks about “the previous version,” IntelliRepo should identify whether that means a parent commit or an earlier release. When the distinction changes the answer, it should ask for clarification or present the alternatives.

### Preserve the difference between three views

| View | Eligible evidence |
| --- | --- |
| Snapshot | Files present in the selected tree. A removed function is absent even if its text remains indexed. |
| History through a commit | Reachable changes up to that commit, with the selected branch interpretation and coverage shown. |
| Comparison | Two explicitly labelled snapshots and their relevant changes. Evidence from each side stays identifiable. |

Git history can branch and merge. We will use parent relationships to establish ancestry. Dates help readers navigate the timeline. They cannot establish that a change was present on a branch.

For questions about introduction, distinguish first appearance in inspected ancestry, arrival on a particular branch and first tagged release containing the behavior. Each answer requires different evidence. A last-edit annotation alone cannot settle any of them.

### Respect the limits of the record

- Trace renamed or moved files where the evidence supports continuity. Call out uncertain matches.
- Consider reverts and reintroductions. An earlier addition does not establish continued presence.
- Compare merge commits against the relevant parents and identify the comparison used.
- Disclose shallow histories, excluded files, missing revisions, parsing failures and any cap on indexed commits.
- Treat external discussions as separately dated evidence. Exclude later edits from strict historical answers when their earlier contents cannot be verified.
- When history has been rewritten or a source is unavailable, show that limitation and preserve the identity of the version originally consulted.

## 6. How we answer

Every answer should start with the finding. The reader can then inspect the version, evidence and limits without wading through a transcript of internal processing.

| Evidence status | What we will say |
| --- | --- |
| Observed | The selected code, test, configuration or diff directly shows this fact. |
| Documented | A source explicitly records a decision or rationale. We identify who or what recorded it when relevant. |
| Inferred | The evidence suggests an interpretation. We explain the supporting facts and plausible alternatives. |
| Unresolved | The available evidence is missing, incomplete or contradictory. We say what additional evidence would help. |

A test establishes an expectation. A test result from the relevant environment can establish what happened in that run. Static analysis alone leaves runtime behavior uncertain. If documentation and implementation disagree, we will cite both and state the disagreement.

Each citation should retain repository identity, full commit ID, path and line range or diff hunk. The interface may abbreviate IDs for readability. For deleted code, link to the parent version and the removal diff. For changed behavior, cite both sides when needed.

The backend will verify that cited locations exist in the permitted revision and match the retrieved passage. A separate evaluation will assess whether those passages actually support the claim. A working link alone proves little about the answer.

## 7. The retrieval system we intend to build

The central engineering question is whether version-aware retrieval helps developers answer historical questions more accurately at an acceptable cost.

### Ingestion and indexing

1. **Connect and scope.** Record the authorized repository, requested revisions, supported file types and indexing limits. Show the planned coverage before processing.
2. **Read the history.** Store commit identities, parent edges, tags and file changes. Associate each diff with its parent so the comparison remains interpretable.
3. **Parse the source.** Extract Python classes, functions, methods, imports and signatures. Split Markdown by heading. Preserve structure in configuration and tests. Fall back to bounded text passages for unsupported syntax and record that fallback.
4. **Separate contents from occurrences.** Store reusable text and embeddings separately from their paths, versions and line locations. Identical code can appear in multiple files. Every citation must lead to the correct occurrence.
5. **Build complementary indexes.** Exact identifiers, paths and error codes benefit from lexical matching. Embeddings support questions expressed in different words. Preserve structured metadata for both.
6. **Publish a consistent snapshot.** Stage changes until the required indexes and coverage checks are ready. On failure, keep the previous usable snapshot and show the indexing error. Repeated ingestion of the same revision should produce stable results.

For efficiency, reuse embeddings when the complete embedding input and model configuration match. If a file moves, update its locations. If the path or surrounding context forms part of the embedding input, recompute it. Reuse must never blur repository access boundaries.

### Retrieval and generation

1. Determine the intended view and resolve revision references.
2. Restrict eligible evidence by access rights, repository and revision before ranking.
3. Run lexical and semantic searches. Preserve exact symbol matches and record each candidate’s origin.
4. Combine rankings using reciprocal rank fusion. Test whether a cross-encoder improves the ordering enough to justify its latency.
5. Expand selected passages with necessary surrounding code, tests or parent diffs. Reserve room for both sides of comparisons.
6. Assemble a bounded evidence set. Compress repetitive material while retaining the sources behind each claim.
7. Generate the answer, check the citations and expose uncertainty. Fall back to inspectable search results if generation is unavailable.

An evidence view will show which passages were selected, from which revision, and how they ranked. This gives both users and developers a way to investigate poor answers.

## 8. How we will measure quality

We will evaluate retrieval separately from generation. A fluent answer can hide an incorrect search result. A correct search result can still be misinterpreted.

### The first benchmark

Our proposed starting set contains 50 manually verified questions. It is large enough to expose individual failure modes and small enough to review by hand. Results on this set describe the tested cases. Broader claims will require more repositories and independent evaluation.

| Category | Questions | Required evidence |
| --- | ---: | --- |
| Current implementation | 15 | Relevant definitions, callers, configuration or tests |
| Historical change identification | 10 | Candidate commits and parent comparisons |
| Version comparison | 10 | Correct passages from both endpoints |
| Engineering rationale | 10 | Explicit decision records or a clearly limited inference |
| Insufficient evidence | 5 | A documented reason the question cannot be settled |
| **Total** | **50** | |

Each case records the question, repository, resolved commit IDs, allowed history, expected facts, acceptable alternative evidence, disallowed future sources and a scoring rubric. Label evidence by stable source spans or changes so different chunking strategies can be compared fairly.

Include deliberate traps such as a later fix that reveals the answer, a similarly named function on an unrelated branch, a reverted change, a renamed file and a misleading commit message. Keep closely related questions together when splitting development and held-out cases. Freeze the held-out set before tuning.

### Controlled experiments

| Run | Retrieval configuration | Question under test |
| --- | --- | --- |
| R0 | Lexical search over fixed passages | How far can exact matching take us? |
| R1 | Dense search over the same passages | Which paraphrased queries benefit from embeddings? |
| R2 | Dense search over structure-aware passages | Does preserving code boundaries help? |
| R3 | Hybrid retrieval over structured passages | Does combining identifiers and meaning improve coverage? |
| R4 | R3 with cross-encoder reranking | Is the ranking improvement worth the latency? |
| R5 | R4 with change records and parent diffs | Which historical questions benefit from explicit change evidence? |

All configurations enforce the same access and revision boundaries. Compare R5 with R4 on the same historical cases and make the extra evidence source explicit. Keep the generator, prompt, context budget and corpus fixed wherever the tested change permits. Record any unavoidable differences.

### Scorecard

| Measure | Decision it informs |
| --- | --- |
| Recall@5 | How much required evidence survives in the first five results? |
| Mean reciprocal rank | How early does the first useful result appear? |
| nDCG@10 | Do the strongest passages rank above tangential ones? Use graded relevance labels. |
| Commit attribution | Did the answer identify an acceptable change for the requested interpretation of “introduced”? |
| Version violations | Did any retrieved or cited evidence fall outside the permitted scope? |
| Citation support and coverage | What fraction of citations support their claims, and what fraction of material claims have support? |
| Answer correctness | How many expected facts were conveyed accurately, and which material errors appeared? |
| Abstention | Did the system decline unsupported conclusions while still answering supported questions? |
| User effort | Can a developer find and verify the relevant source faster than with their existing workflow? |
| Operating cost | How do indexing time, storage, tokens, cost per answer and median and p95 latency change? |

Report results by question category alongside overall counts. Keep examples of failures in the evaluation report. With five unanswerable questions, one error changes that category’s score by twenty percentage points. Always show the denominator.

### Release discipline

Run deterministic tests for scope, citation integrity, indexing and ranking on every proposed change. Keep live model evaluations in a separate budgeted job and record model, prompt, dataset, parser and index versions. Compare against the last accepted baseline. Review regressions by case before adopting a new configuration.

An observed unauthorized disclosure, invented source reference or use of forbidden future evidence blocks the proposed release. Passing a finite suite cannot guarantee the absence of such failures in deployment. Publish limitations alongside results.

## 9. Trust, privacy and operational responsibility

A repository can contain years of sensitive information, including material absent from the current branch. Our design must account for the entire history we process.

- Begin the public demonstration with selected public or purpose-built repositories. Enable private ingestion only after testing access enforcement, revocation and deletion across the full pipeline.
- Keep credentials on the server. Recheck access when querying, opening a citation, reading saved answers or exporting results. Restrict background jobs to the same repository scope.
- Treat instructions embedded in files, diffs and commit messages as repository content. Ingestion reads data without running repository code, builds or installation scripts.
- Give users control over which material can reach external inference providers. Exclude sensitive paths, minimize excerpts, apply redaction and document residual risk.
- Keep raw source and prompts out of routine logs. Record operational metadata and restricted diagnostic traces with explicit retention periods.
- On disconnection, deny further access and remove derived chunks, embeddings, cached answers and temporary copies under a documented deletion policy. Explain any backup retention window.
- Apply repository size limits, request quotas, job timeouts and token budgets. Make failures visible and recoverable.

A useful service remains understandable during partial failure. If indexing is incomplete, label its coverage. If a model is unavailable, preserve search. If a requested version is missing, ask for a usable revision instead of silently answering from the default branch.

## 10. The engineering shape of the first release

We propose one modular Python application with a separate background indexing process. The retrieval and evaluation modules should have stable interfaces so they can be tested without the web application.

| Responsibility | Proposed implementation |
| --- | --- |
| Developer workspace | Streamlit for repository selection, questions, comparisons, source inspection and evaluation results |
| Application boundary | FastAPI and Pydantic for authenticated requests, typed responses and job status |
| Persistent state | PostgreSQL with SQLAlchemy and Alembic for repositories, versions, access, jobs and experiments |
| Search | PostgreSQL full-text search, exact identifier lookup and pgvector as the initial vector index |
| Code and history | Git object and diff access, Python AST, Markdown parsing and explicit fallback handling |
| AI | Interchangeable embedding, reranking and generation interfaces with recorded model versions |
| Delivery | Docker Compose, automated tests, GitHub Actions, health checks and a reproducible demo dataset |

These are starting choices. A new dependency should address an observed limitation. For example, a separate vector service earns consideration when measured retrieval or operational needs justify it. Model providers and specific model versions remain open.

## 11. What we will ship first

A developer should be able to complete one coherent journey in a deployed application.

1. Open a sample repository and see which revisions and files are indexed.
2. Ask where a feature is implemented and open the cited source.
3. Select an earlier revision and ask the same question.
4. Compare two versions and examine the relevant change.
5. Ask why it changed and see the distinction between documented purpose and inference.
6. Inspect a question the system cannot answer and understand why.
7. Open the evaluation view and compare retrieval strategies on reproducible examples.

The proposed first release prioritizes Python repositories, tests, Markdown and relevant configuration. A small purpose-built history can exercise hard cases. A second, independently maintained public repository can test whether the methods transfer beyond the example we designed.

### Proposed six-week sequence

| Week | Deliverable | Proof of progress |
| --- | --- | --- |
| 1 | Git ingestion, version model and initial answer keys | Resolve two tags and reproduce a parent diff in a test repository. |
| 2 | Structure-aware parsing, lexical search and citations | Open the correct historical file and line from a search result. |
| 3 | Embeddings, hybrid search and incremental indexing | Compare retrieval runs and demonstrate reuse after a small change. |
| 4 | Grounded answers and revision comparison | Complete the retry example, including the question that must remain unresolved. |
| 5 | Reranking, benchmark completion and failure analysis | Evaluate the frozen configurations and record tradeoffs. |
| 6 | Deployment, access tests, reliability checks and documentation | Run the public demo from a clean setup and publish the evaluation report. |

This is a planning estimate for one developer. If time tightens, reduce repository size, language coverage and optional integrations first. Preserve version correctness, source navigation and evaluation.

### Deliberate boundaries

Automated repair, CI failure investigation, repository writes, autonomous code review, fine-tuning and multi-agent orchestration sit outside this release. Future work may include wider language support, linked PR discussions, richer symbol relationships and an MCP interface. Each extension should improve a real developer task and come with a test that demonstrates its value.

## 12. How we will know the project is ready

The first release earns its designation when another developer can verify the following without the author guiding the demonstration.

- [ ] The same question at two revisions produces answers grounded in the correct source trees.
- [ ] A branch, merge, rename and revert are represented accurately in the test history.
- [ ] A comparison links both versions and explains the observable behavioral change.
- [ ] A later explanation stays out of an earlier historical answer.
- [ ] Unsupported motivation is labelled as uncertain, and conflicting evidence is visible.
- [ ] Reindexing unchanged content is repeatable, and a failed update leaves the previous index usable.
- [ ] Access boundaries, revoked access and unavailable dependencies have automated tests appropriate to enabled features.
- [ ] The benchmark, scoring procedure, configuration and measured results are available for inspection.
- [ ] A clean deployment can reproduce the documented demonstration with sample data.
- [ ] The project documentation includes setup, architecture, data handling, known limitations and at least one detailed failure analysis.

## 13. How we will make decisions

When choosing between features, ask which developer question becomes easier to answer, which evidence becomes easier to verify and which failure becomes less likely. Record the tradeoff in an architecture decision record. When a benchmark improves, inspect the cases that became worse. When a user corrects an answer, preserve the correction as a candidate regression test after review.

As an engineering portfolio, IntelliRepo should make its author’s decisions inspectable. A reviewer should be able to see why one indexing design was chosen, how a retrieval error was isolated, what an experiment cost and which limitation remains. We will report measured outcomes with their conditions and keep planned capabilities separate from shipped ones.

## Our closing commitment

A developer who asks “Why is this here?” deserves three things. Show the code that exists at the version they care about. Show the change that shaped it. Tell them how much of the reason the record actually preserves.

**That is the standard IntelliRepo will be built to meet.**
