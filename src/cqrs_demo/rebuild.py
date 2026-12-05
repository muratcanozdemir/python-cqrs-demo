"""Full replay of the read model from the write model.

Each ticket is replaced in its own transaction, overwriting whatever is there,
including a corrupt document that claims a newer version. Reads stay available
throughout, and writers and workers may keep running.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial

from bson import ObjectId
from pymongo.client_session import ClientSession

from cqrs_demo.db import Db
from cqrs_demo.projector import read_document

log = logging.getLogger(__name__)


@dataclass
class RebuildResult:
    projected: int = 0
    removed: int = 0
    failed: list[str] = field(default_factory=list)


def _replay(db: Db, ticket_id: ObjectId, session: ClientSession) -> bool:
    ticket = db.commands.find_one({"_id": ticket_id}, session=session)
    if ticket is None:
        return False
    db.reads.replace_one({"_id": ticket_id}, read_document(ticket), upsert=True, session=session)
    # The read model now covers these events, so given-up ones are resolved.
    db.events.update_many(
        {"ticket_id": ticket_id, "processed": False, "version": {"$lte": ticket["version"]}},
        {"$set": {"processed": True, "error": None, "processed_at": datetime.now(UTC)}},
        session=session,
    )
    return True


def rebuild(db: Db) -> RebuildResult:
    result = RebuildResult()
    with db.client.start_session() as session:
        for row in db.commands.find({}, {"_id": 1}):
            try:
                result.projected += session.with_transaction(partial(_replay, db, row["_id"]))
            except Exception:
                log.exception("could not project %s", row["_id"])
                result.failed.append(str(row["_id"]))

    # Read documents with no ticket behind them.
    for row in db.reads.find({}, {"_id": 1}):
        if db.commands.count_documents({"_id": row["_id"]}, limit=1) == 0:
            result.removed += db.reads.delete_one({"_id": row["_id"]}).deleted_count
    return result
