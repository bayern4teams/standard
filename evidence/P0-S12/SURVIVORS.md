# P0-S12 survivors (deep mutation gate rerun 2026-12-08, post red-team fixes d449b34)

Neither listed module is core (`loaders/wikidata.py`, `loaders/vocab.py` — "other", threshold
0.75), so the gate does not require justification here; the names and draft reasons are recorded
for the verifier and owner as usual. Every reason below is a "(draft reason — verifier + owner
judgment)". Names are exactly as in `mutation.json` (deep profile, RT-ALL-02 mechanism;
redteam1 selection 87ee107).

## Message wording of fix hints — the tests pin the exception type and the coded leaf, not the
## capitalisation/wrapping of the fix sentence (draft reason — verifier + owner judgment)

- standard.refdata.loaders.vocab.x_parse__mutmut_7 (whole "must hold vocab.yaml …" message -> None)
- standard.refdata.loaders.vocab.x_parse__mutmut_8, standard.refdata.loaders.vocab.x_parse__mutmut_10 (XX-wrapped / uppercased fix sentence)
- standard.refdata.loaders.vocab.x_parse__mutmut_21, standard.refdata.loaders.vocab.x_parse__mutmut_35 (LoaderError(None) instead of the message on bad-YAML / non-mapping item)
- standard.refdata.loaders.wikidata.x_parse__mutmut_10, standard.refdata.loaders.wikidata.x_parse__mutmut_11 (missing-file fix hint XX-wrapped / uppercased)
- standard.refdata.loaders.wikidata.x_parse__mutmut_25, standard.refdata.loaders.wikidata.x_parse__mutmut_26 (header fix hint XX-wrapped / uppercased)
- standard.refdata.loaders.wikidata.x_parse__mutmut_43, standard.refdata.loaders.wikidata.x_parse__mutmut_44, standard.refdata.loaders.wikidata.x_parse__mutmut_45, standard.refdata.loaders.wikidata.x_parse__mutmut_46 (wrong-field-count message -> None / raw line preview 80->81 chars / fix sentence XX / upper)
- standard.refdata.loaders.wikidata.x_parse__mutmut_63, standard.refdata.loaders.wikidata.x_parse__mutmut_64, standard.refdata.loaders.wikidata.x_parse__mutmut_65 (bad ?src message -> None / XX-wrapped / uppercased)
- standard.refdata.loaders.wikidata.x_term__mutmut_15, standard.refdata.loaders.wikidata.x_term__mutmut_16, standard.refdata.loaders.wikidata.x_term__mutmut_17 (bad literal message preview 80->81 chars / fix sentence XX / upper)

## Error context (`where`/file) dropped in nested text()/pairs() calls — tests assert the coded
## leaf message, not the item/file prefix inside it (draft reason — verifier + owner judgment)

- standard.refdata.loaders.vocab.x_pairs__mutmut_15, standard.refdata.loaders.vocab.x_pairs__mutmut_22 (second text() `where` context -> None, first or second field)
- standard.refdata.loaders.vocab.x_parse__mutmut_39, standard.refdata.loaders.vocab.x_parse__mutmut_45, standard.refdata.loaders.vocab.x_parse__mutmut_52, standard.refdata.loaders.vocab.x_parse__mutmut_69, standard.refdata.loaders.vocab.x_parse__mutmut_92, standard.refdata.loaders.vocab.x_parse__mutmut_118, standard.refdata.loaders.vocab.x_parse__mutmut_155 (where/item context -> None in id/label_en/kind/aliases/maps_to/definition reads)
- standard.refdata.loaders.vocab.x_pairs__mutmut_11 (message joins fields with 'XX, XX' instead of ', ')
- standard.refdata.loaders.wikidata.x_parse__mutmut_49 (term() file context -> None for the five row fields)

## Encoding / IO kwargs that are behaviourally equivalent on the tests' ASCII, LF-only fixtures
(draft reason — verifier + owner judgment)

- standard.refdata.loaders.vocab.x_parse__mutmut_16, standard.refdata.loaders.vocab.x_parse__mutmut_19 (read_text encoding None / "UTF-8" alias)
- standard.refdata.loaders.wikidata.x_parse__mutmut_12, standard.refdata.loaders.wikidata.x_parse__mutmut_13, standard.refdata.loaders.wikidata.x_parse__mutmut_14, standard.refdata.loaders.wikidata.x_parse__mutmut_15, standard.refdata.loaders.wikidata.x_parse__mutmut_17 (open encoding None/missing/"UTF-8", newline None/omitted — no CRLF or BOM in any test TSV)
- standard.refdata.loaders.wikidata.x_parse__mutmut_20, standard.refdata.loaders.wikidata.x_parse__mutmut_22, standard.refdata.loaders.wikidata.x_parse__mutmut_30, standard.refdata.loaders.wikidata.x_parse__mutmut_32 (rstrip charset -> None or "XX\r\nXX" — no test line ends in 'X', CR or a stripped char, so the charset change is invisible)

## Skip-path continue -> break: each test file carries at most one skippable row, so break and
## continue yield identical output (draft reason — verifier + owner judgment)

- standard.refdata.loaders.wikidata.x_parse__mutmut_34, standard.refdata.loaders.wikidata.x_parse__mutmut_61

## Merged-name ordering not asserted: the sort key of the per-item name set is mutated in four
## ways; tests check membership/contents, not order (draft reason — verifier + owner judgment)

- standard.refdata.loaders.wikidata.x_parse__mutmut_118, standard.refdata.loaders.wikidata.x_parse__mutmut_119, standard.refdata.loaders.wikidata.x_parse__mutmut_120, standard.refdata.loaders.wikidata.x_parse__mutmut_121

## Counters and model-default-equivalent fields: rows/excluded tallies and explicit
## status/replaced_by/parents/relations/flags/XRow constants replaced by None/omission equal the
## model defaults or are not read by the tests (draft reason — verifier + owner judgment)

- standard.refdata.loaders.vocab.x_parse__mutmut_105, standard.refdata.loaders.vocab.x_parse__mutmut_106 (XRow table or database constant -> None)
- standard.refdata.loaders.vocab.x_parse__mutmut_138, standard.refdata.loaders.vocab.x_parse__mutmut_142, standard.refdata.loaders.vocab.x_parse__mutmut_143, standard.refdata.loaders.vocab.x_parse__mutmut_145, standard.refdata.loaders.vocab.x_parse__mutmut_146, standard.refdata.loaders.vocab.x_parse__mutmut_148 (flags -> None; status/replaced_by/parents/relations/flags argument removed -> model default)
- standard.refdata.loaders.vocab.x_parse__mutmut_163 (Parsed rows -> None)
- standard.refdata.loaders.wikidata.x_parse__mutmut_101, standard.refdata.loaders.wikidata.x_parse__mutmut_91, standard.refdata.loaders.wikidata.x_parse__mutmut_95, standard.refdata.loaders.wikidata.x_parse__mutmut_96, standard.refdata.loaders.wikidata.x_parse__mutmut_98, standard.refdata.loaders.wikidata.x_parse__mutmut_99 (flags -> None / removed; status/replaced_by/parents/relations removed -> model default)
- standard.refdata.loaders.wikidata.x_parse__mutmut_128, standard.refdata.loaders.wikidata.x_parse__mutmut_138 (Parsed rows -> None / excluded subtracted instead of added)

## Item-number base in messages: enumerate(items, 1) -> 0/2; tests do not pin the number in the
"item N" prefix (draft reason — verifier + owner judgment)

- standard.refdata.loaders.vocab.x_parse__mutmut_32, standard.refdata.loaders.vocab.x_parse__mutmut_33

## Unicode escape boundary off-by-ones in x_decode_escapes (red-team fix code): the mutants only
## differ at single code points (U+10FFFF itself, U+110000, U+DFFF/U+E000 at the surrogate-range
## edge) which no current test emits; a red-team round could pin these four cheaply (draft reason
## — verifier + owner judgment)

- standard.refdata.loaders.wikidata.x_decode_escapes__mutmut_19, standard.refdata.loaders.wikidata.x_decode_escapes__mutmut_20, standard.refdata.loaders.wikidata.x_decode_escapes__mutmut_23, standard.refdata.loaders.wikidata.x_decode_escapes__mutmut_24

## YAML loader plumbing (red-team fix code): DuplicateMappingKey stores str(key) as the exception
## message but the tests assert the LoaderError wrapper text built in x_parse, not this argument;
## construct_mapping only re-passes `deep` and vocab mappings are scalar-keyed, so the kwarg
## mutants (deep=True/None, omitted) cannot be observed through the current shapes (draft reason
## — verifier + owner judgment)

- standard.refdata.loaders.vocab.xǁDuplicateMappingKeyǁ__init____mutmut_1, standard.refdata.loaders.vocab.xǁDuplicateMappingKeyǁ__init____mutmut_2
- standard.refdata.loaders.vocab.xǁUniqueKeySafeLoaderǁconstruct_mapping__mutmut_1, standard.refdata.loaders.vocab.xǁUniqueKeySafeLoaderǁconstruct_mapping__mutmut_6, standard.refdata.loaders.vocab.xǁUniqueKeySafeLoaderǁconstruct_mapping__mutmut_8, standard.refdata.loaders.vocab.xǁUniqueKeySafeLoaderǁconstruct_mapping__mutmut_13, standard.refdata.loaders.vocab.xǁUniqueKeySafeLoaderǁconstruct_mapping__mutmut_15

## Possible genuine gap — flagged, not explained away: the top-level items gate
`if not isinstance(items, list) or not items:` mutated to `and` still raises (later, with the
"item N is not a mapping" message) for a truthy non-list document, so a test asserting this
specific coded error for a top-level mapping would kill it (draft reason — verifier + owner
judgment)

- standard.refdata.loaders.vocab.x_parse__mutmut_22
