"""Read the geographic source through the same asset interface as a frozen desktop."""
import hashlib
import io
import json

import numpy as np
import pytest

from world import observed_earth as observed


def test_reader_refuses_changed_bytes_before_unpacking():
    out = io.BytesIO()
    np.savez(out, schema_version=[1], rivers=[[1, 0]])
    raw = out.getvalue()
    manifest = {"schema_version": 1, "bundle": {"name": observed.BUNDLE,
                "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}}
    files = {observed.MANIFEST: json.dumps(manifest).encode(), observed.BUNDLE: raw}
    with observed.open_bundle(files.__getitem__) as archive:
        assert archive["rivers"].tolist() == [[1, 0]]
    files[observed.BUNDLE] = raw[:-1] + bytes([raw[-1] ^ 1])
    with pytest.raises(ValueError, match="SHA-256"):
        observed.open_bundle(files.__getitem__)


def test_beck_source_codes_share_their_geographic_meaning():
    from world.koppen import KOPPEN_CLASSES
    codes = observed.koppen_classes(np.array([0, 1, 3, 4, 15, 29, 30]))
    assert codes[0] == -1
    assert [KOPPEN_CLASSES[i][0] for i in codes[1:]] == ["Af", "Aw", "BWh", "Cfb", "ET", "EF"]


def test_coastal_month_averages_only_valid_readings():
    packed = np.array([[750, 770], [-32768, -32768]], dtype=np.int16)
    sampled = observed.month_field(packed, (1, 1), -32768, .1, -73.)
    assert sampled.item() == pytest.approx(3.)
    assert np.isnan(observed.month_field(packed[1:], (1, 1), -32768, .1, -73.)).all()


def test_burn_cuts_a_channel_through_a_sill_and_holds_the_lake_level():
    from types import SimpleNamespace
    from world.sphere import Grid
    grid = Grid(20, 10, 6371.)
    ground = np.full((10, 20), 180., dtype=float)
    land = np.ones(ground.shape, bool)
    rivers = np.zeros_like(land)
    rivers[5, 3:11] = True
    ground[5, 3:11] = [82, 75, 66, 115, 43, 30, 15, 5]
    lakes = np.zeros(ground.shape, dtype=np.uint16)
    lakes[2:4, 13:16] = 1
    data = SimpleNamespace(rivers=rivers, lakes=lakes, levels={"1": 150})
    bed, _, fills = observed.burn_water(grid, ground, land, data, 12.)
    assert (np.diff(bed[5, 3:11]) < 0).all()
    assert bed[5, 6] < ground[5, 6]
    assert (bed[lakes == 1] <= 138.).all()
    assert len(fills) == 1 and fills[0]["level_m"] == 150.
    assert not np.shares_memory(bed, ground)
