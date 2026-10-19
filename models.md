# Model Analysis for the Standardization Pipeline (2026-10-19)

Sources:
- Licence tags, sizes and dates come from the Hugging Face API, checked 2026-10-19.
- Benchmark numbers come from model cards and papers, and are **vendor-reported** unless marked [I] (independent).
- [U] = unverified.

No public benchmark measures our task: a short value mapped to a taxonomy entity, with match type exact/broader/narrower/related/none. **Every choice below is a candidate to test on our own ground truth, not a decision.**

---

## 1. Where models are used

| Pipeline step | Job | Model type |
|---|---|---|
| Candidate search | find the entities whose meaning is similar to the value | embedding model (vectors in pgvector) |
| Rerank | re-score the top 20–50 candidates | reranker (cross-encoder) |
| Judge | choose the candidate and its match type | generative LLM **or** a System-One decision model |
| Agent reviewer (later) | approve / reject / escalate | decision model or LLM |
| Column-type detection | "this column holds skills" | decision model, small classifier or LLM |

---

## 2. Licences: what each allows

| Licence | Models | Internal non-commercial use | Commercial use | OSI open source |
|---|---|---|---|---|
| Apache-2.0 / MIT | Qwen3/3.5/3.8 (most sizes), Qwen3-Embedding, Qwen3-Reranker, bge-m3, bge-reranker-v2-m3, mxbai-rerank-v2, Gemma 4, gpt-oss, Vela 2.0, d3, JEV-35B (autotrust), Laya, CLM, Von, GLiNER2.5-Decide | yes | yes | yes |
| CC-BY-NC-4.0 | Jellyfish (all sizes), jina-reranker-v2 / v3 / v3.5, jina-embeddings-v5-text, OpenJev | yes | **no** (needs a vendor licence or API) | no |
| Qwen Research Licence | jina-embeddings-v4 | research and evaluation only | no | no |
| ReLiK | Apache-2.0 on the HF cards, CC BY-NC-SA on GitHub (conflict) [U] | yes | unclear | unclear |

For every role, an Apache/MIT model scores the same as or better than the non-commercial one (see §3). Choosing "OSI only" therefore costs no quality.

---

## 3. Embedding models (candidate search)

| Model | Licence | Size | Languages | Benchmark | Verdict |
|---|---|---|---|---|---|
| **Qwen3-Embedding 0.6B / 4B / 8B** | Apache-2.0 | 0.6 / 4 / 7.6B | 100+ | MMTEB mean 64.3 / 69.5 / 70.6 | **Test** (0.6B and 4B) |
| **bge-m3** | MIT | 568M | 100+ | MIRACL 69.2 | **Test**: mature; also gives sparse vectors for hybrid search |
| arctic-embed-l-v2.0 | Apache-2.0 | 568M | 74 | BEIR 55.7, MIRACL 66.0 | optional 4th |
| multilingual-e5-large | MIT | 560M | ~100 | MIRACL 66.5 | baseline |
| jina-embeddings-v4 | Qwen Research | 3.75B | 30+ | MMTEB 66.5 | skip: oversized, built for documents and images, restrictive licence |
| TechWolf/JobBERT-v3 | MIT | — | 6 | job titles | **Test for job titles only** |

Sources: [Qwen3-Embedding](https://huggingface.co/Qwen/Qwen3-Embedding-8B), [bge-m3](https://huggingface.co/BAAI/bge-m3), [jina-embeddings-v4](https://huggingface.co/jinaai/jina-embeddings-v4), [JobBERT-v3](https://huggingface.co/TechWolf/JobBERT-v3)

## 4. Rerankers

| Model | Licence | Size | Benchmark | Verdict |
|---|---|---|---|---|
| **Qwen3-Reranker-4B** | Apache-2.0 | 4B | MMTEB-R 72.7; MIRACL 76.6 (in Jina's own table) | **Test first** |
| Qwen3-Reranker-0.6B | Apache-2.0 | 0.6B | MMTEB-R 66.4 | fast tier |
| **bge-reranker-v2-m3** | Apache-2.0 | 568M | MIRACL 69.3 | **Test**: cheap, compares one candidate at a time (pairwise) |
| mxbai-rerank-large-v2 | Apache-2.0 | 1.5B | BEIR 57.5 | optional |
| jina-reranker-v3.5 | CC-BY-NC | 0.6B | BEIR 63.2, MIRACL 74.1 | non-commercial; each score depends on the other candidates in the same list, which makes cut-offs harder to set |
| jina-reranker-v2 | CC-BY-NC | 278M | MMTEB-R 63.7 | superseded by Qwen3-Reranker-0.6B |

Sources: [Qwen3-Reranker-4B](https://huggingface.co/Qwen/Qwen3-Reranker-4B), [jina-reranker-v3.5](https://huggingface.co/jinaai/jina-reranker-v3.5), [bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3)

## 5. Judges, option A: generative LLMs (structured JSON output)

| Model | Licence | Size (VRAM at FP8) | Multilingual | Notes |
|---|---|---|---|---|
| **Qwen3.8-27B** (fallback Qwen3.5-27B) | Apache-2.0 | 27B (~28 GB) | broad | likely accuracy leader at this size; turn "thinking" off |
| **Gemma 4 31B-it** | Apache-2.0 | 31B (~31 GB) | broadest | good contrast to Qwen |
| **gpt-oss-120b** | Apache-2.0 | ~63 GB MXFP4, ~5B active | weaker outside English | good reasoning over candidate lists; candidate agent reviewer |
| **Qwen3.5-35B-A3B / Gemma 4 26B-A4B** | Apache-2.0 | MoE, 3–4B active | broad | fast first-pass tier for millions of values |
| Jellyfish 7/8/13B | CC-BY-NC | 7–13B | English only | built for yes/no record matching only; 2023–24 base models; **skip** |

Skipped: Llama 4 (custom licence), Phi-4 (weak outside English), GLM-5.x and DeepSeek V4.1 (too large).

Evidence: LLMs with few or no examples can match fine-tuned matchers on product-matching tasks, but prompts must be tuned per model ([Peeters & Bizer](https://arxiv.org/abs/2310.11244)). Fine-tuning with structured explanations helps further ([arXiv 2409.08185](https://arxiv.org/abs/2409.08185)).

## 6. Judges, option B: System-One decision models

**What they are.** You give the model a text (the "state") plus typed questions: *Choice*, *Yes/No* ("Noul") or *Score*. It returns probabilities in one forward pass and writes no text, so there are no parse errors and it is fast (30–500 ms).

The idea comes from **Jev** by TypeSafe: closed, hosted only, early access since 2026-09-15 ([DataCamp](https://www.datacamp.com/blog/system-one-models-jev)). Open-weight copies appeared within weeks. Almost all of them are from Sept–Oct 2026.

| Model | Licence | Size | Outputs | Evidence | Verdict |
|---|---|---|---|---|---|
| **Vela-2.0-9B** | Apache-2.0 | 7.9B, ~32 GB FP32 | Choice, Yes/No, Score, Span, Set | Jev Index 41.6; 17 languages stated | **Test**: most documented calibration settings |
| **d3** (vLLM Semantic Router) | Apache-2.0 | 27B (Qwen3.8) | Choice, Yes/No, Score | Index 66.3 (top of the official board) | **Test**: multilingual not stated |
| **JEV-35B** (autotrust; not TypeSafe) | Apache-2.0 | 35B MoE, ~3B active; NVFP4 ~23 GiB | up to 256 options | Index 59.7; 455k downloads | **Test** (alternative to d3) |
| pplx-decider-v1.2 | Apache-2.0 | 27B | joint questions | Index 68.1, but partly trained on the benchmark's own training data | caution |
| Laya / Laya-multilingual | Apache-2.0 | 421M / 322M | Choice, Score, Yes/No | in-task ECE 0.03, but **its own zero-shot ECE is 0.204**; [I] AUC 0.48–0.51 on answer verification, i.e. no better than chance | only as a tiny model fine-tuned on our data |
| CLM-v0.1-8B | Apache-2.0 | 8B, English | ranks a fixed candidate set | [I] AUC 0.57; vendor results come after fine-tuning | skip for now |
| GLiNER2.5-Decide | Apache-2.0 | 340M / 287M multilingual | label sets | thresholds, not probabilities | column-type detection candidate |
| Von 1.3 | Apache-2.0 | 395M, English | Choice, Yes/No, Score | 0 answer flips when options are shuffled [V] | column-type detection candidate |
| OpenJev | CC-BY-NC | — | — | — | non-commercial |

Ecosystem facts:
- The **Jev Decision Index** is a community leaderboard on Hugging Face, not run by TypeSafe ([Space](https://huggingface.co/spaces/multimodalart/jev-decision-index)). Its benchmark changed between editions, so scores from different editions can't be compared.
- **What people build with these models** (from [awesome-jev](https://github.com/cobanov/awesome-jev) and [madewithjev](https://madewithjev.com/categories/tools-and-apps)):
  - routing and guardrails: LangChain/LiteLLM routing, tool-call firewalls, RAG relevance checks
  - code-review gates
  - DuckDB and Google Sheets functions that return decisions
  - document classifiers
- **Nobody has built entity matching, record linkage or column-type detection with them yet.**

[I] Independent check ([typed-decision leaderboard](https://huggingface.co/spaces/mayafree/typed-decision-leaderboard), 2,018 answer-verification items):
- Jev 0.735 AUC; ZTC-Judge-27B 0.729
- several open models score no better than a **content-blind baseline (0.622)**

Known weaknesses ([critique](https://www.boshengding.com/blog/decisions-not-strings-what-typesafes-jev-gets-right)):
- Answers can change when the options are shuffled. For Jev, 37% of answers changed on one benchmark.
- Calibration is mostly checked by the vendors on their own data.
- Weak on counting, dates and adversarial input.

**Fit for us:**

| Use | Fit |
|---|---|
| (a) Match-type judge | The question fits directly: a *Choice* with 5 described options. But no model is trained on this subtle exact/broader/narrower distinction. Vendor ECE of 0.03–0.1 is far too loose for a 1% target, so **only our own calibration counts**. |
| (b) Agent reviewer | Good as a fast first filter for approve / reject / escalate, always with an escalation path. |
| (c) Column-type detection | The easiest fit: small inputs and a fixed label set. |

## 7. Serving (llama.cpp, vLLM, SGLang)

- All three offer an OpenAI-compatible `/v1/chat/completions` endpoint. The app talks only to that endpoint, so switching engines is a config change.
- Structured output:
  - vLLM: JSON schema via xgrammar / llguidance / outlines.
  - SGLang: JSON schema / regex via xgrammar.
  - llama.cpp: `json_schema` / GBNF grammars.
- Bulk batch work: vLLM is best (offline batch runner), SGLang is comparable, and llama.cpp is weakest.
- System-One models (Vela, d3, Laya…) use their own Python or HTTP interfaces, not chat completions. The app needs a second, small adapter for them. Several copy Jev's `/v1/systemone` request format.
- Shared remote GPU (decided: timeouts + retries; after retries run out, queue and continue):
  - connect timeout ~5 s, read timeout 60–120 s
  - exponential backoff with jitter on 5xx / 429 / connection reset
  - concurrency capped on our side
  - health check `/health` or `/v1/models`
  - results saved per value so a tunnel drop can resume

## 8. Shortlist to benchmark on our ground truth

| Role | Candidates |
|---|---|
| Embedding | Qwen3-Embedding-0.6B, Qwen3-Embedding-4B, bge-m3 (+ JobBERT-v3 for job titles) |
| Reranker | Qwen3-Reranker-4B, bge-reranker-v2-m3 |
| Judge, LLM | Qwen3.8-27B (or 3.5-27B), Gemma 4 31B, gpt-oss-120b; MoE tier Qwen3.5-35B-A3B |
| Judge, decision model | Vela-2.0-9B, d3 or JEV-35B; Laya-multilingual fine-tuned on our data |
| Column-type detection | GLiNER2.5-Decide multilingual, Vela-0.8B, an LLM baseline |

Rules for every test:
1. Fit our own calibration (temperature or isotonic) on our labeled pairs. Never trust a vendor's ECE.
2. Pick the auto-approval cut-off on held-out data, with a statistical bound showing ≤1% error.
3. Run every Choice model twice with the options shuffled, and count how often the answer changes.
4. Measure each language separately (Latin, Cyrillic, CJK, Arabic…).
5. Record speed and GPU memory, not only accuracy.
