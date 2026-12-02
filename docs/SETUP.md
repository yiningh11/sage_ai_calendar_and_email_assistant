# Sage: setup, configuration, and commands

Back to the [README](../README.md). API contract: [API.md](API.md).

## Requirements
Git and Python 3.10 or newer (the team develops on 3.12-3.13). Dependencies are in
[`requirements.txt`](../requirements.txt): FastAPI, Uvicorn, Pydantic, the Anthropic Python SDK, spaCy, pytest, httpx.

## First run
```bash
git clone <repository URL>          # private repository; sign in with GitHub if asked
cd <repository folder>
python3 -m venv .venv && source .venv/bin/activate      # Windows: py -m venv .venv; .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m spacy download en_core_web_sm
uvicorn assistant.app:app --reload
```
Open http://localhost:8000. Press Ctrl+C to stop. Conda works too:
`conda create -n sage python=3.12 -y && conda activate sage`.

Every time after that: activate the environment, `git pull`, and start Uvicorn again. If `requirements.txt`
changed, run `pip install -r requirements.txt` again.

## Turning on the AI (optional, paid)
Without a key, the calendar, inbox (with the saved triage labels in `data/cache/triage.json`), privacy view,
and follow-ups all work; AI buttons and Ask Sage report that AI is unavailable. To turn AI on, set the key in
the terminal before starting the app. Never commit it.
```bash
export ANTHROPIC_API_KEY="..."      # Windows PowerShell: $env:ANTHROPIC_API_KEY="..."
uvicorn assistant.app:app --reload
```
Each AI request costs roughly 1-2 cents; see `/api/usage`.

## Configuration
| Variable | Default | Effect |
|---|---|---|
| `ANTHROPIC_API_KEY` | unset | Turns on AI features. Without it Ask Sage returns HTTP 503 `ai_unavailable`. |
| `ASSISTANT_MODEL` | `claude-sonnet-5-5` | Model ID sent to the Anthropic Messages API ([`assistant/llm.py`](../assistant/llm.py)). |
| `ASSISTANT_AI_TIMEOUT` | `60` | Seconds per model request; the SDK retries twice. |
| `AGENT_MAX_TOOL_CALLS` | `10` | Tool-call budget per Ask Sage question. |
| `ASSISTANT_USER_ID` | `demo-user` | Server-side user scope for the demo data. Never taken from a request. |
| `ASSISTANT_USER_NAME` | the demo persona's first name | Display name in the website only. |
| `ASSISTANT_DATA_DIR` | `data` | Folder with `calendars/`, `emails.json`, `sent.json`. |
| `ASSISTANT_NOW` / `ASSISTANT_CLOCK_START` | real time | Freeze the clock, or start it at a moment and let it tick. `dataset` = the dataset's own "now". |
| `ASSISTANT_STATE_DIR` | `data/state` | Approvals, simulated outbox, usage log, and agent traces (`traces.jsonl`). Git-ignored. |
| `ASSISTANT_CACHE_DIR` | `data/cache` | Saved AI results (triage, summaries). Only `triage.json` is committed. In Gmail mode new results go to `data/state/gmail_cache/` instead. |
| `ASSISTANT_EMAIL_SOURCE` | `file` | `file` reads `emails.json` from the data folder; `gmail` reads Gmail instead (see [below](#reading-email-from-gmail-optional)). |
| `GMAIL_IMAP_USER` / `GMAIL_IMAP_PASSWORD` | unset | The Gmail account and its app password. Needed only when `ASSISTANT_EMAIL_SOURCE=gmail`. |
| `GMAIL_ADDRESSES` | the three simulated addresses | Which recipient addresses to read, as `address=label` pairs. |
| `GMAIL_IMAP_HOST` | `imap.gmail.com` | IMAP server. |

## Dates and the clock
Sage uses the real current time in America/New_York. The demo calendars contain events from Nov 9 to
Dec 4, 2026; other dates show an empty calendar with that explanation. To demo a specific moment:
```bash
ASSISTANT_CLOCK_START=2026-11-09T14:59:00-05:00 uvicorn assistant.app:app --reload   # starts there, keeps ticking
ASSISTANT_NOW=dataset uvicorn assistant.app:app --reload                             # frozen at the dataset's "now"
```
Tests and evaluations always use frozen clocks.

## Neutral showcase data (used for the README screenshots)
```bash
python scripts/build_showcase_data.py
ASSISTANT_DATA_DIR=data/showcase ASSISTANT_USER_NAME=Jordan ASSISTANT_USER_ID=u-jordan ASSISTANT_NOW=dataset \
  uvicorn assistant.app:app --port 8000
```
This loads the fictional persona from the evaluation fixture (no AI triage labels, so the inbox is unsorted).
AI features would still use the demo persona's system prompt, so keep AI off in this mode.

## Reading email from Gmail (optional)
By default the inbox comes from `data/emails.json`. Sage can instead read the inbox from a Gmail account over
IMAP ([`assistant/gmail_inbox.py`](../assistant/gmail_inbox.py)). It opens All Mail with a read-only `SELECT`
and downloads with `BODY.PEEK`, so it never sends, deletes, moves, or marks anything as read. It only asks for
mail addressed to the configured addresses, downloads the newest 200, and checks again at most every 2 minutes.
Only the **inbox** changes: the calendars, the sent mail used by "Waiting for a response", and "Find meeting
times" still use the simulated data. Sage never reads your Google Calendar or Gmail's sent mail.

There are two ways to use it:
- **Simulated Gmail demo (no `GMAIL_ADDRESSES`).** Sage reads the three simulated demo addresses defined in
  `SIMULATED` in [`assistant/gmail_inbox.py`](../assistant/gmail_inbox.py), which forward to one Gmail account.
  `python scripts/make_gmail_drafts.py > drafts.json` turns `data/emails.json` into the 100 emails to send there.
  Each body starts with a `Sender:` / `Ref:` block, so the email reads back with its original sender and dataset
  ID (`e001`…). The saved triage labels and the matching simulated sent mail still apply. The block is honored
  only when the message's From address is `GMAIL_IMAP_USER` itself. From anyone else it is shown as ordinary
  text, so outsiders cannot pose as another sender.
- **Your own Gmail (`GMAIL_ADDRESSES` set).** Other mail gets IDs like `g1234` and the real From sender. There is
  no simulated sent mail in this mode, so "Waiting for a response" is empty.

> **Privacy first.** Email text goes to Claude (Anthropic) after the privacy filter, which has known gaps
> (see the README's [R6](../README.md#r6-client-data-protection-and-simulated-dataset-quality)). Use a test or
> personal Gmail with nothing sensitive in it. **Do not connect a work account that receives client information.**
> Run Gmail mode only on your own computer. The website has no login, so anyone who can reach the server can read
> the inbox. Never turn it on in a hosted deployment.

**1. Get a Gmail app password** (a separate 16-character password just for Sage; your normal password won't work):
1. Turn on 2-Step Verification: Google Account → Security → 2-Step Verification.
2. Go to https://myaccount.google.com/apppasswords, name it `Sage`, and copy the password it shows.
   You can delete it there at any time to cut off Sage's access.

An app password gives full IMAP access to the account. Google has no read-only app password, so "read-only" is
a property of Sage's code, not of the credential. Treat it like the account password.

**2. Start Sage with your account.** Type these in your terminal, never in a file that could be committed.
`read -s` lets you paste the password without it appearing on screen:
```bash
read -s GMAIL_IMAP_PASSWORD && export GMAIL_IMAP_PASSWORD    # paste the app password, press Enter
export ASSISTANT_EMAIL_SOURCE=gmail
export GMAIL_IMAP_USER="you@gmail.com"                        # the Gmail account Sage logs in to
export GMAIL_ADDRESSES="you@gmail.com=<calendar>"            # which address(es) to read (omit for the simulated demo)
uvicorn assistant.app:app --reload
```
The Inbox screen then says it is reading Gmail, and `/api/health` reports `"email_source": "gmail"`.

`ASSISTANT_EMAIL_SOURCE=gmail` is the switch: without it, Sage reads `data/emails.json` even if the Gmail
settings are set. With it, Sage never falls back to the file.

`GMAIL_ADDRESSES` lists `address=label` pairs, separated by commas. The label is one of the demo calendar names in
`DEMO_CALENDARS` ([`assistant/sources.py`](../assistant/sources.py)) and is stored with each email as `mailbox`.
Other features don't use it yet; "Find meeting times" picks the calendar from the email text. One account for
everything: `"you@gmail.com=<calendar>"`. Several addresses that all arrive in this Gmail (aliases or
forwarding): `"you@gmail.com=<calendar-1>,you.other@gmail.com=<calendar-2>"`.

**What is stored where.** Downloaded emails are kept only in memory and are gone when the server stops. AI
results about them are saved in the git-ignored `data/state/`:
- triage labels, summaries, and meeting prep in `data/state/gmail_cache/`;
- reply drafts and the simulated outbox in `state.json`.

To remove them, stop the server and delete `data/state/gmail_cache/`. `POST /api/demo/reset` clears the
approvals but keeps the AI results. Agent traces store no email text.

**Troubleshooting.**
- *Inbox stays empty and the terminal prints `Gmail fetch failed`.* Wrong app password, missing
  `GMAIL_IMAP_USER` / `GMAIL_IMAP_PASSWORD`, IMAP turned off, or no internet. The app keeps running with the
  emails it already had (none at first) and retries after 2 minutes.
- *`Skipping Gmail message …`.* One message could not be read (for example, it has no date). The rest still load.
- *New mail doesn't appear right away.* Sage checks at most every 2 minutes.
- *"Sort my inbox" costs money.* With an API key, sorting triages every downloaded email (up to 200) in one AI
  call each.

**Limits:** Gmail and Google Workspace only (Outlook/Microsoft 365 isn't supported). A Workspace account's
admin may have turned app passwords off. Earlier messages quoted inside a live email stay in its body; only the
simulated drafts' `--- Earlier message ---` sections become a separate thread history.

## Tests and evaluations
```bash
pytest -q                                          # unit + offline integration tests (no API calls)
python scripts/generate_eval_data.py --check       # evaluation dataset is reproducible and valid
python -m eval.eval_agent                          # deterministic + mocked agent/guardrail evaluation
python -m eval.eval_agent --split heldout          # held-out cases only
python -m eval.preflight                           # confirms live runs would send only synthetic data
python eval/eval_redaction.py                      # privacy-filter score
python eval/eval_triage.py                         # live email-triage score (paid; needs a key)
ANTHROPIC_API_KEY=... python -m eval.eval_agent --live   # live agent evaluation (paid; not yet run)
```

## Useful extras
- http://localhost:8000/docs: try every endpoint in the browser.
- `POST /api/demo/reset`: clear approvals, the simulated outbox, and follow-up status before a demo.

## Deployment (Render)
[`render.yaml`](../render.yaml) defines a free Render web service: build `pip install -r requirements.txt &&
python -m spacy download en_core_web_sm`, start `uvicorn assistant.app:app --host 0.0.0.0 --port $PORT`, and
`ANTHROPIC_API_KEY` set in the Render dashboard (not in git). The website and data are served from the repository.
**Status: configured but not deployment-verified.** No build or start on Render has been observed, and no hosted
URL has been verified. Before deploying:
- Get the client's approval, and decide whether the public demo uses the neutral showcase dataset
  (`ASSISTANT_DATA_DIR=data/showcase`). The default demo data and persona contain client-identifying details; see
  [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).
- `data/state/` lives on the instance disk, which the free plan resets on restart or redeploy.
- Anyone with the URL can use the AI features and spend API credit; there is no login.
- Leave `ASSISTANT_EMAIL_SOURCE` unset. `render.yaml` sets no Gmail variables, and Gmail mode must stay on a local
  machine because it would expose the inbox to anyone with the URL.
