"""The in-app archive must survive offline use, upgrades and frozen builds."""

from pathlib import Path

import pytest

from desktop import release_notes as notes
from desktop.version import version_tuple
from studio_routes.registry import EXACT_ROUTES, dispatch_exact_route


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def archive(tmp_path, monkeypatch):
    directory = tmp_path / "bundle" / ".github" / "release-notes"
    directory.mkdir(parents=True)
    for version in ("0.8.0", "0.9.0", "0.10.0"):
        (directory / f"v{version}.txt").write_text(
            f"CartoVox {version}\n\n## Changes\n\n- Bundled {version}", encoding="utf-8")
    (directory / "unreleased.txt").write_text("Upcoming\n\nStill in development.")
    monkeypatch.setattr(notes, "APP_VERSION", "0.9.0")
    monkeypatch.setattr(notes, "resource_root", lambda: tmp_path / "bundle")
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    return directory


def test_release_versions_are_strict_and_ordered():
    assert version_tuple("v1.2.3") == (1, 2, 3)
    assert version_tuple("1.2.3") == (1, 2, 3)
    assert version_tuple(" v0.8.3 ") == (0, 8, 3)
    assert version_tuple("v1.1") == version_tuple("1.1.0")
    assert version_tuple("1.0.1") < version_tuple("1.1") < version_tuple("1.1.1")
    for rejected in ("v1.2-beta", "1", "1.", "1.2.", "1.2.0.1", "unreleased", ""):
        with pytest.raises(ValueError):
            version_tuple(rejected)


def test_offline_archive_is_numeric_complete_and_labels_current_and_upcoming(archive):
    result = dispatch_exact_route("GET", "/api/release-notes").body
    assert [note["version"] for note in result["releases"]] == [
        "unreleased", "0.10.0", "0.9.0", "0.8.0"]
    assert [note["status"] for note in result["releases"]] == [
        "upcoming", "newer", "current", "previous"]
    assert result["current_version"] == "0.9.0"


def test_a_note_whose_filename_is_not_a_version_is_skipped_not_guessed_at(archive):
    (archive / "draft-notes.txt").write_text("Scratch\n\nNot a release.")
    (archive / "v1.txt").write_text("One part\n\nNot a release.")
    (archive / "v0.7.0.txt").write_text("", encoding="utf-8")
    versions = [note["version"] for note
                in notes.release_history()["releases"]]
    assert versions == ["unreleased", "0.10.0", "0.9.0", "0.8.0"]


def test_minor_notes_keep_their_filename_version_and_sort_between_patches(archive):
    for number in ("1.0.1", "1.1", "1.1.0", "1.1.1"):
        (archive / f"v{number}.txt").write_text(f"CartoVox {number} — Changes\n\n- Changes")
    releases = notes.release_history()["releases"]
    assert [(row["version"], row["label"]) for row in releases[1:4]] == [
        ("1.1.1", "CartoVox 1.1.1"), ("1.1", "CartoVox 1.1"), ("1.0.1", "CartoVox 1.0.1")]
    assert all(row["version"] != "1.1.0" for row in releases)


def test_the_reader_reaches_the_network_and_the_data_directory_never(
    archive, tmp_path, monkeypatch,
):
    """The notes ship inside the build, so nothing can be polled or cached.

    The GitHub portal this once refreshed from has been retired; the reader
    must not have grown a replacement request or an on-disk cache.
    """
    def forbidden(*_args, **_kwargs):
        pytest.fail("the release reader must not open a connection")

    monkeypatch.setattr("urllib.request.urlopen", forbidden)
    source = (ROOT / "desktop" / "release_notes.py").read_text(encoding="utf-8")
    assert "urllib" not in source
    assert "api.github.com" not in source

    assert len(notes.release_history()["releases"]) == 4
    assert not list((tmp_path / "data").rglob("*.json"))


def test_only_the_read_only_route_remains_registered():
    release_routes = {(route.method, route.path) for route in EXACT_ROUTES
                      if "release-notes" in route.path}
    assert release_routes == {("GET", "/api/release-notes")}


def test_a_missing_notes_directory_is_an_empty_archive_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, "resource_root", lambda: tmp_path / "absent")
    assert notes.release_history()["releases"] == []


def test_actual_bundle_contains_every_version_and_uses_frozen_resource_root(tmp_path, monkeypatch):
    import sys
    from world.paths import resource_root

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "_MEIPASS", str(ROOT), raising=False)
    monkeypatch.setattr(notes, "resource_root", resource_root)
    history = notes.release_history()
    expected = {path.stem.removeprefix("v")
                for path in (ROOT / ".github" / "release-notes").glob("*.txt")}
    assert {note["version"] for note in history["releases"]} == expected
    assert any(note["status"] == "current" and note["body"] for note in history["releases"])
    spec = (ROOT / "desktop" / "build" / "cartovox.spec").read_text()
    assert '".github/release-notes"' in spec


def test_delta_releases_are_called_by_their_name(tmp_path, monkeypatch):
    """The reader lists Delta V1 and Delta V2, not v0.9.2 and v0.9.3; older
    releases keep their numbers."""
    directory = tmp_path / "bundle" / ".github" / "release-notes"
    directory.mkdir(parents=True)
    (directory / "v0.9.1.txt").write_text("CartoVox 0.9.1 — The workflows meet\n\n- a")
    (directory / "v0.9.2.txt").write_text("CartoVox 0.9.2 — Delta V1\n\n- b")
    (directory / "v0.9.3.txt").write_text("CartoVox Delta V2 — In development\n\n- c")
    (directory / "unreleased.txt").write_text("CartoVox — in development\n\nNext.")
    monkeypatch.setattr(notes, "APP_VERSION", "0.9.3")
    monkeypatch.setattr(notes, "RELEASE_NAME", "Delta V2")
    monkeypatch.setattr(notes, "resource_root", lambda: tmp_path / "bundle")
    result = notes.release_history()
    labels = {note["version"]: note["label"] for note in result["releases"]}
    assert labels == {"0.9.3": "Delta V2", "0.9.2": "Delta V1", "0.9.1": "v0.9.1",
                      "unreleased": "Upcoming"}
    assert result["current_label"] == "Delta V2"
    shipped = (ROOT / "web" / "release-notes.js").read_text(encoding="utf-8")
    assert "note.label ||" in shipped



def test_from_one_point_oh_a_release_is_called_by_its_cartovox_name():
    """1.0 and later are "CartoVox 1.0", not v1.0.0 and not a Delta."""
    assert notes.release_label("1.0.0", "CartoVox 1.0 — in development") == "CartoVox 1.0"
    assert notes.release_label("1.2.0", "CartoVox 1.2 — Rivers, after Delta V16") == "CartoVox 1.2"
    assert notes.release_label("0.9.1", "CartoVox 0.9.1 — The workflows meet") == "v0.9.1"
    assert notes.release_label("0.9.18", "CartoVox Delta V16.1 — the fix") == "Delta V16.1"
