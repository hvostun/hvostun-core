from pathlib import Path

import sentry_sdk
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.admin.deps import CsrfCookieMiddleware
from app.admin.router import router as admin_router
from app.api.v1.errors import install_mobile_error_handlers
from app.api.v1.router import router as mobile_api_router
from app.core.config import settings

if settings.SENTRY_DSN and settings.FASTAPI_ENV != "development":
    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), enable_tracing=True)

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=None,
    docs_url=None,
    redoc_url=None,
)

app.add_middleware(CsrfCookieMiddleware)
if settings.mobile_cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.mobile_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
install_mobile_error_handlers(app)
app.include_router(mobile_api_router, prefix="/api/v1")
app.include_router(admin_router)
app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).resolve().parent / "admin" / "static"),
    name="static",
)


@app.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"status": "ok"}
