"""Release history read from the notes bundled inside this build.

Every version's notes ship with the application, so the reader needs no
network connection, no writable disk, and no external service that can be
retired underneath it.
"""

from __future__ import annotations

import re

from desktop.version import APP_VERSION, RELEASE_NAME, RELEASE_VERSION_RE, release_name, version_tuple
from world.paths import resource_root

#: From Delta V1 on a release is known by its Delta name, not its number.
DELTA_NAME = re.compile(r"\bDelta V\d+(?:\.\d+)?\b")
#: From 1.0 on, by the name its title opens with: "CartoVox 1.0".
STABLE_NAME = re.compile(r"^CartoVox \d+\.\d+(?:\.\d+)?\b")
#: The short list an update's card shows (web/update-card.js), kept at the
#: top of the release's notes so it is written and reviewed with them.
HIGHLIGHTS = "## Highlights"


def release_label(version: str, title: str) -> str:
    """What the reader calls a release: its 1.0-on or Delta name, else v-number."""
    if version == "unreleased":
        return "Upcoming"
    if version_tuple(version) >= (1, 0, 0):
        stable = STABLE_NAME.search(title)
        if stable:
            return release_name(version)
    match = DELTA_NAME.search(title)
    return match.group(0) if match else f"v{version}"


def release_highlights(body: str) -> list[str]:
    """The bullets under a notes body's "## Highlights" heading, each on one
    line; none when the release has no such section."""
    highlights: list[str] = []
    inside = False
    for line in body.splitlines():
        if line.startswith("## "):
            inside = line.strip() == HIGHLIGHTS
        elif inside and line.startswith("- "):
            highlights.append(line[2:].strip())
        elif inside and line.startswith("  ") and highlights:
            highlights[-1] += " " + line.strip()
    return highlights


def release_history() -> dict:
    """Opening the reader never needs a network connection or writable disk."""
    notes = {}
    directory = resource_root() / ".github" / "release-notes"
    for path in sorted(directory.glob("*.txt")):
        try:
            version = path.stem.removeprefix("v")
            if version != "unreleased" and not RELEASE_VERSION_RE.fullmatch(version):
                continue
            body = path.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            continue
        if body:
            title, _, content = body.partition("\n")
            # Both spellings can survive an upgrade. Prefer the minor-release filename.
            key = version if version == "unreleased" else version_tuple(version)
            notes[key] = {"version": version, "title": title,
                              "label": release_label(version, title),
                              "body": content.strip(),
                              "highlights": release_highlights(content),
                              "published_at": "",
                              "prerelease": False}

    current = version_tuple(APP_VERSION)
    for note in notes.values():
        version = note["version"]
        note["status"] = ("upcoming" if version == "unreleased" else
                          "current" if version_tuple(version) == current else
                          "newer" if version_tuple(version) > current else "previous")
    ordered = sorted(notes.values(), key=lambda note: (
        note["version"] == "unreleased",
        version_tuple(note["version"]) if note["version"] != "unreleased" else (0, 0, 0),
    ), reverse=True)
    return {"current_version": APP_VERSION, "current_label": RELEASE_NAME,
            "releases": ordered}
