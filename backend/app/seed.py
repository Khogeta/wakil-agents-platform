"""بيانات البداية: ثلاثة وكلاء نموذجيين وتنفيذات تجريبية حقيقية عبر المحرّك."""
from __future__ import annotations

import logging

from .config import get_settings
from .db import get_db, get_meta, set_meta
from .repositories import create_agent, list_agents
from .schemas import AgentCreate
from .services import execute_and_record

logger = logging.getLogger("wakil.seed")

SAMPLE_AGENTS: list[AgentCreate] = [
    AgentCreate(
        name="محلّل الأبحاث",
        description="يبحث في ملفات المعرفة والسياسات المصرّح بها، ويستخرج ملخصات موثقة بالمصدر.",
        instructions=(
            "أنت محلل أبحاث دقيق يعمل باللغة العربية.\n"
            "- اقرأ ملفات المعرفة المصرّح بها واستخرج فقط المعلومات المرتبطة بسؤال المستخدم.\n"
            "- انقل الأرقام والشروط والمدد كما وردت حرفياً في الملف، دون تخمين أو إضافة.\n"
            "- ابدأ بخلاصة عملية قصيرة، ثم اعرض التفاصيل في نقاط واضحة.\n"
            "- اذكر اسم الملف المصدر في نهاية الإجابة دائماً.\n"
            "- إذا لم يغطِّ الملف المطلوب سؤال المستخدم، صرّح بذلك بوضوح."
        ),
        provider="demo",
        model="demo-agent",
        tools=["file_reader"],
        max_steps=4,
        memory_enabled=True,
        memory_window=3,
        color="teal",
        icon="search",
    ),
    AgentCreate(
        name="محلّل البيانات",
        description="يستعلم من بيانات المبيعات والعملاء والموظفين، ويجري الحسابات والتحقق منها.",
        instructions=(
            "أنت محلل بيانات منهجي يعمل باللغة العربية.\n"
            "- استخدم أداة قاعدة البيانات لاستخراج البيانات الفعلية، ولا تفترض أرقاماً من عندك.\n"
            "- استخدم الآلة الحاسبة عند الحاجة إلى عمليات حسابية أو نسب، وأعد التحقق من النتيجة.\n"
            "- ابدأ بأهم ثلاث نتائج، ثم اعرض جدولاً يدعمها، واختم بملاحظة عن المصدر.\n"
            "- راعِ أن جميع المبالغ بالريال السعودي ما لم يذكر المستخدم غير ذلك.\n"
            "- إذا كانت النتيجة غير كافية للإجابة، اذكر ذلك بدلاً من التخمين."
        ),
        provider="demo",
        model="demo-agent",
        tools=["database_lookup", "calculator"],
        max_steps=6,
        memory_enabled=True,
        memory_window=3,
        color="amber",
        icon="bar-chart",
    ),
    AgentCreate(
        name="مُعدّ التقارير",
        description="يصوغ تقارير تنفيذية منظمة تجمع بين بيانات المبيعات وملفات المعرفة.",
        instructions=(
            "أنت معدّ تقارير تنفيذية محترف تكتب باللغة العربية.\n"
            "- ابدأ بملخص تنفيذي من ثلاث نقاط كحد أقصى.\n"
            "- اعرض النتائج الرئيسية في جدول أو نقاط، ثم التوصيات مرتبة حسب الأولوية.\n"
            "- اربط كل رقم أو حقيقة بالمصدر الذي حصلت عليه منه (قاعدة البيانات أو اسم الملف).\n"
            "- حافظ على لهجة مهنية موجزة وخالية من الحشو.\n"
            "- لا تُدرج توصية لا يسندها بيانات أو ملف مصدر."
        ),
        provider="demo",
        model="demo-agent",
        tools=["database_lookup", "file_reader"],
        max_steps=6,
        memory_enabled=True,
        memory_window=2,
        color="violet",
        icon="file-text",
    ),
]

DEMO_RUNS: list[tuple[str, str]] = [
    ("محلّل الأبحاث", "لخّص سياسة الإجازات السنوية، وما الحد الأقصى لأيام الإجازة التي يمكن ترحيلها إلى السنة التالية؟"),
    ("محلّل البيانات", "حلّل أداء المبيعات الشهرية لعام 2025 وحدّد أفضل وأضعف الأشهر."),
    ("مُعدّ التقارير", "أعد تقريراً مختصراً عن أداء المبيعات الشهرية مع أبرز المخاطر والتوصيات."),
    ("محلّل البيانات", "ما قيمة خصم 15% على مبلغ 2400 ريال؟"),
]


def seed_agents() -> None:
    settings = get_settings()
    with get_db() as conn:
        if get_meta(conn, "agents_seeded"):
            return
    if settings.seed_demo and not list_agents():
        for payload in SAMPLE_AGENTS:
            create_agent(payload)
    with get_db() as conn:
        set_meta(conn, "agents_seeded", "1")


async def seed_demo_runs() -> None:
    settings = get_settings()
    if not settings.seed_demo or not settings.seed_demo_runs:
        return
    with get_db() as conn:
        if get_meta(conn, "demo_runs_seeded"):
            return
    agents = {agent.name: agent for agent in list_agents()}
    for agent_name, task in DEMO_RUNS:
        agent = agents.get(agent_name)
        if agent is None:
            continue
        try:
            await execute_and_record(agent.id, task)
        except Exception:  # لا نمنع إقلاع الخادم بسبب بيانات البداية
            logger.exception("Failed to seed demo run for %s", agent_name)
    with get_db() as conn:
        set_meta(conn, "demo_runs_seeded", "1")
