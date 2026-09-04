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
    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    psapi = ctypes.WinDLL("psapi.dll", use_last_error=True)
    current_process = kernel.GetCurrentProcess
    current_process.argtypes = []
    current_process.restype = ctypes.c_void_p
    memory_info = psapi.GetProcessMemoryInfo
    memory_info.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_ProcessMemoryCounters), ctypes.c_uint32,
    ]
    memory_info.restype = ctypes.c_int32
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    if not memory_info(current_process(), ctypes.byref(counters), counters.cb):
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
