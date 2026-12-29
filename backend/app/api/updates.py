"""واجهة فحص تحديثات التطبيق وتثبيتها من GitHub Releases."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..schemas import UpdateCheckOut, UpdateInstallOut
from ..updates import UpdateError, check_for_update, install_latest_update

router = APIRouter(prefix="/api/updates", tags=["التحديثات"])


@router.get(
    "/check",
    response_model=UpdateCheckOut,
    summary="فحص وجود إصدار أحدث من التطبيق على GitHub Releases",
)
def api_check_updates(force: bool = Query(default=False, description="تجاوز نتيجة الفحص المخزنة مؤقتاً")) -> UpdateCheckOut:
    return UpdateCheckOut(**check_for_update(force=force))


@router.post(
    "/install",
    response_model=UpdateInstallOut,
    summary="تنزيل أحدث إصدار والتحقق من بصمته وتثبيته وإعادة تشغيل التطبيق",
)
def api_install_update() -> UpdateInstallOut:
    try:
        return UpdateInstallOut(**install_latest_update())
    except UpdateError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
