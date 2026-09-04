"""Offline release history, with an explicit refresh from the public portal."""

from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from desktop.updater import GITHUB_REPOSITORY, trusted_urlopen, version_tuple
from desktop.version import APP_VERSION
from world.paths import data_root, resource_root


MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_CACHE_BYTES = 20 * 1024 * 1024
MAX_PAGES = 20


def _cache_path() -> Path:
    return data_root() / ".atlas-studio" / "release-notes.json"


def _published_notes(payload: list) -> dict:
    notes = {}
    for item in payload:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        try:
            version = ".".join(map(str, version_tuple(item.get("tag_name", ""))))
        except ValueError:
            continue
        body = item.get("body")
        if not isinstance(body, str) or not body.strip():
            continue
        notes[version] = {
            "version": version,
            "title": str(item.get("name") or f"Atlas Studio {version}"),
            "body": body.strip(),
            "published_at": str(item.get("published_at") or ""),
            "prerelease": bool(item.get("prerelease")),
        }
    return notes


def _fetch_history() -> list:
    releases = []
    deadline = time.monotonic() + 25
    total = 0
    for page in range(1, MAX_PAGES + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("Release history took too long to load.")
        request = urllib.request.Request(
            f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases"
            f"?per_page=100&page={page}",
            headers={"Accept": "application/vnd.github+json",
                     "User-Agent": f"Atlas-Studio/{APP_VERSION}",
                     "X-GitHub-Api-Version": "2022-11-28"},
        )
        with trusted_urlopen(request, timeout=min(6, remaining)) as response:
            if getattr(response, "status", 200) != 200:
                raise ValueError("GitHub did not return release history.")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        total += len(raw)
        if len(raw) > MAX_RESPONSE_BYTES or total > MAX_CACHE_BYTES:
            raise ValueError("Release history was unexpectedly large.")
        payload = json.loads(raw)
        if not isinstance(payload, list):
            raise ValueError("GitHub returned malformed release history.")
        # Cache only the public fields that the reader needs, never assets.
        releases.extend({key: item.get(key) for key in (
            "tag_name", "name", "body", "published_at", "prerelease", "draft",
        )} for item in payload if isinstance(item, dict))
        if len(payload) < 100:
            return releases
    raise ValueError("Release history has more pages than could be loaded.")


def _save_cache(payload: dict) -> None:
    path = _cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def release_history(*, refresh: bool = False) -> dict:
    """Opening the reader never needs a network connection or writable disk."""
    notes = {}
    directory = resource_root() / ".github" / "release-notes"
    for path in directory.glob("*.txt"):
        try:
            version = ("unreleased" if path.stem == "unreleased" else
                       ".".join(map(str, version_tuple(path.stem))))
            body = path.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            continue
        if body:
            title, _, content = body.partition("\n")
            notes[version] = {"version": version, "title": title,
                              "body": content.strip(), "published_at": "",
                              "prerelease": False}

    cached = {"releases": [], "checked_at": ""}
    try:
        path = _cache_path()
        if path.stat().st_size <= MAX_CACHE_BYTES:
            candidate = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(candidate, dict) and isinstance(candidate.get("releases"), list):
                cached = candidate
    except (OSError, ValueError):
        pass

    warning = ""
    if refresh:
        try:
            releases = _fetch_history()
            if not _published_notes(releases):
                raise ValueError("No published release notes were returned.")
            cached = {"releases": releases,
                      "checked_at": datetime.now(timezone.utc).isoformat()}
            try:
                _save_cache(cached)
            except OSError:
                warning = "New notes loaded, but could not be saved for offline use."
        except (OSError, ValueError, urllib.error.URLError):
            warning = ("Could not check GitHub for newer notes. Showing saved notes; "
                       "check your connection and try again.")

    notes.update(_published_notes(cached["releases"]))
    current = version_tuple(APP_VERSION)
    for version, note in notes.items():
        note["status"] = ("upcoming" if version == "unreleased" else
                          "current" if version_tuple(version) == current else
                          "newer" if version_tuple(version) > current else "previous")
    ordered = sorted(notes.values(), key=lambda note: (
        note["version"] == "unreleased",
        version_tuple(note["version"]) if note["version"] != "unreleased" else (0, 0, 0),
    ), reverse=True)
    return {"current_version": APP_VERSION, "releases": ordered,
            "checked_at": str(cached.get("checked_at") or ""), "warning": warning}
