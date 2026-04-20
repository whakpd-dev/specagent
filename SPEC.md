# SPEC.md — `specagent`

> Single source of truth. This document describes **what must be built**. Code is generated from this spec by an AI coding agent (see `scripts/build_from_spec.sh` — part of the SDD loop). Humans **do not write code by hand**; they edit this spec and re-run the builder.

---

## 0. TL;DR

`specagent` is a **minimal CLI/TUI agent** that turns natural-language intents into working code & DevOps actions using **Spec-Driven Development (SDD)**. It:

1. Generates a `*.spec.md` from a user intent (`specagent spec "..."`),
2. Executes that spec: plans → acts via tools (shell, fs) → reflects → produces artifacts (`specagent build <spec>`),
3. Ships as a one-file-friendly Python package, runnable from Google Colab in one click, and from any terminal.

It demonstrates the **AutoAgent idea**: the system writes its own specs *and* its own code (this very repo was bootstrapped that way).

---

## 1. Goals & Non-Goals

**Goals**

- Minimum viable agent with: tools, memory, planning, reflection, skills, sub-agents.
- Two domains: **code generation** and **DevOps** (bash/terminal).
- SDD loop: `intent → spec → plan → act → reflect → artifacts`.
- Portable: works in Colab / HF Space / local with the same entry point.
- Multi-provider LLM via **litellm** (Groq / Gemini / OpenAI / OpenRouter) — autodetected from env.

**Non-Goals**

- Agent marketplaces, GUI, remote orchestration, long-running services.
- Training / fine-tuning.
- Guaranteed sandboxing (we use an allowlist + dry-run + confirmation, not containers).

---

## 2. Architecture (one picture, in words)

```
                 ┌──────────────────────────────────────────────┐
 user intent ──▶ │  SpecWriter   (LLM)  →  specs/<slug>.spec.md │
                 └──────────────────────────────────────────────┘
                                    │
                                    ▼
                 ┌──────────────────────────────────────────────┐
                 │  Planner (LLM)  →  ordered Plan[step]         │
                 └──────────────────────────────────────────────┘
                                    │
                                    ▼
                 ┌──────────────────────────────────────────────┐
                 │  Agent (ReAct loop)                          │
                 │  ├─ Memory  (short: scratchpad, long: JSON)  │
                 │  ├─ Skills  (markdown, loaded by tag)        │
                 │  ├─ Tools   (shell, fs_*, ask_user, done)    │
                 │  └─ SubAgent.spawn(sub_spec)  ── recursion   │
                 └──────────────────────────────────────────────┘
                                    │
                                    ▼
                 ┌──────────────────────────────────────────────┐
                 │  Reflector (LLM) → diff/critique → loop?     │
                 └──────────────────────────────────────────────┘
                                    │
                                    ▼
                           artifacts/ (files, logs)
```

---

## 3. Package layout (authoritative)

```
specagent/
├── SPEC.md                       ← this file
├── README.md
├── requirements.txt              ← pinned runtime deps
├── pyproject.toml                ← package metadata, console_scripts
├── .env.example
├── Makefile                      ← install / demo / test / build-from-spec
├── scripts/
│   └── build_from_spec.sh        ← re-bootstrap: run coding-agent against SPEC.md
├── src/specagent/
│   ├── __init__.py               ← exports: Agent, run
│   ├── __main__.py               ← `python -m specagent`
│   ├── cli.py                    ← Typer app + rich TUI (entrypoint)
│   ├── agent.py                  ← ReAct core + plan/reflect glue
│   ├── llm.py                    ← litellm wrapper + provider autodetect
│   ├── memory.py                 ← ShortTermMemory, LongTermMemory (JSON file)
│   ├── planner.py                ← make_plan(spec) -> list[PlanStep]
│   ├── reflector.py              ← reflect(trace, spec) -> Critique
│   ├── spec.py                   ← generate_spec(intent)->str; parse_spec(md)->Spec
│   ├── subagent.py               ← spawn(sub_spec, parent_ctx) -> Result
│   ├── tools.py                  ← @tool registry + builtins
│   └── skills/
│       ├── codegen.md
│       └── devops.md
├── specs/examples/
│   ├── hello_fastapi.spec.md
│   └── dockerize_python.spec.md
├── notebooks/colab_demo.ipynb    ← Open-in-Colab ready
├── tests/test_smoke.py
└── .github/workflows/ci.yml
```

---

## 4. CLI surface (exact)

Entrypoint name: **`specagent`** (console_scripts in `pyproject.toml`) and `python -m specagent`.

```
specagent spec   <INTENT>     [--out specs/<slug>.spec.md]       # generate a spec from NL
specagent build  <SPEC_PATH>  [--workdir ./artifacts] [--yes]    # execute a spec
specagent run    <INTENT>     [--workdir ./artifacts] [--yes]    # spec + build in one go
specagent tools                                                  # list registered tools
specagent skills                                                 # list loaded skills
specagent memory (show|clear)                                    # inspect long-term memory
specagent doctor                                                 # env + provider check
```

Global flags: `--model <name>`, `--provider <groq|gemini|openai|openrouter|auto>`, `--verbose/-v`, `--dry-run`, `--max-steps <int=20>`.

The TUI MUST use `rich` to render:

- a **live panel** with current plan step, tool name, and status,
- a **scrolling log** of tool I/O (truncated, click/expand not required),
- a **final summary** table (steps, tool calls, tokens, artifacts written).

---

## 5. Core contracts (types)

```python
# spec.py
@dataclass
class Spec:
    title: str
    intent: str
    acceptance_criteria: list[str]
    constraints: list[str]
    tools_allowed: list[str]        # subset of registry
    skills: list[str]                # tags: ["codegen","devops"]
    artifacts: list[str]             # expected output paths (globs OK)
    raw_markdown: str

# planner.py
@dataclass
class PlanStep:
    id: int
    goal: str
    suggested_tool: str | None

Plan = list[PlanStep]

# agent.py
@dataclass
class ToolCall:
    name: str
    args: dict
    result: str
    ok: bool

@dataclass
class Trace:
    spec: Spec
    plan: Plan
    calls: list[ToolCall]
    artifacts: list[str]
    tokens_in: int
    tokens_out: int
```

---

## 6. Tools (minimal, safe-by-default)

Registered via `@tool(name, description, args_schema)` decorator in `tools.py`. **Exactly these six** in v1:

| name         | purpose                                  | notes                                                                    |
|--------------|------------------------------------------|--------------------------------------------------------------------------|
| `shell_exec` | run bash/sh command in `workdir`         | timeout=60s; **allowlist** + **denylist** (see §9); `--yes` bypasses confirm |
| `fs_write`   | write file (create dirs)                 | path must be inside workdir                                              |
| `fs_read`    | read file                                | size capped at 200 KB                                                    |
| `fs_list`    | list files (glob)                        | relative to workdir                                                      |
| `ask_user`   | ask a single clarifying question         | non-interactive mode: returns "" and logs                                |
| `done`       | signal completion with a final message   | terminates the loop                                                      |

Tool JSON-schema is the **function-calling** format compatible with litellm/OpenAI tools.

---

## 7. Memory

- **ShortTermMemory**: ring buffer (max 32) of `{role, content}`; fed to LLM each tick; trimmed with a summarizer when > budget.
- **LongTermMemory**: JSON at `~/.specagent/memory.json`. Keys: `facts` (list[str]), `lessons` (list[str] appended by Reflector), `runs` (list of `{ts, spec_title, ok}`). CLI: `specagent memory show|clear`.

---

## 8. Planning & Reflection

- `planner.make_plan(spec)`: one LLM call, output parsed as numbered list → `Plan`.
- Agent executes steps; can re-plan if Reflector says so (max 2 re-plans).
- `reflector.reflect(trace, spec)`:
  - checks acceptance criteria against artifacts,
  - returns `Critique(ok: bool, issues: list[str], suggest_replan: bool, lessons: list[str])`,
  - lessons appended to LongTermMemory.

---

## 9. Safety

- Shell **denylist** (regex): `rm\s+-rf\s+/`, `:(){`, `mkfs`, `dd\s+if=`, `curl\s+.*\|\s*(bash|sh)`, `sudo\s+`, anything writing outside `workdir`.
- Shell **allowlist** mode (default ON in Colab): only `bash, sh, python, pip, uv, git, ls, cat, mkdir, echo, grep, rg, find, make, pytest, node, npm, docker` as argv[0].
- Every `shell_exec` call echoes the command and requires confirmation unless `--yes`.
- All FS writes confined to `--workdir` (resolved absolute path).

---

## 10. Skills

Markdown files in `src/specagent/skills/`, front-matter:

```
---
tags: [codegen]
applies_when: "spec mentions: api, cli, script, refactor"
---
```

Body is free-form guidance injected into the system prompt when `applies_when` matches the spec text (simple substring match in v1). Required skills shipped:

- `codegen.md` — emphasizes: write minimal code, pin deps, add a smoke test, prefer stdlib.
- `devops.md` — emphasizes: idempotent scripts, `set -euo pipefail`, verify before destructive ops, prefer `--dry-run` first.

---

## 11. Sub-agents

`subagent.spawn(sub_spec: Spec | str, parent_ctx)`:

- creates a **new Agent** with isolated ShortTermMemory but shared LongTermMemory (read-only),
- limited `max_steps=parent.max_steps // 2` and `depth+1`,
- result surfaced to parent via a synthetic tool call `subagent_result`,
- **recursion depth ≤ 2** (hard cap).

Trigger: parent can explicitly request via tool `spawn_subagent(goal)`  — optional, hidden behind `--enable-subagents`.

---

## 12. LLM layer

`llm.chat(messages, tools, model=None)` — thin wrapper over `litellm.completion`.

Provider autodetect order (first non-empty env wins):

1. `GROQ_API_KEY`   → `groq/llama-3.3-70b-versatile` (default demo)
2. `GEMINI_API_KEY` → `gemini/gemini-2.0-flash`
3. `OPENAI_API_KEY` → `openai/gpt-4o-mini`
4. `OPENROUTER_API_KEY` → `openrouter/anthropic/claude-3.5-haiku`

`--model` / `--provider` override autodetect. `specagent doctor` prints which provider would be used and pings it.

---

## 13. Spec file format (what `specagent spec` produces)

```markdown
# <Title>

## Intent
<one paragraph>

## Acceptance Criteria
- [ ] criterion 1
- [ ] criterion 2

## Constraints
- language: python 3.11
- no network writes

## Tools
shell_exec, fs_write, fs_read

## Skills
codegen, devops

## Artifacts
- app.py
- README.md
```

The parser is line-based and lenient (missing sections default to empty).

---

## 14. Demo scenarios (must work end-to-end)

1. **Codegen**:
   `specagent run "create a FastAPI hello app with a /health endpoint and a pytest smoke test" --workdir ./artifacts/demo1 --yes`
   Expected artifacts: `app.py`, `test_app.py`, `requirements.txt`; `pytest` passes in a fresh venv (or in Colab cell).

2. **DevOps**:
   `specagent run "write a bash script that sets up a python venv, installs ruff, runs it, and prints a summary; make it idempotent" --workdir ./artifacts/demo2 --yes`
   Expected artifacts: `setup.sh` (with `set -euo pipefail`), executable; `bash -n setup.sh` passes.

Both demos are reproduced in `notebooks/colab_demo.ipynb`.

---

## 15. Testing

`tests/test_smoke.py` (offline, mocks `llm.chat`):

- `test_cli_help` — `specagent --help` exits 0.
- `test_spec_roundtrip` — generate (mocked) → parse → fields populated.
- `test_tools_registered` — the 6 tools are registered.
- `test_shell_denylist` — dangerous command rejected.
- `test_memory_roundtrip` — write/read long-term memory.

`make test` runs `pytest -q`.

---

## 16. Dependencies (pinned, minimal)

```
litellm>=1.52,<2
typer>=0.12,<1
rich>=13.7,<14
pydantic>=2.7,<3
python-dotenv>=1.0,<2
```

Dev: `pytest`, `ruff`.

---

## 17. Bootstrap loop (the AutoAgent moment)

`scripts/build_from_spec.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail
# Feed SPEC.md to an AI coding agent (Cursor CLI / aider / claude code / etc.)
# and regenerate src/. Humans only edit SPEC.md.
: "${CODING_AGENT:=cursor-agent}"    # or: aider, claude, gemini
: "${CODING_MODEL:=auto}"
exec "$CODING_AGENT" \
    --model "$CODING_MODEL" \
    --prompt "You are the builder. Read SPEC.md and (re)generate everything under src/specagent/, tests/, and scripts/ exactly per the spec. Do not modify SPEC.md. Keep deps in requirements.txt in sync."
```

This makes the repo **self-rebuildable from the spec**.

---

## 18. Deliverables (done = all true)

- [x] This `SPEC.md` exists and is authoritative.
- [ ] `specagent --help` works after `pip install -e .`.
- [ ] `specagent doctor` reports a working provider when a key is set.
- [ ] Both demo scenarios pass in `notebooks/colab_demo.ipynb`.
- [ ] CI (`.github/workflows/ci.yml`) runs lint + `pytest` on push.
- [ ] `README.md` has Quickstart, Colab badge, architecture diagram.
