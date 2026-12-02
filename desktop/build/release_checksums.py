#!/usr/bin/env python3
"""Create and verify the SHA-256 manifest for CartoVox release assets."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.version import APP_VERSION, installer_stem, version_tuple


MANIFEST_NAME = "SHA256SUMS.txt"
SHA256_RE = re.compile(r"[0-9a-f]{64}")


def desktop_matrix_names(version: str = APP_VERSION) -> set[str]:
    names = {
        f"{installer_stem(version)}-macOS-arm64.dmg",
        f"{installer_stem(version)}-Windows-Setup.exe",
        f"{installer_stem(version)}-Linux-x64.deb",
    }
    if version_tuple(version) >= (1, 1, 1):
        names.update({f"{installer_stem(version)}-macOS-x64.dmg", linux_appimage_name(version)})
    return names


def linux_appimage_name(version: str = APP_VERSION) -> str:
    return f"{installer_stem(version)}-Linux-x86_64.AppImage"


def portable_linux_name(version: str = APP_VERSION) -> str:
    return f"{installer_stem(version)}-Linux-x64-glibc2.34-portable.tar.gz"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def release_assets(asset_dir: Path, version: str = APP_VERSION) -> list[Path]:
    asset_dir = Path(asset_dir)
    prefix = f"{installer_stem(version)}-"
    candidates = sorted(
        path
        for path in asset_dir.iterdir()
        # Numbered releases were "CartoVox-0.9.2-…", Delta V2 to V16.1 "Cartovox-Delta-V2-…",
        # and from 1.0 they are "CartoVox-1.0-…".
        if path.name.lower().startswith("cartovox-")
    )
    invalid = [path.name for path in candidates if not path.name.startswith(prefix)]
    if invalid:
        raise RuntimeError(
            f"Release directory contains assets for another version: {', '.join(invalid)}"
        )
    unsafe = [path.name for path in candidates if not path.is_file() or path.is_symlink()]
    if unsafe:
        raise RuntimeError(
            f"Release assets must be ordinary files: {', '.join(unsafe)}"
        )
    if not candidates:
        raise RuntimeError(f"No CartoVox {version} release assets were found")
    return candidates


def require_matrix(
    assets: list[Path],
    *,
    version: str = APP_VERSION,
    portable: bool = False,
) -> None:
    expected = desktop_matrix_names(version)
    if portable:
        expected.add(portable_linux_name(version))
    actual = {path.name for path in assets}
    if actual == expected:
        return
    missing = sorted(expected - actual)
    unexpected = sorted(actual - expected)
    details = []
    if missing:
        details.append("missing: " + ", ".join(missing))
    if unexpected:
        details.append("unexpected: " + ", ".join(unexpected))
    raise RuntimeError("Release asset matrix is incomplete (" + "; ".join(details) + ")")


def write_manifest(asset_dir: Path, assets: list[Path] | None = None) -> Path:
    asset_dir = Path(asset_dir)
    assets = sorted(assets or release_assets(asset_dir), key=lambda path: path.name)
    manifest = asset_dir / MANIFEST_NAME
    lines = [f"{_file_sha256(path)}  {path.name}\n" for path in assets]
    temporary = manifest.with_suffix(manifest.suffix + ".tmp")
    temporary.write_text("".join(lines), encoding="utf-8")
    temporary.replace(manifest)
    return manifest


def parse_manifest(manifest: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line_number, raw_line in enumerate(
        Path(manifest).read_text(encoding="utf-8").splitlines(), start=1
    ):
        digest, separator, name = raw_line.partition("  ")
        if not separator or not SHA256_RE.fullmatch(digest):
            raise RuntimeError(f"Malformed checksum line {line_number}")
        if not name or "/" in name or "\\" in name or Path(name).name != name:
            raise RuntimeError(f"Unsafe checksum filename on line {line_number}")
        if name in entries:
            raise RuntimeError(f"Duplicate checksum entry: {name}")
        entries[name] = digest
    if not entries:
        raise RuntimeError("Checksum manifest is empty")
    return entries


def verify_manifest(
    asset_dir: Path,
    assets: list[Path] | None = None,
) -> dict[str, str]:
    asset_dir = Path(asset_dir)
    assets = assets or release_assets(asset_dir)
    manifest = asset_dir / MANIFEST_NAME
    if not manifest.is_file() or manifest.is_symlink():
        raise RuntimeError(f"Checksum manifest not found: {manifest}")
    entries = parse_manifest(manifest)
    actual_names = {path.name for path in assets}
    entry_names = set(entries)
    if actual_names != entry_names:
        missing = sorted(actual_names - entry_names)
        stale = sorted(entry_names - actual_names)
        details = []
        if missing:
            details.append("unlisted: " + ", ".join(missing))
        if stale:
            details.append("stale: " + ", ".join(stale))
        raise RuntimeError("Checksum manifest coverage failed (" + "; ".join(details) + ")")
    for path in assets:
        actual = _file_sha256(path)
        if actual != entries[path.name]:
            raise RuntimeError(f"SHA-256 mismatch: {path.name}")
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-dir", required=True, type=Path)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--require-desktop-matrix", action="store_true")
    parser.add_argument("--require-portable", action="store_true")
    args = parser.parse_args()

    assets = release_assets(args.asset_dir)
    if args.require_portable and not args.require_desktop_matrix:
        parser.error("--require-portable also requires --require-desktop-matrix")
    if args.require_desktop_matrix:
        require_matrix(assets, portable=args.require_portable)
    if args.write:
        manifest = write_manifest(args.asset_dir, assets)
    else:
        manifest = args.asset_dir / MANIFEST_NAME
    entries = verify_manifest(args.asset_dir, assets)
    print(f"Verified {len(entries)} CartoVox release checksums in {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
