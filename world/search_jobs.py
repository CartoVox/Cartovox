"""Bounded, process-local progressive candidate searches; no saved-world writes."""
from __future__ import annotations

import copy
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable

from .jobs import MEMORY_GATE


class SearchJobs:
    def __init__(self, gate=None):
        self.gate = gate or MEMORY_GATE
        self.lock = threading.RLock()
        self.jobs = OrderedDict()

    def poll(self, job_id, *, cancel=False):
        with self.lock:
            job = self.jobs.get(str(job_id))
            if job is None:
                return {"error": "This candidate search expired. Search again."}, 404
            job["seen"] = time.monotonic()
            if cancel and job["status"] in ("running", "queued"):
                job["status"] = "cancelled"
                self.gate.cancel_pending("candidate_search", job["job_id"])
            return self._snapshot(job), 200

    @staticmethod
    def _snapshot(job):
        return copy.deepcopy({key: value for key, value in job.items() if key != "seen"})

    def launch(self, runner: Callable):
        with self.lock:
            for job in self.jobs.values():
                if job["status"] in ("running", "queued"):
                    if time.monotonic() - job["seen"] > 30:
                        job["status"] = "cancelled"
                        self.gate.cancel_pending("candidate_search", job["job_id"])
                    else:
                        return {"error": "A candidate search is already running."}, 409
            while len(self.jobs) >= 8:
                self.jobs.popitem(last=False)
            job_id = uuid.uuid4().hex
            job = {"job_id": job_id, "status": "queued", "completed": 0,
                   "results": [], "seen": time.monotonic()}
            self.jobs[job_id] = job

        def cancelled():
            with self.lock:
                if time.monotonic() - job["seen"] > 30:
                    job["status"] = "cancelled"
                return job["status"] == "cancelled"

        def progress(data):
            with self.lock:
                if not cancelled():
                    job.update(copy.deepcopy(data))

        def run():
            from .allocator import allocation_scope
            try:
                with allocation_scope():
                    if cancelled():
                        return
                    with self.lock:
                        job["status"] = "running"
                    result = runner(progress, cancelled)
                    with self.lock:
                        if not cancelled():
                            job.update(result)
                            job.update(status="completed", completed=result["budget"])
            except InterruptedError:
                with self.lock:
                    job["status"] = "cancelled"
            except Exception as error:
                with self.lock:
                    job.update(status="failed", error=str(error))
            finally:
                self.gate.release("candidate_search", job_id)

        def start():
            threading.Thread(target=run, daemon=True).start()

        # Use the same gate as world generation and sheet rendering. Reserve
        # under its lock so simultaneous requests cannot both start work.
        with self.gate.lock:
            if self.gate.occupant() is not None:
                self.gate.enqueue("candidate_search", job_id, start)
            else:
                self.gate.acquire("candidate_search", job_id, "candidate_search")
                start()
        with self.lock:
            return self._snapshot(job), 202


SEARCH_JOBS = SearchJobs()
