"""اختبارات أداة التقاط الشاشة: الحفظ بملفات مستقلة، الإرفاق البصري، والوضع التجريبي."""
from __future__ import annotations

import asyncio
import base64
import json
import struct
import sys
import zlib
from typing import Any

import pytest

from backend.app.tools import ToolInputError
from backend.app.tools import screen_capture as screen_module
from backend.app.tools.screen_capture import (
    ScreenCaptureArgs,
    ScreenCaptureTool,
    bgra_to_rgb_png,
)


def run(coro):
    return asyncio.run(coro)


def make_agent_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "وكيل الشاشة",
        "description": "وكيل يلتقط الشاشة ويحللها.",
        "instructions": "أنت وكيل عربي دقيق تستخدم أداة التقاط الشاشة عند الحاجة لرؤية ما يظهر للمستخدم.",
        "provider": "demo",
        "model": "demo-agent",
        "tools": ["screen_capture"],
        "skills": [],
        "max_steps": 4,
        "max_output_tokens": 0,
        "memory_enabled": False,
        "memory_window": 0,
        "color": "sky",
        "icon": "bot",
    }
    payload.update(overrides)
    return payload


def _fake_png() -> bytes:
    # بكسلات 2×1: أحمر ثم أخضر (BGRA) لاختبار المحوّل وباني PNG.
    return bgra_to_rgb_png(
        2,
        1,
        bytes([0, 0, 255, 255, 0, 255, 0, 255]),
    )


def _png_rgb_pixels(png: bytes) -> tuple[int, int, bytes]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    position = 8
    width = height = 0
    idat = bytearray()
    while position < len(png):
        length = struct.unpack(">I", png[position : position + 4])[0]
        tag = png[position + 4 : position + 8]
        data = png[position + 8 : position + 8 + length]
        position += 12 + length
        if tag == b"IHDR":
            width, height = struct.unpack(">II", data[:8])
        elif tag == b"IDAT":
            idat.extend(data)
    return width, height, zlib.decompress(bytes(idat))


def test_screen_capture_png_encoder_roundtrip():
    png = _fake_png()
    width, height, raw = _png_rgb_pixels(png)
    assert (width, height) == (2, 1)
    # صف واحد بمرشّح 0 ثم أحمر (255,0,0) ثم أخضر (0,255,0).
    assert raw == b"\x00" + bytes([255, 0, 0]) + bytes([0, 255, 0])
    with pytest.raises(ToolInputError):
        bgra_to_rgb_png(2, 2, b"\x00" * 4)


def test_screen_capture_tool_saves_unique_files_and_attachments(client, monkeypatch):
    png = _fake_png()
    calls: list[Any] = []

    def fake_capture(monitor="primary"):
        calls.append(monitor)
        if str(monitor) == "all":
            return png, 2, 1, "جميع الشاشات"
        return png, 2, 1, "الشاشة الرئيسية"

    monkeypatch.setattr(screen_module, "capture_screen_png", fake_capture)
    from backend.app.attachments import get_attachment_image_base64
    from backend.app.config import get_settings

    tool = ScreenCaptureTool()
    first = run(tool.run(ScreenCaptureArgs(monitor="primary", label="Game Move 1")))
    second = run(tool.run(ScreenCaptureArgs(monitor="all", label="Game Move 2")))
    assert calls == ["primary", "all"]
    assert first["image_id"].startswith("att_")
    assert second["image_id"].startswith("att_")
    assert first["image_id"] != second["image_id"]
    assert first["filename"] != second["filename"]
    assert "game_move_1" in first["filename"]
    assert "game_move_2" in second["filename"]
    assert first["width"] == 2 and first["height"] == 1
    assert first["mime_type"] == "image/png"
    assert first["monitor"] == "الشاشة الرئيسية"
    assert second["monitor"] == "جميع الشاشات"
    assert first["file"] == f"screenshots/{first['filename']}"
    assert first["size_bytes"] == len(png)

    settings = get_settings()
    first_path = settings.screenshots_dir / first["filename"]
    second_path = settings.screenshots_dir / second["filename"]
    assert first_path.is_file()
    assert second_path.is_file()
    assert first_path.read_bytes() == png
    assert second_path.read_bytes() == png

    loaded_first = get_attachment_image_base64(first["image_id"])
    loaded_second = get_attachment_image_base64(second["image_id"])
    assert loaded_first is not None and loaded_first[0] == "image/png"
    assert loaded_second is not None and loaded_second[0] == "image/png"
    assert base64.b64decode(loaded_first[1]) == png
    assert base64.b64decode(loaded_second[1]) == png


def test_screen_capture_monitor_selection_lists_monitors():
    if sys.platform != "win32":
        pytest.skip("اختبار تحديد الشاشات خاص بمنصة Windows")
    monitors = [(0, 0, 800, 600), (800, 0, 1024, 768)]
    assert screen_module._resolve_monitor("2", _monitors=monitors) == (
        800,
        0,
        1024,
        768,
        "الشاشة 2",
    )
    with pytest.raises(ToolInputError) as exc_info:
        screen_module._resolve_monitor("3", _monitors=monitors)
    assert "الشاشة رقم 3" in exc_info.value.message
    with pytest.raises(ToolInputError):
        screen_module._resolve_monitor("bad", _monitors=monitors)
    assert screen_module._safe_label("Game Move #1") == "game_move_1"
    assert screen_module._safe_label("!!!") == ""


def test_screen_capture_demo_agent_triggers_tool_and_returns_trace(client, monkeypatch):
    png = _fake_png()
    captured: list[Any] = []

    def fake_capture(monitor="primary"):
        captured.append(monitor)
        return png, 2, 1, "الشاشة الرئيسية"

    monkeypatch.setattr(screen_module, "capture_screen_png", fake_capture)
    agent = client.post("/api/agents", json=make_agent_payload()).json()
    response = client.post(
        "/api/runs",
        json={
            "agent_id": agent["id"],
            "task": "التقط لقطة شاشة وحلّل ما يظهر فيها.",
        },
    )
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed", run.get("error")
    assert run["tool_calls"] == 1
    assert captured == ["primary"]
    assert "لقطة الشاشة" in run["final_output"]
    assert "الوضع التجريبي" in run["final_output"]
    tool_steps = [
        step for step in run["steps"] if step.get("type") == "tool" and step.get("tool") == "screen_capture"
    ]
    assert len(tool_steps) == 1
    images = tool_steps[0]["meta"]["images"]
    assert len(images) == 1
    assert images[0]["id"].startswith("att_")
    assert images[0]["filename"].endswith(".png")
    assert images[0]["mime_type"] == "image/png"


def test_screen_capture_sends_image_to_real_model_adapter(client, monkeypatch):
    from backend.app.runtime import graph as graph_module
    from backend.app.runtime.providers import LLMResponse, ToolCall

    png = _fake_png()
    monkeypatch.setattr(
        screen_module,
        "capture_screen_png",
        lambda monitor="primary": (png, 2, 1, "الشاشة الرئيسية"),
    )
    client.put("/api/providers/openai", json={"api_key": "sk-test-screen-1234"})
    agent = client.post(
        "/api/agents",
        json=make_agent_payload(
            name="وكيل شاشة بمزوّد حقيقي",
            provider="openai",
            model="gpt-6.3-astra",
        ),
    ).json()

    calls: list[dict[str, Any]] = []

    class FakeAdapter:
        async def complete(self, messages, tools):
            calls.append({"messages": [dict(message) for message in messages], "tools": tools})
            if len(calls) == 1:
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="call_cap_1",
                            name="screen_capture",
                            arguments={"monitor": "primary"},
                        )
                    ],
                    input_tokens=12,
                    output_tokens=4,
                    model_used="gpt-6.3-astra",
                )
            return LLMResponse(
                content="أرى الشاشة وأستطيع وصف ما يظهر فيها.",
                input_tokens=30,
                output_tokens=9,
                model_used="gpt-6.3-astra",
            )

    monkeypatch.setattr(graph_module, "get_adapter", lambda *args, **kwargs: FakeAdapter())
    response = client.post(
        "/api/runs",
        json={
            "agent_id": agent["id"],
            "task": "حلّل ما يظهر على الشاشة الآن.",
        },
    )
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed", run.get("error")
    assert run["final_output"] == "أرى الشاشة وأستطيع وصف ما يظهر فيها."
    assert len(calls) == 2

    second_messages = calls[1]["messages"]
    tool_messages = [message for message in second_messages if message.get("role") == "tool"]
    assert len(tool_messages) == 1
    envelope = json.loads(tool_messages[0]["content"])
    assert envelope["ok"] is True
    image_id = envelope["data"]["image_id"]
    assert image_id.startswith("att_")

    vision_messages = [
        message
        for message in second_messages
        if message.get("role") == "user" and message.get("images")
    ]
    assert len(vision_messages) == 1
    image_ref = vision_messages[0]["images"][0]
    assert image_ref["id"] == image_id
    assert image_ref["mime_type"] == "image/png"
    assert vision_messages[0]["content"]
    assert "screen_capture" in calls[1]["tools"][0]["function"]["name"] or any(
        tool["function"]["name"] == "screen_capture" for tool in calls[1]["tools"]
    )


def test_screen_capture_tool_catalog_metadata(client):
    tools = {item["name"]: item for item in client.get("/api/tools").json()}
    capture = tools["screen_capture"]
    assert capture["category_ar"] == "شاشة"
    assert capture["requires_approval"] is False
    assert capture["parameters"]["properties"]["monitor"]["default"] == "primary"
    assert capture["parameters"]["properties"]["delay_ms"]["maximum"] == 5000
    assert "label" in capture["parameters"]["properties"]