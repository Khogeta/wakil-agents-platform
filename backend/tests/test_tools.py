"""اختبارات الأدوات: الصحة الوظيفية وضوابط الأمان."""
from __future__ import annotations

import asyncio

import pytest

from backend.app.business_data import ensure_business_db
from backend.app.tools import ToolInputError, get_registry
from backend.app.tools.calculator import CalculatorTool
from backend.app.tools.database_lookup import DatabaseLookupTool
from backend.app.tools.file_reader import FileReaderTool


def run(coro):
    return asyncio.run(coro)


# ------------------------------ السجل ------------------------------


def test_registry_contains_builtin_tools():
    registry = get_registry()
    assert registry.names() == [
        "calculator",
        "database_lookup",
        "file_reader",
        "file_create",
        "file_edit",
        "document_search",
        "screen_capture",
        "web_browse",
    ]
    catalog = registry.catalog()
    assert [item["name"] for item in catalog] == [
        "calculator",
        "database_lookup",
        "file_reader",
        "file_create",
        "file_edit",
        "document_search",
        "screen_capture",
        "web_browse",
    ]
    for item in catalog:
        assert item["title_ar"]
        assert item["description_ar"]
        assert item["permission_ar"]
        assert item["parameters"]["type"] == "object"


def test_registry_ignores_unknown_tool_names_when_resolving():
    registry = get_registry()
    resolved = registry.resolve(["file_reader", "made_up_tool", "calculator"])
    assert [tool.name for tool in resolved] == ["file_reader", "calculator"]
    assert registry.openai_schemas(["calculator"])[0]["function"]["name"] == "calculator"


# ------------------------------ الآلة الحاسبة ------------------------------


def test_database_tool_schema_mentions_tables_once():
    from backend.app.tools import get_registry

    schema = get_registry().openai_schemas(["database_lookup"])[0]["function"]
    query_description = schema["parameters"]["properties"]["query"]["description"]
    assert "الجداول المتاحة" in schema["description"]
    assert "الجداول المتاحة" not in query_description
    assert "SELECT" in query_description


def test_tool_results_are_compacted_before_model_context():
    from backend.app.runtime.graph import _compact_tool_data

    database = {
        "columns": ["month", "revenue"],
        "rows": [{"month": "2025-01", "revenue": 100}],
        "row_count": 1,
        "truncated": False,
        "query_executed": "SELECT month, revenue FROM sales",
        "note_ar": "نتيجة قراءة فعلية",
    }
    assert _compact_tool_data("database_lookup", database) == {
        "columns": ["month", "revenue"],
        "rows": [{"month": "2025-01", "revenue": 100}],
        "row_count": 1,
        "truncated": False,
    }

    file_data = {
        "file": "hr_policy.md",
        "title": "سياسة الموارد البشرية",
        "content": "نص الملف",
        "char_count": 8,
        "returned_chars": 8,
        "truncated": False,
        "source_ar": "ملف المعرفة: hr_policy.md",
        "note_ar": "قراءة فقط",
    }
    assert _compact_tool_data("file_reader", file_data) == {
        "file": "hr_policy.md",
        "title": "سياسة الموارد البشرية",
        "content": "نص الملف",
        "truncated": False,
    }

    calculator = {
        "expression": "2400 * 15%",
        "normalized_expression": "(2400 * 15/100)",
        "result": 360,
        "note_ar": "تم الحساب محلياً",
    }
    assert _compact_tool_data("calculator", calculator) == {
        "expression": "2400 * 15%",
        "result": 360,
    }

    file_create = {
        "file": "notes.md",
        "action": "created",
        "char_count": 12,
        "bytes_written": 12,
        "sensitive": False,
        "source_ar": "ملف المعرفة: notes.md",
        "note_ar": "ملاحظة",
    }
    assert _compact_tool_data("file_create", file_create) == {
        "file": "notes.md",
        "action": "created",
        "char_count": 12,
        "bytes_written": 12,
        "sensitive": False,
    }

    file_edit = {
        "file": "notes.md",
        "action": "edited",
        "replacements": 1,
        "char_count": 12,
        "changed": True,
        "backup_created": True,
        "sensitive": False,
        "source_ar": "ملف المعرفة: notes.md",
        "note_ar": "ملاحظة",
    }
    assert _compact_tool_data("file_edit", file_edit) == {
        "file": "notes.md",
        "action": "edited",
        "replacements": 1,
        "char_count": 12,
        "changed": True,
        "backup_created": True,
        "sensitive": False,
    }

    document_search = {
        "query": "سياسة الإجازات",
        "result_count": 1,
        "results": [
            {
                "citation": "[1]",
                "document": "hr.pdf",
                "title": "سياسة الموارد البشرية",
                "content": "الإجازة السنوية 21 يوماً",
                "score": 0.82,
            }
        ],
        "notice": "",
        "note_ar": "ملاحظة لا تُرسل للنموذج",
    }
    assert _compact_tool_data("document_search", document_search) == {
        "query": "سياسة الإجازات",
        "result_count": 1,
        "results": document_search["results"],
        "notice": "",
    }
    assert _compact_tool_data("unknown", {"ok": True}) == {"ok": True}


def test_calculator_compound_expression():
    result = run(CalculatorTool().execute({"expression": "(1250 * 0.15) + 200"}))
    assert result["result"] == 387.5


def test_calculator_percentage_and_arabic_digits():
    tool = CalculatorTool()
    assert run(tool.execute({"expression": "2400 * 15%"}))["result"] == 360
    assert run(tool.execute({"expression": "٢٤٠٠ × ١٥٪"}))["result"] == 360
    assert run(tool.execute({"expression": "sqrt(81) + round(2.6) + max(1, 5)"}))["result"] == 17


def test_calculator_handles_thousands_separators_without_breaking_functions():
    tool = CalculatorTool()
    assert run(tool.execute({"expression": "2,400 * 15%"}))["result"] == 360
    assert run(tool.execute({"expression": "(2,400 + 1,600) * 0.1"}))["result"] == 400
    assert run(tool.execute({"expression": "1,234.56 + 0.44"}))["result"] == 1235
    # الفاصلة داخل استدعاء الدالة تبقى فاصلة وسائط
    assert run(tool.execute({"expression": "max(1, 5) + min(10, 20)"}))["result"] == 15
    assert run(tool.execute({"expression": "max(1,500)"}))["result"] == 500
    assert run(tool.execute({"expression": "round(max(1, 5) / 2.6)"}))["result"] == 2


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('echo hacked')",
        "open('secret.txt')",
        "(1).__class__.__bases__",
        "eval('2+2')",
        "9 ** 9999",
        "1 / 0",
        "2 + 2; print(1)",
        "lambda: 1",
    ],
)
def test_calculator_rejects_unsafe_or_invalid_expressions(expression: str):
    tool = CalculatorTool()
    with pytest.raises(ToolInputError):
        run(tool.execute({"expression": expression}))


def test_calculator_validates_argument_model():
    tool = CalculatorTool()
    with pytest.raises(ToolInputError):
        run(tool.execute({"expression": ""}))
    with pytest.raises(ToolInputError):
        run(tool.execute({"wrong": "1+1"}))
    with pytest.raises(ToolInputError):
        run(tool.execute("not a dict"))  # type: ignore[arg-type]


# ------------------------------ قاعدة البيانات ------------------------------


def test_database_lookup_reads_sales_totals(isolated_env):
    ensure_business_db()
    tool = DatabaseLookupTool()
    result = run(
        tool.execute(
            {
                "query": (
                    "SELECT SUM(revenue) AS total_revenue, SUM(units) AS total_units, "
                    "COUNT(DISTINCT month) AS months, COUNT(*) AS sales_rows FROM sales"
                ),
                "limit": 5,
            }
        )
    )
    row = result["rows"][0]
    assert row["total_revenue"] == 2864000
    assert row["total_units"] == 6360
    assert row["months"] == 12
    # جدول المبيعات يحوي 12 شهراً × 3 مناطق × 3 منتجات = 108 صفوف تفصيلية
    assert row["sales_rows"] == 108
    assert result["row_count"] == 1
    assert result["truncated"] is False


def test_database_lookup_supports_cte_and_limit(isolated_env):
    ensure_business_db()
    tool = DatabaseLookupTool()
    result = run(
        tool.execute(
            {
                "query": (
                    "WITH top_months AS (SELECT month_name, revenue FROM sales ORDER BY revenue DESC) "
                    "SELECT month_name, revenue FROM top_months"
                ),
                "limit": 3,
            }
        )
    )
    assert result["row_count"] == 3
    assert result["truncated"] is True
    assert result["rows"][0]["month_name"] == "ديسمبر"


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM sales",
        "UPDATE sales SET revenue = 0",
        "INSERT INTO sales(month) VALUES (13)",
        "DROP TABLE sales",
        "SELECT * FROM sales; DROP TABLE sales",
        "SELECT * FROM sales -- comment",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM agents",
        "SELECT * FROM sqlite_temp_master",
        "PRAGMA table_info(sales)",
        "ATTACH DATABASE 'x.db' AS x",
        "SELECT name FROM pragma_table_info('agents')",
        "WITH x AS (SELECT 1) SELECT * FROM sqlite_master",
    ],
)
def test_database_lookup_rejects_forbidden_queries(isolated_env, query: str):
    ensure_business_db()
    tool = DatabaseLookupTool()
    with pytest.raises(ToolInputError):
        run(tool.execute({"query": query}))


def test_database_lookup_does_not_modify_data_after_attack_attempts(isolated_env):
    ensure_business_db()
    tool = DatabaseLookupTool()
    for query in ("DELETE FROM sales", "DROP TABLE customers", "UPDATE employees SET salary = 1"):
        with pytest.raises(ToolInputError):
            run(tool.execute({"query": query}))
    result = run(tool.execute({"query": "SELECT COUNT(*) AS n FROM sales"}))
    assert result["rows"][0]["n"] == 108


def test_database_lookup_respects_limit_bounds(isolated_env):
    ensure_business_db()
    tool = DatabaseLookupTool()
    with pytest.raises(ToolInputError):
        run(tool.execute({"query": "SELECT * FROM sales", "limit": 500}))
    with pytest.raises(ToolInputError):
        run(tool.execute({"query": "SELECT * FROM sales", "limit": 0}))


def test_database_lookup_reports_clear_error_for_unknown_column(isolated_env):
    ensure_business_db()
    tool = DatabaseLookupTool()
    with pytest.raises(ToolInputError) as excinfo:
        run(tool.execute({"query": "SELECT not_a_column FROM sales"}))
    assert "تعذّر تنفيذ الاستعلام" in excinfo.value.message


# ------------------------------ قارئ الملفات ------------------------------


def test_file_reader_reads_allowed_markdown(isolated_env):
    tool = FileReaderTool()
    result = run(tool.execute({"path": "hr_policy.md", "max_chars": 4000}))
    assert result["file"] == "hr_policy.md"
    assert "سياسة الموارد البشرية" in result["title"]
    assert "21" in result["content"]
    assert result["returned_chars"] <= 4000
    assert result["truncated"] is (result["char_count"] > 4000)


def test_file_reader_truncates_long_content(isolated_env):
    tool = FileReaderTool()
    result = run(tool.execute({"path": "sales_report_2025.md", "max_chars": 300}))
    assert result["truncated"] is True
    assert result["returned_chars"] == 300
    assert result["char_count"] > 300


@pytest.mark.parametrize(
    "path",
    [
        "../wakil.db",
        "..\\wakil.db",
        "../../.env",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "sub/../../secret.md",
        "notes.exe",
        "missing_file.md",
    ],
)
def test_file_reader_blocks_traversal_and_unsupported_files(isolated_env, path: str):
    tool = FileReaderTool()
    with pytest.raises(ToolInputError):
        run(tool.execute({"path": path}))


def test_file_reader_validates_max_chars(isolated_env):
    tool = FileReaderTool()
    with pytest.raises(ToolInputError):
        run(tool.execute({"path": "hr_policy.md", "max_chars": 10}))
    with pytest.raises(ToolInputError):
        run(tool.execute({"path": "hr_policy.md", "max_chars": 999999}))
