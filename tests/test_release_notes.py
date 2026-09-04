"""The in-app archive must survive offline use, upgrades and frozen builds."""

import io
import json
from pathlib import Path

import pytest

from desktop import release_notes as notes
from studio_routes.registry import dispatch_exact_route


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def archive(tmp_path, monkeypatch):
    directory = tmp_path / "bundle" / ".github" / "release-notes"
    directory.mkdir(parents=True)
    for version in ("0.8.0", "0.9.0", "0.10.0"):
        (directory / f"v{version}.txt").write_text(
            f"Atlas Studio {version}\n\n## Changes\n\n- Bundled {version}", encoding="utf-8")
    (directory / "unreleased.txt").write_text("Upcoming\n\nStill in development.")
    monkeypatch.setattr(notes, "APP_VERSION", "0.9.0")
    monkeypatch.setattr(notes, "resource_root", lambda: tmp_path / "bundle")
    monkeypatch.setenv("ATLAS_STUDIO_DATA_DIR", str(tmp_path / "data"))
    return directory


def published(version, **extra):
    return {"tag_name": f"v{version}", "name": f"Release {version}",
            "body": f"## New in {version}\n\n- Something useful.",
            "published_at": "2026-09-04T12:00:00Z", **extra}


def test_offline_archive_is_numeric_complete_and_labels_current_and_upcoming(archive, monkeypatch):
    monkeypatch.setattr(notes, "trusted_urlopen", lambda *a, **k: pytest.fail("went online"))
    result = dispatch_exact_route("GET", "/api/release-notes").body
    assert [note["version"] for note in result["releases"]] == [
        "unreleased", "0.10.0", "0.9.0", "0.8.0"]
    assert [note["status"] for note in result["releases"]] == [
        "upcoming", "newer", "current", "previous"]
    assert not notes._cache_path().exists()


def test_refresh_paginates_and_caches_new_versions_without_losing_bundled_history(archive, monkeypatch):
    pages = [[published(f"1.0.{i}") for i in range(100)],
             [published("2.0.0", prerelease=True), published("3.0.0", draft=True),
              published("nonsense"), published("0.9.0", body=None)]]
    requests = []

    def fetch(request, **kwargs):
        requests.append(request.full_url)
        assert kwargs["timeout"] <= 6
        return io.BytesIO(json.dumps(pages.pop(0)).encode())

    monkeypatch.setattr(notes, "trusted_urlopen", fetch)
    result = dispatch_exact_route("POST", "/api/release-notes/refresh").body
    assert requests[0].endswith("per_page=100&page=1")
    assert requests[1].endswith("per_page=100&page=2")
    assert len(result["releases"]) == 105
    assert result["releases"][1]["version"] == "2.0.0"
    assert result["releases"][1]["prerelease"] is True
    assert result["checked_at"] and not result["warning"]
    monkeypatch.setattr(notes, "trusted_urlopen", lambda *a, **k: pytest.fail("went online"))
    assert notes.release_history() == result


@pytest.mark.parametrize("body", [b"not JSON", b"{}", b"[]", b"x" * (notes.MAX_RESPONSE_BYTES + 1)])
def test_failed_refresh_keeps_last_good_notes_and_timestamp(archive, monkeypatch, body):
    cached = {"releases": [published("1.0.0")], "checked_at": "2026-09-01T00:00:00Z"}
    notes._save_cache(cached)
    monkeypatch.setattr(notes, "trusted_urlopen", lambda *a, **k: io.BytesIO(body))
    result = notes.release_history(refresh=True)
    assert result["warning"].startswith("Could not check GitHub")
    assert result["checked_at"] == cached["checked_at"]
    assert any(note["version"] == "1.0.0" for note in result["releases"])
    assert json.loads(notes._cache_path().read_text()) == cached


def test_connection_and_read_only_cache_failures_do_not_hide_history(archive, monkeypatch):
    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(notes, "trusted_urlopen", offline)
    assert len(notes.release_history(refresh=True)["releases"]) == 4
    monkeypatch.setattr(notes, "trusted_urlopen", lambda *a, **k: io.BytesIO(
        json.dumps([published("2.0.0")]).encode()))
    monkeypatch.setattr(notes, "_save_cache", offline)
    result = notes.release_history(refresh=True)
    assert len(result["releases"]) == 5
    assert "could not be saved" in result["warning"]


def test_corrupt_cache_falls_back_to_bundle(archive):
    notes._cache_path().parent.mkdir(parents=True)
    notes._cache_path().write_text("{broken")
    assert len(notes.release_history()["releases"]) == 4


def test_actual_bundle_contains_every_version_and_uses_frozen_resource_root(tmp_path, monkeypatch):
    import sys
    from world.paths import resource_root

    monkeypatch.setenv("ATLAS_STUDIO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "_MEIPASS", str(ROOT), raising=False)
    monkeypatch.setattr(notes, "resource_root", resource_root)
    history = notes.release_history()
    expected = {path.stem.removeprefix("v")
                for path in (ROOT / ".github" / "release-notes").glob("*.txt")}
    assert {note["version"] for note in history["releases"]} == expected
    assert any(note["status"] == "current" and note["body"] for note in history["releases"])
    spec = (ROOT / "desktop" / "build" / "atlas_studio.spec").read_text()
    assert '".github/release-notes"' in spec
