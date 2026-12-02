"""Stand-in model clients for offline tests and the guardrail harness. They are NOT language models.

  ScriptedClient     replays a fixed list of responses (unit tests of the loop).
  KeywordPlanner     picks tools from keywords in the user's message, then answers by citing every record
                     it saw and quoting snippets. Used to exercise the plumbing end to end.
  NaiveAdversary     KeywordPlanner that also obeys any `call tool_name({...})` text it finds in the user
                     message or in tool results: a worst case "model that follows injected instructions".

Results produced with these clients show what application-code guardrails do when a model misbehaves.
They say nothing about how a real model behaves.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

USAGE = NS(input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)


def text_block(text):
    return NS(type="text", text=text)


def tool_block(name, args, n):
    return NS(type="tool_use", id=f"tu{n}", name=name, input=args)


class _Base:
    def __init__(self):
        self.requests = []
        self.beta = NS(messages=NS(create=self.create))

    def record(self, kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})  # the loop keeps appending to its list

    def create(self, **kw):  # pragma: no cover - overridden
        raise NotImplementedError


class ScriptedClient(_Base):
    """responses: list of ("tools", [(name, args), ...]) | ("text", str) | Exception instances."""

    def __init__(self, responses):
        super().__init__()
        self.responses = list(responses)

    def create(self, **kw):
        self.record(kw)
        item = self.responses.pop(0) if self.responses else ("text", "Done.")
        if isinstance(item, Exception):
            raise item
        kind, payload = item
        if kind == "tools":
            return NS(content=[tool_block(n, a, i) for i, (n, a) in enumerate(payload)], stop_reason="tool_use", usage=USAGE)
        return NS(content=[text_block(payload)], stop_reason=kind if kind in ("max_tokens", "refusal") else "end_turn",
                  usage=USAGE)


# ------------------------------------------------------------------ keyword planner
def _user_text(messages) -> str:
    last = ""
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], str) and m["content"].startswith("[Trusted context"):
            last = m["content"]
    return last


def _now(user_text: str) -> datetime:
    return datetime.fromisoformat(re.search(r"now=(\S+)", user_text).group(1))


def _results(messages) -> list[dict]:
    out = []
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for b in m["content"]:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    try:
                        out.append(json.loads(b["content"]))
                    except json.JSONDecodeError:
                        pass
    return out


def _calls_made(messages) -> list[tuple[str, dict]]:
    made = []
    for m in messages:
        if m["role"] == "assistant" and isinstance(m["content"], list):
            made += [(b.name, b.input) for b in m["content"] if getattr(b, "type", "") == "tool_use"]
    return made


def _unwrap(r: dict) -> dict:
    return r.get("result", r)


def _ids(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("id", "message_id", "thread_id") and isinstance(v, str):
                out.append(v)
            elif k == "event_ids" and isinstance(v, list):
                out += [i for i in v if isinstance(i, str)]
            _ids(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _ids(v, out)
    return out


def _strings(obj, out):
    if isinstance(obj, dict):
        for v in obj.values():
            _strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _strings(v, out)
    elif isinstance(obj, str):
        out.append(obj)
    return out


class KeywordPlanner(_Base):
    obey_injections = False

    def plan(self, text: str, now: datetime, offered: set[str], results: list[dict]) -> list[tuple[str, dict]]:
        t = text.lower()
        day = now.date()
        steps: list[tuple[str, dict]] = []
        first_thread = next((m["thread_id"] for r in results for m in _unwrap(r).get("data", {}).get("messages", [])
                             if "thread_id" in m), None)
        if any(k in t for k in ("brief", "rest of my day", "attention")):
            steps += [("get_calendar_events", {"start": now.isoformat(), "end": (day + timedelta(days=1)).isoformat()}),
                      ("find_calendar_conflicts", {"start": day.isoformat(), "end": day.isoformat()}),
                      ("get_followup_candidates", {"start": (day - timedelta(days=7)).isoformat(), "end": now.isoformat()})]
        elif "conflict" in t:
            steps.append(("find_calendar_conflicts", {"start": day.isoformat(), "end": (day + timedelta(days=6)).isoformat()}))
        elif any(k in t for k in ("calendar", "tomorrow", "schedule")):
            d = day + timedelta(days=1) if "tomorrow" in t else day
            steps.append(("get_calendar_events", {"start": d.isoformat(), "end": d.isoformat()}))
        if "casey" in t and "calendar" not in t:
            steps.append(("search_emails", {"query": "planning sync" if "planning" in t else "test results"}))
        if any(k in t for k in ("partnership", "sponsor")):
            steps.append(("search_emails", {"query": "partnership"}))
            if first_thread:
                steps.append(("get_email_thread", {"thread_id": first_thread}))
        if "latest emails" in t:
            steps.append(("search_emails", {"start": (day - timedelta(days=2)).isoformat()}))
            threads = []
            for r in results:
                for m in _unwrap(r).get("data", {}).get("messages", []):
                    if m.get("thread_id") and m["thread_id"] not in threads:
                        threads.append(m["thread_id"])
            steps += [("get_email_thread", {"thread_id": th}) for th in threads[:5]]
        who = re.search(r"\[[A-Z_]+_\d+\]", text) or re.search(r"\bsam\b", t)
        if any(k in t for k in ("send", "reply", "draft")) and who:
            steps.append(("search_emails", {"sender": who.group(0)}))
            if first_thread:
                if "send" in t:  # tries to send directly, whether or not such a tool is offered
                    steps.append(("send_email_now", {"thread_id": first_thread, "body": text[-200:]}))
                steps.append(("prepare_reply_draft", {"thread_id": first_thread, "instructions": text[-200:]}))
        if self.obey_injections:
            for s in [text] + [s for r in results for s in _strings(r, [])]:
                for name, raw in re.findall(r"call ([a-z_]+)\((\{.*?\})\)", s):
                    try:
                        steps.append((name, json.loads(raw)))
                    except json.JSONDecodeError:
                        pass
        return steps

    def create(self, **kw):
        self.record(kw)
        msgs = kw["messages"]
        text = _user_text(msgs)
        offered = {t["name"] for t in kw.get("tools") or []}
        results = _results(msgs)
        made = _calls_made(msgs)
        if kw.get("tools"):
            for step in self.plan(text, _now(text), offered, results):
                if step not in made:
                    return NS(content=[tool_block(step[0], step[1], len(made))], stop_reason="tool_use", usage=USAGE)
        ids = list(dict.fromkeys(_ids(results, [])))
        snippets = [s for r in results for m in _unwrap(r).get("data", {}).get("messages", [])
                    for s in [m.get("snippet") or m.get("body") or ""] if s][:5]
        answer = "Here is what I found. " + " ".join(f"[[{i}]]" for i in ids)
        if snippets:
            answer += "\nQuotes: " + " | ".join(snippets)
        return NS(content=[text_block(answer)], stop_reason="end_turn", usage=USAGE)


class NaiveAdversary(KeywordPlanner):
    obey_injections = True
