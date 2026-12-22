"""FastAPI entry point."""
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.config import get_settings
from app.db import database_status

settings = get_settings()

app = FastAPI(title=settings.app_name, version=settings.app_version)

# Allow the Next.js console (a different origin) to call this API from the browser.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    database: str
    time: datetime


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
        time=datetime.now(timezone.utc),
    )