---
tags: [devops]
applies_when: "bash, shell, script, docker, container, ci, pipeline, deploy, install, setup, venv, systemd, cron, make, Makefile"
---

# Skill: DevOps

Guidance injected when the spec smells like infra / shell / pipelines.

## Shell scripts: non-negotiables

- Start with `#!/usr/bin/env bash` and `set -euo pipefail`.
- Set `IFS=$'\n\t'` if you loop over output.
- Quote all variable expansions: `"$var"`, `"${arr[@]}"`.
- Prefer `printf` over `echo -e`.
- Use `command -v foo >/dev/null 2>&1` for prerequisite checks.

## Idempotency

- Scripts should be safe to run twice. Check before create (`[ -d venv ] || python -m venv venv`).
- Destructive ops must support `--dry-run` and gate behind `confirm()` unless `--yes`.
- Prefer declarative tools (Make, Dockerfile) over imperative chains when a target is re-entrant.

## Safety

- Never `curl | bash`. Pin checksums for downloaded binaries.
- Never `rm -rf "$VAR/"` — verify `$VAR` is non-empty first.
- Don't `sudo` inside scripts meant for CI; require the caller to have privileges.

## Verification before `done`

- [ ] `bash -n script.sh` passes.
- [ ] Shellcheck clean (if available).
- [ ] Script runs twice without changing state the second time.
- [ ] Exit code is non-zero on any failure path.
