"""التحقق من تحديثات تطبيق سطح المكتب وتنزيلها والتحقق من بصمتها وتثبيتها.

يعتمد الفحص على أحدث إصدار منشور في GitHub Releases للمستودع العام، دون أي
مفتاح أو سر. التحديث الذاتي متاح فقط لنسخة Windows المغلّفة (Wakil.exe):
يُنزَّل الملف الجديد إلى مجلد التحديثات، تُتحقق بصمة SHA-256 المطابقة لملف
التحقق المنشور، ثم يبدأ سكربت PowerShell مستقل باستبدال الملف وإعادة تشغيل
التطبيق بعد إغلاق العملية الحالية بأمان.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .config import APP_HOME, IS_FROZEN
from .repositories import now_iso
from .version import APP_VERSION, GITHUB_REPO

logger = logging.getLogger("wakil.updates")

UPDATE_CACHE_TTL_SECONDS = 300
MAX_UPDATE_BYTES = 300 * 1024 * 1024
UPDATER_SCRIPT_NAME = "install-update.ps1"

_cache: dict[str, Any] | None = None
_cache_time: float = 0.0
_cache_lock = threading.Lock()
_shutdown_handler: Callable[[], None] | None = None


class UpdateError(Exception):
    """خطأ في التحقق من التحديث أو تنزيله أو تثبيته."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def register_shutdown_handler(handler: Callable[[], None] | None) -> None:
    """يسجّل دالة إغلاق التطبيق بأمان (تستدعيها واجهة التحديث بعد تجهيز الملف)."""
    global _shutdown_handler
    _shutdown_handler = handler


def reset_update_cache() -> None:
    global _cache, _cache_time
    with _cache_lock:
        _cache = None
        _cache_time = 0.0


def update_repo() -> str:
    return (os.environ.get("WAKIL_UPDATE_REPO") or GITHUB_REPO).strip() or GITHUB_REPO


def _timeout_seconds() -> float:
    try:
        value = float(os.environ.get("WAKIL_UPDATE_TIMEOUT_SECONDS", "8"))
    except ValueError:
        return 8.0
    return max(1.0, min(value, 60.0))


def parse_version(value: str | None) -> tuple[int, int, int]:
    text = str(value or "").strip().lower()
    if text.startswith("v"):
        text = text[1:]
    main = text.split("-", 1)[0].split("+", 1)[0]
    numbers: list[int] = []
    for part in main.split("."):
        match = re.match(r"\d+", part)
        numbers.append(int(match.group()) if match else 0)
        if len(numbers) == 3:
            break
    while len(numbers) < 3:
        numbers.append(0)
    return numbers[0], numbers[1], numbers[2]


def is_newer_version(latest: str | None, current: str = APP_VERSION) -> bool:
    return parse_version(latest) > parse_version(current)


def _api_headers() -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Wakil/{APP_VERSION}",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _fetch_latest_release(repo: str | None = None) -> dict[str, Any]:
    """يجلب أحدث إصدار منشور (وليس مسودة أو prerelease) من GitHub Releases."""
    target_repo = repo or update_repo()
    url = f"https://api.github.com/repos/{target_repo}/releases/latest"
    request = urllib.request.Request(url, headers=_api_headers())
    try:
        with urllib.request.urlopen(request, timeout=_timeout_seconds()) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("لا توجد إصدارات منشورة لهذا التطبيق بعد.", 404) from exc
        if exc.code in (403, 429):
            raise UpdateError(
                "خدمة GitHub رفضت طلب فحص التحديثات مؤقتاً (حد الطلبات). حاول لاحقاً.",
                429,
            ) from exc
        raise UpdateError(f"تعذّر فحص التحديثات من GitHub (رمز {exc.code}).", 502) from exc
    except urllib.error.URLError as exc:
        raise UpdateError(
            "تعذّر الاتصال بـ GitHub لفحص التحديثات. تحقّق من اتصالك ثم أعد المحاولة.",
            502,
        ) from exc
    except TimeoutError as exc:
        raise UpdateError("انتهت مهلة فحص التحديثات. تحقق من الاتصال ثم أعد المحاولة.", 502) from exc
    if not isinstance(payload, dict):
        raise UpdateError("استجابة فحص التحديثات من GitHub غير صالحة.", 502)
    return payload


def _find_assets(release: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    raw_assets = release.get("assets")
    assets = [item for item in raw_assets if isinstance(item, dict)] if isinstance(raw_assets, list) else []
    exe_asset: dict[str, Any] | None = None
    checksum_asset: dict[str, Any] | None = None
    for asset in assets:
        name = str(asset.get("name") or "").strip().lower()
        if not name:
            continue
        if name == "wakil.exe" and exe_asset is None:
            exe_asset = asset
        elif name.endswith(".exe") and exe_asset is None:
            exe_asset = asset
        if name in ("wakil.exe.sha256", "wakil.sha256", "sha256sums.txt") and checksum_asset is None:
            checksum_asset = asset
        elif name.endswith(".sha256") and checksum_asset is None:
            checksum_asset = asset
    return exe_asset, checksum_asset


def _build_check_result(release: dict[str, Any]) -> dict[str, Any]:
    tag = str(release.get("tag_name") or "").strip()
    latest_version = tag.lstrip("vV") if tag else ""
    if not latest_version:
        raise UpdateError("أحدث إصدار منشور لا يحمل رقم إصدار صالحاً.", 502)
    exe_asset, checksum_asset = _find_assets(release)
    exe_url = str(exe_asset.get("browser_download_url") or "") if exe_asset else ""
    checksum_url = str(checksum_asset.get("browser_download_url") or "") if checksum_asset else ""
    exe_size = int(exe_asset.get("size") or 0) if exe_asset else 0
    return {
        "current_version": APP_VERSION,
        "latest_version": latest_version,
        "update_available": is_newer_version(latest_version, APP_VERSION),
        "release_url": str(release.get("html_url") or "") or None,
        "release_name": str(release.get("name") or "") or None,
        "release_notes": str(release.get("body") or "")[:8000],
        "published_at": str(release.get("published_at") or "") or None,
        "asset_name": str(exe_asset.get("name") or "") if exe_asset else None,
        "asset_size": exe_size,
        "has_checksum": bool(checksum_asset),
        "asset_url": exe_url or None,
        "checksum_url": checksum_url or None,
        "install_supported": bool(IS_FROZEN and sys.platform == "win32"),
        "checked_at": now_iso(),
        "error": None,
    }


def _empty_check_result(error: str) -> dict[str, Any]:
    return {
        "current_version": APP_VERSION,
        "latest_version": None,
        "update_available": False,
        "release_url": None,
        "release_name": None,
        "release_notes": "",
        "published_at": None,
        "asset_name": None,
        "asset_size": 0,
        "has_checksum": False,
        "asset_url": None,
        "checksum_url": None,
        "install_supported": bool(IS_FROZEN and sys.platform == "win32"),
        "checked_at": now_iso(),
        "error": error,
    }


def check_for_update(force: bool = False) -> dict[str, Any]:
    """يتحقق من أحدث إصدار منشور ويعيد النتيجة مع تخزين مؤقت قصير."""
    global _cache, _cache_time
    now = time.monotonic()
    with _cache_lock:
        if not force and _cache is not None and (now - _cache_time) < UPDATE_CACHE_TTL_SECONDS:
            return dict(_cache)
    try:
        result = _build_check_result(_fetch_latest_release())
    except UpdateError as exc:
        result = _empty_check_result(exc.message)
    except Exception:
        logger.exception("Unexpected error while checking for updates")
        result = _empty_check_result("تعذّر فحص التحديثات حالياً. حاول مرة أخرى لاحقاً.")
    with _cache_lock:
        _cache = dict(result)
        _cache_time = time.monotonic()
    return result


def _download_bytes(url: str, *, max_bytes: int, timeout: float = 30.0) -> bytes:
    request = urllib.request.Request(url, headers=_api_headers())
    chunks: list[bytes] = []
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise UpdateError("حجم ملف التحديث أكبر من الحد المسموح به.", 413)
                chunks.append(chunk)
    except UpdateError:
        raise
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"تعذّر تنزيل ملف التحديث (رمز {exc.code}).", 502) from exc
    except urllib.error.URLError as exc:
        raise UpdateError("تعذّر تنزيل ملف التحديث من GitHub. تحقّق من الاتصال.", 502) from exc
    except TimeoutError as exc:
        raise UpdateError("انتهت مهلة تنزيل التحديث. أعد المحاولة.", 502) from exc
    return b"".join(chunks)


def parse_checksum_text(text: str) -> str | None:
    for line in (text or "").splitlines():
        candidate = line.strip().split()[0] if line.strip() else ""
        if re.fullmatch(r"[0-9a-fA-F]{64}", candidate):
            return candidate.lower()
    return None


def download_update_file(
    *,
    asset_url: str,
    checksum_url: str,
    expected_size: int,
    version: str,
    updates_dir: Path | None = None,
) -> tuple[Path, str]:
    """ينزّل EXE إلى مجلد التحديثات ويتحقق من الحجم وبصمة SHA-256 المنشورة."""
    if not asset_url:
        raise UpdateError("لا يتوفر ملف EXE لهذا الإصدار.", 422)
    if not checksum_url:
        raise UpdateError(
            "لا يتوفر ملف تحقق SHA-256 لهذا الإصدار؛ لن يُطبَّق التحديث تلقائياً.",
            422,
        )
    checksum_body = _download_bytes(checksum_url, max_bytes=64 * 1024, timeout=20.0)
    expected_hash = parse_checksum_text(checksum_body.decode("utf-8", errors="replace"))
    if not expected_hash:
        raise UpdateError("ملف تحقق SHA-256 المنشور غير صالح.", 502)

    target_dir = updates_dir or (APP_HOME / "updates")
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_version = re.sub(r"[^0-9A-Za-z._-]", "_", version or "latest")
    destination = target_dir / f"Wakil-{safe_version}.exe"
    partial = destination.with_suffix(".exe.part")
    request = urllib.request.Request(asset_url, headers=_api_headers())
    digest = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=60.0) as response, partial.open("wb") as handle:
            while True:
                chunk = response.read(512 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPDATE_BYTES:
                    raise UpdateError("حجم ملف التحديث أكبر من الحد المسموح به.", 413)
                digest.update(chunk)
                handle.write(chunk)
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"تعذّر تنزيل ملف التحديث (رمز {exc.code}).", 502) from exc
    except urllib.error.URLError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError("تعذّر تنزيل ملف التحديث من GitHub. تحقّق من الاتصال.", 502) from exc
    except TimeoutError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError("انتهت مهلة تنزيل التحديث. أعد المحاولة.", 502) from exc
    except OSError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError("تعذّر حفظ ملف التحديث على القرص.", 500) from exc

    actual_hash = digest.hexdigest()
    if expected_size and total != expected_size:
        partial.unlink(missing_ok=True)
        raise UpdateError(
            f"حجم ملف التحديث لا يطابق الحجم المنشور ({total} بدلاً من {expected_size}).",
            502,
        )
    if actual_hash != expected_hash:
        partial.unlink(missing_ok=True)
        raise UpdateError(
            "فشل التحقق من بصمة SHA-256 لملف التحديث. لم يُطبَّق أي تغيير.",
            502,
        )
    try:
        partial.replace(destination)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError("تعذّر تجهيز ملف التحديث النهائي على القرص.", 500) from exc
    return destination, actual_hash


def updater_script_content() -> str:
    """سكربت PowerShell مستقل ينتظر خروج التطبيق ثم يستبدل EXE ويعيد تشغيله."""
    return r'''param(
    [Parameter(Mandatory = $true)][int]$ProcessId,
    [Parameter(Mandatory = $true)][string]$TargetPath,
    [Parameter(Mandatory = $true)][string]$NewExe,
    [Parameter(Mandatory = $true)][string]$LogPath
)

$ErrorActionPreference = "Stop"

function Write-UpdateLog([string]$Message) {
    try {
        Add-Content -LiteralPath $LogPath -Value ("{0} | {1}" -f (Get-Date -Format o), $Message) -Encoding UTF8
    } catch {
    }
}

$BackupPath = "$TargetPath.old"
try {
    Write-UpdateLog "Waiting for Wakil process $ProcessId to exit before updating $TargetPath"
    $Deadline = (Get-Date).AddSeconds(90)
    while ((Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $Deadline)) {
        Start-Sleep -Milliseconds 300
    }
    if (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) {
        throw "The running Wakil process did not exit within the timeout."
    }
    Start-Sleep -Milliseconds 700
    if (Test-Path -LiteralPath $BackupPath) {
        Remove-Item -LiteralPath $BackupPath -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $TargetPath) {
        Move-Item -LiteralPath $TargetPath -Destination $BackupPath -Force
    }
    try {
        Copy-Item -LiteralPath $NewExe -Destination $TargetPath -Force
    } catch {
        if (-not (Test-Path -LiteralPath $TargetPath) -and (Test-Path -LiteralPath $BackupPath)) {
            Move-Item -LiteralPath $BackupPath -Destination $TargetPath -Force -ErrorAction SilentlyContinue
        }
        throw
    }
    Write-UpdateLog "Replacement copied. Starting updated Wakil..."
    Start-Process -FilePath $TargetPath -WorkingDirectory (Split-Path -Parent $TargetPath)
    Start-Sleep -Seconds 3
    if (Test-Path -LiteralPath $BackupPath) {
        Remove-Item -LiteralPath $BackupPath -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $NewExe) {
        Remove-Item -LiteralPath $NewExe -Force -ErrorAction SilentlyContinue
    }
    Write-UpdateLog "Update completed successfully."
} catch {
    Write-UpdateLog ("Update failed: " + $_.Exception.Message)
    try {
        if (-not (Test-Path -LiteralPath $TargetPath) -and (Test-Path -LiteralPath $BackupPath)) {
            Move-Item -LiteralPath $BackupPath -Destination $TargetPath -Force
        }
    } catch {
        Write-UpdateLog ("Restore failed: " + $_.Exception.Message)
    }
    exit 1
}
'''


def _schedule_app_shutdown() -> None:
    def _shutdown() -> None:
        handler = _shutdown_handler
        if handler is not None:
            try:
                handler()
                return
            except Exception:
                logger.exception("Update shutdown handler failed")
        # احتياطي لنسخة سطح المكتب إن لم يُسجَّل معالج إغلاق.
        os._exit(0)

    timer = threading.Timer(1.8, _shutdown)
    timer.daemon = True
    timer.start()


def install_latest_update() -> dict[str, Any]:
    """ينزّل أحدث إصدار ويتحقق منه ويجهّز استبدال EXE وإعادة تشغيل التطبيق."""
    if not (IS_FROZEN and sys.platform == "win32"):
        raise UpdateError(
            "التحديث الذاتي متاح فقط لنسخة سطح المكتب المغلّفة (Wakil.exe) على Windows. "
            "نزّل أحدث إصدار يدوياً من صفحة الإصدارات.",
            400,
        )
    result = check_for_update(force=True)
    if result.get("error"):
        raise UpdateError(str(result["error"]), 502)
    if not result.get("update_available"):
        raise UpdateError("أنت تستخدم أحدث إصدار متاح بالفعل.", 409)
    if not result.get("has_checksum"):
        raise UpdateError(
            "ملف التحديث المنشور لا يحتوي ملف تحقق SHA-256؛ نزّل التحديث يدوياً من صفحة الإصدار.",
            422,
        )
    target = Path(sys.executable).resolve()
    if not target.is_file():
        raise UpdateError("تعذّر تحديد مسار ملف التطبيق الحالي.", 500)
    updates_dir = APP_HOME / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    latest_version = str(result.get("latest_version") or "latest")
    downloaded, sha256 = download_update_file(
        asset_url=str(result.get("asset_url") or ""),
        checksum_url=str(result.get("checksum_url") or ""),
        expected_size=int(result.get("asset_size") or 0),
        version=latest_version,
        updates_dir=updates_dir,
    )
    script_path = updates_dir / UPDATER_SCRIPT_NAME
    script_path.write_text(updater_script_content(), encoding="utf-8")
    log_path = updates_dir / "update.log"
    command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path),
        "-ProcessId",
        str(os.getpid()),
        "-TargetPath",
        str(target),
        "-NewExe",
        str(downloaded),
        "-LogPath",
        str(log_path),
    ]
    creationflags = 0
    for flag_name in ("CREATE_NO_WINDOW", "CREATE_NEW_PROCESS_GROUP"):
        creationflags |= int(getattr(subprocess, flag_name, 0))
    try:
        subprocess.Popen(
            command,
            creationflags=creationflags,
            close_fds=True,
            cwd=str(target.parent),
        )
    except OSError as exc:
        downloaded.unlink(missing_ok=True)
        raise UpdateError(
            "تعذّر تشغيل أداة استبدال التحديث. يمكنك تنزيل الإصدار الجديد يدوياً من صفحة الإصدار.",
            500,
        ) from exc
    logger.info(
        "Update to %s prepared (%s, sha256=%s); restarting after download verification.",
        latest_version,
        downloaded,
        sha256[:12],
    )
    _schedule_app_shutdown()
    return {
        "status": "started",
        "version": latest_version,
        "sha256": sha256,
        "message": (
            f"تم تنزيل التحديث v{latest_version} والتحقق من بصمة SHA-256. "
            "سيُغلق التطبيق تلقائياً ثم يُستبدل الملف ويُعاد تشغيله بالإصدار الجديد."
        ),
    }


__all__ = [
    "UpdateError",
    "check_for_update",
    "download_update_file",
    "install_latest_update",
    "is_newer_version",
    "parse_checksum_text",
    "parse_version",
    "register_shutdown_handler",
    "reset_update_cache",
    "update_repo",
    "updater_script_content",
]
