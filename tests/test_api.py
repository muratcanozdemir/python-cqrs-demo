from collections.abc import Callable

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cqrs_demo import baseline, worker
from cqrs_demo.api import create_app
from cqrs_demo.db import Db
from tests.conftest import TEST_URL


def drain(db: Db) -> None:
    while worker.process_one(db):
        pass


def create(client: TestClient) -> str:
    response = client.post("/tickets", json={"subject": "VPN", "message": "x" * 60})
    assert response.status_code == 201
    assert response.json()["version"] == 1
    return str(response.json()["id"])


def test_reads_are_eventually_consistent(client: TestClient, db: Db) -> None:
    tid = create(client)
    assert client.get(f"/tickets/{tid}").status_code == 404
    assert client.get("/tickets").json() == []
    assert client.get("/metrics").json()["projection_backlog"] == 1

    drain(db)

    ticket = client.get(f"/tickets/{tid}").json()
    assert ticket["preview"] == "x" * 50 + "..."
    assert (ticket["version"], ticket["has_note"]) == (1, False)
    assert ticket["updated_at"].endswith("Z")
    assert client.get("/tickets").json() == [ticket]
    assert client.get("/metrics").json() == {
        "projection_backlog": 0,
        "projection_errors": 0,
        "oldest_pending_ms": 0,
        "read_lag_ms": 500,
        "within_contract": True,
    }


def test_status_and_note(client: TestClient, db: Db) -> None:
    tid = create(client)
    status = client.patch(f"/tickets/{tid}/status", json={"status": "triaged"})
    note = client.patch(f"/tickets/{tid}/note", json={"note": "on it"})
    assert (status.json()["version"], note.json()["version"]) == (2, 3)
    drain(db)
    ticket = client.get(f"/tickets/{tid}").json()
    assert (ticket["status"], ticket["has_note"], ticket["version"]) == ("triaged", True, 3)


def test_closed_ticket_conflicts(client: TestClient) -> None:
    tid = create(client)
    client.patch(f"/tickets/{tid}/status", json={"status": "closed"})
    assert client.patch(f"/tickets/{tid}/note", json={"note": "late"}).status_code == 409


@pytest.mark.parametrize("tid", ["nonsense", str(ObjectId())])
def test_missing_ticket(client: TestClient, tid: str) -> None:
    assert client.get(f"/tickets/{tid}").status_code == 404
    assert client.patch(f"/tickets/{tid}/note", json={"note": "n"}).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"subject": " ", "message": "m"},
        {"subject": "s"},
        {"subject": "s", "message": "m", "status": "closed"},
        {"subject": "s" * 201, "message": "m"},
    ],
)
def test_invalid_create(client: TestClient, body: dict[str, str]) -> None:
    assert client.post("/tickets", json=body).status_code == 422


def test_list_limit(client: TestClient, db: Db) -> None:
    first, second = create(client), create(client)
    drain(db)
    assert [t["id"] for t in client.get("/tickets?limit=1").json()] == [second]
    assert [t["id"] for t in client.get("/tickets").json()] == [second, first]
    assert client.get("/tickets?limit=0").status_code == 422


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("factory", [create_app, baseline.create_app])
def test_app_closes_the_client_it_opened(
    factory: Callable[[], FastAPI], db: Db, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MONGO_URL", TEST_URL)
    monkeypatch.setenv("MONGO_DB", db.name)
    with TestClient(factory()) as client:
        assert client.get("/health").status_code == 200


def test_baseline(db: Db) -> None:
    with TestClient(baseline.create_app(db)) as client:
        check_baseline(client)


def check_baseline(client: TestClient) -> None:
    tid = client.post("/tickets", json={"subject": "s", "message": "m"}).json()["id"]
    assert client.patch(f"/tickets/{tid}", json={"agent_note": "n"}).json() == {"ok": True}
    assert client.get("/tickets").json() == [
        {"id": tid, "subject": "s", "status": "open", "preview": "m", "has_note": True}
    ]
    client.patch(f"/tickets/{tid}", json={"status": "closed"})
    assert client.patch(f"/tickets/{tid}", json={"status": "open"}).status_code == 409
    assert client.patch("/tickets/nonsense", json={}).status_code == 404
    assert client.get("/health").status_code == 200
