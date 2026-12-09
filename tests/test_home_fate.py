"""A ruined or recovering home keeps the saved ground and changes the picture."""
import json
import os

import numpy as np
import pytest

from world.biomes import BIOME_INDEX
from world.home_fate import (
    FILE, apply_in_place, cell_reading, copy_and_apply, forecast, load, public,
    set_epoch, shown, stamp,
)
from world.manifest import AUTHORITATIVE_FILES
from world.natural_colour import native_rgb
from world.precommit_hold import NOT_RESTORED
from world.storage import AUTHORED_FILES


def _world(root, rows=4, cols=6, seed=11, alpine=True):
    folder = root / "westhaven"
    folder.mkdir()
    ocean = BIOME_INDEX["ocean"]
    forest = BIOME_INDEX["temperate_forest"]
    biome = np.full((rows, cols), forest, np.int16)
    biome[:, :max(1, cols // 4)] = ocean
    land = biome != ocean
    elevation = np.where(land, 180.0, -240.0).astype(np.float32)
    if alpine and rows > 1 and cols > 3:
        elevation[1, 3] = 3200.0
        biome[1, 3] = BIOME_INDEX["alpine"]
        land[1, 3] = True
    canopy = np.where(land, 0.8, 0.0).astype(np.float32)
    np.savez(folder / "world_data.npz",
             elevation=elevation, land=land, biome_id=biome, canopy=canopy,
             temp_warmest=np.full((rows, cols), 22.0, np.float32),
             precip_annual=np.full((rows, cols), 900.0, np.float32))
    (folder / "world.json").write_text(json.dumps({
        "id": "westhaven", "name": "Westhaven", "seed": seed,
    }), encoding="utf-8")
    (folder / "world_config.json").write_text(json.dumps({"seed": seed}), encoding="utf-8")
    (folder / "world_summary.json").write_text(json.dumps({
        "names": {"cities": {"C1": "Westhaven"}},
        "cradles": [{"row": 1, "col": min(4, cols - 1), "lat": 12.0, "lon": 30.0,
                     "name": "Westhaven"}],
    }), encoding="utf-8")
    return folder


def _arrays(folder):
    with np.load(folder / "world_data.npz", allow_pickle=False) as data:
        return {name: np.array(data[name]) for name in data.files}


def test_the_sidecar_is_authored_and_absent_on_a_living_world(tmp_path):
    world = _world(tmp_path)
    assert FILE in AUTHORED_FILES
    assert FILE in AUTHORITATIVE_FILES
    assert FILE in NOT_RESTORED
    assert load(str(world)) is None
    assert stamp(str(world)) is None
    assert public(None)["present"] is False
    before = (world / "world_data.npz").read_bytes()
    with np.load(world / "world_data.npz", allow_pickle=False) as data:
        plain = native_rgb(data, radius_km=100.0)
        asked = native_rgb(data, radius_km=100.0, world_dir=str(world))
    assert np.array_equal(plain, asked)
    assert (world / "world_data.npz").read_bytes() == before
    assert not (world / FILE).exists()


def test_ruin_keeps_coasts_mountains_and_the_saved_arrays(tmp_path):
    world = _world(tmp_path)
    saved = _arrays(world)
    before = (world / "world_data.npz").read_bytes()
    body = apply_in_place(str(world), kind="ruined")
    assert (world / "world_data.npz").read_bytes() == before
    assert _arrays(world)["biome_id"].tolist() == saved["biome_id"].tolist()
    assert np.array_equal(_arrays(world)["elevation"], saved["elevation"])
    record = load(str(world))
    assert record["kind"] == "ruined" and record["epoch"] == "wasteland"
    assert record["palette_before"] == "earth"
    from world.presentation import load_presentation
    assert load_presentation(str(world))["planet_palette"] == "ash"
    biome, canopy, stage, dead = shown(
        str(world), saved["biome_id"], saved["canopy"], saved["land"], saved["elevation"])
    ocean = saved["biome_id"] == BIOME_INDEX["ocean"]
    peak = saved["elevation"] >= 2800
    assert np.array_equal(biome[ocean], saved["biome_id"][ocean])
    assert np.array_equal(biome[peak], saved["biome_id"][peak])
    changed = saved["land"] & ~ocean & ~peak & (saved["biome_id"] != BIOME_INDEX["alpine"])
    assert set(np.unique(biome[changed])).issubset({
        BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"]})
    assert canopy[changed].max() == 0
    assert dead is True and stage is not None
    assert set(np.unique(stage[changed])).issubset({1, 2})
    lore = json.loads((world / "lore_overrides.json").read_text(encoding="utf-8"))
    place = lore["settlements"]["C1"]
    assert place["summary"] == "The ruins of Westhaven"
    assert place["history"].startswith("Before the fall, Westhaven")
    assert "Westhaven" in place["known_for"]
    chronicle = (world / "historical_map.json").read_text(encoding="utf-8")
    assert "years since the fall" in chronicle
    assert body["years_since"] == 12
    with pytest.raises(ValueError):
        set_epoch(str(world), "pioneer")


def test_recovery_epochs_read_the_saved_climate(tmp_path):
    world = _world(tmp_path)
    saved = _arrays(world)
    apply_in_place(str(world), kind="recovering", epoch="pioneer")
    biome, canopy, stage, dead = shown(
        str(world), saved["biome_id"], saved["canopy"], saved["land"], saved["elevation"])
    land = saved["land"] & (saved["biome_id"] != BIOME_INDEX["alpine"]) & (saved["elevation"] < 2800)
    assert stage is None and dead is True
    assert set(np.unique(biome[land])).issubset({
        BIOME_INDEX["temperate_grass"], BIOME_INDEX["savanna"],
        BIOME_INDEX["tundra"], BIOME_INDEX["cold_desert"], BIOME_INDEX["semi_arid"]})
    assert canopy[land].max() < saved["canopy"][land].max()
    set_epoch(str(world), "grass")
    grass, thin, stage, dead = shown(
        str(world), saved["biome_id"], saved["canopy"], saved["land"], saved["elevation"])
    assert grass is saved["biome_id"]
    assert stage is None and dead is False
    assert np.allclose(thin[saved["land"]], saved["canopy"][saved["land"]] * 0.65)
    set_epoch(str(world), "recovered")
    again, cover, stage, dead = shown(
        str(world), saved["biome_id"], saved["canopy"], saved["land"], saved["elevation"])
    assert again is saved["biome_id"] and cover is saved["canopy"]
    assert stage is None and dead is False
    from world.presentation import load_presentation
    assert load_presentation(str(world)).get("planet_palette", "earth") == "earth"
    with np.load(world / "world_data.npz", allow_pickle=False) as data:
        living = native_rgb(data, radius_km=100.0)
        recovered = native_rgb(data, radius_km=100.0, world_dir=str(world))
    assert np.array_equal(living, recovered)
    line = public(load(str(world)))["chronicle_line"]
    assert "years since the fall" in str(line)
    assert "400" in str(line)


def test_a_copy_does_not_touch_the_original(tmp_path):
    world = _world(tmp_path)
    before = (world / "world_data.npz").read_bytes()
    library = tmp_path / "library"
    library.mkdir()
    os.rename(world, library / "westhaven")
    source = library / "westhaven"
    made = copy_and_apply(str(source), str(library), kind="ruined", destination="variant")
    assert (source / "world_data.npz").read_bytes() == before
    assert not (source / FILE).exists()
    target = library / made["world_id"]
    assert (target / FILE).is_file()
    sidecar = json.loads((target / FILE).read_text(encoding="utf-8"))
    assert sidecar["variant_of"] == "westhaven"
    assert sidecar["destination"] == "variant"
    assert "Westhaven" in made["name"]
    quoted = forecast(str(source))
    assert quoted["peak_bytes"] >= 128 * 1024 * 1024
    assert not (source / FILE).exists()


def test_irradiated_ground_is_a_share_of_the_scorched_land(tmp_path):
    world = _world(tmp_path, rows=20, cols=30, alpine=False)
    saved = _arrays(world)
    apply_in_place(str(world), kind="ruined")
    _biome, _canopy, stage, _dead = shown(
        str(world), saved["biome_id"], saved["canopy"], saved["land"], saved["elevation"])
    scorched = stage[saved["land"]]
    share = float((scorched == 2).sum()) / float((scorched > 0).sum())
    assert 0.10 < share < 0.28


def test_the_inspector_names_scorched_ground_only_when_the_sidecar_exists(tmp_path):
    world = _world(tmp_path)
    saved = _arrays(world)
    land = np.argwhere(saved["land"] & (saved["elevation"] < 2800))[0]
    row, col = int(land[0]), int(land[1])
    assert cell_reading(str(world), row, col) is None
    apply_in_place(str(world), kind="ruined")
    reading = cell_reading(str(world), row, col)
    assert reading["name"] in ("Scorched ground", "Irradiated ground")
    ocean = np.argwhere(~saved["land"])[0]
    assert cell_reading(str(world), int(ocean[0]), int(ocean[1]))["name"] == "Dead sea"


def test_quote_writes_nothing_and_overwrite_needs_the_flag(tmp_path):
    from studio_routes.world_actions import post_home_fate
    world = _world(tmp_path)
    before = (world / "world_data.npz").read_bytes()
    root = tmp_path / "library"
    root.mkdir()
    os.rename(world, root / "westhaven")
    source = str(root / "westhaven")
    context = {"worlds_root": lambda: str(root), "launch": None}
    quoted = post_home_fate("westhaven", source, {"action": "quote"}, context)
    assert quoted.status == 200
    assert "cost" in quoted.body
    assert not os.path.isfile(os.path.join(source, FILE))
    refused = post_home_fate("westhaven", source, {
        "action": "apply", "kind": "ruined", "destination": "overwrite",
    }, context)
    assert refused.status == 400
    assert not os.path.isfile(os.path.join(source, FILE))
    launched = {}

    class Handle:
        def complete(self, step, outputs=None, **_kwargs):
            self.outputs = outputs
            self.step = step

        def update(self, **kwargs):
            self.updated = kwargs

    def launch(spec):
        handle = Handle()
        spec.runner(handle)
        launched["outputs"] = handle.outputs
        launched["dir"] = spec.world_dir
        return {"status": "started", "world_id": spec.world_id}, 200

    context["launch"] = launch
    started = post_home_fate("westhaven", source, {
        "action": "apply", "kind": "recovering", "destination": "new",
    }, context)
    assert started.status == 200
    assert launched["dir"] is None
    assert not os.path.isfile(os.path.join(source, FILE))
    assert (root / "westhaven" / "world_data.npz").read_bytes() == before
    assert launched["outputs"]["kind"] == "recovering"
    made = root / launched["outputs"]["world_id"]
    assert json.loads((made / FILE).read_text(encoding="utf-8"))["epoch"] == "pioneer"


def test_inspector_matches_every_surface_mark_and_dead_sea(tmp_path):
    world = _world(tmp_path, rows=4, cols=8, alpine=False)
    saved = _arrays(world)
    apply_in_place(str(world), kind="ruined")
    _, canopy, stage, _ = shown(str(world), saved["biome_id"], saved["canopy"],
                                saved["land"], saved["elevation"])
    names = {0: "Dead sea", 1: "Scorched ground", 2: "Irradiated ground"}
    for row, col in np.ndindex(stage.shape):
        reading = cell_reading(str(world), row, col)
        assert reading and reading["name"] == names[stage[row, col]], (row, col)
    assert not canopy.any()


def test_recovery_keeps_authored_prose_and_updates_both_chronicle_dates(tmp_path):
    world = _world(tmp_path)
    (world / "lore_overrides.json").write_text(json.dumps({
        "settlements": {"C1": {"summary": "An archive under the bridge."}}}))
    apply_in_place(str(world), kind="recovering")
    set_epoch(str(world), "recovered")
    text = (world / "lore_overrides.json").read_text()
    assert "An archive under the bridge." in text
    after = json.loads((world / "historical_map.json").read_text())["eras"][-1]
    assert "400 years since" in after["summary"]
    assert {event["year"] for event in after["events"]} == {0, 400}


def test_flat_dispatch_allows_the_costed_action(tmp_path):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    world = _world(tmp_path)
    (world / "flat_world.json").write_text("{}")
    assert intercept("world_actions", WORLD_ACTION_ROUTES,
                     "/api/worlds/westhaven/home-fate", None, str(tmp_path)) is None


def test_epoch_changes_the_saved_field_render_revision(tmp_path):
    from world.render_cache import view_revision
    world = _world(tmp_path)
    apply_in_place(str(world), kind="recovering", epoch="wasteland")
    first = view_revision(str(world), "natural_colour")
    set_epoch(str(world), "pioneer")
    assert view_revision(str(world), "natural_colour") != first


def test_a_colony_reads_its_source_globe_in_sky_and_chronicle(tmp_path):
    from studio_routes.observatory import get_observatory
    from studio_routes.registry import dispatch_world_read_route
    from world.home_fate import observed_home
    world = _world(tmp_path)
    colony = tmp_path / "colony"
    colony.mkdir()
    (colony / "flat_world.json").write_text("{}")
    config = colony / "world_config.json"
    config.write_text(json.dumps({"world_shape": "flat", "flat_edge": "ring", "ring_globe": world.name}))
    assert observed_home("colony", str(colony)) == {}
    from studio_routes.registry import dispatch_world_action_route
    for tail, body in (("detail-sections", {"action": "note", "edits": []}),
                       ("lore-import", {"action": "catalog"}),
                       ("lore-import", {"action": "aliases"})):
        response = dispatch_world_action_route(f"/api/worlds/colony/{tail}", body=body,
                                               worlds_root=str(tmp_path))
        assert response.status == 200
        if tail == "detail-sections":
            assert response.body["supported"] is False
    apply_in_place(str(world), kind="recovering", code="pl")
    # Isolate the sky astronomy budget from this two-project contract.
    from unittest.mock import patch
    with patch("world.sky_observatory.view", return_value={"day": 20}):
        sky = get_observatory("colony", str(colony), {}, {}).body["home_fate"]
    def history_read():
        return dispatch_world_read_route("/api/worlds/colony/historical-map", query={}, worlds_root=str(tmp_path))

    history = history_read().body["home_fate"]
    assert history == sky and sky["world_id"] == world.name
    set_epoch(str(world), "recovered")
    assert history_read().body["home_fate"]["years_since"] == 400
    assert not (colony / FILE).exists()
    assert "ruiny" in (world / "world_lore.json").read_text().lower()
    config.write_text(json.dumps({"flat_edge": "ring", "ring_globe": "../westhaven"}))
    assert observed_home("colony", str(colony)) == {}


def test_system_variant_copies_the_project_and_changes_only_the_chosen_ring(tmp_path):
    from studio_routes.registry import dispatch_world_action_route
    from world.ring_system import preset_spec, validate_system, save_system
    library = tmp_path / "library"
    library.mkdir()
    system = library / "bands"
    system.mkdir()
    (system / "world.json").write_text('{"id":"bands","name":"The bands"}')
    (system / "flat_world.json").write_text("{}")
    record = validate_system({**preset_spec("coplanar", count=2), "seed": 7})
    save_system(str(system), record)
    sheets = system / "rings"
    sheets.mkdir()
    for ring in record["rings"]:
        folder = _world(sheets)
        folder.rename(sheets / ring["id"])
    chosen, sibling = [r["id"] for r in record["rings"]]
    class Handle:
        def complete(self, step, outputs):
            self.outputs = outputs
    def launch(spec):
        handle = Handle()
        spec.runner(handle)
        return handle.outputs, 200
    made = dispatch_world_action_route("/api/worlds/bands/home-fate",
        worlds_root=str(library), context={"launch": launch, "worlds_root": lambda: str(library)},
        body={"action": "apply", "kind": "recovering", "destination": "variant", "ring": chosen})
    assert made.status == 200, made.body
    target = library / made.body["world_id"]
    assert load(str(target / "rings" / chosen))["variant_of"] == "bands"
    assert (target / "rings" / sibling / "world_data.npz").read_bytes() == (
        sheets / sibling / "world_data.npz").read_bytes()
    assert not list(system.rglob(FILE)) and not (target / "rings" / sibling / FILE).exists()
    assert (target / "ring_system.json").read_bytes() == (system / "ring_system.json").read_bytes()


def test_epoch_failure_restores_palette_history_and_sidecar(tmp_path, monkeypatch):
    import world.home_fate as fate
    world = _world(tmp_path)
    apply_in_place(str(world), kind="recovering")
    names = [FILE, "historical_map.json", "presentation.json"]
    before = {n: (world / n).read_bytes() for n in names if (world / n).exists()}
    def fail(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(fate, "_save", fail)
    with pytest.raises(OSError):
        set_epoch(str(world), "recovered")
    assert before == {n: (world / n).read_bytes() for n in names if (world / n).exists()}


def test_an_older_world_can_be_read_but_needs_saved_climate_to_apply(tmp_path):
    from studio_routes.world_actions import post_home_fate
    world = _world(tmp_path)
    np.savez(world / "world_data.npz", land=np.ones((2, 2), bool))
    assert not post_home_fate(world.name, str(world), {"action": "read"}, {}).body["present"]
    reply = post_home_fate(world.name, str(world), {"action": "apply", "kind": "ruined"}, {})
    assert reply.status == 400 and "climate" in reply.body["error"]
    assert not (world / FILE).exists()


def test_the_saved_climate_bounds_canopy_at_every_epoch(tmp_path):
    world = _world(tmp_path)
    saved = _arrays(world)
    cover = saved["canopy"].copy()
    cover[1, 2] = 0.0
    land = saved["land"].astype(bool)
    apply_in_place(str(world), kind="recovering")
    previous = np.zeros_like(cover)
    for epoch in ("wasteland", "pioneer", "grass", "recovered"):
        set_epoch(str(world), epoch)
        _, shown_cover, _, _ = shown(str(world), saved["biome_id"], cover, land, saved["elevation"])
        assert np.all(shown_cover[land] >= previous[land])
        assert np.all(shown_cover[land] <= cover[land])
        assert shown_cover[1, 2] == 0
        previous = shown_cover


def test_cancelled_copy_leaves_only_the_living_source(tmp_path):
    from world.home_fate import run_job
    from world.jobs import GenerationCancelled
    source = _world(tmp_path)

    class CancellingHandle:
        stopped = False

        def cancel(self):
            raise GenerationCancelled("stop")

        def cancelled(self, error, current_step, log_line):
            self.stopped = True

    handle = CancellingHandle()
    run_job(handle, str(source), str(tmp_path), kind="recovering", destination="new")
    assert handle.stopped
    assert sorted(tmp_path.iterdir()) == [source]
    assert not (source / FILE).exists()
