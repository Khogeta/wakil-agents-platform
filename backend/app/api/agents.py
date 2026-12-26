"""نقاط النهاية الخاصة بإدارة الوكلاء: إنشاء، قراءة، تعديل، حذف."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from ..integrations import tool_exists
from ..repositories import create_agent, delete_agent, get_agent, list_agents, update_agent
from ..runtime.providers import PROVIDERS, is_valid_model_name
from ..schemas import AgentCreate, AgentOut, AgentUpdate
from ..skills import SkillValidationError, validate_skill_mounts
from ..tools import get_registry

router = APIRouter(prefix="/api/agents", tags=["الوكلاء"])


def _validate_config(*, provider: str, model: str, tools: list[str], skills: list[str]) -> None:
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"مزوّد النموذج «{provider}» غير معروف. اختر مزوّداً من القائمة المتاحة.",
        )
    if spec.is_demo:
        if model not in spec.models:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"النموذج «{model}» غير متاح لدى المزوّد «{spec.title_ar}». "
                    f"المتاح: {', '.join(spec.models)}."
                ),
            )
    elif not is_valid_model_name(model):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"اسم النموذج «{model}» غير صالح لدى المزوّد «{spec.title_ar}». "
                "أدخل اسم النموذج كما يقدّمه المزوّد دون مسافات."
            ),
        )
    registry = get_registry()
    unknown = [name for name in tools if not registry.has(name) and not tool_exists(name)]
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"أدوات غير مسجّلة في المنصة: {', '.join(unknown)}.",
        )
    try:
        validate_skill_mounts(skills, tools)
    except SkillValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.message,
        ) from exc


@router.get("", response_model=list[AgentOut], summary="عرض جميع الوكلاء")
def api_list_agents() -> list[AgentOut]:
    return list_agents()


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED, summary="إنشاء وكيل جديد")
def api_create_agent(payload: AgentCreate) -> AgentOut:
    _validate_config(
        provider=payload.provider,
        model=payload.model,
        tools=payload.tools,
        skills=payload.skills,
    )
    return create_agent(payload)


@router.get("/{agent_id}", response_model=AgentOut, summary="عرض وكيل واحد")
def api_get_agent(agent_id: str) -> AgentOut:
    agent = get_agent(agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="الوكيل المطلوب غير موجود.")
    return agent


@router.patch("/{agent_id}", response_model=AgentOut, summary="تعديل إعدادات وكيل")
def api_update_agent(agent_id: str, payload: AgentUpdate) -> AgentOut:
    existing = get_agent(agent_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="الوكيل المطلوب غير موجود.")
    merged = existing.model_dump()
    merged.update(payload.model_dump(exclude_unset=True, exclude_none=True))
    _validate_config(
        provider=merged["provider"],
        model=merged["model"],
        tools=merged["tools"],
        skills=merged.get("skills") or [],
    )
    updated = update_agent(agent_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail="الوكيل المطلوب غير موجود.")
    return updated


@router.delete("/{agent_id}", summary="حذف وكيل")
def api_delete_agent(agent_id: str) -> dict[str, str]:
    existing = get_agent(agent_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="الوكيل المطلوب غير موجود.")
    delete_agent(agent_id)
    return {"message": "تم حذف الوكيل. سجل تنفيذاته السابقة محفوظ في سجل التنفيذ."}
