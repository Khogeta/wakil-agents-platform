"""اختبارات أداة تصفّح الويب: البحث، جلب الصفحات، الحماية، والتحذيرات."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from backend.app.tools import ToolInputError
from backend.app.tools import web_browse as web_module
from backend.app.tools.web_browse import (
    WebBrowseArgs,
    WebBrowseTool,
    _perform_http_request,  # noqa: F401 - imported for monkeypatch clarity
    browse_web,
)


def run(coro):
    return asyncio.run(coro)


def _fake_http_result(
    *,
    url: str = "https://example.com/article",
    body: bytes = b"",
    content_type: str = "text/html; charset=utf-8",
    status: int = 200,
    truncated: bool = False,
) -> web_module._HttpResult:
    return web_module._HttpResult(
        status=status,
        url=url,
        content_type=content_type,
        body=body,
        truncated=truncated,
    )


def test_web_browse_catalog_and_risk_warning(client):
    tools = client.get("/api/tools").json()
    web = next(item for item in tools if item["name"] == "web_browse")
    assert web["title_ar"] == "تصفّح الويب"
    assert web["category_ar"] == "ويب"
    assert "HTTP" in web["permission_ar"]
    assert "متوسط" in web["risk_ar"]
    assert "أسرار" in web["risk_ar"]
    assert "action" in web["parameters"]["properties"]
    assert web["requires_approval"] is False

    schema = WebBrowseTool().openai_schema()["function"]
    assert schema["name"] == "web_browse"
    assert "fetch" in schema["description"]
    assert "search" in schema["description"]
    assert "غير موثوق" in schema["description"]


def test_web_browse_args_inference_and_validation():
    by_url = WebBrowseArgs(url="https://example.com/page")
    assert by_url.action == "fetch"
    assert by_url.url == "https://example.com/page"

    by_query_url = WebBrowseArgs(action="fetch", query="https://example.com/other")
    assert by_query_url.action == "fetch"
    assert by_query_url.url == "https://example.com/other"

    search = WebBrowseArgs(action="search", query="أحدث إصدار Ollama", max_results=3)
    assert search.action == "search"
    assert search.max_results == 3

    with pytest.raises(ValidationError):
        WebBrowseArgs(action="search", query="   ")
    with pytest.raises(ValidationError):
        WebBrowseArgs(action="fetch", url=" ")
    with pytest.raises(ValidationError):
        WebBrowseArgs(action="search", query="test", max_results=50)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/api/health",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://0.0.0.0/",
        "file:///C:/Windows/win.ini",
        "ftp://example.com/file",
        "https://example.com:8080/path",
        "http://user:pass@example.com/",
    ],
)
def test_validate_public_url_blocks_local_private_and_unsafe_targets(url: str):
    with pytest.raises(ToolInputError):
        web_module._validate_public_url(url)


def test_validate_public_url_allows_public_literal_ip():
    assert web_module._validate_public_url("https://8.8.8.8/dns") == "https://8.8.8.8/dns"
    assert web_module._validate_public_url("8.8.4.4") == "https://8.8.4.4"


def test_fetch_extracts_html_text_and_truncates(monkeypatch):
    html = """<!doctype html>
    <html><head>
      <title>دليل الشركة — صفحة تجريبية</title>
      <meta name="description" content="وصف مختصر للصفحة">
      <style>.x { color: red; }</style>
      <script>window.secret = "لا يجب أن يظهر";</script>
    </head><body>
      <nav>القائمة الرئيسية</nav>
      <main>
        <h1>مرحباً بكم</h1>
        <p>هذا نص عربي مفيد عن المنتجات والخدمات.</p>
        <p>سطر ثانٍ فيه أرقام 2027 وتفاصيل إضافية.</p>
        <p>""" + ("تفاصيل إضافية طويلة للاختبار " * 40) + """</p>
      </main>
    </body></html>"""
    captured: dict[str, Any] = {}

    def fake_request(url: str, **kwargs: Any) -> web_module._HttpResult:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _fake_http_result(
            url="https://example.com/final",
            body=html.encode("utf-8"),
            content_type="text/html; charset=utf-8",
        )

    monkeypatch.setattr(web_module, "_perform_http_request", fake_request)
    result = run(
        WebBrowseTool().execute(
            {"action": "fetch", "url": "https://example.com/article", "max_chars": 500}
        )
    )
    assert captured["url"] == "https://example.com/article"
    assert result["action"] == "fetch"
    assert result["final_url"] == "https://example.com/final"
    assert result["title"] == "دليل الشركة — صفحة تجريبية"
    assert result["description"] == "وصف مختصر للصفحة"
    assert "مرحباً بكم" in result["content"]
    assert "هذا نص عربي مفيد" in result["content"]
    assert "لا يجب أن يظهر" not in result["content"]
    assert "color: red" not in result["content"]
    assert "القائمة الرئيسية" in result["content"]
    assert result["domain"] == "example.com"
    assert result["status"] == 200
    assert result["truncated"] is True
    assert result["char_count"] > result["returned_chars"]
    assert result["returned_chars"] <= 500
    assert "غير موثوقة" in result["note_ar"]


def test_fetch_rejects_binary_content_type(monkeypatch):
    monkeypatch.setattr(
        web_module,
        "_perform_http_request",
        lambda *args, **kwargs: _fake_http_result(
            body=b"%PDF-1.7 fake", content_type="application/pdf"
        ),
    )
    with pytest.raises(ToolInputError) as exc:
        browse_web(WebBrowseArgs(action="fetch", url="https://example.com/file.pdf"))
    assert "ليس صفحة نصية" in exc.value.message


def test_fetch_rejects_empty_or_unreadable_html(monkeypatch):
    monkeypatch.setattr(
        web_module,
        "_perform_http_request",
        lambda *args, **kwargs: _fake_http_result(
            body=b"<html><head><script>var x=1;</script></head><body></body></html>"
        ),
    )
    with pytest.raises(ToolInputError) as exc:
        browse_web(WebBrowseArgs(action="fetch", url="https://example.com/empty"))
    assert "نص قابل للقراءة" in exc.value.message


def test_search_duckduckgo_parses_and_decodes_redirects(monkeypatch):
    html = """
    <html><body>
      <div class="result">
        <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Follama.com%2Fdownload&amp;rut=abc">تحميل Ollama</a>
        <a class="result__snippet" href="#">صفحة التحميل الرسمية لأداة Ollama.</a>
      </div>
      <div class="result">
        <a class="result__a" href="https://github.com/ollama/ollama">مستودع Ollama على GitHub</a>
        <a class="result__snippet" href="#">المستودع الرسمي للمشروع.</a>
      </div>
    </body></html>"""
    captured: dict[str, Any] = {}

    def fake_request(url: str, **kwargs: Any) -> web_module._HttpResult:
        captured["url"] = url
        captured["headers"] = kwargs.get("headers")
        return _fake_http_result(
            url=url,
            body=html.encode("utf-8"),
            content_type="text/html; charset=utf-8",
        )

    monkeypatch.setattr(web_module, "_resolve_search_provider", lambda: ("duckduckgo", None))
    monkeypatch.setattr(web_module, "_perform_http_request", fake_request)
    result = run(
        WebBrowseTool().execute(
            {"action": "search", "query": "تحميل Ollama", "max_results": 5}
        )
    )
    assert "html.duckduckgo.com/html/" in captured["url"]
    assert "query=" in captured["url"] or "q=" in captured["url"]
    assert result["action"] == "search"
    assert result["provider"] == "duckduckgo"
    assert result["result_count"] == 2
    first = result["results"][0]
    assert first["rank"] == 1
    assert first["url"] == "https://ollama.com/download"
    assert first["title"] == "تحميل Ollama"
    assert first["snippet"] == "صفحة التحميل الرسمية لأداة Ollama."
    assert first["domain"] == "ollama.com"
    assert result["results"][1]["url"] == "https://github.com/ollama/ollama"
    assert "غير دقيقة" in result["note_ar"]


def test_search_provider_selection_uses_available_keys(monkeypatch):
    def fake_settings(**kwargs: Any) -> SimpleNamespace:
        defaults = {
            "web_search_provider": "auto",
            "brave_search_api_key": None,
            "tavily_api_key": None,
            "serper_api_key": None,
        }
        defaults.update(kwargs)
        return SimpleNamespace(**defaults)

    monkeypatch.setattr(web_module, "get_settings", lambda: fake_settings())
    assert web_module._resolve_search_provider() == ("duckduckgo", None)

    monkeypatch.setattr(
        web_module, "get_settings", lambda: fake_settings(tavily_api_key="tvly-test")
    )
    assert web_module._resolve_search_provider() == ("tavily", "tvly-test")

    monkeypatch.setattr(
        web_module,
        "get_settings",
        lambda: fake_settings(brave_search_api_key="brave-key", tavily_api_key="tvly-test"),
    )
    assert web_module._resolve_search_provider() == ("brave", "brave-key")

    monkeypatch.setattr(
        web_module, "get_settings", lambda: fake_settings(web_search_provider="duckduckgo", brave_search_api_key="x")
    )
    assert web_module._resolve_search_provider() == ("duckduckgo", None)

    monkeypatch.setattr(
        web_module, "get_settings", lambda: fake_settings(web_search_provider="serper")
    )
    with pytest.raises(ToolInputError) as exc:
        web_module._resolve_search_provider()
    assert "مفتاحه غير مضبوط" in exc.value.message


def test_search_brave_uses_key_header_without_leaking_it(monkeypatch):
    captured: dict[str, Any] = {}

    def fake_request(url: str, **kwargs: Any) -> web_module._HttpResult:
        captured["url"] = url
        captured["headers"] = kwargs.get("headers")
        return _fake_http_result(
            url=url,
            body=json.dumps(
                {
                    "web": {
                        "results": [
                            {
                                "title": "نتيجة بريف",
                                "url": "https://example.com/result",
                                "description": "وصف النتيجة",
                            }
                        ]
                    }
                },
                ensure_ascii=False,
            ).encode("utf-8"),
            content_type="application/json",
        )

    monkeypatch.setattr(web_module, "_resolve_search_provider", lambda: ("brave", "brv-secret-key"))
    monkeypatch.setattr(web_module, "_perform_http_request", fake_request)
    result = browse_web(WebBrowseArgs(action="search", query="اختبار", max_results=3))
    assert captured["headers"]["X-Subscription-Token"] == "brv-secret-key"
    assert result["provider"] == "brave"
    assert result["results"][0]["title"] == "نتيجة بريف"
    serialized = json.dumps(result, ensure_ascii=False)
    assert "brv-secret-key" not in serialized


def test_search_failure_suggests_fetch_and_empty_results(monkeypatch):
    def fail_request(*args: Any, **kwargs: Any) -> web_module._HttpResult:
        raise ToolInputError("الموقع رفض الطلب.")

    monkeypatch.setattr(web_module, "_resolve_search_provider", lambda: ("duckduckgo", None))
    monkeypatch.setattr(web_module, "_perform_http_request", fail_request)
    with pytest.raises(ToolInputError) as exc:
        browse_web(WebBrowseArgs(action="search", query=" test "))  # type: ignore[arg-type]
    assert "action=fetch" in exc.value.message

    monkeypatch.setattr(
        web_module,
        "_perform_http_request",
        lambda *args, **kwargs: _fake_http_result(body=b"<html><body></body></html>"),
    )
    with pytest.raises(ToolInputError) as empty_exc:
        browse_web(WebBrowseArgs(action="search", query="test query"))
    assert "action=fetch" in empty_exc.value.message


def test_web_browse_compaction_keeps_only_model_fields():
    from backend.app.runtime.graph import _compact_tool_data

    data = {
        "action": "fetch",
        "url": "https://example.com",
        "final_url": "https://example.com/",
        "title": "صفحة",
        "content": "نص الصفحة",
        "truncated": False,
        "note_ar": "تنبيه",
        "saved_to": "C:/secret/path",
        "internal_debug": {"x": 1},
    }
    compact = _compact_tool_data("web_browse", data)
    assert compact["url"] == "https://example.com"
    assert compact["content"] == "نص الصفحة"
    assert compact["note_ar"] == "تنبيه"
    assert "saved_to" not in compact
    assert "internal_debug" not in compact
