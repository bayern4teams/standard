#!/bin/bash
# Throwaway refdb for the P0-S05 red team: same pinned image and init scripts as the tests,
# labelled std.test=1 and rt=p0s05, random loopback port. Prints "<name> <port>".
set -euo pipefail
NAME=rt-s05-$RANDOM
docker run -d --name "$NAME" --label std.test=1 --label rt=p0s05 --memory 1g --shm-size 512m \
  -p 127.0.0.1::5432 \
  -v /home/user/standard/docker/refdb/init:/docker-entrypoint-initdb.d:ro \
  -e POSTGRES_USER=std_admin -e POSTGRES_PASSWORD=rtadmin -e POSTGRES_DB=std \
  -e STD_APP_PASSWORD=rtapp -e STDREF_READER_PASSWORD=rtreader \
  pgvector/pgvector:0.8.7-pg17-trixie@sha256:7a7e9f22015b67edb4bef5c59daeebcd7e74bfa570df6ce60ae01237c8648a84 >/dev/null
PORT=$(docker port "$NAME" 5432/tcp | head -1 | sed 's/.*://')
for i in $(seq 1 60); do
  if docker exec "$NAME" psql -U std_admin -d stdwork -tAc 'select 1' >/dev/null 2>&1; then break; fi
  sleep 1
done
sleep 2
docker exec "$NAME" psql -U std_admin -d stdwork -tAc 'select 1' >/dev/null
echo "$NAME $PORT"
