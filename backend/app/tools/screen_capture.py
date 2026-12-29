"""أداة التقاط الشاشة: التقاط صورة حقيقية للشاشة وإتاحتها للنموذج للتحليل البصري.

- تعمل محلياً على Windows عبر GDI (بدون مكتبات خارجية) وتُنتج PNG صالحاً.
- تحفظ كل التقاط كملف مستقل باسم فريد داخل مجلد screenshots (لا تستبدل ملفاً سابقاً).
- تحفظ الصورة أيضاً كمرفق داخلي في SQLite ليتمكن المحوّلون من إرسالها للنموذج
  ضمن رسالة مستخدم متعددة الوسائط، وليمكن عرضها في أثر التنفيذ.
"""
from __future__ import annotations

import asyncio
import ctypes
import io
import re
import struct
import sys
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from ..attachments import AttachmentError, ingest_attachment
from ..storage_settings import get_workspace_paths
from .base import BaseTool, ToolInputError

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_DPI_READY = False

# أبعاد الشاشة الافتراضية/العامة في Windows (GetSystemMetrics).
_SM_CXSCREEN = 0
_SM_CYSCREEN = 1
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_SRCCOPY = 0x00CC0020
_CAPTUREBLT = 0x40000000
_DIB_RGB_COLORS = 0


class ScreenCaptureArgs(BaseModel):
    monitor: str | int = Field(
        default="primary",
        description=(
            "الشاشة المطلوب التقاطها: \"primary\" للشاشة الرئيسية (الافتراضي)، "
            "\"all\" لجميع الشاشات معاً، أو رقم شاشة يبدأ من 1 مثل 1 أو 2."
        ),
    )
    delay_ms: int = Field(
        default=0,
        ge=0,
        le=5000,
        description=(
            "انتظار اختياري بالمللي ثانية قبل الالتقاط (0 إلى 5000)؛ مفيد بعد تنفيذ "
            "نقرة/إجراء أو لانتظار تحديث واجهة اللعبة أو البرنامج."
        ),
    )
    label: str | None = Field(
        default=None,
        max_length=60,
        description="اسم وصفي اختياري قصير يُضاف إلى اسم ملف اللقطة (مثل game_move_1).",
    )


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def encode_png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """يبني ملف PNG بسيطاً (RGB 8-bit) دون أي مكتبة تصوير خارجية."""
    if width <= 0 or height <= 0:
        raise ToolInputError("أبعاد لقطة الشاشة غير صالحة.")
    stride = width * 3
    if len(rgb) != stride * height:
        raise ToolInputError("بيانات بكسل لقطة الشاشة غير متطابقة مع الأبعاد.")
    raw = bytearray()
    for row in range(height):
        raw.append(0)  # مرشّح PNG: بدون تحويل
        start = row * stride
        raw.extend(rgb[start : start + stride])
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _png_chunk(b"IEND", b"")
    )


def bgra_to_rgb_png(width: int, height: int, bgra: bytes) -> bytes:
    """يحوّل مخزن BGRA (أو BGRX) من GDI إلى PNG RGB."""
    expected = width * height * 4
    if len(bgra) < expected:
        raise ToolInputError("بيانات صورة الشاشة غير مكتملة.")
    rgb = bytearray(width * height * 3)
    source = memoryview(bgra)
    target_index = 0
    for index in range(0, expected, 4):
        rgb[target_index] = source[index + 2]
        rgb[target_index + 1] = source[index + 1]
        rgb[target_index + 2] = source[index]
        target_index += 3
    return encode_png_rgb(width, height, bytes(rgb))


def _ensure_dpi_aware() -> None:
    global _DPI_READY
    if _DPI_READY:
        return
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE = 2؛ يضمن التقاط البكسلات الفعلية على شاشات DPI المرتفعة.
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    _DPI_READY = True


def _windows_monitors() -> list[tuple[int, int, int, int]]:
    """يعيد قائمة مستطيلات الشاشات (يسار، أعلى، عرض، ارتفاع) عبر EnumDisplayMonitors."""
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    monitors: list[tuple[int, int, int, int]] = []
    monitor_proc = ctypes.WINFUNCTYPE(
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(RECT),
        wintypes.LPARAM,
    )

    def callback(hmonitor, hdc, rect_pointer, lparam):  # noqa: ANN001
        rect = rect_pointer.contents
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width > 0 and height > 0:
            monitors.append((int(rect.left), int(rect.top), width, height))
        return 1

    callback_ref = monitor_proc(callback)
    try:
        ctypes.windll.user32.EnumDisplayMonitors(0, 0, callback_ref, 0)
    except Exception:
        return []
    return monitors


def _resolve_monitor(monitor: str | int, *, _monitors: list[tuple[int, int, int, int]] | None = None) -> tuple[int, int, int, int, str]:
    """يحوّل قيمة monitor إلى (x, y, width, height, label)."""
    value = str(monitor if monitor is not None else "primary").strip().lower()
    user32 = ctypes.windll.user32
    if value in {"", "primary", "main", "main_screen", "الرئيسية", "الرئيسيه", "الشاشة الرئيسية", "الشاشه الرئيسيه"}:
        width = int(user32.GetSystemMetrics(_SM_CXSCREEN))
        height = int(user32.GetSystemMetrics(_SM_CYSCREEN))
        if width <= 0 or height <= 0:
            raise ToolInputError("تعذّر قراءة أبعاد الشاشة الرئيسية. تأكد من وجود جلسة سطح مكتب تفاعلية.")
        return 0, 0, width, height, "الشاشة الرئيسية"
    if value in {"all", "virtual", "all_screens", "جميع الشاشات", "كل الشاشات", "كل الشاشه"}:
        x = int(user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
        y = int(user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
        width = int(user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
        height = int(user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
        if width <= 0 or height <= 0:
            raise ToolInputError("تعذّر قراءة أبعاد الشاشات. تأكد من وجود جلسة سطح مكتب تفاعلية.")
        return x, y, width, height, "جميع الشاشات"
    try:
        index = int(value)
    except (TypeError, ValueError) as exc:
        raise ToolInputError(
            "قيمة الشاشة غير صالحة. استخدم \"primary\" أو \"all\" أو رقم شاشة يبدأ من 1."
        ) from exc
    monitors = _monitors if _monitors is not None else _windows_monitors()
    if not monitors:
        raise ToolInputError("لم يُعثر على شاشات متاحة للالتقاط.")
    if index < 1 or index > len(monitors):
        raise ToolInputError(
            f"الشاشة رقم {index} غير متاحة. الشاشات المتوفرة: 1 إلى {len(monitors)}."
        )
    x, y, width, height = monitors[index - 1]
    return x, y, width, height, f"الشاشة {index}"


def _capture_windows(x: int, y: int, width: int, height: int) -> bytes:
    from ctypes import wintypes

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.GetDC.restype = ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.ReleaseDC.restype = ctypes.c_int
    gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.SelectObject.restype = ctypes.c_void_p
    gdi32.BitBlt.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.BitBlt.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.DeleteObject.restype = ctypes.c_int
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.restype = ctypes.c_int

    screen_dc = None
    memory_dc = None
    bitmap = None
    previous = None
    try:
        screen_dc = user32.GetDC(0)
        if not screen_dc:
            raise ToolInputError("تعذّر الوصول إلى شاشة سطح المكتب.")
        memory_dc = gdi32.CreateCompatibleDC(screen_dc)
        if not memory_dc:
            raise ToolInputError("تعذّر تجهيز ذاكرة لقطة الشاشة.")
        bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
        if not bitmap:
            raise ToolInputError("تعذّر إنشاء صورة بلقطة الشاشة.")
        previous = gdi32.SelectObject(memory_dc, bitmap)
        if not gdi32.BitBlt(
            memory_dc,
            0,
            0,
            width,
            height,
            screen_dc,
            x,
            y,
            _SRCCOPY | _CAPTUREBLT,
        ):
            raise ToolInputError(
                "تعذّر التقاط محتوى الشاشة. تأكد من وجود جلسة سطح مكتب تفاعلية ثم حاول مرة أخرى."
            )
        bitmap_info = BITMAPINFO()
        bitmap_info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bitmap_info.bmiHeader.biWidth = width
        # ارتفاع سالب يعني صفوفاً من الأعلى للأسفل (top-down DIB).
        bitmap_info.bmiHeader.biHeight = -height
        bitmap_info.bmiHeader.biPlanes = 1
        bitmap_info.bmiHeader.biBitCount = 32
        bitmap_info.bmiHeader.biCompression = _DIB_RGB_COLORS
        buffer = (ctypes.c_ubyte * (width * height * 4))()
        rows = gdi32.GetDIBits(
            memory_dc,
            bitmap,
            0,
            height,
            ctypes.byref(buffer),
            ctypes.byref(bitmap_info),
            _DIB_RGB_COLORS,
        )
        if not rows:
            raise ToolInputError("تعذّرت قراءة بكسلات لقطة الشاشة.")
        return bgra_to_rgb_png(width, height, bytes(buffer))
    finally:
        if memory_dc and previous:
            try:
                gdi32.SelectObject(memory_dc, previous)
            except Exception:
                pass
        if bitmap:
            try:
                gdi32.DeleteObject(bitmap)
            except Exception:
                pass
        if memory_dc:
            try:
                gdi32.DeleteDC(memory_dc)
            except Exception:
                pass
        if screen_dc:
            try:
                user32.ReleaseDC(0, screen_dc)
            except Exception:
                pass


def capture_screen_png(monitor: str | int = "primary") -> tuple[bytes, int, int, str]:
    """يلتقط الشاشة المطلوبة ويعيد (png_bytes, width, height, label)."""
    if sys.platform != "win32":
        try:
            from PIL import ImageGrab  # type: ignore
        except Exception as exc:  # pragma: no cover - يعتمد على المنصة
            raise ToolInputError(
                "التقاط الشاشة مدعوم على Windows افتراضياً. على منصات أخرى يتطلب تثبيت Pillow."
            ) from exc
        value = str(monitor).strip().lower()
        all_screens = value in {"all", "virtual", "all_screens", "جميع الشاشات"}
        try:
            image = ImageGrab.grab(all_screens=all_screens)
        except Exception as exc:  # pragma: no cover
            raise ToolInputError(
                "تعذّر التقاط الشاشة. تأكد من توفر جلسة سطح مكتب تفاعلية."
            ) from exc
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        label = "جميع الشاشات" if all_screens else "الشاشة الرئيسية"
        return stream.getvalue(), int(image.width), int(image.height), label

    _ensure_dpi_aware()
    x, y, width, height, label = _resolve_monitor(monitor)
    png = _capture_windows(x, y, width, height)
    return png, width, height, label


def _safe_label(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    value = re.sub(r"[^a-z0-9_-]+", "_", value).strip("_-")
    return value[:40]


class ScreenCaptureTool(BaseTool):
    name: ClassVar[str] = "screen_capture"
    title_ar: ClassVar[str] = "التقاط الشاشة"
    description_ar: ClassVar[str] = (
        "تلتقط صورة حقيقية للشاشة الحالية (الشاشة الرئيسية أو شاشة محددة أو جميع الشاشات) "
        "وتعيد الصورة بصرياً إلى النموذج لتحليلها. استخدمها عندما يطلب المستخدم رؤية الشاشة "
        "أو لقطة شاشة، أو عندما تحتاج إلى فحص واجهة برنامج أو لعبة أو رسالة خطأ ظاهرة على الشاشة "
        "لاتخاذ الخطوة التالية. كل التقاط يُحفظ في ملف PNG مستقل ولا يستبدل لقطات سابقة."
    )
    category_ar: ClassVar[str] = "شاشة"
    permission_ar: ClassVar[str] = "قراءة الشاشة والتقاط صور PNG محلية"
    risk_ar: ClassVar[str] = "متوسط — قد تظهر معلومات حساسة على الشاشة الملتقطة"
    example_ar: ClassVar[str] = "التقط لقطة شاشة وحلّل ما يظهر فيها."
    args_model: ClassVar[type[BaseModel]] = ScreenCaptureArgs
    requires_approval: ClassVar[bool] = False
    approval_group_ar: ClassVar[str] = "شاشة الجهاز"

    async def run(self, args: ScreenCaptureArgs) -> dict[str, Any]:
        if args.delay_ms:
            await asyncio.sleep(args.delay_ms / 1000.0)
        png, width, height, monitor_label = await asyncio.to_thread(
            capture_screen_png, args.monitor
        )
        timestamp = datetime.now(timezone.utc)
        stamp = timestamp.strftime("%Y%m%d_%H%M%S_%f")[:-3]
        slug = _safe_label(args.label) or (
            "all" if monitor_label == "جميع الشاشات" else "screen"
        )
        filename = f"screenshot_{stamp}_{slug}_{uuid.uuid4().hex[:6]}.png"
        screenshots_dir = get_workspace_paths().screenshots_dir
        screenshots_dir.mkdir(parents=True, exist_ok=True)
        target = screenshots_dir / filename
        try:
            with target.open("xb") as handle:
                handle.write(png)
        except FileExistsError as exc:
            raise ToolInputError(
                "تعذّر إنشاء ملف لقطة شاشة جديد لأن الاسم مستخدم؛ أعد المحاولة."
            ) from exc
        except OSError as exc:
            raise ToolInputError(
                "تعذّر حفظ ملف لقطة الشاشة على القرص. تحقق من الصلاحيات والمساحة المتاحة."
            ) from exc
        try:
            attachment = ingest_attachment(filename, png, mime_type="image/png")
        except AttachmentError as exc:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise ToolInputError(f"تعذّر إرفاق لقطة الشاشة بالنموذج: {exc.message}") from exc

        return {
            "image_id": attachment.id,
            "filename": filename,
            "file": f"screenshots/{filename}",
            "saved_to": str(target),
            "width": width,
            "height": height,
            "monitor": monitor_label,
            "size_bytes": len(png),
            "mime_type": "image/png",
            "captured_at": timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "note_ar": (
                "التُقطت لقطة الشاشة بنجاح وحُفظت كملف مستقل، وأُرسلت الصورة إلى النموذج "
                "للتحليل البصري. قد تحتوي اللقطة على معلومات ظاهرة على الشاشة."
            ),
        }
