"""استخراج النص من ملفات PDF وCSV المحلية دون أي اتصال خارجي."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

from .service_errors import DocumentError

MAX_PDF_PAGES = 500
MAX_CSV_ROWS = 20000
MAX_CELL_CHARS = 2000


@dataclass
class TextPage:
    page: int
    text: str


@dataclass
class ParsedDocument:
    kind: str
    char_count: int = 0
    page_count: int = 0
    row_count: int = 0
    pages: list[TextPage] = field(default_factory=list)
    csv_header: list[str] = field(default_factory=list)
    csv_rows: list[list[str]] = field(default_factory=list)


def _clean_text(value: str) -> str:
    value = value.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def parse_pdf(raw: bytes) -> ParsedDocument:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - يعتمد على تثبيت الحزم
        raise DocumentError("مكتبة قراءة PDF غير مثبتة على الخادم. ثبّت الحزم من backend/requirements.txt.") from exc

    try:
        reader = PdfReader(io.BytesIO(raw))
    except Exception as exc:
        raise DocumentError("تعذّر قراءة ملف PDF. تأكد من أن الملف صالح وغير تالف.") from exc

    if reader.is_encrypted:
        try:
            decrypted = reader.decrypt("")
        except Exception as exc:
            raise DocumentError("ملف PDF محمي بكلمة مرور ولا يمكن استخراج نصه.") from exc
        if not decrypted:
            raise DocumentError("ملف PDF محمي بكلمة مرور ولا يمكن استخراج نصه.")

    try:
        total_pages = len(reader.pages)
    except Exception as exc:
        raise DocumentError("تعذّر فتح صفحات ملف PDF.") from exc
    if total_pages > MAX_PDF_PAGES:
        raise DocumentError(f"عدد صفحات ملف PDF يتجاوز الحد المسموح ({MAX_PDF_PAGES} صفحة).")

    pages: list[TextPage] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            extracted = page.extract_text() or ""
        except Exception:
            extracted = ""
        cleaned = _clean_text(extracted)
        if cleaned:
            pages.append(TextPage(page=number, text=cleaned))

    char_count = sum(len(page.text) for page in pages)
    if char_count < 5:
        raise DocumentError(
            "لم يُعثر على نص قابل للاستخراج في ملف PDF. قد يكون الملف ممسوحاً ضوئياً (صور) أو فارغاً."
        )
    return ParsedDocument(kind="pdf", char_count=char_count, page_count=total_pages, pages=pages)


def _decode_csv(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _cell(value: str) -> str:
    value = re.sub(r"\s+", " ", (value or "").strip())
    if len(value) > MAX_CELL_CHARS:
        return value[:MAX_CELL_CHARS].rstrip() + " …"
    return value


def parse_csv(raw: bytes) -> ParsedDocument:
    text = _decode_csv(raw)
    if not text.strip():
        raise DocumentError("ملف CSV فارغ ولا يحتوي على بيانات.")

    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    try:
        raw_rows = list(csv.reader(io.StringIO(text), dialect))
    except csv.Error as exc:
        raise DocumentError(f"تعذّر قراءة ملف CSV: {exc}") from exc

    rows = [[_cell(cell) for cell in row] for row in raw_rows]
    rows = [row for row in rows if any(cell for cell in row)]
    if not rows:
        raise DocumentError("ملف CSV لا يحتوي على صفوف قابلة للقراءة.")

    header = rows[0]
    while header and not header[-1]:
        header.pop()
    if not header or not any(header):
        raise DocumentError("ملف CSV لا يحتوي على صف عناوين صالح.")
    # نضمن أسماء أعمدة ظاهرة حتى لو كان بعض رؤوس الأعمدة فارغاً.
    header = [cell or f"عمود {index + 1}" for index, cell in enumerate(header)]

    data_rows: list[list[str]] = []
    for row in rows[1:]:
        if len(data_rows) >= MAX_CSV_ROWS:
            raise DocumentError(f"عدد صفوف ملف CSV يتجاوز الحد المسموح ({MAX_CSV_ROWS} صف).")
        padded = row[: len(header)] + [""] * max(0, len(header) - len(row))
        data_rows.append(padded[: len(header)])

    if not data_rows:
        raise DocumentError("ملف CSV لا يحتوي على صفوف بيانات بعد صف العناوين.")

    return ParsedDocument(
        kind="csv",
        char_count=len(text),
        row_count=len(data_rows),
        csv_header=header,
        csv_rows=data_rows,
    )
