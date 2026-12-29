"""واجهة سجل التنفيذ الموحّد: تنفيذات الوكلاء ومهام التنسيق متعدد الوكلاء."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query

from ..history import list_history
from ..schemas import HistoryListOut

router = APIRouter(prefix="/api/history", tags=["سجل التنفيذ"])


@router.get(
    "",
    response_model=HistoryListOut,
    summary="سجل التنفيذ الموحّد مع تمييز مهام التنسيق متعدد الوكلاء",
)
def api_list_history(
    agent_id: str | None = Query(default=None, description="تصفية حسب الوكيل/المنسّق"),
    status_filter: Literal["completed", "failed", "awaiting_approval"] | None = Query(
        default=None,
        alias="status",
        description="تصفية حسب الحالة",
    ),
    search: str | None = Query(default=None, max_length=200, description="بحث في المهمة أو الوكيل أو الرقم"),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> HistoryListOut:
    return list_history(
        status=status_filter,
        agent_id=agent_id,
        search=search,
        limit=limit,
        offset=offset,
    )
