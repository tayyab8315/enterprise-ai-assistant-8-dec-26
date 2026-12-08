"""Bounded parsing for trusted operator ingestion; not an untrusted upload sandbox."""
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
import csv
import re
import zipfile

MAX_BYTES = 20 * 1024 * 1024
MAX_TEXT = 2_000_000
MAX_SECTIONS = 10000


class DocumentFailure(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Section:
    location: str
    text: str


def check_zip(data):
    with zipfile.ZipFile(BytesIO(data)) as archive:
        infos = archive.infolist()
        if len(infos) > 10000 or sum(i.file_size for i in infos) > 80 * 1024 * 1024:
            raise DocumentFailure("document_expansion_limit")
        if any(i.flag_bits & 1 for i in infos):
            raise DocumentFailure("encrypted_document")


def parse_document(name, data, *, ocr=False, ocr_language="eng"):
    if not data or len(data) > MAX_BYTES:
        raise DocumentFailure("document_size_limit")
    suffix = Path(name).suffix.lower()
    sections = []
    total = 0

    def add(location, text):
        nonlocal total
        text = text.replace("\x00", "").strip()
        if not text:
            return
        total += len(text)
        if total > MAX_TEXT or len(sections) >= MAX_SECTIONS or len(location) > 255:
            raise DocumentFailure("document_text_limit")
        sections.append(Section(location, text))

    try:
        if suffix == ".pdf":
            import pymupdf
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass or doc.page_count > 500:
                    raise DocumentFailure("pdf_encrypted_or_page_limit")
                for i, page in enumerate(doc, 1):
                    text = page.get_text(sort=True)
                    if len(text.strip()) < 20:
                        if not ocr:
                            raise DocumentFailure("pdf_ocr_required")
                        if page.rect.width * page.rect.height > 4_000_000:
                            raise DocumentFailure("ocr_page_size_limit")
                        textpage = page.get_textpage_ocr(language=ocr_language, dpi=150, full=True)
                        text = page.get_text(textpage=textpage, sort=True)
                        if not text.strip():
                            raise DocumentFailure("pdf_unreadable_page")
                    add(f"page {i}", text)
        elif suffix == ".docx":
            check_zip(data)
            from docx import Document
            from docx.table import Table
            from docx.text.paragraph import Paragraph
            doc = Document(BytesIO(data))
            for i, block in enumerate(doc.iter_inner_content(), 1):
                if isinstance(block, Paragraph):
                    add(f"paragraph/block {i}", block.text)
                elif isinstance(block, Table):
                    for j, row in enumerate(block.rows, 1):
                        add(f"table/block {i}, row {j}", " | ".join(c.text for c in row.cells))
        elif suffix == ".xlsx":
            check_zip(data)
            from openpyxl import load_workbook
            workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
            try:
                for sheet in workbook.worksheets:
                    if sheet.max_row and sheet.max_column and sheet.max_row * sheet.max_column > 500000:
                        raise DocumentFailure("spreadsheet_cell_limit")
                    for i, row in enumerate(sheet.iter_rows(values_only=True), 1):
                        if i > 10000 or len(row) > 200:
                            raise DocumentFailure("spreadsheet_shape_limit")
                        cells = [f"column {j}: {v}" for j, v in enumerate(row, 1) if v is not None]
                        add(f"sheet {sheet.title}, row {i}", " | ".join(cells))
            finally:
                workbook.close()
        elif suffix == ".csv":
            for i, row in enumerate(csv.reader(StringIO(data.decode("utf-8-sig")), strict=True), 1):
                if len(row) > 200 or i > 10000:
                    raise DocumentFailure("spreadsheet_shape_limit")
                add(f"CSV record {i}", " | ".join(f"column {j}: {v}" for j, v in enumerate(row, 1)))
        elif suffix == ".txt":
            for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
                add(f"line {i}", line)
        else:
            raise DocumentFailure("unsupported_document_type")
    except DocumentFailure:
        raise
    except (ImportError, ModuleNotFoundError):
        raise DocumentFailure("document_parser_not_installed") from None
    except Exception:
        raise DocumentFailure("document_parse_failed") from None
    if not sections:
        raise DocumentFailure("document_has_no_text")
    return tuple(sections)


def chunk_sections(sections, *, size=900, overlap=120, limit=5000):
    if not 0 <= overlap < size or size < 100:
        raise ValueError("Invalid chunk configuration")
    result = []
    for section in sections:
        start = 0
        while start < len(section.text):
            end = min(len(section.text), start + size)
            if end < len(section.text):
                boundary = max(section.text.rfind(" ", start + size // 2, end),
                               section.text.rfind("\n", start + size // 2, end))
                if boundary > start + overlap:
                    end = boundary
            result.append(Section(section.location, section.text[start:end]))
            if len(result) > limit:
                raise DocumentFailure("chunk_limit")
            if end == len(section.text):
                break
            start = end - overlap
    return tuple(result)
