"""Worker entry point:  python -m app.worker

Runs three cooperative loops in one process:
  * collector  — polls platform sources
  * processor  — enriches messages
  * scheduler  — snapshots, spikes, topics, health broadcasts

Any loop can crash and be restarted independently; a failure in one never stops
ingestion in another.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

from app.core.bus import bus
from app.core.config import settings
from app.core.db import detect_capabilities, dispose_engine
from app.core.logging import configure_logging
from app.worker import processor, scheduler
from app.worker.collector import CollectorSupervisor

log = logging.getLogger("app.worker")


async def _supervise(name: str, factory, stop_event: asyncio.Event) -> None:
    """Restart a loop if it dies unexpectedly, with a short cool-down."""
    while not stop_event.is_set():
        try:
            await factory(stop_event)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s loop crashed — restarting in 5s", name)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                continue


async def main() -> None:
    configure_logging()
    await detect_capabilities()
    await bus.start()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, AttributeError):
            loop.add_signal_handler(sig, stop_event.set)

    tasks: list[asyncio.Task] = []
    if settings.collector_enabled:
        supervisor = CollectorSupervisor()
        tasks.append(
            asyncio.create_task(_supervise("collector", supervisor.run, stop_event))
        )
    else:
        log.warning("collector disabled by configuration")

    if settings.processing_enabled:
        tasks.append(
            asyncio.create_task(_supervise("processor", processor.run, stop_event))
        )
    else:
        log.warning("processing disabled by configuration")

    tasks.append(asyncio.create_task(_supervise("scheduler", scheduler.run, stop_event)))

    log.info(
        "worker online (collector=%s processing=%s)",
        settings.collector_enabled,
        settings.processing_enabled,
    )

    try:
        await stop_event.wait()
    except KeyboardInterrupt:  # pragma: no cover
        stop_event.set()

    log.info("shutting down worker…")
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await bus.stop()
    await dispose_engine()
    log.info("worker stopped")


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
