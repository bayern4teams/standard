Superseded by docs/design.md (2026-10-19); kept for history.

# 2. Reconciliation / Canonical Entity Mapping

This category is extremely important for your exact requirement:

**raw value → external authority → canonical ID**

| Website | Purpose |
|---|---|
| **OpenRefine Reconciliation** | Ranked candidate entities + human approval |
| **Wikidata reconciliation** | Map values to global Wikidata IDs |
| **OpenCorporates reconciliation** | Company-name → legal company |
| **GLEIF** | Legal entity → LEI |
| **ROR** | Institution → ROR ID |

OpenRefine explicitly defines reconciliation as matching your data against an external dataset and returning ranked candidate entities with identifiers. [OpenRefine](https://openrefine.org/docs/manual/reconciling/?utm_source=chatgpt.com)

---

# 3. Occupation / Job Title / Skill

### Best sources

**ESCO** — probably your strongest global source for **skills + occupations + multilingual terminology**. It provides downloadable CSV/RDF/JSON-LD/XML datasets and APIs. [Esco](https://esco.ec.europa.eu/en/use-esco/download?utm_source=chatgpt.com)

[ESCO](https://esco.ec.europa.eu/?utm_source=chatgpt.com)  
[ESCO Downloads](https://esco.ec.europa.eu/en/use-esco/download?utm_source=chatgpt.com)  
[ESCO API](https://esco.ec.europa.eu/en/use-esco/use-esco-services-api/esco-web-service-api?utm_source=chatgpt.com)

**ISCO — ILO**

Global occupation classification.

[ILO ISCO](https://isco.ilo.org/?utm_source=chatgpt.com)

**O*NET**

Very detailed occupation/skill data; current production release is 31.0 and is downloadable in CSV/JSON/SQL/RDF formats. [O\*NET Resource Center](https://www.onetcenter.org/db_releases.html?utm_source=chatgpt.com)

[O*NET](https://www.onetcenter.org/?utm_source=chatgpt.com)  
[O*NET Database](https://www.onetcenter.org/database.html?utm_source=chatgpt.com)

### My hierarchy

```text
ESCO
  ↓
ISCO
  ↓
O*NET
  ↓
Your Canonical Job/Skill Entity
```

---

# 4. Education / Major / Degree

| Website | Best use |
|---|---|
| **UNESCO ISCED** | Global education levels/programs |
| **UNESCO ISCED-F** | Fields / subjects of education |
| **NCES CIP** | Majors / fields of study |
| **OpenAlex** | Academic institutions + concepts |
| **ROR** | Research/university organizations |

ISCED is specifically designed for international comparison of education programs and qualifications. [UNESCO Institute for Statistics](https://www.uis.unesco.org/en/methods-and-tools/isced?utm_source=chatgpt.com)

[UNESCO ISCED](https://www.uis.unesco.org/en/methods-and-tools/isced?utm_source=chatgpt.com)  
[NCES CIP](https://nces.ed.gov/ipeds/cipcode/default.aspx?utm_source=chatgpt.com)  
[ROR](https://ror.org/?utm_source=chatgpt.com)  
[OpenAlex](https://openalex.org/?utm_source=chatgpt.com)

---

# 5. Companies / Organizations

### Global

**GLEIF**

Best source for **legal-entity identity + LEI + parent relationships**. Golden Copy files are updated daily and available in CSV/JSON/XML. [GLEIF](https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy?utm_source=chatgpt.com)

[GLEIF](https://www.gleif.org/?utm_source=chatgpt.com)  
[GLEIF Golden Copy](https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy?utm_source=chatgpt.com)

**OpenCorporates**

Very broad global company database with 200M+ companies and provenance back to public sources; access/licensing varies by use case, so don't assume bulk data is free. [OpenCorporates](https://api.opencorporates.com/?utm_source=chatgpt.com)

[OpenCorporates](https://opencorporates.com/?utm_source=chatgpt.com)  
[OpenCorporates API](https://api.opencorporates.com/?utm_source=chatgpt.com)

### Organizations / Institutions

[ROR](https://ror.org/?utm_source=chatgpt.com)  
[OpenAlex](https://openalex.org/?utm_source=chatgpt.com)  
[Wikidata](https://www.wikidata.org/?utm_source=chatgpt.com)

### National authoritative registries

Also consider:

- [SEC EDGAR](https://www.sec.gov/edgar/search/?utm_source=chatgpt.com)
- [UK Companies House](https://www.gov.uk/government/organisations/companies-house?utm_source=chatgpt.com)
- National business registries for countries where GLEIF/OpenCorporates coverage is weak.

---

# 6. Industry / Business Classification

### Global

**ISIC — United Nations**

[UN ISIC](https://unstats.un.org/unsd/classifications/Econ/isic?utm_source=chatgpt.com)

### Europe

**NACE**

Current EU classification is NACE Rev. 2.1. [European Commission](https://ec.europa.eu/eurostat/web/nace?utm_source=chatgpt.com)

[NACE](https://ec.europa.eu/eurostat/web/nace?utm_source=chatgpt.com)

### North America

**NAICS**

Official US Census implementation; includes downloadable reference files and concordances. [Census.gov](https://www.census.gov/naics/?utm_source=chatgpt.com)

[NAICS](https://www.census.gov/naics/?utm_source=chatgpt.com)

Your system should map:

```text
NAICS
NACE
ISIC
   ↓
YOUR GLOBAL INDUSTRY ENTITY
```

---

# 7. Technology / Technographics

### Software identity

**NIST CPE**

Canonical identifiers for software/products. NIST describes the Official CPE Dictionary as the authoritative repository of CPE identifier names. [NIST Computer Security Resource Center](https://csrc.nist.gov/glossary/term/Official_CPE_Dictionary?utm_source=chatgpt.com)

[NIST CPE](https://nvd.nist.gov/products/cpe?utm_source=chatgpt.com)

### Website technologies

**Wappalyzer**

Very useful for technographics; it maintains a technology directory and can detect technology stacks from websites. [Wappalyzer](https://www.wappalyzer.com/technologies/?utm_source=chatgpt.com)

[Wappalyzer Technology Directory](https://www.wappalyzer.com/technologies/?utm_source=chatgpt.com)  
[Wappalyzer API](https://www.wappalyzer.com/api/?utm_source=chatgpt.com)

### Software ecosystem

**SPDX**

Standardized software/license vocabulary and machine-readable data. [SPDX](https://spdx.org/licenses/?utm_source=chatgpt.com)

[SPDX](https://spdx.org/?utm_source=chatgpt.com)

---

# 8. Global Knowledge Graph / Entity Universe

### Wikidata

This is one of the most important resources for your project.

It provides global entity IDs, aliases, multilingual labels, relationships and structured data. Full JSON/RDF dumps are available, including incremental dumps; structured data is CC0. [Wikidata](https://www.wikidata.org/wiki/Wikidata%3ADatabase_download?utm_source=chatgpt.com)

[Wikidata](https://www.wikidata.org/?utm_source=chatgpt.com)  
[Wikidata Downloads](https://www.wikidata.org/wiki/Wikidata:Database_download?utm_source=chatgpt.com)  
[Wikidata Query Service](https://query.wikidata.org/?utm_source=chatgpt.com)

This could become your **cross-domain entity bridge**:

```text
Google
  ↕
Wikidata Q95
  ↕
GLEIF / OpenCorporates / other IDs
```

---

# 9. Geography / Location

| Source | Purpose |
|---|---|
| **GeoNames** | Global places |
| **ISO 3166** | Countries/subdivisions |
| **Natural Earth** | Geography boundaries |
| **Wikidata** | Geographic entities |

GeoNames provides daily worldwide downloadable extracts. [GeoNames](https://www.geonames.org/export/?utm_source=chatgpt.com)

[GeoNames](https://www.geonames.org/?utm_source=chatgpt.com)  
[GeoNames Downloads](https://www.geonames.org/export/?utm_source=chatgpt.com)  
[ISO 3166](https://www.iso.org/iso-3166-country-codes.html?utm_source=chatgpt.com)  
[Natural Earth](https://www.naturalearthdata.com/downloads/?utm_source=chatgpt.com)

Natural Earth is free for use and provides downloadable global geographic data. [Natural Earth Data](https://www.naturalearthdata.com/downloads/?utm_source=chatgpt.com)

---

# 10. Languages / Names / Terminology

| Source | Purpose |
|---|---|
| **ISO 639** | Language identifiers |
| **ISO 3166** | Country identifiers |
| **ISO 704** | Terminology principles |
| **Wikidata** | Multilingual aliases/names |
| **Glottolog** | Language classification |

ISO 639 provides internationally recognized identifiers for languages and language groups. [ISO](https://www.iso.org/iso-639-language-code?utm_source=chatgpt.com)

[ISO 639](https://www.iso.org/iso-639-language-code.html?utm_source=chatgpt.com)  
[Glottolog](https://glottolog.org/?utm_source=chatgpt.com)

ISO 704 is particularly relevant conceptually because it defines principles for linking **objects, concepts, definitions and designations**. [ISO](https://www.iso.org/standard/79077.html?utm_source=chatgpt.com)

---

# 11. Ontology / Taxonomy Matching

These become useful when you need to map different classification systems into one global hierarchy.

| Project | Purpose |
|---|---|
| **LogMap** | Ontology alignment + repair |
| **AgreementMakerLight** | Ontology matching |
| **MELT** | Ontology/knowledge-graph matching |
| **Silk** | Linking heterogeneous datasets |
| **LIMES** | Scalable link discovery |

LogMap is designed for scalable ontology matching and can match classes, properties and instances. [GitHub](https://github.com/ernestojimenezruiz/logmap-matcher?utm_source=chatgpt.com) AML is an automated ontology-matching system, while Silk is designed for integrating heterogeneous data sources. [GitHub](https://github.com/AgreementMakerLight/AML-Project?utm_source=chatgpt.com)

[LogMap](https://github.com/ernestojimenezruiz/logmap-matcher?utm_source=chatgpt.com)  
[AgreementMakerLight](https://github.com/AgreementMakerLight/AML-Project?utm_source=chatgpt.com)  
[MELT](https://github.com/dwslab/melt?utm_source=chatgpt.com)  
[Silk](https://github.com/silk-framework/silk?utm_source=chatgpt.com)  
[LIMES](https://github.com/dice-group/LIMES?utm_source=chatgpt.com)

---

# 12. Research / Standards / Documentation

### Entity Resolution

[Splink Documentation](https://moj-analytical-services.github.io/splink/?utm_source=chatgpt.com)  
[OpenRefine Reconciliation](https://openrefine.org/docs/manual/reconciling/?utm_source=chatgpt.com)  
[OpenRefine Reconciliation API](https://openrefine.org/docs/technical-reference/reconciliation-api?utm_source=chatgpt.com)

OpenRefine is particularly relevant because its reconciliation API is literally designed around:

```text
text
 ↓
candidate entities
 ↓
ranked matches
 ↓
canonical identifier
``` :chatgpt-content-reference{index="73"}


### Ontology evaluation

[OAEI](http://oaei.ontologymatching.org/?utm_source=chatgpt.com)

### Academic reference

[Data Matching — Peter Christen](https://link.springer.com/book/10.1007/978-3-642-31164-2?utm_source=chatgpt.com)

---

# 13. The stack I would actually build

You don't need all of these operationally.

```text
                    YOUR STANDARDIZATION PLATFORM
                              │
        ┌─────────────────────┼─────────────────────┐
        ↓                     ↓                     ↓
   ENTITY ENGINE         TAXONOMY ENGINE       AUTHORITY DATA
        │                     │                     │
     Splink              LogMap/MELT          Wikidata
     RapidFuzz           Mapping tables       GLEIF
     pgvector                                 ESCO
     SentenceTransformers                     O*NET
                                              ISCO
                                              ISIC
                                              NACE
                                              NAICS
                                              CPE
                                              GeoNames
                                              ROR
```

### My priority order

**Must-have**

1. **Wikidata**
2. **ESCO**
3. **GLEIF**
4. **O*NET**
5. **ISCO**
6. **ISIC**
7. **NACE**
8. **NAICS**
9. **ROR**
10. **GeoNames**
11. **NIST CPE**
12. **OpenCorporates**

**Matching engine**

1. **Splink**
2. **RapidFuzz**
3. **pgvector**
4. **Sentence Transformers**
5. **OpenRefine**

**Advanced taxonomy mapping**

1. **LogMap**
2. **MELT**
3. **Silk**
4. **AML**
5. **LIMES**

The important architectural idea is: **these websites are your external authorities/reference sources; your PostgreSQL database remains your own canonical master layer.** You should not make Wikidata, GLEIF, ESCO, etc. your application's primary database.