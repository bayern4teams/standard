# Handoff 02: Verify the unverified sources and licences

You verify the facts that `docs/reference-data-setup.md` marks **UNVERIFIED**, so that nothing in the setup guide is assumed.

## Read first
`docs/reference-data-setup.md` (all of it, especially §4 and §9), `docs/decision-log.md` #48–#57.

## Tasks
For each item: fetch the official page or file (`curl -sIL` for files; do **not** download large files). Record the URL, HTTP status, size, version/date, licence text and required attribution.
1. Licence texts: ESCO, ISCO-08 (ILO), ISIC (UNSD), GLEIF ELF code list, GLEIF Golden Copy, SIL ISO 639-3, Eurostat SDMX codelists (ISCEDF13, ISCED11), O*NET ESCO→O*NET crosswalk.
2. Locations: SOC 2018 ↔ ISCO-08 crosswalk (BLS); NACE Rev.2 and Rev.2.1 file URLs on ShowVoc; a NACE 2.1 ↔ ISIC Rev.5 correspondence; the direct path of `iso-639-3.tab`.
3. NVD: the CPE feed size discrepancy (14 MB vs 84 MB reported), the CPE API key procedure and rate limits.
4. QLever usage terms and rate limits; WDQS limits.
5. `pgvector/pgvector:pg17` image tag exists on Docker Hub.

## Rules
- Never guess. Mark anything you cannot confirm as UNVERIFIED, with the reason.
- Ask the owner in one batch if a source needs registration or acceptance of terms; never accept terms yourself.

## Deliverable
A table of results. Then update `docs/reference-data-setup.md`: replace UNVERIFIED marks with the verified facts and links, and close the items in §9. Append changed decisions (e.g. a source that becomes unusable) to `docs/decision-log.md` **only after** the owner confirms them.
