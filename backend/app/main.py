import asyncio
import signal
from contextlib import asynccontextmanager
import logging
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.app.core.config import ROOT_DIR, Settings, settings
from backend.app.core import local_db
from backend.app.core.database import ensure_schema_revision, watch_schema_revision
from backend.app.api.v1.router import api_router
from backend.app.modules.storage import disk_cleaner
from backend.app.modules.translation import srt_jobs, srt_translator
from backend.app.shared import sse_hub
from backend.app.shared.sse_hub import notification_hub
from backend.app.modules.pipeline.tus_uploads import TUS_CORS_EXPOSE_HEADERS
from backend.app.modules.render.router import PREVIEW_RESPONSE_HEADERS
from backend.app.modules.ocr.router import FRAME_RESPONSE_HEADERS

logger = logging.getLogger(__name__)

SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}

_ENCODED_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = tuple(
    (key.lower().encode("latin-1"), value.encode("latin-1"))
    for key, value in SECURITY_HEADERS.items()
)


class _SecurityHeadersMiddleware:
    """Pure ASGI middleware injecting hardened HTTP headers on every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing_keys = {k.lower() for k, _ in headers}
                for key_bytes, val_bytes in _ENCODED_SECURITY_HEADERS:
                    if key_bytes not in existing_keys:
                        headers.append((key_bytes, val_bytes))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


_STATIC_ASSET_EXTENSIONS: tuple[str, ...] = (
    ".js",
    ".mjs",
    ".css",
    ".map",
    ".ico",
    ".png",
    ".svg",
    ".woff",
    ".woff2",
    ".webp",
)


def _is_missing_static_asset_request(requested_path: str) -> bool:
    cleaned = unquote(requested_path).lstrip("/").lower()
    if not cleaned:
        return False
    if cleaned.startswith("assets/"):
        return True
    return any(cleaned.endswith(ext) for ext in _STATIC_ASSET_EXTENSIONS)


def _static_cache_headers(static_root: Path, target: Path) -> dict[str, str]:
    root_resolved = static_root.resolve()
    target_resolved = target.resolve()
    if target_resolved.name == "index.html":
        return {"Cache-Control": "no-cache, no-store, must-revalidate"}
    try:
        rel = target_resolved.relative_to(root_resolved)
    except ValueError:
        return {"Cache-Control": "no-cache, no-store, must-revalidate"}
    if rel.parts and rel.parts[0] == "assets":
        return {"Cache-Control": "public, max-age=31536000, immutable"}
    return {"Cache-Control": "public, max-age=3600"}


def resolve_spa_file_path(static_root: Path, requested_path: str) -> Path:
    """Resolve safe SPA asset path inside dist/ preventing path traversal."""
    if not isinstance(requested_path, str):
        raise ValueError("Đường dẫn tệp không hợp lệ.")

    decoded_path = unquote(requested_path)
    for candidate_str in (requested_path, decoded_path):
        if "\x00" in candidate_str or "\\" in candidate_str:
            raise ValueError("Đường dẫn chứa ký tự không hợp lệ.")
        segments = [seg for seg in candidate_str.split("/") if seg]
        if any(seg == ".." for seg in segments):
            raise ValueError("Phát hiện truy cập vượt cấp thư mục không hợp lệ.")

    root_resolved = static_root.resolve()
    index_file = (root_resolved / "index.html").resolve()
    if not index_file.is_relative_to(root_resolved) or not index_file.is_file():
        raise FileNotFoundError("Không tìm thấy index.html trong thư mục giao diện.")

    rel_path = decoded_path.lstrip("/")
    if not rel_path:
        return index_file

    target = (root_resolved / rel_path).resolve()
    if not target.is_relative_to(root_resolved):
        raise ValueError("Đường dẫn vượt ngoài thư mục tĩnh cho phép.")

    if target.is_file():
        return target

    return index_file


def create_app(
    app_settings: Settings | None = None,
    *,
    static_dir: Path | None = None,
) -> FastAPI:
    """Application factory for NOZVI Studio Backend."""
    active_settings = app_settings or settings
    is_prod = active_settings.APP_ENV == "production"

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if is_prod and not sse_hub._is_test_runtime():
            active_settings.validate_phase3_runtime_settings()
        revision_task: asyncio.Task | None = None
        if not sse_hub._is_test_runtime():
            if not await ensure_schema_revision():
                # Started offline: shut down later if this turns out to be the old database.
                revision_task = asyncio.create_task(
                    watch_schema_revision(lambda: signal.raise_signal(signal.SIGINT))
                )
            await local_db.ensure_local_db_ready()
        await notification_hub.start()
        if not sse_hub._is_test_runtime():
            try:
                await srt_translator.recover_orphaned_translations()
                await srt_translator.resume_all_waiting()
            except Exception as exc:
                logger.warning("Failed to recover orphaned Step 2 translations: %s", exc)
            try:
                await srt_jobs.recover_interrupted_jobs()
            except Exception as exc:
                logger.warning("Failed to recover interrupted SRT jobs: %s", exc)
        cleaner_stop = asyncio.Event()
        cleaner_task: asyncio.Task | None = None
        if active_settings.DISK_CLEANER_ENABLED and not sse_hub._is_test_runtime():
            cleaner_task = asyncio.create_task(disk_cleaner.disk_cleaner_loop(cleaner_stop))
        try:
            yield
        finally:
            cleaner_stop.set()
            if revision_task is not None:
                revision_task.cancel()
            if cleaner_task is not None:
                cleaner_task.cancel()
                try:
                    await cleaner_task
                except (asyncio.CancelledError, Exception):
                    pass
            await notification_hub.stop()

    application = FastAPI(
        title=active_settings.PROJECT_NAME,
        openapi_url=None if is_prod else f"{active_settings.API_V1_STR}/openapi.json",
        docs_url=None if is_prod else f"{active_settings.API_V1_STR}/docs",
        redoc_url=None if is_prod else f"{active_settings.API_V1_STR}/redoc",
        lifespan=lifespan,
    )

    application.add_middleware(_SecurityHeadersMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            *TUS_CORS_EXPOSE_HEADERS,
            *PREVIEW_RESPONSE_HEADERS,
            *FRAME_RESPONSE_HEADERS,
            "Content-Range",
            "Accept-Ranges",
            "Content-Length",
        ],
    )

    # Mount primary API router strictly under /api/v1 (legacy /api/* removed)
    application.include_router(api_router, prefix=active_settings.API_V1_STR)

    @application.api_route(
        "/api",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    @application.api_route(
        "/api/{rest_of_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    async def api_not_found(rest_of_path: str = "") -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "Not Found"})

    default_dist_dir = ROOT_DIR / "dist"
    resolved_static_dir = (
        static_dir
        if static_dir is not None
        else (default_dist_dir if is_prod and default_dist_dir.is_dir() else None)
    )

    if resolved_static_dir is not None and resolved_static_dir.is_dir():

        @application.get("/", include_in_schema=False)
        async def serve_spa_root() -> FileResponse:
            target = resolve_spa_file_path(resolved_static_dir, "")
            return FileResponse(
                target,
                headers=_static_cache_headers(resolved_static_dir, target),
            )

        @application.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa_path(full_path: str, request: Request):
            if full_path == "api" or full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "Not Found"})

            raw_path_bytes = request.scope.get("raw_path")
            raw_path_str = (
                raw_path_bytes.decode("latin-1", errors="ignore")
                if isinstance(raw_path_bytes, (bytes, bytearray))
                else full_path
            )
            try:
                resolve_spa_file_path(resolved_static_dir, raw_path_str)
                target = resolve_spa_file_path(resolved_static_dir, full_path)
            except (ValueError, FileNotFoundError):
                return JSONResponse(status_code=404, content={"detail": "Not Found"})

            index_file = (resolved_static_dir.resolve() / "index.html").resolve()
            if target.resolve() == index_file and _is_missing_static_asset_request(
                full_path
            ):
                return JSONResponse(
                    status_code=404,
                    content={"detail": "Not Found"},
                    headers={"Cache-Control": "no-store"},
                )

            return FileResponse(
                target,
                headers=_static_cache_headers(resolved_static_dir, target),
            )

    else:

        @application.get("/", summary="Root Endpoint")
        def root() -> dict:
            return {
                "service": "NOZVI Studio API",
                "version": "1.0.0",
                "backend": "Python FastAPI",
                "docs": None if is_prod else f"{active_settings.API_V1_STR}/docs",
            }

    return application


app = create_app()
