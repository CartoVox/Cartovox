"""Real Earth's measured coast rides in the same task slot as an author's
drawing, but it draws no rivers or lakes of its own."""
import numpy as np

from world.region_drawing import hold_water


def test_an_earth_region_keeps_its_own_water_and_reads_no_drawing(tmp_path):
    river = np.array([[True, False], [False, False]])
    fields = {"is_river": river, "sealed_runoff_mask": np.zeros((2, 2), dtype=bool)}
    earth = {"earth": True, "path": str(tmp_path / "earth-ground.npz"), "digest": "d", "heights": None}
    hold_water(fields, earth, window=None, land=np.ones((2, 2), dtype=bool), sea_level=0.0)
    assert fields["is_river"] is river
    assert set(fields) == {"is_river", "sealed_runoff_mask"}
