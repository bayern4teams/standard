# Reference Data: Selection, Download and Setup (v1)

Status: v0.1, 2026-10-19.

- URLs, sizes and versions were checked with `curl -sIL` or by fetching the page on 2026-10-19.
- Anything not checked is marked **UNVERIFIED** and must be confirmed before use.
- Later, the app's `refdata` commands automate everything here. This guide is the manual procedure, needed now for ground-truth work and for setting up the services.

---

## 1. Which sources we use, and why

Every v1 entity type needs at least one authority. Extras are included only where they clearly add aliases, links between authorities, or normalization.

| Entity type | Source | Role | Why chosen |
|---|---|---|---|
| Skills, occupations | **ESCO v1.2.1** | seed | multilingual (28 languages); each occupation is linked to an ISCO-08 code |
| Occupations | **ISCO-08** (ILO) | backbone | global standard; ESCO links into it |
| Job titles, technologies | **O\*NET 31.0** | aliases | `job_titles.csv` (alternate titles), `sample_of_reported_titles.csv`, `software_skills.csv` |
| Links | **ESCO → O\*NET-SOC crosswalk** (O\*NET site) | link | official bridge between ESCO and O*NET |
| Majors | **CIP 2020** + CIP→SOC 2018 crosswalk | seed + link | detailed; public domain |
| Majors (global level), degree levels | **ISCED-F 2013** + **ISCED 2011** (Eurostat SDMX codelists) | broad level | machine-readable; EN/DE/FR labels |
| Industries | **ISIC Rev.5** (+ notes, Rev.4↔Rev.5), **NACE Rev.2/2.1**, **NAICS 2022** (+ index file) + official concordances | seed + links | your data holds NACE/ISIC labels; NAICS index has thousands of business descriptions |
| Organizations (legal) | **GLEIF** LEI + parent relationships + **ISO 20275 ELF** legal forms | seed + normalization | legal identity, parent companies, legal-suffix list |
| Organizations (institutions) | **ROR v2.14** | seed | 144,717 orgs with aliases, acronyms, websites; CC0 |
| Technologies | **NIST CPE** + O\*NET software skills + **GitHub linguist** | seed + aliases | no single authority exists; this combination covers products and languages |
| Locations, countries | **GeoNames** (places, alternate names, hierarchy, admin codes, country info) | seed | global, multilingual, with a hierarchy |
| Languages | **ISO 639-3** (SIL tables) | seed | official code list |
| Domains | **Public Suffix List** | normalization | needed to match company websites correctly |
| All types | **Wikidata extract** (SPARQL, not the full dump) | aliases + links | multilingual aliases; links ESCO/ISCO/NACE/NAICS/ISIC/CIP/LEI/ROR/GeoNames IDs and websites; CC0 |

**Not used in v1, and why:**

| Source | Reason |
|---|---|
| Full Wikidata dump (156 GB) | deferred to a later version |
| OpenAlex | duplicates ROR for institutions |
| Natural Earth | map boundaries, not needed |
| OpenCorporates | licence and API limits |
| Stack Overflow tags | CC BY-SA share-alike |
| Lightcast Open Skills | licence terms |
| Wappalyzer | proprietary |

---

## 2. Services: Docker Compose, two separate files

Docker is used because:
- the versions are identical for you and the DBA
- one command starts each service
- nothing is installed into the existing PostgreSQL server
- on Linux, Docker costs almost no performance

```
standard/
  docker/
    refdb/     compose.yml  .env.example     ← reference PostgreSQL + pgvector (the app's own DB)
    argilla/   compose.yml  .env.example     ← Argilla + OpenSearch (ground-truth labeling)
  .env.example                                ← app settings (DB connections, GPU endpoints, data path)
```

### 2.1 Reference database (`docker/refdb/compose.yml`)

```yaml
services:
  refdb:
    image: pgvector/pgvector:pg17        # official pgvector image; confirm the tag on Docker Hub before use
    env_file: .env
    ports: ["127.0.0.1:${REFDB_PORT:-5433}:5432"]   # local only; 5433 avoids clashing with the existing server.
                                                     # Other projects reading stdref need network access + a read-only role (design.md D20b)
    volumes: ["${REFDB_DATA_DIR}:/var/lib/postgresql/data"]
    shm_size: 1g
    restart: unless-stopped
```

`docker/refdb/.env.example`:

```
POSTGRES_USER=std_admin
POSTGRES_PASSWORD=change-me
POSTGRES_DB=std
REFDB_PORT=5433
REFDB_DATA_DIR=/path/with/enough/disk/refdb
```

Bring it up:

```bash
cd docker/refdb
cp .env.example .env && chmod 600 .env
sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=')|" .env
docker compose up -d
# two databases on one server (design.md D20): stdref (reused by other projects) and stdwork
docker compose exec refdb psql -U std_admin -d std -c "CREATE DATABASE stdref;" -c "CREATE DATABASE stdwork;"
docker compose exec refdb psql -U std_admin -d stdref  -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS unaccent;"
docker compose exec refdb psql -U std_admin -d stdwork -c "CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS btree_gist;"
```

Notes:
- PostgreSQL 17 is proposed for the new instance. The existing source server is 16. They are separate, so the versions don't need to match. **Confirm with the DBA.**
- **Never commit `.env`.** Only `.env.example` goes into Git.

### 2.2 Argilla (`docker/argilla/compose.yml`)

Use the **official** compose file from the Argilla docs, not a hand-written one: https://docs.argilla.io/latest/getting_started/how-to-deploy-argilla-with-docker. It runs the Argilla server plus Elasticsearch/OpenSearch.

```bash
cd docker/argilla
# download the docker-compose.yaml linked on the page above into this folder as compose.yml
cp .env.example .env && chmod 600 .env     # set admin username/password and API key here
docker compose up -d                        # UI on http://localhost:6900
docker compose logs -f                      # most start-up problems are in the search engine logs
```

### 2.3 Not in Docker
- **The app** is a Python package (Python environment).
- **The LLM servers** run on the shared GPU: llama.cpp / vLLM / SGLang. The app reaches them through URLs in `.env`.
- **The data files** go in a plain folder (§3).

---

## 3. Data folder layout

```
${STD_DATA_DIR}/releases/<source>/<version>/<files>
${STD_DATA_DIR}/releases/<source>/<version>/SHA256SUMS
${STD_DATA_DIR}/releases/<source>/<version>/MANIFEST.json   ← url, download time, size, licence, version
```

Create the checksum file after each download:

```bash
cd "$STD_DATA_DIR/releases/<source>/<version>" && sha256sum * > SHA256SUMS
```

- Keep the **current and previous** version of each source, for diffs and rollback.
- Delete older versions only after the new one is active.

---

## 4. Download procedures

Set the paths first:

```bash
export STD_DATA_DIR=/path/with/enough/disk/std-data
dl() { mkdir -p "$STD_DATA_DIR/releases/$1/$2" && curl -fL --retry 5 -o "$STD_DATA_DIR/releases/$1/$2/$(basename "$3")" "$3"; }
```

The first argument of `dl` is the source code of the app's registry, which is the authority code (`isco08`, `isic5`, `iscedf2013`, `gleif_elf`, `iso639_3` …), so `std refdata` finds these folders. A folder downloaded earlier under an older name (`isco`, `isic`, `iscedf`, `gleif-elf`, `iso639-3`) must be renamed, or re-registered with `std refdata register-manual` (decision-log #186).

### 4.1 ESCO v1.2.1: manual (cannot be scripted)

The download page (https://esco.ec.europa.eu/en/use-esco/download) works through a 4-step form:
1. Choose the version, the content (classification) and the languages (**all**), and file type **CSV**.
2. Accept the privacy statement and enter an email address.
3. An email arrives with a download link.
4. Download the file and unzip it with **7-Zip or `unzip`**. ESCO warns that Windows' built-in extractor can produce empty files.

Other facts from the download page:
- The same form offers **delta files**, listing changes since earlier versions.
- Files are named `skills_<lang>.csv`, `occupations_<lang>.csv`, `ISCOGroups_<lang>.csv`, plus the relation files.
- The REST API (`https://ec.europa.eu/esco/api/`, no key) is for spot lookups, not bulk download.

Place the files under `releases/esco/1.2.1/`.

Licence: "free of charge"; the exact licence text is **UNVERIFIED**. Read the copyright notice on the download page and record it in `MANIFEST.json`.

### 4.2 O\*NET 31.0 (CC BY 4.0)

```bash
dl onet 31.0 https://www.onetcenter.org/dl_files/database/db_31_0_csv.zip          # 16.2 MB
dl onet 31.0 https://www.onetcenter.org/crosswalks/esco/ESCO_to_ONET-SOC.xlsx
dl onet 31.0 https://www.onetcenter.org/taxonomy/2019/soc/2019_to_SOC_Crosswalk.xlsx
```

- In 31.0, alternate titles are in **`job_titles.csv`** and technology skills in **`software_skills.csv`**. These are new names: the old `alternate_titles.csv` and `technology_skills.csv` return 404.
- Attribution, from https://www.onetcenter.org/database.html: credit "O\*NET 31.0 Database" by USDOL/ETA, link the CC BY 4.0 licence, and state any modification.

### 4.3 ISCO-08 (ILO)

```bash
dl isco08 08-2021 "https://webapps.ilo.org/ilostat-files/ISCO/newdocs-08-2021/ISCO-08/ISCO-08%20EN.csv"   # ~1,300 rows with descriptions
```

- Licence: **UNVERIFIED**.
- SOC 2018 ↔ ISCO-08 crosswalk (BLS): **UNVERIFIED**, because bls.gov blocked automated access. Download it manually from https://www.bls.gov/soc/.

### 4.4 Industries

```bash
B=https://unstats.un.org/unsd/classifications/Econ
dl isic5 5 "$B/Download/In%20Text/ISIC_Rev_5_english_structure.csv"
dl isic5 5 "$B/Download/ISIC5_Exp_Notes_19_Aug_2026.xlsx"                       # includes / excludes notes
dl isic5 5 "$B/tables/ISIC/ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx"
dl isic4 4 "$B/Download/In%20Text/ISIC_Rev_4_english_structure.Txt"
dl isic4 4 "$B/tables/ISIC/ISIC4_NACE2.zip"
dl isic4 4 "$B/tables/ISIC/NACE2_ISIC4.zip"
C=https://www.census.gov/naics
dl naics2022 2022 "$C/2022NAICS/2-6%20digit_2022_Codes.xlsx"
dl naics2022 2022 "$C/2022NAICS/2022_NAICS_Index_File.xlsx"
dl naics2022 2022 "$C/2022NAICS/2022_NAICS_Descriptions.xlsx"
dl naics2022 2022 "$C/concordances/2022_to_2017_NAICS.xlsx"
dl naics2022 2022 "$C/concordances/2017_NAICS_to_ISIC_4.xlsx"      # no direct NAICS 2022→ISIC table: chain 2022→2017→ISIC 4
```

- **NACE Rev.2 / 2.1:** official RDF releases (owner format decision 2026-12-03, decision-log #287; the plan's "CSV/XLSX code+title or stop and ask" clause was triggered — ShowVoc publishes no CSV/XLSX and no Rev.2 project). **Rev.2.1:** ShowVoc official distribution `https://showvoc.op.europa.eu/semanticturkey/downloads/ESTAT_Statistical_Classification_of_Economic_Activities_in_the_European_Community_Rev._2.1._%28NACE_2.1%29/distributions/dist_29_9_2026.zip` (RDF/XML inside, dated 2026-09-29; anonymous download verified 2026-12-03). **Rev.2:** EU Vocabularies (Publications Office, dataset version 20261118-0) `http://publications.europa.eu/resource/distribution/nace2/20261118-0/rdf/skos_core/ESTAT-NACE2.rdf` via `https://op.europa.eu/o/opportal-service/euvoc-download-handler` (dataset page https://op.europa.eu/en/web/eu-vocabularies/dataset/-/resource?uri=http://publications.europa.eu/resource/dataset/nace2; anonymous download verified 2026-12-03). ShowVoc has **no** NACE Rev.2 project (full anonymous project list pulled 2026-12-03); Eurostat RAMON is retired (404). Eurostat's correspondence page lists only NACE 2→2.1.
- Licences: UNSD terms **UNVERIFIED**; Census files are US government works.

### 4.5 Majors

```bash
dl cip2020 2020 https://nces.ed.gov/ipeds/cipcode/Files/CIPCode2020.csv            # codes written as ="01" — strip it when loading
dl cip2020 2020 https://nces.ed.gov/ipeds/cipcode/Files/CIP2020_SOC2018_Crosswalk.xlsx
```

ISCED-F 2013 and ISCED 2011 come from Eurostat's SDMX codelists (checked 2026-10-19: HTTP 200; ISCEDF13 v2.3 has 230 codes with en/de/fr labels; ISCED11 has 111 codes):

```bash
E=https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/codelist/ESTAT
dl iscedf2013 2013-v2.3 "$E/ISCEDF13" && mv "$STD_DATA_DIR/releases/iscedf2013/2013-v2.3/ISCEDF13" "$STD_DATA_DIR/releases/iscedf2013/2013-v2.3/ISCEDF13.xml"
dl isced2011 2011 "$E/ISCED11" && mv "$STD_DATA_DIR/releases/isced2011/2011/ISCED11" "$STD_DATA_DIR/releases/isced2011/2011/ISCED11.xml"
```

The codelists include Eurostat aggregate codes that are **not** ISCED-F fields: `TOTAL`, combined codes such as `F0113_0114`, and "not further defined" groupings. The loader must flag them, not load them as entities. The licence follows Eurostat's reuse policy (free reuse with attribution); this is **UNVERIFIED** for codelists.

### 4.6 GLEIF (organizations)

```bash
curl -s https://goldencopy.gleif.org/api/v2/golden-copies/publishes/latest > /tmp/gleif-latest.json
# the JSON lists current file URLs. Download:
#   lei2.full_file.csv.url   (LEI records, ~505 MB zip, ~3.47M records)
#   rr.full_file.csv.url     (parent relationships, ~24 MB, ~491k)
#   repex.full_file.csv.url  (reporting exceptions, ~62 MB) — optional
python3 -c "import json;d=json.load(open('/tmp/gleif-latest.json'))['data'];print(d['publish_date']);[print(d[k]['full_file']['csv']['url']) for k in ('lei2','rr')]"
dl gleif_elf 1.6 https://www.gleif.org/lei-data/code-lists/iso-20275-entity-legal-forms-code-list/2026-02-19-elf-code-list-v1.6.csv
```

- Use `publish_date` as the version. The response's ETag never changes, so it can't be used to detect new versions.
- Licence: CC0 expected, but **UNVERIFIED** on the page that was checked.

### 4.7 ROR v2.14 (CC0)

```bash
dl ror 2.14 https://github.com/ror-community/ror-data/raw/main/v2.14-2026-10-06-ror-data.zip   # 38.5 MB, 144,717 orgs
```

### 4.8 GeoNames (CC BY 4.0: credit GeoNames)

```bash
G=https://download.geonames.org/export/dump; V=$(date +%F)
for f in allCountries.zip alternateNamesV2.zip hierarchy.zip admin1CodesASCII.txt admin2Codes.txt countryInfo.txt readme.txt; do dl geonames $V $G/$f; done
# allCountries 422 MB, alternateNamesV2 205 MB (zipped)
```

`countryInfo.txt` also provides ISO 3166 country codes. No separate ISO purchase is needed.

### 4.9 Technologies

```bash
dl cpe $(date +%F) https://nvd.nist.gov/feeds/json/cpe/2.0/nvdcpe-2.0.tar.gz      # ~21 MB
dl linguist $(date +%F) https://raw.githubusercontent.com/github-linguist/linguist/main/lib/linguist/languages.yml   # MIT
```

The CPE API (`https://services.nvd.nist.gov/rest/json/cpes/2.0`) is for incremental updates. Its rate limits and key procedure are **UNVERIFIED**.

### 4.10 Languages and domains

```bash
dl iso639_3 2026-07-22 https://iso639-3.sil.org/sites/iso639-3/files/downloads/iso-639-3.tab   # path UNVERIFIED — take the link from https://iso639-3.sil.org/code_tables/download_tables
dl psl $(date +%F) https://publicsuffix.org/list/public_suffix_list.dat           # MPL-2.0; fetch only from this URL
```

### 4.11 Wikidata extract (CC0)

- Run SPARQL queries against QLever (`https://qlever.dev/api/wikidata`, updated live). Its usage terms and limits are **UNVERIFIED**. When handoff 02 verifies them, it adds the line `QLever terms: verified <date>, <URL>` here; the loader's gate reads that line (#214).
- The public Wikidata Query Service is the fallback. It has a timeout, so split queries by property.
- One query per property: P4652 ESCO occupation, P4644 ESCO skill, P8283 ISCO-08, P4496 NACE Rev.2, P3224 NAICS, P1796 ISIC Rev.4, P2357 CIP, P1278 LEI, P6782 ROR, P1566 GeoNames, P856 website, P249 ticker.
- These property IDs were checked on Wikidata.

Example for ESCO occupations (labels and aliases in all languages; `?id` and `?src` as decided in #216 and #218):

```sparql
PREFIX wdt:  <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?item ?id ?name (LANG(?name) AS ?lang) ?src WHERE {
  ?item wdt:P4652 ?id .
  { ?item rdfs:label ?name . BIND("label" AS ?src) }
  UNION
  { ?item skos:altLabel ?name . BIND("alias" AS ?src) }
}
```

```bash
mkdir -p "$STD_DATA_DIR/releases/wikidata/$(date +%F)"
curl -s https://qlever.dev/api/wikidata -H 'Accept: text/tab-separated-values' \
     --data-urlencode query@esco_occupation.rq > "$STD_DATA_DIR/releases/wikidata/$(date +%F)/P4652.tsv"
```

Store the `.rq` query files in Git, so every extract can be reproduced.

---

## 5. Looking at the data before the app exists (ground-truth work)

DuckDB is a single library with no server. It reads CSV, TSV, xlsx (via its extension) and zipped files directly:

```bash
pip install duckdb
duckdb -c "SELECT \"O*NET-SOC Code\", Title, \"Job Title\", \"Short Title\" FROM read_csv('$STD_DATA_DIR/releases/onet/31.0/db_31_0_csv/job_titles.csv') WHERE \"Job Title\" ILIKE '%engineer%' LIMIT 20"
```

The ground-truth guide builds its lookup helpers on top of this.

---

## 6. Update schedule and the evidence behind it

**Rule:** each "check" interval matches the source's **own publication cadence**.
- A check only compares the version or file date (HTTP `Last-Modified`/`ETag`, an API field or a release tag), so it costs almost nothing.
- A download happens only when something changed.
- Every interval is a config value.

| Source | Published cadence (evidence) | Check | How the app detects a new version |
|---|---|---|---|
| GLEIF | 3 Golden Copies/day + 8h/24h/7d/31d deltas ([GLEIF](https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy)) | daily (apply the 24h delta) | API `publish_date` |
| GeoNames | rebuilt daily + daily modification/delete files ([readme](https://download.geonames.org/export/dump/readme.txt)) | daily (apply deltas) | dated files in the listing |
| NIST CPE | continuous (feed changed 2026-10-17) | daily | `Last-Modified` |
| ROR | "typically at least once a month" ([ROR docs](https://ror.readme.io/docs/data-dump)); every 2–3 weeks in 2026 | weekly | GitHub latest-release tag |
| O\*NET | quarterly, main update in Q3 ([O\*NET](https://www.onetcenter.org/database.html)) | monthly | `Last-Modified` / new file name |
| ESCO | irregular: v1.1 Jan 2022, v1.2.0 May 2024, v1.2.1 Dec 2025 ([ESCO](https://esco.ec.europa.eu/en/use-esco/download)) | monthly; **download is manual** (email form) | version on the download page; the app alerts a person |
| Wikidata extract | live data | monthly re-extract | re-run the queries, diff the results |
| ISIC / NACE / NAICS / CIP / ISCO / ELF / ISO 639-3 | revised every few years (NAICS every 5; NAICS 2027 due Jan 2027; CIP 2030) | quarterly | `Last-Modified` / file name |
| linguist, Public Suffix List | rolling | monthly | `ETag` |

---

## 7. Disk space (download sizes measured 2026-10-19, compressed)

| Source | Size |
|---|---|
| GeoNames (all files) | ~0.63 GB |
| GLEIF (LEI + relationships + exceptions) | ~0.59 GB |
| NIST CPE | ~0.02–0.08 GB (two sizes reported; to be checked) |
| ROR | 0.04 GB |
| O\*NET | 0.02 GB |
| Classifications (ISIC, NAICS, CIP, ISCO, ELF…) | < 0.01 GB |
| ESCO, Wikidata extract | **not measured** |

Total: about **1.3 GB compressed per version, plus ESCO and the Wikidata extract**. Keep 2 versions.

Unpacked files and the database with indexes and vectors will be several times larger. They will be measured in Phase 0 (the vector-size decision is in `search-architecture.md`).

---

## 8. Attribution required in outputs and documentation

| Source | Attribution |
|---|---|
| O\*NET | CC BY 4.0 text (see §4.2) |
| GeoNames | CC BY 4.0, credit GeoNames |
| ESCO | per its copyright notice |
| Public Suffix List | MPL-2.0 notice |
| linguist | MIT notice |
| GLEIF, ROR, Wikidata | CC0 (credit appreciated, not required) |

---

## 9. Open items (must be resolved before implementation)

1. ~~ISCED-F 2013~~ **resolved**: Eurostat SDMX codelist (§4.5). Wikidata was checked and is not usable: property P12446 "ISCED field" has only 2 uses.
2. **SOC 2018 ↔ ISCO-08 crosswalk:** the file location is unverified (bls.gov blocks automated access).
3. **NACE Rev.2 / 2.1 file URLs:** resolved 2026-12-03 — official RDF from ShowVoc (2.1) and EU Vocabularies (Rev.2), URLs and sha256 in §4.4 and decision-log #287.
4. **Licence texts to confirm:** ESCO, ISCO, ISIC, ELF, SIL ISO 639-3, QLever usage terms.
5. **PostgreSQL version** for the new reference DB (17 proposed): confirm with the DBA.
