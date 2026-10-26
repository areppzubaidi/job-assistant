import hashlib
import io
import uuid

from docx import Document

from app import storage
from app.db import SessionLocal
from app.exports import get_pdf_converter, make_filename
from app.main import app
from app.models import Export, TailoredResume
from app.pdf import PdfConversionError
from tests.conftest import register
from tests.test_tailoring import LINUX, change, decide, start


def approved(client, fake_llm):
    jid, tid = start(client, fake_llm)
    t = client.get(f"/tailored/{tid}").json()
    decide(client, tid, change(t, LINUX)["id"], decision="accepted")
    assert client.post(f"/tailored/{tid}/approve").status_code == 200
    return jid, tid


def export(client, tid, fmt="docx"):
    return client.post(f"/tailored/{tid}/exports", json={"format": fmt})


def doc_texts(data: bytes) -> list[str]:
    return [p.text for p in Document(io.BytesIO(data)).paragraphs]


def test_export_is_blocked_until_approved(client, fake_llm):
    _, tid = start(client, fake_llm)
    r = export(client, tid)
    assert r.status_code == 409
    assert "approve" in r.json()["detail"].lower()


def test_docx_export_and_download(client, fake_llm):
    _, tid = approved(client, fake_llm)
    r = export(client, tid)
    assert r.status_code == 201
    body = r.json()
    assert body["format"] == "docx"
    assert body["filename"] == "Test_User_DevOps_Engineer.docx"

    dl = client.get(f"/exports/{body['id']}/download")
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert body["filename"] in dl.headers["content-disposition"]
    data = dl.content
    assert data.startswith(b"PK")
    assert body["size_bytes"] == len(data)
    assert body["sha256"] == hashlib.sha256(data).hexdigest()

    t = doc_texts(data)
    assert t[0] == "Test User"
    assert "Administered and maintained Linux servers." in t
    assert "Ran k3s at home." in t
    assert "Ran 12 k3s clusters at home." not in t  # blocked suggestion never reaches the file
    assert "Professional experience: Linux" in t
    assert "Training and coursework: Terraform" in t


def test_pdf_export_uses_converter(client, fake_llm):
    _, tid = approved(client, fake_llm)
    app.dependency_overrides[get_pdf_converter] = lambda: (lambda b: b"%PDF-1.7 fake")
    r = export(client, tid, "pdf")
    assert r.status_code == 201 and r.json()["filename"].endswith(".pdf")
    dl = client.get(f"/exports/{r.json()['id']}/download")
    assert dl.headers["content-type"] == "application/pdf"
    assert dl.content.startswith(b"%PDF")


def test_pdf_unavailable_gives_503(client, fake_llm, monkeypatch):
    _, tid = approved(client, fake_llm)
    monkeypatch.setattr("app.pdf.shutil.which", lambda name: None)
    assert export(client, tid, "pdf").status_code == 503


def test_pdf_conversion_failure_gives_502(client, fake_llm):
    _, tid = approved(client, fake_llm)

    def boom(_):
        raise PdfConversionError("x")

    app.dependency_overrides[get_pdf_converter] = lambda: boom
    assert export(client, tid, "pdf").status_code == 502


def test_tampered_snapshot_is_refused(client, fake_llm):
    _, tid = approved(client, fake_llm)
    with SessionLocal() as db:
        tr = db.get(TailoredResume, uuid.UUID(tid))
        snap = dict(tr.approved_snapshot)
        snap["summary"] = "tampered"
        tr.approved_snapshot = snap
        db.commit()
    r = export(client, tid)
    assert r.status_code == 409
    assert "summary changed" in r.json()["detail"]["problems"]


def test_list_and_delete_exports(client, fake_llm):
    _, tid = approved(client, fake_llm)
    first = export(client, tid).json()
    export(client, tid)
    assert len(client.get(f"/tailored/{tid}/exports").json()) == 2

    with SessionLocal() as db:
        key = db.get(Export, uuid.UUID(first["id"])).storage_key
    assert storage.exists(key)
    assert client.delete(f"/exports/{first['id']}").status_code == 204
    assert not storage.exists(key)
    assert client.get(f"/exports/{first['id']}/download").status_code == 404
    assert len(client.get(f"/tailored/{tid}/exports").json()) == 1


def test_isolation_between_users(client, make_client, fake_llm):
    _, tid = approved(client, fake_llm)
    eid = export(client, tid).json()["id"]
    other = make_client()
    register(other, "b@example.com")
    assert export(other, tid).status_code == 404
    assert other.get(f"/tailored/{tid}/exports").status_code == 404
    assert other.get(f"/exports/{eid}/download").status_code == 404
    assert other.delete(f"/exports/{eid}").status_code == 404


def test_requires_auth_and_valid_format(client, fake_llm):
    assert export(client, "00000000-0000-0000-0000-000000000000").status_code == 401
    _, tid = approved(client, fake_llm)
    assert export(client, tid, "exe").status_code == 422


def test_deleting_a_job_removes_exports_and_files(client, fake_llm):
    jid, tid = approved(client, fake_llm)
    eid = export(client, tid).json()["id"]
    with SessionLocal() as db:
        key = db.get(Export, uuid.UUID(eid)).storage_key
    assert client.delete(f"/jobs/{jid}").status_code == 204
    assert not storage.exists(key)
    with SessionLocal() as db:
        assert db.query(Export).count() == 0


def test_filenames_are_sanitized():
    assert make_filename("Test User", "DevOps Engineer", "docx") == "Test_User_DevOps_Engineer.docx"
    assert make_filename(None, None, "docx") == "resume.docx"
    name = make_filename("Ahmad bin <Ali>", "../etc/passwd", "pdf")
    assert "/" not in name and "\\" not in name and ".." not in name and name.endswith(".pdf")
