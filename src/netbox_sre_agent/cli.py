"""Typer + Rich CLI for NetBox SRE Agent."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm
from rich.table import Table

from netbox_sre_agent.agent.orchestrator import SREAgentOrchestrator
from netbox_sre_agent.config import detect_available_providers, load_settings, resolve_llm_config
from netbox_sre_agent.llm.client import OpenAICompatibleClient
from netbox_sre_agent.models import RemediationProposal, ToolRisk, TraceEvent
from netbox_sre_agent.runtime import (
    DockerRuntime,
    RuntimeAdapter,
    SandboxRuntime,
    ensure_netbox_workspace,
    reset_netbox_workspace,
)
from netbox_sre_agent.safety.policy import SafetyPolicy
from netbox_sre_agent.scenarios import SCENARIOS, inject_scenario
from netbox_sre_agent.tools import build_default_registry, run_config_audit

app = typer.Typer(
    name="netbox-sre-agent",
    help="Closed-loop SRE/DevOps Tool-Calling AI Agent for netbox-community/netbox-docker.",
    no_args_is_help=True,
)
console = Console()


def _build_runtime(runtime_name: str, workspace_dir: Path) -> RuntimeAdapter:
    if runtime_name == "sandbox":
        return SandboxRuntime(workspace_dir)
    if runtime_name == "docker":
        return DockerRuntime(workspace_dir)
    raise typer.BadParameter(f"Unsupported runtime '{runtime_name}'. Choose 'sandbox' or 'docker'.")


def _interactive_approval(tool_name: str, risk: ToolRisk, args: dict[str, Any]) -> bool:
    pretty_args = json.dumps(args, indent=2, ensure_ascii=False)
    console.print(
        Panel(
            f"[bold yellow]Tool:[/] {tool_name}\n"
            f"[bold yellow]Risk:[/] {risk.value}\n"
            f"[bold yellow]Arguments:[/]\n{pretty_args}",
            title="HITL Approval Required",
            border_style="yellow",
        )
    )
    return Confirm.ask("Approve executing this mutating action?", default=False)


def _render_event(ev: TraceEvent) -> None:
    if ev.event_type == "tool_call":
        console.print(
            f"  [cyan]Step {ev.step}[/] [{ev.phase.value}] -> "
            f"[bold]{ev.data.get('tool')}[/]({ev.data.get('arguments')})"
        )
    elif ev.event_type == "tool_result":
        ok = ev.data.get("ok")
        badge = "[green]OK[/]" if ok else "[red]ERR/BLOCKED[/]"
        console.print(f"    {badge} {ev.data.get('tool')} -> phase={ev.phase.value}")


@app.command("init-workspace")
def init_workspace(
    workspace: Path | None = typer.Option(None, help="Target directory for netbox-docker clone."),
) -> None:
    """Clone netbox-community/netbox-docker into the local workspace."""
    settings = load_settings(workspace_dir=workspace)
    path = ensure_netbox_workspace(settings.workspace_dir)
    SandboxRuntime(path).sync_state()
    console.print(f"[green]Workspace ready:[/] {path}")


@app.command("scenarios")
def list_scenarios() -> None:
    """List built-in reproducible netbox-docker fault scenarios."""
    table = Table(title="Available NetBox Docker SRE Scenarios")
    table.add_column("Scenario", style="cyan", no_wrap=True)
    table.add_column("Severity", style="magenta")
    table.add_column("Title", style="bold")
    table.add_column("Description")
    for spec in SCENARIOS.values():
        table.add_row(spec.name, spec.severity, spec.title, spec.description)
    console.print(table)


@app.command("inject")
def inject_fault(
    scenario: str = typer.Argument(..., help="Scenario name to inject."),
    runtime: str = typer.Option("sandbox", help="Runtime mode: sandbox or docker."),
    workspace: Path | None = typer.Option(None, help="Workspace path."),
) -> None:
    """Reset workspace and inject a fault scenario onto netbox-docker files."""
    settings = load_settings(workspace_dir=workspace)
    ws = ensure_netbox_workspace(settings.workspace_dir)
    rt = _build_runtime(runtime, ws)
    spec = inject_scenario(ws, scenario, runtime=rt)
    console.print(
        Panel(
            f"[bold]{spec.title}[/]\nSeverity: {spec.severity}\n\n{spec.description}",
            title=f"Injected Scenario: {spec.name}",
            border_style="red",
        )
    )


@app.command("reset")
def reset_workspace_cmd(
    runtime: str = typer.Option("sandbox", help="Runtime mode: sandbox or docker."),
    workspace: Path | None = typer.Option(None, help="Workspace path."),
) -> None:
    """Restore workspace files to clean upstream netbox-docker defaults."""
    settings = load_settings(workspace_dir=workspace)
    ws = reset_netbox_workspace(settings.workspace_dir)
    _build_runtime(runtime, ws).sync_state()
    console.print(f"[green]Workspace reset to clean upstream defaults:[/] {ws}")


@app.command("audit")
def audit_cmd(
    runtime: str = typer.Option("sandbox", help="Runtime mode: sandbox or docker."),
    workspace: Path | None = typer.Option(None, help="Workspace path."),
) -> None:
    """Run deterministic SRE status, HTTP probe, and config audit without calling an LLM."""
    settings = load_settings(workspace_dir=workspace)
    ws = ensure_netbox_workspace(settings.workspace_dir)
    rt = _build_runtime(runtime, ws)

    services = rt.list_services()
    svc_table = Table(title=f"Service Status ({rt.name})")
    svc_table.add_column("Service", style="cyan")
    svc_table.add_column("State")
    svc_table.add_column("Health")
    svc_table.add_column("Ports")
    svc_table.add_column("Message")
    for s in services:
        svc_table.add_row(s.name, s.state, s.health, ", ".join(s.ports) or "-", s.message)
    console.print(svc_table)

    probe = rt.probe_http_health(settings.http_probe_url)
    console.print(
        f"HTTP Probe ({probe.url}): "
        + (f"[green]{probe.status_code} OK[/]" if probe.ok else f"[red]FAIL ({probe.error})[/]")
    )

    findings = run_config_audit(ws)
    if findings:
        f_table = Table(title="Config Audit Findings")
        f_table.add_column("Severity", style="bold")
        f_table.add_column("ID", style="cyan")
        f_table.add_column("File")
        f_table.add_column("Summary")
        for f in findings:
            f_table.add_row(f.severity, f.id, f.file, f.summary)
        console.print(f_table)
    else:
        console.print("[green]No config audit findings.[/]")


@app.command("doctor")
def doctor_cmd(
    workspace: Path | None = typer.Option(None, help="Workspace path."),
) -> None:
    """Check Python environment, LLM API keys, Docker availability, and workspace state."""
    settings = load_settings(workspace_dir=workspace)
    providers = detect_available_providers()
    table = Table(title="NetBox SRE Agent Doctor")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_row("Workspace Path", str(settings.workspace_dir))
    table.add_row(
        "netbox-docker Cloned",
        "[green]YES[/]" if (settings.workspace_dir / "docker-compose.yml").is_file() else "[yellow]NO (run init-workspace)[/]",
    )
    for name, ok in providers.items():
        table.add_row(f"Provider Key ({name})", "[green]CONFIGURED[/]" if ok else "[dim]unset[/]")
    try:
        cfg = resolve_llm_config()
        table.add_row("Auto-Detected LLM", f"[green]{cfg.provider} / {cfg.model}[/]")
    except RuntimeError as exc:
        table.add_row("Auto-Detected LLM", f"[red]{exc}[/]")
    console.print(table)


def _execute_agent(
    goal: str,
    scenario: str | None,
    runtime_name: str,
    provider: str | None,
    model: str | None,
    auto_approve: bool,
    dry_run: bool,
    max_steps: int,
    workspace: Path | None,
    runs_dir: Path | None,
) -> None:
    settings = load_settings(workspace_dir=workspace, runs_dir=runs_dir, max_steps=max_steps)
    ws = ensure_netbox_workspace(settings.workspace_dir)
    rt = _build_runtime(runtime_name, ws)

    if scenario is not None:
        spec = inject_scenario(ws, scenario, runtime=rt)
        effective_goal = goal or spec.default_goal
        console.print(
            Panel(
                f"[bold]{spec.title}[/]\n{spec.description}",
                title=f"Scenario Injected: {spec.name}",
                border_style="magenta",
            )
        )
    else:
        effective_goal = goal

    llm_cfg = resolve_llm_config(provider=provider, model=model)
    llm_client = OpenAICompatibleClient(llm_cfg)

    proposals: list[RemediationProposal] = []
    backups: list[dict[str, Any]] = []
    policy = SafetyPolicy(
        auto_approve=auto_approve,
        dry_run=dry_run,
        approval_callback=_interactive_approval,
    )
    registry = build_default_registry(
        project_dir=ws,
        runtime=rt,
        policy=policy,
        recorded_proposals=proposals,
        recorded_backups=backups,
        default_http_url=settings.http_probe_url,
    )

    console.print(
        f"[bold blue]Starting Agent[/] runtime={rt.name} llm={llm_cfg.provider}/{llm_cfg.model} "
        f"auto_approve={auto_approve} dry_run={dry_run}"
    )

    orchestrator = SREAgentOrchestrator(
        llm=llm_client,
        registry=registry,
        runtime=rt,
        project_dir=ws,
        runs_dir=settings.runs_dir,
        provider_name=llm_cfg.provider,
        model_name=llm_cfg.model,
        recorded_proposals=proposals,
        recorded_backups=backups,
        max_steps=settings.max_steps,
        http_probe_url=settings.http_probe_url,
        on_event=_render_event,
    )
    result = orchestrator.run(goal=effective_goal, scenario=scenario)

    border = "green" if result.success else "red"
    console.print(
        Panel(
            f"[bold]Status:[/] {'RESOLVED' if result.success else 'UNRESOLVED'} ({result.final_phase.value})\n"
            f"[bold]Steps / Tool Calls:[/] {result.steps} / {result.tool_calls_count}\n"
            f"[bold]Tokens:[/] {result.total_tokens}\n"
            f"[bold]Trace:[/] {result.trace_path}\n"
            f"[bold]Postmortem:[/] {result.postmortem_path}\n\n"
            f"{result.final_summary}",
            title=f"Run Complete: {result.run_id}",
            border_style=border,
        )
    )
    if not result.success and not dry_run:
        raise typer.Exit(code=1)


@app.command("run")
def run_cmd(
    scenario: str | None = typer.Option(None, help="Inject and resolve a built-in scenario."),
    goal: str = typer.Option("", help="Custom SRE goal/alert prompt."),
    runtime: str = typer.Option("sandbox", help="Runtime mode: sandbox or docker."),
    provider: str | None = typer.Option(None, help="LLM provider: deepseek, dashscope, openai, custom."),
    model: str | None = typer.Option(None, help="Override LLM model name."),
    auto_approve: bool = typer.Option(False, "--auto-approve", help="Skip interactive HITL approval."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Observe & propose only; block mutations."),
    max_steps: int = typer.Option(16, help="Maximum LLM turns."),
    workspace: Path | None = typer.Option(None, help="Workspace path."),
    runs_dir: Path | None = typer.Option(None, help="Runs output directory."),
) -> None:
    """Run the closed-loop SRE Agent against a scenario or custom goal."""
    if not scenario and not goal:
        raise typer.BadParameter("Provide either --scenario or --goal.")
    _execute_agent(
        goal=goal,
        scenario=scenario,
        runtime_name=runtime,
        provider=provider,
        model=model,
        auto_approve=auto_approve,
        dry_run=dry_run,
        max_steps=max_steps,
        workspace=workspace,
        runs_dir=runs_dir,
    )


@app.command("chat")
def chat_cmd(
    goal: str = typer.Argument(..., help="Natural-language SRE request or incident description."),
    runtime: str = typer.Option("sandbox", help="Runtime mode: sandbox or docker."),
    provider: str | None = typer.Option(None, help="LLM provider override."),
    model: str | None = typer.Option(None, help="Model override."),
    auto_approve: bool = typer.Option(False, "--auto-approve", help="Skip interactive HITL approval."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Observe & propose only; block mutations."),
    max_steps: int = typer.Option(16, help="Maximum LLM turns."),
    workspace: Path | None = typer.Option(None, help="Workspace path."),
    runs_dir: Path | None = typer.Option(None, help="Runs output directory."),
) -> None:
    """Run the SRE Agent from a natural-language incident prompt."""
    _execute_agent(
        goal=goal,
        scenario=None,
        runtime_name=runtime,
        provider=provider,
        model=model,
        auto_approve=auto_approve,
        dry_run=dry_run,
        max_steps=max_steps,
        workspace=workspace,
        runs_dir=runs_dir,
    )


@app.command("serve")
def serve_cmd(
    host: str = typer.Option("127.0.0.1", help="Bind host for the FastAPI web console."),
    port: int = typer.Option(8088, help="Bind port for the FastAPI web console."),
    workspace: Path | None = typer.Option(None, help="Workspace path."),
    runs_dir: Path | None = typer.Option(None, help="Runs output directory."),
) -> None:
    """Launch the FastAPI + Vue 3 interactive SRE Web Console."""
    import uvicorn

    from netbox_sre_agent.web import create_app

    settings = load_settings(workspace_dir=workspace, runs_dir=runs_dir)
    console.print(
        Panel(
            f"[bold cyan]Web Console:[/] http://{host}:{port}\n"
            f"[bold cyan]API Docs:[/]    http://{host}:{port}/docs\n"
            f"[bold cyan]Workspace:[/]   {settings.workspace_dir}",
            title="NetBox SRE Agent Web Console",
            border_style="blue",
        )
    )
    uvicorn.run(
        create_app(workspace_dir=settings.workspace_dir, runs_dir=settings.runs_dir),
        host=host,
        port=port,
        log_level="info",
    )


if __name__ == "__main__":
    app()
