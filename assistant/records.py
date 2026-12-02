"""Scoped access to calendar and email records.

Two datasets share this shape:
  * ``demo_records()``  the app's inbox and calendars: data/emails.json (or Gmail when
                        ASSISTANT_EMAIL_SOURCE=gmail) and the simulated data/calendars/
  * ``eval_records()``  the separate, fixed-date synthetic evaluation fixture (data/eval/)

Authorization lives in ``OwnerScope``: a record is visible only if it belongs to the user the
*server* says is signed in. The model never supplies or sees an identity.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from .calendar_merge import MergedEvent, merge_calendars
from .clock import parse_instant
from .schemas import EmailMessage, EmailThread

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "data" / "eval"
DEMO_USER_ID = os.environ.get("ASSISTANT_USER_ID", "demo-user")


@dataclass(frozen=True)
class OwnerScope:
    """The only production scope: records owned by one server-identified user."""
    user_id: str

    def allows(self, owner: str) -> bool:
        return owner == self.user_id


@dataclass(frozen=True)
class Records:
    dataset_id: str
    synthetic_eval: bool          # True only for the data/eval fixture
    user_address: str
    events: tuple[MergedEvent, ...]
    threads: dict[str, EmailThread]

    def message(self, message_id: str) -> EmailMessage | None:
        for t in self.threads.values():
            for m in t.messages:
                if m.id == message_id:
                    return m
        return None


# ------------------------------------------------------------------ demo data
def demo_records() -> Records:
    from . import data_store as ds

    user = DEMO_USER_ID
    events = tuple(replace(e, owner=user) for e in ds.merged_events())
    emails = ds.emails()
    address = emails[0]["to"] if emails else "user@example.com"
    # Keyed on the email IDs so a Gmail refresh (ASSISTANT_EMAIL_SOURCE=gmail) reaches the agent too.
    return Records("demo", False, address, events, _demo_threads(user, address, tuple(e["id"] for e in emails)))


@lru_cache(maxsize=2)
def _demo_threads(user: str, address: str, email_ids: tuple[str, ...]) -> dict[str, EmailThread]:
    from . import data_store as ds

    threads: dict[str, EmailThread] = {}
    wanted = set(email_ids)
    for e in (e for e in ds.emails() if e["id"] in wanted):
        tid = f"t-{e['id']}"
        msgs = []
        for i, h in enumerate(e.get("history", []), 1):
            out = h["from"] == address
            msgs.append(EmailMessage(
                id=f"{e['id']}.h{i}", thread_id=tid, owner=user, direction="outbound" if out else "inbound",
                from_name="You" if out else e["from_name"], from_address=h["from"],
                to=[e["from_email"]] if out else [address], subject=e["subject"],
                sent_at=parse_instant(h["date"]), body=h["body"]))
        msgs.append(EmailMessage(
            id=e["id"], thread_id=tid, owner=user, direction="inbound", from_name=e["from_name"],
            from_address=e["from_email"], to=[e["to"]], subject=e["subject"],
            sent_at=parse_instant(e["received_at"]), body=e["body"]))
        msgs.sort(key=lambda m: m.sent_at)
        threads[tid] = EmailThread(id=tid, owner=user, subject=e["subject"], messages=msgs)
    for s in ds.sent():
        tid = f"t-{s['id']}"
        threads[tid] = EmailThread(
            id=tid, owner=user, subject=s["subject"], reply_received_outside_dataset=s["replied"],
            messages=[EmailMessage(id=s["id"], thread_id=tid, owner=user, direction="outbound", from_name="You",
                                   from_address=address, to=[s["to"]], subject=s["subject"],
                                   sent_at=parse_instant(s["sent_at"]), body=s["body"])])
    return threads


# ------------------------------------------------------------------ evaluation fixture
def eval_records(directory: Path = EVAL_DIR) -> Records:
    return _eval_records(str(directory))


@lru_cache(maxsize=2)
def _eval_records(directory: str) -> Records:
    d = Path(directory)
    raw = json.loads((d / "calendars.json").read_text())
    mail = json.loads((d / "mail.json").read_text())
    events = tuple(merge_calendars(raw["calendars"]))
    threads = {t["id"]: EmailThread.model_validate(t | {"messages": dedupe_messages(t["messages"])})
               for t in mail["threads"]}
    return Records(raw["dataset_id"], True, mail["user_address"], events, threads)


def dedupe_messages(messages: list[dict]) -> list[dict]:
    """Drop repeat deliveries of the same message (same internet_message_id); the first copy wins."""
    seen, out = set(), []
    for m in messages:
        key = m.get("internet_message_id") or m["id"]
        if key not in seen:
            seen.add(key)
            out.append(m)
    return out


def eval_manifest(directory: Path = EVAL_DIR) -> dict:
    return json.loads((directory / "manifest.json").read_text())
