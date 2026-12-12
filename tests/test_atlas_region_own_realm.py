"""A region plate carries its own realm's name."""
from __future__ import annotations

from pathlib import Path

from world import atlas, labels

from test_atlas_stage_parity import _rich_plate_inputs


def test_a_region_plate_names_its_own_realm_before_an_older_neighbour(tmp_path, monkeypatch):
    # A region sheet has room for one realm name, and realms were offered in
    # the order they were founded: Tapuroa's "Isles of Manajinn" sheet named
    # the Confederacy of Maraariki next door and not the Isles themselves.
    # Here Westmark (founded first) and Eastreach share the frame, and the
    # sheet is Eastreach's.
    placers = []
    init = labels.LabelPlacer.__init__

    def keep(self, *args, **kwargs):
        init(self, *args, **kwargs)
        placers.append(self)

    monkeypatch.setattr(labels.LabelPlacer, "__init__", keep)
    (grid, cfg, elevation, land, hydrology, biome, canopy, civilization,
     settlement, fantasy, tectonics, names) = _rich_plate_inputs()
    atlas.render_atlas(
        grid, cfg, elevation, land, hydrology, biome, canopy,
        str(Path(tmp_path) / "plate.png"), civ=civilization, fantasy=fantasy,
        settle=settlement, tec=tectonics, names=names,
        region=(-40.0, 70.0, -120.0, 60.0), width_px=1200, title="Eastreach",
        seed=23, mode="region", label_mode="full")
    (placer,) = placers
    assert "realm Eastreach" in placer.placed
