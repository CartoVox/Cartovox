#!/usr/bin/env python3
"""Fail when an ELF bundle requires a newer glibc or libstdc++ than advertised.

The bundle carries neither: glibc never ships, and libstdc++/libgcc_s come
from the system since the build host's copies were found to stop the
system's Mesa loading (desktop/build/linux_system_libraries.py). So the
ceiling is the oldest runtime of each that a supported system has -- glibc
2.34, and GCC 11's libstdc++ (GLIBCXX_3.4.29, CXXABI_1.3.13) as on RHEL 9 and
Fedora 35 -- and nothing in the bundle may ask for more. PySide6 6.10 and
later publish only manylinux_2_34 wheels, which set that floor.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path


GLIBC_VERSION_RE = re.compile(r"\bGLIBC_(\d+)\.(\d+)(?:\.(\d+))?\b")
#: A C++ runtime version an object *needs*, from readelf's version-needs list.
NEEDED_CXX_VERSION_RE = re.compile(r"Name: (GLIBCXX|CXXABI)_(\d+)\.(\d+)(?:\.(\d+))?\b")
#: GCC 11's libstdc++, the oldest a glibc 2.34 system carries.
DEFAULT_MAX_GLIBCXX = "3.4.29"
DEFAULT_MAX_CXXABI = "1.3.13"


def version_tuple(value: str) -> tuple[int, int, int]:
    parts = value.strip().split(".")
    if len(parts) not in {2, 3} or not all(part.isdigit() for part in parts):
        raise ValueError(f"Invalid glibc version: {value!r}")
    return tuple(int(part) for part in (*parts, "0")[:3])


def parse_glibc_versions(output: str) -> set[tuple[int, int, int]]:
    return {
        tuple(int(part or 0) for part in match.groups())
        for match in GLIBC_VERSION_RE.finditer(output)
    }


def parse_needed_cxx_versions(output: str) -> dict[str, tuple[int, int, int]]:
    """The highest GLIBCXX and CXXABI versions one object needs.

    Only the version-needs section counts: a libstdc++ *defines* every
    version up to its own, and that is not a requirement of anything.
    """
    _, _, needs = output.partition("Version needs section")
    highest: dict[str, tuple[int, int, int]] = {}
    for match in NEEDED_CXX_VERSION_RE.finditer(needs):
        family = match.group(1)
        version = tuple(int(part or 0) for part in match.groups()[1:])
        highest[family] = max(highest.get(family, (0, 0, 0)), version)
    return highest


def elf_files(root: Path):
    candidates = [root] if root.is_file() else root.rglob("*")
    for path in candidates:
        if not path.is_file() or path.is_symlink():
            continue
        try:
            with path.open("rb") as handle:
                if handle.read(4) == b"\x7fELF":
                    yield path
        except OSError:
            continue


def _dotted(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def verify_bundle(
    root: Path,
    maximum: tuple[int, int, int],
    cxx_maximum: dict[str, tuple[int, int, int]] | None = None,
) -> tuple[int, tuple[int, int, int]]:
    readelf = shutil.which("readelf")
    if not readelf:
        raise RuntimeError("readelf is required to verify Linux compatibility")
    if cxx_maximum is None:
        cxx_maximum = {
            "GLIBCXX": version_tuple(DEFAULT_MAX_GLIBCXX),
            "CXXABI": version_tuple(DEFAULT_MAX_CXXABI),
        }
    scanned = 0
    highest = (0, 0, 0)
    offenders: list[tuple[Path, tuple[int, int, int]]] = []
    cxx_offenders: list[tuple[Path, str, tuple[int, int, int]]] = []
    for path in elf_files(root):
        scanned += 1
        result = subprocess.run(
            [readelf, "--version-info", "--wide", str(path)],
            check=False,
            capture_output=True,
            text=True,
        )
        versions = parse_glibc_versions(result.stdout + result.stderr)
        required = max(versions, default=(0, 0, 0))
        highest = max(highest, required)
        if required > maximum:
            offenders.append((path, required))
        for family, needed in parse_needed_cxx_versions(result.stdout).items():
            if family in cxx_maximum and needed > cxx_maximum[family]:
                cxx_offenders.append((path, family, needed))
    if not scanned:
        raise RuntimeError(f"No ELF files were found beneath {root}")
    if offenders:
        detail = "\n".join(
            f"  {path}: GLIBC_{'.'.join(map(str, version[:2]))}"
            for path, version in offenders
        )
        allowed = ".".join(map(str, maximum[:2]))
        raise RuntimeError(
            f"Linux bundle exceeds the GLIBC_{allowed} compatibility target:\n{detail}"
        )
    if cxx_offenders:
        detail = "\n".join(
            f"  {path}: {family}_{_dotted(version)}"
            for path, family, version in cxx_offenders
        )
        allowed = ", ".join(
            f"{family}_{_dotted(version)}"
            for family, version in sorted(cxx_maximum.items())
        )
        raise RuntimeError(
            "Linux bundle needs a newer libstdc++ than the oldest supported "
            f"system provides ({allowed}); it uses the system's own:\n{detail}"
        )
    return scanned, highest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--max-glibc", default="2.34")
    parser.add_argument("--max-glibcxx", default=DEFAULT_MAX_GLIBCXX)
    parser.add_argument("--max-cxxabi", default=DEFAULT_MAX_CXXABI)
    args = parser.parse_args()
    maximum = version_tuple(args.max_glibc)
    scanned, highest = verify_bundle(args.bundle, maximum, {
        "GLIBCXX": version_tuple(args.max_glibcxx),
        "CXXABI": version_tuple(args.max_cxxabi),
    })
    print(
        f"Verified {scanned} ELF files; highest required glibc is "
        f"{'.'.join(map(str, highest[:2]))} (maximum {args.max_glibc}); "
        f"nothing needs more than GLIBCXX_{args.max_glibcxx} or "
        f"CXXABI_{args.max_cxxabi}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
