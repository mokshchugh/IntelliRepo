# Local Qwen and Jina with llama.cpp

Use two `llama-server` processes on the same machine as the API or CLI. No Ollama process, remote model service or API key is required. This profile is for local, trusted development. The model endpoints listen on loopback without account authentication. Keep them private. The [Jina model card](https://huggingface.co/jinaai/jina-code-embeddings-0.5b-GGUF) lists CC BY-NC 4.0. Check the terms before commercial use.

| Job | Local model | Endpoint |
| --- | --- | --- |
| Generate a structured answer | [Qwen2.5-Coder-7B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF) | `127.0.0.1:18080/v1/chat/completions` |
| Embed code and queries | [Jina Code Embeddings 0.5B Q8_0](https://huggingface.co/jinaai/jina-code-embeddings-0.5b-GGUF) | `127.0.0.1:18081/v1/embeddings` |
| Rerank R4 and R5 | TinyBERT | In-process ONNX on CPU |

## Start on this workstation

From the repository root in WSL, use the following command once per session. The verified model files, CUDA libraries and Linux binaries are installed under the ignored `.venv/llama` directory. Keep the terminal open and use Ctrl+C to stop both servers.

```sh
source .venv/bin/activate
python -m examples.llama_servers --gpu-embeddings
```

The RTX 4060 Laptop GPU ran both models. If available VRAM is limited, omit `--gpu-embeddings` to run Jina on CPU. Use `--cpu` for CPU-only inference. Wait for both servers to report that they are listening. In the terminal that runs the CLI or host API, activate the environment and select the new profile.

```sh
source .venv/bin/activate
source examples/llama.env.example
curl -fsS http://127.0.0.1:18080/health
curl -fsS http://127.0.0.1:18081/health
```

For an existing [host deployment](phase-2.md#28-run-the-public-demo), use the same `INTELLIREPO_DSN` and published repository name as the API. Restart the host API from that shell so it reads the configuration. The standard Docker demo has its own network namespace. Its localhost cannot reach these host processes. Leave the Compose demo separate.

```sh
python -m intellirepo build-retrieval retry --timeout 1800
python -m intellirepo ask retry v1.1 'Where is should_retry implemented?' \
  --strategy R5 --model llama.cpp
```

In the workspace choose **Investigate**, select R5 and find evidence. Expand **Generate or save**, select **Local model** and run. The default search remains R0. A new publication requires a new retrieval index. The embedding profile pins 896 dimensions, the weight hash, last-token pooling and distinct natural-language-to-code query and document prefixes. The old embedding index stays separate.

To use only the two llama.cpp models, set `INTELLIREPO_RETRIEVAL_MODELS='{"embedding":{"provider":"llama.cpp"}}'` in place of the preset and choose R1, R2 or R3. Qwen works with R0 as well. If Qwen fails, the application preserves search results. When Jina is unavailable use R0. Never treat a valid evidence link as proof that a generated statement is accurate.

## Fresh setup

Install a compatible [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b13735) on PATH or set `LLAMA_SERVER` to the executable path. The test machine used b13735 for Linux x64 and CUDA 12.8. With Python 3.12, curl, Git and PostgreSQL with pgvector available, run the following commands at the project root.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r examples/benchmark/requirements.txt
python -m examples.benchmark_models .venv/llama/models --reranker-only
python -m examples.llama_servers --download --gpu-embeddings
```

The launcher downloads missing weights only on request, checks their SHA-256 hashes and supplies a digest-specific alias for each server. The client checks that alias before sending excerpts. Downloads total about 5.2 GB for Qwen and Jina. Model files and the optional runtime are excluded from Git and the Docker build context. The existing Ollama adapters remain available through the original settings.

## Reproduce evaluation

Follow the [benchmark setup](phase-4.md#42-reproduce-the-comparison) through the database and Click setup. Keep both servers running and run these commands from a second shell with the same `lab` directory and `INTELLIREPO_TEST_DSN`. Evaluation uses independent scratch schemas. The answer pilot fixes its output allowance at 384 tokens to match the earlier runs. The example application profile allows 800.

```sh
python -m intellirepo.evaluation --llama --click "$lab/click" --models .venv/llama/models \
  --output "$lab/jina.json" --trace "$lab/jina.jsonl" --baseline examples/benchmark/jina.json
python -m intellirepo.evaluation.pilot --llama --click "$lab/click" --models .venv/llama/models \
  --output "$lab/coder.jsonl"
python -m intellirepo.evaluation.review "$lab/coder.jsonl" "$lab/review.json" --template
```

Review fresh answers before scoring. See [the rubric](phase-4.md#45-evaluate-generated-answers-separately) for the review procedure. GPU kernels, different concurrency and server builds can affect ranking ties and generation. The baseline comparison flags any change in candidate or packet order for inspection.

## Trial 1 — Qwen3.5-9B generator

Stop the baseline servers before using their ports. Leave the embedding index and TinyBERT unchanged. Start the pinned [Q4_K_M generator](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/blob/3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf) with the original 0.5B embedder.

```sh
python -m examples.llama_servers --generator llama.cpp:qwen3.5 --gpu-embeddings --download
```

From the second shell, activate the environment and source the original preset. Use the explicit selector for the CLI or set the API configuration before starting the host API.

```sh
source examples/llama.env.example
python -m intellirepo ask retry v1.1 'Where is should_retry implemented?' \
  --strategy R5 --model llama.cpp:qwen3.5
export INTELLIREPO_INFERENCE='{"local_model":"llama.cpp:qwen3.5","input_bytes":48000,"output_tokens":800}'
```

The trial disables thinking in the chat template to reserve the answer budget for structured claims. Repeat the ten-question pilot with the same seed, 384-token output limit, evidence selection and 12,288-token context as the 7B run.

```sh
python -m intellirepo.evaluation.pilot --llama --generator llama.cpp:qwen3.5 \
  --click "$lab/click" --models .venv/llama/models --output "$lab/qwen35.jsonl"
```

To revert, stop the servers, restart the original launcher without the generator flag, source the original preset again and restart the API. Use `--model llama.cpp` in the CLI.

For a separate application-budget check, add `--application-budget` to the pilot and use a new output path. This changes the recorded limit to 800. Keep it separate from the 384-token baseline.

## Trial 2 — Jina Code 1.5B embeddings

The pinned [Jina Code 1.5B Q8_0](https://huggingface.co/jinaai/jina-code-embeddings-1.5b-GGUF/blob/2330b9417fd033091c2765c9b46ec97448cb91e6/jina-code-embeddings-1.5b-Q8_0.gguf) uses the same query and document prefixes and last-token pooling. Its [model card](https://huggingface.co/jinaai/jina-code-embeddings-1.5b-GGUF) lists CC BY-NC 4.0. The 1,536-dimensional profile has its own index. Start the servers with the baseline generator for this retrieval-only experiment.

```sh
python -m examples.llama_servers --embedding jina-1.5b --gpu-embeddings --download
```

In the client shell, select the matching embedding profile and build it for the current publication before querying. Restart the host API to apply changed environment settings.

```sh
source examples/llama.env.example
export INTELLIREPO_RETRIEVAL_MODELS='{"embedding":{"provider":"llama.cpp","model":"jina-1.5b"},"reranker":{"provider":"tinybert","directory":".venv/llama/models"}}'
python -m intellirepo build-retrieval retry --timeout 1800
```

The benchmark builds its own indexes. Run it with the same isolated database and Click checkout as above.

```sh
python -m intellirepo.evaluation --llama --embedding jina-1.5b --models .venv/llama/models \
  --click "$lab/click" --output "$lab/jina15.json" --trace "$lab/jina15.jsonl"
```

To return to 0.5B, restart the original servers, source the original preset, and restart the API. An existing 0.5B index for the same publication remains usable.

## Trial 3 — Qwen3 reranking and the combined configuration

The [Qwen3-Reranker-0.6B Q8_0](https://huggingface.co/ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF/blob/a02f48bb4f057028298c21fa033da2b30d7742d5/qwen3-reranker-0.6b-q8_0.gguf) server uses rank pooling at `127.0.0.1:18082/v1/rerank`. The client restores scores to candidate order before R4 or R5 sorts them. The existing candidate limit and source scope still apply. Changing only the reranker requires no new embedding index.

Stop the previous launcher. Start all three servers from the repository root with the virtual environment active. Omit `--download` once the verified weights are installed.

```sh
python -m examples.llama_servers --generator llama.cpp:qwen3.5 --generator-layers 19 \
  --embedding jina-1.5b --gpu-embeddings --qwen-reranker --download
```

This offloads 19 generator layers to the GPU and leaves the rest on CPU. Lower the layer count if other applications need more VRAM. Omitting `--gpu-embeddings` moves Jina to CPU. Use `--cpu` to run all three on CPU.

In a second shell, activate the virtual environment, set the host database connection and source the [trial preset](../examples/llama-trial.env.example). Skip the build command if the current publication already has a Jina 1.5B index.

```sh
source examples/llama-trial.env.example
python -m intellirepo build-retrieval retry --timeout 1800
python -m intellirepo ask retry v1.1 'Where is the timeout retry policy implemented in v1.1?' \
  --strategy R5 --model llama.cpp:qwen3.5
```

Restart the host API from that shell to use this configuration in the workspace. To reproduce the retrieval comparison, use the Trial 2 checkout and an isolated test database.

```sh
python -m intellirepo.evaluation --llama --embedding jina-1.5b --qwen-reranker \
  --click "$lab/click" --output "$lab/reranker.json" --trace "$lab/reranker.jsonl"
```

For a separate combined answer pilot use `intellirepo.evaluation.pilot` with the same retrieval flags, `--generator llama.cpp:qwen3.5 --application-budget`, a new JSONL output path and no trace option. Keep raw traces and generated claims private. To revert, restart the original launcher and source `examples/llama.env.example` before restarting the host API.

## Trial 4 — Jina 0.5B with both Qwen servers

This combination uses the original 896-dimensional Jina index, the Qwen3 0.6B reranker and Qwen3.5-9B with an 800-token answer limit. Stop the other launcher first. In the first activated shell, request GPU offloading for all three models.

```sh
python -m examples.llama_servers --generator llama.cpp:qwen3.5 --embedding jina-0.5b \
  --gpu-embeddings --qwen-reranker --download
```

In a second activated shell with your host database configured, source the [0.5B trial preset](../examples/llama-jina05-qwen.env.example). Build the index only if this publication lacks a Jina 0.5B index.

```sh
source examples/llama-jina05-qwen.env.example
python -m intellirepo build-retrieval retry --timeout 1800
python -m intellirepo ask retry v1.1 'Where is the timeout retry policy implemented in v1.1?' \
  --strategy R5 --model llama.cpp:qwen3.5
```

Restart the host API in that shell to use this pairing in the workspace. To reproduce the measurements, use the disposable test database, pinned Click checkout and fresh output paths described above.

```sh
python -m intellirepo.evaluation --llama --embedding jina-0.5b --qwen-reranker \
  --click "$lab/click" --output "$lab/jina05-qwen.json" --trace "$lab/jina05-qwen.jsonl"
python -m intellirepo.evaluation.pilot --llama --embedding jina-0.5b --qwen-reranker \
  --generator llama.cpp:qwen3.5 --application-budget --click "$lab/click" \
  --output "$lab/qwen35-jina05-qwen.jsonl"
```

Keep the JSONL files private. Restore the original launcher and source `examples/llama.env.example` before restarting the API to return to the baseline.
