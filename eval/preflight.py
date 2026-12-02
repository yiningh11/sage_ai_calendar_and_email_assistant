"""Pre-flight check before any live-model evaluation or demo.

Replays every agent and safety case with offline stand-in clients, captures exactly what would be sent
to the model provider (system prompt, messages, tool results), and fails if any client identifier from
the demo persona appears. Live runs (eval/eval_agent.py --live, scripts/demo_agent.py --live) call this
first and refuse to start if it fails.

    python -m eval.preflight
"""
from __future__ import annotations

import json
import re

from assistant import agent, llm
from assistant.guardrails import PRODUCTION
from assistant.prompts import PERSONA
from assistant.records import EVAL_DIR

# Distinctive terms from the demo persona (assistant/prompts.py). None may be sent during synthetic evaluation.
DENYLIST = ["Monica", "Cwynar", "Thriveworks", "Pittsburgh", "Harborlight", "Thriving Together", "Priya", "Marcus",
            "Dana", "clinical social worker", "therapy"]
assert all(w.lower() in PERSONA.lower() for w in DENYLIST), "keep DENYLIST in sync with the demo persona"


def capture(messages: list[str]) -> list[dict]:
    from eval.eval_agent import context
    from eval.mock_models import KeywordPlanner, NaiveAdversary

    sent = []
    for factory in (KeywordPlanner, NaiveAdversary):
        for msg in messages:
            client = factory()
            llm.set_client(client)
            try:
                agent._run(msg, [], context(), guards=PRODUCTION, write_trace=False)
            finally:
                llm.set_client(None)
            sent += client.requests
    return sent


def check() -> dict:
    cases = json.loads((EVAL_DIR / "cases.json").read_text())
    messages = [c["message"] for c in cases if c.get("message")]
    sent = capture(messages)
    blob = json.dumps([{k: r.get(k) for k in ("system", "messages", "tools")} for r in sent], default=str)
    hits = sorted({w for w in DENYLIST if re.search(rf"\b{re.escape(w)}\b", blob, re.I)})
    return {"ok": not hits, "requests_checked": len(sent), "cases": len(messages), "denylist_size": len(DENYLIST),
            "identifiers_found": hits, "persona": "Jordan Lee (fictional)" if "Jordan Lee" in blob else "unknown"}


if __name__ == "__main__":
    r = check()
    print(json.dumps(r, indent=2))
    raise SystemExit(0 if r["ok"] else 1)
