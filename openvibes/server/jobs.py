"""A tiny job queue for slow work (3D checks, optimizations, batches): runs in
background threads with a concurrency limit, and keeps each job's log so the
browser can follow it live."""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Job:
    id: str
    kind: str
    title: str
    status: str = "queued"          # queued | running | done | failed
    log: list[str] = field(default_factory=list)
    result: Any = None
    error: str | None = None
    created: float = field(default_factory=time.time)
    finished: float | None = None

    def view(self, since: int = 0) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "status": self.status,
                "log": self.log[since:], "log_len": len(self.log), "error": self.error,
                "result": self.result if self.status == "done" else None}


class JobQueue:
    def __init__(self, workers: int = 2):
        self.pool = ThreadPoolExecutor(workers)
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()

    def submit(self, kind: str, title: str, fn: Callable[[Callable[[str], None]], Any]) -> Job:
        job = Job(uuid.uuid4().hex[:12], kind, title)
        with self.lock:
            self.jobs[job.id] = job

        def run():
            job.status = "running"
            try:
                job.result = fn(job.log.append)
                job.status = "done"
            except Exception as e:  # report, don't crash the server
                job.error = f"{type(e).__name__}: {e}"
                job.log.append(traceback.format_exc())
                job.status = "failed"
            job.finished = time.time()

        self.pool.submit(run)
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def list(self) -> list[dict]:
        return [j.view(len(j.log)) | {"log": []} for j in sorted(self.jobs.values(), key=lambda j: -j.created)]
