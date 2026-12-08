# Call status webhook service

FastAPI + PostgreSQL. Accepts call-status webhooks that may be duplicated or out of order and
exposes the correct current state of each call.

## Run

```
docker compose up --build        # API on http://localhost:8000 (docs at /docs), Postgres included
docker compose exec api pytest   # tests (run against the real Postgres)
```

Config is via `.env` (see `.env.example`): `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`.
Compose starts its own Postgres from those values. To use an existing Postgres instead:
`pip install -r requirements.txt && uvicorn app.main:app` with `.env` values exported.
Tables are created at startup. (Postgres only: port 3306 is MySQL.)

## API

- `POST /webhooks/events` – body `{event_id, call_id, status, timestamp, metadata}`.
  Returns `202` with `{"result": "applied" | "duplicate", "current_status": ...}`. Duplicates are
  a 2xx so providers stop retrying. Unknown status / bad timestamp → `422`.
- `GET /calls/{call_id}` – current status, the timestamp of the event that set it, event count, and the
  full event history ordered by event time. `404` if unknown.

## Key decisions

**Duplicates.** Every accepted event is stored in `events` with `event_id` as primary key. Ingest does
`INSERT ... ON CONFLICT DO NOTHING` and only updates call state if a row was actually inserted, both in one
transaction. A concurrent duplicate blocks on the PK until the first commits, then is a no-op, so
exactly-once application holds under parallel delivery (tested with 16 threads).

**Ordering.** Statuses have a rank: initiated(0) < ringing(1) < in-progress(2) < completed/failed(3).
Call state only ever moves *forward*: an incoming event replaces the current status only if its rank is
higher. So `completed` arriving first is never overwritten by a late `in-progress`. I rank by lifecycle
rather than trusting timestamps because provider clocks skew and timestamps can tie. The update is a single
atomic `INSERT ... ON CONFLICT DO UPDATE` with the comparison in SQL, so racing events for the same call
cannot lose updates. Result is independent of arrival order (tested over all permutations).
If both `completed` and `failed` arrive (contradictory), the one with the earlier event timestamp wins,
ties broken by status name, so the outcome is still deterministic.

Naive timestamps are treated as UTC.

## Known gaps / what I'd do with more time

- **One thing I'd change:** the terminal-vs-terminal conflict rule (earlier timestamp wins) is a guess. With more
  time I'd confirm with the telephony providers' semantics, and surface such conflicts (flag on the call + metric)
  instead of silently resolving them.
- Same `event_id` re-sent with a *different* payload is treated as a duplicate and the new payload is ignored; I'd log/alert on that.
- No auth / webhook signature verification, no migrations tool (plain `CREATE TABLE IF NOT EXISTS`), no pagination
  of event history, no metrics or structured logging.
- Out-of-order *metadata* (e.g. a late event carrying the call duration) is kept in the event history but not merged
  into the call summary.
