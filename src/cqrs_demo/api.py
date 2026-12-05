"""CQRS HTTP API. Writes go to the write model; the worker updates the read model."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from bson import ObjectId
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from cqrs_demo import commands, metrics, queries
from cqrs_demo.db import Db, Document, connect, ensure_indexes, parse_id
from cqrs_demo.models import (
    AddNote,
    Metrics,
    TicketCreate,
    TicketRead,
    UpdateStatus,
    WriteResult,
)


def _ticket_id(tid: str) -> ObjectId:
    ticket_id = parse_id(tid)
    if ticket_id is None:
        raise HTTPException(404, "ticket not found")
    return ticket_id


TicketId = Annotated[ObjectId, Depends(_ticket_id)]


def _written(ticket: Document) -> WriteResult:
    return WriteResult(id=str(ticket["_id"]), version=ticket["version"])


def create_app(db: Db | None = None) -> FastAPI:
    database = connect() if db is None else db

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        ensure_indexes(database)
        yield
        if db is None:  # we opened it, so we close it
            database.client.close()

    app = FastAPI(title="cqrs-demo", lifespan=lifespan)

    @app.exception_handler(commands.TicketNotFound)
    def not_found(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 404)

    @app.exception_handler(commands.TicketClosed)
    def closed(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    @app.post("/tickets", status_code=201)
    def create(command: TicketCreate) -> WriteResult:
        return _written(commands.create_ticket(database, command))

    @app.patch("/tickets/{tid}/status")
    def patch_status(ticket_id: TicketId, command: UpdateStatus) -> WriteResult:
        return _written(commands.update_status(database, ticket_id, command))

    @app.patch("/tickets/{tid}/note")
    def patch_note(ticket_id: TicketId, command: AddNote) -> WriteResult:
        return _written(commands.add_note(database, ticket_id, command))

    @app.get("/tickets")
    def list_all(limit: Annotated[int, Query(ge=1, le=1000)] = 100) -> list[TicketRead]:
        return queries.list_tickets(database, limit)

    @app.get("/tickets/{tid}")
    def get_one(ticket_id: TicketId) -> TicketRead:
        ticket = queries.get_ticket(database, ticket_id)
        if ticket is None:
            raise HTTPException(404, "ticket not found")
        return ticket

    @app.get("/metrics")
    def get_metrics() -> Metrics:
        return metrics.snapshot(database)

    @app.get("/health")
    def health() -> dict[str, str]:
        database.command("ping")
        return {"status": "ok"}

    return app
