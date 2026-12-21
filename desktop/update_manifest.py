"""Signed release metadata and verified downloads for the native app."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import ssl
from urllib.parse import quote, urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

from world.ui_text import Text
from world.windows_safe import replace_file


# The signed release feed. CartoVox 1.3.1 is the last release published to
# this feed, and automatic checks are off by default (desktop/updates.py).
# A fork that ships its own updates sets REPOSITORY to its own GitHub
# "owner/repo", replaces PUBLIC_KEY with the base64 Ed25519 public key of
# its own signing key, and signs each release's cartovox-update.json with
# desktop/build/publish_updates.py (CARTOVOX_UPDATE_SIGNING_KEY names the
# private key file).
REPOSITORY = "harsit14/cartovox-releases"
RELEASE_PAGE = f"https://github.com/{REPOSITORY}/releases"
MANIFEST_NAME = "cartovox-update.json"
MANIFEST_URL = f"{RELEASE_PAGE}/latest/download/{MANIFEST_NAME}"
PUBLIC_KEY = base64.b64decode("aeCYvVkUOVpwWCuEa+VYBqS9NX01XOBNHhI6JPCY4nQ=")
# Only a staged local proof build overrides this compiled value.
PROOF_RELEASE_ORIGIN = None
RELEASE_HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
MAX_MANIFEST_BYTES = 64 * 1024
MAX_ASSET_BYTES = 2 * 1024**3
CHUNK = 256 * 1024
ASSET_INTEGRITY_MESSAGE = "The download was damaged or did not come from CartoVox. Nothing was changed."
SYSTEM_CA_BUNDLES = (
    "/etc/ssl/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
    "/etc/ssl/ca-bundle.pem",
)
ASSET_SUFFIXES = {
    "macos-arm64-update": ".zip",
    "macos-arm64": ".dmg",
    "windows-x64": ".exe",
    "linux-x64-deb": ".deb",
    "linux-x64-portable": ".tar.gz",
}


class UpdateError(ValueError):
    """An update refused before it can change the running app."""


def version_parts(version):
    if not isinstance(version, str) or not re.fullmatch(r"(0|[1-9][0-9]{0,3})(\.(0|[1-9][0-9]{0,3})){1,2}", version):
        raise UpdateError(Text("The update has an invalid version."))
    major, minor, *patch = map(int, version.split("."))
    return major, minor, patch[0] if patch else 0


def same_version(left, right):
    """True when two spellings name one release: an app built as "1.3" is the
    release the update wire signs as "1.3.0" (publish_updates.wire_version)."""
    try:
        return version_parts(left) == version_parts(right)
    except UpdateError:
        return False


def signed_bytes(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return fields


def _tls():
    context = ssl.create_default_context()
    if not context.cert_store_stats().get("x509_ca"):
        for file in SYSTEM_CA_BUNDLES:
            try:
                context.load_verify_locations(cafile=file)
                break
            except (OSError, ssl.SSLError):
                continue
    return context


@dataclass(frozen=True)
class ReleaseSource:
    """Registry paths and redirect policy. Loopback is for a proof build."""

    loopback: str | None = None

    @property
    def release_page(self):
        return f"{self.loopback}/releases" if self.loopback else RELEASE_PAGE

    @property
    def manifest_url(self):
        return f"{self.release_page}/latest/download/{MANIFEST_NAME}"

    def asset_url(self, version, filename):
        return f"{self.release_page}/download/v{version}/{quote(filename, safe='')}"

    def notes_url(self, version):
        return f"{self.release_page}/tag/v{version}"

    def validate_url(self, url):
        try:
            target = urlsplit(url)
            if self.loopback:
                origin = urlsplit(self.loopback)
                allowed = (target.scheme == "http" and target.hostname == "127.0.0.1"
                           and target.netloc == origin.netloc and target.port not in (None, 8080, 8081, 8765, 51921))
            else:
                allowed = (target.scheme == "https" and target.hostname in RELEASE_HOSTS
                           and target.port in (None, 443))
            if allowed and target.username is None and target.password is None and not target.fragment:
                return
        except (TypeError, ValueError):
            pass
        raise UpdateError(Text("The update points to an unsupported download address."))

    def open(self, url, *, offset=0):
        self.validate_url(url)
        source = self

        class ReleaseRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                source.validate_url(newurl)
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        headers = {"User-Agent": "CartoVox", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        opener = build_opener(ProxyHandler({}), ReleaseRedirect(), HTTPSHandler(context=_tls()))
        return opener.open(Request(url, headers=headers, method="GET"), timeout=12)


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Release:
    version: str
    minimum_version: str
    published: str
    notes_url: str
    assets: dict[str, Asset]
    manifest: bytes


def verify_manifest(data, source, public_key=PUBLIC_KEY):
    """Verify the Ed25519 envelope before trusting any URL or version."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        if len(data) > MAX_MANIFEST_BYTES:
            raise ValueError("Manifest exceeds its size limit")
        envelope = json.loads(data, object_pairs_hook=_unique_fields)
        payload = envelope["release"]
        signature = base64.b64decode(envelope["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, signed_bytes(payload))
    except (InvalidSignature, TypeError, KeyError, ValueError, RecursionError) as exc:
        raise UpdateError(Text("The update announcement could not be verified.")) from exc
    try:
        version, minimum = payload["version"], payload["minimum_version"]
        published = payload["date"]
        if (payload["schema"] != 1 or version_parts(minimum) > version_parts(version)
                or date.fromisoformat(published).isoformat() != published
                or payload["notes_url"] != source.notes_url(version)):
            raise ValueError("Invalid release metadata")
        raw_assets = payload["assets"]
        if set(raw_assets) != set(ASSET_SUFFIXES):
            raise ValueError("Wrong release asset list")
        assets = {}
        for target, suffix in ASSET_SUFFIXES.items():
            row = raw_assets[target]
            name, size, digest, url = row["name"], row["size"], row["sha256"], row["url"]
            if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,160}", name)
                    or not name.endswith(suffix) or type(size) is not int or not 0 < size <= MAX_ASSET_BYTES
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                    or url != source.asset_url(version, name)):
                raise ValueError("Invalid release asset")
            source.validate_url(url)
            assets[target] = Asset(name, url, size, digest)
        if len({asset.name for asset in assets.values()}) != len(assets):
            raise ValueError("Duplicate release asset")
    except (KeyError, TypeError, ValueError) as exc:
        raise UpdateError(Text("The verified update announcement is incomplete.")) from exc
    return Release(version, minimum, published, payload["notes_url"], assets, data)


def read_release(source, public_key=PUBLIC_KEY):
    with source.open(source.manifest_url) as response:
        return verify_manifest(response.read(MAX_MANIFEST_BYTES + 1), source, public_key)


def verify_frozen_crypto() -> None:
    """Exercise the shipped Ed25519 backend offline during installer smoke."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    # RFC 8032 §7.1, test 1. The public key here is only for this test vector.
    key = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    signature = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    Ed25519PublicKey.from_public_bytes(key).verify(signature, b"")


def verify_asset(path: Path, asset: Asset):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != asset.size:
        raise UpdateError(Text(ASSET_INTEGRITY_MESSAGE))
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != asset.sha256:
            raise UpdateError(Text(ASSET_INTEGRITY_MESSAGE))


def download(source, asset, folder, *, progress):
    """Resume a private partial file and publish it only after size and SHA-256 agree."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / asset.name
    partial = target.with_suffix(target.suffix + ".part")
    if partial.is_symlink() or target.is_symlink():
        raise UpdateError(Text(ASSET_INTEGRITY_MESSAGE))
    if target.is_file():
        try:
            verify_asset(target, asset)
        except UpdateError:
            target.unlink()
            raise
        progress(asset.size)
        return target
    offset = partial.stat().st_size if partial.is_file() else 0
    if offset > asset.size:
        partial.unlink()
        offset = 0
    if offset < asset.size:
        with source.open(asset.url, offset=offset) as response:
            if response.status == 200:
                offset = 0
            elif (response.status != 206 or not offset or response.headers.get("Content-Range")
                  != f"bytes {offset}-{asset.size - 1}/{asset.size}"):
                raise UpdateError(Text("The server could not resume the update download."))
            with partial.open("ab" if offset else "wb") as stream:
                progress(offset)
                for chunk in iter(lambda: response.read(CHUNK), b""):
                    offset += len(chunk)
                    if offset > asset.size:
                        raise UpdateError(Text(ASSET_INTEGRITY_MESSAGE))
                    stream.write(chunk)
                    progress(offset)
    if offset < asset.size:
        # A short response can be retried from this chunk boundary.
        raise OSError("The update connection ended before the download finished")
    try:
        verify_asset(partial, asset)
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    replace_file(partial, target)
    return target
