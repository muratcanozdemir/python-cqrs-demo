"""MongoDB connection and indexes.

Writes use multi-document transactions, so the server must be a replica set
(a single node is enough).
"""

import os
from datetime import UTC
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

Document = dict[str, Any]
Db = Database[Document]

DEFAULT_URL = "mongodb://localhost:27017/?directConnection=true"
DEFAULT_NAME = "cqrs_demo"


def connect(url: str | None = None, name: str | None = None) -> Db:
    """Return the database named by the arguments or by MONGO_URL and MONGO_DB."""
    client: MongoClient[Document] = MongoClient(
        url or os.getenv("MONGO_URL", DEFAULT_URL),
        tz_aware=True,
        tzinfo=UTC,
        serverSelectionTimeoutMS=5000,
    )
    return client[name or os.getenv("MONGO_DB") or DEFAULT_NAME]


def ensure_indexes(db: Db) -> None:
    db.events.create_index(
        [("processed", ASCENDING), ("available_at", ASCENDING), ("created_at", ASCENDING)]
    )
    db.events.create_index([("ticket_id", ASCENDING), ("processed", ASCENDING)])
    db.reads.create_index([("updated_at", DESCENDING)])


def parse_id(value: str) -> ObjectId | None:
    return ObjectId(value) if ObjectId.is_valid(value) else None
