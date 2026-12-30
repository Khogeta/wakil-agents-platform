"""مشغّل سطح المكتب التجريبي لمنصة «وكيل»: خادم FastAPI محلي + نافذة pywebview.

هذا ملف الدخول الذي يغلّفه PyInstaller في نسخة الـ EXE التجريبية. يبقى التطبيق
الويب (React) والخادم (FastAPI) كما هما، ويُشغَّل الخادم محلياً على منفذ متاح
ثم تُفتح الواجهة داخل نافذة سطح مكتب أصلية.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

logger = logging.getLogger("wakil.desktop")

WINDOW_TITLE = "وكيل"
SINGLE_INSTANCE_MUTEX = "Local\\WakilDesktopSingleInstance-v1"


def _acquire_single_instance(name: str = SINGLE_INSTANCE_MUTEX) -> tuple[bool, object | None]:
    """يمنع تشغيل أكثر من نسخة من التطبيق باستخدام Mutex على Windows.

    يعيد (True, handle) للنسخة الأولى، و(False, None) إذا كانت هناك نسخة تعمل
    بالفعل. على الأنظمة غير Windows يعمل التطبيق دون قفل.
    """
    if sys.platform != "win32":
        return True, None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            logger.warning(
                "Could not create single-instance mutex (error %s); continuing.",
                ctypes.get_last_error(),
            )
            return True, None
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False, None
        return True, handle
    except Exception:
        logger.exception("Single-instance check failed; continuing without lock")
        return True, None


def _focus_existing_window(timeout: float = 8.0) -> bool:
    """يبحث عن نافذة النسخة العاملة ويستعيدها ويقدّمها للمستخدم."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.IsWindow.argtypes = [ctypes.c_void_p]
        user32.IsWindow.restype = ctypes.c_bool
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.ShowWindow.restype = ctypes.c_bool
        user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
        user32.BringWindowToTop.restype = ctypes.c_bool
        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        user32.SetForegroundWindow.restype = ctypes.c_bool
        user32.FlashWindow.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        user32.FlashWindow.restype = ctypes.c_bool
    except Exception:
        logger.exception("Failed to prepare window focus API")
        return False

    deadline = time.monotonic() + max(0.5, timeout)
    while time.monotonic() < deadline:
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd and user32.IsWindow(hwnd):
            # SW_RESTORE إذا كانت مصغّرة، وSW_SHOW إذا كانت ظاهرة لكن خلف نوافذ أخرى.
            user32.ShowWindow(hwnd, 9)
            user32.ShowWindow(hwnd, 5)
            user32.BringWindowToTop(hwnd)
            if not user32.SetForegroundWindow(hwnd):
                user32.FlashWindow(hwnd, True)
            return True
        time.sleep(0.2)
    return False


def _shutdown_and_exit(server: object | None, thread: threading.Thread | None) -> None:
    """يوقف الخادم المحلي ويُنهي العملية فوراً حتى لا تبقى نسخة في الخلفية.

    بعض مكوّنات WebView2/Python.NET تترك خيوطاً غير خفية (non-daemon) تمنع
    إنهاء العملية بعد إغلاق النافذة، لذلك نستخدم os._exit بعد إيقاف الخادم.
    """
    try:
        if server is not None:
            server.should_exit = True  # type: ignore[attr-defined]
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
    except Exception:
        logger.exception("Error while stopping local server during shutdown")
    try:
        logging.shutdown()
    except Exception:
        pass
    os._exit(0)


def _window_icon_path() -> Path | None:
    """يعيد مسار أيقونة النافذة المضمّنة في نسخة سطح المكتب أو ملف المستودع."""
    try:
        from backend.app.config import IS_FROZEN, PROJECT_ROOT, RESOURCE_DIR
    except Exception:
        return None
    candidates = (
        (
            RESOURCE_DIR / "assets" / "wakil.ico",
            RESOURCE_DIR / "packaging" / "wakil.ico",
        )
        if IS_FROZEN
        else (PROJECT_ROOT / "packaging" / "wakil.ico",)
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def _configure_logging() -> None:
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    if getattr(sys, "frozen", False):
        try:
            from backend.app.config import APP_HOME

            log_dir = APP_HOME / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_dir / "desktop.log", encoding="utf-8"))
        except OSError:
            pass
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=handlers,
        force=True,
    )


def _log_file_hint() -> str:
    if getattr(sys, "frozen", False):
        try:
            from backend.app.config import APP_HOME

            return str(APP_HOME / "logs" / "desktop.log")
        except Exception:
            return "مجلد سجلات «وكيل» في بيانات المستخدم"
    return "وحدة التحكم"


def _show_message(message: str, *, error: bool = False) -> None:
    if error:
        logger.error(message)
    else:
        logger.info(message)
    if sys.platform == "win32":
        try:
            flags = 0x10 if error else 0x40
            ctypes.windll.user32.MessageBoxW(None, message, WINDOW_TITLE, flags)
            return
        except Exception:
            pass
    if sys.stdout is not None:
        print(message)


def find_free_port(preferred: int = 8000) -> int:
    """يعيد منفذاً محلياً متاحاً على 127.0.0.1، بدءاً من المنفذ المفضّل."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if preferred <= 0:
            probe.bind(("127.0.0.1", 0))
            return int(probe.getsockname()[1])
        for port in range(preferred, preferred + 50):
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _opener() -> urllib.request.OpenerDirector:
    # تجاهل أي بروكسي نظام مضبوط حتى لا يتأثر الاتصال بالخادم المحلي.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_get(url: str, timeout: float = 2.0) -> tuple[int, bytes, str]:
    with _opener().open(url, timeout=timeout) as response:
        return response.status, response.read(), response.headers.get("content-type", "")


def wait_for_server(
    base_url: str,
    thread: threading.Thread,
    errors: list[BaseException],
    timeout: float = 90.0,
) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if errors:
            raise RuntimeError(f"فشل تشغيل الخادم الداخلي: {errors[0]}") from errors[0]
        if not thread.is_alive():
            raise RuntimeError("توقف خادم «وكيل» الداخلي قبل أن يصبح جاهزاً.")
        try:
            status, _, _ = _http_get(f"{base_url}/api/health", timeout=1.5)
            if status == 200:
                return
        except Exception as exc:  # الخادم ما زال يقلع
            last_error = exc
            time.sleep(0.15)
    raise RuntimeError(f"لم يصبح الخادم الداخلي جاهزاً خلال {timeout:.0f} ثانية: {last_error}")


def start_backend(port: int) -> tuple[object, threading.Thread, list[BaseException]]:
    import uvicorn

    from backend.app.main import create_app

    config = uvicorn.Config(
        create_app(),
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    errors: list[BaseException] = []

    def run() -> None:
        try:
            server.run()
        except BaseException as exc:  # noqa: BLE001 - يُعرض للمستخدم لاحقاً
            errors.append(exc)
            logger.exception("Backend server failed")

    thread = threading.Thread(target=run, name="wakil-backend", daemon=True)
    thread.start()
    return server, thread, errors


def run_smoke_test(base_url: str) -> None:
    """فحص سريع بلا نافذة: الصحة والواجهة والـ API تعمل من النسخة المغلّفة."""
    status, body, _ = _http_get(f"{base_url}/api/health")
    if status != 200 or json.loads(body).get("status") != "ok":
        raise RuntimeError("فشل فحص صحة الخادم الداخلي.")
    status, body, _ = _http_get(f"{base_url}/")
    html = body.decode("utf-8")
    if status != 200 or 'id="root"' not in html:
        raise RuntimeError("لم تُقدَّم واجهة «وكيل» المبنية من داخل الحزمة.")
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
    for asset in assets:
        asset_status, _, _ = _http_get(f"{base_url}{asset}")
        if asset_status != 200:
            raise RuntimeError(f"تعذّر تحميل أصل الواجهة: {asset}")
    status, agents_body, content_type = _http_get(f"{base_url}/api/agents")
    agents = json.loads(agents_body)
    if status != 200 or "application/json" not in content_type or not isinstance(agents, list):
        raise RuntimeError("فشل استدعاء /api/agents من الخادم الداخلي.")
    status, integrations_body, content_type = _http_get(f"{base_url}/api/integrations")
    integrations = json.loads(integrations_body)
    if status != 200 or "application/json" not in content_type or not isinstance(integrations, list):
        raise RuntimeError("فشل استدعاء /api/integrations من الخادم الداخلي.")
    status, storage_body, content_type = _http_get(f"{base_url}/api/storage")
    storage = json.loads(storage_body)
    if (
        status != 200
        or "application/json" not in content_type
        or not isinstance(storage.get("files_dir"), str)
        or not storage["files_dir"]
        or not isinstance(storage.get("backups_dir"), str)
        or not storage["backups_dir"]
    ):
        raise RuntimeError("فشل استدعاء /api/storage من الخادم الداخلي.")
    logger.info(
        "Smoke test passed: %s (%d assets, %d agents, %d integrations, files=%s)",
        base_url,
        len(assets),
        len(agents),
        len(integrations),
        storage["files_dir"],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="تشغيل «وكيل» كنافذة سطح مكتب محلية.")
    parser.add_argument("--port", type=int, default=8000, help="المنفذ المفضّل (يبحث عن بديل متاح تلقائياً).")
    parser.add_argument("--smoke-test", action="store_true", help="تشغيل الخادم وفحصه ثم الإغلاق دون نافذة.")
    args = parser.parse_args(argv)

    _configure_logging()
    single_instance_handle: object | None = None
    if not args.smoke_test:
        acquired, single_instance_handle = _acquire_single_instance()
        if not acquired:
            logger.info("Another Wakil instance is already running; focusing its window.")
            if not _focus_existing_window():
                logger.warning("Existing Wakil window was not found to focus.")
            return 0

    port = find_free_port(args.port)
    base_url = f"http://127.0.0.1:{port}"
    server: object | None = None
    thread: threading.Thread | None = None
    try:
        server, thread, errors = start_backend(port)
        wait_for_server(base_url, thread, errors)
        logger.info("Wakil backend ready at %s", base_url)

        if args.smoke_test:
            run_smoke_test(base_url)
            return 0

        webview = None
        try:
            import webview as webview_module
        except Exception:
            logger.exception("pywebview is unavailable; falling back to the browser")
        else:
            webview = webview_module

        if webview is not None:
            try:
                import tempfile

                from backend.app.config import APP_HOME, IS_FROZEN

                if IS_FROZEN:
                    storage = APP_HOME / "webview"
                else:
                    storage = Path(tempfile.gettempdir()) / "wakil-poc-webview"
                storage.mkdir(parents=True, exist_ok=True)
                from backend.app.updates import register_shutdown_handler

                shutdown_event = threading.Event()
                exit_started = threading.Event()
                register_shutdown_handler(shutdown_event.set)

                def _exit_once() -> None:
                    if exit_started.is_set():
                        return
                    exit_started.set()
                    _shutdown_and_exit(server, thread)

                def _watch_update_shutdown() -> None:
                    shutdown_event.wait()
                    # عند طلب التحديث نغلق النافذة أولاً؛ وعند إغلاق المستخدم
                    # للنافذة تكون مغلقة أصلاً. في الحالتين نُنهي العملية نهائياً.
                    for open_window in list(getattr(webview, "windows", []) or []):
                        try:
                            open_window.destroy()
                        except Exception:
                            logger.debug("Window already closed during shutdown", exc_info=True)
                    time.sleep(0.25)
                    _exit_once()

                def _on_window_closed() -> None:
                    shutdown_event.set()

                window = webview.create_window(
                    WINDOW_TITLE,
                    base_url,
                    width=1320,
                    height=880,
                    min_size=(980, 660),
                    background_color="#f7f3ea",
                    text_select=True,
                )
                window.events.closed += _on_window_closed
                icon_path = _window_icon_path()
                webview.start(
                    _watch_update_shutdown,
                    debug=False,
                    private_mode=False,
                    storage_path=str(storage),
                    icon=str(icon_path) if icon_path else None,
                )
                # شبكة أمان إذا انتهت حلقة الواجهة دون استدعاء حدث الإغلاق.
                shutdown_event.set()
                _exit_once()
                return 0
            except Exception:
                logger.exception("Failed to start the pywebview window")

        # خطة بديلة إن تعذّر WebView2: المتصفح الافتراضي مع إبقاء الخادم حياً حتى يغلق المستخدم الرسالة.
        logger.warning("Falling back to the default browser")
        webbrowser.open(base_url)
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.MessageBoxW(
                    None,
                    "تعذّر فتح نافذة سطح المكتب، لذا يعمل «وكيل» الآن في المتصفح:\n"
                    f"{base_url}\n\nاضغط «موافق» لإيقاف التطبيق.",
                    "وكيل",
                    0x40,
                )
                return 0
            except Exception:
                pass
        try:
            while thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        return 0
    except Exception as exc:
        logger.exception("Desktop launcher failed")
        _show_message(
            "تعذّر تشغيل «وكيل».\n\n"
            f"{exc}\n\n"
            f"راجع السجل: {_log_file_hint()}",
            error=True,
        )
        return 1
    finally:
        if server is not None:
            server.should_exit = True  # type: ignore[attr-defined]
            if thread is not None:
                thread.join(timeout=3)


if __name__ == "__main__":
    raise SystemExit(main())
