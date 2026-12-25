"""Due-job runner using SELECT ... FOR UPDATE SKIP LOCKED (no Celery/Redis)."""
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.conversations import Conversation
from app.models.enums import (
    AttentionReason, CaseStatus, ConversationMode, ConversationStage, EventActor,
    JobStatus, OutcomeType,
)
from app.models.ops import Job, TmsWriteback
from app.models.shipments import NdrCase, Shipment
from app.services.conversation_engine import ConversationEngine
from app.services.timeline import add_event
from app.services.tms_executor import WRITEBACK_RETRY_JOB


def run_due_jobs(
    session: Session,
    engine: ConversationEngine,
    now: datetime | None = None,
    limit: int = 50,
    writeback_retry: Callable[[TmsWriteback], object] | None = None,
) -> int:
    """Claim and run due jobs (reminders, no-reply hand-offs, TMS write-back retries). Returns count processed."""
    ts = now or datetime.now(timezone.utc)
    jobs = session.execute(
        select(Job)
        .where(Job.status == JobStatus.QUEUED, Job.run_at <= ts)
        .order_by(Job.run_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).scalars().all()

    processed = 0
    for job in jobs:
        job.status = JobStatus.RUNNING
        job.locked_at = ts
        job.attempts += 1
        try:
            if job.type == WRITEBACK_RETRY_JOB:
                if writeback_retry is None:
                    # This runner can't reach the TMS: leave the job for one that can.
                    job.status = JobStatus.QUEUED
                    job.run_at = ts + timedelta(minutes=5)
                else:
                    job.status = JobStatus.DONE  # mark done first so a follow-up retry can be queued
                    session.flush()
                    row = session.get(TmsWriteback, uuid.UUID(str(job.payload.get("writeback_id"))))
                    if row is not None:
                        writeback_retry(row)
                processed += 1
                continue

            conv_id = uuid.UUID(str(job.payload.get("conversation_id")))
            conv = session.get(Conversation, conv_id)
            if conv is None or conv.stage == ConversationStage.CLOSED or conv.mode != ConversationMode.AI:
                job.status = JobStatus.DONE
                processed += 1
                continue

            case = session.get(NdrCase, conv.ndr_case_id)
            shipment = session.get(Shipment, case.shipment_id)

            if job.type == "SEND_REMINDER":
                if conv.last_inbound_at is None and conv.reminder_count == 0 and not engine._is_opted_out(shipment):
                    lang = conv.language
                    engine._send_template(conv, shipment, case, "reminder", lang, brand=shipment.brand or "your")
                    conv.reminder_count = 1
                    case.status = CaseStatus.REMINDED
                    handoff = Job(
                        type="HANDOFF_NO_REPLY",
                        payload={"conversation_id": str(conv.id)},
                        run_at=ts + timedelta(minutes=engine.settings.handoff_delay_minutes),
                        status=JobStatus.QUEUED,
                        dedupe_key=f"handoff:{conv.id}",
                    )
                    session.add(handoff)
                job.status = JobStatus.DONE

            elif job.type == "HANDOFF_NO_REPLY":
                if conv.last_inbound_at is None and case.status == CaseStatus.REMINDED:
                    engine._commit_outcome(
                        case, shipment, OutcomeType.NO_RESPONSE, {}, {"rule": "no_reply_after_reminder"}
                    )
                    case.status = CaseStatus.NO_RESPONSE
                    case.attention_reason = AttentionReason.NO_RESPONSE
                    case.attention_since = ts
                    case.resolved_at = ts
                    engine._close(conv)
                    add_event(session, shipment.id, "HANDOFF_NO_REPLY", EventActor.SYSTEM, ndr_case_id=case.id)
                job.status = JobStatus.DONE
            else:
                job.status = JobStatus.DONE
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.last_error = str(exc)[:300]
        processed += 1

    session.flush()
    return processed