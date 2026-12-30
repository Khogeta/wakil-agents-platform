"""اختبارات أداتي إنشاء الملفات وتعديلها: الأمان، النسخ الاحتياطي، والموافقة البشرية."""
from __future__ import annotations

import asyncio
import codecs
import copy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app.tools import ToolInputError, get_registry
from backend.app.tools.file_create import FileCreateTool
from backend.app.tools.file_edit import FileEditTool


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def files_root(isolated_env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """مجلد ملفات معرفة مؤقت ومعزول تماماً عن ملفات المستخدم الحقيقية."""
    from backend.app.config import get_settings

    target = tmp_path / "files"
    target.mkdir()
    monkeypatch.setenv("WAKIL_DATA_FILES_DIR", str(target))
    get_settings.cache_clear()
    yield target
    get_settings.cache_clear()


@pytest.fixture()
def files_client(isolated_env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """عميل API مع مجلد ملفات مؤقت مخصص للكتابة والتحقق من الموافقة."""
    from backend.app.config import get_settings

    target = tmp_path / "files"
    target.mkdir()
    monkeypatch.setenv("WAKIL_DATA_FILES_DIR", str(target))
    get_settings.cache_clear()
    from backend.app.main import create_app

    with TestClient(create_app()) as client:
        yield client, target
    get_settings.cache_clear()


def make_file_agent(client, *, name: str, tools: list[str]) -> dict[str, Any]:
    response = client.post(
        "/api/agents",
        json={
            "name": name,
            "description": "وكيل اختبار أدوات الملفات.",
            "instructions": "أنت وكيل اختبار عربي دقيق. استخدم الأدوات المصرّح بها فقط.",
            "provider": "demo",
            "model": "demo-agent",
            "tools": tools,
            "max_steps": 6,
            "max_output_tokens": 0,
            "memory_enabled": False,
            "memory_window": 0,
            "color": "teal",
            "icon": "file-text",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


class ScriptedAdapter:
    """محوّل نموذج وهمي: يستدعي أداة في الجولة الأولى ثم يصوغ إجابة نهائية."""

    def __init__(self, tool_name: str, arguments: dict[str, Any], final_text: str) -> None:
        self.tool_name = tool_name
        self.arguments = arguments
        self.final_text = final_text
        self.calls: list[dict[str, Any]] = []

    async def complete(self, messages, tools):
        from backend.app.runtime.providers import LLMResponse, ToolCall

        self.calls.append({"messages": copy.deepcopy(messages), "tools": copy.deepcopy(tools)})
        if len(self.calls) == 1:
            return LLMResponse(
                content="",
                tool_calls=[
                    ToolCall(id="call_1", name=self.tool_name, arguments=self.arguments)
                ],
                input_tokens=20,
                output_tokens=10,
            )
        return LLMResponse(content=self.final_text, input_tokens=30, output_tokens=15)


def install_adapter(monkeypatch, adapter: ScriptedAdapter) -> None:
    from backend.app.runtime import graph

    monkeypatch.setattr(graph, "get_adapter", lambda provider, model, limit=0: adapter)


def backups_for(files_root: Path, name: str) -> list[Path]:
    directory = files_root.parent / "file_backups"
    if not directory.is_dir():
        return []
    return sorted(directory.glob(f"*__{name}"))


# ------------------------------ السجل والأمان العام ------------------------------


def test_file_tools_are_registered_and_require_approval():
    registry = get_registry()
    assert registry.names() == [
        "calculator",
        "database_lookup",
        "file_reader",
        "file_create",
        "file_edit",
        "document_search",
        "screen_capture",
        "web_browse",
    ]
    catalog = {item["name"]: item for item in registry.catalog()}
    assert catalog["file_create"]["requires_approval"] is True
    assert catalog["file_edit"]["requires_approval"] is True
    for name in (
        "calculator",
        "database_lookup",
        "file_reader",
        "document_search",
        "screen_capture",
        "web_browse",
    ):
        assert catalog[name]["requires_approval"] is False
    assert catalog["file_create"]["parameters"]["required"] == ["path", "content"]
    assert catalog["file_edit"]["parameters"]["required"] == ["path", "old_text", "new_text"]


@pytest.mark.parametrize(
    "path",
    [
        "../escape.md",
        "..\\escape.md",
        "../../.env",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "sub/../../escape.md",
        "sub//nested.md",
        "sub/./nested.md",
        "CON.md",
        "folder/",
        "bad:name.md",
        "bad\x00name.md",
        "notes.md.",
        "",
    ],
)
def test_file_tools_reject_unsafe_paths(files_root: Path, path: str):
    for tool, extra in (
        (FileCreateTool(), {"content": "x"}),
        (FileEditTool(), {"old_text": "x", "new_text": "y"}),
    ):
        with pytest.raises(ToolInputError):
            run(tool.execute({"path": path, **extra}))
    assert list(files_root.iterdir()) == []


def test_file_create_rejects_symlink_escape(files_root: Path):
    outside = files_root.parent / "outside"
    outside.mkdir()
    link = files_root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("إنشاء الروابط الرمزية غير متاح في هذه البيئة")
    with pytest.raises(ToolInputError, match="روابط رمزية"):
        run(FileCreateTool().execute({"path": "linked/escape.md", "content": "x"}))
    assert not (outside / "escape.md").exists()


# ------------------------------ إنشاء الملفات ------------------------------


def test_file_create_writes_utf8_file_in_nested_directory(files_root: Path):
    tool = FileCreateTool()
    content = "# ملخص الخطة\r\n- البند الأول"
    result = run(tool.execute({"path": "reports/ملخص.json", "content": content}))
    expected = "# ملخص الخطة\n- البند الأول"
    target = files_root / "reports" / "ملخص.json"
    assert result["file"] == "reports/ملخص.json"
    assert result["action"] == "created"
    assert result["char_count"] == len(expected)
    assert result["bytes_written"] == len(expected.encode("utf-8"))
    assert result["sensitive"] is False
    assert target.read_text(encoding="utf-8") == expected


def test_file_create_flags_sensitive_names(files_root: Path):
    result = run(
        FileCreateTool().execute({"path": "policies/hr_policy.md", "content": "نص"})
    )
    assert result["sensitive"] is True
    assert (files_root / "policies" / "hr_policy.md").is_file()


def test_file_create_never_overwrites_existing_file(files_root: Path):
    existing = files_root / "notes.md"
    existing.write_text("المحتوى الأصلي", encoding="utf-8")
    with pytest.raises(ToolInputError, match="موجود مسبقاً"):
        run(FileCreateTool().execute({"path": "notes.md", "content": "محتوى جديد"}))
    assert existing.read_text(encoding="utf-8") == "المحتوى الأصلي"


def test_file_create_rejects_binary_control_characters(files_root: Path):
    with pytest.raises(ToolInputError):
        run(FileCreateTool().execute({"path": "notes.md", "content": "a\x00b"}))
    assert not (files_root / "notes.md").exists()


# ------------------------------ تعديل الملفات ------------------------------


def test_file_edit_replaces_exact_text_and_creates_backup(files_root: Path):
    target = files_root / "guide.md"
    original = "# دليل\r\nالفقرة القديمة\r\nالنهاية\r\n"
    target.write_bytes(original.encode("utf-8"))
    result = run(
        FileEditTool().execute(
            {
                "path": "guide.md",
                "old_text": "الفقرة القديمة",
                "new_text": "الفقرة الجديدة",
            }
        )
    )
    expected = "# دليل\r\nالفقرة الجديدة\r\nالنهاية\r\n"
    assert result["file"] == "guide.md"
    assert result["action"] == "edited"
    assert result["replacements"] == 1
    assert result["backup_created"] is True
    assert result["changed"] is True
    assert result["sensitive"] is False
    assert target.read_bytes() == expected.encode("utf-8")
    backups = backups_for(files_root, "guide.md")
    assert len(backups) == 1
    assert backups[0].read_bytes() == original.encode("utf-8")


def test_file_edit_preserves_utf8_bom(files_root: Path):
    target = files_root / "bom.txt"
    target.write_bytes(codecs.BOM_UTF8 + "old".encode("utf-8"))
    run(FileEditTool().execute({"path": "bom.txt", "old_text": "old", "new_text": "new"}))
    assert target.read_bytes() == codecs.BOM_UTF8 + "new".encode("utf-8")


def test_file_edit_rejects_missing_or_ambiguous_match_without_changes(files_root: Path):
    target = files_root / "notes.md"
    original = "مقطع متكرر ثم مقطع متكرر"
    target.write_text(original, encoding="utf-8")

    with pytest.raises(ToolInputError, match="لم يُعثر عليه"):
        run(FileEditTool().execute({"path": "notes.md", "old_text": "غير موجود", "new_text": "x"}))
    with pytest.raises(ToolInputError, match="يتكرر"):
        run(FileEditTool().execute({"path": "notes.md", "old_text": "مقطع متكرر", "new_text": "x"}))
    with pytest.raises(ToolInputError, match="مطابق"):
        run(FileEditTool().execute({"path": "notes.md", "old_text": " ثم ", "new_text": " ثم "}))

    assert target.read_text(encoding="utf-8") == original
    assert backups_for(files_root, "notes.md") == []


def test_file_edit_replace_all_and_empty_replacement(files_root: Path):
    target = files_root / "notes.md"
    target.write_text("أ ب أ", encoding="utf-8")
    result = run(
        FileEditTool().execute(
            {
                "path": "notes.md",
                "old_text": "أ",
                "new_text": "ج",
                "replace_all": True,
            }
        )
    )
    assert result["replacements"] == 2
    assert target.read_text(encoding="utf-8") == "ج ب ج"

    deleted = run(
        FileEditTool().execute(
            {"path": "notes.md", "old_text": " ب", "new_text": "", "replace_all": False}
        )
    )
    assert deleted["replacements"] == 1
    assert target.read_text(encoding="utf-8") == "ج ج"
    assert len(backups_for(files_root, "notes.md")) == 2


def test_file_edit_rejects_missing_binary_and_non_utf8_files(files_root: Path):
    with pytest.raises(ToolInputError, match="غير موجود"):
        run(FileEditTool().execute({"path": "missing.md", "old_text": "a", "new_text": "b"}))

    folder = files_root / "folder"
    folder.mkdir()
    with pytest.raises(ToolInputError, match="ليس ملفاً"):
        run(FileEditTool().execute({"path": "folder", "old_text": "a", "new_text": "b"}))

    binary = files_root / "binary.dat"
    binary.write_bytes(b"abc\x00def")
    with pytest.raises(ToolInputError, match="ليس ملفاً نصياً"):
        run(FileEditTool().execute({"path": "binary.dat", "old_text": "abc", "new_text": "x"}))
    assert binary.read_bytes() == b"abc\x00def"

    invalid = files_root / "invalid.txt"
    invalid.write_bytes(b"\xff\xfe\xfa")
    with pytest.raises(ToolInputError, match="UTF-8"):
        run(FileEditTool().execute({"path": "invalid.txt", "old_text": "a", "new_text": "b"}))
    assert invalid.read_bytes() == b"\xff\xfe\xfa"


# ------------------------------ الموافقة البشرية للأدوات الداخلية ------------------------------


def test_file_create_pauses_for_approval_and_writes_after_approve(files_client, monkeypatch):
    client, files_root = files_client
    agent = make_file_agent(client, name="وكيل إنشاء التقارير", tools=["file_create"])
    adapter = ScriptedAdapter(
        "file_create",
        {"path": "reports/plan.md", "content": "# خطة\n- بند"},
        "أُنشئ الملف بعد موافقتك.",
    )
    install_adapter(monkeypatch, adapter)

    response = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "أنشئ ملف reports/plan.md يحتوي على خطة."},
    )
    assert response.status_code == 201
    paused = response.json()
    target = files_root / "reports" / "plan.md"
    assert paused["status"] == "awaiting_approval"
    assert paused["pending_approval"] is not None
    assert not target.exists()

    pending = paused["pending_approval"]
    assert pending["tool_call_id"] == "call_1"
    assert pending["tool_name"] == "file_create"
    assert pending["tool_title"] == "إنشاء ملف"
    assert pending["integration_id"] == "builtin"
    assert pending["integration_name"] == "ملفات المعرفة"
    assert pending["integration_kind"] == "builtin"
    assert pending["files_dir"] == str(files_root.resolve())
    assert pending["arguments"] == {"path": "reports/plan.md", "content": "# خطة\n- بند"}
    assert "reports/plan.md" in pending["reason"]
    assert "لن يُكتب" in pending["reason"]
    assert pending["requested_at"]
    assert [step["type"] for step in paused["steps"]] == ["llm", "approval"]
    approval_step = paused["steps"][1]
    assert approval_step["status"] == "pending"
    assert approval_step["meta"]["integration_kind"] == "builtin"
    assert approval_step["meta"]["approval"] == "pending"
    assert len(adapter.calls) == 1

    approved_resp = client.post(
        f"/api/runs/{paused['id']}/approval",
        json={"decision": "approve", "note": "موافق على الإنشاء"},
    )
    assert approved_resp.status_code == 200
    approved = approved_resp.json()
    assert approved["id"] == paused["id"]
    assert approved["status"] == "completed"
    assert approved["pending_approval"] is None
    assert approved["final_output"] == "أُنشئ الملف بعد موافقتك."
    assert approved["tool_calls"] == 1
    assert approved["llm_calls"] == 2
    assert [step["type"] for step in approved["steps"]] == [
        "llm",
        "approval",
        "tool",
        "llm",
        "final",
    ]
    approval_done = approved["steps"][1]
    assert approval_done["status"] == "success"
    assert approval_done["meta"]["approval"] == "approved"
    assert approval_done["meta"]["note"] == "موافق على الإنشاء"
    assert "الأداة «إنشاء ملف»" in approval_done["detail"]
    tool_step = approved["steps"][2]
    assert tool_step["status"] == "success"
    assert tool_step["meta"]["approval"] == "approved"
    assert "أُنشئ الملف" in tool_step["detail"]
    assert target.read_text(encoding="utf-8") == "# خطة\n- بند"

    tool_message = next(
        msg for msg in reversed(adapter.calls[1]["messages"]) if msg["role"] == "tool"
    )
    assert '"ok": true' in tool_message["content"]
    assert '"action": "created"' in tool_message["content"]
    assert "note_ar" not in tool_message["content"]


def test_file_create_rejection_prevents_file_and_notifies_model(files_client, monkeypatch):
    client, files_root = files_client
    agent = make_file_agent(client, name="وكيل رفض الإنشاء", tools=["file_create"])
    adapter = ScriptedAdapter(
        "file_create",
        {"path": "secret_notes.md", "content": "لا يجب كتابته"},
        "لم يُنشأ الملف لأنك رفضت العملية.",
    )
    install_adapter(monkeypatch, adapter)

    paused = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "أنشئ ملف secret_notes.md."},
    ).json()
    assert paused["status"] == "awaiting_approval"
    rejected_resp = client.post(
        f"/api/runs/{paused['id']}/approval",
        json={"decision": "reject", "note": "لا تكتب هذا الملف"},
    )
    assert rejected_resp.status_code == 200
    rejected = rejected_resp.json()
    assert rejected["status"] == "completed"
    assert rejected["pending_approval"] is None
    assert rejected["final_output"] == "لم يُنشأ الملف لأنك رفضت العملية."
    assert not (files_root / "secret_notes.md").exists()
    assert list(files_root.iterdir()) == []
    assert rejected["steps"][1]["status"] == "error"
    assert rejected["steps"][1]["meta"]["approval"] == "rejected"
    assert rejected["steps"][2]["status"] == "error"
    assert rejected["steps"][2]["meta"]["approval"] == "rejected"
    assert "رفض المستخدم تنفيذ الأداة" in rejected["steps"][2]["detail"]
    assert "ملفات المعرفة" not in rejected["steps"][2]["detail"]
    tool_message = next(
        msg for msg in reversed(adapter.calls[1]["messages"]) if msg["role"] == "tool"
    )
    assert '"ok": false' in tool_message["content"]
    assert "لا تكتب هذا الملف" in tool_message["content"]


def test_file_edit_pauses_then_approves_with_backup(files_client, monkeypatch):
    client, files_root = files_client
    target = files_root / "company_overview.md"
    original = "# الشركة\nالوصف القديم\n"
    target.write_text(original, encoding="utf-8")
    agent = make_file_agent(client, name="وكيل تعديل الملفات", tools=["file_edit"])
    adapter = ScriptedAdapter(
        "file_edit",
        {
            "path": "company_overview.md",
            "old_text": "الوصف القديم",
            "new_text": "الوصف المحدّث",
            "replace_all": False,
        },
        "عُدّل الملف بعد موافقتك.",
    )
    install_adapter(monkeypatch, adapter)

    paused = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "حدّث وصف الشركة في ملف company_overview.md."},
    ).json()
    assert paused["status"] == "awaiting_approval"
    assert target.read_text(encoding="utf-8") == original
    pending = paused["pending_approval"]
    assert pending["tool_name"] == "file_edit"
    assert pending["tool_title"] == "تعديل ملف"
    assert pending["integration_kind"] == "builtin"
    assert pending["files_dir"] == str(files_root.resolve())
    assert "company_overview.md" in pending["reason"]
    assert "حساس" in pending["reason"]
    assert "نسخة احتياطية" in pending["reason"]
    assert "تطابق حرفي فريد" in pending["reason"]
    assert backups_for(files_root, "company_overview.md") == []

    approved = client.post(
        f"/api/runs/{paused['id']}/approval", json={"decision": "approve"}
    ).json()
    assert approved["status"] == "completed"
    assert approved["pending_approval"] is None
    assert target.read_text(encoding="utf-8") == "# الشركة\nالوصف المحدّث\n"
    backups = backups_for(files_root, "company_overview.md")
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original
    tool_step = next(step for step in approved["steps"] if step["type"] == "tool")
    assert tool_step["status"] == "success"
    assert tool_step["meta"]["approval"] == "approved"
    assert "عُدِّل الملف" in tool_step["detail"]
    assert "نسخة احتياطية" in tool_step["detail"]


def test_file_edit_rejection_leaves_file_untouched(files_client, monkeypatch):
    client, files_root = files_client
    target = files_root / "notes.md"
    original = "نص أصلي"
    target.write_text(original, encoding="utf-8")
    agent = make_file_agent(client, name="وكيل رفض التعديل", tools=["file_edit"])
    adapter = ScriptedAdapter(
        "file_edit",
        {"path": "notes.md", "old_text": "نص أصلي", "new_text": "نص معدل"},
        "لم يُعدَّل الملف لأنك رفضت العملية.",
    )
    install_adapter(monkeypatch, adapter)

    paused = client.post(
        "/api/runs",
        json={"agent_id": agent["id"], "task": "عدّل ملف notes.md."},
    ).json()
    assert paused["status"] == "awaiting_approval"
    rejected = client.post(
        f"/api/runs/{paused['id']}/approval",
        json={"decision": "reject", "note": "اترك الملف كما هو"},
    ).json()
    assert rejected["status"] == "completed"
    assert target.read_text(encoding="utf-8") == original
    assert backups_for(files_root, "notes.md") == []
    tool_step = next(step for step in rejected["steps"] if step["type"] == "tool")
    assert tool_step["status"] == "error"
    assert tool_step["meta"]["approval"] == "rejected"
    assert "رفض المستخدم تنفيذ الأداة" in tool_step["detail"]


# ------------------------------ المحاكي التجريبي ------------------------------


def test_demo_model_can_plan_file_create_with_approval(files_client):
    client, files_root = files_client
    agent = make_file_agent(client, name="وكيل تجريبي لإنشاء ملف", tools=["file_create"])
    paused = client.post(
        "/api/runs",
        json={
            "agent_id": agent["id"],
            "task": "أنشئ ملف notes.md يحتوي على: مرحباً من وكيل",
        },
    ).json()
    assert paused["status"] == "awaiting_approval"
    assert paused["pending_approval"]["tool_name"] == "file_create"
    assert paused["pending_approval"]["arguments"] == {
        "path": "notes.md",
        "content": "مرحباً من وكيل",
    }
    approved = client.post(
        f"/api/runs/{paused['id']}/approval", json={"decision": "approve"}
    ).json()
    assert approved["status"] == "completed"
    assert (files_root / "notes.md").read_text(encoding="utf-8") == "مرحباً من وكيل"
    assert "تم إنشاء الملف" in approved["final_output"]


def test_demo_model_can_plan_file_edit_with_approval(files_client):
    client, files_root = files_client
    target = files_root / "notes.md"
    target.write_text("الفقرة القديمة", encoding="utf-8")
    agent = make_file_agent(client, name="وكيل تجريبي لتعديل ملف", tools=["file_edit"])
    paused = client.post(
        "/api/runs",
        json={
            "agent_id": agent["id"],
            "task": "عدّل ملف notes.md: استبدل «الفقرة القديمة» بـ «الفقرة الجديدة»",
        },
    ).json()
    assert paused["status"] == "awaiting_approval"
    assert paused["pending_approval"]["tool_name"] == "file_edit"
    assert paused["pending_approval"]["arguments"]["old_text"] == "الفقرة القديمة"
    assert paused["pending_approval"]["arguments"]["new_text"] == "الفقرة الجديدة"
    approved = client.post(
        f"/api/runs/{paused['id']}/approval", json={"decision": "approve"}
    ).json()
    assert approved["status"] == "completed"
    assert target.read_text(encoding="utf-8") == "الفقرة الجديدة"
    assert "تم تعديل الملف" in approved["final_output"]
