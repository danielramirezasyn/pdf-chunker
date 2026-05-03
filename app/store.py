import logging
import os
import threading
import uuid
from datetime import datetime, timedelta
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler

from app.models import ChunkItem

logger = logging.getLogger(__name__)

JOB_TTL_MIN: int = int(os.getenv("JOB_TTL_MIN", "30"))
MAX_JOBS: int = int(os.getenv("MAX_JOBS", "20"))

_store: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


def _purge_expired() -> None:
    """Background task: remove jobs whose TTL has elapsed."""
    cutoff = datetime.utcnow() - timedelta(minutes=JOB_TTL_MIN)
    with _lock:
        expired = [jid for jid, job in _store.items() if job["created_at"] < cutoff]
        for jid in expired:
            del _store[jid]
            logger.info("job_id=%s purged (TTL expired)", jid)


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler()
    scheduler.add_job(_purge_expired, "interval", minutes=5, id="purge_expired_jobs")
    scheduler.start()
    logger.info("APScheduler started — purge job every 5 minutes")
    return scheduler


def create_job(
    chunks: list[ChunkItem],
    total_pages_pdf: int,
    pages_skipped: list[int],
) -> str:
    with _lock:
        if len(_store) >= MAX_JOBS:
            raise CapacityError()

        job_id = str(uuid.uuid4())
        _store[job_id] = {
            "chunks": chunks,
            "created_at": datetime.utcnow(),
            "meta": {
                "total_pages_pdf": total_pages_pdf,
                "pages_skipped": pages_skipped,
            },
        }
        logger.info("job_id=%s created, total_chunks=%d", job_id, len(chunks))
        return job_id


def get_job(job_id: str) -> dict[str, Any] | None:
    with _lock:
        return _store.get(job_id)


def delete_job(job_id: str) -> bool:
    with _lock:
        if job_id not in _store:
            return False
        del _store[job_id]
        logger.info("job_id=%s deleted by client", job_id)
        return True


class CapacityError(Exception):
    pass
