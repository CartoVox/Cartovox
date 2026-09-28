"""D-5: the import door offers what an author may want from their map.

Rebuild a world from it (what every import did), keep the land and heights as
supplied, keep the picture as the map, or take a project file as its own
world. Each outcome is a handful of ordinary settings; a rebuild records none,
so a reconstructed import is the import it always was.
"""
from __future__ import annotations

import base64
import io
import json
import os
import tempfile
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from world import import_outcomes as io_
from world.config import CONFIG
from world.hypsometry import SUPPLIED_SHORE_GAP, supplied_elevation
from world.import_workshop import inspect, prepare_generation
from world.sphere import Grid
from world.terrain_import import import_heightfield

W, H = 240, 120


def _heights():
    """A high world: most of its land above 2 km, which a planet's curve would
    pull down and an author may mean."""
    rows = np.linspace(-1.0, 1.0, H)[:, None]
    cols = np.linspace(-1.0, 1.0, W)[None, :]
    shape = np.exp(-((cols + 0.3) ** 2 + rows ** 2) / 0.12)
    land = shape > 0.35
    rise = np.sqrt(np.clip((shape - 0.35) / 0.65, 0.0, 1.0))
    metres = np.where(land, 5.0 + 5500.0 * rise,
                      -4000.0 * (1.0 - shape / 0.35) - 50.0)
    return metres, land


def _png(tone):
    stream = io.BytesIO()
    Image.fromarray(np.rint(np.clip(tone, 0, 1) * 255).astype(np.uint8), "L").save(stream, "PNG")
    return stream.getvalue()


def _tone(metres, top=6500.0, trench=8000.0, sea=0.5):
    return np.where(metres > 0, sea + (1 - sea) * metres / top, sea - sea * (-metres) / trench)


def _mask_png(land):
    pixels = np.zeros((*land.shape, 3), np.uint8)
    pixels[land] = 255
    pixels[~land] = (24, 72, 156)
    stream = io.BytesIO()
    Image.fromarray(pixels, "RGB").save(stream, "PNG")
    return stream.getvalue()


# --- which outcomes a file offers ------------------------------------------

def test_a_heightmap_offers_its_heights_and_its_picture_but_not_a_project():
    metres, _land = _heights()
    rows = {row["id"]: row for row in io_.options({"using_kind": "heightfield"},
                                                   filename="world.png")}
    assert [row["id"] for row in rows.values()] == list(io_.OUTCOMES)
    assert rows["reconstruct"]["available"] and rows["as_supplied"]["available"]
    assert rows["picture"]["available"] and not rows["project"]["available"]
    assert "project file" in rows["project"]["reason"]


def test_a_coastline_mask_has_no_heights_to_keep():
    rows = {row["id"]: row for row in io_.options({"using_kind": "land-water"},
                                                   filename="coast.png")}
    assert not rows["as_supplied"]["available"]
    assert "no heights of its own" in rows["as_supplied"]["reason"]
    # A heightmap guide gives it some.
    rows = {row["id"]: row for row in io_.options(
        {"using_kind": "land-water", "guides": {"layers": {"height": {}}}}, filename="coast.png")}
    assert rows["as_supplied"]["available"]


def test_data_files_and_drawings_cannot_be_kept_as_a_picture():
    for filename, drawn in (("heights.npy", False), ("drawn-world.png", True)):
        rows = {row["id"]: row for row in io_.options({"using_kind": "heightfield"},
                                                       filename=filename, drawn=drawn)}
        assert not rows["picture"]["available"]


def test_a_project_file_offers_its_own_places():
    result = {"using_kind": "elevation-metres",
              "geojson_geometry": {"source": "azgaar", "carried": {"cities": 3, "realms": 2}}}
    rows = {row["id"]: row for row in io_.options(result, filename="world.json")}
    assert rows["project"]["available"] and rows["project"]["carries"]["cities"] == 3
    assert "Azgaar" in rows["project"]["note"]
    record = io_.resolve("project", result, filename="world.json")
    # FMG heights are the author's; the places are theirs and nobody else's.
    assert record["ground"] == "as_supplied" and record["civilisation"] == "authored"
    assert io_.config_fields({"outcome": record}) == {
        "terrain_ground": "as_supplied", "civilisation": "authored", "n_minor_realms": 0}
    # A GeoJSON of towns and roads, no borders: its heights are CartoVox's.
    towns = io_.resolve("project", {"using_kind": "land-water", "geojson_geometry": {
        "source": "geojson", "carried": {"cities": 4}}}, filename="towns.geojson")
    assert io_.config_fields({"outcome": towns}) == {"civilisation": "authored"}


def test_resolve_refuses_what_the_file_cannot_have_and_records_nothing_for_a_rebuild():
    assert io_.resolve("reconstruct", {"using_kind": "land-water"}) is None
    assert io_.resolve(None, {"using_kind": "land-water"}) is None
    with pytest.raises(ValueError, match="no heights"):
        io_.resolve("as_supplied", {"using_kind": "land-water"}, filename="coast.png")
    with pytest.raises(ValueError, match="must be"):
        io_.resolve("sideways", {"using_kind": "heightfield"})
    picture = io_.resolve("picture", {"using_kind": "colour-map"}, filename="map.jpg")
    assert io_.presentation_fields({"outcome": picture}) == {"home_view": "imported_map"}
    assert io_.config_fields({"outcome": picture}) == {}
    assert io_.config_fields({}) == {} and io_.presentation_fields({}) == {}


# --- the prepared import ------------------------------------------------------

def test_a_rebuild_is_prepared_exactly_as_before_and_a_choice_is_recorded():
    metres, _land = _heights()
    data = _png(_tone(metres))
    rebuilt = prepare_generation(data, "high.png", kind="heightfield", sea_level=0.5)
    assert "outcome" not in rebuilt["report"]
    assert "outcome" not in json.dumps(rebuilt["report"]["import_report"])
    kept = prepare_generation(data, "high.png", kind="heightfield", sea_level=0.5,
                              outcome="as_supplied")
    assert kept["data"] == rebuilt["data"]          # the same foundation
    assert kept["report"]["outcome"]["ground"] == "as_supplied"
    preserved = [row["what"] for row in kept["report"]["import_report"]["preserved"]]
    assert "Ground as supplied" in preserved
    with pytest.raises(ValueError):
        prepare_generation(_mask_png(_land), "coast.png", kind="land-water",
                           outcome="as_supplied")


def test_inspect_offers_the_outcomes():
    metres, _land = _heights()
    result = inspect(_png(_tone(metres)), "high.png", kind="heightfield", sea_level=0.5)
    assert [row["id"] for row in result["outcomes"] if row["available"]] == [
        "reconstruct", "as_supplied", "picture"]


# --- heights as supplied ------------------------------------------------------

def test_supplied_heights_are_the_ramp_measured_from_the_water_line():
    tone = np.array([[0.0, 0.25, 0.5, 0.52, 0.75, 1.0]])
    land = tone > 0.5
    elevation, report = supplied_elevation(tone, land, sea_level=0.5, summit_m=6000.0,
                                           trench_m=8000.0)
    assert np.allclose(elevation, [[-8000.0, -4000.0, -1.0, 240.0, 3000.0, 6000.0]])
    assert report["shore_tone"] == report["sea_level_tone"] == 0.5


def test_a_bright_land_sheet_starts_its_land_at_its_own_shore_tone():
    # Land drawn from half-way up the ramp over a sea clipped to black.
    tone = np.array([[0.0, 0.0, 0.5, 0.75, 1.0]])
    land = tone >= 0.5
    elevation, report = supplied_elevation(tone, land, sea_level=0.004, summit_m=6000.0,
                                           trench_m=8000.0)
    assert report["shore_tone"] == 0.5 and 0.5 - 0.004 > SUPPLIED_SHORE_GAP
    assert elevation[0, 2:].tolist() == [1.0, 3000.0, 6000.0]


def _import(tone, folder, **settings):
    path = os.path.join(folder, "map.png")
    Image.fromarray(np.rint(tone * 255).astype(np.uint8), "L").save(path)
    cfg = replace(CONFIG, width=W, height=H, out_dir=folder, terrain_heightmap_path=path,
                  terrain_image_mode="heightfield", terrain_sea_level_fraction=0.5,
                  terrain_sea_level_auto=False, **settings)
    reference = np.where(tone > 0.5, 800.0, -3000.0)
    return import_heightfield(cfg, Grid(W, H, cfg.radius_km), reference_elevation=reference)


def test_a_high_world_kept_as_supplied_stays_high_and_rebuilt_it_is_pulled_down():
    metres, land = _heights()
    tone = _tone(metres)
    with tempfile.TemporaryDirectory() as folder:
        rebuilt = _import(tone, folder)
    with tempfile.TemporaryDirectory() as folder:
        kept = _import(tone, folder, terrain_ground="as_supplied")
    truth = np.median(metres[land])
    assert truth > 2000.0
    assert abs(np.median(kept.elevation[land]) - truth) < 40.0      # an 8-bit step is 25 m
    assert np.median(rebuilt.elevation[land]) < truth - 1000.0
    assert (kept.land == land).all()
    assert kept.report["ground"]["choice"] == "as_supplied"
    assert "ground" not in rebuilt.report


def test_an_unknown_ground_choice_is_refused():
    metres, _land = _heights()
    with tempfile.TemporaryDirectory() as folder, pytest.raises(ValueError, match="terrain_ground"):
        _import(_tone(metres), folder, terrain_ground="sideways")


def test_kept_ground_covers_the_import_and_the_authors_kept_areas():
    from world.override import _kept_ground
    from world.terrain_protection import TerrainProtection
    elev = np.arange(12, dtype=float).reshape(3, 4)
    coverage = np.zeros((3, 4), bool)
    coverage[1, 1:3] = True
    kept_area = TerrainProtection(np.eye(3, 4, dtype=bool), np.zeros(3))
    kept = _kept_ground(elev, coverage, kept_area)
    assert kept.mask.sum() == 4 and (kept.values == elev[kept.mask]).all()
    whole = _kept_ground(elev, None, None)
    assert whole.mask.all()


# --- the picture as the map ---------------------------------------------------

def test_a_world_kept_as_the_picture_opens_on_it(tmp_path):
    from world.presentation import load_presentation, save_presentation
    save_presentation(str(tmp_path), {"projection": "equal-earth"})
    before = (tmp_path / "presentation.json").read_text()
    assert "home_view" not in before and "home_view" not in load_presentation(str(tmp_path))
    save_presentation(str(tmp_path), {"home_view": "imported_map"})
    assert load_presentation(str(tmp_path))["home_view"] == "imported_map"
    save_presentation(str(tmp_path), {"home_view": None})
    assert (tmp_path / "presentation.json").read_text() == before
    save_presentation(str(tmp_path), {"home_view": "somewhere"})
    assert "home_view" not in load_presentation(str(tmp_path))


def test_the_catalogue_opens_the_home_view_once_per_world():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "web" / "map-catalog.js").read_text()
    assert "catalog.presentation?.home_view" in source
    assert "homeViewShownFor = worldId" in source


# --- the job and the recipe ---------------------------------------------------

def _upload(data, name, **interpretation):
    return {"name": name, "data_url": "data:image/png;base64," + base64.b64encode(data).decode(),
            "interpretation": {"confirmed": True, **interpretation}}


def test_the_job_carries_the_choice_into_the_recipe(tmp_path):
    from studio_routes.jobs import _terrain_upload
    metres, _land = _heights()
    data = _png(_tone(metres))
    plain = _terrain_upload(_upload(data, "high.png", kind="heightfield", sea_level=0.5),
                            str(tmp_path))["preparation"]["report"]
    assert "outcome" not in plain
    kept = _terrain_upload(_upload(data, "high.png", kind="heightfield", sea_level=0.5,
                                   outcome="as_supplied"), str(tmp_path))["preparation"]["report"]
    assert io_.config_fields(kept) == {"terrain_ground": "as_supplied"}
    with pytest.raises(ValueError):
        _terrain_upload(_upload(data, "high.png", kind="heightfield", outcome="project"),
                        str(tmp_path))


def test_a_world_recipe_carries_the_choice_and_only_a_real_one(tmp_path):
    from world.world_recipe import _terrain_from_world
    report = {"using_kind": "heightfield", "sea_level": 0.5, "world_completion": {}}
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(report))
    (tmp_path / "source_map_original.png").write_bytes(_png(np.full((8, 16), 0.6)))
    plain = _terrain_from_world(str(tmp_path), {}, [], embed=False)
    assert "outcome" not in plain["interpretation"]
    report["outcome"] = {"choice": "picture", "home_view": "imported_map"}
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(report))
    kept = _terrain_from_world(str(tmp_path), {}, [], embed=False)
    assert kept["interpretation"]["outcome"] == "picture"


def _run_to_build(tmp_path, monkeypatch, report):
    """run_generation up to the build: the config it builds from and the
    presentation it wrote for the new world."""
    from types import SimpleNamespace
    import generate
    from studio_routes.jobs import _atlas_options
    from world import manager
    from world.job_runners import GenerationSpec, run_generation
    from world.presentation import load_presentation
    captured = {}

    class StopAtBuild(Exception):
        pass

    def build(cfg, **_kwargs):
        captured["config"] = cfg
        raise StopAtBuild()

    monkeypatch.setattr(generate, "build_world", build)
    monkeypatch.setattr(manager, "rebuild_index", lambda: None)
    options, _error = _atlas_options({})
    metres, _land = _heights()
    preparation = {"terrain_image_mode": "heightfield", "terrain_sea_level_fraction": 0.5,
                   "report": {"world_completion": {"enabled": False}, **report}}
    out = tmp_path / "new"
    spec = GenerationSpec(
        world_id="new", out_dir=str(out), seed=5, preset="balanced", atlas=False,
        atlas_options=options, tier="sketch", world_name="", user_overrides={},
        world_brief=None, foundation_history_id="", foundation_path="",
        terrain_bytes=_png(_tone(metres)), terrain_filename="source_heightfield.png",
        terrain_source_bytes=_png(_tone(metres)), terrain_source_filename="source_map_original.png",
        terrain_preparation=preparation, nation_brief=None, tectonic_intent=None)
    handle = SimpleNamespace(log=lambda *a: None, checkpoint=SimpleNamespace(),
                             progress=lambda *a: None, cancel=lambda: None,
                             skip_atlas_requested=lambda: False, fail=lambda *a: None)
    run_generation(handle, spec)
    return captured["config"], load_presentation(str(out))


def test_the_runner_builds_each_outcome_from_its_settings(tmp_path, monkeypatch):
    cfg, presentation = _run_to_build(tmp_path / "a", monkeypatch, {})
    assert (cfg.terrain_ground, cfg.civilisation) == ("reconstruct", "full")
    assert "home_view" not in presentation
    cfg, presentation = _run_to_build(tmp_path / "b", monkeypatch, {
        "outcome": {"choice": "picture", "home_view": "imported_map"}})
    assert cfg.terrain_ground == "reconstruct" and presentation["home_view"] == "imported_map"
    cfg, _presentation = _run_to_build(tmp_path / "c", monkeypatch, {
        "outcome": {"choice": "project", "ground": "as_supplied",
                    "civilisation": "authored", "minor_realms": 0}})
    assert (cfg.terrain_ground, cfg.civilisation, cfg.n_minor_realms) == (
        "as_supplied", "authored", 0)
