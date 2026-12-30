"""اختبارات فحص تحديثات التطبيق والتحقق من بصمة الملفات."""
from __future__ import annotations

import hashlib
import http.server
import threading
from pathlib import Path
from typing import Any

import pytest


def _fake_release(
    *,
    tag: str,
    exe_bytes: bytes = b"new-wakil-exe",
    with_checksum: bool = True,
    notes: str = "- تحديث تجريبي",
) -> dict[str, Any]:
    checksum = hashlib.sha256(exe_bytes).hexdigest()
    assets = [
        {
            "name": "Wakil.exe",
            "size": len(exe_bytes),
            "browser_download_url": "https://example.test/Wakil.exe",
        }
    ]
    if with_checksum:
        assets.append(
            {
                "name": "Wakil.exe.sha256",
                "size": 80,
                "browser_download_url": "https://example.test/Wakil.exe.sha256",
            }
        )
    return {
        "tag_name": tag,
        "name": f"وكيل {tag}",
        "html_url": f"https://github.com/Khogeta/wakil-agents-platform/releases/tag/{tag}",
        "body": notes,
        "published_at": "2026-12-29T00:00:00Z",
        "assets": assets,
        "checksum": checksum,
    }


def test_version_helpers_and_checksum_parsing():
    from backend.app.updates import (
        is_newer_version,
        parse_checksum_text,
        parse_version,
        updater_script_content,
    )
    from backend.app.version import APP_VERSION

    assert parse_version(APP_VERSION) >= (1, 0, 0)
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.10") == (1, 10, 0)
    assert is_newer_version("1.0.1", "1.0.0") is True
    assert is_newer_version("v1.0.0", "1.0.0") is False
    assert is_newer_version("0.9.9", "1.0.0") is False
    digest = "A" * 64
    assert parse_checksum_text(f"{digest}  Wakil.exe\n") == "a" * 64
    assert parse_checksum_text("not a checksum") is None
    script = updater_script_content()
    assert "Wait-Process" in script or "Get-Process" in script
    assert "Copy-Item" in script
    assert "Start-Process" in script


def test_update_check_reports_newer_release(client, monkeypatch: pytest.MonkeyPatch):
    import backend.app.updates as updates_module

    updates_module.reset_update_cache()
    fake = _fake_release(tag="v1.2.0")
    calls: list[str] = []

    def fake_fetch(repo: str | None = None) -> dict[str, Any]:
        calls.append(repo or "")
        return fake

    monkeypatch.setattr(updates_module, "_fetch_latest_release", fake_fetch)
    response = client.get("/api/updates/check", params={"force": True})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["current_version"] == updates_module.APP_VERSION
    assert body["latest_version"] == "1.2.0"
    assert body["update_available"] is True
    assert body["release_url"].endswith("/v1.2.0")
    assert body["release_name"] == "وكيل v1.2.0"
    assert body["release_notes"] == "- تحديث تجريبي"
    assert body["asset_name"] == "Wakil.exe"
    assert body["asset_size"] == len(b"new-wakil-exe")
    assert body["has_checksum"] is True
    assert body["install_supported"] is False
    assert body["error"] is None
    assert body["checked_at"]
    assert len(calls) == 1

    # الفحص التالي يستخدم التخزين المؤقت ما لم يُطلب تجاوزه.
    cached = client.get("/api/updates/check").json()
    assert cached["latest_version"] == "1.2.0"
    assert len(calls) == 1
    forced = client.get("/api/updates/check", params={"force": True})
    assert forced.status_code == 200
    assert len(calls) == 2

    monkeypatch.setattr(
        updates_module,
        "_fetch_latest_release",
        lambda repo=None: _fake_release(tag=f"v{updates_module.APP_VERSION}"),
    )
    same = client.get("/api/updates/check", params={"force": True}).json()
    assert same["update_available"] is False
    assert same["latest_version"] == updates_module.APP_VERSION


def test_update_check_handles_offline_or_missing_release_gracefully(
    client, monkeypatch: pytest.MonkeyPatch
):
    import backend.app.updates as updates_module

    updates_module.reset_update_cache()

    def fail_fetch(repo: str | None = None) -> dict[str, Any]:
        raise updates_module.UpdateError("تعذّر الاتصال بـ GitHub لفحص التحديثات.", 502)

    monkeypatch.setattr(updates_module, "_fetch_latest_release", fail_fetch)
    response = client.get("/api/updates/check", params={"force": True})
    assert response.status_code == 200
    body = response.json()
    assert body["update_available"] is False
    assert body["current_version"] == updates_module.APP_VERSION
    assert "تعذّر الاتصال" in body["error"]
    assert body["install_supported"] is False

    no_checksum = _fake_release(tag="v1.2.0", with_checksum=False)
    updates_module.reset_update_cache()
    monkeypatch.setattr(updates_module, "_fetch_latest_release", lambda repo=None: no_checksum)
    result = client.get("/api/updates/check", params={"force": True}).json()
    assert result["has_checksum"] is False
    assert result["checksum_url"] is None


def test_install_update_is_desktop_only(client):
    response = client.post("/api/updates/install")
    assert response.status_code == 400
    assert "Wakil.exe" in response.json()["detail"]
    assert "Windows" in response.json()["detail"]


class _FileHandler(http.server.BaseHTTPRequestHandler):
    files: dict[str, bytes] = {}

    def do_GET(self) -> None:  # noqa: N802
        content = self.files.get(self.path)
        if content is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


@pytest.fixture()
def local_file_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FileHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield base
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_download_update_file_verifies_size_and_sha256(
    local_file_server: str, tmp_path: Path
):
    from backend.app.updates import UpdateError, download_update_file

    exe_bytes = b"MZ-fake-wakil-update-binary" * 128
    digest = hashlib.sha256(exe_bytes).hexdigest()
    _FileHandler.files = {
        "/Wakil.exe": exe_bytes,
        "/Wakil.exe.sha256": f"{digest}  Wakil.exe\n".encode("utf-8"),
        "/bad.sha256": ("0" * 64 + "  Wakil.exe\n").encode("utf-8"),
    }
    destination, actual = download_update_file(
        asset_url=f"{local_file_server}/Wakil.exe",
        checksum_url=f"{local_file_server}/Wakil.exe.sha256",
        expected_size=len(exe_bytes),
        version="1.1.0",
        updates_dir=tmp_path / "updates",
    )
    assert destination.name == "Wakil-1.1.0.exe"
    assert destination.read_bytes() == exe_bytes
    assert actual == digest
    assert not list(destination.parent.glob("*.part"))

    with pytest.raises(UpdateError) as mismatch:
        download_update_file(
            asset_url=f"{local_file_server}/Wakil.exe",
            checksum_url=f"{local_file_server}/Wakil.exe.sha256",
            expected_size=len(exe_bytes) + 1,
            version="1.2.0",
            updates_dir=tmp_path / "updates",
        )
    assert "الحجم" in mismatch.value.message
    assert not (tmp_path / "updates" / "Wakil-1.2.0.exe").exists()

    with pytest.raises(UpdateError) as bad_hash:
        download_update_file(
            asset_url=f"{local_file_server}/Wakil.exe",
            checksum_url=f"{local_file_server}/bad.sha256",
            expected_size=len(exe_bytes),
            version="1.3.0",
            updates_dir=tmp_path / "updates",
        )
    assert "SHA-256" in bad_hash.value.message
    assert not (tmp_path / "updates" / "Wakil-1.3.0.exe").exists()

    with pytest.raises(UpdateError) as missing_checksum:
        download_update_file(
            asset_url=f"{local_file_server}/Wakil.exe",
            checksum_url="",
            expected_size=len(exe_bytes),
            version="1.4.0",
            updates_dir=tmp_path / "updates",
        )
    assert "SHA-256" in missing_checksum.value.message
