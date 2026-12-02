"""The one clock and time zone shared by the calendar, the website, and the agent tools.

Real time by default. For tests and scripted demos:
  ASSISTANT_NOW=<ISO time> or "dataset"          frozen at that moment
  ASSISTANT_CLOCK_START=<ISO time> or "dataset"  starts there when the server starts, then keeps ticking
Evaluation code passes a ``FixedClock`` explicitly instead of using environment variables.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")
_PROCESS_STARTED = datetime.now(TZ)


def _data_dir() -> Path:
    return Path(os.environ.get("ASSISTANT_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))


def parse_instant(value: str) -> datetime:
    """ISO time -> aware datetime in TZ. Naive values are read as calendar-local time."""
    if value == "dataset":
        value = json.loads((_data_dir() / "emails.json").read_text())["now"]
    dt = datetime.fromisoformat(value)
    return (dt if dt.tzinfo else dt.replace(tzinfo=TZ)).astimezone(TZ)


def now() -> datetime:
    if frozen := os.environ.get("ASSISTANT_NOW"):
        return parse_instant(frozen)
    if start := os.environ.get("ASSISTANT_CLOCK_START"):
        return parse_instant(start) + (datetime.now(TZ) - _PROCESS_STARTED)
    return datetime.now(TZ)


class AppClock:
    def now(self) -> datetime:
        return now()


@dataclass(frozen=True)
class FixedClock:
    at: datetime

    def now(self) -> datetime:
        return self.at.astimezone(TZ)
