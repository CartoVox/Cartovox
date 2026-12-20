"""Sea-ice map semantics from saved annual and cold-phase climate fields."""

import os
import re
import tempfile
from pathlib import Path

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


def test_the_annual_ice_field_is_zonal_and_the_view_says_so():
    """The banding on this map is the model, and the description admits it.

    `ice_fraction` is solved from the baseline latitudinal temperature before
    ocean heat transport, and over sea the elevation term is exactly zero
    (`elev_km = max(elevation, 0)`), so the field has no zonal variation
    whatsoever. Every annual class therefore renders as a latitude band while
    the winter fringe, which uses `temp_coldest`, follows coastlines.

    This asserts the structural cause, not one world's numbers. If the solver
    ever lets the ice field see the currents it already computes, this test
    fails and the honest description above has to be rewritten -- which is the
    point of pinning it.
    """
    source = (Path(__file__).resolve().parents[1] / "world" / "climate.py"
              ).read_text(encoding="utf-8")
    body = re.sub(r"#[^\n]*", "", source)
    start = body.index("def ice_field(")
    ice_field = body[start:body.index("return np.where", start)]

    # The field is built from `pre_ice`, and nothing current- or SST-derived
    # reaches it.
    assert "pre_ice" in ice_field
    for forbidden in ("current_u", "current_v", "sst_anomaly", "current"):
        assert forbidden not in ice_field, (
            f"{forbidden} now reaches the ice field, so the sea-ice map is no "
            "longer zonal and its description must be corrected")

    # And elevation cannot introduce ocean structure, because it is clamped.
    assert "np.maximum(elevation, 0.0)" in body


def test_the_freezing_fringe_carries_the_ocean_current_signal():
    """The half of this map that does bend, and why.

    `temp_coldest` is the minimum over twelve phases, and the SST anomaly is
    added to every phase before that minimum is taken -- so the freezing
    boundary responds to warm and cold currents even though `ice_fraction`
    does not. On the reference world it bends 28 degrees of latitude, against
    roughly 15 to 20 on Earth.

    This was very nearly "fixed" by making the solver's ice field
    current-aware, on the strength of straight-looking bands in a downsampled
    screenshot. Pinning the coupling here means the next reader gets the
    measurement rather than the impression.
    """
    source = (Path(__file__).resolve().parents[1] / "world" / "climate.py"
              ).read_text(encoding="utf-8")
    body = re.sub(r"#[^\n]*", "", source)

    # The anomaly is applied inside the twelve-phase loop, before the min.
    loop = body[body.index("temp_phases = np.linspace"):]
    loop = loop[:loop.index("self.temp_coldest")]
    # Since RD54 (685ad089b) each phase adds circulation_sst: the anomaly
    # with the subpolar boundary currents carried into it.
    assert "circulation_sst = self._circulation_sst(self.sst_anomaly)" in body
    assert "+ circulation_sst" in loop, (
        "the coldest-phase temperature no longer carries the current signal, "
        "so the sea-ice fringe has stopped bending and the description of "
        "this view is now wrong")
    assert "stack.append" in loop
    assert "self.temp_coldest = temps.min(axis=0)" in body

    # And the anomaly is genuinely current-derived rather than a constant.
    assert "current_sst_anomaly(self.current_u, self.current_v" in body


def test_the_description_states_the_limitation_a_reader_can_see():
    from world.map_catalog import STATIC_MAP_VIEWS

    row = next(v for v in STATIC_MAP_VIEWS if v["id"] == "sea_ice")
    description = row["description"]
    assert "follow latitude" in description        # the inner albedo cap
    assert "ocean-current signal" in description   # the outer fringe
    assert "not a seasonal ice-dynamics simulation" in description
