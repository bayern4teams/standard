#!/bin/bash
# Runs once, on first init of an empty data directory. psql variables carry the role passwords
# into 01-databases.sql.in, so no password is written into a file. The .in suffix keeps the
# entrypoint from running the SQL directly.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v std_app_password="$STD_APP_PASSWORD" \
  -v stdref_reader_password="$STDREF_READER_PASSWORD" \
  -f /docker-entrypoint-initdb.d/01-databases.sql.in
