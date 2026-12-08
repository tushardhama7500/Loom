import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    try:
        with TestClient(app) as c:
            yield c
    except Exception as e:  # DB unreachable
        pytest.skip(f"PostgreSQL not available: {e}")


@pytest.fixture
def cid():
    return f"call_{uuid.uuid4().hex[:8]}"


def send(client, cid, status, ts, eid=None, **extra):
    body = {"event_id": eid or f"evt_{uuid.uuid4().hex[:8]}", "call_id": cid,
            "status": status, "timestamp": f"2024-01-15T10:{ts}Z", "metadata": {}, **extra}
    return client.post("/webhooks/events", json=body)


def status(client, cid):
    return client.get(f"/calls/{cid}").json()["status"]


def test_duplicate_is_ignored(client, cid):
    assert send(client, cid, "ringing", "00:00", eid="e1-" + cid).json()["result"] == "applied"
    r = send(client, cid, "ringing", "00:00", eid="e1-" + cid)
    assert r.status_code == 202 and r.json()["result"] == "duplicate"
    call = client.get(f"/calls/{cid}").json()
    assert call["event_count"] == 1 and len(call["events"]) == 1


def test_late_duplicate_cannot_regress_state(client, cid):
    send(client, cid, "ringing", "00:00", eid="r-" + cid)
    send(client, cid, "completed", "05:00")
    send(client, cid, "ringing", "00:00", eid="r-" + cid)  # redelivery
    assert status(client, cid) == "completed"


def test_completed_before_in_progress(client, cid):
    send(client, cid, "completed", "05:00")
    send(client, cid, "in-progress", "02:00")
    send(client, cid, "initiated", "00:00")
    assert status(client, cid) == "completed"
    call = client.get(f"/calls/{cid}").json()
    assert [e["status"] for e in call["events"]] == ["initiated", "in-progress", "completed"]


def test_every_ordering_converges(client):
    import itertools
    evs = [("initiated", "00:00"), ("ringing", "01:00"), ("in-progress", "02:00"), ("failed", "03:00")]
    for perm in itertools.permutations(evs):
        c = f"call_{uuid.uuid4().hex[:8]}"
        for s, t in perm:
            send(client, c, s, t)
        assert status(client, c) == "failed"


def test_conflicting_terminals_are_order_independent(client):
    for order in (("completed", "failed"), ("failed", "completed")):
        c = f"call_{uuid.uuid4().hex[:8]}"
        for s in order:
            send(client, c, s, "05:00" if s == "completed" else "06:00")
        assert status(client, c) == "completed"  # earlier terminal event wins


def test_concurrent_duplicates_applied_once(client, cid):
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda _: send(client, cid, "initiated", "00:00", eid="same-" + cid).json()["result"], range(16)))
    assert res.count("applied") == 1
    assert client.get(f"/calls/{cid}").json()["event_count"] == 1


def test_validation_and_404(client):
    assert send(client, "x", "bogus", "00:00").status_code == 422
    assert client.get("/calls/does-not-exist").status_code == 404
