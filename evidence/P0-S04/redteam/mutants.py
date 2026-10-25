"""Wrong implementations for RT-GUARD-05. usage: mutants.py <clone> <name>  (applies one mutant to a clone)."""
import pathlib, sys
clone, name = pathlib.Path(sys.argv[1]), sys.argv[2]
M = "src/standard/db/migrate.py"
REF = "src/standard/migrations/stdref/0001_core.sql"
WORK = "src/standard/migrations/stdwork/0001_core.sql"
MUT = {
 # runner
 "R1_noop_migrate": (M, "        for m in pending:\n", "        for m in []:\n"),
 "R2_no_lock": (M, "        conn.execute(_LOCK)  # held until the connection closes\n", ""),
 "R3_no_transaction": (M, "                with conn.transaction():\n                    conn.execute(body)\n                    conn.execute(_INSERT, record)",
                           "                if True:\n                    conn.execute(body)\n                    conn.execute(_INSERT, record)"),
 "R4_no_checksum_check": (M, "        check_unchanged(files, done)\n", ""),
 "R5_hash_of_stripped_text": (M, "hashlib.sha256(raw).hexdigest()", "hashlib.sha256(raw.strip()).hexdigest()"),
 "R6_hash_of_crlf_normalised": (M, "hashlib.sha256(raw).hexdigest()", "hashlib.sha256(raw.replace(b'\\r\\n', b'\\n')).hexdigest()"),
 "R7_lock_after_check": (M, "        conn.execute(_LOCK)  # held until the connection closes\n        conn.execute(_CREATE_TABLE)\n        done = applied(conn)\n        check_unchanged(files, done)\n",
                         "        conn.execute(_CREATE_TABLE)\n        done = applied(conn)\n        check_unchanged(files, done)\n        conn.execute(_LOCK)\n"),
 "R8_lock_released_early": (M, "        conn.execute(_LOCK)  # held until the connection closes\n", "        conn.execute(\"SELECT pg_advisory_lock(hashtext('std.migrate')), pg_advisory_unlock(hashtext('std.migrate'))\")\n"),
 "R9_pending_not_filtered": (M, "pending = [m for m in files if m.version not in done]", "pending = [m for m in files if m.version not in done or True][:0] or [m for m in files if m.version not in done]"),
 # sql
 "S1_std_app_update_decision_event": (WORK, "REVOKE UPDATE, DELETE, TRUNCATE ON work.decision_event FROM std_app;\n", ""),
 "S2_no_truncate_trigger": (WORK, "CREATE TRIGGER decision_event_no_truncate BEFORE TRUNCATE ON work.decision_event\n  FOR EACH STATEMENT EXECUTE FUNCTION work.forbid_change();\n", ""),
 "S3_trigger_update_only": (WORK, "BEFORE UPDATE OR DELETE ON work.decision_event", "BEFORE UPDATE ON work.decision_event"),
 "S4_no_message_append_only": (WORK, "append-only table %: % is not allowed", "table %: % is not allowed"),
 "S5_std_app_delete_on_work": (WORK, "REVOKE DELETE, TRUNCATE ON ALL TABLES IN SCHEMA work FROM std_app;\n", ""),
 "S6_std_app_delete_on_ref": (REF, "REVOKE DELETE, TRUNCATE ON ALL TABLES IN SCHEMA ref FROM std_app;\n", ""),
 "S7_active_index_all_statuses": (REF, " WHERE status = 'active';", ";"),
 "S8_active_index_dropped": (REF, "CREATE UNIQUE INDEX authority_release_one_active ON ref.authority_release (authority_id) WHERE status = 'active';\n", ""),
 "S9_entity_type_flag_wrong": (REF, "('technology',true)", "('technology',false)"),
 "S10_action_missing": (WORK, " ('gpu.queue',false),\n", ""),
 "S11_entity_type_extra": (REF, "('language',false),", "('language',false),('rt_extra',false),"),
}
f, old, new = MUT[name]
p = clone / f
t = p.read_text()
assert t.count(old) == 1, (name, t.count(old))
p.write_text(t.replace(old, new))
print("applied", name)
