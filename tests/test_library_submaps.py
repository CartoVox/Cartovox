"""A Library card lists closer maps it can open, and listing writes nothing."""

from __future__ import annotations

import hashlib
import os

from world.library_submaps import listed


def _fingerprint(root):
    digest = hashlib.sha256()
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            digest.update(os.path.relpath(path, root).encode())
            with open(path, "rb") as handle:
                digest.update(handle.read())
    return digest.hexdigest()


def test_listing_reads_continent_and_region_names_and_skips_trash(tmp_path):
    continent = tmp_path / "continents" / "2"
    continent.mkdir(parents=True)
    (continent / "continent.json").write_text('{"name": "Kerrow", "status": "generated"}\n', encoding="utf-8")
    trash = tmp_path / "continents" / "trash" / "1"
    trash.mkdir(parents=True)
    (trash / "continent.json").write_text('{"name": "Gone"}\n', encoding="utf-8")
    region = tmp_path / "regions" / "r0123abcdef"
    region.mkdir(parents=True)
    (region / "region.json").write_text('{"name": "South shore"}\n', encoding="utf-8")
    (region / "standard").mkdir()
    (region / "standard/build.json").write_text('{"status":"generated"}')
    skipped = tmp_path / "regions" / "not-a-region"
    skipped.mkdir()
    (skipped / "region.json").write_text('{"name": "Nope"}\n', encoding="utf-8")
    before = _fingerprint(tmp_path)
    found = listed(str(tmp_path))
    assert found == [
        {"kind": "continent", "id": "2", "name": "Kerrow"},
        {"kind": "region", "id": "r0123abcdef", "level": "standard", "name": "South shore"},
    ]
    assert _fingerprint(tmp_path) == before


def test_a_name_past_the_opening_falls_back(tmp_path):
    folder = tmp_path / "continents" / "4"
    folder.mkdir(parents=True)
    (folder / "continent.json").write_text('{"status":"partial",' + " " * 5000 + '"name":"Late"}')
    assert listed(str(tmp_path)) == [{"kind": "continent", "id": "4", "name": "Continent 4"}]


def test_a_plan_is_not_an_openable_map_and_builds_refresh_the_shortcuts(tmp_path):
    continent = tmp_path / "continents/1"
    continent.mkdir(parents=True)
    record = continent / "continent.json"
    record.write_text('{"tiles":[{"status":"generated"}],"status":"not_generated"}')
    region = tmp_path / "regions/r0123abcdef"
    (region / "high").mkdir(parents=True)
    (region / "region.json").write_text('{"name":"Bay"}')
    (region / "high/build.json").write_text('{"status":"partial"}')
    assert listed(str(tmp_path)) == []
    (region / "high/view.json").write_text('{"status":"generated"}')
    assert listed(str(tmp_path), 1)[0]["level"] == "high"
    record.write_text('{"status":"generated","name":"Cliffs"}')
    assert listed(str(tmp_path), 1)[0]["name"] == "Cliffs"
