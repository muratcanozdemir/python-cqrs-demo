import threading
from datetime import UTC, datetime, timedelta

import pytest
from pymongo.errors import ConnectionFailure

from cqrs_demo import commands, metrics, worker
from cqrs_demo.consistency import READ_LAG_MS, oldest_pending_ms
from cqrs_demo.db import Db, Document
from cqrs_demo.models import AddNote


def later(seconds: float = 3600) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=seconds)


def event(db: Db) -> Document:
    document = db.events.find_one()
    assert document is not None
    return document


def broken(*_: object) -> bool:
    raise RuntimeError("projection broke")


def test_processes_an_event(db: Db, ticket: Document) -> None:
    assert worker.process_one(db)
    assert not worker.process_one(db)
    assert event(db)["processed"]
    assert db.reads.count_documents({"_id": ticket["_id"]}) == 1
    assert metrics.backlog(db) == 0


def test_oldest_event_first(db: Db, ticket: Document) -> None:
    commands.add_note(db, ticket["_id"], AddNote(note="second"))
    claimed = worker.claim(db)
    assert claimed is not None
    assert claimed["type"] == "TicketCreated"


def test_duplicate_delivery_changes_nothing(db: Db, ticket: Document) -> None:
    worker.process_one(db)
    first = db.reads.find_one()
    db.events.update_one({}, {"$set": {"processed": False, "available_at": datetime.now(UTC)}})
    assert worker.process_one(db)
    assert db.reads.find_one() == first


def test_crashed_worker_loses_nothing(db: Db, ticket: Document) -> None:
    assert worker.claim(db) is not None  # claimed, then the process dies
    assert worker.claim(db) is None  # still leased
    assert worker.process_one(db, now=later(worker.LEASE.total_seconds() + 1))
    assert event(db)["processed"]
    assert event(db)["attempts"] == 2


def test_failure_backs_off(db: Db, ticket: Document, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "project_ticket", broken)
    worker.process_one(db)
    failed = event(db)
    assert "projection broke" in failed["error"]
    assert not failed["processed"]
    assert not worker.process_one(db)  # not before the delay has passed
    assert worker.process_one(db, now=later())
    assert event(db)["attempts"] == 2


def test_retries_are_bounded_and_visible(
    db: Db, ticket: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "project_ticket", broken)
    for _ in range(worker.MAX_ATTEMPTS):
        assert metrics.errors(db) == 0
        assert worker.process_one(db, now=later())
    assert not worker.process_one(db, now=later())
    assert metrics.errors(db) == 1
    assert metrics.backlog(db) == 1


def test_last_attempt_in_flight_is_not_yet_an_error(db: Db, ticket: Document) -> None:
    db.events.update_one({}, {"$set": {"attempts": worker.MAX_ATTEMPTS - 1}})
    assert worker.claim(db) is not None
    assert metrics.errors(db) == 0
    assert metrics.errors(db, now=later()) == 1


def test_stale_failure_does_not_touch_a_newer_claim(
    db: Db, ticket: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    slow = worker.claim(db)
    assert slow is not None
    assert worker.claim(db, now=later()) is not None
    monkeypatch.setattr(worker, "project_ticket", broken)
    worker.handle(db, slow)
    assert event(db)["error"] is None


def test_lag_contract(db: Db, ticket: Document) -> None:
    created = event(db)["created_at"]
    assert oldest_pending_ms(db, now=created + timedelta(milliseconds=200)) == 200
    assert oldest_pending_ms(db, now=created - timedelta(seconds=5)) == 0
    db.events.update_one({}, {"$set": {"created_at": later(-10)}})
    snapshot = metrics.snapshot(db)
    assert snapshot.oldest_pending_ms > READ_LAG_MS
    assert not snapshot.within_contract
    worker.process_one(db, now=later())
    assert metrics.snapshot(db).within_contract
    assert oldest_pending_ms(db) == 0


def test_run_drains_the_backlog_then_stops(db: Db, ticket: Document) -> None:
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, args=(db, stop))
    thread.start()
    try:
        for _ in range(100):
            if metrics.backlog(db) == 0:
                break
            stop.wait(0.05)
    finally:
        stop.set()
        thread.join(5)
    assert not thread.is_alive()
    assert metrics.backlog(db) == 0


def test_run_survives_a_database_outage(db: Db, monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    calls = []

    def flaky(_: Db) -> bool:
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionFailure("down")
        stop.set()
        return True

    monkeypatch.setattr(worker, "process_one", flaky)
    monkeypatch.setattr(worker, "OUTAGE_SECONDS", 0)
    worker.run(db, stop)
    assert len(calls) == 2


def test_competing_workers_handle_each_event_once(db: Db, ticket: Document) -> None:
    for n in range(20):
        commands.add_note(db, ticket["_id"], AddNote(note=str(n)))

    def drain() -> None:
        while worker.process_one(db):
            pass

    threads = [threading.Thread(target=drain) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert {e["attempts"] for e in db.events.find()} == {1}
    assert metrics.backlog(db) == 0
    read = db.reads.find_one()
    assert read is not None
    assert read["version"] == 21
