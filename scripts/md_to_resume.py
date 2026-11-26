"""Convert a resume Markdown file (project format) into ATS-friendly DOCX and PDF.

Usage: python scripts/md_to_resume.py <resume.md>
Writes <resume>.docx and <resume>.pdf next to the input file.

Supported Markdown subset: '# ' name, '## ' section, '### ' role heading,
'**bold line**' sub-heading, '- ' bullets with **bold** spans, '---' (ignored),
plain paragraphs.
"""
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, Inches
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, ListFlowable, ListItem, HRFlowable

BOLD = re.compile(r"\*\*(.+?)\*\*")


def parse(md: str):
    blocks = []
    for raw in md.splitlines():
        line = raw.rstrip()
        if not line or line == "---":
            continue
        if line.startswith("# "):
            blocks.append(("name", line[2:]))
        elif line.startswith("## "):
            blocks.append(("section", line[3:]))
        elif line.startswith("### "):
            blocks.append(("role", line[4:]))
        elif line.startswith("- "):
            blocks.append(("bullet", line[2:]))
        elif re.fullmatch(r"\*\*.+\*\*", line):
            blocks.append(("subhead", line[2:-2]))
        else:
            blocks.append(("para", line))
    return blocks


def add_runs(par, text, size):
    pos = 0
    for m in BOLD.finditer(text):
        if m.start() > pos:
            r = par.add_run(text[pos:m.start()]); r.font.size = Pt(size)
        r = par.add_run(m.group(1)); r.bold = True; r.font.size = Pt(size)
        pos = m.end()
    if pos < len(text):
        r = par.add_run(text[pos:]); r.font.size = Pt(size)


def build_docx(blocks, out):
    doc = Document()
    for s in doc.sections:
        s.top_margin = s.bottom_margin = Inches(0.6)
        s.left_margin = s.right_margin = Inches(0.7)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    first_para = True
    for kind, text in blocks:
        if kind == "name":
            p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(text); r.bold = True; r.font.size = Pt(18)
        elif kind == "section":
            p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(10)
            r = p.add_run(text.upper()); r.bold = True; r.font.size = Pt(12)
        elif kind == "role":
            p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(6)
            r = p.add_run(text); r.bold = True; r.font.size = Pt(11)
        elif kind == "subhead":
            p = doc.add_paragraph()
            if first_para:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(text); r.bold = True; r.font.size = Pt(10.5)
        elif kind == "bullet":
            p = doc.add_paragraph(style="List Bullet")
            add_runs(p, text, 10.5)
        else:
            p = doc.add_paragraph()
            if first_para:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_runs(p, text, 10.5)
        if kind == "section":
            first_para = False
        p.paragraph_format.space_after = Pt(2)
    doc.save(out)


def esc(t):
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return BOLD.sub(r"<b>\1</b>", t)


def build_pdf(blocks, out):
    base = dict(fontName="Helvetica", fontSize=10, leading=13)
    st = {
        "name": ParagraphStyle("name", fontName="Helvetica-Bold", fontSize=18, leading=22, alignment=TA_CENTER),
        "center": ParagraphStyle("center", alignment=TA_CENTER, **base),
        "section": ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=2),
        "role": ParagraphStyle("role", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=5),
        "subhead": ParagraphStyle("subhead", fontName="Helvetica-Bold", fontSize=10, leading=13, spaceBefore=3),
        "para": ParagraphStyle("para", **base),
        "bullet": ParagraphStyle("bullet", **base),
    }
    story, bullets, header = [], [], True

    def flush():
        if bullets:
            story.append(ListFlowable([ListItem(Paragraph(esc(b), st["bullet"]), leftIndent=12) for b in bullets],
                                      bulletType="bullet", start="•", leftIndent=12))
            bullets.clear()

    for kind, text in blocks:
        if kind != "bullet":
            flush()
        if kind == "bullet":
            bullets.append(text)
        elif kind == "name":
            story.append(Paragraph(esc(text), st["name"]))
        elif kind == "section":
            header = False
            story.append(Paragraph(esc(text.upper()), st["section"]))
            story.append(HRFlowable(width="100%", thickness=0.6, spaceAfter=3))
        elif kind in ("subhead", "para") and header:
            story.append(Paragraph(f"<b>{esc(text)}</b>" if kind == "subhead" else esc(text), st["center"]))
        else:
            story.append(Paragraph(esc(text), st[kind]))
    flush()
    name = next((text for kind, text in blocks if kind == "name"), "")
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=0.7 * inch, rightMargin=0.7 * inch,
                      topMargin=0.6 * inch, bottomMargin=0.6 * inch,
                      title=f"{name} - Resume" if name else "Resume", author=name).build(story)


if __name__ == "__main__":
    src = Path(sys.argv[1])
    blocks = parse(src.read_text(encoding="utf-8"))
    build_docx(blocks, src.with_suffix(".docx"))
    build_pdf(blocks, src.with_suffix(".pdf"))
    print("wrote", src.with_suffix(".docx"), "and", src.with_suffix(".pdf"))
