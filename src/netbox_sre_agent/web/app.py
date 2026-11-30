"""FastAPI application exposing NetBox SRE Agent APIs, SSE stream, and Vue 3 SPA."""

from __future__ import annotations

import asyncio
import json
import queue
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from netbox_sre_agent.config import detect_available_providers, resolve_llm_config
from netbox_sre_agent.llm.client import LLMClient
from netbox_sre_agent.runtime import ensure_netbox_workspace, reset_netbox_workspace
from netbox_sre_agent.safety.policy import PathGuard
from netbox_sre_agent.safety.redactor import redact_env_content
from netbox_sre_agent.scenarios import SCENARIOS, inject_scenario
from netbox_sre_agent.web.manager import (
    EngineMode,
    WebSessionManager,
    build_runtime,
    collect_stack_state,
)


class CreateRunRequest(BaseModel):
    scenario: str | None = None
    goal: str = ""
    runtime: str = "sandbox"
    auto_approve: bool = False
    dry_run: bool = False
    engine: EngineMode = "live"
    provider: str | None = None
    model: str | None = None
    max_steps: int = Field(default=16, ge=1, le=40)


class ApprovalRequest(BaseModel):
    approved: bool


def _resolve_frontend_dist() -> Path:
    repo_root = Path(__file__).resolve().parents[3]
    candidate = repo_root / "frontend" / "dist"
    if candidate.is_dir():
        return candidate
    return Path.cwd() / "frontend" / "dist"


def _client_ip(request: Request) -> str:
    cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
    if cf_ip:
        return cf_ip
    xff = request.headers.get("X-Forwarded-For", "").strip()
    if xff:
        return xff.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


def create_app(
    workspace_dir: Path | None = None,
    runs_dir: Path | None = None,
    llm_override: LLMClient | None = None,
    demo_mode: bool | None = None,
    rate_limit_per_hour: int | None = None,
    demo_step_delay: float = 0.45,
) -> FastAPI:
    """Build and configure the FastAPI application."""
    manager = WebSessionManager(
        workspace_dir=workspace_dir,
        runs_dir=runs_dir,
        llm_override=llm_override,
        demo_mode=demo_mode,
        rate_limit_per_hour=rate_limit_per_hour,
        demo_step_delay=demo_step_delay,
    )
    app = FastAPI(
        title="NetBox SRE Agent Console",
        description="Interactive Closed-Loop SRE Tool-Calling Agent Web Console",
        version="0.1.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8088",
            "http://127.0.0.1:8088",
            "https://sre.wxncloud.com",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    frontend_dist = _resolve_frontend_dist()

    def _guard_runtime(runtime: str) -> Literal["sandbox", "docker"]:
        if runtime not in ("sandbox", "docker"):
            raise HTTPException(status_code=400, detail=f"Unsupported runtime '{runtime}'.")
        if manager.demo_mode and runtime != "sandbox":
            raise HTTPException(
                status_code=403,
                detail="Online demo locks runtime to 'sandbox' for host safety.",
            )
        return runtime  # type: ignore[return-value]

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        providers = detect_available_providers()
        detected: dict[str, str] | None = None
        llm_error: str | None = None
        try:
            cfg = resolve_llm_config()
            detected = {"provider": cfg.provider, "model": cfg.model}
        except RuntimeError as exc:
            llm_error = str(exc)

        ws = manager.workspace_dir
        return {
            "ok": True,
            "workspace_dir": str(ws),
            "workspace_ready": (ws / "docker-compose.yml").is_file(),
            "providers": providers,
            "detected_llm": detected,
            "llm_error": llm_error,
            "frontend_built": (frontend_dist / "index.html").is_file(),
            "demo_mode": manager.demo_mode,
            "rate_limit_per_hour": manager.rate_limit_per_hour,
        }

    @app.get("/api/state")
    def api_state(runtime: str = Query(default="sandbox")) -> dict[str, Any]:
        rt_name = _guard_runtime(runtime)
        try:
            return collect_stack_state(
                manager.workspace_dir,
                runtime_name=rt_name,
                http_url=manager.http_probe_url,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/services/{service}/logs")
    def api_service_logs(
        service: str,
        runtime: str = Query(default="sandbox"),
        tail: int = Query(default=80, ge=1, le=300),
    ) -> dict[str, Any]:
        rt_name = _guard_runtime(runtime)
        try:
            ws = ensure_netbox_workspace(manager.workspace_dir)
            rt = build_runtime(rt_name, ws)
            return {"service": service, "logs": rt.get_logs(service, tail=tail)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/files")
    def api_read_file(path: str = Query(..., description="Relative workspace file path")) -> dict[str, Any]:
        ws = ensure_netbox_workspace(manager.workspace_dir)
        guard = PathGuard(ws)
        try:
            target = guard.resolve(path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: {path}")

        raw = target.read_text(encoding="utf-8")
        redacted = path.endswith(".env") or "/env/" in f"/{path}"
        content = redact_env_content(raw) if redacted else raw
        return {
            "path": path,
            "redacted": redacted,
            "content": content,
        }

    @app.get("/api/scenarios")
    def api_scenarios() -> list[dict[str, str]]:
        return [
            {
                "name": s.name,
                "title": s.title,
                "severity": s.severity,
                "description": s.description,
                "default_goal": s.default_goal,
            }
            for s in SCENARIOS.values()
        ]

    @app.post("/api/scenarios/{name}/inject")
    def api_inject_scenario(
        name: str, runtime: str = Query(default="sandbox")
    ) -> dict[str, Any]:
        rt_name = _guard_runtime(runtime)
        try:
            ws = ensure_netbox_workspace(manager.workspace_dir)
            rt = build_runtime(rt_name, ws)
            spec = inject_scenario(ws, name, runtime=rt)
            state = collect_stack_state(ws, rt_name, manager.http_probe_url)
            return {
                "injected": spec.name,
                "title": spec.title,
                "state": state,
            }
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/workspace/reset")
    def api_reset_workspace(runtime: str = Query(default="sandbox")) -> dict[str, Any]:
        rt_name = _guard_runtime(runtime)
        ws = reset_netbox_workspace(manager.workspace_dir)
        build_runtime(rt_name, ws).sync_state()
        return {
            "reset": True,
            "state": collect_stack_state(ws, rt_name, manager.http_probe_url),
        }

    @app.post("/api/runs")
    def api_start_run(body: CreateRunRequest, request: Request) -> dict[str, Any]:
        rt_name = _guard_runtime(body.runtime)
        if not body.scenario and not body.goal.strip():
            raise HTTPException(
                status_code=400,
                detail="Provide either `scenario` or a non-empty `goal`.",
            )
        if body.scenario and body.scenario not in SCENARIOS:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown scenario '{body.scenario}'.",
            )

        if manager.demo_mode:
            if manager.has_active_session():
                raise HTTPException(
                    status_code=429,
                    detail="Another demo session is currently running. Please wait a few seconds and retry.",
                )
            ip = _client_ip(request)
            limit = manager.rate_limit_per_hour if body.engine == "live" else 60
            allowed, _ = manager.rate_limiter.check_and_record(f"{ip}:{body.engine}", limit)
            if not allowed:
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"Rate limit exceeded ({limit} runs/hour for '{body.engine}' engine). "
                        "Switch to the zero-cost 'simulated' engine or retry later."
                    ),
                )

        session = manager.create_session(
            runtime=rt_name,
            scenario=body.scenario,
            goal=body.goal,
            auto_approve=body.auto_approve,
            dry_run=body.dry_run,
            engine=body.engine,
            provider=body.provider,
            model=body.model,
            max_steps=body.max_steps,
        )
        return {"session_id": session.session_id}

    @app.get("/api/runs/{session_id}/stream")
    async def api_stream_run(session_id: str) -> StreamingResponse:
        session = manager.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Run session not found.")

        sub_queue = session.subscribe()

        async def event_generator():
            yield ": stream-open\n\n"
            try:
                while True:
                    try:
                        item = await asyncio.to_thread(sub_queue.get, True, 15.0)
                    except queue.Empty:
                        yield ": keep-alive\n\n"
                        continue
                    if item is None:
                        break
                    payload = json.dumps(item.data, ensure_ascii=False, default=str)
                    yield f"event: {item.event_type}\ndata: {payload}\n\n"
            finally:
                session.unsubscribe(sub_queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/runs/{session_id}/cancel")
    def api_cancel_run(session_id: str) -> dict[str, Any]:
        session = manager.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Run session not found.")
        session.cancel()
        return {"ok": True, "session_id": session_id}

    @app.post("/api/runs/{session_id}/approve/{approval_id}")
    def api_approve_tool(
        session_id: str, approval_id: str, body: ApprovalRequest
    ) -> dict[str, Any]:
        session = manager.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Run session not found.")
        ok = session.resolve_approval(approval_id, body.approved)
        if not ok:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        return {"ok": True, "approval_id": approval_id, "approved": body.approved}

    @app.get("/api/runs")
    def api_list_runs() -> list[dict[str, Any]]:
        runs_dir = manager.runs_dir
        if not runs_dir.exists():
            return []
        entries: list[dict[str, Any]] = []
        for run_dir in sorted(runs_dir.iterdir(), reverse=True):
            if not run_dir.is_dir():
                continue
            trace_file = run_dir / "trace.jsonl"
            postmortem_file = run_dir / "postmortem.md"
            meta: dict[str, Any] = {
                "run_id": run_dir.name,
                "has_postmortem": postmortem_file.is_file(),
            }
            if trace_file.is_file():
                lines = [
                    line for line in trace_file.read_text(encoding="utf-8").splitlines() if line.strip()
                ]
                if lines:
                    first = json.loads(lines[0])
                    last = json.loads(lines[-1])
                    meta.update(
                        {
                            "scenario": first.get("data", {}).get("scenario"),
                            "model": f"{first.get('data', {}).get('provider', '')}/{first.get('data', {}).get('model', '')}",
                            "final_phase": last.get("phase"),
                            "success": last.get("data", {}).get("success"),
                            "timestamp": first.get("timestamp"),
                        }
                    )
            entries.append(meta)
            if len(entries) >= 20:
                break
        return entries

    @app.get("/api/runs/{run_id}/postmortem")
    def api_get_postmortem(run_id: str) -> dict[str, Any]:
        run_dir = (manager.runs_dir / run_id).resolve()
        if not run_dir.is_relative_to(manager.runs_dir.resolve()) or not run_dir.is_dir():
            raise HTTPException(status_code=404, detail="Run not found.")
        pm_path = run_dir / "postmortem.md"
        if not pm_path.is_file():
            raise HTTPException(status_code=404, detail="Postmortem not found.")
        return {
            "run_id": run_id,
            "markdown": pm_path.read_text(encoding="utf-8"),
        }

    assets_dir = frontend_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", response_model=None)
    def serve_index() -> Any:
        index_html = frontend_dist / "index.html"
        if index_html.is_file():
            return FileResponse(index_html)
        return HTMLResponse(
            content=(
                "<html><body style='background:#05060a;color:#f8fafc;font-family:sans-serif;padding:40px;'>"
                "<h2>NetBox SRE Agent API is running</h2>"
                "<p>Frontend build not found at <code>frontend/dist</code>. "
                "Run <code>cd frontend && npm install && npm run build</code> or start Vite dev server via <code>npm run dev</code>.</p>"
                "</body></html>"
            )
        )

    return app
