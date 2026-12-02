"""ASSISTANT_EMAIL_SOURCE=gmail with a fake Gmail fetch (no network, no account, no API key):
live mail flows through the same privacy filter, approval queue, and agent records as the
dataset, and nothing derived from it is written to the git-tracked cache."""
import json

import pytest
from fastapi.testclient import TestClient

from assistant import data_store as ds
from assistant import gmail_inbox, llm, state
from assistant.agent import _openable
from assistant.app import app
from assistant.records import demo_records
from test_ai_offline import FakeClient


def _live(uid: str, body: str) -> dict:
    return {"id": f"g{uid}", "from_name": "Ava Lin", "from_email": "ava@example.org", "to": "me@example.org",
            "mailbox": "thriveworks", "subject": f"Coffee {uid}", "received_at": "2026-11-09T09:00:00-05:00",
            "body": body, "history": [], "message_id": f"<{uid}@example.org>"}


@pytest.fixture
def gmail(monkeypatch, tmp_path):
    inbox = [_live("12", "Can we meet Tuesday afternoon? Call me at 412-555-0188.")]
    monkeypatch.setenv("ASSISTANT_EMAIL_SOURCE", "gmail")
    monkeypatch.setattr(ds, "EMAIL_SOURCE", "gmail")
    monkeypatch.setattr(state, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(gmail_inbox, "fetch", lambda: list(inbox))
    monkeypatch.setitem(ds._gmail, "at", 0.0)
    monkeypatch.setitem(ds._gmail, "emails", [])
    fake = FakeClient()
    llm.set_client(fake)
    yield inbox, fake
    llm.set_client(None)


def test_live_gmail_mail_uses_the_privacy_filter_and_the_approval_queue(gmail):
    _, fake = gmail
    api = TestClient(app)
    assert api.get("/api/health").json()["email_source"] == "gmail"
    assert [e["id"] for e in api.get("/api/emails").json()["emails"]] == ["g12"]

    api.post("/api/emails/g12/triage")
    assert "412-555-0188" not in json.dumps([r["messages"] for r in fake.requests], default=str)

    before = len(api.get("/api/calendar/events").json()["events"])
    a = api.post("/api/emails/g12/schedule").json()["action"]
    assert a["status"] == "pending_approval"
    assert len(api.get("/api/calendar/events").json()["events"]) == before


def test_results_about_gmail_mail_stay_out_of_the_tracked_cache(gmail):
    TestClient(app).post("/api/emails/g12/triage")
    assert "g12" in json.loads((state.STATE_DIR / "gmail_cache" / "triage.json").read_text())
    tracked = state.CACHE_DIR / "triage.json"
    assert not tracked.exists() or "g12" not in json.loads(tracked.read_text())
    assert "g12" in state.cache_get("triage")


def test_ask_sage_sees_gmail_refreshes_and_can_open_live_emails(gmail):
    inbox, _ = gmail
    assert "t-g12" in demo_records().threads
    inbox.append(_live("13", "Running late."))
    ds._gmail["at"] = 0.0  # next read refreshes, as after GMAIL_REFRESH_SECONDS
    assert {"t-g12", "t-g13"} <= set(demo_records().threads)
    assert _openable("g13") == "g13" and _openable("e001.h1") == "e001" and _openable("th-001") is None


def test_own_gmail_account_does_not_show_the_personas_sent_mail(gmail, monkeypatch):
    assert ds.sent()  # simulated @jerem.it.com inboxes keep the matching simulated sent mail
    monkeypatch.setenv("GMAIL_ADDRESSES", "me@example.org=thriveworks")
    assert ds.sent() == []
    assert TestClient(app).get("/api/followups").json()["waiting_for_response"] == []


def test_gmail_outage_keeps_the_app_running(monkeypatch):
    def down():
        raise OSError("network unreachable")
    monkeypatch.setattr(ds, "EMAIL_SOURCE", "gmail")
    monkeypatch.setattr(gmail_inbox, "fetch", down)
    monkeypatch.setitem(ds._gmail, "at", 0.0)
    monkeypatch.setitem(ds._gmail, "emails", [])
    api = TestClient(app)
    assert api.get("/api/emails").json()["emails"] == []
    assert api.get("/api/health").status_code == 200
    assert api.get("/api/calendar/day").status_code == 200
