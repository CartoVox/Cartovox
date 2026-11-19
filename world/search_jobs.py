"""Bounded, process-local progressive candidate searches; no saved-world writes.

A poll answers with what changed since the revision the browser last saw
(``since``): the fields that changed, the shortlist's order, and only the
shortlist rows that are new -- with their picture -- or changed, without it.
Every poll used to resend the whole shortlist, pictures and all: about 200 KB
a poll and some 6 MB over one Thorough search. ``since`` 0, or no ``since``,
is the whole state, as before.
"""
from __future__ import annotations

import copy
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable

from .jobs import MEMORY_GATE

#: Sent on every poll, changed or not: small, and what a poll is for.
ALWAYS = ("job_id", "status", "completed")


class SearchJobs:
    def __init__(self, gate=None):
        self.gate = gate or MEMORY_GATE
        self.lock = threading.RLock()
        self.jobs = OrderedDict()
        self.gate.describe_with("candidate_search", self.describe)

    def describe(self, job_id):
        """This search as a job waiting behind it shows it
        (jobs.MemoryGate.occupant_card): seeds checked of the budget."""
        with self.lock:
            job = self.jobs.get(str(job_id))
            if job is None:
                return None
            fields = {key: value for key, (value, _rev) in job["fields"].items()}
            completed, budget = fields.get("completed") or 0, fields.get("budget") or 0
            return {"kind": "candidate_search", "status": fields.get("status"),
                    "completed": completed, "budget": budget,
                    "progress": round(100.0 * completed / budget, 1) if budget else None,
                    "started_at": job.get("started_at")}

    def poll(self, job_id, *, cancel=False, since=0):
        with self.lock:
            job = self.jobs.get(str(job_id))
            if job is None:
                return {"error": "This candidate search expired. Search again."}, 404
            job["seen"] = time.monotonic()
            if cancel and self._status(job) in ("running", "queued"):
                self._update(job, {"status": "cancelled"})
                self.gate.cancel_pending("candidate_search", job["job_id"])
            snapshot = self._snapshot(job, since)
        return self._with_queue(job, snapshot), 200

    def _with_queue(self, job, snapshot):
        """A queued search says how long it has waited and what it waits
        behind (jobs.MemoryGate.occupant_card). Called with no lock held."""
        if snapshot.get("status") == "queued" and job.get("queued_at"):
            snapshot["queue"] = {
                "waited": round(max(0.0, time.time() - job["queued_at"]), 1),
                "behind": self.gate.occupant_card()}
        return snapshot

    @staticmethod
    def _status(job):
        return job["fields"]["status"][0]

    @staticmethod
    def _update(job, data):
        """Take a progress report or a result in, noting what changed."""
        job["rev"] += 1
        rev = job["rev"]
        fields = job["fields"]
        for key, value in data.items():
            if key == "results":
                continue
            if key not in fields or fields[key][0] != value:
                fields[key] = (copy.deepcopy(value), rev)
        if "results" not in data:
            return
        order = []
        for row in data["results"] or []:
            seed = row.get("choice_id", row.get("seed"))
            body = {key: value for key, value in row.items() if key != "thumbnail"}
            picture = (row["thumbnail"],) if "thumbnail" in row else ()
            entry = job["rows"].get(seed)
            if entry is None or entry["picture"] != picture:
                job["rows"][seed] = {"row": copy.deepcopy(body), "picture": picture,
                                     "first": rev, "changed": rev}
            elif entry["row"] != body:
                entry.update(row=copy.deepcopy(body), changed=rev)
            order.append(seed)
        # A poll only sees the current shortlist. If a card leaves and
        # returns, a browser may have missed its earlier appearance entirely.
        job["rows"] = {seed: job["rows"][seed] for seed in order}
        job["order"] = order

    @staticmethod
    def _snapshot(job, since=0):
        try:
            since = max(0, int(since or 0))
        except (TypeError, ValueError):
            since = 0
        out = {"rev": job["rev"]}
        for key, (value, rev) in job["fields"].items():
            if rev > since or key in ALWAYS:
                out[key] = copy.deepcopy(value)
        results = []
        for seed in job["order"]:
            entry = job["rows"][seed]
            if entry["first"] > since:
                results.append({**copy.deepcopy(entry["row"]),
                                **({"thumbnail": entry["picture"][0]}
                                   if entry["picture"] else {})})
            elif entry["changed"] > since:
                results.append(copy.deepcopy(entry["row"]))
        out["order"] = list(job["order"])
        out["results"] = results
        return out

    def launch(self, runner: Callable):
        with self.lock:
            for job in self.jobs.values():
                if self._status(job) in ("running", "queued"):
                    if time.monotonic() - job["seen"] > 30:
                        self._update(job, {"status": "cancelled"})
                        self.gate.cancel_pending("candidate_search", job["job_id"])
                    else:
                        return {"error": "A candidate search is already running."}, 409
            while len(self.jobs) >= 8:
                self.jobs.popitem(last=False)
            job_id = uuid.uuid4().hex
            job = {"job_id": job_id, "seen": time.monotonic(), "rev": 0,
                   "fields": {}, "rows": {}, "order": []}
            self._update(job, {"job_id": job_id, "status": "queued",
                               "completed": 0, "results": []})
            self.jobs[job_id] = job

        def cancelled():
            with self.lock:
                if time.monotonic() - job["seen"] > 30 and self._status(job) != "cancelled":
                    self._update(job, {"status": "cancelled"})
                return self._status(job) == "cancelled"

        def progress(data):
            with self.lock:
                if not cancelled():
                    self._update(job, data)

        def run():
            from .allocator import allocation_scope
            try:
                with allocation_scope():
                    if cancelled():
                        return
                    with self.lock:
                        job["started_at"] = time.time()
                        self._update(job, {"status": "running"})
                    result = runner(progress, cancelled)
                    with self.lock:
                        if not cancelled():
                            self._update(job, {**result, "status": "completed",
                                               "completed": result["budget"]})
            except InterruptedError:
                with self.lock:
                    self._update(job, {"status": "cancelled"})
            except Exception as error:
                with self.lock:
                    self._update(job, {"status": "failed", "error": str(error)})
            finally:
                self.gate.release("candidate_search", job_id)

        def start():
            threading.Thread(target=run, daemon=True).start()

        # Use the same gate as world generation and sheet rendering. Reserve
        # under its lock so simultaneous requests cannot both start work.
        # Background plate drawing does not hold a search back: it pauses
        # until the search is done (jobs.YIELDING_KINDS).
        with self.gate.lock:
            if self.gate.blocker("candidate_search") is not None:
                job["queued_at"] = time.time()
                self.gate.enqueue("candidate_search", job_id, start, "candidate_search")
            else:
                self.gate.acquire("candidate_search", job_id, "candidate_search")
                start()
        with self.lock:
            snapshot = self._snapshot(job)
        return self._with_queue(job, snapshot), 202


SEARCH_JOBS = SearchJobs()
