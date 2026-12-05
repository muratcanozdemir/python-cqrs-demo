"""Read side. Only the read model is consulted."""

from bson import ObjectId

from cqrs_demo.db import Db, Document
from cqrs_demo.models import TicketRead


def _to_read(document: Document) -> TicketRead:
    return TicketRead.model_validate({**document, "id": str(document["_id"])})


def get_ticket(db: Db, ticket_id: ObjectId) -> TicketRead | None:
    document = db.reads.find_one({"_id": ticket_id})
    return None if document is None else _to_read(document)


def list_tickets(db: Db, limit: int = 100) -> list[TicketRead]:
    return [_to_read(d) for d in db.reads.find().sort("updated_at", -1).limit(limit)]
