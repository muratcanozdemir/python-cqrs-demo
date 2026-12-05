"""Request and response shapes."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

Status = Literal["open", "triaged", "closed"]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TicketCreate(Request):
    subject: Subject
    message: Text


class UpdateStatus(Request):
    status: Status


class AddNote(Request):
    note: Text


class WriteResult(BaseModel):
    """What a write accepted. The read model shows it once it reaches this version."""

    id: str
    version: int


class TicketRead(BaseModel):
    id: str
    subject: str
    status: Status
    preview: str
    has_note: bool
    version: int
    updated_at: datetime


class Metrics(BaseModel):
    projection_backlog: int
    projection_errors: int
    oldest_pending_ms: int
    read_lag_ms: int
    within_contract: bool
