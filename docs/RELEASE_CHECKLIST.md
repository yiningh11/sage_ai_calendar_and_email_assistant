# Sage: submission and public-release checklist

Back to the [README](../README.md). Internal tasks that are not part of the project report.

## Before submission
1. Fill in each author's name, GitHub profile link, bio, and contributions in the README
   ([Authors and contributions](../README.md#authors-and-contributions)). The git-history table there is a starting
   point, not a substitute.
2. Add the project board link, if the course requires one.
3. Confirm the disclosures in the README's [Getting started](../README.md#getting-started-and-supporting-documentation)
   section: that no external code snippets were copied, and the wording of the AI-assistance statement.
4. With the team's approval to spend API credit:
   - run the live agent evaluation and the live guarded-vs-unguarded comparison (`python -m eval.preflight`, then
     `python -m eval.eval_agent --live`);
   - optionally evaluate the AI backup-time picks on labeled scheduling emails;
   - capture a screenshot of a live Ask Sage answer with citations.
5. Do the human factual-groundedness review with [`eval/rubric_factual_support.md`](../eval/rubric_factual_support.md).
6. Re-run `pytest -q` and update the README if the count changes (currently 127 passed, 3 expected failures).

## Before any public release
The README describes the client only in general terms, but the repository still identifies the client. Synthetic
records are not anonymized: the original demo dataset is written around the real client.

| Where | What identifies the client |
|---|---|
| Repository name and URL | The client's first name |
| `assistant/prompts.py` | The demo persona prompt (name, employer, kind of work); sent to the model provider whenever a demo AI feature runs |
| `data/calendars/`, `data/emails.json`, `data/sent.json`, `data/cache/triage.json`, `data/ground_truth/` | The original demo dataset: calendar names, sender domains, and email content built around the client |
| `scripts/generate_data.py` | The generator for that dataset |
| `assistant/sources.py`, `assistant/redaction.py`, `assistant/features.py`, `assistant/calendar_merge.py`, `assistant/__init__.py` | Calendar labels, the redaction allow-list, and comments naming the client or employer |
| `assistant/gmail_inbox.py`, `scripts/make_gmail_drafts.py` | The simulated Gmail addresses and mailbox labels |
| `web/app.js`, `assistant/app.py`, `assistant/state.py`, `assistant/data_store.py` | The default display name and comments |
| `docs/API.md` | Example responses use the demo calendar names, which reveal the client's roles |
| `tests/`, `eval/preflight.py`, `eval/eval_triage.py`, `render.yaml` | Names and labels in tests, comments, and the Render service name |

Steps (each needs team agreement, and the first needs the client's):
1. Get the client's written permission for any public release, or keep the repository private.
2. If releasing without permission: replace the persona, labels, and demo dataset with a fictional equivalent
   (for example, the evaluation fixture's *work / writing / community*), rename the repository, and check the git
   history, which still contains the old files. Changing the persona changes AI behavior, so the triage evaluation
   would need to be re-run.
3. Use the neutral showcase dataset for any public demo, and keep Gmail mode off
   (see [SETUP.md → Deployment](SETUP.md#deployment-render)).
4. Verify the hosted URL before listing it in the README.
