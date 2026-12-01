"""FastAPI application factory, lifespan wiring, and core endpoints for LARP AI NEXUS."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.api import routes_nexus
from backend.api.dependencies import AppState, NexusServices, api_access, authorized
from backend.core.config import NexusConfig
from backend.core.database import NexusDatabase
from backend.engine.monitor_daemon import MonitorScheduler
from backend.engine.task_graph import TaskGraphOrchestrator
from backend.hardware.monitor import HardwareMonitor

VERSION = "1.0.0"
MAX_REQUEST_BYTES = 4 * 1024**2
MAX_DATASET_BYTES = 16 * 1024**2


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_network: bool | None = None
    theme: str | None = Field(default=None, pattern=r"^(dark|light)$")
    ram_warning: int | None = Field(default=None, ge=50, le=99)
    vram_warning: int | None = Field(default=None, ge=50, le=99)
    ollama_port: int | None = Field(default=None, ge=1, le=65535)
    local_port: int | None = Field(default=None, ge=1, le=65535)
    ollama_cpu: bool | None = None
    compatible_url: str | None = Field(default=None, max_length=300)
    embedding_model: str | None = Field(default=None, max_length=120, pattern=r"^[\w./:-]*$")
    monitor_interval_sec: int | None = Field(default=None, ge=5, le=3600)
    default_token_budget: int | None = Field(default=None, ge=4096, le=500000)
    allow_experimental_models: bool | None = None
    cooperative_lease_enabled: bool | None = None


def _safe_compatible_url(raw_url: str, *, allow_external: bool) -> str:
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("compatible_url must be a valid http(s) URL.")
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost", "::1"} and not allow_external:
        raise ValueError("External compatible_url requires external_network=true.")
    return cleaned.rstrip("/")


def create_app(
    config: NexusConfig,
    *,
    vault: Any = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = NexusDatabase(config.db_path)
        monitor = HardwareMonitor(config.data_dir)

        from backend.agents.registry import ensure_nexus_agents
        from backend.agents.runtime import AgentRuntime
        from backend.arena.evaluator import ModelArena
        from backend.brain.obsidian import NexusBrain
        from backend.bridge.corporation import CorporationBridge
        from backend.inference.governor import SharedComputeGovernor
        from backend.inference.ollama_gateway import OllamaGateway
        from backend.inference.router import IntelligenceRouter
        from backend.intelligence.failure_engine import FailureIntelligenceEngine
        from backend.intelligence.proposals import ProposalEngine
        from backend.intelligence.research_lab import ResearchLaboratory
        from backend.intelligence.skill_factory import SkillFactory
        from backend.intelligence.training_lab import TrainingLaboratory
        from backend.security.policy import ApprovalEngine, LeastPrivilegePolicy
        from backend.security.vault import SystemVault

        async with httpx.AsyncClient(
            transport=transport, timeout=httpx.Timeout(90.0, connect=5.0), trust_env=False
        ) as http:
            credential_vault = vault or SystemVault()
            gateway = OllamaGateway(http, credential_vault)
            governor = SharedComputeGovernor(db, monitor, gateway, config.data_dir)
            router = IntelligenceRouter(db, governor)
            policy = LeastPrivilegePolicy(db)
            approvals = ApprovalEngine(db)
            runtime = AgentRuntime(db, governor, router, policy)
            arena = ModelArena(db, governor, router)
            bridge = CorporationBridge(db, config)
            brain = NexusBrain(db, config, gateway=gateway)
            failure_engine = FailureIntelligenceEngine(db, config)
            research_lab = ResearchLaboratory(db, config)
            skill_factory = SkillFactory(db, config, policy)
            proposals = ProposalEngine(db, config, policy, approvals)
            training_lab = TrainingLaboratory(db, config, approvals, policy)
            orchestrator = TaskGraphOrchestrator(
                config,
                db,
                governor,
                router,
                runtime,
                agents_bridge=bridge,
                brain=brain,
                failure_engine=failure_engine,
                research_lab=research_lab,
                skill_factory=skill_factory,
                proposals=proposals,
                approvals=approvals,
                policy=policy,
            )
            monitor_scheduler = MonitorScheduler(db, config, governor, bridge=bridge)

            ensure_nexus_agents(db)
            skill_factory.ensure_seed_skills()
            orchestrator.recover_interrupted_missions()

            app.state.services = NexusServices(
                config=config,
                db=db,
                monitor=monitor,
                vault=credential_vault,
                gateway=gateway,
                governor=governor,
                router=router,
                runtime=runtime,
                orchestrator=orchestrator,
                arena=arena,
                bridge=bridge,
                brain=brain,
                failure_engine=failure_engine,
                research_lab=research_lab,
                skill_factory=skill_factory,
                proposals=proposals,
                training_lab=training_lab,
                policy=policy,
                approvals=approvals,
                monitor_scheduler=monitor_scheduler,
            )
            monitor_scheduler.start()
            try:
                yield
            finally:
                await monitor_scheduler.stop()

    app = FastAPI(
        title="LARP AI Nexus",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @app.middleware("http")
    async def security_and_size_guards(request: Request, call_next):
        if request.method in {"POST", "PATCH", "PUT"}:
            limit = (
                MAX_DATASET_BYTES
                if request.url.path == "/api/nexus/training/datasets"
                else MAX_REQUEST_BYTES
            )
            if request.headers.get("transfer-encoding"):
                return JSONResponse(
                    {"detail": "Send a fixed-length request body."}, status_code=411
                )
            length = request.headers.get("content-length", "")
            if length and (not length.isdecimal() or len(length) > 10 or int(length) > limit):
                return JSONResponse(
                    {"detail": "The request body exceeds the allowed size limit."},
                    status_code=413,
                )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        fields = sorted({str(error["loc"][-1]) for error in exc.errors() if error["loc"]})
        return JSONResponse(
            {"detail": "Check these inputs: " + ", ".join(fields)},
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def domain_exception_handler(request: Request, exc: Exception):
        name = type(exc).__name__
        if name == "VaultUnavailable":
            return JSONResponse(
                {
                    "detail": "The OS credential vault is unavailable. Sign in to an unlocked desktop session."
                },
                status_code=503,
            )
        if name == "PolicyDeniedError":
            return JSONResponse({"detail": str(exc)}, status_code=403)
        raise exc

    protected = [Depends(api_access)]

    @app.get("/api/health", dependencies=protected)
    def health(services: AppState) -> dict[str, Any]:
        with services.db.connect() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "ready", "database": "ready", "version": VERSION}

    @app.get("/api/dashboard", dependencies=protected)
    async def dashboard(services: AppState) -> dict[str, Any]:
        def load_db_state() -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
            with services.db.connect() as conn:
                op = conn.execute(
                    "SELECT * FROM operating_state WHERE id='singleton'"
                ).fetchone()
            return (
                services.db.recent_activity(limit=12),
                services.db.settings(),
                dict(op) if op else {"mode": "SUPERVISED", "paused": 0, "emergency_stop": 0},
            )

        activity, preferences, op_state = await asyncio.to_thread(load_db_state)
        hardware_data = await asyncio.to_thread(services.monitor.sample)
        ollama_status = (
            await services.gateway.ollama_status(preferences)
            if services.gateway is not None
            else {"online": False, "active": []}
        )
        return {
            "hardware": hardware_data,
            "activity": activity,
            "settings": preferences,
            "version": VERSION,
            "ollama": ollama_status,
            "active_turns": len(services.active_turns),
            "operating_state": op_state,
        }

    @app.get("/api/hardware", dependencies=protected)
    def hardware(services: AppState) -> dict[str, Any]:
        return services.monitor.sample()

    @app.get("/api/settings", dependencies=protected)
    def get_settings(services: AppState) -> dict[str, Any]:
        return services.db.settings() | {
            "corp_repo_dir": str(services.config.corp_repo_dir),
            "corp_data_dir": str(services.config.corp_data_dir),
        }

    @app.patch("/api/settings", dependencies=protected)
    def patch_settings(values: SettingsPatch, services: AppState) -> dict[str, Any]:
        patch = values.model_dump(exclude_none=True)
        current = services.db.settings()
        if "compatible_url" in patch:
            allow_ext = bool(patch.get("external_network", current.get("external_network")))
            try:
                patch["compatible_url"] = _safe_compatible_url(
                    patch["compatible_url"], allow_external=allow_ext
                )
            except ValueError as exc:
                return JSONResponse({"detail": str(exc)}, status_code=400)  # type: ignore[return-value]

        updated = services.db.update_settings(patch)
        if "monitor_interval_sec" in patch or "default_token_budget" in patch:
            with services.db.connect() as conn:
                conn.execute(
                    """
                    UPDATE operating_state
                    SET monitor_interval_sec=COALESCE(?, monitor_interval_sec),
                        default_token_budget=COALESCE(?, default_token_budget),
                        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id='singleton'
                    """,
                    (
                        patch.get("monitor_interval_sec"),
                        patch.get("default_token_budget"),
                    ),
                )
        return updated | {
            "corp_repo_dir": str(services.config.corp_repo_dir),
            "corp_data_dir": str(services.config.corp_data_dir),
        }

    @app.websocket("/api/telemetry")
    async def telemetry(socket: WebSocket) -> None:
        if socket.headers.get("origin") not in config.origins:
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            header = await asyncio.wait_for(socket.receive_text(), timeout=5.0)
            if not authorized(header, config.token):
                await socket.close(code=1008)
                return
            monitor = socket.app.state.services.monitor
            while True:
                await socket.send_json(await asyncio.to_thread(monitor.sample))
                try:
                    event = await asyncio.wait_for(socket.receive(), timeout=2.0)
                    if event["type"] == "websocket.disconnect":
                        return
                    await socket.close(code=1008)
                    return
                except TimeoutError:
                    continue
        except (TimeoutError, WebSocketDisconnect):
            return

    app.include_router(routes_nexus.router)
    return app
