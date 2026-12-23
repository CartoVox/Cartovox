"""Whole-world pictures and 3D ground of a disc: its own face, never the
globe it is cut from (world/disc_sheet.py, world/disc_terrain.py)."""
import math
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import animation_exports, disc_sheet, disc_terrain, frame_weather, region_views
from world import voxels
from world.disc_worlds import VOID_RGB
from world.frames import LAEAFrame

RIM, RADIUS = 1500.0, 1307.585
ONE = {"rim_km": RIM, "diameter_km": 2 * RIM, "rim_deg": 70.0, "globe_radius_km": RADIUS,
       "edge": "falls", "sun": "rim", "region": "rfront"}
TWO = {**ONE, "faces": "two", "back_region": "rback"}
CELL = 20.0
FACES = {"rfront": (90.0, 0.0), "rback": (-90.0, 180.0)}


def frame_of(rid):
    return LAEAFrame(*FACES[rid], CELL, 160, 160, RADIUS)


def ground_of(rid):
    """Land where the plane's x is positive: 1000 m, the sea 500 m deep."""
    frame = frame_of(rid)
    x = np.broadcast_to(frame.x_km[None, :], (frame.h, frame.w))
    return x > 0


@pytest.fixture
def disc_world(tmp_path, monkeypatch):
    """A built disc without a build: its map's readers answer a half land,
    half sea plane, and its globe holds realm 3 everywhere north, 4 south."""
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    h, w = 90, 180
    realm = np.full((h, w), 3, np.int16)
    realm[h // 2:] = 4
    np.savez(tmp_path / "world_data.npz", realm=realm, land=np.ones((h, w), bool),
             elevation=np.full((h, w), 300.0, np.float32),
             realm_growth_km=np.full((h, w), 5.0, np.float32))

    class Map:
        def __init__(self, world_dir, region=None, level="standard"):
            self.world_dir, self.region = world_dir, region
            self.frame = frame_of(region)
            self.target = self

        def ground(self, rows, cols, scale):
            land = ground_of(self.region)[np.ix_(np.rint(rows).astype(int), np.rint(cols).astype(int))]
            return {"land": land, "elevation": np.where(land, 1000.0, -500.0), "lake": np.zeros_like(land)}

    monkeypatch.setattr(frame_weather, "FrameMap", Map)
    plans = {rid: ({"steps": [SimpleNamespace(step=0, frame=frame_of(rid))]}, {"record": rid}) for rid in FACES}
    monkeypatch.setattr(region_views, "_plan", lambda _dir, rid, _level: plans[rid])

    def read(_dir, rid, _level, _plan, sf, rows, cols, _names):
        land = ground_of(rid)
        fields = {"elevation": np.where(land, 1000.0, -500.0).astype(np.float32), "land": land,
                  "biome_id": np.where(land, 5, 0), "is_river": np.zeros_like(land), "lake": np.zeros_like(land),
                  "temp_annual": np.full(land.shape, 12.0, np.float32),
                  "precip_annual": np.full(land.shape, 700.0, np.float32)}
        return fields, rows, cols

    def derived(fields, *_args):
        fields["_natural"] = np.where(fields["land"][..., None], (90.0, 130.0, 60.0), (20.0, 50.0, 90.0))

    monkeypatch.setattr(region_views, "_read", read)
    monkeypatch.setattr(region_views, "_derived", derived)
    return str(tmp_path)


def plane(sample):
    x = sample["x0_km"] + (np.arange(sample["width"]) + 0.5) * sample["cell_km"]
    y = sample["y0_km"] - (np.arange(sample["height"]) + 0.5) * sample["cell_km"]
    return np.meshgrid(x, y)


def test_the_3d_sample_is_the_discs_own_round_ground(disc_world):
    sample = disc_terrain.sample(disc_world, ONE, detail=96)
    shape = (sample["height"], sample["width"])
    fields = {name: value.reshape(shape) for name, value in sample["fields"].items()}
    x, y = plane(sample)
    assert sample["shape"] == "disc" and sample["whole"] and "face" not in sample
    np.testing.assert_array_equal(fields["outside"] == 1, np.hypot(x, y) > RIM)
    assert 0.18 < fields["outside"].mean() < 0.26  # a circle in its square
    inside = fields["outside"] == 0
    clear = inside & (np.abs(x) > CELL)
    np.testing.assert_array_equal((fields["elevation"] > 0)[clear], (x > 0)[clear])
    # Realms are held on the ground alone, and the packed form keeps them all.
    assert set(np.unique(fields["realm"][clear & (x > 0)])) == {3}
    assert set(np.unique(fields["realm"][clear & (x < 0)])) == {-1}
    back = voxels.decode(voxels.encode(sample))
    np.testing.assert_array_equal(back["fields"]["outside"], sample["fields"]["outside"])


def test_a_window_stays_on_the_disc_and_each_face_is_its_own(disc_world):
    near = disc_terrain.sample(disc_world, ONE, detail=64, lat=90 - 69.0, lon=90.0, span=20.0)
    x, y = plane(near)
    assert not near["whole"]
    assert abs((x.max() - x.min() + near["cell_km"]) - math.radians(20) * RADIUS) < 3 * CELL
    assert x.max() <= RIM + CELL and x.min() > 0
    back = disc_terrain.sample(disc_world, TWO, detail=64, face="back")
    assert back["face"] == "back" and 4 in back["fields"]["realm"] and 3 not in back["fields"]["realm"]
    with pytest.raises(ValueError, match="one face"):
        disc_terrain.sample(disc_world, ONE, detail=64, face="back")


def test_the_viewer_reads_a_disc_and_not_its_globe(disc_world, monkeypatch):
    from world import disc_worlds
    monkeypatch.setattr(disc_worlds, "disc_of", lambda _dir: ONE)
    sample = voxels.voxel_data(disc_world, detail=64)
    assert sample["shape"] == "disc" and "source_rows" not in sample


def test_places_lie_on_their_own_face_inside_the_rim():
    fx, fy, shown = disc_sheet.fractions(TWO, [90, -90, 50, -50, 5], [0, 0, 90, 90, 0], "front")
    assert (fx[0], fy[0]) == pytest.approx((0.5, 0.5))
    assert shown.tolist() == [True, False, True, False, False]
    assert disc_sheet.fractions(TWO, [90, -90, 50, -50, 5], [0, 0, 90, 90, 0], "back")[2].tolist() \
        == [False, True, False, True, False]
    # A point on the rim is 1/1.06 of the way out.
    fx, fy, _shown = disc_sheet.fractions(ONE, 20.0, 90.0)
    assert float(fx) == pytest.approx(0.5 + 0.5 / 1.06, abs=1e-3)


def test_a_sheet_lays_the_globe_down_and_ends_at_the_rim(disc_world):
    sheet = disc_sheet.DiscSheet(disc_world, TWO, "back", 200)
    # A globe red in its north and blue in its south: the back is all blue.
    globe = np.zeros((90, 180, 3), np.uint8)
    globe[:45] = (255, 0, 0)
    globe[45:] = (0, 0, 255)
    out = np.asarray(sheet.finish(sheet.lay(Image.fromarray(globe))))
    assert out[100, 60].tolist() == [0, 0, 255] and out[100, 140].tolist() == [0, 0, 255]
    assert out[2, 2].tolist() == VOID_RGB.astype(int).tolist()
    # The land is the disc's own.
    assert sheet.land[100, 150] and not sheet.land[100, 50]


@pytest.mark.parametrize("face, held", (("front", 3), ("back", 4)))
def test_realm_growth_is_filmed_on_the_face_the_map_shows(disc_world, monkeypatch, face, held):
    from world import disc_worlds, historical_maps
    from world.history_eras import realm_colour
    from PIL import ImageColor
    monkeypatch.setattr(disc_worlds, "disc_of", lambda _dir: TWO)
    monkeypatch.setattr(historical_maps, "load_historical_map", lambda *_a, **_k: {
        "branch_id": "canon", "realm_growth": {"enabled": True, "start_year": 1, "end_year": 9}})
    spec = animation_exports.prepare(disc_world, disc_world, "animation_x",
                                     {"kind": "realm-growth", "width": 640, "frames": 4, "face": face})
    assert spec.options["face"] == face
    last = np.asarray(list(animation_exports.source_frames(spec))[-1])[48:]
    assert last.shape == (640, 640, 3)
    colour = list(ImageColor.getrgb(realm_colour(held, {})))
    assert last[320, 450].tolist() == colour      # the disc's land, held
    assert last[320, 190].tolist() != colour      # its sea
    assert last[4, 4].tolist() == VOID_RGB.astype(int).tolist()


def test_a_one_faced_disc_has_no_back_to_film(disc_world, monkeypatch):
    from world import disc_worlds
    monkeypatch.setattr(disc_worlds, "disc_of", lambda _dir: ONE)
    with pytest.raises(ValueError, match="one face"):
        animation_exports.prepare(disc_world, disc_world, "animation_x",
                                  {"kind": "weather-year", "face": "back"})


def test_the_back_says_its_own_season():
    date = {"label": "Day 10 · winter on the front", "day_of_year": 9.0, "month_index": 0, "day_of_month": 9.0,
            "northern_season": "winter", "southern_season": "summer", "seasons_at": "front"}
    assert disc_sheet.date_words(date, "front") == "Day 10 · winter on the front"
    assert disc_sheet.date_words(date, "back") == "Day 10 · month 1, day 10 · summer on the back"
