"""Loads the simulated data. Ground-truth labels are never loaded here,
so they can't leak into what the website or the AI model sees."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from . import clock
from .calendar_merge import TZ, MergedEvent, merge_calendars

DATA_DIR = Path(os.environ.get("ASSISTANT_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))


def _load(rel: str) -> dict:
    return json.loads((DATA_DIR / rel).read_text())


@lru_cache
def raw_calendars() -> dict[str, list[dict]]:
    out = {}
    for f in sorted((DATA_DIR / "calendars").glob("*.json")):
        d = json.loads(f.read_text())
        out[d["calendar"]] = d["events"]
    return out


def merged_events() -> list[MergedEvent]:
    """All calendars merged, plus meetings Monica approved in the app."""
    from . import state  # local import avoids a cycle
    booked = state.load()["booked"]
    return _merged(json.dumps(booked, sort_keys=True))


@lru_cache(maxsize=8)
def _merged(booked_json: str) -> list[MergedEvent]:
    cals = {k: list(v) for k, v in raw_calendars().items()}
    for b in json.loads(booked_json):
        cals.setdefault(b["calendar"], []).append(b)
    return merge_calendars(cals)


EMAIL_SOURCE = os.environ.get("ASSISTANT_EMAIL_SOURCE", "file")  # "file" or "gmail"
GMAIL_REFRESH_SECONDS = 120
_gmail_lock = threading.Lock()
_gmail = {"at": 0.0, "emails": []}


def emails() -> list[dict]:
    return _gmail_emails() if EMAIL_SOURCE == "gmail" else _file_emails()


@lru_cache
def _file_emails() -> list[dict]:
    return _load("emails.json")["emails"]


def _gmail_emails() -> list[dict]:
    """The Gmail inboxes (Monica's simulated ones, or GMAIL_ADDRESSES), checked at most every
    GMAIL_REFRESH_SECONDS. If Gmail can't be reached, keeps showing the last emails it got."""
    from . import gmail_inbox
    with _gmail_lock:
        if not _gmail["at"] or time.monotonic() - _gmail["at"] >= GMAIL_REFRESH_SECONDS:
            try:
                _gmail["emails"] = gmail_inbox.fetch()
            except Exception as err:  # network, login, or IMAP errors
                print(f"Gmail fetch failed, keeping {len(_gmail['emails'])} cached emails: {err}")
            _gmail["at"] = time.monotonic()
        return _gmail["emails"]


def email(email_id: str) -> dict | None:
    return next((e for e in emails() if e["id"] == email_id), None)


def sent() -> list[dict]:
    """Emails Monica sent, from the simulated dataset. Gmail's sent mail is never read, so with
    GMAIL_ADDRESSES (someone's own account) there is no sent mail rather than the persona's."""
    if EMAIL_SOURCE == "gmail" and os.environ.get("GMAIL_ADDRESSES"):
        return []
    return _file_sent()


@lru_cache
def _file_sent() -> list[dict]:
    return _load("sent.json")["sent"]


def now() -> datetime:
    """The one 'current time' for the whole app, in the calendar's time zone (see assistant/clock.py)."""
    return clock.now()


def data_range() -> tuple[date, date]:
    """First and last dates that have simulated events."""
    events = merged_events()
    return min(e.start for e in events).astimezone(TZ).date(), max(e.start for e in events).astimezone(TZ).date()
