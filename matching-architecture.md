# Matching Architecture Options (2026-10-19)

**Purpose:** choose how a value becomes an `(entity, match type)` decision.

Sources are linked inline. [U] = estimate, not verified. Model names refer to the analysis in `models.md`.

---

## 1. What real systems achieve

Statistics offices have done this for decades: free-text occupations and industries coded into SOC, ISCO and NAICS.

| System | Design | Automation | Accuracy | Source |
|---|---|---|---|---|
| ONS Census 2021 (UK) | dictionary: exact → weighted fuzzy → context rule → review; failures reviewed weekly to grow the dictionary | 65% occupation, 53% industry | **97%** | [ONS](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/methodologies/automatedtextcodingcensus2021) |
| US Census ACS | ML model with a confidence cutoff; the rest coded by clerks | 43% occupation, 56% industry | not published | [Census](https://www.census.gov/library/working-papers/2012/demo/thompson-01.html) |
| NIOSH NIOCCS | dictionary + rules, confidence tiers | 31–36% at high confidence | kappa 0.84 (2-digit) | [PMC](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC4771928/) |
| Statistics Canada | list lookup → fastText ML → threshold | — | met production goals | [StatCan](https://www150.statcan.gc.ca/n1/en/catalogue/11-522-X202100100013) |
| ESCO skill linking (retrieve + GPT-4 rerank) | embeddings → LLM chooses | ranking only | correct answer in top 10 for 60–69% | [Decorte et al.](https://arxiv.org/html/2307.03539v1) |
| ESCO occupation/skill linking (embeddings) | sentence embeddings | — | top-1 accuracy 0.54 occupations, 0.40 skills | [arXiv 2512.03195](https://arxiv.org/html/2512.03195v1) |
| OpenSanctions company matching | blocking by country/script → scorer | — | rules 91% F1; GPT-4o 99% F1, but fails on names written in different alphabets | [arXiv 2603.11051](https://arxiv.org/pdf/2603.11051) |

**Two hard facts for our target:**
1. **Humans disagree a lot at fine detail.** Two trained coders agree on only 42–53% of 4-digit ISCO occupation codes (search-result summary [U]). Machine error can't be measured below the noise in its own labels. A "1% error" target only makes sense where humans themselves agree at ≥99%: exact names, countries, industry codes from labels, company identifiers. It does **not** make sense for fine-grained occupation or skill choices unless the labeling rules are very precise.
2. **No production system reaches 1% error at high automation.** The best anchor (ONS) is 3% error at 53–65% automation. A 1% target means **less automation and more review**, especially at first.

---

## 2. How the auto-approval cut-off is set (the same in every option)

- **Method:** "Learn then Test" with a Clopper-Pearson bound ([LTT](https://arxiv.org/abs/2110.01052)):
  1. Sort the labeled items by score.
  2. Starting from the highest scores, find the lowest cut-off where the statistical upper bound on the error of everything above it is ≤ 1%.
- **Sample size:** about 300 auto-approved items with **0** errors are needed (or ~475 with 1 error). With 300 labels in total, a 1% bound is essentially out of reach until labels grow. **This matches your choice "start with 300, grow via reviews":** at first, almost everything except rule-based exact matches goes to review.
- **Labels must be a random sample of real values.** Review decisions are not random: the hard cases go to review. So a **random audit slice** (2–5% of auto-approved values, re-checked by a human) is the only valid source for setting the cut-off. Review decisions are still used for training.
- **broader / narrower / related** decisions always go to review until that class has enough labels to prove its own error rate.

---

## 3. Options

All options share the same first steps:

```
distinct value → saved decision? (reuse) → exact authority name / alias? (rule) → …
```

### Option 0: Dictionary cascade (ONS style)
`exact → weighted fuzzy (RapidFuzz / pg_trgm) → context rules → review`

Every review decision adds an alias, so the dictionary grows.

| Pros | Cons |
|---|---|
| No GPU; fully explainable; proven in census production | Can't handle meaning (`"Coder"` → software developer) or other languages; coverage stops around 50–65% |

### Option A: Cheap-first cascade + one combined, calibrated score
```
exact/alias → candidates: trigram + embeddings (bge-m3 / Qwen3-Embedding)
→ reranker (bge-reranker-v2-m3 or Qwen3-Reranker-4B)
→ combined score: a small logistic regression over all signals, calibrated on audit labels
→ high and certified: approve | uncertain: judge model → re-score | else review
```

| Pros | Cons |
|---|---|
| Cheapest GPU use (the judge only sees the uncertain 20–30% [U]); each signal is visible and explainable; standard practice | More parts; the combined score is only as good as its signals |

Rough cost: about 1 GPU-hour per million distinct values [U].

### Option B: Decision model first
```
candidates (trigram + embeddings) → System-One model (Vela-2.0-9B / d3 / JEV-35B)
scores each candidate: Choice{exact, broader, narrower, related, none}
→ our own calibration → certified: approve | else larger LLM judge → review
```

| Pros | Cons |
|---|---|
| One probability per decision; simple; fast (30–500 ms) | These models are weeks old and unproven on entity matching; several independently scored no better than a baseline that ignores content ([leaderboard](https://huggingface.co/spaces/mayafree/typed-decision-leaderboard)); some change answers when the options are shuffled |

Rough cost: 2–4× option A [U].

### Option C: Ensemble agreement
```
candidates → 2–3 independent judges (e.g. reranker + decision model + MoE LLM)
→ approve only if all agree and the combined score is certified
→ disagreement → large judge (27B–120B) → review
```

| Pros | Cons |
|---|---|
| Highest precision; no single model's blind spot slips through | Lowest automation per GPU-hour; most to run and maintain |

Rough cost: 5–10× option A [U].

### Option D: Option A + improvement loop
Option A, plus:
- review decisions periodically fine-tune the embedder and reranker (hard negatives from rejections)
- the combined score is re-fit on the growing random audit slice
- every retrain triggers re-calibration

| Pros | Cons |
|---|---|
| Automation grows over time, as in ONS's weekly dictionary reviews | Needs strict versioning and discipline; a feedback loop is possible if the audit slice is skipped |

---

## 4. Option E: tiered deterministic → decision → reasoning design (draft for approval)

Decisions this is built on:
- AI tiers **only suggest**
- the reasoning tier may search our reference data (no internet)
- no GPU time limit
- tiers must use **models from different base families**
- 1% default error, adjustable per type
- 5% audit slice
- second labeler only for the hard types

```
Tier 0  DETERMINISTIC  (no GPU, the only tier that approves automatically)
        saved decision → exact authority name/alias (unique + trusted) → code match
        → per-type rules (org: name + country/domain/ID; location: name + context)
        ↓ unresolved
Tier 1  RETRIEVAL      trigram + embeddings (bge-m3, XLM-R family) → reranker (bge-reranker-v2-m3)
        → keep only the top-k, where k is the SMALLEST number that still contains the right
          answer ≥ 99% of the time on ground truth (measured per entity type)
        ↓
Tier 2  FAST DECISION  decision model (Qwen family: Vela-2.0-9B or d3) answers per candidate:
        Choice{exact, broader, narrower, related, none} + probability  (~30–500 ms)
        ↓ always (because AI only suggests), but tier 3 runs only on the uncertain band
Tier 3  SLOW REASONING reasoning LLM from a DIFFERENT family (gpt-oss-120b or Gemma 4),
        with tools: search_reference(text), get_entity(id), get_parents/children(id)
        → answer + evidence + reasons. Never sees tier 2's answer (independent opinion).
        ↓
Tier 4  REVIEW QUEUE   human now / agent later; sees candidates, both AI opinions, evidence.
        Sorted so agreeing high-confidence suggestions can be confirmed quickly.
```

Why it is built this way:

| Choice | Reason | Source |
|---|---|---|
| Only tier 0 approves | Your rule. It also removes the hardest risk: certifying AI error below 1% with few labels. | §2 |
| Smallest k that keeps the right answer | Fewer candidates mean a cheaper and more accurate judge (less to confuse), while recall stays measured | your request |
| Different model families per tier | Wrong answers from related models overlap far more than chance; 9 judges from 7 families behaved like ~2 independent votes | [arXiv 2506.07962](https://arxiv.org/html/2506.07962v1), [Apple](https://pr-mlr-shield-prod.apple.com/research/correlated-llm-evaluation-panels) |
| Tier 3 doesn't see tier 2's answer | Independence; a disagreement is a useful signal for reviewers | same |
| "none" is always an option | Decision models are forced to choose without it | [noze.it](https://www.noze.it/en/insights/jev-system-one-typed-decisions/) |
| Tools for the reasoning tier | Tool-using entity-linking agents beat single-pass linkers (93.7% vs ~70% in QA linking) | [ELA](https://arxiv.org/html/2508.03865v3) |
| Decision models are Qwen-based | d3, pplx-decider and Clef are all built on Qwen3.8-27B. Vela is Qwen3.5. Non-Qwen decision models (Laya, Von, GLiNER-Decide) are small and weakly evidenced, so the reasoning tier carries the diversity instead | [d3 recipe](https://recipes.vllm.ai/vllm-sr/d3) |

### Status: fixed backbone plus measured slots (not final models)

**Fixed:**
- Tier 0 is the only auto-approver.
- Retrieval comes before any AI tier.
- AI tiers give independent suggestions, from different model families.
- Review decisions become new aliases, so tier 0 resolves more values each run.
- A 5% audit checks that tier-0 approvals stay within the error target.

**Decided per entity type by the benchmark:**
- whether tier 2 is enabled
- whether tier 3 is enabled
- which models fill each slot
- the k for retrieval

**Known uncertainties and risks:**

| # | Risk | Mitigation |
|---|---|---|
| 1 | Tier 2 may add nothing beyond tier 3 when AI only suggests | benchmark with and without it |
| 2 | Decision models are weeks old and unproven on this task | treat as candidates only |
| 3 | 99% recall at a small k may be impossible for skills and occupations (published top-1 accuracy is 0.40 / 0.54) | cap k, report recall, rely on tier-3 search tools |
| 4 | Exact aliases can be shared across entities (e.g. O*NET alternate titles under several occupations; noisy Wikidata aliases) | auto-approve only names that are **unique within the entity type** and come from sources marked trusted; 5% audit |
| 5 | GPU memory: tier 2 + tier 3 + retrieval models together exceed 80 GB | run tiers one after another in batch (load, run, unload) |
| 6 | **Review volume is the real bottleneck.** Automation equals the tier-0 rate (UK census: 53–65% with dictionaries; much lower for technologies). | bulk-confirm when both AI tiers agree; the alias loop grows tier 0; later an agent reviewer, once proven against ground truth |

What AI suggestions are still used for:
- ordering and pre-filling the review queue
- proposing the match type
- later, the **agent reviewer**. An agent reviewer that decides on its own is a separate step that will need its own proof against ground truth before it is allowed to decide.

## 5. Extra data and tools that raise accuracy

Ranked by accuracy gained per unit of effort (opinion). Licences need checking at download.

| # | Data / tool | Adds | Licence | Helps |
|---|---|---|---|---|
| 1 | ESCO alt + hidden labels, all 28 languages | multilingual aliases | EU reuse (attribution) | skills, occupations |
| 2 | O*NET Alternate Titles + Sample of Reported Titles (incl. short titles) | ~60k title synonyms + abbreviations [U] | CC BY 4.0 | job titles |
| 3 | Wikidata **subset** via SPARQL/QLever (not the full dump), using properties P4652 ESCO occupation, P4644 ESCO skill, P8283 ISCO-08, P4496 NACE, P3224 NAICS, P1796 ISIC, P2357 CIP, P1278 LEI, P6782 ROR, P1566 GeoNames, P856 website, P249 ticker (IDs verified) | multilingual aliases + links between authorities + domain→org | CC0 | all types |
| 4 | GLEIF ISO 20275 legal-form list (ELF, 3,600+ forms, local names + abbreviations) | company suffix normalization | GLEIF open data | organizations |
| 5 | GeoNames alternateNamesV2 (incl. IATA, abbreviations) | multilingual place names | CC BY 4.0 | locations |
| 6 | ROR dump | acronyms, aliases, websites | CC0 | institutions |
| 7 | O*NET Technology Skills | technology names + job context | CC BY 4.0 | technologies |
| 8 | GitHub linguist `languages.yml` | programming-language aliases | MIT | technologies |
| 9 | O*NET-SOC↔ISCO, CIP↔SOC crosswalks | links between authorities | public domain / CC BY | occupations, majors |
| 10 | Public Suffix List + `tldextract` | domain normalization | MPL-2.0 | organizations |
| 11 | anyascii / ICU transliteration; lingua-py language ID | script handling, language hints | ISC / Unicode / Apache-2.0 | all (non-Latin) |
| 12 | NACE/NAICS/CIP explanatory notes and index files (NAICS index ~20k entries) | descriptions for embeddings, more aliases | public / Eurostat reuse | industries, majors |

Avoid or check first: unidecode (GPL), Stack Overflow tag synonyms (CC BY-SA share-alike), Lightcast Open Skills (licence terms).

## 6. Earlier recommendation (kept for reference)

**Build option A so that the judge step is replaceable, and add option D's loop once labels exist.**

- Options B and C become **configurations** of A, not separate systems:
  - the judge can be an LLM (llama.cpp / vLLM / SGLang) or a System-One model (Vela / d3 / JEV)
  - "require agreement of N judges" is a setting
- The ground-truth benchmark picks the judge **per entity type** and decides whether agreement is needed (e.g. organizations).
- Option 0 is A without GPU stages. It is the automatic fallback when the GPU is unreachable (decided: retry, then queue and continue).

Per-type rules on top of this, from the research:

| Entity type | Rule |
|---|---|
| Organization | auto-approval needs country or domain or identifier agreement; name-only → review ([OpenSanctions](https://www.opensanctions.org/docs/api/scoring)) |
| Location | ambiguous names (`Paris`) → review unless context resolves them; population-based guessing off by default ([CLAVIN/Mordecai results](https://arxiv.org/abs/2303.13675)) |
| Occupation / job title | auto-approval at first only for exact authority names; set the guideline precision before trusting labels |
| Industry / country / language codes | exact and code matches; the highest automation is expected here |
