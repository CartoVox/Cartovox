"""Hexcrawl per-hex POI stamps and terrain/colour overrides."""

from __future__ import annotations

import csv
import io
import json
import zipfile

import numpy as np
import pytest

from world import hex_key, hex_map, hexcrawl, manifest as world_manifest
from test_render_studio import world  # noqa: F401  (fixture)


def test_hex_key_persists_poi_terrain_colour_and_validates(tmp_path):
    wdir = str(tmp_path)
    state = hex_key.read(wdir)
    assert state == {"schema": 1, "revision": 0, "keys": {}}

    # Save POI stamp + terrain override + colour override (even without title/notes)
    k = hex_key.key_of("pointy", 300, 2, 2)
    saved = hex_key.update(wdir, {
        "revision": 0, "key": k,
        "poi": "ruin", "terrain": "mountains", "colour": "#b45a3c",
    })
    assert saved["revision"] == 1
    assert saved["keys"][k] == {
        "title": "", "notes": "", "gm_only": False,
        "poi": "ruin", "terrain": "mountains", "colour": "#b45a3c",
    }

    # Partial update keeps existing POI/terrain/colour while adding title/notes
    saved2 = hex_key.update(wdir, {
        "revision": 1, "key": k,
        "title": "Shattered Keep", "notes": "Goblins camp in the cellars.",
    })
    assert saved2["keys"][k]["poi"] == "ruin"
    assert saved2["keys"][k]["title"] == "Shattered Keep"

    # Clearing all fields removes the hex entry cleanly
    cleared = hex_key.update(wdir, {
        "revision": 2, "key": k,
        "title": "", "notes": "", "gm_only": False,
        "poi": "", "terrain": "", "colour": "",
    })
    assert k not in cleared["keys"]

    # Invalid POI, terrain, or colour is rejected
    with pytest.raises(ValueError, match="point-of-interest"):
        hex_key.update(wdir, {"revision": 3, "key": k, "poi": "spaceship"})
    with pytest.raises(ValueError, match="terrain"):
        hex_key.update(wdir, {"revision": 3, "key": k, "terrain": "lava_world"})
    with pytest.raises(ValueError, match="colour"):
        hex_key.update(wdir, {"revision": 3, "key": k, "colour": "red"})


def test_hex_overrides_appear_in_exports_illustrated_map_and_printable_key(world):
    bounds = {"north": 35, "south": -15, "west": -30, "east": 30}
    size_km = 500.0
    base_img, _ = hex_map.render(world, size_km, bounds, long_side=1024, numbers=False, compass=False)

    # Stamp all 6 POI kinds across hexes and override terrain + colour on 0202
    sheet0 = hexcrawl.child_sheet(world, size_km, bounds)
    target = sheet0["hexes"][min(4, len(sheet0["hexes"]) - 1)]
    gm_target = sheet0["hexes"][min(5, len(sheet0["hexes"]) - 1)]

    rev = hex_key.read(world)["revision"]
    for idx, poi in enumerate(hex_key.POI_ICONS):
        cell = sheet0["hexes"][idx % len(sheet0["hexes"])]
        k = hex_key.key_of("pointy", size_km, cell["column"], cell["row"])
        res = hex_key.update(world, {"revision": rev, "key": k, "poi": poi})
        rev = res["revision"]

    k_main = hex_key.key_of("pointy", size_km, target["column"], target["row"])
    res = hex_key.update(world, {
        "revision": rev, "key": k_main,
        "title": "Ash Spire", "notes": "Ancient watchtower",
        "poi": "tower", "terrain": "badlands", "colour": "#cc4422",
    })
    rev = res["revision"]

    k_gm = hex_key.key_of("pointy", size_km, gm_target["column"], gm_target["row"])
    hex_key.update(world, {
        "revision": rev, "key": k_gm,
        "title": "Secret Lair", "poi": "lair", "gm_only": True,
    })

    # 1. Hexcrawl archive carries overrides in CSV, JSON, SVG, key.md, key.pdf, and respects gm_only in key-players.md
    archive_bytes, exported_sheet = hexcrawl.archive(world, size_km, bounds)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        csv_rows = list(csv.DictReader(io.StringIO(zf.read("hexes.csv").decode("utf-8"))))
        row_main = next(r for r in csv_rows if r["hex"] == target["hex"])
        assert row_main["poi"] == "tower"
        assert row_main["terrain"] == "Badlands"
        assert row_main["colour"] == "#cc4422"

        json_data = json.loads(zf.read("hexes.json").decode("utf-8"))
        j_main = next(r for r in json_data["hexes"] if r["hex"] == target["hex"])
        assert j_main["poi"] == "tower" and j_main["colour"] == "#cc4422"

        svg_text = zf.read("hexmap.svg").decode("utf-8")
        assert "#cc4422" in svg_text
        assert 'data-poi="tower"' in svg_text

        key_md = zf.read("key.md").decode("utf-8")
        assert "Point of interest: Tower" in key_md
        assert "Terrain override: Badlands" in key_md
        assert "Colour override: #cc4422" in key_md
        assert "Secret Lair" in key_md

        players_md = zf.read("key-players.md").decode("utf-8")
        assert "Point of interest: Tower" in players_md
        assert "Secret Lair" not in players_md

        key_pdf = zf.read("key.pdf")
        assert key_pdf.startswith(b"%PDF-") and len(key_pdf) > 500

    # 2. Illustrated hex map visually changes and records stamped_hexes metadata
    stamped_img, meta = hex_map.render(world, size_km, bounds, long_side=1024, numbers=False, compass=False)
    assert not np.array_equal(np.asarray(base_img), np.asarray(stamped_img))
    assert any(row["hex"] == target["hex"] and row["poi"] == "tower" and row["colour"] == "#cc4422"
               for row in meta.get("stamped_hexes", []))

    # 3. Players' copy of illustrated hex map hides GM-only POI stamps
    _, players_meta = hex_map.render(world, size_km, bounds, long_side=1024, players=True)
    assert all(row["hex"] != gm_target["hex"] for row in players_meta.get("stamped_hexes", []))

    # 4. Author data follows the hex across rebuilds (hex_keys.json is preserved by world manifest/storage)
    from world import storage as world_storage
    assert hex_key.FILE in world_manifest.AUTHORITATIVE_FILES
    assert hex_key.FILE in world_storage.AUTHORED_FILES
    rebuilt_sheet = hexcrawl.child_sheet(world, size_km, bounds)
    rebuilt_main = next(h for h in rebuilt_sheet["hexes"] if h["hex"] == target["hex"])
    assert rebuilt_main["poi"] == "tower"
    assert rebuilt_main["terrain"] == "Badlands"
    assert rebuilt_main["colour"] == "#cc4422"
