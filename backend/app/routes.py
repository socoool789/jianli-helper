from __future__ import annotations

import asyncio
import ipaddress
import json
import math
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.ai.contracts import AIProviderError
from app.config import (
    DATA_ROOT,
    DEFAULT_PREVIEW_SCALE,
    FRONTEND_DIST,
    MAX_PREVIEW_SCALE,
    MIN_PREVIEW_SCALE,
    WORKSPACE_ROOT,
    AppSettings,
    load_settings,
)
from app.db.errors import (
    InvalidStateTransitionError,
    LockedRecordError,
    RecordNotFoundError,
    RevisionConflictError,
    StoreError,
)
from app.db.store import WorkbenchStore
from app.errors import AppError, app_error
from app.workbench.service import WorkbenchService
from services.file_service import ensure_output_dir, open_local_path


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


def _http_status_for_error(code: str) -> int:
    if code in {"RESOURCE_NOT_FOUND", "TASK_NOT_FOUND", "VERSION_NOT_FOUND", "EXPORT_NOT_FOUND"}:
        return 404
    if code in {"REVISION_CONFLICT", "AI_RESULT_STALE"}:
        return 409
    if code in {"LOCKED_CONTENT", "LOCAL_ACCESS_DENIED"}:
        return 403
    if code in {"TASK_QUEUE_FULL", "QUEUE_FULL"}:
        return 429
    if code in {"SERVICE_STOPPING"}:
        return 503
    if code in {"CODEX_TIMEOUT", "AI_TIMEOUT"}:
        return 504
    return 400


def _store_error(exc: StoreError) -> AppError:
    if isinstance(exc, RecordNotFoundError):
        return app_error("RESOURCE_NOT_FOUND", technical=str(exc))
    if isinstance(exc, RevisionConflictError):
        return app_error("REVISION_CONFLICT", technical=str(exc))
    if isinstance(exc, LockedRecordError):
        return app_error("LOCKED_CONTENT", technical=str(exc))
    if isinstance(exc, InvalidStateTransitionError):
        return app_error("INVALID_STATE", technical=str(exc))
    return app_error("INTERNAL_ERROR", technical=type(exc).__name__)


def _frontend_index(api_token: str) -> str:
    index_path = FRONTEND_DIST / "index.html"
    if not index_path.is_file():
        return (
            "<!doctype html><meta charset='utf-8'><title>AI 简历工作台</title>"
            "<main style='font:16px system-ui;padding:40px'>"
            "<h1>前端构建产物缺失</h1><p>请在 frontend 目录执行 pnpm install && pnpm build。</p>"
            "</main>"
        )
    html = index_path.read_text(encoding="utf-8")
    replacements = {
        "__RESUME_API_TOKEN__": api_token,
        "{{RESUME_API_TOKEN}}": api_token,
        "{{ API_TOKEN }}": api_token,
        "{{ api_token }}": api_token,
    }
    for marker, value in replacements.items():
        html = html.replace(marker, value)
    if 'name="resume-api-token"' not in html:
        html = html.replace(
            "<head>",
            f'<head><meta name="resume-api-token" content="{api_token}">',
            1,
        )
    return html


def create_app(
    settings: AppSettings | None = None,
    *,
    workbench: WorkbenchService | None = None,
    store: WorkbenchStore | None = None,
    # Compatibility-only injection points used by the migrated legacy tests.
    service: Any | None = None,
    job_manager: Any | None = None,
) -> FastAPI:
    if service is not None or job_manager is not None:
        from app.legacy_routes import create_app as create_legacy_app

        return create_legacy_app(settings, service=service, job_manager=job_manager)

    resolved_settings = settings or load_settings()
    database_path = Path(os.getenv("RESUME_DB_PATH", str(DATA_ROOT / "resume-workbench.db")))
    resolved_store = store or WorkbenchStore(database_path)
    persisted_settings = resolved_store.get_workspace_settings()
    if persisted_settings is None:
        persisted_settings = resolved_store.save_workspace_settings(
            output_dir=str(resolved_settings.output_dir),
            target_pages=resolved_settings.generation.target_pages,
            preview_scale=DEFAULT_PREVIEW_SCALE,
        )
    resolved_settings.generation.output_dir = str(persisted_settings["output_dir"])
    resolved_settings.generation.target_pages = int(persisted_settings["target_pages"])
    resolved_workbench = workbench or WorkbenchService(resolved_store, resolved_settings)
    api_token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        del application
        yield
        resolved_workbench.shutdown()

    application = FastAPI(
        title="AI 简历工作台",
        version="2.0.0",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.store = resolved_store
    application.state.workbench = resolved_workbench
    application.state.api_token = api_token

    if (FRONTEND_DIST / "assets").is_dir():
        application.mount(
            "/assets",
            StaticFiles(directory=FRONTEND_DIST / "assets", check_dir=True),
            name="frontend-assets",
        )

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
            if not supplied:
                authorization = request.headers.get("authorization", "")
                supplied = authorization.removeprefix("Bearer ").strip()
            if not secrets.compare_digest(supplied, api_token):
                exc = app_error("LOCAL_ACCESS_DENIED", technical="invalid-token")
                return JSONResponse(status_code=403, content={"error": exc.as_dict()})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; img-src 'self' data:; font-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @application.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        del request
        return JSONResponse(
            status_code=_http_status_for_error(exc.code),
            content={"error": exc.as_dict()},
        )

    @application.exception_handler(StoreError)
    async def handle_store_error(request: Request, exc: StoreError) -> JSONResponse:
        del request
        safe = _store_error(exc)
        return JSONResponse(
            status_code=_http_status_for_error(safe.code),
            content={"error": safe.as_dict()},
        )

    @application.exception_handler(AIProviderError)
    async def handle_ai_error(request: Request, exc: AIProviderError) -> JSONResponse:
        del request
        payload = {
            "code": exc.code,
            "message": exc.message,
            "action": "请检查本机 Codex CLI 登录状态、网络或输入内容后重试。",
        }
        return JSONResponse(status_code=_http_status_for_error(exc.code), content={"error": payload})

    async def handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
        del request
        safe = {
            "code": "VALIDATION_ERROR",
            "message": "请求内容不完整或格式不正确。",
            "action": "请检查必填字段并刷新到最新版本后重试。",
        }
        return JSONResponse(status_code=422, content={"error": safe})

    application.add_exception_handler(ValueError, handle_validation_error)
    application.add_exception_handler(KeyError, handle_validation_error)
    application.add_exception_handler(TypeError, handle_validation_error)
    application.add_exception_handler(RequestValidationError, handle_validation_error)

    @application.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        return HTMLResponse(_frontend_index(api_token))

    @application.get("/api/status")
    async def provider_status() -> dict[str, Any]:
        try:
            probe = await asyncio.to_thread(
                resolved_workbench.workflows.jd_analysis.executor.provider.probe
            )
            return {
                "available": probe.available,
                "version": probe.version,
                "auth_status": "authenticated" if probe.authenticated else "not_authenticated",
                "provider": probe.provider_name,
            }
        except AIProviderError as exc:
            return {
                "available": False,
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "action": "请在终端检查 codex --version 与 codex login status。",
                },
            }

    @application.get("/api/v1/profile")
    async def get_profile() -> dict[str, Any]:
        return resolved_workbench.profile()

    @application.put("/api/v1/profile")
    async def save_profile(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.save_profile(payload)

    @application.post("/api/v1/profile/import", status_code=status.HTTP_202_ACCEPTED)
    async def import_profile(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.import_profile(str(payload.get("text", "")))

    @application.post("/api/v1/profile/materials", status_code=status.HTTP_201_CREATED)
    async def create_material(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.create_material(payload)

    @application.patch("/api/v1/profile/materials/{material_id}")
    async def update_material(material_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.update_material(material_id, payload)

    @application.delete(
        "/api/v1/profile/materials/{material_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def delete_material(
        material_id: str,
        expected_revision: int = Query(..., ge=1),
    ) -> Response:
        resolved_workbench.delete_material(material_id, expected_revision)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @application.get("/api/v1/jobs")
    async def list_jobs() -> list[dict[str, Any]]:
        return resolved_workbench.list_jobs()

    @application.post("/api/v1/jobs", status_code=status.HTTP_201_CREATED)
    async def create_job(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.create_job(payload)

    @application.patch("/api/v1/jobs/{job_id}")
    async def update_job(job_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.update_job(job_id, payload)

    @application.post("/api/v1/jobs/{job_id}/analysis", status_code=status.HTTP_202_ACCEPTED)
    async def analyze_job(job_id: str) -> dict[str, Any]:
        return resolved_workbench.analyze_job(job_id)

    @application.get("/api/v1/jobs/{job_id}/analysis")
    async def get_analysis(job_id: str) -> dict[str, Any]:
        return resolved_workbench.get_analysis(job_id)

    @application.post("/api/v1/jobs/{job_id}/strategy", status_code=status.HTTP_202_ACCEPTED)
    async def generate_strategy(job_id: str) -> dict[str, Any]:
        return resolved_workbench.generate_strategy(job_id)

    @application.get("/api/v1/strategies/{strategy_id}")
    async def get_strategy(strategy_id: str) -> dict[str, Any]:
        return resolved_workbench.get_strategy(strategy_id)

    @application.patch("/api/v1/strategies/{strategy_id}")
    async def update_strategy(strategy_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.update_strategy(strategy_id, payload)

    @application.post("/api/v1/strategies/{strategy_id}/confirm")
    async def confirm_strategy(strategy_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.confirm_strategy(strategy_id, int(payload["expected_revision"]))

    @application.post("/api/v1/jobs/{job_id}/resumes", status_code=status.HTTP_202_ACCEPTED)
    async def generate_resume(job_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.generate_resume(job_id, str(payload.get("strategy_id", "")))

    @application.get("/api/v1/resumes/{resume_id}")
    async def get_resume(resume_id: str) -> dict[str, Any]:
        return resolved_workbench.get_resume(resume_id)

    @application.patch("/api/v1/resumes/{resume_id}/sections/{section_id}")
    async def update_section(
        resume_id: str,
        section_id: str,
        payload: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        return resolved_workbench.update_section(resume_id, section_id, payload)

    @application.patch("/api/v1/resumes/{resume_id}/blocks/{block_id}")
    async def update_block(
        resume_id: str,
        block_id: str,
        payload: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        return resolved_workbench.update_block(resume_id, block_id, payload)

    @application.put("/api/v1/resumes/{resume_id}/blocks/{block_id}/lock")
    async def set_block_lock(
        resume_id: str,
        block_id: str,
        payload: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        return resolved_workbench.set_block_lock(
            resume_id,
            block_id,
            bool(payload.get("locked")),
            int(payload["expected_revision"]),
        )

    @application.post(
        "/api/v1/resumes/{resume_id}/blocks/{block_id}/rewrite",
        status_code=status.HTTP_202_ACCEPTED,
    )
    async def rewrite_block(
        resume_id: str,
        block_id: str,
        payload: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        return resolved_workbench.rewrite_block(resume_id, block_id, payload)

    @application.get("/api/v1/tasks/{task_id}")
    async def get_task(task_id: str) -> dict[str, Any]:
        return resolved_workbench.task(task_id)

    @application.get("/api/v1/resumes/{resume_id}/versions")
    async def list_versions(resume_id: str) -> list[dict[str, Any]]:
        return resolved_workbench.list_versions(resume_id)

    @application.post("/api/v1/resumes/{resume_id}/versions", status_code=status.HTTP_201_CREATED)
    async def save_version(resume_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return resolved_workbench.save_version(
            resume_id,
            str(payload.get("name", "")),
            str(payload.get("note", "")),
        )

    @application.post("/api/v1/versions/{version_id}/restore")
    async def restore_version(version_id: str) -> dict[str, Any]:
        return resolved_workbench.restore_version(version_id)

    @application.post(
        "/api/v1/resumes/{resume_id}/exports",
        status_code=status.HTTP_202_ACCEPTED,
    )
    async def export_resume(resume_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        formats = payload.get("formats", ["docx", "pdf"])
        if not isinstance(formats, list):
            raise ValueError("formats must be a list")
        return resolved_workbench.export_resume(resume_id, [str(item) for item in formats])

    @application.get("/api/v1/settings")
    async def get_settings() -> dict[str, Any]:
        saved = resolved_store.get_workspace_settings()
        if saved is None:
            raise RuntimeError("workspace settings are not initialized")
        return {
            "output_dir": saved["output_dir"],
            "target_pages": saved["target_pages"],
            "preview_scale": saved["preview_scale"],
        }

    @application.put("/api/v1/settings")
    async def update_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        current = resolved_store.get_workspace_settings()
        if current is None:
            raise RuntimeError("workspace settings are not initialized")
        raw_output_dir = payload.get("output_dir", current["output_dir"])
        if raw_output_dir is None or not str(raw_output_dir).strip():
            raise ValueError("output_dir must not be empty")
        raw_pages = payload.get("target_pages", current["target_pages"])
        if isinstance(raw_pages, bool):
            raise ValueError("target_pages must be 1, 2, or 3")
        pages = int(raw_pages)
        if pages not in {1, 2, 3}:
            raise ValueError("target_pages must be 1, 2, or 3")
        raw_preview_scale = payload.get("preview_scale", current["preview_scale"])
        if isinstance(raw_preview_scale, bool):
            raise ValueError("preview_scale must be a number")
        preview_scale = float(raw_preview_scale)
        if (
            not math.isfinite(preview_scale)
            or not MIN_PREVIEW_SCALE <= preview_scale <= MAX_PREVIEW_SCALE
        ):
            raise ValueError(
                f"preview_scale must be between {MIN_PREVIEW_SCALE} and {MAX_PREVIEW_SCALE}"
            )
        requested = Path(str(raw_output_dir)).expanduser()
        if not requested.is_absolute():
            requested = WORKSPACE_ROOT / requested
        output_dir = await asyncio.to_thread(ensure_output_dir, requested)
        saved = resolved_store.save_workspace_settings(
            output_dir=str(output_dir),
            target_pages=pages,
            preview_scale=preview_scale,
        )
        resolved_settings.generation.output_dir = str(saved["output_dir"])
        resolved_settings.generation.target_pages = int(saved["target_pages"])
        return {
            "output_dir": saved["output_dir"],
            "target_pages": saved["target_pages"],
            "preview_scale": saved["preview_scale"],
        }

    def owned_output_path(raw: str) -> Path:
        candidate = Path(raw).expanduser().resolve()
        allowed = resolved_settings.output_dir.resolve()
        try:
            candidate.relative_to(allowed)
        except ValueError:
            raise app_error("OPEN_FILE_FAILED", technical="path-outside-output") from None
        if candidate.is_symlink() or not candidate.exists():
            raise app_error("OPEN_FILE_FAILED", technical="path-missing")
        return candidate

    @application.post("/api/v1/artifacts/open")
    async def open_artifact(payload: dict[str, Any] = Body(...)) -> dict[str, bool]:
        open_local_path(owned_output_path(str(payload.get("path", ""))))
        return {"opened": True}

    @application.post("/api/v1/artifacts/open-folder")
    async def open_folder(payload: dict[str, Any] = Body(...)) -> dict[str, bool]:
        path = owned_output_path(str(payload.get("path", "")))
        open_local_path(path if path.is_dir() else path.parent)
        return {"opened": True}

    return application


__all__ = ["create_app"]
