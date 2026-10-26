import io
import shutil

import pytest
from docx import Document
from docx.shared import Mm

from app.docx_export import build_sections, dates_text, render_docx
from app.pdf import PdfUnavailable, docx_to_pdf
from app.profile_schema import Bullet, Contact, Entry, ProfileData, Skill

HEADINGS = [
    "SUMMARY",
    "PROFESSIONAL EXPERIENCE",
    "PROJECTS (PERSONAL / HOMELAB)",
    "ADDITIONAL EXPERIENCE & TRAINING",
    "EDUCATION",
    "CERTIFICATIONS & TRAINING",
    "SKILLS",
]


def profile():
    return ProfileData(
        contact=Contact(
            name="Test User", email="t@example.com", phone="+60 12-345 6789",
            location="Kuala Lumpur", links=["github.com/test"],
        ),
        summary="Systems administrator moving into DevOps.",
        entries=[
            Entry(kind="experience", title="System Administrator", organization="Example Sdn Bhd",
                  location="KL", start_date="Jan 2019", is_current=True,
                  evidence_type="professional",
                  bullets=[Bullet(text="Administered Linux servers.", evidence_type="professional"),
                           Bullet(text="Secret unproven claim.", evidence_type="not_demonstrated")]),
            Entry(kind="project", title="Homelab Kubernetes", start_date="2023",
                  evidence_type="homelab_project",
                  bullets=[Bullet(text="Ran k3s at home.", evidence_type="homelab_project")]),
            Entry(kind="experience", title="Volunteer Admin", organization="Club",
                  evidence_type="transferable",
                  bullets=[Bullet(text="Managed the club website.", evidence_type="transferable")]),
            Entry(kind="education", title="BSc Computer Science", organization="Univ X",
                  start_date="2012", end_date="2015", evidence_type="training"),
            Entry(kind="certification", title="CKA preparation", organization="CNCF",
                  evidence_type="training"),
            Entry(kind="project", title="Imaginary", evidence_type="not_demonstrated",
                  bullets=[Bullet(text="Never happened.", evidence_type="not_demonstrated")]),
        ],
        skills=[
            Skill(name="Linux", evidence_type="professional"),
            Skill(name="k3s", evidence_type="homelab_project"),
            Skill(name="Terraform", evidence_type="training"),
            Skill(name="Kafka", evidence_type="not_demonstrated"),
            Skill(name="Bash", evidence_type="transferable"),
        ],
    )


def texts(data: bytes) -> list[str]:
    return [p.text for p in Document(io.BytesIO(data)).paragraphs]


def test_sections_separate_professional_from_other_work():
    s = build_sections(profile())
    assert [e.title for e in s.experience] == ["System Administrator"]
    assert [b.text for b in s.experience[0].bullets] == ["Administered Linux servers."]
    assert [e.title for e in s.projects] == ["Homelab Kubernetes"]
    assert [e.title for e in s.additional] == ["Volunteer Admin"]
    assert [e.title for e in s.education] == ["BSc Computer Science"]
    assert [e.title for e in s.certifications] == ["CKA preparation"]
    assert s.skills == [
        ("Professional experience", ["Linux"]),
        ("Homelab and personal projects", ["k3s"]),
        ("Transferable", ["Bash"]),
        ("Training and coursework", ["Terraform"]),
    ]


def test_not_demonstrated_items_are_never_exported():
    data = render_docx(profile())
    full = "\n".join(texts(data))
    for banned in ("Secret unproven claim.", "Never happened.", "Imaginary", "Kafka"):
        assert banned not in full


def test_dates_text():
    p = profile()
    assert dates_text(p.entries[0]) == "Jan 2019 \u2013 Present"
    assert dates_text(p.entries[1]) == "2023"
    assert dates_text(p.entries[3]) == "2012 \u2013 2015"
    assert dates_text(p.entries[4]) == ""


def test_layout_headings_and_order():
    t = texts(render_docx(profile()))
    assert t[0] == "Test User"
    assert t[1] == "Kuala Lumpur | +60 12-345 6789 | t@example.com | github.com/test"
    positions = [t.index(h) for h in HEADINGS]
    assert positions == sorted(positions)
    assert "Example Sdn Bhd, KL\tJan 2019 \u2013 Present" in t
    assert "System Administrator" in t
    assert "Professional experience: Linux" in t
    assert "Training and coursework: Terraform" in t


def test_homelab_work_is_not_under_professional_experience():
    t = texts(render_docx(profile()))
    prof, projects, extra = (t.index(h) for h in HEADINGS[1:4])
    assert prof < t.index("Administered Linux servers.") < projects
    assert projects < t.index("Ran k3s at home.") < extra
    assert extra < t.index("Managed the club website.")


def test_single_column_plain_document():
    doc = Document(io.BytesIO(render_docx(profile())))
    assert len(doc.tables) == 0
    assert len(doc.inline_shapes) == 0
    # A4, to a tolerance. python-docx stores page dimensions in TWIPS, and 210 mm is
    # 11905.51 of them, so the file necessarily holds 11906 -> 7,560,310 EMU rather than
    # the 7,560,000 an exact Mm(210) comparison wants. An equality assert here can never
    # pass; one EMU is 1/914,400 inch, so 1000 of them is 0.03 mm -- far below anything
    # a printer or a reader could notice.
    assert abs(doc.sections[0].page_width - Mm(210)) < 1000
    bullets = [p.text for p in doc.paragraphs if p.style.name == "List Bullet"]
    assert bullets == ["Administered Linux servers.", "Ran k3s at home.", "Managed the club website."]


def test_empty_profile_still_renders():
    assert render_docx(ProfileData()).startswith(b"PK")


def test_pdf_unavailable_is_reported(monkeypatch):
    monkeypatch.setattr("app.pdf.shutil.which", lambda name: None)
    with pytest.raises(PdfUnavailable):
        docx_to_pdf(render_docx(profile()))


@pytest.mark.skipif(
    shutil.which("soffice") is None and shutil.which("libreoffice") is None,
    reason="LibreOffice not installed",
)
def test_real_pdf_conversion():
    assert docx_to_pdf(render_docx(profile())).startswith(b"%PDF")
