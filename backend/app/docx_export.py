"""Render an approved profile as a clean, single-column, ATS-friendly DOCX.

Honesty rules baked into the layout:
- Items marked `not_demonstrated` are never exported.
- Professional experience, personal/homelab projects, and training are shown in separate
  sections, so non-professional work is never presented as employment.
- Skills are grouped by how they were demonstrated.
"""

import io
from dataclasses import dataclass, field

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Mm, Pt

from app.profile_schema import Entry, EntryKind, EvidenceType, ProfileData

FONT = "Times New Roman"
BODY_PT = 10.5
CONTENT_WIDTH_MM = 210 - 2 * 19.05  # A4 minus 0.75in margins

SKILL_GROUPS = [
    (EvidenceType.professional, "Professional experience"),
    (EvidenceType.homelab_project, "Homelab and personal projects"),
    (EvidenceType.transferable, "Transferable"),
    (EvidenceType.training, "Training and coursework"),
]


@dataclass
class Sections:
    summary: str | None = None
    experience: list[Entry] = field(default_factory=list)
    projects: list[Entry] = field(default_factory=list)
    additional: list[Entry] = field(default_factory=list)
    education: list[Entry] = field(default_factory=list)
    certifications: list[Entry] = field(default_factory=list)
    skills: list[tuple[str, list[str]]] = field(default_factory=list)


def build_sections(profile: ProfileData) -> Sections:
    out = Sections(summary=(profile.summary or "").strip() or None)
    for entry in profile.entries:
        if entry.evidence_type in (None, EvidenceType.not_demonstrated):
            continue
        kept = [
            b
            for b in entry.bullets
            if b.evidence_type not in (None, EvidenceType.not_demonstrated)
        ]
        shown = entry.model_copy(update={"bullets": kept})
        if entry.kind == EntryKind.education:
            out.education.append(shown)
        elif entry.kind == EntryKind.certification:
            out.certifications.append(shown)
        elif entry.kind == EntryKind.experience and entry.evidence_type == EvidenceType.professional:
            out.experience.append(shown)
        elif entry.kind == EntryKind.project or entry.evidence_type == EvidenceType.homelab_project:
            out.projects.append(shown)
        else:
            out.additional.append(shown)
    for et, label in SKILL_GROUPS:
        names = [s.name for s in profile.skills if s.evidence_type == et]
        if names:
            out.skills.append((label, names))
    return out


def dates_text(entry: Entry) -> str:
    start = (entry.start_date or "").strip()
    end = "Present" if entry.is_current else (entry.end_date or "").strip()
    if start and end:
        return f"{start} \u2013 {end}"
    return start or end


# ---------------------------------------------------------------- docx helpers


def _style_font(style, size: float) -> None:
    style.font.name = FONT
    style.font.size = Pt(size)
    rpr = style.element.rPr
    if rpr is not None and rpr.rFonts is not None:
        rpr.rFonts.set(qn("w:eastAsia"), FONT)


def _bottom_border(paragraph) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "000000")):
        bottom.set(qn(key), value)
    borders.append(bottom)
    ppr.append(borders)


def _heading(doc, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text.upper())
    run.bold = True
    run.font.size = Pt(BODY_PT + 0.5)
    _bottom_border(p)


def _two_column_line(doc, left: str, right: str, *, bold_left: bool, italic_left: bool = False):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.tab_stops.add_tab_stop(Mm(CONTENT_WIDTH_MM), WD_TAB_ALIGNMENT.RIGHT)
    run = p.add_run(left)
    run.bold = bold_left
    run.italic = italic_left
    if right:
        p.add_run("\t" + right)
    return p


def _entry(doc, entry: Entry) -> None:
    if entry.kind in (EntryKind.experience, EntryKind.education) and entry.organization:
        primary = entry.organization + (f", {entry.location}" if entry.location else "")
        secondary = entry.title
    else:
        primary = entry.title or entry.organization or ""
        secondary = entry.organization if entry.title else None
        if entry.location:
            secondary = ", ".join(filter(None, [secondary, entry.location]))
    if not primary and not secondary:
        return
    _two_column_line(doc, primary, dates_text(entry), bold_left=True)
    if secondary:
        sp = doc.add_paragraph()
        sp.paragraph_format.keep_with_next = bool(entry.bullets)
        sp.add_run(secondary).italic = True
    for bullet in entry.bullets:
        bp = doc.add_paragraph(style="List Bullet")
        bp.paragraph_format.space_after = Pt(0)
        bp.add_run(bullet.text)


def render_docx(profile: ProfileData) -> bytes:
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Inches(0.75))

    normal = doc.styles["Normal"]
    _style_font(normal, BODY_PT)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.0
    _style_font(doc.styles["List Bullet"], BODY_PT)

    contact = profile.contact
    if contact.name:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(contact.name)
        run.bold = True
        run.font.size = Pt(16)
        doc.core_properties.author = contact.name
        doc.core_properties.title = f"{contact.name} - Resume"
    line = " | ".join(
        filter(None, [contact.location, contact.phone, contact.email, *contact.links])
    )
    if line:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run(line)

    sections = build_sections(profile)
    if sections.summary:
        _heading(doc, "Summary")
        doc.add_paragraph(sections.summary)
    for heading, entries in (
        ("Professional Experience", sections.experience),
        ("Projects (Personal / Homelab)", sections.projects),
        ("Additional Experience & Training", sections.additional),
        ("Education", sections.education),
        ("Certifications & Training", sections.certifications),
    ):
        if entries:
            _heading(doc, heading)
            for entry in entries:
                _entry(doc, entry)
    if sections.skills:
        _heading(doc, "Skills")
        for label, names in sections.skills:
            p = doc.add_paragraph()
            p.add_run(f"{label}: ").bold = True
            p.add_run(", ".join(names))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
