"""What this computer lets CartoVox use: its processors and its memory limit.

A process can be allowed less than the machine has: ``taskset`` or a
scheduler pins it to a few processors, and a Linux container, systemd slice
or sandbox caps its memory. ``os.cpu_count()`` and ``/proc/meminfo`` still
report the whole machine there, so pools sized from them start more workers
than there are processors, and a build admitted on the machine's free memory
is killed at the container's limit.
"""
from __future__ import annotations

import functools
import os
from pathlib import Path
from typing import Optional, Tuple

CGROUP_ROOT = Path("/sys/fs/cgroup")


def cpu_count() -> int:
    """The processors this process may run on, never less than one."""
    installed = os.cpu_count() or 1
    try:
        allowed = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):  # macOS and Windows
        return installed
    return max(1, min(installed, allowed)) if allowed else installed


@functools.cache
def _memory_groups() -> Tuple[Path, ...]:
    """This process's control group and its parents, nearest first."""
    try:
        lines = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
    except (OSError, ValueError):
        return ()
    own = next((line[3:] for line in lines if line.startswith("0::")), None)
    if own is None:  # Not the unified hierarchy.
        return ()
    group = CGROUP_ROOT / own.strip("/")
    found = []
    while group != CGROUP_ROOT and CGROUP_ROOT in group.parents:
        found.append(group)
        group = group.parent
    # Inside a container the namespace's root is the group with the limit.
    return (*found, CGROUP_ROOT)


def group_memory(groups: Optional[Tuple[Path, ...]] = None) -> Optional[Tuple[int, int]]:
    """``(available, limit)`` bytes of the tightest memory cap, or None.

    File cache is counted as available: the kernel takes it back before it
    refuses an allocation, as ``MemAvailable`` assumes for the whole machine.
    """
    tightest = None
    for group in _memory_groups() if groups is None else groups:
        try:
            raw = (group / "memory.max").read_text(encoding="ascii").strip()
            if raw == "max":
                continue
            limit = int(raw)
            used = int((group / "memory.current").read_text(encoding="ascii"))
            for line in (group / "memory.stat").read_text(encoding="ascii").splitlines():
                name, _, value = line.partition(" ")
                if name in ("active_file", "inactive_file", "slab_reclaimable"):
                    used -= int(value)
        except (OSError, ValueError):
            continue
        room = max(0, min(limit, limit - used))
        if tightest is None:
            tightest = (room, limit)
        else:
            tightest = (min(tightest[0], room), min(tightest[1], limit))
    return tightest
