"""A CartoVox heightmap says in its own text what ground it shows, and the
import believes it: a globe, a flat sheet at its own size, or one region."""
import io

import numpy as np
import pytest

from world.heightmap import heightmap_levels, heightmap_png, heightmap_pnginfo
from world.import_workshop import ICE_ON_TOP_NOTE, inspect
from world.shape_import import place_rasters, plan


def _png(rows, columns, **said):
    y, x = np.mgrid[-1:1:rows * 1j, -1:1:columns * 1j]
    # One island with water all round it, which used to read as a region.
    levels, scale = heightmap_levels(900.0 - 2500.0 * np.hypot(x, y), 16)
    scale.update(said)
    stream = io.BytesIO()
    heightmap_png(levels, scale).save(stream, format="PNG", pnginfo=heightmap_pnginfo(scale, "Isle"))
    return stream.getvalue()


def test_a_planet_of_one_continent_stays_a_planet():
    extent = inspect(_png(120, 240), "h.png")["world_extent"]
    assert extent["suggested"] == "planet" and "shape" not in extent


def test_a_region_comes_back_as_a_region_of_its_own_size():
    result = inspect(_png(128, 252, projection="laea", cell_m=400.0, lat0=-50.2, lon0=7.0), "h.png")
    extent = result["world_extent"]
    assert extent["suggested"] == "region-world"
    assert extent["region_world"] == {"size": "custom", "width": 100.8, "height": 51.2,
                                      "unit": "km", "latitude_band": "temperate"}
    assert not (result.get("placement") or {}).get("enabled")


def test_a_part_of_a_planet_too_large_for_a_region_world_is_a_region_of_a_planet():
    extent = inspect(_png(128, 252, projection="laea", cell_m=40000.0, lat0=0.0), "h.png")["world_extent"]
    assert extent["suggested"] == "region" and "region_world" not in extent


@pytest.mark.parametrize("projection, shape", [("flat_sheet", "flat"), ("ring_sheet", "ringworld")])
def test_a_sheet_world_keeps_its_own_kilometres(projection, shape):
    result = inspect(_png(64, 192, projection=projection, width_km=2400.0, height_km=800.0), "h.png")
    assert result["world_extent"]["shape"] == shape
    source = result["source"]
    own = plan(shape, *source["working_shape"], sheet=source["sheet"])
    assert (own.width_km, own.height_km, own.fit) == (2400.0, 800.0, "exact")
    # On any other shape the picture is only a picture.
    assert plan("disc", *source["working_shape"], sheet=source["sheet"]).width_km != 2400.0


def test_a_cropped_or_restretched_sheet_is_not_given_the_old_size():
    sheet = {"projection": "flat_sheet", "width_km": 2400.0, "height_km": 800.0}
    assert plan("flat", 100, 200, sheet=sheet).width_km == 6000.0


def test_ice_already_in_the_heights_is_said():
    with_ice = inspect(_png(120, 240, ground="surface"), "h.png")
    assert ICE_ON_TOP_NOTE in with_ice["interpretation"]["warnings"]
    assert ICE_ON_TOP_NOTE not in (inspect(_png(120, 240, ground="bed"), "h.png")["interpretation"].get("warnings") or [])


@pytest.mark.parametrize("shape, said", [("flat", "none of its edges meet"), ("torus", "top and bottom")])
def test_the_report_does_not_call_another_shape_a_whole_planet(shape, said):
    report = {"working_shape": [100, 200], "import_report": {"transformed": [
        {"what": "Placement", "detail": "The sheet becomes the whole planet"}]}}
    place_rasters({"report": report, "extension": ".npz", "data": b""}, plan(shape, 100, 200))
    assert said in report["import_report"]["transformed"][0]["detail"]
