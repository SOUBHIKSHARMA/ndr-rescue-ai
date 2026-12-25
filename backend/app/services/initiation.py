"""Automatically start the right conversation for every new NDR (official M3), oldest SLA deadline first."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import CaseStatus, Channel, DataSource
from app.models.shipments import NdrCase
from app.services.conversation_engine import ConversationEngine


def initiate_new_cases(
    session: Session,
    engine: ConversationEngine,
    *,
    data_source: DataSource = DataSource.TMS,
    tenant_ref: str | None = None,
    limit: int = 200,
    commit_every: int = 50,
) -> int:
    """Send the templated opening message to NEW cases (no LLM, no TMS call). Returns how many were started."""
    query = select(NdrCase).where(NdrCase.status == CaseStatus.NEW, NdrCase.data_source == data_source)
    if tenant_ref is not None:
        query = query.where(NdrCase.tenant_ref == tenant_ref)
    cases = session.execute(
        query.order_by(NdrCase.sla_deadline_at.asc().nulls_last(), NdrCase.attempted_at.asc()).limit(limit)
    ).scalars().all()

    started = 0
    for case in cases:
        engine.start(case, Channel.SIMULATED)
        started += 1
        if started % commit_every == 0:
            session.commit()
    session.commit()
    return started