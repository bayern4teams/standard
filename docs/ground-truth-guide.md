# Ground Truth & Benchmark: Operating Guide

**Audience:** an AI agent (the *assistant agent*) working with a human (the *labeler*). Follow it step by step.

**Version:** 0.1 (2026-10-19).

**Output folder:** `/home/bayern/Projects/ground-truth/`. It is **not** a Git repository; only this guide is in Git.

**Related documents** (read first):
- `reference-data-setup.md`: downloads and services
- `matching-architecture.md`: tiers and match types
- `models.md`: models to benchmark

All decisions in this guide are confirmed by the project owner (2026-10-19).

---

## 1. Purpose and deliverables

### 1.1 What ground truth is

Ground truth is a set of real values from our databases. For each value, **a human** has recorded the correct authority entity and how well the value matches it.

It is used to:
1. measure the real error rate of each matching tier
2. choose the models for each tier and entity type (benchmark)
3. set and audit thresholds (`matching-architecture.md` §2)

### 1.2 Scope (v1)

- Entity types: skill, occupation / job title, field of study (major), organization, industry, technology, location (incl. country), language.
- **Initial size: 300 labeled values per entity type**, drawn from all participating databases. The set grows later with review decisions and the 5% audit.
- **Second labeler**, for hard types only (occupation / job title, skill): an independent second human labels a random **10%** (decided) of those items.

### 1.3 Deliverables

```
/home/bayern/Projects/ground-truth/
  README.md                         data card: what, how, who, when, known limits
  manifest.json                     guide version, reference-data versions + checksums, databases, seeds, counts
  bindings.yaml                     which db.table.column holds which entity type (human-confirmed)
  queries/<binding>.sql             exact sampling SQL per binding
  lookup/lookup.duckdb              local search index over authority names (step 3.5)
  samples/<entity_type>.parquet     sampled values + context, before labeling
  labels/<entity_type>.parquet      FINAL labels (also .csv, UTF-8)
  labels/<entity_type>.second.parquet   second-labeler labels (hard types)
  splits/<entity_type>.json         value_id lists: calibration / test
  qc/<entity_type>.md               quality-check report (step 7)
  benchmark/<run_id>/...            benchmark runs (step 8)
  logs/                             agent logs, Argilla exports
```

**Done** means:
- every entity type has ≥300 labels that pass QC
- splits are fixed
- the manifest is complete
- one baseline benchmark run exists

---

## 2. Roles and rules

| Who | Does | Never does |
|---|---|---|
| Assistant agent | prepares files, samples values, builds the lookup, searches authorities, **proposes** candidates and an answer with evidence, runs QC and benchmarks | decides a label; edits a human decision; labels the blind subset |
| Labeler (human) | decides every label, can search the lookup themselves, writes notes | accepts a suggestion without reading the evidence |
| Second labeler (human) | labels the overlap subset of hard types without seeing the first label or any agent suggestion | — |

**Bias controls** (decided: rotation + blind subset):
1. **Rotation.** For each item, the agent picks the suggesting model **at random** from the shortlist in `models.md` §8 (judge rows). It records `suggested_by_model`. No single model shapes the whole set.
2. **Blind subset.** A random **20%** of items is marked `blind=true`. On these, the labeler sees the candidates and evidence but **no agent pick**. Comparing blind and non-blind agreement measures how much suggestions influence labelers.
3. **Same seed.** One random seed is fixed in `manifest.json`, so every random choice can be reproduced.

---

## 3. Prerequisites (run once, in order)

### 3.1 Reference data

Download the sources listed in `reference-data-setup.md` §4 into `$STD_DATA_DIR/releases/...`, including the **manual ESCO download** (§4.1).

Record every source, version and SHA-256 in `manifest.json`. The ground truth points at authority IDs **of those versions**.

### 3.2 Services

- Start Argilla: `reference-data-setup.md` §2.2, a separate compose file.
- Create a user for each labeler. Never share accounts, because the label record keeps the labeler's name.
- The reference PostgreSQL (`reference-data-setup.md` §2.1) is **not** needed for ground truth.

### 3.3 Database access (read-only)

For each database, the owner provides a **read-only** user. Put the connection details in `/home/bayern/Projects/ground-truth/.env` (mode 600), one block per database:

```
GT_DB_<NAME>_KIND=postgres|clickhouse
GT_DB_<NAME>_HOST=...
GT_DB_<NAME>_PORT=...
GT_DB_<NAME>_DATABASE=...
GT_DB_<NAME>_USER=...
GT_DB_<NAME>_PASSWORD=...
```

The agent writes a `.env.example` with the same keys and empty values. **Credentials never appear in logs, files or chat.**

### 3.4 Python environment

```bash
python3 -m venv /home/bayern/Projects/ground-truth/.venv && . /home/bayern/Projects/ground-truth/.venv/bin/activate
pip install duckdb pyarrow pandas "psycopg[binary]" clickhouse-connect argilla rapidfuzz lingua-language-detector anyascii openpyxl
pip freeze > /home/bayern/Projects/ground-truth/requirements.lock
```

### 3.5 Lookup index (`lookup/lookup.duckdb`)

Build one table from the downloaded files:

```
authority_name(authority, authority_version, authority_id, entity_type,
               name, norm_name, name_kind, lang)
```

- `name_kind` is one of: `preferred`, `alternative`, `hidden`, `abbreviation`, `code`.
- `norm_name` = NFKC + casefold + NFKC + whitespace collapse, the same as the app's `norm_value` (decision-log #175). The second NFKC keeps it stable when applied twice.

Sources per entity type:

| Entity type | Files |
|---|---|
| occupation | ESCO `occupations_<lang>.csv` (preferred/alt/hidden labels), ISCO-08 CSV, O*NET `occupation_data.csv`, `job_titles.csv` (incl. Short Title as `abbreviation`), `sample_of_reported_titles.csv`, ESCO→O*NET crosswalk |
| skill | ESCO `skills_<lang>.csv`; O*NET `software_skills.csv` |
| field of study | CIP 2020 (strip `="…"`), ISCED-F 2013 (Eurostat; drop aggregate codes) |
| industry | ISIC Rev.5 (+ notes), ISIC Rev.4, NACE Rev.2/2.1, NAICS 2022 (+ index file as `alternative`) |
| organization | GLEIF LEI (legal + other names), ROR (names, aliases, acronyms) |
| technology | CPE (vendor + product titles), linguist (`aliases`), O*NET software skills |
| location | GeoNames (`allCountries` names + `alternateNamesV2`, joined with `countryInfo` and `admin1`) |
| language | ISO 639-3 tables |
| all types | Wikidata extracts (`reference-data-setup.md` §4.11) |

Search helpers the agent provides to the labeler (CLI or notebook):
- `find(text, entity_type)`: exact `norm_name` match first, then `jaro_winkler_similarity` / `levenshtein` (built into DuckDB), top 20
- `show(authority, id)`: all names, parent, definition
- `children(authority, id)`

---

## 4. Sampling

### 4.1 Bindings

The app's column detection doesn't exist yet, so **the human** confirms which columns to sample. The agent proposes them (column name plus 20 sample values) and the human confirms them in `bindings.yaml`:

```yaml
- binding: testdiffbot.diffbot.industryclassification.name
  db: TESTDIFFBOT
  entity_type: industry
  value_format: atomic            # atomic | json_array | delimited
  context:                        # other columns joined in as evidence (optional)
    country: "location.country via companyid"
```

### 4.2 Draw the sample (per entity type)

1. For each binding, run `SELECT value, count(*) FROM … GROUP BY value` (distinct values with occurrence counts). Save the SQL in `queries/`.
2. Split multi-value cells according to `value_format`. Keep the parent cell.
3. **Do not filter out junk.** Invalid values are part of reality and must be labeled `invalid`.
4. **Strata.** Sort distinct values by occurrence and cut them into:
   - head: values covering the top 50% of occurrences
   - torso: the next 40%
   - tail: the last 10%

   Draw evenly from the three strata. Also ensure every language detected (by lingua, used as a hint) has ≥10 items where available.
5. **Allocation across databases.** Proportional to distinct-value counts, but ≥20 items per database when it has that many.
6. Attach context: up to 5 other columns from the same row, chosen in the binding (e.g. country, company domain).
7. Save as `samples/<entity_type>.parquet` with a stable `value_id`: a hash of binding + value + context.

### 4.3 Splits

**2/3 calibration, 1/3 test**, stratified by stratum and database (decided).

- The **test** split is never used for tuning prompts, thresholds or model choice. It is only used for final reporting.
- Splits are fixed once, in `splits/`, and never re-drawn.

---

## 5. Label format (one row per labeled value or split part)

| Field | Type | Meaning |
|---|---|---|
| `value_id` | text | from the sample |
| `value`, `binding`, `entity_type`, `context` | text / json | copied from the sample |
| `part_index` | int | position in a multi-value cell (0 if atomic) |
| `status` | enum | `labeled` · `ambiguous` · `invalid` · `skip_unreadable` |
| `authority` | enum | `esco`, `isco08`, `onet`, `cip2020`, `iscedf2013`, `isic5`, `isic4`, `nace2`, `nace21`, `naics2022`, `gleif`, `ror`, `geonames`, `cpe`, `iso639_3`, … |
| `authority_version` | text | e.g. `1.2.1`, `31.0`, the GLEIF `publish_date` |
| `authority_id` | text | URI, code, LEI, GeoNames ID… |
| `match_type` | enum | see §6.1 |
| `candidates` | json | for `ambiguous`: ≥2 `{authority, id}` |
| `proposed_new_name` | text | when `match_type=none` and the value is a real concept missing from every authority |
| `labeler`, `labeled_at` | text, timestamp | from Argilla |
| `blind` | bool | agent pick hidden? |
| `suggested_by_model`, `suggested_answer` | text, json | the agent's suggestion (null on blind items) |
| `notes` | text | free text; required for `ambiguous`, `invalid`, `none` |

**One value may get labels in several authorities.** Example: an occupation gets an ESCO label and an O*NET label. Each is a separate row with the same `value_id`. **ESCO is required** for occupations and skills; others are optional.

---

## 6. Labeling rules

### 6.1 Match types, always from the **value's** point of view

| `match_type` | Meaning | Test question |
|---|---|---|
| `exact` | the value means the same as the entity. Spelling variants, abbreviations, plural/singular, translations and the authority's own alternative labels count as exact. | Would a domain expert accept the entity name as a replacement without losing meaning? |
| `value_narrower` | the value is **more specific** than the entity (adds seniority, specialization, version, sub-type) | Is every instance of the value also an instance of the entity, but not the other way round? |
| `value_broader` | the value is **more general** than the entity | The reverse. Use it only if no authority entity matches exactly at the more general level. |
| `related` | meaningfully connected but neither contains the other | e.g. a tool vs the skill of using it |
| `none` | no suitable entity in the authority | fill `proposed_new_name` if it is a real concept |

**Choosing the entity:**
1. Pick the **most specific entity that is `exact`**.
2. If none exists, pick the most specific entity that **contains** the value (`value_narrower`).
3. Use `value_broader` only when the value is more general than every candidate and the authority has no exact more-general concept.

### 6.2 Status rules
- **`ambiguous`**: two or more entities are plausible **and the context does not decide**. List all plausible candidates. Never pick one by population or popularity.
- **`invalid`**: the value is not a value of this type. Examples: a description in a name column, such as `"Country located primarily in North America"` (seen in `testdiffbot.diffbot.location.country`); junk; an empty string.
- **Multi-value:** label each part on its own row (`part_index`). If splitting is uncertain, mark `ambiguous` with the note `split?`.

### 6.3 Worked examples (verified against the sources on 2026-10-19)

| Value (type, context) | Label | Why |
|---|---|---|
| `Software Engineer` (occupation) | ESCO `http://data.europa.eu/esco/occupation/f2b15a0e-e65a-438a-affb-29b9d50b77d1` ("software developer", ISCO 2512), **exact**; O*NET `15-1252.00` (Software Developers), **exact** | "software engineer" is an ESCO alternative label; `job_titles.csv` lists "Software Engineer" under 15-1252.00 |
| `SWE` (occupation) | same ESCO URI, **exact**; note "abbreviation, no authority alias" | Not an alias in ESCO or O*NET. The human decides from domain knowledge; these cases teach the system new aliases. |
| `Senior Software Engineer` (occupation) | same ESCO URI, **value_narrower** | seniority adds specificity; ESCO has no "senior" variant |
| `Python` (skill column) | ESCO skill `http://data.europa.eu/esco/skill/ccd0a1d9-afda-43d9-b901-96344886e14d` "Python (computer programming)", **exact** | the column type (skill) decides the meaning |
| `Computer programming activities` (industry) | ISIC Rev.5 `621` (group) **exact**; NACE Rev.2 class `62.01` **exact** (verify the code in the NACE file) | Same label, different level per classification. Always state authority **and** version. |
| `Computer Science` (major) | CIP 2020 `11.0701`, **exact** | CIP title "Computer Science." |
| `Paris` (location, no context) | **ambiguous**: GeoNames `2988507` (Paris, FR, pop. 2,138,551), `4717560` (Paris, TX, US), `6942553` (Paris, CA), … | context missing. Do not use population to choose. |
| `Paris` (location, context country = FR) | GeoNames `2988507`, **exact** | context decides |
| `MICROSOFT CORPORATION` (organization, country US) | GLEIF LEI `INR2EJN1ERAN0W5ZP974`, **exact** | legal name + country match |
| `Microsoft India Corporation` | LEI `8945006U6W5TYUM16C74`, **exact**; **not** the parent's LEI | a subsidiary is a different legal entity |
| `Microsoft` (organization, context domain `microsoft.com`) | LEI `INR2EJN1ERAN0W5ZP974` **exact** when the domain or country identifies the group parent; otherwise `ambiguous` (decided) | brand / common name vs legal entity convention |
| `Country located primarily in North America` (country) | **invalid**, note "description, not a name" | upstream normalization issue |

### 6.4 Rules per type (short)
- **Occupation / job title:**
  - Label ESCO (required) and O*NET where possible.
  - Seniority, level and employment-type words make it `value_narrower`.
  - Abbreviations are `exact` if unambiguous **within the column's domain**.
- **Skill:** ESCO. A tool name in a skill column is the skill of using it (`exact` to the ESCO skill if one exists, else `related` to the closest skill).
- **Field of study:** CIP 2020 (most specific 6-digit code) plus ISCED-F 2013 (detailed field). Degree words such as "BSc in" are ignored for matching.
- **Industry:** label every classification you can find (ISIC Rev.5, NACE Rev.2, NAICS 2022), each with its own code level.
- **Organization:**
  - GLEIF if the legal entity has an LEI; otherwise ROR for institutions; otherwise `none` with `proposed_new_name`.
  - Name-only with no context and several candidates: `ambiguous`.
- **Technology:** CPE `vendor:product` (no version) for products, linguist for programming languages, ESCO skill as a second label if applicable. Versions (`Python 3.11`) are `value_narrower`.
- **Location:**
  - The most specific GeoNames feature the value names.
  - Countries: the GeoNames country feature + ISO alpha-2 code in `notes`.
  - Abbreviations (`NYC`) are `exact` if GeoNames alternate names or common knowledge agree.
- **Language:** ISO 639-3 code.

---

## 7. Quality checks (agent runs them; the human fixes failures)

1. **Validity:**
   - every `authority_id` exists in `lookup.duckdb` at the stated version
   - enums are valid
   - `ambiguous` has ≥2 candidates
   - `none`, `invalid` and `ambiguous` have notes
2. **Consistency:** the same normalized value + same context + different labels must be resolved or explained.
3. **Self re-check:** after ≥7 days, the same labeler re-labels a random **5%** of items without seeing their old answer. Report the agreement. This is the only label-noise measure for types without a second labeler.
4. **Second labeler (hard types):** report agreement on `authority_id` and on `match_type` separately, then discuss and adjudicate disagreements. Keep both original answers.
5. **Bias report:** agreement with the agent suggestion on non-blind items vs blind items, per suggesting model.
6. Write `qc/<entity_type>.md` with all numbers.

If human agreement for a type is below 99%, a 1% machine error target can't be verified for that type. Report it to the project owner; the error target for that type is adjustable.

---

## 8. Benchmark specification

### 8.1 What is compared (from `models.md` §8 and `matching-architecture.md` §4)

| Tier | Configurations to compare |
|---|---|
| Tier 0 | exact / alias rules (trusted + unique) |
| Tier 1 | embeddings: Qwen3-Embedding-0.6B / 4B, bge-m3 (+ JobBERT-v3 for titles); rerankers: Qwen3-Reranker-4B, bge-reranker-v2-m3, jina-reranker-v3.5 |
| Tier 2 | decision models: Vela-2.0-9B, d3 or JEV-35B; Laya-multilingual (fine-tuned variant later) |
| Tier 3 | reasoning LLMs: gpt-oss-120b, Gemma 4 31B (non-Qwen family), plus Qwen3.8-27B as a control |

### 8.2 Metrics (all per entity type, per language group, per database)

**Accuracy:**
- tier-0 precision and coverage
- recall@k for k ∈ {1, 5, 10, 20, 50} → the smallest k reaching 99%
- entity accuracy and match-type confusion matrix per judge
- calibration (ECE, reliability plot)
- error rate at each threshold with its Clopper-Pearson upper bound
- **error correlation between models** (how often two models are wrong on the same item)
- answer flips with shuffled candidate order

**Speed and resources:**
- values per second per tier
- model load time
- peak GPU memory, RAM and disk
- total wall-clock time for the full sample

**Model comparison:** one table per tier, plus the recommended configuration per entity type with its reasons.

### 8.3 Rules
- Use the **calibration split** for any tuning. The **test split** is used once for the final report.
- Run every model on **the same** items, with the **same** candidate lists.
- **Do not benchmark on the 20% blind items' agent suggestions**; use the human labels only.

### 8.4 Output per run

```
benchmark/<YYYYMMDD-HHMM>-<short-name>/
  run.json          models + versions/hashes, prompts (hash + text), reference-data versions,
                    hardware, serving engine + version, seed, git commit of the app
  predictions.parquet   one row per item × system: candidates, scores, answer, latency
  metrics.json
  report.md         tables + plain-language conclusions
```

---

## 9. Order of work (checklist)

1. ☐ Download reference data and write `manifest.json` (§3.1).
2. ☐ Start Argilla and create the users (§3.2).
3. ☐ Get read-only database users and fill `.env` (§3.3).
4. ☐ Set up the Python environment (§3.4).
5. ☐ Build `lookup.duckdb` and test `find/show` with the §6.3 examples (§3.5).
6. ☐ Propose bindings and get human confirmation (§4.1).
7. ☐ Sample and split (§4.2–4.3).
8. ☐ Create the Argilla datasets (one per entity type; fields from §5; blind flag hides the suggestion).
9. ☐ Agent fills suggestions with model rotation (§2); the labeler labels.
10. ☐ QC (§7); second labeler on hard types; self re-check after 7 days.
11. ☐ Export to `labels/` (Parquet + CSV) and write `README.md`.
12. ☐ Baseline benchmark run (tier 0 + tier 1), then the full comparison (§8).
