"""Saved drainage area is area gathered along the channel receivers the rivers follow."""
from dataclasses import replace

import numpy as np
import pytest

from world.config import CONFIG
from world.hydrology import Hydrology
from world.scientific_validation import drainage_accumulation
from world.settled_water import forest_drainage
from world.sphere import Grid


def archive(receiver, drainage, lake, land):
    return {"channel_receiver": np.asarray(receiver, dtype=np.int32),
            "drainage_km2": np.asarray(drainage, dtype=np.float32),
            "lake_id": np.asarray(lake, dtype=np.int32),
            "hydrology_runoff_source": np.asarray(land, dtype=bool)}


def graph(width=6, height=3, radius_km=100.):
    """A hand-made forest: row 1 runs east through a lake to the sea, across
    the wrap seam; row 0 drains into a closed lake; row 2 is sea."""
    n = width * height
    down = np.full(n, -1)
    land = np.zeros((height, width), dtype=bool)
    land[:2] = True
    lake = np.full(n, -1)
    # Row 1: 1,3 -> 1,4 -> 1,5 -> (seam) 1,0 -> 2,0 (sea). 1,4 and 1,5 a lake
    # whose surface runs 1,4 -> 1,5 and leaves from 1,5 over the seam.
    for col in (1, 2, 3, 4, 5):
        down[width + col] = width + (col + 1) % width
    down[width + 0] = 2 * width
    lake[width + 4] = lake[width + 5] = 0
    # Row 0: 0,0 -> 0,1 -> 0,2 and 0,3 -> 0,2; 0,2 is a one-cell closed lake.
    # 0,4 and 0,5 are a two-cell closed lake fed by nothing.
    down[0], down[1], down[3] = 1, 2, 2
    lake[2] = 1
    lake[4] = lake[5] = 2
    area = np.broadcast_to(Grid(width, height, radius_km).cell_area_km2, (height, width)).ravel()
    return down, land, lake, area


def test_forest_drainage_carries_lakes_whole_and_crosses_the_seam():
    down, land, lake, area = graph()
    drainage = forest_drainage(down, land.ravel(), area, np.where(lake >= 0, lake + 1, 0))
    north, middle = area[0], area[6]
    # The open lake carries all it gathered; it leaves over the seam.
    assert drainage[6 + 4] == drainage[6 + 5] == pytest.approx(5 * middle)
    assert drainage[6 + 0] == pytest.approx(6 * middle)
    assert drainage[12] == pytest.approx(6 * middle)   # the sea cell it enters
    # A closed lake gathers everything that ends in it, on every cell.
    assert drainage[2] == pytest.approx(4 * north)
    assert drainage[4] == drainage[5] == pytest.approx(2 * north)
    report = drainage_accumulation(
        archive(down.reshape(3, 6), drainage.reshape(3, 6), lake.reshape(3, 6), land),
        radius_km=100.)
    assert report.status == "pass", report


def test_replay_rejects_drainage_off_the_receivers():
    down, land, lake, area = graph()
    drainage = forest_drainage(down, land.ravel(), area, np.where(lake >= 0, lake + 1, 0))
    for cell, factor in ((6 + 2, 1.01), (6 + 4, 0.5), (12, 2.)):
        forged = drainage.copy()
        forged[cell] *= factor
        report = drainage_accumulation(
            archive(down.reshape(3, 6), forged.reshape(3, 6), lake.reshape(3, 6), land),
            radius_km=100.)
        assert report.status == "error" and report.evidence["mismatch_count"] >= 1
    cyclic = down.copy()
    cyclic[6 + 0] = 6 + 1
    report = drainage_accumulation(
        archive(cyclic.reshape(3, 6), drainage.reshape(3, 6), lake.reshape(3, 6), land),
        radius_km=100.)
    assert report.status == "error" and "cycle" in report.message
    missing = archive(down.reshape(3, 6), drainage.reshape(3, 6), lake.reshape(3, 6), land)
    del missing["channel_receiver"]
    assert drainage_accumulation(missing, radius_km=100.).status == "warning"


def run(z, radius_km=20., **overrides):
    height, width = z.shape
    cfg = replace(CONFIG, width=width, height=height, radius_km=radius_km, erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0., **overrides)
    land = z > 0
    model = Hydrology(Grid(width, height, radius_km), cfg, z, land,
                      np.full(land.shape, 1000.), np.full(land.shape, 20.)).run()
    fields = model.export_fields() | {"land": land}
    return model, fields, cfg


def assert_adds_up(model, fields, cfg):
    report = drainage_accumulation(fields, radius_km=cfg.radius_km)
    assert report.status == "pass", report
    # Along every channel step on dry ground the catchment only grows, and a
    # river's recorded catchment is the saved one where it ends.
    down = fields["channel_receiver"].reshape(-1)
    drainage = fields["drainage_km2"].reshape(-1).astype(float)
    dry = model.land.reshape(-1) & (fields["lake_id"].reshape(-1) < 0)
    steps = np.flatnonzero(dry & (down >= 0))
    assert (drainage[down[steps]] >= drainage[steps] * (1 - 1e-6)).all()
    for river in model.rivers:
        path = river["path"]
        last = int(path[-1]) if model.land.reshape(-1)[int(path[-1])] else int(path[-2])
        assert river["drainage_km2"] == pytest.approx(drainage[last], rel=1e-6)


def test_a_spilling_hollow_passes_its_whole_catchment_to_its_outlet():
    z = np.full((6, 12), 1000.)
    z[:, 0] = -10.
    z[:, 1] = 500.
    z[3, 5] = 100.
    model, fields, cfg = run(z)
    (node,) = [n for n in model.lake_nodes if (n.cells == [3, 5]).all(axis=1).any()]
    assert node.hydrologically_open
    drainage = fields["drainage_km2"].reshape(-1)
    lake_cell = 3 * 12 + 5
    assert fields["channel_receiver"].reshape(-1)[lake_cell] == node.outlet_cell
    assert drainage[node.outlet_cell] > drainage[lake_cell]
    assert_adds_up(model, fields, cfg)


@pytest.mark.parametrize("terrain", ["tilted_plane", "cone", "two_sided_ridge", "closed_bowl",
                                     "saddle_pass", "flat_land"])
def test_split_flow_terrains_save_drainage_along_their_channels(terrain):
    from world import reference_worlds
    if terrain == "flat_land":
        z = np.full((33, 65), 100.)
    else:
        z = getattr(reference_worlds, terrain)(65, 33).fields["elevation"]
    model, fields, cfg = run(np.asarray(z, dtype=float), radius_km=CONFIG.radius_km)
    if terrain == "cone":
        assert (fields["flow_fraction_b"] > 0).sum() > 100   # the water itself splits
    assert_adds_up(model, fields, cfg)


def test_a_river_across_the_wrap_seam_keeps_its_catchment():
    width, height = 24, 12
    z = np.full((height, width), -50.)
    cols = np.r_[14:24, 0:6]
    for step, col in enumerate(cols):
        z[2:10, col] = 900. - 50. * step
    model, fields, cfg = run(z)
    down = fields["channel_receiver"].reshape(height, width)
    crossing = [(row, width - 1) for row in range(height)
                if down[row, width - 1] >= 0 and down[row, width - 1] % width == 0]
    assert crossing
    assert_adds_up(model, fields, cfg)


def test_child_maps_follow_the_channel_and_let_a_lake_out_at_its_outlet():
    from world.regional_refinement_hydrology import _channel_receivers, lake_release
    z = np.full((6, 12), 1000.)
    z[:, 0] = -10.
    z[:, 1] = 500.
    z[3, 5] = 100.
    model, fields, cfg = run(z)
    fields = fields | {"elevation": z}
    (node,) = [n for n in model.lake_nodes if (n.cells == [3, 5]).all(axis=1).any()]
    receiver = _channel_receivers(fields)
    dry = ~fields["lake"]
    assert (receiver[dry] == fields["channel_receiver"][dry]).all()
    assert receiver[3, 5] == -1                       # standing water ends the flow
    outlet = divmod(node.outlet_cell, 12)
    area = float(np.broadcast_to(Grid(12, 6, cfg.radius_km).cell_area_km2, (6, 12))[outlet])
    released = lake_release(fields, *outlet, area)
    assert released == pytest.approx(float(fields["drainage_km2"][3, 5]), rel=1e-5)
