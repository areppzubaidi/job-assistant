import io

from pypdf import PdfWriter

from app.config import settings
from tests.conftest import RESUME_TEXT, make_docx, register, upload


def blank_pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def result(client, response):
    return client.get(f"/resumes/{response.json()['id']}").json()


def test_docx_that_unpacks_too_large_is_rejected(client, fake_llm, monkeypatch):
    register(client)
    monkeypatch.setattr(settings, "max_uncompressed_bytes", 1000)
    got = result(client, upload(client, make_docx(RESUME_TEXT)))
    assert got["status"] == "failed" and "too large once unpacked" in got["error"]
    assert fake_llm.calls == []


def test_pdf_with_too_many_pages_is_rejected(client, fake_llm):
    register(client)
    got = result(client, upload(client, blank_pdf(25), "cv.pdf"))
    assert got["status"] == "failed" and "too many pages" in got["error"]
    assert fake_llm.calls == []


def test_pdf_without_text_is_reported_not_guessed(client, fake_llm):
    register(client)
    got = result(client, upload(client, blank_pdf(2), "cv.pdf"))
    assert got["status"] == "failed" and "No readable text" in got["error"]
    assert fake_llm.calls == []
