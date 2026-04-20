"""Tool registry + six built-in tools.

Safety is enforced here at the tool boundary (SPEC §9). Callers pass a
`workdir` and `yes` flag; tools refuse to leave the workdir or run denylisted
shell commands regardless of what the LLM asks for.
"""

from __future__ import annotations

import fnmatch
import re
import shlex
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# --- registry -------------------------------------------------------------


@dataclass
class ToolSpec:
    name: str
    description: str
    args_schema: dict
    func: Callable[..., Any]

    def openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_schema,
            },
        }


REGISTRY: dict[str, ToolSpec] = {}


def tool(name: str, description: str, args_schema: dict) -> Callable:
    def deco(fn: Callable[..., Any]) -> Callable[..., Any]:
        REGISTRY[name] = ToolSpec(name, description, args_schema, fn)
        return fn

    return deco


def openai_tools(names: list[str] | None = None) -> list[dict]:
    chosen = (
        [REGISTRY[n] for n in names if n in REGISTRY]
        if names
        else list(REGISTRY.values())
    )
    return [t.openai_schema() for t in chosen]


# --- safety ---------------------------------------------------------------

DENY_PATTERNS = [
    re.compile(r"rm\s+-rf\s+/"),
    re.compile(r":\(\)\s*\{"),
    re.compile(r"\bmkfs\b"),
    re.compile(r"\bdd\s+if="),
    re.compile(r"curl\s+.*\|\s*(bash|sh)\b"),
    re.compile(r"wget\s+.*\|\s*(bash|sh)\b"),
    re.compile(r"\bsudo\s+"),
    re.compile(r">\s*/(?!tmp|dev/null)"),  # writing to root paths
]

ALLOWED_CMDS = {
    "bash", "sh", "python", "python3", "pip", "pip3", "uv", "git", "ls",
    "cat", "mkdir", "echo", "grep", "rg", "find", "make", "pytest",
    "node", "npm", "docker",
}


def _resolve_under(workdir: Path, path: str) -> Path:
    """Resolve `path` and ensure it stays inside `workdir`."""
    wd = workdir.resolve()
    p = Path(path)
    if not p.is_absolute():
        p = wd / p
    p = p.resolve()
    try:
        p.relative_to(wd)
    except ValueError as e:
        raise PermissionError(f"path escapes workdir: {p} not under {wd}") from e
    return p


def _check_shell(cmd: str) -> tuple[bool, str]:
    low = cmd.strip()
    if not low:
        return False, "empty command"
    for pat in DENY_PATTERNS:
        if pat.search(low):
            return False, f"denylist hit: {pat.pattern}"
    try:
        argv = shlex.split(low)
    except ValueError as e:
        return False, f"cannot parse command: {e}"
    if not argv:
        return False, "empty argv"
    head = Path(argv[0]).name
    if head not in ALLOWED_CMDS:
        return False, f"not in allowlist: {head}"
    return True, "ok"


# --- tools ----------------------------------------------------------------


@tool(
    name="shell_exec",
    description="Run a shell command inside the workdir with a 60s timeout. Allowlisted commands only.",
    args_schema={
        "type": "object",
        "properties": {
            "cmd": {"type": "string", "description": "Command to run."},
            "timeout": {"type": "integer", "default": 60},
        },
        "required": ["cmd"],
    },
)
def shell_exec(
    cmd: str,
    timeout: int = 60,
    *,
    workdir: Path,
    yes: bool = False,
    confirm: Callable[[str], bool] | None = None,
    **_: Any,
) -> str:
    ok, reason = _check_shell(cmd)
    if not ok:
        raise PermissionError(f"refused: {reason}: {cmd!r}")
    if not yes:
        cb = confirm or (lambda _c: False)
        if not cb(cmd):
            return "cancelled by user"
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=str(workdir),
            capture_output=True,
            text=True,
            timeout=min(int(timeout or 60), 300),
        )
    except subprocess.TimeoutExpired:
        return "ERROR: timeout"
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    tail = out[-4000:]
    return f"exit={proc.returncode}\n{tail}"


@tool(
    name="fs_write",
    description="Write UTF-8 text to a file under the workdir (creates parent dirs).",
    args_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    },
)
def fs_write(path: str, content: str, *, workdir: Path, **_: Any) -> str:
    target = _resolve_under(workdir, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"wrote {target.relative_to(workdir.resolve())} ({len(content)} bytes)"


@tool(
    name="fs_read",
    description="Read a UTF-8 file (max 200KB) relative to the workdir.",
    args_schema={
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
)
def fs_read(path: str, *, workdir: Path, **_: Any) -> str:
    target = _resolve_under(workdir, path)
    if not target.exists():
        return f"ERROR: not found: {path}"
    data = target.read_bytes()[: 200 * 1024]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


@tool(
    name="fs_list",
    description="List files matching a glob, relative to the workdir.",
    args_schema={
        "type": "object",
        "properties": {"glob": {"type": "string", "default": "**/*"}},
    },
)
def fs_list(glob: str = "**/*", *, workdir: Path, **_: Any) -> str:
    wd = workdir.resolve()
    if not wd.exists():
        return ""
    out: list[str] = []
    for p in wd.rglob("*"):
        rel = p.relative_to(wd).as_posix()
        if fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(p.name, glob):
            kind = "d" if p.is_dir() else "f"
            out.append(f"{kind} {rel}")
    return "\n".join(sorted(out))


@tool(
    name="ask_user",
    description="Ask the user one clarifying question. Returns '' in non-interactive mode.",
    args_schema={
        "type": "object",
        "properties": {"question": {"type": "string"}},
        "required": ["question"],
    },
)
def ask_user(
    question: str,
    *,
    interactive: bool = False,
    asker: Callable[[str], str] | None = None,
    **_: Any,
) -> str:
    if not interactive:
        return ""
    if asker is None:
        try:
            return input(f"[ask_user] {question} > ").strip()
        except EOFError:
            return ""
    return asker(question)


@tool(
    name="done",
    description="Signal task completion with a short summary message.",
    args_schema={
        "type": "object",
        "properties": {"summary": {"type": "string"}},
        "required": ["summary"],
    },
)
def done(summary: str, **_: Any) -> str:
    return summary or "done"


@tool(
    name="spawn_subagent",
    description="Spawn a child agent with a sub-spec or goal string. Requires --enable-subagents.",
    args_schema={
        "type": "object",
        "properties": {"goal": {"type": "string"}},
        "required": ["goal"],
    },
)
def spawn_subagent(goal: str, *, parent_ctx: Any = None, **_: Any) -> str:
    if parent_ctx is None or not getattr(parent_ctx, "enable_subagents", False):
        return "ERROR: subagents disabled"
    from .subagent import spawn
    result = spawn(goal, parent_ctx)
    return str(result)


PUBLIC_TOOL_NAMES = ["shell_exec", "fs_write", "fs_read", "fs_list", "ask_user", "done"]


def dispatch(name: str, args: dict, ctx: Any) -> tuple[bool, str]:
    """Invoke a tool by name with injected context. Returns (ok, result)."""
    spec = REGISTRY.get(name)
    if spec is None:
        return False, f"ERROR: unknown tool {name}"
    kwargs = dict(args or {})
    kwargs.update(
        workdir=ctx.workdir,
        yes=ctx.yes,
        confirm=getattr(ctx, "confirm", None),
        interactive=getattr(ctx, "interactive", False),
        asker=getattr(ctx, "asker", None),
        parent_ctx=ctx,
    )
    try:
        result = spec.func(**{k: v for k, v in kwargs.items() if k in _accepted_kwargs(spec.func, kwargs)})
        return True, str(result)
    except TypeError:
        # Fallback: some tools declare **_ and accept all.
        try:
            result = spec.func(**kwargs)
            return True, str(result)
        except Exception as e:  # noqa: BLE001
            return False, f"ERROR: {type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001
        return False, f"ERROR: {type(e).__name__}: {e}"


def _accepted_kwargs(fn: Callable, kwargs: dict) -> set[str]:
    import inspect
    sig = inspect.signature(fn)
    accepts_var_kw = any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )
    if accepts_var_kw:
        return set(kwargs.keys())
    return {k for k in kwargs if k in sig.parameters}


@dataclass
class ToolContext:
    workdir: Path
    yes: bool = False
    interactive: bool = False
    enable_subagents: bool = False
    confirm: Callable[[str], bool] | None = None
    asker: Callable[[str], str] | None = None
    # Parent bookkeeping used by subagents:
    depth: int = 0
    max_steps: int = 20
    parent: Any = None
    long_term: Any = None
    extras: dict = field(default_factory=dict)
