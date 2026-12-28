"""واجهة مجموعات التقييم واختبارات الانحدار."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from ..evaluations import (
    EvaluationNotFoundError,
    EvaluationRunNotFoundError,
    EvaluationValidationError,
    create_evaluation_set,
    delete_evaluation_set,
    get_evaluation_set,
    list_evaluation_runs,
    list_evaluation_sets,
    run_evaluation,
    set_evaluation_baseline,
    update_evaluation_set,
)
from ..schemas import (
    EvaluationRunOut,
    EvaluationSetCreate,
    EvaluationSetOut,
    EvaluationSetUpdate,
)

router = APIRouter(prefix="/api/evaluation-sets", tags=["التقييم والانحدار"])


@router.get("", response_model=list[EvaluationSetOut], summary="عرض مجموعات التقييم")
def api_list_evaluation_sets() -> list[EvaluationSetOut]:
    return list_evaluation_sets()


@router.post(
    "",
    response_model=EvaluationSetOut,
    status_code=status.HTTP_201_CREATED,
    summary="إنشاء مجموعة تقييم واختبارات انحدار",
)
def api_create_evaluation_set(payload: EvaluationSetCreate) -> EvaluationSetOut:
    try:
        return create_evaluation_set(payload)
    except EvaluationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.message
        ) from exc


@router.get("/{set_id}", response_model=EvaluationSetOut, summary="عرض مجموعة تقييم واحدة")
def api_get_evaluation_set(set_id: str) -> EvaluationSetOut:
    item = get_evaluation_set(set_id)
    if item is None:
        raise HTTPException(status_code=404, detail="مجموعة التقييم المطلوبة غير موجودة.")
    return item


@router.patch("/{set_id}", response_model=EvaluationSetOut, summary="تعديل مجموعة تقييم")
def api_update_evaluation_set(set_id: str, payload: EvaluationSetUpdate) -> EvaluationSetOut:
    try:
        updated = update_evaluation_set(set_id, payload)
    except EvaluationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.message
        ) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="مجموعة التقييم المطلوبة غير موجودة.")
    return updated


@router.delete("/{set_id}", summary="حذف مجموعة تقييم")
def api_delete_evaluation_set(set_id: str) -> dict[str, str]:
    existing = get_evaluation_set(set_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="مجموعة التقييم المطلوبة غير موجودة.")
    delete_evaluation_set(set_id)
    return {"message": "تم حذف مجموعة التقييم وسجل تشغيلاتها."}


@router.post(
    "/{set_id}/runs",
    response_model=EvaluationRunOut,
    status_code=status.HTTP_201_CREATED,
    summary="تشغيل مجموعة التقييم ومقارنتها بخط الأساس",
)
async def api_run_evaluation(set_id: str) -> EvaluationRunOut:
    try:
        return await run_evaluation(set_id)
    except EvaluationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except EvaluationValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.message
        ) from exc


@router.get(
    "/{set_id}/runs",
    response_model=list[EvaluationRunOut],
    summary="سجل عمليات التقييم لمجموعة مع مقارنة الانحدار",
)
def api_list_evaluation_runs(
    set_id: str,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[EvaluationRunOut]:
    try:
        return list_evaluation_runs(set_id, limit=limit)
    except EvaluationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc


@router.post(
    "/{set_id}/runs/{run_id}/baseline",
    response_model=EvaluationSetOut,
    summary="تعيين عملية تقييم كخط أساس للمقارنات القادمة",
)
def api_set_evaluation_baseline(set_id: str, run_id: int) -> EvaluationSetOut:
    try:
        return set_evaluation_baseline(set_id, run_id)
    except EvaluationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except EvaluationRunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
