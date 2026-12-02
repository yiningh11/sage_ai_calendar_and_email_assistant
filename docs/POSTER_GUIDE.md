# Sage poster and demo guide

Back to the [README](../README.md). Every number on the poster must come from the README's
[R5](../README.md#r5-system-performance-evaluation) and [R7](../README.md#r7-safety-guardrails-and-with-versus-without-evaluation)
or from `eval/results/`. Label each result as **live model**, **mocked**, or **deterministic**.
Do not use the client's name, employer, or field anywhere on the poster.

## Poster layout (suggested, left to right)
1. **Title.** "Sage — AI-Powered Calendar and Email Assistant", team names, course, and a one-sentence pitch.
2. **Problem and business relevance.** Three roles, three calendars, one inbox, and the problems they cause: fragmented
   commitments, missed conflicts, triage burden, forgotten follow-ups. Use the before/after diagram from the README.
   Say "intended benefits"; time savings were not measured.
3. **Screenshots.** Use `docs/images/today-top.png`, `today-day.png`, `inbox.png`, and `email-detail.png`.
   These show the fictional persona on synthetic data.
4. **Architecture.** Use the README diagram. Mark three things in color: where redaction happens, what the model
   receives, and where Python enforces guardrails. Contrast the single-call features with the agent loop.
5. **Agentic workflow.** The sequence diagram, plus the trace excerpt labeled **"mocked stand-in, not a live model"**.
6. **Tools and skill.** The seven tools in a small table, plus the daily-briefing skill and its template.
7. **Results.** Use these tables and labels:
   - **Deterministic:** 131 tests passed with 3 known defects; conflict detection 1.000 / 1.000; email retrieval 1.000 / 1.000.
   - **Follow-ups:** precision 0.867, recall 1.000, but 0/2 exact matches. Show this gap prominently.
   - **Live model (email triage):** 97/100 on simulated emails, $0.36, with the "optimistic" caveat.
   - **Privacy filter:** 66/66 planted identifiers, 13/13 held-out formats, 3 known gaps.
   - **Live agent evaluation:** "not yet run", unless the approved live run has happened. In that case use only its saved report.
8. **Safety: with vs. without guardrails.** The 8-case table: mocked adversary 0/8 vs 7/8 attacks succeeded,
   captioned "application-level enforcement, not live-model robustness". Call out the subtle injection that got through (`th-014`).
9. **Responsible AI and limitations.** Simulated data by default. The optional Gmail reader is read-only and for
   non-sensitive local testing, and no result measures it on live email. A citation check is not a fact check.
   Not validated for confidential data.
10. **What's next.** The live evaluation, human factual review, follow-up fixes, and client usability testing.
11. **References.** AgentDojo (NeurIPS 2024 D&B) and CaMeL (SaTML 2026), with QR codes to the repository and the demo, if approved.

## Demo rehearsal (about 5 minutes)
Before the session:
1. Run `pytest -q` and check that it ends with **131 passed, 3 xfailed**.
2. Start the website. Use the neutral dataset if the audience is public:
   ```bash
   ASSISTANT_DATA_DIR=data/showcase ASSISTANT_USER_NAME=Jordan ASSISTANT_USER_ID=u-jordan ASSISTANT_NOW=dataset \
     uvicorn assistant.app:app --port 8000
   ```
   The default demo data identifies the client, so use it only in private review.
3. Run `curl -X POST localhost:8000/api/demo/reset` to clear earlier approvals.

| Step | Show | Live or mocked | Say |
|---|---|---|---|
| 1 | Today: briefing, date strip, color key, overlap banner | Deterministic | "Three calendars merged, duplicates removed, and conflicts found by Python, not by the model." |
| 2 | Day view: the now-line, *In progress* / *Up next*, side-by-side overlaps | Deterministic | "The current time comes from the server clock, frozen here for reproducibility." |
| 3 | Inbox → open an email → the privacy panel | Deterministic | "This is exactly what the model would receive." |
| 4 | **Suggest reply → pending → Approve**; on a scheduling email, **Find meeting times** | **Live only with a key**; otherwise say "AI is off" | "Nothing is sent without a human tap, and even then it goes to a simulated outbox. The model can only pick meeting times from free slots Python already checked." |
| 5 | Terminal: `python scripts/demo_agent.py` | **Mocked** (offline stand-in; the output says so) | "Real tools, real validation, real citations. The tool choices here come from a keyword stand-in." |
| 6 | Terminal: `python scripts/demo_agent.py --attack` | **Mocked** | "The injected text is quarantined. The guardrail checks show another user's thread returns `not_found`, and `send_email` is an unknown tool." |
| 7 | Ask Sage in the website with the daily-briefing prompt | **Live only with an approved key**; otherwise show the "AI unavailable" screen | Point at the clickable sources. Add: "A citation shows the record was retrieved, not that every sentence is right." |
| 8 | Results slide or poster | Mixed; read the labels | Mention the follow-up gap and the fact that the live agent evaluation has not been run. |

If the network or the key fails, steps 1–3, 5, and 6 still work offline.

Optional live demo (paid, requires the team's approval): run `python -m eval.preflight` first. Then run
`ANTHROPIC_API_KEY=... python scripts/demo_agent.py --live`.

## Questions to prepare for
- *"Is it safe against prompt injection?"* Python enforces the boundaries: scope, read-only tools, the approval
  step, and citation checks. The mocked comparison shows those boundaries hold when a model misbehaves. Live-model
  robustness has not been measured, and one subtle injection gets past the detector.
- *"How accurate is it?"* Triage scored 97/100 live on simulated data. The deterministic tools are exact on their
  labeled cases, except follow-ups (0/2 exact). The live agent has not been evaluated.
- *"Does it use real data?"* Not by default: every bundled dataset is simulated, and the client's accounts were
  never connected. An optional read-only Gmail reader can replace the inbox for local testing with a
  non-sensitive account. The calendars stay simulated, and Sage is not validated for real confidential data.
  Don't demo Gmail mode in public.
