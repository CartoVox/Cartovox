"""Cross-platform contracts for the memory diagnostics used during rendering."""

import builtins
import ctypes
import sys
from types import SimpleNamespace

import pytest

from world import process_memory


@pytest.fixture(autouse=True)
def fresh_windows_binding(monkeypatch):
    # The Windows calls are bound once per process; each test fakes its own.
    monkeypatch.setattr(process_memory, "_WINDOWS_MEMORY_INFO", None)


def test_windows_reports_peak_bytes_without_resource(monkeypatch):
    handle = (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1
    original_import = builtins.__import__

    def no_resource(name, *args, **kwargs):
        if name == "resource":
            raise ModuleNotFoundError("No module named 'resource'")
        return original_import(name, *args, **kwargs)

    def current_process():
        return handle

    def memory_info(process, counters_pointer, size):
        assert process == handle
        counters = ctypes.cast(
            counters_pointer,
            ctypes.POINTER(process_memory._ProcessMemoryCounters),
        ).contents
        assert size == counters.cb == 8 + 8 * ctypes.sizeof(ctypes.c_size_t)
        # Exercise values above 32 bits and distinguish peak from current use.
        counters.PeakWorkingSetSize = 5 * 1024 ** 3
        counters.WorkingSetSize = 128 * 1024 ** 2
        return 1

    def load_library(name, *, use_last_error):
        assert use_last_error is True
        return {
            "kernel32.dll": SimpleNamespace(GetCurrentProcess=current_process),
            "psapi.dll": SimpleNamespace(GetProcessMemoryInfo=memory_info),
        }[name]

    monkeypatch.setattr(builtins, "__import__", no_resource)
    monkeypatch.setattr(process_memory, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinDLL", load_library, raising=False)

    assert process_memory.peak_rss_mb() == 5120.0
    assert current_process.restype is ctypes.c_void_p
    assert memory_info.argtypes[0] is ctypes.c_void_p


def test_windows_api_failure_does_not_report_zero_memory(monkeypatch):
    def current_process():
        return 123

    def memory_info(*args):
        return 0

    def load_library(name, **kwargs):
        return SimpleNamespace(
            GetCurrentProcess=current_process, GetProcessMemoryInfo=memory_info,
        )

    monkeypatch.setattr(process_memory, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinDLL", load_library, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda code: OSError(code, "denied"),
                        raising=False)
    with pytest.raises(OSError) as error:
        process_memory.peak_rss_mb()
    assert error.value.errno == 5


@pytest.mark.parametrize("platform,usage", [
    ("darwin", 128 * 1024 ** 2),
    ("linux", 128 * 1024),
])
def test_unix_units_remain_mebibytes(monkeypatch, platform, usage):
    def getrusage(who):
        assert who == 0
        return SimpleNamespace(ru_maxrss=usage)

    monkeypatch.setattr(process_memory, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setitem(sys.modules, "resource", SimpleNamespace(
        RUSAGE_SELF=0, getrusage=getrusage,
    ))
    assert process_memory.peak_rss_mb() == 128.0


def test_windows_binds_its_libraries_once(monkeypatch):
    loads = []

    def memory_info(process, counters_pointer, size):
        counters = ctypes.cast(
            counters_pointer, ctypes.POINTER(process_memory._ProcessMemoryCounters)).contents
        counters.WorkingSetSize = 64 * 1024 ** 2
        counters.PeakWorkingSetSize = 96 * 1024 ** 2
        return 1

    def load_library(name, **kwargs):
        loads.append(name)
        return SimpleNamespace(GetCurrentProcess=lambda: 7, GetProcessMemoryInfo=memory_info)

    monkeypatch.setattr(process_memory, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinDLL", load_library, raising=False)
    for _ in range(5):
        assert process_memory.current_rss_bytes() == 64 * 1024 ** 2
        assert process_memory._windows_peak_working_set_bytes() == 96 * 1024 ** 2
    # A Windows build read its memory thousands of times, loading both
    # libraries afresh each time (1.1.3 G8).
    assert sorted(loads) == ["kernel32.dll", "psapi.dll"]
