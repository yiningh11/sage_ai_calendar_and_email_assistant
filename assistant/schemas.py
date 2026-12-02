"""Typed records shared by the data layer, the agent tools, and the evaluation harness.

Every timestamp is timezone-aware. Every record has a stable id and names the source it came from,
so answers can cite it and the website can resolve the citation to a real record.
"""
from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

RecordKind = Literal["event", "email", "thread"]


class SourceRef(BaseModel):
    kind: RecordKind
    id: str
    source: str  # e.g. "work", "book", "email"


class CalendarEvent(BaseModel):
    id: str
    title: str
    start: AwareDatetime
    end: AwareDatetime
    all_day: bool = False
    sources: list[str]
    source_ids: list[str]
    status: Literal["confirmed", "cancelled"] = "confirmed"
    location: str = ""
    attendees: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ordered(self):
        if self.end < self.start:
            raise ValueError(f"event {self.id} ends before it starts")
        return self


class EmailMessage(BaseModel):
    id: str
    thread_id: str
    owner: str
    direction: Literal["inbound", "outbound"]
    from_name: str
    from_address: str
    to: list[str]
    subject: str
    sent_at: AwareDatetime
    body: str
    source: str = "email"
    internet_message_id: str = ""  # same value = the same message delivered twice (deduplicated on load)


class EmailThread(BaseModel):
    id: str
    owner: str
    subject: str
    messages: list[EmailMessage]
    related_event_ids: list[str] = Field(default_factory=list)
    # The demo's sent-mail log records "replied: true" without the reply itself.
    reply_received_outside_dataset: bool = False

    @model_validator(mode="after")
    def _chronological(self):
        times = [m.sent_at for m in self.messages]
        if times != sorted(times):
            raise ValueError(f"thread {self.id} messages are not in chronological order")
        if any(m.thread_id != self.id or m.owner != self.owner for m in self.messages):
            raise ValueError(f"thread {self.id} has a message from another thread or owner")
        return self


class FollowUpCandidate(BaseModel):
    """A thread that *may* need attention. Selected by explicit rules; never a confirmed obligation."""
    thread_id: str
    subject: str
    rule: Literal["unanswered_request", "explicit_deadline", "awaiting_response"]
    reason: str
    supporting_message_ids: list[str]
    deadline_text: str | None = None
    confidence: Literal["high", "medium", "low"]
    status: Literal["candidate"] = "candidate"


class ToolError(BaseModel):
    code: Literal["invalid_arguments", "not_found", "limit_exceeded", "unknown_tool",
                  "tool_not_permitted", "budget_exhausted", "internal_error"]
    message: str


class ToolResult(BaseModel):
    tool: str
    ok: bool
    data: dict | None = None
    error: ToolError | None = None
    source_refs: list[SourceRef] = Field(default_factory=list)
