"""Post-run critique: did we actually satisfy the spec?"""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .spec import Spec

if TYPE_CHECKING:
    from .memory import LongTermMemory


@dataclass
class Critique:
    ok: bool
    issues: list[str] = field(default_factory=list)
    suggest_replan: bool = False
    lessons: list[str] = field(default_factory=list)


_REFLECT_SYS = (
    "You are Reflector. Given a Spec and a Trace summary, judge whether the run met "
    "acceptance criteria. Reply as compact JSON with keys: ok (bool), issues (list of "
    "strings), suggest_replan (bool), lessons (list of strings). No prose."
)


def _check_artifacts(spec: Spec, workdir: Path) -> list[str]:
    missing: list[str] = []
    wd = workdir.resolve()
    for pattern in spec.artifacts:
        pat = pattern.strip().lstrip("-").strip()
        if not pat:
            continue
        hit = False
        for p in wd.rglob("*"):
            rel = p.relative_to(wd).as_posix()
            if fnmatch.fnmatch(rel, pat) or rel == pat or p.name == pat:
                hit = True
                break
        if not hit:
            missing.append(pat)
    return missing


def _extract_json(text: str) -> dict | None:
    if not text:
        return None
    text = text.strip()
    # Strip ```json fences if present.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return None
    return None


def reflect(
    trace: Any,
    spec: Spec,
    workdir: Path,
    llm: Any | None = None,
    long_term: LongTermMemory | None = None,
    model: str | None = None,
) -> Critique:
    missing = _check_artifacts(spec, workdir)

    summary = {
        "title": spec.title,
        "criteria": spec.acceptance_criteria,
        "artifacts_expected": spec.artifacts,
        "artifacts_missing": missing,
        "tool_calls": [
            {"name": c.name, "ok": c.ok, "result": (c.result or "")[:300]}
            for c in getattr(trace, "calls", [])[-12:]
        ],
    }

    critique = Critique(ok=not missing, issues=[], suggest_replan=bool(missing))
    if missing:
        critique.issues.append(f"missing artifacts: {missing}")

    if llm is not None:
        try:
            resp = llm.chat(
                [
                    {"role": "system", "content": _REFLECT_SYS},
                    {"role": "user", "content": json.dumps(summary, ensure_ascii=False)},
                ],
                tools=None,
                model=model,
            )
            parsed = _extract_json(resp.content or "")
            if parsed:
                critique.ok = bool(parsed.get("ok", critique.ok))
                critique.issues = list(parsed.get("issues") or critique.issues)
                critique.suggest_replan = bool(parsed.get("suggest_replan", critique.suggest_replan))
                critique.lessons = list(parsed.get("lessons") or [])
        except Exception as e:  # noqa: BLE001
            critique.issues.append(f"reflector LLM error: {e}")

    if long_term is not None:
        for lesson in critique.lessons:
            long_term.add_lesson(lesson)

    return critique
