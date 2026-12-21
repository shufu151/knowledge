from pathlib import Path
from secrets import token_urlsafe
from contextlib import asynccontextmanager
import asyncio

from decouple import config
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from theflow.settings import settings as flowsettings

from .middleware import UserContextMiddleware
from .routers import admin, auth, conversations, evaluation, knowledge, meta, mcp, preferences, reviews
from .services.document_review import cleanup_expired_reviews

application = None
_retention_task = None
_review_cleanup_task = None
_durable_worker_task = None


def _session_secret() -> str:
    configured_secret = config("KH_SESSION_SECRET", default=None)
    if configured_secret:
        return configured_secret
    secret_path = Path(flowsettings.KH_APP_DATA_DIR) / "api-session.secret"
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    if not secret_path.exists():
        secret_path.write_text(token_urlsafe(48), encoding="utf-8")
    return secret_path.read_text(encoding="utf-8").strip()


@asynccontextmanager
async def lifespan(api: FastAPI):
    global application, _retention_task, _review_cleanup_task, _durable_worker_task
    from ktem.application import Application
    from .services.retention import retention_worker

    from . import task_store

    task_store.recover_interrupted()
    task_store.resume_interrupted_uploads()
    application = Application()
    api.state.ktem_application = application
    _retention_task = asyncio.create_task(retention_worker(get_application))
    _review_cleanup_task = asyncio.create_task(_review_cleanup_worker())
    from .task_worker import durable_worker

    _durable_worker_task = asyncio.create_task(durable_worker(application))
    yield
    _retention_task.cancel()
    _review_cleanup_task.cancel()
    _durable_worker_task.cancel()
    try:
        await _retention_task
    except asyncio.CancelledError:
        pass
    try:
        await _durable_worker_task
    except asyncio.CancelledError:
        pass
    try:
        await _review_cleanup_task
    except asyncio.CancelledError:
        pass


async def _review_cleanup_worker():
    while True:
        await asyncio.to_thread(cleanup_expired_reviews)
        await asyncio.sleep(300)


def get_application():
    if application is None:
        raise RuntimeError("API 应用尚未完成初始化")
    return application


def create_api_app() -> FastAPI:
    api = FastAPI(title="康尚知识问答助手 API", version="1.0.0", lifespan=lifespan)
    api.add_middleware(UserContextMiddleware)
    api.add_middleware(
        SessionMiddleware,
        secret_key=_session_secret(),
        session_cookie="kh_session",
        same_site="lax",
        https_only=config("KH_COOKIE_SECURE", default=False, cast=bool),
        max_age=60 * 60 * 24 * 14,
    )
    api.include_router(auth.router, prefix="/api/v1")
    api.include_router(admin.router, prefix="/api/v1")
    api.include_router(mcp.router, prefix="/api/v1")
    api.include_router(evaluation.router, prefix="/api/v1")
    api.include_router(meta.router, prefix="/api/v1")
    api.include_router(preferences.router, prefix="/api/v1")
    api.include_router(reviews.router, prefix="/api/v1")
    api.include_router(conversations.router, prefix="/api/v1")
    api.include_router(knowledge.router, prefix="/api/v1")

    frontend_dist = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    index_file = frontend_dist / "index.html"
    if (frontend_dist / "assets").is_dir():
        api.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="frontend-assets")

    @api.get("/", include_in_schema=False)
    def frontend_index():
        if index_file.is_file():
            return FileResponse(index_file, headers={"Cache-Control": "no-cache"})
        return {"message": "新版前端尚未构建，请先在 frontend 目录运行 npm run build。"}

    @api.get("/{path:path}", include_in_schema=False)
    def frontend_routes(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="找不到此接口。")
        requested = (frontend_dist / path).resolve()
        if frontend_dist.resolve() in requested.parents and requested.is_file():
            return FileResponse(requested)
        return frontend_index()

    return api


app = create_api_app()
