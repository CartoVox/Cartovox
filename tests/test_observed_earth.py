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
