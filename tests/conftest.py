"""Tests run against a real MongoDB replica set (`make mongo`).

Transactions and the upsert guard are the behaviour under test, so there is no
in-memory fake.
"""

import os
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from cqrs_demo.api import create_app
from cqrs_demo.commands import create_ticket
from cqrs_demo.db import Db, Document, connect, ensure_indexes
from cqrs_demo.models import TicketCreate

TEST_URL = os.getenv("MONGO_TEST_URL", "mongodb://localhost:27018/?directConnection=true")


@pytest.fixture
def db() -> Iterator[Db]:
    database = connect(TEST_URL, f"test_{uuid.uuid4().hex}")
    ensure_indexes(database)
    yield database
    database.client.drop_database(database.name)
    database.client.close()


@pytest.fixture
def client(db: Db) -> Iterator[TestClient]:
    with TestClient(create_app(db)) as test_client:
        yield test_client


@pytest.fixture
def ticket(db: Db) -> Document:
    return create_ticket(db, TicketCreate(subject="Printer", message="It is on fire"))
