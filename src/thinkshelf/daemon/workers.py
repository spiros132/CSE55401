"""Background workers: claim a job, run it off the event loop, record the outcome."""

from __future__ import annotations

import asyncio
import logging
import sqlite3

from thinkshelf.core import jobs, pipeline

log = logging.getLogger("thinkshelf.workers")

POLL_SECONDS = 0.25
WORKERS = 2


async def _worker_loop(conn: sqlite3.Connection) -> None:
    while True:
        job = jobs.claim_next(conn)
        if job is None:
            await asyncio.sleep(POLL_SECONDS)
            continue

        log.info("job %s: %s", job["id"], job["kind"])
        try:
            await asyncio.to_thread(pipeline.run, job)
        except Exception as exc:
            log.exception("job %s failed", job["id"])
            jobs.finish(conn, job["id"], error=str(exc)[:500])
        else:
            jobs.finish(conn, job["id"])


def start(conn: sqlite3.Connection) -> list[asyncio.Task[None]]:
    return [asyncio.create_task(_worker_loop(conn)) for _ in range(WORKERS)]


async def stop(tasks: list[asyncio.Task[None]]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
