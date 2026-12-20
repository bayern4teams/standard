-- P3-S13 (5) (OPS-UX-2026-12-19-spec, owner rulings 2026-12-19, draft decision row #305):
-- the console's .env editor records the decision event `env.set` — its payload holds ONLY the
-- key and the SHA-256 of the new value, never the value itself. work.action_type grows only
-- through migrations (0002); the app never writes it.
INSERT INTO work.action_type VALUES ('env.set', false);
