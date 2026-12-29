"""خدمة المستندات: الاستيعاب، التخزين، القائمة، الحذف، والبحث الدلالي الموثّق بالمصادر."""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from ..db import get_db
from ..repositories import now_iso
from ..storage_settings import get_workspace_paths
from ..schemas import DocumentOut, DocumentSearchOut, DocumentSearchResult
from .chunking import chunk_document
from .embeddings import EMBEDDING_MODEL, cosine_similarity, embed_text
from .parser import parse_csv, parse_pdf
from .service_errors import DocumentError, DocumentNotFoundError

DOCUMENT_EXTENSIONS = {".pdf": "pdf", ".csv": "csv"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_TITLE_LENGTH = 120
MIN_SEARCH_SCORE = 0.05

_NOT_FOUND_MESSAGE = "المستند المطلوب غير موجود."


def _document_from_row(row) -> DocumentOut:
    return DocumentOut(
        id=row["id"],
        filename=row["filename"],
        title=row["title"],
        kind=row["kind"],
        mime_type=row["mime_type"],
        size_bytes=row["size_bytes"],
        char_count=row["char_count"],
        chunk_count=row["chunk_count"],
        page_count=row["page_count"],
        row_count=row["row_count"],
        status=row["status"],
        embedding_model=row["embedding_model"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _sanitize_filename(raw: str) -> str:
    value = (raw or "").replace("\\", "/").split("/")[-1]
    value = "".join(char for char in value if char.isprintable() and char != "\x00").strip()
    value = re.sub(r"\s+", " ", value)
    if not value or value in {".", ".."}:
        return ""
    if len(value) > 200:
        suffix = Path(value).suffix
        value = value[: 200 - len(suffix)].rstrip() + suffix
    return value


def _clean_title(raw: str | None, fallback: str) -> str:
    value = re.sub(r"\s+", " ", (raw or "").strip())
    if not value:
        value = fallback
    return value[:MAX_TITLE_LENGTH].strip() or "مستند"


def ingest_document(
    filename: str,
    raw: bytes,
    *,
    title: str | None = None,
    mime_type: str = "",
) -> DocumentOut:
    """يحلّل ملف PDF أو CSV، يقطّعه، يحسب تضمينات مقاطعه، ويحفظه مع المقاطع في SQLite."""
    safe_name = _sanitize_filename(filename)
    if not safe_name:
        raise DocumentError("اسم الملف غير صالح. أعد تسمية الملف ثم ارفعه مرة أخرى.")
    suffix = Path(safe_name).suffix.lower()
    kind = DOCUMENT_EXTENSIONS.get(suffix)
    if kind is None:
        raise DocumentError("نوع الملف غير مدعوم. الأنواع المسموحة: PDF و CSV فقط.")
    if not raw:
        raise DocumentError("الملف فارغ ولا يحتوي على بيانات.")
    if len(raw) > MAX_UPLOAD_BYTES:
        limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise DocumentError(f"حجم الملف يتجاوز الحد الأقصى المسموح ({limit_mb} ميجابايت).", status_code=413)

    parsed = parse_pdf(raw) if kind == "pdf" else parse_csv(raw)
    chunks = chunk_document(parsed)
    if not chunks:
        raise DocumentError("تعذّر تقسيم المستند إلى مقاطع قابلة للبحث. تأكد من احتوائه على نص كافٍ.")

    doc_id = f"doc_{uuid.uuid4().hex[:12]}"
    timestamp = now_iso()
    display_title = _clean_title(title, Path(safe_name).stem or safe_name)

    documents_dir = get_workspace_paths().documents_dir
    documents_dir.mkdir(parents=True, exist_ok=True)
    target = (documents_dir / f"{doc_id}{suffix}").resolve()
    written = False
    try:
        target.write_bytes(raw)
        written = True
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, filename, title, kind, mime_type, size_bytes, stored_path,
                    char_count, chunk_count, page_count, row_count, status, error,
                    embedding_model, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    safe_name,
                    display_title,
                    kind,
                    (mime_type or "").strip()[:120]
                    or ("application/pdf" if kind == "pdf" else "text/csv"),
                    len(raw),
                    str(target),
                    parsed.char_count,
                    len(chunks),
                    parsed.page_count,
                    parsed.row_count,
                    "ready",
                    "",
                    EMBEDDING_MODEL,
                    timestamp,
                    timestamp,
                ),
            )
            for chunk in chunks:
                embedding = embed_text(f"{display_title}\n{chunk.content}")
                conn.execute(
                    """
                    INSERT INTO document_chunks (
                        document_id, chunk_index, content, char_count, location,
                        page, row_start, row_end, metadata, embedding, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        chunk.index,
                        chunk.content,
                        len(chunk.content),
                        chunk.location,
                        chunk.page,
                        chunk.row_start,
                        chunk.row_end,
                        json.dumps(chunk.metadata, ensure_ascii=False),
                        json.dumps(embedding),
                        timestamp,
                    ),
                )
    except Exception:
        if written:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        raise

    document = get_document(doc_id)
    assert document is not None
    return document


def list_documents() -> list[DocumentOut]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return [_document_from_row(row) for row in rows]


def get_document(document_id: str) -> DocumentOut | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    return _document_from_row(row) if row else None


def delete_document(document_id: str) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT stored_path FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    stored_path = str(row["stored_path"] or "")
    if stored_path:
        documents_base = get_workspace_paths().documents_dir
        try:
            target = Path(stored_path).resolve()
            if target.is_relative_to(documents_base):
                target.unlink(missing_ok=True)
        except OSError:
            # فشل حذف الملف الأصلي لا يلغي حذف المستند ومقاطعه من قاعدة البيانات.
            pass
    return True


def search_documents(query: str, top_k: int = 4) -> DocumentSearchOut:
    """بحث دلالي محلي: تضمين السؤال ومقارنته جيبياً بتضمينات مقاطع المستندات."""
    normalized_query = (query or "").strip()
    if not normalized_query:
        raise DocumentError("نص البحث مطلوب.")
    top_k = max(1, min(int(top_k), 8))

    with get_db() as conn:
        documents_count = int(
            conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
        )
        if documents_count == 0:
            return DocumentSearchOut(
                query=normalized_query,
                result_count=0,
                results=[],
                notice="لا توجد مستندات مرفوعة بعد. ارفع ملف PDF أو CSV من صفحة «المستندات» أولاً.",
            )
        rows = conn.execute(
            """
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.location,
                   c.page, c.row_start, c.row_end, c.embedding,
                   d.filename, d.title
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            ORDER BY c.document_id, c.chunk_index
            """
        ).fetchall()

    query_vector = embed_text(normalized_query)
    if not any(query_vector):
        return DocumentSearchOut(
            query=normalized_query,
            result_count=0,
            results=[],
            notice="اكتب سؤالاً يحتوي كلمات مفتاحية واضحة للبحث في المستندات.",
        )

    scored: list[tuple[float, int, dict]] = []
    for row in rows:
        try:
            embedding = json.loads(row["embedding"])
        except (TypeError, ValueError):
            continue
        if not isinstance(embedding, list) or len(embedding) != len(query_vector):
            continue
        score = cosine_similarity(query_vector, [float(value) for value in embedding])
        if score < MIN_SEARCH_SCORE:
            continue
        scored.append(
            (
                score,
                int(row["chunk_index"]),
                {
                    "document_id": row["document_id"],
                    "document": row["filename"],
                    "title": row["title"],
                    "location": row["location"],
                    "page": row["page"],
                    "row_start": row["row_start"],
                    "row_end": row["row_end"],
                    "content": row["content"],
                },
            )
        )

    scored.sort(key=lambda item: (-item[0], item[2]["document_id"], item[1]))
    results = [
        DocumentSearchResult(
            citation=f"[{index}]",
            document_id=item[2]["document_id"],
            document=item[2]["document"],
            title=item[2]["title"],
            location=item[2]["location"],
            page=item[2]["page"],
            row_start=item[2]["row_start"],
            row_end=item[2]["row_end"],
            content=item[2]["content"],
            score=round(float(item[0]), 4),
        )
        for index, item in enumerate(scored[:top_k], start=1)
    ]
    notice = (
        ""
        if results
        else "لم يُعثر على مقاطع مطابقة بدرجة كافية في المستندات المرفوعة. جرّب صياغة أخرى أو ارفع مستنداً ذا صلة."
    )
    return DocumentSearchOut(
        query=normalized_query,
        result_count=len(results),
        results=results,
        notice=notice,
    )


__all__ = [
    "DOCUMENT_EXTENSIONS",
    "DocumentError",
    "DocumentNotFoundError",
    "MAX_UPLOAD_BYTES",
    "delete_document",
    "get_document",
    "ingest_document",
    "list_documents",
    "search_documents",
]
