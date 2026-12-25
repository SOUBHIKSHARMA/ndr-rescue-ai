"""Builds the real runtime pieces (TMS client, engine, executor) from settings. Shared by the worker and the APIs."""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import Settings
from app.services.conversation_engine import ConversationEngine
from app.services.tms_executor import TmsExecutor
from app.tms.client import CallRecord, TmsClient
from app.tms.rate_limiter import RateLimiter

# ONE limiter for the whole process: the TMS limit is per key, so every caller must share the budget.
SHARED_LIMITER = RateLimiter(max_calls=25, period_seconds=60.0)


def make_tms_client(
    settings: Settings,
    *,
    api_key: str | None = None,
    tenant_ref: str | None = None,
    call_buffer: list[CallRecord] | None = None,
    timeout_seconds: float = 15.0,
) -> TmsClient:
    """Client for our own sandbox tenant by default, or for another tenant's key (eval API)."""
    key = api_key or settings.tms_api_key
    ref = tenant_ref or settings.tms_tenant_id
    if not key or not ref:
        raise RuntimeError("TMS_API_KEY / TMS_TENANT_ID are not configured")
    return TmsClient(
        settings.tms_base_url,
        key,
        ref,
        SHARED_LIMITER,
        timeout_seconds=timeout_seconds,
        on_call=call_buffer.append if call_buffer is not None else None,
    )


def make_engine(
    session: Session,
    client: TmsClient,
    settings: Settings,
    *,
    call_buffer: list[CallRecord] | None = None,
    durable: bool = True,
) -> tuple[ConversationEngine, TmsExecutor]:
    """Conversation engine wired to the real TMS (writes only ever happen for DataSource.TMS cases)."""
    executor = TmsExecutor(session, client, call_buffer=call_buffer, durable=durable)
    engine = ConversationEngine(
        session,
        pincode_checker=client.check_pincode,
        executor=executor,
        clock=lambda: datetime.now(timezone.utc),
        settings=settings,
    )
    return engine, executor