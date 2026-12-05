"""Keep CartoVox's windowless processes at full speed on Windows.

Windows 11 may run a process that has no visible window under "EcoQoS":
on hybrid processors (Intel's performance and efficiency cores) its threads
are kept on the efficiency cores at lowered clocks. CartoVox's server worker
is started with CREATE_NO_WINDOW and its map, search and continent workers
are spawned with no window either, so a world build was a candidate for
exactly that, while the author sat watching its progress bar.

``keep_full_speed()`` opts the calling process out of execution-speed
throttling (SetProcessInformation, ProcessPowerThrottling, the documented
"always high QoS" state). It changes when work runs, never what it computes.
Every other platform, and any failure, is a silent no-op: the build simply
runs as before. ``CARTOVOX_POWER_THROTTLING=allow`` leaves Windows' choice in
place, for measuring the difference (scripts/profile_gpu_share.py).
"""
from __future__ import annotations

import ctypes
import os
import sys

#: PROCESS_INFORMATION_CLASS value of ProcessPowerThrottling.
_PROCESS_POWER_THROTTLING = 4
_PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
_PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1

ENV = "CARTOVOX_POWER_THROTTLING"

_applied: bool | None = None


class _PowerThrottlingState(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_ulong),
                ("ControlMask", ctypes.c_ulong),
                ("StateMask", ctypes.c_ulong)]


def keep_full_speed() -> bool:
    """Opt this process out of Windows' execution-speed throttling, once.

    Returns whether the process now runs unthrottled by request.
    """
    global _applied
    if _applied is not None:
        return _applied
    _applied = False
    if sys.platform != "win32" or os.environ.get(ENV, "").strip().lower() == "allow":
        return False
    try:
        kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        setter = kernel.SetProcessInformation
        setter.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        setter.restype = ctypes.c_int
        # ControlMask names the policy we decide; StateMask 0 says "off".
        state = _PowerThrottlingState(_PROCESS_POWER_THROTTLING_CURRENT_VERSION,
                                      _PROCESS_POWER_THROTTLING_EXECUTION_SPEED, 0)
        _applied = bool(setter(kernel.GetCurrentProcess(), _PROCESS_POWER_THROTTLING,
                               ctypes.byref(state), ctypes.sizeof(state)))
    except (OSError, AttributeError):
        _applied = False
    return _applied
