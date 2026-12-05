-- P0-S12 (#291 owner 2026-12-03 Q3): employment type becomes the third vocabulary axis
-- (full-time/part-time/contract/temporary/seasonal, ids emp_*). `ref.entity.entity_type` FKs
-- `ref.entity_type`, so seeding the employment_type concepts (seed.py SEED row, #291 Q3) needs
-- this row. uses_vectors false: like seniority and job_function (D32 / #89), employment types
-- are matched by name, never by vectors. The p0_s04 T07 pin moves 12 -> 13 with this row.
INSERT INTO ref.entity_type VALUES ('employment_type', false);
