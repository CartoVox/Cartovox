"""Exports of the worlds that are not globes: a disc's heightmap is the disc
and comes back as one (world/disc_worlds.py ``ground_heights``), an export
that unrolls a globe says a disc or a flat surface has none
(world/globe_only.py), and a flat surface's enclosed seas come back as seas."""

from base64 import b64encode
import io
import json
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from studio_routes.jobs import _terrain_upload
from world import disc_worlds as dw
from world import flat_hydrology as fh
from world import heightmap
from world.config import PlanetConfig
from world.frames import LAEAFrame
from world.import_workshop import inspect
from world.planar_grid import PlanarGrid
from world.shape_import import _disc_frame, disc_settings, map_point, plan
from world.terrain_import import import_heightfield

CELL_KM, SIDE = 25.0, 128


def _disc(faces="one", size="3000km"):
    disc = dw.clean_disc({"size": size, "faces": faces, "span": "middle"})
    disc["region"] = "r0000000001"
    if faces == "two":
        disc["back_region"] = "r0000000002"
    return disc


@pytest.fixture
def built(monkeypatch, tmp_path):
    """A disc world with a wedge of land on each face (east on the front,
    west on the back) and high ground of its hidden globe past the rim."""
    import world.region_generation as rg
    import world.region_maps as rm

    def use(disc):
        frame = SimpleNamespace(w=SIDE, h=SIDE, cell_km=CELL_KM, x_min_km=-SIDE * CELL_KM / 2,
                                y_max_km=SIDE * CELL_KM / 2)
        finer = SimpleNamespace(**{**vars(frame), "w": SIDE * 100, "h": SIDE * 100, "cell_km": CELL_KM / 100})
        steps = [SimpleNamespace(step=0, frame=frame), SimpleNamespace(step=1, frame=finer)]
        x = -SIDE * CELL_KM / 2 + (np.arange(SIDE) + 0.5) * CELL_KM

        def fields(_dir, rid, _level, _names, step, plan):
            assert step == 0, "no side is over the most cells asked for"
            side = x[None, :] if rid == "r0000000001" else -x[None, :]
            z = np.where((side > 300.0) & (np.abs(x[:, None]) < 500.0), 800.0, -3000.0)
            past = np.hypot(x[None, :], x[:, None]) > disc["rim_km"]
            z = np.where(past, 5000.0, z).astype(np.float32)
            if "lake" not in _names:
                return {"elevation": z}
            # Two lakes on the wedge, 30 m deep, a fresh one and a salt one,
            # and one of the hidden globe's own past the rim.
            fresh = (np.abs(side - 700.0) < 80.0) & (np.abs(x[:, None]) < 80.0)
            salt = (np.abs(side - 1100.0) < 80.0) & (np.abs(x[:, None]) < 80.0)
            lake = fresh | salt | (past & (side > 0))
            return {"elevation": z, "land": z > 0, "lake": lake, "lake_id": np.select([fresh, salt, lake], [5, 6, 7], -1),
                    "lake_depth_m": np.where(lake, 30.0, 0.0), "lake_regime_id": np.select([fresh, salt, lake], [4, 3, 1], 0)}

        monkeypatch.setattr(dw, "disc_of", lambda _dir: disc)
        monkeypatch.setattr(dw, "saved_level", lambda _dir: "standard")
        monkeypatch.setattr(rm, "read_spec", lambda _dir, rid: {"id": rid})
        monkeypatch.setattr(rm, "plan_level", lambda *_a: {"steps": steps})
        monkeypatch.setattr(rg, "level_status", lambda *_a, **_k: {"status": "generated"})
        monkeypatch.setattr(rg, "level_fields", fields)
        np.savez(tmp_path / "world_data.npz", elevation=np.zeros((4, 8)))
        return str(tmp_path)
    return use


@pytest.mark.parametrize("bits", [16, 8])
def test_a_disc_s_heightmap_is_the_disc_and_nothing_past_its_rim(built, bits):
    disc = _disc()
    out = heightmap.export_heightmap(built(disc), bits)
    scale = out["scale"]
    assert (scale["projection"], scale["faces"], scale["diameter_km"]) == ("disc_plane", 1, 3000.0)
    assert scale["high_m"] == 800.0 and scale["low_m"] == -3000.0
    with Image.open(out["path"]) as image:
        grey = np.asarray(image).astype(int)
        assert "3000 km across" in image.text["Description"]
        assert json.loads(image.text["cartovox:heightmap"])["width_km"] == SIDE * CELL_KM
    x = -SIDE * CELL_KM / 2 + (np.arange(SIDE) + 0.5) * CELL_KM
    assert (grey[np.hypot(x[None, :], x[:, None]) > disc["rim_km"]] == 0).all()
    assert grey[SIDE // 2, SIDE * 3 // 4] == (1 << bits) - 1


def test_a_disc_whose_map_is_not_built_says_so(built, monkeypatch):
    import world.region_generation as rg
    folder = built(_disc())
    monkeypatch.setattr(rg, "level_status", lambda *_a, **_k: {"status": "partial"})
    with pytest.raises(FileNotFoundError, match="not built yet"):
        heightmap.export_heightmap(folder)


@pytest.mark.parametrize("faces, shape", [("one", "disc"), ("two", "disc-two")])
def test_a_disc_s_heightmap_comes_back_as_the_same_disc(built, tmp_path, faces, shape):
    disc = _disc(faces)
    path = heightmap.export_heightmap(built(disc))["path"]
    with open(path, "rb") as stream:
        body = stream.read()
    read = inspect(body, "disc.png")
    assert read["world_extent"]["shape"] == shape
    placement = plan(shape, *read["source"]["working_shape"], sheet=read["source"]["sheet"])
    own = disc_settings(placement)
    assert (own["diameter_km"], own["span"], placement.fit) == (3000.0, "middle", "exact")
    prepared = _terrain_upload(
        {"data_url": "data:image/png;base64," + b64encode(body).decode(), "name": "disc.png",
         "interpretation": {"confirmed": True, "kind": "elevation-metres", "shape": shape,
                            "outcome": "as_supplied"}}, str(tmp_path))
    with np.load(io.BytesIO(prepared["bytes"])) as archive:
        land = archive["authored_land"].astype(bool)
        # Its lakes come with it, each at its level, the fresh one fresh.
        levels, fresh = archive["lake_level_m"], archive["lake_fresh"].astype(bool)
    rows, columns = land.shape
    assert levels.shape == fresh.shape == land.shape
    assert np.unique(np.round(levels[np.isfinite(levels)])).tolist() == [830.0]
    for face in ("front", "back")[:placement.faces]:
        frame = _disc_frame(own, face)
        east = 1.0 if face == "front" else -1.0
        for x, y, expected in ((700.0, 0.0, True), (1300.0, 300.0, True), (200.0, 0.0, False),
                               (700.0, 700.0, False), (-700.0, 0.0, False)):
            lat, lon = (float(v) for v in frame.inverse_km(x * east, y))
            cell = land[int((90 - lat) / 180 * rows), int((lon + 180) / 360 * columns) % columns]
            assert bool(cell) is expected, (face, x, y)
        for x, level, sweet in ((700.0, True, True), (1100.0, True, False), (900.0, False, False), (1550.0, False, False)):
            lat, lon = (float(v) for v in frame.inverse_km(x * east, 0.0))
            at = int((90 - lat) / 180 * rows), int((lon + 180) / 360 * columns) % columns
            assert (bool(np.isfinite(levels[at])), bool(fresh[at])) == (level, sweet), (face, x)
    # A pin on the sheet lands where the sheet's ground did.
    lon, lat = map_point(placement, (700.0 / (SIDE * CELL_KM)) * 360.0 / placement.faces
                         - (90.0 if placement.faces == 2 else 0.0), 0.0)
    assert LAEAFrame(90.0, 0.0, 1.0, 1, 1, own["globe_radius_km"]).forward_km(lat, lon)[0] == pytest.approx(700.0, abs=1.0)


def test_a_cropped_disc_sheet_is_only_a_picture():
    sheet = {"projection": "disc_plane", "faces": 1, "width_km": 3200.0, "height_km": 3200.0,
             "diameter_km": 5000.0, "rim_deg": 50.0}
    assert plan("disc", 100, 100, sheet=sheet).face_km is None
    assert plan("disc", 100, 150, sheet={**sheet, "diameter_km": 3000.0}).face_km is None
    assert plan("disc-two", 100, 200, sheet={**sheet, "diameter_km": 3000.0}).face_km is None


@pytest.mark.parametrize("projection, plane, sea", [("ring_sheet", True, True), ("ring_sheet", False, False),
                                                    ("equirectangular", True, False)])
def test_the_enclosed_sea_of_a_flat_surface_comes_back_as_sea(tmp_path, projection, plane, sea):
    heights = np.full((60, 120), 300.0)
    heights[:, :20] = -2000.0
    heights[20:30, 60:75] = -150.0
    levels, scale = heightmap.heightmap_levels(heights)
    scale.update(projection=projection, width_km=2400.0, height_km=1200.0)
    stream = io.BytesIO()
    heightmap.heightmap_png(levels, scale).save(stream, format="PNG", pnginfo=heightmap.heightmap_pnginfo(scale))
    upload = {"data_url": "data:image/png;base64," + b64encode(stream.getvalue()).decode(), "name": "h.png",
              "interpretation": {"confirmed": True, "kind": "elevation-metres", "outcome": "as_supplied",
                                 **({"shape": "flat"} if plane else {})}}
    if plane and projection == "ring_sheet":
        upload["interpretation"]["shape"] = "ringworld"
    prepared = _terrain_upload(upload, str(tmp_path))
    source = tmp_path / "source.npz"
    source.write_bytes(prepared["bytes"])
    from world.sphere import Grid
    grid = PlanarGrid(120, 60, 20.0, edge="ring" if projection == "ring_sheet" else "sea") if plane \
        else Grid(120, 60, 400.0)
    cfg = PlanetConfig(width=120, height=60, seed=1, terrain_heightmap_path=str(source),
                       terrain_ground="as_supplied", out_dir=str(tmp_path))
    terrain = import_heightfield(cfg, grid)
    assert not terrain.land[25, 5]
    assert bool(terrain.land[25, 67]) is not sea
    assert ("kept as sea" in json.dumps(terrain.report)) is sea


def test_level_ground_kept_as_drawn_holds_no_lakes():
    grid = PlanarGrid(40, 30, 40.0, edge="walled")
    z = np.full((30, 40), 120.0)
    z[:, :2] = -500.0
    z[12:16, 25:30] = 90.0
    hollows = fh.settle_hollows(grid, z, z > 0, preserve_ground=True)
    # The basin is kept as its author made it; the plain round it is a plain.
    assert hollows.kept[14, 27]
    assert hollows.kept.sum() == 20


def _routes():
    from studio_routes import world_exports as routes
    return [("projection", routes.get_projection), ("polyhedral", routes.get_polyhedral_map),
            ("globe-gores/plan", routes.get_globe_gores_plan), ("globe-gores", routes.get_globe_gores)]


def test_an_export_that_unrolls_a_globe_says_a_disc_has_none(built):
    folder = built(_disc())
    for name, route in _routes():
        answer = route("w", folder, {"projection": ["gott"]}, {})
        assert answer.status == 409, name
        assert "disc is flat" in answer.body["error"] and "Large map" in answer.body["error"]


def test_an_export_that_unrolls_a_globe_says_a_flat_surface_has_none(tmp_path):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_exports import WORLD_EXPORT_ROUTES
    from world.flat_library import FLAT_FILE
    world = tmp_path / "flat-one"
    world.mkdir()
    (world / FLAT_FILE).write_text("{}")
    (world / "world_config.json").write_text('{"world_shape": "flat"}')
    for name, route in _routes():
        assert route("flat-one", str(world), {"projection": ["gott"]}, {}).status == 409
        answer = intercept("world_exports", WORLD_EXPORT_ROUTES, f"/api/worlds/flat-one/export/{name}",
                           None, str(tmp_path))
        assert answer.status == 409, name
        assert "flat surface" in answer.body["error"] and "yet" not in json.dumps(answer.body)


def test_a_river_past_the_rim_is_cut_there():
    from world.engine_pack import _rivers_inside
    ground = np.zeros((10, 10), dtype=bool)
    ground[:, 2:7] = True
    rivers = [{"id": "reach-1", "cols": [3, 4, 5], "rows": [1, 1, 1], "discharge_m3s": 2.0},
              {"id": "reach-2", "cols": [5, 6, 7, 8], "rows": [2, 2, 2, 2], "discharge_m3s": 3.0},
              {"id": "reach-3", "cols": [8, 9], "rows": [3, 3], "discharge_m3s": 4.0}]
    kept = _rivers_inside(rivers, ground)
    assert [(r["id"], r["cols"]) for r in kept] == [("reach-1", [3, 4, 5]), ("reach-2-1", [5, 6])]


def test_an_engine_pack_of_a_disc_has_no_ground_past_the_rim(built, monkeypatch):
    import world.region_generation as rg
    from world import engine_pack
    from world import region_views as rv
    disc = _disc()
    folder = built(disc)
    fields = rg.level_fields

    def with_land(*args, **kwargs):
        out = fields(*args, **kwargs)
        return {**out, "land": out["elevation"] > 0.0}

    monkeypatch.setattr(rg, "level_fields", with_land)
    monkeypatch.setattr(dw, "disc_for_region", lambda _dir, _rid: disc)
    monkeypatch.setattr(rv, "HEIGHTMAP_MAX_CELLS", SIDE)
    from world.region_maps import plan_level
    steps = [SimpleNamespace(**vars(step), kind="simulated") for step in plan_level()["steps"]]
    monkeypatch.setattr(rv, "_plan", lambda *_a: ({"steps": steps, "spec": {"name": "Rim"}}, {}))
    ground = engine_pack.world_ground(folder)
    x = -SIDE * CELL_KM / 2 + (np.arange(SIDE) + 0.5) * CELL_KM
    past = np.hypot(x[None, :], x[:, None]) > disc["rim_km"]
    assert ground.scope == "disc" and ground.land.any() and not ground.land[past].any()
    assert (ground.elevation[past] == ground.elevation.min()).all() and ground.elevation.max() == 800.0
    assert ground.frame["projection"] == "disc_plane" and "3,000 km across" in " ".join(ground.detail_notes)


def test_an_engine_pack_of_a_two_sided_disc_holds_both_faces(built, monkeypatch, tmp_path):
    """The World map's pack of a two-sided disc held only its front. It holds
    a folder for each face, whichever of the two is open, on one scale."""
    import world.region_generation as rg
    import zipfile
    from studio_routes.region_world_reads import get_region_engine_pack
    from studio_routes.world_exports import get_engine_pack
    from world import region_views as rv
    disc = _disc("two")
    folder = built(disc)
    from world.region_maps import plan_level
    fields = rg.level_fields

    def with_land(world_dir, rid, *args, **kwargs):
        out = fields(world_dir, rid, *args, **kwargs)
        # The back's highest ground is half the front's.
        z = np.where(out["elevation"] == 800.0, 400.0, out["elevation"]) if rid == disc["back_region"] else out["elevation"]
        return {"elevation": z, "land": z > 0.0}

    monkeypatch.setattr(rg, "level_fields", with_land)
    monkeypatch.setattr(dw, "disc_for_region", lambda _dir, rid: dict(
        disc, face={disc["region"]: "front", disc["back_region"]: "back"}[rid]))
    monkeypatch.setattr(rv, "HEIGHTMAP_MAX_CELLS", SIDE)
    steps = [SimpleNamespace(**vars(step), kind="simulated") for step in plan_level()["steps"]]
    monkeypatch.setattr(rv, "_plan", lambda *_a: ({"steps": steps, "spec": {"name": "Rim"}}, {}))

    asked = {"engine": ["godot"], "size": ["1024"]}
    replies = [get_engine_pack("w", folder, asked, {}), get_region_engine_pack(
        "w", folder, {**asked, "region": [disc["back_region"]], "level": ["standard"]}, {})]
    for reply in replies:
        archive, name = zipfile.ZipFile(reply.path), reply.download_name
        names = archive.namelist()
        assert name == "rim_godot_terrain_1024.zip"
        assert {n.split("/")[0] for n in names} == {"README.md", "front", "back"}
        top = archive.read("README.md").decode()
        assert "`front/`" in top and "`back/`" in top and "standing on it" in top
        packs = {face: json.loads(archive.read(f"{face}/terrain.json")) for face in ("front", "back")}
        for face, facts in packs.items():
            assert facts["face"] == face
            assert f"the {face} of a two-sided disc" in archive.read(f"{face}/README.md").decode()
        # One height scale: the same grey is the same height on either face.
        assert [packs[f][k] for f in ("front", "back") for k in ("low_m", "high_m")] == [-3000.0, 800.0] * 2
