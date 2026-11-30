"""Markdown → Word (.docx) conversion for CTF writeups.

Deliberately dependency-light in features: supports exactly the subset the
writeup generator emits (headings, paragraphs, bold/inline-code, bullet and
numbered lists, fenced code blocks, pipe tables, blockquotes). Chinese text
renders through 微软雅黑 via the w:eastAsia font slot.
"""

from __future__ import annotations

import re
from io import BytesIO

from docx import Document
from docx.image.exceptions import (
    InvalidImageStreamError,
    UnexpectedEndOfFileError,
    UnrecognizedImageError,
)
from docx.enum.text import WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from zorvyn.server.writeup_assets import IMAGE_RE, ImageResolver

_BODY_CN_FONT = "微软雅黑"
_CODE_FONT = "Consolas"
_ACCENT = RGBColor(0x0E, 0x74, 0x90)  # deep cyan, matches the console theme

_INLINE_RE = re.compile(
    rf"{IMAGE_RE.pattern}|\*\*.+?\*\*|`[^`]+`|\*[^*\s][^*]*\*"
)


def _set_run_font(run, *, code: bool = False, bold: bool | None = None) -> None:
    if code:
        run.font.name = _CODE_FONT
        run.font.size = Pt(9.5)
        run.font.color.rgb = RGBColor(0xC7, 0x25, 0x4E)
    else:
        run.font.name = "Calibri"
        run.font.size = Pt(11)
    if bold is not None:
        run.font.bold = bold
    # The eastAsia slot is what Word actually uses for CJK glyphs.
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), _CODE_FONT if code else _BODY_CN_FONT)


def _shade(paragraph, fill: str) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def _add_image(paragraph, match: re.Match[str], image_resolver: ImageResolver | None) -> None:
    source = match.group("source").removeprefix("<").removesuffix(">")
    path = image_resolver(source) if image_resolver else None
    if path is not None:
        try:
            picture = paragraph.add_run().add_picture(str(path))
            section = paragraph.part.document.sections[0]
            max_width = section.page_width - section.left_margin - section.right_margin
            if picture.width > max_width:
                picture.height = int(picture.height * max_width / picture.width)
                picture.width = max_width
            picture._inline.docPr.set("descr", match.group("alt"))
            return
        except (OSError, ValueError, InvalidImageStreamError,
                UnrecognizedImageError, UnexpectedEndOfFileError):
            pass  # Missing/corrupt evidence must not abort an otherwise usable WP.
    _set_run_font(paragraph.add_run(f"[图片：{match.group('alt') or source}]"))


def _add_inline(paragraph, text: str, image_resolver: ImageResolver | None = None) -> None:
    cursor = 0
    for match in _INLINE_RE.finditer(text):
        if match.start() > cursor:
            _set_run_font(paragraph.add_run(text[cursor:match.start()]))
        part = match.group(0)
        image_match = IMAGE_RE.fullmatch(part)
        if image_match:
            _add_image(paragraph, image_match, image_resolver)
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            _set_run_font(paragraph.add_run(part[2:-2]), bold=True)
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            _set_run_font(paragraph.add_run(part[1:-1]), code=True)
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            _set_run_font(run)
            run.font.italic = True
        else:
            _set_run_font(paragraph.add_run(part))
        cursor = match.end()
    if cursor < len(text):
        _set_run_font(paragraph.add_run(text[cursor:]))


def _add_heading(doc: Document, text: str, level: int) -> None:
    paragraph = doc.add_heading("", level=min(level, 4))
    run = paragraph.add_run(text)
    run.font.name = "Calibri"
    run.font.size = Pt({1: 20, 2: 15, 3: 13, 4: 12}[min(level, 4)])
    run.font.bold = True
    run.font.color.rgb = _ACCENT
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), _BODY_CN_FONT)


def _add_code_block(doc: Document, lines: list[str]) -> None:
    for index, line in enumerate(lines):
        paragraph = doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.space_before = Pt(4 if index == 0 else 0)
        fmt.space_after = Pt(4 if index == len(lines) - 1 else 0)
        fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
        fmt.left_indent = Pt(8)
        run = paragraph.add_run(line if line else " ")
        _set_run_font(run, code=True)
        _shade(paragraph, "F4F6F8")


def _split_table_row(line: str) -> list[str]:
    cells = line.strip().strip("|").split("|")
    return [cell.strip() for cell in cells]


def _is_table_separator(line: str) -> bool:
    return bool(re.fullmatch(r"\|?[\s:|-]+\|?", line)) and "-" in line


def _add_table(doc: Document, rows: list[list[str]], image_resolver: ImageResolver | None = None) -> None:
    if not rows:
        return
    width = max(len(row) for row in rows)
    table = doc.add_table(rows=len(rows), cols=width)
    table.style = "Table Grid"
    for r, row in enumerate(rows):
        for c in range(width):
            cell = table.cell(r, c)
            cell.paragraphs[0].text = ""
            text = row[c] if c < len(row) else ""
            paragraph = cell.paragraphs[0]
            if r == 0:
                run = paragraph.add_run(text)
                _set_run_font(run, bold=True)
            else:
                _add_inline(paragraph, text, image_resolver)


def markdown_to_docx(
    title: str, subtitle: str, markdown: str, *, image_resolver: ImageResolver | None = None
) -> Document:
    """Build a styled Word document: cover heading + converted markdown body."""
    doc = Document()

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal_rpr = normal.element.get_or_add_rPr()
    normal_rfonts = normal_rpr.find(qn("w:rFonts"))
    if normal_rfonts is None:
        normal_rfonts = OxmlElement("w:rFonts")
        normal_rpr.append(normal_rfonts)
    normal_rfonts.set(qn("w:eastAsia"), _BODY_CN_FONT)

    # Cover heading + meta line, then a thin divider.
    heading = doc.add_paragraph()
    run = heading.add_run(title)
    run.font.name = "Calibri"
    run.font.size = Pt(22)
    run.font.bold = True
    run.font.color.rgb = _ACCENT
    rpr = run._element.get_or_add_rPr()
    rfonts = OxmlElement("w:rFonts")
    rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), _BODY_CN_FONT)

    meta = doc.add_paragraph()
    meta_run = meta.add_run(subtitle)
    _set_run_font(meta_run)
    meta_run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
    meta_run.font.size = Pt(9.5)
    divider = doc.add_paragraph()
    _shade(divider, "0E7490")
    divider.paragraph_format.space_after = Pt(12)

    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        fence_match = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence_match:
            fence = fence_match.group(1)
            code_lines: list[str] = []
            index += 1
            while index < len(lines) and not re.fullmatch(
                rf"{re.escape(fence[0])}{{{len(fence)},}}\s*", lines[index].strip()
            ):
                code_lines.append(lines[index])
                index += 1
            index += 1  # closing fence
            _add_code_block(doc, code_lines)
            continue

        if stripped.startswith("|"):
            table_rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                row_line = lines[index].strip()
                if not _is_table_separator(row_line):
                    table_rows.append(_split_table_row(row_line))
                index += 1
            _add_table(doc, table_rows, image_resolver)
            continue

        heading_match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading_match:
            _add_heading(doc, heading_match.group(2).strip(), len(heading_match.group(1)))
            index += 1
            continue

        if re.fullmatch(r"-{3,}|\*{3,}", stripped):
            rule = doc.add_paragraph()
            _shade(rule, "D8DEE4")
            rule.paragraph_format.space_after = Pt(10)
            index += 1
            continue

        bullet_match = re.match(r"^[-*]\s+(.*)$", stripped)
        if bullet_match:
            paragraph = doc.add_paragraph(style="List Bullet")
            _add_inline(paragraph, bullet_match.group(1), image_resolver)
            index += 1
            continue

        # Numbered items keep their literal number: docx list numbering would
        # otherwise run continuously across separate lists in one document.
        ordered_match = re.match(r"^(\d+)[.、]\s+(.*)$", stripped)
        if ordered_match:
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(18)
            run = paragraph.add_run(f"{ordered_match.group(1)}. ")
            _set_run_font(run, bold=True)
            _add_inline(paragraph, ordered_match.group(2), image_resolver)
            index += 1
            continue

        quote_match = re.match(r"^>\s?(.*)$", stripped)
        if quote_match:
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(12)
            _add_inline(paragraph, quote_match.group(1), image_resolver)
            for run in paragraph.runs:
                run.font.italic = True
                run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
            _shade(paragraph, "F4F6F8")
            index += 1
            continue

        if not stripped:
            index += 1
            continue

        paragraph = doc.add_paragraph()
        _add_inline(paragraph, stripped, image_resolver)
        index += 1

    return doc


def docx_bytes(
    title: str, subtitle: str, markdown: str, *, image_resolver: ImageResolver | None = None
) -> bytes:
    buffer = BytesIO()
    markdown_to_docx(title, subtitle, markdown, image_resolver=image_resolver).save(buffer)
    return buffer.getvalue()
