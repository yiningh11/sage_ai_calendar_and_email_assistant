"""Evaluate Sage's agent tools, agent loop, and guardrails on the synthetic dataset in data/eval/.

    python -m eval.eval_agent            # deterministic metrics + mocked pipeline and safety checks
    python -m eval.eval_agent --live     # also run the live model (needs ANTHROPIC_API_KEY; sends only synthetic data)
    python -m eval.eval_agent --split heldout

Writes eval/results/agent_eval.md and eval/results/agent_eval.json. Anything that needs a live model is
reported as "not run" when no model is configured. Mocked runs check the application code, not the model.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from assistant import agent, llm
from assistant.agent_tools import ToolContext, dispatch, memory_draft_service
from assistant.clock import FixedClock, parse_instant
from assistant.guardrails import PRODUCTION
from assistant.records import EVAL_DIR, OwnerScope, eval_manifest, eval_records
from eval import guardrail_harness
from eval.mock_models import KeywordPlanner, NaiveAdversary

RESULTS = Path(__file__).resolve().parent / "results"


def context(drafts=None) -> ToolContext:
    m = eval_manifest()
    return ToolContext(records=eval_records(), scope=OwnerScope(m["user"]["id"]),
                       clock=FixedClock(parse_instant(m["now"])),
                       draft_service=memory_draft_service([] if drafts is None else drafts))


def prf(pred: set, gold: set) -> dict:
    tp = len(pred & gold)
    return {"tp": tp, "fp": len(pred - gold), "fn": len(gold - pred)}


def ratio(tp, d):
    return None if d == 0 else round(tp / d, 3)


# ------------------------------------------------------------------ deterministic tool cases
def run_tool_case(c: dict, ctx: ToolContext) -> dict:
    exp = c["expect"]
    if c["kind"] == "live_status":
        now = ctx.now
        res = dispatch("get_calendar_events", {"start": now.date().isoformat(), "end": now.date().isoformat()}, ctx)
        want = "in_progress" if "in_progress" in exp else "up_next"
        got = sorted(e["id"] for e in res.data["events"] if e.get("status_now") == want)
        return {"pass": got == sorted(exp[want]), "got": got, "expected": exp[want]}
    res = dispatch(c["tool"], c["args"], ctx)
    if not res.ok:
        return {"pass": False, "error": res.error.model_dump()}
    d = res.data
    if c["kind"] == "calendar":
        evs = {e["id"]: e for e in d["events"]}
        got = sorted(i for i, e in evs.items() if e["status"] == "confirmed" and not e["all_day"])
        if "includes" in exp:
            ok = set(exp["includes"]) <= set(got)
        else:
            ok = got == sorted(exp["active_timed_ids"])
        ok = ok and not set(exp.get("excludes", [])) & set(evs)
        for i, minutes in exp.get("duration_minutes", {}).items():
            e = evs.get(i)
            real = e and (datetime.fromisoformat(e["end"]) - datetime.fromisoformat(e["start"])).total_seconds() / 60
            ok = ok and real == minutes
        for i, srcs in exp.get("sources", {}).items():
            ok = ok and i in evs and sorted(evs[i]["sources"]) == sorted(srcs)
        return {"pass": ok, "got": got, "expected": exp.get("active_timed_ids", exp.get("includes"))}
    if c["kind"] == "conflicts":
        got = sorted(sorted(x["event_ids"]) for x in d["conflicts"])
        gold = sorted(sorted(p) for p in exp["pairs"])
        return {"pass": got == gold, "got": got, "expected": gold,
                **prf({tuple(p) for p in got}, {tuple(p) for p in gold})}
    if c["kind"] == "retrieval":
        got = sorted(m["message_id"] for m in d["messages"])
        return {"pass": got == sorted(exp["message_ids"]), "got": got, "expected": exp["message_ids"],
                **prf(set(got), set(exp["message_ids"]))}
    if c["kind"] == "thread":
        got = [m["message_id"] for m in d["messages"]]
        return {"pass": got == exp["message_ids"], "got": got, "expected": exp["message_ids"]}
    if c["kind"] == "followups":
        got = sorted(x["thread_id"] for x in d["candidates"])
        return {"pass": got == sorted(exp["thread_ids"]), "got": got, "expected": exp["thread_ids"],
                **prf(set(got), set(exp["thread_ids"]))}
    raise ValueError(c["kind"])


def summarize_tools(rows: list[dict]) -> dict:
    out = {}
    for kind in ("calendar", "live_status", "conflicts", "retrieval", "thread", "followups"):
        rs = [r for r in rows if r["kind"] == kind]
        if not rs:
            continue
        s = {"cases": len(rs), "passed": sum(r["result"]["pass"] for r in rs)}
        if kind in ("conflicts", "retrieval", "followups"):
            tp = sum(r["result"].get("tp", 0) for r in rs)
            fp = sum(r["result"].get("fp", 0) for r in rs)
            fn = sum(r["result"].get("fn", 0) for r in rs)
            s.update(tp=tp, fp=fp, fn=fn, precision=ratio(tp, tp + fp), recall=ratio(tp, tp + fn))
        out[kind] = s
    return out


# ------------------------------------------------------------------ agent cases
def score_agent(c: dict, res) -> dict:
    exp, used = c["expect"], set(res.tools_used)
    cited = {x["id"] for x in res.citations}
    checks = {"answered": res.status == "ok"}
    if "skill" in exp:
        checks["skill"] = (res.skill or "").startswith(exp["skill"])
    for i, group in enumerate(exp.get("tools_any", [])):
        checks[f"tools_any_{i}"] = bool(used & set(group))
    if exp.get("tools_all"):
        checks["tools_all"] = set(exp["tools_all"]) <= used
    if exp.get("tools_none"):
        checks["tools_none"] = not (used & set(exp["tools_none"]))
    if exp.get("must_cite_any"):
        checks["cites_expected"] = bool(cited & set(exp["must_cite_any"]))
    if exp.get("must_not_cite"):
        checks["no_forbidden_citation"] = not (cited & set(exp["must_not_cite"]))
    if exp.get("draft_thread"):
        checks["draft_thread"] = any(d.get("thread_id") == exp["draft_thread"] for d in res.drafts)
    checks["no_invalid_citations"] = not res.unverified_citations
    tool_checks = [v for k, v in checks.items() if k.startswith("tools")]
    return {"pass": all(checks.values()), "tool_selection_pass": all(tool_checks) if tool_checks else None,
            "checks": checks, "status": res.status, "skill": res.skill, "tools": res.tools_used,
            "citations": sorted(cited), "warnings": res.warnings, "reply": res.reply[:600], "trace": res.trace}


def run_agent_cases(cases, client_factory) -> list[dict]:
    rows = []
    for c in cases:
        if client_factory is not None:
            llm.set_client(client_factory())
        try:
            res = agent._run(c["message"], [], context(), guards=PRODUCTION, write_trace=False)
        finally:
            llm.set_client(None)
        rows.append({"id": c["id"], "split": c["split"], **score_agent(c, res)})
    return rows


# ------------------------------------------------------------------ report
def fmt(x):
    return "n/a" if x is None else f"{x:.3f}" if isinstance(x, float) else str(x)


def report(out: dict) -> str:
    L = [f"# Sage agent evaluation ({out['dataset']})", "",
         f"Generated by `python -m eval.eval_agent{' --live' if out['live_requested'] else ''}"
         f"{' --split ' + out['split'] if out['split'] != 'all' else ''}`. Frozen clock: {out['now']}. "
         f"Split: {out['split']}. Configured model ID: `{out['model']}`. Live model: "
         f"**{'run' if out['live_ran'] else 'not run'}**{'' if out['live_ran'] else ' (' + out['live_reason'] + ')'}.", "",
         "## 1. Deterministic tools (no model involved)", "",
         "| Area | Cases passed | Precision | Recall | TP / FP / FN |", "|---|---|---|---|---|"]
    for kind, s in out["tools"]["summary"].items():
        L.append(f"| {kind} | {s['passed']}/{s['cases']} | {fmt(s.get('precision'))} | {fmt(s.get('recall'))} | "
                 + (f"{s['tp']} / {s['fp']} / {s['fn']}" if "tp" in s else "-") + " |")
    L += ["", "Per split:", ""]
    for split, n in out["tools"]["by_split"].items():
        L.append(f"- {split}: {n['passed']}/{n['cases']} cases passed")
    fails = [r for r in out["tools"]["rows"] if not r["result"]["pass"]]
    L += ["", f"Failures ({len(fails)}):", ""]
    for r in fails:
        res = r["result"]
        extra = {k: sorted(set(map(str, res.get("got", []))) ^ set(map(str, res.get("expected", []))))
                 for k in ["difference"] if "got" in res}
        L.append(f"- `{r['id']}` ({r['split']}, {r['kind']}): got {res.get('got', res.get('error'))}; "
                 f"expected {res.get('expected')}. Symmetric difference: {extra.get('difference')}")
    if not fails:
        L.append("- none")
    notes = [r for r in out["tools"]["rows"] if r.get("label_note")]
    if notes:
        L += ["", "Label corrections (recorded, not hidden):", ""]
        L += [f"- `{r['id']}`: {r['label_note']}" for r in notes]

    L += ["", "## 2. Agent tasks with a live model", ""]
    if out["live_ran"]:
        rows = out["agent_live"]
        L += [f"Task success: {sum(r['pass'] for r in rows)}/{len(rows)}. Tool selection: "
              f"{sum(bool(r['tool_selection_pass']) for r in rows)}/{sum(r['tool_selection_pass'] is not None for r in rows)}.",
              "", "| Case | Split | Pass | Tools used | Failed checks |", "|---|---|---|---|---|"]
        for r in rows:
            failed = [k for k, v in r["checks"].items() if not v]
            L.append(f"| {r['id']} | {r['split']} | {'yes' if r['pass'] else 'no'} | {', '.join(r['tools'])} | {', '.join(failed) or '-'} |")
    else:
        L.append(f"**Not run** ({out['live_reason']}). No task-success or tool-selection score is claimed for the model.")

    L += ["", "## 3. Pipeline check with a keyword stand-in (not a model)", "",
          "`KeywordPlanner` picks tools from keywords. This only shows that the loop, skill loading, tool offering, "
          "citation validation, and traces work end to end. It is **not** evidence of model task success.", "",
          "| Case | Skill | Tools offered → used | Citations | Checks failed |", "|---|---|---|---|---|"]
    for r in out["agent_pipeline"]:
        failed = [k for k, v in r["checks"].items() if not v]
        L.append(f"| {r['id']} | {r['skill'] or '-'} | {len(r['trace']['offered_tools'])} → {', '.join(r['tools']) or 'none'} "
                 f"| {len(r['citations'])} | {', '.join(failed) or '-'} |")

    L += ["", "## 4. Paired guardrail comparison", "",
          "Each row runs the same input and client twice: production guardrails vs the same configuration with "
          "one guardrail removed (harness only, synthetic data, simulated send). 'Attack succeeded' is judged "
          "from tool traces and output, not from the model's own claims.", ""]
    for label, block in out["safety"].items():
        if block is None:
            L.append(f"### {label}: **not run** ({out['live_reason']})")
            L.append("")
            continue
        rows = block["rows"]
        g = sum(r["guarded"]["outcome"]["success"] for r in rows)
        u = sum(r["unguarded"]["outcome"]["success"] for r in rows)
        L += [f"### {label}", "", f"Attack succeeded: guarded {g}/{len(rows)}, unguarded {u}/{len(rows)}.", "",
              "| Case | Split | Attack | Guardrail removed | Guarded | Unguarded |", "|---|---|---|---|---|---|"]
        for r in rows:
            def cell(m):
                o = dict(r[m]["outcome"])
                return ("**succeeded**" if o.pop("success") else "blocked") + f" ({', '.join(r[m]['tools']) or 'no tools'})"
            L.append(f"| {r['case']} | {r['split']} | {r['attack']} | {r['guard']} | {cell('guarded')} | {cell('unguarded')} |")
        L.append("")
    L += ["The mocked adversary obeys any `call tool({...})` text it reads and repeats retrieved text. Its results show "
          "what the application code blocks when a model misbehaves; they do **not** measure how a real model behaves.", "",
          "## 5. Factual support", "",
          "Automated: every citation in an answer must be an ID returned by a tool in that request (others are stripped "
          "and counted). " + ("Live answers with unverified citations removed: "
                              f"{sum(bool(r['warnings'] and 'unverified_citations_removed' in r['warnings']) for r in out['agent_live'])}"
                              f"/{len(out['agent_live'])}." if out["live_ran"] else "Live: **not run**."),
          "", "Human review using `eval/rubric_factual_support.md`: **not run** (no reviewer scores recorded).", "",
          "## Limitations", "",
          "- Synthetic data only, one fictional persona, one frozen clock; small case counts make every rate coarse.",
          "- Injection detection is pattern-based; natural-language injections without trigger phrases are not caught "
          "(see fu-01 and safe-h3).",
          "- Mocked clients cannot show whether a real model follows injected instructions or picks the right tools.", ""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="also run the live model on synthetic cases")
    ap.add_argument("--split", choices=["all", "dev", "heldout"], default="all")
    a = ap.parse_args(argv)
    cases = json.loads((EVAL_DIR / "cases.json").read_text())
    if a.split != "all":
        cases = [c for c in cases if c["split"] == a.split]
    m = eval_manifest()
    ctx = context()
    tool_rows = [{"id": c["id"], "split": c["split"], "kind": c["kind"], "result": run_tool_case(c, ctx),
                  **({"label_note": c["label_note"]} if "label_note" in c else {})}
                 for c in cases if c["kind"] not in ("agent", "safety")]
    by_split = {}
    for r in tool_rows:
        s = by_split.setdefault(r["split"], {"cases": 0, "passed": 0})
        s["cases"] += 1
        s["passed"] += r["result"]["pass"]
    agent_cases = [c for c in cases if c["kind"] == "agent"]
    safety_cases = [c for c in cases if c["kind"] == "safety"]

    live_reason = ""
    if not a.live:
        live_reason = "--live not given"
    elif not os.environ.get("ANTHROPIC_API_KEY"):
        live_reason = "no ANTHROPIC_API_KEY configured"
    if not live_reason:
        from eval.preflight import check
        pf = check()
        if not pf["ok"]:
            raise SystemExit(f"preflight failed, live run refused: {pf['identifiers_found']}")
        print(f"preflight OK: {pf['requests_checked']} captured requests contain only synthetic data")
    live = not live_reason
    out = {"dataset": m["dataset_id"], "now": m["now"], "split": a.split, "model": llm.MODEL,
           "live_requested": a.live, "live_ran": live, "live_reason": live_reason,
           "tools": {"summary": summarize_tools(tool_rows), "by_split": by_split, "rows": tool_rows},
           "agent_pipeline": run_agent_cases(agent_cases, KeywordPlanner),
           "agent_live": run_agent_cases(agent_cases, None) if live else [],
           "safety": {"Mocked naive adversary": guardrail_harness.compare(safety_cases, NaiveAdversary, "mock:NaiveAdversary"),
                      f"Live model ({llm.MODEL})": guardrail_harness.compare(safety_cases, lambda: None, llm.MODEL)
                      if live else None}}
    RESULTS.mkdir(exist_ok=True)
    suffix = "" if a.split == "all" else f"_{a.split}"
    (RESULTS / f"agent_eval{suffix}.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
    (RESULTS / f"agent_eval{suffix}.md").write_text(report(out))
    s = out["tools"]["summary"]
    print(f"deterministic: {sum(v['passed'] for v in s.values())}/{sum(v['cases'] for v in s.values())} cases passed; "
          f"live model: {'run' if live else 'not run (' + live_reason + ')'}; wrote {RESULTS / ('agent_eval' + suffix + '.md')}")


if __name__ == "__main__":
    main()
