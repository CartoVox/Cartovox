"""A plate's names and its graticule's degrees never print over each other."""
from __future__ import annotations

import re
from pathlib import Path

from PIL import ImageDraw

from world import atlas, labels

from test_atlas_stage_parity import _rich_plate_inputs

DEGREE = re.compile(r"^\d+(\.\d+)?°[NSEW]?$")


def test_no_name_is_printed_over_a_graticule_degree(tmp_path, monkeypatch):
    # Heimreryn's "Jaenalyn" stood on its "20°S": the degrees were set first
    # and the names never looked at them. The degrees are now set after the
    # names, and a degree a name covers is left off (its line still runs).
    degrees, placers = [], []
    text = ImageDraw.ImageDraw.text

    def record(self, xy, string, *args, **kwargs):
        if isinstance(string, str) and DEGREE.match(string):
            degrees.append(self.textbbox(xy, string, font=kwargs.get("font"),
                                         anchor=kwargs.get("anchor"),
                                         stroke_width=kwargs.get("stroke_width", 0)))
        return text(self, xy, string, *args, **kwargs)

    init = labels.LabelPlacer.__init__

    def keep(self, *args, **kwargs):
        init(self, *args, **kwargs)
        placers.append(self)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    monkeypatch.setattr(labels.LabelPlacer, "__init__", keep)
    (grid, cfg, elevation, land, hydrology, biome, canopy, civilization,
     settlement, fantasy, tectonics, names) = _rich_plate_inputs()
    atlas.render_atlas(
        grid, cfg, elevation, land, hydrology, biome, canopy,
        str(Path(tmp_path) / "plate.png"), civ=civilization, fantasy=fantasy,
        settle=settlement, tec=tectonics, names=names,
        region=(-40.0, 70.0, -120.0, 60.0), width_px=480, title="Graticule",
        seed=23, mode="continent", label_mode="full")

    (placer,) = placers
    named = [box for box, _group in placer.boxes]
    assert degrees and named
    # Every name the plate offers is still set: the degrees gave way.
    assert "river Long River" in placer.placed
    under = [(d, n) for d in degrees for n in named
             if not (d[2] < n[0] or d[0] > n[2] or d[3] < n[1] or d[1] > n[3])]
    assert under == []
