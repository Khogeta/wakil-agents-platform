"""استخراج نص قابل للقراءة من الملفات المرفوعة في المحادثة دون اتصال خارجي.

يدعم PDF، Word (docx)، Excel (xlsx/xlsm)، PowerPoint (pptx)، صيغ OpenDocument
(odt/ods/odp)، RTF، النصوص والترميزات الشائعة (UTF-8/UTF-16/CP1256)،
ملفات CSV/TSV/JSON/Markdown/XML/YAML والأكواد البرمجية، وأي ملف نصي بامتداد
غير معروف ما لم تكن بياناته ثنائية.
"""
from __future__ import annotations

import codecs
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from ..documents.parser import parse_pdf
from ..documents.service_errors import DocumentError
from .errors import AttachmentError

MAX_ATTACHMENT_CHARS = 60_000
MAX_ZIP_MEMBER_BYTES = 80 * 1024 * 1024

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_ODF_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"

_TEXT_EXTENSIONS = {
    ".txt", ".text", ".log", ".rst", ".tex", ".srt", ".vtt", ".nfo", ".readme",
}
_MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdown", ".mkd"}
_DATA_EXTENSIONS = {
    ".json", ".jsonl", ".ndjson", ".jsonc", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".conf", ".properties", ".env", ".xml", ".xsd", ".xsl", ".xslt",
    ".html", ".htm", ".xhtml", ".css", ".scss", ".less", ".svg",
}
_CODE_EXTENSIONS = {
    ".py", ".pyw", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue",
    ".svelte", ".java", ".kt", ".kts", ".scala", ".groovy", ".gradle", ".c",
    ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".cs", ".go", ".rs", ".rb",
    ".php", ".swift", ".m", ".mm", ".dart", ".lua", ".pl", ".pm", ".r", ".jl",
    ".sh", ".bash", ".zsh", ".fish", ".ps1", ".psm1", ".bat", ".cmd", ".sql",
    ".graphql", ".gql", ".proto", ".dockerfile", ".makefile", ".cmake", ".tf",
    ".hcl", ".vue", ".astro", ".ipynb", ".asm", ".s", ".vb", ".fs", ".ex", ".exs",
}
_TABLE_EXTENSIONS = {".csv", ".tsv"}
_IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".ico",
    ".heic", ".heif", ".avif", ".psd", ".raw",
}
_ARCHIVE_EXTENSIONS = {
    ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz", ".cab", ".iso",
}
_BINARY_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".msi", ".com", ".class", ".jar",
    ".pyc", ".pyo", ".o", ".obj", ".lib", ".a", ".db", ".sqlite", ".sqlite3",
    ".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".mp4", ".mkv", ".avi",
    ".mov", ".wmv", ".webm", ".flv", ".ttf", ".otf", ".woff", ".woff2", ".eot",
    ".psd", ".ai", ".eps", ".dwg", ".stl",
}
_LEGACY_OFFICE_EXTENSIONS = {".doc", ".xls", ".ppt"}
_OFFICE_RELATED_EXTENSIONS = {
    ".docm", ".dotx", ".xlsb", ".xltx", ".pptm", ".potx", ".ppsx", ".odg",
    ".odf", ".odc", ".pages", ".numbers", ".key",
}

_BINARY_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "image"),
    (b"\xff\xd8\xff", "image"),
    (b"GIF87a", "image"),
    (b"GIF89a", "image"),
    (b"PK\x03\x04", "zip"),
    (b"\x1f\x8b", "archive"),
    (b"Rar!\x1a\x07", "archive"),
    (b"7z\xbc\xaf\x27\x1c", "archive"),
    (b"MZ", "binary"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ole"),
    (b"SQLite format 3\x00", "binary"),
)

_SUPPORTED_HINT = (
    "الصيغ المدعومة تشمل PDF وWord (docx) وExcel (xlsx) وPowerPoint (pptx) "
    "وصيغ OpenDocument وRTF وCSV/TSV وJSON وMarkdown والنصوص والأكواد."
)


@dataclass
class ExtractedAttachment:
    kind: str
    text: str
    char_count: int
    truncated: bool = False


def _clean_text(value: str) -> str:
    value = value.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n{4,}", "\n\n\n", value)
    return value.strip()


def _finish(kind: str, text: str) -> ExtractedAttachment:
    cleaned = _clean_text(text)
    if not cleaned.strip():
        raise AttachmentError("الملف فارغ أو لا يحتوي على نص قابل للقراءة.")
    truncated = len(cleaned) > MAX_ATTACHMENT_CHARS
    if truncated:
        cleaned = cleaned[:MAX_ATTACHMENT_CHARS].rstrip()
    return ExtractedAttachment(
        kind=kind,
        text=cleaned,
        char_count=len(cleaned),
        truncated=truncated,
    )


def _decode_text(raw: bytes) -> str:
    if raw.startswith(codecs.BOM_UTF32_LE) or raw.startswith(codecs.BOM_UTF32_BE):
        return raw.decode("utf-32")
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig")
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        return raw.decode("utf-16")
    for encoding in ("utf-8", "cp1256", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _looks_binary(raw: bytes) -> bool:
    if not raw:
        return False
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        return False
    if raw.startswith(codecs.BOM_UTF32_LE) or raw.startswith(codecs.BOM_UTF32_BE):
        return False
    if b"\x00" in raw:
        return True
    sample = raw[:4096]
    control = sum(1 for byte in sample if byte < 9 or (13 < byte < 32))
    return control / max(1, len(sample)) > 0.05


def _xml_root(raw: bytes, label: str) -> ET.Element:
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise AttachmentError(f"تعذّر قراءة محتوى ملف {label} لأنه تالف أو غير صالح.") from exc


def _open_zip(raw: bytes, label: str) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise AttachmentError(f"تعذّر فتح ملف {label}. تأكد من أن الملف صالح وغير تالف.") from exc


def _read_member(archive: zipfile.ZipFile, name: str, label: str) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise AttachmentError(f"ملف {label} لا يحتوي على البنية المتوقعة.") from exc
    if info.file_size > MAX_ZIP_MEMBER_BYTES:
        raise AttachmentError(f"محتوى ملف {label} أكبر من الحد المسموح لمعالجته.")
    try:
        return archive.read(name)
    except (KeyError, RuntimeError, zipfile.BadZipFile, OSError) as exc:
        raise AttachmentError(f"تعذّر قراءة محتوى ملف {label}.") from exc


def _natural_key(name: str) -> tuple[str, int]:
    match = re.search(r"(\d+)", name)
    number = int(match.group(1)) if match else 0
    return re.sub(r"\d+", "#", name), number


def _extract_pdf(raw: bytes) -> ExtractedAttachment:
    try:
        parsed = parse_pdf(raw)
    except DocumentError as exc:
        raise AttachmentError(exc.message, exc.status_code) from exc
    parts: list[str] = []
    multi_page = parsed.page_count > 1 or len(parsed.pages) > 1
    for page in parsed.pages:
        if multi_page:
            parts.append(f"--- صفحة {page.page} ---\n{page.text}")
        else:
            parts.append(page.text)
    return _finish("pdf", "\n\n".join(parts))


def _extract_docx(raw: bytes) -> ExtractedAttachment:
    with _open_zip(raw, "Word") as archive:
        document_xml = _read_member(archive, "word/document.xml", "Word")
    root = _xml_root(document_xml, "Word")
    lines: list[str] = []
    for paragraph in root.iter(f"{_W_NS}p"):
        parts: list[str] = []
        for node in paragraph.iter():
            if node.tag == f"{_W_NS}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{_W_NS}tab":
                parts.append("\t")
            elif node.tag in (f"{_W_NS}br", f"{_W_NS}cr"):
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            lines.append(line)
    return _finish("docx", "\n".join(lines))


def _col_index(ref: str) -> int:
    letters = ""
    for char in ref:
        if char.isalpha():
            letters += char.upper()
        else:
            break
    if not letters:
        return -1
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def _extract_xlsx(raw: bytes) -> ExtractedAttachment:
    with _open_zip(raw, "Excel") as archive:
        names = archive.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            shared_root = _xml_root(_read_member(archive, "xl/sharedStrings.xml", "Excel"), "Excel")
            for item in shared_root.iter(f"{_S_NS}si"):
                shared.append("".join(node.text or "" for node in item.iter(f"{_S_NS}t")))
        sheet_names = sorted(
            (name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)),
            key=_natural_key,
        )
        if not sheet_names:
            raise AttachmentError("ملف Excel لا يحتوي على أوراق عمل قابلة للقراءة.")
        display_names: list[str] = []
        if "xl/workbook.xml" in names:
            workbook_root = _xml_root(_read_member(archive, "xl/workbook.xml", "Excel"), "Excel")
            display_names = [
                str(sheet.get("name") or "")
                for sheet in workbook_root.iter(f"{_S_NS}sheet")
            ]
        parts: list[str] = []
        total_chars = 0
        for sheet_index, sheet_name in enumerate(sheet_names):
            root = _xml_root(_read_member(archive, sheet_name, "Excel"), "Excel")
            rows_out: list[str] = []
            for row in root.iter(f"{_S_NS}row"):
                cells: dict[int, str] = {}
                max_col = -1
                next_col = 0
                for cell in row.findall(f"{_S_NS}c"):
                    column = _col_index(str(cell.get("r") or ""))
                    if column < 0:
                        column = next_col
                    next_col = column + 1
                    cell_type = str(cell.get("t") or "")
                    value_node = cell.find(f"{_S_NS}v")
                    value = value_node.text if value_node is not None and value_node.text else ""
                    if cell_type == "s":
                        try:
                            value = shared[int(value)]
                        except (ValueError, IndexError):
                            pass
                    elif cell_type == "inlineStr":
                        inline = cell.find(f"{_S_NS}is")
                        value = (
                            "".join(node.text or "" for node in inline.iter(f"{_S_NS}t"))
                            if inline is not None
                            else ""
                        )
                    elif cell_type == "b":
                        value = "نعم" if value == "1" else "لا"
                    value = re.sub(r"\s+", " ", value).strip()
                    cells[column] = value
                    max_col = max(max_col, column)
                if max_col >= 0:
                    values = [cells.get(index, "") for index in range(max_col + 1)]
                    if any(values):
                        line = " | ".join(values).rstrip()
                        rows_out.append(line)
                        total_chars += len(line)
                if len(rows_out) >= 10_000 or total_chars > MAX_ATTACHMENT_CHARS * 2:
                    break
            if rows_out:
                title = (
                    display_names[sheet_index]
                    if sheet_index < len(display_names) and display_names[sheet_index]
                    else f"ورقة {sheet_index + 1}"
                )
                parts.append(f"--- ورقة: {title} ---\n" + "\n".join(rows_out))
            if total_chars > MAX_ATTACHMENT_CHARS * 2:
                break
    return _finish("xlsx", "\n\n".join(parts))


def _extract_pptx(raw: bytes) -> ExtractedAttachment:
    with _open_zip(raw, "PowerPoint") as archive:
        names = archive.namelist()
        slides = sorted(
            (name for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
            key=_natural_key,
        )
        if not slides:
            raise AttachmentError("ملف PowerPoint لا يحتوي على شرائح قابلة للقراءة.")
        parts: list[str] = []
        for index, name in enumerate(slides, start=1):
            root = _xml_root(_read_member(archive, name, "PowerPoint"), "PowerPoint")
            paragraphs: list[str] = []
            for paragraph in root.iter(f"{_A_NS}p"):
                line = "".join(
                    node.text or "" for node in paragraph.iter(f"{_A_NS}t")
                ).strip()
                if line:
                    paragraphs.append(line)
            if paragraphs:
                parts.append(f"--- شريحة {index} ---\n" + "\n".join(paragraphs))
    return _finish("pptx", "\n\n".join(parts))


def _extract_odf(raw: bytes, kind: str, label: str) -> ExtractedAttachment:
    with _open_zip(raw, label) as archive:
        content_xml = _read_member(archive, "content.xml", label)
    root = _xml_root(content_xml, label)
    lines: list[str] = []
    for node in root.iter():
        if node.tag in (f"{_ODF_NS}p", f"{_ODF_NS}h"):
            text = "".join(node.itertext()).strip()
            if text:
                lines.append(text)
    return _finish(kind, "\n".join(lines))


_RTF_SKIP_DESTINATIONS = {
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header",
    "footer", "headerl", "headerr", "footerl", "footerr", "listtable",
    "listoverridetable", "revtbl", "rsidtbl", "generator", "xmlnstbl", "filetbl",
    "themedata", "colorschememapping", "latentstyles", "datastore", "pict",
}
_RTF_SPECIAL = {
    "par": "\n",
    "line": "\n",
    "tab": "\t",
    "emdash": "—",
    "endash": "–",
    "bullet": "•",
    "lquote": "‘",
    "rquote": "’",
    "ldblquote": "“",
    "rdblquote": "”",
}


def _extract_rtf(raw: bytes) -> ExtractedAttachment:
    source = raw.decode("latin-1", errors="ignore")
    output: list[str] = []
    stack: list[bool] = []
    skip = False
    index = 0
    length = len(source)
    while index < length:
        char = source[index]
        if char == "{":
            stack.append(skip)
            index += 1
            continue
        if char == "}":
            skip = stack.pop() if stack else False
            index += 1
            continue
        if char != "\\":
            if not skip and char not in "\r\n":
                output.append(char)
            index += 1
            continue
        next_index = index + 1
        if next_index >= length:
            break
        nxt = source[next_index]
        if nxt in "\\{}":
            if not skip:
                output.append(nxt)
            index = next_index + 1
            continue
        if nxt == "'":
            hex_value = source[next_index + 1 : next_index + 3]
            try:
                if not skip:
                    output.append(bytes.fromhex(hex_value).decode("cp1252", errors="replace"))
            except ValueError:
                pass
            index = next_index + 3
            continue
        match = re.match(r"([a-zA-Z]+)(-?\d+)? ?", source[next_index:])
        if not match:
            index = next_index + 1
            continue
        word = match.group(1)
        parameter = match.group(2)
        consumed = match.end()
        if word in _RTF_SKIP_DESTINATIONS:
            skip = True
        elif word in _RTF_SPECIAL:
            if not skip:
                output.append(_RTF_SPECIAL[word])
        elif word == "u" and parameter is not None:
            try:
                code = int(parameter)
                if code < 0:
                    code += 65536
                if not skip:
                    output.append(chr(code))
            except (ValueError, OverflowError):
                pass
            # نتجاوز حرف الاستبدال الذي يلي أمر \uN في RTF.
            replacement_index = next_index + consumed
            if replacement_index < length and source[replacement_index] not in "\\{}":
                consumed += 1
        index = next_index + consumed
    return _finish("rtf", "".join(output))


def _extract_text(raw: bytes, kind: str) -> ExtractedAttachment:
    return _finish(kind, _decode_text(raw))


def _detect_magic(raw: bytes) -> str:
    for signature, category in _BINARY_SIGNATURES:
        if raw.startswith(signature):
            return category
    return ""


def extract_attachment(filename: str, raw: bytes) -> ExtractedAttachment:
    """يستخرج نصاً قابلاً للقراءة من ملف مرفق بحسب امتداده أو محتواه."""
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf" or raw.startswith(b"%PDF-"):
        return _extract_pdf(raw)
    if suffix == ".docx":
        return _extract_docx(raw)
    if suffix in {".xlsx", ".xlsm"}:
        return _extract_xlsx(raw)
    if suffix == ".pptx":
        return _extract_pptx(raw)
    if suffix == ".odt":
        return _extract_odf(raw, "odt", "OpenDocument")
    if suffix == ".ods":
        return _extract_odf(raw, "ods", "OpenDocument")
    if suffix == ".odp":
        return _extract_odf(raw, "odp", "OpenDocument")
    if suffix == ".rtf":
        return _extract_rtf(raw)

    if suffix in _IMAGE_EXTENSIONS:
        raise AttachmentError(
            "ملفات الصور غير مدعومة حالياً في مرفقات المحادثة. أرفق مستنداً نصياً أو PDF أو ملف Office."
        )
    if suffix in _ARCHIVE_EXTENSIONS:
        raise AttachmentError("الملفات المضغوطة غير مدعومة كمرفقات. فكّ الضغط ثم أرفق الملف المطلوب.")
    if suffix in _LEGACY_OFFICE_EXTENSIONS:
        raise AttachmentError(
            f"صيغة «{suffix}» القديمة غير مدعومة. احفظ الملف بصيغة PDF أو الصيغة الحديثة (docx/xlsx/pptx) ثم أعد رفعه."
        )
    if suffix in _OFFICE_RELATED_EXTENSIONS:
        raise AttachmentError(
            f"صيغة «{suffix}» غير مدعومة حالياً. {_SUPPORTED_HINT}"
        )
    if suffix in _BINARY_EXTENSIONS:
        raise AttachmentError(f"الملف «{suffix}» ملف ثنائي غير مدعوم. {_SUPPORTED_HINT}")

    magic = _detect_magic(raw)
    if magic in {"image"}:
        raise AttachmentError(
            "ملفات الصور غير مدعومة حالياً في مرفقات المحادثة. أرفق مستنداً نصياً أو PDF أو ملف Office."
        )
    if magic in {"zip", "archive", "binary", "ole"}:
        raise AttachmentError(
            f"الملف يبدو ثنائياً أو مضغوطاً وغير مدعوم كمرفق. {_SUPPORTED_HINT}"
        )
    if suffix not in _TEXT_EXTENSIONS | _MARKDOWN_EXTENSIONS | _DATA_EXTENSIONS | _CODE_EXTENSIONS | _TABLE_EXTENSIONS:
        if _looks_binary(raw):
            raise AttachmentError(f"نوع الملف غير مدعوم. {_SUPPORTED_HINT}")
        return _extract_text(raw, "text")

    if _looks_binary(raw):
        raise AttachmentError(f"الملف لا يحتوي على نص قابل للقراءة. {_SUPPORTED_HINT}")

    if suffix in _TABLE_EXTENSIONS:
        return _extract_text(raw, "csv")
    if suffix in _MARKDOWN_EXTENSIONS:
        return _extract_text(raw, "markdown")
    if suffix in _DATA_EXTENSIONS:
        return _extract_text(raw, "data")
    if suffix in _CODE_EXTENSIONS:
        return _extract_text(raw, "code")
    return _extract_text(raw, "text")
