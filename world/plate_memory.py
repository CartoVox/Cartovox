"""What an atlas plate will cost, and what to do when the machine cannot pay it.

A publication continent plate is a large allocation.  At the default 4,200 px
delivered width and a supersampling factor of 3, a crop only slightly taller
than it is wide produces a 12,600 x 13,422 working surface -- 169 million
supersampled pixels, and the renderer then held a dozen full-size float planes
over it at once: roughly 42 GB.  A tester's Windows run died on exactly that,
after the complete simulation and forty-three minutes of work, with

    Unable to allocate 1.89 GiB for an array with shape (13422, 12600, 3)

and lost the whole generation.

Three things were missing and are supplied here:

* a memory reading that works on Windows, not only on Unix;
* a *preflight*, run before the first supersampled plane is allocated, that
  says what the plate will cost and what to do about it;
* a bound on the delivered dimensions, so an extreme crop cannot ask for a
  surface no machine would have.

**Why the plate is made smaller rather than rendered in tiles.**  Tiling is the
better answer in general and the register asks for it first, but this renderer
cannot be tiled without being rewritten: the wash, the brush texture and the
paper tooth are noise fields generated over the whole plate, the coastline,
rivers and every symbol are measured off distance fields flooded across the
whole plate, and label placement solves for the whole sheet at once.  Cutting
it into tiles would change the picture, not just the memory profile.  Reducing
the working surface leaves the same drawing, slightly softer, and the register
accepts that as the fallback provided it is reported -- so it is reported, in
the generation log, in ``world_summary.json`` and on the plate's own record.
"""

from __future__ import annotations

import dataclasses
import functools
import os
import re
import subprocess
import sys
import time


# Bytes of memory per supersampled pixel, measured rather than guessed: the
# physical footprint a plate adds while it is drawn, in sixteen renders of
# seven plates of a Full world from 1,200 to 4,800 px at factors 1 to 3
# (61 to 89 bytes; the 95th percentile, 89, times 1.25). Since the atlas
# composites in row bands and hands back the planes it frees, a plate holds
# far fewer whole planes than the dozen this number once priced at 250
# (docs/scientific-evidence/memory-followups-2026-10-15).
BYTES_PER_SUPERSAMPLED_PX = 112

# One float RGB plane, which is the allocation that actually raised the
# tester's MemoryError. Reported alongside the peak so a log line can be
# checked against a traceback.
BYTES_PER_SUPERSAMPLED_PX_RGB = 12

# Never reduce a normally-proportioned plate below this: past it the sheet
# stops being a deliverable and the author is better served by an honest
# report of what it would have cost.
MIN_PLATE_WIDTH = 1200

# The hard floor, used only for a plate whose crop is so far from square that
# bounding its long edge already took it under MIN_PLATE_WIDTH.
FLOOR_PLATE_WIDTH = 200

# Delivered widths step in hundreds so that a re-run on a machine with a
# slightly different amount of memory free lands on the same number.
WIDTH_STEP = 100


def source_grid_limit(source_shape: tuple[int, int] | None) -> int:
    """A coarse world's automatic mapped long edge, independent of host RAM.

    Full's 1440 x 720 source retains publication dimensions. Sketch and
    Quick use 1200 and 2400 px respectively: the same three-sample finish,
    with a smaller mapped surface appropriate to the saved source. Its paper
    caption is added afterwards and reported separately. This is
    a drawing limit, never a claim of finer simulation cells.
    """
    if source_shape is None:
        return 0
    rows, cols = map(int, source_shape)
    if min(rows, cols) < 1:
        raise ValueError("A plate needs a positive source grid")
    ratio = min(rows / 720., cols / 1440.)
    if ratio >= 1:
        return 0
    return max(MIN_PLATE_WIDTH, int(4800 * ratio) // WIDTH_STEP * WIDTH_STEP)


def saved_plate_width(world_dir: str, plate: dict) -> int | None:
    """Read an existing edition's delivered width, including legacy records.

    Older summaries kept the requested width even after a memory reduction.
    Its sheet is the authoritative size when making its companion or updating
    lettering; a new coarse-grid policy must not quietly shrink that edition.
    """
    from PIL import Image
    from .sheet_files import find_sheet
    stem = os.path.basename(str(plate.get("file") or ""))
    candidates = [find_sheet(os.path.join(world_dir, "plates", stem)),
                  find_sheet(os.path.join(world_dir, "plates", stem + "-unlabelled"))]
    for path in filter(None, candidates):
        try:
            with Image.open(path) as image:
                return int(image.width)
        except (OSError, ValueError):
            continue
    return None


# The fields that describe a plate well enough to render it later. Kept here
# because both the pause path and the out-of-memory path record the same shape.
PLATE_RECORD_KEYS = ("kind", "file", "title", "mode", "region", "width_px",
                     "why", "label_output", "deferred_reason", "subject",
                     "realm_subject", "realm_id", "custom_bounds", "projection", "world_format",
                     # The author's plate edits (world/atlas_plate_edits.py).
                     "added_plate", "rotation", "planned_region", "plate_edits")


def deferred_plate(plate: dict, reason: str = "") -> dict:
    """A plate reduced to the record that can rebuild it later."""
    from .atlas_subjects import subject_record
    record = {key: value for key, value in subject_record(plate).items()
              if key in PLATE_RECORD_KEYS}
    if reason:
        record["deferred_reason"] = reason
    return record


def out_of_memory_note(error: BaseException) -> str:
    """One line an author can act on, from an allocation failure.

    NumPy raises ``_ArrayMemoryError``, which subclasses ``MemoryError`` and
    carries the shape it could not allocate; a bare ``MemoryError`` carries
    nothing. Either way the answer is the same, so say it either way.
    """
    detail = str(error).strip()
    return ("not enough memory for this plate"
            + (f" ({detail})" if detail else "")
            + " — it was left for later and can be retried at Draft quality")


def windows_memory_status():
    """Windows' own memory counts, or None when they cannot be read."""
    import ctypes

    class _Status(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = _Status()
    status.dwLength = ctypes.sizeof(_Status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return status


def _windows_memory() -> tuple[int, int]:
    status = windows_memory_status()
    if status is None:
        return 0, 0
    return int(status.ullAvailPhys), int(status.ullTotalPhys)


def _linux_memory() -> tuple[int, int]:
    fields = {}
    with open("/proc/meminfo", "r", encoding="ascii", errors="replace") as handle:
        for line in handle:
            name, _, rest = line.partition(":")
            match = re.search(r"(\d+)", rest)
            if match:
                fields[name.strip()] = int(match.group(1)) * 1024
    total = fields.get("MemTotal", 0)
    # MemAvailable is the kernel's own estimate of what a new allocation can
    # actually get, which is the question being asked. MemFree is not: it
    # excludes reclaimable page cache and reads far too pessimistically.
    available = fields.get("MemAvailable", fields.get("MemFree", 0))
    from .machine import group_memory
    capped = group_memory()
    if capped:
        available = min(available, capped[0])
        total = min(total, capped[1]) if total else capped[1]
    return available, total


@functools.cache
def _macos_installed() -> int:
    """The installed memory, read once: it does not change while CartoVox runs."""
    try:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (ValueError, OSError, AttributeError):
        pass
    try:
        return int(subprocess.run(
            ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
            timeout=5).stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


@functools.cache
def _mach_vm_reader():
    """A reader of the kernel's VM counters through libSystem, or ``None``.

    ``host_statistics64(HOST_VM_INFO64)`` returns the same counters ``vm_stat``
    prints, in about a microsecond instead of a fork that takes 5 ms in a small
    process and far longer inside the server. Built once: ``mach_host_self``
    hands out a send right per call, so the port is taken once and kept.
    """
    import ctypes
    import ctypes.util

    natural = ctypes.c_uint32
    u64 = ctypes.c_uint64

    class _VMStatistics64(ctypes.Structure):
        # mach/vm_statistics.h, struct vm_statistics64 (aligned(8)).
        _fields_ = [
            ("free_count", natural), ("active_count", natural),
            ("inactive_count", natural), ("wire_count", natural),
            ("zero_fill_count", u64), ("reactivations", u64),
            ("pageins", u64), ("pageouts", u64), ("faults", u64),
            ("cow_faults", u64), ("lookups", u64), ("hits", u64),
            ("purges", u64),
            ("purgeable_count", natural), ("speculative_count", natural),
            ("decompressions", u64), ("compressions", u64),
            ("swapins", u64), ("swapouts", u64),
            ("compressor_page_count", natural), ("throttled_count", natural),
            ("external_page_count", natural), ("internal_page_count", natural),
            ("total_uncompressed_pages_in_compressor", u64),
        ]

    path = ctypes.util.find_library("System") or "/usr/lib/libSystem.B.dylib"
    lib = ctypes.CDLL(path, use_errno=True)
    lib.mach_host_self.restype = ctypes.c_uint32
    lib.mach_host_self.argtypes = []
    lib.host_statistics64.restype = ctypes.c_int
    lib.host_statistics64.argtypes = [ctypes.c_uint32, ctypes.c_int,
                                      ctypes.c_void_p, ctypes.POINTER(natural)]
    lib.host_page_size.restype = ctypes.c_int
    lib.host_page_size.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_size_t)]
    host = lib.mach_host_self()
    page_size = ctypes.c_size_t(0)
    if lib.host_page_size(host, ctypes.byref(page_size)) != 0 or not page_size.value:
        return None
    page = int(page_size.value)
    host_vm_info64 = 4
    count_words = ctypes.sizeof(_VMStatistics64) // ctypes.sizeof(ctypes.c_int32)

    def read() -> int | None:
        info = _VMStatistics64()
        count = natural(count_words)
        if lib.host_statistics64(host, host_vm_info64, ctypes.byref(info),
                                 ctypes.byref(count)) != 0:
            return None
        # vm_stat prints "Pages free" as free_count - speculative_count and
        # "Pages speculative" separately, so free + inactive + speculative +
        # purgeable there is free_count + inactive_count + purgeable_count.
        return page * (int(info.free_count) + int(info.inactive_count)
                       + int(info.purgeable_count))

    return read


def _macos_available_from_vm_stat() -> int | None:
    """The fallback: parse ``vm_stat`` output, the reading before 1.3.1."""
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True,
                             timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    page = 4096
    header = re.search(r"page size of (\d+) bytes", out)
    if header:
        page = int(header.group(1))
    counts = {}
    for line in out.splitlines():
        name, _, rest = line.partition(":")
        match = re.search(r"(\d+)", rest)
        if match:
            counts[name.strip().lower()] = int(match.group(1))
    # Free, inactive, speculative and purgeable pages are all obtainable by a
    # large new allocation on Darwin; wired and active pages are not.
    return page * sum(counts.get(key, 0) for key in (
        "pages free", "pages inactive", "pages speculative", "pages purgeable"))


def _macos_available() -> int | None:
    try:
        reader = _mach_vm_reader()
        if reader is not None:
            available = reader()
            if available is not None:
                return available
    except Exception:  # an odd libSystem: fall back to the command
        pass
    return _macos_available_from_vm_stat()


# One reading serves every caller for about a second: a creation checklist
# asks a dozen times in one request, and free memory does not move that fast.
_MACOS_MEMO_SECONDS = 1.0
_macos_memo: tuple[float, tuple[int, int]] | None = None


def _macos_memory() -> tuple[int, int]:
    global _macos_memo
    now = time.monotonic()
    memo = _macos_memo
    if memo is not None and now - memo[0] < _MACOS_MEMO_SECONDS:
        return memo[1]
    total = _macos_installed()
    available = _macos_available()
    if available is None:
        return 0, total
    reading = (int(available), int(total))
    _macos_memo = (now, reading)
    return reading


def machine_memory() -> tuple[int, int]:
    """Return ``(available, total)`` bytes of physical memory, or ``(0, 0)``.

    Zero means "could not tell", and every caller treats that as "do not
    guess": the plate is bounded by its dimensions only.
    """
    try:
        if sys.platform.startswith("win"):
            return _windows_memory()
        if sys.platform.startswith("linux"):
            return _linux_memory()
        if sys.platform == "darwin":
            return _macos_memory()
        return _linux_memory()
    except Exception:
        return 0, 0


def memory_budget_bytes(headroom: float = 0.70) -> int:
    """How much of the machine a single plate may use, or 0 if unknown.

    Measured against what is *free*, not what is installed: the simulation
    itself is still resident when the atlas runs, and so is everything else
    the author has open.
    """
    available, total = machine_memory()
    if available <= 0 and total <= 0:
        return 0
    headroom = max(0.1, min(0.95, float(headroom)))
    if available <= 0:
        available = int(total * 0.55)
    return int(available * headroom)


def estimate_peak_bytes(width_px: int, rows: int, cols: int,
                        supersample: int) -> int:
    """Deterministic estimate of the renderer's peak for one plate."""
    width_px = max(1, int(width_px))
    supersample = max(1, int(supersample))
    height_px = plate_height(width_px, rows, cols)
    return width_px * supersample * height_px * supersample * BYTES_PER_SUPERSAMPLED_PX


def plate_height(width_px: int, rows: int, cols: int) -> int:
    """The delivered height that a crop of ``rows x cols`` cells implies."""
    return max(1, int(int(width_px) * max(1, int(rows)) / max(1, int(cols))))


@dataclasses.dataclass(frozen=True)
class PlatePlan:
    """What will actually be rendered, and why it differs from the request."""

    width_px: int
    supersample: int
    height_px: int
    peak_bytes: int
    requested_width_px: int
    requested_supersample: int
    requested_peak_bytes: int
    budget_bytes: int
    reasons: tuple[str, ...] = ()
    requested_height_px: int = 0
    source_grid: tuple[int, int] | None = None
    source_max_dimension: int = 0

    @property
    def reduced(self) -> bool:
        return bool(self.reasons)

    def as_dict(self) -> dict:
        return {
            "width_px": self.width_px,
            "height_px": self.height_px,
            "supersample": self.supersample,
            "estimated_peak_bytes": self.peak_bytes,
            "estimated_peak_gb": round(self.peak_bytes / 1e9, 2),
            "requested_width_px": self.requested_width_px,
            "requested_height_px": self.requested_height_px,
            "requested_supersample": self.requested_supersample,
            "requested_peak_gb": round(self.requested_peak_bytes / 1e9, 2),
            "budget_bytes": self.budget_bytes,
            "budget_gb": round(self.budget_bytes / 1e9, 2) if self.budget_bytes else None,
            "reduced": self.reduced,
            "reasons": list(self.reasons),
            **({"source_grid": {"width": self.source_grid[1], "height": self.source_grid[0]},
                "source_max_dimension": self.source_max_dimension}
               if self.source_grid else {}),
        }

    def describe(self) -> str:
        line = (f"atlas plate {self.width_px}x{self.height_px} at supersample "
                f"{self.supersample} needs about "
                f"{self.peak_bytes / 1e9:.1f} GB")
        if self.budget_bytes:
            line += f" of the {self.budget_bytes / 1e9:.1f} GB budgeted for it"
        if self.reasons:
            line += " — reduced: " + "; ".join(self.reasons)
        return line


def plan_plate(width_px: int, rows: int, cols: int, supersample: int,
               budget_bytes: int = 0, max_dimension: int = 12000,
               min_width: int = MIN_PLATE_WIDTH, *,
               source_shape: tuple[int, int] | None = None) -> PlatePlan:
    """Choose a plate size that will fit, and say what was given up.

    Deterministic in its arguments: the same request against the same budget
    always produces the same plate, so a re-run is reproducible and a reduced
    plate can be re-rendered later at exactly the size it was rendered at.

    With an ample budget this returns the request untouched, so a world whose
    plates already fit renders byte for byte as before.
    """
    requested_width = max(1, int(width_px))
    requested_ss = max(1, int(supersample))
    budget = max(0, int(budget_bytes))
    reasons: list[str] = []

    width, ss = requested_width, requested_ss
    requested_peak = estimate_peak_bytes(requested_width, rows, cols, requested_ss)
    source_limit = source_grid_limit(source_shape)
    metadata = {"requested_height_px": plate_height(requested_width, rows, cols),
                "source_grid": source_shape, "source_max_dimension": source_limit}

    # 1. Bound the delivered sheet. A tall crop turns a nominal 4,200 px width
    #    into a taller sheet than that, and nothing in the pipeline capped it.
    #    Scaling the width down keeps the whole mapped landmass and its aspect;
    #    it only draws it smaller. Cropping it or squashing it would be the two
    #    ways of getting this wrong.
    max_dimension = max(FLOOR_PLATE_WIDTH, int(max_dimension))
    source_bounded = bool(source_limit and source_limit < max_dimension)
    if source_bounded:
        max_dimension = source_limit
    height = plate_height(width, rows, cols)
    if max(width, height) > max_dimension:
        scale = max_dimension / float(max(width, height))
        capped = max(FLOOR_PLATE_WIDTH,
                     int(width * scale) // WIDTH_STEP * WIDTH_STEP)
        if capped < width:
            reasons.append(
                (f"source grid {source_shape[1]}x{source_shape[0]} bounds "
                 if source_bounded else "")
                + f"mapped size to {max_dimension} px on the long edge "
                f"(width {width} -> {capped})")
            width = capped
        if max(width, plate_height(width, rows, cols)) > max_dimension:
            # A crop this far from square cannot be drawn within the bound
            # without cutting the landmass out of it, which is not a trade the
            # renderer gets to make silently.
            reasons.append(
                f"crop is {plate_height(width, rows, cols) / max(1, width):.0f}:1; "
                f"the long edge stays above {max_dimension} px")

    # An already-bounded plate is allowed to be reduced further for memory; a
    # normally-sized one stops at the smallest width still worth delivering.
    memory_floor = min_width if width >= min_width else FLOOR_PLATE_WIDTH

    if budget <= 0:
        height = plate_height(width, rows, cols)
        return PlatePlan(width, ss, height,
                         estimate_peak_bytes(width, rows, cols, ss),
                         requested_width, requested_ss, requested_peak,
                         budget, tuple(reasons), **metadata)

    # 2. Supersampling costs quadratically and only affects edge cleanliness,
    #    so it is the first thing to give up.
    while ss > 1 and estimate_peak_bytes(width, rows, cols, ss) > budget:
        ss -= 1
    if ss != requested_ss:
        reasons.append(f"supersample {requested_ss} -> {ss}")

    # 3. Then the plate itself, in one step computed from the overshoot rather
    #    than by looping down from the request, so the answer does not depend
    #    on how far over budget the machine happened to be.
    peak = estimate_peak_bytes(width, rows, cols, ss)
    if peak > budget and width > memory_floor:
        shrink = (budget / float(peak)) ** 0.5
        target = max(memory_floor, int(width * shrink) // WIDTH_STEP * WIDTH_STEP)
        # Integer flooring of the height can leave the estimate a hair over.
        while (target > memory_floor
               and estimate_peak_bytes(target, rows, cols, ss) > budget):
            target -= WIDTH_STEP
        target = max(memory_floor, target)
        if target < width:
            reasons.append(f"plate width {width} -> {target} px")
            width = target

    height = plate_height(width, rows, cols)
    peak = estimate_peak_bytes(width, rows, cols, ss)
    if peak > budget:
        # Everything that could be given up has been. Say so rather than
        # letting the allocation fail with no explanation.
        reasons.append(
            f"still needs {peak / 1e9:.1f} GB at the smallest usable size")
    return PlatePlan(width, ss, height, peak, requested_width, requested_ss,
                     requested_peak, budget, tuple(reasons), **metadata)
