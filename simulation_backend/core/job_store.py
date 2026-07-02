"""
In-memory job store for simulation tasks.

Each simulation run is tracked as a SimulationStatus object keyed by job_id.
The store is intentionally lightweight – no external broker required.
For production use, replace with Redis or a proper task queue.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Callable, Coroutine, Dict, List, Optional

from simulation_backend.core.models import SimulationMode, SimulationStatus

log = logging.getLogger("simulation_backend.job_store")


class JobStore:
    def __init__(self) -> None:
        self._jobs: Dict[str, SimulationStatus] = {}
        self._tasks: Dict[str, asyncio.Task] = {}
        self._failure_hooks: Dict[str, List[Callable[[], None]]] = {}
        self._done_hooks: Dict[str, List[Callable[[], None]]] = {}

    # ── CRUD ───────────────────────────────────────────────────────────────

    def create(self, mode: SimulationMode) -> SimulationStatus:
        job = SimulationStatus(
            job_id=str(uuid.uuid4()),
            status="queued",
            mode=mode,
        )
        self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> Optional[SimulationStatus]:
        return self._jobs.get(job_id)

    def list_all(self) -> list[SimulationStatus]:
        return list(self._jobs.values())

    def update(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        progress: Optional[float] = None,
        message: Optional[str] = None,
        results: Optional[dict] = None,
    ) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        if status is not None:
            job.status = status
        if progress is not None:
            job.progress_percentage = progress
        if message is not None:
            job.message = message
        if results is not None:
            job.results = results
        job.updated_at = datetime.utcnow()

    # ── Failure hooks ──────────────────────────────────────────────────────

    def on_failure(self, job_id: str, callback: Callable[[], None]) -> None:
        """Register a callback to run if the job ends in ``failed`` status.

        Used to refund metered tokens when a charged job later fails. Hooks are
        invoked at most once and are best-effort (exceptions are logged, not
        raised).
        """
        self._failure_hooks.setdefault(job_id, []).append(callback)

    def on_done(self, job_id: str, callback: Callable[[], None]) -> None:
        """Register a callback to run when the job reaches any terminal state
        (completed, failed, or cancelled). Used to release per-workspace
        concurrency slots. Best-effort, runs at most once."""
        self._done_hooks.setdefault(job_id, []).append(callback)

    def _run_hooks(self, hooks: Dict[str, List[Callable[[], None]]], job_id: str) -> None:
        for cb in hooks.pop(job_id, []):
            try:
                cb()
            except Exception:  # noqa: BLE001 - hooks must not break teardown
                log.exception("job hook errored for job %s", job_id)

    def _run_failure_hooks(self, job_id: str) -> None:
        self._run_hooks(self._failure_hooks, job_id)

    # ── Task management ────────────────────────────────────────────────────

    def submit(
        self,
        job_id: str,
        coro: Coroutine,
    ) -> asyncio.Task:
        """Schedule a coroutine as a background asyncio task."""
        loop = asyncio.get_event_loop()
        task = loop.create_task(coro)
        self._tasks[job_id] = task

        def _on_done(t: asyncio.Task) -> None:
            cancelled = t.cancelled()
            exc = None if cancelled else t.exception()
            if cancelled or exc:
                self.update(
                    job_id,
                    status="failed",
                    message="cancelled" if cancelled else str(exc),
                )
                self._run_failure_hooks(job_id)
            else:
                self._failure_hooks.pop(job_id, None)
            # Always release/cleanup, regardless of terminal state.
            self._run_hooks(self._done_hooks, job_id)
            self._tasks.pop(job_id, None)

        task.add_done_callback(_on_done)
        return task

    def cancel(self, job_id: str) -> bool:
        task = self._tasks.get(job_id)
        if task and not task.done():
            task.cancel()
            return True
        return False


# ── Singleton ──────────────────────────────────────────────────────────────────
_job_store: Optional[JobStore] = None


def get_job_store() -> JobStore:
    global _job_store
    if _job_store is None:
        _job_store = JobStore()
    return _job_store
