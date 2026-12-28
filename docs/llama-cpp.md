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
