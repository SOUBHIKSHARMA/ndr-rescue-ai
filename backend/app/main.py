"""FastAPI entry point."""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.api.chat import router as chat_router
from app.api.console import router as console_router, seed_demo_operator
from app.api.eval import router as eval_router
from app.config import get_settings
from app.db import SessionLocal, database_status, engine
from app.safety.pii import PiiMaskingFilter

settings = get_settings()


def install_pii_filter() -> None:
    """Mask phone numbers, pincodes, emails and long digit runs in EVERY log line (M6).

    Filters on a logger don't apply to records passed up from child loggers, so the filter is added
    to the handlers that actually write output.
    """
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        for handler in logging.getLogger(name).handlers:
            if not any(isinstance(f, PiiMaskingFilter) for f in handler.filters):
                handler.addFilter(PiiMaskingFilter())


@asynccontextmanager
async def lifespan(_: FastAPI):
    install_pii_filter()
    if engine is not None:
        try:
            with SessionLocal() as session:
                seed_demo_operator(session, settings)  # the console test login from the README
        except Exception:  # the API must still start if the database is briefly unavailable
            logging.getLogger(__name__).warning("Could not seed the demo operator; will retry on next start")
    worker = None
    if settings.worker_enabled and settings.tms_api_key and settings.tms_tenant_id and settings.phone_hash_salt:
        from app.worker import BackgroundWorker

        worker = BackgroundWorker(settings)
        worker.start()
    yield
    if worker is not None:
        worker.stop()


app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)

# Allow the Next.js console (a different origin) to call this API from the browser.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)

# Official evaluation API (returns 404 unless EVAL_API_ENABLED=true).
app.include_router(eval_router)

# Operations console API (login required): shipment list, conversations, takeover, metrics.
app.include_router(console_router)

# WhatsApp-style customer chat (demo channel in our own sandbox tenant).
app.include_router(chat_router)


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    database: str
    worker: str
    time: datetime


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """The bare backend address has no page of its own; send visitors to the interactive API docs."""
    return RedirectResponse(url="/docs")


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness + dependency check used by the console, the hosting platform and uptime monitors."""
    db = database_status()
    return HealthResponse(
        status="ok" if db == "ok" else "degraded",
        service="ndr-rescue-api",
        version=settings.app_version,
        environment=settings.app_env,
        database=db,
        worker="enabled" if settings.worker_enabled else "disabled",
        time=datetime.now(timezone.utc),
    )