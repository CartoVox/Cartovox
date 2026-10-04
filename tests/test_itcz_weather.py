"""ITCZ follows the same seasonal centre used by the pressure model."""
import json

import numpy as np

from world import weather_year as wy
from test_weather_year import build_world


def test_belt_changes_hemisphere_and_reaches_farther_over_land(tmp_path):
    build_world(str(tmp_path))
    year = wy.load_year(str(tmp_path))
    winter = wy.scalar_field(year, "itcz", 0, 12)
    summer = wy.scalar_field(year, "itcz", 6, 12)
    assert winter.shape == year.shape and summer.shape == year.shape
    for field in (winter, summer):
        assert np.isfinite(field).all() and field.min() >= 0 and field.max() <= 1
    south = year.latitude_deg[np.argmax(winter[:, 5])]
    north = year.latitude_deg[np.argmax(summer[:, 5])]
    assert south < 0 < north
    assert year.itcz_land_pull[:, 30].max() > year.itcz_land_pull[:, 5].max()
    index = wy.year_index(str(tmp_path), 12)
    assert any(row["id"] == "itcz" and row["moves"] for row in index["layers"])
    assert wy.frame_png(str(tmp_path), "itcz", 0, 12) != wy.frame_png(str(tmp_path), "itcz", 6, 12)


def test_zero_tilt_holds_equatorial_belt_and_config_change_invalidates_frames(tmp_path):
    build_world(str(tmp_path))
    before = wy.frame_png(str(tmp_path), "itcz", 0, 12)
    path = tmp_path / "world_config.json"
    config = json.loads(path.read_text())
    config["axial_tilt_deg"] = 0
    path.write_text(json.dumps(config))
    year = wy.load_year(str(tmp_path))
    np.testing.assert_equal(wy.scalar_field(year, "itcz", 0, 12), wy.scalar_field(year, "itcz", 6, 12))
    assert before != wy.frame_png(str(tmp_path), "itcz", 0, 12)


def test_saved_era_tilt_overrides_the_world_configuration(tmp_path):
    build_world(str(tmp_path))
    path = tmp_path / "world_data.npz"
    with np.load(path) as data:
        fields = {key: np.asarray(data[key]) for key in data.files}
    fields["orbital_obliquity_deg"] = np.array([0.])
    np.savez_compressed(path, **fields)
    year = wy.load_year(str(tmp_path))
    assert year.obliquity_deg == 0
    np.testing.assert_equal(wy.scalar_field(year, "itcz", 0, 12), wy.scalar_field(year, "itcz", 6, 12))
