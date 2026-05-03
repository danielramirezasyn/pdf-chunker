import base64
import io
import re
import unicodedata

import pdfplumber

from app.models import ChunkItem

MIN_PAGE_CHARS = 50
MIN_CHUNK_CHARS = 80
MAX_CHUNK_CHARS = 1500

# Sentence boundary: period/exclamation/question followed by space + uppercase
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÜÑ])")


def _decode_pdf(pdf_base64: str) -> bytes:
    return base64.b64decode(pdf_base64)


def _sanitize(text: str) -> str:
    # Remove hyphenated line breaks: "docu-\nmento" → "documento"
    text = re.sub(r"-\n(\S)", r"\1", text)
    # Flatten remaining intra-paragraph newlines to a single space
    text = text.replace("\n", " ")
    # Strip control characters except \n (already replaced above)
    text = "".join(
        ch for ch in text
        if unicodedata.category(ch)[0] != "C"
    )
    # Collapse multiple spaces
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def _split_long_block(block: str) -> list[str]:
    """Split a block exceeding MAX_CHUNK_CHARS at sentence boundaries."""
    if len(block) <= MAX_CHUNK_CHARS:
        return [block]

    sentences = _SENTENCE_END.split(block)
    chunks: list[str] = []
    current = ""

    for sentence in sentences:
        if not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= MAX_CHUNK_CHARS:
            current += " " + sentence
        else:
            if current:
                chunks.append(current)
            current = sentence

    if current:
        chunks.append(current)

    return chunks if chunks else [block]


def extract_chunks(pdf_base64: str) -> tuple[list[ChunkItem], int, list[int]]:
    """
    Parse the base64 PDF and return (chunks, total_pages_pdf, pages_skipped).
    Never writes to disk — uses io.BytesIO throughout.
    """
    raw_bytes = _decode_pdf(pdf_base64)
    pdf_stream = io.BytesIO(raw_bytes)

    chunks: list[ChunkItem] = []
    pages_skipped: list[int] = []
    chunk_num = 0
    total_pages_pdf = 0

    with pdfplumber.open(pdf_stream) as pdf:
        total_pages_pdf = len(pdf.pages)

        for page_index, page in enumerate(pdf.pages):
            page_number = page_index + 1
            raw_text = page.extract_text()

            # Skip pages with no selectable text
            useful = len((raw_text or "").replace(" ", "").replace("\n", ""))
            if not raw_text or useful < MIN_PAGE_CHARS:
                pages_skipped.append(page_number)
                continue

            # Split page text into paragraph blocks at double newlines
            blocks = re.split(r"\n{2,}", raw_text)

            for block in blocks:
                sanitized = _sanitize(block)
                if not sanitized:
                    continue

                sub_chunks = _split_long_block(sanitized)
                for sub in sub_chunks:
                    if len(sub) < MIN_CHUNK_CHARS:
                        continue
                    chunk_num += 1
                    chunks.append(
                        ChunkItem(
                            chunk_num=chunk_num,
                            page_pdf=page_number,
                            text=sub,
                            char_count=len(sub),
                        )
                    )

    return chunks, total_pages_pdf, pages_skipped
