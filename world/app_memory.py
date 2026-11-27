"""The whole app's memory, as the operating system's own monitor counts it.

The build window used to say "the worker is using 11 GB" while the Task
Manager said CartoVox was using 23.9 GB. Both were right about different
things: the figure was the server worker's working set, and the desktop app
is three kinds of process -- the window host (the launcher, which owns the
web view), the web view's own processes (WebView2's browser, renderer and GPU
processes on Windows; WebKit's WebContent, GPU and Networking services on
macOS; WebKitGTK's web process on Linux), and the server worker, which runs
the build on a thread. An author deciding whether to close other programs
needs the sum, with the build's share beside it.

Each process is counted the way the platform's monitor counts it, so the
total can be compared with what the author sees there: the private working
set on Windows (Task Manager's "Memory" column), the physical footprint on
macOS (Activity Monitor's "Memory"), resident minus shared pages on Linux.
Every reader is best-effort and answers None when it cannot read: memory
reporting must never fail a build.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: Set by desktop/lifecycle.py in the server worker it starts; its parent is
#: then the window host. A server run from source has no window of its own.
WORKER_ENV = "CARTOVOX_SERVER_WORKER"

#: What each platform's figure is, for the report and the dialog's tooltip.
MEASURE = {"win32": "private working set", "darwin": "physical footprint",
           "linux": "resident, not shared"}

_CACHE: Tuple[float, Optional[Dict[str, Any]]] = (0.0, None)
_CACHE_LOCK = threading.Lock()
_REFRESHING = False
_TTL_SECONDS = 2.0


# ---------------------------------------------------------------------------
# One process's figure
# ---------------------------------------------------------------------------

class _RusageInfoV2(ctypes.Structure):
    # Darwin's ``struct rusage_info_v2`` from <sys/resource.h>, read through
    # proc_pid_rusage; only ri_phys_footprint is used.
    _fields_ = [("ri_uuid", ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64) for name in (
            "ri_user_time", "ri_system_time", "ri_pkg_idle_wkups",
            "ri_interrupt_wkups", "ri_pageins", "ri_wired_size",
            "ri_resident_size", "ri_phys_footprint", "ri_proc_start_abstime",
            "ri_proc_exit_abstime", "ri_child_user_time", "ri_child_system_time",
            "ri_child_pkg_idle_wkups", "ri_child_interrupt_wkups",
            "ri_child_pageins", "ri_child_elapsed_abstime", "ri_diskio_bytesread",
            "ri_diskio_byteswritten")]


_RUSAGE_INFO_V2 = 2
_libsystem = None


def _darwin() -> Any:
    global _libsystem
    if _libsystem is None:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        lib.proc_pid_rusage.restype = ctypes.c_int
        lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.proc_listallpids.restype = ctypes.c_int
        lib.responsibility_get_pid_responsible_for_pid.argtypes = [ctypes.c_int]
        lib.responsibility_get_pid_responsible_for_pid.restype = ctypes.c_int
        lib.proc_listchildpids.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        lib.proc_listchildpids.restype = ctypes.c_int
        _libsystem = lib
    return _libsystem


def _darwin_footprint(pid: int) -> Optional[int]:
    info = _RusageInfoV2()
    if _darwin().proc_pid_rusage(int(pid), _RUSAGE_INFO_V2, ctypes.byref(info)) != 0:
        return None
    return int(info.ri_phys_footprint)


class _MemoryCountersEx2(ctypes.Structure):
    # Win32 PROCESS_MEMORY_COUNTERS_EX2 (Windows 10 1809 and later), whose
    # PrivateWorkingSetSize is Task Manager's "Memory" column.
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
        ("PrivateWorkingSetSize", ctypes.c_size_t),
        ("SharedCommitUsage", ctypes.c_uint64),
    ]


_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _windows_private_working_set(pid: int) -> Optional[int]:
    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    psapi = ctypes.WinDLL("psapi.dll", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_MemoryCountersEx2), ctypes.c_uint32]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int32
    handle = kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
    if not handle:
        return None
    try:
        counters = _MemoryCountersEx2()
        counters.cb = ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return int(counters.PrivateWorkingSetSize)
        # Older Windows refuses the larger structure: its commit charge is the
        # nearest figure it has.
        counters.cb = ctypes.sizeof(_MemoryCountersEx2) - 16
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return int(counters.PrivateUsage)
        return None
    finally:
        kernel.CloseHandle(handle)


def _linux_private_resident(pid: int) -> Optional[int]:
    with open(f"/proc/{int(pid)}/statm", encoding="ascii") as handle:
        fields = handle.read().split()
    page = os.sysconf("SC_PAGE_SIZE")
    return max(0, int(fields[1]) - int(fields[2])) * page


def process_bytes(pid: int) -> Optional[int]:
    """One process's memory as this platform's monitor shows it, or None."""
    try:
        if sys.platform == "win32":
            return _windows_private_working_set(pid)
        if sys.platform == "darwin":
            return _darwin_footprint(pid)
        return _linux_private_resident(pid)
    except (OSError, ValueError, AttributeError, IndexError):
        return None


# ---------------------------------------------------------------------------
# Which processes are the app's
# ---------------------------------------------------------------------------

class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32), ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260),
    ]


def _windows_parents() -> Dict[int, int]:
    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    kernel.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry32W)]
    kernel.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry32W)]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    snapshot = kernel.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return {}
    parents: Dict[int, int] = {}
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return parents


def _linux_parents() -> Dict[int, int]:
    parents: Dict[int, int] = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            parents[int(name)] = int(text.rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
    return parents


def _descendants(root: int, parents: Dict[int, int]) -> List[int]:
    children: Dict[int, List[int]] = {}
    for pid, parent in parents.items():
        if pid != parent:
            children.setdefault(parent, []).append(pid)
    found, stack = [], list(children.get(root, ()))
    while stack:
        pid = stack.pop()
        if pid in found or pid == root:
            continue
        found.append(pid)
        stack.extend(children.get(pid, ()))
    return found


def _darwin_responsible(host: int) -> List[int]:
    """The XPC services WebKit started for ``host``'s web view: launchd is
    their parent, the app that asked for them is their responsible process."""
    lib = _darwin()
    count = lib.proc_listallpids(None, 0)
    if count <= 0:
        return []
    pids = (ctypes.c_int * (count + 64))()
    count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
    return [int(pid) for pid in pids[:max(0, count)]
            if pid > 0 and pid != host
            and lib.responsibility_get_pid_responsible_for_pid(int(pid)) == host]


def _darwin_children(parent: int) -> List[int]:
    lib = _darwin()
    count = lib.proc_listchildpids(int(parent), None, 0)
    if count <= 0:
        return []
    pids = (ctypes.c_int * (count + 64))()
    count = lib.proc_listchildpids(int(parent), pids, ctypes.sizeof(pids))
    return [int(pid) for pid in pids[:max(0, count)] if pid > 0]


def helper_processes(worker: int) -> List[int]:
    """The processes the worker started for a build: its tile and region
    helpers. They belong to the build, not the window, although on Windows
    and Linux they descend from the window host, and on macOS the app is
    responsible for them. A Windows Ultra disc had 24 of them, about 5 GB,
    and the dialog called that the window's while the window used 21 MB."""
    try:
        if sys.platform == "darwin":
            found, stack = [], _darwin_children(worker)
            while stack:
                pid = stack.pop()
                if pid in found or pid == worker:
                    continue
                found.append(pid)
                stack.extend(_darwin_children(pid))
            return found
        parents = _windows_parents() if sys.platform == "win32" else _linux_parents()
        return _descendants(worker, parents)
    except (OSError, ValueError, AttributeError):
        return []


def window_processes(host: int, worker: int,
                     helpers: Iterable[int] = ()) -> List[int]:
    """The window host's other processes: its web view's, never the worker's
    or the build helpers the worker started."""
    try:
        if sys.platform == "darwin":
            found = _darwin_responsible(host)
        elif sys.platform == "win32":
            found = _descendants(host, _windows_parents())
        else:
            found = _descendants(host, _linux_parents())
    except (OSError, ValueError, AttributeError):
        return []
    skip = {host, worker, *helpers}
    return [pid for pid in found if pid not in skip]


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def _total(pids: Iterable[int]) -> Tuple[int, int]:
    total = counted = 0
    for pid in pids:
        value = process_bytes(pid)
        if value is not None:
            total += value
            counted += 1
    return total, counted


def measure() -> Dict[str, Any]:
    """The app's footprint now: the build's (this process and the helpers it
    started), the window's (its host and the web view's processes) and their
    sum.

    Outside the desktop app (a server run from source, a test) there is no
    window to count, and ``window_bytes`` is None.
    """
    worker = os.getpid()
    worker_bytes = process_bytes(worker)
    helpers = helper_processes(worker)
    helper_bytes, helper_count = _total(helpers)
    if worker_bytes is not None:
        worker_bytes += helper_bytes
    window_bytes: Optional[int] = None
    processes = 1 + helper_count
    if os.environ.get(WORKER_ENV) == "1":
        host = os.getppid()
        if host > 1:
            web, counted = _total(window_processes(host, worker, helpers))
            host_bytes = process_bytes(host)
            if host_bytes is not None:
                window_bytes = host_bytes + web
                processes += 1 + counted
    app = None if worker_bytes is None else worker_bytes + (window_bytes or 0)
    return {
        "app_bytes": app,
        "worker_bytes": worker_bytes,
        "window_bytes": window_bytes,
        "helper_count": helper_count,
        "processes": processes,
        "measure": MEASURE.get(sys.platform, MEASURE["linux"]),
    }


def _measure_safe() -> Dict[str, Any]:
    try:
        return measure()
    except Exception:  # noqa: BLE001 - a memory reading never fails a status poll
        return {"app_bytes": None, "worker_bytes": None, "window_bytes": None,
                "helper_count": 0, "processes": 0, "measure": MEASURE.get(sys.platform, "")}


def _refresh_cache_background() -> None:
    global _CACHE, _REFRESHING
    try:
        reading = _measure_safe()
        with _CACHE_LOCK:
            _CACHE = (time.monotonic(), reading)
    finally:
        with _CACHE_LOCK:
            _REFRESHING = False


def measure_cached() -> Dict[str, Any]:
    """``measure()``, re-read at most every couple of seconds: every open
    dashboard polls the job status about once a second, and listing every
    process on the machine is not free. Once a first reading exists, refreshes
    run on a background thread so status polls never block on OS process scans."""
    global _CACHE, _REFRESHING
    now = time.monotonic()
    with _CACHE_LOCK:
        stamp, reading = _CACHE
        if reading is not None and now - stamp < _TTL_SECONDS:
            return reading
        if reading is not None:
            if not _REFRESHING:
                _REFRESHING = True
                threading.Thread(target=_refresh_cache_background,
                                 name="cartovox-app-memory", daemon=True).start()
            return reading
    reading = _measure_safe()
    with _CACHE_LOCK:
        _CACHE = (time.monotonic(), reading)
    return reading
