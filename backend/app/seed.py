"""بيانات البداية: ثلاثة وكلاء نموذجيين وتنفيذات تجريبية حقيقية عبر المحرّك."""
from __future__ import annotations

import logging

from .config import get_settings
from .db import get_db, get_meta, set_meta
from .evaluations import create_evaluation_set, list_evaluation_sets
from .repositories import create_agent, list_agents, update_agent
from .schemas import (
    AgentCreate,
    AgentUpdate,
    EvaluationCaseIn,
    EvaluationSetCreate,
    WorkflowCreate,
)
from .services import execute_and_record
from .skills import SkillValidationError, validate_skill_mounts
from .workflows import create_workflow, list_workflows

logger = logging.getLogger("wakil.seed")

SAMPLE_AGENTS: list[AgentCreate] = [
    AgentCreate(
        name="محلّل الأبحاث",
        description="يبحث في ملفات المعرفة والمستندات المرفوعة، ويستخرج ملخصات موثقة بالمصدر.",
        instructions=(
            "أنت محلل أبحاث دقيق يعمل باللغة العربية.\n"
            "- اقرأ ملفات المعرفة المصرّح بها واستخرج فقط المعلومات المرتبطة بسؤال المستخدم.\n"
            "- عند السؤال عن المستندات المرفوعة استخدم أداة البحث في المستندات وأرفق المراجع مثل [1].\n"
            "- انقل الأرقام والشروط والمدد كما وردت حرفياً في الملف، دون تخمين أو إضافة.\n"
            "- ابدأ بخلاصة عملية قصيرة، ثم اعرض التفاصيل في نقاط واضحة.\n"
            "- اذكر اسم الملف المصدر في نهاية الإجابة دائماً.\n"
            "- إذا لم يغطِّ الملف المطلوب سؤال المستخدم، صرّح بذلك بوضوح."
        ),
        provider="demo",
        model="demo-agent",
        tools=["file_reader", "document_search"],
        skills=["research_citation", "executive_summary"],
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
        skills=["data_storytelling", "calculation_check"],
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
        skills=["executive_summary", "research_citation", "data_storytelling"],
        max_steps=6,
        memory_enabled=True,
        memory_window=2,
        color="violet",
        icon="file-text",
    ),
]

# المهارات التي تُركَّب على الوكلاء النموذجيين عند ترقية قاعدة بيانات من المرحلة الأولى.
SAMPLE_SKILLS: dict[str, list[str]] = {
    agent.name: list(agent.skills) for agent in SAMPLE_AGENTS
}

DEMO_RUNS: list[tuple[str, str]] = [
    ("محلّل الأبحاث", "لخّص سياسة الإجازات السنوية، وما الحد الأقصى لأيام الإجازة التي يمكن ترحيلها إلى السنة التالية؟"),
    ("محلّل البيانات", "حلّل أداء المبيعات الشهرية لعام 2025 وحدّد أفضل وأضعف الأشهر."),
    ("مُعدّ التقارير", "أعد تقريراً مختصراً عن أداء المبيعات الشهرية مع أبرز المخاطر والتوصيات."),
    ("محلّل البيانات", "ما قيمة خصم 15% على مبلغ 2400 ريال؟"),
]


def _attach_seed_skills() -> None:
    """يركّب مهارات البذرة على الوكلاء النموذجيين عند ترقية قاعدة بيانات قديمة."""
    settings = get_settings()
    if not settings.seed_demo:
        return
    with get_db() as conn:
        if get_meta(conn, "skill_mounts_seeded"):
            return
    agents = {agent.name: agent for agent in list_agents()}
    for agent_name, skill_ids in SAMPLE_SKILLS.items():
        agent = agents.get(agent_name)
        if agent is None or agent.skills:
            continue
        try:
            mounted = validate_skill_mounts(skill_ids, agent.tools)
        except SkillValidationError:
            logger.warning("Skipped seeding skills for %s due to validation failure", agent_name)
            continue
        if mounted:
            update_agent(agent.id, AgentUpdate(skills=[skill.id for skill in mounted]))
    with get_db() as conn:
        set_meta(conn, "skill_mounts_seeded", "1")


def seed_agents() -> None:
    settings = get_settings()
    with get_db() as conn:
        seeded = bool(get_meta(conn, "agents_seeded"))
    if not seeded:
        if settings.seed_demo and not list_agents():
            for payload in SAMPLE_AGENTS:
                create_agent(payload)
        with get_db() as conn:
            set_meta(conn, "agents_seeded", "1")
    _attach_seed_skills()


def seed_workflows_and_evaluations() -> None:
    """يزرع تدفقاً تعاونياً ومجموعة تقييم جاهزة دون إنشاء تنفيذات إضافية."""
    settings = get_settings()
    with get_db() as conn:
        if get_meta(conn, "phase6_seeded"):
            return
    if settings.seed_demo:
        agents = {agent.name: agent for agent in list_agents()}
        supervisor = agents.get("مُعدّ التقارير")
        research = agents.get("محلّل الأبحاث")
        analyst = agents.get("محلّل البيانات")
        if supervisor and research and analyst:
            existing_workflows = {workflow.name for workflow in list_workflows()}
            workflow = next(
                (item for item in list_workflows() if item.name == "فريق التحليل والتقرير"),
                None,
            )
            if workflow is None and "فريق التحليل والتقرير" not in existing_workflows:
                workflow = create_workflow(
                    WorkflowCreate(
                        name="فريق التحليل والتقرير",
                        description=(
                            "مشرف يوزّع المهمة بين محلّل الأبحاث ومحلّل البيانات، "
                            "ثم يجمع نتائجهما في إجابة منسّقة."
                        ),
                        supervisor_id=supervisor.id,
                        member_ids=[research.id, analyst.id],
                        max_subtasks=4,
                    )
                )
            if workflow is not None:
                existing_sets = {item.name for item in list_evaluation_sets()}
                if "فحص دقة الإجابات الأساسية" not in existing_sets:
                    create_evaluation_set(
                        EvaluationSetCreate(
                            name="فحص دقة الإجابات الأساسية",
                            description=(
                                "حالات مرجعية سريعة لسياسة الإجازات والحسابات؛ "
                                "شغّلها قبل التعديلات وبعدها لاكتشاف الانحدار."
                            ),
                            target_type="workflow",
                            target_id=workflow.id,
                            cases=[
                                EvaluationCaseIn(
                                    task=(
                                        "ما الحد الأقصى لأيام الإجازة السنوية التي يمكن "
                                        "ترحيلها إلى السنة التالية؟"
                                    ),
                                    expected_keywords=["5"],
                                ),
                                EvaluationCaseIn(
                                    task="ما قيمة خصم 15% على مبلغ 2400 ريال؟",
                                    expected_keywords=["360"],
                                ),
                                EvaluationCaseIn(
                                    task=(
                                        "كم يوماً تصل إليه الإجازة السنوية بعد إكمال "
                                        "خمس سنوات من الخدمة؟"
                                    ),
                                    expected_keywords=["30"],
                                ),
                            ],
                        )
                    )
    with get_db() as conn:
        set_meta(conn, "phase6_seeded", "1")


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
