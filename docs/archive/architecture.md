Superseded by docs/design.md (2026-10-19); kept for history.

Yes. For your case, I would **keep PostgreSQL as the core**, use **Spark only for large-scale batch processing**, **Redis for hot lookup/cache**, and **DuckDB for dataset ingestion/preparation**, not as the main database.

## 1. Architecture

```mermaid
flowchart LR
    SRC[Normalized PostgreSQL] --> ORCH[Workflow Orchestrator]

    EXT[Public / Global Datasets] --> OBJ[Object Storage<br/>S3 / MinIO]
    OBJ --> DUCK[DuckDB<br/>Dataset Preparation]
    DUCK --> REF[Reference Data Store]

    ORCH --> SPARK[Spark<br/>Bulk Standardization]
    SRC --> SPARK
    REF --> SPARK

    SPARK --> MATCH[Entity Matching Engine]
    MATCH --> PG[PostgreSQL<br/>Canonical Entity DB]
    MATCH --> REDIS[Redis<br/>Lookup / Cache]

    PG --> API[Standardization API]
    REDIS --> API

    REVIEW[Human Review Queue] --> PG
    API --> REVIEW

    PG --> EXPORT[Standardized Output]
```

### Components

| Component        | Role                                                              |
| ---------------- | ----------------------------------------------------------------- |
| **PostgreSQL**   | System of record; normalized data + canonical entities + mappings |
| **pg_trgm**      | Very fast fuzzy/text matching                                     |
| **pgvector**     | Semantic/embedding matching                                       |
| **Redis**        | Extremely fast repeated lookups/cache                             |
| **Spark**        | Large-scale batch standardization                                 |
| **DuckDB**       | Download/prepare/transform public datasets cheaply                |
| **S3/MinIO**     | Store raw public datasets + versions                              |
| **Orchestrator** | Schedule/re-run pipelines                                         |
| **Review Queue** | Resolve ambiguous mappings                                        |

### Important recommendation

Don't use Spark for every operation.

```text
< 1M–10M rows       → PostgreSQL
Large batch         → Spark
Public dataset prep → DuckDB
Repeated lookup     → Redis
Fuzzy matching      → PostgreSQL pg_trgm
Semantic matching   → pgvector
```

---

# 2. PostgreSQL structure

```mermaid
erDiagram
    RAW_RECORD {
        bigint id
        text entity_type
        text raw_value
        bigint source_id
    }

    NORMALIZED_RECORD {
        bigint id
        bigint raw_id
        text normalized_value
    }

    CANONICAL_ENTITY {
        bigint canonical_id
        text entity_type
        text canonical_name
        text taxonomy_id
        text status
        int version
    }

    ENTITY_ALIAS {
        bigint id
        bigint canonical_id
        text alias
        text normalized_alias
        text source
    }

    ENTITY_MAPPING {
        bigint id
        bigint normalized_id
        bigint canonical_id
        float confidence
        text method
        text status
    }

    RAW_RECORD ||--|| NORMALIZED_RECORD : produces
    NORMALIZED_RECORD ||--o{ ENTITY_MAPPING : matched
    CANONICAL_ENTITY ||--o{ ENTITY_ALIAS : has
    CANONICAL_ENTITY ||--o{ ENTITY_MAPPING : receives
```

Your most important table is:

```text
canonical_entity
----------------
canonical_id
entity_type
canonical_name
taxonomy_id
status
version
```

Everything eventually points to `canonical_id`.

---

# 3. Standardization workflow

```mermaid
flowchart TD
    A[Normalized PostgreSQL Data]
    B[Extract New Values]
    C[Exact Alias Lookup]
    D[Fuzzy Match]
    E[Vector / Semantic Match]
    F{Confidence}
    G[Auto Approve]
    H[Human Review]
    I[Canonical Entity]
    J[Write Mapping]
    K[Redis Cache]

    A --> B
    B --> C
    C -->|Found| G
    C -->|Not Found| D
    D -->|High confidence| G
    D -->|Uncertain| E
    E -->|High confidence| G
    E -->|Uncertain| H
    H --> I
    G --> I
    I --> J
    J --> K
```

## 4. Critical optimization

The pipeline should progressively become faster:

```text
1. Redis cache
       ↓
2. Exact alias lookup
       ↓
3. PostgreSQL indexed lookup
       ↓
4. pg_trgm fuzzy search
       ↓
5. pgvector semantic search
       ↓
6. Human review
```

After `"Sr. Software Engineer" → JOB_12345` is approved once, **every future occurrence should be an O(1)-style lookup**, not another AI/matching operation.

### Final recommendation

Start with:

**PostgreSQL + pg_trgm + pgvector + Redis + DuckDB + S3/MinIO**

Add **Spark** when your batch volume genuinely requires distributed processing.

This gives you a fast architecture without unnecessarily making the system complex.
