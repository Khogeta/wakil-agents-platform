"""تجهيزات الاختبارات: بيئة معزولة وقاعدة بيانات مؤقتة لكل اختبار."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
BACKEND_FILES = ROOT / "backend" / "data" / "files"
BACKEND_SKILLS = ROOT / "backend" / "data" / "skills"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_KEY_VARS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "XAI_API_KEY",
    "GROK_API_KEY",
    "DEEPSEEK_API_KEY",
    "WAKIL_OPENAI_API_KEY",
    "WAKIL_ANTHROPIC_API_KEY",
    "WAKIL_OPENROUTER_API_KEY",
    "WAKIL_XAI_API_KEY",
    "WAKIL_GROK_API_KEY",
    "WAKIL_DEEPSEEK_API_KEY",
    "OLLAMA_BASE_URL",
    "WAKIL_OLLAMA_BASE_URL",
    "BRAVE_SEARCH_API_KEY",
    "WAKIL_BRAVE_SEARCH_API_KEY",
    "TAVILY_API_KEY",
    "WAKIL_TAVILY_API_KEY",
    "SERPER_API_KEY",
    "WAKIL_SERPER_API_KEY",
)


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """يعزل قواعد البيانات في مجلد مؤقت ويمنع تأثر الاختبارات بمفاتيح البيئة الحقيقية."""
    monkeypatch.setenv("WAKIL_DB_PATH", str(tmp_path / "wakil.db"))
    monkeypatch.setenv("WAKIL_BUSINESS_DB_PATH", str(tmp_path / "business.db"))
    monkeypatch.setenv("WAKIL_DATA_FILES_DIR", str(BACKEND_FILES))
    monkeypatch.setenv("WAKIL_DOCUMENTS_DIR", str(tmp_path / "documents"))
    monkeypatch.setenv("WAKIL_SCREENSHOTS_DIR", str(tmp_path / "screenshots"))
    monkeypatch.setenv("WAKIL_SKILLS_DIR", str(BACKEND_SKILLS))
    monkeypatch.setenv("WAKIL_SEED_DEMO", "true")
    monkeypatch.setenv("WAKIL_SEED_DEMO_RUNS", "true")
    for key in _KEY_VARS:
        # تفريغ متغيرات المفاتيح يمنع تأثير ملف ‎.env المحلي على نتائج الاختبار
        monkeypatch.setenv(key, "")
    for key in (
        "LANGFUSE_ENABLED",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "LANGFUSE_HOST",
        "LANGFUSE_BASEURL",
        "WAKIL_LANGFUSE_ENABLED",
        "WAKIL_LANGFUSE_PUBLIC_KEY",
        "WAKIL_LANGFUSE_SECRET_KEY",
        "WAKIL_LANGFUSE_HOST",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("WAKIL_METRICS_INTERVAL_SECONDS", "3600")

    from backend.app.config import get_settings
    from backend.app.skills import reset_skill_cache

    get_settings.cache_clear()
    reset_skill_cache()
    yield
    get_settings.cache_clear()
    reset_skill_cache()


@pytest.fixture()
def client(isolated_env):
    """عميل HTTP يشغّل دورة حياة التطبيق كاملة: تهيئة القواعد، البذر، ثم التنفيذ."""
    from backend.app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client
