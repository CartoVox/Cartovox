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
    (continent / "continent.json").write_text('{"name": "Kerrow", "rest": true}\n', encoding="utf-8")
    trash = tmp_path / "continents" / "trash" / "1"
    trash.mkdir(parents=True)
    (trash / "continent.json").write_text('{"name": "Gone"}\n', encoding="utf-8")
    region = tmp_path / "regions" / "r0123abcdef"
    region.mkdir(parents=True)
    (region / "region.json").write_text('{"name": "South shore"}\n', encoding="utf-8")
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
    (folder / "continent.json").write_text(" " * 5000 + '"name": "Late"\n', encoding="utf-8")
    assert listed(str(tmp_path)) == [{"kind": "continent", "id": "4", "name": "Continent 4"}]
