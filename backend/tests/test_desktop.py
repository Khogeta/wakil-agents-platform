"""اختبارات مساعدات مشغّل سطح المكتب ومسارات البيانات في النسخة المغلّفة."""
from __future__ import annotations

import socket
from pathlib import Path


def test_sync_bundled_dir_copies_missing_files_without_overwriting_user_data(tmp_path: Path):
    from backend.app.config import sync_bundled_dir

    source = tmp_path / "bundle"
    destination = tmp_path / "user-data"
    source.mkdir()
    destination.mkdir()
    (source / "hr_policy.md").write_text("نسخة الحزمة الجديدة", encoding="utf-8")
    (source / "new_skill.json").write_text('{"id": "new_skill"}', encoding="utf-8")
    (destination / "hr_policy.md").write_text("تعديل المستخدم", encoding="utf-8")

    sync_bundled_dir(source, destination)

    assert (destination / "hr_policy.md").read_text(encoding="utf-8") == "تعديل المستخدم"
    assert (destination / "new_skill.json").read_text(encoding="utf-8") == '{"id": "new_skill"}'


def test_sync_bundled_dir_is_noop_for_same_directory(tmp_path: Path):
    from backend.app.config import sync_bundled_dir

    (tmp_path / "file.md").write_text("محتوى", encoding="utf-8")
    sync_bundled_dir(tmp_path, tmp_path)
    assert sorted(item.name for item in tmp_path.iterdir()) == ["file.md"]


def test_default_user_data_dir_honours_override(tmp_path: Path, monkeypatch):
    from backend.app.config import _default_user_data_dir

    target = tmp_path / "custom-data"
    monkeypatch.setenv("WAKIL_DATA_DIR", str(target))
    assert _default_user_data_dir() == target.resolve()


def test_find_free_port_skips_busy_port():
    from desktop import find_free_port

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        occupied = int(busy.getsockname()[1])
        chosen = find_free_port(occupied)
    assert chosen != occupied
    assert 1 <= chosen <= 65535


def test_single_instance_mutex_detects_existing_instance():
    import ctypes
    import sys
    import uuid

    if sys.platform != "win32":
        return
    from desktop import _acquire_single_instance

    name = f"Local\\WakilTestInstance-{uuid.uuid4().hex}"
    first_ok, first_handle = _acquire_single_instance(name)
    assert first_ok is True
    assert first_handle
    try:
        second_ok, second_handle = _acquire_single_instance(name)
        assert second_ok is False
        assert second_handle is None
    finally:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle(first_handle)
