#!/usr/bin/env python3
"""Fail when an ELF bundle requires a newer glibc than advertised."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path


GLIBC_VERSION_RE = re.compile(r"\bGLIBC_(\d+)\.(\d+)(?:\.(\d+))?\b")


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


def verify_bundle(root: Path, maximum: tuple[int, int, int]) -> tuple[int, tuple[int, int, int]]:
    readelf = shutil.which("readelf")
    if not readelf:
        raise RuntimeError("readelf is required to verify Linux compatibility")
    scanned = 0
    highest = (0, 0, 0)
    offenders: list[tuple[Path, tuple[int, int, int]]] = []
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
    return scanned, highest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--max-glibc", default="2.28")
    args = parser.parse_args()
    maximum = version_tuple(args.max_glibc)
    scanned, highest = verify_bundle(args.bundle, maximum)
    print(
        f"Verified {scanned} ELF files; highest required glibc is "
        f"{'.'.join(map(str, highest[:2]))} (maximum {args.max_glibc})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
