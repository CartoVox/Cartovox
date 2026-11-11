"""An import says what it keeps, changes, guesses and leaves behind."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

from world.import_workshop import import_report, inspect


def _png(array: np.ndarray) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(array).save(stream, format="PNG")
    return stream.getvalue()


def _heightmap() -> bytes:
    y, x = np.mgrid[0:120, 0:240]
    hill = np.exp(-(((x - 120) / 50.0) ** 2 + ((y - 60) / 30.0) ** 2))
    return _png((np.clip(hill, 0, 1) * 255).astype(np.uint8))


def _mask() -> bytes:
    image = np.zeros((120, 240, 3), dtype=np.uint8)
    image[...] = (20, 60, 160)
    image[30:90, 60:180] = (240, 240, 240)
    return _png(image)


def _titles(report, key):
    return [row["what"] for row in report[key]]


def test_every_inspection_carries_its_report():
    result = inspect(_heightmap(), "hill.png")
    report = result["report"]
    assert set(report) >= {"preserved", "transformed", "uncertain", "not_carried", "markdown"}
    assert _titles(report, "preserved")[0] == "Coastline"
    assert "1 landmass," in report["preserved"][0]["detail"]


def test_a_heightmap_is_transformed_heights_and_a_guessed_sea_level():
    report = inspect(_heightmap(), "hill.png", kind="heightfield",
                     intents=["coastline", "elevation"])["report"]
    assert "Heights" in _titles(report, "transformed")
    # Asked-for heights are the Heights row, not a second "preserved" line.
    assert _titles(report, "preserved") == ["Coastline"]
    assert "Sea level" in _titles(report, "uncertain")
    assert "Relief" not in _titles(report, "not_carried")


def test_an_author_sea_level_is_not_reported_as_a_guess():
    report = inspect(_heightmap(), "hill.png", kind="heightfield", sea_level=0.4)["report"]
    assert "Sea level" not in _titles(report, "uncertain")


def test_a_two_colour_coastline_has_no_sea_level_to_doubt():
    """The audit's binary outline was warned that its "sea floor runs
    continuously up onto its land": a ramp warning for a sheet with two
    colours and no ramp, whose coast was read from those colours."""
    result = inspect(_mask(), "mask.png")
    assert result["using_kind"] == "land-water"
    assert result["interpretation"]["method"] not in (
        "explicit land and water mask", "brightness above sea level")
    assert "Sea level" not in _titles(result["report"], "uncertain")
    assert "continuously" not in result["report"]["markdown"]


def test_the_build_record_tells_a_coastline_mask_from_supplied_heights():
    """The audit's build record said "Built on an imported heightfield" for a
    binary coastline with no height guide. The saved recipe now names the
    source, whose elevations they are, and each guide by file and hash."""
    from test_tectonic_import_guide import guide_input
    from world.import_workshop import prepare_generation, terrain_provenance

    mask = prepare_generation(_mask(), "outline.png", kind="land-water",
                              guides=guide_input("plate-colors"))["report"]
    record = terrain_provenance(mask)
    assert record["source"] == "coastline mask" and record["relief"] == "generated"
    assert record["filename"] == "outline.png"
    (plates,) = record["guides"]
    assert plates["label"] == "Tectonic plate map" and plates["filename"] == "plates.png"
    assert plates["detail"] == "2 plate regions" and len(plates["sha256"]) == 64

    heights = terrain_provenance(prepare_generation(_heightmap(), "hill.png",
                                                    kind="heightfield")["report"])
    assert heights["source"] == "heightmap" and heights["relief"] == "supplied"
    assert heights["guides"] == []
    assert terrain_provenance(None) is None


def test_a_flat_mask_says_relief_is_generated_and_names_are_not_carried():
    report = inspect(_mask(), "mask.png", kind="land-water",
                     intents=["names", "borders", "coastline", "dragons"])["report"]
    assert "Relief" in _titles(report, "not_carried")
    assert {"Place names", "Realm borders"} <= set(_titles(report, "not_carried"))
    assert "dragons" in _titles(report, "uncertain")
    assert "Re-simulated, not read" in _titles(report, "not_carried")
    # Asking for the coastline is not a second "preserved" line.
    assert _titles(report, "preserved").count("Coastline") == 1


def test_the_markdown_page_lists_all_four_sections_with_the_source():
    report = inspect(_mask(), "My Sheet.png", kind="land-water")["report"]
    page = report["markdown"]
    assert page.startswith("# CartoVox import report")
    assert "My Sheet.png (240 × 120 px), read as a land and water mask." in page
    for heading in ("## Preserved", "## Transformed", "## Uncertain: check these",
                    "## Not carried"):
        assert heading in page


def test_the_report_is_built_only_from_what_was_read():
    # A bare reading still produces a report rather than failing on a
    # missing optional section.
    report = import_report({"using_kind": "land-water", "after": {"landmasses": 2,
                                                                  "land_share": 0.3}})
    assert report["preserved"][0]["detail"].startswith("2 landmasses, land 30.0%")
    assert report["uncertain"] == []


def test_generation_keeps_the_report_of_what_it_received(tmp_path):
    from world.import_workshop import prepare_generation, write_import_report
    prepared = prepare_generation(_mask(), "My Sheet.png", kind="land-water",
                                  complete_world=True, coverage_fraction=0.4)
    report = prepared["report"]["import_report"]
    assert _titles(report, "preserved")[0] == "Coastline"
    placement = next(row for row in report["transformed"] if row["what"] == "Placement")
    assert "placed as a region" in placement["detail"]
    path = write_import_report(str(tmp_path), prepared["report"])
    page = (tmp_path / "import_report.md").read_text(encoding="utf-8")
    assert path.endswith("import_report.md") and page == report["markdown"]
    assert "My Sheet.png" in page
    assert write_import_report(str(tmp_path / "none"), {}) is None


def test_an_all_sea_or_all_land_sheet_is_never_nothing_uncertain():
    sea = import_report({"using_kind": "land-water",
                         "after": {"landmasses": 0, "land_share": 0.0}})
    assert "Land and sea" in _titles(sea, "uncertain")
    assert "whole sheet is sea" in sea["uncertain"][0]["detail"]
    land = import_report({"using_kind": "land-water",
                          "after": {"landmasses": 1, "land_share": 1.0}})
    assert "whole sheet is land" in next(
        row["detail"] for row in land["uncertain"] if row["what"] == "Land and sea")
