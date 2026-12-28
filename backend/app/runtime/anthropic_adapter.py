"""محوّل مزوّد Anthropic Claude عبر Anthropic Messages API الرسمية."""
from __future__ import annotations

import json
from typing import Any

import httpx

from ..config import get_settings
from .openai_adapter import _friendly_error
from .pricing import estimate_cost_usd
from .providers import (
    ANTHROPIC_VERSION,
    LLMError,
    LLMResponse,
    ProviderSpec,
    ToolCall,
    resolve_provider,
)
from .token_policy import output_token_limit

_DEFAULT_MAX_TOKENS = 4096


def _merge_message(
    converted: list[dict[str, Any]],
    role: str,
    blocks: list[dict[str, Any]],
) -> None:
    """يضيف رسالة للمحادثة ويدمج الرسائل المتتالية من الدور نفسه.

    Anthropic يتطلب أن تأتي نتائج الأدوات (tool_result) ضمن رسالة مستخدم واحدة
    بعد رسالة المساعد التي طلبت الأدوات، لذا ندمج الأدوار المتتالية المتطابقة.
    """
    if not blocks:
        return
    if converted and converted[-1]["role"] == role:
        converted[-1]["content"].extend(blocks)
        return
    converted.append({"role": role, "content": list(blocks)})


def _user_blocks(msg: dict[str, Any]) -> list[dict[str, Any]]:
    text = str(msg.get("content", "") or "")
    images = msg.get("images") or []
    blocks: list[dict[str, Any]] = []
    if text:
        blocks.append({"type": "text", "text": text})
    if images:
        from ..attachments import get_attachment_image_base64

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
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": mime_type,
                        "data": encoded,
                    },
                }
            )
    if not blocks:
        blocks.append({"type": "text", "text": ""})
    return blocks


def _assistant_blocks(msg: dict[str, Any]) -> list[dict[str, Any]]:
    content = str(msg.get("content", "") or "")
    blocks: list[dict[str, Any]] = []
    if content.strip():
        blocks.append({"type": "text", "text": content})
    for index, call in enumerate(msg.get("tool_calls") or []):
        if not isinstance(call, dict):
            continue
        arguments = call.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        blocks.append(
            {
                "type": "tool_use",
                "id": str(call.get("id") or f"toolu_{index + 1}"),
                "name": str(call.get("name") or ""),
                "input": arguments,
            }
        )
    if not blocks:
        blocks.append({"type": "text", "text": content})
    return blocks


def _tool_blocks(msg: dict[str, Any]) -> list[dict[str, Any]]:
    content = str(msg.get("content", "") or "")
    is_error = False
    try:
        parsed = json.loads(content)
    except (TypeError, ValueError):
        parsed = None
    if isinstance(parsed, dict) and parsed.get("ok") is False:
        is_error = True
    block: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": str(msg.get("tool_call_id") or ""),
        "content": content,
    }
    if is_error:
        block["is_error"] = True
    return [block]


def convert_messages(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """يحوّل رسائل المحرّك الداخلية إلى صيغة Anthropic Messages API."""
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            text = str(msg.get("content", "") or "")
            if text:
                system_parts.append(text)
        elif role == "user":
            _merge_message(converted, "user", _user_blocks(msg))
        elif role == "assistant":
            _merge_message(converted, "assistant", _assistant_blocks(msg))
        elif role == "tool":
            _merge_message(converted, "user", _tool_blocks(msg))
    return "\n\n".join(system_parts), converted


def convert_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """يحوّل مخططات الأدوات من صيغة OpenAI إلى صيغة Anthropic."""
    converted: list[dict[str, Any]] = []
    for raw_tool in tools or []:
        if not isinstance(raw_tool, dict):
            continue
        function = raw_tool.get("function")
        if not isinstance(function, dict):
            function = raw_tool
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        schema = function.get("parameters")
        if not isinstance(schema, dict):
            schema = {"type": "object", "properties": {}}
        converted.append(
            {
                "name": name,
                "description": str(function.get("description") or ""),
                "input_schema": schema,
            }
        )
    return converted


def _error_text(response: Any) -> str:
    try:
        payload = response.json()
    except Exception:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            parts = [str(error.get("type") or ""), str(error.get("message") or "")]
            text = " ".join(part for part in parts if part).strip()
            if text:
                return text
        if isinstance(error, str) and error.strip():
            return error.strip()
        message = payload.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    text = str(getattr(response, "text", "") or "")
    return text.strip()[:300]


class AnthropicAdapter:
    """يتواصل مباشرة مع Anthropic Messages API دون مكتبة إضافية."""

    def __init__(self, spec: ProviderSpec, model: str, max_output_tokens: int = 0) -> None:
        self.spec = spec
        self.model = model
        self.requested_output_limit = max(0, int(max_output_tokens or 0))
        self.effective_output_limit = 0

    def _base_url(self) -> str:
        resolved = resolve_provider(self.spec)
        return (resolved.base_url or self.spec.base_url or "https://api.anthropic.com/v1").rstrip(
            "/"
        )

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
        resolved = resolve_provider(self.spec)
        api_key = resolved.api_key
        if self.spec.requires_key and not api_key:
            raise LLMError(
                f"مزوّد «{self.spec.title_ar}» غير مهيأ. "
                f"{self.spec.key_hint_ar or 'أضف مفتاح الواجهة البرمجية من صفحة «المزوّدون».'}"
            )

        limit = output_token_limit(self.spec.id, self.model, self.requested_output_limit)
        if limit <= 0:
            limit = _DEFAULT_MAX_TOKENS
        self.effective_output_limit = limit
        system_prompt, converted_messages = convert_messages(messages)
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": limit,
            "temperature": 0.2,
            "messages": converted_messages,
        }
        if system_prompt:
            body["system"] = system_prompt
        converted_tools = convert_tools(tools)
        if converted_tools:
            body["tools"] = converted_tools

        headers = {
            "x-api-key": str(api_key or ""),
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
            "accept": "application/json",
        }
        timeout_seconds = get_settings().llm_timeout_seconds
        url = f"{self._base_url()}/messages"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds)) as client:
                response = await client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise LLMError(f"انتهت مهلة الاتصال بمزوّد «{self.spec.title_ar}». حاول مرة أخرى.") from exc
        except httpx.HTTPError as exc:
            raise LLMError(
                f"تعذّر الاتصال بخدمة «{self.spec.title_ar}». تحقق من الاتصال بالإنترنت أو من عنوان الخدمة."
            ) from exc

        if response.status_code >= 400:
            detail = _error_text(response)
            raise _friendly_error(
                RuntimeError(f"{response.status_code} {detail}"),
                self.spec.title_ar,
                timeout_seconds=timeout_seconds,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise LLMError(
                f"أعاد مزوّد «{self.spec.title_ar}» استجابة غير صالحة. حاول مرة أخرى."
            ) from exc
        if not isinstance(payload, dict):
            raise LLMError(
                f"أعاد مزوّد «{self.spec.title_ar}» استجابة غير متوقعة. حاول مرة أخرى."
            )

        content_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in payload.get("content") or []:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "text":
                text = str(block.get("text") or "")
                if text:
                    content_parts.append(text)
            elif block_type == "tool_use":
                raw_input = block.get("input")
                tool_calls.append(
                    ToolCall(
                        id=str(block.get("id") or f"toolu_{len(tool_calls) + 1}"),
                        name=str(block.get("name") or ""),
                        arguments=raw_input if isinstance(raw_input, dict) else {},
                    )
                )

        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        content = "\n".join(content_parts).strip()
        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=estimate_cost_usd(self.spec.id, self.model, input_tokens, output_tokens),
            model_used=str(payload.get("model") or self.model),
            finish_reason=str(payload.get("stop_reason") or ""),
            max_output_tokens=self.effective_output_limit,
        )
