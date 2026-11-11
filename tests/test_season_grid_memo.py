"""The seasons' temperatures are grown once per pinned cell scope."""

import numpy as np

from world.cell_data import pinned_cell_data
from world.seasonal_temperature import SEASONS, season_temperature_grids


def _archive(tmp_path):
    rng = np.random.default_rng(3)
    fields = {"temp_annual": rng.normal(10.0, 8.0, (16, 32))}
    for offset, season in zip((-8.0, 0.0, 8.0, 0.0), SEASONS):
        fields[f"season_{season}_temperature"] = rng.normal(10.0 + offset, 4.0, (8, 16))
    path = tmp_path / "world_data.npz"
    np.savez(path, **fields)
    return path


def test_a_scope_grows_the_seasons_once_and_matches_a_plain_read(tmp_path):
    path = _archive(tmp_path)
    with np.load(path) as saved:
        plain = season_temperature_grids(saved)
    with pinned_cell_data(str(path)) as data:
        first = season_temperature_grids(data)
        again = season_temperature_grids(data, ("midsummer",))
        assert set(first) == set(SEASONS)
        assert set(again) == {"midsummer"}
        # The same grid, not a regrown copy, and nobody may change it.
        assert again["midsummer"] is first["midsummer"]
        assert not first["midwinter"].flags.writeable
        for season in SEASONS:
            np.testing.assert_array_equal(first[season], plain[season])


def test_a_generator_of_seasons_is_read_once(tmp_path):
    path = _archive(tmp_path)
    with pinned_cell_data(str(path)) as data:
        grids = season_temperature_grids(data, (season for season in ("spring", "autumn")))
    assert set(grids) == {"spring", "autumn"}
