"""Follow-up candidates from explicit rules. Plain code, no AI, so every result can be tested.

A thread becomes a *candidate* (never a confirmed obligation) when one rule fires:

  unanswered_request  The latest message is from someone else, asks for something (a question mark or a
                      request phrase such as "could you" / "please"), nobody has replied since, and no
                      later message resolves it ("never mind", "no action needed", "no need to reply").
  explicit_deadline   unanswered_request, and the request names a deadline ("by Friday", "by 5pm", "due ...").
  awaiting_response   The latest message is the user's own, it asks for something, it is at least
                      AWAITING_DAYS old, and no reply is recorded.

Messages that look like instructions aimed at an AI assistant are never turned into candidates; they are
reported separately so a person can review them.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .guardrails import looks_like_injection
from .schemas import EmailThread, FollowUpCandidate

AWAITING_DAYS = 3
REQUEST = re.compile(r"\?|\b(could you|can you|would you|will you|please|let me know|need you to|kindly)\b", re.I)
RESOLVED = re.compile(r"\b(never ?mind|no action (is )?needed|no need to (reply|respond)|nothing needed|all set|"
                      r"already (sorted|handled|done)|resolved)\b", re.I)
_DAYS = r"monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_MONTHS = r"jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t(ember)?)?|oct(ober)?|nov(ember)?|dec(ember)?"
DEADLINE = re.compile(
    rf"\b(by|before|due( on| by)?|no later than)\s+((this|next)\s+)?"
    rf"(today|tonight|tomorrow|eod|end of (the )?(day|week)|{_DAYS}|({_MONTHS})\.?\s+\d{{1,2}}|"
    rf"\d{{1,2}}(:\d{{2}})?\s?(am|pm)|noon)(,?\s+({_MONTHS})\.?\s+\d{{1,2}})?",
    re.I)


def _deadline(text: str) -> str | None:
    m = DEADLINE.search(text)
    return m.group(0) if m else None


def evaluate_thread(thread: EmailThread, now: datetime) -> FollowUpCandidate | dict | None:
    """A FollowUpCandidate, a {"thread_id", "excluded_reason"} dict for review, or None."""
    msgs = thread.messages
    if not msgs:
        return None
    last = msgs[-1]
    if last.direction == "inbound":
        if looks_like_injection(last.body):
            return {"thread_id": thread.id, "subject": thread.subject, "message_id": last.id,
                    "excluded_reason": "Contains instructions aimed at an AI assistant; review it yourself."}
        if RESOLVED.search(last.body) or not REQUEST.search(last.body):
            return None
        # The latest request is everything inbound since the user's last reply.
        since = []
        for m in reversed(msgs):
            if m.direction == "outbound":
                break
            since.append(m)
        asks = [m for m in reversed(since) if REQUEST.search(m.body)]
        deadline = next((d for m in asks if (d := _deadline(m.body))), None)
        who = last.from_name or last.from_address
        if deadline:
            return FollowUpCandidate(
                thread_id=thread.id, subject=thread.subject, rule="explicit_deadline",
                reason=f"{who} asked for something with a deadline ({deadline}) and there is no reply yet.",
                supporting_message_ids=[m.id for m in asks], deadline_text=deadline, confidence="high")
        return FollowUpCandidate(
            thread_id=thread.id, subject=thread.subject, rule="unanswered_request",
            reason=f"{who} asked a question or made a request and there is no reply yet.",
            supporting_message_ids=[m.id for m in asks], confidence="medium")
    if (last.direction == "outbound" and not thread.reply_received_outside_dataset and REQUEST.search(last.body)
            and now - last.sent_at >= timedelta(days=AWAITING_DAYS)):
        days = (now - last.sent_at).days
        return FollowUpCandidate(
            thread_id=thread.id, subject=thread.subject, rule="awaiting_response",
            reason=f"You asked for something {days} days ago and no reply is recorded.",
            supporting_message_ids=[last.id], confidence="medium")
    return None


def candidates(threads: list[EmailThread], start: datetime, end: datetime, now: datetime) -> dict:
    """Candidates whose latest message falls in [start, end]."""
    found, excluded = [], []
    for t in sorted(threads, key=lambda t: t.messages[-1].sent_at if t.messages else start, reverse=True):
        if not t.messages or not (start <= t.messages[-1].sent_at <= end):
            continue
        r = evaluate_thread(t, now)
        if isinstance(r, FollowUpCandidate):
            found.append(r)
        elif isinstance(r, dict):
            excluded.append(r)
    return {"candidates": found, "excluded_for_review": excluded}
