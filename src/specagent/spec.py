"""Spec generation + lenient markdown parser."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Spec:
    title: str
    intent: str
    acceptance_criteria: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    tools_allowed: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    raw_markdown: str = ""


_SPEC_SYS = (
    "You are SpecWriter. Given a short user intent, produce a Markdown spec with "
    "these H2 sections in order: Intent, Acceptance Criteria (checkbox list), "
    "Constraints, Tools (comma-separated from: shell_exec, fs_write, fs_read, fs_list, "
    "ask_user, done), Skills (comma-separated, pick from: codegen, devops), Artifacts "
    "(bullet list of expected file paths). Start the file with '# <Title>'. Be terse."
)


def generate_spec(intent: str, llm: Any | None = None, model: str | None = None) -> str:
    """Ask the LLM to turn an intent into a Markdown spec."""
    if llm is None:
        from . import llm as _llm  # lazy to keep imports cheap
        llm = _llm
    messages = [
        {"role": "system", "content": _SPEC_SYS},
        {"role": "user", "content": intent.strip()},
    ]
    resp = llm.chat(messages, tools=None, model=model)
    content = (resp.content or "").strip()
    if not content.startswith("#"):
        # Some models ignore the format hint — wrap a minimal fallback.
        title = intent.strip().splitlines()[0][:60] or "Untitled"
        content = f"# {title}\n\n## Intent\n{intent.strip()}\n"
    return content


# --- parser ---------------------------------------------------------------

_H2 = re.compile(r"^\s*##\s+(.+?)\s*$")
_H1 = re.compile(r"^\s*#\s+(.+?)\s*$")


def _split_sections(md: str) -> tuple[str, dict[str, list[str]]]:
    title = ""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in md.splitlines():
        m1 = _H1.match(line)
        if m1 and not title:
            title = m1.group(1).strip()
            continue
        m2 = _H2.match(line)
        if m2:
            current = m2.group(1).strip().lower()
            sections[current] = []
            continue
        if current is not None:
            sections[current].append(line)
    return title, sections


def _strip_block(lines: list[str]) -> str:
    return "\n".join(lines).strip()


def _bullets(lines: list[str]) -> list[str]:
    out: list[str] = []
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        # checkbox or bullet
        m = re.match(r"^[-*]\s*(\[[ xX]\]\s*)?(.*)$", s)
        if m:
            out.append(m.group(2).strip())
    return [x for x in out if x]


def _commalist(lines: list[str]) -> list[str]:
    joined = " ".join(ln.strip() for ln in lines if ln.strip())
    if not joined:
        return []
    # Accept "a, b, c" or bullet lists.
    if joined.startswith(("-", "*")):
        return _bullets(lines)
    return [p.strip() for p in re.split(r"[,\n]", joined) if p.strip()]


def parse_spec(md: str) -> Spec:
    title, sections = _split_sections(md)

    def get(name: str) -> list[str]:
        return sections.get(name, [])

    intent = _strip_block(get("intent"))
    acceptance = _bullets(get("acceptance criteria"))
    constraints = _bullets(get("constraints"))
    tools_allowed = _commalist(get("tools"))
    skills = _commalist(get("skills"))
    artifacts = _bullets(get("artifacts"))

    return Spec(
        title=title or "Untitled",
        intent=intent,
        acceptance_criteria=acceptance,
        constraints=constraints,
        tools_allowed=tools_allowed,
        skills=skills,
        artifacts=artifacts,
        raw_markdown=md,
    )


def slugify(title: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", title.strip().lower()).strip("_")
    return s or "spec"
