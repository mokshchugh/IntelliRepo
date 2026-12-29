# IntelliRepo setup and operating guide

Start with **A** to explore the dashboard in a few minutes. Choose **B** for live semantic search and generated answers. You can go straight to B. The two setups use separate databases, credentials and ports, so saved responses and indexing jobs stay with the setup that created them.

| | A · Docker Compose demo | B · Host application with local models |
| --- | --- | --- |
| Start here | [Launch the demo](#a-launch-the-docker-demo) | [Launch the model stack](#b-run-the-application-with-local-models) |
| Workspace | [127.0.0.1:8501](http://127.0.0.1:8501) | [127.0.0.1:8502](http://127.0.0.1:8502) |
| API documentation | [127.0.0.1:8001/docs](http://127.0.0.1:8001/docs) | [127.0.0.1:8002/docs](http://127.0.0.1:8002/docs) |
| Login | `INTELLIREPO_DEMO_TOKEN` from `.env` | `INTELLIREPO_DEMO_TOKEN` from `.intellirepo-host.env` |
| Live capabilities | R0 lexical search, source, diffs, saved results | R0–R5, local generation, source, diffs, saved results |
| Published benchmark | All bundled profiles | All bundled profiles |
| Processes | Compose manages the services | Docker runs PostgreSQL. Host terminals run the models, worker, API and workspace. |

These are the ports used by this guide. Existing installations can have other values. The demo API still listens on 8000 **inside** its container. The host API in B needs its own port because the models listen on host loopback. Starting host models alone does not enable them in the demo container.

[Dashboard tour](#operate-the-dashboard) · [Daily restart](#restart-and-stop) · [Use another repository](#add-a-public-repository) · [Troubleshooting](#troubleshooting)

## Before you start

The examples use Bash on Linux or WSL. Start Docker Engine or Docker Desktop with integration enabled for your WSL distribution. Keep the engine running. Confirm that `docker version` shows a server section.

```bash
docker version
docker compose version
git --version
```

On a new machine, obtain the checkout once. If you already have it, skip the clone. A fresh clone includes only changes that have been pushed. For the newest experiments, check that `examples/llama-jina05-qwen.env.example` and the matching benchmark files exist in your checkout.

```bash
git clone https://github.com/mokshchugh/IntelliRepo.git
cd IntelliRepo
```

Start every terminal at the project root, the directory containing [compose.yaml](../compose.yaml). On the original WSL machine use `cd ~/Projects/IntelliRepo`. If you are already somewhere inside the checkout, `cd "$(git rev-parse --show-toplevel)"` gets you there.

## A. Launch the Docker demo

### First start

You need Docker Compose, Git and either OpenSSL or another way to generate two independent random secrets. No host Python environment, model download or GPU is needed for the demo.

1. If `.env` already exists, keep it and skip credential creation. For a new checkout, run the following commands.

```bash
(umask 077 && cp -n .env.example .env)
openssl rand -hex 32
openssl rand -hex 32
```

2. Open `.env` in a local editor. Fill `INTELLIREPO_DB_PASSWORD=` with the first random value and `INTELLIREPO_DEMO_TOKEN=` with the second. Keep the generated values private. Leave the `INTELLIREPO_API_TOKENS` expression intact. Compose expands it into the operator account map.
3. Check the two port settings. The [template](../.env.example) uses `INTELLIREPO_API_PORT=8001` and `INTELLIREPO_WORKSPACE_PORT=8501`. An older file may use 8000. Change the host port if needed. No edits to the image or internal service URLs are necessary.
4. Run these commands in a fresh shell with no manually exported IntelliRepo settings overriding the file. Compose reads `.env` automatically. Use the quiet validation command because the full rendered configuration can contain secrets.

```bash
docker compose config --quiet
docker compose up --build --wait
docker compose ps -a
docker compose port api 8000
docker compose port workspace 8501
```

With the template ports, verify both services.

```bash
curl -fsS http://127.0.0.1:8001/health
curl -fsS http://127.0.0.1:8501/_stcore/health
```

Expect `{"status":"ready"}` from FastAPI and `ok` from Streamlit. If you changed ports, use the addresses from `docker compose port`. The first build downloads the base images and dependencies. For an environment with a prepared Python wheelhouse, see the [offline build alternative](phase-2.md#28-run-the-public-demo).

### Read the startup state

| Compose service | Expected state | Responsibility |
| --- | --- | --- |
| `database` | Healthy | Persists PostgreSQL data and supports pgvector |
| `bootstrap` | Exited with code 0 | Creates the retry fixture, migrates the schema, assigns access and queues the first index on initial setup |
| `api` | Healthy | Authenticates users and handles repository and evidence requests |
| `worker` | Running | Claims queued jobs and publishes indexed snapshots |
| `workspace` | Healthy | Serves the Streamlit dashboard and calls the API at `http://api:8000` |

A successful bootstrap exit is normal. A healthy API means the database schema is available. The first publication may still be pending. Open the workspace, enter only the value of `INTELLIREPO_DEMO_TOKEN` in **Workspace access token**, select **Sign in**, choose **retry** and open **Index**. Wait for a numbered **Published snapshot**. Then try the [first investigation](#first-investigation).

### Already configured on this machine

From any new terminal in the same checkout, with Docker running, use the following commands. The `--wait` option starts the services in the background. Closing this terminal does not stop the stack.

```bash
docker compose up --wait
docker compose ps -a
```

Use `docker compose up --build --wait` after changing application code, dependencies or bundled results. The existing password and named volumes must stay together. The dashboard token is separate from the database password.

## B. Run the application with local models

This path uses Qwen3.5-9B for generation, Jina Code 0.5B for embeddings and Qwen3-Reranker 0.6B for ranking. See the [model guide](models.md) for historical comparisons, the Jina noncommercial license and alternative choices. This setup keeps external generation disabled.

| Component | Address in this setup |
| --- | --- |
| PostgreSQL with pgvector | `127.0.0.1:55432` |
| Qwen3.5 generator | `127.0.0.1:18080` |
| Jina embeddings | `127.0.0.1:18081` |
| Qwen3 reranker | `127.0.0.1:18082` |
| FastAPI | `127.0.0.1:8002` |
| Streamlit | `127.0.0.1:8502` |

All processes other than PostgreSQL run in the same host environment. Keep the model endpoints on loopback. They have no IntelliRepo token check. Use a trusted development machine.

### B1. Prepare the host once

Use Python 3.12 with venv support, curl, the PostgreSQL client library `libpq`, Git with `--attr-source` support, and a compatible `llama-server`. On this workstation the ignored `.venv/llama` directory already contains the Linux launcher runtime and model files. A new clone needs those separately.

```bash
test -x .venv/bin/python || python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m intellirepo --help
python -m examples.llama_servers --help
```

On a fresh machine, install a compatible [llama.cpp build](https://github.com/ggml-org/llama.cpp/releases/tag/b13735) for your OS and hardware. The tested build was Linux x64 b13735 with CUDA 12.8. Put `llama-server` and its required libraries on the appropriate system paths, or set `LLAMA_SERVER` in the model terminal to the executable’s absolute path. The [launcher runbook](llama-cpp.md#fresh-setup) covers the original model pair. This three-server combination uses the Qwen reranker and does not need TinyBERT.

For GPU use, check `nvidia-smi`. The measured peak on the 8,188 MiB laptop GPU was 7,894 MiB. Close other memory-heavy tasks or start with fewer generator layers if necessary. Allow disk space for roughly 6.9 GB of GGUF weights plus the runtime, database and downloads.

### B2. Create a separate host environment and database once

Run this block from the project root in the activated Python environment. It creates a private shell file with random credentials, a libpq connection string and an absolute fixture path. It refuses to replace an existing file. If you have already completed this step, reuse that file and volume. The generated checkout lives under the ignored `.venv` directory. Keep its path stable.

```bash
python - <<'PY'
import json, os, secrets, shlex
from pathlib import Path

password = secrets.token_hex(32)
token = secrets.token_hex(32)
catalog = {"retry": {
    "classification": "demo",
    "path": str(Path(".venv/retry-history").resolve()),
    "refs": ["refs/tags/v1.0", "refs/tags/v1.1", "refs/heads/main"],
}}
settings = {
    "POSTGRES_PASSWORD": password,
    "INTELLIREPO_DSN": f"host=127.0.0.1 port=55432 dbname=intellirepo user=intellirepo password={password}",
    "INTELLIREPO_DEMO_TOKEN": token,
    "INTELLIREPO_API_TOKENS": json.dumps({"operator": token}),
    "INTELLIREPO_OPERATORS": "operator",
    "INTELLIREPO_BOOTSTRAP_PRINCIPAL": "operator",
    "INTELLIREPO_CATALOG": json.dumps(catalog),
}
with open(".intellirepo-host.env", "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
    for key, value in settings.items():
        print(f"export {key}={shlex.quote(value)}", file=out)
PY
```

The new file is shell syntax. Source only the file you created. The Compose `.env` from A is a different file and is not required here.

```bash
source .intellirepo-host.env
docker run -d --name intellirepo-host-db \
  -p 127.0.0.1:55432:5432 \
  -e POSTGRES_USER=intellirepo -e POSTGRES_DB=intellirepo -e POSTGRES_PASSWORD \
  -v intellirepo-host-data:/var/lib/postgresql \
  pgvector/pgvector:1.0.0-pg18-bookworm
docker exec intellirepo-host-db pg_isready -U intellirepo -d intellirepo
```

Repeat the last command until PostgreSQL reports **accepting connections**. For subsequent starts use `docker start intellirepo-host-db`. If port 55432 is occupied, select a free host port in both the published mapping and the DSN before creating the container.

### B3. Start the servers and application

Open four terminals at the project root. Use a fifth for one-off CLI commands, or complete the one-off steps in terminal 3 before starting FastAPI. The first launch can take several minutes.

#### Terminal 1 · Model servers

```bash
source .venv/bin/activate
python -m examples.llama_servers --generator llama.cpp:qwen3.5 \
  --embedding jina-0.5b --gpu-embeddings --qwen-reranker --download
```

The launcher downloads missing pinned files and verifies their digests. Omit `--download` once the weights are present. Leave this terminal open. If memory is tight, add `--generator-layers 19` as a starting point, omit `--gpu-embeddings` to move Jina to CPU or use `--cpu` for all three. These choices affect latency. Wait for all three listeners before building vectors.

#### Terminal 2 · Bootstrap and worker

```bash
source .venv/bin/activate
source .intellirepo-host.env
python -m examples.bootstrap_workspace
python -m intellirepo worker --watch
```

Bootstrap creates the fixture if absent and applies migrations. On first initialization it grants the operator access and queues the first job. The worker processes the job, prints its result and stays available for future refreshes. Wait for `"state": "published"` before the first vector build. A quiet worker on a later start can simply mean there is no new job.

#### Terminal 3 · Build retrieval and start the API

```bash
source .venv/bin/activate
source .intellirepo-host.env
source examples/llama-jina05-qwen.env.example
curl -fsS http://127.0.0.1:18080/health
curl -fsS http://127.0.0.1:18081/health
curl -fsS http://127.0.0.1:18082/health
python -m intellirepo build-retrieval retry --timeout 1800
python -m intellirepo search retry v1.1 'Where is should_retry implemented?' --strategy R5
```

Check the output for evidence in `transport/client.py`. If a health request or build fails, resolve that first. A source publication makes R0 available. The separate retrieval build makes semantic strategies available for that snapshot and embedding profile. Skip the build on future starts if both are unchanged.

```bash
uvicorn intellirepo.api:create_app --factory --host 127.0.0.1 --port 8002 --no-access-log
```

Leave the API running. After changing model presets, restart this process from a shell with the matching settings.

#### Terminal 4 · Dashboard

```bash
source .venv/bin/activate
curl -fsS http://127.0.0.1:8002/health
export INTELLIREPO_API_URL=http://127.0.0.1:8002
streamlit run intellirepo/workspace.py --server.address=127.0.0.1 \
  --server.port=8502 --server.headless=true --browser.gatherUsageStats=false
```

Open [the host dashboard](http://127.0.0.1:8502). Copy only the token value from the `export INTELLIREPO_DEMO_TOKEN=` line in `.intellirepo-host.env`. Choose **retry**. Confirm that **Investigate → Retrieval** offers R5. If you see only the original demo, check the browser port and `INTELLIREPO_API_URL`.

#### Terminal 5 · Optional CLI

The CLI connects directly to the host database. Use it only on an operator-controlled machine. The dashboard and HTTP API are the account-scoped interfaces.

```bash
source .venv/bin/activate
source .intellirepo-host.env
source examples/llama-jina05-qwen.env.example
python -m intellirepo plan retry
python -m intellirepo search retry v1.0 'What changed about POST retries?' \
  --view comparison --other v1.1 --strategy R5
python -m intellirepo ask retry v1.1 'Where is the timeout retry policy implemented?' \
  --strategy R5 --model llama.cpp:qwen3.5
```

The `ask` CLI needs an explicit `--model` to generate a draft. The API reads the generator from `INTELLIREPO_INFERENCE`. A successful search can return evidence even when answer generation is unavailable.


## Operate the dashboard

Enter the **Workspace access token** on the sign-in screen without a `Bearer ` prefix or quotation marks. Select **Sign in**. Once the API accepts the token, the form disappears. Choose a **Repository** in the sidebar. Use **Sign out** to clear the session and return to the sign-in screen. The list contains repositories this account can access. Changing the token or repository clears the current investigation and saved selection. On a narrow screen, open the sidebar using the arrow at the top left.

### Overview

The sidebar selects the active repository and page. Only **Evaluation** uses the same public data for every repository.

| Page | When to open it | What to do first |
| --- | --- | --- |
| Overview | You just signed in | Check **Search status**, then choose a starting question. |
| Investigate | You need to understand code or a change | Choose the revisions and ask a question. |
| Saved | You want to revisit a result | Select the question and date, then open the response. |
| Index | Search is pending or a revision is missing | Check the latest job and the published snapshot. |
| Evaluation | You want to compare search quality and speed | Pick a model pair and a group of benchmark questions. |

**Ready** means the index has at least one searchable revision. It does not guarantee a running language model. **Pending** directs you to Index. **Branches & tags** counts the available Git references. **Published snapshot** identifies the searchable index build. The **Available revisions** table maps branch and tag names to short commit IDs. Two names can point to the same commit.

The three starting cards open **Investigate** in the appropriate mode. On the bundled `retry` example they also fill in a suggested question and release. **Find code** and **Trace history** start at `v1.1`. **Compare releases** starts with `v1.0` and `v1.1`. You can edit the question before submitting. On other repositories, supply your own question.

**Quick start.** Choose **Find code → Try example → Find evidence**. Scroll to **Review the evidence**. Select the entry for `transport/client.py` and choose **Open source or diff**. Look for `def should_retry`. The test file shows expected behavior, while the implementation shows how the application decides whether to retry. The first match can be the test.

### First investigation

Use this exercise on the bundled `retry` repository in either setup.

1. On **Overview**, confirm **Ready**. If pending, open **Index** and use **Refresh status** until a snapshot is published. Open **Investigate**.
2. Choose **Snapshot**, revision **v1.0** and R0 if a strategy menu appears. Enter `Where is should_retry implemented?` and press **Find evidence**.
3. Under **Passage or change**, find `client.py`. Press **Open source or diff**. The old guard permits one retry after a timeout without a method allowlist.
4. Switch to **v1.1** and press **Find evidence** again. Open `transport/client.py`. The function moved, and the guard now requires the first attempt and either GET or HEAD. Open the passage in `test_client.py` containing the POST assertion.
5. Choose **Comparison**, set **Before revision** to **v1.0** and **After revision** to **v1.1**. Ask `What changed about POST timeout retries?` Open a diff and check the parent number and commit.
6. Expand **Generate or save**, choose **Search only**, check **Save response** and press **Run**. Reopen it from **Saved**. This works even without model weights.
7. In B, repeat the comparison with **R5**. After **Find evidence**, select **Local model** under **Generate or save** and press **Run**. Verify any claim about duplicate orders against the documentation. A risk warning and test expectation cannot establish what happened in production.

### Investigate

**Choose the scope first.** The revision dropdown lists published refs. A snapshot ID identifies the index publication. A Git commit ID identifies a version of source inside that publication. One publication can contain several branches and tags.

| View | When to use it | Try this |
| --- | --- | --- |
| Snapshot | Inspect the tree at one revision | At `v1.1` ask where the retry policy is implemented. |
| History | Trace a change through eligible ancestors | At `v1.1` ask when POST retries stopped and when the rationale was documented. Compare **Include merged branches** with **Mainline only**. |
| Comparison | Inspect two endpoints and related changes | Compare `v1.0` with `v1.1` to see the guard change and file move. |

**Include merged branches** (reachable) includes eligible merged branches. **Mainline only** (first-parent) follows the mainline of the selected branch. A feature’s first appearance and the merge that brings it to main can be different commits. The later `main` branch in this fixture restores POST retries, so pin the revision when checking a release.

**Choose retrieval separately from generation.** If only R0 is available the dashboard hides the **Retrieval** selector. The demo is working normally in that state.

| Strategy | What it does | Useful starting point |
| --- | --- | --- |
| R0 | Lexical search over fixed passages | Exact function names, paths and model-free searches |
| R1 | Dense search over fixed passages | Compare semantic and lexical results on the same units |
| R2 | Dense search over structured passages | Implementation questions about related code |
| R3 | Fuse lexical and dense ranks | Questions with both exact identifiers and conceptual wording |
| R4 | Rerank the R3 shortlist | Improve ordering when several passages look similar |
| R5 | Also rank indexed changes in eligible history and comparison views | Trace introductions, merges and behavior changes |

R1–R3 need a matching vector index and embedder. R4–R5 also require a reranker. If the model service is down, return to R0. The selection menu reflects configured providers and a matching index. A live request checks whether the servers actually respond.

**Read the evidence before generating.**

- **Find evidence** runs the question. The results header repeats the submitted question, scope and snapshot. Changing the scope hides mismatched results. After editing the question, submit again before opening or saving anything.
- **Pinned revisions** shows the requested refs and resolved commit IDs. Read any coverage limitations alongside the result.
- **Retrieval run** opens the trace, including the run key, candidate lists and packet metadata. Use it to understand why an item appeared. An item’s rank describes the retrieval ordering.
- **Passage or change** selects an evidence ID, side, path and line range when available. The caption gives origins and may include a parent and rank. **Open source or diff** rechecks access and shows the underlying content and full commit ID. Evidence IDs such as `E2` belong to the current packet and can change after another search.

**Generate or save** appears once evidence is available. Select the mode, optionally check **Save response**, and press **Run**.

| Inference mode | Behavior |
| --- | --- |
| Search only | Returns and optionally saves the evidence without invoking a generator. |
| Local model | Uses the API’s configured generator. A missing model, generation failure or invalid citation can return search-only evidence with an explanation. |
| External provider | Requires an operator-enabled provider and repository permission. Review the question, choose **Approved passages**, enter one glob per line under **Exclude paths** and use **Redact additional text** as needed. Both setups above leave external generation disabled. |

For external mode, the question and approved context can leave the machine. Review them before submitting. If the packet changed, repeat the search and approve the new selection. The service also applies configured exclusions and input limits. Redaction cannot guarantee removal of every sensitive value.

A generated answer may mix **Observed** facts from code or tests, **Documented** reasons recorded in a source, **Inferred** interpretations and **Unresolved** limitations. Open the cited IDs alongside each claim. A valid link can still support a different conclusion.

### Index

- **Published snapshot** is the last successfully published job ID. **Pending** means there is no publication yet. **Indexed files** counts indexed file occurrences across scope, so repeated paths at different revisions can contribute multiple times.
- Managers can use **Preview scope** to inspect the registered refs and limits, then **Queue indexing** to request a new publication. A worker must be running to process it.
- **Index job** shows the selected job’s state, error and plan or coverage. Select **Refresh status** to fetch the latest state. Expand **Job details** for the full record. **Published coverage** describes the active snapshot.
- A failed refresh leaves the previous publication readable. Inspect the error and correct the underlying issue before queueing another job.

For B, after a successful new publication, run `python -m intellirepo build-retrieval retry --timeout 1800` in terminal 5 with the same model preset. Reload the dashboard. A new embedding profile needs its own index. Switching only the generator or reranker can reuse the current profile’s vectors.

### Saved

1. Select **Saved response** and click **Open saved response**. The list shows the most recent saved results for your account on this repository.
2. Inspect the pinned revisions. Use **Passage or change → Open source or diff** to reopen the original evidence even if a branch has moved.
3. Click **Prepare export**, then **Download JSON**. Keep the downloaded copy private. Revoking access stops future reads from the application but cannot recall downloaded files.

If the list is empty, return to **Investigate**, find evidence, check **Save response** and press **Run**. Merely viewing a result does not save it.

### Evaluation

This is a viewer for published experiments on the public retry and Click datasets. It does not benchmark your connected repository, launch models or change the live retrieval settings. The standard demo can show an R5 report while offering only R0 in **Investigate**.

1. Select **Embedding model and reranker**. Compare **Jina Code 0.5B · TinyBERT** with **Jina Code 0.5B · Qwen3-Reranker 0.6B** to isolate the reranking choice.
2. Select **Split** and **Category**. **Held Out** has 30 Click cases, **Development** has 20 cases including all retry questions, and **All** has 50. Keep the filters identical when comparing two profiles.
3. The summary cards show the number of questions, highest Recall@5 and fastest median time. Different methods can win on quality and speed. Expand **How to read the scores and search methods** for definitions. Read the R0–R5 table. Higher **Recall@5** means more required evidence groups appeared in the first five positions. Higher **MRR** means the first relevant result generally appeared earlier. **nDCG@10** rewards highly relevant evidence near the top. Lower **Median ms** and **p95 ms** mean faster typical and tail searches. Investigate any nonzero scope violations or invalid references.
4. Use **Inspect case**, then **Inspect packet**. Each group column shows the first matching position or **Miss**. Expand **Reference facts, judgments and Git scope** for the expected evidence. **Model versions and indexing costs** shows the recorded configuration and build cost.
5. Where available, use **Answer pilot → Generator and retrieval** to inspect claim quality, facts, citation support, declines and errors. These fixed ten-question samples ignore the retrieval filters above. The 1.5B embedding profiles have retrieval-only reports.

For a concrete example, select **Development → Implementation**, find the retry-policy question and inspect R5. With TinyBERT the implementation and test rank second and third. With Qwen3 they rank first and second. Both achieve full Recall@5 on that question. The [model comparison](models.md) explains why the answer can still omit a fact.


## Add a public repository

Use the host setup in B for an additional checkout. The application supports server-configured **public** and **demo** repositories. It reads committed Git objects from a local path. It does not clone a URL submitted through the dashboard or index uncommitted edits.

1. Obtain a public Git checkout in the same environment as the host API and worker. Confirm that the ref exists with `git -C /absolute/path/to/project show-ref --verify refs/heads/main`. Replace `main` with the actual local branch or use a tag.
2. In `.intellirepo-host.env`, edit the existing single-quoted JSON assigned to `INTELLIREPO_CATALOG`. Preserve the complete `retry` entry. Merge the following example’s `sample` entry into the same outer object alongside `retry`. Keep the JSON on one line in the shell file. Replace the example path and ref.

```json
{
  "sample": {
    "classification": "public",
    "path": "/absolute/path/to/project",
    "refs": ["refs/heads/main"],
    "history_limit": 20,
    "excluded_paths": ["vendor/*", "generated/*"]
  }
}
```

3. Stop the host API with Ctrl+C. In terminal 3, source the host file and model preset again and restart Uvicorn. Both the API and worker must be able to read the same absolute path.
4. In terminal 5, load the host settings, then activate the catalog entry as the operator. The following example reads the token from the environment and prints only the activation response.

```bash
source .venv/bin/activate
source .intellirepo-host.env
source examples/llama-jina05-qwen.env.example
python - <<'PY'
import os, httpx
headers = {"Authorization": "Bearer " + os.environ["INTELLIREPO_DEMO_TOKEN"]}
with httpx.Client(base_url="http://127.0.0.1:8002", headers=headers, trust_env=False) as client:
    print(client.post("/catalog/sample/activate").raise_for_status().json())
PY
```

5. Refresh the dashboard, choose **sample → Index → Preview scope** and check the selected refs, exclusions and limits. Click **Queue indexing** and wait for publication. The default file types include Python, Markdown, TOML, INI, CFG, YAML, JSON and text. Review coverage if you expect other languages.
6. Run `python -m intellirepo build-retrieval sample --timeout 1800` in terminal 5 for semantic search. Select **Investigate** and ask a question using a function or path you can verify.

To refresh later, update the local checkout’s indexed refs first. Then queue another job and rebuild vectors for the new publication. Changing the catalog path or policy of an existing registration can make it inaccessible if it no longer matches the database. Use a distinct registration name for a separate scope.

### Accounts and access

The example defines one operator. To add readers in B, add distinct account/token pairs to `INTELLIREPO_API_TOKENS` in the private host file and restart the API. Tokens need 32–256 URL-safe letters, digits, underscores or hyphens. Keep `INTELLIREPO_OPERATORS` limited to the intended operators. An account also needs a repository grant.

Use the authenticated API for management. The [host API schema](http://127.0.0.1:8002/docs) lists the request bodies. A manager can grant read access with `PUT /repositories/sample/grants/reader` and body `{"can_manage":false}` or revoke it with `DELETE /repositories/sample/grants/reader`. Revoke access to remove a reader. **Disconnecting a repository deletes its application-managed jobs, snapshots, grants and saved results.** The source checkout remains on disk. See [access and persistence](phase-2.md#23-saved-answers-and-access) for the ownership rules.

## Restart and stop

### Docker demo

| Task | Command from the project root |
| --- | --- |
| Start or resume | `docker compose up --wait` |
| Rebuild after application or report changes | `docker compose up --build --wait` |
| Check a one-shot bootstrap and running services | `docker compose ps -a` |
| Follow logs | `docker compose logs --tail=100 -f bootstrap api worker workspace` |
| Stop while retaining containers and data | `docker compose stop` |
| Remove containers and network, retain named data volumes | `docker compose down` |

Ctrl+C stops a log follow session. Avoid `docker compose down --volumes` during routine shutdown. It removes the demo’s named volumes, including saved results and indexes. If you change a port in `.env`, run `docker compose up --wait` again to apply it. The same project can be managed from another terminal in the same checkout.

### Host application

For a normal stop, use Ctrl+C in the workspace, API, worker and launcher terminals. Let an active indexing job finish first when convenient. Then stop PostgreSQL with `docker stop intellirepo-host-db`. Keep the database volume, host environment file, fixture checkout and verified model files.

For a normal restart, begin with `docker start intellirepo-host-db` and wait for `docker exec intellirepo-host-db pg_isready -U intellirepo -d intellirepo`. Repeat [B3](#b3-start-the-servers-and-application) in fresh terminals. You can omit the weight download and vector build when the profile, publication and files are unchanged. Bootstrap is safe to rerun with the same host catalog. It preserves intentional disconnection. If your machine restarted, start Docker first.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Docker cannot connect to the daemon | Start the Docker engine, verify WSL integration if applicable and check the server section of `docker version`. Closing Docker Desktop can stop the engine. |
| `failed to bind host port 127.0.0.1:8000` | Check `docker ps --format 'table {{.Names}}\t{{.Ports}}'` and `ss -ltnp 'sport = :8000'` on Linux. Choose an unused host port in `.env`, for example 8001. Clear any old exported port override and run `docker compose up --wait`. Confirm with `docker compose port api 8000`. |
| Bootstrap exited and workspace never started | Exit 0 is expected. Check `docker compose ps -a` and `docker compose logs --tail=100 database bootstrap api`. The workspace waits for a healthy API. |
| Database authentication failed after recreating `.env` | Restore the password that initialized that volume. A new environment value does not reset the existing PostgreSQL account. |
| Workspace says API unavailable | Check the correct API health URL. For B, re-export `INTELLIREPO_API_URL` before restarting Streamlit. A long model request can also exceed the workspace’s 75-second HTTP timeout. Check the API and model terminals. |
| 401 or no connected repositories | Use the raw token from the matching setup. Check the operator name, catalog activation, granted access and catalog path. Changing one setup’s credentials does not change the other. |
| Snapshot pending or job stays queued | Confirm the worker is running against the same database as the API. Inspect the job in **Index**. If no job exists, a manager can queue one. |
| A revision or file is missing | Check the published refs, selected view, ancestry, file type, exclusions and **Published coverage**. A local uncommitted change is outside the published Git history. |
| Only R0 appears in setup B | Check that terminal 3 sourced the same preset used for `build-retrieval`. Build the correct embedding profile for the latest published snapshot, then reload. A missing reranker limits a vector-enabled setup to R0–R3. |
| Model server unavailable or wrong alias | Check all three health URLs. Stop outdated launchers, verify the selected model names and start one matching set. The client rejects an unexpected weight alias before sending evidence. |
| GPU out of memory | Check `nvidia-smi`. Reduce generator layers, move embeddings to CPU or use `--cpu`. Wait for healthy servers and retry. |
| Search works but the answer is search-only | Read the finding. Check **Inference → Local model**, the generator endpoint, model selector, budget and claim-validation errors. The demo has no generator configured. |
| 403, 409, 422 or 429 | Check account or external provider permissions for 403. Review fresh evidence for 409. Check request fields, scope and prerequisites for 422. For 429, wait for the quota window to reset. |

When sharing diagnostics, include the setup letter, service name, status code and sanitized error. Keep credential files, rendered environment values, private source, answer exports and raw traces out of issue reports.
