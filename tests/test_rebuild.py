import threading

import pytest
from bson import ObjectId

from cqrs_demo import commands, metrics, worker
from cqrs_demo import rebuild as rebuild_module
from cqrs_demo.db import Db, Document
from cqrs_demo.models import AddNote, TicketCreate
from cqrs_demo.rebuild import rebuild


def assert_reads_match_commands(db: Db) -> None:
    expected = {t["_id"]: (t["version"], t["status"]) for t in db.commands.find()}
    assert {r["_id"]: (r["version"], r["status"]) for r in db.reads.find()} == expected


def test_recovers_deleted_and_corrupt_reads(db: Db, ticket: Document) -> None:
    commands.create_ticket(db, TicketCreate(subject="second", message="m"))
    # corrupt, and claiming a version the guard would never overwrite
    db.reads.insert_one({"_id": ticket["_id"], "version": 999, "status": "nonsense"})
    db.reads.insert_one({"_id": ObjectId(), "version": 1, "status": "orphan"})

    result = rebuild(db)

    assert (result.projected, result.removed, result.failed) == (2, 1, [])
    assert_reads_match_commands(db)


def test_is_safe_to_run_twice(db: Db, ticket: Document) -> None:
    rebuild(db)
    first = list(db.reads.find())
    rebuild(db)
    assert list(db.reads.find()) == first


def test_resolves_given_up_events(db: Db, ticket: Document) -> None:
    db.events.update_one({}, {"$set": {"attempts": worker.MAX_ATTEMPTS}})
    assert metrics.errors(db) == 1
    rebuild(db)
    assert metrics.errors(db) == 0
    assert metrics.backlog(db) == 0


def test_one_bad_ticket_does_not_stop_the_rest(db: Db, ticket: Document) -> None:
    bad = db.commands.insert_one({"version": 1}).inserted_id
    commands.create_ticket(db, TicketCreate(subject="after", message="m"))
    result = rebuild(db)
    assert result.projected == 2
    assert result.failed == [str(bad)]


def test_ticket_gone_during_the_scan_is_skipped(
    db: Db, ticket: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = rebuild_module._replay

    def delete_first(database: Db, ticket_id: ObjectId, session: object) -> bool:
        database.commands.delete_one({"_id": ticket_id})
        return original(database, ticket_id, session)  # type: ignore[arg-type]

    monkeypatch.setattr(rebuild_module, "_replay", delete_first)
    assert rebuild(db).projected == 0


def test_never_regresses_while_writes_continue(db: Db, ticket: Document) -> None:
    def write() -> None:
        for n in range(30):
            commands.add_note(db, ticket["_id"], AddNote(note=str(n)))
            worker.process_one(db)

    thread = threading.Thread(target=write)
    thread.start()
    seen = 0
    while thread.is_alive():
        assert rebuild(db).failed == []
        read = db.reads.find_one({"_id": ticket["_id"]})
        assert read is not None
        assert read["version"] >= seen
        seen = read["version"]
    thread.join(30)
    while worker.process_one(db):
        pass
    assert_reads_match_commands(db)
