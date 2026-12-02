"""Load skill folders (skills/<name>/skill.md) and pick the one that matches a request.

A skill's front matter declares its triggers, the trusted context it needs, the tools it may use, and an
output template. The agent adds the skill's instructions and template to the system prompt, limits the
offered tools to the skill's list, and records the skill in the trace.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"


@dataclass(frozen=True)
class Skill:
    name: str
    version: str
    triggers: tuple[str, ...]
    required_context: tuple[str, ...]
    tools: tuple[str, ...]
    instructions: str
    template: str

    @property
    def tag(self) -> str:
        return f"{self.name}@{self.version}"

    def matches(self, message: str) -> bool:
        text = re.sub(r"\s+", " ", message.lower().replace("’", "'"))
        return any(t in text for t in self.triggers)


def _front_matter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise ValueError("skill.md must start with a --- front matter block")
    meta = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        value = value.strip()
        meta[key.strip()] = json.loads(value) if value.startswith("[") else value
    return meta, m.group(2).strip()


def load_skill(folder: Path) -> Skill:
    meta, body = _front_matter((folder / "skill.md").read_text())
    template = (folder / meta["template"]).read_text().strip() if meta.get("template") else ""
    return Skill(name=meta["name"], version=str(meta.get("version", "1")),
                 triggers=tuple(t.lower() for t in meta.get("triggers", [])),
                 required_context=tuple(meta.get("required_context", [])), tools=tuple(meta.get("tools", [])),
                 instructions=body, template=template)


@lru_cache
def all_skills() -> tuple[Skill, ...]:
    return tuple(load_skill(p.parent) for p in sorted(SKILLS_DIR.glob("*/skill.md")))


def match(message: str) -> Skill | None:
    return next((s for s in all_skills() if s.matches(message)), None)
