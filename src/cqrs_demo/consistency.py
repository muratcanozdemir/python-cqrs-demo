"""The consistency contract.

Reads are eventually consistent. READ_LAG_MS is the budget: while the oldest
unprojected change is younger than this, the system is within its contract.
It is a measured target, not a guarantee, and the metrics say when it is broken.
"""

from datetime import UTC, datetime

from cqrs_demo.db import Db

READ_LAG_MS = 500


def oldest_pending_ms(db: Db, now: datetime | None = None) -> int:
    """Age of the oldest change not yet projected, including given-up ones."""
    event = db.events.find_one({"processed": False}, sort=[("created_at", 1)])
    if event is None:
        return 0
    age = (now or datetime.now(UTC)) - event["created_at"]
    return max(0, int(age.total_seconds() * 1000))
