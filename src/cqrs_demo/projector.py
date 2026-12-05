"""Read model projection.

A projection copies the ticket's *current* state, not the event's, so events
may arrive twice or out of order. The version guard is part of the write
itself, so a slow projector cannot overwrite a newer read document.
"""

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from cqrs_demo.db import Db, Document

SCHEMA_VERSION = 1
PREVIEW_LENGTH = 50


def preview(message: str, length: int = PREVIEW_LENGTH) -> str:
    return message[:length] + ("..." if len(message) > length else "")


def read_document(ticket: Document) -> Document:
    return {
        "_id": ticket["_id"],
        "subject": ticket["subject"],
        "status": ticket["status"],
        "preview": preview(ticket["message"]),
        "has_note": bool(ticket["agent_note"]),
        "version": ticket["version"],
        "schema_version": SCHEMA_VERSION,
        "updated_at": ticket["updated_at"],
    }


def replace_if_newer(db: Db, document: Document) -> bool:
    """Write a read document unless the stored one is as new or newer."""
    version = document["version"]
    stale = [
        {"version": {"$lt": version}},
        {"version": {"$not": {"$type": "number"}}},
        {"schema_version": {"$lt": document["schema_version"]}, "version": {"$lte": version}},
    ]
    try:
        db.reads.replace_one({"_id": document["_id"], "$or": stale}, document, upsert=True)
    except DuplicateKeyError:
        # The document exists but did not match: it is not older, so the upsert
        # tried to insert a second one.
        return False
    return True


def project_ticket(db: Db, ticket_id: ObjectId) -> bool:
    """Project one ticket. Return False if there was nothing newer to write."""
    ticket = db.commands.find_one({"_id": ticket_id})
    if ticket is None:
        return False
    return replace_if_newer(db, read_document(ticket))
