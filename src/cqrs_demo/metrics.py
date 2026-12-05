"""Observability: how far behind the read model is, and what has been given up."""

from datetime import UTC, datetime

from cqrs_demo.consistency import READ_LAG_MS, oldest_pending_ms
from cqrs_demo.db import Db
from cqrs_demo.models import Metrics
from cqrs_demo.worker import MAX_ATTEMPTS


def backlog(db: Db) -> int:
    """Unprocessed events, the given-up ones included."""
    return db.events.count_documents({"processed": False})


def errors(db: Db, now: datetime | None = None) -> int:
    """Events that used all their attempts and will not be retried."""
    return db.events.count_documents(
        {
            "processed": False,
            "attempts": {"$gte": MAX_ATTEMPTS},
            # The last attempt may still be running under its lease.
            "available_at": {"$lte": now or datetime.now(UTC)},
        }
    )


def snapshot(db: Db) -> Metrics:
    oldest = oldest_pending_ms(db)
    return Metrics(
        projection_backlog=backlog(db),
        projection_errors=errors(db),
        oldest_pending_ms=oldest,
        read_lag_ms=READ_LAG_MS,
        within_contract=oldest <= READ_LAG_MS,
    )
