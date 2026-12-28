"""جدولة اللقطات الدورية لمقاييس الجودة والكلفة."""
from __future__ import annotations

import asyncio
import logging

from ..config import get_settings
from .metrics import collect_snapshot

logger = logging.getLogger("wakil.monitoring")


async def _metrics_loop(interval_seconds: int) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await asyncio.to_thread(collect_snapshot, 24, "scheduled")
        except Exception:  # لا نوقف الخادم بسبب فشل لقطة دورية
            logger.exception("Scheduled metrics snapshot failed")


def start_metrics_scheduler() -> asyncio.Task | None:
    """يحفظ لقطة أولى عند الإقلاع ثم يجدول اللقطات الدورية إن كان الفاصل أكبر من صفر."""
    settings = get_settings()
    interval = int(settings.metrics_interval_seconds)
    if interval <= 0:
        return None
    try:
        collect_snapshot(window_hours=24, source="scheduled")
    except Exception:
        logger.exception("Initial metrics snapshot failed")
    return asyncio.create_task(_metrics_loop(interval))


async def stop_metrics_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


__all__ = ["start_metrics_scheduler", "stop_metrics_scheduler"]
