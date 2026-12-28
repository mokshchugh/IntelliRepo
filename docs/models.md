# IntelliRepo model selection and comparison

**For finding evidence, Jina Code 0.5B with Qwen3-Reranker 0.6B led the measured R5 profiles.** It recovered 72.7% of relevant evidence groups within five positions on average. **For answering questions, Qwen3.5-9B with Jina 0.5B and TinyBERT covered the most expected facts** in a ten-question pilot. Switching that reranker to Qwen3 improved retrieval and produced one more valid answer, but fact coverage fell by one.

The default demo still runs lexical R0 without weights. The original [local preset](../examples/llama.env.example) still selects Qwen2.5-Coder 7B, Jina 0.5B and TinyBERT. The newer combinations are opt-in. This guide records the model decisions. The [llama.cpp runbook](llama-cpp.md) covers installation and switching, and the [evaluation record](phase-4.md) covers the benchmark protocol.

## Choosing a configuration

| Goal | Generator | Embeddings | Reranker | Selection |
| --- | --- | --- | --- | --- |
| Inspect sources without inference | Off | Off | Off | R0 in the demo |
| Reproduce the CPU retrieval baseline | Off | MiniLM-L6-v2 | TinyBERT-L2-v2 | Evaluation profile `minilm` |
| Reproduce the original local setup | Qwen2.5-Coder 7B | Jina Code 0.5B | TinyBERT | [Original preset](../examples/llama.env.example) |
| Study the highest fact count in the pilot | Qwen3.5-9B, 800 tokens | Jina Code 0.5B | TinyBERT | [Generator trial](llama-cpp.md#trial-1--qwen35-9b-generator) |
| Prioritize top-five retrieval | Optional Qwen3.5-9B | Jina Code 0.5B | Qwen3-Reranker 0.6B | [0.5B and Qwen preset](../examples/llama-jina05-qwen.env.example) |
| Reproduce the larger embedding experiment | Qwen3.5-9B | Jina Code 1.5B | Qwen3-Reranker 0.6B | [1.5B and Qwen preset](../examples/llama-trial.env.example) |

A preset configures the host client. The matching servers must already be running. Choosing a published profile in **Evaluation** only changes the report you see. It never switches the running application’s models.

### Where each model can help

1. **Embeddings** represent the question and searchable passages or changes as vectors. R1 uses fixed passages, R2 uses structured passages and R3 fuses lexical and dense rankings. If an essential patch never reaches the shortlist, a stronger reranker cannot recover it.
2. **Reranking** scores the question jointly with each shortlisted candidate. R4 adds this step. R5 also ranks eligible changes directly for historical and comparison views. A reranker can move a patch ahead of a similar changelog entry. The shortlist limit is eight per side. Packet budgets and deduplication still apply.
3. **Generation** reads the assembled packet and produces claims with evidence IDs. The application checks that citations refer to eligible, stored evidence. It can accept a claim that misinterprets a real source. Search can also run without this step.

Changing the embedder, its weight revision, dimensions, input prefixes or pooling profile changes the embedding index identity. Build the matching index for the selected publication. Changing only the generator, answer length or reranker reuses the same embedding index. A reranker change can still reorder evidence IDs, so review a fresh packet before sharing it.

## Selection history

| Stage | Choice | What the experiment established |
| --- | --- | --- |
| Phases 1 and 2 | Lexical search and optional local Ollama generation | Established the citation and fallback behavior. Deterministic test drafts exercised validation. No comparable Ollama answer pilot was recorded. |
| Phase 3 | Operator-selected Ollama embeddings and a separate TEI reranker | Introduced interchangeable retrieval providers. The [configuration example](phase-3.md) uses `nomic-embed-text` and `BAAI/bge-reranker-base`. These are illustrative settings without benchmark scores here. |
| Phase 4 CPU baseline | MiniLM and TinyBERT via ONNX Runtime | Supplied a reproducible, GPU-independent comparison of all six retrieval strategies. Deterministic fixture providers remain a separate software regression check. |
| Early answer pilots | Qwen2.5 1.5B Instruct and Qwen3 4B Instruct 2507 via llama-cpp-python | Compared small models on lexical packets and repeated the 4B pilot with CPU R5 retrieval. The 4B model covered 9 facts with R0 and 13 with R5. |
| Checkpoint `6ffb64e` | Qwen2.5-Coder 7B and Jina 0.5B via llama-server, TinyBERT on CPU | Established the first host preset with verified GGUFs. Fast answers sometimes repeated the question or cited every item. |
| Generator trial | Qwen3.5-9B with the original retrieval pair | Seven responses exhausted 384 tokens. Raising the limit to the application’s 800 recovered seven answers. |
| Embedding trial | Jina 1.5B with TinyBERT | More dimensions increased Click indexing time and lowered R5 recall. |
| Reranker trial | Qwen3-Reranker 0.6B with Jina 1.5B | Improved R5 recall by four percentage points over TinyBERT with the same embedder. |
| Latest combination | Qwen3-Reranker with Jina 0.5B, followed by the 9B pilot | Improved R5 recall by eight percentage points over TinyBERT with 0.5B. This combination produced the highest retrieval scores and accepted all ten answer drafts. |

The model upgrades and trial results are recorded in commits `9c680d4` through `b5520f9` after checkpoint `6ffb64e`. A checkout of that commit alone contains the original preset and earlier results.

## Ollama or llama.cpp

The distinction is the runtime and the interfaces IntelliRepo implements. The names Qwen and Jina identify the model families. The comparisons below describe this repository’s adapters. **No experiment ran identical weights, quantization, prompts, budgets and hardware through both runtimes.** These results cannot rank the engines by speed or answer quality.

| Decision | Ollama integration | llama.cpp server integration |
| --- | --- | --- |
| Selection | An installed local model name in `--model` or `local_model`. The adapter checks the local catalog and rejects remote entries. | Reserved selectors `llama.cpp` for 7B and `llama.cpp:qwen3.5` for 9B. The launcher accepts pinned model choices. |
| Identity | Generation records the selected name and digest from `/api/tags`. Embeddings require a configured digest match. | The launcher verifies the file against a pinned SHA-256 before startup. Clients check a digest-derived alias through `/v1/models` before sending evidence. An alias check assumes a trusted local server. |
| Answers | Loopback `/api/chat` on port 11434, JSON output, zero temperature and a token cap. | `/v1/chat/completions` on 18080, JSON schema constrained to the packet’s IDs, seed 42, zero temperature, 12,288-token context. Thinking is disabled for the 9B trial. |
| Embeddings | `/api/embed` with truncation disabled. The operator supplies dimensions and prefixes. | `/v1/embeddings` on 18081, pinned Jina profile, last-token pooling and distinct code/query instructions. |
| Reranking | The historical example delegates to Text Embeddings Inference. The application also supports TinyBERT independently. | Optional third server on 18082 using `/v1/rerank` with rank pooling. The original preset retains CPU TinyBERT. |
| Operations | Convenient for an existing Ollama installation with locally managed models. Disable cloud features for local operation. | The launcher manages two or three processes, verifies artifacts, selects GPU layers and stops the group together. Requires enough host memory and GPU capacity. |

**Why llama.cpp was selected for the experiments.** It gives these runs explicit control over the exact GGUF file, embedding pooling, answer schema, model placement and per-role endpoint. It also lets the latest stack use one server implementation for all three roles. Keep Ollama available for existing local model installations. The earlier 1.5B and 4B pilots used the in-process Python binding to llama.cpp, a third execution path with its own chat formatting and timing characteristics.

See the [Ollama generator](../intellirepo/generation.py), [retrieval adapters](../intellirepo/retrieval_config.py), [server clients](../intellirepo/llama.py) and [launcher](../examples/llama_servers.py). Both host setups assume local endpoints. A Compose container’s loopback belongs to the container. The bundled demo does not start these model servers.

## Model inventory

| Role | Model and format | Relevant behavior |
| --- | --- | --- |
| CPU embedder | [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2), ONNX | 384 dimensions, masked mean pooling, 256-token limit |
| CPU reranker | [ms-marco-TinyBERT-L2-v2](https://huggingface.co/cross-encoder/ms-marco-TinyBERT-L2-v2), ONNX | Question and text share a 256-token budget. One logit per pair. |
| Code embedders | [Jina 0.5B](https://huggingface.co/jinaai/jina-code-embeddings-0.5b-GGUF) and [Jina 1.5B](https://huggingface.co/jinaai/jina-code-embeddings-1.5b-GGUF), Q8_0 | 896 and 1,536 dimensions respectively. Both model cards list CC BY-NC 4.0. |
| Server reranker | [Qwen3-Reranker 0.6B](https://huggingface.co/ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF), Q8_0 | Returns indexed relevance scores. Model card lists Apache 2.0. |
| Early generators | [Qwen2.5 1.5B Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) and [Qwen3 4B Instruct 2507](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF), Q4_K_M | Python binding, 384-token pilot limit |
| Server generators | [Qwen2.5-Coder 7B Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF) and [Qwen3.5-9B](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF), Q4_K_M | Both model cards list Apache 2.0. The original preset and the trial presets use 800 output tokens in the API. |

**License constraint.** Both Jina sizes carry a noncommercial restriction. Switching between them leaves that constraint in place. Review the applicable terms or obtain suitable rights before commercial use. The runtime license does not determine the model license.

For exact revisions and digests, see [CPU pins](../examples/benchmark_models.py), [early pilot weights](../intellirepo/evaluation/pilot.py) and [server weights](../intellirepo/llama.py). The Jina adapters prepend `Candidate code snippet:` to documents and `Find the most relevant code snippet given the following query:` to questions, each followed by a newline. The application limits the input text to 4,000 characters before adding those prefixes.

## Retrieval comparison

Every row uses R5 on 50 questions. Recall@5 measures the share of each question’s evidence groups reached in five positions, averaged over questions. MRR rewards an early first hit. nDCG@10 rewards higher-grade evidence near the top. Search time excludes index construction and generation. The 30 held-out questions are all Click questions. Repeated analysis of those cases limits how confidently we can predict performance on a new repository.

| Embedding and reranker | Recall@5 | Held-out Recall@5 | MRR | nDCG@10 | Median / p95 ms | Click index s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [MiniLM + TinyBERT](../examples/benchmark/results.json) | .630 | .550 | .676 | .595 | 92 / 221 | 117.8 |
| [Jina 0.5B + TinyBERT](../examples/benchmark/jina.json) | .647 | .594 | .733 | .635 | 146 / 371 | 88.9 |
| [Jina 1.5B + TinyBERT](../examples/benchmark/jina15.json) | .610 | .533 | .711 | .608 | 168 / 298 | 149.8 |
| [Jina 1.5B + Qwen3](../examples/benchmark/jina15-qwen.json) | .650 | .567 | .705 | .616 | 246 / 583 | 148.4 |
| [Jina 0.5B + Qwen3](../examples/benchmark/jina05-qwen.json) | **.727** | **.728** | **.746** | **.669** | 237 / 568 | 90.5 |

Within each Jina size, the reranker comparisons matched all 130 R4/R5 candidate sets by location, strategy, case and side. With 0.5B, eight questions gained R5 recall, one lost recall and 41 tied. Median search cost increased by about 92 ms using unrounded times. A rare symbol missing from every candidate still needs a retrieval fix. More reranking compute cannot bring it back.

## Generation comparison

The pilot takes one question per category per repository. Ten responses cover 23 expected facts and three questions requiring a decline. “Accepted” means the response passed application validation. “Support” counts supported claim–citation pairs over all cited pairs. A fallback receives zero facts. A smaller error count can simply reflect fewer completed answers.

| Generator | Retrieval | Limit | Accepted | Facts | Errors | Support | Declines | Median / p95 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Qwen2.5 1.5B](../examples/benchmark/answers.json) | R0 | 384 | 7/10 | 1/23 | 12 | 13/59 | 0/3 | 40.76 / 131.45 |
| [Qwen3 4B](../examples/benchmark/answers.json) | R0 | 384 | 7/10 | 9/23 | 5 | 53/84 | 1/3 | 11.99 / 18.54 |
| [Qwen3 4B](../examples/benchmark/answers.json) | R5 MiniLM + TinyBERT | 384 | 8/10 | 13/23 | 6 | 59/94 | 2/3 | 11.31 / 16.75 |
| [Qwen2.5-Coder 7B](../examples/benchmark/coder.json) | R5 Jina 0.5B + TinyBERT | 384 | 9/10 | 5/23 | 3 | 17/85 | 2/3 | 5.61 / 8.98 |
| [Qwen3.5 9B](../examples/benchmark/qwen35.json) | R5 Jina 0.5B + TinyBERT | 384 | 2/10 | 4/23 | 1 | 11/14 | 1/3 | 10.66 / 13.59 |
| [Qwen3.5 9B](../examples/benchmark/qwen35.json) | R5 Jina 0.5B + TinyBERT | 800 | 9/10 | **19/23** | 4 | 87/101 | 2/3 | 11.50 / 18.10 |
| [Qwen3.5 9B](../examples/benchmark/qwen35-jina05-qwen.json) | R5 Jina 0.5B + Qwen3 | 800 | **10/10** | 18/23 | 5 | 85/105 | **3/3** | 13.51 / 21.84 |

All ten ordered evidence packets matched across the 7B and 9B TinyBERT pilots. At 384 tokens the 9B model struggled to finish. No 800-token 7B control was recorded, so the jump from 5 to 19 facts mixes budget and model changes. With the 9B model fixed at 800, Qwen3 reranking helped the model decline an unsupported laptop timing estimate. It still incorrectly inferred that PUT and DELETE retained their previous retry behavior. The sample is small and the judgments have one reviewer.

## GPU tradeoffs

Measurements used an RTX 4060 Laptop GPU with 8,188 MiB. Samples cover the entire GPU every 500 ms. These are observed peaks under different workloads and placement settings. They are not minimum hardware requirements.

| Resident combination | Work performed | Peak MiB | Remaining MiB |
| --- | --- | ---: | ---: |
| 9B + Jina 0.5B + CPU TinyBERT | Both answer budgets | 6,434 | 1,754 |
| 7B + Jina 1.5B + CPU TinyBERT | Retrieval with generator idle | 7,330 | 858 |
| 9B + Jina 1.5B + Qwen3 | Retrieval and one answer, 19 generator layers on GPU | 7,722 | 466 |
| 9B + Jina 0.5B + Qwen3 | Retrieval and ten answers, full offload requested | 7,894 | 294 |

The larger Jina combination produced one validated answer in 25.05 seconds. That is a smoke check, so it has no row in the ten-answer table. The smaller combination used more of the GPU for generation. If other applications compete for memory, reduce `--generator-layers` or move embeddings to CPU by omitting `--gpu-embeddings`. Measure the revised configuration before comparing latency.

**What would change the recommendation?** Run 7B and 9B at the same 800-token limit on identical packets, review answers independently on fresh cases and repeat timing with fixed GPU placement. Until then, the search advantage is clearer than the generation advantage.
