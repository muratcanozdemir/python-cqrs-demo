#!/usr/bin/env bash
# A throwaway single-node replica set for the tests: scripts/mongo.sh up|down
set -euo pipefail
name=cqrs-demo-test-mongo
port=27018
image=mongo:8@sha256:a387ca714af4a646dc05ae2006998315875726f93be45fe83be5f7076b636afa

case "${1:-}" in
up)
  docker rm -fv "$name" >/dev/null 2>&1 || true
  # every test makes a database, so the default open-file limit is soon used up
  docker run -d --name "$name" --ulimit nofile=64000:64000 -p "127.0.0.1:$port:27017" "$image" --replSet rs0 >/dev/null
  init='try { rs.status() } catch (e) { rs.initiate({_id: "rs0", members: [{_id: 0, host: "localhost:27017"}]}) }
        if (!db.hello().isWritablePrimary) quit(1)'
  for _ in $(seq 60); do
    docker exec "$name" mongosh --quiet --eval "$init" >/dev/null 2>&1 && exit 0
    sleep 1
  done
  docker logs --tail 20 "$name" >&2
  exit 1
  ;;
down) docker rm -fv "$name" >/dev/null ;;
*) echo "usage: $0 up|down" >&2; exit 2 ;;
esac
