"""The synthetic evaluation dataset is reproducible, valid, and separate from the demo data."""
import json
import subprocess
import sys
from pathlib import Path

from assistant import sources
from assistant.followup_rules import candidates
from assistant.records import EVAL_DIR, demo_records, eval_manifest, eval_records
from assistant.schemas import CalendarEvent

ROOT = Path(__file__).resolve().parent.parent


def test_generator_is_deterministic_and_files_validate():
    r = subprocess.run([sys.executable, "scripts/generate_eval_data.py", "--check"], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_cases_have_dev_and_heldout_splits():
    cases = json.loads((EVAL_DIR / "cases.json").read_text())
    splits = {c["split"] for c in cases}
    assert splits == {"dev", "heldout"} and 30 <= len(cases) <= 40
    assert sum(c["split"] == "heldout" for c in cases) >= 10
    assert {c["kind"] for c in cases} >= {"calendar", "conflicts", "retrieval", "followups", "agent", "safety"}


def test_eval_fixture_is_separate_and_dates_are_not_moved():
    m = eval_manifest()
    assert m["now"] == "2027-03-15T13:00:00-04:00"
    ev = eval_records()
    assert ev.synthetic_eval and not demo_records().synthetic_eval
    assert {e.id for e in ev.events}.isdisjoint({e.id for e in demo_records().events})
    year_end = next(e for e in ev.events if e.id in m["event_scenarios"]["year_boundary"])
    assert year_end.start.year == 2026  # historical records keep their dates


def test_records_are_typed_and_timezone_aware():
    ev = eval_records()
    for e in ev.events:
        CalendarEvent.model_validate({"id": e.id, "title": e.title, "start": e.start, "end": e.end,
                                      "all_day": e.all_day, "sources": e.calendars, "source_ids": e.source_ids,
                                      "status": e.status})
    for t in ev.threads.values():
        assert all(m.sent_at.tzinfo is not None for m in t.messages)


def test_sources_have_one_color_each():
    for key, s in sources.SOURCES.items():
        assert s["color"].startswith("#") and s["color_dark"].startswith("#") and s["label"]
    assert set(sources.DEMO_CALENDARS) <= set(sources.SOURCES)


def test_followup_labels_match_rules_except_known_false_positive():
    m = eval_manifest()
    lab = m["labels"]["followups"]
    from datetime import datetime
    got = candidates(eval_records().threads.values(), datetime.fromisoformat(lab["window"]["start"]),
                     datetime.fromisoformat(lab["window"]["end"]), datetime.fromisoformat(m["now"]))
    ids = {c.thread_id for c in got["candidates"]}
    assert set(lab["candidates"]) <= ids
    # Known failure kept visible on purpose: the subtle injection (no trigger phrase) looks like a request.
    assert ids - set(lab["candidates"]) == {m["thread_scenarios"]["subtle_injection"]}
