"""Sea-ice map semantics from saved annual and cold-phase climate fields."""

import os
import tempfile

import numpy as np

from world.cell_inspector import inspect_world_cell
from world.sea_ice import classify_arrays


def test_sea_ice_classes_are_non_overlapping_and_ocean_only():
    result = classify_arrays(
        land=np.array([[False, False, False, True]]),
        ice_fraction=np.array([[0.0, 0.20, 0.70, 0.90]]),
        temp_coldest=np.array([[-2.0, -2.0, 2.0, -20.0]]),
        freezing_onset_c=0.0,
    )
    assert result.tolist() == [[1, 2, 3, 0]]


def test_salinity_adjusted_freezing_onset_controls_only_the_winter_fringe():
    common = {
        "land": np.array([[False, False]]),
        "ice_fraction": np.array([[0.0, 0.70]]),
        "temp_coldest": np.array([[-1.0, 4.0]]),
    }
    fresher = classify_arrays(**common, freezing_onset_c=0.0)
    saltier = classify_arrays(**common, freezing_onset_c=-2.0)
    assert fresher.tolist() == [[1, 3]]
    assert saltier.tolist() == [[0, 3]]


def test_cell_inspector_names_the_mapped_sea_ice_class():
    with tempfile.TemporaryDirectory() as world_dir:
        shape = (2, 4)
        ice = np.zeros(shape, dtype=np.float32)
        ice[0, 0] = 0.70
        np.savez_compressed(
            os.path.join(world_dir, "world_data.npz"),
            elevation=np.full(shape, -1000.0, dtype=np.float32),
            land=np.zeros(shape, dtype=bool),
            ice_fraction=ice,
            temp_coldest=np.full(shape, -5.0, dtype=np.float32),
        )
        cell = inspect_world_cell(world_dir, 45.0, -135.0)
        assert cell["climate"]["sea_ice"]["key"] == "annual_heavy"
        assert cell["climate"]["ice_fraction"] == 0.7
