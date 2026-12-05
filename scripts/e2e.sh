#!/usr/bin/env bash
# Drive the composed system through the README's failure modes: a dead worker,
# a corrupt read model, and recovery by replay.
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PROJECT_NAME=cqrs-demo-e2e API_PORT="${API_PORT:-18000}"
api="http://127.0.0.1:$API_PORT"

cleanup() {
  status=$?
  [ "$status" -eq 0 ] || docker compose logs --tail 50
  docker compose down -v --remove-orphans >/dev/null 2>&1
  exit "$status"
}
trap cleanup EXIT

field() { python3 -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
get() { curl -fsS "$api$1"; }
send() { curl -fsS -X "$1" "$api$2" -H 'content-type: application/json' -d "$3"; }
wait_for() { # path field value
  for _ in $(seq 100); do
    [ "$(get "$1" 2>/dev/null | field "$2" 2>/dev/null)" = "$3" ] && return 0
    sleep 0.2
  done
  echo "timed out waiting for $1 $2=$3" >&2
  return 1
}
step() { echo "== $*"; }

docker compose up -d --build --wait

step "a write reaches the read model"
id=$(send POST /tickets '{"subject": "s", "message": "m"}' | field id)
wait_for "/tickets/$id" version 1

step "a dead worker loses nothing, and the backlog shows it"
docker compose kill worker
send PATCH "/tickets/$id/status" '{"status": "triaged"}' >/dev/null
sleep 1
[ "$(get /metrics | field projection_backlog)" = 1 ]
[ "$(get /metrics | field within_contract)" = False ]
[ "$(get "/tickets/$id" | field version)" = 1 ]
docker compose start worker
wait_for "/tickets/$id" version 2
wait_for /metrics projection_backlog 0

step "a corrupt read model is restored by replay"
docker compose exec -T mongo mongosh --quiet cqrs_demo --eval \
  'db.reads.updateMany({}, {$set: {status: "closed", version: 999}})' >/dev/null
[ "$(get "/tickets/$id" | field version)" = 999 ]
docker compose run --rm -T worker rebuild
[ "$(get "/tickets/$id" | field version)" = 2 ]
[ "$(get "/tickets/$id" | field status)" = triaged ]

echo "e2e passed"
