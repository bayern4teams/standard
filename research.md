# Research notes (2026-10-19)

Web research by four sub-agents, condensed. Facts carry a source link. Lines marked **(opinion)** are recommendations, not facts. Items marked *unverified* must be checked before they are relied on.

---

## 1. How products apply standardization results to source data

| Pattern | What changes in the source | Who uses it | Source |
|---|---|---|---|
| Registry | Nothing. The hub keeps a cross-reference from source keys to global IDs. | MDM vendors | [Reltio](https://www.reltio.com/blogs/4-main-master-data-management-implementation-styles) |
| Consolidation | Nothing. A golden record is built for analytics. Chosen where overwriting the source is risky. | Reltio, Pimcore, Stibo | [Pimcore](https://pimcore.com/en/mdm-implementation-styles), [Stibo](https://blog.stibosystems.com/4-common-master-data-management-implementation-styles) |
| Coexistence | The golden record is written back into the sources. | MDM vendors | [Reltio](https://www.reltio.com/blogs/4-main-master-data-management-implementation-styles) |
| Centralized | The hub authors the data and sources receive it. | MDM vendors | same |
| Cross-reference (xref / crosswalk) table | Nothing. The hub stores (source system, source PK) → golden ID. | Informatica, Reltio, Semarchy | [Informatica XREF](https://docs.informatica.com/master-data-management/multidomain-mdm/10-3/configuration-guide/building_the_data_model/building_the_schema/configuring_base_objects/cross-reference_tables/about_cross-reference_tables.html), [Semarchy](https://semarchy.com/doc/semarchy-xdm/xdm/5.3/Integrate/table-structures.html) |
| "Harmonize": update existing source rows from the golden record | Overwrites values in operational sources and never inserts new records there | Profisee | [Profisee](https://profisee.com/blog/when-to-publish-golden-records) |
| Standardized column next to the original | Adds a column; the original is kept | Informatica Data Quality Standardizer | [Informatica](https://docs.informatica.com/data-catalog/common-content-for-data-catalog/10-5/developer-transformation-guide/standardizer-transformation/standardizer-transformation-overview.html) |
| Reconcile: keep the original, add an ID column | Adds an ID column; the original cell is unchanged | OpenRefine | [OpenRefine](https://openrefine.org/docs/manual/reconciling) |
| Merge: losing IDs repointed to the survivor; unmerge supported | Foreign keys are rewritten | Informatica, Wikidata (redirects) | [Informatica merge](https://docs.informatica.com/master-data-management/multidomain-mdm/10-3/services-integration-framework-guide/sif-api-reference/reference-sif-api-listing/merge.html) |

**None of the open-source matchers write back to sources.** That covers Splink (MIT), dedupe (MIT) and Zingg (AGPL). The write-back, the cross-reference, the audit trail and the redirects are always built by the platform itself. Senzing is commercial, so it is excluded.

**(opinion)** Our decisions match industry practice: per-column actions, an ID column added next to the original, in-place correction only with the old value logged so it can be undone, and redirects for merged IDs.

---

## 2. Processing with limited disk and RAM

### PostgreSQL

| Technique | Extra disk | Notes | Source |
|---|---|---|---|
| `ADD COLUMN` (nullable, or a constant default) | ~0, metadata only | Brief exclusive lock | [ALTER TABLE](https://www.postgresql.org/docs/16/sql-altertable.html) |
| One big `UPDATE` | ~+1× the table (dead row versions) | Plain VACUUM does not give the space back to the OS. **Avoid.** | [Vacuuming](https://www.postgresql.org/docs/16/routine-vacuuming.html) |
| **Chunked `UPDATE … FROM mapping`** (key ranges, commit each, vacuum between chunks) | about one chunk of dead rows; that space is reused | Recommended for write-back | same |
| `CREATE TABLE AS` + swap, `VACUUM FULL`, `pg_repack` | +1× to 2× the table | Breaks the no-clone rule | [pg_repack](https://reorg.github.io/pg_repack/) |
| HOT updates + `fillfactor` | Reserves 10–30% free space per page | Only works when the updated column is not indexed | [HOT](https://www.postgresql.org/docs/16/storage-hot.html) |
| Server-side cursor / `COPY TO STDOUT` | 0 | Streaming reads. Keep transactions short so VACUUM is not blocked. | [psycopg3](https://www.psycopg.org/psycopg3/docs/advanced/cursors.html) |
| `SELECT col, count(*) GROUP BY col` | Temp space bounded by `work_mem` | Fetch distinct values only; this is the biggest saving | — |
| TOAST lz4 | Smaller text storage | Applies to newly written values | [config](https://www.postgresql.org/docs/16/runtime-config-client.html) |

### ClickHouse

| Technique | Extra disk | Notes | Source |
|---|---|---|---|
| `ADD COLUMN` | ~0, metadata only | | [ALTER COLUMN](https://clickhouse.com/docs/sql-reference/statements/alter/column) |
| `ALTER TABLE … UPDATE` (mutation) | Rewrites the affected column per data part. Not a full clone. | Documented as a "heavy operation". Run it per partition. | [ALTER UPDATE](https://clickhouse.com/docs/sql-reference/statements/alter/update) |
| Lightweight `UPDATE` (patch parts) | Small | Added in 25.7, Beta. Meant for updates touching up to ~10% of a table. | [UPDATE](https://clickhouse.com/docs/sql-reference/statements/update), [25.7](https://clickhouse.com/blog/clickhouse-release-25-07) |
| **Dictionary + `dictGet`, exposed as an `ALIAS` column** | **0. No data is rewritten.** | Readers see a normal column, computed at read time from the mapping | [Dictionaries](https://clickhouse.com/docs/sql-reference/dictionaries) |
| ReplacingMergeTree re-insert | Keeps old and new rows until merge | Poor fit for enrichment | [docs](https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree) |

### General
- **Match distinct values, not rows.** Cost grows with the number of distinct values, not the number of rows.
- DuckDB spills to disk (`memory_limit`, `temp_directory`) when a distinct set is larger than RAM. [DuckDB](https://duckdb.org/docs/current/guides/performance/how_to_tune_workloads.html)

---

## 3. How each reference source publishes updates

| Source | Cadence | Update mechanism | Deprecation signal | Source |
|---|---|---|---|---|
| ESCO | irregular; current v1.2.1 (Dec 2025) | full versioned dataset + **delta CSV** | delta file ("replaced by" is *unverified*) | [ESCO](https://esco.ec.europa.eu/en/node/173) |
| O*NET | quarterly | full release zip + taxonomy crosswalks | crosswalks between O*NET-SOC versions | [O*NET](https://www.onetcenter.org/crosswalks.html) |
| ISCO-08 | about every 20 years; revision in progress | static + correspondence tables | correspondence tables | *download and licence unverified* |
| ISIC Rev.5 / NACE Rev.2.1 / NAICS 2022 (2027 due Jan 2027) | multi-year | full files + official concordances | concordance tables | [NACE transition](https://ec.europa.eu/eurostat/fr/web/nace/transition), [NAICS](https://www.census.gov/naics/reference_files_tools/NAICS_Update_Process_Fact_Sheet.pdf) |
| CIP 2020 (next 2030) / ISCED-F 2013 | ~10 years | full + crosswalk (added / moved / deleted) | crosswalk | *licence unverified* |
| GLEIF | 3× per day | full Golden Copy + **delta files** (8h / 24h / 7d / 31d) | `RegistrationStatus`: LAPSED, MERGED, RETIRED, ANNULLED, DUPLICATE… IDs are never removed | [GLEIF](https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy) |
| ROR | periodic (cadence *unverified*) | full dumps on Zenodo, no deltas | `status` active/inactive/withdrawn + successor relations | [ror-records](https://github.com/ror-community/ror-records) |
| OpenAlex | quarterly public snapshot | full snapshot + manifest | merged / deleted ID lists | [OpenAlex](https://docs.openalex.org/download-all-data/snapshot-data-format) |
| GeoNames | daily | full + **daily modifications/deletes files** | deletes file | [GeoNames](https://download.geonames.org/export/dump/) |
| NIST CPE | continuous | API 2.0 (key optional; 5 vs 50 requests / 30 s) | `deprecated` + `deprecatedBy` | [NVD](https://nvd.nist.gov/general/news/api-20-announcements) |
| Wikidata (later version) | weekly full dumps | full + change feeds | redirects for merged items | [dumps](https://dumps.wikimedia.org/wikidatawiki/entities/) |
| ISO 3166 / 639 | ad hoc | ISO's downloadable files are **paid**; open alternatives are Debian `iso-codes`, SIL ISO 639-3 tables | SIL lists retirements | [iso-codes](https://packages.debian.org/sid/source/iso-codes), [SIL](https://iso639-3.sil.org/code_tables/download_tables) |

Common practice:
- Never hard-delete; mark IDs deprecated or redirected instead.
- Diff full dumps when a source publishes no delta.
- Use official concordances for revision jumps.
- Stage, validate, diff, review the impact, then activate.

lakeFS, Dolt and Iceberg are overkill for a few GB. DVC is optional. ([zenml](https://www.zenml.io/blog/dvc-alternatives))

---

## 4. Reusable open-source components (licence / maintenance checked 2026-10-19)

| Need | Use | Licence | Reuse |
|---|---|---|---|
| Legal-suffix cleaning | [cleanco](https://github.com/psolin/cleanco) | MIT | full |
| Name / org-type / country normalization | [rigour](https://github.com/opensanctions/rigour), [fingerprints](https://github.com/opensanctions/fingerprints), [countrynames](https://github.com/opensanctions/countrynames) | MIT | full |
| Matching framework reference | [nomenklatura](https://github.com/opensanctions/nomenklatura), [yente](https://github.com/opensanctions/yente) | MIT | partial / idea |
| Fuzzy scoring | [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) + pg_trgm | MIT / PostgreSQL | full |
| Vector search | [pgvector](https://github.com/pgvector/pgvector) | PostgreSQL | full |
| Multilingual embeddings | [bge-m3](https://huggingface.co/BAAI/bge-m3), [multilingual-e5-large](https://huggingface.co/intfloat/multilingual-e5-large) | MIT | full |
| Job-title embeddings | [TechWolf/JobBERT-v3](https://huggingface.co/TechWolf/JobBERT-v3) | MIT | candidate generation |
| Address parsing (Q-D recovery) | [libpostal](https://github.com/openvenues/libpostal) | MIT | full (~2 GB model) |
| Country / language codes | [pycountry](https://github.com/pycountry/pycountry) | LGPL-2.1 | full (as a library) |
| Column profiling | [ydata-profiling](https://github.com/ydataai/ydata-profiling), [DataProfiler](https://github.com/capitalone/DataProfiler) | MIT / Apache-2.0 | partial |
| Record-level ER (later) | [Splink](https://github.com/moj-analytical-services/splink) | MIT | partial |
| Match-service contract | W3C / OpenRefine Reconciliation API | — | idea |
| Review tooling (optional) | [Argilla](https://github.com/argilla-io/argilla) | Apache-2.0 | optional |

**Avoid:**
- Zingg (AGPL)
- BLINK (archived)
- Mordecai v2 (dead)
- Sherlock, Sato, DataPrep, SkillNER, occupationcoder (stale)
- Senzing, Pimcore ≥2025.1 (not OSI open source)
- MinIO community edition (archived Feb 2026)

**No off-the-shelf column-type detector covers our entity types.** **(opinion)** Build ours from three signals: column-name heuristics, sample values matched against our reference indexes, and an embedding/LLM vote. A human confirms.
