#!/usr/bin/env python3
"""Cross-compile the Windows transport kernel and compare it under Wine.

The DLL is built with the same sources and no-contraction flag as
desktop/build/build.py (MSVC /fp:precise mirrored with -ffp-contract=off).
The C harness runs every threaded entry point at 1, 2, 4 and 8 threads,
requires each thread count to match 1 bit for bit, and the Windows outputs
are compared against the Linux .so on the same inputs.
"""

from __future__ import annotations

import array
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TRANSPORT = ROOT / "native" / "atlas_transport"
SOURCES = (TRANSPORT / "atlas_transport.c", TRANSPORT / "atlas_hydrology.c")
HARNESS = TRANSPORT / "tests" / "windows_kernel_harness.c"
MINGW = "x86_64-w64-mingw32-gcc"
WINE = "wine"

LINUX_BUILD_FLAGS = ("-O3", "-fPIC", "-shared", "-pthread", "-ffp-contract=off")
WINDOWS_BUILD_FLAGS = ("-O3", "-shared", "-ffp-contract=off", "-static-libgcc")
HARNESS_FLAGS = ("-O2", "-Wall", "-Wextra")

EXACT_CASES = (
    "substeps",
    "gather",
    "scatter0",
    "exchange0",
    "exchange1",
    "hydro_valley",
    "hydro_soil_years",
    "hydro_descent",
)
CLOSE_CASES = {
    "weather": (1e-12, 1e-12),
    "hydro_waves": (1e-12, 0.0),
    "hydro_headings": (1e-12, 0.0),
    "hydro_snow_reflection": (1e-12, 0.0),
    "hydro_soil_aet": (1e-9, 1e-9),
    "hydro_soil_sur": (1e-9, 1e-9),
    "hydro_soil_held": (1e-9, 1e-9),
}


class CheckError(RuntimeError):
    pass


def run(command: list[object], *, cwd: Path | None = None, env: dict | None = None,
        timeout: float = 300.0, label: str = "") -> subprocess.CompletedProcess:
    printable = " ".join(str(part) for part in command)
    print(f"+ {printable}", flush=True)
    process = subprocess.Popen(
        [str(part) for part in command], cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
        raise CheckError(f"{label or printable} timed out after {timeout:.0f}s")
    result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
    if stdout:
        print(stdout, end="", flush=True)
    if result.returncode != 0:
        if stderr:
            print(stderr, end="", file=sys.stderr, flush=True)
        raise CheckError(f"{label or printable} exited {result.returncode}")
    return result


def compare_exact(name: str, linux_path: Path, windows_path: Path) -> None:
    left = linux_path.read_bytes()
    right = windows_path.read_bytes()
    if left == right:
        print(f"ok   {name}: exact match ({len(left)} bytes)")
        return
    if len(left) != len(right):
        raise CheckError(f"{name}: sizes differ: Linux {len(left)} vs Windows {len(right)}")
    first = next(index for index, (a, b) in enumerate(zip(left, right)) if a != b)
    raise CheckError(f"{name}: differs from Linux at byte {first}")


def compare_close(name: str, linux_path: Path, windows_path: Path,
                  atol: float, rtol: float) -> None:
    left = array.array("d")
    right = array.array("d")
    left.frombytes(linux_path.read_bytes())
    right.frombytes(windows_path.read_bytes())
    if len(left) != len(right):
        raise CheckError(f"{name}: lengths differ: Linux {len(left)} vs Windows {len(right)}")
    bad = 0
    worst = 0.0
    first = None
    for index, (theirs, ours) in enumerate(zip(left, right)):
        if not (math.isfinite(theirs) and math.isfinite(ours)):
            if not (math.isnan(theirs) and math.isnan(ours)) and theirs != ours:
                bad += 1
                if first is None:
                    first = index
            continue
        difference = abs(ours - theirs)
        allowed = atol + rtol * abs(theirs)
        if difference > allowed:
            bad += 1
            if first is None:
                first = index
            if difference > worst:
                worst = difference
    if bad:
        theirs = left[first] if first is not None else float("nan")
        ours = right[first] if first is not None else float("nan")
        raise CheckError(
            f"{name}: {bad} values exceed atol={atol:g} rtol={rtol:g}; "
            f"first index {first}: Linux {theirs!r} Windows {ours!r}, worst {worst:g}"
        )
    print(f"ok   {name}: matches Linux within atol={atol:g} rtol={rtol:g}")


def main() -> int:
    for tool in ("cc", MINGW, WINE):
        if shutil.which(tool) is None:
            print(
                f"Missing {tool}; install mingw-w64 and wine to run this check.",
                file=sys.stderr,
            )
            return 2

    with tempfile.TemporaryDirectory(prefix="cvx-windows-kernel-") as directory:
        workspace = Path(directory)
        build = workspace / "build"
        linux_out = workspace / "linux-out"
        windows_out = workspace / "windows-out"
        for path in (build, linux_out, windows_out):
            path.mkdir()

        linux_library = build / "libcartovox_transport.so"
        windows_library = build / "cartovox_transport.dll"
        linux_harness = build / "windows_kernel_harness"
        windows_harness = build / "windows_kernel_harness.exe"

        run(["cc", *LINUX_BUILD_FLAGS, "-o", linux_library, *SOURCES, "-lm"],
            label="Linux transport library build")
        run([MINGW, *WINDOWS_BUILD_FLAGS, "-o", windows_library, *SOURCES],
            label="Windows transport DLL build")
        run(["cc", *HARNESS_FLAGS, "-o", linux_harness, HARNESS, "-ldl", "-lm"],
            label="Linux harness build")
        run([MINGW, *HARNESS_FLAGS, "-o", windows_harness, HARNESS],
            label="Windows harness build")

        run([linux_harness, linux_library, "lin"], cwd=linux_out, timeout=180,
            label="Linux harness")

        windows_run_dir = windows_out
        shutil.copy2(windows_harness, windows_run_dir / "harness.exe")
        shutil.copy2(windows_library, windows_run_dir / "cartovox_transport.dll")
        wine_env = dict(os.environ)
        wine_env["WINEPREFIX"] = str(workspace / "wineprefix")
        wine_env["WINEDEBUG"] = "-all"
        run([WINE, "harness.exe", "cartovox_transport.dll", "win"],
            cwd=windows_run_dir, env=wine_env, timeout=240,
            label="Windows harness under Wine")

        for name in EXACT_CASES:
            compare_exact(
                name,
                linux_out / f"lin_{name}.bin",
                windows_out / f"win_{name}.bin",
            )
        for name, (atol, rtol) in CLOSE_CASES.items():
            compare_close(
                name,
                linux_out / f"lin_{name}.bin",
                windows_out / f"win_{name}.bin",
                atol,
                rtol,
            )

    print("Windows transport kernel check passed", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CheckError as error:
        print(f"FAILED: {error}", file=sys.stderr)
        raise SystemExit(1)
