# Model suggestion: embedding model, reranker and decision model

Status: suggestion for the owner, 2026-11-15. Nothing is downloaded. Linked from [HANDOFF.md](HANDOFF.md).

The owner asked (chat, 2026-11-15) for one embedding model and one reranker for the skipped part of Phase 2 (P2-S04, P2-S05): "not very large one", "not have very low accuracy", "for other except llm we have 16GB VRAM". Later the same day the owner added: "i don't have decision model for now" and "suggest decision model too" (§7). No LLM is suggested here.

**Recommendation:** embedding model `Qwen/Qwen3-Embedding-0.6B`, reranker `Qwen/Qwen3-Reranker-4B`, decision model `vllm-sr/Vela-2.0-0.8B`. All three are Apache-2.0. The first two need about 9.2 GB of weights at fp16; with the decision model (about 3 GB) all three need about 12.2 GB, which leaves about 3.8 GB of the 16 GB for batches (§7).

## 1. How to read the numbers

- Every score is **vendor-reported** on the model card named in the source column. No public benchmark measures this project's task (a short value mapped to a taxonomy entity, [models.md](../../models.md)). The choice is a starting point; the P2-S09 benchmark on our ground truth decides (D30).
- Parameters, licence and "last update" come from the Hugging Face API (`https://huggingface.co/api/models/<id>`), read 2026-11-15.
- "VRAM at fp16" is this file's own calculation: parameters × 2 bytes, **weights only**. The memory a server needs on top for batches is not checked.
- "not checked" means the number was not verified today (AGENTS A3).

## 2. Embedding model

| Model id | Parameters | VRAM at fp16 (weights) | Dimensions | Max tokens | Languages | Score | Licence | Last update |
|---|---|---|---|---|---|---|---|---|
| **`Qwen/Qwen3-Embedding-0.6B`** | 595,776,512 | 1.2 GB | 1024 | 32k | 100+ | MMTEB mean 64.33, retrieval 64.64 | Apache-2.0 | 2026-04-20 |
| `Qwen/Qwen3-Embedding-4B` | 4,021,774,336 | 8.0 GB | 2560 | 32k | 100+ | MMTEB mean 69.45, retrieval 69.60 | Apache-2.0 | 2025-06-20 |
| `BAAI/bge-m3` | 568M (API gives no count; from the Arctic card's table) | 1.1 GB | 1024 | 8192 | 100+ | MMTEB mean 59.56, retrieval 54.60 | MIT | 2024-07-03 |
| `Snowflake/snowflake-arctic-embed-l-v2.0` | 567,754,752 | 1.1 GB | 1024 | 8192 | not checked | MMTEB: not checked. MIRACL (4 languages) 55.8, against bge-m3 56.8 in the same table | Apache-2.0 | 2025-07-28 |

Sources: the MMTEB rows, dimensions, max tokens and languages of the Qwen models and the bge-m3 MMTEB row are from the [Qwen3-Embedding-4B card](https://huggingface.co/Qwen/Qwen3-Embedding-4B) ("MTEB (Multilingual)" table; the card says the other models' scores were read from the MTEB leaderboard on 2025-05-24). bge-m3 dimensions, max tokens and languages: [bge-m3 card](https://huggingface.co/BAAI/bge-m3). Arctic numbers: [snowflake-arctic-embed-l-v2.0 card](https://huggingface.co/Snowflake/snowflake-arctic-embed-l-v2.0). The live leaderboard is at [MTEB leaderboard](https://huggingface.co/spaces/mteb/leaderboard); it was not read today.

**Why `Qwen/Qwen3-Embedding-0.6B`:**

- It is the best small model in the table: 4.8 points above bge-m3 on the MMTEB mean and 10 points on MMTEB retrieval, at the same size.
- 1024 dimensions fit pgvector's 4,000-dimension limit for halfvec HNSW indexes (P2-S01) and keep the index small. The 4B model's 2560 dimensions also fit but make the index 2.5 times larger.
- The 4B model is 5 points better, but it does not fit in 16 GB together with the 4B reranker (8.0 + 8.0 GB of weights, no room for batches). Of the two places to spend the memory, the reranker is the better one: see §3.
- Tier 1 also has the lexical trigram search (P2-S03), so the embedding model is not the only source of candidates.

## 3. Reranker

| Model id | Parameters | VRAM at fp16 (weights) | Max tokens | Languages | Score | Licence | Last update |
|---|---|---|---|---|---|---|---|
| `Qwen/Qwen3-Reranker-0.6B` | 595,776,512 | 1.2 GB | 32k | 100+ | MMTEB-R 66.36 | Apache-2.0 | 2026-04-16 |
| **`Qwen/Qwen3-Reranker-4B`** | 4,021,784,576 | 8.0 GB | 32k | 100+ | MMTEB-R 72.74 | Apache-2.0 | 2026-04-16 |
| `BAAI/bge-reranker-v2-m3` | 567,755,777 | 1.1 GB | not checked (the card's example uses 512) | multilingual (count not stated) | MMTEB-R 58.36 | Apache-2.0 | 2024-06-24 |
| `mixedbread-ai/mxbai-rerank-large-v2` | 1,543,714,304 | 3.1 GB | not checked | 100+ | MMTEB-R: not checked. Its own card: BEIR 57.49, multilingual 29.79 (a different metric set, not comparable with the rows above) | Apache-2.0 | 2026-04-08 |

Sources: the MMTEB-R rows, max tokens and languages of the Qwen models and the bge-reranker-v2-m3 MMTEB-R row are from the [Qwen3-Reranker-4B card](https://huggingface.co/Qwen/Qwen3-Reranker-4B) ("Evaluation" table). The card states that all rows were run on the top 100 candidates retrieved by `Qwen/Qwen3-Embedding-0.6B`. Other rows: [bge-reranker-v2-m3 card](https://huggingface.co/BAAI/bge-reranker-v2-m3), [mxbai-rerank-large-v2 card](https://huggingface.co/mixedbread-ai/mxbai-rerank-large-v2).

**Why `Qwen/Qwen3-Reranker-4B`:**

- The reranker sets the order of the candidates and so the smallest k (X2.2) and what tiers 2 and 3 see. With a 1% error target (D5) this is where accuracy matters most.
- Its published score (MMTEB-R 72.74) was measured on candidates from `Qwen/Qwen3-Embedding-0.6B`. That is exactly the recommended pair, so the pair is the one combination with a published number. It is 6.4 points above the 0.6B reranker and above what the 4B embedding model reaches alone on retrieval (69.60).
- The non-commercial rerankers (jina-reranker-v3.5, zerank-2) are left out because of their licences ([models.md](../../models.md) §2).
- Risk, not checked: speed. Reranking 50 candidates per value with a 4B model is the slowest step of tier 1. If the measured speed in P2-S09 is too low, the fallback is `Qwen/Qwen3-Reranker-0.6B` (same serving command, 1.2 GB).

## 4. Download

Model pages: <https://huggingface.co/Qwen/Qwen3-Embedding-0.6B> and <https://huggingface.co/Qwen/Qwen3-Reranker-4B>.

```bash
pip install -U huggingface_hub
hf download Qwen/Qwen3-Embedding-0.6B --local-dir ~/models/Qwen3-Embedding-0.6B
hf download Qwen/Qwen3-Reranker-4B --local-dir ~/models/Qwen3-Reranker-4B
```

Download sizes are about the fp16 weight sizes above (1.2 GB and 8.0 GB); the exact file sizes are not checked. The `hf` command needs a recent `huggingface_hub`; on an older one the same arguments work with `huggingface-cli download` (version on the GPU machine: not checked). Each download is confirmed by the owner per model (#87).

## 5. Serving behind `/v1`

The client of P2-S02 calls `POST <STD_EMBED_URL>/embeddings`, `POST <STD_RERANK_URL>/rerank` and `GET <url>/models`. vLLM serves all three under `/v1` ([vLLM pooling docs: embed](https://github.com/vllm-project/vllm/blob/main/docs/models/pooling_models/embed.md), [scoring](https://github.com/vllm-project/vllm/blob/main/docs/models/pooling_models/scoring.md)). Newest stable vLLM release on 2026-11-15: v0.32.0 ([releases](https://github.com/vllm-project/vllm/releases)). The commands below are taken from those pages and the model cards; they were **not run**.

```bash
# embedding model, port 8001
vllm serve Qwen/Qwen3-Embedding-0.6B --runner pooling --dtype float16 \
  --port 8001 --gpu-memory-utilization 0.15 --api-key "$STD_GPU_API_KEY"

# reranker, port 8002 (run from a checkout of the vLLM repository, for the template file)
vllm serve Qwen/Qwen3-Reranker-4B --runner pooling --dtype float16 \
  --hf_overrides '{"architectures": ["Qwen3ForSequenceClassification"],"classifier_from_token": ["no", "yes"],"is_original_qwen3_reranker": true}' \
  --chat-template examples/pooling/score/template/qwen3_reranker.jinja \
  --port 8002 --gpu-memory-utilization 0.70 --api-key "$STD_GPU_API_KEY"
```

- The two `--gpu-memory-utilization` values (0.15 + 0.70 of 16 GB = 2.4 GB + 11.2 GB) are a starting split, not measured. Start the reranker second and lower its value if it fails to start.
- The `--hf_overrides` line and the template are what the vLLM scoring page gives for the original Qwen3 reranker weights ([example](https://github.com/vllm-project/vllm/blob/main/examples/pooling/score/qwen3_reranker_online.py)).
- `.env` keys on the machine that runs `std` (values are examples; put the real host in `.env` only):

```text
STD_EMBED_URL=http://<gpu-host>:8001/v1
STD_EMBED_MODEL=Qwen/Qwen3-Embedding-0.6B
STD_RERANK_URL=http://<gpu-host>:8002/v1
STD_RERANK_MODEL=Qwen/Qwen3-Reranker-4B
```

- Register them once (P2-S01), after the owner's yes for each model:

```bash
std model register --key qwen3-embedding-0.6b --role embedder --family qwen --served-name Qwen/Qwen3-Embedding-0.6B --dims 1024 --licence Apache-2.0
std model register --key qwen3-reranker-4b --role reranker --family qwen --served-name Qwen/Qwen3-Reranker-4B --licence Apache-2.0
```

## 6. Open points for the owner

- **Instructions.** Both Qwen models are trained with a one-line task instruction on the query side; the embedding card reports a drop of about 1% to 5% in retrieval without it. The plan's client sends the value as plain `input` (P2-S02). Whether to add an instruction is a design choice for P2-S04 and P2-S05, to be measured in P2-S09. The reranker template above uses a web-search default instruction when none is sent.
- **llama.cpp.** The plan marks llama.cpp's rerank response shape as unverified (P2-S02 T04). The commands above use vLLM, whose `/v1/rerank` shape is the one the plan expects.
- **Not checked today:** the live MTEB leaderboard (a newer small model may exist), throughput of both models on a 16 GB GPU, and peak memory under batches.

## 7. Decision model (tier 2)

Tier 2 asks a System-One decision model one `choice` question per candidate, with the 5 match-type options, through `POST <STD_DECISION_URL>/systemone`, and stores the option probabilities (P2-S02, P2-S06). The model must answer `choice` questions with probabilities, read short multilingual values, and be of a different family than the tier-3 LLM (D26). Tier 2 stays skipped in the build until the owner starts a decision server.

| Model id | Parameters | GPU memory for weights | Max tokens | Languages | Score | Licence | Last update |
|---|---|---|---|---|---|---|---|
| **`vllm-sr/Vela-2.0-0.8B`** | 756M | about 3 GB (FP32) | 16,384 | 17 listed | Jev Decision Index: not stated on its card | Apache-2.0 | 2026-10-07 |
| `vllm-sr/Vela-2.0-4B` | 4.2B | about 17 GB (FP32) | 16,384 | 17 listed | Jev Decision Index 0.2.1: 31.91 | Apache-2.0 | 2026-10-07 |
| `vllm-sr/Vela-2.0-9B` | 7.9B | about 32 GB (FP32) | 16,384 | 17 listed | Jev Decision Index 0.2.1: 41.63 | Apache-2.0 | 2026-10-07 |
| `convaiinnovations/laya-multilingual` | 322M | 0.6 GB at fp16 (this file's calculation) | 1024 (up to 8,192) | 100+ | No index score on its card. Its own card reports macro ECE 0.387 on MASSIVE (51 languages); [models.md](../../models.md) §6 records an independent AUC of 0.48 to 0.51 for Laya | Apache-2.0 | 2026-10-03 |

Sources: [Vela-2.0-0.8B card](https://huggingface.co/vllm-sr/Vela-2.0-0.8B), [Vela-2.0-4B card](https://huggingface.co/vllm-sr/Vela-2.0-4B) and its [USAGE.md](https://huggingface.co/vllm-sr/Vela-2.0-4B/blob/main/USAGE.md), [Vela-2.0-9B card](https://huggingface.co/vllm-sr/Vela-2.0-9B), [laya-multilingual card](https://huggingface.co/convaiinnovations/laya-multilingual). The Vela memory figures are the cards' own ("GPU parameter memory", FP32, runtime allocations excluded); the cards say fp16 is not supported. The Vela languages are the 17 in the card metadata (ar, zh, cs, nl, en, fr, de, hi, it, ja, ko, pl, pt, ru, es, sv, th). All scores are vendor-reported; the index is a community leaderboard whose editions cannot be compared (models.md §6).

**Why `vllm-sr/Vela-2.0-0.8B`, and its limit:**

- **Fit.** It is the only model of the Vela 2.0 family that fits: the 4B model needs about 17 GB for its weights alone, more than the whole 16 GB, and the 9B about 32 GB. The 27B and 35B models of models.md §6 (d3, JEV-35B) are far outside. With the embedding model and the reranker loaded, about 3.8 GB stays free; the runtime memory of the three servers together is not checked.
- **Interface.** Its repository ships `vela2_serve.py`, which serves `POST /v1/systemone` with `choice` questions and probabilities, the request the plan's client sends. Its family (Qwen3.5-based per the 4B card's licence note; the 0.8B base is `vllm-sr/Decision-2.0-Eos-0.8B`) must differ from the tier-3 LLM's family: check this against the LLM in use before registering.
- **Limit: its accuracy for our task is unknown.** The card gives no Decision Index for the 0.8B model, and the larger 4B scores 31.91. No decision model is trained on the exact / broader / narrower distinction (models.md §6). So this is the model that fits, not a model shown to be accurate. The plan handles this: tier 2 is switched on per type only if the P2-S09 benchmark shows that it helps (P2-S09 step 5); otherwise tier 1 feeds tier 3 directly. A decision model of the accuracy of Vela-2.0-9B needs a GPU with about 40 GB.
- The phases run one at a time (`std run --phase`), so the three models never have to answer at the same moment; but even alone, the 4B model does not fit in 16 GB.

Download and serve (commands from the card and USAGE.md, **not run**):

```bash
hf download vllm-sr/Vela-2.0-0.8B --local-dir ~/models/Vela-2.0-0.8B   # about 2.0 GB of weights
pip install torch "transformers>=5.17" safetensors tokenizers numpy fastapi uvicorn
cd ~/models/Vela-2.0-0.8B && python vela2_serve.py --model . --device cuda --port 8003
```

Model page: <https://huggingface.co/vllm-sr/Vela-2.0-0.8B>. The model loads with `trust_remote_code` (its own Python files run on the GPU machine): read them before the first start. The server ignores the `Authorization` header unless `VELA2_API_KEY` is set; `model` in a request must equal the served name.

```text
STD_DECISION_URL=http://<gpu-host>:8003/v1
STD_DECISION_MODEL=vllm-sr/Vela-2.0-0.8B
```

```bash
std model register --key vela-2.0-0.8b --role decision --family qwen --served-name vllm-sr/Vela-2.0-0.8B --licence Apache-2.0
```

Not checked: whether `vela2_serve.py` answers `GET /v1/models` (the plan's client checks the served model there, P2-S02 T03 and T06); the family value `qwen` (taken from the 4B card's note, not stated for the 0.8B base); speed.
