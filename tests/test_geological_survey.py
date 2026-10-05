"""Saved-data, legend, filtering, and seam contracts for survey cartography."""

from io import BytesIO

import numpy as np
from PIL import Image
import pytest

from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.dynamic_map_fields import _resampled_fields
from world.geological_survey import contact_mask
from world.map_catalog import build_map_catalog


def save_world(path, *, boundaries=True, bedrock=True):
    y, x = np.indices((96, 192))
    land = (x > 10) & (x < 180) & (y > 5) & (y < 90)
    fields = dict(elevation=np.where(land, 200., -1000.), land=land,
                  lake=np.zeros(land.shape, dtype=bool))
    if bedrock:
        fields["bedrock_id"] = np.where(x < 95, 1, 2).astype(np.int16)
    if boundaries:
        fields["boundary_type"] = np.where(x == 145, 6, 0).astype(np.int8)
    np.savez_compressed(path / "world_data.npz", **fields)


def pixels(png):
    return np.asarray(Image.open(BytesIO(png)).convert("RGB"))


def test_survey_catalog_and_optional_structural_evidence(tmp_path):
    save_world(tmp_path)
    catalog = build_map_catalog("survey", str(tmp_path))
    view = next(row for row in catalog["views"] if row["id"] == "geological_survey")
    assert view["available"] and view["inspectable"]
    assert "view=geological_survey" in view["dynamic"]["endpoint"]
    assert any(row["key"] == "boundary_6" for row in view["dynamic"]["categories"])
    assert "not surveyed faults" in view["dynamic"]["reading_note"]
    from world.map_catalog import _source_field_names
    assert "boundary_type" in _source_field_names(view)
    save_world(tmp_path, boundaries=False)
    spec = dynamic_map_spec(str(tmp_path), "geological_survey")
    assert len(spec["categories"]) == 8
    assert not any(row["key"].startswith("boundary_") for row in spec["categories"])
    assert render_dynamic_map(str(tmp_path), "geological_survey")
    save_world(tmp_path, bedrock=False)
    assert dynamic_map_spec(str(tmp_path), "geological_survey") is None
    with pytest.raises(ValueError, match="unavailable"):
        render_dynamic_map(str(tmp_path), "geological_survey")


def test_filters_labels_density_and_download_preserve_saved_world(tmp_path):
    save_world(tmp_path)
    before = (tmp_path / "world_data.npz").read_bytes()
    render = lambda **kwargs: render_dynamic_map(
        str(tmp_path), "geological_survey", rivers=False, lakes=False, **kwargs)
    plain = render(labels=False)
    labeled = render(labels=True)
    assert plain != labeled
    assert plain == render(labels=False)
    filtered = render(selected_keys=["ancient_shield"], labels=False)
    assert np.array_equal(pixels(filtered)[45, 50], pixels(plain)[45, 50])
    assert not np.array_equal(pixels(filtered)[45, 120], pixels(plain)[45, 120])
    assert not np.array_equal(pixels(filtered)[45, 145], pixels(plain)[45, 145])
    assert pixels(render(scale=2)).shape == (192, 384, 3)
    assert plain != render(labels=False, graticule=True)
    with np.load(tmp_path / "world_data.npz") as data:
        scaled = _resampled_fields(data, "geological_survey", 2)
        for name in ("bedrock_id", "boundary_type"):
            assert set(np.unique(scaled[name])) == set(np.unique(data[name]))
    assert (tmp_path / "world_data.npz").read_bytes() == before
    with pytest.raises(ValueError, match="unknown map classes"):
        render(selected_keys=["invented_formation"])


def test_contacts_wrap_longitude_ignore_polar_wrap_and_hidden_units():
    units = np.array([[1, 1, 2], [1, 1, 2], [3, 3, 3]])
    visible = np.ones(units.shape, dtype=bool)
    contacts = contact_mask(units, visible)
    assert contacts[0].tolist() == [True, False, True]
    assert contacts[-1].all()
    visible[:, -1] = False
    assert not contact_mask(units, visible)[0].any()


def test_tiny_legacy_world_omits_oversized_codes(tmp_path):
    land = np.ones((24, 48), dtype=bool)
    np.savez_compressed(tmp_path / "world_data.npz", land=land,
                        elevation=np.full(land.shape, 200.),
                        bedrock_id=np.ones(land.shape, dtype=np.int16))
    render = lambda labels: render_dynamic_map(
        str(tmp_path), "geological_survey", labels=labels, scale=4)
    assert render(True) == render(False)
