"""ReAct loop: plan → act (tool calls) → reflect → maybe replan."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import llm as _llm
from .memory import LongTermMemory, ShortTermMemory
from .planner import Plan, PlanStep, make_plan
from .reflector import Critique, reflect
from .spec import Spec, parse_spec
from .tools import PUBLIC_TOOL_NAMES, REGISTRY, ToolContext, dispatch, openai_tools


@dataclass
class ToolCall:
    name: str
    args: dict
    result: str
    ok: bool


@dataclass
class Trace:
    spec: Spec
    plan: Plan = field(default_factory=list)
    calls: list[ToolCall] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    summary: str = ""
    critique: Critique | None = None
    ok: bool = False


_SYS_BASE = (
    "You are specagent, a spec-driven coding/devops agent. You operate inside a fixed "
    "workdir. Prefer small, verifiable steps. Use tools via function-calls; never emit "
    "bash as plain text. When finished, call the `done` tool with a short summary."
)

_SKILLS_DIR = Path(__file__).parent / "skills"


def load_skills(text_for_matching: str) -> list[tuple[str, str]]:
    """Return [(name, body)] of skills whose `applies_when` substrings match."""
    out: list[tuple[str, str]] = []
    if not _SKILLS_DIR.exists():
        return out
    needle = (text_for_matching or "").lower()
    for md in sorted(_SKILLS_DIR.glob("*.md")):
        raw = md.read_text("utf-8")
        fm, body = _split_front_matter(raw)
        applies = fm.get("applies_when", "")
        triggers = [t.strip().lower() for t in re.split(r"[,\n]", applies) if t.strip()]
        if not triggers or any(t in needle for t in triggers):
            out.append((md.stem, body.strip()))
    return out


def _split_front_matter(md: str) -> tuple[dict[str, str], str]:
    if not md.startswith("---"):
        return {}, md
    end = md.find("\n---", 3)
    if end == -1:
        return {}, md
    head = md[3:end].strip()
    rest = md[end + 4 :].lstrip("\n")
    fm: dict[str, str] = {}
    for line in head.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip().strip("[]")
    return fm, rest


@dataclass
class Agent:
    workdir: Path
    yes: bool = False
    max_steps: int = 20
    enable_subagents: bool = False
    depth: int = 0
    long_term: LongTermMemory | None = None
    confirm: Callable[[str], bool] | None = None
    model: str | None = None
    provider: str | None = None
    llm: Any = None
    on_event: Callable[[dict], None] | None = None  # TUI hook
    short_term: ShortTermMemory = field(default_factory=ShortTermMemory)

    def __post_init__(self) -> None:
        self.workdir = Path(self.workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        if self.llm is None:
            self.llm = _llm
        if self.long_term is None:
            self.long_term = LongTermMemory()

    # --- helpers ---------------------------------------------------------

    def _emit(self, kind: str, **payload: Any) -> None:
        if self.on_event:
            try:
                self.on_event({"kind": kind, **payload})
            except Exception:
                pass

    def _ctx(self) -> ToolContext:
        return ToolContext(
            workdir=self.workdir,
            yes=self.yes,
            interactive=False,
            enable_subagents=self.enable_subagents,
            confirm=self.confirm,
            depth=self.depth,
            max_steps=self.max_steps,
            parent=self,
            long_term=self.long_term,
        )

    def _tool_names(self, spec: Spec) -> list[str]:
        names = list(PUBLIC_TOOL_NAMES)
        if self.enable_subagents:
            names.append("spawn_subagent")
        if spec.tools_allowed:
            keep = set(spec.tools_allowed) | {"done", "ask_user"}
            names = [n for n in names if n in keep] or names
        return names

    def _build_system(self, spec: Spec, plan: Plan) -> str:
        skills = load_skills(f"{spec.intent}\n{spec.raw_markdown}")
        self._emit("skills", skills=[s for s, _ in skills])
        parts = [_SYS_BASE, f"Workdir: {self.workdir}"]
        for name, body in skills:
            parts.append(f"## Skill: {name}\n{body}")
        parts.append("## Spec\n" + (spec.raw_markdown or spec.intent))
        if plan:
            rendered = "\n".join(f"{s.id}. {s.goal}" for s in plan)
            parts.append("## Plan\n" + rendered)
        return "\n\n".join(parts)

    # --- main loop -------------------------------------------------------

    def run(self, spec: Spec | str) -> Trace:
        if isinstance(spec, str):
            spec = parse_spec(spec)

        trace = Trace(spec=spec)
        self._emit("start", spec=spec.title)

        plan = make_plan(spec, llm=self.llm, model=self.model)
        trace.plan = plan
        self._emit("plan", steps=[s.goal for s in plan])

        replans = 0
        system_msg = self._build_system(spec, plan)
        self.short_term.add("system", system_msg)
        self.short_term.add(
            "user", f"Execute the spec: {spec.title}. Use tools. End with `done`."
        )

        tool_names = self._tool_names(spec)
        tool_defs = openai_tools(tool_names)

        final_summary = ""
        for step in range(self.max_steps):
            self._emit("step", step=step + 1, of=self.max_steps)
            try:
                resp = self.llm.chat(
                    self.short_term.as_list(),
                    tools=tool_defs,
                    model=self.model,
                    provider=self.provider,
                )
            except Exception as e:  # noqa: BLE001
                self._emit("llm_error", error=str(e))
                trace.calls.append(ToolCall("_llm", {}, f"ERROR: {e}", False))
                break

            trace.tokens_in += resp.tokens_in or 0
            trace.tokens_out += resp.tokens_out or 0

            if not resp.tool_calls:
                # Model gave final prose — treat as implicit done.
                final_summary = resp.content or ""
                self.short_term.add("assistant", final_summary)
                self._emit("assistant", text=final_summary[:500])
                break

            # Record the assistant turn that requested tools.
            self.short_term.add(
                "assistant",
                resp.content or "",
                tool_calls=[
                    {
                        "id": tc.get("id", f"call_{i}"),
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for i, tc in enumerate(resp.tool_calls)
                ],
            )

            end_loop = False
            for i, tc in enumerate(resp.tool_calls):
                name = tc["name"]
                raw_args = tc.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except json.JSONDecodeError:
                    args = {}
                self._emit("tool_call", name=name, args=args)
                ok, result = dispatch(name, args, self._ctx())
                self._emit("tool_result", name=name, ok=ok, result=result[:500])
                trace.calls.append(ToolCall(name, args, result, ok))
                self.short_term.add(
                    "tool",
                    result[:4000],
                    tool_call_id=tc.get("id", f"call_{i}"),
                    name=name,
                )
                if name == "done":
                    final_summary = args.get("summary", "") or result
                    end_loop = True
            if end_loop:
                break
        else:
            self._emit("max_steps_reached")

        # Collect artifacts actually on disk.
        trace.artifacts = sorted(
            str(p.relative_to(self.workdir)) for p in self.workdir.rglob("*") if p.is_file()
        )
        trace.summary = final_summary

        critique = reflect(trace, spec, self.workdir, llm=self.llm, long_term=self.long_term, model=self.model)
        trace.critique = critique
        trace.ok = critique.ok
        self._emit("reflect", ok=critique.ok, issues=critique.issues)

        if (not critique.ok) and critique.suggest_replan and replans < 2:
            replans += 1
            self._emit("replan", attempt=replans)
            # Add critique to context and let the loop run again once.
            self.short_term.add(
                "user",
                "Reflector says the run didn't satisfy the spec. Issues: "
                + "; ".join(critique.issues)
                + ". Please fix and call `done`.",
            )
            for _step in range(max(3, self.max_steps // 2)):
                try:
                    resp = self.llm.chat(
                        self.short_term.as_list(),
                        tools=tool_defs,
                        model=self.model,
                        provider=self.provider,
                    )
                except Exception as e:  # noqa: BLE001
                    trace.calls.append(ToolCall("_llm", {}, f"ERROR: {e}", False))
                    break
                trace.tokens_in += resp.tokens_in or 0
                trace.tokens_out += resp.tokens_out or 0
                if not resp.tool_calls:
                    final_summary = resp.content or final_summary
                    break
                self.short_term.add(
                    "assistant",
                    resp.content or "",
                    tool_calls=[
                        {
                            "id": tc.get("id", f"call_r{i}"),
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": tc["arguments"]},
                        }
                        for i, tc in enumerate(resp.tool_calls)
                    ],
                )
                done_hit = False
                for i, tc in enumerate(resp.tool_calls):
                    name = tc["name"]
                    try:
                        args = json.loads(tc.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    ok, result = dispatch(name, args, self._ctx())
                    trace.calls.append(ToolCall(name, args, result, ok))
                    self.short_term.add(
                        "tool", result[:4000], tool_call_id=tc.get("id", f"call_r{i}"), name=name
                    )
                    if name == "done":
                        final_summary = args.get("summary", "") or result
                        done_hit = True
                if done_hit:
                    break
            trace.artifacts = sorted(
                str(p.relative_to(self.workdir)) for p in self.workdir.rglob("*") if p.is_file()
            )
            trace.summary = final_summary
            critique = reflect(trace, spec, self.workdir, llm=self.llm, long_term=self.long_term, model=self.model)
            trace.critique = critique
            trace.ok = critique.ok

        if self.long_term is not None:
            self.long_term.record_run(spec.title, trace.ok)

        self._emit("end", ok=trace.ok, artifacts=trace.artifacts)
        return trace


def run(
    spec: Spec | str,
    workdir: str | Path = "./artifacts",
    yes: bool = False,
    max_steps: int = 20,
    **kwargs: Any,
) -> Trace:
    """Convenience one-shot entry used by tests and notebooks."""
    agent = Agent(workdir=Path(workdir), yes=yes, max_steps=max_steps, **kwargs)
    return agent.run(spec)


# Re-export for callers that want the type near the agent.
__all__ = ["Agent", "Trace", "ToolCall", "PlanStep", "run", "load_skills", "REGISTRY"]
