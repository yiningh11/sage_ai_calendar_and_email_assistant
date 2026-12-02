"""AI features tested with a fake Claude client (no API key, no cost).

Checks the two scope guarantees that don't depend on model quality:
  1. 100% of actions require approval: nothing is sent or booked until /approve.
  2. Planted identifiers never appear in anything sent to the model.
"""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from assistant import llm, state
from assistant.app import app

ROOT = Path(__file__).resolve().parent.parent
IDENTIFIERS = json.loads((ROOT / "data/ground_truth/identifiers.json").read_text())


class FakeClient:
    """Records every request; answers with plausible JSON for each schema."""

    def __init__(self, script=None):
        self.requests = []
        self.script = list(script or [])
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.requests.append(kw)
        usage = NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        if self.script:
            content, stop = self.script.pop(0)
            return NS(content=content, stop_reason=stop, usage=usage)
        props = kw["output_config"]["format"]["schema"]["properties"]
        if "category" in props:
            out = {"category": "reply_needed", "urgent": False, "reason": "Asks you a question."}
        elif "main_request" in props:
            out = {"main_request": "Approve the copy.", "deadline": "Friday", "already_agreed": [],
                   "suggested_next_step": "Reply."}
        elif "is_meeting_request" in props:
            out = {"is_meeting_request": True, "title": "Call with Priya", "with_whom": "Priya",
                   "duration_minutes": 45, "calendar": "book", "specific_times": [],
                   "candidate_dates": ["2026-11-16", "2026-11-17"], "earliest_hour": 13, "latest_hour": 17}
        elif "picks" in props:  # slot 9999 doesn't exist and must be ignored
            out = {"picks": [{"slot": 0, "why": "Earliest free time on a day they asked for."},
                             {"slot": 9999, "why": "Not a real slot."}]}
        elif "follow_up_actions" in props:
            out = {"summary": "Talk about launch.", "follow_up_actions": ["Confirm the launch date."]}
        else:
            out = {"subject": "Re: hello", "body": "Hi, thanks! I'll call you at [PHONE_1].\n\nMonica"}
        return NS(content=[NS(type="text", text=json.dumps(out))], stop_reason="end_turn", usage=usage)


@pytest.fixture
def fake():
    state.reset()
    f = FakeClient()
    llm.set_client(f)
    yield f
    llm.set_client(None)
    state.reset()


@pytest.fixture
def api():
    return TestClient(app)


def _sent_text(fake) -> str:
    return json.dumps([{k: r.get(k) for k in ("system", "messages")} for r in fake.requests], default=str)


def test_no_planted_identifier_reaches_the_model(fake, api):
    for eid in IDENTIFIERS:
        api.post(f"/api/emails/{eid}/triage")
        api.post(f"/api/emails/{eid}/summary")
        api.post(f"/api/emails/{eid}/draft", json={})
    sent = _sent_text(fake)
    leaked = [i["value"] for items in IDENTIFIERS.values() for i in items if i["value"] in sent]
    assert leaked == []


def test_draft_is_not_sent_until_approved(fake, api):
    eid = next(k for k, v in IDENTIFIERS.items() if any(i["type"] == "phone" for i in v))
    a = api.post(f"/api/emails/{eid}/draft", json={"tone": "shorter"}).json()
    assert a["status"] == "pending_approval"
    assert api.get("/api/outbox").json()["outbox"] == []
    # placeholders are restored for Monica, so she sees the real phone number
    assert "[PHONE_1]" not in a["payload"]["body"]
    api.patch(f"/api/actions/{a['id']}", json={"body": "Edited by Monica"})
    done = api.post(f"/api/actions/{a['id']}/approve").json()
    assert done["status"] == "approved"
    out = api.get("/api/outbox").json()["outbox"]
    assert len(out) == 1 and out[0]["body"] == "Edited by Monica"
    # approving twice is refused
    assert api.post(f"/api/actions/{a['id']}/approve").status_code == 409


def test_rejected_action_never_executes(fake, api):
    a = api.post("/api/emails/e001/draft", json={}).json()
    api.post(f"/api/actions/{a['id']}/reject")
    assert api.post(f"/api/actions/{a['id']}/approve").status_code == 409
    assert api.get("/api/outbox").json()["outbox"] == []


def test_meeting_is_booked_only_after_approval_and_only_in_free_time(fake, api):
    before = len(api.get("/api/calendar/events").json()["events"])
    res = api.post("/api/emails/e001/schedule").json()
    a = res["action"]
    assert a["status"] == "pending_approval" and a["payload"]["options"]
    assert len(api.get("/api/calendar/events").json()["events"]) == before
    for o in a["payload"]["options"]:  # every suggestion is genuinely free
        day = api.get(f"/api/calendar/day?date={o['start'][:10]}").json()
        assert all(not (e["start"] < o["end"] and e["end"] > o["start"]) for e in day["events"])
    api.post(f"/api/actions/{a['id']}/approve", json={"choice": 0})
    assert len(api.get("/api/calendar/events").json()["events"]) == before + 1


def test_ai_backup_times_come_only_from_checked_free_slots(fake, api):
    """Claude picks backups by slot number from a list of free times; a made-up slot is dropped."""
    a = api.post("/api/emails/e001/schedule").json()["action"]
    opts = a["payload"]["options"]
    assert [o["why"] for o in opts] == ["Earliest free time on a day they asked for."]
    asked = fake.requests[-1]["messages"][0]["content"]
    assert "Free slots:\n0: " in asked and opts[0]["start"][:10] in ("2026-11-16", "2026-11-17")


def test_scheduling_falls_back_to_plain_code_if_backup_answer_is_malformed(fake, api, monkeypatch):
    from assistant import features
    monkeypatch.setattr(features, "BACKUP_SCHEMA", features._obj({"oops": {"type": "string"}}))
    opts = api.post("/api/emails/e001/schedule").json()["action"]["payload"]["options"]
    assert opts and all(o["why"] == "You're free then." for o in opts)


def test_chat_cannot_book_or_send(fake, api):
    tool = NS(type="tool_use", id="tu1", name="propose_meeting",
              input={"title": "Writing time", "date": "2026-11-10", "start_time": "11:00", "minutes": 30,
                     "calendar": "book", "attendees": []})
    fake.script = [([tool], "tool_use"), ([NS(type="text", text="I can't book that.")], "end_turn")]
    r = api.post("/api/chat", json={"message": "Book 30 minutes tomorrow morning", "history": []}).json()
    assert r["proposed_actions"] == []
    assert "unknown_tool" in json.dumps(fake.requests[1]["messages"], default=str)
    assert "Writing time" not in json.dumps(api.get("/api/calendar/day?date=2026-11-10").json())
    offered = {t["name"] for t in fake.requests[0]["tools"]}
    assert not offered & {"approve", "send_email", "book_meeting", "propose_meeting", "delete_event"}


def test_chat_draft_waits_for_approval(fake, api):
    tool = NS(type="tool_use", id="tu1", name="prepare_reply_draft",
              input={"thread_id": "t-e001", "instructions": "Say thanks and that I'll reply on Friday."})
    draft_json = json.dumps({"subject": "Re: hello", "body": "Thanks! I'll reply on Friday.\n\nMonica"})
    fake.script = [([tool], "tool_use"), ([NS(type="text", text=draft_json)], "end_turn"),
                   ([NS(type="text", text="Your draft is waiting for your review [[t-e001]].")], "end_turn")]
    r = api.post("/api/chat", json={"message": "Draft a reply to that email", "history": []}).json()
    assert [a["status"] for a in r["proposed_actions"]] == ["pending_approval"]
    assert r["citations"][0]["id"] == "t-e001" and r["reply"].endswith("[1].")
    assert api.get("/api/outbox").json()["outbox"] == []


def test_refusal_and_missing_key_are_friendly(api):
    llm.set_client(None)
    assert api.post("/api/emails/e001/summary").status_code == 503
    f = FakeClient(script=[([], "refusal")])
    llm.set_client(f)
    try:
        r = api.post("/api/emails/e002/draft", json={})
        assert r.status_code == 422 and "handle it directly" in r.json()["message"]
    finally:
        llm.set_client(None)


def test_requests_use_sonnet_with_fallback(fake, api):
    api.post("/api/emails/e003/triage")
    req = fake.requests[0]
    assert req["model"] == "claude-sonnet-5-5"
    assert req["fallbacks"] == "default" and "tool_choice" not in req


PHOTO = "data:image/png;base64,iVBORw0KGgo="


def _reads(out: dict) -> list:
    return [([NS(type="text", text=json.dumps(out))], "end_turn")]


def test_photo_that_is_not_a_schedule_creates_nothing(fake, api):
    fake.script = _reads({"is_schedule": False, "blocks": []})
    r = api.post("/api/schedule-photo", json={"image": PHOTO}).json()
    assert r["is_schedule"] is False and "doesn't look like a schedule" in r["message"]
    assert api.get("/api/actions").json()["actions"] == []


def test_paper_schedule_needs_approval_and_misreads_are_fixed_by_hand(fake, api):
    """Readable times are proposed; a misread one is flagged, refused at approval, and fixed by hand."""
    fake.script = _reads({"is_schedule": True, "blocks": [
        {"date": "2026-11-18", "start": "07:00", "end": "07:45", "calendar": "book", "unclear": False},
        {"date": "2026-11-18", "start": "16:00", "end": "15:00", "calendar": "podcast", "unclear": False},
        {"date": None, "start": "08:00", "end": None, "calendar": "book", "unclear": True}]})
    a = api.post("/api/schedule-photo", json={"image": PHOTO}).json()["action"]
    assert a["type"] == "block_time" and a["status"] == "pending_approval"
    assert [b["check"] for b in a["payload"]["blocks"]] == [False, True, True]

    # Only an image and the times-only instruction went to the model.
    content = fake.requests[0]["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/png"
    assert "Never copy names" in content[1]["text"]

    day = lambda: api.get("/api/calendar/day?date=2026-11-18").json()["events"]
    before = len(day())
    r = api.post(f"/api/actions/{a['id']}/approve")
    assert r.status_code == 409 and r.json()["detail"].startswith("Time 2:")
    assert len(day()) == before

    blocks = a["payload"]["blocks"]
    blocks[1].update(start="15:00", end="16:00")   # Monica corrects it
    blocks[2]["keep"] = False                      # and skips the one she can't use
    api.patch(f"/api/actions/{a['id']}", json={"blocks": blocks})
    assert api.post(f"/api/actions/{a['id']}/approve").json()["status"] == "approved"
    added = [e for e in day() if e["title"] == "Import from uploaded photo"]
    assert [(e["start"][11:16], e["calendars"]) for e in added] == [("07:00", ["book"]), ("15:00", ["podcast"])]


def test_paper_schedule_rejects_unknown_calendar_and_empty_approval(fake, api):
    fake.script = _reads({"is_schedule": True, "blocks": []})
    a = api.post("/api/schedule-photo", json={"image": PHOTO}).json()["action"]
    assert api.post(f"/api/actions/{a['id']}/approve").json()["detail"].startswith("Add at least one time")
    api.patch(f"/api/actions/{a['id']}", json={"blocks": [
        {"date": "2026-11-18", "start": "07:00", "end": "08:00", "calendar": "someone_else"}]})
    assert api.post(f"/api/actions/{a['id']}/approve").json()["detail"] == "Time 1: pick a calendar."


def test_photo_upload_must_be_an_image(fake, api):
    assert api.post("/api/schedule-photo", json={"image": "data:text/html;base64,PGI+"}).status_code == 400
    assert api.post("/api/schedule-photo", json={"image": "not a data url"}).status_code == 400
    assert fake.requests == []
