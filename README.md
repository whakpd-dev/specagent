# specagent

> Minimal CLI/TUI agent for **code generation + DevOps**, built with **Spec-Driven Development**.
> The spec is the source of truth. Code is generated from the spec by an AI coding agent — humans only edit [`SPEC.md`](./SPEC.md).

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/whakpd-dev/specagent/blob/main/notebooks/colab_demo.ipynb)
[![CI](https://github.com/whakpd-dev/specagent/actions/workflows/ci.yml/badge.svg)](https://github.com/whakpd-dev/specagent/actions/workflows/ci.yml)

---

## What it is

A compact agent with the standard pieces you expect, nothing more:

| piece         | where                                  |
|---------------|----------------------------------------|
| tools         | `src/specagent/tools.py` (6 builtins)  |
| memory        | `src/specagent/memory.py` (short+long) |
| planning      | `src/specagent/planner.py`             |
| reflection    | `src/specagent/reflector.py`           |
| skills        | `src/specagent/skills/*.md`            |
| sub-agents    | `src/specagent/subagent.py`            |
| LLM layer     | `src/specagent/llm.py` (litellm)       |
| CLI / TUI     | `src/specagent/cli.py` (Typer + Rich)  |

Two demo domains: **code generation** and **DevOps** (bash scripts, terminal).

## The SDD loop

```
NL intent  ─►  SpecWriter  ─►  SPEC.md  ─►  Planner  ─►  Agent(tools)  ─►  Reflector  ─►  artifacts/
                                    ▲                                              │
                                    └──────────── re-plan (≤2) ────────────────────┘
```

- `specagent spec "..."` — turn intent into a `*.spec.md`.
- `specagent build <spec>` — execute a spec.
- `specagent run "..."` — do both in one shot.

And meta: the whole implementation is regenerated from `SPEC.md` via `bash scripts/build_from_spec.sh` (AutoAgent-style).

## Quickstart

### Local

```bash
git clone https://github.com/whakpd-dev/specagent
cd specagent
pip install -e ".[dev]"
cp .env.example .env            # put a GROQ/Gemini/OpenAI/OpenRouter key
specagent doctor                # verify provider
specagent run "create a FastAPI hello app with a /health endpoint and a pytest smoke test" \
    --workdir ./artifacts/demo1 --yes
```

### Google Colab (one click)

Open [`notebooks/colab_demo.ipynb`](./notebooks/colab_demo.ipynb) via the badge above. It installs the package, sets a key, and runs both demos.

## CLI

```
specagent spec   <INTENT>     [--out specs/<slug>.spec.md]
specagent build  <SPEC_PATH>  [--workdir ./artifacts] [--yes]
specagent run    <INTENT>     [--workdir ./artifacts] [--yes]
specagent tools
specagent skills
specagent memory (show|clear)
specagent doctor
```

Global flags: `--model`, `--provider`, `--verbose/-v`, `--dry-run`, `--max-steps`.

## LLM providers

Autodetected from env (first non-empty wins):

1. `GROQ_API_KEY` → `groq/llama-3.3-70b-versatile` *(default, free tier, fast)*
2. `GEMINI_API_KEY` → `gemini/gemini-2.0-flash`
3. `OPENAI_API_KEY` → `openai/gpt-4o-mini`
4. `OPENROUTER_API_KEY` → `openrouter/anthropic/claude-3.5-haiku`

Override: `--model groq/llama-3.1-8b-instant` or `SPECAGENT_MODEL=...`.

## Safety (read this before `--yes`)

- Shell **denylist**: `rm -rf /`, fork bombs, `mkfs`, `dd if=`, `curl | bash`, `sudo`, writes outside workdir.
- Shell **allowlist** (ON by default): only common dev binaries as `argv[0]`.
- All fs writes confined to `--workdir`.
- Every `shell_exec` prompts unless `--yes`.

See `SPEC.md` §9.

## Project layout

```
specagent/
├── SPEC.md                       ← source of truth
├── scripts/build_from_spec.sh    ← AutoAgent bootstrap
├── src/specagent/…               ← generated from SPEC.md
├── specs/examples/…              ← sample specs you can `build`
├── notebooks/colab_demo.ipynb
└── tests/test_smoke.py
```

## Regenerate from spec

```bash
CODING_AGENT=cursor-agent bash scripts/build_from_spec.sh
# or:   CODING_AGENT=aider   bash scripts/build_from_spec.sh
# or:   CODING_AGENT=claude  bash scripts/build_from_spec.sh
```

Edit `SPEC.md`, re-run the script, `pytest`, commit.

## License

MIT.
