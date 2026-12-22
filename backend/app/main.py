"""FastAPI entry point. S1: health endpoint only."""
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.config import get_settings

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
    time: datetime


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness check used by the console, the hosting platform and uptime monitors."""
    return HealthResponse(
        status="ok",
        service="ndr-rescue-api",
        version=settings.app_version,
        environment=settings.app_env,
        time=datetime.now(timezone.utc),
    )