-- The authorities of P0-S06 (10-phase-0.md), in the plan's order. Names, licences and attribution
-- texts come from reference-data-setup.md §1, §4 and §8; UNVERIFIED stays UNVERIFIED (§9).
-- src/standard/refdata/sources.py repeats the licence and attribution of each source that has a
-- registry entry; tests/unit/test_refdata_sources.py checks that the two agree.
INSERT INTO ref.authority (authority_id, code, name, license, attribution) VALUES
 (1, 'esco', 'ESCO', 'free of charge; licence text UNVERIFIED (reference-data-setup §4.1): read the copyright notice on the download page', 'per ESCO''s copyright notice (reference-data-setup §8)'),
 (2, 'isco08', 'ISCO-08 (ILO)', 'UNVERIFIED (reference-data-setup §9)', 'not stated in reference-data-setup §8'),
 (3, 'onet', 'O*NET', 'CC BY 4.0', 'Credit "O*NET 31.0 Database" by USDOL/ETA, link the CC BY 4.0 licence, and state any modification (reference-data-setup §4.2)'),
 (4, 'cip2020', 'CIP 2020', 'public domain (reference-data-setup §1)', 'not stated in reference-data-setup §8'),
 (5, 'cip2010', 'CIP 2010', 'UNVERIFIED (not stated in reference-data-setup)', 'not stated in reference-data-setup §8'),
 (6, 'statcan_cip_iscedf', 'Statistics Canada CIP to ISCED-F concordance', 'UNVERIFIED (not stated in reference-data-setup)', 'not stated in reference-data-setup §8'),
 (7, 'iscedf2013', 'ISCED-F 2013', 'Eurostat reuse policy, free reuse with attribution; UNVERIFIED for codelists (reference-data-setup §4.5)', 'Credit Eurostat (reference-data-setup §4.5)'),
 (8, 'isced2011', 'ISCED 2011', 'Eurostat reuse policy, free reuse with attribution; UNVERIFIED for codelists (reference-data-setup §4.5)', 'Credit Eurostat (reference-data-setup §4.5)'),
 (9, 'isic5', 'ISIC Rev.5', 'UNSD terms UNVERIFIED (reference-data-setup §4.4)', 'not stated in reference-data-setup §8'),
 (10, 'isic4', 'ISIC Rev.4', 'UNSD terms UNVERIFIED (reference-data-setup §4.4)', 'not stated in reference-data-setup §8'),
 (11, 'nace2', 'NACE Rev.2', 'UNVERIFIED (reference-data-setup §4.4)', 'not stated in reference-data-setup §8'),
 (12, 'nace21', 'NACE Rev.2.1', 'UNVERIFIED (reference-data-setup §4.4)', 'not stated in reference-data-setup §8'),
 (13, 'naics2022', 'NAICS 2022', 'US government work (reference-data-setup §4.4)', 'not stated in reference-data-setup §8'),
 (14, 'naics2017', 'NAICS 2017', 'US government work (reference-data-setup §4.4)', 'not stated in reference-data-setup §8'),
 (15, 'gleif', 'GLEIF LEI', 'CC0 expected, UNVERIFIED (reference-data-setup §4.6)', 'CC0: credit appreciated, not required (reference-data-setup §8)'),
 (16, 'gleif_elf', 'ISO 20275 entity legal forms (GLEIF)', 'UNVERIFIED (reference-data-setup §9)', 'not stated in reference-data-setup §8'),
 (17, 'ror', 'ROR', 'CC0', 'CC0: credit appreciated, not required (reference-data-setup §8)'),
 (18, 'geonames', 'GeoNames', 'CC BY 4.0', 'Credit GeoNames (reference-data-setup §8)'),
 (19, 'cpe', 'NIST CPE', 'UNVERIFIED (not stated in reference-data-setup)', 'not stated in reference-data-setup §8'),
 (20, 'linguist', 'GitHub linguist', 'MIT', 'MIT notice (reference-data-setup §8)'),
 (21, 'iso639_3', 'ISO 639-3', 'UNVERIFIED (reference-data-setup §9)', 'not stated in reference-data-setup §8'),
 (22, 'psl', 'Public Suffix List', 'MPL-2.0', 'MPL-2.0 notice (reference-data-setup §8)'),
 (23, 'wikidata', 'Wikidata extract', 'CC0', 'CC0: credit appreciated, not required (reference-data-setup §8)'),
 (24, 'std_vocab', 'Owner-approved vocabulary (seniority, job function)', 'owner-approved list, no external licence', 'not applicable: the owner''s own list');
