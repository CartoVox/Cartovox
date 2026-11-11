"""Land painted one colour is land, not a cover.

A parchment map's land is one tan; a mask's is white. The colour reader
classed the tan as desert and the white as ice, and with one class on all
the land the build steered the whole map dry or icy. On a hand-drawn
parchment map (Delta V16 sandbox, Sketch) the imported land's mean rain
went from 636 mm to 1,049 mm once its one colour was read as plain land.
"""

from pathlib import Path

import numpy as np

from world import map_reading
from world.import_workshop import inspect, read_map_meaning

WATER = map_reading.CLASS_IDS.index("water")
PLAIN = map_reading.CLASS_IDS.index("unknown")


def _sheet(*land_colours):
    """Sea all round, land in vertical bands of the given colours."""
    rgb = np.zeros((120, 240, 3), dtype=float)
    rgb[:] = (0.67, 0.77, 0.78)
    land = np.zeros((120, 240), dtype=bool)
    land[20:100, 30:210] = True
    bands = np.array_split(np.arange(30, 210), len(land_colours))
    for columns, colour in zip(bands, land_colours):
        rgb[20:100, columns[0]:columns[-1] + 1] = np.array(colour) / 255.0
    return {"rgb": rgb}, land


def test_one_land_colour_is_plain_land():
    cleaned, land = _sheet((226, 208, 160))
    reading = read_map_meaning(cleaned, land, "colour-map")
    classes = set(np.unique(reading["_class_index"]).tolist())
    assert classes <= {WATER, PLAIN}
    assert reading["steers"] is False
    assert "plain land" in reading["summary"]


def test_a_named_colour_still_steers():
    cleaned, land = _sheet((226, 208, 160))
    first = read_map_meaning(cleaned, land, "colour-map")
    tan = max((row for row in first["clusters"] if row["land_share"] > 0.5),
              key=lambda row: row["share"])["cluster"]
    reading = read_map_meaning(cleaned, land, "colour-map",
                               legend=[{"cluster": tan, "class": "forest"}])
    assert "steers" not in reading
    assert map_reading.CLASS_IDS.index("forest") in np.unique(reading["_class_index"])


def test_a_drawing_keeps_its_one_cover():
    cleaned, land = _sheet((40, 110, 58))
    reading = read_map_meaning(cleaned, land, "colour-map", drawn=True)
    assert "steers" not in reading


def test_two_covers_are_read_as_before():
    cleaned, land = _sheet((40, 110, 58), (222, 186, 110))
    reading = read_map_meaning(cleaned, land, "colour-map")
    assert reading["readable"] is True and "steers" not in reading
    assert {map_reading.CLASS_IDS.index("forest"), map_reading.CLASS_IDS.index("desert")} \
        <= set(np.unique(reading["_class_index"]).tolist())


def test_a_black_and_white_mask_reads_land_and_sea_not_sixteen_shades():
    # The 1-bit mask from the second fresh-eyes walk: resampled, its edges
    # were sixteen greys in the legend, and the sea-coloured scratches on
    # its land were read as tree marks ("Forest 1%").
    data = (Path(__file__).parent / "fixtures" / "import" / "fragmented-coast.png").read_bytes()
    reading = inspect(data, "fragmented-coast.png")["reading"]
    assert reading["clusters"] == [] and reading["classes"] == {}


def test_a_flat_colour_sheet_reads_its_colours_not_its_edge_shades():
    cleaned, land = _sheet((40, 110, 58), (222, 186, 110))
    # Soften every edge as a resampled picture's are.
    rgb = cleaned["rgb"]
    rgb[1:-1, 1:-1] = (rgb[:-2, 1:-1] + rgb[2:, 1:-1] + rgb[1:-1, :-2] + rgb[1:-1, 2:]
                       + rgb[1:-1, 1:-1]) / 5.0
    reading = read_map_meaning({"rgb": rgb}, land, "colour-map")
    on_land = [row for row in reading["clusters"] if row["land_share"] > 0.5]
    assert len(on_land) == 2
    assert {row["class"] for row in on_land} == {"forest", "desert"}
