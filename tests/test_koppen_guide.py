"""A Köppen climate map as a guide layer beside an imported map.

Tester, Delta V8: "i have no idea how your software is parsing my Koppen
climate map until after i've already uploaded it". Read as a biome map its
thirty zone colours were guessed by hue. Now every pixel is matched to the
standard Köppen-Geiger palette (Beck et al. 2018); each zone sets cover like a
biome class and leans the climate toward that zone's own warmth and rainfall.
"""
from __future__ import annotations

import io
import os
import tempfile

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from tests.test_map_intent import FakeClimate
from world import import_workshop as iw
from world import koppen_guide as kg
from world import map_intent as mi
from world import map_reading as mr
from world.biomes import BIOME_INDEX, follow_painted, painted_woodland
from world.config import CONFIG
from world.import_guides import (GUIDE_KINDS, decode_guides, guide_keys,
                                 normalise_guides)
from world.koppen import KOPPEN_CLASSES

H, W = 128, 256
YY, XX = np.mgrid[0:H, 0:W]
LAND = ((XX - 128) / 100) ** 2 + ((YY - 64) / 50) ** 2 < 1
PALETTE = dict(kg.STANDARD_PALETTE)


def _image(array, mode=None, fmt="PNG", **save) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(np.asarray(array, dtype=np.uint8), mode).save(stream, format=fmt, **save)
    return stream.getvalue()


def _mask() -> bytes:
    return _image(np.where(LAND[..., None], [245, 245, 245], [25, 65, 150]))


def _koppen(blur: float = 0.0, label: bool = False) -> np.ndarray:
    """Af in the west, BWh in the middle, Dfc in the east, on white sea."""
    picture = np.full((H, W, 3), 255, np.uint8)
    picture[XX < 100] = PALETTE["Af"]
    picture[(XX >= 100) & (XX < 170)] = PALETTE["BWh"]
    picture[XX >= 170] = PALETTE["Dfc"]
    picture[~LAND] = (255, 255, 255)
    image = Image.fromarray(picture)
    if label:
        ImageDraw.Draw(image).text((60, 40), "SAHARA", fill=(0, 0, 0))
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    return np.array(image)


def _guides(**layers):
    return {kind: {"data": data, "filename": f"{kind}.png"} for kind, data in layers.items()}


def test_the_palette_is_the_standard_one_and_every_zone_has_a_cover_and_climate():
    # Beck et al. (2018): thirty colours. As shares Aw's in that legend.
    assert len(kg.STANDARD_PALETTE) == 30
    assert PALETTE["Af"] == (0, 0, 255) and PALETTE["BWh"] == (255, 0, 0)
    assert PALETTE["Cfb"] == (100, 255, 80) and PALETTE["EF"] == (102, 102, 102)
    assert set(kg.CODES) == {row[0] for row in KOPPEN_CLASSES}
    assert set(kg.COVER) == set(kg.CODES) == set(kg.TYPICAL)
    assert kg.palette_hex("As") == kg.palette_hex("Aw")
    for code in kg.CODES:
        assert kg.COVER[code] in mr.CLASSES
        moisture, temperature = kg.leaning(code)
        celsius, millimetres = kg.TYPICAL[code]
        # A zone's leaning asks for its typical warmth and rain, as far as
        # the leaning scales reach (-12 to 28 degrees, 150 to 1,950 mm).
        assert float(mi.temperature_target_c(temperature)) == pytest.approx(
            min(max(celsius, -12.0), 28.0), abs=0.1)
        assert float(mi.moisture_target_mm(moisture)) == pytest.approx(
            min(max(millimetres, 150.0), 1950.0), rel=0.01)
    hot, cold = kg.zone_spec("BWh"), kg.zone_spec("BWk")
    assert hot["cover"] == cold["cover"] == "desert"
    assert hot["temperature"] > cold["temperature"], "a hot desert leans warmer"
    assert kg.zone_spec("Af")["moisture"] > kg.zone_spec("Csa")["moisture"]
    assert mr.class_spec("koppen:EF")["relief"] == "high"
    assert mr.cover_class("koppen:Dfc") == "forest"
    assert mr.cover_class("grassland") == "grassland"
    assert mr.class_spec("koppen:nonsense") is mr.CLASSES["unknown"]


def test_each_pixel_is_matched_to_the_nearest_zone_and_stray_colours_are_reported():
    picture = _koppen().astype(float)
    picture[LAND & (XX == 140)] = (0, 0, 0)            # a black border line
    noisy = np.clip(picture + np.random.default_rng(3).normal(0, 4, picture.shape), 0, 255)
    reading = kg.read(noisy / 255.0, LAND)
    codes = {row["code"]: row["share_of_land"] for row in reading["codes"]}
    assert set(codes) == {"Af", "BWh", "Dfc"}, "JPEG-level noise still matches"
    assert sum(codes.values()) == pytest.approx(1 - reading["unrecognised"], abs=1e-4)
    # The one-pixel border sits between recognised zones: the seam fill
    # gives it its neighbours' zone, and the report says it did.
    assert reading["unrecognised"] < 0.002
    assert reading["seams_filled"] > 0.003
    assert reading["summary"].startswith("Read 3 Köppen zones: ")
    index = reading["_class_index"]
    vocabulary = reading["class_ids"]
    assert vocabulary[:len(mr.CLASS_IDS)] == list(mr.CLASS_IDS)
    assert vocabulary[index[64, 60]] == "koppen:Af"
    assert vocabulary[index[64, 130]] == "koppen:BWh"
    assert vocabulary[index[64, 200]] == "koppen:Dfc"
    assert vocabulary[index[2, 2]] == "water", "outside the main map's land is water"
    assert reading["classes"]["forest"] > reading["classes"]["desert"] > 0


def test_a_colour_no_zone_is_near_is_left_to_the_simulation():
    picture = _koppen()
    picture[LAND & (XX >= 100) & (XX < 170)] = (120, 60, 10)   # brown: no zone
    reading = kg.read(picture / 255.0, LAND)
    assert {row["code"] for row in reading["codes"]} == {"Af", "Dfc"}
    assert reading["unrecognised"] > 0.2
    assert reading["summary"].endswith(f"{reading['unrecognised']:.0%} not recognised.")
    unread = [row for row in reading["clusters"] if row.get("locked")]
    assert unread and unread[0]["class"] == "unknown"
    vocabulary = reading["class_ids"]
    assert vocabulary[reading["_class_index"][64, 130]] == "unknown"


def test_the_author_can_give_a_zone_another_cover():
    reading = kg.read(_koppen() / 255.0, LAND,
                      legend=[{"cluster": kg.CODES.index("BWh"), "class": "grassland"}])
    vocabulary = reading["class_ids"]
    assert vocabulary[reading["_class_index"][64, 130]] == "grassland"
    row = next(row for row in reading["clusters"] if row["code"] == "BWh")
    assert row["from_legend"] and row["class"] == "grassland"


def test_inspect_reads_a_koppen_guide_with_its_picture_and_report():
    preview = iw.inspect(_mask(), "mask.png", kind="land-water",
                         guides=_guides(koppen=_image(_koppen(blur=0.8, label=True))))
    layer = preview["guides"]["layers"]["koppen"]
    assert not preview["guides"]["errors"]
    assert {row["code"] for row in layer["codes"]} >= {"Af", "BWh", "Dfc"}
    assert layer["preview_data_url"].startswith("data:image/png;base64,")
    assert layer["file_bytes"] > 0 and layer["shape"] == [H, W]
    assert layer["summary"].startswith("Read ")
    assert preview["guides"]["follow_biomes"] is True
    reading = preview["reading"]
    assert reading["guide"] == "koppen" and reading["readable"]
    assert "_class_index" not in reading
    report = preview["report"]
    assert any(row["what"] == "Köppen zones" for row in report["preserved"])
    assert any(row["what"] == "Köppen months and seasons" for row in report["not_carried"])


def test_a_koppen_map_that_is_not_in_the_palette_is_refused_by_name():
    # A painted biome map added as a Köppen map by mistake: its greens and
    # tans are near no standard Köppen colour.
    painted = np.zeros((H, W, 3), np.uint8)
    painted[:] = (25, 65, 150)
    painted[LAND & (XX < 110)] = mr.CLASSES["forest"]["colour"]
    painted[LAND & (XX >= 110) & (XX < 180)] = mr.CLASSES["desert"]["colour"]
    painted[LAND & (XX >= 180)] = mr.CLASSES["grassland"]["colour"]
    preview = iw.inspect(_mask(), "mask.png", kind="land-water",
                         guides=_guides(koppen=_image(painted)))
    error = preview["guides"]["errors"]["koppen"]
    assert "No Köppen colours were recognised" in error and "colour key" in error
    assert "standard Köppen-Geiger palette" in error
    assert preview["preview_data_url"], "the main map still previews"


def test_a_koppen_and_a_biome_map_cannot_both_say_what_grows_where():
    biome = np.zeros((H, W, 3), np.uint8)
    biome[:] = (25, 65, 150)
    biome[LAND] = (40, 110, 58)
    preview = iw.inspect(_mask(), "mask.png", kind="land-water",
                         guides=_guides(koppen=_image(_koppen()), biome=_image(biome)))
    assert "koppen" in preview["guides"]["layers"]
    assert "Remove one" in preview["guides"]["errors"]["biome"]
    with pytest.raises(ValueError, match="Remove one"):
        iw.prepare_generation(_mask(), "mask.png", kind="land-water",
                              guides=_guides(koppen=_image(_koppen()), biome=_image(biome)))


def test_generation_keeps_the_zones_in_the_sidecar_and_follows_them():
    prepared = iw.prepare_generation(_mask(), "mask.png", kind="land-water",
                                     guides=_guides(koppen=_image(_koppen())))
    assert prepared["class_flags"] == {"keep_heights": False, "follow_biomes": True}
    assert prepared["class_ids"][len(mr.CLASS_IDS)] == "koppen:Af"
    assert [name for name, _ in prepared["guide_files"]] == ["source_guide_koppen.png"]
    assert "preview_data_url" not in prepared["report"]["guides"]["layers"]["koppen"]
    assert prepared["report"]["guides"]["summary"].startswith(
        "Cover follows the Köppen zones of koppen.png")
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "x.classes.npz")
        mi.write_sidecar(path, prepared["class_index"], class_ids=prepared["class_ids"],
                         flags=prepared["class_flags"])
        sidecar = mi.load_sidecar(path)
    assert sidecar["class_ids"] == prepared["class_ids"]
    raster, ids = sidecar["class_index"], sidecar["class_ids"]
    shape = raster.shape
    ys, xs = np.mgrid[0:shape[0], 0:shape[1]]

    class Grid:
        def smooth(self, values, passes=3, weight=0.5):
            return values

    land = np.isin(raster, [ids.index(f"koppen:{c}") for c in ("Af", "BWh", "Dfc")])
    intent = mi.intent_fields(raster, land, Grid(), ids)
    at = lambda x: (shape[0] // 2, int(x * shape[1] / W))
    # Hot desert leans warm and dry, subarctic cold, rainforest wet and warm.
    assert intent["temperature"][at(130)] > intent["temperature"][at(200)]
    assert intent["moisture"][at(60)] > intent["moisture"][at(130)]
    climate = FakeClimate(shape, precip=800.0, temp=12.0)
    out = np.full(shape, BIOME_INDEX["temperate_grass"], dtype=np.int16)
    followed = follow_painted(out, land, raster, ids, t_ann=climate.temp_annual,
                              t_hot=climate.temp_warmest, t_cold=climate.temp_coldest,
                              p_ann=climate.precip_annual, p_dry=climate.precip_driest,
                              summer_dry=np.zeros(shape, dtype=bool), cfg=CONFIG)
    name = {v: k for k, v in BIOME_INDEX.items()}
    assert name[followed[at(130)]] in ("hot_desert", "cold_desert")
    assert name[followed[at(200)]] in ("temperate_forest", "temperate_rain", "taiga")
    wood = painted_woodland(raster, ids)
    assert wood[at(60)] > 1 > wood[at(130)]


def test_the_kind_travels_like_every_guide():
    assert "koppen" in GUIDE_KINDS
    url = "data:image/png;base64," + __import__("base64").b64encode(_image(_koppen())).decode()
    guides, follow = decode_guides({"koppen": {"name": "k.png", "data_url": url}}, 10_000_000)
    assert list(guides) == ["koppen"] and follow is True
    assert list(normalise_guides({"koppen": {"data": b"x", "filename": "k.png"}})) == ["koppen"]
    with pytest.raises(ValueError, match="Köppen climate map guide is larger"):
        decode_guides({"koppen": {"data_url": url}}, 10)
    from world.import_limits import GUIDE_LAYERS
    assert GUIDE_LAYERS == len(GUIDE_KINDS)


def test_the_keys_the_review_prints_come_from_the_readers_tables():
    keys = guide_keys()
    rows = keys["koppen"]["codes"]
    assert [row["code"] for row in rows] == list(kg.CODES)
    assert next(row for row in rows if row["code"] == "BWh")["hex"] == "#ff0000"
    assert next(row for row in rows if row["code"] == "As")["shares_colour_with"] == "Aw"
    classes = {row["id"]: row for row in keys["biome"]["classes"]}
    assert set(classes) >= {"forest", "grassland", "desert", "wetland", "tundra", "ice"}
    # The colour the key tells an author to paint is read as that class.
    for class_id, row in classes.items():
        guessed, _confidence, _reason = mr.guess_class(np.asarray(row["rgb"]) / 255.0,
                                                       map_light=0.55)
        assert guessed == class_id, (class_id, guessed)
        assert row["rule"]
    assert keys["proportion_warning"] == pytest.approx(1.08)
