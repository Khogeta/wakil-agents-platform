"""إعدادات منصة «وكيل» المركزية."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"
FILES_DIR = DATA_DIR / "files"


class Settings(BaseSettings):
    """إعدادات تُقرأ من متغيرات البيئة وملف .env."""

    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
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
    skills_dir: Path = DATA_DIR / "skills"

    # الواجهة
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"
    frontend_dist: Path = PROJECT_ROOT / "frontend" / "dist"

    # بيانات البداية
    seed_demo: bool = True
    seed_demo_runs: bool = True

    # مزودو النماذج اللغوية (مفاتيح اختيارية)
    openai_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("OPENAI_API_KEY", "WAKIL_OPENAI_API_KEY")
    )
    openrouter_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("OPENROUTER_API_KEY", "WAKIL_OPENROUTER_API_KEY")
    )
    groq_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("GROQ_API_KEY", "WAKIL_GROQ_API_KEY")
    )
    deepseek_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("DEEPSEEK_API_KEY", "WAKIL_DEEPSEEK_API_KEY")
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434/v1",
        validation_alias=AliasChoices("OLLAMA_BASE_URL", "WAKIL_OLLAMA_BASE_URL"),
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.business_db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.data_files_dir.mkdir(parents=True, exist_ok=True)
    settings.skills_dir.mkdir(parents=True, exist_ok=True)
    return settings
