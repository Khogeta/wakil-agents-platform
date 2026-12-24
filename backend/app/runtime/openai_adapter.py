"""محوّل المزوّدين المتوافقين مع واجهة OpenAI: استدعاء النموذج مع الأدوات المهيكلة."""
from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

from .pricing import estimate_cost_usd
from .providers import LLMError, LLMResponse, ProviderSpec, ToolCall, resolve_provider
from .token_policy import generation_limit_params


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "\n".join(parts).strip()
    return str(content or "")


def _to_langchain_messages(messages: list[dict[str, Any]]) -> list[Any]:
    converted: list[Any] = []
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            converted.append(SystemMessage(content=msg.get("content", "")))
        elif role == "user":
            converted.append(HumanMessage(content=msg.get("content", "")))
        elif role == "assistant":
            tool_calls = [
                {"name": call["name"], "args": call.get("arguments") or {}, "id": call["id"]}
                for call in msg.get("tool_calls", [])
            ]
            converted.append(AIMessage(content=msg.get("content", "") or "", tool_calls=tool_calls))
        elif role == "tool":
            converted.append(
                ToolMessage(
                    content=msg.get("content", ""),
                    tool_call_id=msg.get("tool_call_id", ""),
                    name=msg.get("name"),
                )
            )
    return converted


def _usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage_metadata", None) or {}
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    if input_tokens is None or output_tokens is None:
        raw = (getattr(response, "response_metadata", None) or {}).get("token_usage") or {}
        input_tokens = raw.get("prompt_tokens", 0)
        output_tokens = raw.get("completion_tokens", 0)
    return int(input_tokens or 0), int(output_tokens or 0)


def _friendly_error(exc: Exception, provider_title: str) -> LLMError:
    text = str(exc)
    lowered = text.lower()
    if any(key in lowered for key in ("401", "invalid_api_key", "incorrect api key", "unauthorized", "authentication")):
        return LLMError(f"رفض مزوّد «{provider_title}» المفتاح. تحقق من صحة مفتاح الواجهة البرمجية (API Key).")
    if any(key in lowered for key in ("402", "requires more credits", "can only afford", "insufficient credits")):
        return LLMError(
            f"رصيد «{provider_title}» لا يغطي هذا الطلب رغم تقييد رموز الإخراج تلقائياً. "
            "قلّل حجم المهمة أو استخدم نموذجاً أرخص أو راجع رصيد الحساب."
        )
    if any(key in lowered for key in ("429", "rate limit", "rate_limit", "quota", "insufficient")):
        return LLMError(f"المزوّد «{provider_title}» رفض الطلب بسبب تجاوز الحد أو نفاد الرصيد. حاول لاحقاً أو تحقق من خطتك.")
    if any(key in lowered for key in ("timeout", "timed out")):
        return LLMError(f"انتهت مهلة الاتصال بمزوّد «{provider_title}». حاول مرة أخرى.")
    if any(key in lowered for key in ("connection", "connect", "network", "dns", "resolve", "refused")):
        return LLMError(f"تعذّر الاتصال بخدمة «{provider_title}». تحقق من الاتصال بالإنترنت أو من عنوان الخدمة.")
    if any(key in lowered for key in ("404", "model_not_found", "does not exist", "not found")):
        return LLMError(f"النموذج المطلوب غير متاح لدى «{provider_title}». تحقق من اسم النموذج أو صلاحية الحساب.")
    if "context" in lowered and ("length" in lowered or "token" in lowered):
        return LLMError("المهمة أطول من سعة سياق النموذج. اختصر المهمة أو قلّل نافذة الذاكرة.")
    first_line = text.strip().splitlines()[0][:240] if text.strip() else "خطأ غير معروف"
    return LLMError(f"فشل استدعاء النموذج لدى «{provider_title}»: {first_line}")


class OpenAICompatibleAdapter:
    """يستخدم ChatOpenAI مع عنوان أساسي مخصص ليدعم OpenAI وغيرها من المزوّدين المتوافقين."""

    def __init__(self, spec: ProviderSpec, model: str) -> None:
        self.spec = spec
        self.model = model
        self._client: ChatOpenAI | None = None

    def _build_client(self) -> ChatOpenAI:
        if self._client is not None:
            return self._client
        resolved = resolve_provider(self.spec)
        api_key = resolved.api_key
        if self.spec.requires_key and not api_key:
            raise LLMError(
                f"مزوّد «{self.spec.title_ar}» غير مهيأ. "
                f"{self.spec.key_hint_ar or 'أضف مفتاح الواجهة البرمجية من صفحة «المزوّدون».'}"
            )
        if self.spec.id == "ollama":
            api_key = api_key or "ollama"
        base_url = resolved.base_url or self.spec.base_url
        _, limit_params = generation_limit_params(self.spec.id, self.model)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "api_key": api_key,
            "temperature": 0.2,
            "timeout": 60,
            "max_retries": 1,
            **limit_params,
        }
        if base_url:
            kwargs["base_url"] = base_url
        self._client = ChatOpenAI(**kwargs)
        return self._client

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        client = self._build_client()
        lc_messages = _to_langchain_messages(messages)
        runnable: Any = client.bind_tools(tools) if tools else client
        try:
            response = await runnable.ainvoke(lc_messages)
        except LLMError:
            raise
        except Exception as exc:  # أخطاء الشبكة والمزوّد تُترجم إلى رسائل عربية
            raise _friendly_error(exc, self.spec.title_ar) from exc

        input_tokens, output_tokens = _usage(response)
        tool_calls: list[ToolCall] = []
        for raw_call in getattr(response, "tool_calls", None) or []:
            args = raw_call.get("args")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"__raw_arguments__": args}
            tool_calls.append(
                ToolCall(
                    id=str(raw_call.get("id") or f"call_{len(tool_calls) + 1}"),
                    name=str(raw_call.get("name") or ""),
                    arguments=args if isinstance(args, dict) else {},
                )
            )
        content = _content_to_text(getattr(response, "content", ""))
        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=estimate_cost_usd(self.spec.id, self.model, input_tokens, output_tokens),
            model_used=self.model,
        )
