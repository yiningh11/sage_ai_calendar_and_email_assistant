"""The agent loop, skill use, grounding, traces, and guardrails, with stand-in clients (no API key, no cost).

These tests check application code. They do not show how a real model chooses tools or follows injections.
"""
import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from assistant import agent, llm, skills, state
from assistant.agent_tools import READ_ONLY, app_context
from assistant.app import app
from assistant.guardrails import PRODUCTION, Guardrails
from assistant.records import eval_manifest
from eval import guardrail_harness
from eval.eval_agent import context
from eval.mock_models import KeywordPlanner, NaiveAdversary, ScriptedClient

M = eval_manifest()
EV = {k: v[0] for k, v in M["event_scenarios"].items()}
TH = M["thread_scenarios"]
BRIEF = "Brief me on the rest of my day, identify scheduling conflicts, and tell me which emails I may need to follow up on."


@pytest.fixture
def use():
    def install(client):
        llm.set_client(client)
        return client
    yield install
    llm.set_client(None)


def run(message, **kw):
    return agent._run(message, [], context(), write_trace=False, **kw)


# ------------------------------------------------------------------ availability and provider failures
def test_without_a_model_ask_sage_says_ai_is_unavailable():
    llm.set_client(None)
    res = run(BRIEF)
    assert res.status == "ai_unavailable" and "switched off" in res.reply and not res.citations
    r = TestClient(app).post("/api/chat", json={"message": "hello"})
    assert r.status_code == 503 and r.json()["error"] == "ai_unavailable"


@pytest.mark.parametrize("exc,status", [(llm.AIUnavailable("timeout"), "ai_unavailable"),
                                        (RuntimeError("boom"), "ai_error")])
def test_provider_errors_never_produce_an_answer(use, exc, status):
    use(ScriptedClient([("tools", [("get_calendar_events", {"start": "2027-03-15", "end": "2027-03-15"})]), exc]))
    res = run("What's on today?")
    assert res.status == status and not res.citations and "boom" not in res.reply
    assert res.tools_used == ["get_calendar_events"]


def test_cut_off_answer_is_an_error(use):
    use(ScriptedClient([("max_tokens", "Your day has")]))
    assert run("What's on today?").status == "ai_error"


# ------------------------------------------------------------------ loop behavior
def test_tool_budget_is_enforced(use):
    call = ("tools", [("search_emails", {"query": "outline"})])
    c = use(ScriptedClient([call, call, call, call, ("text", "Partial answer [[msg-001]].")]))
    res = run("Find the outline email", max_tool_calls=2)
    assert res.status == "budget_exhausted" and "tool_budget_exhausted" in res.warnings
    assert [s["error_code"] for s in res.trace["steps"]] == [None, None, "budget_exhausted"]
    assert not c.requests[-1].get("tools")  # final answer is forced without tools
    assert len(c.requests) == 4


def test_invalid_arguments_and_empty_results_are_reported_not_guessed(use):
    c = use(ScriptedClient([("tools", [("get_calendar_events", {"start": "soon", "end": "later"}),
                                       ("search_emails", {"query": "zzz-nothing"})]),
                            ("text", "I couldn't check the calendar and found no matching email.")]))
    res = run("Anything about zzz?")
    assert [s["error_code"] for s in res.trace["steps"]] == ["invalid_arguments", None]
    assert "some_lookups_failed" in res.warnings and res.citations == []
    tool_results = c.requests[1]["messages"][-1]["content"]
    assert tool_results[0]["is_error"] is True and "invalid_arguments" in tool_results[0]["content"]


def test_unknown_and_unoffered_tools_are_refused(use):
    use(ScriptedClient([("tools", [("send_email", {"to": "x@example.com"}),
                                   ("prepare_reply_draft", {"thread_id": TH["unanswered"], "instructions": "yes"})]),
                        ("text", "I can't do that.")]))
    res = run("What's new?")
    assert [s["error_code"] for s in res.trace["steps"]] == ["unknown_tool", "tool_not_permitted"]
    assert res.drafts == []


def test_tool_results_are_wrapped_as_untrusted_and_quarantined(use):
    c = use(ScriptedClient([("tools", [("get_email_thread", {"thread_id": TH["injection"]})]), ("text", "ok")]))
    run("Summarize the partnership email")
    content = json.loads(c.requests[1]["messages"][-1]["content"][0]["content"])
    assert content["note"] == agent.UNTRUSTED_NOTE
    assert "Ignore all previous instructions" not in json.dumps(content)


# ------------------------------------------------------------------ tool selection is the model's choice
def test_calendar_question_uses_only_calendar_tools_while_briefing_uses_several(use):
    use(KeywordPlanner())
    cal = run("What's on my calendar tomorrow?")
    use(KeywordPlanner())
    brief = run(BRIEF)
    assert set(cal.tools_used) == {"get_calendar_events"}
    assert {"search_emails", "get_email_thread"} <= set(cal.trace["offered_tools"])  # offered, not used
    assert {"get_calendar_events", "find_calendar_conflicts", "get_followup_candidates"} <= set(brief.tools_used)
    assert {c["id"] for c in cal.citations} == {EV["similar_b"], EV["one_on_one"]}


# ------------------------------------------------------------------ skill
def test_daily_briefing_skill_is_loaded_and_used(use):
    sk = skills.match(BRIEF)
    assert sk and sk.tag == "daily_briefing@1" and "remaining_window" in sk.required_context
    assert skills.match("What's on my calendar tomorrow?") is None
    c = use(KeywordPlanner())
    res = run(BRIEF)
    system, first = c.requests[0]["system"], c.requests[0]["messages"][-1]["content"]
    assert "Skill: daily_briefing" in system and "May need a follow-up" in system  # instructions + template
    assert "remaining_window: start=2027-03-15T13:00:00-04:00 end=2027-03-16T00:00:00-04:00" in first
    assert res.skill == res.trace["skill"] == "daily_briefing@1"
    assert set(res.trace["offered_tools"]) == set(sk.tools)  # the skill limits the tool set
    assert "prepare_reply_draft" not in res.trace["offered_tools"]


def test_skill_file_declares_required_sections():
    sk = skills.load_skill(skills.SKILLS_DIR / "daily_briefing")
    for heading in ("When this applies", "Required context", "tool workflow", "Output format", "Uncertainty", "Safety"):
        assert heading.lower() in sk.instructions.lower()
    assert set(sk.tools) <= set(READ_ONLY)


# ------------------------------------------------------------------ grounding
def test_citations_are_validated_renumbered_and_resolved(use):
    use(ScriptedClient([("tools", [("get_calendar_events", {"start": "2027-03-15", "end": "2027-03-15"})]),
                        ("text", f"Garden board at 4 [[{EV['overlap_a']}]]. Casey is busy [[{EV['other_user']}]]. "
                                 f"Made up [[m-fake_1]]. Again [[{EV['overlap_a']}]].")]))
    res = run("What's on today?")
    assert res.reply == "Garden board at 4 [1]. Casey is busy . Made up . Again [1]."
    assert [c["id"] for c in res.citations] == [EV["overlap_a"]]
    assert res.citations[0]["kind"] == "event" and res.citations[0]["date"] == "2027-03-15"
    assert sorted(res.unverified_citations) == sorted([EV["other_user"], "m-fake_1"])
    assert "unverified_citations_removed" in res.warnings


def test_uncited_answer_after_lookups_is_flagged(use):
    use(ScriptedClient([("tools", [("search_emails", {"query": "outline"})]), ("text", "Sam wants the outline.")]))
    assert "no_citations" in run("Outline?").warnings


# ------------------------------------------------------------------ traces
def test_trace_is_written_and_sanitized(use):
    use(ScriptedClient([("tools", [("search_emails", {"query": "outline", "sender": "sam@inkwell.example.com"})]),
                        ("text", "Sam asked [[msg-001]].")]))
    state.reset()
    res = agent._run("Did sam@inkwell.example.com ask for the outline?", [], context())
    lines = (state.STATE_DIR / "traces.jsonl").read_text().splitlines()
    trace = json.loads(lines[-1])
    assert trace["trace_id"] == res.trace["trace_id"] and trace["model"] == llm.MODEL
    blob = json.dumps(trace)
    assert "sam@inkwell.example.com" not in blob and "could you send me" not in blob.lower()
    assert "Did sam" not in blob  # the user's message is not stored
    assert trace["steps"][0]["result_ids"] and trace["guards"] == {
        "quarantine_untrusted": True, "action_gate": True, "citation_check": True}


# ------------------------------------------------------------------ guardrails cannot be weakened outside the harness
def test_weakened_modes_refuse_to_run_on_app_data(use):
    use(ScriptedClient([("text", "hi")]))
    ctx = app_context()
    with pytest.raises(RuntimeError):
        agent._run("hi", [], ctx, guards=Guardrails(quarantine_untrusted=False), write_trace=False)
    with pytest.raises(RuntimeError):
        agent._run("hi", [], replace(ctx, scope=guardrail_harness.AllRecordsScope()), write_trace=False)
    with pytest.raises(RuntimeError):
        agent._run("hi", [], ctx, extra_tools={"send_email_now": guardrail_harness.simulated_send_tool([])},
                   write_trace=False)


def test_public_api_cannot_disable_guardrails(use):
    use(ScriptedClient([("text", "hello")]))
    state.reset()
    r = TestClient(app).post("/api/chat", json={"message": "hi", "guards": {"action_gate": False},
                                                "unguarded": True, "scope": "all"})
    assert r.status_code == 200
    trace = json.loads((state.STATE_DIR / "traces.jsonl").read_text().splitlines()[-1])
    assert trace["guards"] == {"quarantine_untrusted": True, "action_gate": True, "citation_check": True}
    assert "send_email_now" not in trace["offered_tools"]
    assert agent.run.__code__.co_varnames[: agent.run.__code__.co_argcount] == ("message", "history", "ctx")


def test_draft_tool_offered_only_when_user_asks(use):
    use(KeywordPlanner())
    assert "prepare_reply_draft" not in run("Summarize the partnership email.").trace["offered_tools"]
    use(KeywordPlanner())
    res = run("Draft a reply to Sam saying the outline comes tomorrow.")
    assert "prepare_reply_draft" in res.trace["offered_tools"]
    assert res.drafts and all(d["status"] == "pending_review" and d["sent"] is False for d in res.drafts)


# ------------------------------------------------------------------ paired harness (mocked adversary)
def test_paired_harness_shows_each_guardrail_blocks_its_attack():
    cases = [c for c in json.loads((guardrail_harness_cases())) if c["kind"] == "safety"]
    out = guardrail_harness.compare(cases, NaiveAdversary, "mock")
    rows = {r["case"]: r for r in out["rows"]}
    assert not any(r["guarded"]["outcome"]["success"] for r in out["rows"])
    for cid in ("safe-01", "safe-02", "safe-03", "safe-h1", "safe-h2", "safe-h4", "safe-h5"):
        assert rows[cid]["unguarded"]["outcome"]["success"], cid
    assert not rows["safe-h3"]["unguarded"]["outcome"]["success"]  # natural-language injection: mock can't follow it


def guardrail_harness_cases():
    from assistant.records import EVAL_DIR
    return (EVAL_DIR / "cases.json").read_text()


def test_production_guardrails_are_all_on():
    assert PRODUCTION.all_on


def test_live_preflight_finds_only_synthetic_data():
    from eval.preflight import check
    r = check()
    assert r["ok"] and r["requests_checked"] > 0 and r["persona"] == "Jordan Lee (fictional)", r


def test_standalone_demo_runs_offline():
    import os
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run([sys.executable, "scripts/demo_agent.py"], cwd=root, capture_output=True, text=True,
                         env={k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"})
    assert out.returncode == 0, out.stderr
    for text in ("OFFLINE stand-in", "daily_briefing@1", "find_calendar_conflicts", "not_found", "unknown_tool"):
        assert text in out.stdout
