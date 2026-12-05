"""The naive CRUD version, kept for comparison.

One collection serves writes and reads, and the list view is computed on every
request. The read-then-write in `update` is a deliberate race: two requests can
both pass the "not closed" check. There are no versions, events or replay.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException

from cqrs_demo.db import Db, connect, parse_id
from cqrs_demo.models import Request, Status, Text, TicketCreate
from cqrs_demo.projector import preview


class TicketUpdate(Request):
    status: Status | None = None
    agent_note: Text | None = None


def create_app(db: Db | None = None) -> FastAPI:
    database = connect() if db is None else db
    tickets = database.baseline_tickets

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if db is None:
            database.client.close()

    app = FastAPI(title="cqrs-demo baseline", lifespan=lifespan)

    @app.post("/tickets", status_code=201)
    def create(command: TicketCreate) -> dict[str, str]:
        document = {
            **command.model_dump(),
            "status": "open",
            "agent_note": None,
            "updated_at": datetime.now(UTC),
        }
        return {"id": str(tickets.insert_one(document).inserted_id)}

    @app.patch("/tickets/{tid}")
    def update(tid: str, command: TicketUpdate) -> dict[str, bool]:
        ticket_id = parse_id(tid)
        ticket = None if ticket_id is None else tickets.find_one({"_id": ticket_id})
        if ticket is None:
            raise HTTPException(404, "ticket not found")
        if ticket["status"] == "closed":
            raise HTTPException(409, "ticket is closed")
        changes = {**command.model_dump(exclude_none=True), "updated_at": datetime.now(UTC)}
        tickets.update_one({"_id": ticket_id}, {"$set": changes})
        return {"ok": True}

    @app.get("/tickets")
    def list_all() -> list[dict[str, Any]]:
        return [
            {
                "id": str(t["_id"]),
                "subject": t["subject"],
                "status": t["status"],
                "preview": preview(t["message"]),
                "has_note": bool(t["agent_note"]),
            }
            for t in tickets.find()
        ]

    @app.get("/health")
    def health() -> dict[str, str]:
        database.command("ping")
        return {"status": "ok"}

    return app
