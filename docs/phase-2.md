# Phase 2 application and delivery

Phase 2 runs the Phase 1 index behind an authenticated FastAPI service and a Streamlit workspace. The API and worker talk to PostgreSQL. The workspace talks to the API, which resolves repository scope, checks grants, and keeps Git paths and credentials on the server.

## 2.1 API and persistence

`intellirepo.api:create_app` exposes an authenticated application with typed query, evidence, job, and saved-answer responses. SQLAlchemy owns connections, Alembic versions the schema, and the index keeps its parameterized PostgreSQL queries. `python -m intellirepo index-init` adopts a Phase 1 database by finding its applied SQL files, then adds grants, saved answers, quotas, and source index versioning. The integration suite checks upgrades with an existing repository row.

The operator configures a server-side catalog of local checkouts classified as `public` or `demo`. The catalog fixes the path, full refs, indexing policy, and external inference permission. API users can select and query catalog repositories once granted access. Operators can activate catalog entries. Repository managers can preview, queue, share, revoke access, and disconnect. Removing or changing a catalog registration blocks normal API access until the mismatch is resolved. A manager can still disconnect that registration by name.

| Request | Purpose |
| --- | --- |
| `GET /health` | Check database and application schema readiness. |
| `GET /catalog`, `POST /catalog/{name}/activate` | Operator-only catalog listing and activation. |
| `GET /repositories`, `GET /repositories/{name}` | List accessible repositories, available published revisions, and coverage. |
| `GET /repositories/{name}/plan`, `POST /repositories/{name}/jobs` | Preview or queue the registered scope. |
| `GET /repositories/{name}/jobs`, `GET /repositories/{name}/jobs/{id}` | Read durable job state and coverage. |
| `POST /repositories/{name}/search`, `POST /repositories/{name}/ask` | Retrieve evidence or request generation. Both use the same revision rules. |
| `POST /repositories/{name}/evidence` | Reopen an evidence item using its original question, scope, snapshot, and ID. |
| `GET /repositories/{name}/saved` and its item, evidence, and export routes | Retrieve the requesting account’s saved responses and original citations. |
| `PUT` or `DELETE /repositories/{name}/grants/{account}` | Share or revoke repository access. |
| `DELETE /repositories/{name}` | Disconnect the repository and remove all application-managed index generations and saved answers for it. |

`/docs` exposes the generated request and response schemas. Use the evidence route with the exact search inputs and returned snapshot ID. Comparisons use `view: "comparison"` with a `revision` and `other`. The selected snapshot ID is the database publication, and each result contains the full Git commit IDs for its endpoints.

## 2.2 Workspace

Enter the token on the sign-in screen, select **Sign in**, then choose an accessible repository in the sidebar. **Overview** lists the available revisions and provides guided searches. See the [dashboard guide](setup-and-operations.md#operate-the-dashboard) for the complete workflow.

1. **Investigate** selects a revision, history, or comparison, runs a question, and labels the resolved evidence. The evidence picker shows the origins and lexical rank. **Open source or diff** rechecks access and opens the underlying excerpt through the API.
2. **Index** shows the most recent publication and job records. Managers can preview indexing scope and queue a refresh. Select **Refresh status** to reload the job state.
3. **Saved** opens a response at its original revision and snapshot, including access-checked source and diff lookup. Use **Prepare export** to request a JSON download.

**Evaluation** displays the published Phase 4 benchmark results.

## 2.3 Saved answers and access

Each account has a separate bearer token. Operators are explicit server-configured accounts. Grant a repository to an account before it can view its evidence. Grants are checked for queries, citations, saved answers, and exports. A saved response belongs to its author and stores the resolved commit and snapshot IDs alongside the response, even if a new index moves a branch. Previously delivered exports are copies controlled by their recipients.

Use **Generate or save** in the workspace to save an answer or search result. API consumers set `save: true` on `ask`. The service does not persist question and answer content for ordinary unsaved queries.

## 2.4 Incremental indexing

A new publication stages its own source occurrences, diff records, and coverage. It reuses decoded text and fixed passages for blob IDs already in the same repository’s last published snapshot with the same source index version. A moved file gets a new occurrence and path metadata. A new blob is read and indexed. The `reused_source_blobs` job counter records reuse. After migrating a Phase 1 database, the first Phase 2 refresh establishes the source index version used for later reuse. Embeddings and their reuse rules remain in Phase 3.

The worker publishes the new pointer only after indexing and checks succeed. A failed refresh leaves the previous publication readable.

## 2.5 Inference and data handling

Search is the default, and a provider is optional. `INTELLIREPO_INFERENCE` configures a local Ollama model or an external HTTPS chat-completions endpoint on the API server. The bundled Compose demo uses search. For a local model, run the API and Ollama on the same host, disable Ollama cloud features, and set `local_model` in that configuration.

External inference requires an operator-enabled HTTPS endpoint, server-held provider credential and model, and `external_inference: true` on the specific catalog entry. A request must explicitly choose external mode and a set of evidence IDs with the reviewed search snapshot. The service honors the catalog and request exclusion globs against old, new, and current paths. It sends selected excerpts with reduced metadata, redacts supplied literals and common credential patterns, and caps the input size before sending. The question and model-required context also enter the provider packet. Pattern-based redaction has limited coverage. Review passages and question text and verify the operator’s provider retention terms before opting in.

The API launch command disables access logs. Routine output is operational status. Worker jobs record selected refs, counts, limited coverage examples, and diagnostics. Raw sources and unsaved prompts stay out of routine logs. Sources and saved answers persist in PostgreSQL until repository disconnection. There is no separate diagnostic trace store in this phase.

## 2.6 Limits and recovery

- The demo defaults to 90 API requests per account per minute. Quotas store one counter per account and return HTTP 429 when exhausted.
- Catalog scopes cap refs, commits per ref, tree entries, and file bytes. The worker defaults to a 512 MiB Git object storage estimate and a 120-second job deadline. Local Git commands have their own timeout, further bounded by the remaining job time. Run `worker --help` for worker settings.
- The inference budget caps serialized input bytes and output tokens. Provider or citation validation errors return inspectable search results. A missing revision returns a scope error, and a failed job remains visible.
- A stopped worker can resume a previously claimed job after its session lock is released. Worker publication, repository access changes, and disconnection use PostgreSQL locks to avoid exposing partially published results.
- The local demo binds its API and workspace ports to loopback. Use server-managed credentials and TLS at the boundary for any deployment that accepts users outside the host.

## 2.7 Revocation and deletion

Managers can remove a grant through the API to deny future searches, source opens, saved-answer reads, and exports for that account. Repository disconnection serializes with the worker and removes grants, jobs, snapshots, source text, passages, evidence, and saved responses in one database transaction. The operator-supplied Git checkout remains the source. Ingestion reads it in place and does not create a temporary clone. Private-repository activation is outside the Phase 2 catalog.

Activating a catalog entry assigns the first manager. Once a manager exists, activation requires existing manager access. Restarting the demo preserves revocation and disconnection. Bootstrap records initialization separately from the repository and queues the fixture on the first initialization of the database.

The demo uses a database volume and creates no managed backups. For deployments with snapshots, WAL archiving or backups, the operator owns backup expiration and the handling of disconnected data restored from backup. Logical deletion takes effect in the live database when it commits.

## 2.8 Run the public demo

Use Docker with the Compose plugin. From the project root, generate local credentials and start the database, bootstrap task, API, worker, and workspace:

```sh
export INTELLIREPO_DB_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export INTELLIREPO_DEMO_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export INTELLIREPO_API_TOKENS=$(python3 -c 'import json, os; print(json.dumps({"operator": os.environ["INTELLIREPO_DEMO_TOKEN"]}))')
docker compose up --build --wait
```

Open the workspace at [http://127.0.0.1:8501](http://127.0.0.1:8501) and enter the value of `INTELLIREPO_DEMO_TOKEN`. The API listens on [http://127.0.0.1:8000](http://127.0.0.1:8000). Bootstrap creates the retry history, initializes the schema, and queues the first job. The background worker publishes the index. The **Index** tab shows the job until it is published.

If the Docker build cannot reach the package registry, use a local wheelhouse containing the `requirements.txt` dependencies for Python 3.12 and the image architecture. Use the same environment variables from the demo and build the offline target:

```sh
docker buildx build --load --target offline \
  --build-context wheelhouse=/absolute/path/to/wheels \
  -t intellirepo-local:phase2 .
docker compose up --no-build --wait
```

Try `Where is should_retry implemented?` at both `v1.0` and `v1.1`. Then compare the tags and open a parent diff. Use history at the merge commit to inspect which rationale is eligible. Generate or save a search-only result in the demo and reopen its original evidence from **Saved**.

To run the app locally with your own PostgreSQL instance and catalog, install `requirements.txt`, set `INTELLIREPO_DSN`, `INTELLIREPO_API_TOKENS`, `INTELLIREPO_OPERATORS`, and `INTELLIREPO_CATALOG`, then run the services in separate terminals:

```sh
python -m intellirepo index-init
uvicorn intellirepo.api:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
python -m intellirepo worker --watch
streamlit run intellirepo/workspace.py --server.address=127.0.0.1 --browser.gatherUsageStats=false
```

The token variable is a JSON object mapping account names to distinct URL-safe tokens. The operators variable contains space-separated account names. A catalog entry is keyed by repository name:

```json
{
  "retry": {
    "classification": "demo",
    "path": "/absolute/path/to/retry-history",
    "refs": ["refs/tags/v1.0", "refs/tags/v1.1", "refs/heads/main"]
  }
}
```

Activate the entry through `POST /catalog/retry/activate` with the operator token, then queue its first index in the workspace. Keep the same credentials if reusing an existing demo database volume.

For Phase 4, the second selected public repository is Pallets Click. Its Python implementation, tests, and release history provide an independent corpus. Start with a bounded comparison of the public `8.2.1` and `8.3.0` tags. Case annotation and scoring stay in Phase 4. [Click 8.2.1 release](https://github.com/pallets/click/releases/tag/8.2.1) · [Click 8.3.0 release](https://github.com/pallets/click/releases/tag/8.3.0)

## Verification

```sh
INTELLIREPO_TEST_DSN='dbname=intellirepo' python -m unittest discover -v
```

The suite creates disposable PostgreSQL schemas. It covers legacy migrations, authentication, repository grants, revocation, saved scope after ref movement, incremental reuse, failed refreshes, quotas, controlled external packets, disconnection, and an interactive Streamlit test that opens a historical citation and an index job. Provider responses in the tests are deterministic stand-ins. The GitHub Actions workflow runs the same tests with a PostgreSQL service.

All 25 tests passed against PostgreSQL 18.7. A Compose run on fresh volumes reached API and workspace readiness, published the retry fixture, compared both tags, reopened a citation, exported a saved response, and returned search results without a provider. Direct package downloads from the container build timed out in the test environment. The supported offline target built the verified image from the same dependency requirements.
