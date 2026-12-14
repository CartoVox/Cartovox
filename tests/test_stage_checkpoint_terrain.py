"""A rebuild that changes only the peoples starts at the peoples, and draws what a full one draws.

The saved ground (world/stage_checkpoint.py, "The ground") is keyed by
everything tectonics through the crops read and nothing the peoples do, so
choosing "Only the realms and places I make", drawing a realm or removing one
does not run tectonics, climate and hydrology again.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import stage_checkpoint as checkpoint
from world.config import CONFIG, PlanetConfig

from tests.test_stage_checkpoint import _differences

#: Fields the ground decides; a rebuild of the peoples leaves them alone.
GROUND = ("elevation", "temp_annual", "precip_annual", "biome_id", "land")


# ---------------------------------------------------------------------------
# The key: exactly the peoples are left out
# ---------------------------------------------------------------------------

def _ctx(tmp_path, cfg=CONFIG, overrides=None):
    return SimpleNamespace(
        cfg=cfg, seed=7, out_dir=str(tmp_path), overrides_data=overrides or {},
        terrain_protection=None, previous_summary={}, names_before=None,
        name_continuity=False, story_seed=7)


def test_every_peoples_setting_is_a_real_setting_and_none_is_the_grounds():
    fields = {field.name for field in dataclasses.fields(PlanetConfig)}
    assert checkpoint.CIVILISATION_FIELDS <= fields
    assert not checkpoint.CIVILISATION_FIELDS & checkpoint.PUBLISH_ONLY_FIELDS
    # What the ground's stage objects keep covers what the names half reads.
    for cls, names in checkpoint.READ.items():
        if cls in ("Civilization", "Fantasy", "Settlements"):
            continue  # simulated after the ground, never read back from it
        assert names <= checkpoint.TERRAIN_READ[cls], cls


def test_a_season_keeps_what_is_drawn_from_it_and_refuses_the_rest():
    import io
    import pickle
    season = {"temperature": np.zeros((40, 40)), "precip_mm": np.ones((40, 40)),
              "declination_deg": 23.4, "moisture_budget": {"ocean_evaporation": 1.0}}
    part = checkpoint._PartMapping.of(season, checkpoint.SEASON_READ)
    again = checkpoint._Unpickler(io.BytesIO(pickle.dumps(part, protocol=5)),
                                  SimpleNamespace(), []).load()
    for kept in (part, again):
        assert kept["declination_deg"] == 23.4 and kept.get("temperature") is not None
        assert "moisture_budget" in kept and len(kept) == 4 and kept
        for read in (lambda: kept["moisture_budget"], lambda: kept.get("moisture_budget"),
                     lambda: list(kept.items()), lambda: list(kept)):
            with pytest.raises(checkpoint.CheckpointMiss):
                read()


def test_the_ground_key_ignores_the_peoples_and_nothing_else(tmp_path):
    base = checkpoint.terrain_inputs(_ctx(tmp_path))
    changes = {"civilisation": "authored", "realm_source": "authored",
               "build_realms": False, "n_minor_realms": 0,
               "n_cradles": 3, "wilderness_share": 0.5, "realm_reach_km": 900.0,
               "build_roads": False, "build_sea_lanes": False, "w_coast": 0.5,
               "drawn_realm_hold": 0.5, "use_domestication_hearths": True}
    for field, value in changes.items():
        moved = checkpoint.terrain_inputs(_ctx(tmp_path, dataclasses.replace(CONFIG, **{field: value})))
        assert moved == base, field
        # The simulation's own key still answers for every one of them.
        assert checkpoint.head_inputs(_ctx(tmp_path, dataclasses.replace(CONFIG, **{field: value})))[
            "config"] != checkpoint.head_inputs(_ctx(tmp_path))["config"], field
    for field, value in {"axial_tilt_deg": 31.0, "sea_level_m": 40.0,
                         "fantasy_enabled": not CONFIG.fantasy_enabled}.items():
        moved = checkpoint.terrain_inputs(_ctx(tmp_path, dataclasses.replace(CONFIG, **{field: value})))
        assert moved["config"] != base["config"], field


def test_the_ground_key_ignores_the_peoples_edits_and_files(tmp_path):
    base = checkpoint.terrain_inputs(_ctx(tmp_path))
    peoples = {"feature_removals": [
        {"domain": "civilization", "feature_type": "settlement", "action": "add", "lat": 1, "lon": 2},
        {"domain": "settlement", "feature_type": "realm", "action": "remove", "lat": 1, "lon": 2},
        {"domain": "settlement", "feature_type": "road", "action": "remove", "lat": 1, "lon": 2},
        {"domain": "fantasy", "feature_type": "magical_region", "action": "remove", "lat": 1, "lon": 2}],
        "custom_pois": [{"name": "A pin", "lat": 0, "lon": 0}]}
    assert checkpoint.terrain_inputs(_ctx(tmp_path, overrides=peoples))["edits"] == \
        checkpoint.terrain_inputs(_ctx(tmp_path, overrides={"feature_removals": []}))["edits"]
    lake = {"feature_removals": [{"domain": "hydrology", "feature_type": "lake",
                                  "action": "remove", "lat": 1, "lon": 2}]}
    biome = {"feature_removals": [{"domain": "ecology", "feature_type": "biome",
                                   "action": "replace", "lat": 1, "lon": 2}]}
    nudge = {"elevation_nudges": [{"lat": 0, "lon": 0, "radius_km": 300, "delta_m": 400}]}
    region = {"region_briefs": [{"shape": "circle", "lat": 0, "lon": 0, "radius_km": 300,
                                 "text": "a desert"}]}
    for edits in (lake, biome, nudge, region):
        assert checkpoint.terrain_inputs(_ctx(tmp_path, overrides=edits))["edits"] != base["edits"]

    # The realm roster is the peoples'; the world brief's climate zones are
    # the ground's, and the rest of it neither's.
    (tmp_path / "nation_brief.json").write_text(json.dumps({"realms": [{"name": "Ash"}]}))
    assert checkpoint.terrain_inputs(_ctx(tmp_path)) == base
    (tmp_path / "world_brief.json").write_text(json.dumps({
        "thesis": "A warm inner sea.", "civilisation": {"density": "dense"}, "climate_zones": []}))
    assert checkpoint.terrain_inputs(_ctx(tmp_path)) == base
    (tmp_path / "world_brief.json").write_text(json.dumps({
        "climate_zones": [{"climate": "desert", "where": "centre", "size": "large"}]}))
    assert checkpoint.terrain_inputs(_ctx(tmp_path))["files"] != base["files"]
    (tmp_path / "world_brief.json").unlink()

    # Drawn towns and borders are the peoples'; drawn rivers are the ground's.
    recipe = tmp_path / "terrain_import_recipe.json"
    drawing = {"drawn_canvas": {"rivers": [], "cities": [], "realms": []}}
    recipe.write_text(json.dumps(drawing))
    plain = checkpoint.terrain_inputs(_ctx(tmp_path))["files"]
    drawing["drawn_canvas"]["cities"] = [{"name": "Ash", "lon": 3, "lat": 4}]
    drawing["drawn_canvas"]["realms"] = [{"name": "Ember", "points": [[0, 0], [5, 0], [5, 5]]}]
    recipe.write_text(json.dumps(drawing))
    assert checkpoint.terrain_inputs(_ctx(tmp_path))["files"] == plain
    drawing["drawn_canvas"]["rivers"] = [{"name": "Grey", "points": [[0, 0], [5, 5]]}]
    recipe.write_text(json.dumps(drawing))
    assert checkpoint.terrain_inputs(_ctx(tmp_path))["files"] != plain


class _Reads:
    """Records every setting read while it is on (not a dataclass copy's)."""

    names: set = set()
    on = False


def _recording(cfg):
    class Recording(type(cfg)):
        def __getattribute__(self, name):
            if _Reads.on and not name.startswith("_"):
                caller = sys._getframe(1).f_code.co_filename
                if not caller.endswith(("dataclasses.py", "copy.py")):
                    _Reads.names.add(name)
            return super().__getattribute__(name)
    recorded = object.__new__(Recording)
    recorded.__dict__.update(cfg.__dict__)
    return recorded


def test_the_ground_reads_no_peoples_setting(tmp_path):
    """The proof behind the key: simulate the ground and record every setting read."""
    from world.generation_policy import story_config
    from world.override import _simulate_terrain
    from world.progress import FULL_PIPELINE, Progress
    from world.sphere import Grid

    cfg = dataclasses.replace(CONFIG, seed=5, width=64, height=32, out_dir=str(tmp_path),
                              moisture_iterations=10, current_iterations=20, erosion_passes=1)
    recorded = _recording(cfg)
    ctx = SimpleNamespace(
        generation=False, seed=5, out_dir=str(tmp_path), cfg=recorded,
        grid=Grid(cfg.width, cfg.height, cfg.radius_km), overrides_data={},
        terrain_protection=None, previous_summary={}, names_before=None,
        step=lambda *_a, **_k: None, prog=Progress(FULL_PIPELINE, None), local_paths={},
        emit_preview=None)
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = int(ctx.story_cfg.seed)
    _Reads.names = set()
    _Reads.on = True
    try:
        _simulate_terrain(ctx)
    finally:
        _Reads.on = False
    assert _Reads.names, "nothing was recorded"
    assert "seed" in _Reads.names and "axial_tilt_deg" in _Reads.names
    assert not _Reads.names & checkpoint.CIVILISATION_FIELDS, sorted(
        _Reads.names & checkpoint.CIVILISATION_FIELDS)


# ---------------------------------------------------------------------------
# A real world: rebuilds that start at the peoples, against full ones
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def library(tmp_path_factory):
    root = tmp_path_factory.mktemp("terrain-checkpoint")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=96, height=48, out_dir=str(built), moisture_iterations=20,
            current_iterations=40, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        library = SimpleNamespace(root=root, live=root / "live")

        def rebuild(source: Path, name: str, *, edits=None, settings=None, nation=None,
                    keep: bool = True):
            from world.override import resimulate_with_overrides
            shutil.rmtree(library.live, ignore_errors=True)
            shutil.copytree(source, library.live)
            if not keep:
                shutil.rmtree(library.live / checkpoint.CACHE_DIR, ignore_errors=True)
            config_path = library.live / "world_config.json"
            config = json.loads(config_path.read_text())
            if settings:
                config.update(settings)
                config_path.write_text(json.dumps(config))
            if nation is not None:
                (library.live / "nation_brief.json").write_text(json.dumps(nation))
            log = []
            resimulate_with_overrides("probe", int(config["seed"]), "balanced", edits or {},
                                      output_dir=str(library.live), register=False,
                                      name_continuity=True, log_callback=log.append)
            target = root / name
            shutil.rmtree(target, ignore_errors=True)
            os.rename(library.live, target)
            return target, "\n".join(log)

        library.rebuild = rebuild
        library.first, library.first_log = rebuild(built, "first")
        yield library
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _pair(library, name, **change):
    resumed, resumed_log = library.rebuild(library.first, f"{name}-resumed", **change)
    full, full_log = library.rebuild(library.first, f"{name}-full", keep=False, **change)
    assert "starts at the peoples" in resumed_log, resumed_log
    assert "did not hold" not in resumed_log
    assert "simulating the whole world" in full_log
    assert _differences(full, resumed) == []
    return resumed


def test_a_full_rebuild_keeps_the_ground(library):
    assert "kept the ground" in library.first_log
    assert (library.first / checkpoint.CACHE_DIR / checkpoint.TERRAIN_DATA_NAME).is_file()


def test_no_peoples_starts_at_the_peoples_and_matches_a_full_rebuild(library):
    resumed = _pair(library, "none", settings={"civilisation": "none"})
    summary = json.loads((resumed / "world_summary.json").read_text())
    assert summary["cradles"] == []
    # The ground stays for the next change of mind.
    assert (resumed / checkpoint.CACHE_DIR / checkpoint.TERRAIN_DATA_NAME).is_file()


def test_only_my_realms_with_a_nation_brief_matches_a_full_rebuild(library):
    summary = json.loads((library.first / "world_summary.json").read_text())
    seat = summary["cradles"][0]
    nation = {"realms": [{"id": "realm_ember", "name": "Ember", "capital": "Ashfall",
                          "homeland": {"lat": seat["lat"], "lon": seat["lon"],
                                       "radius_km": 600, "pinned": True}}]}
    resumed = _pair(library, "authored", settings={"civilisation": "authored"}, nation=nation)
    after = json.loads((resumed / "world_summary.json").read_text())
    assert len(after["cradles"]) == 1
    assert after["realm_reach"]["seats"] == 1  # no generated provincial realms


def test_a_removed_realm_is_never_founded_and_matches_a_full_rebuild(library):
    summary = json.loads((library.first / "world_summary.json").read_text())
    seat = summary["cradles"][1]
    removal = {"feature_removals": [{
        "domain": "settlement", "feature_type": "realm", "action": "remove",
        "feature_id": "settlement:realm:1:0-0", "lat": seat["lat"], "lon": seat["lon"],
        "seat_lat": seat["lat"], "seat_lon": seat["lon"], "realm_id": 1}]}
    resumed = _pair(library, "removed", edits=removal)
    after = json.loads((resumed / "world_summary.json").read_text())
    cells = {(row["row"], row["col"]) for row in after["cradles"]}
    assert (seat["row"], seat["col"]) not in cells
    report = after["feature_edits"]["settlement"]
    assert [row["status"] for row in report if row.get("feature_type") == "realm"] == ["applied"]
    with np.load(resumed / "world_data.npz") as data:
        realm = data["realm"]
    assert realm[seat["row"], seat["col"]] < 0 or realm[seat["row"], seat["col"]] != 1 or \
        len(after["cradles"]) < len(summary["cradles"])


def test_painted_ground_and_a_merge_start_at_the_peoples_and_match_a_full_rebuild(library):
    """The Nations panel's edits (world/nations.py) are the peoples' alone:
    the rebuild keeps the ground, draws what a full one draws, and the
    painted cells belong to the nation they were painted for."""
    from world.nations import nation_rows, stage_operation
    first = str(library.first)
    rows = [row for row in nation_rows(first)["nations"]
            if row["cells"] and row["capital"]["lat"] is not None]
    rows.sort(key=lambda row: -row["cells"])
    giver, taker, merged = rows[0], rows[1], rows[-1]
    with np.load(library.first / "world_data.npz") as data:
        realm, land = data["realm"], data["land"].astype(bool)
        ground = {name: data[name].copy() for name in GROUND}
    height, width = realm.shape
    seat = (int((90 - giver["capital"]["lat"]) / 180 * height),
            int((giver["capital"]["lon"] + 180) % 360 / 360 * width))
    cells = np.argwhere(land & (realm == giver["value"]))
    far = cells[np.argmax(np.abs(cells - np.array(seat)).sum(axis=1))]
    lat = 90 - (far[0] + 0.5) * 180 / height
    lon = -180 + (far[1] + 0.5) * 360 / width
    painted = stage_operation(first, {"action": "assign", "target": taker["value"],
                                      "fill": "line", "radius_km": 400,
                                      "path": [{"lat": lat, "lon": lon}]})
    assert painted["summary"]["changed_cells"] > 0
    merge = stage_operation(first, {"action": "merge", "nation": merged["value"],
                                    "into": taker["value"]})
    edits = {"feature_removals": [dict(row, id=f"edit_nations_probe{index:02d}")
                                  for index, row in enumerate(
                                      painted["operations"] + merge["operations"])]}
    resumed = _pair(library, "painted", edits=edits)
    after = json.loads((resumed / "world_summary.json").read_text())
    report = [row for row in after["feature_edits"]["settlement"]
              if row.get("feature_type") == "realm"]
    statuses = {row["id"]: row["status"] for row in report}
    assert len(statuses) == 3
    # The paint and the merge's removal always act; the merge's own grant
    # may find its ground already the taker's once the removal has run
    # (a small nation beside it), which is "no_change", not a miss --
    # the cells are checked below either way.
    assert statuses.pop("edit_nations_probe00") == "applied"
    merge_rows = sorted(statuses.values())
    assert "applied" in merge_rows and set(merge_rows) <= {"applied", "no_change"}
    merged_cells = np.argwhere(land & (realm == merged["value"]))
    with np.load(resumed / "world_data.npz") as data:
        rebuilt = data["realm"]
        for name, values in ground.items():
            assert np.array_equal(data[name], values), name
    # The taker is found again by its capital, whatever number it now has.
    names = after["names"]["realms"]
    value = next(int(key[1:]) - 1 for key, name in names.items() if name == taker["name"])
    assert rebuilt[far[0], far[1]] == value
    assert merged["name"] not in names.values()
    assert all(rebuilt[r, c] == value for r, c in merged_cells)


def test_a_sculpted_capital_is_the_only_hearth_when_only_my_places_are_kept(library):
    summary = json.loads((library.first / "world_summary.json").read_text())
    seat = summary["cradles"][2]
    capital = {"feature_removals": [{
        "domain": "civilization", "feature_type": "settlement", "action": "add",
        "feature_id": "civilization:settlement:C9", "feature_role": "C9",
        "settlement_tier": "capital", "lat": seat["lat"], "lon": seat["lon"],
        "target_lat": seat["lat"], "target_lon": seat["lon"]}]}
    rebuilt, log = library.rebuild(library.first, "sculpted", edits=capital,
                                   settings={"civilisation": "authored"})
    assert "starts at the peoples" in log
    after = json.loads((rebuilt / "world_summary.json").read_text())
    # No invented founding hearth beside the one the author placed.
    assert len(after["cradles"]) == 1
    assert (after["cradles"][0]["row"], after["cradles"][0]["col"]) == (seat["row"], seat["col"])


def _realm_grid(world):
    with np.load(world / "world_data.npz") as data:
        return data["realm"].copy(), data["elevation"].copy()


def test_lore_and_authored_world_controls_reopen_the_published_world(library):
    from unittest.mock import Mock
    from studio_routes.jobs import post_civilisation, post_generated_lore
    from studio_routes.world_manuscript_reads import get_gazetteer
    from world.lore_override import get_lore_overrides, save_lore_overrides
    from world.manager import worlds_dir

    root = Path(worlds_dir())
    assert root.is_relative_to(library.root)
    world = root / "saved-control-test"
    shutil.copytree(library.first, world)
    saved = json.loads((world / "world_summary.json").read_text())
    assert saved["names"]["cities"] and saved["lore"]["story_hooks"]
    edits = get_lore_overrides(str(world))
    edits["story_hooks"]["append"] = [{"title": "My own story", "synopsis": "An authored hook."}]
    save_lore_overrides(str(world), edits)

    def perform(route, body):
        launcher = _Launcher()
        reply = route(world.name, str(world), body, {"launch": launcher})
        assert reply.status == 200, reply.body
        handle = Mock()
        launcher.launches[0].runner(handle)
        assert not handle.fail.called, handle.fail.call_args
        handle.complete.assert_called_once()
        return json.loads((world / "world_summary.json").read_text())

    story = perform(post_generated_lore, {"mode": "none"})
    assert [row["title"] for row in story["lore"]["story_hooks"]] == ["My own story"]
    assert story["names"]["cities"] == saved["names"]["cities"]
    after = perform(post_civilisation, {"authored_world": True})
    assert [row["title"] for row in after["lore"]["story_hooks"]] == ["My own story"]
    assert not any(after["names"][k] for k in ("cities", "realms", "languages", "tongues"))
    assert np.array_equal(_realm_grid(world)[1], _realm_grid(library.first)[1])
    realm, elevation = _realm_grid(world)
    assert (realm[elevation > 0] < 0).all()
    vectors = json.loads((world / "world_features.geojson").read_text())
    types = {feature["properties"].get("type") for feature in vectors["features"]}
    assert "Land" in types and "Capital City" not in types
    index = get_gazetteer(world.name, str(world), {}, {})
    assert index.status == 200, index.body
    assert not any(row["kind"] in {"cities", "realms", "tongues"} for row in index.body["entries"])

    # Start writing on the cleared terrain and reopen the map and Gazetteer.
    seat = saved["cradles"][0]
    from world.names import family_order
    family = family_order()[0]
    nation = {"realms": [{"id": "realm_ember", "name": "Ember", "capital": "Ashfall",
                         "language_family": family, "language_family_mode": "lock",
                         "homeland": {"lat": seat["lat"], "lon": seat["lon"],
                                      "radius_km": 600, "pinned": True}}]}
    (world / "nation_brief.json").write_text(json.dumps(nation))
    authored = perform(post_civilisation, {"found_drawn": True})
    assert list(authored["names"]["cities"].values()) == ["Ashfall"]
    assert list(authored["names"]["realms"].values()) == ["Ember"]
    assert set(authored["names"]["tongues"]) == {family}
    assert np.array_equal(_realm_grid(world)[1], _realm_grid(library.first)[1])
    reopened = get_gazetteer(world.name, str(world), {}, {}).body
    assert {"Ashfall", "Ember"} <= {row["name"] for row in reopened["entries"]}


def test_refused_peoples_archive_swap_preserves_the_open_world(library, monkeypatch):
    from unittest.mock import Mock
    from studio_routes.jobs import post_civilisation
    from world import manifest
    from world.manager import worlds_dir

    world = Path(worlds_dir()) / "refused-peoples-test"
    assert world.is_relative_to(library.root)
    shutil.copytree(library.first, world)
    files = ["world_data.npz", "world_summary.json", "world_lore.json", "world_config.json"]
    previous = {name: (world / name).read_bytes() for name in files}
    replace = manifest.replace_file
    denied = []

    def refuse_publication(source, target):
        if Path(target) == world / "world_data.npz" and not denied:
            denied.append(target)
            raise PermissionError("[WinError 5] Access is denied")
        return replace(source, target)

    monkeypatch.setattr(manifest, "replace_file", refuse_publication)
    launcher = _Launcher()
    reply = post_civilisation(world.name, str(world), {"authored_world": True}, {"launch": launcher})
    assert reply.status == 200
    handle = Mock()
    launcher.launches[0].runner(handle)
    assert denied
    handle.fail.assert_called_once()
    assert handle.fail.call_args.kwargs["world_unchanged"] is True
    assert {name: (world / name).read_bytes() for name in files} == previous


def test_clearing_generated_realms_keeps_the_towns_and_founds_no_realm(library):
    """"Clear generated realms" with nothing drawn: every town, no realm."""
    before = json.loads((library.first / "world_summary.json").read_text())
    resumed = _pair(library, "cleared", settings={"realm_source": "authored"})
    after = json.loads((resumed / "world_summary.json").read_text())
    assert after["cradles"] == []
    # The generated hearths are towns now: the same places, none of them a seat.
    places = lambda summary: {(row["row"], row["col"]) for key in (  # noqa: E731
        "cradles", "secondary_centres", "towns") for row in summary[key]}
    assert places(after) == places(before)
    assert len(after["towns"]) == len(before["towns"])
    realm, elevation = _realm_grid(resumed)
    assert (realm[elevation > 0] < 0).all(), "a realm was founded that nobody drew"
    assert after["names"]["realms"] == {}
    # The world still speaks: its tongues come from the hearths that stepped down.
    assert after["names"]["world"] == before["names"]["world"]
    assert after["names"]["tongues"]
    # "Keep generated realms" puts them back, from the same saved ground.
    kept, log = library.rebuild(resumed, "kept", settings={"realm_source": "generated"})
    assert "starts at the peoples" in log
    again = json.loads((kept / "world_summary.json").read_text())
    assert len(again["cradles"]) == len(before["cradles"])


def test_with_generated_realms_cleared_a_drawn_realm_is_the_only_realm(library):
    summary = json.loads((library.first / "world_summary.json").read_text())
    seat = summary["cradles"][1]
    lat, lon = seat["lat"], seat["lon"]
    border = [[lon - 12, lat + 9], [lon + 12, lat + 9], [lon + 12, lat - 9], [lon - 12, lat - 9]]
    nation = {"realms": [{"id": "realm_emberhold", "name": "Emberhold", "capital": "Cinderfall",
                          "border": border}]}
    resumed = _pair(library, "drawn", settings={"realm_source": "authored"}, nation=nation)
    after = json.loads((resumed / "world_summary.json").read_text())
    assert len(after["cradles"]) == 1
    assert after["realm_reach"]["seats"] == 1
    assert list(after["names"]["realms"].values()) == ["Emberhold"]
    # The generated towns stay, beside the drawn realm's capital (which takes
    # one town's place, as any placed hearth does), and the generated hearths
    # are regional centres that raise no flag.
    assert len(after["towns"]) == len(summary["towns"]) - 1
    assert len(after["secondary_centres"]) == (
        len(summary["secondary_centres"]) + len(summary["cradles"]) - 1)
    report = json.loads((resumed / "nation_brief_report.json").read_text())
    assert not any(finding["request"] == "founded"
                   for finding in report["realms"][0]["findings"])


def test_a_terrain_edit_still_sends_the_rebuild_to_tectonics(library):
    from world.override import get_world_overrides, _merge_overrides
    # A world is priced where it was built: its folder is part of its settings.
    world = library.live
    shutil.rmtree(world, ignore_errors=True)
    shutil.copytree(library.first, world)
    edits = _merge_overrides(get_world_overrides(str(world)), {})
    assert checkpoint.would_resume_terrain(str(world), edits, {"civilisation": "none"}) == (True, "")
    nudge = _merge_overrides(get_world_overrides(str(world)), {"elevation_nudges": [
        {"id": "edit_terrain_ck", "lat": 0, "lon": 0, "radius_km": 300, "mode": "delta",
         "delta_m": 400}]})
    assert checkpoint.would_resume_terrain(str(world), nudge) == (
        False, "a terrain, river, lake or biome edit changed")
    assert checkpoint.would_resume_terrain(str(world), edits, {"axial_tilt_deg": 31.0}) == (
        False, "a setting the ground reads changed")
    price = checkpoint.peoples_price(str(world), {"civilisation": "none"})
    assert price["starts_at"] == "peoples" and price["seconds"] >= 1


# ---------------------------------------------------------------------------
# Roads on a saved world: switched on, and drawn by the author
# ---------------------------------------------------------------------------

def _roads_pair(library, source, name, *, start="starts at the peoples", **change):
    """A rebuild that keeps at least the ground, and a full one, from one world."""
    import time
    started = time.perf_counter()
    resumed, resumed_log = library.rebuild(source, f"{name}-resumed", **change)
    resumed_seconds = time.perf_counter() - started
    started = time.perf_counter()
    full, full_log = library.rebuild(source, f"{name}-full", keep=False, **change)
    full_seconds = time.perf_counter() - started
    assert start in resumed_log, resumed_log
    assert "did not hold" not in resumed_log
    assert "simulating the whole world" in full_log
    assert _differences(full, resumed) == []
    print(f"{name}: resumed {resumed_seconds:.1f} s, full {full_seconds:.1f} s")
    return resumed, resumed_log


@pytest.fixture(scope="module")
def roadless(library):
    """The world built again with roads off, as a tester's world was."""
    world, log = library.rebuild(library.first, "roadless",
                                 settings={"build_roads": False, "build_sea_lanes": False})
    assert "starts at the peoples" in log
    source = json.loads((world / "atlas_source.json").read_text())
    assert source["settlement"]["roads"] == [] and source["settlement"]["sea_lanes"] == []
    return world


def test_roads_switched_on_start_at_the_peoples_and_match_a_full_rebuild(library, roadless):
    from world.moisture import SOURCE_FIELD_NAMES
    resumed, _log = _roads_pair(library, roadless, "roads-on",
                                settings={"build_roads": True, "build_sea_lanes": True})
    source = json.loads((resumed / "atlas_source.json").read_text())
    assert source["settlement"]["roads"], "generated roads are back"
    assert set(source["settlement"]["road_drawn"]) == {None}
    # The ground is the one the roadless world had.
    with np.load(roadless / "world_data.npz") as before, \
            np.load(resumed / "world_data.npz") as after:
        assert before["elevation"].tobytes() == after["elevation"].tobytes()
        # Publishing the saved ground keeps its diagnostic moisture fields,
        # including evaporation, rather than forcing a second full simulation.
        for name in SOURCE_FIELD_NAMES:
            assert name in before.files and name in after.files, name
            assert before[name].dtype == after[name].dtype == np.float32, name
            assert before[name].shape == after[name].shape, name
            assert before[name].tobytes() == after[name].tobytes(), name


def _drawn_road(library, ends=("C1", "C2")):
    summary = json.loads((library.first / "world_summary.json").read_text())
    places = {f"C{index}": row for index, row in enumerate(summary["cradles"], 1)}
    first, second = (places[role] for role in ends)
    # Drawn a little off each town, through a bend, as a click beside a town is.
    middle = [(first["lon"] + second["lon"]) / 2 + 1.5, (first["lat"] + second["lat"]) / 2]
    return {"id": "edit_road_kingsway", "domain": "settlement", "action": "draw",
            "feature_type": "road", "name": "The King's Way", "road_class": "trunk",
            "points": [[first["lon"] + 0.4, first["lat"]], middle,
                       [second["lon"], second["lat"] - 0.4]],
            "lat": middle[1], "lon": middle[0]}


def test_a_drawn_road_with_generated_roads_off_matches_a_full_rebuild(library, roadless):
    from world.feature_routes import saved_routes
    road = _drawn_road(library)
    resumed, log = _roads_pair(library, roadless, "drawn", start="rebuild resumes after fantasy",
                               edits={"feature_removals": [road]})
    assert "1 of them yours" in log
    source = json.loads((resumed / "atlas_source.json").read_text())["settlement"]
    assert source["road_drawn"] == ["edit_road_kingsway"]
    assert source["road_names"] == ["The King's Way"]
    assert source["road_class"] == ["trunk"]
    assert source["road_ends"] == [["C1", "C2"]]  # both ends taken to their towns
    summary = json.loads((resumed / "world_summary.json").read_text())
    report = [row for row in summary["feature_edits"]["settlement"]
              if row.get("action") == "draw"]
    assert [row["status"] for row in report] == ["applied"]
    # Every reader of the world's roads sees it.
    routes = saved_routes(str(resumed))
    assert [route["id"] for route in routes] == ["settlement:road:drawn:edit_road_kingsway"]
    features = json.loads((resumed / "world_features.geojson").read_text())["features"]
    drawn = [row["properties"] for row in features
             if row["properties"].get("type") == "Road"]
    assert [(row["name"], row["source"], row["route_class"]) for row in drawn] == [
        ("The King's Way", "author", "trunk")]

    # A later rebuild with nothing new keeps it: it is in the world's own edits.
    again, log = library.rebuild(resumed, "drawn-again")
    assert "starts at the" in log
    kept = json.loads((again / "atlas_source.json").read_text())["settlement"]
    assert kept["road_drawn"] == ["edit_road_kingsway"]

    # With generated roads on, the drawn road joins the network.
    both, _log = library.rebuild(resumed, "drawn-generated", settings={"build_roads": True})
    joined = json.loads((both / "atlas_source.json").read_text())["settlement"]
    assert joined["road_drawn"].count("edit_road_kingsway") == 1
    assert len(joined["roads"]) > 1

    # "No roads" leaves it out, and says so.
    none, log = library.rebuild(resumed, "drawn-none",
                                settings={"build_roads": False, "drawn_roads": False})
    assert "Roads is set to no roads, so your 1 road was left out" in log
    assert json.loads((none / "atlas_source.json").read_text())["settlement"]["roads"] == []


# ---------------------------------------------------------------------------
# The saved-world control
# ---------------------------------------------------------------------------

class _Launcher:
    def __init__(self):
        self.launches = []

    def __call__(self, spec):
        self.launches.append(spec)
        return {"status": "started", **spec.started_response}, 200


def test_the_realms_and_settlements_route(tmp_path):
    from studio_routes.jobs import dispatch_job_route
    world = tmp_path / "world_r"
    world.mkdir()
    (world / "world_config.json").write_text(json.dumps({"seed": 7, "civilisation": "full"}))

    def post(body):
        launcher = _Launcher()
        response = dispatch_job_route(
            "/api/worlds/world_r/civilisation", body=body, worlds_root=str(tmp_path),
            context={"worlds_root": lambda: str(tmp_path), "launch": launcher})
        return response, launcher

    bad, launcher = post({"civilisation": "some"})
    assert bad.status == 400 and not launcher.launches
    bad, _ = post({"build_realms": "yes"})
    assert bad.status == 400
    same, launcher = post({"civilisation": "full"})
    assert same.status == 409 and same.body["reason"] == "unchanged" and not launcher.launches
    bad, _ = post({"realm_source": "mine"})
    assert bad.status == 400
    bad, _ = post({"clear": True, "keep": True})
    assert bad.status == 400
    preview, launcher = post({"preview": True})
    assert preview.status == 200 and not launcher.launches
    assert preview.body["current"] == {"civilisation": "full", "realm_source": "generated",
                                       "build_realms": True, "build_roads": True,
                                       "drawn_roads": True, "build_sea_lanes": True,
                                       "drawn_sea_lanes": True}
    assert preview.body["counts"] == {"realms": 0, "briefed": 0, "drawn": 0, "roads_drawn": 0,
                  "roads_imported": 0, "sea_lanes_drawn": 0, "sea_lanes_imported": 0,
                                       "railways_drawn": 0, "railways_imported": 0}
    assert preview.body["labels"]["realm_source"] == {
        "generated": "Generated realms", "authored": "Only the realms I draw"}
    assert preview.body["price"]["starts_at"] == "tectonics"  # this world kept no ground
    # Clear generated realms keeps the towns: only where the realms come from changes.
    cleared, launcher = post({"clear": True})
    assert cleared.status == 200 and cleared.body["label"] == "Generated realms cleared"
    assert (cleared.body["civilisation"], cleared.body["realm_source"]) == ("full", "authored")
    spec = launcher.launches[0]
    assert spec.kind == "civilisation"
    kept, launcher = post({"keep": True})
    assert kept.status == 409 and kept.body["reason"] == "unchanged"  # already generated
    towns, launcher = post({"civilisation": "authored"})
    assert towns.body["label"] == "Towns and settlements: Only the places I place"
    source, launcher = post({"realm_source": "authored"})
    assert source.body["label"] == "Realms: Only the realms I draw"
    borders, launcher = post({"build_realms": False})
    assert borders.body["label"] == "Realm borders switched off"
    drawn, launcher = post({"found_drawn": True})
    assert drawn.status == 200 and drawn.body["label"] == "The realms you drew founded"
    # Keep generated realms undoes a clear, on a world that was cleared.
    (world / "world_config.json").write_text(json.dumps(
        {"seed": 7, "civilisation": "full", "realm_source": "authored"}))
    kept, launcher = post({"keep": True})
    assert kept.status == 200 and kept.body["label"] == "Generated realms kept"
    assert kept.body["realm_source"] == "generated"
    # The world detail says the same thing, for the dashboard row.
    from studio_routes.jobs import realms_setting
    assert realms_setting(str(world)) == {
        "available": True, "civilisation": "full", "realm_source": "authored",
        "build_realms": True, "build_roads": True, "drawn_roads": True,
        "build_sea_lanes": True, "drawn_sea_lanes": True, "roads": "generated",
        "sea_lanes": "generated", "road_join_km": 30.0,
        "counts": {"realms": 0, "briefed": 0, "drawn": 0, "roads_drawn": 0,
                  "roads_imported": 0, "sea_lanes_drawn": 0, "sea_lanes_imported": 0,
                  "railways_drawn": 0, "railways_imported": 0}}


def test_roads_and_sea_lanes_on_a_saved_world(tmp_path):
    """A world built without roads gets them back from Realms & settlements."""
    from studio_routes.jobs import dispatch_job_route, realms_setting
    world = tmp_path / "world_r"
    world.mkdir()
    (world / "world_config.json").write_text(json.dumps(
        {"seed": 7, "civilisation": "full", "build_roads": False, "build_sea_lanes": False}))

    def post(body):
        launcher = _Launcher()
        response = dispatch_job_route(
            "/api/worlds/world_r/civilisation", body=body, worlds_root=str(tmp_path),
            context={"worlds_root": lambda: str(tmp_path), "launch": launcher})
        return response, launcher

    # A world built with roads off reads as "only the roads I draw": none drawn yet.
    assert realms_setting(str(world))["roads"] == "authored"
    for bad_body in ({"roads": "some"}, {"roads": True}, {"sea_lanes": "on"}, {"sea_lanes": 1},
                     {"sea_lanes": True}):
        bad, launcher = post(bad_body)
        assert bad.status == 400 and not launcher.launches, bad_body
    assert realms_setting(str(world))["sea_lanes"] == "authored"
    same, launcher = post({"roads": "authored", "sea_lanes": "authored"})
    assert same.status == 409 and same.body["reason"] == "unchanged" and not launcher.launches
    preview, launcher = post({"preview": True, "roads": "generated"})
    assert preview.status == 200 and not launcher.launches
    assert preview.body["labels"]["roads"] == {
        "generated": "Generated roads", "authored": "Only the roads I draw", "none": "No roads"}
    assert (preview.body["wanted"]["build_roads"], preview.body["wanted"]["drawn_roads"]) == (True, True)
    on, launcher = post({"roads": "generated"})
    assert on.status == 200 and on.body["label"] == "Roads: Generated roads"
    assert on.body["roads"] == "generated" and on.body["sea_lanes"] == "authored"
    spec = launcher.launches[0]
    assert spec.kind == "civilisation" and "rebuilding the peoples" in spec.first_line
    off, launcher = post({"roads": "none"})
    assert off.body["label"] == "Roads: No roads"
    assert preview.body["labels"]["sea_lanes"] == {
        "generated": "Sea lanes between ports", "authored": "Only my sea lanes",
        "none": "No sea lanes"}
    lanes, launcher = post({"sea_lanes": "generated"})
    assert lanes.body["label"] == "Sea lanes: Sea lanes between ports"
    assert lanes.body["sea_lanes"] == "generated"
    preview, _launcher = post({"preview": True, "sea_lanes": "none"})
    assert (preview.body["wanted"]["build_sea_lanes"],
            preview.body["wanted"]["drawn_sea_lanes"]) == (False, False)
    lanes, launcher = post({"sea_lanes": "none"})
    assert lanes.body["label"] == "Sea lanes: No sea lanes"
    # Drawn roads are counted from the applied edits, for the row's summary.
    (world / "overrides.json").write_text(json.dumps({"feature_removals": [
        {"id": "edit_road_aaaaaaaa", "domain": "settlement", "action": "draw",
         "feature_type": "road", "points": [[0, 0], [5, 5]]},
        {"id": "edit_road_bbbbbbbb", "domain": "settlement", "action": "draw",
         "feature_type": "road", "points": [[0, 0], [5, 5]], "enabled": False},
        # An imported map's road and sea lane count as "from your map".
        {"id": "edit_azgaar_road_001", "domain": "settlement", "action": "draw",
         "feature_type": "road", "origin": "azgaar", "points": [[0, 0], [5, 5]]},
        {"id": "edit_azgaar_lane_001", "domain": "settlement", "action": "draw",
         "feature_type": "sea_lane", "origin": "azgaar", "points": [[0, 0], [5, 5]]},
        {"id": "edit_canvas_road_001", "domain": "settlement", "action": "draw",
         "feature_type": "road", "origin": "blank_canvas", "points": [[0, 0], [5, 5]]}]}))
    counts = realms_setting(str(world))["counts"]
    assert (counts["roads_drawn"], counts["roads_imported"]) == (2, 1)
    assert (counts["sea_lanes_drawn"], counts["sea_lanes_imported"]) == (0, 1)


def test_bringing_your_own_lore_keeps_the_density(tmp_path):
    from world.brief import brief_overrides
    _archetype, overrides = brief_overrides({"civilisation": {"density": "sparse", "lore": "none"}})
    assert overrides["generated_lore"] == "none" and overrides["n_cradles"] == 4
    _archetype, overrides = brief_overrides({"civilisation": {"density": "dense", "lore": "none"}})
    assert overrides["generated_lore"] == "none" and overrides["n_minor_realms"] == 18
    _archetype, overrides = brief_overrides({"civilisation": {"density": "authored", "lore": "none"}})
    assert overrides["civilisation"] == "authored" and overrides["generated_lore"] == "none"


def test_a_border_traced_without_a_capital_is_founded_inside_it():
    """The Realm tool's "let CartoVox choose": the border is the homeland."""
    from world.nation_brief import normalise
    brief = normalise({"realms": [{"name": "Emberhold", "border": [
        [-130.0, 30.0], [-110.0, 30.0], [-110.0, 15.0], [-130.0, 15.0]]}]})
    homeland = brief["realms"][0]["homeland"]
    assert homeland is not None and homeland["pinned"] is False
    assert 15.0 < homeland["lat"] < 30.0 and -130.0 < homeland["lon"] < -110.0
    pinned = normalise({"realms": [{"name": "Emberhold", "border": [
        [-130.0, 30.0], [-110.0, 30.0], [-110.0, 15.0]],
        "homeland": {"lat": 20.0, "lon": -120.0, "pinned": True}}]})
    assert pinned["realms"][0]["homeland"]["pinned"] is True


def test_a_realm_removal_steps_its_capital_down_and_keeps_the_place():
    from world.feature_edits import apply_realm_removals
    from world.sphere import Grid

    grid = Grid(36, 18, 6371.0)
    civ = SimpleNamespace(
        cradles=[{"row": 5, "col": 5, "primary": True}, {"row": 9, "col": 20, "primary": True}],
        secondary=[{"row": 12, "col": 30, "primary": False}], towns=[])
    lat = lambda row: 90 - (row + 0.5) * 180 / grid.h  # noqa: E731
    lon = lambda col: -180 + (col + 0.5) * 360 / grid.w  # noqa: E731
    ops = [{"domain": "settlement", "feature_type": "realm", "action": "remove", "id": "a",
            "seat_lat": lat(9), "seat_lon": lon(21)},
           {"domain": "settlement", "feature_type": "realm", "action": "remove", "id": "b",
            "seat_lat": lat(12), "seat_lon": lon(30)},
           {"domain": "settlement", "feature_type": "realm", "action": "remove", "id": "c",
            "seat_lat": lat(1), "seat_lon": lon(1)}]
    reports = apply_realm_removals(grid, civ, ops)
    assert [row["status"] for row in reports] == ["applied", "applied", "unmatched"]
    assert [(c["row"], c["col"]) for c in civ.cradles] == [(5, 5)]
    stepped = [c for c in civ.secondary if c.get("realm_removed")]
    assert len(stepped) == 2 and all(c["no_seat"] and not c["primary"] for c in stepped)


def test_only_the_realms_i_draw_keeps_the_authors_hearths_and_steps_the_rest_down():
    """realm_source "authored": briefed, adopted and Sculptor-placed capitals stay realms."""
    from world.feature_edits import apply_realm_source
    civ = SimpleNamespace(
        cradles=[{"row": 1, "col": 1, "primary": True},
                 {"row": 2, "col": 2, "primary": True, "nation_realm_id": "realm_ash"},
                 {"row": 3, "col": 3, "primary": True, "author_placed": True},
                 {"row": 4, "col": 4, "primary": True, "nation_realm_name": "Ember"}],
        secondary=[{"row": 9, "col": 9, "primary": False}], towns=[])
    generated = apply_realm_source(civ, SimpleNamespace(realm_source="generated"))
    assert generated == {"source": "generated", "kept": 4, "stepped_down": 0}
    assert len(civ.cradles) == 4
    account = apply_realm_source(civ, SimpleNamespace(realm_source="authored"))
    assert account == {"source": "authored", "kept": 3, "stepped_down": 1}
    assert [(c["row"], c["col"]) for c in civ.cradles] == [(2, 2), (3, 3), (4, 4)]
    stepped = civ.secondary[-1]
    assert (stepped["row"], stepped["col"]) == (1, 1)
    assert stepped["no_seat"] and not stepped["primary"] and stepped["realm_generated"]
    # The author's own secondary centre is untouched.
    assert civ.secondary[0] == {"row": 9, "col": 9, "primary": False}


def test_generated_hearths_that_step_down_still_speak_for_their_towns():
    """The world keeps its tongues when its generated realms are cleared."""
    from world.names import NameForge
    from world.sphere import Grid

    grid = Grid(36, 18, 6371.0)
    hearths = [{"row": 4, "col": 5}, {"row": 12, "col": 28}]
    generated = SimpleNamespace(cradles=[dict(h) for h in hearths], secondary=[], towns=[])
    cleared = SimpleNamespace(cradles=[], towns=[], secondary=[
        dict(h, realm_generated=True, no_seat=True) for h in hearths])
    one = NameForge(grid, CONFIG, generated, 11)
    two = NameForge(grid, CONFIG, cleared, 11)
    assert [lang.key for lang in one.hearth_lang] == [lang.key for lang in two.hearth_lang]
    assert two.hearth_ids == ["s1", "s2"]
    assert two.lang_at(12, 29).key == one.lang_at(12, 29).key
    assert two.lang_at(12, 29) is not two.ancient


def test_late_checkpoint_miss_reuses_the_active_publication(library, monkeypatch):
    from world.hydrology import Hydrology
    from world import publication
    original = Hydrology.export_fields
    misses = []

    def late_miss(self):
        if not misses and getattr(type(self), '_checkpoint_missing', ()):
            misses.append(True)
            raise checkpoint.CheckpointMiss('injected late archive read')
        return original(self)

    monkeypatch.setattr(Hydrology, 'export_fields', late_miss)
    output, log = library.rebuild(library.first, 'late-miss', settings={'build_roads': False})
    assert misses == [True]
    assert 'starts at the peoples' in log and 'injected late archive read' in log
    journal = json.loads((output / publication.FILENAME).read_text())
    assert journal['phase'] == 'complete'
    with np.load(output / 'world_data.npz') as fields:
        assert int(fields['lake_routing_schema']) == 2


def test_moved_capital_follows_its_settlement_on_consecutive_rebuilds(library):
    from world.nations import nation_rows, stage_operation
    from world.travel_inputs import travel_places

    first = str(library.first)
    nation = next(row for row in nation_rows(first)["nations"]
                  if row["founding"] and len(row["settlements"]) > 1)
    dest = next(place for place in nation["settlements"] if place["id"] != nation["capital"]["id"])
    edit = stage_operation(first, {"action": "make_capital", "nation": nation["value"],
                                  "settlement": dest["id"]})["operations"][0]
    moved = _pair(library, "moved-capital", edits={"feature_removals": [edit]})
    # Reopen its saved configuration and edits, with the moved world as the
    # input to continuity. An empty batch replays the world's saved author edits.
    again, _log = library.rebuild(moved, "moved-again")
    for folder in (moved, again):
        row = next(r for r in nation_rows(str(folder))["nations"] if r["key"] == nation["key"])
        assert (row["name"], row["value"], row["colour"]) == (nation["name"], nation["value"], nation["colour"])
        assert (row["capital"]["id"], row["capital"]["name"]) == (dest["id"], dest["name"])
        places = {place["id"]: place["tier"] for place in travel_places(str(folder))["places"]}
        assert places[dest["id"].split(":")[1]] == "Capital"
        assert places[nation["capital"]["id"].split(":")[1]] == "City"
        geo = json.loads((folder / "world_features.geojson").read_text())
        by_id = {item["properties"].get("id"): item["properties"] for item in geo["features"]}
        assert by_id[dest["id"].split(":")[1]]["type"] == "Capital City"
        assert by_id[nation["capital"]["id"].split(":")[1]]["type"] == "City"
