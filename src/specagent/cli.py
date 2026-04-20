"""Typer CLI + Rich TUI entrypoint."""
# ruff: noqa: B008  -- typer.Option/Argument in defaults is idiomatic

from __future__ import annotations

import os
import sys
from pathlib import Path

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import llm as _llm
from .agent import Agent
from .memory import LongTermMemory
from .spec import generate_spec, parse_spec, slugify
from .tools import PUBLIC_TOOL_NAMES, REGISTRY

load_dotenv(override=False)

app = typer.Typer(
    name="specagent",
    help="Spec-driven coding/devops agent. See SPEC.md for the full contract.",
    no_args_is_help=True,
    add_completion=False,
)

console = Console()


# --- global state (set by callback) ---------------------------------------


class _State:
    model: str | None = None
    provider: str | None = None
    verbose: bool = False
    dry_run: bool = False
    max_steps: int = 20
    yes: bool = False
    workdir: Path | None = None


state = _State()


@app.callback()
def _main(
    model: str | None = typer.Option(None, "--model", help="LLM model override."),
    provider: str | None = typer.Option(
        None, "--provider", help="groq|gemini|openai|openrouter|auto"
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan only; no tool calls."),
    max_steps: int = typer.Option(20, "--max-steps", min=1, max=200),
    yes: bool = typer.Option(False, "--yes", help="Auto-confirm shell commands."),
    workdir: Path | None = typer.Option(None, "--workdir", help="Default workdir."),
) -> None:
    state.model = model
    state.provider = provider
    state.verbose = verbose
    state.dry_run = dry_run
    state.max_steps = max_steps
    state.yes = yes
    state.workdir = workdir


# --- subcommands ----------------------------------------------------------


@app.command("spec")
def cmd_spec(
    intent: str = typer.Argument(..., help="Natural-language intent."),
    out: Path | None = typer.Option(None, "--out"),
) -> None:
    """Generate a spec markdown file from an intent."""
    md = generate_spec(intent, model=state.model)
    parsed = parse_spec(md)
    target = out or Path("specs") / f"{slugify(parsed.title)}.spec.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(md, encoding="utf-8")
    console.print(Panel.fit(f"wrote [bold]{target}[/bold]", title="spec"))


@app.command("build")
def cmd_build(
    spec_path: Path = typer.Argument(..., exists=True, readable=True),
    workdir: Path | None = typer.Option(None, "--workdir"),
    yes: bool = typer.Option(False, "--yes"),
    enable_subagents: bool = typer.Option(False, "--enable-subagents"),
) -> None:
    """Execute a spec file and produce artifacts."""
    wd = workdir or state.workdir or Path("./artifacts") / spec_path.stem
    md = spec_path.read_text("utf-8")
    spec = parse_spec(md)
    _run_with_tui(spec, wd, yes or state.yes, enable_subagents)


@app.command("run")
def cmd_run(
    intent: str = typer.Argument(...),
    workdir: Path | None = typer.Option(None, "--workdir"),
    yes: bool = typer.Option(False, "--yes"),
    enable_subagents: bool = typer.Option(False, "--enable-subagents"),
) -> None:
    """Generate a spec and immediately build it."""
    md = generate_spec(intent, model=state.model)
    spec = parse_spec(md)
    wd = workdir or state.workdir or Path("./artifacts") / slugify(spec.title)
    _run_with_tui(spec, wd, yes or state.yes, enable_subagents)


@app.command("tools")
def cmd_tools() -> None:
    """List registered tools."""
    table = Table(title="Tools")
    table.add_column("name")
    table.add_column("description")
    for name in PUBLIC_TOOL_NAMES + (
        ["spawn_subagent"] if "spawn_subagent" in REGISTRY else []
    ):
        spec = REGISTRY.get(name)
        if spec:
            table.add_row(spec.name, spec.description)
    console.print(table)


@app.command("skills")
def cmd_skills() -> None:
    """List shipped skills."""
    table = Table(title="Skills")
    table.add_column("name")
    table.add_column("applies_when")
    skills_dir = Path(__file__).parent / "skills"
    for md in sorted(skills_dir.glob("*.md")):
        head = md.read_text("utf-8").split("---", 2)
        applies = ""
        if len(head) >= 2:
            for line in head[1].splitlines():
                if line.strip().startswith("applies_when"):
                    applies = line.split(":", 1)[1].strip().strip('"')
                    break
        table.add_row(md.stem, applies)
    console.print(table)


memory_app = typer.Typer(help="Inspect long-term memory.", no_args_is_help=True)
app.add_typer(memory_app, name="memory")


@memory_app.command("show")
def cmd_memory_show() -> None:
    ltm = LongTermMemory()
    data = ltm.show()
    table = Table(title=f"memory @ {ltm.path}")
    table.add_column("key")
    table.add_column("count")
    for k, v in data.items():
        table.add_row(k, str(len(v)) if isinstance(v, list) else str(v))
    console.print(table)
    if state.verbose:
        console.print(data)


@memory_app.command("clear")
def cmd_memory_clear() -> None:
    LongTermMemory().clear()
    console.print("memory cleared")


@app.command("doctor")
def cmd_doctor() -> None:
    """Check environment and provider wiring."""
    provider, model = _llm.detect_provider(state.provider)
    table = Table(title="specagent doctor")
    table.add_column("check")
    table.add_column("value")
    table.add_row("python", sys.version.split()[0])
    table.add_row("cwd", os.getcwd())
    table.add_row("provider", provider or "[yellow]no provider key found[/yellow]")
    table.add_row("model", model or "-")
    for env in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        table.add_row(env, "set" if os.environ.get(env) else "-")
    console.print(table)


# --- TUI runner -----------------------------------------------------------


def _confirm(cmd: str) -> bool:
    console.print(f"[yellow]$ {cmd}[/yellow]")
    try:
        ans = typer.confirm("run this command?", default=False)
    except typer.Abort:
        return False
    return bool(ans)


def _run_with_tui(spec, workdir: Path, yes: bool, enable_subagents: bool) -> None:
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    console.print(Panel.fit(f"[bold]{spec.title}[/bold]\n{spec.intent}", title="spec"))

    def on_event(ev: dict) -> None:
        kind = ev.get("kind", "")
        if kind == "plan":
            steps = ev.get("steps", [])
            t = Table(title="plan")
            t.add_column("#")
            t.add_column("goal")
            for i, g in enumerate(steps, 1):
                t.add_row(str(i), g)
            console.print(t)
        elif kind == "skills":
            console.print(f"[dim]skills loaded: {ev.get('skills', [])}[/dim]")
        elif kind == "tool_call":
            console.print(f"[cyan]→ {ev['name']}[/cyan] {ev.get('args', {})}")
        elif kind == "tool_result":
            ok = ev.get("ok", False)
            mark = "[green]ok[/green]" if ok else "[red]err[/red]"
            snippet = (ev.get("result") or "").splitlines()[:4]
            console.print(f"  {mark} {ev['name']}: {' / '.join(snippet)}")
        elif kind == "step":
            if state.verbose:
                console.print(f"[dim]step {ev['step']}/{ev['of']}[/dim]")
        elif kind == "replan":
            console.print(f"[magenta]replanning (attempt {ev['attempt']})[/magenta]")
        elif kind == "max_steps_reached":
            console.print("[red]max steps reached[/red]")

    agent = Agent(
        workdir=workdir,
        yes=yes,
        max_steps=state.max_steps,
        enable_subagents=enable_subagents,
        model=state.model,
        provider=state.provider,
        confirm=_confirm,
        on_event=on_event,
    )

    if state.dry_run:
        from .planner import make_plan
        plan = make_plan(spec, llm=_llm, model=state.model)
        for s in plan:
            console.print(f"{s.id}. {s.goal}")
        return

    trace = agent.run(spec)

    summary = Table(title="summary")
    summary.add_column("metric")
    summary.add_column("value")
    summary.add_row("ok", str(trace.ok))
    summary.add_row("steps", str(len(trace.plan)))
    summary.add_row("tool calls", str(len(trace.calls)))
    summary.add_row("tokens in/out", f"{trace.tokens_in}/{trace.tokens_out}")
    summary.add_row("artifacts", "\n".join(trace.artifacts) or "-")
    if trace.critique and trace.critique.issues:
        summary.add_row("issues", "\n".join(trace.critique.issues))
    console.print(summary)


if __name__ == "__main__":
    app()
