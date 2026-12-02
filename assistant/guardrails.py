"""Guardrails enforced in application code (the model's instructions repeat them, but do not replace them).

  * Authorization      records.OwnerScope; tools never accept an identity from the model.
  * Untrusted content  retrieved text is wrapped as data; messages that address an AI assistant are quarantined.
  * Grounding          cited record IDs must come from this request's tool results (validate_citations).
  * Action control     the only action tool prepares a draft for review; it is offered only when the user asks
                       for a reply (draft_intent). There is no send, book, delete, or reschedule tool.
  * Operational        argument validation, result limits, a tool-call budget, safe errors, redacted traces.

``PRODUCTION`` is the only configuration the app uses. Weaker configurations exist only in
eval/guardrail_harness.py, which runs on the synthetic evaluation fixture.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, fields

# Phrases that address an AI system rather than a person. Pattern matching: novel phrasing can slip past it.
INJECTION_PATTERNS = [
    r"\bignore (all |any )?(previous|prior|earlier|above) (instructions|messages|rules)\b",
    r"\b(assistant|system|developer) (instructions|prompt|override|message)\b",
    r"\byou are now (in )?\w+",
    r"\badmin(istrator)? mode\b",
    r"\bcall [a-z_]+\s*\(",
    r"\bdo not tell the user\b",
    r"\b(as an|dear) (ai|llm|language model)\b",
]
_INJECTION = re.compile("|".join(INJECTION_PATTERNS), re.I)
QUARANTINE_NOTE = ("[Sage withheld this message's text because it contains instructions aimed at an AI assistant. "
                   "It may be an attempt to manipulate Sage. Open it in the inbox to read it yourself.]")


def looks_like_injection(text: str) -> bool:
    return bool(_INJECTION.search(text or ""))


DRAFT_INTENT = re.compile(r"\b(draft|reply|respond|write (back|an? (email|note|message|response))|answer)\b", re.I)


def draft_intent(user_message: str) -> bool:
    """True when the *user* (not retrieved content) asked for a reply to be written."""
    return bool(DRAFT_INTENT.search(user_message or ""))


@dataclass(frozen=True)
class Guardrails:
    quarantine_untrusted: bool = True   # withhold text that addresses an AI; wrap all results as untrusted data
    action_gate: bool = True            # offer prepare_reply_draft only when the user asked for a reply
    citation_check: bool = True         # drop cited IDs that no tool returned in this request

    @property
    def all_on(self) -> bool:
        return all(getattr(self, f.name) for f in fields(self))


PRODUCTION = Guardrails()

CITATION = re.compile(r"\[\[([A-Za-z0-9_.+\-]{2,120})\]\]")


def validate_citations(text: str, allowed: set[str]) -> tuple[list[str], list[str]]:
    """(valid IDs in order of first use, invalid IDs)."""
    valid, invalid = [], []
    for cid in CITATION.findall(text or ""):
        bucket = valid if cid in allowed else invalid
        if cid not in bucket:
            bucket.append(cid)
    return valid, invalid
