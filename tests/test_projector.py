from concurrent.futures import ThreadPoolExecutor

from bson import ObjectId

from cqrs_demo import commands
from cqrs_demo.db import Db, Document
from cqrs_demo.models import AddNote
from cqrs_demo.projector import (
    SCHEMA_VERSION,
    preview,
    project_ticket,
    read_document,
    replace_if_newer,
)


def read(db: Db, ticket: Document) -> Document:
    document = db.reads.find_one({"_id": ticket["_id"]})
    assert document is not None
    return document


def test_preview() -> None:
    assert preview("x" * 50) == "x" * 50
    assert preview("x" * 51) == "x" * 50 + "..."


def test_projection_is_idempotent(db: Db, ticket: Document) -> None:
    assert project_ticket(db, ticket["_id"])
    first = read(db, ticket)
    assert not project_ticket(db, ticket["_id"])
    assert read(db, ticket) == first
    assert first["has_note"] is False
    assert first["schema_version"] == SCHEMA_VERSION


def test_late_write_of_an_older_version_is_ignored(db: Db, ticket: Document) -> None:
    old = read_document(ticket)
    commands.add_note(db, ticket["_id"], AddNote(note="newer"))
    project_ticket(db, ticket["_id"])
    assert not replace_if_newer(db, old)
    assert read(db, ticket)["version"] == 2


def test_document_without_a_version_is_replaced(db: Db, ticket: Document) -> None:
    db.reads.insert_one({"_id": ticket["_id"], "garbage": True})
    assert project_ticket(db, ticket["_id"])
    assert read(db, ticket)["version"] == 1


def test_newer_schema_replaces_the_same_version(db: Db, ticket: Document) -> None:
    project_ticket(db, ticket["_id"])
    upgraded = {**read_document(ticket), "schema_version": SCHEMA_VERSION + 1}
    assert replace_if_newer(db, upgraded)
    # and the old code cannot downgrade it
    assert not project_ticket(db, ticket["_id"])
    assert read(db, ticket)["schema_version"] == SCHEMA_VERSION + 1


def test_unknown_ticket_projects_nothing(db: Db) -> None:
    assert not project_ticket(db, ObjectId())
    assert db.reads.count_documents({}) == 0


def test_concurrent_projections_in_any_order_end_at_the_newest(db: Db, ticket: Document) -> None:
    documents = [{**read_document(ticket), "version": v} for v in range(1, 31)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda d: replace_if_newer(db, d), reversed(documents)))
        list(pool.map(lambda d: replace_if_newer(db, d), documents))
    assert read(db, ticket)["version"] == 30
