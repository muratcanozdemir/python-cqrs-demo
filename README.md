## Purpose

This repository demonstrates a minimal CQRS-style architecture using plain Python and MongoDB.

It exists to show:

- how to separate write and read models
- how to make projections idempotent
- how to recover from corruption by replay
- how to bound and observe failure

No external infrastructure is required beyond MongoDB, which the compose file runs.

## Structure

```
src/cqrs_demo/
  commands.py       # write model
  projector.py      # read model projection
  worker.py         # projection worker
  queries.py        # read side
  rebuild.py        # full replay
  consistency.py    # consistency contract
  metrics.py        # observability
  db.py             # Mongo connection and indexes
  api.py            # CQRS HTTP API
  baseline.py       # naive CRUD version, for comparison
  cli.py            # cqrs-demo {api,baseline,worker,rebuild}
```

## Data Model

### Write model (`commands` collection)

Source of truth. Fields: `subject`, `message`, `status`, `agent_note`,
`version` (monotonic), `updated_at`.

A `closed` ticket accepts no further changes.

### Read model (`reads` collection)

Derived, disposable. Fields: `subject`, `status`, `preview`, `has_note`,
`version`, `schema_version`, `updated_at`.

May be deleted and rebuilt at any time.

### Event model (`events` collection)

Internal queue. Fields: `type`, `ticket_id`, `version`, `processed`,
`attempts`, `error`, `created_at`, `available_at`, `processed_at`.

Used only for retry, ordering and observability. Not a domain log.

A ticket change and its event are written in one transaction, so neither exists
without the other. This is why MongoDB runs as a (single-node) replica set.

## Running Locally

```
docker compose up -d --build --wait
```

The API listens on http://localhost:8000:

| Request | Result |
|---------|--------|
| `POST /tickets` `{"subject", "message"}` | 201 `{"id", "version"}` |
| `PATCH /tickets/{id}/status` `{"status": "open" \| "triaged" \| "closed"}` | `{"id", "version"}`; 409 if closed |
| `PATCH /tickets/{id}/note` `{"note"}` | `{"id", "version"}`; 409 if closed |
| `GET /tickets/{id}` | the read model; 404 until projected |
| `GET /tickets?limit=100` | newest first |
| `GET /metrics` | backlog, errors, lag |
| `GET /health` | 200 if the database answers |

The naive version, on port 8001: `docker compose --profile baseline up -d --build`.
It has `POST /tickets`, `PATCH /tickets/{id}`, `GET /tickets` and `GET /health`.

## Worker

The worker is a deterministic poller. It:

- claims the oldest available event under a 10 second lease
- projects the ticket's current state
- marks the event processed
- on failure, retries after 1, 2, 4 and 8 seconds, and gives up after 5 attempts

If it dies, nothing breaks: the lease expires and the event is claimed again.
If projections fail, the backlog grows. If the backlog grows, metrics show it.
Several workers may run (`docker compose up -d --scale worker=3`).

No hidden state.

## Replay / Recovery

To rebuild all read models:

```
docker compose run --rm worker rebuild
```

This:

- replaces every read document from the write model, even one claiming a newer version
- removes read documents that have no ticket
- marks the events it covers as processed, including given-up ones
- keeps reads available, and is safe while writes and workers continue
- is safe to run multiple times
- exits 1 if any ticket could not be projected

This is the primary operational guarantee of the system.

## Consistency Semantics

This system is:

- eventually consistent
- monotonic on writes
- idempotent on projections

Explicit contract:

```
READ_LAG_MS = 500
```

`GET /metrics` exposes the boundary:

| Field | Meaning |
|-------|---------|
| `projection_backlog` | events not yet processed, given-up ones included |
| `projection_errors` | events given up on |
| `oldest_pending_ms` | age of the oldest unprocessed event |
| `read_lag_ms` | the contract |
| `within_contract` | `oldest_pending_ms <= read_lag_ms` |

Writes return the version they produced; a read has caught up once its
`version` is at least that.

No illusion of strong consistency. The budget is measured, not enforced.

## Failure Modes

Handled:

- duplicate events
- out-of-order events
- partial projections
- worker crashes
- corrupt read model

Not handled:

- network partitions
- multi-writer conflicts across deployments
- distributed transactions
- clock skew beyond seconds

Those require different system classes. There is also no authentication, and
processed events are never pruned.

## Development

Needs [uv](https://docs.astral.sh/uv/) and Docker.

```
make mongo       # throwaway MongoDB for the tests, on port 27018
make test
make lint        # ruff and mypy --strict
make e2e         # compose up, kill the worker, corrupt reads, replay
make mongo-down
```

Commits follow [Conventional Commits](https://www.conventionalcommits.org/);
release-please writes the changelog, and each release publishes
`ghcr.io/muratcanozdemir/python-cqrs-demo`.

## Why This Exists

Most “CQRS” examples:

- hide failure
- assume perfect ordering
- cannot replay
- rely on infrastructure to fix design

This one forces all invariants into code:

- version monotonicity
- idempotency
- bounded retries
- measurable backlog
- explicit guarantees

## License

MIT
