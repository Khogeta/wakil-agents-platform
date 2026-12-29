"""نقطة دخول خلفية FastAPI لمنصة «وكيل»."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

from .api import (
    agents,
    attachments,
    catalog,
    documents,
    evaluations,
    history,
    integrations,
    monitoring,
    runs,
    skills,
    updates,
    workflows,
)
from .business_data import ensure_business_db
from .config import get_settings
from .db import init_db
from .monitoring import start_metrics_scheduler, stop_metrics_scheduler
from .seed import seed_agents, seed_demo_runs, seed_workflows_and_evaluations
from .version import APP_VERSION

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("wakil.app")


class FrontendStaticFiles(StaticFiles):
    """يخدم ملفات الواجهة المبنية مع منع تخزين index.html مؤقتاً حتى تظهر التحديثات فوراً."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("text/html"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        elif path.replace("\\", "/").lstrip("/").startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    ensure_business_db()
    seed_agents()
    seed_workflows_and_evaluations()
    await seed_demo_runs()
    metrics_task = start_metrics_scheduler()
    try:
        yield
    finally:
        await stop_metrics_scheduler(metrics_task)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="واجهة منصة «وكيل» البرمجية",
        description=(
            "منصة عربية لبناء وإدارة وكلاء الذكاء الاصطناعي: محرّك تنفيذ مبني على LangGraph، "
            "أدوات مهيكلة، سجل تنفيذ كامل، وتتبّع للرموز والتكلفة التقديرية."
        ),
        version=APP_VERSION,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(agents.router)
    app.include_router(runs.router)
    app.include_router(catalog.router)
    app.include_router(skills.router)
    app.include_router(documents.router)
    app.include_router(attachments.router)
    app.include_router(integrations.router)
    app.include_router(monitoring.router)
    app.include_router(workflows.router)
    app.include_router(workflows.runs_router)
    app.include_router(workflows.orchestrations_router)
    app.include_router(evaluations.router)
    app.include_router(history.router)
    app.include_router(updates.router)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields: list[str] = []
        for error in exc.errors():
            location = [str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path")]
            if location:
                fields.append(".".join(location))
        detail = "بعض الحقول غير صالحة. تحقق من البيانات المدخلة ثم أعد المحاولة."
        if fields:
            detail += " الحقول المعنية: " + "، ".join(dict.fromkeys(fields)) + "."
        return JSONResponse(status_code=422, content={"detail": detail})

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if detail == "Not Found":
            detail = "المسار المطلوب غير موجود."
        elif detail == "Method Not Allowed":
            detail = "طريقة الطلب غير مسموحة لهذا المسار."
        return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server error", exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "حدث خطأ غير متوقع في الخادم. حاول مرة أخرى."})

    dist = settings.frontend_dist
    if (dist / "index.html").is_file():
        app.mount("/", FrontendStaticFiles(directory=str(dist), html=True), name="frontend")
    else:

        @app.get("/", include_in_schema=False)
        def frontend_not_built() -> dict[str, str]:
            return {
                "message": "واجهة «وكيل» غير مبنية بعد. شغّل الواجهة من مجلد frontend أو ابنِها بالأمر npm run build.",
                "docs": "/docs",
            }

    return app


app = create_app()
