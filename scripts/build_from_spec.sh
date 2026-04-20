#!/usr/bin/env bash
# build_from_spec.sh — the AutoAgent bootstrap step.
#
# This script feeds SPEC.md to an external AI coding agent (cursor-agent,
# aider, claude code, gemini cli, etc.) and asks it to regenerate all code
# under src/, tests/ and scripts/ *without modifying SPEC.md*.
#
# Humans are expected to edit SPEC.md only. Re-running this script rebuilds
# the implementation from the spec. This is how this repo was bootstrapped.
set -euo pipefail

: "${CODING_AGENT:=cursor-agent}"   # cursor-agent | aider | claude | gemini
: "${CODING_MODEL:=auto}"

if ! command -v "$CODING_AGENT" >/dev/null 2>&1; then
  echo "[build_from_spec] CODING_AGENT='$CODING_AGENT' not found on PATH." >&2
  echo "   Install one of: cursor-agent, aider, claude, gemini CLI." >&2
  echo "   Or: CODING_AGENT=<bin> bash scripts/build_from_spec.sh" >&2
  exit 127
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PROMPT=$(cat <<'EOF'
You are the BUILDER. Read SPEC.md as the single source of truth.

Your job:
  1. (Re)generate everything under src/specagent/, tests/, scripts/ and
     notebooks/colab_demo.ipynb so the spec's §18 checklist passes.
  2. Do NOT edit SPEC.md. If the spec is ambiguous, choose the smallest
     working interpretation and note assumptions in code comments.
  3. Keep requirements.txt and pyproject.toml deps in sync with §16.
  4. After generating, run: `pip install -e ".[dev]"` then `pytest -q`.
     Iterate until tests pass.
  5. Respect safety in §9 — real shell execution must go through the
     allowlist/denylist and confirmation flow.

Output: edits to files. No prose. No modifications to SPEC.md.
EOF
)

echo "[build_from_spec] agent=$CODING_AGENT model=$CODING_MODEL"
exec "$CODING_AGENT" --model "$CODING_MODEL" --prompt "$PROMPT"
