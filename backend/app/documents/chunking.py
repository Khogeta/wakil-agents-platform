"""التقطيع الذكي: تقسيم نص PDF إلى مقاطع حسب الصفحات والفقرات، وCSV إلى دفعات صفوف."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .parser import ParsedDocument

TARGET_CHUNK_CHARS = 820
MAX_CHUNK_CHARS = 1250


@dataclass
class TextChunk:
    index: int
    content: str
    location: str = ""
    page: int | None = None
    row_start: int | None = None
    row_end: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _split_large_piece(text: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    """يقسّم فقرة أطول من الحد عند أقرب حد جملة أو سطر أو مسافة قبل الحد."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    pieces: list[str] = []
    remaining = text
    boundaries = ("\n", ". ", "؟", "!", "؛", "،", ";", " ")
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = -1
        for boundary in boundaries:
            position = window.rfind(boundary)
            if position > cut:
                cut = position + len(boundary)
        if cut < limit // 3:
            cut = limit
        piece = remaining[:cut].strip()
        if piece:
            pieces.append(piece)
        remaining = remaining[cut:].strip()
    if remaining:
        pieces.append(remaining)
    return pieces


def _chunk_pdf(parsed: ParsedDocument) -> list[TextChunk]:
    chunks: list[TextChunk] = []

    for page in parsed.pages:
        blocks = [block.strip() for block in re.split(r"\n\s*\n", page.text) if block.strip()]
        pieces: list[str] = []
        for block in blocks:
            pieces.extend(_split_large_piece(block))
        if not pieces:
            continue

        current: list[str] = []
        current_length = 0

        def flush() -> None:
            nonlocal current, current_length
            if not current:
                return
            content = "\n\n".join(current).strip()
            if content:
                chunks.append(
                    TextChunk(
                        index=len(chunks),
                        content=content,
                        location=f"صفحة {page.page}",
                        page=page.page,
                        metadata={"page": page.page},
                    )
                )
            current = []
            current_length = 0

        for piece in pieces:
            addition = len(piece) + (2 if current else 0)
            if current and current_length + addition > TARGET_CHUNK_CHARS:
                flush()
                addition = len(piece)
            current.append(piece)
            current_length += addition
            if current_length >= TARGET_CHUNK_CHARS:
                flush()
        flush()

    return chunks


def _chunk_csv(parsed: ParsedDocument) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    header = parsed.csv_header
    header_line = "الأعمدة: " + " | ".join(header)
    if len(header_line) > MAX_CHUNK_CHARS:
        header_line = header_line[:MAX_CHUNK_CHARS].rstrip() + " …"

    current_lines: list[str] = []
    current_length = 0
    start_row = 0
    end_row = 0

    def flush() -> None:
        nonlocal current_lines, current_length, start_row, end_row
        if not current_lines or end_row < start_row:
            return
        content = "\n".join(current_lines).strip()
        if content:
            location = (
                f"الصف {start_row}" if start_row == end_row else f"الصفوف {start_row}–{end_row}"
            )
            chunks.append(
                TextChunk(
                    index=len(chunks),
                    content=content,
                    location=location,
                    row_start=start_row,
                    row_end=end_row,
                    metadata={"headers": header},
                )
            )
        current_lines = []
        current_length = 0
        start_row = 0
        end_row = 0

    for row_number, row in enumerate(parsed.csv_rows, start=1):
        cells = [
            f"{name}: {value}".strip()
            for name, value in zip(header, row)
            if value
        ]
        line = f"[{row_number}] " + (" | ".join(cells) if cells else "—")
        if len(line) > MAX_CHUNK_CHARS:
            line = line[:MAX_CHUNK_CHARS].rstrip() + " …"

        if end_row >= start_row and current_length + 1 + len(line) > TARGET_CHUNK_CHARS:
            flush()
        if not current_lines:
            current_lines = [header_line]
            current_length = len(header_line)
            start_row = row_number
        current_lines.append(line)
        current_length += 1 + len(line)
        end_row = row_number

    flush()
    return chunks


def chunk_document(parsed: ParsedDocument) -> list[TextChunk]:
    if parsed.kind == "pdf":
        return _chunk_pdf(parsed)
    if parsed.kind == "csv":
        return _chunk_csv(parsed)
    return []
