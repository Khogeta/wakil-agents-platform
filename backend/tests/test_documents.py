"""اختبارات الذاكرة والاسترجاع: رفع PDF وCSV، التقطيع، التضمين، البحث الدلالي، والتوثيق بالمصادر."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from backend.app.db import get_db
from backend.app.documents import (
    DocumentError,
    delete_document,
    get_document,
    ingest_document,
    list_documents,
    search_documents,
)
from backend.app.documents.chunking import MAX_CHUNK_CHARS, chunk_document
from backend.app.documents.embeddings import (
    EMBEDDING_DIMENSIONS,
    cosine_similarity,
    embed_text,
    normalize_arabic,
    tokenize,
)
from backend.app.documents.parser import ParsedDocument, parse_csv, parse_pdf
from backend.app.tools import ToolInputError
from backend.app.tools.document_search import DocumentSearchTool


@pytest.fixture()
def ready_db(isolated_env):
    """يهيّئ جداول قاعدة البيانات المؤقتة لاختبارات خدمة المستندات مباشرة."""
    from backend.app.db import init_db

    init_db()
    return isolated_env


def run(coro):
    return asyncio.run(coro)


def make_pdf(pages: list[list[str]]) -> bytes:
    """يبني ملف PDF بسيطاً قابلاً للقراءة عبر pypdf دون أي ملفات خارجية."""
    page_ids = [4 + 2 * index for index in range(len(pages))]
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: (
            f"<< /Type /Pages /Kids [{' '.join(f'{page_id} 0 R' for page_id in page_ids)}] "
            f"/Count {len(pages)} >>"
        ).encode("ascii"),
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    for index, lines in enumerate(pages):
        page_id = page_ids[index]
        content_id = page_id + 1
        parts = ["BT", "/F1 12 Tf", "72 760 Td"]
        for line_index, line in enumerate(lines):
            if line_index:
                parts.append("0 -18 Td")
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            parts.append(f"({escaped}) Tj")
        parts.append("ET")
        stream = "\n".join(parts).encode("latin-1")
        objects[page_id] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        objects[content_id] = (
            b"<< /Length "
            + str(len(stream)).encode("ascii")
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        )
    max_id = max(objects)
    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for object_id in range(1, max_id + 1):
        offsets[object_id] = len(out)
        out += f"{object_id} 0 obj\n".encode("ascii")
        out += objects[object_id] + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {max_id + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for object_id in range(1, max_id + 1):
        out += f"{offsets[object_id]:010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return bytes(out)


HR_CSV = (
    "القطاع,السياسة,المدة\n"
    "الموارد البشرية,الإجازة السنوية,21 يوماً\n"
    "الموارد البشرية,الإجازة المرضية,30 يوماً براتب كامل\n"
    "المالية,سياسة التسعير,خصم 15% للعملاء الجدد\n"
)


def upload_csv(client, filename: str = "hr_policies.csv", content: str = HR_CSV, title: str | None = None):
    data = {"title": title} if title is not None else None
    return client.post(
        "/api/documents",
        files={"file": (filename, content.encode("utf-8"), "text/csv")},
        data=data,
    )


# ------------------------------ التحليل والتقطيع ------------------------------


def test_parse_pdf_extracts_text_from_all_pages():
    raw = make_pdf(
        [
            ["Wakil Finance Policy", "The annual budget is 1,200,000 riyals."],
            ["Approval limit", "Managers can approve up to 50,000 riyals."],
        ]
    )
    parsed = parse_pdf(raw)
    assert parsed.kind == "pdf"
    assert parsed.page_count == 2
    assert [page.page for page in parsed.pages] == [1, 2]
    assert "annual budget" in parsed.pages[0].text
    assert "50,000" in parsed.pages[1].text
    assert parsed.char_count > 40


def test_parse_pdf_rejects_invalid_blank_or_encrypted_files():
    with pytest.raises(DocumentError) as invalid:
        parse_pdf(b"not a real pdf")
    assert "PDF" in invalid.value.message

    blank_pdf = make_pdf([[(" ") * 2]])
    with pytest.raises(DocumentError) as empty:
        parse_pdf(blank_pdf)
    assert "نص" in empty.value.message

    from pypdf import PdfReader, PdfWriter
    import io

    reader = PdfReader(io.BytesIO(make_pdf([["Secret text", "Confidential line"]])))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("top-secret")
    buffer = io.BytesIO()
    writer.write(buffer)
    with pytest.raises(DocumentError) as encrypted:
        parse_pdf(buffer.getvalue())
    assert "محمي" in encrypted.value.message


def test_parse_csv_supports_arabic_header_rows_and_separators():
    parsed = parse_csv(HR_CSV.encode("utf-8-sig"))
    assert parsed.kind == "csv"
    assert parsed.csv_header == ["القطاع", "السياسة", "المدة"]
    assert parsed.row_count == 3
    assert parsed.csv_rows[1][1] == "الإجازة المرضية"

    semicolon = parse_csv("name;score\nسارة;4.5\nخالد;3.8\n".encode("utf-8"))
    assert semicolon.csv_header == ["name", "score"]
    assert semicolon.csv_rows[0] == ["سارة", "4.5"]


def test_parse_csv_rejects_empty_or_header_only_files():
    with pytest.raises(DocumentError):
        parse_csv(b"")
    with pytest.raises(DocumentError):
        parse_csv("الاسم,العمر\n".encode("utf-8"))


def test_chunking_pdf_splits_long_text_and_tracks_pages():
    long_paragraph = " ".join(f"جملة رقم {index} تشرح سياسة العمل بوضوح." for index in range(80))
    parsed = ParsedDocument(
        kind="pdf",
        char_count=len(long_paragraph),
        page_count=2,
        pages=[
            type("TextPage", (), {"page": 1, "text": long_paragraph})(),
            type("TextPage", (), {"page": 2, "text": "صفحة ثانية قصيرة عن الإجازات."})(),
        ],
    )
    chunks = chunk_document(parsed)
    assert len(chunks) >= 3
    assert all(len(chunk.content) <= MAX_CHUNK_CHARS for chunk in chunks)
    assert all(chunk.page in (1, 2) for chunk in chunks)
    assert all(chunk.location.startswith("صفحة") for chunk in chunks)
    assert chunks[-1].page == 2
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    assert "".join(chunk.content for chunk in chunks if chunk.page == 1).replace(" ", "") == (
        long_paragraph.replace(" ", "")
    )


def test_chunking_csv_batches_rows_with_row_ranges_and_headers():
    header = "الرقم,الوصف,المسؤول"
    rows = [f"{index},وصف تفصيلي للمهمة رقم {index} في خطة العمل السنوية,فريق العمليات" for index in range(1, 40)]
    content = header + "\n" + "\n".join(rows) + "\n"
    parsed = parse_csv(content.encode("utf-8"))
    chunks = chunk_document(parsed)
    assert len(chunks) > 1
    assert all("الأعمدة: الرقم | الوصف | المسؤول" in chunk.content for chunk in chunks)
    assert all(chunk.row_start and chunk.row_end for chunk in chunks)
    assert chunks[0].row_start == 1
    assert chunks[-1].row_end == 39
    assert all(chunk.location.startswith("الصف") for chunk in chunks)
    # نطاقات الصفوف متسلسلة دون فجوات.
    assert all(left.row_end + 1 == right.row_start for left, right in zip(chunks, chunks[1:]))


# ------------------------------ التضمين والتطبيع ------------------------------


def test_embedding_normalizes_arabic_and_is_deterministic():
    assert normalize_arabic("أَسْعَارُ ١٢٣ إِلَى") == "اسعار 123 الي"
    normalized_tokens = tokenize("ما هي سياسة الإجازات السنوية؟")
    assert "سياس" in normalized_tokens
    assert "اجاز" in normalized_tokens
    vector = embed_text("سياسة الإجازة السنوية 21 يوماً")
    assert len(vector) == EMBEDDING_DIMENSIONS
    assert embed_text("سياسة الإجازة السنوية 21 يوماً") == vector
    assert 0.99 < sum(value * value for value in vector) < 1.01
    assert embed_text("   ") == [0.0] * EMBEDDING_DIMENSIONS


def test_cosine_similarity_ranks_related_text_above_unrelated():
    policy = embed_text("سياسة الإجازة السنوية والمرضية للموظفين")
    related = embed_text("ما مدة الإجازة المرضية للموظفين؟")
    unrelated = embed_text("وصفة طهي الكعك بالشوكولاتة")
    assert cosine_similarity(policy, related) > cosine_similarity(policy, unrelated)
    assert cosine_similarity(policy, related) > 0.2
    assert cosine_similarity(policy, []) == 0.0


# ------------------------------ الاستيعاب والبحث ------------------------------


def test_ingest_pdf_stores_file_chunks_and_embeddings(ready_db):
    raw = make_pdf(
        [
            ["Wakil Remote Work Policy", "Employees may work remotely two days per week."],
            ["Equipment", "A laptop and monitor are provided by the company."],
        ]
    )
    document = ingest_document("remote_policy.pdf", raw, title="سياسة العمل عن بُعد")
    assert document.kind == "pdf"
    assert document.title == "سياسة العمل عن بُعد"
    assert document.filename == "remote_policy.pdf"
    assert document.page_count == 2
    assert document.chunk_count >= 1
    assert document.status == "ready"
    assert document.embedding_model == "wakil-hash-384-v1"

    from backend.app.config import get_settings

    stored = list(get_settings().documents_dir.glob(f"{document.id}.pdf"))
    assert len(stored) == 1
    assert stored[0].read_bytes() == raw

    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM document_chunks WHERE document_id = ? ORDER BY chunk_index",
            (document.id,),
        ).fetchall()
    assert len(rows) == document.chunk_count
    for row in rows:
        embedding = json.loads(row["embedding"])
        assert len(embedding) == EMBEDDING_DIMENSIONS
        assert any(embedding)
        assert row["page"] in (1, 2)
        assert json.loads(row["metadata"])["page"] == row["page"]


def test_ingest_csv_search_and_delete_cascade(ready_db):
    document = ingest_document("hr_policies.csv", HR_CSV.encode("utf-8"), title="سياسات الموارد البشرية")
    assert document.kind == "csv"
    assert document.row_count == 3
    assert document.chunk_count == 1
    assert list_documents()[0].id == document.id

    result = search_documents("كم مدة الإجازة المرضية؟", top_k=3)
    assert result.result_count == 1
    top = result.results[0]
    assert top.citation == "[1]"
    assert top.document_id == document.id
    assert top.document == "hr_policies.csv"
    assert top.title == "سياسات الموارد البشرية"
    assert "الإجازة المرضية" in top.content
    assert "30" in top.content
    assert top.row_start == 1 and top.row_end == 3
    assert "الصف" in top.location
    assert top.score > 0.05
    assert result.notice == ""

    from backend.app.config import get_settings

    stored = get_settings().documents_dir / f"{document.id}.csv"
    assert stored.exists()
    assert delete_document(document.id) is True
    assert get_document(document.id) is None
    assert list_documents() == []
    assert not stored.exists()
    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM document_chunks").fetchone()["c"] == 0
    assert delete_document(document.id) is False


def test_search_ranks_best_matching_document_first(ready_db):
    csv_doc = ingest_document("hr_policies.csv", HR_CSV.encode("utf-8"), title="سياسات الموارد البشرية")
    pdf_doc = ingest_document(
        "remote_policy.pdf",
        make_pdf(
            [
                ["Wakil Remote Work Policy", "Employees may work remotely two days per week."],
                ["Equipment", "A laptop and monitor are provided by the company."],
            ]
        ),
        title="Remote Work Policy",
    )

    arabic = search_documents("ما هي مدة الإجازة المرضية؟", top_k=4)
    assert arabic.results[0].document_id == csv_doc.id
    assert arabic.results[0].citation == "[1]"
    assert all(result.score <= arabic.results[0].score for result in arabic.results)

    english = search_documents("remote work policy", top_k=4)
    assert english.results[0].document_id == pdf_doc.id
    assert "two days per week" in english.results[0].content

    limited = search_documents("سياسة الإجازة", top_k=1)
    assert limited.result_count == 1


def test_search_without_documents_or_matching_tokens_is_graceful(ready_db):
    empty = search_documents("سياسة الإجازة")
    assert empty.result_count == 0
    assert empty.results == []
    assert "لا توجد مستندات" in empty.notice

    ingest_document("hr_policies.csv", HR_CSV.encode("utf-8"))
    punctuation = search_documents("؟؟؟ !!!")
    assert punctuation.result_count == 0
    assert "كلمات مفتاحية" in punctuation.notice

    with pytest.raises(DocumentError):
        search_documents("   ")


def test_ingest_rejects_unsupported_empty_invalid_or_oversized_files(ready_db, monkeypatch):
    with pytest.raises(DocumentError) as unsupported:
        ingest_document("notes.docx", b"hello world")
    assert unsupported.value.status_code == 400
    assert "PDF" in unsupported.value.message and "CSV" in unsupported.value.message

    with pytest.raises(DocumentError) as empty:
        ingest_document("empty.csv", b"")
    assert "فارغ" in empty.value.message

    with pytest.raises(DocumentError) as invalid_pdf:
        ingest_document("broken.pdf", b"%PDF-1.4 broken")
    assert "PDF" in invalid_pdf.value.message

    with pytest.raises(DocumentError) as bad_name:
        ingest_document("   ", b"a,b\n1,2\n")
    assert "اسم الملف" in bad_name.value.message

    # فحص حد الحجم دون إنشاء ملف ضخم فعلي.
    monkeypatch.setattr("backend.app.documents.service.MAX_UPLOAD_BYTES", 10)
    with pytest.raises(DocumentError) as oversized:
        ingest_document("big.csv", b"a,b\n1,2\n3,4\n")
    assert oversized.value.status_code == 413
    assert "يتجاوز الحد" in oversized.value.message

    # لا يبقى أي ملف أو سجل بعد الرفض.
    assert list_documents() == []
    from backend.app.config import get_settings

    assert list(get_settings().documents_dir.glob("*")) == []


def test_ingest_cleans_up_file_when_database_insert_fails(ready_db, monkeypatch):
    def boom():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr("backend.app.documents.service.get_db", boom)
    with pytest.raises(RuntimeError):
        ingest_document("hr_policies.csv", HR_CSV.encode("utf-8"))
    from backend.app.config import get_settings

    assert list(get_settings().documents_dir.glob("*")) == []


# ------------------------------ أداة البحث في المستندات ------------------------------


def test_document_search_tool_returns_cited_results(ready_db):
    ingest_document("hr_policies.csv", HR_CSV.encode("utf-8"), title="سياسات الموارد البشرية")
    tool = DocumentSearchTool()
    result = run(tool.execute({"query": "الإجازة المرضية", "top_k": 2}))
    assert result["result_count"] == 1
    assert result["results"][0]["citation"] == "[1]"
    assert "hr_policies.csv" in result["results"][0]["document"]
    assert "note_ar" in result

    empty = run(tool.execute({"query": "؟؟؟ !!!"}))
    assert empty["result_count"] == 0
    assert "كلمات مفتاحية" in empty["notice"]


def test_document_search_tool_validates_arguments(ready_db):
    tool = DocumentSearchTool()
    with pytest.raises(ToolInputError):
        run(tool.execute({"query": ""}))
    with pytest.raises(ToolInputError):
        run(tool.execute({"query": "سياسة", "top_k": 0}))
    with pytest.raises(ToolInputError):
        run(tool.execute({"query": "سياسة", "top_k": 99}))
    with pytest.raises(ToolInputError):
        run(tool.execute({"wrong": "سياسة"}))


# ------------------------------ واجهة API ------------------------------


def test_documents_api_upload_list_search_delete(client):
    empty_list = client.get("/api/documents")
    assert empty_list.status_code == 200
    assert empty_list.json() == []

    uploaded = upload_csv(client, title="سياسات الموارد البشرية")
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    assert document["id"].startswith("doc_")
    assert document["filename"] == "hr_policies.csv"
    assert document["title"] == "سياسات الموارد البشرية"
    assert document["kind"] == "csv"
    assert document["row_count"] == 3
    assert document["chunk_count"] == 1
    assert document["char_count"] > 0
    assert document["created_at"] and document["updated_at"]

    listed = client.get("/api/documents")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [document["id"]]

    search = client.post("/api/documents/search", json={"query": "مدة الإجازة المرضية", "top_k": 3})
    assert search.status_code == 200
    payload = search.json()
    assert payload["query"] == "مدة الإجازة المرضية"
    assert payload["result_count"] == 1
    assert payload["results"][0]["citation"] == "[1]"
    assert payload["results"][0]["document_id"] == document["id"]

    invalid_search = client.post("/api/documents/search", json={"query": "   "})
    assert invalid_search.status_code == 422
    assert "بعض الحقول غير صالحة" in invalid_search.json()["detail"]

    deleted = client.delete(f"/api/documents/{document['id']}")
    assert deleted.status_code == 200
    assert "تم حذف المستند" in deleted.json()["message"]
    assert client.get("/api/documents").json() == []
    assert client.delete(f"/api/documents/{document['id']}").status_code == 404


def test_documents_api_upload_pdf_and_validation_errors(client):
    raw = make_pdf([["Wakil Budget", "The annual budget is 1,200,000 riyals."]])
    uploaded = client.post(
        "/api/documents",
        files={"file": ("budget.pdf", raw, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()
    assert document["kind"] == "pdf"
    assert document["title"] == "budget"
    assert document["page_count"] == 1
    assert document["row_count"] == 0
    assert document["mime_type"] == "application/pdf"

    search = client.post("/api/documents/search", json={"query": "annual budget"})
    assert search.status_code == 200
    assert search.json()["result_count"] >= 1
    assert search.json()["results"][0]["document_id"] == document["id"]

    bad_type = client.post(
        "/api/documents",
        files={"file": ("notes.txt", b"plain text", "text/plain")},
    )
    assert bad_type.status_code == 400
    assert "PDF" in bad_type.json()["detail"]

    broken_pdf = client.post(
        "/api/documents",
        files={"file": ("broken.pdf", b"%PDF-1.4 broken", "application/pdf")},
    )
    assert broken_pdf.status_code == 400
    assert "PDF" in broken_pdf.json()["detail"]


def test_demo_run_with_document_search_returns_citations(client):
    uploaded = upload_csv(client, title="سياسات الموارد البشرية")
    document = uploaded.json()

    agent = client.post(
        "/api/agents",
        json={
            "name": "وكيل المستندات",
            "description": "يبحث في المستندات المرفوعة ويجيب بمراجع موثقة.",
            "instructions": "استخدم البحث في المستندات وأرفق المراجع.",
            "provider": "demo",
            "model": "demo-agent",
            "tools": ["document_search"],
            "max_steps": 5,
            "max_output_tokens": 0,
            "memory_enabled": False,
            "memory_window": 0,
            "color": "teal",
            "icon": "file-text",
        },
    )
    assert agent.status_code == 201, agent.text
    agent_id = agent.json()["id"]

    task = "ابحث في المستندات المرفوعة عن مدة الإجازة المرضية واذكر المصادر."
    response = client.post("/api/runs", json={"agent_id": agent_id, "task": task})
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "completed"
    assert run["tool_calls"] == 1
    assert run["llm_calls"] == 2

    tool_step = next(step for step in run["steps"] if step["type"] == "tool")
    assert tool_step["tool"] == "document_search"
    assert tool_step["status"] == "success"
    assert tool_step["input"]["query"] == task
    assert "مقاطع" in tool_step["detail"]
    citations = tool_step["meta"]["citations"]
    assert len(citations) == 1
    assert citations[0]["citation"] == "[1]"
    assert citations[0]["document_id"] == document["id"]
    assert citations[0]["document"] == "hr_policies.csv"
    assert citations[0]["title"] == "سياسات الموارد البشرية"
    assert "الصف" in citations[0]["location"]
    assert "الإجازة المرضية" in citations[0]["snippet"]

    output = run["final_output"]
    assert "### نتائج البحث في المستندات" in output
    assert "[1]" in output
    assert "### المصادر" in output
    assert "hr_policies.csv" in output
    assert "الإجازة المرضية" in output
    assert "30" in output

    fetched = client.get(f"/api/runs/{run['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == run

    # سؤال طبيعي دون كلمة «مستندات» صريحة: وكيل المستندات وحده يوجّه الطلب إلى البحث الدلالي.
    natural = client.post(
        "/api/runs",
        json={"agent_id": agent_id, "task": "ما مدة الإجازة المرضية؟"},
    )
    assert natural.status_code == 201
    natural_run = natural.json()
    assert natural_run["status"] == "completed"
    natural_tool = next(step for step in natural_run["steps"] if step["type"] == "tool")
    assert natural_tool["tool"] == "document_search"
    assert natural_tool["meta"]["citations"][0]["document"] == "hr_policies.csv"
    assert "[1]" in natural_run["final_output"]


def test_demo_run_with_document_search_and_no_documents_states_no_sources(client):
    agent = client.post(
        "/api/agents",
        json={
            "name": "وكيل مستندات فارغ",
            "description": "يبحث في المستندات المرفوعة.",
            "instructions": "استخدم البحث في المستندات.",
            "provider": "demo",
            "model": "demo-agent",
            "tools": ["document_search"],
            "max_steps": 4,
            "max_output_tokens": 0,
            "memory_enabled": False,
            "memory_window": 0,
            "color": "teal",
            "icon": "file-text",
        },
    ).json()
    run = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "ابحث في المستندات المرفوعة عن أي شيء"},
    ).json()
    assert run["status"] == "completed"
    tool_step = next(step for step in run["steps"] if step["type"] == "tool")
    assert tool_step["tool"] == "document_search"
    assert "citations" not in tool_step.get("meta", {})
    assert "لم يُستشهد بأي مصدر" in run["final_output"]


def test_seeded_research_agent_keeps_reading_builtin_files(client):
    agents = client.get("/api/agents").json()
    research = next(agent for agent in agents if agent["name"] == "محلّل الأبحاث")
    assert "file_reader" in research["tools"]
    assert "document_search" in research["tools"]
    run = client.post(
        "/api/runs",
        json={
            "agent_id": research["id"],
            "task": "لخّص سياسة الإجازات السنوية، وما الحد الأقصى لأيام الإجازات التي يمكن ترحيلها إلى السنة التالية؟",
        },
    ).json()
    assert run["status"] == "completed"
    tool_steps = [step for step in run["steps"] if step["type"] == "tool"]
    assert [step["tool"] for step in tool_steps] == ["file_reader"]
