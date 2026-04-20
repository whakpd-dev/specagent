"""Spawn a child Agent with a sub-spec or free-form goal."""

from __future__ import annotations

from typing import Any

from .spec import Spec, parse_spec

_MAX_DEPTH = 2


def spawn(sub_spec: Spec | str, parent_ctx: Any) -> dict:
    """Run a bounded child Agent. Returns a small result dict for the parent."""
    from .agent import Agent  # local import avoids circular at module load

    depth = getattr(parent_ctx, "depth", 0) + 1
    if depth > _MAX_DEPTH:
        return {"ok": False, "error": "max subagent depth exceeded", "depth": depth}

    if isinstance(sub_spec, str):
        spec = Spec(
            title=sub_spec[:60] or "subagent task",
            intent=sub_spec,
            raw_markdown=f"# {sub_spec[:60]}\n\n## Intent\n{sub_spec}\n",
        )
    elif isinstance(sub_spec, Spec):
        spec = sub_spec
    else:
        spec = parse_spec(str(sub_spec))

    parent_steps = getattr(parent_ctx, "max_steps", 20) or 20
    child_steps = max(3, parent_steps // 2)

    child = Agent(
        workdir=parent_ctx.workdir,
        yes=parent_ctx.yes,
        max_steps=child_steps,
        enable_subagents=False,  # no grandchildren to keep depth bounded simply
        depth=depth,
        long_term=parent_ctx.long_term,  # shared (read-only semantics)
        confirm=getattr(parent_ctx, "confirm", None),
    )
    trace = child.run(spec)
    return {
        "ok": True,
        "depth": depth,
        "steps": len(trace.calls),
        "artifacts": trace.artifacts,
        "summary": trace.summary,
    }
