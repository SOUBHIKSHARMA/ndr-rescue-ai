"""Builds the real runtime pieces (TMS client, engine, executor) from settings. Shared by the worker and the APIs."""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.credentials import TenantCredential
from app.models.ops import TmsWriteback
from app.models.shipments import NdrCase
from app.safety.secrets import decrypt_secret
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


def retry_writeback_any_tenant(
    session: Session,
    settings: Settings,
    row: TmsWriteback,
    *,
    default_executor: TmsExecutor,
) -> None:
    """Background retry for a write-back of ANY tenant: ours uses our key; eval tenants use their stored (encrypted) key."""
    case = session.get(NdrCase, row.ndr_case_id)
    if case is None:
        return
    if case.tenant_ref == settings.tms_tenant_id:
        default_executor.retry(row)
        return
    credential = session.execute(
        select(TenantCredential).where(TenantCredential.tenant_ref == case.tenant_ref)
    ).scalar_one_or_none()
    if credential is None or not settings.app_encryption_key:
        return  # cannot reach that tenant; the row stays visible for ops
    api_key = decrypt_secret(credential.api_key_encrypted, settings.app_encryption_key)
    with make_tms_client(settings, api_key=api_key, tenant_ref=case.tenant_ref) as client:
        TmsExecutor(session, client, durable=False).retry(row)