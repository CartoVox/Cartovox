"""Tester reports: one reporting system, filled in for the tester, kept local.

The three properties worth defending:

* the Markdown fills in the project's *existing* bug-report template, and this
  suite reads that template so the two cannot drift apart;
* place names are withheld by default and the report says they were; and
* nothing here reaches the network.
"""

import json
import math
import os
import re
import time

import numpy as np
import pytest

from world import tester_report as tr


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------------------
# A small world on disk
# ---------------------------------------------------------------------------

COLUMNS, ROWS = 64, 32


@pytest.fixture()
def world(tmp_path):
    directory = tmp_path / "world_feedback"
    directory.mkdir()
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False)
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    elevation = (1800.0 * np.cos(lat2d * 2.0) * np.sin(lon2d * 3.0) - 200.0)
    land = elevation > 0.0
    np.savez_compressed(
        str(directory / "world_data.npz"),
        elevation=elevation.astype(np.float32),
        land=land,
        biome_id=np.where(land, 6, 0).astype(np.int16),
        realm=np.where(land, 3, 0).astype(np.int16),
        temp_annual=np.full(land.shape, 14.0, np.float32),
        precip_annual=np.full(land.shape, 900.0, np.float32),
        drainage_km2=np.zeros(land.shape, np.float32),
        is_river=np.zeros(land.shape, bool),
        lake=np.zeros(land.shape, bool),
        salt_pan=np.zeros(land.shape, bool),
    )
    (directory / "world.json").write_text(json.dumps({
        "id": "world_feedback",
        "name": "Anoren",
        "seed": 4242,
        "preset": "balanced",
        "active_revision": "r0001",
        "created_at": 1700000000,
        "revisions": [{"id": "r0001", "metadata": {"quick": False}}],
        "resolved_config": {
            "width": COLUMNS, "height": ROWS, "radius_km": 6100.0,
            "seed": 4242, "n_cradles": 10, "relief_scale": 1.45,
        },
    }), encoding="utf-8")
    (directory / "world_summary.json").write_text(json.dumps({
        "names": {"realms": {"C4": "The Hale"}},   # realm id 3 -> slot C4
    }), encoding="utf-8")
    (directory / "simulation_health.json").write_text(json.dumps({
        "schema_version": 2, "status": "review", "score": 90,
        "counts": {"errors": 0, "warnings": 2, "passed": 10, "information": 0},
        "checks": [
            {"id": "here", "system": "Terrain", "status": "warning",
             "title": "A basin looks too round", "message": "Nearly radial.",
             "evidence": {"circularity": 0.48},
             "location": {"latitude": 20.0, "longitude": 10.0, "layer": "relief"}},
            {"id": "far", "system": "Climate", "status": "warning",
             "title": "A cold desert has too much rain", "message": "Odd.",
             "location": {"latitude": -70.0, "longitude": 170.0, "layer": "precipitation"}},
            {"id": "fine", "system": "Terrain", "status": "pass",
             "title": "Elevation is finite", "message": "Fine."},
        ],
        "model_scope": [],
    }), encoding="utf-8")
    return str(directory)


# ---------------------------------------------------------------------------
# One reporting system, not two
# ---------------------------------------------------------------------------

def _template_fields():
    """Read the real issue template without adding a YAML dependency.

    Deliberately a parser rather than a copy: a copy would agree with itself
    forever. This reads the file the maintainers actually edit.
    """
    path = os.path.join(REPO_ROOT, tr.TEMPLATE_PATH)
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    ids = re.findall(r"^\s*id:\s*(\S+)\s*$", text, re.M)
    labels = re.findall(r"^\s*label:\s*(.+?)\s*$", text, re.M)
    return ids, labels


def test_the_template_exists_where_the_module_says_it_does():
    assert os.path.isfile(os.path.join(REPO_ROOT, tr.TEMPLATE_PATH))


def test_the_module_targets_exactly_the_templates_fields():
    """If somebody adds a field to the bug-report form, this fails.

    That is the point. The alternative is a tester report that quietly stops
    answering half the questions the form asks.
    """
    ids, _labels = _template_fields()
    assert list(tr.TEMPLATE_FIELDS) == ids, (
        "the issue template's fields changed; update TEMPLATE_FIELDS and the "
        "Markdown that fills them in")


def test_every_template_field_label_appears_in_the_report(world):
    """The headings are the template's own labels, so pasting is mechanical."""
    _ids, labels = _template_fields()
    report = tr.build(world, expected="a", observed="b",
                      latitude=20.0, longitude=10.0, layer="relief")
    markdown = tr.to_markdown(report)
    # Field labels only: the checkbox option's own label is not a section.
    section_labels = [label for label in labels
                      if not label.startswith("I checked my attachments")]
    for label in section_labels:
        assert f"## {label}" in markdown, f"no section for the template's '{label}'"


def test_the_report_names_the_template_it_feeds(world):
    report = tr.build(world, observed="x")
    assert report["feeds_template"] == tr.TEMPLATE_PATH


# ---------------------------------------------------------------------------
# Privacy
# ---------------------------------------------------------------------------

def test_place_names_are_withheld_unless_asked_for(world):
    report = tr.build(world, observed="x", latitude=20.0, longitude=10.0)
    assert report["cell"]["civilization"]["realm"] is None
    assert report["cell"]["civilization"]["realm_name_withheld"] is True
    assert "world_name" not in report
    assert "Generated place names" in report["sharing"]["withheld_labels"]

    text = json.dumps(report)
    assert "The Hale" not in text
    assert "Anoren" not in text


def test_turning_names_on_actually_includes_them(world):
    report = tr.build(world, observed="x", latitude=20.0, longitude=10.0,
                      share={"names": True})
    assert report["world_name"] == "Anoren"
    assert report["cell"]["civilization"]["realm"] == "The Hale"
    assert report["sharing"]["withheld_labels"] == ["Annotated screenshot"]


def test_the_report_says_what_it_withheld(world):
    report = tr.build(world, observed="x")
    markdown = tr.to_markdown(report)
    assert "Withheld from this report by choice:" in markdown
    assert "- Generated place names" in markdown
    # A redaction the reader cannot see is not a privacy feature.
    assert "Nothing here is sent anywhere" in markdown
    # The same text is shown in the preview, before anything is written, so it
    # must not claim a file already exists.
    assert "was written" not in markdown


def test_the_report_admits_it_cannot_redact_the_testers_own_prose(world):
    """CartoVox can withhold what it collected. It cannot withhold what you typed."""
    report = tr.build(world, observed="Anoren's north coast is wrong")
    markdown = tr.to_markdown(report)
    assert "included exactly as you typed it" in markdown
    assert "Anoren's north coast is wrong" in markdown


def test_classifications_are_not_treated_as_names(world):
    """"Subtropical desert" is a term; "The Hale" is somebody's writing."""
    report = tr.build(world, observed="x", latitude=20.0, longitude=10.0)
    assert report["cell"]["ecology"]["biome"], "the biome class must survive"


# ---------------------------------------------------------------------------
# Context collection
# ---------------------------------------------------------------------------

def test_only_the_settings_that_differ_are_collected(world):
    report = tr.build(world, observed="x")
    settings = report["settings"]
    assert "n_cradles" in settings["changed"]
    assert "relief_scale" in settings["changed"]
    # width, height and seed are identity or studio-owned, not tester evidence.
    assert "seed" not in settings["changed"]
    assert settings["changed_count"] == len(settings["changed"])
    assert "differ from" in settings["note"]


def test_a_default_world_reports_no_changed_settings(tmp_path):
    import dataclasses
    from world.config import CONFIG

    resolved = {field.name: getattr(CONFIG, field.name)
                for field in dataclasses.fields(CONFIG)}
    assert tr.changed_settings(resolved) == {}


def test_seed_preset_and_quality_are_collected_together(world):
    report = tr.build(world, observed="x")
    block = report["context"]
    assert block["seed"] == 4242
    assert block["preset"] == "balanced"
    # A 64-cell grid genuinely is a preview, and the tier says so.
    assert block["quality"] == f"Preview ({COLUMNS} x {ROWS})"
    assert tr.quality_tier(
        {"active_revision": "r1", "revisions": [{"id": "r1", "metadata": {}}]},
        {"width": 1440, "height": 720}) == "Full (1440 x 720)"


def test_a_quick_run_is_reported_as_quick():
    manifest = {"active_revision": "r1",
                "revisions": [{"id": "r1", "metadata": {"quick": True}}]}
    assert tr.quality_tier(manifest, {"width": 720, "height": 360}).startswith("Quick")


def test_the_reported_place_and_layer_are_recorded(world):
    report = tr.build(world, observed="x", latitude=20.0, longitude=10.0,
                      layer="precipitation")
    assert report["place"] == {"latitude": 20.0, "longitude": 10.0,
                               "layer": "precipitation"}


# ---------------------------------------------------------------------------
# Relevant health evidence, not all of it
# ---------------------------------------------------------------------------

def test_only_health_findings_near_the_reported_place_are_included(world):
    report = tr.build(world, observed="x", latitude=20.0, longitude=10.0)
    health = report["health"]
    ids = [finding["id"] for finding in health["findings"]]
    assert ids == ["here"]
    assert health["omitted"] == 1
    assert "not listed" in health["note"]
    assert health["findings"][0]["why_included"].endswith("from the reported place")


def test_an_integrity_error_is_included_wherever_it_is():
    """An error is about the world, not about a spot in it."""
    health = {"checks": [
        {"id": "broken", "status": "error", "title": "Elevation is not finite",
         "message": "NaN present"},
        {"id": "distant", "status": "warning", "title": "Far away",
         "message": "", "location": {"latitude": -80.0, "longitude": 179.0}},
    ]}
    found = tr.nearby_findings(health, 20.0, 10.0)
    assert [f["id"] for f in found["findings"]] == ["broken"]
    assert "whole world" in found["findings"][0]["why_included"]


def test_with_no_place_reported_every_warning_is_listed():
    health = {"checks": [
        {"id": "a", "status": "warning", "title": "A", "message": ""},
        {"id": "b", "status": "warning", "title": "B", "message": ""},
        {"id": "c", "status": "pass", "title": "C", "message": ""},
    ]}
    found = tr.nearby_findings(health, None, None)
    assert len(found["findings"]) == 2
    assert found["omitted"] == 0


def test_passing_checks_are_never_evidence():
    health = {"checks": [{"id": "ok", "status": "pass", "title": "Fine",
                          "message": ""}]}
    assert tr.nearby_findings(health, None, None)["findings"] == []


def test_distance_is_measured_on_the_sphere():
    # A quarter of the way round a 6100 km planet.
    assert tr.great_circle_km(0.0, 0.0, 0.0, 90.0, 6100.0) == pytest.approx(
        6100.0 * 3.14159 / 2, rel=1e-4)
    assert tr.great_circle_km(10.0, 10.0, 10.0, 10.0) == pytest.approx(0.0, abs=1e-6)
    # The seam is not a wall: 179E to 179W is 2 degrees apart, not 358.
    near_seam = tr.great_circle_km(0.0, 179.0, 0.0, -179.0, 6100.0)
    two_degrees = 6100.0 * 2.0 * math.pi * (2.0 / 360.0)
    assert near_seam == pytest.approx(two_degrees, rel=1e-6)


# ---------------------------------------------------------------------------
# Checklists
# ---------------------------------------------------------------------------

def test_all_five_workflows_have_a_checklist():
    assert set(tr.CHECKLIST_IDS) == {
        "climate", "cartography", "import", "worldbuilding", "campaign"}


def test_a_checklist_is_short_enough_to_finish():
    """Forty questions skipped produces no evidence; five answered does."""
    for entry in tr.CHECKLISTS:
        assert 3 <= len(entry["items"]) <= 6, entry["id"]
        for item in entry["items"]:
            assert item["prompt"].endswith("?")
            assert item["look_at"], "an item must say where to look"


def test_unanswered_items_are_recorded_as_skipped_not_dropped(world):
    report = tr.build(world, observed="x", checklist_id="cartography",
                      answers={"legible": "yes"})
    items = report["checklist"]["items"]
    assert len(items) == len(tr.checklist("cartography")["items"])
    assert report["checklist"]["answered"] == 1
    assert {item["answer"] for item in items} == {"yes", "skipped"}


def test_a_nonsense_answer_becomes_skipped_rather_than_being_stored(world):
    report = tr.build(world, observed="x", checklist_id="climate",
                      answers={"bands": "<script>"})
    answers = {item["id"]: item["answer"] for item in report["checklist"]["items"]}
    assert answers["bands"] == "skipped"


def test_an_unknown_checklist_is_refused(world):
    with pytest.raises(ValueError, match="no checklist named"):
        tr.build(world, observed="x", checklist_id="astrology")


def test_checklist_answers_reach_the_markdown(world):
    report = tr.build(world, observed="x", checklist_id="climate",
                      answers={"bands": "no", "bands_comment": "backwards"})
    markdown = tr.to_markdown(report)
    assert "### Climate checklist" in markdown
    assert "**no**" in markdown
    assert "backwards" in markdown


# ---------------------------------------------------------------------------
# Writing it out — and going no further
# ---------------------------------------------------------------------------

def test_a_report_is_written_beside_the_world_and_nowhere_else(world):
    report = tr.build(world, observed="x", created_at=1700000123.0)
    written = tr.write(world, report)
    assert written["files"] == ["report.json", "report.md"]
    assert os.path.dirname(written["folder"]) == tr.reports_dir(world)
    assert written["name"].startswith("report-")

    listed = tr.list_reports(world)
    assert len(listed) == 1
    assert listed[0]["name"] == written["name"]
    assert listed[0]["has_screenshot"] is False


def test_the_module_makes_no_network_calls():
    """A tester report that phones home is telemetry, whatever it is called."""
    import inspect

    source = inspect.getsource(tr)
    for forbidden in ("urllib.request", "http.client", "requests",
                      "socket", "urlopen", "smtplib"):
        assert forbidden not in source, f"{forbidden} has no business here"


def test_a_report_name_cannot_walk_out_of_the_world(world):
    tr.write(world, tr.build(world, observed="x", created_at=1.0))
    for attempt in ("../..", "../../../etc", "a/b"):
        with pytest.raises(ValueError, match="invalid report name"):
            tr.resolve_report(world, attempt)


def test_a_screenshot_is_only_written_when_it_was_shared(world):
    import base64
    import zlib
    import struct

    def tiny_png():
        raw = b"\x00\xff\x00\x00"
        def chunk(kind, payload):
            body = kind + payload
            return (struct.pack(">I", len(payload)) + body
                    + struct.pack(">I", zlib.crc32(body)))
        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw))
                + chunk(b"IEND", b""))

    data_url = "data:image/png;base64," + base64.b64encode(tiny_png()).decode()

    withheld = tr.write(world, tr.build(world, observed="x", created_at=2.0),
                        screenshot=data_url)
    assert "screenshot.png" not in withheld["files"]

    shared = tr.write(world, tr.build(world, observed="x", created_at=3.0,
                                      share={"screenshot": True}),
                      screenshot=data_url)
    assert "screenshot.png" in shared["files"]
    assert tr.list_reports(world)[0]["has_screenshot"] is True


def test_a_screenshot_that_is_not_a_png_is_refused():
    import base64

    with pytest.raises(ValueError, match="base64 PNG data URL"):
        tr.decode_screenshot("data:image/svg+xml;base64,PHN2Zy8+")
    with pytest.raises(ValueError, match="not a PNG"):
        tr.decode_screenshot(
            "data:image/png;base64," + base64.b64encode(b"GIF89a...").decode())
    with pytest.raises(ValueError, match="could not be decoded"):
        tr.decode_screenshot("data:image/png;base64,!!!!not base64!!!!")


def test_a_report_packs_into_one_file_to_attach(world, tmp_path):
    import zipfile

    written = tr.write(world, tr.build(world, observed="x", created_at=4.0))
    target = str(tmp_path / "report.zip")
    tr.archive(written["folder"], target)
    with zipfile.ZipFile(target) as bundle:
        assert set(bundle.namelist()) == {"report.json", "report.md"}


def test_the_catalog_offers_only_declared_options():
    catalog = tr.catalog()
    assert [entry["id"] for entry in catalog["sections"]] == list(tr.SECTION_IDS)
    assert [entry["id"] for entry in catalog["checklists"]] == list(tr.CHECKLIST_IDS)
    assert catalog["template"] == tr.TEMPLATE_PATH
    assert "never sent anywhere" in catalog["privacy"]


def test_sensitive_sections_are_off_by_default():
    defaults = tr.default_sharing()
    for section in tr.SENSITIVE_SECTIONS:
        assert defaults[section] is False, f"{section} must be opt-in"
    assert set(tr.SENSITIVE_SECTIONS) == {"names", "screenshot"}
