"""Write model.

Every command changes the ticket and records its event in one transaction, so
there is never a change without an event or an event without a change. The
status check is part of the update's filter, so two concurrent writers cannot
both pass it.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.client_session import ClientSession

from cqrs_demo.db import Db, Document
from cqrs_demo.models import AddNote, TicketCreate, UpdateStatus


class TicketNotFound(Exception):
    pass


class TicketClosed(Exception):
    pass


def _transaction[T](db: Db, work: Callable[[ClientSession], T]) -> T:
    # with_transaction retries write conflicts between concurrent writers.
    with db.client.start_session() as session:
        return session.with_transaction(work)


def _emit(db: Db, type_: str, ticket: Document, session: ClientSession) -> None:
    now = ticket["updated_at"]
    db.events.insert_one(
        {
            "type": type_,
            "ticket_id": ticket["_id"],
            "version": ticket["version"],
            "processed": False,
            "attempts": 0,
            "error": None,
            "created_at": now,
            "available_at": now,
        },
        session=session,
    )


def create_ticket(db: Db, command: TicketCreate) -> Document:
    def work(session: ClientSession) -> Document:
        ticket: Document = {
            "_id": ObjectId(),
            "subject": command.subject,
            "message": command.message,
            "status": "open",
            "agent_note": None,
            "version": 1,
            "updated_at": datetime.now(UTC),
        }
        db.commands.insert_one(ticket, session=session)
        _emit(db, "TicketCreated", ticket, session)
        return ticket

    return _transaction(db, work)


def _change(db: Db, ticket_id: ObjectId, fields: Document, event: str) -> Document:
    def work(session: ClientSession) -> Document:
        ticket = db.commands.find_one_and_update(
            {"_id": ticket_id, "status": {"$ne": "closed"}},
            {"$set": {**fields, "updated_at": datetime.now(UTC)}, "$inc": {"version": 1}},
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        if ticket is None:
            if db.commands.find_one({"_id": ticket_id}, session=session) is None:
                raise TicketNotFound("ticket not found")
            raise TicketClosed("ticket is closed")
        _emit(db, event, ticket, session)
        return ticket

    return _transaction(db, work)


def update_status(db: Db, ticket_id: ObjectId, command: UpdateStatus) -> Document:
    return _change(db, ticket_id, {"status": command.status}, "StatusUpdated")


def add_note(db: Db, ticket_id: ObjectId, command: AddNote) -> Document:
    return _change(db, ticket_id, {"agent_note": command.note}, "NoteAdded")
