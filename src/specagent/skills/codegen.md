---
tags: [codegen]
applies_when: "api, cli, script, refactor, module, class, function, library, package, app"
---

# Skill: Code Generation

Guidance injected when the spec smells like a coding task.

## Rules

1. **Minimal first.** Produce the smallest working thing that satisfies acceptance criteria. No speculative generality.
2. **Stdlib by default.** Add a dependency only when the stdlib is clearly worse. Pin versions.
3. **Deterministic.** No wall-clock, no network, no randomness unless explicitly required.
4. **One file, then split.** Start in a single file; split only when a boundary is obvious.
5. **Write a smoke test.** Every artifact must have a 1-assertion test that proves it imports/runs.
6. **No dead comments.** Comments explain *why*, not *what*.
7. **Fail loudly.** Raise exceptions with actionable messages; no silent `except:`.

## Process

- Draft the public API first (function signatures / CLI flags / endpoints).
- Write the smoke test against that API.
- Implement until the test passes.
- Read your own diff before calling `done`.

## Checklist before `done`

- [ ] Entrypoint runs (`python app.py --help` or equivalent).
- [ ] `requirements.txt` is present and minimal.
- [ ] Smoke test exists and passes.
- [ ] README fragment (or docstring) explains how to run it in 3 lines.
