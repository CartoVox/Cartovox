"""Peak resident memory on the supported desktop platforms, in MiB."""

from __future__ import annotations

import ctypes
import sys


class _ProcessMemoryCounters(ctypes.Structure):
    # Win32 PROCESS_MEMORY_COUNTERS: DWORD stays 32-bit on 64-bit Windows;
    # SIZE_T follows the process pointer width. PeakWorkingSetSize is bytes.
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
    ]


def _windows_peak_working_set_bytes() -> int:
    memory_info, process = _windows_memory_info()
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    if not memory_info(process, ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(counters.PeakWorkingSetSize)


def peak_rss_mb() -> float:
    """Return the process high-water mark without a Unix-only import on Windows."""
    if sys.platform == "win32":
        return _windows_peak_working_set_bytes() / 1024 ** 2

    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes; Linux reports KiB.
    return float(usage) / (1024 ** 2 if sys.platform == "darwin" else 1024)


class _ProcTaskInfo(ctypes.Structure):
    # Darwin's ``struct proc_taskinfo`` from <libproc.h>; only the resident
    # size is read, but the layout has to be complete for the copy to fit.
    _fields_ = [
        ("pti_virtual_size", ctypes.c_uint64),
        ("pti_resident_size", ctypes.c_uint64),
        ("pti_total_user", ctypes.c_uint64),
        ("pti_total_system", ctypes.c_uint64),
        ("pti_threads_user", ctypes.c_uint64),
        ("pti_threads_system", ctypes.c_uint64),
        ("pti_policy", ctypes.c_int32),
        ("pti_faults", ctypes.c_int32),
        ("pti_pageins", ctypes.c_int32),
        ("pti_cow_faults", ctypes.c_int32),
        ("pti_messages_sent", ctypes.c_int32),
        ("pti_messages_received", ctypes.c_int32),
        ("pti_syscalls_mach", ctypes.c_int32),
        ("pti_syscalls_unix", ctypes.c_int32),
        ("pti_csw", ctypes.c_int32),
        ("pti_threadnum", ctypes.c_int32),
        ("pti_numrunning", ctypes.c_int32),
        ("pti_priority", ctypes.c_int32),
    ]


_PROC_PIDTASKINFO = 4


def _darwin_resident_bytes() -> int:
    import os

    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    info = _ProcTaskInfo()
    size = libproc.proc_pidinfo(
        os.getpid(), _PROC_PIDTASKINFO, ctypes.c_uint64(0),
        ctypes.byref(info), ctypes.sizeof(info))
    if size < ctypes.sizeof(info):
        raise OSError("proc_pidinfo did not fill proc_taskinfo")
    return int(info.pti_resident_size)


_WINDOWS_MEMORY_INFO = None


def _windows_memory_info():
    """GetProcessMemoryInfo and this process's handle, bound once.

    Binding them per reading loaded kernel32 and psapi again every time: a
    Windows Full build made some 8,600 LoadLibrary calls this way, about
    thirty seconds of thread time (1.1.3 G8, owner's profile).
    """
    global _WINDOWS_MEMORY_INFO
    if _WINDOWS_MEMORY_INFO is None:
        kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        psapi = ctypes.WinDLL("psapi.dll", use_last_error=True)
        memory_info = psapi.GetProcessMemoryInfo
        memory_info.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_ProcessMemoryCounters), ctypes.c_uint32,
        ]
        memory_info.restype = ctypes.c_int32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        # The current-process pseudo-handle is a constant; it needs no closing.
        _WINDOWS_MEMORY_INFO = (memory_info, kernel.GetCurrentProcess())
    return _WINDOWS_MEMORY_INFO


def _windows_working_set_bytes() -> int:
    memory_info, process = _windows_memory_info()
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    if not memory_info(process, ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(counters.WorkingSetSize)


def current_rss_bytes() -> int:
    """The process's resident memory right now, or 0 if it cannot be read.

    ``peak_rss_mb`` answers "how much did it need"; this answers "how much is
    it holding at this moment", which is what a progress line needs when an
    author is deciding whether a slow plate is working or paging.
    """
    try:
        if sys.platform == "win32":
            return _windows_working_set_bytes()
        if sys.platform == "darwin":
            return _darwin_resident_bytes()
        with open("/proc/self/statm", "r", encoding="ascii") as handle:
            pages = int(handle.read().split()[1])
        import os

        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        return 0
