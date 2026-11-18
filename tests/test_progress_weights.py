"""Fallback progress uses today's measured Quick shares when no prior is available."""
import pytest

from world.build_estimate import PHASE_SHARES
from world.progress import FULL_PIPELINE, RESIM_PIPELINE


@pytest.mark.parametrize("pipeline,family", [(FULL_PIPELINE, "generation"), (RESIM_PIPELINE, "rebuild")])
def test_fallback_weights_follow_the_corresponding_measured_pipeline(pipeline, family):
    weights = {key: weight for key, _label, weight in pipeline}
    plates = weights.pop("plates")
    total = sum(weights.values())
    assert plates / (plates + total) == pytest.approx(0.67, abs=0.001)
    reference = PHASE_SHARES[family]["quick"]
    assert weights.keys() == reference.keys()
    for key, expected in reference.items():
        assert weights[key] / total == pytest.approx(expected, abs=0.001)


def test_a_rebuild_without_plates_hands_their_share_on():
    """A whole rebuild of a world without plates (most worlds) used to keep
    the plates' two-thirds of the bar: the bar sat under 35% for most of the
    run, and the time left read off it was about three times too long."""
    import dataclasses
    from world.config import CONFIG
    from world.override import rebuild_skips
    from world.progress import Progress

    skip = rebuild_skips((), {"draw": False}, CONFIG)
    assert "plates" in skip
    progress = Progress(RESIM_PIPELINE, skip=skip)
    progress.enter("maps")
    shares = PHASE_SHARES["rebuild"]["quick"]
    assert progress.fraction == pytest.approx(1 - shares["maps"] - shares["styles"], abs=0.002)
    assert "plates" not in rebuild_skips((), {"draw": True}, CONFIG)
    off = dataclasses.replace(CONFIG, fantasy_enabled=False)
    assert rebuild_skips(("fantasy",), {"draw": True}, off) == ("fantasy",)
