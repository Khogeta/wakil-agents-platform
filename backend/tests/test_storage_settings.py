"""اختبارات إعدادات مواقع الملفات: التعديل، الحفظ، التحقق، إعادة التعيين، وربط الأدوات بالمسارات الفعلية."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from backend.app.tools import screen_capture as screen_module
from backend.app.tools.file_reader import FileReaderArgs, FileReaderTool
from backend.app.tools.file_utils import write_backup
from backend.app.tools.screen_capture import ScreenCaptureArgs, ScreenCaptureTool


def run(coro):
    return asyncio.run(coro)


def _custom_dirs(root: Path) -> dict[str, str]:
    return {
        "files_dir": str(root / "custom files"),
        "backups_dir": str(root / "custom backups"),
        "screenshots_dir": str(root / "custom screenshots"),
        "documents_dir": str(root / "custom documents"),
        "skills_dir": str(root / "custom skills"),
    }


def test_storage_locations_update_persist_clear_and_reset(client, tmp_path: Path):
    defaults = client.get("/api/storage").json()["defaults"]
    custom = _custom_dirs(tmp_path)

    updated_response = client.put("/api/storage", json=custom)
    assert updated_response.status_code == 200, updated_response.text
    updated = updated_response.json()
    for key, value in custom.items():
        assert updated[key] == str(Path(value).resolve())
        assert Path(value).is_dir()
        assert updated["defaults"][key] == defaults[key]
    assert set(updated["customized"]) == set(custom.keys())
    assert updated["is_desktop"] is False

    # القيم تبقى محفوظة وتظهر في الطلب التالي وفي قاعدة البيانات.
    fetched = client.get("/api/storage").json()
    assert fetched["files_dir"] == updated["files_dir"]
    assert set(fetched["customized"]) == set(custom.keys())
    from backend.app.db import get_db

    with get_db() as conn:
        row = conn.execute("SELECT * FROM storage_settings WHERE id = 1").fetchone()
    assert row is not None
    assert row["screenshots_dir"] == str(Path(custom["screenshots_dir"]).resolve())

    # إرسال قيمة فارغة لحقل يعيده إلى الافتراضي دون التأثير في البقية.
    cleared = client.put("/api/storage", json={"screenshots_dir": ""}).json()
    assert cleared["screenshots_dir"] == defaults["screenshots_dir"]
    assert "screenshots_dir" not in cleared["customized"]
    assert set(cleared["customized"]) == {
        "files_dir",
        "backups_dir",
        "documents_dir",
        "skills_dir",
    }

    # اختيار المسار الافتراضي لحقل مخصص يزيل التخصيص أيضاً.
    reverted = client.put("/api/storage", json={"files_dir": defaults["files_dir"]}).json()
    assert reverted["files_dir"] == defaults["files_dir"]
    assert "files_dir" not in reverted["customized"]
    assert set(reverted["customized"]) == {"backups_dir", "documents_dir", "skills_dir"}

    # تحديث جزئي لا يمس الحقول الأخرى.
    partial = client.put(
        "/api/storage", json={"backups_dir": str(tmp_path / "other backups")}
    ).json()
    assert partial["backups_dir"] == str((tmp_path / "other backups").resolve())
    assert partial["documents_dir"] == str(Path(custom["documents_dir"]).resolve())
    assert set(partial["customized"]) == {"backups_dir", "documents_dir", "skills_dir"}

    reset = client.delete("/api/storage")
    assert reset.status_code == 200
    reset_body = reset.json()
    assert reset_body["customized"] == []
    for key in ("files_dir", "backups_dir", "screenshots_dir", "documents_dir", "skills_dir"):
        assert reset_body[key] == defaults[key]
    assert client.get("/api/storage").json()["customized"] == []


def test_storage_location_validation_rejects_invalid_paths(client, tmp_path: Path):
    relative = client.put("/api/storage", json={"screenshots_dir": "relative/screenshots"})
    assert relative.status_code == 422
    assert "مطلق" in relative.json()["detail"]

    existing_file = tmp_path / "not-a-dir.txt"
    existing_file.write_text("x", encoding="utf-8")
    file_response = client.put("/api/storage", json={"backups_dir": str(existing_file)})
    assert file_response.status_code == 422
    assert "ملف" in file_response.json()["detail"]

    newline = client.put("/api/storage", json={"files_dir": str(tmp_path / "bad\npath")})
    assert newline.status_code == 422
    assert "رموز" in newline.json()["detail"]

    empty_field = client.put("/api/storage", json={"files_dir": "   "})
    assert empty_field.status_code == 200
    assert "files_dir" not in empty_field.json()["customized"]

    long_path = client.put("/api/storage", json={"files_dir": "C:\\" + "x" * 700})
    assert long_path.status_code == 422


def test_open_storage_location_dispatches_known_targets(client, tmp_path: Path, monkeypatch):
    from backend.app import storage_settings as storage_module
    from backend.app.config import APP_HOME, get_settings
    from backend.app.storage_settings import get_workspace_paths

    custom_shots = tmp_path / "open shots"
    assert client.put("/api/storage", json={"screenshots_dir": str(custom_shots)}).status_code == 200
    settings = get_settings()
    paths = get_workspace_paths()
    expected: dict[str, Path] = {
        "files_dir": paths.files_dir,
        "backups_dir": paths.backups_dir,
        "screenshots_dir": custom_shots.resolve(),
        "documents_dir": paths.documents_dir,
        "skills_dir": paths.skills_dir,
        "db_path": settings.db_path.resolve(),
        "business_db_path": settings.business_db_path.resolve(),
        "app_data_dir": APP_HOME.resolve(),
    }
    opened: list[Path] = []
    monkeypatch.setattr(
        storage_module,
        "open_path_in_file_manager",
        lambda path: opened.append(path),
    )
    for target, expected_path in expected.items():
        response = client.post("/api/storage/open", json={"target": target})
        assert response.status_code == 200, (target, response.text)
        body = response.json()
        assert body["target"] == target
        assert body["path"] == str(expected_path)
        assert "تم فتح الموقع" in body["message"]
    assert opened == list(expected.values())

    invalid = client.post("/api/storage/open", json={"target": "any_path"})
    assert invalid.status_code == 422

    def fail_open(path: Path) -> None:
        raise OSError("no desktop shell")

    monkeypatch.setattr(storage_module, "open_path_in_file_manager", fail_open)
    failed = client.post("/api/storage/open", json={"target": "files_dir"})
    assert failed.status_code == 400
    assert "تعذّر فتح الموقع" in failed.json()["detail"]


def test_storage_locations_drive_tools_documents_skills_and_screenshots(client, tmp_path: Path, monkeypatch):
    custom = _custom_dirs(tmp_path)
    response = client.put("/api/storage", json=custom)
    assert response.status_code == 200, response.text
    files_dir = Path(custom["files_dir"])
    backups_dir = Path(custom["backups_dir"])
    screenshots_dir = Path(custom["screenshots_dir"])
    documents_dir = Path(custom["documents_dir"])
    skills_dir = Path(custom["skills_dir"])

    # 1) قارئ الملفات يقرأ من مجلد العمل الجديد، والنسخ الاحتياطية تُكتب في مجلدها الجديد.
    (files_dir / "custom.md").write_text("# ملف مخصص\nمحتوى تجريبي", encoding="utf-8")
    reader = FileReaderTool()
    read_result = run(reader.run(FileReaderArgs(path="custom.md")))
    assert read_result["file"] == "custom.md"
    assert "محتوى تجريبي" in read_result["content"]
    backup_path = write_backup(files_dir, "custom.md", b"old content")
    assert backup_path.parent == backups_dir.resolve()
    assert backup_path.read_bytes() == b"old content"

    # 2) لقطات الشاشة تُحفظ في المجلد المخصص.
    tiny_png = screen_module.bgra_to_rgb_png(
        2, 1, bytes([0, 0, 255, 255, 0, 255, 0, 255])
    )
    monkeypatch.setattr(
        screen_module,
        "capture_screen_png",
        lambda monitor="primary": (tiny_png, 2, 1, "الشاشة الرئيسية"),
    )
    capture = run(ScreenCaptureTool().run(ScreenCaptureArgs(monitor="primary")))
    screenshot_path = screenshots_dir / capture["filename"]
    assert screenshot_path.is_file()
    assert screenshot_path.read_bytes() == tiny_png

    # 3) المستندات المرفوعة تُخزن في المجلد المخصص.
    from backend.app.documents.service import delete_document, ingest_document

    document = ingest_document("custom.csv", "name,value\nأ,1\nب,2\n".encode("utf-8"))
    stored_files = list(documents_dir.glob(f"{document.id}.csv"))
    assert len(stored_files) == 1
    assert stored_files[0].is_file()
    assert delete_document(document.id) is True
    assert list(documents_dir.glob("*")) == []

    # 4) مكتبة المهارات تُقرأ من المجلد المخصص.
    from backend.app.skills import reload_skills, reset_skill_cache

    skill_payload: dict[str, Any] = {
        "id": "custom_skill",
        "name": "مهارة مخصصة",
        "description": "مهارة اختبارية من مجلد مهارات مخصص للتحقق من الإعدادات.",
        "version": "1.0.0",
        "category": "اختبار",
        "color": "teal",
        "icon": "sparkles",
        "instructions": "اتبع هذه الخطوات التجريبية عند اختبار إعدادات مسار مكتبة المهارات.",
        "required_tools": [],
        "examples": [],
        "tags": ["اختبار"],
    }
    (skills_dir / "custom_skill.json").write_text(
        json.dumps(skill_payload, ensure_ascii=False), encoding="utf-8"
    )
    reset_skill_cache()
    catalog = reload_skills()
    assert [skill.id for skill in catalog.items] == ["custom_skill"]

    # 5) مسارات التقارير الفعلية في التجربة تظهر أن الملفات لم تعد إلى المسار الافتراضي.
    assert sorted(p.name for p in files_dir.iterdir()) == ["custom.md"]
    assert sorted(p.name for p in screenshots_dir.iterdir()) == [capture["filename"]]
