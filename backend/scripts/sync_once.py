"""Run one open-NDR sync against the configured TMS sandbox tenant. Prints counts only."""
import time

from app.config import get_settings
from app.db import SessionLocal
from app.services.sync import sync_open_ndrs
from app.tms.client import CallRecord, TmsClient
from app.tms.rate_limiter import RateLimiter


def main() -> None:
    settings = get_settings()
    if not settings.tms_api_key or not settings.tms_tenant_id or not settings.phone_hash_salt:
        raise RuntimeError("Missing TMS_API_KEY, TMS_TENANT_ID, or PHONE_HASH_SALT in backend/.env")

    calls: list[CallRecord] = []
    limiter = RateLimiter(max_calls=25, period_seconds=60.0)
    t0 = time.monotonic()

    with SessionLocal() as session:
        with TmsClient(
            settings.tms_base_url,
            settings.tms_api_key,
            settings.tms_tenant_id,
            limiter,
            on_call=calls.append,
        ) as client:
            run = sync_open_ndrs(
                session,
                client,
                tenant_ref=settings.tms_tenant_id,
                phone_salt=settings.phone_hash_salt,
                call_buffer=calls,
            )

    duration = time.monotonic() - t0
    print(f"status={run.status}")
    print(f"pages_fetched={run.pages_fetched}")
    print(f"records_upserted={run.records_upserted}")
    print(f"new_cases={run.new_cases}")
    print(f"retries={run.retries}")
    print(f"rate_limited_count={run.rate_limited_count}")
    print(f"server_error_count={run.server_error_count}")
    print(f"duration_seconds={duration:.1f}")
    if run.error:
        print(f"error={run.error}")


if __name__ == "__main__":
    main()