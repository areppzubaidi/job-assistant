import os
import tempfile

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["STORAGE_DIR"] = tempfile.mkdtemp()

import io  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402

import pytest  # noqa: E402
from docx import Document  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402,F401
from app.db import Base, engine  # noqa: E402
from app.doc_schema import DocDraft  # noqa: E402
from app.job_schema import JobExtraction  # noqa: E402
from app.llm import provider_dep  # noqa: E402
from app.llm.base import LLMError  # noqa: E402
from app.main import app  # noqa: E402
from app.tailor_schema import TailoringProposal  # noqa: E402

SAMPLE_PROFILE = {
    "contact": {"name": "Test User", "email": "t@example.com", "links": []},
    "summary": "Systems administrator moving into DevOps.",
    "entries": [
        {
            "kind": "experience",
            "title": "System Administrator",
            "organization": "Example Sdn Bhd",
            "start_date": "2019",
            "is_current": True,
            "evidence_type": "professional",
            "bullets": [
                {"text": "Administered Linux servers.", "evidence_type": "professional"},
            ],
        },
        {
            "kind": "project",
            "title": "Homelab Kubernetes",
            "evidence_type": "homelab_project",
            "bullets": [{"text": "Ran k3s at home.", "evidence_type": "homelab_project"}],
        },
    ],
    "skills": [
        {"name": "Linux", "evidence_type": "professional"},
        {"name": "Terraform", "evidence_type": "training"},
    ],
}

SAMPLE_JOB = {
    "title": "DevOps Engineer",
    "company": "Acme",
    "location": "Kuala Lumpur",
    "country": "Malaysia",
    "work_arrangement": "hybrid",
    "years_required": 3,
    "requirements": [
        {"text": "Terraform", "kind": "mandatory", "category": "skill",
         "normalized_skill": "terraform"},
        {"text": "Kubernetes", "kind": "mandatory", "category": "skill",
         "normalized_skill": "k8s"},
        {"text": "Linux administration", "kind": "mandatory", "category": "skill",
         "normalized_skill": "linux"},
        {"text": "AWS Certified Solutions Architect", "kind": "preferred",
         "category": "qualification"},
    ],
}

JD_TEXT = (
    "DevOps Engineer at Acme, Kuala Lumpur (hybrid). We need 3+ years of experience with "
    "Terraform, Kubernetes and Linux administration. AWS Certified Solutions Architect is a plus."
)

RESUME_TEXT = (
    "Test User\nSystem Administrator at Example Sdn Bhd since 2019.\n"
    "Administered Linux servers and networks. Homelab Kubernetes with k3s."
)


DEFAULT_LETTER = (
    "Dear Hiring Manager,\n\n"
    "I am applying for the DevOps Engineer role at Acme in Kuala Lumpur. I currently work as a System "
    "Administrator at Example Sdn Bhd, where I administer Linux servers. Outside work I run k3s at home "
    "to build hands-on container skills.\n\n"
    "I would welcome the chance to discuss how my background fits your team.\n\n"
    "Sincerely,\nTest User"
)


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.proposal = None  # callable(payload) -> dict, used for tailoring
        self.doc_text = DEFAULT_LETTER

    def complete_json(self, *, system, user, schema):
        self.calls.append((system, user))
        if schema is DocDraft:
            return schema.model_validate({"text": self.doc_text})
        if schema is TailoringProposal:
            m = re.search(r"<tailoring_input>\n(.*)\n</tailoring_input>", user, re.DOTALL)
            payload = json.loads(m.group(1))
            data = self.proposal(payload) if self.proposal else {"changes": []}
            return schema.model_validate(data)
        data = SAMPLE_JOB if schema is JobExtraction else SAMPLE_PROFILE
        return schema.model_validate(data)


class FailingLLM:
    def complete_json(self, *, system, user, schema):
        raise LLMError("boom")


def make_docx(text: str) -> bytes:
    doc = Document()
    for line in text.split("\n"):
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _schema():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def make_client():
    return lambda: TestClient(app)


@pytest.fixture
def fake_llm():
    llm = FakeLLM()
    app.dependency_overrides[provider_dep] = lambda: llm
    return llm


@pytest.fixture
def failing_llm():
    app.dependency_overrides[provider_dep] = lambda: FailingLLM()


def register(client: TestClient, email: str = "user@example.com") -> None:
    r = client.post("/auth/register", json={"email": email, "password": "a-long-enough-password"})
    assert r.status_code == 201


def upload(client: TestClient, data: bytes, name: str = "cv.docx"):
    return client.post("/resumes", files={"file": (name, data, "application/octet-stream")})
