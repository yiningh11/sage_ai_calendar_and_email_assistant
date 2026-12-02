"""Ask Sage: the chat endpoint's glue around the agent (assistant/agent.py).

The agent gets read-only tools plus one draft-only tool. Nothing can be sent, booked, or approved from chat:
drafts land in the approval queue, and only the approve endpoint (a person tapping Approve) acts on them.
"""
from __future__ import annotations

from . import agent, state
from . import data_store as ds
from .agent_tools import app_context


def _followups() -> dict:
    """The Follow-ups screen's lists (from the saved triage results); unchanged by the agent work."""
    tri = state.cache_get("triage")
    st = state.load()["followups"]
    need = [{"email_id": e["id"], "from": e["from_name"], "subject": e["subject"], "why": tri[e["id"]]["reason"]}
            for e in ds.emails() if tri.get(e["id"], {}).get("category") == "reply_needed"
            and st.get(e["id"], {}).get("status") != "done"]
    waiting = [{"to": s["to"], "subject": s["subject"], "sent_at": s["sent_at"]}
               for s in ds.sent() if not s["replied"] and st.get(s["id"], {}).get("status") != "done"]
    return {"need_to_reply": need, "waiting_for_response": waiting}


def chat(message: str, history: list[dict]) -> dict:
    result = agent.run(message, history, app_context())
    out = result.to_dict()
    out["proposed_actions"] = [a for d in result.drafts if (a := state.get_action(d["draft_id"]))]
    out["trace_id"] = result.trace.get("trace_id")
    out.pop("trace", None)  # traces stay on the server
    out.pop("drafts", None)
    return out
