from concurrent.futures import ThreadPoolExecutor

import pytest
from bson import ObjectId

from cqrs_demo import commands
from cqrs_demo.db import Db, Document
from cqrs_demo.models import AddNote, TicketCreate, UpdateStatus


def versions(db: Db, ticket_id: ObjectId) -> list[int]:
    return sorted(e["version"] for e in db.events.find({"ticket_id": ticket_id}))


def test_create_records_ticket_and_event(db: Db, ticket: Document) -> None:
    assert ticket["version"] == 1
    assert ticket["status"] == "open"
    [event] = db.events.find()
    assert event["type"] == "TicketCreated"
    assert event["ticket_id"] == ticket["_id"]
    assert not event["processed"]
    assert db.reads.count_documents({}) == 0


def test_changes_bump_the_version(db: Db, ticket: Document) -> None:
    commands.update_status(db, ticket["_id"], UpdateStatus(status="triaged"))
    changed = commands.add_note(db, ticket["_id"], AddNote(note="called back"))
    assert (changed["version"], changed["status"], changed["agent_note"]) == (
        3,
        "triaged",
        "called back",
    )
    assert versions(db, ticket["_id"]) == [1, 2, 3]


def test_closed_ticket_rejects_changes(db: Db, ticket: Document) -> None:
    commands.update_status(db, ticket["_id"], UpdateStatus(status="closed"))
    with pytest.raises(commands.TicketClosed):
        commands.update_status(db, ticket["_id"], UpdateStatus(status="open"))
    with pytest.raises(commands.TicketClosed):
        commands.add_note(db, ticket["_id"], AddNote(note="too late"))
    assert versions(db, ticket["_id"]) == [1, 2]


def test_unknown_ticket(db: Db) -> None:
    with pytest.raises(commands.TicketNotFound):
        commands.add_note(db, ObjectId(), AddNote(note="hello"))
    assert db.events.count_documents({}) == 0


@pytest.mark.parametrize("operation", ["create", "change"])
def test_failed_event_write_rolls_back_the_ticket(
    db: Db, ticket: Document, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    def crash(*_: object) -> None:
        raise RuntimeError("crash between the two writes")

    monkeypatch.setattr(commands, "_emit", crash)
    operations = {
        "create": lambda: commands.create_ticket(db, TicketCreate(subject="a", message="b")),
        "change": lambda: commands.add_note(db, ticket["_id"], AddNote(note="lost")),
    }
    with pytest.raises(RuntimeError):
        operations[operation]()
    assert list(db.commands.find()) == [db.commands.find_one({"_id": ticket["_id"]})]
    assert db.commands.find_one({"_id": ticket["_id"]}, {"version": 1, "_id": 0}) == {"version": 1}


def test_concurrent_changes_never_share_a_version(db: Db, ticket: Document) -> None:
    def note(n: int) -> None:
        commands.add_note(db, ticket["_id"], AddNote(note=f"note {n}"))

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(note, range(20)))
    assert versions(db, ticket["_id"]) == list(range(1, 22))


def test_nothing_is_accepted_after_a_concurrent_close(db: Db, ticket: Document) -> None:
    def attempt(n: int) -> None:
        try:
            if n == 5:
                commands.update_status(db, ticket["_id"], UpdateStatus(status="closed"))
            else:
                commands.add_note(db, ticket["_id"], AddNote(note=f"note {n}"))
        except commands.TicketClosed:
            pass

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(attempt, range(20)))
    final = db.commands.find_one({"_id": ticket["_id"]})
    assert final is not None
    assert final["status"] == "closed"
    last = db.events.find_one({"ticket_id": ticket["_id"]}, sort=[("version", -1)])
    assert last is not None
    assert (last["type"], last["version"]) == ("StatusUpdated", final["version"])
