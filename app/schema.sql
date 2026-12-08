-- Immutable log of every distinct event ever accepted. event_id PK = idempotency key.
CREATE TABLE IF NOT EXISTS events (
    event_id     TEXT PRIMARY KEY,
    call_id      TEXT        NOT NULL,
    status       TEXT        NOT NULL,
    event_ts     TIMESTAMPTZ NOT NULL,          -- provider's timestamp
    metadata     JSONB       NOT NULL DEFAULT '{}',
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_call_idx ON events (call_id, event_ts);

-- Materialised current state, one row per call.
CREATE TABLE IF NOT EXISTS calls (
    call_id          TEXT PRIMARY KEY,
    status           TEXT        NOT NULL,
    status_rank      INT         NOT NULL,
    status_timestamp TIMESTAMPTZ NOT NULL,      -- timestamp of the event that set `status`
    event_count      INT         NOT NULL DEFAULT 1,
    first_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
