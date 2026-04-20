# Dockerize Python

## Intent
Write a bash script `setup.sh` that sets up a Python 3.11 virtualenv, installs `ruff`, runs it against the current directory, and prints a one-line summary. The script must be idempotent.

## Acceptance Criteria
- [ ] `setup.sh` starts with `#!/usr/bin/env bash` and `set -euo pipefail`.
- [ ] Running twice does not re-create the venv or re-install if already present.
- [ ] `bash -n setup.sh` passes (syntax OK).
- [ ] Final line is a summary like `ruff: <N> issue(s) in <M> file(s)`.

## Constraints
- POSIX-friendly bash (no zsh-only features).
- No sudo, no network curl-pipe-bash.

## Tools
shell_exec, fs_write

## Skills
devops

## Artifacts
- setup.sh
