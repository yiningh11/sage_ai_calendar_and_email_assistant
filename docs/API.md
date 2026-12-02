# Assistant API: contract for the website team

Base URL: the same site that serves the web pages, so call paths like `fetch('/api/calendar/day')`.
Interactive docs with a "Try it" button: `/docs` on the running server.

All times are ISO 8601 with offset (`2026-11-10T09:00:00-05:00`); all-day items use plain dates.
"Now" is the real current time in the calendar's time zone, **America/New_York** (see `/api/health` → `now`, `time_zone`).
The simulated calendars only have events from Nov 9 to Dec 4, 2026 (`/api/health` → `data_range`).
To test a specific moment, start the server with `ASSISTANT_NOW=2026-11-09T12:06:00-05:00` (frozen) or
`ASSISTANT_CLOCK_START=2026-11-09T14:59:00-05:00` (starts there, then keeps ticking). Either accepts `dataset` for the dataset's own date (Nov 9, 8:00am).

`/api/calendar/day` gives each event a `status` only when the date is today: `ended`, `in_progress` (start ≤ now < end),
`up_next` (every event sharing the earliest start still to come), or `upcoming`; other dates get `null`.
It also returns `is_today`, `up_next`, `in_progress`, and `refresh_at` (the next moment a status changes: an event start/end or midnight).
`/api/briefing` returns the same `up_next`, `in_progress`, `refresh_at`, plus `greeting`, so the summary always matches the agenda.

Email IDs are `e001`… for the simulated dataset (also when the connected account's own simulated drafts are read back from Gmail) and `g<uid>` for other
Gmail messages when the server runs with `ASSISTANT_EMAIL_SOURCE=gmail` ([SETUP.md](SETUP.md#reading-email-from-gmail-optional)).

**AI** = calls Claude (needs `ANTHROPIC_API_KEY` on the server; costs a little per call).
Without a key, AI endpoints return **503** `{"error": "ai_unavailable", "message": "..."}`.
If Claude declines a request: **422** `{"error": "ai_refused", "message": "..."}`. Show `message` to the user.

## Endpoints

| Method | Path | AI? | Purpose |
|---|---|---|---|
| GET | `/api/health` | | `now`, `assistant_name`, `ai_available`, `model`, `email_source` (`file` or `gmail`) |
| GET | `/api/usage` | | Estimated API spend so far, by feature |
| POST | `/api/demo/reset` | | Clear approvals/bookings/follow-up status before a demo |
| GET | `/api/briefing` | | Daily briefing text + counts (plain code, free) |
| GET | `/api/calendar/day?date=` | | Today's schedule: events, next, free gaps, overlaps |
| GET | `/api/calendar/events?start=&end=` | | Merged events (default 4 weeks) |
| GET | `/api/calendar/conflicts` | | Upcoming overlaps |
| GET | `/api/calendar/free-slots?date=&minutes=` | | Open times on a day |
| GET | `/api/meetings/{event_id}/prep` | AI | Related emails + summary + `follow_up_actions` (short action sentences; cached after first call) |
| GET | `/api/emails?category=` | | Inbox with saved `triage`; category = reply_needed / scheduling / fyi / urgent |
| GET | `/api/emails/{id}` | | One email + `history` + `triage` |
| GET | `/api/emails/{id}/privacy` | | Exactly what the AI receives + `hidden_count` |
| POST | `/api/triage/run` | AI | Sort all unsorted emails (body `{"fresh": true}` to redo all) |
| POST | `/api/emails/{id}/triage` | AI | Sort one email |
| POST | `/api/emails/{id}/summary` | AI | `main_request`, `deadline`, `already_agreed[]`, `suggested_next_step` |
| POST | `/api/emails/{id}/draft` | AI | Creates a pending `send_email` action. Body: `{"tone": "shorter"\|"friendlier"\|"formal", "instructions": "...", "previous_action_id": "act-..."}` |
| POST | `/api/emails/{id}/schedule` | AI | Creates a pending `book_meeting` action with up to 3 free `options`: times the sender offered that are free, then backups Claude picks from a numbered list of free slots the code already checked (each with a short `why`). If the AI is unavailable or its answer is malformed, plain-code free times are used |
| POST | `/api/schedule-photo` | AI | `{"image": "data:image/jpeg;base64,..."}` (JPEG/PNG/WebP/GIF, the website shrinks it first). Not a schedule: `{"is_schedule": false, "message": "..."}`. Otherwise creates a pending `block_time` action with the busy times read from the page (dates and times only; `check: true` = unsure or misread, fix by hand). The photo is not redacted and not stored |
| GET | `/api/actions?status=` | | Approval queue (default `pending_approval`; `all` for everything) |
| PATCH | `/api/actions/{id}` | | The user edits a draft: `{"subject": "...", "body": "..."}`, or a `block_time` action's `{"blocks": [...]}` |
| POST | `/api/actions/{id}/approve` | | **The only way anything happens.** `{"choice": 0}` picks a meeting option |
| POST | `/api/actions/{id}/reject` | | Discard |
| GET | `/api/outbox` | | Approved emails (simulated; nothing leaves the server) |
| GET | `/api/followups` | | `need_to_reply[]` and `waiting_for_response[]` |
| POST | `/api/followups/{id}/done` | | Mark done |
| POST | `/api/followups/{id}/snooze` | | `{"days": 1}` |
| GET | `/api/sources` | | The single source-color mapping: `{"sources": {key: {label, color, color_dark}}, "calendars": [keys]}` |
| POST | `/api/chat` | AI | Ask Sage (agent with tools). `{"message": "..." (1-2000 chars), "history": [{"role": "user"\|"assistant", "content": "..."}] (max 40)}`. See **Chat answer** below |

## Shapes

### Event
```json
{"id": "m-book_bo-004+podcast_po-005", "title": "Book launch planning",
 "start": "2026-11-17T17:30:00-05:00", "end": "2026-11-17T18:30:00-05:00", "all_day": false,
 "calendars": ["book", "podcast"], "source_ids": ["book/bo-004", "podcast/po-005"],
 "location": "", "attendees": ["Priya", "Marcus"], "description": ""}
```
More than one entry in `calendars` = the same meeting was on several calendars; show one card with both labels.

### Triage
```json
{"category": "reply_needed", "urgent": true, "reason": "Priya needs your approval on the cover copy by Friday."}
```

### Action (approval queue)
```json
{"id": "act-1a2b3c4d", "type": "send_email", "status": "pending_approval",
 "summary": "Reply to Priya: Back-cover copy: approval needed",
 "payload": {"email_id": "e042", "to": "priya@...", "subject": "Re: ...", "body": "Hi Priya, ..."}}
```
```json
{"id": "act-5e6f7a8b", "type": "book_meeting", "status": "pending_approval", "summary": "Book: Copyedit call",
 "payload": {"title": "Copyedit call", "calendar": "book", "minutes": 45, "attendees": ["Priya"],
             "options": [{"start": "...", "end": "...", "why": "You're free then."}]}}
```
```json
{"id": "act-9c0d1e2f", "type": "block_time", "status": "pending_approval",
 "summary": "Add 2 busy time(s) from your paper schedule",
 "payload": {"calendars": ["book", "podcast", "thriveworks"],
             "blocks": [{"date": "2026-12-03", "start": "07:00", "end": "07:45", "calendar": "book", "check": false},
                        {"date": "2026-12-03", "start": "16:00", "end": "15:00", "calendar": "podcast", "check": true}]}}
```
Approving a `block_time` adds each block (except `"keep": false`) as an event titled "Import from uploaded photo". It is refused with a 409 that
names the block (e.g. `Time 2: the end must be after the start.`) if any kept block is missing a value, ends before
it starts, is longer than 12 hours, or has an unknown calendar.
`status` becomes `approved` or `rejected`. Approving twice returns 409.

### Chat answer
```json
{"status": "ok", "reply": "Your garden board call overlaps the draft review [1].",
 "citations": [{"kind": "event", "id": "m-...", "title": "Garden board call", "start": "...", "date": "2026-11-30",
                "sources": ["book"]},
               {"kind": "email", "id": "e001", "title": "...", "from_name": "Priya", "sent_at": "...", "open_email_id": "e001"},
               {"kind": "thread", "id": "t-s003", "title": "...", "open_email_id": null}],
 "unverified_citations": [], "warnings": [], "tools_used": ["get_calendar_events", "find_calendar_conflicts"],
 "skill": "daily_briefing@1", "proposed_actions": [Action], "trace_id": "tr-..."}
```
`[n]` in `reply` is `citations[n-1]`. Every citation was returned by a tool during this request; anything else the
model wrote was removed (listed in `unverified_citations`). Open events with the calendar day view for `date`, and
emails with `open_email_id`; citations without either cannot be opened in the prototype.
`status`: `ok`, `budget_exhausted` (answer from partial lookups), or `ai_error` (no answer was generated).
`warnings` may contain `unverified_citations_removed`, `no_citations`, `some_lookups_failed`, `tool_budget_exhausted`.
`proposed_actions` holds reply drafts awaiting approval; chat can never send, book, delete, or reschedule.
The request carries no identity or settings: user scope, clock, and guardrails come from the server.

## Running locally
```bash
pip install -r requirements.txt
python -m spacy download en_core_web_sm
uvicorn assistant.app:app --reload
```
