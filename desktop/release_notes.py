"""Release history read from the notes bundled inside this build.

Every version's notes ship with the application, so the reader needs no
network connection, no writable disk, and no external service that can be
retired underneath it.
"""

from __future__ import annotations

from desktop.version import APP_VERSION, version_tuple
from world.paths import resource_root


def release_history() -> dict:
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

    current = version_tuple(APP_VERSION)
    for version, note in notes.items():
        note["status"] = ("upcoming" if version == "unreleased" else
                          "current" if version_tuple(version) == current else
                          "newer" if version_tuple(version) > current else "previous")
    ordered = sorted(notes.values(), key=lambda note: (
        note["version"] == "unreleased",
        version_tuple(note["version"]) if note["version"] != "unreleased" else (0, 0, 0),
    ), reverse=True)
    return {"current_version": APP_VERSION, "releases": ordered}
