import io
import zipfile

from app.config import settings


class ExtractionError(Exception):
    """Message is safe to show to the user (never contains document content)."""


def detect_kind(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "docx"
    raise ExtractionError("Unsupported file. Upload a PDF or DOCX.")


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ExtractionError("Encrypted PDFs are not supported.")
    if len(reader.pages) > settings.max_pdf_pages:
        raise ExtractionError("The PDF has too many pages for a resume.")
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _check_docx_safety(data: bytes) -> None:
    try:
        infos = zipfile.ZipFile(io.BytesIO(data)).infolist()
    except zipfile.BadZipFile as exc:
        raise ExtractionError("Could not read the file. It may be corrupted.") from exc
    if len(infos) > 2000 or sum(i.file_size for i in infos) > settings.max_uncompressed_bytes:
        raise ExtractionError("The file is too large once unpacked.")


def _docx_text(data: bytes) -> str:
    from docx import Document

    _check_docx_safety(data)

    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def extract_text(data: bytes, kind: str) -> str:
    try:
        text = _pdf_text(data) if kind == "pdf" else _docx_text(data)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError("Could not read the file. It may be corrupted.") from exc
    text = text.strip()
    if len(text) < 50:
        raise ExtractionError("No readable text found. Scanned documents are not supported yet.")
    if len(text) > settings.max_text_chars:
        raise ExtractionError("The document is too long to process.")
    return text
