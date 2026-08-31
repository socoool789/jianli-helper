from __future__ import annotations

import asyncio
import ipaddress
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import AppSettings, FRONTEND_ROOT, load_settings
from app.errors import AppError, app_error
from app.models import (
    GenerationRequest,
    SaveExperienceRequest,
    UpdateSettingsRequest,
)
from services.file_service import ensure_output_dir, open_local_path
from services.generation_service import GenerationService
from services.job_manager import JobManager


def _is_loopback_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    if hostname.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _origin_is_local_and_same_port(request: Request, origin: str) -> bool:
    try:
        parsed = urlsplit(origin)
        request_port = request.url.port or (443 if request.url.scheme == "https" else 80)
        origin_port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and _is_loopback_host(parsed.hostname)
        and origin_port == request_port
    )


def create_app(
    settings: AppSettings | None = None,
    *,
    service: GenerationService | None = None,
    job_manager: JobManager | None = None,
) -> FastAPI:
    resolved_settings = settings or load_settings()
    generation_service = service or GenerationService(resolved_settings)
    manager = job_manager or JobManager(
        generation_service,
        keep_recent=resolved_settings.generation.keep_recent_jobs,
        max_pending_jobs=resolved_settings.generation.max_pending_jobs,
    )
    api_token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        del application
        yield
        if hasattr(manager, "shutdown"):
            manager.shutdown()

    application = FastAPI(
        title="本地智能简历生成服务",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.service = generation_service
    application.state.jobs = manager
    application.state.api_token = api_token
    legacy_root = FRONTEND_ROOT / "legacy"
    application.mount("/static", StaticFiles(directory=legacy_root / "static"), name="static")
    templates = Jinja2Templates(directory=legacy_root / "web")

    @application.middleware("http")
    async def local_request_boundary(request: Request, call_next):
        if not _is_loopback_host(request.url.hostname):
            exc = app_error("LOCAL_ACCESS_DENIED", technical="untrusted-host")
            return JSONResponse(status_code=403, content={"error": exc.as_dict()})
        if request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and not _origin_is_local_and_same_port(request, origin):
                exc = app_error("LOCAL_ACCESS_DENIED", technical="untrusted-origin")
                return JSONResponse(status_code=403, content={"error": exc.as_dict()})
            supplied = request.headers.get("x-resume-token", "")
            if not secrets.compare_digest(supplied, api_token):
                exc = app_error("LOCAL_ACCESS_DENIED", technical="invalid-token")
                return JSONResponse(status_code=403, content={"error": exc.as_dict()})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
        )
        return response

    @application.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        del request
        http_status = {
            "JOB_NOT_FOUND": 404,
            "QUEUE_FULL": 429,
            "SERVICE_STOPPING": 503,
            "CODEX_TIMEOUT": 504,
        }.get(exc.code, 400)
        return JSONResponse(status_code=http_status, content={"error": exc.as_dict()})

    @application.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> HTMLResponse:
        saved = generation_service.settings_store.load_output_dir()
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "default_output_dir": saved or str(resolved_settings.output_dir),
                "cache_available": bool(generation_service.cache.load()),
                "api_token": api_token,
            },
        )

    @application.get("/api/status")
    async def codex_status() -> dict:
        try:
            probe = await asyncio.to_thread(generation_service.runner.probe)
            return {
                "available": True,
                "version": probe.version,
                "auth_status": probe.auth_status,
            }
        except AppError as exc:
            return {"available": False, "error": exc.as_dict()}
        except Exception as exc:
            safe_error = app_error("INTERNAL_ERROR", technical=type(exc).__name__)
            return {"available": False, "error": safe_error.as_dict()}

    @application.get("/api/experience")
    async def get_experience() -> dict[str, str | bool]:
        text = generation_service.cache.load()
        return {"available": bool(text), "experience_text": text}

    @application.post("/api/experience")
    async def save_experience(payload: SaveExperienceRequest) -> dict[str, bool]:
        generation_service.cache.save(payload.experience_text)
        return {"saved": True}

    @application.post("/api/settings")
    async def update_settings(payload: UpdateSettingsRequest) -> dict[str, str]:
        requested = Path(payload.output_dir).expanduser()
        if not requested.is_absolute():
            requested = FRONTEND_ROOT.parent / requested
        output_dir = await asyncio.to_thread(ensure_output_dir, requested)
        await asyncio.to_thread(generation_service.settings_store.save_output_dir, output_dir)
        return {"output_dir": str(output_dir)}

    @application.post("/api/jobs", status_code=status.HTTP_202_ACCEPTED)
    async def create_job(payload: GenerationRequest) -> dict:
        return manager.submit(payload).model_dump(mode="json")

    @application.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> dict:
        return manager.get(job_id).model_dump(mode="json")

    @application.post("/api/jobs/{job_id}/open/{kind}")
    async def open_artifact(job_id: str, kind: str) -> dict[str, bool]:
        if kind not in {"docx", "pdf"}:
            raise app_error("OPEN_FILE_FAILED", technical="unsupported artifact kind")
        open_local_path(manager.generated_path(job_id, kind))
        return {"opened": True}

    @application.post("/api/jobs/{job_id}/open-folder")
    async def open_folder(job_id: str) -> dict[str, bool]:
        path = manager.generated_path(job_id, "docx")
        open_local_path(path.parent)
        return {"opened": True}

    return application


app = create_app()
