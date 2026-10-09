"""The progress bar's phase weights must follow the measured wall clock.

Naming was weighted at 1 of 97 against a measured share near 16 percent of
a Quick build, so the bar stalled and the ETA stretched while names were
being forged, which read as a hang. These keep the weights in the measured
order of magnitude without pinning exact numbers.
"""

from world.progress import FULL_PIPELINE, RESIM_PIPELINE


def _weights(pipeline):
    return {key: weight for key, _label, weight in pipeline}


def test_naming_is_weighted_like_the_long_phase_it_is():
    full = _weights(FULL_PIPELINE)
    # Measured: naming is about half of climate and well above tectonics.
    assert full["names"] >= full["climate"] * 0.4
    assert full["names"] > full["tectonics"]
    assert full["names"] > full["maps"]


def test_plates_remain_the_dominant_phase_of_a_full_atlas_run():
    full = _weights(FULL_PIPELINE)
    total = sum(full.values())
    # The bounded second climate/routing pass adds computation before plates.
    assert 0.55 <= full["plates"] / total <= 0.72
    resim = _weights(RESIM_PIPELINE)
    assert 0.55 <= resim["plates"] / sum(resim.values()) <= 0.72


def test_the_simulation_phases_keep_their_measured_order():
    full = _weights(FULL_PIPELINE)
    ordered = ["climate", "names", "styles", "maps", "tectonics", "hydrology"]
    values = [full[key] for key in ordered]
    assert values == sorted(values, reverse=True), values
