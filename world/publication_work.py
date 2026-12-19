"""The second, restartable part of a Studio build.

Only the products of the saved map are authoritative here. A process may
also have a warm simulation checkpoint to save. Losing it on quit costs
time on the next edit but cannot change which world we publish.
"""
from __future__ import annotations

from concurrent.futures import CancelledError, FIRST_COMPLETED, ThreadPoolExecutor, wait as futures_wait
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
import logging
import os
from pathlib import Path
import threading
from typing import Callable


@dataclass(frozen=True)
class Product:
    name: str
    reads: tuple[str, ...]
    write: Callable[[], None]


def run_products(products, *, inputs=(), cancelled=lambda: False, completed=lambda _name: None,
                 workers=3):
    """No worker waits on another worker. Reject typos and cycles before writing."""
    work = {p.name: p for p in products}
    if len(work) != len(products) or set(inputs).intersection(work):
        raise ValueError("Duplicate publication product")
    graph = TopologicalSorter()
    for product in products:
        missing = set(product.reads).difference(inputs, work)
        if missing:
            raise ValueError(f"Undeclared publication inputs: {sorted(missing)}")
        graph.add(product.name, *(name for name in product.reads if name in work))
    graph.prepare()
    running = {}
    ready = []
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='publish') as pool:
        while graph.is_active():
            if cancelled():
                raise CancelledError()
            ready.extend(graph.get_ready())
            while ready and len(running) < workers:
                name = ready.pop(0)
                running[pool.submit(copy_context().run, work[name].write)] = name
            done, _ = futures_wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
                name = running.pop(future)
                completed(name)
                graph.done(name)
    if cancelled():
        raise CancelledError()
