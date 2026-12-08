from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field, field_validator

from . import db

# Rank encodes the lifecycle. completed and failed share the top rank: both are terminal.
RANK = {"initiated": 0, "ringing": 1, "in-progress": 2, "completed": 3, "failed": 3}
Status = Literal["initiated", "ringing", "in-progress", "completed", "failed"]


class Event(BaseModel):
    event_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    status: Status
    timestamp: AwareDatetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp", mode="before")
    @classmethod
    def _assume_utc(cls, v):
        # Accept naive ISO timestamps from sloppy providers as UTC.
        if isinstance(v, str):
            try:
                d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                return v
            return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
        return v


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_pool()
    yield
    db.close_pool()


app = FastAPI(title="Call status service", lifespan=lifespan)

INSERT_EVENT = """
INSERT INTO events (event_id, call_id, status, event_ts, metadata)
VALUES (%(event_id)s, %(call_id)s, %(status)s, %(ts)s, %(metadata)s)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""

# New event wins if it is further along the lifecycle, or if both are terminal and it
# happened earlier (first terminal outcome is the truth), ties broken by status name so
# the result never depends on arrival order.
_WINS = """(
    EXCLUDED.status_rank > calls.status_rank
    OR (EXCLUDED.status_rank = 3 AND calls.status_rank = 3 AND (
          EXCLUDED.status_timestamp < calls.status_timestamp
          OR (EXCLUDED.status_timestamp = calls.status_timestamp AND EXCLUDED.status < calls.status)))
)"""

UPSERT_CALL = f"""
INSERT INTO calls (call_id, status, status_rank, status_timestamp)
VALUES (%(call_id)s, %(status)s, %(rank)s, %(ts)s)
ON CONFLICT (call_id) DO UPDATE SET
    status           = CASE WHEN {_WINS} THEN EXCLUDED.status           ELSE calls.status END,
    status_rank      = CASE WHEN {_WINS} THEN EXCLUDED.status_rank      ELSE calls.status_rank END,
    status_timestamp = CASE WHEN {_WINS} THEN EXCLUDED.status_timestamp ELSE calls.status_timestamp END,
    event_count      = calls.event_count + 1,
    updated_at       = now()
"""


def _get_call(cur, call_id: str):
    cur.execute(
        "SELECT call_id, status, status_timestamp, event_count, first_seen_at, updated_at "
        "FROM calls WHERE call_id = %s",
        (call_id,),
    )
    return cur.fetchone()


@app.post("/webhooks/events", status_code=202)
def ingest(event: Event):
    params = {
        "event_id": event.event_id,
        "call_id": event.call_id,
        "status": event.status,
        "rank": RANK[event.status],
        "ts": event.timestamp,
        "metadata": Jsonb(event.metadata),
    }
    with db.init_pool().connection() as conn, conn.transaction():
        cur = conn.cursor(row_factory=dict_row)
        # Idempotency: the PK insert and the state update share one transaction, so a
        # duplicate (even a concurrent one) can never be applied twice.
        cur.execute(INSERT_EVENT, params)
        is_new = cur.fetchone() is not None
        if is_new:
            cur.execute(UPSERT_CALL, params)
        call = _get_call(cur, event.call_id)
    return {"result": "applied" if is_new else "duplicate", "call_id": event.call_id,
            "current_status": call["status"]}


@app.get("/calls/{call_id}")
def get_call(call_id: str):
    with db.init_pool().connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        call = _get_call(cur, call_id)
        if call is None:
            raise HTTPException(404, "call not found")
        cur.execute(
            "SELECT event_id, status, event_ts AS timestamp, received_at, metadata "
            "FROM events WHERE call_id = %s ORDER BY event_ts, received_at",
            (call_id,),
        )
        call["events"] = cur.fetchall()
    return call


@app.get("/health")
def health():
    return {"ok": True}
