import logging
import math
import os

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app import store
from app.chunker import extract_chunks
from app.models import (
    ChunkCreateResponse,
    ChunkItem,
    ChunkPageResponse,
    ChunkRequest,
    DeleteResponse,
    HealthResponse,
)
from app.store import CapacityError

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(title="pdf-chunker", version="1.0.0", docs_url=None, redoc_url=None)

_API_KEY: str = os.environ["API_KEY"]  # crash early if not set

_scheduler = None


@app.on_event("startup")
def _startup() -> None:
    global _scheduler
    _scheduler = store.start_scheduler()


@app.on_event("shutdown")
def _shutdown() -> None:
    if _scheduler:
        _scheduler.shutdown(wait=False)


# ── Auth middleware ───────────────────────────────────────────────────────────

@app.middleware("http")
async def require_api_key(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)

    key = request.headers.get("X-API-Key", "")
    if key != _API_KEY:
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid or missing API Key."},
        )
    return await call_next(request)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="pdf-chunker", version="1.0.0")


@app.post("/chunk", response_model=ChunkCreateResponse, status_code=201)
def create_chunk_job(body: ChunkRequest) -> ChunkCreateResponse:
    try:
        chunks, total_pages_pdf, pages_skipped = extract_chunks(body.pdf_base64)
    except Exception as exc:
        logger.exception("Failed to extract chunks: %s", exc)
        raise HTTPException(status_code=422, detail=f"PDF processing error: {exc}")

    try:
        job_id = store.create_job(chunks, total_pages_pdf, pages_skipped)
    except CapacityError:
        raise HTTPException(
            status_code=429,
            detail="Too many active jobs. Consume or delete existing jobs first.",
        )

    logger.info("job_id=%s ready, total_chunks=%d", job_id, len(chunks))
    return ChunkCreateResponse(
        job_id=job_id,
        status="ready",
        total_chunks=len(chunks),
        total_pages_pdf=total_pages_pdf,
        pages_skipped=pages_skipped,
    )


@app.get("/chunk/{job_id}", response_model=ChunkPageResponse)
def get_chunks(
    job_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=1000),
) -> ChunkPageResponse:
    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found or expired.")

    all_chunks: list[ChunkItem] = job["chunks"]
    total = len(all_chunks)
    total_pages = math.ceil(total / page_size) if total else 1

    start = (page - 1) * page_size
    end = start + page_size
    page_chunks = all_chunks[start:end]

    logger.info(
        "job_id=%s GET page=%d page_size=%d returned=%d",
        job_id, page, page_size, len(page_chunks),
    )

    return ChunkPageResponse(
        job_id=job_id,
        page=page,
        page_size=page_size,
        total_chunks=total,
        total_pages_response=total_pages,
        has_next=end < total,
        chunks=page_chunks,
    )


@app.delete("/chunk/{job_id}", response_model=DeleteResponse)
def delete_chunk_job(job_id: str) -> DeleteResponse:
    deleted = store.delete_job(job_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Job not found or expired.")
    return DeleteResponse(status="deleted", job_id=job_id)
