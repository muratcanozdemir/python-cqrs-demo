"""Projection worker.

An event is claimed with a lease. If the worker dies, the lease runs out and
the event is claimed again. A failing event is retried with a growing delay and
given up on after MAX_ATTEMPTS; it then shows in the metrics until a rebuild.
"""

import logging
import threading
from datetime import UTC, datetime, timedelta

from pymongo import ASCENDING, ReturnDocument
from pymongo.errors import PyMongoError

from cqrs_demo.db import Db, Document
from cqrs_demo.projector import project_ticket

MAX_ATTEMPTS = 5
LEASE = timedelta(seconds=10)
RETRY_DELAY = timedelta(seconds=1)
POLL_SECONDS = 0.1
OUTAGE_SECONDS = 1.0

log = logging.getLogger(__name__)


def claim(db: Db, now: datetime | None = None) -> Document | None:
    now = now or datetime.now(UTC)
    return db.events.find_one_and_update(
        {"processed": False, "attempts": {"$lt": MAX_ATTEMPTS}, "available_at": {"$lte": now}},
        {"$inc": {"attempts": 1}, "$set": {"available_at": now + LEASE}},
        sort=[("created_at", ASCENDING)],
        return_document=ReturnDocument.AFTER,
    )


def handle(db: Db, event: Document) -> None:
    try:
        project_ticket(db, event["ticket_id"])
    except Exception as error:
        attempts = event["attempts"]
        delay = timedelta(0) if attempts >= MAX_ATTEMPTS else RETRY_DELAY * 2 ** (attempts - 1)
        log.warning("projection of %s failed (attempt %d): %s", event["ticket_id"], attempts, error)
        # Matching on attempts: if our lease ran out and another worker has
        # claimed the event since, leave its claim alone.
        db.events.update_one(
            {"_id": event["_id"], "attempts": attempts, "processed": False},
            {"$set": {"error": repr(error), "available_at": datetime.now(UTC) + delay}},
        )
    else:
        db.events.update_one(
            {"_id": event["_id"]},
            {"$set": {"processed": True, "error": None, "processed_at": datetime.now(UTC)}},
        )


def process_one(db: Db, now: datetime | None = None) -> bool:
    """Handle at most one event. Return whether there was one."""
    event = claim(db, now)
    if event is None:
        return False
    handle(db, event)
    return True


def run(db: Db, stop: threading.Event) -> None:
    """Poll until stop is set. A database outage is waited out, not fatal."""
    log.info("worker started")
    while not stop.is_set():
        try:
            if not process_one(db):
                stop.wait(POLL_SECONDS)
        except PyMongoError as error:
            log.error("database unavailable: %s", error)
            stop.wait(OUTAGE_SECONDS)
    log.info("worker stopped")
