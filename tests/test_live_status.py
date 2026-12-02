"""Today / In progress / Up next follow the clock, using full timestamps in the calendar's time zone."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from assistant import clock, data_store
from assistant.app import app
from assistant.calendar_merge import TZ, day_view, merge_calendars

NOV9 = date(2026, 11, 9)


def at(hour, minute=0, second=0, day=9):
    return datetime(2026, 11, day, hour, minute, second, tzinfo=TZ)


def statuses(view):
    return {e["title"]: e["status"] for e in view["events"]}


def nov9(now):
    return day_view(data_store.merged_events(), NOV9, now=now)


def test_example_midday_devon_is_up_next():
    v = nov9(at(12, 6))
    assert statuses(v) == {"Session: Ava": "ended", "Session: Ben": "ended",
                           "Session: Carla": "ended", "Session: Devon": "up_next"}
    assert v["next_event"]["title"] == "Session: Devon" and v["in_progress"] == []
    assert v["refresh_at"] == at(15).isoformat()


@pytest.mark.parametrize("now,expected", [
    (at(8, 59, 59), {"Session: Ava": "up_next", "Session: Ben": "upcoming"}),
    (at(9), {"Session: Ava": "in_progress", "Session: Ben": "up_next"}),
    (at(9, 49, 59), {"Session: Ava": "in_progress", "Session: Ben": "up_next"}),
    (at(9, 50), {"Session: Ava": "ended", "Session: Ben": "up_next"}),
    (at(15), {"Session: Carla": "ended", "Session: Devon": "in_progress"}),
    (at(15, 50), {"Session: Carla": "ended", "Session: Devon": "ended"}),
])
def test_start_and_end_boundaries(now, expected):
    got = statuses(nov9(now))
    assert {k: got[k] for k in expected} == expected


def test_no_more_events_today_never_picks_a_past_event():
    v = nov9(at(15, 50))
    assert v["is_today"] and v["events"]
    assert v["next_event"] is None and v["up_next"] == [] and v["in_progress"] == []
    assert v["refresh_at"] == datetime(2026, 11, 10, 0, 0, tzinfo=TZ).isoformat()  # next change is midnight


def test_other_days_have_no_live_status():
    for day in (date(2026, 11, 8), date(2026, 11, 10)):
        v = day_view(data_store.merged_events(), day, now=at(12))
        assert not v["is_today"] and v["next_event"] is None
        assert all(e["status"] is None for e in v["events"])


def _events(*specs):
    return merge_calendars({"book": [{"id": f"e{i}", "title": t, "start": s, "end": e} for i, (t, s, e) in enumerate(specs)]})


def test_tied_start_times_are_all_up_next_in_a_stable_order():
    events = _events(("Zoom call", "2026-11-09T14:00:00-05:00", "2026-11-09T14:30:00-05:00"),
                     ("Author call", "2026-11-09T14:00:00-05:00", "2026-11-09T15:00:00-05:00"),
                     ("Later", "2026-11-09T16:00:00-05:00", "2026-11-09T16:30:00-05:00"))
    v = day_view(events, NOV9, now=at(13))
    assert [e["title"] for e in v["up_next"]] == ["Author call", "Zoom call"]
    assert v["next_event"]["title"] == "Author call"
    assert statuses(v)["Later"] == "upcoming"


def test_midnight_rollover():
    events = data_store.merged_events()
    before = at(23, 59, 59)
    assert day_view(events, NOV9, now=before)["is_today"]
    assert not day_view(events, date(2026, 11, 10), now=before)["is_today"]
    after = datetime(2026, 11, 10, 0, 0, tzinfo=TZ)
    v = day_view(events, date(2026, 11, 10), now=after)
    assert v["is_today"] and v["up_next"] and v["up_next"][0]["start"].startswith("2026-11-10T")


def test_event_spanning_midnight_is_in_progress_the_next_day():
    events = _events(("Late edit", "2026-11-09T23:30:00-05:00", "2026-11-10T00:30:00-05:00"))
    v = day_view(events, date(2026, 11, 10), now=datetime(2026, 11, 10, 0, 10, tzinfo=TZ))
    assert statuses(v) == {"Late edit": "in_progress"} and v["next_event"] is None


def test_times_in_other_zones_are_compared_as_instants():
    # 20:00 UTC is 3:00 PM in New York, when Devon's session starts.
    assert statuses(nov9(datetime(2026, 11, 9, 20, 0, tzinfo=timezone.utc)))["Session: Devon"] == "in_progress"
    # 04:30 UTC on Nov 10 is still 11:30 PM on Nov 9 in the calendar's time zone.
    late = datetime(2026, 11, 10, 4, 30, tzinfo=timezone.utc)
    assert day_view(data_store.merged_events(), NOV9, now=late)["is_today"]
    # An event stored in UTC is compared on its real instant, not its displayed clock time.
    events = _events(("UTC call", "2026-11-09T19:00:00+00:00", "2026-11-09T19:30:00+00:00"))  # 2:00 PM New York
    assert statuses(day_view(events, NOV9, now=at(13, 59)))["UTC call"] == "up_next"
    assert statuses(day_view(events, NOV9, now=at(14)))["UTC call"] == "in_progress"


def test_midnight_across_daylight_saving_change():
    # Clocks fall back on Nov 1, 2026; the next local midnight is still the next calendar day.
    v = day_view([], date(2026, 10, 31), now=datetime(2026, 10, 31, 23, 0, tzinfo=TZ))
    assert v["refresh_at"] == "2026-11-01T00:00:00-04:00"


# ---------------------------------------------------------------- shared clock + API agreement
def test_clock_is_real_time_in_calendar_zone_unless_overridden(monkeypatch):
    monkeypatch.delenv("ASSISTANT_NOW", raising=False)
    monkeypatch.delenv("ASSISTANT_CLOCK_START", raising=False)
    now = data_store.now()
    assert now.tzinfo.key == "America/New_York"
    assert abs(now - datetime.now(timezone.utc)) < timedelta(seconds=5)
    monkeypatch.setenv("ASSISTANT_NOW", "2026-11-09T17:06:00Z")
    assert data_store.now() == at(12, 6)
    monkeypatch.setenv("ASSISTANT_NOW", "2026-11-09T12:06:00")  # no offset: calendar time zone
    assert data_store.now() == at(12, 6)


def test_ticking_clock_starts_at_the_given_time(monkeypatch):
    monkeypatch.delenv("ASSISTANT_NOW", raising=False)
    monkeypatch.setenv("ASSISTANT_CLOCK_START", "2026-11-09T14:59:00-05:00")
    elapsed = datetime.now(TZ) - clock._PROCESS_STARTED
    assert abs(data_store.now() - (at(14, 59) + elapsed)) < timedelta(seconds=5)


@pytest.mark.parametrize("now,next_title,in_progress", [
    ("2026-11-09T12:06:00-05:00", "Session: Devon", []),
    ("2026-11-09T15:00:00-05:00", None, ["Session: Devon"]),
    ("2026-11-09T15:50:00-05:00", None, []),
])
def test_briefing_and_day_view_agree(monkeypatch, now, next_title, in_progress):
    monkeypatch.setenv("ASSISTANT_NOW", now)
    api = TestClient(app)
    health, b = api.get("/api/health").json(), api.get("/api/briefing").json()
    day = api.get("/api/calendar/day").json()  # no date: today on the shared clock
    assert health["time_zone"] == "America/New_York" and health["now"][:10] == day["date"] == "2026-11-09"
    assert (b["next_event"] or {}).get("title") == (day["next_event"] or {}).get("title") == next_title
    assert [e["title"] for e in b["in_progress"]] == [e["title"] for e in day["in_progress"]] == in_progress
    assert b["refresh_at"] == day["refresh_at"]


def test_greeting_follows_time_of_day(monkeypatch):
    api = TestClient(app)
    for now, greeting in [("08:00", "Good morning"), ("12:06", "Good afternoon"), ("18:30", "Good evening")]:
        monkeypatch.setenv("ASSISTANT_NOW", f"2026-11-09T{now}:00-05:00")
        assert api.get("/api/briefing").json()["greeting"] == greeting


def test_health_reports_simulated_data_range():
    r = TestClient(app).get("/api/health").json()["data_range"]
    assert r == {"start": "2026-11-09", "end": "2026-12-04"}  # first and last days with simulated events
