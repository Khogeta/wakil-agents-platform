"""محوّل المزوّدين المتوافقين مع واجهة OpenAI: استدعاء النموذج مع الأدوات المهيكلة."""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

from ..config import get_settings
from .pricing import estimate_cost_usd
from .providers import LLMError, LLMResponse, ProviderSpec, ToolCall, resolve_provider
from .token_policy import generation_limit_params

# OpenRouter يخبرنا في خطأ 402 بأقصى عدد رموز إخراج يغطيه الرصيد المتبقي.
_AFFORDABLE_OUTPUT_RE = re.compile(r"can only afford\s+([\d,]+)", re.IGNORECASE)


def _affordable_output_tokens(exc: Exception) -> int | None:
    match = _AFFORDABLE_OUTPUT_RE.search(str(exc))
    if not match:
        return None
    try:
        value = int(match.group(1).replace(",", ""))
    except ValueError:
        return None
    return value if value > 0 else None


def _finish_reason(response: Any) -> str:
    metadata = getattr(response, "response_metadata", None) or {}
    reason = metadata.get("finish_reason")
    if not reason:
        additional = getattr(response, "additional_kwargs", None) or {}
        reason = additional.get("finish_reason")
    return str(reason or "")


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


def _user_content(msg: dict[str, Any]) -> str | list[dict[str, Any]]:
    text = str(msg.get("content", "") or "")
    images = msg.get("images") or []
    if not images:
        return text
    from ..attachments import get_attachment_image_base64

    blocks: list[dict[str, Any]] = []
    if text:
        blocks.append({"type": "text", "text": text})
    for image in images:
        image_id = str((image or {}).get("id") or "")
        loaded = get_attachment_image_base64(image_id) if image_id else None
        if loaded is None:
            raise LLMError(
                "تعذّر العثور على إحدى الصور المرفقة. ربما حُذفت قبل إرسال الطلب؛ "
                "أعد رفع الصورة ثم حاول مرة أخرى."
            )
        mime_type, encoded = loaded
        blocks.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
            }
        )
    return blocks


def _to_langchain_messages(messages: list[dict[str, Any]]) -> list[Any]:
    converted: list[Any] = []
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            converted.append(SystemMessage(content=msg.get("content", "")))
        elif role == "user":
            converted.append(HumanMessage(content=_user_content(msg)))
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


def _friendly_error(
    exc: Exception,
    provider_title: str,
    *,
    timeout_seconds: int = 0,
    is_local: bool = False,
) -> LLMError:
    text = str(exc)
    lowered = text.lower()
    if any(key in lowered for key in ("401", "invalid_api_key", "incorrect api key", "unauthorized", "authentication")):
        return LLMError(f"رفض مزوّد «{provider_title}» المفتاح. تحقق من صحة مفتاح الواجهة البرمجية (API Key).")
    if any(key in lowered for key in ("402", "requires more credits", "can only afford", "insufficient credits")):
        return LLMError(
            f"رصيد «{provider_title}» لا يغطي هذا الطلب. "
            "خفّض سقف رموز الإخراج من إعدادات الوكيل، أو قلّل حجم المهمة، أو استخدم نموذجاً أرخص، أو راجع رصيد الحساب."
        )
    if any(key in lowered for key in ("429", "rate limit", "rate_limit", "quota", "insufficient")):
        return LLMError(f"المزوّد «{provider_title}» رفض الطلب بسبب تجاوز الحد أو نفاد الرصيد. حاول لاحقاً أو تحقق من خطتك.")
    if any(key in lowered for key in ("overloaded", "529", "service unavailable", "503")):
        return LLMError(f"مزوّد «{provider_title}» مشغول حالياً ولم يتمكن من إكمال الطلب. حاول مرة أخرى بعد قليل.")
    if any(key in lowered for key in ("timeout", "timed out")):
        if is_local:
            waited = f" بعد {timeout_seconds} ثانية" if timeout_seconds else ""
            return LLMError(
                f"انتهت مهلة انتظار رد مزوّد «{provider_title}»{waited}. "
                "قد تستغرق النماذج المحلية وقتاً أطول على الأجهزة المحدودة؛ أعد المحاولة "
                "أو ارفع المهلة عبر المتغير WAKIL_LOCAL_LLM_TIMEOUT_SECONDS."
            )
        return LLMError(f"انتهت مهلة الاتصال بمزوّد «{provider_title}». حاول مرة أخرى.")
    if any(key in lowered for key in ("connection", "connect", "network", "dns", "resolve", "refused")):
        return LLMError(f"تعذّر الاتصال بخدمة «{provider_title}». تحقق من الاتصال بالإنترنت أو من عنوان الخدمة.")
    if any(key in lowered for key in ("404", "model_not_found", "does not exist", "not found")):
        return LLMError(f"النموذج المطلوب غير متاح لدى «{provider_title}». تحقق من اسم النموذج أو صلاحية الحساب.")
    if any(token in lowered for token in ("image_url", "vision", "multimodal", "image input")) and any(
        token in lowered
        for token in (
            "not support",
            "unsupported",
            "does not support",
            "only supported",
            "not allowed",
            "unknown variant",
            "invalid content",
            "cannot process",
        )
    ):
        return LLMError(
            f"تعذّر على النموذج المختار لدى «{provider_title}» معالجة الصورة المرفقة. "
            "قد لا يدعم هذا النموذج تحليل الصور (الرؤية) أو أن الصورة غير مقبولة لديه. "
            "اختر نموذجاً يدعم الرؤية (Vision) مثل نماذج GPT أو Gemini أو Claude المتاحة عبر مزوّد يدعم الصور، ثم أعد الإرسال."
        )
    if "context" in lowered and ("length" in lowered or "token" in lowered):
        return LLMError("المهمة أطول من سعة سياق النموذج. اختصر المهمة أو قلّل نافذة الذاكرة.")
    first_line = text.strip().splitlines()[0][:240] if text.strip() else "خطأ غير معروف"
    return LLMError(f"فشل استدعاء النموذج لدى «{provider_title}»: {first_line}")


class OpenAICompatibleAdapter:
    """يستخدم ChatOpenAI مع عنوان أساسي مخصص ليدعم OpenAI وغيرها من المزوّدين المتوافقين."""

    def __init__(self, spec: ProviderSpec, model: str, max_output_tokens: int = 0) -> None:
        self.spec = spec
        self.model = model
        self.requested_output_limit = max(0, int(max_output_tokens or 0))
        self.effective_output_limit = 0
        self.request_timeout = 0
        self._client: ChatOpenAI | None = None

    def _create_client(self, requested_limit: int) -> tuple[ChatOpenAI, int]:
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
        effective_limit, limit_params = generation_limit_params(
            self.spec.id,
            self.model,
            requested_limit,
        )
        settings = get_settings()
        if self.spec.is_local:
            # النماذج المحلية قد تستغرق دقائق على أجهزة محدودة؛ نمنحها مهلة طويلة
            # ونلغي إعادة المحاولة التلقائية حتى لا يتكرر التوليد البطيء مرتين.
            timeout_seconds = settings.local_llm_timeout_seconds
            max_retries = 0
        else:
            timeout_seconds = settings.llm_timeout_seconds
            max_retries = 1
        self.request_timeout = timeout_seconds
        kwargs: dict[str, Any] = {
            "model": self.model,
            "api_key": api_key,
            "temperature": 0.2,
            "timeout": timeout_seconds,
            "max_retries": max_retries,
            **limit_params,
        }
        if base_url:
            kwargs["base_url"] = base_url
        self.effective_output_limit = effective_limit
        return ChatOpenAI(**kwargs), effective_limit

    def _build_client(self) -> ChatOpenAI:
        if self._client is not None:
            return self._client
        self._client, _ = self._create_client(self.requested_output_limit)
        return self._client

    async def _invoke(
        self,
        client: ChatOpenAI,
        messages: list[Any],
        tools: list[dict[str, Any]],
    ) -> Any:
        runnable: Any = client.bind_tools(tools) if tools else client
        return await runnable.ainvoke(messages)

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        client = self._build_client()
        lc_messages = _to_langchain_messages(messages)
        cap_adjusted = False
        try:
            response = await self._invoke(client, lc_messages, tools)
        except LLMError:
            raise
        except Exception as exc:  # أخطاء الشبكة والمزوّد تُترجم إلى رسائل عربية
            affordable = _affordable_output_tokens(exc)
            current_limit = self.effective_output_limit
            if affordable is not None and 0 < affordable < current_limit:
                # OpenRouter يحجز رصيداً بقيمة max_tokens كاملة قبل التوليد؛
                # إن تجاوز السقف الرصيد نعيد المحاولة بسقف يغطيه الرصيد بدل الرفض.
                try:
                    self._client, _ = self._create_client(affordable)
                    cap_adjusted = True
                    response = await self._invoke(self._client, lc_messages, tools)
                except LLMError:
                    raise
                except Exception as retry_exc:
                    raise _friendly_error(
                        retry_exc,
                        self.spec.title_ar,
                        timeout_seconds=self.request_timeout,
                        is_local=self.spec.is_local,
                    ) from retry_exc
            else:
                raise _friendly_error(
                    exc,
                    self.spec.title_ar,
                    timeout_seconds=self.request_timeout,
                    is_local=self.spec.is_local,
                ) from exc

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
            finish_reason=_finish_reason(response),
            max_output_tokens=self.effective_output_limit,
            cap_adjusted=cap_adjusted,
        )
