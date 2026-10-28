from dataclasses import dataclass
from io import BytesIO

from docx import Document as DocxFile
from pypdf import PdfReader


MAX_CHUNK_CHARS = 1200
CHUNK_OVERLAP_CHARS = 200


@dataclass(frozen=True)
class ExtractedChunk:
    content: str
    page_number: int | None
    start_offset: int
    end_offset: int


@dataclass(frozen=True)
class ProcessingResult:
    status: str
    error: str | None
    chunks: list[ExtractedChunk]


def normalize_text(value: str) -> str:
    lines = [' '.join(line.split()) for line in value.splitlines()]
    return '\n'.join(line for line in lines if line)


def chunk_text(text: str, page_number: int | None = None) -> list[ExtractedChunk]:
    text = normalize_text(text)
    if not text:
        return []
    chunks: list[ExtractedChunk] = []
    cursor = 0
    while cursor < len(text):
        limit = min(cursor + MAX_CHUNK_CHARS, len(text))
        end = limit
        if limit < len(text):
            boundary = max(text.rfind('\n', cursor + MAX_CHUNK_CHARS // 2, limit), text.rfind(' ', cursor + MAX_CHUNK_CHARS // 2, limit))
            if boundary > cursor:
                end = boundary
        content = text[cursor:end].strip()
        if content:
            chunks.append(ExtractedChunk(content=content, page_number=page_number, start_offset=cursor, end_offset=end))
        if end >= len(text):
            break
        cursor = max(end - CHUNK_OVERLAP_CHARS, cursor + 1)
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
    return chunks


def process_document(content: bytes, extension: str) -> ProcessingResult:
    try:
        if extension == '.pdf':
            chunks: list[ExtractedChunk] = []
            for page_number, page in enumerate(PdfReader(BytesIO(content)).pages, 1):
                chunks.extend(chunk_text(page.extract_text() or '', page_number))
        elif extension == '.docx':
            document = DocxFile(BytesIO(content))
            chunks = chunk_text('\n'.join(paragraph.text for paragraph in document.paragraphs))
        else:
            return ProcessingResult('unsupported', 'Định dạng này chưa hỗ trợ trích xuất nội dung.', [])
    except Exception:
        # Parsing errors are recorded without exposing parser or file internals.
        return ProcessingResult('failed', 'Không thể trích xuất nội dung tài liệu.', [])
    if not chunks:
        return ProcessingResult('empty', 'Tài liệu không có văn bản có thể trích xuất.', [])
    return ProcessingResult('ready', None, chunks)
