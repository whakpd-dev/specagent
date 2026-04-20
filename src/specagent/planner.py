"""Turn a parsed Spec into an ordered Plan via one LLM call."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .spec import Spec
from .tools import PUBLIC_TOOL_NAMES


@dataclass
class PlanStep:
    id: int
    goal: str
    suggested_tool: str | None = None


Plan = list[PlanStep]


_PLAN_SYS = (
    "You are Planner. Given a Spec, output a numbered plan of 3-8 concrete steps. "
    "Each line MUST be 'N. <goal> [tool:<name>]'. Use only tools from this list: "
    + ", ".join(PUBLIC_TOOL_NAMES)
    + ". Keep steps small and verifiable. No prose outside the list."
)


def _fmt_spec(spec: Spec) -> str:
    parts = [f"Title: {spec.title}", f"Intent: {spec.intent}"]
    if spec.acceptance_criteria:
        parts.append("Acceptance:\n" + "\n".join(f"- {c}" for c in spec.acceptance_criteria))
    if spec.constraints:
        parts.append("Constraints:\n" + "\n".join(f"- {c}" for c in spec.constraints))
    if spec.artifacts:
        parts.append("Artifacts:\n" + "\n".join(f"- {a}" for a in spec.artifacts))
    if spec.tools_allowed:
        parts.append("Tools allowed: " + ", ".join(spec.tools_allowed))
    return "\n".join(parts)


_LINE = re.compile(r"^\s*(\d+)[.)]\s*(.+?)\s*(?:\[tool:\s*([a-z_]+)\s*\])?\s*$")


def parse_plan(text: str) -> Plan:
    steps: Plan = []
    for line in (text or "").splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        idx = int(m.group(1))
        goal = m.group(2).strip().rstrip(".")
        tool = m.group(3)
        if tool and tool not in PUBLIC_TOOL_NAMES:
            tool = None
        steps.append(PlanStep(id=idx, goal=goal, suggested_tool=tool))
    # Renumber to be monotonic starting at 1.
    for i, s in enumerate(steps, 1):
        s.id = i
    return steps


def make_plan(spec: Spec, llm: Any | None = None, model: str | None = None) -> Plan:
    if llm is None:
        from . import llm as _llm
        llm = _llm
    messages = [
        {"role": "system", "content": _PLAN_SYS},
        {"role": "user", "content": _fmt_spec(spec)},
    ]
    resp = llm.chat(messages, tools=None, model=model)
    plan = parse_plan(resp.content or "")
    if not plan:
        # Degrade gracefully: at minimum, write artifacts and finish.
        plan = [
            PlanStep(1, "Draft each artifact and write it with fs_write", "fs_write"),
            PlanStep(2, "Verify artifacts with fs_list / shell tests", "fs_list"),
            PlanStep(3, "Call done with a one-line summary", "done"),
        ]
    return plan
