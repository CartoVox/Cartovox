"""Prepare the signed GitHub release assets for a project's own update feed.

The Ed25519 private key is read from the file CARTOVOX_UPDATE_SIGNING_KEY
names (mode 0600); its public half must match PUBLIC_KEY in
desktop/update_manifest.py.
"""

from __future__ import annotations

import argparse
import base64
from datetime import date
import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from desktop.update_manifest import (
    ASSET_SUFFIXES, MANIFEST_NAME, PUBLIC_KEY, REPOSITORY, ReleaseSource, signed_bytes,
    verify_manifest, version_parts,
)
from desktop.version import APP_BUNDLE_ID, APP_VERSION, installer_stem, release_name, version_tuple


def _read_key():
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    import os
    named = os.environ.get("CARTOVOX_UPDATE_SIGNING_KEY", "").strip()
    if not named:
        raise ValueError("Set CARTOVOX_UPDATE_SIGNING_KEY to your Ed25519 signing key file.")
    path = Path(named).expanduser()
    if path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise ValueError("The local signing key must be a regular file with mode 0600.")
    key = load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey) or key.public_key().public_bytes_raw() != PUBLIC_KEY:
        raise ValueError("The local signing key does not match CartoVox's public key.")
    return key


def sign_release(version, minimum, published, assets, key, source=ReleaseSource()):
    rows = {}
    for platform, file in assets.items():
        with file.open("rb") as stream:
            rows[platform] = {
                "name": file.name, "url": source.asset_url(version, file.name),
                "size": file.stat().st_size,
                "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
            }
    payload = {
        "schema": 1, "version": version, "minimum_version": minimum,
        "date": published, "notes_url": source.notes_url(version), "assets": rows,
    }
    signature = key.sign(signed_bytes(payload))
    wire = json.dumps({"release": payload, "signature": base64.b64encode(signature).decode("ascii")},
                      ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    verify_manifest(wire, source, key.public_key().public_bytes_raw())
    return wire


def wire_version(version):
    """The version the signed manifest and the GitHub release tag carry: the
    release's own spelling (1.3, 1.3.1). Updaters from 1.1 on accept two
    numbers, and those up to 1.3 compare the bundle, the portable build record
    and the launch receipt with this string exactly, so a 1.3 app signed as
    1.3.0 was refused and rolled back (CartoVox 1.3 was re-published under
    v1.3 for this). Only 1.0.x insists on three numbers; it is no longer served
    two-number releases in place."""
    version_parts(version)
    return version


def _zip_app(app, output, version):
    with (app / "Contents" / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    built = info.get("CFBundleShortVersionString")
    try:
        same = version_tuple(str(built)) == version_tuple(version)
    except ValueError:
        same = False
    if info.get("CFBundleIdentifier") != APP_BUNDLE_ID or not same:
        raise ValueError("The Mac application must be built for this CartoVox release.")
    subprocess.run(["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(app), str(output)],
                   check=True)


def prepare(args):
    args.wire = wire_version(args.version)
    args.minimum_version = wire_version(args.minimum_version)
    version_parts(args.wire)
    version_parts(args.minimum_version)
    intel_dmg = args.mac_intel_dmg
    if version_tuple(args.version) >= (1, 1, 1) or intel_dmg is not None:
        expected = f"{installer_stem(args.version)}-macOS-x64.dmg"
        if intel_dmg is None or intel_dmg.name != expected or not intel_dmg.is_file():
            raise ValueError(f"Choose the Intel Mac installer {expected}.")
    key = _read_key()
    supplied = {
        "macos-arm64": args.mac_dmg, "windows-x64": args.windows,
        "linux-x64-deb": args.linux_deb, "linux-x64-portable": args.linux_portable,
    }
    for target, path in supplied.items():
        if not path.is_file() or not path.name.endswith(ASSET_SUFFIXES[target]):
            raise ValueError(f"Choose the release file for {target}.")
    if len({file.name for file in supplied.values()}) != len(supplied):
        raise ValueError("Every release file needs a distinct filename.")
    args.output.mkdir(parents=True)
    assets = {}
    for target, file in supplied.items():
        assets[target] = args.output / file.name
        shutil.copyfile(file, assets[target])
    zip_path = args.output / f"{installer_stem(args.version)}-macOS-arm64-update.zip"
    _zip_app(args.mac_app, zip_path, args.version)
    assets["macos-arm64-update"] = zip_path
    manifest = args.output / MANIFEST_NAME
    wire = sign_release(args.wire, args.minimum_version, args.date, assets, key)
    manifest.write_bytes(wire)
    release = verify_manifest(wire, ReleaseSource(), PUBLIC_KEY)
    # Released 1.0 and 1.1 clients verify the exact five signed updater keys.
    # The Intel installer is a separate manual download in the same release.
    files = list(assets.values())
    hashes = {asset.name: asset.sha256 for asset in release.assets.values()}
    if intel_dmg is not None:
        target = args.output / intel_dmg.name
        if target in files:
            raise ValueError("Every release file needs a distinct filename.")
        shutil.copyfile(intel_dmg, target)
        files.append(target)
        with target.open("rb") as stream:
            hashes[target.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    checksums = args.output / "SHA256SUMS.txt"
    checksums.write_text(
        "".join(f"{hashes[name]}  {name}\n" for name in sorted(hashes))
        + f"{hashlib.sha256(wire).hexdigest()}  {manifest.name}\n", encoding="ascii",
    )
    return [*files, checksums, manifest]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=APP_VERSION)
    parser.add_argument("--minimum-version", default="1.0.0")
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--output", required=True, type=Path)
    for argument in ("mac-app", "mac-dmg", "windows", "linux-deb", "linux-portable"):
        parser.add_argument(f"--{argument}", required=True, type=Path)
    parser.add_argument("--mac-intel-dmg", type=Path, help="Intel Mac installer, required from 1.1.1")
    parser.add_argument("--notes", type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args(argv)
    if args.publish and (args.notes is None or not args.notes.is_file()):
        parser.error("--publish requires a release notes file")
    try:
        assets = prepare(args)
        if args.publish:
            subprocess.run(["gh", "release", "create", f"v{args.wire}", *(str(file) for file in assets),
                            "--repo", REPOSITORY, "--title", release_name(args.version),
                            "--notes-file", str(args.notes)], check=True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Prepared signed {release_name(args.version)} assets (on the wire {args.wire}) in {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
