"""إعدادات منصة «وكيل» المركزية."""
from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

IS_FROZEN = bool(getattr(sys, "frozen", False))


def _default_user_data_dir() -> Path:
    """مجلد بيانات المستخدم الدائم عند تشغيل النسخة المغلّفة (EXE)."""
    override = os.environ.get("WAKIL_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Wakil" / "data"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Wakil" / "data"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "Wakil" / "data"


if IS_FROZEN:
    # PyInstaller onefile: الموارد داخل مجلد الاستخراج المؤقت، والبيانات القابلة
    # للكتابة في مجلد المستخدم حتى تبقى بعد إغلاق التطبيق وبعد تحديث الـ EXE.
    EXE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", EXE_DIR)).resolve()
    BACKEND_DIR = RESOURCE_DIR / "backend"
    PROJECT_ROOT = EXE_DIR
    DATA_DIR = _default_user_data_dir()
    APP_HOME = DATA_DIR.parent if DATA_DIR.name.lower() == "data" else DATA_DIR
    FILES_DIR = DATA_DIR / "files"
    DOCUMENTS_DIR = DATA_DIR / "documents"
    BUNDLED_DATA_DIR = BACKEND_DIR / "data"
    _ENV_FILES = (PROJECT_ROOT / ".env", DATA_DIR / ".env")
    _FRONTEND_DIST = RESOURCE_DIR / "frontend" / "dist"
else:
    BACKEND_DIR = Path(__file__).resolve().parent.parent
    PROJECT_ROOT = BACKEND_DIR.parent
    DATA_DIR = BACKEND_DIR / "data"
    APP_HOME = DATA_DIR
    FILES_DIR = DATA_DIR / "files"
    DOCUMENTS_DIR = DATA_DIR / "documents"
    BUNDLED_DATA_DIR = DATA_DIR
    _ENV_FILES = (PROJECT_ROOT / ".env", BACKEND_DIR / ".env")
    _FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


def sync_bundled_dir(source: Path, destination: Path) -> None:
    """ينسخ الملفات المضمّنة غير الموجودة فقط، فلا يستبدل تعديلات المستخدم أو بياناته."""
    try:
        if not source.is_dir():
            return
        destination.mkdir(parents=True, exist_ok=True)
        if source.resolve() == destination.resolve():
            return
        for path in source.iterdir():
            target = destination / path.name
            if path.is_file() and not target.exists():
                shutil.copy2(path, target)
    except OSError:
        # لا نُفشل الإقلاع بسبب تعذّر نسخ ملفات البذرة؛ التطبيق يعمل بالموجود.
        return


class Settings(BaseSettings):
    """إعدادات تُقرأ من متغيرات البيئة وملف .env."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        env_prefix="WAKIL_",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "وكيل"
    app_description: str = "منصة عربية لبناء وإدارة وكلاء الذكاء الاصطناعي"

    # قاعدة البيانات
    db_path: Path = DATA_DIR / "wakil.db"
    business_db_path: Path = DATA_DIR / "business.db"
    data_files_dir: Path = FILES_DIR
    # موقع النسخ الاحتياطية؛ عند تركه فارغاً يُستخدم مجلد file_backups بجوار مجلد العمل.
    backups_dir: Path | None = None
    documents_dir: Path = DOCUMENTS_DIR
    screenshots_dir: Path = DATA_DIR / "screenshots"
    skills_dir: Path = DATA_DIR / "skills"

    # الواجهة
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"
    frontend_dist: Path = _FRONTEND_DIST

    # بيانات البداية
    seed_demo: bool = True
    seed_demo_runs: bool = True

    # مزودو النماذج اللغوية (مفاتيح اختيارية)
    openai_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("OPENAI_API_KEY", "WAKIL_OPENAI_API_KEY")
    )
    anthropic_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ANTHROPIC_API_KEY", "WAKIL_ANTHROPIC_API_KEY"),
    )
    openrouter_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("OPENROUTER_API_KEY", "WAKIL_OPENROUTER_API_KEY")
    )
    grok_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "XAI_API_KEY",
            "GROK_API_KEY",
            "WAKIL_XAI_API_KEY",
            "WAKIL_GROK_API_KEY",
        ),
    )
    deepseek_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("DEEPSEEK_API_KEY", "WAKIL_DEEPSEEK_API_KEY")
    )
    # مهلة انتظار رد النموذج اللغوي (بالثواني). المزوّد المحلي أبطأ بكثير على الأجهزة المحدودة.
    llm_timeout_seconds: int = Field(default=120, ge=5, le=7200)
    local_llm_timeout_seconds: int = Field(default=900, ge=5, le=7200)

    # المراقبة والتقييم (المرحلة الخامسة): تكامل Langfuse والمقاييس الدورية.
    metrics_interval_seconds: int = Field(default=3600, ge=0, le=86400)
    langfuse_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("LANGFUSE_ENABLED", "WAKIL_LANGFUSE_ENABLED"),
    )
    langfuse_public_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LANGFUSE_PUBLIC_KEY", "WAKIL_LANGFUSE_PUBLIC_KEY"),
    )
    langfuse_secret_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("LANGFUSE_SECRET_KEY", "WAKIL_LANGFUSE_SECRET_KEY"),
    )
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices(
            "LANGFUSE_HOST", "LANGFUSE_BASEURL", "WAKIL_LANGFUSE_HOST"
        ),
    )

    ollama_base_url: str = Field(
        default="http://localhost:11434/v1",
        validation_alias=AliasChoices("OLLAMA_BASE_URL", "WAKIL_OLLAMA_BASE_URL"),
    )

    # تصفّح الويب: DuckDuckGo افتراضياً دون مفتاح، أو مزوّد بحث مهيأ تلقائياً حسب المفاتيح المتاحة.
    web_search_provider: str = Field(
        default="auto",
        validation_alias=AliasChoices("WAKIL_WEB_SEARCH_PROVIDER", "WEB_SEARCH_PROVIDER"),
    )
    brave_search_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("BRAVE_SEARCH_API_KEY", "WAKIL_BRAVE_SEARCH_API_KEY"),
    )
    tavily_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("TAVILY_API_KEY", "WAKIL_TAVILY_API_KEY"),
    )
    serper_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SERPER_API_KEY", "WAKIL_SERPER_API_KEY"),
    )
    web_browse_timeout_seconds: int = Field(default=15, ge=3, le=120)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.business_db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.data_files_dir.mkdir(parents=True, exist_ok=True)
    settings.documents_dir.mkdir(parents=True, exist_ok=True)
    settings.screenshots_dir.mkdir(parents=True, exist_ok=True)
    settings.skills_dir.mkdir(parents=True, exist_ok=True)
    if IS_FROZEN:
        # عند أول تشغيل أو بعد تحديث الـ EXE: انسخ ملفات المعرفة والمهارات المضمّنة الناقصة.
        sync_bundled_dir(BUNDLED_DATA_DIR / "files", settings.data_files_dir)
        sync_bundled_dir(BUNDLED_DATA_DIR / "skills", settings.skills_dir)
    return settings
