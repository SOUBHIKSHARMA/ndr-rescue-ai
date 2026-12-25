"""In-process background worker (no Celery/Redis).

Every SYNC_INTERVAL_SECONDS: pull open NDRs from the TMS and start conversations for new ones.
Every JOBS_INTERVAL_SECONDS: run due jobs (one reminder, no-reply hand-offs, TMS write-back retries).
Started from the FastAPI lifespan only when WORKER_ENABLED=true.
"""
import logging
import threading
import time

from app.config import Settings
from app.db import SessionLocal
from app.services.initiation import initiate_new_cases
from app.services.jobs import run_due_jobs
from app.services.runtime import make_engine, make_tms_client, retry_writeback_any_tenant
from app.services.sync import sync_open_ndrs
from app.services.tms_executor import record_calls
from app.tms.client import CallRecord

logger = logging.getLogger("ndr.worker")


class BackgroundWorker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_sync = 0.0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="ndr-worker", daemon=True)
        self._thread.start()
        logger.info("Background worker started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.is_set():
            if time.monotonic() - self._last_sync >= self.settings.sync_interval_seconds:
                self._last_sync = time.monotonic()
                self._safe(self.sync_and_initiate, "sync")
            self._safe(self.run_jobs, "jobs")
            self._stop.wait(self.settings.jobs_interval_seconds)

    def _safe(self, fn, name: str) -> None:
        try:
            fn()
        except Exception:  # never let one failure kill the worker; details are PII-masked by the log filter
            logger.exception("Worker task %s failed", name)

    def sync_and_initiate(self) -> None:
        calls: list[CallRecord] = []
        with SessionLocal() as session, make_tms_client(self.settings, call_buffer=calls) as client:
            run = sync_open_ndrs(
                session, client,
                tenant_ref=self.settings.tms_tenant_id,
                phone_salt=self.settings.phone_hash_salt,
                call_buffer=calls,
            )
            engine, _ = make_engine(session, client, self.settings)
            started = initiate_new_cases(
                session, engine, tenant_ref=self.settings.tms_tenant_id, limit=self.settings.initiate_batch_size
            )
            logger.info("Sync %s: %s upserted, %s new, %s conversations started",
                        run.status, run.records_upserted, run.new_cases, started)

    def run_jobs(self) -> None:
        calls: list[CallRecord] = []
        with SessionLocal() as session, make_tms_client(self.settings, call_buffer=calls) as client:
            engine, executor = make_engine(session, client, self.settings, call_buffer=calls, durable=False)
            processed = run_due_jobs(
                session, engine,
                writeback_retry=lambda row: retry_writeback_any_tenant(
                    session, self.settings, row, default_executor=executor),
            )
            record_calls(session, self.settings.tms_tenant_id, calls)
            session.commit()
            if processed:
                logger.info("Processed %s due jobs", processed)