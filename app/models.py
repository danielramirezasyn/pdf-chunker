from pydantic import BaseModel, Field


# ── Request ──────────────────────────────────────────────────────────────────

class ChunkRequest(BaseModel):
    pdf_base64: str


# ── POST /chunk response ──────────────────────────────────────────────────────

class ChunkCreateResponse(BaseModel):
    job_id: str
    status: str
    total_chunks: int
    total_pages_pdf: int
    pages_skipped: list[int]


# ── Chunk item inside GET response ────────────────────────────────────────────

class ChunkItem(BaseModel):
    chunk_num: int
    page_pdf: int
    text: str
    char_count: int


# ── GET /chunk/{job_id} response ──────────────────────────────────────────────

class ChunkPageResponse(BaseModel):
    job_id: str
    page: int
    page_size: int
    total_chunks: int
    total_pages_response: int
    has_next: bool
    chunks: list[ChunkItem]


# ── DELETE /chunk/{job_id} response ──────────────────────────────────────────

class DeleteResponse(BaseModel):
    status: str
    job_id: str


# ── GET /health response ──────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
