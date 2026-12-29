"""طبقة قاعدة البيانات المحلية (SQLite)."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from .config import get_settings


def _connect() -> sqlite3.Connection:
    settings = get_settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """اتصال بقاعدة البيانات مع تأكيد العمليات عند النجاح وإغلاق الاتصال دائماً."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_settings (
    provider_id TEXT PRIMARY KEY,
    api_key TEXT,
    base_url TEXT,
    custom_models TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'demo',
    model TEXT NOT NULL DEFAULT 'demo-agent',
    tools TEXT NOT NULL DEFAULT '[]',
    skills TEXT NOT NULL DEFAULT '[]',
    max_steps INTEGER NOT NULL DEFAULT 6,
    unlimited_steps INTEGER NOT NULL DEFAULT 0,
    max_output_tokens INTEGER NOT NULL DEFAULT 0,
    memory_enabled INTEGER NOT NULL DEFAULT 1,
    memory_window INTEGER NOT NULL DEFAULT 3,
    unlimited_memory INTEGER NOT NULL DEFAULT 0,
    color TEXT NOT NULL DEFAULT 'teal',
    icon TEXT NOT NULL DEFAULT 'sparkles',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    agent_snapshot TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    final_output TEXT NOT NULL DEFAULT '',
    error TEXT,
    steps TEXT NOT NULL DEFAULT '[]',
    llm_calls INTEGER NOT NULL DEFAULT 0,
    tool_calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL DEFAULT 'demo',
    model TEXT NOT NULL DEFAULT 'demo-agent',
    internal_state TEXT,
    pending_approval TEXT,
    feedback_rating INTEGER,
    feedback_note TEXT NOT NULL DEFAULT '',
    feedback_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metrics_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    window_hours INTEGER NOT NULL DEFAULT 24,
    runs_count INTEGER NOT NULL DEFAULT 0,
    completed_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    awaiting_count INTEGER NOT NULL DEFAULT 0,
    success_rate REAL NOT NULL DEFAULT 0,
    avg_duration_ms INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    llm_calls INTEGER NOT NULL DEFAULT 0,
    tool_calls INTEGER NOT NULL DEFAULT 0,
    tool_errors INTEGER NOT NULL DEFAULT 0,
    truncated_count INTEGER NOT NULL DEFAULT 0,
    rated_count INTEGER NOT NULL DEFAULT 0,
    positive_count INTEGER NOT NULL DEFAULT 0,
    negative_count INTEGER NOT NULL DEFAULT 0,
    satisfaction_rate REAL NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'scheduled'
);

CREATE TABLE IF NOT EXISTS langfuse_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0,
    host TEXT NOT NULL DEFAULT 'https://cloud.langfuse.com',
    public_key TEXT NOT NULL DEFAULT '',
    secret_key TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS langfuse_exports (
    run_id INTEGER PRIMARY KEY,
    trace_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'exported',
    error TEXT NOT NULL DEFAULT '',
    exported_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    supervisor_id TEXT NOT NULL,
    member_ids TEXT NOT NULL DEFAULT '[]',
    max_subtasks INTEGER NOT NULL DEFAULT 4,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT NOT NULL,
    workflow_name TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'workflow',
    supervisor_id TEXT NOT NULL,
    supervisor_name TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    stage TEXT NOT NULL DEFAULT 'planning',
    final_output TEXT NOT NULL DEFAULT '',
    error TEXT,
    state TEXT NOT NULL DEFAULT '{}',
    pending_run_id INTEGER,
    pending_step_index INTEGER,
    llm_calls INTEGER NOT NULL DEFAULT 0,
    tool_calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS storage_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    files_dir TEXT NOT NULL DEFAULT '',
    backups_dir TEXT NOT NULL DEFAULT '',
    screenshots_dir TEXT NOT NULL DEFAULT '',
    documents_dir TEXT NOT NULL DEFAULT '',
    skills_dir TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluation_sets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    target_type TEXT NOT NULL DEFAULT 'workflow',
    target_id TEXT NOT NULL,
    cases TEXT NOT NULL DEFAULT '[]',
    baseline_run_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id TEXT NOT NULL,
    set_name TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_name TEXT NOT NULL,
    cases_snapshot TEXT NOT NULL DEFAULT '[]',
    results TEXT NOT NULL DEFAULT '[]',
    passed_count INTEGER NOT NULL DEFAULT 0,
    total_count INTEGER NOT NULL DEFAULT 0,
    pass_rate REAL NOT NULL DEFAULT 0,
    avg_score REAL NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS integrations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    auth_type TEXT NOT NULL DEFAULT 'none',
    auth_header TEXT NOT NULL DEFAULT '',
    auth_secret TEXT,
    headers TEXT NOT NULL DEFAULT '{}',
    rest_method TEXT NOT NULL DEFAULT 'GET',
    tool_name TEXT NOT NULL DEFAULT '',
    tool_description TEXT NOT NULL DEFAULT '',
    input_schema TEXT NOT NULL DEFAULT '{}',
    approval_required INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    tools TEXT NOT NULL DEFAULT '[]',
    last_status TEXT NOT NULL DEFAULT 'untested',
    last_error TEXT NOT NULL DEFAULT '',
    last_tested_at TEXT,
    oauth_client_id TEXT NOT NULL DEFAULT '',
    oauth_client_secret TEXT,
    oauth_client_source TEXT NOT NULL DEFAULT '',
    oauth_access_token TEXT,
    oauth_refresh_token TEXT,
    oauth_token_expires_at TEXT,
    oauth_scope TEXT NOT NULL DEFAULT '',
    oauth_token_endpoint TEXT NOT NULL DEFAULT '',
    oauth_revocation_endpoint TEXT NOT NULL DEFAULT '',
    oauth_resource TEXT NOT NULL DEFAULT '',
    oauth_token_endpoint_auth_method TEXT NOT NULL DEFAULT 'none',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    stored_path TEXT NOT NULL DEFAULT '',
    char_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    page_count INTEGER NOT NULL DEFAULT 0,
    row_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ready',
    error TEXT NOT NULL DEFAULT '',
    embedding_model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    char_count INTEGER NOT NULL DEFAULT 0,
    location TEXT NOT NULL DEFAULT '',
    page INTEGER,
    row_start INTEGER,
    row_end INTEGER,
    metadata TEXT NOT NULL DEFAULT '{}',
    embedding TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL,
    mime_type TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    char_count INTEGER NOT NULL DEFAULT 0,
    truncated INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL DEFAULT '',
    image_data TEXT NOT NULL DEFAULT '',
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_agent_created ON runs(agent_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_documents_created ON documents(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON document_chunks(document_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_attachments_created ON attachments(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_metrics_snapshots_captured ON metrics_snapshots(captured_at DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_workflow ON workflow_runs(workflow_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_created ON workflow_runs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_evaluation_runs_set ON evaluation_runs(set_id, id DESC);
"""

# أعمدة OAuth المضافة إلى جدول التكاملات (تُستخدم أيضاً لترقية قواعد البيانات القائمة).
INTEGRATION_OAUTH_COLUMNS: tuple[tuple[str, str], ...] = (
    ("oauth_client_id", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_client_secret", "TEXT"),
    ("oauth_client_source", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_access_token", "TEXT"),
    ("oauth_refresh_token", "TEXT"),
    ("oauth_token_expires_at", "TEXT"),
    ("oauth_scope", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_token_endpoint", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_revocation_endpoint", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_resource", "TEXT NOT NULL DEFAULT ''"),
    ("oauth_token_endpoint_auth_method", "TEXT NOT NULL DEFAULT 'none'"),
)


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(SCHEMA)
        # ترقية قواعد بيانات المرحلة الأولى: إضافة عمود المهارات إن لم يكن موجوداً.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(agents)").fetchall()}
        if "skills" not in columns:
            conn.execute("ALTER TABLE agents ADD COLUMN skills TEXT NOT NULL DEFAULT '[]'")
        if "max_output_tokens" not in columns:
            conn.execute(
                "ALTER TABLE agents ADD COLUMN max_output_tokens INTEGER NOT NULL DEFAULT 0"
            )
        # حدود غير محدودة للخطوات والذاكرة (اختيارية لكل وكيل).
        if "unlimited_steps" not in columns:
            conn.execute(
                "ALTER TABLE agents ADD COLUMN unlimited_steps INTEGER NOT NULL DEFAULT 0"
            )
        if "unlimited_memory" not in columns:
            conn.execute(
                "ALTER TABLE agents ADD COLUMN unlimited_memory INTEGER NOT NULL DEFAULT 0"
            )
        # ترقية قواعد بيانات المرحلة الثانية: حالة استئناف التنفيذ وطلب الموافقة البشرية.
        run_columns = {row["name"] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
        if "internal_state" not in run_columns:
            conn.execute("ALTER TABLE runs ADD COLUMN internal_state TEXT")
        if "pending_approval" not in run_columns:
            conn.execute("ALTER TABLE runs ADD COLUMN pending_approval TEXT")
        # تقييم جودة الإجابات (للمراقبة والتقييم في المرحلة الخامسة).
        if "feedback_rating" not in run_columns:
            conn.execute("ALTER TABLE runs ADD COLUMN feedback_rating INTEGER")
        if "feedback_note" not in run_columns:
            conn.execute("ALTER TABLE runs ADD COLUMN feedback_note TEXT NOT NULL DEFAULT ''")
        if "feedback_at" not in run_columns:
            conn.execute("ALTER TABLE runs ADD COLUMN feedback_at TEXT")
        # ربط التنفيذ بتدفق متعدد الوكلاء (المرحلة السادسة).
        if "workflow_run_id" not in run_columns:
            conn.execute("ALTER TABLE runs ADD COLUMN workflow_run_id INTEGER")
        if "workflow_step_index" not in run_columns:
            conn.execute("ALTER TABLE runs ADD COLUMN workflow_step_index INTEGER")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_runs_workflow ON runs(workflow_run_id, workflow_step_index)"
        )
        # ترقية قواعد البيانات القائمة لدعم ربط حسابات MCP عبر OAuth.
        workflow_run_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(workflow_runs)").fetchall()
        }
        if "origin" not in workflow_run_columns:
            conn.execute(
                "ALTER TABLE workflow_runs ADD COLUMN origin TEXT NOT NULL DEFAULT 'workflow'"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_workflow_runs_origin ON workflow_runs(origin, created_at DESC)"
        )
        integration_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(integrations)").fetchall()
        }
        for column_name, column_definition in INTEGRATION_OAUTH_COLUMNS:
            if column_name not in integration_columns:
                conn.execute(
                    f"ALTER TABLE integrations ADD COLUMN {column_name} {column_definition}"
                )
        # ترقية جدول مرفقات المحادثة في قواعد البيانات القديمة لإضافة بيانات الصور وأبعادها.
        attachment_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(attachments)").fetchall()
        }
        for column_name, column_definition in (
            ("image_data", "TEXT NOT NULL DEFAULT ''"),
            ("width", "INTEGER NOT NULL DEFAULT 0"),
            ("height", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if column_name not in attachment_columns:
                conn.execute(
                    f"ALTER TABLE attachments ADD COLUMN {column_name} {column_definition}"
                )


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
