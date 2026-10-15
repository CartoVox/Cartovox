"""The Render Studio picker is offered exactly what can be drawn.

An author picks one saved described region or political division and styles it.
The list they choose from and the list the renderer fills are read through one
helper (`cartography.division_entries` / `described_region_entries`), so a
division that can be chosen is a division that can be tinted and the two cannot
drift apart. These cases hold that, and hold that a world with nothing divided
offers an empty list rather than a wrong one.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from tests.test_divisions import _saved_world
from world import cartography, political_maps, render_studio
from world.lore_override import save_lore_overrides

CIRCLE = {'id': 'ring', 'lat': 0, 'lon': 0, 'radius_km': 1500,
          'shape': 'circle', 'text': 'a great desert', 'enabled': True}


def _divided_world(tmp_path):
    path = _saved_world(tmp_path)
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"}}})
    political_maps.ensure_saved(str(path))
    (path / "overrides.json").write_text(json.dumps({"region_briefs": [CIRCLE]}))
    return path


def test_the_plan_offers_regions_and_divisions_to_style(tmp_path):
    path = _divided_world(tmp_path)
    entries = render_studio.plan(str(path), layers=["divisions"])["division_editor"]
    ids = [entry["id"] for entry in entries]
    assert "ring" in ids, "a described region was not offered"
    assert any(ident.startswith("province_") for ident in ids), "no province was offered"
    assert any(ident.startswith("d2_") for ident in ids), "no county was offered"
    # Every entry is usable by the picker: an id and something to show for it.
    for entry in entries:
        assert entry["id"] and entry["name"]
        assert entry["level"] is None or isinstance(entry["level"], int)
    by_id = {entry["id"]: entry for entry in entries}
    assert by_id["ring"]["level"] is None, "a described region is not a political level"
    assert by_id["ring"]["name"] == CIRCLE["text"] or by_id["ring"]["name"] == "ring"


def test_every_offered_division_can_actually_be_filled(tmp_path):
    """The picker must not offer something the renderer will not draw."""
    path = _divided_world(tmp_path)
    offered = {entry["id"] for entry in render_studio.plan(
        str(path), layers=["divisions"])["division_editor"]}
    fillable = {entry["id"] for entry in cartography.division_entries(str(path))}
    fillable |= {entry["id"] for entry in cartography.described_region_entries(str(path))}
    assert offered == fillable


def test_listing_divisions_never_divides_the_world(tmp_path):
    """Offering the divisions must not divide the world to do it.

    `cartography.division_entries` is the picker's own list and is read-only.
    (Asking for a whole render *plan* does prepare the political layers, as it
    always has: `plan` -> `lore_records` -> `build_lore_overlay` ->
    `ensure_saved`. The picker's list is not that path.)
    """
    from world import divisions, provinces

    path = _saved_world(tmp_path)
    for name in (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER):
        (path / name).unlink(missing_ok=True)
    before = {p.name: p.stat().st_mtime_ns for p in path.iterdir()}
    assert cartography.division_entries(str(path)) == []
    after = {p.name: p.stat().st_mtime_ns for p in path.iterdir()}
    assert after == before, "listing divisions wrote to the world"


def test_a_world_with_nothing_divided_offers_an_empty_list(tmp_path):
    """An undivided world is not an error and not a wrong list."""
    from world import divisions, provinces

    path = _saved_world(tmp_path)
    for name in (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER):
        (path / name).unlink(missing_ok=True)
    assert cartography.division_entries(str(path)) == []
    assert cartography.described_region_entries(str(path)) == []


def test_division_entries_name_falls_back_to_the_id(tmp_path):
    """A division with no name is still choosable, under its own id."""
    path = _divided_world(tmp_path)
    entries = cartography.division_entries(str(path))
    for entry in entries:
        assert entry["name"], f"{entry['id']} was offered with no name"
        assert isinstance(entry["level"], int)


def test_the_ids_the_picker_offers_survive_the_real_browser_validator(tmp_path):
    """Every offered id must be saveable in the app, through its own validator.

    A division the picker offers but the browser refuses to save is worse than
    offering nothing. This runs the interface's actual `validate` against the
    plan's own ids, not a stand-in.
    """
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    path = _divided_world(tmp_path)
    ids = [entry["id"] for entry in render_studio.plan(
        str(path), layers=["divisions"])["division_editor"]]
    assert ids, "the fixture offered nothing to style"
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps(render_studio.catalog()))
    offered = tmp_path / "ids.json"
    offered.write_text(json.dumps(ids))
    script = pathlib.Path(__file__).resolve().parents[1] / "web" / "render-recipes.js"
    out = subprocess.run(
        [node, "-e", """
          const api = require(process.argv[1]);
          const catalog = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));
          const ids = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8'));
          const base = catalog.recipes[0];
          const styles = Object.create(null);
          for (const id of ids) styles[id] = {fill: '#123456', opacity: .5, width: 2, visible: true};
          const good = api.validate({format: api.FORMAT, version: 1, name: 'x',
            settings: {...base, appearance: {...base.appearance, division_styles: styles}}}, catalog);
          const kept = good.settings.appearance.division_styles;
          const missing = ids.filter(id => !kept[id]);
          if (missing.length) throw Error('dropped: ' + missing.join(', '));
          console.log(kept ? ids.length : 0);
        """, str(script), str(catalog), str(offered)],
        capture_output=True, text=True)
    assert out.returncode == 0, f"the browser refused an offered id: {out.stderr}"
    assert json.loads(out.stdout) == len(ids)


def test_the_picker_groups_divisions_under_the_world_s_own_level_words(tmp_path):
    """An author who calls their levels State and County sees States and
    Counties, and a province they renamed under its new name."""
    path = _divided_world(tmp_path)
    groups = {entry["level"]: entry["group"] for entry in cartography.division_entries(str(path))}
    assert groups == {1: "States", 2: "Counties"}
    first = cartography.division_entries(str(path))[0]
    assert first["name"].startswith("State of")
    save_lore_overrides(str(path), {"provinces": {
        "depth": 2, "level_names": {"0": "Country", "1": "State", "2": "County"},
        "edits": {first["id"]: {"name": "Northmarch"}}}})
    renamed = {entry["id"]: entry["name"] for entry in cartography.division_entries(str(path))}
    assert renamed[first["id"]] == "Northmarch"
    offered = {entry["id"]: entry for entry in render_studio.plan(
        str(path), layers=["divisions"])["division_editor"]}
    assert offered[first["id"]]["group"] == "States"
    assert offered["ring"]["group"] is None, "a described region took a political level's group"


def test_listing_stale_divisions_does_not_hide_them_from_later_readers(tmp_path):
    """An unsolved listing that finds the saved divisions stale is not
    remembered as the answer: the next ordinary reader still divides."""
    import numpy as np
    from world import divisions

    path = _divided_world(tmp_path)
    assert divisions.named_rows(str(path)), "the fixture was not divided deeper"
    # The ground moves (a sculpt or Edit map save rewrites the archive), so the
    # saved counties are stale until something solves them again.
    archive = path / "world_data.npz"
    with np.load(archive, allow_pickle=False) as data:
        arrays = {key: np.asarray(data[key]) for key in data.files}
    arrays["elevation"] = arrays["elevation"] + np.float32(1.0)
    np.savez_compressed(archive, **arrays)
    listed = cartography.division_entries(str(path))
    assert {entry["level"] for entry in listed} == {1}, "a stale county was offered"
    assert divisions.named_rows(str(path)), "the listing hid the counties from the next reader"
